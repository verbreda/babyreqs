"""Polymorphic Markdown block and inline-token model.

Each node knows how to announce itself to a visitor.  HTML, plain-text and PDF
renderers live in separate modules and implement the corresponding ``visit_*``
methods, which keeps the model free of rendering details.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import ClassVar


class InlineToken:
    """Base class for inline content."""

    kind: ClassVar[str] = "token"
    text: ClassVar[str] = ""
    href: ClassVar[str] = ""
    path: ClassVar[str] = ""
    children: ClassVar[tuple["InlineToken", ...]] = ()

    def accept(self, visitor):
        return visitor.visit_inline(self)


@dataclass(frozen=True)
class TextToken(InlineToken):
    kind: ClassVar[str] = "text"
    text: str

    def accept(self, visitor):
        return visitor.visit_text(self)


@dataclass(frozen=True)
class CodeToken(InlineToken):
    kind: ClassVar[str] = "code"
    text: str

    def accept(self, visitor):
        return visitor.visit_code(self)


@dataclass(frozen=True)
class EmphasisToken(InlineToken):
    kind: str = "strong"
    children: tuple[InlineToken, ...] = ()
    text: str = ""

    def accept(self, visitor):
        return visitor.visit_emphasis(self)


@dataclass(frozen=True)
class LinkToken(InlineToken):
    kind: ClassVar[str] = "link"
    href: str = ""
    children: tuple[InlineToken, ...] = ()
    text: str = ""

    def accept(self, visitor):
        return visitor.visit_link(self)


@dataclass(frozen=True)
class ImageToken(InlineToken):
    kind: ClassVar[str] = "image"
    text: str = ""
    href: str = ""
    path: str = ""

    def accept(self, visitor):
        return visitor.visit_image(self)


@dataclass(frozen=True)
class MathToken(InlineToken):
    kind: ClassVar[str] = "math"
    text: str = ""
    path: str = ""

    def accept(self, visitor):
        return visitor.visit_math(self)


@dataclass
class ListItem:
    tokens: list[InlineToken] = field(default_factory=list)
    children: list["Block"] = field(default_factory=list)


class Block:
    """Base class for block-level content."""

    kind: ClassVar[str] = "block"

    def accept(self, visitor):
        return visitor.visit_block(self)


@dataclass
class ParagraphBlock(Block):
    kind: ClassVar[str] = "paragraph"
    tokens: list[InlineToken] = field(default_factory=list)

    def accept(self, visitor):
        return visitor.visit_paragraph(self)


@dataclass
class HeadingBlock(Block):
    kind: ClassVar[str] = "heading"
    tokens: list[InlineToken] = field(default_factory=list)
    level: int = 1

    def accept(self, visitor):
        return visitor.visit_heading(self)


@dataclass
class ListBlock(Block):
    kind: ClassVar[str] = "list"
    items: list[ListItem] = field(default_factory=list)
    ordered: bool = False

    def accept(self, visitor):
        return visitor.visit_list(self)


@dataclass
class QuoteBlock(Block):
    kind: ClassVar[str] = "quote"
    children: list[Block] = field(default_factory=list)

    def accept(self, visitor):
        return visitor.visit_quote(self)


@dataclass
class CodeBlock(Block):
    kind: ClassVar[str] = "code"
    text: str = ""
    level: str = ""

    def accept(self, visitor):
        return visitor.visit_code(self)


@dataclass
class MathBlock(Block):
    kind: ClassVar[str] = "math"
    text: str = ""
    tokens: list[InlineToken] = field(default_factory=list)
    path: str = ""

    def accept(self, visitor):
        return visitor.visit_math(self)


@dataclass
class PlantUmlBlock(Block):
    kind: ClassVar[str] = "plantuml"
    text: str = ""
    path: str = ""
    note: str = ""

    def accept(self, visitor):
        return visitor.visit_plantuml(self)


@dataclass
class TableBlock(Block):
    kind: ClassVar[str] = "table"
    header: list[str] = field(default_factory=list)
    rows: list[list[str]] = field(default_factory=list)
    # Parsed inline content for each cell.  Renderers prefer these over the raw
    # strings so formatting inside table cells works everywhere.
    header_tokens: list[list[InlineToken]] = field(default_factory=list)
    row_tokens: list[list[list[InlineToken]]] = field(default_factory=list)

    def accept(self, visitor):
        return visitor.visit_table(self)


@dataclass
class HorizontalRuleBlock(Block):
    kind: ClassVar[str] = "hr"

    def accept(self, visitor):
        return visitor.visit_horizontal_rule(self)
