"""Visitor renderers for the Markdown model (HTML and plain text)."""

from __future__ import annotations

import html
import os
import re

from .markdown_model import (
    Block,
    CodeBlock,
    CodeToken,
    EmphasisToken,
    HeadingBlock,
    HorizontalRuleBlock,
    ImageToken,
    InlineToken,
    LinkToken,
    ListBlock,
    MathBlock,
    MathToken,
    ParagraphBlock,
    PlantUmlBlock,
    QuoteBlock,
    TableBlock,
    TextToken,
)


def _safe_src(path: str) -> str:
    """Allow local paths and harmless URLs, but block script/data image sources."""

    cleaned = (path or "").strip()
    if re.match(r"^(https?://|file://)", cleaned, re.IGNORECASE):
        return cleaned
    if os.path.isabs(cleaned) or cleaned.startswith(("./", "../", "#")):
        return cleaned
    if re.match(r"^[A-Za-z0-9._/\-]+$", cleaned):
        return cleaned
    return ""


def _image_html(path: str, alt: str, style: str = "") -> str:
    source = _safe_src(path)
    if not source:
        return f"<code>{html.escape(alt)}</code>"
    style_attr = f' style="{html.escape(style, quote=True)}"' if style else ""
    return (
        f'<img src="{html.escape(source, quote=True)}" '
        f'alt="{html.escape(alt, quote=True)}"{style_attr}>'
    )


class HtmlRenderer:
    """Render Markdown nodes to the HTML subset understood by wx.html."""

    def render_blocks(self, blocks: list[Block]) -> str:
        return "\n".join(block.accept(self) for block in blocks)

    def render_tokens(self, tokens: list[InlineToken]) -> str:
        return "".join(token.accept(self) for token in tokens)

    def visit_inline(self, token: InlineToken) -> str:
        return html.escape(token.text)

    def visit_text(self, token: TextToken) -> str:
        return html.escape(token.text).replace("\n", "<br>")

    def visit_code(self, node) -> str:
        if isinstance(node, CodeBlock):
            return (
                '<div style="margin:4px 0 4px 0; padding:4px; background-color:#F6F8FA; '
                'border:1px solid #D0D7DE;"><pre><code>'
                f"{html.escape(node.text)}</code></pre></div>"
            )
        return f"<code>{html.escape(node.text)}</code>"

    def visit_emphasis(self, token: EmphasisToken) -> str:
        inner = self.render_tokens(list(token.children))
        if token.kind == "strong":
            return f"<b>{inner}</b>"
        if token.kind == "em":
            return f"<i>{inner}</i>"
        return f'<span style="text-decoration:line-through;">{inner}</span>'

    def visit_link(self, token: LinkToken) -> str:
        label = self.render_tokens(list(token.children)) or html.escape(token.text)
        if token.href:
            return f'<a href="{html.escape(token.href, quote=True)}">{label}</a>'
        return label

    def visit_image(self, token: ImageToken) -> str:
        return _image_html(token.path, token.text or "image", "max-width:100%;")

    def visit_math(self, node) -> str:
        if isinstance(node, MathBlock):
            if node.path:
                return (
                    '<div style="margin:4px 0 4px 0;">'
                    f"{_image_html(node.path, node.text or 'formula')}</div>"
                )
            return f"<div><code>{html.escape(node.text)}</code></div>"
        return _image_html(node.path, node.text or "formula", "vertical-align:middle;")

    def visit_block(self, block: Block) -> str:
        return self.render_blocks([block])

    def visit_paragraph(self, block: ParagraphBlock) -> str:
        return (
            '<div style="margin:2px 0 2px 0;">'
            f"{self.render_tokens(block.tokens)}</div>"
        )

    def visit_heading(self, block: HeadingBlock) -> str:
        size = max(10, 16 - (block.level - 1) * 2)
        return (
            f'<div style="font-size:{size}px; font-weight:bold; margin:4px 0 2px 0;">'
            f"{self.render_tokens(block.tokens)}</div>"
        )

    def visit_list(self, block: ListBlock) -> str:
        tag = "ol" if block.ordered else "ul"
        items = []
        for item in block.items:
            nested = self.render_blocks(item.children)
            items.append(
                f"<li>{self.render_tokens(item.tokens)}{nested}</li>"
            )
        return f'<{tag} style="margin:2px 0 2px 16px;">{"".join(items)}</{tag}>'

    def visit_quote(self, block: QuoteBlock) -> str:
        return (
            '<div style="margin:4px 0 4px 0; padding-left:8px; '
            'border-left:3px solid #D0D7DE; color:#57606A;">'
            f"{self.render_blocks(block.children)}</div>"
        )

    def visit_plantuml(self, block: PlantUmlBlock) -> str:
        if block.path:
            return (
                '<div style="margin:6px 0 6px 0; text-align:center;">'
                f"{_image_html(block.path, 'PlantUML diagram', 'max-width:100%;')}</div>"
            )
        source = html.escape(block.text)
        note = html.escape(block.note or "PlantUML renderer unavailable")
        return (
            '<div style="margin:4px 0 4px 0; padding:4px; '
            'background-color:#FFF8E6; border:1px solid #FFE0B2;">'
            f"<div><b>PlantUML diagram not rendered</b>: {note}</div>"
            f"<pre><code>{source}</code></pre></div>"
        )

    def _table_cell(self, tokens: list[InlineToken] | None, text: str, tag: str) -> str:
        if tokens is not None:
            content = self.render_tokens(tokens)
        else:
            content = html.escape(text).replace("\n", "<br>")
        return f"<{tag}>{content}</{tag}>"

    def visit_table(self, block: TableBlock) -> str:
        header = "".join(
            self._table_cell(
                block.header_tokens[index] if index < len(block.header_tokens) else None,
                cell,
                "th",
            )
            for index, cell in enumerate(block.header)
        )
        rows = "".join(
            "<tr>"
            + "".join(
                self._table_cell(
                    (
                        block.row_tokens[row_index][column]
                        if row_index < len(block.row_tokens)
                        and column < len(block.row_tokens[row_index])
                        else None
                    ),
                    cell,
                    "td",
                )
                for column, cell in enumerate(row)
            )
            + "</tr>"
            for row_index, row in enumerate(block.rows)
        )
        return (
            '<table border="1" cellpadding="3" cellspacing="0" '
            f'style="margin:4px 0 4px 0;"><tr>{header}</tr>{rows}</table>'
        )

    def visit_horizontal_rule(self, block: HorizontalRuleBlock) -> str:
        return '<hr style="border:0; border-top:1px solid #D0D7DE;">'


