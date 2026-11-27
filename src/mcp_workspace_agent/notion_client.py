"""Small asynchronous Notion API client with bounded retry behavior."""

from __future__ import annotations

import asyncio
import os
from collections.abc import Mapping
from datetime import date
from typing import Any
from urllib.parse import quote

import httpx


NOTION_API_URL = "https://api.notion.com/v1"
NOTION_API_VERSION = "2022-06-28"
MAX_RETRIES = 4
MAX_BLOCKS = 1000
MAX_BLOCK_DEPTH = 8


class NotionAPIError(RuntimeError):
    """An API request failed with a useful Notion response, when available."""

    def __init__(self, status_code: int, message: str, code: str | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code


class NotionClient:
    def __init__(
        self,
        api_key: str,
        *,
        http_client: httpx.AsyncClient | None = None,
        api_version: str = NOTION_API_VERSION,
    ) -> None:
        if not api_key.strip():
            raise ValueError("A Notion integration token is required.")
        self._owns_client = http_client is None
        self._http = http_client or httpx.AsyncClient(
            base_url=NOTION_API_URL,
            timeout=httpx.Timeout(30.0),
        )
        self._http.headers.update(
            {
                "Authorization": f"Bearer {api_key}",
                "Notion-Version": api_version,
                "Content-Type": "application/json",
            }
        )
        self._blocks_seen = 0

    @classmethod
    def from_env(cls) -> NotionClient:
        api_key = os.environ.get("NOTION_API_KEY", "")
        if not api_key:
            raise RuntimeError("Set NOTION_API_KEY before starting the Notion MCP server.")
        return cls(api_key)

    async def __aenter__(self) -> NotionClient:
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.close()

    async def close(self) -> None:
        if self._owns_client:
            await self._http.aclose()

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: Mapping[str, str | int] | None = None,
        json: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        for attempt in range(MAX_RETRIES + 1):
            response = await self._http.request(method, path, params=params, json=json)
            if response.status_code == 429 or response.status_code >= 500:
                if attempt < MAX_RETRIES:
                    retry_after = response.headers.get("Retry-After")
                    try:
                        delay = min(max(float(retry_after), 0.0), 30.0) if retry_after else 2**attempt
                    except ValueError:
                        delay = 2**attempt
                    await asyncio.sleep(delay)
                    continue
            if response.is_error:
                try:
                    body = response.json()
                except ValueError:
                    body = {}
                raise NotionAPIError(
                    response.status_code,
                    body.get("message", response.text or "Notion API request failed."),
                    body.get("code"),
                )
            result = response.json()
            if not isinstance(result, dict):
                raise NotionAPIError(response.status_code, "Notion returned an unexpected response.")
            return result
        raise NotionAPIError(503, "Notion API retry limit exceeded.")

    async def search(self, query: str, filter_type: str = "page") -> list[dict[str, Any]]:
        if filter_type not in {"page", "database"}:
            raise ValueError("filter_type must be 'page' or 'database'.")
        payload = await self._request(
            "POST",
            "/search",
            json={
                "query": query,
                "filter": {"property": "object", "value": filter_type},
                "page_size": 100,
            },
        )
        return payload.get("results", [])

    async def get_page(self, page_id: str) -> dict[str, Any]:
        return await self._request("GET", f"/pages/{quote(page_id, safe='')}")

    async def get_database(self, database_id: str) -> dict[str, Any]:
        return await self._request("GET", f"/databases/{quote(database_id, safe='')}")

    async def get_page_blocks(self, page_id: str) -> list[dict[str, Any]]:
        self._blocks_seen = 0
        return await self._get_block_children(page_id, depth=0)

    async def _get_block_children(self, block_id: str, *, depth: int) -> list[dict[str, Any]]:
        if depth > MAX_BLOCK_DEPTH:
            raise ValueError(f"Notion block nesting exceeds the limit of {MAX_BLOCK_DEPTH}.")
        blocks: list[dict[str, Any]] = []
        cursor: str | None = None
        while True:
            params: dict[str, str | int] = {"page_size": 100}
            if cursor:
                params["start_cursor"] = cursor
            payload = await self._request(
                "GET",
                f"/blocks/{quote(block_id, safe='')}/children",
                params=params,
            )
            results = payload.get("results", [])
            self._blocks_seen += len(results)
            if self._blocks_seen > MAX_BLOCKS:
                raise ValueError(f"Notion page exceeds the block limit of {MAX_BLOCKS}.")
            for block in results:
                if block.get("has_children"):
                    block["children"] = await self._get_block_children(block["id"], depth=depth + 1)
                blocks.append(block)
            if not payload.get("has_more"):
                return blocks
            cursor = payload.get("next_cursor")
            if not cursor:
                raise NotionAPIError(502, "Notion reported more results without a pagination cursor.")

    async def append_blocks(self, page_id: str, children: list[dict[str, Any]]) -> dict[str, Any]:
        return await self._request(
            "PATCH",
            f"/blocks/{quote(page_id, safe='')}/children",
            json={"children": children},
        )

    async def create_task(
        self,
        database_id: str,
        title: str,
        status: str | None,
        priority: str | None,
        due_date: date | None,
    ) -> tuple[dict[str, Any], bool]:
        database = await self.get_database(database_id)
        schema = database.get("properties", {})
        properties: dict[str, Any] = {}

        title_name = next(
            (name for name, prop in schema.items() if prop.get("type") == "title"),
            None,
        )
        if title_name is None:
            raise ValueError("The target database has no title property.")
        properties[title_name] = {"title": [{"type": "text", "text": {"content": title}}]}

        if status is not None:
            status_name, status_prop = self._find_property(schema, "status", "Status")
            self._validate_option(status_prop, status, status_name)
            properties[status_name] = {"status": {"name": status}}
        if priority is not None:
            priority_name, priority_prop = self._find_property(schema, ("select", "status"), "Priority")
            self._validate_option(priority_prop, priority, priority_name)
            properties[priority_name] = {priority_prop["type"]: {"name": priority}}
        if due_date is not None:
            date_name, date_prop = self._find_property(schema, "date", "Due date")
            properties[date_name] = {"date": {"start": due_date.isoformat()}}

        duplicate = await self._find_existing_task(database_id, title, due_date)
        if duplicate:
            return duplicate, False

        created = await self._request(
            "POST",
            "/pages",
            json={"parent": {"database_id": database_id}, "properties": properties},
        )
        return created, True

    async def _find_existing_task(
        self, database_id: str, title: str, due_date: date | None
    ) -> dict[str, Any] | None:
        normalized_title = " ".join(title.casefold().split())
        for result in await self.search(title, "page"):
            parent_id = (result.get("parent") or {}).get("database_id")
            if parent_id != database_id:
                continue
            properties = result.get("properties", {})
            result_title = ""
            result_due_date: str | None = None
            for prop in properties.values():
                if prop.get("type") == "title":
                    result_title = "".join(
                        item.get("plain_text", "") for item in prop.get("title", [])
                    )
                elif prop.get("type") == "date":
                    result_due_date = (prop.get("date") or {}).get("start")
            if (
                " ".join(result_title.casefold().split()) == normalized_title
                and result_due_date == (due_date.isoformat() if due_date else None)
            ):
                return result
        return None

    @staticmethod
    def _find_property(
        schema: Mapping[str, Any], property_type: str | tuple[str, ...], preferred_name: str
    ) -> tuple[str, dict[str, Any]]:
        allowed_types = (property_type,) if isinstance(property_type, str) else property_type
        preferred = preferred_name.casefold()
        match = next(
            (
                (name, prop)
                for name, prop in schema.items()
                if name.casefold() == preferred and prop.get("type") in allowed_types
            ),
            None,
        )
        if match is None:
            raise ValueError(
                f"Database requires a {', '.join(allowed_types)} property named "
                f"'{preferred_name}' for this value."
            )
        return match

    @staticmethod
    def _validate_option(prop: Mapping[str, Any], value: str, property_name: str) -> None:
        options = prop.get(prop.get("type"), {}).get("options", [])
        valid_options = {option.get("name") for option in options}
        if value not in valid_options:
            choices = ", ".join(sorted(option for option in valid_options if option))
            raise ValueError(
                f"'{value}' is not a valid option for {property_name}. "
                f"Choose one of: {choices or '(none configured)'}."
            )
