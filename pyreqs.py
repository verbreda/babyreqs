#!/usr/bin/env python3
import csv
import os
import re
import subprocess
import sys
from datetime import datetime

import wx
import wx.grid as gridlib
import yaml


STATUS_CHOICES = ["Draft", "In Review", "Active", "Deferred", "Deleted"]

# High-contrast palettes: light values are for light backgrounds, dark values
# are for dark backgrounds. Each status has a subtle row tint, a stronger
# status-cell background/foreground pair, and a tree text colour.
STATUS_COLOURS = {
    "light": {
        "Draft": {
            "row": "#FFF8E6",
            "status_bg": "#FFE0B2",
            "status_fg": "#6D3B00",
            "tree": "#8A4B00",
        },
        "In Review": {
            "row": "#F6EFFF",
            "status_bg": "#E1D5F5",
            "status_fg": "#4A2570",
            "tree": "#6A3D9A",
        },
        "Active": {
            "row": "#EAF6EE",
            "status_bg": "#CDEBD5",
            "status_fg": "#14532D",
            "tree": "#1B7F3A",
        },
        "Deferred": {
            "row": "#FFF9DB",
            "status_bg": "#FFF0A8",
            "status_fg": "#6B5300",
            "tree": "#8A6D00",
        },
        "Deleted": {
            "row": "#FDECEA",
            "status_bg": "#F8D2CE",
            "status_fg": "#8C1D18",
            "tree": "#B3261E",
        },
        "Unknown": {
            "row": "#FFFFFF",
            "status_bg": "#EDEDED",
            "status_fg": "#333333",
            "tree": "#555555",
        },
    },
    "dark": {
        "Draft": {
            "row": "#342A17",
            "status_bg": "#5A3D12",
            "status_fg": "#FFD8A8",
            "tree": "#FFB74D",
        },
        "In Review": {
            "row": "#302343",
            "status_bg": "#4A3266",
            "status_fg": "#E8D3FF",
            "tree": "#CE93D8",
        },
        "Active": {
            "row": "#183323",
            "status_bg": "#1F5130",
            "status_fg": "#C8F0D2",
            "tree": "#81C784",
        },
        "Deferred": {
            "row": "#34300F",
            "status_bg": "#55501A",
            "status_fg": "#FFF0A8",
            "tree": "#FFD54F",
        },
        "Deleted": {
            "row": "#3A1F1D",
            "status_bg": "#5C2A26",
            "status_fg": "#FFD2CE",
            "tree": "#EF9A9A",
        },
        "Unknown": {
            "row": "#1E2022",
            "status_bg": "#33383C",
            "status_fg": "#E0E0E0",
            "tree": "#C8C8C8",
        },
    },
}


def _relative_luminance(colour: wx.Colour) -> float:
    channels = [colour.GetRed() / 255.0, colour.GetGreen() / 255.0, colour.GetBlue() / 255.0]
    linear = [
        value / 12.92 if value <= 0.03928 else ((value + 0.055) / 1.055) ** 2.4
        for value in channels
    ]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def _is_dark_theme() -> bool:
    try:
        background = wx.SystemSettings.GetColour(wx.SYS_COLOUR_WINDOW)
    except Exception:
        return False
    return _relative_luminance(background) < 0.35


def _status_colour_spec(status: str, dark: bool | None = None) -> dict[str, str]:
    theme = "dark" if (_is_dark_theme() if dark is None else dark) else "light"
    palette = STATUS_COLOURS[theme]
    normalized = next(
        (choice for choice in STATUS_CHOICES if choice.lower() == status.strip().lower()),
        "Unknown",
    )
    return palette[normalized]


def _as_wx_colour(hex_value: str) -> wx.Colour:
    return wx.Colour(
        int(hex_value[1:3], 16),
        int(hex_value[3:5], 16),
        int(hex_value[5:7], 16),
    )

# Illustrative requirements derived from topics in IEEE 802.1Q-2022.
# These are paraphrases for demo purposes, not normative standard text.
IEEE8021Q_SAMPLE_REQUIREMENTS = [
    ("REQ-001", "Bridge shall support VLAN-aware forwarding", "IEEE 802.1Q-2022, Clause 6", "Active", "Derived sample; not verbatim IEEE text."),
    ("REQ-002", "Tagged frames shall carry a 4-byte VLAN tag", "IEEE 802.1Q-2022, Clause 9", "Active", "Tag is inserted between source MAC address and EtherType."),
    ("REQ-003", "TPID shall identify the VLAN tag format", "IEEE 802.1Q-2022, 9.4", "Active", "C-tag TPID 0x8100; S-tag TPID 0x88A8."),
    ("REQ-004", "TCI shall encode PCP, DEI, and VID", "IEEE 802.1Q-2022, 9.6", "Active", "Three-bit PCP, one-bit DEI, twelve-bit VID."),
    ("REQ-005", "VID values 0 and 4095 shall be reserved", "IEEE 802.1Q-2022, 9.6", "Active", "VID 0 supports priority-only tags; 4095 is reserved."),
    ("REQ-006", "Ingress frames shall be classified into one VLAN", "IEEE 802.1Q-2022, VLAN classification", "Active", "Classification may use port or port-and-protocol rules."),
    ("REQ-007", "Untagged ingress frames shall use the port PVID", "IEEE 802.1Q-2022, PVID", "Active", "PVID supplies the VLAN assignment for untagged frames."),
    ("REQ-008", "Egress ports shall apply their VLAN membership", "IEEE 802.1Q-2022, egress rules", "In Review", "Frames are sent tagged or untagged per port configuration."),
    ("REQ-009", "Untagged egress frames shall use the port PVID", "IEEE 802.1Q-2022, egress rules", "In Review", "Tag removal must preserve correct VLAN context."),
    ("REQ-010", "FDB lookups shall use MAC address and VID", "IEEE 802.1Q-2022, filtering database", "Active", "VID is part of the lookup key to isolate VLANs."),
    ("REQ-011", "Unknown unicast shall flood only within its VLAN", "IEEE 802.1Q-2022, forwarding", "Draft", "Flooding must not cross VLAN boundaries."),
    ("REQ-012", "PCP shall map frames to priority levels", "IEEE 802.1Q-2022, PCP / 802.1p", "Active", "Three-bit class-of-service field."),
    ("REQ-013", "DEI shall indicate drop eligibility under congestion", "IEEE 802.1Q-2022, DEI", "In Review", "Used with PCP for congestion handling."),
    ("REQ-014", "Bridge shall support MVRP for VLAN registration", "IEEE 802.1Q-2022, MVRP", "Draft", "Dynamic declaration of VLAN membership on a link."),
    ("REQ-015", "Bridge shall support loop-free topology with MSTP", "IEEE 802.1Q-2022, MSTP", "Deferred", "Multiple spanning-tree instances over a bridged network."),
    ("REQ-016", "Provider ports shall support S-tag and C-tag stacking", "IEEE 802.1Q-2022, provider bridging", "Draft", "Outer service tag with inner customer tag."),
]

IEEE8021Q_SAMPLE_PARENT_LINKS = [
    ("REQ-002", "REQ-001"),
    ("REQ-003", "REQ-002"),
    ("REQ-004", "REQ-002"),
    ("REQ-005", "REQ-004"),
    ("REQ-012", "REQ-004"),
    ("REQ-013", "REQ-004"),
    ("REQ-006", "REQ-001"),
    ("REQ-007", "REQ-006"),
    ("REQ-008", "REQ-001"),
    ("REQ-009", "REQ-008"),
    ("REQ-010", "REQ-001"),
    ("REQ-011", "REQ-010"),
    ("REQ-014", "REQ-001"),
    ("REQ-015", "REQ-001"),
    ("REQ-016", "REQ-001"),
]

YAML_DELIMITER = "---"
REQUIREMENT_FILE_PREFIX = "REQ_"


def _run_git(repo_path: str, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", repo_path, *args],
        text=True,
        capture_output=True,
        check=False,
    )


def _git_error(result: subprocess.CompletedProcess[str]) -> str:
    return (result.stderr or result.stdout or "git command failed").strip()


def _requirement_filename(req_code: str) -> str:
    """Build a filename that always matches REQ_*.md."""
    sanitized = re.sub(r"[^A-Za-z0-9._-]+", "_", req_code.strip()).replace("-", "_").strip("._")
    if sanitized[:4].upper() == REQUIREMENT_FILE_PREFIX:
        stem = f"{REQUIREMENT_FILE_PREFIX}{sanitized[4:]}"
    elif (
        sanitized[:3].upper() == "REQ"
        and (len(sanitized) == 3 or sanitized[3].isdigit())
    ):
        stem = f"{REQUIREMENT_FILE_PREFIX}{sanitized[3:].lstrip('_')}"
    else:
        stem = f"{REQUIREMENT_FILE_PREFIX}{sanitized}" if sanitized else f"{REQUIREMENT_FILE_PREFIX}requirement"
    return f"{stem}.md"


def _is_requirement_filename(filename: str) -> bool:
    return filename.startswith(REQUIREMENT_FILE_PREFIX) and filename.endswith(".md")


def _stringify(value) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (list, tuple)):
        return ", ".join(_stringify(item) for item in value)
    return str(value)


def _split_front_matter(text: str) -> tuple[dict, str]:
    """Return (metadata, notes) from YAML-front-matter Markdown."""
    text = text.lstrip("\ufeff")
    if not text.startswith(YAML_DELIMITER):
        raise ValueError("missing YAML front matter")
    lines = text.splitlines()
    if lines[0].strip() != YAML_DELIMITER:
        raise ValueError("invalid YAML front matter opening delimiter")
    for index in range(1, len(lines)):
        if lines[index].strip() == YAML_DELIMITER:
            raw_meta = "\n".join(lines[1:index])
            notes = "\n".join(lines[index + 1 :]).strip()
            meta = yaml.safe_load(raw_meta) if raw_meta.strip() else {}
            if meta is None:
                meta = {}
            if not isinstance(meta, dict):
                raise ValueError("YAML front matter must be a mapping")
            return meta, notes
    raise ValueError("unterminated YAML front matter")


def _is_requirement_file(path: str) -> bool:
    """Return True only for Markdown files using the requirement front matter schema."""
    try:
        with open(path, "r", encoding="utf-8") as handle:
            meta, _ = _split_front_matter(handle.read())
    except (OSError, UnicodeError, yaml.YAMLError, ValueError):
        return False
    return "req_code" in meta


def _migrate_legacy_requirement_filenames(repo_path: str) -> None:
    """Rename REQ-001.md requirement files to REQ_001.md."""
    if not os.path.isdir(repo_path):
        return
    for filename in sorted(os.listdir(repo_path)):
        if not filename.startswith("REQ-") or not filename.endswith(".md"):
            continue
        source = os.path.join(repo_path, filename)
        if not os.path.isfile(source) or not _is_requirement_file(source):
            continue
        target_name = f"{REQUIREMENT_FILE_PREFIX}{filename[len('REQ-'):]}"
        target = os.path.join(repo_path, target_name)
        suffix = 1
        while os.path.exists(target):
            base, ext = os.path.splitext(target_name)
            target_name = f"{base}_{suffix}{ext}"
            target = os.path.join(repo_path, target_name)
            suffix += 1
        os.replace(source, target)


