"""GUI-independent table model and filter adjustment helpers."""

from __future__ import annotations

import re
from dataclasses import dataclass

from .common import BASE_COLUMNS, VIRTUAL_COLUMNS, Status
from .model import Requirement, RequirementSet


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


@dataclass(frozen=True)
class FilterAdjustment:
    """The smallest set of filter changes needed to reveal one row."""

    status: str | None = None
    hierarchy: bool = False
    search: bool = False

    @property
    def needed(self) -> bool:
        return self.status is not None or self.hierarchy or self.search


def filters_hiding_row(
    model: RequirementTableModel,
    data_idx: int,
    *,
    status_visible: dict[str, bool],
    hierarchy_visible: dict[str, bool],
    search_term: str,
    filter_column: str = "All Columns",
    sort_column: str | None = None,
    sort_ascending: bool = True,
) -> FilterAdjustment:
    """Return which filters, if any, hide ``data_idx`` from the current view.

    Only the filters that actually exclude the row are reported so callers can
    preserve unrelated search text, status toggles and hierarchy selections.
    """

    if not 0 <= data_idx < len(model.rows):
        return FilterAdjustment()
    visible = model.visible_indices(
        status_visible=status_visible,
        hierarchy_visible=hierarchy_visible,
        search_term=search_term,
        filter_column=filter_column,
        sort_column=sort_column,
        sort_ascending=sort_ascending,
    )
    if data_idx in visible:
        return FilterAdjustment()

    row = model.rows[data_idx]
    status = model.status_key(row)
    status_hidden = not status_visible.get(status, True)

    show_roots = hierarchy_visible.get("Roots", False)
    show_leaves = hierarchy_visible.get("Leaves", False)
    is_root = not model.parents_of(row.id)
    is_leaf = not model.children_of(row.id)
    hierarchy_hidden = (show_roots or show_leaves) and not (
        (show_roots and is_root) or (show_leaves and is_leaf)
    )

    search_hidden = False
    if (search_term or "").strip():
        all_statuses = {key: True for key in status_visible}
        no_hierarchy = {key: False for key in hierarchy_visible}
        search_hidden = data_idx not in model.visible_indices(
            status_visible=all_statuses,
            hierarchy_visible=no_hierarchy,
            search_term=search_term,
            filter_column=filter_column,
            sort_column=sort_column,
            sort_ascending=sort_ascending,
        )

    return FilterAdjustment(
        status=status if status_hidden else None,
        hierarchy=hierarchy_hidden,
        search=search_hidden,
    )


__all__ = [
    "FilterAdjustment",
    "RequirementTableModel",
    "filters_hiding_row",
]
