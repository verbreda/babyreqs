from __future__ import annotations

import contextlib
import io
import os
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest.mock import patch

import yaml

from babyreqs_core import (
    DEFAULT_TITLE_METADATA,
    DEMO_SAMPLE_TITLE,
    CommitResult,
    Requirement,
    RequirementSet,
    RequirementTableModel,
    RequirementWriteTransaction,
    Status,
    _build_requirements_pdf,
    _build_write_plan,
    _initialize_repository,
    _load_requirement_rows,
    _validate_rows,
    _PdfDocument,
    filters_hiding_row,
    load_png,
    load_title_metadata,
    markdown,
    markdown_to_plain,
    merge_title_metadata,
    parse_markdown,
    render_markdown_html,
    render_plantuml_image,
    save_title_metadata,
)

ROOT = Path(__file__).resolve().parents[1]


def _git(path: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(path), *args],
        text=True,
        capture_output=True,
        check=False,
    )


def _make_repo(base: Path, name: str = "repo") -> Path:
    path = base / name
    path.mkdir()
    assert _git(path, "init", "-q", "-b", "main").returncode == 0
    _git(path, "config", "user.email", "test@example.com")
    _git(path, "config", "user.name", "Test User")
    return path


def _write_yaml(path: Path, data: dict) -> None:
    with open(path, "w", encoding="utf-8") as handle:
        yaml.safe_dump(data, handle, sort_keys=False)


def _chunk(kind: bytes, data: bytes) -> bytes:
    return (
        struct.pack(">I", len(data))
        + kind
        + data
        + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    )


def _tiny_png() -> bytes:
    header = struct.pack(">IIBBBBB", 1, 1, 8, 6, 0, 0, 0)
    raw = b"\x00\xff\x00\x00\xff"
    return (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", header)
        + _chunk(b"IDAT", zlib.compress(raw))
        + _chunk(b"IEND", b"")
    )


def _fake_plantuml_command(directory: Path) -> list[str]:
    script = directory / "fake_plantuml.py"
    script.write_text(
        "#!/usr/bin/env python3\n"
        "import sys\n"
        "sys.stdin.buffer.read()\n"
        f"sys.stdout.buffer.write({_tiny_png()!r})\n",
        encoding="utf-8",
    )
    script.chmod(0o755)
    return [sys.executable, str(script)]


class RepositoryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.repo = _make_repo(self.base)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_unreadable_file_is_preserved_and_unrelated_file_not_committed(self):
        _write_yaml(
            self.repo / "REQ_001.yaml",
            {"id": "REQ-001", "title": "Original", "status": "Draft"},
        )
        (self.repo / "REQ_BAD.yaml").write_text(":: not: valid: yaml\n", encoding="utf-8")
        (self.repo / "notes.txt").write_text("personal notes\n", encoding="utf-8")

        loaded = _load_requirement_rows(str(self.repo))
        self.assertIn("REQ_BAD.yaml", loaded.protected_files)
        self.assertEqual(len(loaded.rows), 1)
        self.assertTrue(loaded.warnings)

        loaded.rows[0]["values"]["title"] = "Updated"
        plan = _build_write_plan(
            str(self.repo), loaded.rows, loaded.parent_links, loaded.protected_files
        )
        self.assertNotIn("REQ_BAD.yaml", plan.deletes)

        transaction = RequirementWriteTransaction(str(self.repo), plan)
        try:
            result = transaction.commit("Update one requirement")
            self.assertTrue(result.ok)
            self.assertTrue(result.changed)
        finally:
            transaction.close()

        self.assertTrue((self.repo / "REQ_BAD.yaml").exists())
        self.assertEqual(
            _load_requirement_rows(str(self.repo)).rows[0]["values"]["title"],
            "Updated",
        )
        # notes.txt was never staged or committed.
        status = _git(self.repo, "status", "--porcelain", "--", "notes.txt").stdout
        self.assertIn("notes.txt", status)
        committed = _git(self.repo, "show", "--name-only", "--pretty=format:", "HEAD").stdout
        self.assertNotIn("notes.txt", committed)

    def test_children_metadata_is_not_treated_as_a_custom_column(self):
        _write_yaml(
            self.repo / "REQ_001.yaml",
            {
                "id": "REQ-001",
                "title": "One",
                "status": "Active",
                "children": ["REQ-002"],
            },
        )
        _write_yaml(
            self.repo / "REQ_002.yaml",
            {
                "id": "REQ-002",
                "title": "Two",
                "status": "Active",
                "parents": ["REQ-001"],
            },
        )

        loaded = _load_requirement_rows(str(self.repo))
        self.assertNotIn("children", loaded.custom_columns)
        self.assertNotIn("parents", loaded.custom_columns)
        self.assertEqual(len(loaded.rows), 2)

        plan = _build_write_plan(
            str(self.repo), loaded.rows, loaded.parent_links, loaded.protected_files
        )
        for content in plan.writes.values():
            self.assertNotIn("children:", content)

    def test_custom_columns_are_loaded_and_written(self):
        _write_yaml(
            self.repo / "REQ_001.yaml",
            {
                "id": "REQ-001",
                "title": "One",
                "status": "Active",
                "owner": "Systems",
            },
        )

        loaded = _load_requirement_rows(str(self.repo))
        self.assertIn("owner", loaded.custom_columns)
        plan = _build_write_plan(
            str(self.repo), loaded.rows, loaded.parent_links, loaded.protected_files
        )
        self.assertIn("owner: Systems", plan.writes["REQ_001.yaml"])

    def test_malformed_parents_does_not_duplicate_the_file_on_save(self):
        _write_yaml(
            self.repo / "REQ_bad.yaml",
            {
                "id": "REQ-001",
                "title": "Bad parents",
                "parents": {"not": "a list"},
            },
        )

        loaded = _load_requirement_rows(str(self.repo))
        self.assertEqual(loaded.rows, [])
        self.assertIn("REQ_bad.yaml", loaded.protected_files)

        plan = _build_write_plan(
            str(self.repo), loaded.rows, loaded.parent_links, loaded.protected_files
        )
        self.assertEqual(plan.writes, {})
        self.assertNotIn("REQ_bad.yaml", plan.deletes)

    def test_saving_never_deletes_requirement_files(self):
        _write_yaml(
            self.repo / "REQ_001.yaml",
            {"id": "REQ-001", "title": "One", "status": "Active"},
        )
        _write_yaml(
            self.repo / "REQ_002.yaml",
            {"id": "REQ-002", "title": "Two", "status": "Active"},
        )
        loaded = _load_requirement_rows(str(self.repo))
        self.assertEqual(len(loaded.rows), 2)

        # Remove a row from the in-memory model; the file on disk must survive.
        kept = [row for row in loaded.rows if row["values"]["id"] == "REQ-001"]
        plan = _build_write_plan(str(self.repo), kept, set(), loaded.protected_files)
        self.assertEqual(plan.deletes, set())
        self.assertTrue((self.repo / "REQ_002.yaml").exists())

    def test_build_write_plan_rejects_requirement_id_changes(self):
        _write_yaml(
            self.repo / "REQ_001.yaml",
            {"id": "REQ-001", "title": "One", "status": "Active"},
        )
        loaded = _load_requirement_rows(str(self.repo))
        loaded.rows[0]["values"]["id"] = "REQ-999"
        with self.assertRaises(ValueError):
            _build_write_plan(
                str(self.repo), loaded.rows, set(), loaded.protected_files
            )

    def test_merge_title_metadata_preserves_original_layout(self):
        original = {
            "Title": "Old document",
            "Author": "Alice",
            "version": "1.0",
            "fields": {"Owner": "Systems", "Approval": "Pending"},
        }
        merged = merge_title_metadata(
            original,
            "New document",
            "Operations",
            [
                ("Owner", "Telemetry"),
                ("Reviewer", "Bob"),
                ("Author", "Alice"),
                ("version", "1.0"),
            ],
        )

        self.assertEqual(merged["Title"], "New document")
        self.assertEqual(merged["subtitle"], "Operations")
        self.assertEqual(merged["Author"], "Alice")
        self.assertEqual(merged["version"], "1.0")
        self.assertEqual(merged["fields"]["Owner"], "Telemetry")
        self.assertEqual(merged["fields"]["Reviewer"], "Bob")
        self.assertNotIn("Approval", merged["fields"])
        self.assertNotIn("fields Owner", merged)
        # The input is not modified.
        self.assertEqual(original["Title"], "Old document")

    def test_save_title_metadata_rolls_back_when_commit_fails(self):
        title_path = self.repo / "title.yaml"
        title_path.write_text("title: Original\n", encoding="utf-8")

        with patch(
            "babyreqs_core.repository.commit_paths_from_staged",
            return_value=CommitResult(False, "commit failed"),
        ):
            result = save_title_metadata(str(self.repo), {"title": "Changed"})

        self.assertFalse(result.ok)
        self.assertEqual(title_path.read_text(encoding="utf-8"), "title: Original\n")

    def test_initialize_repository_removes_partial_directory_on_failure(self):
        target = self.base / "broken-repo"
        with patch(
            "babyreqs_core.repository.commit_paths",
            return_value=CommitResult(False, "commit failed"),
        ):
            result = _initialize_repository(str(target))

        self.assertFalse(result.ok)
        self.assertFalse(target.exists())

    def test_cli_list_rejects_non_git_directory(self):
        import babyreqs_cli

        missing = self.base / "missing"
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            code = babyreqs_cli.main(["list", str(missing)])
        self.assertEqual(code, 2)
        self.assertIn("not a git repository", stderr.getvalue())

    def test_validation_reports_errors_and_warnings(self):
        rows = [
            {
                "filename": "REQ_001.yaml",
                "values": {"id": "REQ-001", "title": "One", "status": "Draft"},
            },
            {
                "filename": "REQ_002.yaml",
                "values": {"id": "REQ-001", "title": "", "status": "Reviewing"},
            },
        ]
        issues = _validate_rows(rows, {("REQ-001", "REQ-999")}, {"REQ_BAD.yaml"})
        self.assertTrue(any(issue.level == "error" for issue in issues))
        self.assertTrue(any("unknown status" in str(issue) for issue in issues))
        self.assertTrue(any("unknown parent" in str(issue) for issue in issues))
        self.assertTrue(any("REQ_BAD.yaml" in str(issue) for issue in issues))

    def test_save_title_metadata_round_trips_and_commits(self):
        metadata = {
            "title": "Mission Control Requirements",
            "subtitle": "Operations Handbook",
            "fields": {"Owner": "Systems", "Approval": "Pending"},
        }
        result = save_title_metadata(str(self.repo), metadata)
        self.assertTrue(result.ok)
        self.assertTrue(result.changed)
        self.assertTrue((self.repo / "title.yaml").exists())
        self.assertEqual(load_title_metadata(str(self.repo)), metadata)
        committed = _git(
            self.repo, "show", "--name-only", "--pretty=format:", "HEAD"
        ).stdout
        self.assertEqual(committed.strip(), "title.yaml")
        self.assertEqual(_git(self.repo, "status", "--porcelain").stdout.strip(), "")

    def test_save_title_metadata_reuses_existing_file_and_can_remove_it(self):
        (self.repo / "title.yml").write_text(
            yaml.safe_dump({"title": "Old", "fields": {"Owner": "Systems"}}),
            encoding="utf-8",
        )
        updated = {"title": "New", "fields": {"Owner": "Telemetry"}}
        result = save_title_metadata(str(self.repo), updated)
        self.assertTrue(result.ok)
        self.assertFalse((self.repo / "title.yaml").exists())
        self.assertEqual(load_title_metadata(str(self.repo)), updated)

        result = save_title_metadata(str(self.repo), {})
        self.assertTrue(result.ok)
        self.assertTrue(result.changed)
        self.assertFalse((self.repo / "title.yml").exists())
        self.assertEqual(load_title_metadata(str(self.repo)), {})
        self.assertEqual(_git(self.repo, "status", "--porcelain").stdout.strip(), "")

    def test_save_title_metadata_leaves_unrelated_changes_alone(self):
        (self.repo / "notes.txt").write_text("keep me\n", encoding="utf-8")
        result = save_title_metadata(str(self.repo), {"title": "Document"})
        self.assertTrue(result.ok)
        committed = _git(
            self.repo, "show", "--name-only", "--pretty=format:", "HEAD"
        ).stdout
        self.assertEqual(committed.strip(), "title.yaml")
        self.assertTrue((self.repo / "notes.txt").exists())
        self.assertIn(
            "notes.txt", _git(self.repo, "status", "--porcelain").stdout
        )

    def test_initialize_repository_commits_readme_and_example_title(self):
        target = self.base / "new-repo"
        result = _initialize_repository(str(target))
        self.assertTrue(result.ok)
        self.assertTrue((target / "README.md").exists())
        title_path = target / "title.yaml"
        self.assertTrue(title_path.exists())
        title = yaml.safe_load(title_path.read_text(encoding="utf-8"))
        self.assertEqual(title["title"], DEFAULT_TITLE_METADATA["title"])
        committed = _git(
            target, "show", "--name-only", "--pretty=format:", "HEAD"
        ).stdout
        self.assertIn("README.md", committed)
        self.assertIn("title.yaml", committed)
        self.assertEqual(_git(target, "status", "--porcelain").stdout.strip(), "")

    def test_initialize_repository_can_commit_title_yaml(self):
        target = self.base / "demo-repo"
        result = _initialize_repository(str(target), title_metadata=DEMO_SAMPLE_TITLE)
        self.assertTrue(result.ok)
        self.assertTrue((target / "README.md").exists())
        title_path = target / "title.yaml"
        self.assertTrue(title_path.exists())
        title = yaml.safe_load(title_path.read_text(encoding="utf-8"))
        self.assertEqual(title["title"], DEMO_SAMPLE_TITLE["title"])
        committed = _git(
            target, "show", "--name-only", "--pretty=format:", "HEAD"
        ).stdout
        self.assertIn("README.md", committed)
        self.assertIn("title.yaml", committed)
        self.assertEqual(_git(target, "status", "--porcelain").stdout.strip(), "")


class MarkdownTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        markdown._PLANTUML_IMAGE_CACHE.clear()

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_markdown_features_parse(self):
        text = (
            "# Heading\n\n"
            "**bold**, `code`, [link](https://example.com), $x^2$\n\n"
            "- one\n- two\n  - nested\n\n"
            "| A | B |\n|---|---|\n| 1 | 2 |\n"
        )
        blocks = parse_markdown(text)
        kinds = [block.kind for block in blocks]
        self.assertIn("heading", kinds)
        self.assertIn("list", kinds)
        self.assertIn("table", kinds)
        self.assertEqual(len(blocks[1].tokens) > 0, True)

        html_output = render_markdown_html(text)
        self.assertIn("<b>bold</b>", html_output)
        self.assertIn("https://example.com", html_output)
        self.assertIn("<table", html_output)
        self.assertIn("<ul", html_output)
        self.assertIn("x^2", markdown_to_plain(text))

    def test_table_cells_render_inline_markdown(self):
        text = (
            "| Title | Description |\n"
            "|---|---|\n"
            "| **Bold** | `code` and [link](https://example.com) |\n"
            "| Escaped \\| pipe | ~~gone~~ and \\*literal\\* |\n"
        )
        table = next(block for block in parse_markdown(text) if block.kind == "table")
        self.assertEqual(table.header, ["Title", "Description"])
        self.assertEqual(len(table.header_tokens), 2)
        self.assertEqual(len(table.row_tokens), 2)

        html_output = render_markdown_html(text)
        self.assertIn("<th>Title</th>", html_output)
        self.assertIn("<b>Bold</b>", html_output)
        self.assertIn("<code>code</code>", html_output)
        self.assertIn('<a href="https://example.com">link</a>', html_output)
        self.assertIn("Escaped | pipe", html_output)
        self.assertNotIn("**Bold**", html_output)
        self.assertNotIn("~~gone~~", html_output)

        plain = markdown_to_plain(text)
        self.assertIn("Bold | code and link", plain)
        self.assertIn("gone and *literal*", plain)
        self.assertNotIn("**", plain)

    def test_plantuml_is_rendered_locally(self):
        command = _fake_plantuml_command(self.base)
        with patch.object(markdown, "configured_plantuml_command", return_value=command):
            path = render_plantuml_image("@startuml\nA -> B\n@enduml")
            self.assertIsNotNone(path)
            self.assertTrue(Path(path).read_bytes().startswith(b"\x89PNG"))
            self.assertEqual(load_png(path).width, 1)

            html_output = render_markdown_html(
                "```plantuml\n@startuml\nA -> B\n@enduml\n```"
            )
            self.assertIn("<img", html_output)
            self.assertNotIn("not rendered", html_output)
            self.assertEqual(markdown_to_plain("```plantuml\nA -> B\n```"), "[PlantUML diagram]")

    def test_plantuml_failure_keeps_source_visible(self):
        with patch.object(markdown, "configured_plantuml_command", return_value=None):
            html_output = render_markdown_html("```plantuml\n@startuml\nA -> B\n@enduml\n```")
        self.assertIn("not rendered", html_output)
        self.assertIn("A -&gt; B", html_output)


