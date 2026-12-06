"""GUI-independent models for filtering and hierarchy behaviour.

Keeping this logic out of the wxPython mixins makes it unit-testable and gives
the editor a single object to ask instead of re-deriving state from widgets.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from babyreqs_core import (
    BASE_COLUMNS,
    STATUS_CHOICES,
    VIRTUAL_COLUMNS,
    Requirement,
    RequirementSet,
    Status,
)


@dataclass
class TreeBuild:
    """The parent/child forest computed for one tree rebuild."""

    code_to_index: dict[str, int] = field(default_factory=dict)
    children_map: dict[str, list[str]] = field(default_factory=dict)
    has_parent: set[str] = field(default_factory=set)
    ordered_codes: list[str] = field(default_factory=list)

    @property
    def roots(self) -> list[str]:
        return [code for code in self.ordered_codes if code not in self.has_parent]


class RequirementTableModel:
    """Filtering, sorting and display-value logic for the requirement grid."""

    def __init__(self, document: RequirementSet | None = None):
        self.document = document if document is not None else RequirementSet()

    @property
    def rows(self) -> list[Requirement]:
        return self.document.requirements

    @property
    def custom_columns(self) -> list[str]:
        return self.document.custom_columns

    @property
    def display_columns(self) -> list[str]:
        return (
            list(BASE_COLUMNS)
            + [column for column in self.custom_columns if column not in BASE_COLUMNS]
            + list(VIRTUAL_COLUMNS)
        )

    def parents_of(self, code: str) -> list[str]:
        return self.document.parents_of(code)

    def children_of(self, code: str) -> list[str]:
        return self.document.children_of(code)

    def display_value(self, requirement: Requirement, column: str) -> str:
        code = requirement.id
        if column == "parents":
            return "\n".join(self.parents_of(code))
        if column == "children":
            return "\n".join(self.children_of(code))
        return requirement.values.get(column, "")

    @staticmethod
    def status_key(requirement: Requirement) -> str:
        """Return the canonical status for a row, treating blanks as Draft."""

        status = requirement.status
        if not status:
            return Status.DRAFT.value
        parsed = Status.parse(status)
        return parsed.value if parsed else status

    @staticmethod
    def sort_key(value: str):
        if value == "":
            return (2, 0, "")
        try:
            return (0, float(value), "")
        except ValueError:
            return (1, 0, value.lower())

    def visible_indices(
        self,
        *,
        status_visible: dict[str, bool],
        hierarchy_visible: dict[str, bool],
        search_term: str = "",
        filter_column: str = "All Columns",
        sort_column: str | None = None,
        sort_ascending: bool = True,
    ) -> list[int]:
        term = (search_term or "").strip().lower()
        show_roots = hierarchy_visible.get("Roots", False)
        show_leaves = hierarchy_visible.get("Leaves", False)
        hierarchy_filter = show_roots or show_leaves
        columns = self.display_columns

        indices: list[int] = []
        for index, requirement in enumerate(self.rows):
            if not status_visible.get(self.status_key(requirement), True):
                continue
            if hierarchy_filter:
                is_root = not self.parents_of(requirement.id)
                is_leaf = not self.children_of(requirement.id)
                if not ((show_roots and is_root) or (show_leaves and is_leaf)):
                    continue
            if not term:
                indices.append(index)
                continue
            if filter_column and filter_column != "All Columns":
                if term in self.display_value(requirement, filter_column).lower():
                    indices.append(index)
            elif any(
                term in self.display_value(requirement, column).lower()
                for column in columns
            ):
                indices.append(index)

        if sort_column and sort_column in columns:
            indices.sort(
                key=lambda i: self.sort_key(
                    self.display_value(self.rows[i], sort_column)
                ),
                reverse=not sort_ascending,
            )
        return indices

    def next_requirement_id(self) -> str:
        import re

        max_num = 0
        pad_width = 4
        pattern = re.compile(r"^REQ-(\d+)$", re.IGNORECASE)
        for requirement in self.rows:
            match = pattern.match(requirement.id)
            if not match:
                continue
            digits = match.group(1)
            num = int(digits)
            if num > max_num:
                max_num = num
            if len(digits) > pad_width:
                pad_width = len(digits)
        return f"REQ-{max_num + 1:0{pad_width}d}"


class RequirementTreeModel:
    """Hierarchy/cycle logic for the tree view and relation editor."""

    def __init__(self, document: RequirementSet | None = None):
        self.document = document if document is not None else RequirementSet()

    @property
    def rows(self) -> list[Requirement]:
        return self.document.requirements

    @staticmethod
    def sort_key(code: str):
        return (code.lower(), code)

    def has_path(self, start_code: str, target_code: str) -> bool:
        """True when ``target_code`` is reachable from ``start_code``.

        Edges are followed child -> parent, so this detects cycles before a
        new parent/child link is added.
        """

        if not start_code or not target_code:
            return False
        visited: set[str] = set()
        stack = [start_code]
        while stack:
            current = stack.pop()
            if current == target_code:
                return True
            if current in visited:
                continue
            visited.add(current)
            for child, parent in self.document.parent_links:
                if child == current and parent not in visited:
                    stack.append(parent)
        return False

    def build(self, include_requirement=None) -> TreeBuild:
        include = include_requirement or (lambda requirement: True)
        code_to_index: dict[str, int] = {}
        for index, requirement in enumerate(self.rows):
            if not include(requirement):
                continue
            if requirement.id:
                code_to_index.setdefault(requirement.id, index)

        children_map: dict[str, list[str]] = {code: [] for code in code_to_index}
        has_parent: set[str] = set()
        for child_code, parent_code in self.document.parent_links:
            if child_code in code_to_index and parent_code in code_to_index:
                children_map[parent_code].append(child_code)
                has_parent.add(child_code)
        for code in children_map:
            children_map[code] = sorted(
                set(children_map[code]), key=self.sort_key
            )

        return TreeBuild(
            code_to_index=code_to_index,
            children_map=children_map,
            has_parent=has_parent,
            ordered_codes=sorted(code_to_index, key=self.sort_key),
        )

    def tree_label(self, requirement: Requirement) -> str:
        def clean(key: str, fallback: str) -> str:
            text = " ".join(str(requirement.values.get(key, "")).split())
            return text or fallback

        code = clean("id", "(no id)")
        title = clean("title", "(Untitled)")
        status = clean("status", "Draft")
        return f"{code} — {title} [{status}]"

    def relation_candidates(self, req_id: str, mode: str) -> list[Requirement]:
        candidates: list[Requirement] = []
        for requirement in self.rows:
            other_id = requirement.id
            if not other_id or other_id == req_id:
                continue
            if mode == "parents":
                if self.has_path(other_id, req_id):
                    continue
            elif self.has_path(req_id, other_id):
                continue
            candidates.append(requirement)
        candidates.sort(key=lambda requirement: requirement.id.lower())
        return candidates


def status_choices() -> list[str]:
    return list(STATUS_CHOICES)
