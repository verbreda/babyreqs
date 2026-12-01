"""Markdown parsing/rendering without third-party GUI dependencies.

The renderer intentionally emits the small HTML subset understood by
``wx.html.HtmlWindow``.  The same parsed representation is reused by the PDF
exporter and by the plain-text conversion used in the CLI.
"""

from __future__ import annotations

import hashlib
import html
import io
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field

try:  # optional: improves math rendering when available
    import matplotlib

    matplotlib.use("Agg")
    from matplotlib.mathtext import math_to_image as _math_to_image
except Exception:  # pragma: no cover - optional rendering dependency
    _math_to_image = None


@dataclass(frozen=True)
class InlineToken:
    kind: str
    text: str = ""
    href: str = ""
    path: str = ""


@dataclass
class ListItem:
    tokens: list[InlineToken] = field(default_factory=list)
    children: list["Block"] = field(default_factory=list)


@dataclass
class Block:
    kind: str
    text: str = ""
    tokens: list[InlineToken] = field(default_factory=list)
    level: int = 0
    ordered: bool = False
    items: list[ListItem] = field(default_factory=list)
    children: list["Block"] = field(default_factory=list)
    header: list[str] = field(default_factory=list)
    rows: list[list[str]] = field(default_factory=list)
    path: str = ""
    note: str = ""


_MATH_IMAGE_CACHE: dict[str, str] = {}
_PLANTUML_IMAGE_CACHE: dict[str, str] = {}

