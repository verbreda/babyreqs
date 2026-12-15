"""The minimal in-memory PDF document writer."""

from __future__ import annotations

import zlib

from .markdown_model import (
    Block,
    CodeBlock,
    HeadingBlock,
    HorizontalRuleBlock,
    InlineToken,
    ListBlock,
    MathBlock,
    ParagraphBlock,
    PlantUmlBlock,
    QuoteBlock,
    TableBlock,
)
from .markdown import parse_markdown
from .pdf_image import (
    PngImage,
    StyledRun,
    _run_width,
    _tokens_to_runs,
    _wrap_runs,
    load_png,
)
from .pdf_text import (
    _pdf_colour,
    _pdf_escape,
    _pdf_estimate_width,
    _pdf_safe_text,
    _pdf_wrap_text,
)
from .pdf_title import _title_label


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
        self._draw("babyreqs - Requirements Document", PDF_MARGIN, self.y, 9, font="F2", colour="#707070")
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
        _PdfBlockVisitor(self, size, colour, x, depth).render(blocks)

    def _render_table(self, block: TableBlock, size: float, colour: str | None, x: float, max_right: float) -> None:
        columns = max(len(block.header), *(len(row) for row in block.rows)) if block.rows else len(block.header)
        if columns == 0:
            return
        available = max_right - x
        col_width = min(180.0, available / columns)
        cell_size = size * 0.9
        header_tokens = block.header_tokens or [[] for _ in block.header]
        rows: list[tuple[list[str], list[list[InlineToken]], bool]] = [
            (block.header, header_tokens, True)
        ]
        for row_index, row in enumerate(block.rows):
            tokens = (
                block.row_tokens[row_index]
                if row_index < len(block.row_tokens)
                else [[] for _ in row]
            )
            rows.append((row, tokens, False))

        for cells, tokens_for_row, is_header in rows:
            base_font = "F2" if is_header else "F1"
            lines = []
            for column, cell in enumerate(cells):
                tokens = (
                    tokens_for_row[column]
                    if column < len(tokens_for_row)
                    else []
                )
                if tokens:
                    runs = _tokens_to_runs(tokens, cell_size, colour, base_font=base_font)
                else:
                    runs = [StyledRun(cell, base_font, colour)]
                lines.append(_wrap_runs(runs, col_width - 8, cell_size))
            height = max(len(cell_lines) for cell_lines in lines) * cell_size * 1.25 + 4
            self._ensure_space(height + 4)
            row_y = self.y
            for column, cell_lines in enumerate(lines):
                cell_x = x + column * col_width
                for line_index, runs in enumerate(cell_lines):
                    run_x = cell_x + 4
                    run_y = row_y - cell_size * 1.1 * (line_index + 1)
                    for run in runs:
                        font = run.font if run.font in _FONT_KEYS else "F1"
                        run_size = cell_size * run.size_scale
                        width = _run_width(run, cell_size)
                        if run.image_path:
                            self._place_image(
                                run.image_path, run_x, run_y + run_size * 0.2, run_size * 1.15
                            )
                        else:
                            self._draw(run.text, run_x, run_y, run_size, font=font, colour=run.colour)
                            if run.url:
                                self.add_external_link(
                                    run.url, run_x, run_y - 2, run_x + width, run_y + run_size
                                )
                        run_x += width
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
                f"{PDF_MARGIN:.2f} 30 Tm (Generated by babyreqs) Tj ET"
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


class _PdfBlockVisitor:
    """Render block nodes into an existing PDF document."""

    def __init__(self, document: _PdfDocument, size: float, colour: str | None, x: float, depth: int = 0):
        self.document = document
        self.size = size
        self.colour = colour
        self.x = x
        self.depth = depth
        self.max_right = PDF_PAGE_WIDTH - PDF_MARGIN

    def render(self, blocks: list[Block]) -> None:
        for block in blocks:
            block.accept(self)

    def visit_block(self, block: Block) -> None:
        return None

    def visit_paragraph(self, block: ParagraphBlock) -> None:
        runs = _tokens_to_runs(block.tokens, self.size, self.colour)
        self.document._add_runs(runs, self.size, self.x, self.max_right)

    def visit_heading(self, block: HeadingBlock) -> None:
        runs = _tokens_to_runs(block.tokens, self.size, self.colour)
        runs = [
            StyledRun(run.text, "F2", run.colour, run.url, run.size_scale)
            for run in runs
        ]
        self.document.y -= 4
        self.document._add_runs(runs, self.size, self.x, self.max_right)

    def visit_list(self, block: ListBlock) -> None:
        for index, item in enumerate(block.items, start=1):
            marker = f"{index}." if block.ordered else "-"
            runs = [StyledRun(f"{marker} ", "F2", self.colour)] + _tokens_to_runs(
                item.tokens, self.size, self.colour
            )
            self.document._add_runs(runs, self.size, self.x, self.max_right)
            self.document._render_blocks(
                item.children,
                self.size,
                self.colour,
                self.x + 12,
                self.depth + 1,
            )

    def visit_quote(self, block: QuoteBlock) -> None:
        self.document.y -= 2
        quote_colour = self.colour or "#57606A"
        self.document._render_blocks(
            block.children, self.size * 0.96, quote_colour, self.x + 12, self.depth + 1
        )
        self.document.y -= 2

    def visit_code(self, block: CodeBlock) -> None:
        self.document.y -= 4
        for line in block.text.splitlines() or [""]:
            self.document._ensure_space(self.size * 1.25)
            self.document._draw(
                line,
                self.x + 4,
                self.document.y,
                self.size * 0.9,
                font="F5",
                colour="#333333",
            )
            self.document.y -= self.size * 1.25
        self.document.y -= 4

    def visit_math(self, block: MathBlock) -> None:
        if block.path:
            self.document.add_image(
                block.path,
                max_width=self.max_right - self.x,
                center=(self.x == PDF_MARGIN),
            )
        else:
            self.document._add_runs(
                [StyledRun(block.text, "F3", self.colour)],
                self.size,
                self.x,
                self.max_right,
            )

    def visit_plantuml(self, block: PlantUmlBlock) -> None:
        if block.path:
            self.document.add_image(
                block.path,
                max_width=self.max_right - self.x,
                center=True,
                max_height=360,
            )
            return
        note = block.note or "PlantUML renderer unavailable"
        self.document._add_runs(
            [StyledRun(f"[PlantUML not rendered: {note}]", "F2", "#8C1D18")],
            self.size * 0.9,
            self.x,
            self.max_right,
        )
        for line in block.text.splitlines():
            self.document._add_runs(
                [StyledRun(line, "F5", self.colour)],
                self.size * 0.8,
                self.x,
                self.max_right,
            )

    def visit_table(self, block: TableBlock) -> None:
        self.document._render_table(
            block, self.size, self.colour, self.x, self.max_right
        )

    def visit_horizontal_rule(self, block: HorizontalRuleBlock) -> None:
        self.document._ensure_space(10)
        self.document.current_page["content"].append(
            f"0.80 0.80 0.80 RG {self.x:.2f} {self.document.y:.2f} m "
            f"{self.max_right:.2f} {self.document.y:.2f} l S"
        )
        self.document.y -= 10


