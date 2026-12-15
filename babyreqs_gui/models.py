"""GUI-independent models for filtering and hierarchy behaviour.

Keeping this logic out of the wxPython mixins makes it unit-testable and gives
the editor a single object to ask instead of re-deriving state from widgets.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from babyreqs_core import (
    STATUS_CHOICES,
    Requirement,
    RequirementSet,
    RequirementTableModel,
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
