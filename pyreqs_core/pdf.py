"""A small dependency-free PDF writer used for pyreqs exports.

The writer supports the standard PDF fonts, embedded PNG images (math and
PlantUML diagrams), internal/external link annotations and an outline, without
requiring a third-party PDF package.
"""

from __future__ import annotations

import copy
import os
import re
import struct
import zlib
from datetime import datetime
from dataclasses import dataclass, field

import yaml

from .common import STATUS_CHOICES, TITLE_FILE_NAMES, status_colour_spec
from .markdown import Block, InlineToken, markdown_to_plain, parse_markdown

PDF_PAGE_WIDTH = 612.0
PDF_PAGE_HEIGHT = 792.0
PDF_MARGIN = 54.0

_FONT_KEYS = {
    "F1": "Helvetica",
    "F2": "Helvetica-Bold",
    "F3": "Helvetica-Oblique",
    "F4": "Helvetica-BoldOblique",
    "F5": "Courier",
    "F6": "Courier-Bold",
}
_FONT_OBJECTS = {
    "F1": 3,
    "F2": 4,
    "F3": 5,
    "F4": 6,
    "F5": 7,
    "F6": 8,
}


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


_TITLE_KEYS = {"title", "document title", "project title", "name"}
_SUBTITLE_KEYS = {"subtitle", "sub title", "document subtitle"}
_CONTAINER_KEYS = {"fields", "details", "metadata"}


def _title_label(key: str) -> str:
    words = str(key).replace("_", " ").replace("-", " ").split()
    return " ".join(word[:1].upper() + word[1:] for word in words) or str(key)


def _format_title_value(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, dict):
        return "\n".join(
            f"{_title_label(key)}: {_format_title_value(child)}"
            for key, child in value.items()
            if _format_title_value(child)
        )
    if isinstance(value, (list, tuple, set)):
        return "\n".join(
            text for item in value if (text := _format_title_value(item))
        )
    return markdown_to_plain(str(value).strip())


def _flatten_title_metadata(data: object, prefix: str = "") -> list[tuple[str, object]]:
    items: list[tuple[str, object]] = []
    if not isinstance(data, dict):
        return [(prefix, data)] if prefix else []
    for key, value in data.items():
        label = str(key).strip()
        if not label:
            continue
        child_prefix = f"{prefix} {label}" if prefix else label
        if not prefix and label.lower() in _CONTAINER_KEYS:
            if isinstance(value, dict):
                items.extend(_flatten_title_metadata(value))
            elif isinstance(value, (list, tuple)):
                for entry in value:
                    if not isinstance(entry, dict):
                        items.append((label, entry))
                        continue
                    entry_label = entry.get("label") or entry.get("name") or entry.get("key")
                    if entry_label is not None and "value" in entry:
                        items.append((str(entry_label), entry["value"]))
                    else:
                        items.extend(_flatten_title_metadata(entry))
            else:
                items.append((label, value))
        elif isinstance(value, dict):
            items.extend(_flatten_title_metadata(value, child_prefix))
        else:
            items.append((child_prefix, value))
    return items


def _flatten_title_metadata_with_paths(
    data: object, prefix: str = "", path: tuple = ()
) -> list[tuple[str, object, tuple]]:
    """Like :func:`_flatten_title_metadata` but keep the source path."""

    items: list[tuple[str, object, tuple]] = []
    if not isinstance(data, dict):
        if prefix:
            items.append((prefix, data, path))
        return items
    for key, value in data.items():
        label = str(key).strip()
        if not label:
            continue
        child_prefix = f"{prefix} {label}" if prefix else label
        key_path = path + (key,)
        if not prefix and label.lower() in _CONTAINER_KEYS:
            if isinstance(value, dict):
                items.extend(_flatten_title_metadata_with_paths(value, "", key_path))
            elif isinstance(value, (list, tuple)):
                for index, entry in enumerate(value):
                    entry_path = key_path + (index,)
                    if not isinstance(entry, dict):
                        items.append((label, entry, entry_path))
                        continue
                    entry_label = entry.get("label") or entry.get("name") or entry.get("key")
                    if entry_label is not None and "value" in entry:
                        items.append((str(entry_label), entry["value"], entry_path + ("value",)))
                    else:
                        items.extend(_flatten_title_metadata_with_paths(entry, "", entry_path))
            else:
                items.append((label, value, key_path))
        elif isinstance(value, dict):
            items.extend(_flatten_title_metadata_with_paths(value, child_prefix, key_path))
        else:
            items.append((child_prefix, value, key_path))
    return items


def _set_title_path(metadata: dict, path: tuple, value: object) -> None:
    current: object = metadata
    for key in path[:-1]:
        current = current[key]  # type: ignore[index]
    current[path[-1]] = value  # type: ignore[index]


def _delete_title_path(metadata: dict, path: tuple) -> None:
    current: object = metadata
    for key in path[:-1]:
        current = current[key]  # type: ignore[index]
    last = path[-1]
    if isinstance(current, dict):
        current.pop(last, None)
    elif isinstance(current, list) and isinstance(last, int) and 0 <= last < len(current):
        # Mark list entries for pruning rather than removing them so later
        # indices in the same list stay valid.
        current[last] = None


