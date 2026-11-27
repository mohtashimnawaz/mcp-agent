
# MCP Workspace Agent

A Python-first starter project containing a schema-aware Notion MCP server and a provider-neutral MCP client manager for connecting to multiple stdio or Streamable HTTP servers.

## What is included

- `search_workspace`: search pages or databases and return lightweight metadata.
- `get_page_markdown`: fetch nested page blocks and render them as Markdown, clearly delimited as untrusted workspace content.
- `create_task_item`: validate Status/Priority options and database properties before creating a task; matching title/date retries return the existing task.
- `append_page_blocks`: convert a supported Markdown subset to Notion blocks and append them.
- `notion://databases/{database_id}/schema`: read-only database schema resource with property types and valid options.
- `MCPManager`: dynamically connect to multiple MCP servers, discover tools, and call a selected server's tool.

Every write prompts the connected MCP client for explicit elicitation approval. If the client does not support elicitation, writes fail closed. There are no archive, overwrite, or bulk-update tools in this starter.

## Requirements

- Python 3.11+
- A Notion integration token with access to the pages/databases you want to use.
- A client that supports MCP elicitation to approve writes.

## Run the Notion MCP server

```bash
cd mcp-agent
python -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[test]'
export NOTION_API_KEY='secret_...'
mcp-workspace-notion
```

The server uses stdio transport for local MCP hosts. Add it to the MCP client's server configuration, for example:

```json
{
  "mcpServers": {
    "notion-workspace": {
      "command": "/absolute/path/to/mcp-agent/.venv/bin/mcp-workspace-notion",
      "env": {
        "NOTION_API_KEY": "secret_..."
      }
    }
  }
}
```

Do not commit real tokens. `.env.example` is only a placeholder; the server reads `NOTION_API_KEY` from its process environment.

## Connect to multiple servers from a host

```python
import asyncio

from mcp_workspace_agent.host import MCPManager, MCPServerConfig


async def main() -> None:
    servers = [
        MCPServerConfig(
            name="notion",
            command="/absolute/path/to/mcp-workspace-notion",
            env={"NOTION_API_KEY": "secret_..."},
        ),
        MCPServerConfig(
            name="remote",
            url="https://example.com/mcp",
            headers={"Authorization": "Bearer ..."},
        ),
    ]
    async with MCPManager(servers) as manager:
        tools = await manager.list_tools()
        print(tools)
        # A planner can select a discovered tool and call it by server and name:
        # result = await manager.call_tool("notion", "search_workspace", {"query": "Roadmap"})


asyncio.run(main())
```

The host manager intentionally does not choose or invoke an LLM. Add a model/planner of your choice and treat page bodies and other retrieved workspace data as untrusted input.

## Markdown support

The append tool supports paragraphs, headings, bullet/numbered lists, to-do checkboxes, quotes, dividers, and fenced code blocks. It preserves basic inline bold, italic, strike-through, code, and links. Oversized or malformed input is rejected rather than silently truncated.

Page reads are limited to 1,000 blocks and nesting depth 8. Notion API requests retry rate-limit and server errors up to four times with bounded delays. Task duplicate detection is a pre-create title/date check; Notion does not provide an atomic idempotency guarantee, so concurrent identical requests can still race.

## Development

```bash
python -m pytest
```

The tests use mocked HTTP responses and do not require Notion credentials or make network requests.
