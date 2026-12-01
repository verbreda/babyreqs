#!/usr/bin/env python3
from __future__ import annotations

import csv
import hashlib
import html
import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime


MIN_PYTHON = (3, 9)
REQUIRED_PYTHON_PACKAGES = {
    "wx": "wxPython",
    "yaml": "PyYAML",
}


def _runtime_check() -> None:
    """Fail fast with clear messages for unsupported runtime environments."""
    if sys.version_info < MIN_PYTHON:
        current = ".".join(str(part) for part in sys.version_info[:3])
        required = ".".join(str(part) for part in MIN_PYTHON)
        sys.stderr.write(
            f"pyreqs requires Python {required}+ (found {current}).\n"
        )
        raise SystemExit(1)

    missing = []
    for module_name, package_name in REQUIRED_PYTHON_PACKAGES.items():
        try:
            __import__(module_name)
        except Exception as exc:
            missing.append(f"  - {package_name} (import {module_name!r} failed: {exc})")

    if missing:
        sys.stderr.write(
            "pyreqs is missing required Python dependencies:\n"
            + "\n".join(missing)
            + "\n\nInstall them with:\n"
            + "  pip install wxPython PyYAML\n"
        )
        raise SystemExit(1)

    if shutil.which("git") is None:
        sys.stderr.write(
            "pyreqs requires git to be installed and available on PATH.\n"
        )
        raise SystemExit(1)


_runtime_check()

import wx
import wx.grid as gridlib
import wx.html
import yaml

try:
    import matplotlib

    matplotlib.use("Agg")
    from matplotlib.mathtext import math_to_image as _math_to_image
except Exception:  # pragma: no cover - optional rendering dependency
    _math_to_image = None


STATUS_CHOICES = ["Draft", "In Review", "Active", "Deferred", "Deleted"]

# Status color palette (light theme).
STATUS_COLOURS = {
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
}


def _status_colour_spec(status: str) -> dict[str, str]:
    normalized = next(
        (choice for choice in STATUS_CHOICES if choice.lower() == status.strip().lower()),
        "Unknown",
    )
    return STATUS_COLOURS[normalized]


def _as_wx_colour(hex_value: str) -> wx.Colour:
    return wx.Colour(
        int(hex_value[1:3], 16),
        int(hex_value[3:5], 16),
        int(hex_value[5:7], 16),
    )

# Demonstration dataset showcasing pyreqs features: hierarchy, statuses,
# Markdown/rationale, math formulas, and custom columns.
DEMO_SAMPLE_REQUIREMENTS = [
    {
        "id": "REQ-001",
        "title": "**Mission Control** system overview",
        "reference": "Concept of Operations, §1",
        "status": "Active",
        "rationale": "Provides the top-level scope for the demo.\n\n- Defines system boundaries\n- Anchors child requirements",
        "notes": "This sample demonstrates *Markdown*, hierarchy, custom columns, and math.\n\nInline math: $T_{orbit}=90\\,min$",
        "owner": "Systems",
        "priority": "High",
        "verification": "Review",
    },
    {
        "id": "REQ-002",
        "title": "Telemetry ingestion shall support **burst** data",
        "reference": "ICD-TM-02, §3.1",
        "status": "Active",
        "rationale": "Ground operators need near-real-time visibility during maneuvers.",
        "notes": "Throughput target:\n\n$$R_{min} = 5 \\times 10^6\\,\\mathrm{bits/s}$$\n\n- Supports CCSDS frames\n- Includes backpressure handling",
        "owner": "Telemetry",
        "priority": "High",
        "verification": "Test",
    },
    {
        "id": "REQ-003",
        "title": "Command uplink shall require authentication",
        "reference": "SEC-01, §2.4",
        "status": "In Review",
        "rationale": "Prevents unauthorized command execution.\n\n> Security is a launch blocker.",
        "notes": "Planned controls:\n1. Mutual authentication\n2. Command sequence counter\n3. Audit logging",
        "owner": "Security",
        "priority": "Critical",
        "verification": "Analysis",
    },
    {
        "id": "REQ-004",
        "title": "Operator UI shall display `live` alarm status",
        "reference": "UI-SPEC-07, §4",
        "status": "Draft",
        "rationale": "Operators must detect off-nominal conditions quickly.",
        "notes": "UI should show:\n- Alarm severity\n- Timestamp\n- Acknowledgement state\n\nColor coding follows status conventions.",
        "owner": "UX",
        "priority": "Medium",
        "verification": "Demo",
    },
    {
        "id": "REQ-005",
        "title": "Data archive retention policy",
        "reference": "OPS-RET-03",
        "status": "Deferred",
        "rationale": "Retention duration depends on mission phase and storage cost.\n\nCost model: $$C = k \\cdot V$$",
        "notes": "Deferred pending storage vendor selection.",
        "owner": "Operations",
        "priority": "Low",
        "verification": "Inspection",
    },
    {
        "id": "REQ-006",
        "title": "Legacy CSV import mode *(deprecated)*",
        "reference": "MIG-CSV-01",
        "status": "Deleted",
        "rationale": "Replaced by validated import workflow.",
        "notes": "Kept as a deleted record for audit/history demonstration.",
        "owner": "Data",
        "priority": "Low",
        "verification": "N/A",
    },
]

DEMO_SAMPLE_PARENT_LINKS = [
    ("REQ-002", "REQ-001"),
    ("REQ-003", "REQ-001"),
    ("REQ-004", "REQ-001"),
    ("REQ-005", "REQ-002"),
    ("REQ-006", "REQ-002"),
]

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


def _requirement_filename(req_id: str) -> str:
    """Build a filename that always matches REQ_*.yaml."""
    sanitized = re.sub(r"[^A-Za-z0-9._-]+", "_", req_id.strip()).replace("-", "_").strip("._")
    if sanitized[:4].upper() == REQUIREMENT_FILE_PREFIX:
        stem = f"{REQUIREMENT_FILE_PREFIX}{sanitized[4:]}"
    elif (
        sanitized[:3].upper() == "REQ"
        and (len(sanitized) == 3 or sanitized[3].isdigit())
    ):
        stem = f"{REQUIREMENT_FILE_PREFIX}{sanitized[3:].lstrip('_')}"
    else:
        stem = f"{REQUIREMENT_FILE_PREFIX}{sanitized}" if sanitized else f"{REQUIREMENT_FILE_PREFIX}requirement"
    return f"{stem}.yaml"


def _is_requirement_filename(filename: str) -> bool:
    return filename.startswith(REQUIREMENT_FILE_PREFIX) and filename.endswith(".yaml")


def _stringify(value) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (list, tuple)):
        return ", ".join(_stringify(item) for item in value)
    return str(value)


