"""Markdown parsing/rendering without third-party GUI dependencies.

The renderer intentionally emits the small HTML subset understood by
``wx.html.HtmlWindow``.  The same parsed representation is reused by the PDF
exporter and by the plain-text conversion used in the CLI.
"""

from __future__ import annotations

import hashlib
import io
import os
import re
import shutil
import subprocess
import tempfile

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
    ListItem,
    MathBlock,
    MathToken,
    ParagraphBlock,
    PlantUmlBlock,
    QuoteBlock,
    TableBlock,
    TextToken,
)
from .markdown_renderers import (
    blocks_to_html as _blocks_to_html,
    blocks_to_plain as _blocks_to_plain,
    tokens_to_html,
    tokens_to_plain,
)

try:  # optional: improves math rendering when available
    import matplotlib

    matplotlib.use("Agg")
    from matplotlib.mathtext import math_to_image as _math_to_image
except Exception:  # pragma: no cover - optional rendering dependency
    _math_to_image = None


_MATH_IMAGE_CACHE: dict[str, str] = {}
_PLANTUML_IMAGE_CACHE: dict[str, str] = {}


class RenderContext:
    """Own the image caches and markdown entry points for one rendering run."""

    def __init__(
        self,
        math_cache: dict[str, str] | None = None,
        plantuml_cache: dict[str, str] | None = None,
    ):
        self.math_cache = _MATH_IMAGE_CACHE if math_cache is None else math_cache
        self.plantuml_cache = (
            _PLANTUML_IMAGE_CACHE if plantuml_cache is None else plantuml_cache
        )

    def render_math(self, formula: str, display: bool) -> str | None:
        return render_math_image(formula, display, cache=self.math_cache)

    def render_plantuml(self, source: str) -> str | None:
        return render_plantuml_image(source, cache=self.plantuml_cache)

    def parse(self, text: str) -> list[Block]:
        return parse_markdown(text, context=self)

    def parse_inline(self, text: str) -> list[InlineToken]:
        return parse_inline(text, context=self)

    def html(self, text: str, fg_override: str | None = None) -> str:
        return render_markdown_html(text, fg_override, context=self)

    def plain(self, text: str) -> str:
        return markdown_to_plain(text, context=self)


DEFAULT_CONTEXT = RenderContext()

_INLINE_RE = re.compile(
    r"(?P<escape>\\[^\w\s])"
    r"|(?P<code>`[^`]+`)"
    r"|(?P<math>\$\$(?P<displayformula>.+?)\$\$|\$(?P<inlineformula>[^$\n]+?)\$)"
    r"|(?P<image>!\[(?P<imagetext>[^\]]*)\]\((?P<imageurl>[^)\s]+)[^)]*\))"
    r"|(?P<link>\[(?P<linktext>[^\]]+)\]\((?P<linkurl>[^)\s]+)[^)]*\))"
    r"|(?P<strong>\*\*(?P<strongtext>[^*]+)\*\*|__(?P<strongtext2>[^_]+)__)"
    r"|(?P<strike>~~(?P<striketext>[^~]+)~~)"
    r"|(?P<em>\*(?P<emtext>[^*\n]+)\*|_(?P<emtext2>[^_\n]+)_)",
    re.DOTALL,
)

_FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})\s*([^\s`]*)\s*$")
_HEADING_RE = re.compile(r"^\s*(#{1,6})\s+(.*)$")
_SETEXT_RE = re.compile(r"^\s*(=+|-+)\s*$")
_HR_RE = re.compile(r"^\s*([-*_])\s*(?:\1\s*){2,}$")
_UL_RE = re.compile(r"^(\s*)([-*+])\s+(.*)$")
_OL_RE = re.compile(r"^(\s*)(\d+)[.)]\s+(.*)$")
_TABLE_SEPARATOR_RE = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)+\|?\s*$")


def markdown_cache_dir() -> str:
    path = os.path.join(tempfile.gettempdir(), "babyreqs-md-cache")
    os.makedirs(path, exist_ok=True)
    return path


_markdown_cache_dir = markdown_cache_dir


def _safe_href(url: str) -> str:
    cleaned = (url or "").strip()
    if re.match(r"^(https?://|mailto:)", cleaned, re.IGNORECASE):
        return cleaned
    if cleaned.startswith(("/", "./", "../", "#")) or re.match(r"^[A-Za-z0-9._-]+$", cleaned):
        return cleaned
    return ""


def render_math_image(formula: str, display: bool, cache: dict[str, str] | None = None) -> str | None:
    if _math_to_image is None:
        return None
    expression = (formula or "").strip()
    if not expression:
        return None
    key = hashlib.sha1(f"{display}:{expression}".encode("utf-8")).hexdigest()
    cache = _MATH_IMAGE_CACHE if cache is None else cache
    cached = cache.get(key)
    if cached and os.path.isfile(cached):
        return cached
    path = os.path.join(markdown_cache_dir(), f"math_{key}.png")
    if not os.path.isfile(path):
        try:
            expr = expression if expression.startswith("$") else f"${expression}$"
            buffer = io.BytesIO()
            _math_to_image(expr, buffer, format="png", dpi=140, color="black")
            with open(path, "wb") as handle:
                handle.write(buffer.getvalue())
        except Exception:
            return None
    cache[key] = path
    return path


_render_math_image = render_math_image


def configured_plantuml_command() -> list[str] | None:
    """Find a *local* PlantUML renderer; never falls back to a web service."""

    jar = os.environ.get("BABYREQS_PLANTUML_JAR") or os.environ.get("PLANTUML_JAR")
    if jar and os.path.isfile(jar):
        java = shutil.which("java")
        if java:
            return [java, "-jar", jar]
    executable = shutil.which("plantuml")
    if executable:
        return [executable]
    for candidate in (
        os.path.expanduser("~/plantuml.jar"),
        os.path.expanduser("~/.local/share/plantuml/plantuml.jar"),
        "/usr/share/plantuml/plantuml.jar",
        "/usr/local/share/plantuml/plantuml.jar",
    ):
        if os.path.isfile(candidate) and shutil.which("java"):
            return [shutil.which("java"), "-jar", candidate]
    return None


_plantuml_command = configured_plantuml_command


def plantuml_available() -> bool:
    return configured_plantuml_command() is not None


_plantuml_available = plantuml_available


def plantuml_status() -> str:
    command = configured_plantuml_command()
    if command:
        return "Local PlantUML renderer: " + " ".join(command)

    jar = os.environ.get("BABYREQS_PLANTUML_JAR") or os.environ.get("PLANTUML_JAR")
    if jar and not os.path.isfile(jar):
        return f"No local PlantUML renderer found: configured jar does not exist: {jar}"
    if jar and shutil.which("java") is None:
        return f"No local PlantUML renderer found: java is not on PATH for jar: {jar}"
    return (
        "No local PlantUML renderer found. Install 'plantuml' on PATH, or set "
        "BABYREQS_PLANTUML_JAR / PLANTUML_JAR to a plantuml.jar file (Java required)."
    )


def render_plantuml_image(source: str, cache: dict[str, str] | None = None) -> str | None:
    """Render a PlantUML block locally via ``-pipe`` and cache the PNG."""

    command = configured_plantuml_command()
    if not command:
        return None
    key = hashlib.sha256(
        ("|".join(command) + "\n" + (source or "")).encode("utf-8")
    ).hexdigest()[:24]
    cache = _PLANTUML_IMAGE_CACHE if cache is None else cache
    cached = cache.get(key)
    if cached and os.path.isfile(cached):
        return cached

    path = os.path.join(markdown_cache_dir(), f"plantuml_{key}.png")
    if not os.path.isfile(path):
        try:
            timeout = float(os.environ.get("BABYREQS_PLANTUML_TIMEOUT", "60"))
            result = subprocess.run(
                [*command, "-pipe", "-charset", "UTF-8", "-tpng"],
                input=(source or "").encode("utf-8"),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                check=False,
                timeout=timeout,
            )
            if result.returncode != 0 or not result.stdout.startswith(b"\x89PNG\r\n\x1a\n"):
                return None
            with open(path, "wb") as handle:
                handle.write(result.stdout)
        except (OSError, subprocess.SubprocessError, ValueError):
            return None
    cache[key] = path
    return path


_render_plantuml_image = render_plantuml_image


def parse_inline(text: str, context: "RenderContext | None" = None) -> list[InlineToken]:
    """Parse inline Markdown into tokens, recursively for emphasis."""

    source = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    context = context or DEFAULT_CONTEXT
    tokens: list[InlineToken] = []
    position = 0

    def append_text(value: str) -> None:
        if not value:
            return
        if tokens and isinstance(tokens[-1], TextToken):
            previous = tokens[-1]
            tokens[-1] = TextToken(previous.text + value)
        else:
            tokens.append(TextToken(value))

    while position < len(source):
        match = _INLINE_RE.search(source, position)
        if not match:
            append_text(source[position:])
            break
        append_text(source[position : match.start()])

        if match.group("escape") is not None:
            append_text(match.group("escape")[1])
        elif match.group("code") is not None:
            tokens.append(CodeToken(match.group("code")[1:-1]))
        elif match.group("math") is not None:
            formula = match.group("displayformula") or match.group("inlineformula") or ""
            display = match.group("displayformula") is not None
            tokens.append(
                MathToken(
                    text=formula.strip(),
                    path=context.render_math(formula, display) or "",
                )
            )
        elif match.group("image") is not None:
            tokens.append(
                ImageToken(
                    text=match.group("imagetext") or "",
                    href=_safe_href(match.group("imageurl") or ""),
                    path=(match.group("imageurl") or "").strip(),
                )
            )
        elif match.group("link") is not None:
            tokens.append(
                LinkToken(
                    href=_safe_href(match.group("linkurl") or ""),
                    children=tuple(parse_inline(match.group("linktext"), context)),
                )
            )
        elif match.group("strong") is not None:
            inner = match.group("strongtext") or match.group("strongtext2") or ""
            tokens.append(
                EmphasisToken(
                    kind="strong", children=tuple(parse_inline(inner, context))
                )
            )
        elif match.group("strike") is not None:
            inner = match.group("striketext") or ""
            tokens.append(
                EmphasisToken(
                    kind="strike", children=tuple(parse_inline(inner, context))
                )
            )
        elif match.group("em") is not None:
            inner = match.group("emtext") or match.group("emtext2") or ""
            tokens.append(
                EmphasisToken(
                    kind="em", children=tuple(parse_inline(inner, context))
                )
            )
        position = match.end()

    return tokens


def _inline_children(token: InlineToken) -> list[InlineToken]:
    return list(token.children)


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def _list_match(line: str):
    unordered = _UL_RE.match(line)
    if unordered:
        return len(unordered.group(1)), False, unordered.group(3)
    ordered = _OL_RE.match(line)
    if ordered:
        return len(ordered.group(1)), True, ordered.group(3)
    return None


def _parse_list(lines: list[str], start: int, match, context=None) -> tuple[Block, int]:
    base_indent, ordered, _ = match
    block = ListBlock(ordered=ordered)
    index = start

    while index < len(lines):
        current = _list_match(lines[index])
        if not current or current[0] != base_indent or current[1] != ordered:
            break
        item_text = current[2]
        index += 1
        continuation: list[str] = []
        while index < len(lines):
            line = lines[index]
            next_match = _list_match(line)
            if next_match and next_match[0] == base_indent and next_match[1] == ordered:
                break
            if not line.strip():
                lookahead = index + 1
                while lookahead < len(lines) and not lines[lookahead].strip():
                    lookahead += 1
                if lookahead >= len(lines) or (
                    _list_match(lines[lookahead])
                    and _list_match(lines[lookahead])[0] <= base_indent
                ):
                    break
                continuation.append("")
                index += 1
                continue
            if _indent(line) > base_indent or (_list_match(line) and not next_match):
                continuation.append(line[min(len(line), base_indent + 2) :])
                index += 1
                continue
            break
        children = parse_markdown("\n".join(continuation), context) if continuation else []
        block.items.append(
            ListItem(tokens=parse_inline(item_text, context), children=children)
        )

    return block, index


def _ends_with_unescaped_pipe(text: str) -> bool:
    if not text.endswith("|"):
        return False
    backslashes = 0
    for char in reversed(text[:-1]):
        if char != "\\":
            break
        backslashes += 1
    return backslashes % 2 == 0


def _split_table_row(line: str) -> list[str]:
    """Split a table row, keeping escaped pipes and pipes inside code spans."""

    stripped = line.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if _ends_with_unescaped_pipe(stripped):
        stripped = stripped[:-1]

    cells: list[str] = []
    current: list[str] = []
    code_delimiter = ""
    index = 0
    while index < len(stripped):
        char = stripped[index]
        if char == "\\" and index + 1 < len(stripped):
            # Keep the escape for parse_inline, which turns it into a literal.
            current.append(char)
            current.append(stripped[index + 1])
            index += 2
            continue
        if char == "`":
            end = index
            while end < len(stripped) and stripped[end] == "`":
                end += 1
            delimiter = stripped[index:end]
            if code_delimiter and delimiter == code_delimiter:
                code_delimiter = ""
            elif not code_delimiter:
                code_delimiter = delimiter
            current.append(delimiter)
            index = end
            continue
        if char == "|" and not code_delimiter:
            cells.append("".join(current).strip())
            current = []
            index += 1
            continue
        current.append(char)
        index += 1
    cells.append("".join(current).strip())
    return cells


def parse_markdown(text: str, context: "RenderContext | None" = None) -> list[Block]:
    """Parse Markdown into blocks used by HTML, plain text and PDF output."""

    context = context or DEFAULT_CONTEXT
    raw = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    lines = raw.split("\n")
    blocks: list[Block] = []
    index = 0

    while index < len(lines):
        line = lines[index]
        if not line.strip():
            index += 1
            continue

        fence = _FENCE_RE.match(line)
        if fence:
            marker = fence.group(1)[0]
            info = (fence.group(2) or "").lower()
            index += 1
            body: list[str] = []
            while index < len(lines):
                closing = lines[index].strip()
                if closing.startswith(marker * 3):
                    index += 1
                    break
                body.append(lines[index])
                index += 1
            content = "\n".join(body)
            if info.startswith("plantuml") or content.lstrip().lower().startswith("@startuml"):
                path = context.render_plantuml(content)
                blocks.append(
                    PlantUmlBlock(
                        text=content,
                        path=path or "",
                        note="" if path else plantuml_status(),
                    )
                )
            else:
                blocks.append(CodeBlock(text=content, level=info))
            continue

        heading = _HEADING_RE.match(line)
        if heading:
            blocks.append(
                HeadingBlock(
                    level=len(heading.group(1)),
                    tokens=parse_inline(heading.group(2), context),
                )
            )
            index += 1
            continue

        display_math_start = re.match(r"^\s*\$\$(.+?)\$\$\s*$", line)
        if display_math_start:
            formula = display_math_start.group(1).strip()
            blocks.append(
                MathBlock(
                    text=formula,
                    tokens=parse_inline(formula, context),
                    path=context.render_math(formula, True) or "",
                )
            )
            index += 1
            continue
        if line.strip().startswith("$$") and not line.strip().endswith("$$"):
            formula_lines = [line.strip()[2:]]
            index += 1
            while index < len(lines) and not lines[index].strip().endswith("$$"):
                formula_lines.append(lines[index].strip())
                index += 1
            if index < len(lines):
                formula_lines.append(lines[index].strip()[:-2])
                index += 1
            formula = "\n".join(formula_lines).strip()
            blocks.append(
                MathBlock(
                    text=formula,
                    tokens=parse_inline(formula, context),
                    path=context.render_math(formula, True) or "",
                )
            )
            continue

        if _HR_RE.match(line):
            blocks.append(HorizontalRuleBlock())
            index += 1
            continue

        if line.lstrip().startswith(">"):
            quote_lines: list[str] = []
            while index < len(lines) and lines[index].lstrip().startswith(">"):
                quote_lines.append(re.sub(r"^\s*>\s?", "", lines[index]))
                index += 1
            blocks.append(
                QuoteBlock(children=parse_markdown("\n".join(quote_lines), context))
            )
            continue

        list_match = _list_match(line)
        if list_match:
            block, index = _parse_list(lines, index, list_match, context)
            blocks.append(block)
            continue

        if (
            "|" in line
            and index + 1 < len(lines)
            and _TABLE_SEPARATOR_RE.match(lines[index + 1])
        ):
            header = _split_table_row(line)
            index += 2
            rows: list[list[str]] = []
            while index < len(lines) and lines[index].strip() and "|" in lines[index]:
                rows.append(_split_table_row(lines[index]))
                index += 1
            blocks.append(
                TableBlock(
                    header=header,
                    rows=rows,
                    header_tokens=[parse_inline(cell, context) for cell in header],
                    row_tokens=[
                        [parse_inline(cell, context) for cell in row] for row in rows
                    ],
                )
            )
            continue

        setext = _SETEXT_RE.match(lines[index + 1]) if index + 1 < len(lines) else None
        if setext and line.strip():
            level = 1 if "=" in setext.group(1) else 2
            blocks.append(
                HeadingBlock(level=level, tokens=parse_inline(line.strip(), context))
            )
            index += 2
            continue

        paragraph = [line]
        index += 1
        while index < len(lines):
            next_line = lines[index]
            if (
                not next_line.strip()
                or _FENCE_RE.match(next_line)
                or _HEADING_RE.match(next_line)
                or _HR_RE.match(next_line)
                or _list_match(next_line)
                or next_line.lstrip().startswith(">")
                or next_line.strip().startswith("$$")
                or (
                    "|" in next_line
                    and index + 1 < len(lines)
                    and _TABLE_SEPARATOR_RE.match(lines[index + 1])
                )
                or (
                    index + 1 < len(lines)
                    and _SETEXT_RE.match(lines[index + 1])
                    and next_line.strip()
                )
            ):
                break
            paragraph.append(next_line)
            index += 1
        blocks.append(
            ParagraphBlock(tokens=parse_inline("\n".join(paragraph), context))
        )

    return blocks


_parse_markdown = parse_markdown


def render_markdown_html(
    text: str, fg_override: str | None = None, context: RenderContext | None = None
) -> str:
    fg = fg_override or "#1F2328"
    body = _blocks_to_html(parse_markdown(text, context))
    if not body:
        return ""
    return (
        f'<div style="color:{fg}; font-family:Sans Serif; font-size:10pt;">'
        f"{body}</div>"
    )


_render_markdown_html = render_markdown_html


def markdown_to_plain(text: str, context: RenderContext | None = None) -> str:
    return _blocks_to_plain(parse_markdown(text, context)).strip()


_markdown_to_plain = markdown_to_plain