_INLINE_RE = re.compile(
    r"(?P<code>`[^`]+`)"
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
    path = os.path.join(tempfile.gettempdir(), "pyreqs-md-cache")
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


def render_math_image(formula: str, display: bool) -> str | None:
    if _math_to_image is None:
        return None
    expression = (formula or "").strip()
    if not expression:
        return None
    key = hashlib.sha1(f"{display}:{expression}".encode("utf-8")).hexdigest()
    cached = _MATH_IMAGE_CACHE.get(key)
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
    _MATH_IMAGE_CACHE[key] = path
    return path


_render_math_image = render_math_image


def configured_plantuml_command() -> list[str] | None:
    """Find a *local* PlantUML renderer; never falls back to a web service."""

    jar = os.environ.get("PYREQS_PLANTUML_JAR") or os.environ.get("PLANTUML_JAR")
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

    jar = os.environ.get("PYREQS_PLANTUML_JAR") or os.environ.get("PLANTUML_JAR")
    if jar and not os.path.isfile(jar):
        return f"No local PlantUML renderer found: configured jar does not exist: {jar}"
    if jar and shutil.which("java") is None:
        return f"No local PlantUML renderer found: java is not on PATH for jar: {jar}"
    return (
        "No local PlantUML renderer found. Install 'plantuml' on PATH, or set "
        "PYREQS_PLANTUML_JAR / PLANTUML_JAR to a plantuml.jar file (Java required)."
    )


def render_plantuml_image(source: str) -> str | None:
    """Render a PlantUML block locally via ``-pipe`` and cache the PNG."""

    command = configured_plantuml_command()
    if not command:
        return None
    key = hashlib.sha256(
        ("|".join(command) + "\n" + (source or "")).encode("utf-8")
    ).hexdigest()[:24]
    cached = _PLANTUML_IMAGE_CACHE.get(key)
    if cached and os.path.isfile(cached):
        return cached

    path = os.path.join(markdown_cache_dir(), f"plantuml_{key}.png")
    if not os.path.isfile(path):
        try:
            timeout = float(os.environ.get("PYREQS_PLANTUML_TIMEOUT", "60"))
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
    _PLANTUML_IMAGE_CACHE[key] = path
    return path


_render_plantuml_image = render_plantuml_image


def parse_inline(text: str) -> list[InlineToken]:
    """Parse inline Markdown into tokens, recursively for emphasis."""

    source = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    tokens: list[InlineToken] = []
    position = 0

    def append_text(value: str) -> None:
        if not value:
            return
        if tokens and tokens[-1].kind == "text":
            previous = tokens[-1]
            tokens[-1] = InlineToken("text", previous.text + value)
        else:
            tokens.append(InlineToken("text", value))

    while position < len(source):
        match = _INLINE_RE.search(source, position)
        if not match:
            append_text(source[position:])
            break
        append_text(source[position : match.start()])

        if match.group("code") is not None:
            tokens.append(InlineToken("code", match.group("code")[1:-1]))
        elif match.group("math") is not None:
            formula = match.group("displayformula") or match.group("inlineformula") or ""
            display = match.group("displayformula") is not None
            tokens.append(
                InlineToken(
                    "math",
                    formula.strip(),
                    path=render_math_image(formula, display) or "",
                )
            )
        elif match.group("image") is not None:
            tokens.append(
                InlineToken(
                    "image",
                    match.group("imagetext") or "",
                    href=_safe_href(match.group("imageurl") or ""),
                    path=(match.group("imageurl") or "").strip(),
                )
            )
        elif match.group("link") is not None:
            tokens.append(
                _nested_link(
                    match.group("linktext"),
                    _safe_href(match.group("linkurl") or ""),
                )
            )
        elif match.group("strong") is not None:
            inner = match.group("strongtext") or match.group("strongtext2") or ""
            tokens.append(_nested("strong", inner))
        elif match.group("strike") is not None:
            inner = match.group("striketext") or ""
            tokens.append(_nested("strike", inner))
        elif match.group("em") is not None:
            inner = match.group("emtext") or match.group("emtext2") or ""
            tokens.append(_nested("em", inner))
        position = match.end()

    return tokens


# InlineToken is frozen; attach nested tokens via a lightweight subclass is
# awkward.  Use a separate token kind that stores nested tokens in ``text``.
@dataclass(frozen=True)
class _NestedToken(InlineToken):
    children: tuple[InlineToken, ...] = ()


def _nested(kind: str, inner: str) -> InlineToken:
    return _NestedToken(kind, "", "", "", tuple(parse_inline(inner)))  # type: ignore[call-arg]


def _nested_link(label: str, href: str) -> InlineToken:
    return _NestedToken("link", "", href, "", tuple(parse_inline(label)))  # type: ignore[call-arg]


def _inline_children(token: InlineToken) -> list[InlineToken]:
    children = getattr(token, "children", None)
    return list(children) if children else []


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


def _parse_list(lines: list[str], start: int, match) -> tuple[Block, int]:
    base_indent, ordered, _ = match
    block = Block(kind="list", ordered=ordered)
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
        children = parse_markdown("\n".join(continuation)) if continuation else []
        block.items.append(ListItem(tokens=parse_inline(item_text), children=children))

    return block, index


def _split_table_row(line: str) -> list[str]:
    stripped = line.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|"):
        stripped = stripped[:-1]
    return [cell.strip() for cell in stripped.split("|")]


def parse_markdown(text: str) -> list[Block]:
    """Parse Markdown into blocks used by HTML, plain text and PDF output."""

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
                path = render_plantuml_image(content)
                blocks.append(
                    Block(
                        kind="plantuml",
                        text=content,
                        path=path or "",
                        note="" if path else plantuml_status(),
                    )
                )
            else:
                blocks.append(Block(kind="code", text=content, level=info))
            continue

        heading = _HEADING_RE.match(line)
        if heading:
            blocks.append(
                Block(
                    kind="heading",
                    level=len(heading.group(1)),
                    tokens=parse_inline(heading.group(2)),
                )
            )
            index += 1
            continue

        display_math_start = re.match(r"^\s*\$\$(.+?)\$\$\s*$", line)
        if display_math_start:
            formula = display_math_start.group(1).strip()
            blocks.append(
                Block(
                    kind="math",
                    text=formula,
                    tokens=parse_inline(formula),
                    path=render_math_image(formula, True) or "",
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
                Block(
                    kind="math",
                    text=formula,
                    tokens=parse_inline(formula),
                    path=render_math_image(formula, True) or "",
                )
            )
            continue

        if _HR_RE.match(line):
            blocks.append(Block(kind="hr"))
            index += 1
            continue

        if line.lstrip().startswith(">"):
            quote_lines: list[str] = []
            while index < len(lines) and lines[index].lstrip().startswith(">"):
                quote_lines.append(re.sub(r"^\s*>\s?", "", lines[index]))
                index += 1
            blocks.append(Block(kind="quote", children=parse_markdown("\n".join(quote_lines))))
            continue

        list_match = _list_match(line)
        if list_match:
            block, index = _parse_list(lines, index, list_match)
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
            blocks.append(Block(kind="table", header=header, rows=rows))
            continue

        setext = _SETEXT_RE.match(lines[index + 1]) if index + 1 < len(lines) else None
        if setext and line.strip():
            level = 1 if "=" in setext.group(1) else 2
            blocks.append(Block(kind="heading", level=level, tokens=parse_inline(line.strip())))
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
        blocks.append(Block(kind="paragraph", tokens=parse_inline("\n".join(paragraph))))

    return blocks


_parse_markdown = parse_markdown


def _image_html(path: str, alt: str, style: str = "") -> str:
    source = _safe_src(path)
    if not source:
        return f"<code>{html.escape(alt)}</code>"
    style_attr = f' style="{html.escape(style, quote=True)}"' if style else ""
    return (
        f'<img src="{html.escape(source, quote=True)}" '
        f'alt="{html.escape(alt, quote=True)}"{style_attr}>'
    )


def tokens_to_html(tokens: list[InlineToken]) -> str:
    parts: list[str] = []
    for token in tokens:
        if token.kind == "text":
            parts.append(html.escape(token.text).replace("\n", "<br>"))
        elif token.kind == "code":
            parts.append(f"<code>{html.escape(token.text)}</code>")
        elif token.kind in ("strong", "em", "strike"):
            inner = tokens_to_html(_inline_children(token))
            if token.kind == "strong":
                parts.append(f"<b>{inner}</b>")
            elif token.kind == "em":
                parts.append(f"<i>{inner}</i>")
            else:
                parts.append(f'<span style="text-decoration:line-through;">{inner}</span>')
        elif token.kind == "link":
            label = tokens_to_html(_inline_children(token)) or html.escape(token.text)
            if token.href:
                parts.append(f'<a href="{html.escape(token.href, quote=True)}">{label}</a>')
            else:
                parts.append(label)
        elif token.kind == "image":
            parts.append(_image_html(token.path, token.text or "image", "max-width:100%;"))
        elif token.kind == "math":
            parts.append(_image_html(token.path, token.text or "formula", "vertical-align:middle;"))
    return "".join(parts)


def _blocks_to_html(blocks: list[Block]) -> str:
    output: list[str] = []
    for block in blocks:
        if block.kind == "paragraph":
            output.append(f'<div style="margin:2px 0 2px 0;">{tokens_to_html(block.tokens)}</div>')
        elif block.kind == "heading":
            size = max(10, 16 - (block.level - 1) * 2)
            output.append(
                f'<div style="font-size:{size}px; font-weight:bold; margin:4px 0 2px 0;">'
                f"{tokens_to_html(block.tokens)}</div>"
            )
        elif block.kind == "list":
            tag = "ol" if block.ordered else "ul"
            items = []
            for item in block.items:
                nested = _blocks_to_html(item.children)
                items.append(f"<li>{tokens_to_html(item.tokens)}{nested}</li>")
            output.append(f'<{tag} style="margin:2px 0 2px 16px;">{"".join(items)}</{tag}>')
        elif block.kind == "quote":
            output.append(
                '<div style="margin:4px 0 4px 0; padding-left:8px; '
                'border-left:3px solid #D0D7DE; color:#57606A;">'
                f"{_blocks_to_html(block.children)}</div>"
            )
        elif block.kind == "code":
            output.append(
                '<div style="margin:4px 0 4px 0; padding:4px; background-color:#F6F8FA; '
                'border:1px solid #D0D7DE;"><pre><code>'
                f"{html.escape(block.text)}</code></pre></div>"
            )
        elif block.kind == "math":
            if block.path:
                output.append(
                    '<div style="margin:4px 0 4px 0;">'
                    f"{_image_html(block.path, block.text or 'formula')}</div>"
                )
            else:
                output.append(f"<div><code>{html.escape(block.text)}</code></div>")
        elif block.kind == "plantuml":
            if block.path:
                output.append(
                    '<div style="margin:6px 0 6px 0; text-align:center;">'
                    f"{_image_html(block.path, 'PlantUML diagram', 'max-width:100%;')}</div>"
                )
            else:
                source = html.escape(block.text)
                note = html.escape(block.note or "PlantUML renderer unavailable")
                output.append(
                    '<div style="margin:4px 0 4px 0; padding:4px; '
                    'background-color:#FFF8E6; border:1px solid #FFE0B2;">'
                    f"<div><b>PlantUML diagram not rendered</b>: {note}</div>"
                    f"<pre><code>{source}</code></pre></div>"
                )
        elif block.kind == "table":
            header = "".join(f"<th>{html.escape(cell)}</th>" for cell in block.header)
            rows = "".join(
                "<tr>" + "".join(f"<td>{html.escape(cell)}</td>" for cell in row) + "</tr>"
                for row in block.rows
            )
            output.append(
                '<table border="1" cellpadding="3" cellspacing="0" '
                f'style="margin:4px 0 4px 0;"><tr>{header}</tr>{rows}</table>'
            )
        elif block.kind == "hr":
            output.append('<hr style="border:0; border-top:1px solid #D0D7DE;">')
    return "\n".join(output)


def render_markdown_html(text: str, fg_override: str | None = None) -> str:
    fg = fg_override or "#1F2328"
    body = _blocks_to_html(parse_markdown(text))
    if not body:
        return ""
    return (
        f'<div style="color:{fg}; font-family:Sans Serif; font-size:10pt;">'
        f"{body}</div>"
    )


_render_markdown_html = render_markdown_html


def tokens_to_plain(tokens: list[InlineToken]) -> str:
    parts: list[str] = []
    for token in tokens:
        if token.kind == "text":
            parts.append(token.text)
        elif token.kind == "code":
            parts.append(token.text)
        elif token.kind in ("strong", "em", "strike"):
            parts.append(tokens_to_plain(_inline_children(token)))
        elif token.kind == "link":
            parts.append(tokens_to_plain(_inline_children(token)) or token.text)
        elif token.kind == "image":
            parts.append(token.text or "image")
        elif token.kind == "math":
            parts.append(token.text)
    return "".join(parts)


def _blocks_to_plain(blocks: list[Block]) -> str:
    lines: list[str] = []
    for block in blocks:
        if block.kind in ("paragraph", "heading"):
            lines.append(tokens_to_plain(block.tokens))
        elif block.kind == "list":
            for index, item in enumerate(block.items, start=1):
                marker = f"{index}." if block.ordered else "-"
                lines.append(f"{marker} {tokens_to_plain(item.tokens)}")
                lines.extend(_blocks_to_plain(item.children).splitlines())
        elif block.kind == "quote":
            lines.extend("> " + line for line in _blocks_to_plain(block.children).splitlines())
        elif block.kind == "code":
            lines.extend(block.text.splitlines())
        elif block.kind == "math":
            lines.append(block.text)
        elif block.kind == "plantuml":
            lines.append("[PlantUML diagram]")
        elif block.kind == "table":
            lines.append(" | ".join(block.header))
            for row in block.rows:
                lines.append(" | ".join(row))
        elif block.kind == "hr":
            lines.append("---")
    return "\n".join(line for line in lines if line.strip())


def markdown_to_plain(text: str) -> str:
    return _blocks_to_plain(parse_markdown(text)).strip()


_markdown_to_plain = markdown_to_plain
