"""Repository, YAML and git operations for babyreqs.

All filesystem changes made here are explicit and reversible.  In particular,
save operations never delete files that could not be loaded, and git commits
are restricted to the requirement paths involved in the operation.
"""

from __future__ import annotations

import os
import re
import shutil
import tempfile
from pathlib import Path

import yaml

from .common import (
    BASE_COLUMNS,
    DEFAULT_TITLE_METADATA,
    KNOWN_META_KEYS,
    REQUIREMENT_FILE_PREFIX,
    REQUIREMENT_FILE_SUFFIX,
    REQUIREMENT_ID_PREFIX,
    STATUS_CHOICES,
    TITLE_FILE_NAMES,
    CommitResult,
    RequirementLoadResult,
    ValidationIssue,
    WritePlan,
    stringify,
)
from .errors import RepositoryError, ValidationError
from .git import GitClient
from .model import Requirement, RequirementSet, as_requirement


def run_git(repo_path: str, *args: str):
    return GitClient(repo_path).run(*args)


_run_git = run_git


def git_error(result) -> str:
    return GitClient.error(result)


_git_error = git_error
_stringify = stringify


def requirement_filename(req_id: str) -> str:
    """Build a filename that mirrors the requirement id (``REQ-0001.yaml``).

    Unsafe characters are replaced, and legacy underscore ids are normalised to
    the canonical hyphen form so the file name matches the id exactly.
    """
    sanitized = re.sub(r"[^A-Za-z0-9._-]+", "_", (req_id or "").strip())
    sanitized = sanitized.strip("._")
    upper = sanitized.upper()
    if upper.startswith("REQ-") or upper.startswith("REQ_"):
        sanitized = f"{REQUIREMENT_ID_PREFIX}{sanitized[4:]}"
    elif upper.startswith("REQ") and (
        len(sanitized) == 3 or not sanitized[3].isalnum()
    ):
        sanitized = f"{REQUIREMENT_ID_PREFIX}{sanitized[3:].lstrip('_-')}"
    else:
        sanitized = (
            f"{REQUIREMENT_ID_PREFIX}{sanitized}"
            if sanitized
            else f"{REQUIREMENT_ID_PREFIX}requirement"
        )
    return f"{sanitized}{REQUIREMENT_FILE_SUFFIX}"


_requirement_filename = requirement_filename


def is_requirement_filename(filename: str) -> bool:
    """Return whether ``filename`` is a requirement file.

    Both the canonical ``REQ-*.yaml`` form and the legacy ``REQ_*.yaml`` form
    are accepted so existing repositories keep loading.
    """

    upper = filename.upper()
    return (
        (upper.startswith(REQUIREMENT_ID_PREFIX) or upper.startswith(REQUIREMENT_FILE_PREFIX))
        and filename.lower().endswith(REQUIREMENT_FILE_SUFFIX)
    )


_is_requirement_filename = is_requirement_filename


def read_requirement_yaml(path: str) -> dict:
    with open(path, "r", encoding="utf-8") as handle:
        data = yaml.safe_load(handle.read())
    if data is None:
        data = {}
    if not isinstance(data, dict):
        raise ValidationError("requirement YAML must be a mapping")
    return data


_read_requirement_yaml = read_requirement_yaml


def is_requirement_file(path: str) -> bool:
    try:
        data = read_requirement_yaml(path)
    except (OSError, UnicodeError, yaml.YAMLError, ValueError):
        return False
    return "id" in data


_is_requirement_file = is_requirement_file


def repository_fingerprint(repo_path: str) -> dict[str, tuple[int, int]]:
    """Return mtime/size metadata for managed files, for stale-state checks."""

    fingerprint: dict[str, tuple[int, int]] = {}
    if not os.path.isdir(repo_path):
        return fingerprint
    for filename in os.listdir(repo_path):
        if not is_requirement_filename(filename):
            continue
        path = os.path.join(repo_path, filename)
        try:
            stat = os.stat(path)
        except OSError:
            continue
        fingerprint[filename] = (stat.st_mtime_ns, stat.st_size)
    return fingerprint


_repository_fingerprint = repository_fingerprint