class PdfTests(unittest.TestCase):
    def test_pdf_contains_toc_links_outline_and_images(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            command = _fake_plantuml_command(base)
            markdown._PLANTUML_IMAGE_CACHE.clear()
            with patch.object(markdown, "configured_plantuml_command", return_value=command):
                rows = [
                    {
                        "values": {
                            "id": "REQ-001",
                            "title": "**Demo** requirement",
                            "status": "Active",
                            "reference": "SPEC-1",
                            "rationale": "Because $E=mc^2$.",
                            "notes": (
                                "- one\n- two\n\n"
                                "[Spec](https://example.com)\n\n"
                                "```plantuml\n@startuml\nA -> B\n@enduml\n```"
                            ),
                            "owner": "Systems",
                        }
                    }
                ]
                document = _PdfDocument()
                _build_requirements_pdf(document, rows, set(), "/tmp/demo")
                output = base / "requirements.pdf"
                document.save(str(output))

                data = output.read_bytes()
                self.assertTrue(data.startswith(b"%PDF-1.4"))
                self.assertTrue(data.rstrip().endswith(b"%%EOF"))
                self.assertIn(b"/Type /Outlines", data)
                self.assertIn(b"/Subtype /Link", data)
                self.assertIn(b"/Subtype /Image", data)
                # Requirement titles must not be dropped from headings/TOC.
                self.assertIn(b"REQ-001 - Demo requirement", data)

    def test_pdf_renders_inline_markdown_in_table_cells(self):
        with tempfile.TemporaryDirectory() as directory:
            document = _PdfDocument()
            document.add_markdown(
                "| Title | Description |\n"
                "|---|---|\n"
                "| **Bold** | `code` and [link](https://example.com) |\n"
            )
            output = Path(directory) / "table.pdf"
            document.save(str(output))

            data = output.read_bytes()
            self.assertIn(b"Title", data)
            self.assertIn(b"Bold", data)
            self.assertIn(b"code", data)
            self.assertIn(b"link", data)
            self.assertNotIn(b"**Bold**", data)

    def test_pdf_title_page_uses_title_yaml(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            repo = base / "repo"
            repo.mkdir()
            (repo / "title.yaml").write_text(
                yaml.safe_dump(
                    {
                        "title": "Mission Control Requirements",
                        "subtitle": "Operations Handbook",
                        "author": "Doe",
                        "version": "2.1",
                        "fields": {"Approval": "Pending"},
                    },
                    sort_keys=False,
                ),
                encoding="utf-8",
            )
            rows = [
                {
                    "values": {
                        "id": "REQ-001",
                        "title": "**Demo** requirement",
                        "status": "Active",
                    }
                }
            ]
            document = _PdfDocument()
            _build_requirements_pdf(document, rows, set(), str(repo))
            output = base / "requirements.pdf"
            document.save(str(output))

            data = output.read_bytes()
            self.assertIn(b"Mission Control Requirements", data)
            self.assertIn(b"Operations Handbook", data)
            self.assertIn(b"Doe", data)
            self.assertIn(b"Approval:", data)
            self.assertIn(b"Pending", data)
            # The cover page must come before the generated contents page.
            self.assertLess(
                data.find(b"Mission Control Requirements"),
                data.find(b"(Contents)"),
            )


class AssetTests(unittest.TestCase):
    def test_gui_image_assets_are_present(self):
        assets = ROOT / "babyreqs_gui" / "assets"
        for name in (
            "babyreqs-icon.png",
            "babyreqs-logo.png",
            "babyreqs.ico",
            "babyreqs.icns",
        ):
            with self.subTest(asset=name):
                self.assertTrue((assets / name).is_file(), name)
        self.assertTrue((ROOT / "docs" / "images" / "babyreqs-logo.png").is_file())
        self.assertTrue(
            (ROOT / "docs" / "wiki" / "images" / "babyreqs-logo.png").is_file()
        )


class CliTests(unittest.TestCase):
    def test_validate_list_and_export(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            repo = _make_repo(base)
            _write_yaml(
                repo / "REQ_001.yaml",
                {"id": "REQ-001", "title": "CLI item", "status": "Active"},
            )
            cli = ROOT / "babyreqs_cli.py"

            validate = subprocess.run(
                [sys.executable, str(cli), "validate", str(repo)],
                text=True,
                capture_output=True,
                check=False,
                cwd=ROOT,
            )
            self.assertEqual(validate.returncode, 0, validate.stderr)
            self.assertIn("Validated 1 requirement(s)", validate.stdout)

            listing = subprocess.run(
                [sys.executable, str(cli), "list", str(repo)],
                text=True,
                capture_output=True,
                check=False,
                cwd=ROOT,
            )
            self.assertEqual(listing.returncode, 0, listing.stderr)
            self.assertIn("REQ-001\tActive\tCLI item", listing.stdout)

            csv_path = base / "out.csv"
            pdf_path = base / "out.pdf"
            exported = subprocess.run(
                [
                    sys.executable,
                    str(cli),
                    "export",
                    str(repo),
                    "--csv",
                    str(csv_path),
                    "--pdf",
                    str(pdf_path),
                ],
                text=True,
                capture_output=True,
                check=False,
                cwd=ROOT,
            )
            self.assertEqual(exported.returncode, 0, exported.stderr)
            self.assertTrue(csv_path.exists())
            self.assertTrue(pdf_path.read_bytes().startswith(b"%PDF-1.4"))


class _FakeChoice:
    def __init__(self, value: str = ""):
        self.value = value

    def GetValue(self) -> str:
        return self.value

    def GetStringSelection(self) -> str:
        return self.value

    def ChangeValue(self, value: str) -> None:
        self.value = value


class _FakeTimer:
    def Stop(self) -> None:
        pass


class _FilterHarness:
    """Minimal stand-in for the wx editor used to exercise filter helpers."""

    def __init__(self, rows, parent_links=()):
        document = RequirementSet(requirements=rows, parent_links=set(parent_links))
        self.rows = document.requirements
        self.table_model = RequirementTableModel(document)
        self.display_columns = self.table_model.display_columns
        self.status_visible = {status.value: True for status in Status}
        self.hierarchy_visible = {"Roots": False, "Leaves": False}
        self.txt_search = _FakeChoice()
        self.choice_filter_col = _FakeChoice("All Columns")
        self._filter_timer = _FakeTimer()
        self.filtered_indices: list[int] = []
        self.refresh_count = 0
        self._refresh_grid_view()

    def _filtered_indices_for_controls(self) -> list[int]:
        return self.table_model.visible_indices(
            status_visible=self.status_visible,
            hierarchy_visible=self.hierarchy_visible,
            search_term=self.txt_search.GetValue(),
            filter_column=self.choice_filter_col.GetStringSelection(),
        )

    def _refresh_grid_view(self) -> None:
        self.refresh_count += 1
        self.filtered_indices = self._filtered_indices_for_controls()

    def _clear_hierarchy_filters(self, refresh: bool = True) -> None:
        for name in self.hierarchy_visible:
            self.hierarchy_visible[name] = False

    def _ensure_row_visible(self, data_idx: int) -> bool:
        adjustment = filters_hiding_row(
            self.table_model,
            data_idx,
            status_visible=self.status_visible,
            hierarchy_visible=self.hierarchy_visible,
            search_term=self.txt_search.GetValue(),
            filter_column=self.choice_filter_col.GetStringSelection(),
        )
        if not adjustment.needed:
            return True

        if adjustment.status is not None:
            self.status_visible[adjustment.status] = True
        if adjustment.hierarchy:
            self._clear_hierarchy_filters()
        if adjustment.search:
            self._filter_timer.Stop()
            self.txt_search.ChangeValue("")

        self._refresh_grid_view()
        return data_idx in self.filtered_indices


class FilterEditTests(unittest.TestCase):
    @staticmethod
    def _row(req_id: str, title: str, status: str = "Active") -> Requirement:
        return Requirement.from_values(
            {"id": req_id, "title": title, "status": status}
        )

    def test_edit_that_breaks_search_only_clears_search(self):
        harness = _FilterHarness([self._row("REQ-001", "alpha"), self._row("REQ-002", "beta")])
        harness.choice_filter_col.value = "title"
        harness.txt_search.value = "alpha"
        harness.status_visible["Deleted"] = False
        harness.hierarchy_visible["Roots"] = True
        harness._refresh_grid_view()
        self.assertEqual(harness.filtered_indices, [0])

        # Simulate the user editing the title so the search no longer matches.
        harness.rows[0].values["title"] = "gamma"
        self.assertTrue(harness._ensure_row_visible(0))

        self.assertEqual(harness.txt_search.GetValue(), "")
        self.assertEqual(harness.choice_filter_col.GetStringSelection(), "title")
        self.assertFalse(harness.status_visible["Deleted"])
        self.assertTrue(harness.hierarchy_visible["Roots"])
        self.assertIn(0, harness.filtered_indices)

    def test_edit_that_breaks_status_only_reenables_that_status(self):
        harness = _FilterHarness([self._row("REQ-001", "alpha", "Deleted")])
        harness.status_visible["Deleted"] = False
        harness.hierarchy_visible["Leaves"] = True
        harness.txt_search.value = "REQ"
        harness._refresh_grid_view()
        self.assertEqual(harness.filtered_indices, [])

        self.assertTrue(harness._ensure_row_visible(0))
        self.assertTrue(harness.status_visible["Deleted"])
        self.assertEqual(harness.txt_search.GetValue(), "REQ")
        self.assertTrue(harness.hierarchy_visible["Leaves"])
        self.assertEqual(harness.filtered_indices, [0])

    def test_edit_that_breaks_hierarchy_only_clears_hierarchy_filters(self):
        harness = _FilterHarness(
            [self._row("REQ-001", "parent"), self._row("REQ-002", "child")],
            parent_links={("REQ-002", "REQ-001")},
        )
        harness.hierarchy_visible["Roots"] = True
        harness.txt_search.value = "REQ"
        harness._refresh_grid_view()
        self.assertEqual(harness.filtered_indices, [0])

        self.assertTrue(harness._ensure_row_visible(1))
        self.assertFalse(harness.hierarchy_visible["Roots"])
        self.assertEqual(harness.txt_search.GetValue(), "REQ")
        self.assertIn(1, harness.filtered_indices)

    def test_visible_row_does_not_change_filters(self):
        harness = _FilterHarness([self._row("REQ-001", "alpha")])
        harness.txt_search.value = "alpha"
        harness._refresh_grid_view()
        before = harness.refresh_count

        self.assertTrue(harness._ensure_row_visible(0))
        self.assertEqual(harness.txt_search.GetValue(), "alpha")
        self.assertEqual(harness.refresh_count, before)


if __name__ == "__main__":
    unittest.main()
