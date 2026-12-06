"""Low-level PDF text helpers: escaping, colour and line wrapping."""

from __future__ import annotations

import re


def _pdf_safe_text(text: str) -> str:
    """Convert text to characters supported by PDF's WinAnsiEncoding."""

    return (text or "").encode("cp1252", "replace").decode("cp1252")


def _pdf_escape(text: str) -> str:
    return (
        _pdf_safe_text(text)
        .replace("\\", "\\\\")
        .replace("(", "\\(")
        .replace(")", "\\)")
    )


def _pdf_link_target(href: str) -> tuple[str, str]:
    """Classify Markdown hrefs as PDF URIs, internal anchors, or plain text."""

    cleaned = (href or "").strip()
    if re.match(r"^(https?://|mailto:)", cleaned, re.IGNORECASE):
        return "url", cleaned
    if cleaned.startswith("#") and len(cleaned) > 1:
        return "anchor", cleaned[1:]
    return "", ""


def _pdf_colour(hex_value: str | None) -> str:
    if not hex_value:
        return "0 0 0 rg"
    value = (hex_value or "").lstrip("#")
    if len(value) != 6:
        return "0 0 0 rg"
    red = int(value[0:2], 16) / 255.0
    green = int(value[2:4], 16) / 255.0
    blue = int(value[4:6], 16) / 255.0
    return f"{red:.3f} {green:.3f} {blue:.3f} rg"

# Helvetica advance widths (1/1000 em) for printable ASCII, in code point order.
_HELVETICA_WIDTHS = (
    278, 278, 355, 556, 556, 889, 667, 222, 333, 333,
    389, 584, 278, 333, 278, 278, 556, 556, 556, 556,
    556, 556, 556, 556, 556, 556, 278, 278, 584, 584,
    584, 556, 1015, 667, 667, 722, 722, 667, 611, 778,
    722, 278, 500, 667, 556, 833, 722, 778, 667, 778,
    722, 667, 611, 722, 667, 944, 667, 667, 611, 278,
    278, 278, 469, 556, 222, 556, 556, 500, 556, 556,
    278, 556, 556, 222, 222, 500, 222, 833, 556, 556,
    556, 556, 333, 500, 278, 556, 500, 722, 500, 500,
    500, 334, 260, 334, 584,
)
_HELVETICA_BOLD_WIDTHS = (
    278, 333, 474, 556, 556, 889, 722, 278, 333, 333,
    389, 584, 278, 333, 278, 278, 556, 556, 556, 556,
    556, 556, 556, 556, 556, 556, 333, 333, 584, 584,
    584, 611, 975, 722, 722, 722, 722, 667, 611, 778,
    722, 278, 556, 722, 611, 833, 722, 778, 667, 778,
    722, 667, 611, 722, 667, 944, 667, 667, 611, 333,
    278, 333, 584, 556, 278, 556, 611, 556, 611, 556,
    333, 611, 611, 278, 278, 556, 278, 889, 611, 611,
    611, 611, 389, 556, 333, 611, 556, 778, 556, 556,
    500, 389, 280, 389, 584,
)


def _pdf_estimate_width(text: str, font_size: float, bold: bool = False, font: str = "F1") -> float:
    if font in ("F5", "F6"):
        return len(text) * font_size * 0.6
    table = _HELVETICA_BOLD_WIDTHS if bold or font in ("F2", "F4") else _HELVETICA_WIDTHS
    total = 0.0
    for char in text or "":
        code = ord(char)
        if 32 <= code <= 126:
            total += table[code - 32]
        elif char in "iljtfr.,:;'!|()[]{} ":
            total += 300
        elif char in "MW@%":
            total += 860
        elif char.isupper():
            total += 660
        elif char.isdigit():
            total += 560
        else:
            total += 520
    return total * font_size / 1000.0


def _split_long_word(
    word: str, max_width: float, font_size: float, bold: bool = False, font: str = "F1"
) -> list[str]:
    """Break a token wider than the available width into printable chunks."""

    chunks: list[str] = []
    current = ""
    for char in word:
        candidate = current + char
        if current and _pdf_estimate_width(candidate, font_size, bold, font) > max_width:
            chunks.append(current)
            current = char
        else:
            current = candidate
    if current:
        chunks.append(current)
    return chunks or [word]


def _pdf_wrap_text(text: str, max_width: float, font_size: float, bold: bool = False) -> list[str]:
    words = re.split(r"\s+", (text or "").strip())
    if not words:
        return [""]
    lines: list[str] = []
    current = ""
    for word in words:
        if _pdf_estimate_width(word, font_size, bold) > max_width:
            if current:
                lines.append(current)
                current = ""
            chunks = _split_long_word(word, max_width, font_size, bold)
            lines.extend(chunks[:-1])
            current = chunks[-1]
            continue
        candidate = word if not current else f"{current} {word}"
        if not current or _pdf_estimate_width(candidate, font_size, bold) <= max_width:
            current = candidate
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines

