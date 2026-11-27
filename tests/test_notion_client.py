from datetime import date

import httpx
import pytest

from mcp_workspace_agent.notion_client import NotionClient


@pytest.mark.asyncio
async def test_create_task_validates_options_and_detects_existing_task() -> None:
    requests: list[httpx.Request] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.path.endswith("/databases/db-id"):
            return httpx.Response(
                200,
                json={
                    "properties": {
                        "Name": {"type": "title", "title": {}},
                        "Status": {
                            "type": "status",
                            "status": {"options": [{"name": "Todo"}]},
                        },
                    }
                },
            )
        if request.url.path.endswith("/search"):
            return httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "id": "existing",
                            "url": "https://notion.example/existing",
                            "parent": {"database_id": "db-id"},
                            "properties": {
                                "Name": {
                                    "type": "title",
                                    "title": [{"plain_text": "Ship release"}],
                                }
                            },
                        }
                    ]
                },
            )
        return httpx.Response(500)

    http = httpx.AsyncClient(
        base_url="https://api.notion.com/v1",
        transport=httpx.MockTransport(handler),
    )
    async with NotionClient("test-token", http_client=http) as notion:
        result, created = await notion.create_task(
            "db-id", "Ship release", "Todo", None, None
        )
        with pytest.raises(ValueError, match="not a valid option"):
            await notion.create_task("db-id", "Another task", "Unknown", None, None)
    await http.aclose()

    assert result["id"] == "existing"
    assert created is False
    assert [request.method for request in requests] == ["GET", "POST", "GET"]
    assert requests[0].headers["Authorization"] == "Bearer test-token"
    assert requests[0].headers["Notion-Version"] == "2022-06-28"


@pytest.mark.asyncio
async def test_create_task_builds_schema_compatible_properties() -> None:
    requests: list[httpx.Request] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.path.endswith("/databases/db-id"):
            return httpx.Response(
                200,
                json={
                    "properties": {
                        "Task": {"type": "title", "title": {}},
                        "Status": {"type": "status", "status": {"options": [{"name": "Todo"}]}},
                        "Priority": {"type": "select", "select": {"options": [{"name": "High"}]}},
                        "Due date": {"type": "date", "date": {}},
                    }
                },
            )
        if request.url.path.endswith("/search"):
            return httpx.Response(200, json={"results": []})
        if request.url.path.endswith("/pages"):
            return httpx.Response(200, json={"id": "new", "url": "https://notion.example/new"})
        return httpx.Response(500)

    http = httpx.AsyncClient(
        base_url="https://api.notion.com/v1",
        transport=httpx.MockTransport(handler),
    )
    async with NotionClient("test-token", http_client=http) as notion:
        result, created = await notion.create_task(
            "db-id", "Ship release", "Todo", "High", date(2026, 12, 1)
        )
    await http.aclose()

    assert result["id"] == "new"
    assert created is True
    create_payload = requests[-1].content.decode()
    assert '"database_id":"db-id"' in create_payload
    assert '"2026-12-01"' in create_payload
