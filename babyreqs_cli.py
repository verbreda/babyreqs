#!/usr/bin/env python3
"""Headless commands for babyreqs.

Unlike the GUI, this module never imports wxPython, so it works on servers and
in CI environments.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import sys

from babyreqs_core import (
    BASE_COLUMNS,
    VIRTUAL_COLUMNS,
    RequirementSet,
    RequirementsRepository,
    _PdfDocument,
    build_requirements_pdf,
    is_git_repository,
    plantuml_available,
    plantuml_status,
)


def _repo_path(value: str) -> str:
    return os.path.abspath(os.path.expanduser(value))


def _load(repo: str) -> RequirementSet:
    return RequirementsRepository(repo).load()


def cmd_validate(args: argparse.Namespace) -> int:
    repo = _repo_path(args.repository)
    if not is_git_repository(repo):
        print(f"error: not a git repository: {repo}", file=sys.stderr)
        return 2

    document = _load(repo)
    issues = document.validate()
    for issue in issues:
        print(f"{issue.level}: {issue}")

    print(
        f"Validated {len(document.requirements)} requirement(s), "
        f"{len(document.parent_links)} parent link(s), "
        f"{len(issues)} issue(s)."
    )
    blocking = [issue for issue in issues if issue.level == "error"]
    if blocking or (args.strict and issues):
        return 1
    return 0


def _all_rows(document: RequirementSet):
    rows = []
    for requirement in document.requirements:
        values = dict(requirement.values)
        req_id = requirement.id
        values["parents"] = ", ".join(document.parents_of(req_id))
        values["children"] = ", ".join(document.children_of(req_id))
        rows.append(values)
    return rows


def cmd_list(args: argparse.Namespace) -> int:
    repo = _repo_path(args.repository)
    if not is_git_repository(repo):
        print(f"error: not a git repository: {repo}", file=sys.stderr)
        return 2
    document = _load(repo)
    rows = _all_rows(document)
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

    document = _load(repo)
    rows = _all_rows(document)

    if args.csv:
        columns = BASE_COLUMNS + [col for col in document.custom_columns if col not in BASE_COLUMNS] + VIRTUAL_COLUMNS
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
        document_pdf = _PdfDocument()
        build_requirements_pdf(
            document_pdf, document.requirements, document.parent_links, repo
        )
        document_pdf.save(os.path.abspath(args.pdf))
        print(f"Wrote PDF to {args.pdf}")
    return 0


def cmd_init(args: argparse.Namespace) -> int:
    path = _repo_path(args.path)
    try:
        result = RequirementsRepository(path).initialize()
    except OSError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if not result.ok:
        print(f"error: {result.message}", file=sys.stderr)
        return 1
    print(f"Initialized {path}" + (f" ({result.commit_hash})" if result.commit_hash else ""))
    return 0


def cmd_plantuml_status(args: argparse.Namespace) -> int:
    print(plantuml_status())
    return 0 if plantuml_available() else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="babyreqs-cli", description="Headless babyreqs commands")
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

    status = subparsers.add_parser("plantuml-status", help="Show the local PlantUML renderer")
    status.set_defaults(func=cmd_plantuml_status)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