def _read_requirement_yaml(path: str) -> dict:
    with open(path, "r", encoding="utf-8") as handle:
        data = yaml.safe_load(handle.read())
    if data is None:
        data = {}
    if not isinstance(data, dict):
        raise ValueError("requirement YAML must be a mapping")
    return data


def _is_requirement_file(path: str) -> bool:
    """Return True only for YAML files with a requirement schema."""
    try:
        data = _read_requirement_yaml(path)
    except (OSError, UnicodeError, yaml.YAMLError, ValueError):
        return False
    return "id" in data


def _migrate_legacy_requirement_filenames(repo_path: str) -> None:
    """Migrate legacy requirement files to REQ_*.yaml.

    Supports:
    - REQ-001.md / REQ_001.md with YAML front matter
    - REQ-001.yaml / REQ_001.yml
    """
    if not os.path.isdir(repo_path):
        return
    for filename in sorted(os.listdir(repo_path)):
        lower = filename.lower()
        is_md = lower.startswith("req") and lower.endswith(".md") and filename[:4].upper() in {"REQ-", "REQ_"}
        is_yaml = lower.startswith("req") and lower.endswith((".yaml", ".yml")) and filename[:4].upper() in {"REQ-", "REQ_"}
        if not (is_md or is_yaml):
            continue
        source = os.path.join(repo_path, filename)
        if not os.path.isfile(source):
            continue
        try:
            if is_md:
                with open(source, "r", encoding="utf-8") as handle:
                    meta, notes = _split_front_matter_compat(handle.read())
                data = dict(meta)
                if notes and not str(data.get("notes", "")).strip():
                    data["notes"] = notes
            else:
                data = _read_requirement_yaml(source)
        except (OSError, UnicodeError, yaml.YAMLError, ValueError):
            continue
        req_id = _stringify(data.get("id")).strip()
        if not req_id:
            continue
        target_name = _requirement_filename(req_id or filename)
        target = os.path.join(repo_path, target_name)
        suffix = 1
        while os.path.exists(target) and os.path.abspath(target) != os.path.abspath(source):
            base, ext = os.path.splitext(target_name)
            target_name = f"{base}_{suffix}{ext}"
            target = os.path.join(repo_path, target_name)
            suffix += 1

        with open(target, "w", encoding="utf-8", newline="\n") as handle:
            yaml.safe_dump(data, handle, sort_keys=False, allow_unicode=True, default_flow_style=False)
        if os.path.abspath(target) != os.path.abspath(source):
            os.remove(source)


def _split_front_matter_compat(text: str) -> tuple[dict, str]:
    """Compatibility parser for legacy Markdown+YAML requirement files."""
    text = text.lstrip("\ufeff")
    if not text.startswith("---"):
        raise ValueError("missing YAML front matter")
    lines = text.splitlines()
    if lines[0].strip() != "---":
        raise ValueError("invalid YAML front matter opening delimiter")
    for index in range(1, len(lines)):
        if lines[index].strip() == "---":
            raw_meta = "\n".join(lines[1:index])
            notes = "\n".join(lines[index + 1 :]).strip()
            meta = yaml.safe_load(raw_meta) if raw_meta.strip() else {}
            if meta is None:
                meta = {}
            if not isinstance(meta, dict):
                raise ValueError("YAML front matter must be a mapping")
            return meta, notes
    raise ValueError("unterminated YAML front matter")


_KNOWN_META_KEYS = {"id", "title", "reference", "status", "rationale", "parents", "notes"}


def _load_requirement_rows(repo_path: str) -> tuple[list[dict], set[tuple[str, str]], list[str], list[str]]:
    """Load requirements from YAML files.

    Returns rows, parent links, warnings, and discovered custom column names.
    """
    rows: list[dict] = []
    parent_links: set[tuple[str, str]] = set()
    warnings: list[str] = []
    custom_columns: list[str] = []
    seen_custom: set[str] = set()
    if not os.path.isdir(repo_path):
        return rows, parent_links, warnings, custom_columns

    for filename in sorted(os.listdir(repo_path)):
        if not _is_requirement_filename(filename):
            continue
        path = os.path.join(repo_path, filename)
        if not os.path.isfile(path):
            continue
        try:
            meta = _read_requirement_yaml(path)
            for key in meta.keys():
                k = str(key).strip()
                if not k or k in _KNOWN_META_KEYS or k in seen_custom:
                    continue
                seen_custom.add(k)
                custom_columns.append(k)
            values = {key: _stringify(meta.get(key)) for key in RequirementsEditor.BASE_COLUMNS}
            for col in custom_columns:
                values[col] = _stringify(meta.get(col))
            req_id = values.get("id", "").strip()
            if not req_id:
                raise ValueError("missing id")
            rows.append({"rowid": None, "filename": filename, "values": values})
            parents_meta = meta.get("parents") or []
            if isinstance(parents_meta, str):
                parents_meta = [part.strip() for part in parents_meta.split(",")]
            for parent in parents_meta:
                parent_code = _stringify(parent).strip()
                if parent_code and parent_code != req_id:
                    parent_links.add((req_id, parent_code))
        except (OSError, UnicodeError, yaml.YAMLError, ValueError) as exc:
            warnings.append(f"{filename}: {exc}")

    # Ensure all rows have all discovered custom columns.
    for row in rows:
        for col in custom_columns:
            row["values"].setdefault(col, "")

    rows.sort(
        key=lambda row: (
            row["values"].get("id", "").lower(),
            row["values"].get("id", ""),
        )
    )
    for row_number, row in enumerate(rows, start=1):
        row["rowid"] = str(row_number)
    return rows, parent_links, warnings, custom_columns


def _write_requirement_rows(repo_path: str, rows: list[dict], parent_links: set[tuple[str, str]]) -> None:
    """Replace all requirement YAML files with the supplied in-memory rows."""
    os.makedirs(repo_path, exist_ok=True)
    used_names: set[str] = set()
    desired_files: set[str] = set()

    for row in rows:
        values = row["values"]
        req_id = values.get("id", "").strip()
        proposed = row.get("filename") or _requirement_filename(req_id)
        if not _is_requirement_filename(proposed):
            proposed = _requirement_filename(req_id)
        if proposed.lower() in {name.lower() for name in used_names}:
            proposed = _requirement_filename(req_id)
        index = 1
        base, ext = os.path.splitext(proposed)
        while proposed.lower() in {name.lower() for name in used_names}:
            proposed = f"{base}_{index}{ext}"
            index += 1
        used_names.add(proposed)
        desired_files.add(proposed)
        row["filename"] = proposed

        meta = {
            "id": req_id,
            "title": values.get("title", "").strip(),
            "reference": values.get("reference", "").strip(),
            "status": values.get("status", "").strip() or "Draft",
            "rationale": values.get("rationale", "").strip(),
            "parents": sorted(
                {parent for (child, parent) in parent_links if child == req_id},
                key=str.lower,
            ),
            "notes": values.get("notes", "").strip(),
        }
        # Persist custom columns, preserving insertion order.
        for key, value in values.items():
            if key in _KNOWN_META_KEYS or key in meta:
                continue
            meta[key] = str(value).strip()

        with open(os.path.join(repo_path, proposed), "w", encoding="utf-8", newline="\n") as handle:
            yaml.safe_dump(meta, handle, sort_keys=False, allow_unicode=True, default_flow_style=False)

    for filename in os.listdir(repo_path):
        if not _is_requirement_filename(filename) or filename in desired_files:
            continue
        path = os.path.join(repo_path, filename)
        if os.path.isfile(path):
            os.remove(path)


def _commit_requirement_changes(repo_path: str, message: str) -> tuple[bool, str]:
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


_MATH_IMAGE_CACHE: dict[str, str] = {}
_MARKDOWN_RENDER_CACHE: dict[tuple[str, int, bool, str], tuple[str, int]] = {}


def _markdown_cache_dir() -> str:
    path = os.path.join(tempfile.gettempdir(), "pyreqs-md-cache")
    os.makedirs(path, exist_ok=True)
    return path


def _render_math_image(formula: str, display: bool) -> str | None:
    if _math_to_image is None:
        return None
    key = hashlib.sha1(f"{display}:{formula}".encode("utf-8")).hexdigest()
    cached = _MATH_IMAGE_CACHE.get(key)
    if cached and os.path.isfile(cached):
        return cached
    path = os.path.join(_markdown_cache_dir(), f"math_{key}.png")
    if not os.path.isfile(path):
        try:
            expr = formula.strip()
            if not expr:
                return None
            if not (expr.startswith("$") and expr.endswith("$")):
                expr = f"${expr}$"
            buf = io.BytesIO()
            _math_to_image(expr, buf, format="png", dpi=140, color="black")
            with open(path, "wb") as handle:
                handle.write(buf.getvalue())
        except Exception:
            return None
    _MATH_IMAGE_CACHE[key] = path
    return path


def _render_markdown_html(text: str, fg_override: str | None = None) -> str:
    raw = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    if not raw.strip():
        return ""

    fg = fg_override or "#1F2328"
    muted = "#57606A"
    code_bg = "#F6F8FA"
    border = "#D0D7DE"

    placeholders: list[str] = []

    def ph(value: str) -> str:
        token = f"@@PYREQSPH{len(placeholders)}@@"
        placeholders.append(value)
        return token

    def math_repl(match: re.Match[str]) -> str:
        formula = match.group(1).strip()
        img = _render_math_image(formula, display=True)
        if img:
            return ph(
                f'<div style="margin:4px 0 4px 0;"><img src="{html.escape(img, quote=True)}" alt="{html.escape(formula, quote=True)}"></div>'
            )
        return ph(f'<div style="margin:4px 0 4px 0;"><code>{html.escape(formula)}</code></div>')

    # Block math $$...$$
    raw = re.sub(r"\$\$(.+?)\$\$", math_repl, raw, flags=re.DOTALL)

    lines = raw.split("\n")
    blocks: list[str] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        if not line.strip():
            i += 1
            continue
        if line.startswith("```"):
            i += 1
            code_lines: list[str] = []
            while i < len(lines) and not lines[i].startswith("```"):
                code_lines.append(lines[i])
                i += 1
            if i < len(lines) and lines[i].startswith("```"):
                i += 1
            code = html.escape("\n".join(code_lines))
            blocks.append(
                f'<div style="margin:4px 0 4px 0; padding:4px; background-color:{code_bg}; border:1px solid {border};">'
                f"<pre><code>{code}</code></pre></div>"
            )
            continue

        heading = re.match(r"^(#{1,6})\s+(.*)$", line)
        if heading:
            level = len(heading.group(1))
            size = max(10, 16 - (level - 1) * 2)
            blocks.append(
                f'<div style="font-size:{size}px; font-weight:bold; margin:4px 0 2px 0;">{_render_markdown_inline(heading.group(2), ph)}</div>'
            )
            i += 1
            continue

        if re.match(r"^\s*([-*])\s+", line):
            items: list[str] = []
            while i < len(lines) and re.match(r"^\s*([-*])\s+", lines[i]):
                item = re.sub(r"^\s*([-*])\s+", "", lines[i])
                items.append(f"<li>{_render_markdown_inline(item, ph)}</li>")
                i += 1
            blocks.append(f'<ul style="margin:2px 0 2px 16px;">{"".join(items)}</ul>')
            continue

        if re.match(r"^\s*\d+\.\s+", line):
            items = []
            while i < len(lines) and re.match(r"^\s*\d+\.\s+", lines[i]):
                item = re.sub(r"^\s*\d+\.\s+", "", lines[i])
                items.append(f"<li>{_render_markdown_inline(item, ph)}</li>")
                i += 1
            blocks.append(f'<ol style="margin:2px 0 2px 16px;">{"".join(items)}</ol>')
            continue

        if line.lstrip().startswith(">"):
            quote_lines: list[str] = []
            while i < len(lines) and lines[i].lstrip().startswith(">"):
                quote_lines.append(re.sub(r"^\s*>\s?", "", lines[i]))
                i += 1
            quote_html = "<br>".join(_render_markdown_inline(q, ph) for q in quote_lines)
            blocks.append(
                f'<div style="margin:4px 0 4px 0; padding-left:8px; border-left:3px solid {border}; color:{muted};">{quote_html}</div>'
            )
            continue

        para_lines = [line]
        i += 1
        while i < len(lines):
            nxt = lines[i]
            if (
                not nxt.strip()
                or nxt.startswith("```")
                or re.match(r"^(#{1,6})\s+", nxt)
                or re.match(r"^\s*([-*])\s+", nxt)
                or re.match(r"^\s*\d+\.\s+", nxt)
                or nxt.lstrip().startswith(">")
            ):
                break
            para_lines.append(nxt)
            i += 1
        para_html = "<br>".join(_render_markdown_inline(p, ph) for p in para_lines)
        blocks.append(f'<div style="margin:2px 0 2px 0;">{para_html}</div>')

    out = "\n".join(blocks)
    for idx, value in enumerate(placeholders):
        out = out.replace(f"@@PYREQSPH{idx}@@", value)
    return f'<div style="color:{fg}; font-family:Sans Serif; font-size:10pt;">{out}</div>'