def _prune_title_metadata(data: object) -> object:
    if isinstance(data, dict):
        cleaned: dict = {}
        for key, value in data.items():
            value = _prune_title_metadata(value)
            if value is None:
                continue
            if isinstance(value, str) and not value.strip():
                continue
            cleaned[key] = value
        return cleaned
    if isinstance(data, list):
        cleaned_list: list = []
        for value in data:
            value = _prune_title_metadata(value)
            if value is None:
                continue
            if isinstance(value, str) and not value.strip():
                continue
            cleaned_list.append(value)
        return cleaned_list
    return data


def _normalized_title_label(label: str) -> str:
    return " ".join(label.replace("_", " ").replace("-", " ").lower().split())


def merge_title_metadata(
    original: object,
    title: str,
    subtitle: str,
    fields: list[tuple[str, str]] | dict[str, str],
) -> dict:
    """Apply edited title-page values without flattening the original layout.

    Existing top-level keys and nested containers keep their shape; only the
    values the dialog exposes are changed, and removed fields are deleted from
    their original locations.
    """

    metadata: dict = copy.deepcopy(original) if isinstance(original, dict) else {}
    flattened = _flatten_title_metadata_with_paths(metadata)
    by_label: dict[str, tuple] = {}
    title_paths: set[tuple] = set()
    subtitle_paths: set[tuple] = set()
    for label, _value, path in flattened:
        by_label.setdefault(label, path)
        normalized = _normalized_title_label(label)
        if not title_paths and normalized in _TITLE_KEYS:
            title_paths.add(path)
        elif not subtitle_paths and normalized in _SUBTITLE_KEYS:
            subtitle_paths.add(path)

    field_items = fields.items() if isinstance(fields, dict) else fields
    desired = {label: value for label, value in field_items if label.strip()}

    special_paths = title_paths | subtitle_paths
    for label, path in by_label.items():
        if path in special_paths:
            continue
        if label not in desired:
            _delete_title_path(metadata, path)

    def assign(text: str, paths: set[tuple], default_key: str) -> None:
        text = (text or "").strip()
        if text:
            if paths:
                _set_title_path(metadata, next(iter(paths)), text)
            else:
                metadata[default_key] = text
        else:
            for path in paths:
                _delete_title_path(metadata, path)

    assign(title, title_paths, "title")
    assign(subtitle, subtitle_paths, "subtitle")

    def add_field(label: str, value: str) -> None:
        for key, container in metadata.items():
            if str(key).lower() in _CONTAINER_KEYS and isinstance(container, dict):
                container[label] = value
                return
        metadata[label] = value

    for label, value in desired.items():
        value = value.strip()
        if not value:
            continue
        path = by_label.get(label)
        if path is not None and path not in special_paths:
            try:
                _set_title_path(metadata, path, value)
                continue
            except (KeyError, IndexError, TypeError):
                pass
        add_field(label, value)

    return _prune_title_metadata(metadata)  # type: ignore[return-value]


def _title_page_content(metadata: object) -> tuple[str, str, list[tuple[str, str]]]:
    title = ""
    subtitle = ""
    fields: list[tuple[str, str]] = []
    for label, value in _flatten_title_metadata(metadata):
        text = _format_title_value(value)
        if not text:
            continue
        normalized = " ".join(label.replace("_", " ").replace("-", " ").lower().split())
        if not title and normalized in _TITLE_KEYS:
            title = text
        elif not subtitle and normalized in _SUBTITLE_KEYS:
            subtitle = text
        else:
            fields.append((label, text))
    return title, subtitle, fields


def load_title_metadata(repo_path: str) -> dict:
    """Read optional title-page fields from ``title.yaml`` in a repository."""

    if not os.path.isdir(repo_path):
        return {}
    for filename in sorted(os.listdir(repo_path)):
        if filename.lower() not in TITLE_FILE_NAMES:
            continue
        path = os.path.join(repo_path, filename)
        if not os.path.isfile(path):
            continue
        try:
            with open(path, encoding="utf-8") as handle:
                data = yaml.safe_load(handle)
        except (OSError, UnicodeError, yaml.YAMLError):
            continue
        if isinstance(data, dict):
            return data
        if isinstance(data, list):
            fields: dict = {}
            for entry in data:
                if not isinstance(entry, dict):
                    continue
                label = entry.get("label") or entry.get("name") or entry.get("key")
                if label is not None and "value" in entry:
                    fields[str(label)] = entry["value"]
                else:
                    fields.update(entry)
            return fields
        if data is not None:
            return {"title": data}
    return {}


_load_title_metadata = load_title_metadata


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


@dataclass
class StyledRun:
    text: str
    font: str = "F1"
    colour: str | None = None
    url: str = ""
    size_scale: float = 1.0
    image_path: str = ""
    anchor: str = ""


@dataclass
class PngImage:
    width: int
    height: int
    color_space: str
    pixels: bytes
    alpha: bytes | None = None

    @property
    def aspect(self) -> float:
        return self.width / max(1, self.height)


_PNG_CACHE: dict[str, PngImage] = {}