def _load_markdown_rows(repo_path: str) -> tuple[list[dict], set[tuple[str, str]], list[str]]:
    """Load requirements from Markdown files; return rows, parent links, and warnings."""
    rows: list[dict] = []
    parent_links: set[tuple[str, str]] = set()
    warnings: list[str] = []
    if not os.path.isdir(repo_path):
        return rows, parent_links, warnings

    for filename in sorted(os.listdir(repo_path)):
        if not _is_requirement_filename(filename):
            continue
        path = os.path.join(repo_path, filename)
        if not os.path.isfile(path):
            continue
        try:
            with open(path, "r", encoding="utf-8") as handle:
                meta, notes = _split_front_matter(handle.read())
            values = {key: _stringify(meta.get(key)) for key in RequirementsEditor.BASE_COLUMNS}
            values["notes"] = notes
            code = values.get("req_code", "").strip()
            if not code:
                raise ValueError("missing req_code")
            rows.append({"rowid": None, "filename": filename, "values": values})
            parents_meta = meta.get("parents") or []
            if isinstance(parents_meta, str):
                parents_meta = [part.strip() for part in parents_meta.split(",")]
            for parent in parents_meta:
                parent_code = _stringify(parent).strip()
                if parent_code and parent_code != code:
                    parent_links.add((code, parent_code))
        except (OSError, UnicodeError, yaml.YAMLError, ValueError) as exc:
            warnings.append(f"{filename}: {exc}")

    rows.sort(
        key=lambda row: (
            row["values"].get("req_code", "").lower(),
            row["values"].get("req_code", ""),
        )
    )
    for row_number, row in enumerate(rows, start=1):
        row["rowid"] = str(row_number)
    return rows, parent_links, warnings


def _write_markdown_rows(repo_path: str, rows: list[dict], parent_links: set[tuple[str, str]]) -> None:
    """Replace all requirement Markdown files with the supplied in-memory rows."""
    os.makedirs(repo_path, exist_ok=True)
    used_names: set[str] = set()
    desired_files: set[str] = set()

    for row in rows:
        values = row["values"]
        code = values.get("req_code", "").strip()
        proposed = row.get("filename") or _requirement_filename(code)
        if not _is_requirement_filename(proposed):
            proposed = _requirement_filename(code)
        if proposed.lower() in {name.lower() for name in used_names}:
            proposed = _requirement_filename(code)
        index = 1
        base, ext = os.path.splitext(proposed)
        while proposed.lower() in {name.lower() for name in used_names}:
            proposed = f"{base}_{index}{ext}"
            index += 1
        used_names.add(proposed)
        desired_files.add(proposed)
        row["filename"] = proposed

        meta = {
            "id": values.get("id", "").strip(),
            "req_code": code,
            "title": values.get("title", "").strip(),
            "reference": values.get("reference", "").strip(),
            "status": values.get("status", "").strip() or "Draft",
            "parents": sorted(
                {parent for (child, parent) in parent_links if child == code},
                key=str.lower,
            ),
        }
        notes = values.get("notes", "").strip()
        body = (
            f"{YAML_DELIMITER}\n"
            f"{yaml.safe_dump(meta, sort_keys=False, allow_unicode=True, default_flow_style=False)}"
            f"{YAML_DELIMITER}\n"
        )
        if notes:
            body += f"\n{notes}\n"
        with open(os.path.join(repo_path, proposed), "w", encoding="utf-8", newline="\n") as handle:
            handle.write(body)

    for filename in os.listdir(repo_path):
        if not _is_requirement_filename(filename) or filename in desired_files:
            continue
        path = os.path.join(repo_path, filename)
        if os.path.isfile(path):
            os.remove(path)


def _commit_markdown_changes(repo_path: str, message: str) -> tuple[bool, str]:
    added = _run_git(repo_path, "add", "-A")
    if added.returncode != 0:
        return False, _git_error(added)
    staged = _run_git(repo_path, "diff", "--cached", "--quiet")
    if staged.returncode == 0:
        return True, ""
    if staged.returncode != 1:
        return False, _git_error(staged)
    committed = _run_git(repo_path, "commit", "-m", message)
    if committed.returncode != 0:
        return False, _git_error(committed)
    return True, ""


PDF_PAGE_WIDTH = 612.0
PDF_PAGE_HEIGHT = 792.0
PDF_MARGIN = 54.0


def _pdf_safe_text(text: str) -> str:
    """Convert text to characters supported by PDF's WinAnsiEncoding."""
    return text.encode("cp1252", "replace").decode("cp1252")


def _pdf_escape(text: str) -> str:
    return (
        _pdf_safe_text(text)
        .replace("\\", "\\\\")
        .replace("(", "\\(")
        .replace(")", "\\)")
    )


def _pdf_colour(hex_value: str | None) -> str:
    if not hex_value:
        return "0 0 0 rg"
    red = int(hex_value[1:3], 16) / 255.0
    green = int(hex_value[3:5], 16) / 255.0
    blue = int(hex_value[5:7], 16) / 255.0
    return f"{red:.3f} {green:.3f} {blue:.3f} rg"


def _pdf_estimate_width(text: str, font_size: float, bold: bool = False) -> float:
    narrow = set("iljtfr.,:;'!|()[]{} ")
    wide = set("MW@%")
    total = 0.0
    for char in text:
        if char in narrow:
            weight = 0.30
        elif char in wide:
            weight = 0.86
        elif char.isupper():
            weight = 0.66
        elif char.isdigit():
            weight = 0.56
        else:
            weight = 0.52
        total += weight
    return total * font_size * (1.06 if bold else 1.0)


def _pdf_wrap_text(text: str, max_width: float, font_size: float, bold: bool = False) -> list[str]:
    words = re.split(r"\s+", text.strip())
    if not words:
        return [""]
    lines: list[str] = []
    current = ""
    for word in words:
        candidate = word if not current else f"{current} {word}"
        if not current or _pdf_estimate_width(candidate, font_size, bold) <= max_width:
            current = candidate
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines


class _PdfDocument:
    """Minimal dependency-free PDF writer using built-in Helvetica fonts."""

    def __init__(self):
        self.pages: list[list[str]] = []
        self.current_page: list[str] = []
        self.y = PDF_PAGE_HEIGHT - PDF_MARGIN
        self._start_page()

    def _start_page(self):
        if self.current_page:
            self.pages.append(self.current_page)
        self.current_page = []
        self.y = PDF_PAGE_HEIGHT - PDF_MARGIN
        self._draw("pyreqs - Requirements Document", PDF_MARGIN, self.y, 9, bold=True)
        self.current_page.append(
            "0.70 0.70 0.70 RG "
            f"{PDF_MARGIN:.2f} {self.y - 6:.2f} m "
            f"{PDF_PAGE_WIDTH - PDF_MARGIN:.2f} {self.y - 6:.2f} l S"
        )
        self.y -= 34

    def _ensure_space(self, height: float):
        if self.y - height < PDF_MARGIN:
            self._start_page()

    def _draw(
        self,
        text: str,
        x: float,
        y: float,
        size: float,
        bold: bool = False,
        colour: str | None = None,
    ):
        font = "F2" if bold else "F1"
        self.current_page.append(
            f"{_pdf_colour(colour)} BT /{font} {size} Tf 1 0 0 1 "
            f"{x:.2f} {y:.2f} Tm ({_pdf_escape(text)}) Tj ET 0 0 0 rg"
        )

    def add_title(self, text: str):
        self._ensure_space(44)
        size = 18
        x = max(PDF_MARGIN, (PDF_PAGE_WIDTH - _pdf_estimate_width(text, size, True)) / 2)
        self._draw(text, x, self.y, size, bold=True)
        self.y -= 30

    def add_heading(self, text: str, colour: str | None = None):
        self._ensure_space(34)
        self.y -= 6
        self._draw(text, PDF_MARGIN, self.y, 13, bold=True, colour=colour)
        self.y -= 22

    def add_paragraph(self, text: str, size: float = 10, gap_before: float = 0):
        self.y -= gap_before
        max_width = PDF_PAGE_WIDTH - 2 * PDF_MARGIN
        for line in _pdf_wrap_text(text, max_width, size):
            self._ensure_space(size + 4)
            self._draw(line, PDF_MARGIN, self.y, size)
            self.y -= size + 4

    def add_field(
        self,
        label: str,
        value: str,
        size: float = 10,
        value_colour: str | None = None,
    ):
        prefix = f"{label}:"
        value_x = PDF_MARGIN + _pdf_estimate_width(f"{prefix} ", size, True)
        max_width = PDF_PAGE_WIDTH - PDF_MARGIN - value_x
        for index, line in enumerate(_pdf_wrap_text(value, max_width, size)):
            self._ensure_space(size + 4)
            if index == 0:
                self._draw(prefix, PDF_MARGIN, self.y, size, bold=True)
            self._draw(line, value_x, self.y, size, colour=value_colour)
            self.y -= size + 4

    def add_spacer(self, height: float = 8):
        self.y -= height

    def save(self, path: str):
        if self.current_page:
            self.pages.append(self.current_page)
            self.current_page = []

        total_pages = len(self.pages)
        for page_number, lines in enumerate(self.pages, start=1):
            lines.append(
                f"BT /F1 8 Tf 1 0 0 1 {PDF_MARGIN:.2f} 30 Tm (Generated by pyreqs) Tj ET"
            )
            footer = f"Page {page_number} of {total_pages}"
            footer_x = PDF_PAGE_WIDTH - PDF_MARGIN - _pdf_estimate_width(footer, 8)
            lines.append(
                f"BT /F1 8 Tf 1 0 0 1 {footer_x:.2f} 30 Tm ({_pdf_escape(footer)}) Tj ET"
            )

        objects: dict[int, str] = {
            1: "<< /Type /Catalog /Pages 2 0 R >>",
            2: "",
            3: "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
            4: "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>",
        }
        next_id = 5
        page_ids: list[int] = []
        for lines in self.pages:
            content_id = next_id
            page_id = next_id + 1
            next_id += 2
            content_text = "\n".join(lines)
            content_bytes = content_text.encode("cp1252", "replace")
            objects[content_id] = (
                f"<< /Length {len(content_bytes)} >>\nstream\n{content_text}\nendstream"
            )
            objects[page_id] = (
                "<< /Type /Page /Parent 2 0 R "
                f"/MediaBox [0 0 {PDF_PAGE_WIDTH:.2f} {PDF_PAGE_HEIGHT:.2f}] "
                "/Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> "
                f"/Contents {content_id} 0 R >>"
            )
            page_ids.append(page_id)

        kids = " ".join(f"{page_id} 0 R" for page_id in page_ids)
        objects[2] = f"<< /Type /Pages /Kids [{kids}] /Count {len(page_ids)} >>"

        output = bytearray(b"%PDF-1.4\n")
        offsets: dict[int, int] = {}
        for obj_id in sorted(objects):
            offsets[obj_id] = len(output)
            output.extend(
                f"{obj_id} 0 obj\n{objects[obj_id]}\nendobj\n".encode("cp1252", "replace")
            )

        xref_offset = len(output)
        max_id = max(objects)
        output.extend(f"xref\n0 {max_id + 1}\n".encode("ascii"))
        output.extend(b"0000000000 65535 f \n")
        for obj_id in range(1, max_id + 1):
            output.extend(f"{offsets[obj_id]:010d} 00000 n \n".encode("ascii"))
        output.extend(
            f"trailer\n<< /Size {max_id + 1} /Root 1 0 R >>\n"
            f"startxref\n{xref_offset}\n%%EOF\n".encode("ascii")
        )

        with open(path, "wb") as handle:
            handle.write(output)


