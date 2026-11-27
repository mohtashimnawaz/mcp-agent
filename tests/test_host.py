import sys

import pytest

from mcp_workspace_agent.host import MCPManager, MCPServerConfig


@pytest.mark.asyncio
async def test_host_connects_to_local_server_and_discovers_tools() -> None:
    config = MCPServerConfig(
        name="notion",
        command=sys.executable,
        args=("-m", "mcp_workspace_agent.server"),
        env={"NOTION_API_KEY": "test-token"},
    )
    async with MCPManager([config]) as manager:
        discovered = await manager.list_tools()

    assert "search_workspace" in {tool["name"] for tool in discovered["notion"]}