def load_requirement_rows(repo_path: str) -> RequirementLoadResult:
    """Load requirements from YAML files.

    Files that match ``REQ-*.yaml`` (or legacy ``REQ_*.yaml``) but cannot be
    parsed (or have no id) are reported as warnings and placed in
    ``protected_files``.  Protected files are never deleted by
    ``build_write_plan``.
    """

    rows: list[Requirement] = []
    parent_links: set[tuple[str, str]] = set()
    warnings: list[str] = []
    custom_columns: list[str] = []
    seen_custom: set[str] = set()
    protected_files: set[str] = set()

    if not os.path.isdir(repo_path):
        return RequirementLoadResult(rows, parent_links, warnings, custom_columns, protected_files)

    fingerprint = repository_fingerprint(repo_path)
    for filename in sorted(os.listdir(repo_path)):
        if not is_requirement_filename(filename):
            continue
        path = os.path.join(repo_path, filename)
        if not os.path.isfile(path):
            continue
        try:
            meta = read_requirement_yaml(path)
            req_id = stringify(meta.get("id")).strip()
            if not req_id:
                raise ValueError("missing id; file left untouched")
            parents_meta = meta.get("parents") or []
            if isinstance(parents_meta, str):
                parents_meta = [part.strip() for part in parents_meta.split(",")]
            if not isinstance(parents_meta, (list, tuple, set)):
                raise ValueError(
                    "'parents' must be a list or comma-separated string; file left untouched"
                )
            # Only contribute custom columns after the whole file validates, so
            # a malformed file cannot add spurious empty columns.
            for key in meta.keys():
                key_name = str(key).strip()
                if not key_name or key_name in KNOWN_META_KEYS or key_name in seen_custom:
                    continue
                seen_custom.add(key_name)
                custom_columns.append(key_name)
            row = Requirement.from_metadata(meta, filename=filename)
            rows.append(row)
            for parent in parents_meta:
                parent_code = stringify(parent).strip()
                if parent_code and parent_code != req_id:
                    parent_links.add((req_id, parent_code))
        except (OSError, UnicodeError, yaml.YAMLError, ValueError) as exc:
            warnings.append(f"{filename}: {exc}")
            protected_files.add(filename)

    for row in rows:
        for column in custom_columns:
            row.values.setdefault(column, "")

    rows.sort(key=lambda row: (row.id.lower(), row.id))
    for row_number, row in enumerate(rows, start=1):
        row.rowid = str(row_number)

    return RequirementLoadResult(
        rows, parent_links, warnings, custom_columns, protected_files, fingerprint
    )


_load_requirement_rows = load_requirement_rows


def validate_rows(
    rows: list[dict] | list[Requirement],
    parent_links: set[tuple[str, str]] | None = None,
    protected_files: set[str] | None = None,
) -> list[ValidationIssue]:
    """Return save-time issues: errors block saving, warnings do not."""

    return RequirementSet(
        requirements=list(rows),
        parent_links=set(parent_links or set()),
        protected_files=set(protected_files or set()),
    ).validate()


_validate_rows = validate_rows


def _meta_from_row(
    row: Requirement | dict, parent_links: set[tuple[str, str]]
) -> tuple[str, dict]:
    requirement = as_requirement(row)
    return requirement.id, requirement.to_metadata(parent_links)


def _compute_write_plan(
    repo_path: str,
    rows: list[Requirement] | list[dict],
    parent_links: set[tuple[str, str]],
    protected_files: set[str] | None = None,
) -> WritePlan:
    """Compute every file write and deletion without touching the repository."""

    protected = {name.lower() for name in (protected_files or set())}
    requirements = [as_requirement(row) for row in rows]
    valid_ids = {requirement.id for requirement in requirements}
    clean_links = {
        (child, parent)
        for (child, parent) in parent_links
        if child in valid_ids and parent in valid_ids and child != parent
    }

    writes: dict[str, str] = {}
    # Reserve protected names so a new row can never overwrite a malformed
    # file that the loader deliberately left untouched.
    used_lower: set[str] = set(protected)

    existing_ids: dict[str, str] = {}
    if os.path.isdir(repo_path):
        for filename in os.listdir(repo_path):
            if filename.lower() in protected or not is_requirement_filename(filename):
                continue
            try:
                meta = read_requirement_yaml(os.path.join(repo_path, filename))
            except (OSError, ValueError, yaml.YAMLError):
                continue
            existing_id = stringify(meta.get("id")).strip()
            if existing_id:
                existing_ids[filename.lower()] = existing_id

    for requirement in requirements:
        req_id = requirement.id
        meta = requirement.to_metadata(clean_links)
        content = yaml.safe_dump(
            meta,
            sort_keys=False,
            allow_unicode=True,
            default_flow_style=False,
        )
        proposed = stringify(requirement.filename).strip() or requirement_filename(req_id)
        if not is_requirement_filename(proposed):
            proposed = requirement_filename(req_id)
        existing_id = existing_ids.get(proposed.lower())
        if existing_id and existing_id != req_id:
            raise ValidationError(
                f"requirement id in {proposed} cannot be changed from "
                f"'{existing_id}' to '{req_id}'"
            )
        base, ext = os.path.splitext(proposed)
        index = 1
        while proposed.lower() in used_lower:
            proposed = f"{base}_{index}{ext}"
            index += 1
        used_lower.add(proposed.lower())
        writes[proposed] = content

    # Requirement IDs (and therefore files) are immutable: saving only writes
    # files, it never removes requirement YAML. Orphan files that are no longer
    # represented in memory are left in place so a data-loading problem can
    # never silently delete a requirement.
    return WritePlan(writes=writes, protected_files=set(protected_files or set()))


def build_write_plan(
    repo_path: str,
    rows: list[Requirement] | list[dict],
    parent_links: set[tuple[str, str]],
    protected_files: set[str] | None = None,
) -> WritePlan:
    """Public wrapper around the write-plan computation."""

    return _compute_write_plan(repo_path, rows, parent_links, protected_files)


_build_requirement_rows = build_write_plan
_build_write_plan = build_write_plan


def stageable_paths(repo_path: str, paths: list[str]) -> list[str]:
    """Keep paths that exist, are tracked now, or were tracked at HEAD.

    The HEAD check matters for staged deletions: once ``git add -u`` removes a
    path from the index, ``git ls-files --error-unmatch`` no longer finds it,
    but the deletion still has to be included in the commit.
    """

    return GitClient(repo_path).stageable_paths(paths)


def stage_paths(repo_path: str, paths: list[str]) -> str:
    """Stage only ``paths``; return an error message or an empty string."""

    return GitClient(repo_path).stage_paths(paths)


def commit_paths(repo_path: str, paths: list[str], message: str) -> CommitResult:
    """Stage and commit only ``paths``, leaving other user changes alone."""

    return GitClient(repo_path).commit(paths, message)


_commit_requirement_changes = commit_paths


def save_title_metadata(
    repo_path: str,
    metadata: dict | None,
    message: str = "Update title page metadata",
) -> CommitResult:
    """Write the repository's title-page metadata and commit the change.

    The existing ``title.yaml``/``title.yml`` is reused when present. Empty
    metadata removes the title file and commits the deletion. Only the title
    file is staged, so unrelated working-tree changes are left alone.
    """

    repo_path = os.path.abspath(repo_path)
    existing = [
        name
        for name in sorted(os.listdir(repo_path))
        if name.lower() in TITLE_FILE_NAMES
        and os.path.isfile(os.path.join(repo_path, name))
    ]

    if not metadata:
        if not existing:
            return CommitResult(True, "Nothing to commit", False)
        plan = WritePlan(deletes=set(existing))
        commit_message = "Remove title page metadata"
    else:
        target_name = existing[0] if existing else "title.yaml"
        content = yaml.safe_dump(
            metadata,
            sort_keys=False,
            allow_unicode=True,
            default_flow_style=False,
        )
        plan = WritePlan(writes={target_name: content})
        commit_message = message

    # Reuse the transactional write path so a failed commit restores the
    # previous title file instead of leaving the working tree modified.
    transaction = RequirementWriteTransaction(repo_path, plan)
    try:
        result = transaction.commit(commit_message)
        if not result.ok:
            transaction.rollback()
        return result
    except Exception:
        transaction.rollback()
        raise
    finally:
        transaction.close()


_save_title_metadata = save_title_metadata


