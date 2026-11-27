"""Conversions between common Notion blocks and a practical Markdown subset."""

from __future__ import annotations

import re
from typing import Any


def _rich_text_to_markdown(items: list[dict[str, Any]]) -> str:
    pieces: list[str] = []
    for item in items:
        text = item.get("plain_text", "")
        annotations = item.get("annotations", {})
        if annotations.get("code"):
            text = f"`{text}`"
        if annotations.get("bold"):
            text = f"**{text}**"
        if annotations.get("italic"):
            text = f"*{text}*"
        if annotations.get("strikethrough"):
            text = f"~~{text}~~"
        href = item.get("href")
        if href:
            text = f"[{text}]({href})"
        pieces.append(text)
    return "".join(pieces)


def _block_content(block: dict[str, Any]) -> str:
    block_type = block.get("type", "")
    data = block.get(block_type, {})
    text = _rich_text_to_markdown(data.get("rich_text", []))

    if block_type == "paragraph":
        return text
    if block_type.startswith("heading_"):
        level = int(block_type[-1])
        return f"{'#' * level} {text}"
    if block_type == "bulleted_list_item":
        return f"- {text}"
    if block_type == "numbered_list_item":
        return f"1. {text}"
    if block_type == "to_do":
        checkbox = "x" if data.get("checked") else " "
        return f"- [{checkbox}] {text}"
    if block_type == "quote":
        return f"> {text}"
    if block_type == "callout":
        return f"> {text}"
    if block_type == "code":
        language = data.get("language", "")
        return f"```{language}\n{text}\n```"
    if block_type == "divider":
        return "---"
    if block_type == "child_page":
        return f"## {data.get('title', 'Untitled page')}"
    if block_type == "bookmark":
        return data.get("url", text)
    if block_type == "image" or block_type == "file" or block_type == "pdf":
        file_data = data.get(data.get("type", ""), {})
        url = file_data.get("url", "")
        caption = _rich_text_to_markdown(data.get("caption", [])) or "Attachment"
        return f"[{caption}]({url})" if url else f"[{caption}]"
    if block_type == "table_row":
        return "| " + " | ".join(
            _rich_text_to_markdown(cell) for cell in data.get("cells", [])
        ) + " |"
    if block_type in {"table", "column", "column_list", "synced_block"}:
        return blocks_to_markdown(block.get("children", []))
    if block_type in {"child_database", "link_to_page"}:
        return f"[{block_type.replace('_', ' ').title()}]"
    return f"[Unsupported Notion block: {block_type or 'unknown'}]"


def blocks_to_markdown(blocks: list[dict[str, Any]]) -> str:
    content: list[str] = []
    for block in blocks:
        part = _block_content(block)
        children = block.get("children", [])
        if children and block.get("type") not in {"table", "column", "column_list", "synced_block"}:
            nested = blocks_to_markdown(children)
            if block.get("type") in {
                "bulleted_list_item",
                "numbered_list_item",
                "to_do",
            }:
                nested = "  " + nested.replace("\n", "\n  ")
                part = f"{part}\n{nested}"
            else:
                part = f"{part}\n\n{nested}"
        content.append(part)
    return "\n\n".join(part for part in content if part)


def markdown_to_blocks(markdown: str) -> list[dict[str, Any]]:
    """Parse paragraphs, headings, lists, quotes, checkboxes, and fenced code."""
    blocks: list[dict[str, Any]] = []
    paragraph: list[str] = []
    lines = markdown.splitlines()
    index = 0

    def add_text_block(block_type: str, text: str, **extra: Any) -> None:
        if len(text) > 200_000:
            raise ValueError("A text block cannot exceed 200000 characters.")
        rich_text = _markdown_rich_text(text)
        blocks.append({"object": "block", "type": block_type, block_type: {"rich_text": rich_text, **extra}})

    def flush_paragraph() -> None:
        if paragraph:
            add_text_block("paragraph", "\n".join(paragraph))
            paragraph.clear()

    while index < len(lines):
        line = lines[index]
        if not line.strip():
            flush_paragraph()
            index += 1
            continue

        fence = re.match(r"^```([A-Za-z0-9_+-]*)\s*$", line)
        if fence:
            flush_paragraph()
            code_lines: list[str] = []
            index += 1
            while index < len(lines) and not lines[index].startswith("```"):
                code_lines.append(lines[index])
                index += 1
            if index == len(lines):
                raise ValueError("Markdown code fence is not closed.")
            code = "\n".join(code_lines)
            if len(code) > 200_000:
                raise ValueError("A code block cannot exceed 200000 characters.")
            blocks.append({
                "object": "block",
                "type": "code",
                "code": {
                    "rich_text": _split_plain_text(code),
                    "language": fence.group(1) or "plain text",
                },
            })
            index += 1
            continue

        heading = re.match(r"^(#{1,3})\s+(.+)$", line)
        if heading:
            flush_paragraph()
            add_text_block(f"heading_{len(heading.group(1))}", heading.group(2))
        elif line.strip() in {"---", "***", "___"}:
            flush_paragraph()
            blocks.append({"object": "block", "type": "divider", "divider": {}})
        elif match := re.match(r"^\s*[-*+]\s+\[([ xX])\]\s+(.+)$", line):
            flush_paragraph()
            blocks.append({
                "object": "block",
                "type": "to_do",
                "to_do": {
                    "rich_text": [{"type": "text", "text": {"content": match.group(2)}}],
                    "checked": match.group(1).lower() == "x",
                },
            })
        elif match := re.match(r"^\s*[-*+]\s+(.+)$", line):
            flush_paragraph()
            add_text_block("bulleted_list_item", match.group(1))
        elif match := re.match(r"^\s*\d+[.)]\s+(.+)$", line):
            flush_paragraph()
            add_text_block("numbered_list_item", match.group(1))
        elif match := re.match(r"^\s*>\s?(.*)$", line):
            flush_paragraph()
            add_text_block("quote", match.group(1))
        else:
            paragraph.append(line)
        index += 1

    flush_paragraph()
    return blocks


_INLINE_MARKDOWN = re.compile(
    r"\*\*(.+?)\*\*|~~(.+?)~~|`(.+?)`|\*([^*]+?)\*|\[([^\]]+)\]\((https?://[^)\s]+)\)"
)


def _split_plain_text(text: str) -> list[dict[str, Any]]:
    return [
        {"type": "text", "text": {"content": text[offset:offset + 2000]}}
        for offset in range(0, len(text), 2000)
    ]


def _markdown_rich_text(text: str) -> list[dict[str, Any]]:
    rich_text: list[dict[str, Any]] = []
    cursor = 0
    for match in _INLINE_MARKDOWN.finditer(text):
        if match.start() > cursor:
            rich_text.extend(_split_plain_text(text[cursor:match.start()]))
        value = next(group for group in match.groups()[:5] if group is not None)
        annotations: dict[str, bool] = {}
        link: str | None = None
        if match.group(1) is not None:
            annotations["bold"] = True
        elif match.group(2) is not None:
            annotations["strikethrough"] = True
        elif match.group(3) is not None:
            annotations["code"] = True
        elif match.group(4) is not None:
            annotations["italic"] = True
        else:
            link = match.group(6)
        text_data: dict[str, Any] = {"content": value}
        if link:
            text_data["link"] = {"url": link}
        item: dict[str, Any] = {"type": "text", "text": text_data}
        if annotations:
            item["annotations"] = annotations
        rich_text.append(item)
        cursor = match.end()
    if cursor < len(text):
        rich_text.extend(_split_plain_text(text[cursor:]))
    return rich_text
