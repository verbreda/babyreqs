"""Shared constants and data structures for pyreqs.

This module deliberately has no GUI dependencies so it can be used by the
command line interface and by tests.
"""

from __future__ import annotations

from dataclasses import dataclass, field

STATUS_CHOICES = ["Draft", "In Review", "Active", "Deferred", "Deleted"]

# Backwards-compatible alias used by older callers.
STATUSES = STATUS_CHOICES

BASE_COLUMNS = ["id", "title", "reference", "status", "rationale", "notes"]
VIRTUAL_COLUMNS = ["parents", "children"]
# Base columns plus derived relationship keys. ``children`` is never stored as a
# top-level field, but it can appear in hand-written/legacy YAML; treating it as
# a custom column would create a duplicate "children" column in the GUI.
KNOWN_META_KEYS = set(BASE_COLUMNS) | set(VIRTUAL_COLUMNS)

REQUIREMENT_FILE_PREFIX = "REQ_"
REQUIREMENT_FILE_SUFFIX = ".yaml"

# Optional title-page metadata stored in the repository root.
TITLE_FILE_NAMES = {"title.yaml", "title.yml"}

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


def status_colour_spec(status: str) -> dict[str, str]:
    normalized = next(
        (
            choice
            for choice in STATUS_CHOICES
            if choice.strip().lower() == (status or "").strip().lower()
        ),
        "Unknown",
    )
    return STATUS_COLOURS[normalized]


_status_colour_spec = status_colour_spec


@dataclass
class RequirementLoadResult:
    rows: list[dict]
    parent_links: set[tuple[str, str]]
    warnings: list[str] = field(default_factory=list)
    custom_columns: list[str] = field(default_factory=list)
    protected_files: set[str] = field(default_factory=set)
    fingerprint: dict[str, tuple[int, int]] = field(default_factory=dict)


@dataclass
class WritePlan:
    """The complete set of filesystem changes for one save operation."""

    writes: dict[str, str] = field(default_factory=dict)
    deletes: set[str] = field(default_factory=set)
    protected_files: set[str] = field(default_factory=set)

    @property
    def paths(self) -> list[str]:
        return sorted(set(self.writes) | self.deletes)


@dataclass
class CommitResult:
    ok: bool
    message: str = ""
    changed: bool = False
    commit_hash: str = ""


@dataclass
class LegacyChange:
    source: str
    target: str

    @property
    def renamed(self) -> bool:
        return self.source != self.target

    def describe(self) -> str:
        if self.renamed:
            return f"{self.source} -> {self.target}"
        return f"{self.source} (rewritten as YAML)"


@dataclass
class ValidationIssue:
    filename: str
    message: str
    level: str = "error"  # "error" or "warning"

    def __str__(self) -> str:
        return f"{self.filename}: {self.message}"


DEMO_SAMPLE_REQUIREMENTS = [
    {
        "id": "REQ-001",
        "title": "**Mission Control** system overview",
        "reference": "Concept of Operations, §1",
        "status": "Active",
        "rationale": "Provides the top-level scope for the demo.\n\n- Defines system boundaries\n- Anchors child requirements",
        "notes": "This sample demonstrates *Markdown*, hierarchy, custom columns, math, and PlantUML diagrams.\n\nInline math: $T_{orbit}=90\\,min$\n\n```plantuml\n\n@startuml\n\nskinparam backgroundcolor transparent\n\n[Mission Control] --> [Telemetry]\n\n[Telemetry] --> [Storage]\n\n@enduml\n\n```",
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

DEFAULT_TITLE_METADATA = {
    "title": "Requirements",
    "subtitle": "Requirements repository",
    "version": "1.0",
    "author": "",
    "classification": "Internal",
    "fields": {
        "Document ID": "REQ-DOC-001",
        "Approval": "Draft",
    },
}

DEMO_SAMPLE_TITLE = {
    "title": "Mission Control Requirements",
    "subtitle": "Demo requirements repository for pyreqs",
    "version": "1.0",
    "date": "2026-12-01",
    "author": "Systems Engineering",
    "classification": "Internal",
    "fields": {
        "Document ID": "MC-REQ-DEMO",
        "Project Code": "MC-42",
        "Approval": "Pending review",
    },
}
