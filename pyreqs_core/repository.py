"""Repository, YAML and git operations for pyreqs.

All filesystem changes made here are explicit and reversible.  In particular,
save operations never delete files that could not be loaded, and git commits
are restricted to the requirement paths involved in the operation.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

import yaml

from .common import (
    BASE_COLUMNS,
    DEFAULT_TITLE_METADATA,
    KNOWN_META_KEYS,
    REQUIREMENT_FILE_PREFIX,
    REQUIREMENT_FILE_SUFFIX,
    STATUS_CHOICES,
    TITLE_FILE_NAMES,
    CommitResult,
    LegacyChange,
    RequirementLoadResult,
    ValidationIssue,
    WritePlan,
)


def run_git(repo_path: str, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", repo_path, *args],
        text=True,
        capture_output=True,
        check=False,
    )


_run_git = run_git


def git_error(result: subprocess.CompletedProcess[str]) -> str:
    return (result.stderr or result.stdout or "git command failed").strip()


_git_error = git_error


def stringify(value) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (list, tuple)):
        return ", ".join(stringify(item) for item in value)
    return str(value)


_stringify = stringify


def requirement_filename(req_id: str) -> str:
    """Build a filename that always matches REQ_*.yaml."""
    sanitized = re.sub(r"[^A-Za-z0-9._-]+", "_", (req_id or "").strip())
    sanitized = sanitized.replace("-", "_").strip("._")
    if sanitized[:4].upper() == REQUIREMENT_FILE_PREFIX:
        stem = f"{REQUIREMENT_FILE_PREFIX}{sanitized[4:]}"
    elif (
        sanitized[:3].upper() == "REQ"
        and (len(sanitized) == 3 or sanitized[3].isdigit())
    ):
        stem = f"{REQUIREMENT_FILE_PREFIX}{sanitized[3:].lstrip('_')}"
    else:
        stem = (
            f"{REQUIREMENT_FILE_PREFIX}{sanitized}"
            if sanitized
            else f"{REQUIREMENT_FILE_PREFIX}requirement"
        )
    return f"{stem}{REQUIREMENT_FILE_SUFFIX}"


_requirement_filename = requirement_filename


def is_requirement_filename(filename: str) -> bool:
    return (
        filename.startswith(REQUIREMENT_FILE_PREFIX)
        and filename.lower().endswith(REQUIREMENT_FILE_SUFFIX)
    )


_is_requirement_filename = is_requirement_filename


def read_requirement_yaml(path: str) -> dict:
    with open(path, "r", encoding="utf-8") as handle:
        data = yaml.safe_load(handle.read())
    if data is None:
        data = {}
    if not isinstance(data, dict):
        raise ValueError("requirement YAML must be a mapping")
    return data


_read_requirement_yaml = read_requirement_yaml


def is_requirement_file(path: str) -> bool:
    try:
        data = read_requirement_yaml(path)
    except (OSError, UnicodeError, yaml.YAMLError, ValueError):
        return False
    return "id" in data


_is_requirement_file = is_requirement_file


def split_front_matter_compat(text: str) -> tuple[dict, str]:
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


_split_front_matter_compat = split_front_matter_compat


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

    Files that match ``REQ_*.yaml`` but cannot be parsed (or have no id) are
    reported as warnings and placed in ``protected_files``.  Protected files
    are never deleted by ``build_write_plan``.
    """

    rows: list[dict] = []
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
            values = {key: stringify(meta.get(key)) for key in BASE_COLUMNS}
            for column in custom_columns:
                values.setdefault(column, stringify(meta.get(column)))
            rows.append({"rowid": None, "filename": filename, "values": values})
            for parent in parents_meta:
                parent_code = stringify(parent).strip()
                if parent_code and parent_code != req_id:
                    parent_links.add((req_id, parent_code))
        except (OSError, UnicodeError, yaml.YAMLError, ValueError) as exc:
            warnings.append(f"{filename}: {exc}")
            protected_files.add(filename)

    for row in rows:
        for column in custom_columns:
            row["values"].setdefault(column, "")

    rows.sort(key=lambda row: (row["values"].get("id", "").lower(), row["values"].get("id", "")))
    for row_number, row in enumerate(rows, start=1):
        row["rowid"] = str(row_number)

    return RequirementLoadResult(
        rows, parent_links, warnings, custom_columns, protected_files, fingerprint
    )


_load_requirement_rows = load_requirement_rows


def validate_rows(
    rows: list[dict],
    parent_links: set[tuple[str, str]] | None = None,
    protected_files: set[str] | None = None,
) -> list[ValidationIssue]:
    """Return save-time issues: errors block saving, warnings do not."""

    issues: list[ValidationIssue] = []
    seen_ids: set[str] = set()
    valid_ids: set[str] = set()

    for index, row in enumerate(rows, start=1):
        filename = row.get("filename") or f"row {index}"
        values = row.get("values", {})
        req_id = stringify(values.get("id")).strip()
        title = stringify(values.get("title")).strip()
        status = stringify(values.get("status")).strip() or "Draft"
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
                    f"unknown status '{status}' (expected one of: {', '.join(STATUS_CHOICES)})",
                    "warning",
                )
            )

    for child, parent in sorted(parent_links or set()):
        if child not in valid_ids:
            issues.append(ValidationIssue(child, f"unknown requirement linked as child of '{parent}'", "warning"))
        if parent not in valid_ids:
            issues.append(ValidationIssue(child, f"link to unknown parent '{parent}' will be dropped", "warning"))

    for filename in sorted(protected_files or set()):
        issues.append(
            ValidationIssue(
                filename,
                "could not be loaded; the file will be preserved unchanged",
                "warning",
            )
        )

    return issues


_validate_rows = validate_rows


def _meta_from_row(row: dict, parent_links: set[tuple[str, str]]) -> tuple[str, dict]:
    values = row["values"]
    req_id = stringify(values.get("id")).strip()
    meta = {
        "id": req_id,
        "title": stringify(values.get("title")).strip(),
        "reference": stringify(values.get("reference")).strip(),
        "status": stringify(values.get("status")).strip() or "Draft",
        "rationale": stringify(values.get("rationale")).strip(),
        "parents": sorted(
            {parent for (child, parent) in parent_links if child == req_id},
            key=str.lower,
        ),
        "notes": stringify(values.get("notes")).strip(),
    }
    for key, value in values.items():
        if key in KNOWN_META_KEYS or key in meta:
            continue
        meta[key] = stringify(value).strip()
    content = yaml.safe_dump(
        meta,
        sort_keys=False,
        allow_unicode=True,
        default_flow_style=False,
    )
    return req_id, content


def build_write_plan(
    repo_path: str,
    rows: list[dict],
    parent_links: set[tuple[str, str]],
    protected_files: set[str] | None = None,
) -> WritePlan:
    """Compute every file write and deletion without touching the repository."""

    protected = {name.lower() for name in (protected_files or set())}
    valid_ids = {stringify(row["values"].get("id")).strip() for row in rows}
    clean_links = {
        (child, parent)
        for (child, parent) in parent_links
        if child in valid_ids and parent in valid_ids and child != parent
    }

    writes: dict[str, str] = {}
    # Reserve protected names so a new row can never overwrite a malformed
    # file that the loader deliberately left untouched.
    used_lower: set[str] = set(protected)
    desired_lower: set[str] = set()

    for row in rows:
        req_id, content = _meta_from_row(row, clean_links)
        proposed = stringify(row.get("filename")).strip() or requirement_filename(req_id)
        if not is_requirement_filename(proposed):
            proposed = requirement_filename(req_id)
        base, ext = os.path.splitext(proposed)
        index = 1
        while proposed.lower() in used_lower:
            proposed = f"{base}_{index}{ext}"
            index += 1
        used_lower.add(proposed.lower())
        desired_lower.add(proposed.lower())
        writes[proposed] = content

    deletes: set[str] = set()
    if os.path.isdir(repo_path):
        for filename in os.listdir(repo_path):
            name_lower = filename.lower()
            if not is_requirement_filename(filename):
                continue
            if name_lower in desired_lower or name_lower in protected:
                continue
            path = os.path.join(repo_path, filename)
            if os.path.isfile(path):
                deletes.add(filename)

    return WritePlan(writes=writes, deletes=deletes, protected_files=set(protected_files or set()))


_build_requirement_rows = build_write_plan
_build_write_plan = build_write_plan


def stageable_paths(repo_path: str, paths: list[str]) -> list[str]:
    """Drop deleted paths git has never tracked; keep tracked deletions."""

    result: list[str] = []
    for path in sorted({name for name in paths if name}):
        if os.path.exists(os.path.join(repo_path, path)):
            result.append(path)
            continue
        tracked = run_git(repo_path, "ls-files", "--error-unmatch", "--", path)
        if tracked.returncode == 0:
            result.append(path)
    return result


