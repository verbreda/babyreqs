"""Domain model for requirements.

The model deliberately has no GUI or filesystem dependencies beyond the small
helpers it imports lazily.  ``Requirement`` keeps the historical row shape
(``row["values"]["id"]``) working while offering typed attribute access, and
``RequirementSet`` owns the relationships, filters and validation that used to
be passed around as parallel lists and sets.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .common import (
    BASE_COLUMNS,
    KNOWN_META_KEYS,
    STATUS_CHOICES,
    RequirementLoadResult,
    ValidationIssue,
    WritePlan,
    stringify,
)


@dataclass
class Requirement:
    """One requirement plus its in-memory editing metadata.

    ``values`` remains the storage for dynamic custom columns.  The property
    accessors and mapping protocol make the object usable both as a small
    domain entity (``row.title``) and as the legacy row dict
    (``row["values"]["title"]``).
    """

    values: dict[str, str] = field(default_factory=dict)
    filename: str | None = None
    rowid: str | None = None

    # -- legacy mapping compatibility ---------------------------------
    def __getitem__(self, key: str):
        if key == "values":
            return self.values
        if key == "filename":
            return self.filename
        if key == "rowid":
            return self.rowid
        raise KeyError(key)

    def __setitem__(self, key: str, value) -> None:
        if key == "values":
            self.values = dict(value)
        elif key == "filename":
            self.filename = value
        elif key == "rowid":
            self.rowid = value
        else:
            raise KeyError(key)

    def get(self, key: str, default=None):
        try:
            return self[key]
        except KeyError:
            return default

    # -- typed field access -------------------------------------------
    def _field(self, name: str) -> str:
        return stringify(self.values.get(name)).strip()

    def _set_field(self, name: str, value) -> None:
        self.values[name] = stringify(value).strip()

    @property
    def id(self) -> str:
        return self._field("id")

    @id.setter
    def id(self, value) -> None:
        self._set_field("id", value)

    @property
    def title(self) -> str:
        return self._field("title")

    @title.setter
    def title(self, value) -> None:
        self._set_field("title", value)

    @property
    def reference(self) -> str:
        return self._field("reference")

    @reference.setter
    def reference(self, value) -> None:
        self._set_field("reference", value)

    @property
    def status(self) -> str:
        return self._field("status")

    @status.setter
    def status(self, value) -> None:
        self._set_field("status", value)

    @property
    def rationale(self) -> str:
        return self._field("rationale")

    @rationale.setter
    def rationale(self, value) -> None:
        self._set_field("rationale", value)

    @property
    def notes(self) -> str:
        return self._field("notes")

    @notes.setter
    def notes(self, value) -> None:
        self._set_field("notes", value)

    def custom_values(self) -> dict[str, str]:
        return {
            key: stringify(value)
            for key, value in self.values.items()
            if key not in KNOWN_META_KEYS
        }

    # -- construction / serialisation ---------------------------------
    @classmethod
    def from_values(
        cls,
        values: dict | None = None,
        filename: str | None = None,
        rowid: str | None = None,
    ) -> "Requirement":
        cleaned = {str(key): stringify(value) for key, value in (values or {}).items()}
        return cls(values=cleaned, filename=filename, rowid=rowid)

    @classmethod
    def from_metadata(
        cls, meta: dict, filename: str | None = None, rowid: str | None = None
    ) -> "Requirement":
        values: dict[str, str] = {}
        for column in BASE_COLUMNS:
            values[column] = stringify(meta.get(column))
        for key, value in meta.items():
            key_name = str(key).strip()
            if key_name and key_name not in KNOWN_META_KEYS and key_name not in values:
                values[key_name] = stringify(value)
        return cls(values=values, filename=filename, rowid=rowid)

    def to_metadata(self, parent_links: set[tuple[str, str]]) -> dict:
        """Return the YAML mapping for this row, including its parents."""

        req_id = self.id
        meta = {
            "id": req_id,
            "title": self.title,
            "reference": self.reference,
            "status": self.status or "Draft",
            "rationale": self.rationale,
            "parents": sorted(
                {parent for (child, parent) in parent_links if child == req_id},
                key=str.lower,
            ),
            "notes": self.notes,
        }
        for key, value in self.values.items():
            if key in KNOWN_META_KEYS or key in meta:
                continue
            meta[key] = stringify(value).strip()
        return meta


def as_requirement(row: Requirement | dict) -> Requirement:
    """Adapt a legacy row mapping without changing existing callers."""

    if isinstance(row, Requirement):
        return row
    return Requirement(
        values=dict(row.get("values", {})),
        filename=row.get("filename"),
        rowid=row.get("rowid"),
    )


@dataclass
class RequirementSet:
    """The in-memory repository: requirements, links and load metadata."""

    requirements: list[Requirement] = field(default_factory=list)
    parent_links: set[tuple[str, str]] = field(default_factory=set)
    protected_files: set[str] = field(default_factory=set)
    custom_columns: list[str] = field(default_factory=list)
    fingerprint: dict[str, tuple[int, int]] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.requirements = [as_requirement(row) for row in self.requirements]
        if not self.custom_columns:
            seen: set[str] = set()
            for requirement in self.requirements:
                for key in requirement.custom_values():
                    if key not in seen:
                        seen.add(key)
                        self.custom_columns.append(key)

    # -- collection helpers -------------------------------------------
    def __len__(self) -> int:
        return len(self.requirements)

    def __iter__(self):
        return iter(self.requirements)

    @property
    def rows(self) -> list[Requirement]:
        """Backwards-compatible name for the requirement list."""

        return self.requirements

    def by_id(self, code: str) -> Requirement | None:
        for requirement in self.requirements:
            if requirement.id == code:
                return requirement
        return None

    def parents_of(self, code: str) -> list[str]:
        if not code:
            return []
        return sorted({parent for child, parent in self.parent_links if child == code})

    def children_of(self, code: str) -> list[str]:
        if not code:
            return []
        return sorted({child for child, parent in self.parent_links if parent == code})

    def roots(self) -> list[Requirement]:
        return [row for row in self.requirements if not self.parents_of(row.id)]

    def leaves(self) -> list[Requirement]:
        return [row for row in self.requirements if not self.children_of(row.id)]

    # -- validation ----------------------------------------------------
    def validate(self) -> list[ValidationIssue]:
        issues: list[ValidationIssue] = []
        seen_ids: set[str] = set()
        valid_ids: set[str] = set()

        for index, requirement in enumerate(self.requirements, start=1):
            filename = requirement.filename or f"row {index}"
            req_id = requirement.id
            title = requirement.title
            status = requirement.status or "Draft"
            if not req_id:
                issues.append(ValidationIssue(filename, f"row {index} is missing an id"))
            elif req_id.lower() in seen_ids:
                issues.append(ValidationIssue(filename, f"duplicate id '{req_id}'"))
            else:
                seen_ids.add(req_id.lower())
                valid_ids.add(req_id)
            if not title:
                issues.append(
                    ValidationIssue(
                        filename,
                        f"'{req_id or 'row ' + str(index)}' needs a non-empty title",
                    )
                )
            if status not in STATUS_CHOICES:
                issues.append(
                    ValidationIssue(
                        filename,
                        f"unknown status '{status}' "
                        f"(expected one of: {', '.join(STATUS_CHOICES)})",
                        "warning",
                    )
                )

        for child, parent in sorted(self.parent_links):
            if child not in valid_ids:
                issues.append(
                    ValidationIssue(
                        child,
                        f"unknown requirement linked as child of '{parent}'",
                        "warning",
                    )
                )
            if parent not in valid_ids:
                issues.append(
                    ValidationIssue(
                        child,
                        f"link to unknown parent '{parent}' will be dropped",
                        "warning",
                    )
                )

        for filename in sorted(self.protected_files):
            issues.append(
                ValidationIssue(
                    filename,
                    "could not be loaded; the file will be preserved unchanged",
                    "warning",
                )
            )

        return issues

    # -- persistence ---------------------------------------------------
    def write_plan(self, repo_path: str) -> WritePlan:
        # Imported lazily so the model stays independent of the repository
        # module at import time.
        from .repository import _compute_write_plan

        return _compute_write_plan(
            repo_path, self.requirements, self.parent_links, self.protected_files
        )

    @classmethod
    def from_load_result(cls, result: RequirementLoadResult) -> "RequirementSet":
        return cls(
            requirements=list(result.rows),
            parent_links=set(result.parent_links),
            protected_files=set(result.protected_files),
            custom_columns=list(result.custom_columns),
            fingerprint=dict(result.fingerprint),
            warnings=list(result.warnings),
        )