class RequirementWriteTransaction:
    """Apply a write plan, stage it, and allow preview/commit/rollback."""

    def __init__(self, repo_path: str, plan: WritePlan):
        self.repo_path = os.path.abspath(repo_path)
        self.plan = plan
        self.paths = plan.paths
        self._git = GitClient(self.repo_path)
        self.diff = ""
        self.changed = False
        self._tmp_dir: str | None = None
        self._backup_dir: str | None = None
        self._temp_files: dict[str, str] = {}
        self._backup_files: dict[str, str] = {}
        self._original_exists: dict[str, bool] = {}
        self._applied = False
        self._staged = False
        self._committed = False
        self._rollback_flag = False
        try:
            self._prepare()
        except Exception:
            self.rollback()
            self.close()
            raise

    def _prepare(self) -> None:
        self._tmp_dir = tempfile.mkdtemp(prefix=".babyreqs-write-", dir=self.repo_path)
        self._backup_dir = tempfile.mkdtemp(prefix=".babyreqs-backup-", dir=self.repo_path)

        for index, (filename, content) in enumerate(self.plan.writes.items()):
            temp_name = f"write_{index}.yaml"
            temp_path = os.path.join(self._tmp_dir, temp_name)
            with open(temp_path, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(content)
            self._temp_files[filename] = temp_path

        for index, filename in enumerate(self.paths):
            source = os.path.join(self.repo_path, filename)
            exists = os.path.isfile(source)
            self._original_exists[filename] = exists
            if exists:
                backup_path = os.path.join(self._backup_dir, f"backup_{index}.yaml")
                shutil.copy2(source, backup_path)
                self._backup_files[filename] = backup_path

        # From here on files may be mutated, so rollback must restore them.
        self._applied = True
        for filename, temp_path in self._temp_files.items():
            os.replace(temp_path, os.path.join(self.repo_path, filename))
        for filename in sorted(self.plan.deletes):
            target = os.path.join(self.repo_path, filename)
            if os.path.isfile(target):
                os.remove(target)

        self._stageable_paths = self._git.stageable_paths(self.paths)
        if self._stageable_paths:
            error = self._git.stage_paths(self._stageable_paths)
            if error:
                raise RepositoryError(error)
            self._staged = True
            changed, diff_text, diff_error = self._git.diff_cached(self._stageable_paths)
            if diff_error:
                raise RepositoryError(diff_error)
            if changed:
                self.changed = True
                self.diff = diff_text

    def commit(self, message: str = "Update requirements from babyreqs") -> CommitResult:
        if self._committed:
            return CommitResult(False, "Transaction was already committed")
        if not self._applied:
            return CommitResult(False, "Transaction has no applied changes")
        if not self.changed:
            self._committed = True
            return CommitResult(True, "No changes to commit", False)

        result = commit_paths_from_staged(self.repo_path, self._stageable_paths, message)
        if result.ok:
            self._committed = True
        return result

    def rollback(self) -> None:
        if self._committed or self._rolled_back():
            return
        for filename in self.paths:
            target = os.path.join(self.repo_path, filename)
            backup = self._backup_files.get(filename)
            if backup and os.path.isfile(backup):
                os.replace(backup, target)
            elif not self._original_exists.get(filename, False) and os.path.isfile(target):
                os.remove(target)
        if self._staged and self._stageable_paths:
            self._git.reset_paths(self._stageable_paths)
        self._rollback_flag = True

    def _rolled_back(self) -> bool:
        return bool(getattr(self, "_rollback_flag", False))

    def close(self) -> None:
        for directory in (self._tmp_dir, self._backup_dir):
            if directory and os.path.isdir(directory):
                shutil.rmtree(directory, ignore_errors=True)
        self._tmp_dir = None
        self._backup_dir = None

    def __enter__(self) -> "RequirementWriteTransaction":
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        if exc_type is not None:
            self.rollback()
        self.close()
        return False


def commit_paths_from_staged(repo_path: str, paths: list[str], message: str) -> CommitResult:
    """Commit paths that are already staged, without re-staging anything."""

    return GitClient(repo_path).commit_staged(paths, message)


def initialize_repository(
    path: str, title_metadata: dict | None = None
) -> CommitResult:
    """Create a new git repository containing a README and example title file.

    ``title_metadata`` overrides the example ``title.yaml`` contents; when it is
    omitted, a generic template is written. Both files are included in the
    initial commit.
    """

    os.makedirs(path, exist_ok=False)
    try:
        readme = os.path.join(path, "README.md")
        with open(readme, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(
                "# Requirements\n\n"
                "Each requirement is stored as a `REQ-*.yaml` file in this "
                "repository, named after its `id`.\n\n"
                "- `title.yaml` supplies title-page fields for PDF exports.\n"
                "- `git log` records every saved change.\n"
                "- Open this directory with `babyreqs` (GUI) or validate it with\n"
                "  `babyreqs-cli validate .`.\n"
            )

        initial_paths = ["README.md"]
        title_path = os.path.join(path, "title.yaml")
        with open(title_path, "w", encoding="utf-8", newline="\n") as handle:
            yaml.safe_dump(
                title_metadata or DEFAULT_TITLE_METADATA,
                handle,
                sort_keys=False,
                allow_unicode=True,
                default_flow_style=False,
            )
        initial_paths.append("title.yaml")

        initialized = run_git(path, "init", "-q", "-b", "main")
        if initialized.returncode != 0:
            initialized = run_git(path, "init", "-q")
            if initialized.returncode != 0:
                error = git_error(initialized)
                shutil.rmtree(path, ignore_errors=True)
                return CommitResult(False, error)
            symbolic = run_git(path, "symbolic-ref", "HEAD", "refs/heads/main")
            if symbolic.returncode != 0:
                error = git_error(symbolic)
                shutil.rmtree(path, ignore_errors=True)
                return CommitResult(False, error)

        result = commit_paths(path, initial_paths, "Initialize requirements repository")
        if not result.ok:
            # Do not leave a half-initialized directory behind on failure.
            shutil.rmtree(path, ignore_errors=True)
        return result
    except Exception:
        shutil.rmtree(path, ignore_errors=True)
        raise


_initialize_repository = initialize_repository


class RequirementsRepository:
    """Object-oriented facade over a babyreqs git repository.

    It owns the repository path and a :class:`GitClient`, and exposes loading,
    saving and title-page operations.  Module-level functions remain available
    and are implemented in terms of the same primitives for compatibility.
    """

    def __init__(self, path: str):
        self.path = os.path.abspath(path)
        self.git = GitClient(self.path)

    # -- discovery -----------------------------------------------------
    def is_repository(self) -> bool:
        return self.git.is_repository()

    def load_rows(self) -> RequirementLoadResult:
        return load_requirement_rows(self.path)

    def load(self) -> RequirementSet:
        return RequirementSet.from_load_result(self.load_rows())

    # -- saving --------------------------------------------------------
    def prepare_save(
        self,
        document: RequirementSet | RequirementLoadResult,
        message: str = "Update requirements from babyreqs",
    ) -> RequirementWriteTransaction:
        if isinstance(document, RequirementLoadResult):
            plan = build_write_plan(
                self.path,
                document.rows,
                document.parent_links,
                document.protected_files,
            )
        else:
            plan = document.write_plan(self.path)
        return RequirementWriteTransaction(self.path, plan)

    def save(
        self,
        document: RequirementSet | RequirementLoadResult,
        message: str = "Update requirements from babyreqs",
    ) -> CommitResult:
        transaction = self.prepare_save(document, message)
        try:
            result = transaction.commit(message)
            if not result.ok:
                transaction.rollback()
            return result
        except Exception:
            transaction.rollback()
            raise
        finally:
            transaction.close()

    # -- title page ----------------------------------------------------
    def load_title_page(self) -> dict:
        from .pdf_title import load_title_metadata

        return load_title_metadata(self.path)

    def save_title_page(
        self, metadata: dict | None, message: str = "Update title page metadata"
    ) -> CommitResult:
        return save_title_metadata(self.path, metadata, message)

    # -- lifecycle -----------------------------------------------------
    def initialize(self, title_metadata: dict | None = None) -> CommitResult:
        return initialize_repository(self.path, title_metadata=title_metadata)

    def diff(self) -> str:
        return self.git.diff_requirements()


def is_git_repository(path: str) -> bool:
    return (
        os.path.isdir(path)
        and run_git(path, "rev-parse", "--git-dir").returncode == 0
    )


_is_git_repository = is_git_repository


def write_text_atomic(path: str, content: str) -> None:
    """Write a text file atomically inside its own directory."""

    directory = os.path.dirname(os.path.abspath(path)) or "."
    os.makedirs(directory, exist_ok=True)
    fd, temp_path = tempfile.mkstemp(prefix=".babyreqs-", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(content)
        os.replace(temp_path, path)
    except Exception:
        if os.path.exists(temp_path):
            os.remove(temp_path)
        raise


def requirements_diff(repo_path: str) -> str:
    """Return a diff of all requirement files (used by the CLI)."""

    result = run_git(repo_path, "diff", "HEAD", "--", "REQ-*.yaml", "REQ_*.yaml")
    return result.stdout if result.returncode == 0 else ""


def safe_relative_path(repo_path: str, name: str) -> str:
    """Return a POSIX-style path relative to ``repo_path`` for git commands."""

    return Path(name).as_posix()