def _render_markdown_inline(text: str, ph) -> str:
    s = text

    def inline_math_repl(match: re.Match[str]) -> str:
        formula = match.group(1).strip()
        img = _render_math_image(formula, display=False)
        if img:
            return ph(
                f'<img src="{html.escape(img, quote=True)}" alt="{html.escape(formula, quote=True)}" style="vertical-align:middle;">'
            )
        return ph(f"<code>{html.escape(formula)}</code>")

    # Inline math $...$, avoid $$ and be conservative.
    s = re.sub(r"(?<!\$)\$([^\n$]+?)\$(?!\$)", inline_math_repl, s)

    code_tokens: list[str] = []

    def code_repl(match: re.Match[str]) -> str:
        token = f"@@PYREQSCODE{len(code_tokens)}@@"
        code_tokens.append(f"<code>{html.escape(match.group(1))}</code>")
        return token

    s = re.sub(r"`([^`]+)`", code_repl, s)
    s = html.escape(s)
    s = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", lambda m: f'<span style="text-decoration:underline;">{m.group(1)}</span>', s)
    s = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", s)
    s = re.sub(r"\*([^*]+)\*", r"<i>\1</i>", s)
    s = re.sub(r"_([^_]+)_", r"<i>\1</i>", s)
    for idx, value in enumerate(code_tokens):
        s = s.replace(html.escape(f"@@PYREQSCODE{idx}@@"), value)
    return s


