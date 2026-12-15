"""Styled text runs and PNG image loading for the PDF writer."""

from __future__ import annotations

import re
import struct
import zlib
from dataclasses import dataclass

from .markdown_model import (
    CodeToken,
    EmphasisToken,
    ImageToken,
    InlineToken,
    LinkToken,
    MathToken,
    TextToken,
)
from .pdf_text import _pdf_estimate_width, _pdf_link_target, _split_long_word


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


class _PdfRunVisitor:
    """Turn inline tokens into styled text runs for the PDF writer."""

    def __init__(self, size: float, colour: str | None, base_font: str = "F1"):
        self.size = size
        self.colour = colour
        self.runs: list[StyledRun] = []
        self._font = base_font
        self.base_font = base_font
        self._colour = colour

    def render(self, tokens: list[InlineToken]) -> list[StyledRun]:
        for token in tokens:
            token.accept(self)
        return self.runs

    def visit_inline(self, token: InlineToken) -> None:
        self.runs.append(StyledRun(token.text, self._font, self._colour))

    def visit_text(self, token: TextToken) -> None:
        self.runs.append(StyledRun(token.text, self._font, self._colour))

    def visit_code(self, token: CodeToken) -> None:
        self.runs.append(
            StyledRun(token.text, "F5", self._colour, size_scale=0.92)
        )

    def visit_emphasis(self, token: EmphasisToken) -> None:
        previous = self._font
        if token.kind == "strong":
            child_font = "F4" if previous in ("F1", "F2", "F3", "F4") else previous
        elif token.kind == "em":
            child_font = "F3" if previous in ("F1", "F2") else "F4"
        else:
            child_font = previous
        self._font = child_font
        try:
            for child in token.children:
                child.accept(self)
        finally:
            self._font = previous

    def visit_link(self, token: LinkToken) -> None:
        start = len(self.runs)
        for child in token.children:
            child.accept(self)
        kind, target = _pdf_link_target(token.href)
        for run in self.runs[start:]:
            if kind == "url":
                run.url = target
            elif kind == "anchor":
                run.anchor = target

    def visit_image(self, token: ImageToken) -> None:
        if token.path:
            self.runs.append(
                StyledRun(
                    "",
                    self._font,
                    self._colour,
                    size_scale=0.95,
                    image_path=token.path,
                )
            )
        else:
            self.runs.append(
                StyledRun(token.text or "image", self._font, self._colour)
            )

    def visit_math(self, token: MathToken) -> None:
        if token.path:
            self.runs.append(
                StyledRun(
                    "",
                    self._font,
                    self._colour,
                    size_scale=0.95,
                    image_path=token.path,
                )
            )
        else:
            self.runs.append(
                StyledRun(token.text or "image", self._font, self._colour)
            )


def _tokens_to_runs(
    tokens: list[InlineToken],
    size: float,
    colour: str | None,
    base_font: str = "F1",
) -> list[StyledRun]:
    return _PdfRunVisitor(size, colour, base_font=base_font).render(tokens)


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