def stage_paths(repo_path: str, paths: list[str]) -> str:
    """Stage only ``paths``; return an error message or an empty string."""

    existing = [
        path for path in paths if os.path.exists(os.path.join(repo_path, path))
    ]
    deleted = [path for path in paths if path not in existing]
    if existing:
        added = run_git(repo_path, "add", "-A", "--", *existing)
        if added.returncode != 0:
            return git_error(added)
    if deleted:
        removed = run_git(repo_path, "add", "-u", "--", *deleted)
        if removed.returncode != 0:
            return git_error(removed)
    return ""


def commit_paths(repo_path: str, paths: list[str], message: str) -> CommitResult:
    """Stage and commit only ``paths``, leaving other user changes alone."""

    paths = stageable_paths(repo_path, paths)
    if not paths:
        return CommitResult(True, "Nothing to commit", False)

    error = stage_paths(repo_path, paths)
    if error:
        return CommitResult(False, error)

    quiet = run_git(repo_path, "diff", "--cached", "--quiet", "--", *paths)
    if quiet.returncode == 0:
        return CommitResult(True, "No changes to commit", False)
    if quiet.returncode != 1:
        return CommitResult(False, git_error(quiet))

    committed = run_git(repo_path, "commit", "-m", message, "--", *paths)
    if committed.returncode != 0:
        return CommitResult(False, git_error(committed))

    head = run_git(repo_path, "rev-parse", "--short", "HEAD")
    return CommitResult(True, "", True, head.stdout.strip() if head.returncode == 0 else "")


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
        for name in existing:
            os.remove(os.path.join(repo_path, name))
        return commit_paths(repo_path, existing, "Remove title page metadata")

    target_name = existing[0] if existing else "title.yaml"
    content = yaml.safe_dump(
        metadata,
        sort_keys=False,
        allow_unicode=True,
        default_flow_style=False,
    )
    target = os.path.join(repo_path, target_name)
    previous = None
    if os.path.isfile(target):
        with open(target, encoding="utf-8") as handle:
            previous = handle.read()
    if previous != content:
        with open(target, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(content)

    return commit_paths(repo_path, [target_name], message)


_save_title_metadata = save_title_metadata


class RequirementWriteTransaction:
    """Apply a write plan, stage it, and allow preview/commit/rollback."""

    def __init__(self, repo_path: str, plan: WritePlan):
        self.repo_path = os.path.abspath(repo_path)
        self.plan = plan
        self.paths = plan.paths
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
        self._tmp_dir = tempfile.mkdtemp(prefix=".pyreqs-write-", dir=self.repo_path)
        self._backup_dir = tempfile.mkdtemp(prefix=".pyreqs-backup-", dir=self.repo_path)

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

        self._stageable_paths = stageable_paths(self.repo_path, self.paths)
        if self._stageable_paths:
            error = stage_paths(self.repo_path, self._stageable_paths)
            if error:
                raise RuntimeError(error)
            self._staged = True
            quiet = run_git(
                self.repo_path, "diff", "--cached", "--quiet", "--", *self._stageable_paths
            )
            if quiet.returncode == 1:
                self.changed = True
                diff = run_git(
                    self.repo_path, "diff", "--cached", "--", *self._stageable_paths
                )
                self.diff = diff.stdout if diff.returncode == 0 else ""
            elif quiet.returncode != 0:
                raise RuntimeError(git_error(quiet))

    def commit(self, message: str = "Update requirements from pyreqs") -> CommitResult:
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
            run_git(self.repo_path, "reset", "-q", "--", *self._stageable_paths)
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

    paths = stageable_paths(repo_path, paths)
    if not paths:
        return CommitResult(True, "No changes to commit", False)
    committed = run_git(repo_path, "commit", "-m", message, "--", *paths)
    if committed.returncode != 0:
        return CommitResult(False, git_error(committed))
    head = run_git(repo_path, "rev-parse", "--short", "HEAD")
    return CommitResult(True, "", True, head.stdout.strip() if head.returncode == 0 else "")


def is_legacy_requirement_filename(filename: str) -> bool:
    upper = filename.upper()
    if not (upper.startswith("REQ-") or upper.startswith("REQ_")):
        return False
    return upper.endswith((".MD", ".YML")) or upper.endswith(".YAML") and upper.startswith("REQ-")


def _read_legacy_file(path: str) -> dict:
    if path.lower().endswith(".md"):
        with open(path, "r", encoding="utf-8") as handle:
            meta, notes = split_front_matter_compat(handle.read())
        data = dict(meta)
        if notes and not str(data.get("notes", "")).strip():
            data["notes"] = notes
        return data
    return read_requirement_yaml(path)


def plan_legacy_migrations(repo_path: str) -> list[LegacyChange]:
    """List legacy files and their proposed REQ_*.yaml names, without changes."""

    if not os.path.isdir(repo_path):
        return []
    existing = {name.lower() for name in os.listdir(repo_path)}
    used = set(existing)
    changes: list[LegacyChange] = []

    for filename in sorted(os.listdir(repo_path)):
        if not is_legacy_requirement_filename(filename):
            continue
        source = os.path.join(repo_path, filename)
        if not os.path.isfile(source):
            continue
        try:
            data = _read_legacy_file(source)
        except (OSError, UnicodeError, yaml.YAMLError, ValueError):
            continue
        req_id = stringify(data.get("id")).strip()
        if not req_id:
            continue
        target_name = requirement_filename(req_id)
        base, ext = os.path.splitext(target_name)
        index = 1
        while target_name.lower() in used and os.path.abspath(
            os.path.join(repo_path, target_name)
        ) != os.path.abspath(source):
            target_name = f"{base}_{index}{ext}"
            index += 1
        used.add(target_name.lower())
        changes.append(LegacyChange(source=filename, target=target_name))

    return changes


detect_legacy_requirement_files = plan_legacy_migrations
_detect_legacy_requirement_files = plan_legacy_migrations
_plan_legacy_migrations = plan_legacy_migrations


def migrate_legacy_requirement_filenames(repo_path: str) -> list[LegacyChange]:
    """Apply planned legacy migrations, restoring originals on failure."""

    changes = plan_legacy_migrations(repo_path)
    if not changes:
        return []

    backups: dict[str, tuple[str, str]] = {}
    created_targets: set[str] = set()
    backup_dir = tempfile.mkdtemp(prefix=".pyreqs-migrate-", dir=repo_path)
    applied: list[LegacyChange] = []
    try:
        for index, change in enumerate(changes):
            source = os.path.join(repo_path, change.source)
            target = os.path.join(repo_path, change.target)
            data = _read_legacy_file(source)
            content = yaml.safe_dump(
                data,
                sort_keys=False,
                allow_unicode=True,
                default_flow_style=False,
            )
            for label, path in (("source", source), ("target", target)):
                key = f"{label}{index}"
                if os.path.isfile(path) and key not in backups:
                    backup_path = os.path.join(backup_dir, key)
                    shutil.copy2(path, backup_path)
                    backups[key] = (path, backup_path)
            if not os.path.isfile(target):
                created_targets.add(target)
            with open(target, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(content)
            if os.path.abspath(source) != os.path.abspath(target):
                os.remove(source)
            applied.append(change)
    except Exception:
        for original, backup in backups.values():
            if os.path.isfile(backup):
                os.replace(backup, original)
        for target in created_targets:
            if os.path.isfile(target):
                os.remove(target)
        raise
    finally:
        shutil.rmtree(backup_dir, ignore_errors=True)

    return applied


_migrate_legacy_requirement_filenames = migrate_legacy_requirement_filenames


def initialize_repository(
    path: str, title_metadata: dict | None = None
) -> CommitResult:
    """Create a new git repository containing a README and example title file.

    ``title_metadata`` overrides the example ``title.yaml`` contents; when it is
    omitted, a generic template is written. Both files are included in the
    initial commit.
    """

    os.makedirs(path, exist_ok=False)
    readme = os.path.join(path, "README.md")
    with open(readme, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(
            "# Requirements\n\n"
            "Each requirement is stored as a `REQ_*.yaml` file in this repository.\n"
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
            return CommitResult(False, git_error(initialized))
        symbolic = run_git(path, "symbolic-ref", "HEAD", "refs/heads/main")
        if symbolic.returncode != 0:
            return CommitResult(False, git_error(symbolic))

    return commit_paths(path, initial_paths, "Initialize requirements repository")


_initialize_repository = initialize_repository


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
    fd, temp_path = tempfile.mkstemp(prefix=".pyreqs-", dir=directory)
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

    result = run_git(repo_path, "diff", "HEAD", "--", "REQ_*.yaml")
    return result.stdout if result.returncode == 0 else ""


def safe_relative_path(repo_path: str, name: str) -> str:
    """Return a POSIX-style path relative to ``repo_path`` for git commands."""

    return Path(name).as_posix()