def _markdown_to_plain(text: str) -> str:
    s = (text or "").replace("\r\n", "\n")
    s = re.sub(r"\$\$(.+?)\$\$", r"\1", s, flags=re.DOTALL)
    s = re.sub(r"(?<!\$)\$([^\n$]+?)\$(?!\$)", r"\1", s)
    s = re.sub(r"`([^`]+)`", r"\1", s)
    s = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r"\1", s)
    s = re.sub(r"[*_#>]+", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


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
        colour_spec = _status_colour_spec(values.get("status", ""))
        document.add_heading(f"{req_id} - {title}", colour=colour_spec["tree"])
        document.add_field(
            "Status",
            values.get("status", "").strip() or "Draft",
            value_colour=colour_spec["status_fg"],
        )
        if values.get("reference", "").strip():
            document.add_field("Reference", values["reference"].strip())
        document.add_field(
            "Parents", ", ".join(sorted(parents_by_code.get(req_id, []), key=str.lower)) or "None"
        )
        document.add_field(
            "Children", ", ".join(sorted(children_by_code.get(req_id, []), key=str.lower)) or "None"
        )
        rationale = values.get("rationale", "").strip()
        if rationale:
            document.add_field("Rationale", rationale)
        notes = values.get("notes", "").strip()
        if notes:
            document.add_field("Notes", notes)


DOCUMENTATION = """# pyreqs Documentation

## Overview
pyreqs is a graphical editor for requirements stored as YAML files in a
git repository. Each requirement is one `REQ_*.yaml` file. Files that do not
match `REQ_*.yaml` are ignored, so `README.md` and other notes are safe to keep
alongside requirements.

## Repository file format
Each requirement file is a YAML mapping with requirement fields.

```yaml
id: REQ-001
title: Bridge shall support VLAN-aware forwarding
reference: IEEE 802.1Q-2022, Clause 6
status: Active
rationale: ''
parents:
  - REQ-002
notes: |
  Notes go here and may span multiple paragraphs.
```

Parent links are written into each child requirement's `parents` list. Child
links are derived automatically and are not duplicated in the files.

## Opening or creating repositories
- **Open Repository...** selects an existing git repository directory.
- **New Empty Repository...** creates and initializes a new repository with a
  `README.md` file.
- **Create Demo Requirements Repository...** generates a sample repo that demonstrates
  hierarchy, statuses, Markdown, rationale, math formulas, and custom columns.
- Legacy `REQ-*.md` (YAML front matter) and `REQ-*.yml` files are migrated to
  `REQ_*.yaml` when a repository is opened.

## Editing requirements
- The grid edits `reference`, `status`, and custom columns directly.
- `title`, `rationale`, and `notes` support multi-line Markdown (bold, italic, lists, code, quotes,
  headings, links) and math formulas using `$...$` or `$$...$$`.
- `id`, `parents`, `children`, `title`, `rationale`, and `notes` are read-only in the grid;
  use **Edit Text...** (or double-click `title`/`rationale`/`notes`) for multi-line editing.
- Use **Edit > Add Custom Column... / Remove Custom Column...** to manage user-defined columns.
  Custom columns are plain text (no Markdown rendering), stored in each requirement's YAML file, and included in CSV import/export.
- **Edit Parents...** and **Edit Children...** manage the hierarchy. Cycles are
  prevented.
- **Delete Selected** sets the status to `Deleted`; the YAML file is retained.
- **View > Show Deleted Requirements** toggles visibility of deleted requirements.
- The hierarchy tree on the left stays in sync with grid selection.

## Saving and history
- **Save and Commit** writes all requirement files and commits the changes in the
  repository with the message `Update requirements from pyreqs`.
- There is no separate uncommitted save state: saving means committing.
- **Discard / Reload** rereads the YAML requirement files from disk.
- Switching repositories prompts to save or discard unsaved changes.

## Status colors
- **Draft** - amber
- **In Review** - purple
- **Active** - green
- **Deferred** - yellow
- **Deleted** - red
- **Unknown** - neutral gray

Grid rows use a subtle tint, status cells use a high-contrast pair, and tree
labels use matching text colors. PDF output uses print-friendly light colors.

## CSV and PDF
- **Import CSV...** adds requirements in memory; use **Save and Commit** to write them.
- **Export CSV...** writes the currently visible rows and columns.
- **Generate PDF Document...** creates a formatted PDF with a status summary and
  one section per requirement.

## Keyboard shortcuts
- `Ctrl+O` - Open repository
- `Ctrl+N` - New empty repository
- `Ctrl+I` - Import CSV
- `Ctrl+Shift+E` - Export CSV
- `Ctrl+S` - Save and commit
- `Insert` - Add row
- `Ctrl+Shift+D` - Duplicate row
- `Ctrl+D` - Delete selected requirement
- `Ctrl+E` - Edit text
- `Ctrl+P` - Edit parents
- `Ctrl+Shift+P` - Edit children
- `Ctrl+R` - Discard / reload
- `Ctrl+T` - Show/hide tree
- `Ctrl+F` - Focus filter
- `F5` - Discard / reload
- `Esc` - Cancel cell edit or clear filter
- `F1` - Show this documentation
"""


class DocumentationDialog(wx.Dialog):
    def __init__(self, parent):
        super().__init__(
            parent,
            title="pyreqs Documentation",
            size=(860, 680),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
        )
        panel = wx.Panel(self)
        sizer = wx.BoxSizer(wx.VERTICAL)

        self.html_ctrl = wx.html.HtmlWindow(panel, style=wx.html.HW_SCROLLBAR_AUTO)
        self.html_ctrl.SetBorders(12)
        self.html_ctrl.SetPage(_render_markdown_html(DOCUMENTATION))
        sizer.Add(self.html_ctrl, 1, wx.EXPAND | wx.ALL, 10)
        panel.SetSizer(sizer)

        outer_sizer = wx.BoxSizer(wx.VERTICAL)
        outer_sizer.Add(panel, 1, wx.EXPAND)
        button_sizer = self.CreateButtonSizer(wx.CLOSE)
        if button_sizer:
            outer_sizer.Add(button_sizer, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)
        self.SetSizer(outer_sizer)

        self.Bind(wx.EVT_BUTTON, self._on_close, id=wx.ID_CLOSE)
        self.Bind(wx.EVT_CLOSE, self._on_close)
        self.SetEscapeId(wx.ID_CLOSE)
        self.CentreOnParent()

    def _on_close(self, event):
        if self.IsModal():
            self.EndModal(wx.ID_CLOSE)
        else:
            self.Destroy()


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

        hint = wx.StaticText(
            panel,
            label="Tip: Markdown supported (e.g. **bold**, lists, `$E=mc^2$`, `$$...$$`). Ctrl+Enter to apply.",
        )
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
        req_id: str,
        req_title: str,
        mode: str,
        candidates: list[tuple[str, str]],
        selected_codes: set[str],
    ):
        role_label = "Parent" if mode == "parents" else "Child"
        super().__init__(
            parent,
            title=f"Edit {role_label} Requirements for {req_id}",
            size=(540, 420),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
        )
        self.candidates = candidates  # list of (req_id, title)
        panel = wx.Panel(self)
        sizer = wx.BoxSizer(wx.VERTICAL)

        header = wx.StaticText(
            panel,
            label=f"{req_id}: {req_title or '(Untitled)'}\nSelect {role_label.lower()} requirements:",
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


class MarkdownGridCellRenderer(gridlib.GridCellRenderer):
    """Render markdown-ish content in grid cells, including simple math images."""

    def __init__(self, owner: "RequirementsEditor"):
        super().__init__()
        self.owner = owner
        self._html = wx.html.HtmlDCRenderer()

    def Clone(self):
        return MarkdownGridCellRenderer(self.owner)

    def Draw(self, grid, attr, dc, rect, row, col, isSelected):
        dc.SetClippingRegion(rect)
        try:
            bg = attr.GetBackgroundColour() if attr and attr.HasBackgroundColour() else grid.GetDefaultCellBackgroundColour()
            if isSelected:
                bg = wx.SystemSettings.GetColour(wx.SYS_COLOUR_HIGHLIGHT)
            dc.SetBackgroundMode(wx.SOLID)
            dc.SetBrush(wx.Brush(bg))
            dc.SetPen(wx.TRANSPARENT_PEN)
            dc.DrawRectangle(rect)

            text = grid.GetCellValue(row, col)
            display = text.strip()
            if not display:
                return

            plain_fallback = _markdown_to_plain(display)
            text_colour = wx.SystemSettings.GetColour(wx.SYS_COLOUR_HIGHLIGHTTEXT) if isSelected else wx.Colour(31, 35, 40)
            fg_hex = f"#{text_colour.GetRed():02X}{text_colour.GetGreen():02X}{text_colour.GetBlue():02X}"
            bg_hex = f"#{bg.GetRed():02X}{bg.GetGreen():02X}{bg.GetBlue():02X}"
            html_text = _render_markdown_html(display, fg_override=fg_hex)
            if not html_text:
                return

            # Cache rendered bitmap by content+size/bg for responsiveness.
            key = (
                hashlib.sha1(display.encode("utf-8")).hexdigest(),
                rect.width,
                rect.height,
                isSelected,
                fg_hex,
                bg_hex,
            )
            bmp = self.owner._md_cell_cache.get(key)
            if bmp is None:
                bmp = wx.Bitmap(max(1, rect.width), max(1, rect.height))
                mdc = wx.MemoryDC(bmp)
                try:
                    mdc.SetBackground(wx.Brush(bg))
                    mdc.Clear()
                    mdc.SetTextForeground(text_colour)
                    self._html.SetDC(mdc)
                    self._html.SetStandardFonts(10, "Sans Serif")
                    self._html.SetSize(max(1, rect.width - 8), max(1, rect.height - 6))
                    self._html.SetHtmlText(html_text)
                    self._html.Render(4, 3)
                except Exception:
                    mdc.Clear()
                    mdc.SetTextForeground(wx.SystemSettings.GetColour(wx.SYS_COLOUR_HIGHLIGHTTEXT) if isSelected else wx.Colour(31, 35, 40))
                    mdc.DrawLabel(plain_fallback, wx.Rect(4, 3, max(1, rect.width - 8), max(1, rect.height - 6)), wx.ALIGN_LEFT | wx.ALIGN_TOP)
                finally:
                    mdc.SelectObject(wx.NullBitmap)
                # simple cache cap
                if len(self.owner._md_cell_cache) > 500:
                    self.owner._md_cell_cache.clear()
                self.owner._md_cell_cache[key] = bmp
            dc.DrawBitmap(bmp, rect.x, rect.y, False)
        finally:
            dc.DestroyClippingRegion()

    def GetBestSize(self, grid, attr, dc, row, col):
        text = grid.GetCellValue(row, col)
        if not text.strip():
            return wx.Size(40, grid.GetDefaultRowSize())
        # Heuristic: markdown can be taller; estimate by lines and math.
        lines = max(1, text.count("\n") + 1)
        if "$$" in text:
            lines += 2 * text.count("$$")
        base_h = grid.GetDefaultRowSize()
        w = max(120, min(420, grid.GetColSize(col)))
        h = min(220, max(base_h, 18 * lines + 8))
        return wx.Size(w, h)


class RequirementsEditor(wx.Frame):
    BASE_COLUMNS = ["id", "title", "reference", "status", "rationale", "notes"]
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
        self.show_deleted: bool = False

        self.db_columns: list[str] = list(self.BASE_COLUMNS)
        self.custom_columns: list[str] = []
        self.display_columns: list[str] = list(self.BASE_COLUMNS) + list(self.VIRTUAL_COLUMNS)

        self.sort_col_idx: int | None = None
        self.sort_ascending: bool = True
        self.dirty: bool = False
        self._suppress_cell_event: bool = False
        self._md_cell_cache: dict[tuple[str, int, int, bool, bool], wx.Bitmap] = {}

        self._init_ui()
        self._bind_shortcuts()
        self.Bind(wx.EVT_CLOSE, self.on_close)
        # Light theme only.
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
        self.grid.SetDefaultRowSize(34, resizeExistingRows=True)
        self.grid.SetDefaultCellAlignment(wx.ALIGN_LEFT, wx.ALIGN_TOP)
        self.grid.SetDefaultRenderer(gridlib.GridCellAutoWrapStringRenderer())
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
        self.mi_create_sample = file_menu.Append(wx.ID_ANY, "Create Demo Requirements Repository...")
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
        self.mi_add_column = edit_menu.Append(wx.ID_ANY, "Add Custom Column...")
        self.mi_remove_column = edit_menu.Append(wx.ID_ANY, "Remove Custom Column...")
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
        self.mi_show_deleted = view_menu.Append(
            wx.ID_ANY, "Show Deleted Requirements", kind=wx.ITEM_CHECK
        )
        view_menu.AppendSeparator()
        self.mi_focus_filter = view_menu.Append(wx.ID_ANY, "Focus Filter\tCtrl+F")
        self.mi_clear_filter = view_menu.Append(wx.ID_ANY, "Clear Filter")
        menu_bar.Append(view_menu, "&View")

        help_menu = wx.Menu()
        self.mi_documentation = help_menu.Append(wx.ID_ANY, "Documentation...\tF1")
        menu_bar.Append(help_menu, "&Help")

        self.SetMenuBar(menu_bar)
        self.mi_toggle_tree.Check(self.tree_visible)
        self.mi_show_deleted.Check(self.show_deleted)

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
            (self.mi_add_column, self.on_add_custom_column),
            (self.mi_remove_column, self.on_remove_custom_column),
            (self.mi_reload, self.on_reload),
            (self.mi_toggle_tree, self.on_toggle_tree),
            (self.mi_show_deleted, self.on_toggle_show_deleted),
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
            self.mi_add_column,
            self.mi_remove_column,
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
            "Demo Requirements Repository",
            "pyreqs_demo_sample",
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
        for row_number, sample in enumerate(DEMO_SAMPLE_REQUIREMENTS, start=1):
            values = {col: "" for col in self.BASE_COLUMNS}
            values.update(
                {
                    "id": sample["id"],
                    "title": sample["title"],
                    "reference": sample["reference"],
                    "status": sample["status"],
                    "rationale": sample["rationale"],
                    "notes": sample["notes"],
                    "owner": sample["owner"],
                    "priority": sample["priority"],
                    "verification": sample["verification"],
                }
            )
            rows.append(
                {
                    "rowid": str(row_number),
                    "filename": _requirement_filename(sample["id"]),
                    "values": values,
                }
            )
        self.repo_path = path
        self.parent_links = set(DEMO_SAMPLE_PARENT_LINKS)
        self.rows = rows
        self.custom_columns = ["owner", "priority", "verification"]
        self._refresh_column_model()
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
        ok, error = _commit_requirement_changes(path, "Initialize requirements repository")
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

        rows, parent_links, warnings, custom_columns = _load_requirement_rows(self.repo_path)
        self.rows = rows
        self.parent_links = parent_links
        self.custom_columns = list(custom_columns)
        self.db_columns = list(self.BASE_COLUMNS) + self.custom_columns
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
                "Some requirement files were skipped:\n\n" + "\n".join(warnings),
                "Load Warnings",
                wx.OK | wx.ICON_WARNING,
            )

    def _get_parents_for(self, req_id: str) -> list[str]:
        if not req_id:
            return []
        return sorted([p for (c, p) in self.parent_links if c == req_id])

    def _get_children_for(self, req_id: str) -> list[str]:
        if not req_id:
            return []
        return sorted([c for (c, p) in self.parent_links if p == req_id])

    def _get_cell_display_value(self, row_dict: dict, col_name: str) -> str:
        req_id = row_dict["values"].get("id", "").strip()
        if col_name == "parents":
            return ", ".join(self._get_parents_for(req_id))
        if col_name == "children":
            return ", ".join(self._get_children_for(req_id))
        return row_dict["values"].get(col_name, "")

    def _is_custom_column(self, col_name: str) -> bool:
        return col_name in self.custom_columns

    @staticmethod
    def _normalize_column_name(name: str) -> str:
        cleaned = re.sub(r"[^A-Za-z0-9_ -]+", "", name.strip())
        cleaned = re.sub(r"\s+", "_", cleaned)
        cleaned = re.sub(r"_+", "_", cleaned).strip("_")
        return cleaned

    def _refresh_column_model(self):
        self.db_columns = list(self.BASE_COLUMNS) + self.custom_columns
        self.display_columns = list(self.db_columns) + list(self.VIRTUAL_COLUMNS)
        for row in self.rows:
            for col in self.custom_columns:
                row["values"].setdefault(col, "")

    @staticmethod
    def _is_deleted_row(row_dict: dict) -> bool:
        return row_dict["values"].get("status", "").strip().lower() == "deleted"

    def on_toggle_show_deleted(self, event):
        self.show_deleted = bool(self.mi_show_deleted.IsChecked())
        self._refresh_grid_view()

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

        self._md_cell_cache.clear()
        search_term = self.txt_search.GetValue().strip().lower()
        filter_col = self.choice_filter_col.GetStringSelection()

        # Filter indices
        indices = []
        for idx in range(len(self.rows)):
            row_dict = self.rows[idx]
            if not self.show_deleted and self._is_deleted_row(row_dict):
                continue
            if not search_term:
                indices.append(idx)
                continue
            if filter_col and filter_col != "All Columns":
                val = self._get_cell_display_value(row_dict, filter_col).lower()
                if search_term in val:
                    indices.append(idx)
            else:
                if any(
                    search_term in self._get_cell_display_value(row_dict, c).lower()
                    for c in self.display_columns
                ):
                    indices.append(idx)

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
                    for c_idx, col_name in enumerate(self.display_columns):
                        val = self._get_cell_display_value(row_dict, col_name)
                        status = row_dict["values"].get("status", "").strip()
                        self.grid.SetCellValue(grid_r, c_idx, val)
                        self._style_cell(grid_r, c_idx, col_name, val, status)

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
            req_id = self.rows[data_idx]["values"].get("id", "").strip()
            if req_id:
                expanded_codes.add(req_id)

        selected_code = None
        selected_item = self.tree.GetSelection()
        if selected_item.IsOk():
            data_idx = self.tree_item_to_data.get(selected_item)
            if data_idx is not None and data_idx < len(self.rows):
                selected_code = self.rows[data_idx]["values"].get("id", "").strip() or None
        return expanded_codes, selected_code

    @staticmethod
    def _tree_sort_key(code: str):
        return (code.lower(), code)

    def _tree_label(self, data_idx: int) -> str:
        vals = self.rows[data_idx]["values"]
        req_id = vals.get("id", "").strip() or "(no id)"
        title = vals.get("title", "").strip() or "(Untitled)"
        status = vals.get("status", "").strip() or "Draft"
        return f"{req_id} — {title}  [{status}]"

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
                req_id = row["values"].get("id", "").strip()
                if req_id:
                    code_to_index.setdefault(req_id, idx)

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
                    req_id = self.rows[data_idx]["values"].get("id", "").strip()
                    if req_id in expanded_codes:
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

    # Light theme only (no system color change handler).

    def _style_cell(
        self,
        grid_r: int,
        c_idx: int,
        col_name: str,
        val: str,
        status: str = "",
    ):
        font = self.grid.GetDefaultCellFont()
        font.SetStrikethrough(False)
        self.grid.SetCellFont(grid_r, c_idx, font)
        self.grid.SetCellAlignment(grid_r, c_idx, wx.ALIGN_LEFT, wx.ALIGN_TOP)

        colour_spec = _status_colour_spec(status or (val if col_name == "status" else ""))
        self.grid.SetCellBackgroundColour(grid_r, c_idx, _as_wx_colour(colour_spec["row"]))
        self.grid.SetCellTextColour(grid_r, c_idx, wx.Colour(31, 35, 40))

        if col_name in ("title", "notes", "rationale"):
            self.grid.SetCellRenderer(grid_r, c_idx, MarkdownGridCellRenderer(self))
            self.grid.SetReadOnly(grid_r, c_idx, True)

        if col_name in ("id", "parents", "children"):
            self.grid.SetReadOnly(grid_r, c_idx, True)
            return

        if col_name == "status":
            self.grid.SetCellBackgroundColour(grid_r, c_idx, _as_wx_colour(colour_spec["status_bg"]))
            self.grid.SetCellTextColour(grid_r, c_idx, _as_wx_colour(colour_spec["status_fg"]))
            self.grid.SetCellEditor(grid_r, c_idx, gridlib.GridCellChoiceEditor(STATUS_CHOICES, allowOthers=True))
            return

        # Custom columns are plain editable text by default (no markdown renderer).
        if self._is_custom_column(col_name):
            self.grid.SetReadOnly(grid_r, c_idx, False)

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
        self._autosize_rows_for_wrapped_text()

    def _autosize_rows_for_wrapped_text(self):
        if not self.display_columns:
            return
        default_h = self.grid.GetDefaultRowSize()
        for grid_r, data_idx in enumerate(self.filtered_indices):
            row = self.rows[data_idx]
            needed = default_h
            for c_idx, col_name in enumerate(self.display_columns):
                text = self._get_cell_display_value(row, col_name)
                if not text:
                    continue
                col_w = max(60, self.grid.GetColSize(c_idx))
                chars_per_line = max(12, col_w // 7)
                wrapped = 0
                for ln in str(text).splitlines() or [""]:
                    wrapped += max(1, (len(ln) + chars_per_line - 1) // chars_per_line)
                # Markdown/math content tends to be taller.
                if col_name in ("title", "notes", "rationale"):
                    if "$$" in text:
                        wrapped += 2 * text.count("$$")
                    line_h = 18
                    pad = 10
                else:
                    line_h = 16
                    pad = 8
                needed = max(needed, line_h * max(1, wrapped) + pad)
            if self.grid.GetRowSize(grid_r) != needed:
                self.grid.SetRowSize(grid_r, needed)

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
            req_id = self.rows[selected_idx]["values"].get("id", "").strip()
            if req_id:
                status_text += f"  |  Selected: {req_id}"
        self.SetStatusText(status_text, 1)

    def _generate_next_req_id(self) -> str:
        max_num = 0
        pad_width = 3
        pattern = re.compile(r"^REQ-(\d+)$", re.IGNORECASE)
        for r in self.rows:
            req_id = r["values"].get("id", "").strip()
            m = pattern.match(req_id)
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
        if col_name in ("id", "parents", "children"):
            return

        data_idx = self.filtered_indices[grid_r]
        new_val = self.grid.GetCellValue(grid_r, c_idx)

        self.rows[data_idx]["values"][col_name] = new_val
        status = self.rows[data_idx]["values"].get("status", "").strip()
        self._style_cell(grid_r, c_idx, col_name, new_val, status)
        self._set_dirty(True)
        self._update_status_bar()
        if col_name in ("id", "title", "status"):
            wx.CallAfter(self._refresh_grid_view)
        else:
            wx.CallAfter(self._auto_stretch_columns)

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
        if col_name in ("title", "notes", "rationale"):
            self.on_edit_text(None)
            return
        event.Skip()

    def on_add_row(self, event):
        if not self.repo_path:
            return
        next_id = self._generate_next_req_id()
        vals = {c: "" for c in self.db_columns}
        vals["id"] = next_id
        if "status" in vals:
            vals["status"] = "Draft"

        self.rows.append(
            {
                "rowid": None,
                "filename": _requirement_filename(vals.get("id", "")),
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
        next_id = self._generate_next_req_id()
        vals = dict(src)
        vals["id"] = next_id

        self.rows.append(
            {
                "rowid": None,
                "filename": _requirement_filename(vals.get("id", "")),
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
        if col_name in ("id", "parents", "children", "status"):
            fallback = "notes" if "notes" in self.display_columns else "title"
            col_name = fallback
            c_idx = self.display_columns.index(col_name)

        # Only open multiline editor for markdown/multiline fields.
        if col_name not in ("title", "notes", "rationale"):
            return

        req_id = self.rows[data_idx]["values"].get("id", "")
        current_val = self.rows[data_idx]["values"].get(col_name, "")
        dlg = MultiLineTextDialog(self, f"Edit {col_name} ({req_id})", current_val)
        if dlg.ShowModal() == wx.ID_OK:
            new_val = dlg.get_text()
            if new_val != current_val:
                self.rows[data_idx]["values"][col_name] = new_val
                self._set_dirty(True)
                self._refresh_grid_view()
        dlg.Destroy()

    def on_add_custom_column(self, event):
        if not self.repo_path:
            return
        with wx.TextEntryDialog(
            self,
            "Custom column name (letters, numbers, spaces, _, -):",
            "Add Custom Column",
        ) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            name = self._normalize_column_name(dlg.GetValue())
        if not name:
            wx.MessageBox("Column name cannot be empty.", "Invalid Column Name", wx.OK | wx.ICON_WARNING)
            return

        reserved = {c.lower() for c in self.BASE_COLUMNS + self.VIRTUAL_COLUMNS}
        if name.lower() in reserved or name.lower() in {c.lower() for c in self.custom_columns}:
            wx.MessageBox(f"Column '{name}' already exists or is reserved.", "Invalid Column Name", wx.OK | wx.ICON_WARNING)
            return

        self.custom_columns.append(name)
        self._refresh_column_model()
        self._set_dirty(True)
        self._refresh_grid_view()

    def on_remove_custom_column(self, event):
        if not self.repo_path:
            return
        if not self.custom_columns:
            wx.MessageBox("There are no custom columns to remove.", "Remove Custom Column", wx.OK | wx.ICON_INFORMATION)
            return
        with wx.SingleChoiceDialog(
            self,
            "Select a custom column to remove. This deletes its data from all requirements.",
            "Remove Custom Column",
            self.custom_columns,
        ) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            col = dlg.GetStringSelection()
        if not col:
            return
        res = wx.MessageBox(
            f"Remove custom column '{col}' from all requirements?",
            "Confirm Remove Column",
            wx.YES_NO | wx.ICON_WARNING,
        )
        if res != wx.YES:
            return
        self.custom_columns = [c for c in self.custom_columns if c != col]
        for row in self.rows:
            row["values"].pop(col, None)
        self._refresh_column_model()
        self._set_dirty(True)
        self._refresh_grid_view()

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
        req_id = row_vals.get("id", "").strip()
        req_title = row_vals.get("title", "").strip()
        if not req_id:
            wx.MessageBox(
                "Please assign a non-empty id before linking parents or children.",
                "Missing Requirement ID",
                wx.OK | wx.ICON_WARNING,
            )
            return

        # Build candidate list excluding self and preventing direct/indirect cycles
        candidates: list[tuple[str, str]] = []
        for r in self.rows:
            other_id = r["values"].get("id", "").strip()
            other_title = r["values"].get("title", "").strip()
            if not other_id or other_id == req_id:
                continue
            if mode == "parents":
                # Adding edge (req_id -> other_id) would create cycle if other_id already reaches req_id
                if self._has_path(other_id, req_id):
                    continue
            else:
                # Adding edge (other_id -> req_id) would create cycle if req_id already reaches other_id
                if self._has_path(req_id, other_id):
                    continue
            candidates.append((other_id, other_title))

        candidates.sort(key=lambda item: item[0].lower())
        if not candidates:
            wx.MessageBox(
                "No other valid requirements are available to link.",
                "No Candidates",
                wx.OK | wx.ICON_INFORMATION,
            )
            return

        current_related = set(
            self._get_parents_for(req_id) if mode == "parents" else self._get_children_for(req_id)
        )

        dlg = RelationEditorDialog(self, req_id, req_title, mode, candidates, current_related)
        if dlg.ShowModal() == wx.ID_OK:
            chosen = set(dlg.get_selected_codes())
            if chosen != current_related:
                if mode == "parents":
                    self.parent_links = {(c, p) for (c, p) in self.parent_links if c != req_id}
                    for p_code in chosen:
                        self.parent_links.add((req_id, p_code))
                else:
                    self.parent_links = {(c, p) for (c, p) in self.parent_links if p != req_id}
                    for c_code in chosen:
                        self.parent_links.add((c_code, req_id))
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

        # Validate non-empty title & unique id
        seen_ids: set[str] = set()
        valid_ids: set[str] = set()
        for idx, r in enumerate(self.rows, start=1):
            req_id = r["values"].get("id", "").strip()
            title = r["values"].get("title", "").strip()
            if not req_id:
                wx.MessageBox(f"Row {idx} is missing an id.", "Validation Error", wx.OK | wx.ICON_ERROR)
                return False
            if not title:
                wx.MessageBox(f"Requirement '{req_id}' must have a non-empty title.", "Validation Error", wx.OK | wx.ICON_ERROR)
                return False
            key = req_id.lower()
            if key in seen_ids:
                wx.MessageBox(f"Duplicate id found: '{req_id}'.", "Validation Error", wx.OK | wx.ICON_ERROR)
                return False
            seen_ids.add(key)
            valid_ids.add(req_id)

        clean_links = {
            (child, parent)
            for (child, parent) in self.parent_links
            if child in valid_ids and parent in valid_ids and child != parent
        }
        try:
            _write_requirement_rows(self.repo_path, self.rows, clean_links)
        except OSError as exc:
            wx.MessageBox(f"Failed to write requirement files:\n{exc}", "Save Error", wx.OK | wx.ICON_ERROR)
            return False

        ok, error = _commit_requirement_changes(self.repo_path, "Update requirements from pyreqs")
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

            raw_header = [h.strip() for h in reader[0]]
            header = [h.lower() for h in raw_header]
            editable_cols = [c for c in self.db_columns if c != "id"]
            known_cols = {c.lower() for c in self.db_columns + self.VIRTUAL_COLUMNS}
            has_header = any(h in known_cols for h in header)
            data_rows = reader[1:] if has_header else reader

            # Add unknown CSV columns as custom columns.
            if has_header:
                reserved = {c.lower() for c in self.BASE_COLUMNS + self.VIRTUAL_COLUMNS}
                added_custom = False
                for original_name in raw_header:
                    norm = self._normalize_column_name(original_name)
                    if not norm:
                        continue
                    low = norm.lower()
                    if low in reserved or low in {c.lower() for c in self.db_columns}:
                        continue
                    self.custom_columns.append(norm)
                    self.db_columns.append(norm)
                    added_custom = True
                if added_custom:
                    self._refresh_column_model()

            existing_ids = {r["values"].get("id", "").strip().lower() for r in self.rows}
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
                            norm = self._normalize_column_name(raw_header[idx])
                            if norm:
                                row_map[norm.lower()] = raw[idx].strip()
                else:
                    for idx, col_name in enumerate(editable_cols):
                        if idx < len(raw):
                            row_map[col_name] = raw[idx].strip()

                req_id = row_map.get("id", "").strip()
                if not req_id:
                    req_id = self._generate_next_req_id()
                if req_id.lower() in existing_ids:
                    skipped_count += 1
                    continue

                vals = {col: "" for col in self.db_columns}
                vals["id"] = req_id
                vals["title"] = row_map.get("title", "").strip() or f"Imported {req_id}"
                vals["reference"] = row_map.get("reference", "").strip()
                vals["status"] = row_map.get("status", "").strip() or "Draft"
                vals["notes"] = row_map.get("notes", "").strip()
                vals["rationale"] = row_map.get("rationale", "").strip()
                # Populate custom/other known columns from CSV.
                for col in self.db_columns:
                    if col in vals and vals[col]:
                        continue
                    if col in ("id", "title", "reference", "status", "rationale", "notes"):
                        continue
                    raw_val = row_map.get(col.lower(), "")
                    if raw_val:
                        vals[col] = raw_val
                self.rows.append(
                    {
                        "rowid": None,
                        "filename": _requirement_filename(req_id),
                        "values": vals,
                    }
                )
                existing_ids.add(req_id.lower())
                imported_count += 1

                parents_raw = row_map.get("parents", "")
                if parents_raw:
                    for p in parents_raw.split(","):
                        p_clean = p.strip()
                        if p_clean and p_clean != req_id:
                            pending_parent_links.append((req_id, p_clean))

            for c_id, p_id in pending_parent_links:
                if p_id.lower() in existing_ids:
                    self.parent_links.add((c_id, p_id))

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
