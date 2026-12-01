#!/usr/bin/env python3
"""Headless commands for pyreqs.

Unlike the GUI, this module never imports wxPython, so it works on servers and
in CI environments.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import sys

from pyreqs_core import (
    BASE_COLUMNS,
    VIRTUAL_COLUMNS,
    _build_requirements_pdf,
    _commit_requirement_changes,
    _initialize_repository,
    _load_requirement_rows,
    _migrate_legacy_requirement_filenames,
    _PdfDocument,
    _plan_legacy_migrations,
    _validate_rows,
    is_git_repository,
    plantuml_available,
    plantuml_status,
)


def _repo_path(value: str) -> str:
    return os.path.abspath(os.path.expanduser(value))


def cmd_validate(args: argparse.Namespace) -> int:
    repo = _repo_path(args.repository)
    if not is_git_repository(repo):
        print(f"error: not a git repository: {repo}", file=sys.stderr)
        return 2

    result = _load_requirement_rows(repo)
    issues = _validate_rows(result.rows, result.parent_links, result.protected_files)
    for issue in issues:
        print(f"{issue.level}: {issue}")

    print(
        f"Validated {len(result.rows)} requirement(s), "
        f"{len(result.parent_links)} parent link(s), "
        f"{len(issues)} issue(s)."
    )
    blocking = [issue for issue in issues if issue.level == "error"]
    if blocking or (args.strict and issues):
        return 1
    return 0


def _all_rows(result):
    parents = {}
    children = {}
    for child, parent in result.parent_links:
        parents.setdefault(child, []).append(parent)
        children.setdefault(parent, []).append(child)
    rows = []
    for row in result.rows:
        values = dict(row["values"])
        req_id = values.get("id", "")
        values["parents"] = ", ".join(sorted(parents.get(req_id, []), key=str.lower))
        values["children"] = ", ".join(sorted(children.get(req_id, []), key=str.lower))
        rows.append(values)
    return rows


def cmd_list(args: argparse.Namespace) -> int:
    repo = _repo_path(args.repository)
    result = _load_requirement_rows(repo)
    rows = _all_rows(result)
    if args.status:
        wanted = args.status.lower()
        rows = [row for row in rows if row.get("status", "").lower() == wanted]
    for row in rows:
        if args.json:
            continue
        print(f"{row.get('id', '')}\t{row.get('status', '')}\t{row.get('title', '')}")
    if args.json:
        print(json.dumps(rows, indent=2, ensure_ascii=False))
    return 0


def cmd_export(args: argparse.Namespace) -> int:
    repo = _repo_path(args.repository)
    if not args.csv and not args.pdf and not args.json:
        print("error: specify at least one of --csv, --pdf or --json", file=sys.stderr)
        return 2
    if not is_git_repository(repo):
        print(f"error: not a git repository: {repo}", file=sys.stderr)
        return 2

    result = _load_requirement_rows(repo)
    rows = _all_rows(result)

    if args.csv:
        columns = BASE_COLUMNS + [col for col in result.custom_columns if col not in BASE_COLUMNS] + VIRTUAL_COLUMNS
        with open(os.path.abspath(args.csv), "w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=columns, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(rows)
        print(f"Wrote {len(rows)} row(s) to {args.csv}")
    if args.json:
        with open(os.path.abspath(args.json), "w", encoding="utf-8") as handle:
            json.dump(rows, handle, indent=2, ensure_ascii=False)
            handle.write("\n")
        print(f"Wrote {len(rows)} row(s) to {args.json}")
    if args.pdf:
        document = _PdfDocument()
        _build_requirements_pdf(document, result.rows, result.parent_links, repo)
        document.save(os.path.abspath(args.pdf))
        print(f"Wrote PDF to {args.pdf}")
    return 0


def cmd_init(args: argparse.Namespace) -> int:
    path = _repo_path(args.path)
    try:
        result = _initialize_repository(path)
    except OSError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if not result.ok:
        print(f"error: {result.message}", file=sys.stderr)
        return 1
    print(f"Initialized {path}" + (f" ({result.commit_hash})" if result.commit_hash else ""))
    return 0


def cmd_migrate(args: argparse.Namespace) -> int:
    repo = _repo_path(args.repository)
    if not is_git_repository(repo):
        print(f"error: not a git repository: {repo}", file=sys.stderr)
        return 2
    changes = _plan_legacy_migrations(repo)
    if not changes:
        print("No legacy requirement files found.")
        return 0
    if not args.yes:
        for change in changes:
            print(change.describe())
        answer = input("Apply these changes? [y/N] ").strip().lower()
        if answer not in ("y", "yes"):
            return 1

    applied = _migrate_legacy_requirement_filenames(repo)
    paths = []
    for change in applied:
        paths.extend((change.source, change.target))
    result = _commit_requirement_changes(
        repo, paths, "Migrate legacy requirement files to REQ_*.yaml"
    )
    for change in applied:
        print(change.describe())
    if not result.ok:
        print(f"warning: commit failed: {result.message}", file=sys.stderr)
        return 1
    print(f"Migrated {len(applied)} file(s).")
    return 0


def cmd_plantuml_status(args: argparse.Namespace) -> int:
    print(plantuml_status())
    return 0 if plantuml_available() else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="pyreqs-cli", description="Headless pyreqs commands")
    subparsers = parser.add_subparsers(dest="command", required=True)

    validate = subparsers.add_parser("validate", help="Check YAML files for errors")
    validate.add_argument("repository")
    validate.add_argument("--strict", action="store_true", help="fail on warnings too")
    validate.set_defaults(func=cmd_validate)

    listing = subparsers.add_parser("list", help="List requirements")
    listing.add_argument("repository")
    listing.add_argument("--status", help="only show this status")
    listing.add_argument("--json", action="store_true", help="print JSON instead of a table")
    listing.set_defaults(func=cmd_list)

    export = subparsers.add_parser("export", help="Export requirements")
    export.add_argument("repository")
    export.add_argument("--csv", metavar="PATH")
    export.add_argument("--json", metavar="PATH")
    export.add_argument("--pdf", metavar="PATH")
    export.set_defaults(func=cmd_export)

    init = subparsers.add_parser("init", help="Create a new requirements repository")
    init.add_argument("path")
    init.set_defaults(func=cmd_init)

    migrate = subparsers.add_parser("migrate", help="Convert legacy requirement files")
    migrate.add_argument("repository")
    migrate.add_argument("--yes", action="store_true", help="do not prompt")
    migrate.set_defaults(func=cmd_migrate)

    status = subparsers.add_parser("plantuml-status", help="Show the local PlantUML renderer")
    status.set_defaults(func=cmd_plantuml_status)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
