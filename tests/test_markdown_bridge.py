from mcp_workspace_agent.markdown_bridge import blocks_to_markdown, markdown_to_blocks


def test_markdown_parser_handles_common_block_types() -> None:
    blocks = markdown_to_blocks(
        "# Release\n\n- first\n- [x] done\n\n> quoted\n\n```python\nprint('ok')\n```"
    )

    assert [block["type"] for block in blocks] == [
        "heading_1",
        "bulleted_list_item",
        "to_do",
        "quote",
        "code",
    ]
    assert blocks[2]["to_do"]["checked"] is True
    assert blocks[-1]["code"]["language"] == "python"


def test_unclosed_code_fence_is_rejected() -> None:
    try:
        markdown_to_blocks("```python\nprint('no')")
    except ValueError as exc:
        assert "not closed" in str(exc)
    else:
        raise AssertionError("Expected unclosed code fences to be rejected.")


def test_block_tree_renders_nested_content() -> None:
    blocks = [
        {
            "type": "heading_2",
            "heading_2": {
                "rich_text": [{"plain_text": "Tasks", "annotations": {"bold": True}}]
            },
        },
        {
            "type": "bulleted_list_item",
            "bulleted_list_item": {"rich_text": [{"plain_text": "One"}]},
            "children": [
                {
                    "type": "paragraph",
                    "paragraph": {"rich_text": [{"plain_text": "Details"}]},
                }
            ],
        },
    ]

    assert blocks_to_markdown(blocks) == "## **Tasks**\n\n- One\n  Details"


def test_markdown_parser_preserves_basic_inline_formatting() -> None:
    block = markdown_to_blocks("A **bold** and *italic* [link](https://example.com)")[0]
    rich_text = block["paragraph"]["rich_text"]

    bold = next(item for item in rich_text if item.get("annotations", {}).get("bold"))
    italic = next(item for item in rich_text if item.get("annotations", {}).get("italic"))
    link = next(item for item in rich_text if item["text"].get("link"))

    assert bold["text"]["content"] == "bold"
    assert italic["text"]["content"] == "italic"
    assert link["text"]["link"]["url"] == "https://example.com"
