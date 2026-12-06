"""A small dependency-free PDF writer used for babyreqs exports.

The writer supports the standard PDF fonts, embedded PNG images (math and
PlantUML diagrams), internal/external link annotations and an outline, without
requiring a third-party PDF package.

The implementation is split across :mod:`pdf_text`, :mod:`pdf_title`,
:mod:`pdf_image` and :mod:`pdf_document`; this module exposes the public
requirement-document builder and keeps the historical import surface.
"""

from __future__ import annotations

from datetime import datetime

from .common import STATUS_CHOICES, status_colour_spec
from .markdown import markdown_to_plain
from .model import as_requirement
from .pdf_document import (
    PDF_MARGIN,
    PDF_PAGE_HEIGHT,
    PDF_PAGE_WIDTH,
    _PdfDocument,
)
from .pdf_image import StyledRun, load_png
from .pdf_text import (
    _pdf_colour,
    _pdf_escape,
    _pdf_estimate_width,
    _pdf_safe_text,
    _pdf_wrap_text,
)
from .pdf_title import (
    _load_title_metadata,
    _title_page_content,
    load_title_metadata,
    merge_title_metadata,
)


def build_requirements_pdf(
    document: _PdfDocument,
    rows: list,
    parent_links: set[tuple[str, str]],
    repo_path: str,
) -> None:
    """Build a printable requirements document from in-memory rows."""

    rows = [as_requirement(row) for row in rows]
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
        status = row.status.lower()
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
            row.id.lower(),
            row.id,
        ),
    )
    for index, row in enumerate(ordered_rows):
        if index:
            document.add_spacer(10)
        values = row.values
        req_id = row.id or "(no id)"
        title = row.title or "(Untitled)"
        colour_spec = status_colour_spec(row.status)
        document.add_heading(
            f"{req_id} - {markdown_to_plain(title)}",
            colour=colour_spec["tree"],
            anchor=req_id,
            add_to_toc=True,
        )
        document.add_field(
            "Status",
            row.status or "Draft",
            value_colour=colour_spec["status_fg"],
            no_wrap=True,
        )
        if row.reference:
            document.add_field("Reference", row.reference)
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