def _build_requirements_pdf(
    document: _PdfDocument,
    rows: list[dict],
    parent_links: set[tuple[str, str]],
    repo_path: str,
) -> None:
    parents_by_code: dict[str, list[str]] = {}
    children_by_code: dict[str, list[str]] = {}
    for child, parent in parent_links:
        parents_by_code.setdefault(child, []).append(parent)
        children_by_code.setdefault(parent, []).append(child)

    document.add_title("Requirements Document")
    document.add_paragraph(f"Repository: {repo_path}")
    document.add_paragraph(f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M')}")
    document.add_paragraph(
        f"Total requirements: {len(rows)}",
        gap_before=6,
    )

    counts = {status: 0 for status in STATUS_CHOICES}
    for row in rows:
        status = row["values"].get("status", "").strip().lower()
        for choice in STATUS_CHOICES:
            if status == choice.lower():
                counts[choice] += 1
                break
    document.add_heading("Summary")
    document.add_paragraph(
        " | ".join(f"{name}: {count}" for name, count in counts.items())
    )

    document.add_heading("Requirements")
    ordered_rows = sorted(
        rows,
        key=lambda row: (
            row["values"].get("req_code", "").lower(),
            row["values"].get("req_code", ""),
        ),
    )
    for index, row in enumerate(ordered_rows):
        if index:
            document.add_spacer(10)
        values = row["values"]
        code = values.get("req_code", "").strip() or "(no code)"
        title = values.get("title", "").strip() or "(Untitled)"
        colour_spec = _status_colour_spec(values.get("status", ""), dark=False)
        document.add_heading(f"{code} - {title}", colour=colour_spec["tree"])
        document.add_field(
            "Status",
            values.get("status", "").strip() or "Draft",
            value_colour=colour_spec["status_fg"],
        )
        if values.get("reference", "").strip():
            document.add_field("Reference", values["reference"].strip())
        document.add_field(
            "Parents", ", ".join(sorted(parents_by_code.get(code, []), key=str.lower)) or "None"
        )
        document.add_field(
            "Children", ", ".join(sorted(children_by_code.get(code, []), key=str.lower)) or "None"
        )
        notes = values.get("notes", "").strip()
        if notes:
            document.add_field("Notes", notes)


DOCUMENTATION = """pyreqs Documentation

OVERVIEW
pyreqs is a graphical editor for requirements stored as Markdown files in a
git repository. Each requirement is one REQ_*.md file. Files that do not match
REQ_*.md are ignored, so README.md and other notes are safe to keep alongside
requirements.

REPOSITORY FILE FORMAT
Each requirement file starts with YAML front matter; everything after the
closing --- delimiter is the notes body.

---
id: '1'
req_code: REQ-001
title: Bridge shall support VLAN-aware forwarding
reference: IEEE 802.1Q-2022, Clause 6
status: Active
parents:
  - REQ-002
---

Notes go here and may span multiple paragraphs.

Parent links are written into each child requirement's "parents" list. Child
links are derived automatically and are not duplicated in the files.

OPENING OR CREATING REPOSITORIES
- Open Repository... selects an existing git repository directory.
- New Empty Repository... creates and initializes a new repository with a
  README.md file.
- Create IEEE 802.1Q Sample Repository... generates illustrative requirements
  derived from IEEE 802.1Q-2022 topics. They are paraphrases, not normative
  standard text.
- Old REQ-001.md files are renamed to REQ_001.md when a repository is opened.

EDITING REQUIREMENTS
- The grid edits title, reference, status, and notes directly.
- id, req_code, parents, and children are read-only in the grid.
- Edit Text... opens a larger editor for title or notes.
- Edit Parents... and Edit Children... manage the hierarchy. Cycles are
  prevented.
- Delete Selected sets the status to Deleted; the Markdown file is retained.
- The hierarchy tree on the left stays in sync with grid selection.

SAVING AND HISTORY
- Save and Commit writes all requirement files and commits the changes in the
  repository with the message "Update requirements from pyreqs".
- There is no separate uncommitted save state: saving means committing.
- Discard / Reload rereads the Markdown files from disk.
- Switching repositories prompts to save or discard unsaved changes.

STATUS COLORS
Draft     - amber
In Review - purple
Active    - green
Deferred  - yellow
Deleted   - red
Unknown   - neutral gray

Colors are selected automatically for light or dark system themes. Grid rows
use a subtle tint, status cells use a high-contrast pair, and tree labels use
theme-appropriate text colors. PDF output uses print-friendly light colors.

CSV AND PDF
- Import CSV... adds requirements in memory; use Save and Commit to write them.
- Export CSV... writes the currently visible rows and columns.
- Generate PDF Document... creates a formatted PDF with a status summary and
  one section per requirement.

KEYBOARD SHORTCUTS
Ctrl+O          Open repository
Ctrl+N          New empty repository
Ctrl+I          Import CSV
Ctrl+Shift+E    Export CSV
Ctrl+S          Save and commit
Insert          Add row
Ctrl+Shift+D    Duplicate row
Ctrl+D          Delete selected requirement
Ctrl+E          Edit text
Ctrl+P          Edit parents
Ctrl+Shift+P    Edit children
Ctrl+R          Discard / reload
Ctrl+T          Show/hide tree
Ctrl+F          Focus filter
F5              Discard / reload
Esc             Cancel cell edit or clear filter
F1              Show this documentation
"""


class DocumentationDialog(wx.Dialog):
    def __init__(self, parent):
        super().__init__(
            parent,
            title="pyreqs Documentation",
            size=(820, 640),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
        )
        panel = wx.Panel(self)
        sizer = wx.BoxSizer(wx.VERTICAL)

        self.text_ctrl = wx.TextCtrl(
            panel,
            value=DOCUMENTATION,
            style=wx.TE_MULTILINE | wx.TE_READONLY | wx.TE_RICH2 | wx.TE_WORDWRAP,
        )
        self.text_ctrl.SetFont(
            wx.Font(10, wx.FONTFAMILY_TELETYPE, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_NORMAL)
        )
        sizer.Add(self.text_ctrl, 1, wx.EXPAND | wx.ALL, 10)
        panel.SetSizer(sizer)

        outer_sizer = wx.BoxSizer(wx.VERTICAL)
        outer_sizer.Add(panel, 1, wx.EXPAND)
        button_sizer = self.CreateButtonSizer(wx.CLOSE)
        if button_sizer:
            outer_sizer.Add(button_sizer, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)
        self.SetSizer(outer_sizer)

        self.Bind(wx.EVT_BUTTON, self._on_close, id=wx.ID_CLOSE)
        self.SetEscapeId(wx.ID_CLOSE)
        self.CentreOnParent()

    def _on_close(self, event):
        self.Close()


class MultiLineTextDialog(wx.Dialog):
    def __init__(self, parent, title: str, initial_text: str):
        super().__init__(
            parent,
            title=title,
            size=(520, 340),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
        )
        panel = wx.Panel(self)
        sizer = wx.BoxSizer(wx.VERTICAL)

        self.text_ctrl = wx.TextCtrl(
            panel,
            value=initial_text,
            style=wx.TE_MULTILINE | wx.TE_WORDWRAP | wx.TE_PROCESS_ENTER,
        )
        sizer.Add(self.text_ctrl, 1, wx.EXPAND | wx.ALL, 10)

        hint = wx.StaticText(panel, label="Tip: Press Ctrl+Enter to apply changes.")
        sizer.Add(hint, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)

        panel.SetSizer(sizer)

        outer_sizer = wx.BoxSizer(wx.VERTICAL)
        outer_sizer.Add(panel, 1, wx.EXPAND)
        btn_sizer = self.CreateButtonSizer(wx.OK | wx.CANCEL)
        if btn_sizer:
            outer_sizer.Add(btn_sizer, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)
        self.SetSizer(outer_sizer)

        self.text_ctrl.Bind(wx.EVT_KEY_DOWN, self._on_key_down)
        self.CentreOnParent()
        self.text_ctrl.SetFocus()
        self.text_ctrl.SetInsertionPointEnd()

    def _on_key_down(self, event):
        if event.ControlDown() and event.GetKeyCode() in (wx.WXK_RETURN, wx.WXK_NUMPAD_ENTER):
            self.EndModal(wx.ID_OK)
        else:
            event.Skip()

    def get_text(self) -> str:
        return self.text_ctrl.GetValue()


class RelationEditorDialog(wx.Dialog):
    def __init__(
        self,
        parent,
        req_code: str,
        req_title: str,
        mode: str,
        candidates: list[tuple[str, str]],
        selected_codes: set[str],
    ):
        role_label = "Parent" if mode == "parents" else "Child"
        super().__init__(
            parent,
            title=f"Edit {role_label} Requirements for {req_code}",
            size=(540, 420),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
        )
        self.candidates = candidates  # list of (req_code, title)
        panel = wx.Panel(self)
        sizer = wx.BoxSizer(wx.VERTICAL)

        header = wx.StaticText(
            panel,
            label=f"{req_code}: {req_title or '(Untitled)'}\nSelect {role_label.lower()} requirements:",
        )
        sizer.Add(header, 0, wx.ALL, 10)

        choices = [f"{code} — {title}" if title else code for code, title in candidates]
        self.check_list = wx.CheckListBox(panel, choices=choices)
        for idx, (code, _) in enumerate(candidates):
            if code in selected_codes:
                self.check_list.Check(idx, True)

        sizer.Add(self.check_list, 1, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)

        panel.SetSizer(sizer)

        outer_sizer = wx.BoxSizer(wx.VERTICAL)
        outer_sizer.Add(panel, 1, wx.EXPAND)
        btn_sizer = self.CreateButtonSizer(wx.OK | wx.CANCEL)
        if btn_sizer:
            outer_sizer.Add(btn_sizer, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)
        self.SetSizer(outer_sizer)

        self.CentreOnParent()

    def get_selected_codes(self) -> list[str]:
        result = []
        for idx, (code, _) in enumerate(self.candidates):
            if self.check_list.IsChecked(idx):
                result.append(code)
        return result


class RequirementsEditor(wx.Frame):
    BASE_COLUMNS = ["id", "req_code", "title", "reference", "status", "notes"]
    VIRTUAL_COLUMNS = ["parents", "children"]
    TREE_SASH_WIDTH = 360

    def __init__(self, initial_repo_path: str | None = None):
        super().__init__(None, title="Requirements Markdown Editor", size=(1160, 620))

        self.repo_path: str | None = None

        # Each entry in self.rows is a dict:
        # {
        #   "rowid": str | None,
        #   "filename": str,
        #   "values": {col_name: str, ...},
        # }
        self.rows: list[dict] = []
        # Directed edges: set of (child_code, parent_code)
        self.parent_links: set[tuple[str, str]] = set()
        self.filtered_indices: list[int] = []

        # Tree view state. A requirement can appear more than once when it has
        # multiple parents, so both directions are tracked.
        self.tree_item_to_data: dict[wx.TreeItemId, int] = {}
        self.data_to_tree_items: dict[int, list[wx.TreeItemId]] = {}
        self._suppress_tree_event: bool = False
        self._syncing_selection: bool = False
        self._tree_has_been_populated: bool = False
        self.tree_visible: bool = True
        self.tree_sash_pos: int = self.TREE_SASH_WIDTH

        self.db_columns: list[str] = list(self.BASE_COLUMNS)
        self.display_columns: list[str] = list(self.BASE_COLUMNS) + list(self.VIRTUAL_COLUMNS)

        self.sort_col_idx: int | None = None
        self.sort_ascending: bool = True
        self.dirty: bool = False
        self._suppress_cell_event: bool = False

        self._init_ui()
        self._bind_shortcuts()
        self.Bind(wx.EVT_CLOSE, self.on_close)
        self.Bind(wx.EVT_SYS_COLOUR_CHANGED, self._on_system_colour_changed)
        self.Centre()

        if initial_repo_path:
            wx.CallAfter(self._open_repo, initial_repo_path)

    def _init_ui(self):
        panel = wx.Panel(self)
        main_sizer = wx.BoxSizer(wx.VERTICAL)

        self._build_menu_bar()

        # Search / Filter Bar
        filter_bar = wx.BoxSizer(wx.HORIZONTAL)

        filter_bar.Add(wx.StaticText(panel, label="Filter:"), 0, wx.LEFT | wx.ALIGN_CENTER_VERTICAL, 5)
        self.txt_search = wx.TextCtrl(panel, size=(240, -1))
        self.txt_search.SetHint("Type to filter requirements...")
        self.txt_search.Bind(wx.EVT_TEXT, lambda evt: self._refresh_grid_view())

        filter_bar.Add(self.txt_search, 0, wx.ALL | wx.ALIGN_CENTER_VERTICAL, 5)
        filter_bar.Add(wx.StaticText(panel, label="Column:"), 0, wx.LEFT | wx.ALIGN_CENTER_VERTICAL, 5)

        self.choice_filter_col = wx.Choice(panel, choices=["All Columns"])
        self.choice_filter_col.SetSelection(0)
        self.choice_filter_col.Bind(wx.EVT_CHOICE, lambda evt: self._refresh_grid_view())
        filter_bar.Add(self.choice_filter_col, 0, wx.ALL | wx.ALIGN_CENTER_VERTICAL, 5)

        self.lbl_match_count = wx.StaticText(panel, label="")
        filter_bar.AddStretchSpacer(1)
        filter_bar.Add(self.lbl_match_count, 0, wx.RIGHT | wx.ALIGN_CENTER_VERTICAL, 8)
        main_sizer.Add(filter_bar, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, 5)

        # Split view: requirement hierarchy tree on the left, grid on the right.
        self.splitter = wx.SplitterWindow(panel, style=wx.SP_LIVE_UPDATE)
        self.tree_panel = wx.Panel(self.splitter)
        self.grid_panel = wx.Panel(self.splitter)

        tree_sizer = wx.BoxSizer(wx.VERTICAL)
        tree_header = wx.StaticText(self.tree_panel, label="Requirement Hierarchy")
        tree_header.SetFont(
            wx.Font(10, wx.FONTFAMILY_DEFAULT, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_BOLD)
        )
        tree_sizer.Add(tree_header, 0, wx.ALL, 8)

        self.tree = wx.TreeCtrl(
            self.tree_panel,
            style=wx.TR_DEFAULT_STYLE | wx.TR_HIDE_ROOT | wx.TR_FULL_ROW_HIGHLIGHT,
        )
        self.tree.AddRoot("All Requirements")
        self.tree.Bind(wx.EVT_TREE_SEL_CHANGED, self._on_tree_sel_changed)
        self.tree.Bind(wx.EVT_TREE_ITEM_ACTIVATED, self._on_tree_item_activated)
        self.tree.Bind(wx.EVT_TREE_ITEM_MENU, self._on_tree_right_click)
        tree_sizer.Add(self.tree, 1, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)

        self.tree_panel.SetSizer(tree_sizer)

        grid_sizer = wx.BoxSizer(wx.VERTICAL)
        self.grid = gridlib.Grid(self.grid_panel)
        self.grid.CreateGrid(0, 0)
        self.grid.EnableEditing(True)
        self.grid.SetRowLabelSize(42)
        self.grid.SetDefaultRowSize(26, resizeExistingRows=True)
        self.grid.Bind(gridlib.EVT_GRID_CELL_CHANGED, self._on_cell_changed)
        self.grid.Bind(gridlib.EVT_GRID_LABEL_LEFT_CLICK, self._on_header_click)
        self.grid.Bind(gridlib.EVT_GRID_CELL_LEFT_DCLICK, self._on_cell_dclick)
        self.grid.Bind(gridlib.EVT_GRID_SELECT_CELL, self._on_grid_select_cell)
        self.grid.Bind(gridlib.EVT_GRID_CELL_RIGHT_CLICK, self._on_grid_right_click)
        self.grid.Bind(gridlib.EVT_GRID_LABEL_RIGHT_CLICK, self._on_grid_label_right_click)
        self.grid.Bind(wx.EVT_SIZE, self._on_grid_resize)
        grid_sizer.Add(self.grid, 1, wx.EXPAND)
        self.grid_panel.SetSizer(grid_sizer)

        self.splitter.SplitVertically(self.tree_panel, self.grid_panel, self.TREE_SASH_WIDTH)
        self.splitter.SetMinimumPaneSize(240)
        self.splitter.SetSashGravity(0.0)
        self.splitter.Bind(wx.EVT_SPLITTER_SASH_POS_CHANGED, self._on_tree_sash_changed)
        main_sizer.Add(self.splitter, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 10)

        panel.SetSizer(main_sizer)

        # Two-pane Summary Status Bar
        self.CreateStatusBar(2)
        self.SetStatusWidths([180, -1])
        self.SetStatusText("No repository loaded", 0)

        self._set_controls_enabled(False)

    def _build_menu_bar(self):
        menu_bar = wx.MenuBar()
        self.id_show_in_grid = wx.NewIdRef()

        file_menu = wx.Menu()
        self.mi_open = file_menu.Append(wx.ID_ANY, "Open Repository...\tCtrl+O")
        self.mi_new_empty = file_menu.Append(wx.ID_ANY, "New Empty Repository...\tCtrl+N")
        self.mi_create_sample = file_menu.Append(wx.ID_ANY, "Create IEEE 802.1Q Sample Repository...")
        file_menu.AppendSeparator()
        self.mi_import_csv = file_menu.Append(wx.ID_ANY, "Import CSV...\tCtrl+I")
        self.mi_export_csv = file_menu.Append(wx.ID_ANY, "Export CSV...\tCtrl+Shift+E")
        self.mi_generate_pdf = file_menu.Append(wx.ID_ANY, "Generate PDF Document...")
        file_menu.AppendSeparator()
        self.mi_save = file_menu.Append(wx.ID_ANY, "Save and Commit\tCtrl+S")
        menu_bar.Append(file_menu, "&File")

        edit_menu = wx.Menu()
        self.mi_add_row = edit_menu.Append(wx.ID_ANY, "Add Row\tInsert")
        self.mi_dup_row = edit_menu.Append(wx.ID_ANY, "Duplicate Row\tCtrl+Shift+D")
        self.mi_delete_row = edit_menu.Append(wx.ID_ANY, "Delete Selected\tCtrl+D")
        edit_menu.AppendSeparator()
        self.mi_edit_text = edit_menu.Append(wx.ID_ANY, "Edit Text...\tCtrl+E")
        self.mi_edit_parents = edit_menu.Append(wx.ID_ANY, "Edit Parents...\tCtrl+P")
        self.mi_edit_children = edit_menu.Append(wx.ID_ANY, "Edit Children...\tCtrl+Shift+P")
        edit_menu.AppendSeparator()
        self.mi_reload = edit_menu.Append(wx.ID_ANY, "Discard / Reload\tCtrl+R")
        menu_bar.Append(edit_menu, "&Edit")

        view_menu = wx.Menu()
        self.mi_toggle_tree = view_menu.Append(
            wx.ID_ANY, "Show Tree\tCtrl+T", kind=wx.ITEM_CHECK
        )
        self.mi_expand_tree = view_menu.Append(wx.ID_ANY, "Expand Tree")
        self.mi_collapse_tree = view_menu.Append(wx.ID_ANY, "Collapse Tree")
        view_menu.AppendSeparator()
        self.mi_focus_filter = view_menu.Append(wx.ID_ANY, "Focus Filter\tCtrl+F")
        self.mi_clear_filter = view_menu.Append(wx.ID_ANY, "Clear Filter")
        menu_bar.Append(view_menu, "&View")

        help_menu = wx.Menu()
        self.mi_documentation = help_menu.Append(wx.ID_ANY, "Documentation...\tF1")
        menu_bar.Append(help_menu, "&Help")

        self.SetMenuBar(menu_bar)
        self.mi_toggle_tree.Check(self.tree_visible)

        bindings = (
            (self.mi_open, self.on_open_repository),
            (self.mi_new_empty, self.on_create_empty_repository),
            (self.mi_create_sample, self.on_create_sample_repository),
            (self.mi_import_csv, self.on_import_csv),
            (self.mi_export_csv, self.on_export_csv),
            (self.mi_generate_pdf, self.on_generate_pdf),
            (self.mi_save, self.on_save_changes),
            (self.mi_add_row, self.on_add_row),
            (self.mi_dup_row, self.on_duplicate_row),
            (self.mi_delete_row, self.on_delete_row),
            (self.mi_edit_text, self.on_edit_text),
            (self.mi_reload, self.on_reload),
            (self.mi_toggle_tree, self.on_toggle_tree),
            (self.mi_expand_tree, self.on_expand_tree),
            (self.mi_collapse_tree, self.on_collapse_tree),
            (self.mi_focus_filter, self._focus_search),
            (self.mi_clear_filter, self._on_clear_filter),
            (self.mi_documentation, self.on_show_documentation),
        )
        for item, handler in bindings:
            self.Bind(wx.EVT_MENU, handler, id=item.GetId())
        self.Bind(
            wx.EVT_MENU,
            lambda evt: self.on_edit_relations("parents"),
            id=self.mi_edit_parents.GetId(),
        )
        self.Bind(
            wx.EVT_MENU,
            lambda evt: self.on_edit_relations("children"),
            id=self.mi_edit_children.GetId(),
        )
        self.Bind(wx.EVT_MENU, self._on_show_in_grid, id=self.id_show_in_grid.GetId())

        self.repo_action_menu_items = (
            self.mi_import_csv,
            self.mi_export_csv,
            self.mi_generate_pdf,
            self.mi_save,
            self.mi_add_row,
            self.mi_dup_row,
            self.mi_delete_row,
            self.mi_edit_text,
            self.mi_edit_parents,
            self.mi_edit_children,
            self.mi_reload,
            self.mi_clear_filter,
        )

    def _bind_shortcuts(self):
        id_esc = wx.NewIdRef()
        self.Bind(wx.EVT_MENU, self._on_escape, id=id_esc)
        accel_entries = [(wx.ACCEL_NORMAL, wx.WXK_ESCAPE, id_esc)]
        if getattr(self, "mi_reload", None):
            accel_entries.append((wx.ACCEL_NORMAL, wx.WXK_F5, self.mi_reload.GetId()))
        if getattr(self, "mi_documentation", None):
            accel_entries.append((wx.ACCEL_NORMAL, wx.WXK_F1, self.mi_documentation.GetId()))
        self.SetAcceleratorTable(wx.AcceleratorTable(accel_entries))

    def _set_controls_enabled(self, enabled: bool):
        for ctrl in (self.txt_search, self.choice_filter_col):
            ctrl.Enable(enabled)
        for item in self.repo_action_menu_items:
            item.Enable(enabled)

    # ------------------------------------------------------------------
    # Context menus
    # ------------------------------------------------------------------

    def _show_popup_menu(self, window, position, entries):
        """entries are (command_id, label, enabled) tuples or None for a separator."""
        menu = wx.Menu()
        try:
            for entry in entries:
                if entry is None:
                    menu.AppendSeparator()
                    continue
                menu_id, label, enabled = entry
                item = wx.MenuItem(menu, menu_id, label)
                menu.Append(item)
                item.Enable(enabled)
            window.PopupMenu(menu, position)
        finally:
            menu.Destroy()

    def _show_grid_context_menu(self, position):
        enabled = self.repo_path is not None
        entries = (
            (self.mi_edit_text.GetId(), "Edit Text...", enabled),
            (self.mi_edit_parents.GetId(), "Edit Parents...", enabled),
            (self.mi_edit_children.GetId(), "Edit Children...", enabled),
            None,
            (self.mi_dup_row.GetId(), "Duplicate Row", enabled),
            (self.mi_delete_row.GetId(), "Delete Selected", enabled),
            None,
            (self.mi_save.GetId(), "Save Changes", enabled),
        )
        self._show_popup_menu(self.grid, position, entries)

    def _show_tree_context_menu(self, position):
        enabled = self.repo_path is not None
        entries = (
            (self.id_show_in_grid.GetId(), "Show in Grid", enabled),
            None,
            (self.mi_edit_text.GetId(), "Edit Text...", enabled),
            (self.mi_edit_parents.GetId(), "Edit Parents...", enabled),
            (self.mi_edit_children.GetId(), "Edit Children...", enabled),
            None,
            (self.mi_dup_row.GetId(), "Duplicate Requirement", enabled),
            (self.mi_delete_row.GetId(), "Delete Requirement", enabled),
            None,
            (self.mi_expand_tree.GetId(), "Expand Tree", True),
            (self.mi_collapse_tree.GetId(), "Collapse Tree", True),
        )
        self._show_popup_menu(self.tree, position, entries)

    def _prepare_grid_context(self, row: int, col: int) -> bool:
        if not 0 <= row < len(self.filtered_indices):
            return False
        self._syncing_selection = True
        try:
            last_col = max(self.grid.GetNumberCols() - 1, 0)
            cursor_col = col if 0 <= col <= last_col else 0
            self.grid.SelectBlock(row, 0, row, last_col, False)
            self.grid.SetGridCursor(row, cursor_col)
            self._select_tree_item(self.filtered_indices[row])
        finally:
            self._syncing_selection = False
        return True

    def _on_grid_right_click(self, event):
        if self._prepare_grid_context(event.GetRow(), event.GetCol()):
            self._show_grid_context_menu(event.GetPosition())
        else:
            event.Skip()

    def _on_grid_label_right_click(self, event):
        # Row headers get the row menu; column headers keep default behaviour.
        if self._prepare_grid_context(event.GetRow(), 0):
            self._show_grid_context_menu(event.GetPosition())
        else:
            event.Skip()

    def _on_tree_right_click(self, event):
        data_idx = self.tree_item_to_data.get(event.GetItem())
        if data_idx is not None:
            self._syncing_selection = True
            try:
                self._select_grid_row(data_idx)
            finally:
                self._syncing_selection = False
        self._show_tree_context_menu(event.GetPoint())

    def _on_show_in_grid(self, event):
        data_idx = self._get_selected_data_index()
        if data_idx is None:
            return
        self._select_grid_row(data_idx)
        self.grid.SetFocus()
        self._update_status_bar()

    def _set_dirty(self, dirty: bool):
        self.dirty = dirty
        if self.repo_path:
            star = " *" if dirty else ""
            self.SetTitle(f"Requirements Markdown Editor - {self.repo_path}{star}")
        else:
            self.SetTitle("Requirements Markdown Editor")

    def _confirm_discard_changes(self) -> bool:
        if not self.dirty:
            return True
        dlg = wx.MessageDialog(
            self,
            "You have unsaved changes. Would you like to save them before continuing?",
            "Unsaved Changes",
            wx.YES_NO | wx.CANCEL | wx.ICON_WARNING,
        )
        dlg.SetYesNoCancelLabels("Save", "Discard", "Cancel")
        res = dlg.ShowModal()
        dlg.Destroy()
        if res == wx.ID_YES:
            return self.save_changes()
        if res == wx.ID_NO:
            return True
        return False

    def on_open_repository(self, event):
        if not self._confirm_discard_changes():
            return
        default_dir = self.repo_path or os.getcwd()
        with wx.DirDialog(
            self,
            "Open Requirements Repository",
            defaultPath=default_dir,
            style=wx.DD_DEFAULT_STYLE | wx.DD_DIR_MUST_EXIST,
        ) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            path = dlg.GetPath().strip()
        if path:
            self._open_repo(path)

    def on_create_empty_repository(self, event):
        if not self._confirm_discard_changes():
            return
        parent_dir = os.path.dirname(self.repo_path) if self.repo_path else os.getcwd()
        with wx.DirDialog(
            self,
            "Select Parent Directory for New Repository",
            defaultPath=parent_dir,
            style=wx.DD_DEFAULT_STYLE | wx.DD_DIR_MUST_EXIST,
        ) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            parent_dir = dlg.GetPath()
        with wx.TextEntryDialog(
            self,
            "Repository directory name:",
            "New Requirements Repository",
            "requirements",
        ) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            name = dlg.GetValue().strip()
        if not name:
            return
        path = os.path.join(parent_dir, name)
        if os.path.exists(path):
            wx.MessageBox(
                f"The directory already exists:\n{path}",
                "Create Error",
                wx.OK | wx.ICON_ERROR,
            )
            return
        if not self._initialize_repository(path):
            return
        self._open_repo(path)

    def on_create_sample_repository(self, event):
        if not self._confirm_discard_changes():
            return
        parent_dir = os.path.dirname(self.repo_path) if self.repo_path else os.getcwd()
        with wx.DirDialog(
            self,
            "Select Parent Directory for Sample Repository",
            defaultPath=parent_dir,
            style=wx.DD_DEFAULT_STYLE | wx.DD_DIR_MUST_EXIST,
        ) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            parent_dir = dlg.GetPath()
        with wx.TextEntryDialog(
            self,
            "Repository directory name:",
            "IEEE 802.1Q Sample Repository",
            "ieee8021q_2022_sample",
        ) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            name = dlg.GetValue().strip()
        if not name:
            return

        path = os.path.join(parent_dir, name)
        if os.path.exists(path):
            wx.MessageBox(
                f"The directory already exists:\n{path}",
                "Create Error",
                wx.OK | wx.ICON_ERROR,
            )
            return
        if not self._initialize_repository(path):
            return

        rows = []
        for row_number, (code, title, reference, status, notes) in enumerate(
            IEEE8021Q_SAMPLE_REQUIREMENTS, start=1
        ):
            rows.append(
                {
                    "rowid": str(row_number),
                    "filename": _requirement_filename(code),
                    "values": {
                        "id": str(row_number),
                        "req_code": code,
                        "title": title,
                        "reference": reference,
                        "status": status,
                        "notes": notes,
                    },
                }
            )
        self.repo_path = path
        self.parent_links = set(IEEE8021Q_SAMPLE_PARENT_LINKS)
        self.rows = rows
        self._set_dirty(True)
        if not self.save_changes():
            self.repo_path = None
            self.rows = []
            self.parent_links = set()
            self._set_dirty(False)
            return
        self._open_repo(path)

    def _initialize_repository(self, path: str) -> bool:
        try:
            os.makedirs(path, exist_ok=False)
            readme = os.path.join(path, "README.md")
            with open(readme, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(
                    "# Requirements\n\nEach requirement is stored as a Markdown file with YAML front matter.\n"
                )
        except OSError as exc:
            wx.MessageBox(f"Failed to create repository:\n{exc}", "Create Error", wx.OK | wx.ICON_ERROR)
            return False

        initialized = _run_git(path, "init", "-q", "-b", "main")
        if initialized.returncode != 0:
            wx.MessageBox(
                f"Failed to initialize git repository:\n{_git_error(initialized)}",
                "Create Error",
                wx.OK | wx.ICON_ERROR,
            )
            return False
        ok, error = _commit_markdown_changes(path, "Initialize requirements repository")
        if not ok:
            wx.MessageBox(f"Failed to commit new repository:\n{error}", "Create Error", wx.OK | wx.ICON_ERROR)
            return False
        return True

    def _open_repo(self, path: str) -> bool:
        path = os.path.abspath(path)
        git_check = _run_git(path, "rev-parse", "--git-dir")
        if not os.path.isdir(path) or git_check.returncode != 0:
            wx.MessageBox(
                f"The directory is not a git repository:\n{path}",
                "Open Error",
                wx.OK | wx.ICON_ERROR,
            )
            return False

        _migrate_legacy_requirement_filenames(path)

        self.repo_path = path
        self.sort_col_idx = None
        self.sort_ascending = True
        self._tree_has_been_populated = False
        self._set_controls_enabled(True)
        self.load_requirements()
        return True

    def load_requirements(self):
        if not self.repo_path:
            return

        if self.grid.IsCellEditControlShown():
            self.grid.SaveEditControlValue()
            self.grid.HideCellEditControl()

        rows, parent_links, warnings = _load_markdown_rows(self.repo_path)
        self.rows = rows
        self.parent_links = parent_links
        self.db_columns = list(self.BASE_COLUMNS)
        self.display_columns = list(self.db_columns) + list(self.VIRTUAL_COLUMNS)

        prev_choice = self.choice_filter_col.GetStringSelection()
        filter_items = ["All Columns"] + self.display_columns
        self.choice_filter_col.Clear()
        self.choice_filter_col.AppendItems(filter_items)
        if prev_choice in filter_items:
            self.choice_filter_col.SetStringSelection(prev_choice)
        else:
            self.choice_filter_col.SetSelection(0)

        self._set_dirty(False)
        self._refresh_grid_view()
        if warnings:
            wx.MessageBox(
                "Some Markdown files were skipped:\n\n" + "\n".join(warnings),
                "Load Warnings",
                wx.OK | wx.ICON_WARNING,
            )

    def _get_parents_for(self, req_code: str) -> list[str]:
        if not req_code:
            return []
        return sorted([p for (c, p) in self.parent_links if c == req_code])

    def _get_children_for(self, req_code: str) -> list[str]:
        if not req_code:
            return []
        return sorted([c for (c, p) in self.parent_links if p == req_code])

    def _get_cell_display_value(self, row_dict: dict, col_name: str) -> str:
        req_code = row_dict["values"].get("req_code", "").strip()
        if col_name == "parents":
            return ", ".join(self._get_parents_for(req_code))
        if col_name == "children":
            return ", ".join(self._get_children_for(req_code))
        return row_dict["values"].get(col_name, "")

    @staticmethod
    def _is_deleted_row(row_dict: dict) -> bool:
        return row_dict["values"].get("status", "").strip().lower() == "deleted"

    def _sort_key(self, val: str):
        if val == "":
            return (2, 0, "")
        try:
            return (0, float(val), "")
        except ValueError:
            return (1, 0, val.lower())

    def _refresh_grid_view(self):
        if self.grid.IsCellEditControlShown():
            self.grid.SaveEditControlValue()
            self.grid.HideCellEditControl()

        search_term = self.txt_search.GetValue().strip().lower()
        filter_col = self.choice_filter_col.GetStringSelection()

        # Filter indices
        indices = list(range(len(self.rows)))
        if search_term:
            matched = []
            for idx in indices:
                row_dict = self.rows[idx]
                if filter_col and filter_col != "All Columns":
                    val = self._get_cell_display_value(row_dict, filter_col).lower()
                    if search_term in val:
                        matched.append(idx)
                else:
                    if any(
                        search_term in self._get_cell_display_value(row_dict, c).lower()
                        for c in self.display_columns
                    ):
                        matched.append(idx)
            indices = matched

        # Sort indices
        if self.sort_col_idx is not None and 0 <= self.sort_col_idx < len(self.display_columns):
            sort_col_name = self.display_columns[self.sort_col_idx]
            indices.sort(
                key=lambda i: self._sort_key(self._get_cell_display_value(self.rows[i], sort_col_name)),
                reverse=not self.sort_ascending,
            )

        self.filtered_indices = indices

        self._suppress_cell_event = True
        self.grid.BeginBatch()
        try:
            if self.grid.GetNumberRows() > 0:
                self.grid.DeleteRows(0, self.grid.GetNumberRows())
            if self.grid.GetNumberCols() > 0:
                self.grid.DeleteCols(0, self.grid.GetNumberCols())

            self.grid.AppendCols(len(self.display_columns))
            for c_idx, col_name in enumerate(self.display_columns):
                label = "Parents" if col_name == "parents" else ("Children" if col_name == "children" else col_name)
                if self.sort_col_idx == c_idx:
                    label += " ▲" if self.sort_ascending else " ▼"
                self.grid.SetColLabelValue(c_idx, label)

            if self.filtered_indices:
                self.grid.AppendRows(len(self.filtered_indices))
                for grid_r, data_idx in enumerate(self.filtered_indices):
                    row_dict = self.rows[data_idx]
                    is_deleted = self._is_deleted_row(row_dict)
                    for c_idx, col_name in enumerate(self.display_columns):
                        val = self._get_cell_display_value(row_dict, col_name)
                        status = row_dict["values"].get("status", "").strip()
                        self.grid.SetCellValue(grid_r, c_idx, val)
                        self._style_cell(grid_r, c_idx, col_name, val, is_deleted, status)

            self._auto_stretch_columns()
        finally:
            self.grid.EndBatch()
            self._suppress_cell_event = False

        self.lbl_match_count.SetLabel(f"Showing {len(self.filtered_indices)} of {len(self.rows)}")
        self._refresh_tree_view()
        self._update_status_bar()

    # ------------------------------------------------------------------
    # Hierarchy tree
    # ------------------------------------------------------------------

    def _iter_tree_items(self):
        """Yield all real (non-root) items currently in the tree."""
        root = self.tree.GetRootItem()
        if not root.IsOk():
            return
        stack = []
        item, cookie = self.tree.GetFirstChild(root)
        while item.IsOk():
            stack.append(item)
            item, cookie = self.tree.GetNextChild(root, cookie)
        while stack:
            item = stack.pop()
            yield item
            child, child_cookie = self.tree.GetFirstChild(item)
            while child.IsOk():
                stack.append(child)
                child, child_cookie = self.tree.GetNextChild(item, child_cookie)

    def _capture_tree_state(self) -> tuple[set[str], str | None]:
        expanded_codes: set[str] = set()
        for item in self._iter_tree_items():
            if not item.IsOk() or not self.tree.IsExpanded(item):
                continue
            data_idx = self.tree_item_to_data.get(item)
            if data_idx is None or data_idx >= len(self.rows):
                continue
            code = self.rows[data_idx]["values"].get("req_code", "").strip()
            if code:
                expanded_codes.add(code)

        selected_code = None
        selected_item = self.tree.GetSelection()
        if selected_item.IsOk():
            data_idx = self.tree_item_to_data.get(selected_item)
            if data_idx is not None and data_idx < len(self.rows):
                selected_code = self.rows[data_idx]["values"].get("req_code", "").strip() or None
        return expanded_codes, selected_code

    @staticmethod
    def _tree_sort_key(code: str):
        return (code.lower(), code)

    def _tree_label(self, data_idx: int) -> str:
        vals = self.rows[data_idx]["values"]
        code = vals.get("req_code", "").strip() or "(no code)"
        title = vals.get("title", "").strip() or "(Untitled)"
        status = vals.get("status", "").strip() or "Draft"
        return f"{code} — {title}  [{status}]"

    def _refresh_tree_view(self):
        """Rebuild the parent/child hierarchy from the in-memory rows."""
        if not hasattr(self, "tree"):
            return

        previous_suppression = self._suppress_tree_event
        self._suppress_tree_event = True
        try:
            expanded_codes, selected_code = self._capture_tree_state()
            first_build = not self._tree_has_been_populated

            self.tree.DeleteAllItems()
            self.tree_item_to_data.clear()
            self.data_to_tree_items.clear()
            root = self.tree.AddRoot("All Requirements")

            code_to_index: dict[str, int] = {}
            for idx, row in enumerate(self.rows):
                code = row["values"].get("req_code", "").strip()
                if code:
                    code_to_index.setdefault(code, idx)

            children_map: dict[str, list[str]] = {code: [] for code in code_to_index}
            has_parent: set[str] = set()
            for child_code, parent_code in self.parent_links:
                if child_code in code_to_index and parent_code in code_to_index:
                    children_map[parent_code].append(child_code)
                    has_parent.add(child_code)
            for code in children_map:
                children_map[code] = sorted(set(children_map[code]), key=self._tree_sort_key)

            covered: set[str] = set()

            def add_node(parent_item, code: str, path: set[str]):
                # Guard against cycles in repositories edited outside this app.
                if code in path:
                    return
                data_idx = code_to_index[code]
                item = self.tree.AppendItem(parent_item, self._tree_label(data_idx))
                self.tree_item_to_data[item] = data_idx
                self.data_to_tree_items.setdefault(data_idx, []).append(item)

                status = self.rows[data_idx]["values"].get("status", "").strip()
                colour_spec = _status_colour_spec(status)
                self.tree.SetItemTextColour(item, _as_wx_colour(colour_spec["tree"]))
                if status.lower() == "active":
                    self.tree.SetItemBold(item, True)

                for child_code in children_map.get(code, []):
                    add_node(item, child_code, path | {code})
                covered.add(code)

            for code in sorted(code_to_index, key=self._tree_sort_key):
                if code not in has_parent:
                    add_node(root, code, set())
            # Anything left is part of a cycle or references only missing parents.
            for code in sorted(code_to_index, key=self._tree_sort_key):
                if code not in covered:
                    add_node(root, code, set())

            top_level_items = []
            item, cookie = self.tree.GetFirstChild(root)
            while item.IsOk():
                top_level_items.append(item)
                item, cookie = self.tree.GetNextChild(root, cookie)

            if first_build:
                for item in top_level_items:
                    self.tree.Expand(item)
                self._tree_has_been_populated = True
            else:
                for data_idx, items in self.data_to_tree_items.items():
                    code = self.rows[data_idx]["values"].get("req_code", "").strip()
                    if code in expanded_codes:
                        for item in items:
                            if item.IsOk():
                                self.tree.Expand(item)

            target_idx = None
            if selected_code in code_to_index:
                target_idx = code_to_index[selected_code]
            elif 0 <= self.grid.GetGridCursorRow() < len(self.filtered_indices):
                target_idx = self.filtered_indices[self.grid.GetGridCursorRow()]
            if target_idx is not None:
                for item in self.data_to_tree_items.get(target_idx, []):
                    if item.IsOk():
                        self._reveal_tree_item(item)
                        break
        finally:
            self._suppress_tree_event = previous_suppression

    def _reveal_tree_item(self, item):
        """Expand ancestors, scroll to and select a tree item."""
        root = self.tree.GetRootItem()
        parent = self.tree.GetItemParent(item)
        while parent.IsOk() and parent != root:
            if not self.tree.IsExpanded(parent):
                self.tree.Expand(parent)
            parent = self.tree.GetItemParent(parent)
        self.tree.EnsureVisible(item)
        self.tree.SelectItem(item)

    def _select_tree_item(self, data_idx: int | None):
        if data_idx is None:
            return
        previous_suppression = self._suppress_tree_event
        self._suppress_tree_event = True
        try:
            for item in self.data_to_tree_items.get(data_idx, []):
                if not item.IsOk():
                    continue
                self._reveal_tree_item(item)
                break
        finally:
            self._suppress_tree_event = previous_suppression

    def _select_grid_row(self, data_idx: int):
        """Show a requirement in the grid, clearing filters if it is hidden."""
        if data_idx not in self.filtered_indices:
            self.txt_search.ChangeValue("")
            self.choice_filter_col.SetSelection(0)
            self._refresh_grid_view()
        if data_idx not in self.filtered_indices:
            return

        row = self.filtered_indices.index(data_idx)
        last_col = max(self.grid.GetNumberCols() - 1, 0)
        title_col = self.display_columns.index("title") if "title" in self.display_columns else min(1, last_col)
        self.grid.SelectBlock(row, 0, row, last_col, False)
        self.grid.MakeCellVisible(row, title_col)
        self.grid.SetGridCursor(row, title_col)

    def _on_tree_sel_changed(self, event):
        if self._suppress_tree_event or self._syncing_selection:
            event.Skip()
            return
        item = event.GetItem()
        data_idx = self.tree_item_to_data.get(item)
        if data_idx is None:
            event.Skip()
            return

        self._syncing_selection = True
        try:
            self._select_grid_row(data_idx)
        finally:
            self._syncing_selection = False
        self._update_status_bar()
        event.Skip()

    def _on_tree_item_activated(self, event):
        if self._suppress_tree_event:
            return
        data_idx = self.tree_item_to_data.get(event.GetItem())
        if data_idx is None:
            return
        self._syncing_selection = True
        try:
            self._select_grid_row(data_idx)
        finally:
            self._syncing_selection = False
        self.on_edit_text(None)
        event.Skip()

    def _on_grid_select_cell(self, event):
        if self._suppress_cell_event or self._syncing_selection:
            event.Skip()
            return
        row = event.GetRow()
        if 0 <= row < len(self.filtered_indices):
            self._select_tree_item(self.filtered_indices[row])
        event.Skip()

    def on_expand_tree(self, event):
        for item in self._iter_tree_items():
            if item.IsOk():
                self.tree.Expand(item)

    def on_collapse_tree(self, event):
        for item in reversed(list(self._iter_tree_items())):
            if item.IsOk() and self.tree.GetChildrenCount(item) > 0:
                self.tree.Collapse(item)

    def on_toggle_tree(self, event):
        self.tree_visible = not self.tree_visible
        if self.tree_visible:
            self.splitter.SplitVertically(self.tree_panel, self.grid_panel, self.tree_sash_pos)
            self.splitter.SetMinimumPaneSize(240)
            self.splitter.SetSashGravity(0.0)
        else:
            if self.splitter.IsSplit():
                self.tree_sash_pos = self.splitter.GetSashPosition()
                self.splitter.Unsplit(self.tree_panel)
        self.mi_toggle_tree.Check(self.tree_visible)
        wx.CallAfter(self._auto_stretch_columns)

    def _on_tree_sash_changed(self, event):
        if self.splitter.IsSplit():
            self.tree_sash_pos = self.splitter.GetSashPosition()
        event.Skip()

    def _on_system_colour_changed(self, event):
        if self.repo_path:
            self._refresh_grid_view()
        event.Skip()

    def _style_cell(
        self,
        grid_r: int,
        c_idx: int,
        col_name: str,
        val: str,
        is_deleted: bool = False,
        status: str = "",
    ):
        font = self.grid.GetDefaultCellFont()
        font.SetStrikethrough(is_deleted and col_name != "status")
        self.grid.SetCellFont(grid_r, c_idx, font)

        colour_spec = _status_colour_spec(status or (val if col_name == "status" else ""))
        self.grid.SetCellBackgroundColour(grid_r, c_idx, _as_wx_colour(colour_spec["row"]))

        if col_name in ("id", "req_code", "parents", "children"):
            self.grid.SetReadOnly(grid_r, c_idx, True)
            return

        if col_name == "status":
            self.grid.SetCellBackgroundColour(grid_r, c_idx, _as_wx_colour(colour_spec["status_bg"]))
            self.grid.SetCellTextColour(grid_r, c_idx, _as_wx_colour(colour_spec["status_fg"]))
            self.grid.SetCellEditor(grid_r, c_idx, gridlib.GridCellChoiceEditor(STATUS_CHOICES, allowOthers=True))

    def _auto_stretch_columns(self):
        num_cols = self.grid.GetNumberCols()
        if num_cols == 0:
            return
        self.grid.AutoSizeColumns(setAsMin=False)
        available = self.grid.GetClientSize().GetWidth() - self.grid.GetRowLabelSize() - 4
        if available <= 0:
            return
        total = sum(self.grid.GetColSize(c) for c in range(num_cols))
        if total < available:
            extra = (available - total) // num_cols
            for c in range(num_cols):
                self.grid.SetColSize(c, self.grid.GetColSize(c) + extra)

    def _on_grid_resize(self, event):
        event.Skip()
        wx.CallAfter(self._auto_stretch_columns)

    def _update_status_bar(self):
        total = len(self.rows)
        self.SetStatusText(f"Total: {total} requirement{'s' if total != 1 else ''}", 0)

        s_counts = {s: 0 for s in STATUS_CHOICES}
        for r in self.rows:
            sv = r["values"].get("status", "").strip()
            for s in STATUS_CHOICES:
                if sv.lower() == s.lower():
                    s_counts[s] += 1

        s_parts = [f"{k}: {s_counts[k]}" for k in ("Draft", "Active")]
        for extra in ("In Review", "Deferred", "Deleted"):
            if s_counts[extra] > 0:
                s_parts.append(f"{extra}: {s_counts[extra]}")
        status_text = f"Status — {' | '.join(s_parts)}"

        selected_idx = self._get_selected_data_index()
        if selected_idx is not None:
            code = self.rows[selected_idx]["values"].get("req_code", "").strip()
            if code:
                status_text += f"  |  Selected: {code}"
        self.SetStatusText(status_text, 1)

    def _generate_next_req_code(self) -> str:
        max_num = 0
        pad_width = 3
        pattern = re.compile(r"^REQ-(\d+)$", re.IGNORECASE)
        for r in self.rows:
            code = r["values"].get("req_code", "").strip()
            m = pattern.match(code)
            if m:
                digits = m.group(1)
                num = int(digits)
                if num > max_num:
                    max_num = num
                if len(digits) > pad_width:
                    pad_width = len(digits)
        next_num = max_num + 1
        return f"REQ-{next_num:0{pad_width}d}"

    def _get_selected_data_index(self) -> int | None:
        sel = self.grid.GetSelectedRows()
        grid_r = sel[0] if sel else self.grid.GetGridCursorRow()
        if grid_r < 0 or grid_r >= len(self.filtered_indices):
            return None
        return self.filtered_indices[grid_r]

    def _on_cell_changed(self, event):
        if self._suppress_cell_event:
            return
        grid_r = event.GetRow()
        c_idx = event.GetCol()
        if grid_r < 0 or grid_r >= len(self.filtered_indices):
            return
        col_name = self.display_columns[c_idx]
        if col_name in ("id", "req_code", "parents", "children"):
            return

        data_idx = self.filtered_indices[grid_r]
        new_val = self.grid.GetCellValue(grid_r, c_idx)

        self.rows[data_idx]["values"][col_name] = new_val
        status = self.rows[data_idx]["values"].get("status", "").strip()
        self._style_cell(grid_r, c_idx, col_name, new_val, self._is_deleted_row(self.rows[data_idx]), status)
        self._set_dirty(True)
        self._update_status_bar()
        if col_name in ("req_code", "title", "status"):
            wx.CallAfter(self._refresh_grid_view)

    def _on_header_click(self, event):
        col = event.GetCol()
        if col < 0:
            event.Skip()
            return
        if self.sort_col_idx == col:
            self.sort_ascending = not self.sort_ascending
        else:
            self.sort_col_idx = col
            self.sort_ascending = True
        self._refresh_grid_view()

    def _on_cell_dclick(self, event):
        grid_r = event.GetRow()
        c_idx = event.GetCol()
        if grid_r < 0 or c_idx < 0 or c_idx >= len(self.display_columns):
            event.Skip()
            return
        col_name = self.display_columns[c_idx]
        if col_name == "parents":
            self.on_edit_relations("parents")
            return
        if col_name == "children":
            self.on_edit_relations("children")
            return
        if col_name in ("title", "notes"):
            self.on_edit_text(None)
            return
        event.Skip()

    def on_add_row(self, event):
        if not self.repo_path:
            return
        next_code = self._generate_next_req_code()
        vals = {c: "" for c in self.db_columns}
        vals["req_code"] = next_code
        if "status" in vals:
            vals["status"] = "Draft"

        self.rows.append(
            {
                "rowid": None,
                "filename": _requirement_filename(vals.get("req_code", "")),
                "values": vals,
            }
        )
        self._set_dirty(True)
        self._refresh_grid_view()

        new_data_idx = len(self.rows) - 1
        if new_data_idx in self.filtered_indices:
            grid_r = self.filtered_indices.index(new_data_idx)
            title_col = self.display_columns.index("title") if "title" in self.display_columns else 1
            self.grid.MakeCellVisible(grid_r, title_col)
            self.grid.SetGridCursor(grid_r, title_col)

    def on_duplicate_row(self, event):
        if not self.repo_path:
            return
        data_idx = self._get_selected_data_index()
        if data_idx is None:
            wx.MessageBox("Select a requirement row to duplicate.", "No Row Selected", wx.OK | wx.ICON_INFORMATION)
            return

        src = self.rows[data_idx]["values"]
        next_code = self._generate_next_req_code()
        vals = dict(src)
        if "id" in vals:
            vals["id"] = ""
        vals["req_code"] = next_code

        self.rows.append(
            {
                "rowid": None,
                "filename": _requirement_filename(vals.get("req_code", "")),
                "values": vals,
            }
        )
        self._set_dirty(True)
        self._refresh_grid_view()

        new_data_idx = len(self.rows) - 1
        if new_data_idx in self.filtered_indices:
            grid_r = self.filtered_indices.index(new_data_idx)
            title_col = self.display_columns.index("title") if "title" in self.display_columns else 1
            self.grid.MakeCellVisible(grid_r, title_col)
            self.grid.SetGridCursor(grid_r, title_col)

    def on_delete_row(self, event):
        if not self.repo_path:
            return
        data_idx = self._get_selected_data_index()
        if data_idx is None:
            return

        if self.grid.IsCellEditControlShown():
            self.grid.HideCellEditControl()

        row_vals = self.rows[data_idx]["values"]
        if "status" in row_vals and row_vals["status"].strip().lower() != "deleted":
            row_vals["status"] = "Deleted"
            self._set_dirty(True)
            self._refresh_grid_view()

    def on_edit_text(self, event):
        if not self.repo_path:
            return
        data_idx = self._get_selected_data_index()
        if data_idx is None:
            return
        c_idx = self.grid.GetGridCursorCol()
        if c_idx < 0 or c_idx >= len(self.display_columns):
            c_idx = self.display_columns.index("notes") if "notes" in self.display_columns else 0
        col_name = self.display_columns[c_idx]
        if col_name in ("id", "req_code", "parents", "children"):
            col_name = "notes" if "notes" in self.display_columns else "title"
            c_idx = self.display_columns.index(col_name)

        req_code = self.rows[data_idx]["values"].get("req_code", "")
        current_val = self.rows[data_idx]["values"].get(col_name, "")
        dlg = MultiLineTextDialog(self, f"Edit {col_name} ({req_code})", current_val)
        if dlg.ShowModal() == wx.ID_OK:
            new_val = dlg.get_text()
            if new_val != current_val:
                self.rows[data_idx]["values"][col_name] = new_val
                self._set_dirty(True)
                self._refresh_grid_view()
        dlg.Destroy()

    def _has_path(self, start_code: str, target_code: str) -> bool:
        """Returns True if target_code is reachable from start_code following child -> parent edges."""
        visited = set()
        stack = [start_code]
        while stack:
            curr = stack.pop()
            if curr == target_code:
                return True
            if curr in visited:
                continue
            visited.add(curr)
            for (c, p) in self.parent_links:
                if c == curr and p not in visited:
                    stack.append(p)
        return False

    def on_edit_relations(self, mode: str):
        if not self.repo_path:
            return
        if self.grid.IsCellEditControlShown():
            self.grid.SaveEditControlValue()
            self.grid.HideCellEditControl()

        data_idx = self._get_selected_data_index()
        if data_idx is None:
            wx.MessageBox("Select a requirement row first.", "No Row Selected", wx.OK | wx.ICON_INFORMATION)
            return

        row_vals = self.rows[data_idx]["values"]
        req_code = row_vals.get("req_code", "").strip()
        req_title = row_vals.get("title", "").strip()
        if not req_code:
            wx.MessageBox(
                "Please assign a non-empty req_code before linking parents or children.",
                "Missing Requirement Code",
                wx.OK | wx.ICON_WARNING,
            )
            return

        # Build candidate list excluding self and preventing direct/indirect cycles
        candidates: list[tuple[str, str]] = []
        for r in self.rows:
            other_code = r["values"].get("req_code", "").strip()
            other_title = r["values"].get("title", "").strip()
            if not other_code or other_code == req_code:
                continue
            if mode == "parents":
                # Adding edge (req_code -> other_code) would create cycle if other_code already reaches req_code
                if self._has_path(other_code, req_code):
                    continue
            else:
                # Adding edge (other_code -> req_code) would create cycle if req_code already reaches other_code
                if self._has_path(req_code, other_code):
                    continue
            candidates.append((other_code, other_title))

        candidates.sort(key=lambda item: item[0].lower())
        if not candidates:
            wx.MessageBox(
                "No other valid requirements are available to link.",
                "No Candidates",
                wx.OK | wx.ICON_INFORMATION,
            )
            return

        current_related = set(
            self._get_parents_for(req_code) if mode == "parents" else self._get_children_for(req_code)
        )

        dlg = RelationEditorDialog(self, req_code, req_title, mode, candidates, current_related)
        if dlg.ShowModal() == wx.ID_OK:
            chosen = set(dlg.get_selected_codes())
            if chosen != current_related:
                if mode == "parents":
                    self.parent_links = {(c, p) for (c, p) in self.parent_links if c != req_code}
                    for p_code in chosen:
                        self.parent_links.add((req_code, p_code))
                else:
                    self.parent_links = {(c, p) for (c, p) in self.parent_links if p != req_code}
                    for c_code in chosen:
                        self.parent_links.add((c_code, req_code))
                self._set_dirty(True)
                self._refresh_grid_view()
        dlg.Destroy()

    def on_reload(self, event):
        if not self.repo_path:
            return
        if self.dirty:
            res = wx.MessageBox(
                "Discard all unsaved changes and reload from the repository?",
                "Confirm Reload",
                wx.YES_NO | wx.ICON_WARNING,
            )
            if res != wx.YES:
                return
        self.load_requirements()

    def on_save_changes(self, event):
        self.save_changes()

    def save_changes(self) -> bool:
        if not self.repo_path:
            return False

        if self.grid.IsCellEditControlShown():
            self.grid.SaveEditControlValue()
            self.grid.HideCellEditControl()

        # Validate non-empty title & unique req_code
        seen_codes: set[str] = set()
        valid_codes: set[str] = set()
        for idx, r in enumerate(self.rows, start=1):
            code = r["values"].get("req_code", "").strip()
            title = r["values"].get("title", "").strip()
            if not code:
                wx.MessageBox(f"Row {idx} is missing a req_code.", "Validation Error", wx.OK | wx.ICON_ERROR)
                return False
            if not title:
                wx.MessageBox(f"Requirement '{code}' must have a non-empty title.", "Validation Error", wx.OK | wx.ICON_ERROR)
                return False
            key = code.lower()
            if key in seen_codes:
                wx.MessageBox(f"Duplicate req_code found: '{code}'.", "Validation Error", wx.OK | wx.ICON_ERROR)
                return False
            seen_codes.add(key)
            valid_codes.add(code)

        clean_links = {
            (child, parent)
            for (child, parent) in self.parent_links
            if child in valid_codes and parent in valid_codes and child != parent
        }
        try:
            _write_markdown_rows(self.repo_path, self.rows, clean_links)
        except OSError as exc:
            wx.MessageBox(f"Failed to write Markdown files:\n{exc}", "Save Error", wx.OK | wx.ICON_ERROR)
            return False

        ok, error = _commit_markdown_changes(self.repo_path, "Update requirements from pyreqs")
        if not ok:
            wx.MessageBox(f"Failed to commit changes:\n{error}", "Save Error", wx.OK | wx.ICON_ERROR)
            return False

        self.parent_links = clean_links
        self.load_requirements()
        return True

    def on_export_csv(self, event):
        if not self.repo_path:
            return
        if self.grid.IsCellEditControlShown():
            self.grid.SaveEditControlValue()
            self.grid.HideCellEditControl()

        with wx.FileDialog(
            self,
            "Export Requirements to CSV",
            defaultFile="requirements.csv",
            wildcard="CSV Files (*.csv)|*.csv|All Files (*.*)|*.*",
            style=wx.FD_SAVE | wx.FD_OVERWRITE_PROMPT,
        ) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            path = dlg.GetPath()

        try:
            with open(path, "w", newline="", encoding="utf-8") as f:
                writer = csv.writer(f)
                writer.writerow(self.display_columns)
                for data_idx in self.filtered_indices:
                    row_dict = self.rows[data_idx]
                    writer.writerow([self._get_cell_display_value(row_dict, c) for c in self.display_columns])
            wx.MessageBox(f"Exported {len(self.filtered_indices)} row(s) to {path}.", "Export Complete", wx.OK | wx.ICON_INFORMATION)
        except OSError as e:
            wx.MessageBox(f"Failed to export CSV:\n{e}", "Export Error", wx.OK | wx.ICON_ERROR)

    def on_generate_pdf(self, event):
        if not self.repo_path:
            return
        if self.grid.IsCellEditControlShown():
            self.grid.SaveEditControlValue()
            self.grid.HideCellEditControl()

        with wx.FileDialog(
            self,
            "Generate PDF Requirements Document",
            defaultFile="requirements.pdf",
            wildcard="PDF Files (*.pdf)|*.pdf|All Files (*.*)|*.*",
            style=wx.FD_SAVE | wx.FD_OVERWRITE_PROMPT,
        ) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            path = dlg.GetPath().strip()
        if not path:
            return

        try:
            document = _PdfDocument()
            _build_requirements_pdf(document, self.rows, self.parent_links, self.repo_path)
            document.save(path)
        except (OSError, UnicodeError, ValueError) as exc:
            wx.MessageBox(f"Failed to generate PDF:\n{exc}", "PDF Error", wx.OK | wx.ICON_ERROR)
            return
        wx.MessageBox(
            f"Generated PDF document with {len(self.rows)} requirement(s):\n{path}",
            "PDF Generated",
            wx.OK | wx.ICON_INFORMATION,
        )

    def on_import_csv(self, event):
        if not self.repo_path:
            return
        if not self._confirm_discard_changes():
            return

        with wx.FileDialog(
            self,
            "Import Requirements from CSV",
            wildcard="CSV Files (*.csv)|*.csv|All Files (*.*)|*.*",
            style=wx.FD_OPEN | wx.FD_FILE_MUST_EXIST,
        ) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            path = dlg.GetPath()

        try:
            with open(path, "r", newline="", encoding="utf-8-sig") as f:
                reader = list(csv.reader(f))
            if not reader:
                return

            header = [h.strip().lower() for h in reader[0]]
            editable_cols = [c for c in self.db_columns if c != "id"]
            has_header = any(h in editable_cols or h in ("id", "parents", "children") for h in header)
            data_rows = reader[1:] if has_header else reader

            existing_codes = {r["values"].get("req_code", "").strip().lower() for r in self.rows}
            imported_count = 0
            skipped_count = 0
            pending_parent_links: list[tuple[str, str]] = []

            for raw in data_rows:
                if not any(cell.strip() for cell in raw):
                    continue
                row_map = {}
                if has_header:
                    for idx, col_name in enumerate(header):
                        if idx < len(raw):
                            row_map[col_name] = raw[idx].strip()
                else:
                    for idx, col_name in enumerate(editable_cols):
                        if idx < len(raw):
                            row_map[col_name] = raw[idx].strip()

                code = row_map.get("req_code", "").strip()
                if not code:
                    code = self._generate_next_req_code()
                if code.lower() in existing_codes:
                    skipped_count += 1
                    continue

                vals = {col: "" for col in self.db_columns}
                vals["req_code"] = code
                vals["title"] = row_map.get("title", "").strip() or f"Imported {code}"
                vals["reference"] = row_map.get("reference", "").strip()
                vals["status"] = row_map.get("status", "").strip() or "Draft"
                vals["notes"] = row_map.get("notes", "").strip()
                self.rows.append(
                    {
                        "rowid": None,
                        "filename": _requirement_filename(code),
                        "values": vals,
                    }
                )
                existing_codes.add(code.lower())
                imported_count += 1

                parents_raw = row_map.get("parents", "")
                if parents_raw:
                    for p in parents_raw.split(","):
                        p_clean = p.strip()
                        if p_clean and p_clean != code:
                            pending_parent_links.append((code, p_clean))

            for c_code, p_code in pending_parent_links:
                if p_code.lower() in existing_codes:
                    self.parent_links.add((c_code, p_code))

            self._set_dirty(True)
            self._refresh_grid_view()
            wx.MessageBox(
                f"Imported {imported_count} requirement(s) into memory. "
                f"Skipped {skipped_count} duplicate(s). Use Save and Commit to write files.",
                "Import Complete",
                wx.OK | wx.ICON_INFORMATION,
            )
        except OSError as e:
            wx.MessageBox(f"Failed to import CSV:\n{e}", "Import Error", wx.OK | wx.ICON_ERROR)

    def on_show_documentation(self, event):
        dialog = DocumentationDialog(self)
        dialog.ShowModal()
        dialog.Destroy()

    def _focus_search(self, event):
        if self.txt_search.IsEnabled():
            self.txt_search.SetFocus()
            self.txt_search.SelectAll()

    def _on_clear_filter(self, event):
        self.txt_search.SetValue("")
        self.choice_filter_col.SetSelection(0)
        self._refresh_grid_view()

    def _on_escape(self, event):
        if self.grid.IsCellEditControlShown():
            self.grid.HideCellEditControl()
        elif self.txt_search.GetValue():
            self._on_clear_filter(None)

    def on_close(self, event):
        if event.CanVeto() and not self._confirm_discard_changes():
            event.Veto()
            return
        event.Skip()


if __name__ == "__main__":
    app = wx.App(False)
    repo_arg = sys.argv[1] if len(sys.argv) > 1 else None
    frame = RequirementsEditor(initial_repo_path=repo_arg)
    frame.Show()
    app.MainLoop()