def _png_unfilter(raw: bytes, width: int, height: int, bpp: int) -> bytes:
    stride = width * bpp
    output = bytearray()
    previous = bytearray(stride)
    position = 0
    for _ in range(height):
        filter_type = raw[position]
        position += 1
        scanline = bytearray(raw[position : position + stride])
        position += stride
        for index in range(stride):
            left = scanline[index - bpp] if index >= bpp else 0
            up = previous[index]
            upper_left = previous[index - bpp] if index >= bpp else 0
            if filter_type == 1:
                scanline[index] = (scanline[index] + left) & 0xFF
            elif filter_type == 2:
                scanline[index] = (scanline[index] + up) & 0xFF
            elif filter_type == 3:
                scanline[index] = (scanline[index] + ((left + up) // 2)) & 0xFF
            elif filter_type == 4:
                estimate = left + up - upper_left
                distances = (
                    abs(estimate - left),
                    abs(estimate - up),
                    abs(estimate - upper_left),
                )
                predictor = (left, up, upper_left)[distances.index(min(distances))]
                scanline[index] = (scanline[index] + predictor) & 0xFF
            elif filter_type != 0:
                raise ValueError(f"unsupported PNG filter {filter_type}")
        output.extend(scanline)
        previous = scanline
    return bytes(output)


def load_png(path: str) -> PngImage:
    """Load an 8-bit, non-interlaced PNG into PDF-ready byte streams."""

    cached = _PNG_CACHE.get(path)
    if cached:
        return cached
    with open(path, "rb") as handle:
        data = handle.read()
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("not a PNG image")

    position = 8
    width = height = bit_depth = colour_type = interlace = 0
    idat = bytearray()
    palette = b""
    transparency = b""
    while position + 8 <= len(data):
        length = struct.unpack(">I", data[position : position + 4])[0]
        chunk_type = data[position + 4 : position + 8]
        chunk_data = data[position + 8 : position + 8 + length]
        position += 12 + length
        if chunk_type == b"IHDR":
            width, height, bit_depth, colour_type, _, _, interlace = struct.unpack(
                ">IIBBBBB", chunk_data
            )
        elif chunk_type == b"IDAT":
            idat.extend(chunk_data)
        elif chunk_type == b"PLTE":
            palette = chunk_data
        elif chunk_type == b"tRNS":
            transparency = chunk_data
        elif chunk_type == b"IEND":
            break

    if bit_depth != 8 or interlace != 0:
        raise ValueError("only 8-bit non-interlaced PNG images are supported")
    bpp = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}.get(colour_type)
    if bpp is None:
        raise ValueError(f"unsupported PNG colour type {colour_type}")
    raw = _png_unfilter(zlib.decompress(bytes(idat)), width, height, bpp)

    pixels = bytearray()
    alpha = bytearray()
    if colour_type == 2:
        pixels = bytearray(raw)
    elif colour_type == 6:
        for index in range(0, len(raw), 4):
            pixels.extend(raw[index : index + 3])
            alpha.append(raw[index + 3])
    elif colour_type == 0:
        pixels = bytearray(raw)
        if len(transparency) >= 2:
            transparent_value = transparency[1]
            alpha = bytearray(0 if value == transparent_value else 255 for value in raw)
    elif colour_type == 4:
        for index in range(0, len(raw), 2):
            pixels.append(raw[index])
            alpha.append(raw[index + 1])
    elif colour_type == 3:
        for index in raw:
            offset = index * 3
            pixels.extend(palette[offset : offset + 3])
            alpha.append(transparency[index] if index < len(transparency) else 255)

    color_space = "DeviceGray" if colour_type in (0, 4) else "DeviceRGB"
    image = PngImage(
        width=width,
        height=height,
        color_space=color_space,
        pixels=zlib.compress(bytes(pixels)),
        alpha=zlib.compress(bytes(alpha)) if alpha else None,
    )
    _PNG_CACHE[path] = image
    return image


def _tokens_to_runs(tokens: list[InlineToken], size: float, colour: str | None) -> list[StyledRun]:
    runs: list[StyledRun] = []

    def visit(items: list[InlineToken], font: str, colour_override: str | None) -> None:
        for token in items:
            if token.kind == "text":
                runs.append(StyledRun(token.text, font, colour_override))
            elif token.kind == "code":
                runs.append(StyledRun(token.text, "F5", colour_override, size_scale=0.92))
            elif token.kind in ("strong", "em", "strike"):
                child_font = "F4" if font in ("F1", "F2", "F3", "F4") and token.kind == "strong" else font
                if token.kind == "em":
                    child_font = "F3" if font in ("F1", "F2") else "F4"
                visit(getattr(token, "children", ()) or [], child_font, colour_override)
            elif token.kind == "link":
                children = list(getattr(token, "children", ()) or [])
                start = len(runs)
                visit(children, font, colour_override)
                kind, target = _pdf_link_target(token.href)
                for run in runs[start:]:
                    if kind == "url":
                        run.url = target
                    elif kind == "anchor":
                        run.anchor = target
            elif token.kind in ("math", "image") and token.path:
                runs.append(StyledRun("", font, colour_override, size_scale=0.95, image_path=token.path))
            elif token.kind in ("math", "image"):
                runs.append(StyledRun(token.text or "image", font, colour_override))

    visit(tokens, "F1", colour)
    return runs


def _wrap_runs(runs: list[StyledRun], max_width: float, size: float, no_wrap: bool = False) -> list[list[StyledRun]]:
    lines: list[list[StyledRun]] = []
    current: list[StyledRun] = []
    current_width = 0.0

    if no_wrap:
        # Treat the entire run sequence as a single line, bypassing width checking and word splitting
        return [runs]

    for run in runs:
        pieces: list[tuple[float, str]] = []
        if run.image_path:
            try:
                image_width = size * run.size_scale * 1.15 * load_png(run.image_path).aspect
            except (OSError, ValueError, zlib.error):
                image_width = size
            pieces.append((image_width, ""))
        else:
            for piece in re.findall(r"\S+\s*|\s+", run.text) or [""]:
                if _pdf_estimate_width(piece, size * run.size_scale, font=run.font) <= max_width:
                    pieces.append(
                        (
                            _pdf_estimate_width(piece, size * run.size_scale, font=run.font),
                            piece,
                        )
                    )
                    continue
                body = piece.rstrip()
                tail = piece[len(body) :]
                chunks = _split_long_word(
                    body, max_width, size * run.size_scale, font=run.font
                )
                chunks[-1] += tail
                for chunk in chunks:
                    pieces.append(
                        (
                            _pdf_estimate_width(chunk, size * run.size_scale, font=run.font),
                            chunk,
                        )
                    )

        for piece_width, piece in pieces:
            if current and current_width + piece_width > max_width:
                lines.append(current)
                current = []
                current_width = 0.0
                if not run.image_path:
                    piece = piece.lstrip()
                    piece_width = _pdf_estimate_width(piece, size * run.size_scale, font=run.font)
            if piece == "" and not run.image_path:
                continue
            current.append(
                StyledRun(
                    piece,
                    run.font,
                    run.colour,
                    run.url,
                    run.size_scale,
                    run.image_path,
                    run.anchor,
                )
            )
            current_width += piece_width

    if current:
        lines.append(current)
    return lines or [[]]


def _run_width(run: StyledRun, size: float) -> float:
    if run.image_path:
        try:
            return size * run.size_scale * 1.15 * load_png(run.image_path).aspect
        except (OSError, ValueError, zlib.error):
            return size
    return _pdf_estimate_width(run.text, size * run.size_scale, font=run.font)


class _PdfDocument:
    """Minimal PDF writer with text, images, links and an outline."""

    def __init__(self):
        self.pages: list[dict] = []
        self.current_page: dict = {"content": [], "images": set(), "annots": []}
        self.y = PDF_PAGE_HEIGHT - PDF_MARGIN
        self._images: list[PngImage] = []
        self._anchors: dict[str, int] = {}
        self._toc_entries: list[tuple[str, str]] = []
        self._has_title_page = False
        self._start_page()

    @property
    def _page_index(self) -> int:
        return len(self.pages)

    def _start_page(self) -> None:
        if self.current_page["content"]:
            self.pages.append(self.current_page)
        self.current_page = {"content": [], "images": set(), "annots": []}
        self.y = PDF_PAGE_HEIGHT - PDF_MARGIN
        self._draw("pyreqs - Requirements Document", PDF_MARGIN, self.y, 9, font="F2", colour="#707070")
        self.current_page["content"].append(
            "0.70 0.70 0.70 RG "
            f"{PDF_MARGIN:.2f} {self.y - 6:.2f} m "
            f"{PDF_PAGE_WIDTH - PDF_MARGIN:.2f} {self.y - 6:.2f} l S"
        )
        self.y -= 34

    def _ensure_space(self, height: float) -> None:
        if self.y - height < PDF_MARGIN:
            self._start_page()

    def _draw(
        self,
        text: str,
        x: float,
        y: float,
        size: float,
        font: str = "F1",
        colour: str | None = None,
    ) -> None:
        self.current_page["content"].append(
            f"{_pdf_colour(colour)} BT /{font} {size:.2f} Tf 1 0 0 1 "
            f"{x:.2f} {y:.2f} Tm ({_pdf_escape(text)}) Tj ET 0 0 0 rg"
        )

    def add_title(self, text: str) -> None:
        self._ensure_space(44)
        size = 18
        width = _pdf_estimate_width(text, size, font="F2")
        x = max(PDF_MARGIN, (PDF_PAGE_WIDTH - width) / 2)
        self._draw(text, x, self.y, size, font="F2")
        self.y -= 30

    def add_title_page(
        self,
        title: str,
        subtitle: str,
        fields: list[tuple[str, str]],
        footer_lines: list[str] | None = None,
    ) -> None:
        """Render a cover page and start the body on a fresh page."""

        self.current_page = {"content": [], "images": set(), "annots": []}
        self._has_title_page = True
        self.y = PDF_PAGE_HEIGHT - PDF_MARGIN - 120
        max_width = PDF_PAGE_WIDTH - 2 * PDF_MARGIN
        title = _pdf_safe_text(title).strip() or "Requirements Document"
        title_size = 26
        for line in _pdf_wrap_text(title, max_width, title_size, bold=True):
            width = _pdf_estimate_width(line, title_size, font="F2")
            self._draw(
                line,
                max(PDF_MARGIN, (PDF_PAGE_WIDTH - width) / 2),
                self.y,
                title_size,
                font="F2",
            )
            self.y -= title_size * 1.3
        if subtitle:
            self.y -= 4
            for line in _pdf_wrap_text(subtitle, max_width, 14):
                width = _pdf_estimate_width(line, 14, font="F3")
                self._draw(
                    line,
                    max(PDF_MARGIN, (PDF_PAGE_WIDTH - width) / 2),
                    self.y,
                    14,
                    font="F3",
                    colour="#444444",
                )
                self.y -= 14 * 1.35
        self.y -= 12
        self.current_page["content"].append(
            f"0.70 0.70 0.70 RG {PDF_MARGIN + 40:.2f} {self.y:.2f} m "
            f"{PDF_PAGE_WIDTH - PDF_MARGIN - 40:.2f} {self.y:.2f} l S"
        )
        self.y -= 24
        label_x = PDF_MARGIN + 40
        value_x = PDF_MARGIN + 190
        for label, value in fields:
            self._ensure_space(16)
            self._draw(f"{_title_label(label)}:", label_x, self.y, 10, font="F2")
            self._add_runs(
                [StyledRun(value, "F1")],
                10,
                value_x,
                PDF_PAGE_WIDTH - PDF_MARGIN,
            )
            self.y -= 4
        if footer_lines:
            self.y -= 12
            for line in footer_lines:
                self._add_runs(
                    [StyledRun(line, "F1", "#555555")],
                    9,
                    PDF_MARGIN + 40,
                    PDF_PAGE_WIDTH - PDF_MARGIN,
                )
                self.y -= 2
        self._start_page()

    def add_heading(
        self,
        text: str,
        colour: str | None = None,
        anchor: str | None = None,
        add_to_toc: bool = False,
    ) -> None:
        self._ensure_space(34)
        self.y -= 6
        self._draw(text, PDF_MARGIN, self.y, 13, font="F2", colour=colour)
        if anchor:
            self._anchors[anchor] = self._page_index
        if add_to_toc and anchor:
            self._toc_entries.append((text, anchor))
        self.y -= 22

    def add_paragraph(self, text: str, size: float = 10, gap_before: float = 0, colour: str | None = None) -> None:
        self.y -= gap_before
        self._add_runs([StyledRun(text, "F1", colour)], size, PDF_MARGIN, PDF_PAGE_WIDTH - 2 * PDF_MARGIN)

    def add_field(
        self,
        label: str,
        value: str,
        size: float = 10,
        value_colour: str | None = None,
        no_wrap: bool = False,
    ) -> None:
        prefix = f"{label}:"
        value_x = PDF_MARGIN + _pdf_estimate_width(f"{prefix} ", size, font="F2")
        max_right = PDF_PAGE_WIDTH - PDF_MARGIN
        self._ensure_space(size + 4)
        self._draw(prefix, PDF_MARGIN, self.y, size, font="F2")
        lines = value.splitlines() or [""]
        for line in lines:
            self._add_runs(
                [StyledRun(line, "F1", value_colour)],
                size,
                value_x,
                max_right,
                no_wrap=no_wrap,
            )

    def add_markdown_field(
        self,
        label: str,
        text: str,
        size: float = 10,
        value_colour: str | None = None,
    ) -> None:
        prefix = f"{label}:"
        value_x = PDF_MARGIN + _pdf_estimate_width(f"{prefix} ", size, font="F2")
        self._ensure_space(size + 4)
        self._draw(prefix, PDF_MARGIN, self.y, size, font="F2")
        self.add_markdown(text, size=size, colour=value_colour, indent=value_x - PDF_MARGIN, gap_before=0)

    def add_spacer(self, height: float = 8) -> None:
        self.y -= height

    def _add_runs(
        self,
        runs: list[StyledRun],
        size: float,
        x: float,
        max_right: float,
        first_line_indent: float = 0.0,
        no_wrap: bool = False,
    ) -> None:
        max_width = max_right - x
        for line_index, line in enumerate(_wrap_runs(runs, max_width, size, no_wrap=no_wrap)):
            self._ensure_space(size * 1.4)
            line_x = x + (first_line_indent if line_index == 0 else 0)
            line_width = max_right - line_x
            for run in line:
                font = run.font if run.font in _FONT_KEYS else "F1"
                run_size = size * run.size_scale
                width = _run_width(run, size)
                if run.image_path:
                    self._place_image(run.image_path, line_x, self.y + size * 0.2, run_size * 1.15)
                else:
                    self._draw(run.text, line_x, self.y, run_size, font=font, colour=run.colour)
                    if run.url:
                        self.add_external_link(
                            run.url, line_x, self.y - 2, line_x + width, self.y + run_size
                        )
                line_x += width
                if line_x > max_right - 2:
                    break
            self.y -= size * 1.4

    def add_markdown(
        self,
        text: str,
        size: float = 10,
        colour: str | None = None,
        indent: float = 0.0,
        gap_before: float = 0.0,
    ) -> None:
        self.y -= gap_before
        self._render_blocks(parse_markdown(text), size, colour, PDF_MARGIN + indent)

    def _render_blocks(
        self,
        blocks: list[Block],
        size: float,
        colour: str | None,
        x: float,
        depth: int = 0,
    ) -> None:
        max_right = PDF_PAGE_WIDTH - PDF_MARGIN
        for block in blocks:
            if block.kind in ("paragraph", "heading"):
                runs = _tokens_to_runs(block.tokens, size, colour)
                if block.kind == "heading":
                    runs = [StyledRun(run.text, "F2", run.colour, run.url, run.size_scale) for run in runs]
                    self.y -= 4
                self._add_runs(runs, size, x, max_right)
            elif block.kind == "list":
                for index, item in enumerate(block.items, start=1):
                    marker = f"{index}." if block.ordered else "-"
                    runs = [StyledRun(f"{marker} ", "F2", colour)] + _tokens_to_runs(item.tokens, size, colour)
                    self._add_runs(runs, size, x, max_right)
                    self._render_blocks(item.children, size, colour, x + 12, depth + 1)
            elif block.kind == "quote":
                self.y -= 2
                quote_colour = colour or "#57606A"
                self._render_blocks(block.children, size * 0.96, quote_colour, x + 12, depth + 1)
                self.y -= 2
            elif block.kind == "code":
                self.y -= 4
                for line in block.text.splitlines() or [""]:
                    self._ensure_space(size * 1.25)
                    self._draw(line, x + 4, self.y, size * 0.9, font="F5", colour="#333333")
                    self.y -= size * 1.25
                self.y -= 4
            elif block.kind == "math":
                if block.path:
                    self.add_image(block.path, max_width=max_right - x, center=(x == PDF_MARGIN))
                else:
                    self._add_runs([StyledRun(block.text, "F3", colour)], size, x, max_right)
            elif block.kind == "plantuml":
                if block.path:
                    self.add_image(block.path, max_width=max_right - x, center=True, max_height=360)
                else:
                    note = block.note or "PlantUML renderer unavailable"
                    self._add_runs(
                        [StyledRun(f"[PlantUML not rendered: {note}]", "F2", "#8C1D18")],
                        size * 0.9,
                        x,
                        max_right,
                    )
                    for line in block.text.splitlines():
                        self._add_runs([StyledRun(line, "F5", colour)], size * 0.8, x, max_right)
            elif block.kind == "table":
                self._render_table(block, size, colour, x, max_right)
            elif block.kind == "hr":
                self._ensure_space(10)
                self.current_page["content"].append(
                    f"0.80 0.80 0.80 RG {x:.2f} {self.y:.2f} m {max_right:.2f} {self.y:.2f} l S"
                )
                self.y -= 10

    def _render_table(self, block: Block, size: float, colour: str | None, x: float, max_right: float) -> None:
        columns = max(len(block.header), *(len(row) for row in block.rows)) if block.rows else len(block.header)
        if columns == 0:
            return
        available = max_right - x
        col_width = min(180.0, available / columns)
        rows = [block.header] + block.rows
        for row_index, row in enumerate(rows):
            lines = [
                _pdf_wrap_text(cell, col_width - 8, size * 0.9, bold=(row_index == 0))
                for cell in row
            ]
            height = max(len(cell_lines) for cell_lines in lines) * size * 1.25 + 4
            self._ensure_space(height + 4)
            row_y = self.y
            for column, cell_lines in enumerate(lines):
                cell_x = x + column * col_width
                for line_index, line in enumerate(cell_lines):
                    self._draw(
                        line,
                        cell_x + 4,
                        row_y - size * 1.1 * (line_index + 1),
                        size * 0.9,
                        font="F2" if row_index == 0 else "F1",
                        colour=colour,
                    )
            self.current_page["content"].append(
                f"0.80 0.80 0.80 RG {x:.2f} {row_y - height:.2f} m "
                f"{x + columns * col_width:.2f} {row_y - height:.2f} l S"
            )
            self.y -= height + 2
        self.y -= 6

    def _place_image(self, path: str, x: float, top: float, height: float) -> float:
        image = load_png(path)
        width = height * image.aspect
        index = len(self._images)
        self._images.append(image)
        self.current_page["images"].add(index)
        self.current_page["content"].append(
            f"q {width:.2f} 0 0 {height:.2f} {x:.2f} {top - height:.2f} cm /Im{index} Do Q"
        )
        return width

    def add_image(
        self,
        path: str,
        max_width: float | None = None,
        max_height: float = 220.0,
        center: bool = False,
    ) -> float:
        try:
            image = load_png(path)
        except (OSError, ValueError, zlib.error):
            self._add_runs(
                [StyledRun("[image unavailable]", "F3")], 9, PDF_MARGIN, PDF_PAGE_WIDTH - PDF_MARGIN
            )
            return 12.0

        limit_width = max_width or (PDF_PAGE_WIDTH - 2 * PDF_MARGIN)
        width = min(limit_width, image.width * 0.75)
        height = width / image.aspect
        if height > max_height:
            height = max_height
            width = height * image.aspect
        self._ensure_space(height + 6)
        x = (PDF_PAGE_WIDTH - width) / 2 if center else PDF_MARGIN
        self._place_image(path, x, self.y, height)
        self.y -= height + 6
        return height + 6

    def add_external_link(
        self,
        url: str,
        x1: float,
        y1: float,
        x2: float,
        y2: float,
    ) -> None:
        if not url:
            return
        rect = f"{x1:.2f} {y1:.2f} {x2:.2f} {y2:.2f}"
        self.current_page["annots"].append(
            f"<< /Type /Annot /Subtype /Link /Rect [{rect}] /Border [0 0 0] "
            f"/A << /Type /Action /S /URI /URI ({_pdf_escape(url)}) >> >>"
        )

    def add_toc_entry(self, title: str, anchor: str) -> None:
        self._toc_entries.append((title, anchor))

    def _build_toc_page(self) -> dict:
        page = {"content": [], "images": set(), "annots": []}
        y = PDF_PAGE_HEIGHT - PDF_MARGIN - 34
        page["content"].append(
            f"0.70 0.70 0.70 RG {PDF_MARGIN:.2f} {y + 6:.2f} m "
            f"{PDF_PAGE_WIDTH - PDF_MARGIN:.2f} {y + 6:.2f} l S"
        )
        y -= 20
        page["content"].append(
            f"0.15 0.15 0.15 rg BT /F2 18 Tf 1 0 0 1 {PDF_MARGIN:.2f} {y:.2f} Tm "
            f"(Contents) Tj ET 0 0 0 rg"
        )
        y -= 30
        for title, anchor in self._toc_entries:
            target = self._anchors.get(anchor)
            if target is None:
                continue
            # The contents page is inserted before the body; a title page, if
            # present, is already counted in the target page index.
            page_number = target + 2
            label = _pdf_safe_text(title)
            max_title_width = PDF_PAGE_WIDTH - 2 * PDF_MARGIN - 60
            while _pdf_estimate_width(label, 10) > max_title_width and len(label) > 4:
                label = label[:-2] + "…"
            page["content"].append(
                f"0.15 0.15 0.15 rg BT /F1 10 Tf 1 0 0 1 {PDF_MARGIN:.2f} {y:.2f} Tm "
                f"({_pdf_escape(label)}) Tj ET 0 0 0 rg"
            )
            number_x = PDF_PAGE_WIDTH - PDF_MARGIN - 36
            page["content"].append(
                f"BT /F1 10 Tf 1 0 0 1 {number_x:.2f} {y:.2f} Tm "
                f"({page_number}) Tj ET"
            )
            page["annots"].append(
                f"<< /Type /Annot /Subtype /Link /Rect [{PDF_MARGIN:.2f} {y - 3:.2f} "
                f"{PDF_PAGE_WIDTH - PDF_MARGIN:.2f} {y + 13:.2f}] /Border [0 0 0] "
                f"/Dest [%PAGE_TOKEN_{target}% 0 R /Fit] >>"
            )
            y -= 16
            if y < PDF_MARGIN + 20:
                break
        return page

    def save(self, path: str) -> None:
        pages = self.pages + ([self.current_page] if self.current_page["content"] else [])
        if self._toc_entries:
            toc_index = 1 if self._has_title_page else 0
            pages.insert(toc_index, self._build_toc_page())
        if not pages:
            pages = [{"content": [], "images": set(), "annots": []}]

        objects: dict[int, str] = {
            1: "<< /Type /Catalog /Pages 2 0 R >>",
            2: "",
        }
        for key, name in _FONT_KEYS.items():
            objects[_FONT_OBJECTS[key]] = (
                f"<< /Type /Font /Subtype /Type1 /BaseFont /{name} /Encoding /WinAnsiEncoding >>"
            )

        next_id = 9
        page_ids: list[int] = []
        content_ids: dict[int, int] = {}
        for index, page in enumerate(pages):
            content_id = next_id
            page_id = next_id + 1
            next_id += 2
            content_ids[index] = content_id
            page_ids.append(page_id)

        image_ids: dict[int, int] = {}
        smask_ids: dict[int, int] = {}
        for index, image in enumerate(self._images):
            image_ids[index] = next_id
            next_id += 1
            if image.alpha is not None:
                smask_ids[index] = next_id
                next_id += 1

        for index, image in enumerate(self._images):
            smask = f" /SMask {smask_ids[index]} 0 R" if index in smask_ids else ""
            objects[image_ids[index]] = (
                f"<< /Type /XObject /Subtype /Image /Width {image.width} /Height {image.height} "
                f"/ColorSpace /{image.color_space} /BitsPerComponent 8 /Filter /FlateDecode"
                f"{smask} /Length {len(image.pixels)} >>\nstream\n"
            ).encode("latin-1") + image.pixels + b"\nendstream"
            if index in smask_ids:
                objects[smask_ids[index]] = (
                    f"<< /Type /XObject /Subtype /Image /Width {image.width} /Height {image.height} "
                    f"/ColorSpace /DeviceGray /BitsPerComponent 8 /Filter /FlateDecode "
                    f"/Length {len(image.alpha or b'')} >>\nstream\n"
                ).encode("latin-1") + (image.alpha or b"") + b"\nendstream"

        outline_root_id: int | None = None
        usable_entries = [
            (title, self._anchors[anchor])
            for title, anchor in self._toc_entries
            if anchor in self._anchors
        ]
        if usable_entries:
            outline_root_id = next_id
            next_id += 1
            item_ids = [next_id + index for index in range(len(usable_entries))]
            next_id += len(usable_entries)
            objects[outline_root_id] = (
                f"<< /Type /Outlines /First {item_ids[0]} 0 R /Last {item_ids[-1]} 0 R "
                f"/Count {len(item_ids)} >>"
            )
            objects[1] = f"<< /Type /Catalog /Pages 2 0 R /Outlines {outline_root_id} 0 R >>"
            for index, (title, target) in enumerate(usable_entries):
                previous = f" /Prev {item_ids[index - 1]} 0 R" if index else ""
                following = f" /Next {item_ids[index + 1]} 0 R" if index + 1 < len(item_ids) else ""
                objects[item_ids[index]] = (
                    f"<< /Title ({_pdf_escape(title)}) /Parent {outline_root_id} 0 R"
                    f"{previous}{following} /Dest [%PAGE_TOKEN_{target}% 0 R /Fit] >>"
                )

        for index, page in enumerate(pages):
            content_text = "\n".join(page["content"])
            footer = f"Page {index + 1} of {len(pages)}"
            footer_x = PDF_PAGE_WIDTH - PDF_MARGIN - _pdf_estimate_width(footer, 8)
            content_text += (
                "\nBT /F1 8 Tf 1 0 0 1 "
                f"{PDF_MARGIN:.2f} 30 Tm (Generated by pyreqs) Tj ET"
                "\nBT /F1 8 Tf 1 0 0 1 "
                f"{footer_x:.2f} 30 Tm ({_pdf_escape(footer)}) Tj ET"
            )
            content_bytes = content_text.encode("cp1252", "replace")
            objects[content_ids[index]] = (
                f"<< /Length {len(content_bytes)} >>\nstream\n"
            ).encode("latin-1") + content_bytes + b"\nendstream"

            resources = " ".join(
                f"/{key} {_FONT_OBJECTS[key]} 0 R" for key in sorted(_FONT_OBJECTS)
            )
            xobjects = " ".join(
                f"/Im{image_index} {image_ids[image_index]} 0 R"
                for image_index in sorted(page["images"])
                if image_index in image_ids
            )
            resource_dict = f"<< /Font << {resources} >>"
            if xobjects:
                resource_dict += f" /XObject << {xobjects} >>"
            resource_dict += " >>"

            annotation_text = " ".join(page["annots"])
            for target, page_id in enumerate(page_ids):
                annotation_text = annotation_text.replace(f"%PAGE_TOKEN_{target}%", str(page_id))
            annotations = f" /Annots [{annotation_text}]" if annotation_text else ""
            objects[page_ids[index]] = (
                "<< /Type /Page /Parent 2 0 R "
                f"/MediaBox [0 0 {PDF_PAGE_WIDTH:.2f} {PDF_PAGE_HEIGHT:.2f}] "
                f"/Resources {resource_dict} /Contents {content_ids[index]} 0 R{annotations} >>"
            )

        kids = " ".join(f"{page_id} 0 R" for page_id in page_ids)
        objects[2] = f"<< /Type /Pages /Kids [{kids}] /Count {len(page_ids)} >>"

        output = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
        offsets: dict[int, int] = {}
        for object_id in sorted(objects):
            offsets[object_id] = len(output)
            value = objects[object_id]
            if isinstance(value, str):
                value = value.encode("cp1252", "replace")
            output.extend(f"{object_id} 0 obj\n".encode("ascii"))
            output.extend(value)
            output.extend(b"\nendobj\n")

        xref_offset = len(output)
        max_id = max(objects)
        output.extend(f"xref\n0 {max_id + 1}\n".encode("ascii"))
        output.extend(b"0000000000 65535 f \n")
        for object_id in range(1, max_id + 1):
            output.extend(f"{offsets[object_id]:010d} 00000 n \n".encode("ascii"))
        output.extend(
            f"trailer\n<< /Size {max_id + 1} /Root 1 0 R >>\n"
            f"startxref\n{xref_offset}\n%%EOF\n".encode("ascii")
        )

        with open(path, "wb") as handle:
            handle.write(output)


def build_requirements_pdf(
    document: _PdfDocument,
    rows: list[dict],
    parent_links: set[tuple[str, str]],
    repo_path: str,
) -> None:
    """Build a printable requirements document from in-memory rows."""

    parents_by_code: dict[str, list[str]] = {}
    children_by_code: dict[str, list[str]] = {}
    for child, parent in parent_links:
        parents_by_code.setdefault(child, []).append(parent)
        children_by_code.setdefault(parent, []).append(child)

    metadata = load_title_metadata(repo_path)
    title, subtitle, title_fields = _title_page_content(metadata)
    generated = datetime.now().strftime("%Y-%m-%d %H:%M")
    document.add_title_page(
        title or "Requirements Document",
        subtitle,
        title_fields,
        [
            f"Repository: {repo_path}",
            f"Generated: {generated}",
            f"Total requirements: {len(rows)}",
        ],
    )

    counts = {status: 0 for status in STATUS_CHOICES}
    for row in rows:
        status = row["values"].get("status", "").strip().lower()
        for choice in STATUS_CHOICES:
            if status == choice.lower():
                counts[choice] += 1
                break
    document.add_heading("Summary", anchor="summary", add_to_toc=True)
    document.add_paragraph(" | ".join(f"{name}: {count}" for name, count in counts.items()))

    document.add_heading("Requirements", anchor="requirements", add_to_toc=True)
    ordered_rows = sorted(
        rows,
        key=lambda row: (
            row["values"].get("id", "").lower(),
            row["values"].get("id", ""),
        ),
    )
    for index, row in enumerate(ordered_rows):
        if index:
            document.add_spacer(10)
        values = row["values"]
        req_id = values.get("id", "").strip() or "(no id)"
        title = values.get("title", "").strip() or "(Untitled)"
        colour_spec = status_colour_spec(values.get("status", ""))
        document.add_heading(
            f"{req_id} - {markdown_to_plain(title)}",
            colour=colour_spec["tree"],
            anchor=req_id,
            add_to_toc=True,
        )
        document.add_field(
            "Status",
            values.get("status", "").strip() or "Draft",
            value_colour=colour_spec["status_fg"],
            no_wrap=True,
        )
        if values.get("reference", "").strip():
            document.add_field("Reference", values["reference"].strip())
        parents = sorted(parents_by_code.get(req_id, []), key=str.lower)
        document.add_field(
            "Parents",
            "\n".join(parents) if parents else "None",
        )
        children = sorted(children_by_code.get(req_id, []), key=str.lower)
        document.add_field(
            "Children",
            "\n".join(children) if children else "None",
        )
        for label in ("rationale", "notes"):
            value = values.get(label, "").strip()
            if value:
                document.add_markdown_field(label.capitalize(), value, value_colour=colour_spec["status_fg"])

        known = {"id", "title", "reference", "status", "rationale", "notes"}
        for key, value in values.items():
            if key in known or not str(value).strip():
                continue
            document.add_field(key.replace("_", " ").title(), str(value).strip())


_build_requirements_pdf = build_requirements_pdf