class PlainRenderer:
    """Render Markdown nodes to text for the CLI and PDF headings."""

    def render_blocks(self, blocks: list[Block]) -> str:
        lines: list[str] = []
        for block in blocks:
            rendered = block.accept(self)
            if rendered:
                lines.extend(rendered.splitlines())
        return "\n".join(line for line in lines if line.strip())

    def render_tokens(self, tokens: list[InlineToken]) -> str:
        return "".join(token.accept(self) for token in tokens)

    def visit_inline(self, token: InlineToken) -> str:
        return token.text

    def visit_text(self, token: TextToken) -> str:
        return token.text

    def visit_code(self, node) -> str:
        return node.text

    def visit_emphasis(self, token: EmphasisToken) -> str:
        return self.render_tokens(list(token.children))

    def visit_link(self, token: LinkToken) -> str:
        return self.render_tokens(list(token.children)) or token.text

    def visit_image(self, token: ImageToken) -> str:
        return token.text or "image"

    def visit_math(self, node) -> str:
        return node.text

    def visit_block(self, block: Block) -> str:
        return self.render_blocks([block])

    def visit_paragraph(self, block: ParagraphBlock) -> str:
        return self.render_tokens(block.tokens)

    visit_heading = visit_paragraph

    def visit_list(self, block: ListBlock) -> str:
        lines: list[str] = []
        for index, item in enumerate(block.items, start=1):
            marker = f"{index}." if block.ordered else "-"
            lines.append(f"{marker} {self.render_tokens(item.tokens)}")
            nested = self.render_blocks(item.children)
            if nested:
                lines.extend(nested.splitlines())
        return "\n".join(lines)

    def visit_quote(self, block: QuoteBlock) -> str:
        rendered = self.render_blocks(block.children)
        return "\n".join("> " + line for line in rendered.splitlines())

    def visit_plantuml(self, block: PlantUmlBlock) -> str:
        return "[PlantUML diagram]"

    def _table_cell(self, tokens: list[InlineToken] | None, text: str) -> str:
        rendered = self.render_tokens(tokens) if tokens is not None else text
        return " ".join(rendered.splitlines())

    def visit_table(self, block: TableBlock) -> str:
        lines = [
            " | ".join(
                self._table_cell(
                    block.header_tokens[index]
                    if index < len(block.header_tokens)
                    else None,
                    cell,
                )
                for index, cell in enumerate(block.header)
            )
        ]
        for row_index, row in enumerate(block.rows):
            tokens_for_row = (
                block.row_tokens[row_index]
                if row_index < len(block.row_tokens)
                else [None] * len(row)
            )
            lines.append(
                " | ".join(
                    self._table_cell(tokens, cell)
                    for tokens, cell in zip(tokens_for_row, row)
                )
            )
        return "\n".join(lines)

    def visit_horizontal_rule(self, block: HorizontalRuleBlock) -> str:
        return "---"


_HTML = HtmlRenderer()
_PLAIN = PlainRenderer()


def tokens_to_html(tokens: list[InlineToken]) -> str:
    return _HTML.render_tokens(tokens)


def tokens_to_plain(tokens: list[InlineToken]) -> str:
    return _PLAIN.render_tokens(tokens)


def blocks_to_html(blocks: list[Block]) -> str:
    return _HTML.render_blocks(blocks)


def blocks_to_plain(blocks: list[Block]) -> str:
    return _PLAIN.render_blocks(blocks)
