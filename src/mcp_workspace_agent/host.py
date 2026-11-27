"""A provider-neutral MCP client manager for stdio and Streamable HTTP servers."""

from __future__ import annotations

from contextlib import AsyncExitStack
from dataclasses import dataclass, field
from typing import Any

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamablehttp_client


@dataclass(frozen=True)
class MCPServerConfig:
    """Connection settings for exactly one local or remote MCP server."""

    name: str
    url: str | None = None
    command: str | None = None
    args: tuple[str, ...] = ()
    env: dict[str, str] = field(default_factory=dict)
    headers: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if bool(self.url) == bool(self.command):
            raise ValueError("Set exactly one of url or command for an MCP server.")


class MCPManager:
    """Connect to multiple servers and discover/call their tools dynamically."""

    def __init__(self, servers: list[MCPServerConfig]) -> None:
        names = [server.name for server in servers]
        if len(set(names)) != len(names):
            raise ValueError("MCP server names must be unique.")
        self._servers = servers
        self._stack = AsyncExitStack()
        self._sessions: dict[str, ClientSession] = {}

    async def __aenter__(self) -> MCPManager:
        try:
            for config in self._servers:
                if config.url:
                    read_stream, write_stream, _ = await self._stack.enter_async_context(
                        streamablehttp_client(config.url, headers=config.headers or None)
                    )
                else:
                    params = StdioServerParameters(
                        command=config.command or "",
                        args=list(config.args),
                        env=config.env or None,
                    )
                    read_stream, write_stream = await self._stack.enter_async_context(
                        stdio_client(params)
                    )
                session = await self._stack.enter_async_context(
                    ClientSession(read_stream, write_stream)
                )
                await session.initialize()
                self._sessions[config.name] = session
        except BaseException:
            await self._stack.aclose()
            raise
        return self

    async def __aexit__(self, *_: object) -> None:
        await self._stack.aclose()

    async def list_tools(self) -> dict[str, list[dict[str, Any]]]:
        discovered: dict[str, list[dict[str, Any]]] = {}
        for name, session in self._sessions.items():
            result = await session.list_tools()
            discovered[name] = [
                {
                    "name": tool.name,
                    "description": tool.description or "",
                    "input_schema": tool.inputSchema,
                }
                for tool in result.tools
            ]
        return discovered

    async def call_tool(
        self, server_name: str, tool_name: str, arguments: dict[str, Any]
    ) -> list[Any]:
        try:
            session = self._sessions[server_name]
        except KeyError as exc:
            raise ValueError(f"Unknown MCP server: {server_name}") from exc
        result = await session.call_tool(tool_name, arguments)
        if result.isError:
            detail = "\n".join(
                item.text for item in result.content if getattr(item, "text", None)
            )
            raise RuntimeError(detail or f"{server_name}.{tool_name} failed.")
        return result.content
