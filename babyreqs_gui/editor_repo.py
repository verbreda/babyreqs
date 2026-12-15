"""Repository lifecycle: open, create, load, save, import and export."""

from __future__ import annotations

import csv
import os
import re
import zlib

import wx

from babyreqs_core import (
    DEMO_SAMPLE_PARENT_LINKS,
    DEMO_SAMPLE_REQUIREMENTS,
    DEMO_SAMPLE_TITLE,
    Requirement,
    RequirementSet,
    RequirementsRepository,
    Status,
    _PdfDocument,
    _title_page_content,
    build_requirements_pdf,
    load_title_metadata,
    merge_title_metadata,
    plantuml_status,
    requirement_filename,
    stringify,
)

from .dialogs import AboutDialog, DocumentationDialog, SaveChangesDialog, TitlePageDialog


class EditorRepoMixin:
    def on_open_repository(self, event):
        if not self._confirm_discard_changes():
            return
        default_dir = self.repo_path or os.getcwd()
        with wx.DirDialog(
            self,
            "Open Requirements Repository",
            defaultPath=default_dir,
            style=wx.DD_DEFAULT_STYLE | wx.DD_DIR_MUST_EXIST,
        ) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            path = dlg.GetPath().strip()
        if path:
            self._open_repo(path)

    def on_create_empty_repository(self, event):
        if not self._confirm_discard_changes():
            return
        parent_dir = os.path.dirname(self.repo_path) if self.repo_path else os.getcwd()
        with wx.DirDialog(
            self,
            "Select Parent Directory for New Repository",
            defaultPath=parent_dir,
            style=wx.DD_DEFAULT_STYLE | wx.DD_DIR_MUST_EXIST,
        ) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            parent_dir = dlg.GetPath()
        with wx.TextEntryDialog(
            self,
            "Repository directory name:",
            "New Requirements Repository",
            "requirements",
        ) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            name = dlg.GetValue().strip()
        if not name:
            return
        path = os.path.join(parent_dir, name)
        if os.path.exists(path):
            wx.MessageBox(
                f"The directory already exists:\n{path}",
                "Create Error",
                wx.OK | wx.ICON_ERROR,
            )
            return
        if not self._initialize_repository(path):
            return
        self._open_repo(path)

    def on_create_sample_repository(self, event):
        if not self._confirm_discard_changes():
            return
        parent_dir = os.path.dirname(self.repo_path) if self.repo_path else os.getcwd()
        with wx.DirDialog(
            self,
            "Select Parent Directory for Sample Repository",
            defaultPath=parent_dir,
            style=wx.DD_DEFAULT_STYLE | wx.DD_DIR_MUST_EXIST,
        ) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            parent_dir = dlg.GetPath()
        with wx.TextEntryDialog(
            self,
            "Repository directory name:",
            "Demo Requirements Repository",
            "babyreqs_demo_sample",
        ) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            name = dlg.GetValue().strip()
        if not name:
            return

        path = os.path.join(parent_dir, name)
        if os.path.exists(path):
            wx.MessageBox(
                f"The directory already exists:\n{path}",
                "Create Error",
                wx.OK | wx.ICON_ERROR,
            )
            return
        if not self._initialize_repository(path, title_metadata=DEMO_SAMPLE_TITLE):
            return

        rows = []
        custom_cols = set()
        for row_number, sample in enumerate(DEMO_SAMPLE_REQUIREMENTS, start=1):
            values = {col: "" for col in self.BASE_COLUMNS}
            for key, val in sample.items():
                values[key] = stringify(val)
                if key not in self.BASE_COLUMNS:
                    custom_cols.add(key)
            rows.append(
                Requirement.from_values(
                    values,
                    filename=requirement_filename(sample["id"]),
                    rowid=str(row_number),
                )
            )
        self.repo_path = path
        self.parent_links = set(DEMO_SAMPLE_PARENT_LINKS)
        self.rows = rows
        self.custom_columns = sorted(list(custom_cols))
        self._refresh_column_model()
        self._set_dirty(True)
        if not self.save_changes(interactive=False):
            self.repo_path = None
            self.rows = []
            self.parent_links = set()
            self._set_dirty(False)
            return
        self._open_repo(path)

    def _initialize_repository(
        self, path: str, title_metadata: dict | None = None
    ) -> bool:
        try:
            result = RequirementsRepository(path).initialize(
                title_metadata=title_metadata
            )
        except OSError as exc:
            wx.MessageBox(f"Failed to create repository:\n{exc}", "Create Error", wx.OK | wx.ICON_ERROR)
            return False
        if not result.ok:
            wx.MessageBox(
                f"Failed to initialize git repository:\n{result.message}",
                "Create Error",
                wx.OK | wx.ICON_ERROR,
            )
            return False
        return True

    def _open_repo(self, path: str) -> bool:
        path = os.path.abspath(path)
        repository = RequirementsRepository(path)
        if not repository.is_repository():
            wx.MessageBox(
                f"The directory is not a git repository:\n{path}",
                "Open Error",
                wx.OK | wx.ICON_ERROR,
            )
            return False

        self.repo_path = path
        self.repository = repository
        self.sort_col_idx = None
        self.sort_ascending = True
        self._tree_has_been_populated = False
        self._reset_filters()
        self._set_controls_enabled(True)
        self.load_requirements()
        return True

    def load_requirements(self, show_warnings: bool = True):
        if not self.repo_path:
            return

        if self.grid.IsCellEditControlShown():
            self.grid.SaveEditControlValue()
            self.grid.HideCellEditControl()

        self.repository = self.repository or RequirementsRepository(self.repo_path)
        document = self.repository.load()
        self.document = document
        self.table_model.document = document
        self.tree_model.document = document
        self.db_columns = list(self.BASE_COLUMNS) + self.custom_columns
        self.display_columns = list(self.db_columns) + list(self.VIRTUAL_COLUMNS)

        prev_choice = self.choice_filter_col.GetStringSelection()
        filter_items = ["All Columns"] + self.display_columns
        self.choice_filter_col.Clear()
        self.choice_filter_col.AppendItems(filter_items)
        if prev_choice in filter_items:
            self.choice_filter_col.SetStringSelection(prev_choice)
        else:
            self.choice_filter_col.SetSelection(0)

        self._set_dirty(False)
        self._refresh_grid_view()
        wx.CallAfter(self._refresh_column_layout, True)

        warnings = list(document.warnings)
        if warnings and show_warnings:
            wx.MessageBox(
                "Notes while loading requirements:\n\n" + "\n".join(warnings),
                "Load Warnings",
                wx.OK | wx.ICON_WARNING,
            )

    def on_plantuml_status(self, event):
        wx.MessageBox(plantuml_status(), "PlantUML Renderer", wx.OK | wx.ICON_INFORMATION)

    def on_reload(self, event):
        if not self.repo_path:
            return
        if self.dirty:
            res = wx.MessageBox(
                "Discard all unsaved changes and reload from the repository?",
                "Confirm Reload",
                wx.YES_NO | wx.ICON_WARNING,
            )
            if res != wx.YES:
                return
        self.load_requirements()

    def on_save_changes(self, event):
        self.save_changes()

    def save_changes(self, interactive: bool = True) -> bool:
        if not self.repo_path:
            return False

        if self.grid.IsCellEditControlShown():
            self.grid.SaveEditControlValue()
            self.grid.HideCellEditControl()

        issues = self.document.validate()
        errors = [issue for issue in issues if issue.level == "error"]
        warnings = [str(issue) for issue in issues if issue.level == "warning"]
        if errors:
            wx.MessageBox(
                "Fix these problems before saving:\n\n" + "\n".join(str(item) for item in errors),
                "Validation Error",
                wx.OK | wx.ICON_ERROR,
            )
            return False

        try:
            repository = self.repository or RequirementsRepository(self.repo_path)
            transaction = repository.prepare_save(self.document)
        except (OSError, ValueError, RuntimeError) as exc:
            wx.MessageBox(f"Failed to prepare requirement files:\n{exc}", "Save Error", wx.OK | wx.ICON_ERROR)
            return False

        message = "Update requirements from babyreqs"
        try:
            if interactive and (transaction.changed or warnings):
                dialog = SaveChangesDialog(self, transaction.diff, warnings, message)
                if dialog.ShowModal() != wx.ID_OK:
                    transaction.rollback()
                    return False
                message = dialog.get_message() or message
                dialog.Destroy()

            result = transaction.commit(message)
            if not result.ok:
                transaction.rollback()
                wx.MessageBox(
                    f"Failed to commit changes:\n{result.message}",
                    "Save Error",
                    wx.OK | wx.ICON_ERROR,
                )
                return False

            self.load_requirements(show_warnings=False)
            if result.changed:
                wx.MessageBox(
                    "Requirements saved and committed"
                    + (f" ({result.commit_hash})." if result.commit_hash else "."),
                    "Saved",
                    wx.OK | wx.ICON_INFORMATION,
                )
            else:
                wx.MessageBox("No changes to commit.", "Saved", wx.OK | wx.ICON_INFORMATION)
            if warnings:
                wx.MessageBox(
                    "Notes:\n\n" + "\n".join(warnings),
                    "Save Warnings",
                    wx.OK | wx.ICON_WARNING,
                )
            return True
        except (OSError, ValueError, RuntimeError) as exc:
            transaction.rollback()
            wx.MessageBox(f"Failed to save requirement files:\n{exc}", "Save Error", wx.OK | wx.ICON_ERROR)
            return False
        finally:
            transaction.close()

    def on_export_csv(self, event):
        if not self.repo_path:
            return
        if self.grid.IsCellEditControlShown():
            self.grid.SaveEditControlValue()
            self.grid.HideCellEditControl()

        with wx.FileDialog(
            self,
            "Export Requirements to CSV",
            defaultFile="requirements.csv",
            wildcard="CSV Files (*.csv)|*.csv|All Files (*.*)|*.*",
            style=wx.FD_SAVE | wx.FD_OVERWRITE_PROMPT,
        ) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            path = dlg.GetPath()

        try:
            with open(path, "w", newline="", encoding="utf-8") as f:
                writer = csv.writer(f)
                writer.writerow(self.display_columns)
                for data_idx in self.filtered_indices:
                    row_dict = self.rows[data_idx]
                    writer.writerow([self._get_cell_display_value(row_dict, c) for c in self.display_columns])
            wx.MessageBox(f"Exported {len(self.filtered_indices)} row(s) to {path}.", "Export Complete", wx.OK | wx.ICON_INFORMATION)
        except OSError as e:
            wx.MessageBox(f"Failed to export CSV:\n{e}", "Export Error", wx.OK | wx.ICON_ERROR)

    def on_generate_pdf(self, event):
        if not self.repo_path:
            return
        if self.grid.IsCellEditControlShown():
            self.grid.SaveEditControlValue()
            self.grid.HideCellEditControl()

        with wx.FileDialog(
            self,
            "Generate PDF Requirements Document",
            defaultFile="requirements.pdf",
            wildcard="PDF Files (*.pdf)|*.pdf|All Files (*.*)|*.*",
            style=wx.FD_SAVE | wx.FD_OVERWRITE_PROMPT,
        ) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            path = dlg.GetPath().strip()
        if not path:
            return

        try:
            visible_rows = [self.rows[idx] for idx in self.filtered_indices]
            visible_ids = {row.id for row in visible_rows}
            visible_links = {
                (child, parent)
                for child, parent in self.parent_links
                if child in visible_ids and parent in visible_ids
            }
            document = _PdfDocument()
            build_requirements_pdf(
                document, visible_rows, visible_links, self.repo_path
            )
            document.save(path)
        except (OSError, UnicodeError, ValueError, zlib.error) as exc:
            wx.MessageBox(f"Failed to generate PDF:\n{exc}", "PDF Error", wx.OK | wx.ICON_ERROR)
            return

        note = ""
        if any("```plantuml" in str(row.values).lower() for row in visible_rows):
            note = "\n\nNote: " + plantuml_status()
        hidden = len(self.rows) - len(visible_rows)
        scope = f"{len(visible_rows)} visible requirement(s)"
        if hidden:
            scope += f" ({hidden} hidden by filters)"
        wx.MessageBox(
            f"Generated PDF document with {scope}:\n{path}{note}",
            "PDF Generated",
            wx.OK | wx.ICON_INFORMATION,
        )

    def on_edit_title_page(self, event):
        if not self.repo_path:
            return

        repository = self.repository or RequirementsRepository(self.repo_path)
        raw_metadata = repository.load_title_page()
        title, subtitle, fields = _title_page_content(raw_metadata)
        dialog = TitlePageDialog(self, title, subtitle, fields)
        if dialog.ShowModal() != wx.ID_OK:
            dialog.Destroy()
            return
        edited = dialog.get_metadata()
        dialog.Destroy()

        metadata = merge_title_metadata(
            raw_metadata,
            edited.get("title", ""),
            edited.get("subtitle", ""),
            list(edited.get("fields", {}).items()),
        )

        try:
            result = repository.save_title_page(metadata)
        except OSError as exc:
            wx.MessageBox(
                f"Failed to save title page:\n{exc}",
                "Save Error",
                wx.OK | wx.ICON_ERROR,
            )
            return
        if not result.ok:
            wx.MessageBox(
                f"Failed to commit title page:\n{result.message}",
                "Save Error",
                wx.OK | wx.ICON_ERROR,
            )
            return

        if result.changed:
            detail = f" ({result.commit_hash})." if result.commit_hash else "."
            wx.MessageBox(
                "Title page saved and committed" + detail,
                "Saved",
                wx.OK | wx.ICON_INFORMATION,
            )
        else:
            wx.MessageBox(
                "No changes to commit.",
                "Saved",
                wx.OK | wx.ICON_INFORMATION,
            )

    def on_import_csv(self, event):
        if not self.repo_path:
            return
        if not self._confirm_discard_changes():
            return

        with wx.FileDialog(
            self,
            "Import Requirements from CSV",
            wildcard="CSV Files (*.csv)|*.csv|All Files (*.*)|*.*",
            style=wx.FD_OPEN | wx.FD_FILE_MUST_EXIST,
        ) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            path = dlg.GetPath()

        try:
            with open(path, "r", newline="", encoding="utf-8-sig") as f:
                reader = list(csv.reader(f))
            if not reader:
                return

            raw_header = [h.strip() for h in reader[0]]
            header = [h.lower() for h in raw_header]
            editable_cols = [c for c in self.db_columns if c != "id"]
            known_cols = {c.lower() for c in self.db_columns + self.VIRTUAL_COLUMNS}
            has_header = any(h in known_cols for h in header)
            data_rows = reader[1:] if has_header else reader

            # Add unknown CSV columns as custom columns.
            if has_header:
                reserved = {c.lower() for c in self.BASE_COLUMNS + self.VIRTUAL_COLUMNS}
                added_custom = False
                for original_name in raw_header:
                    norm = self._normalize_column_name(original_name)
                    if not norm:
                        continue
                    low = norm.lower()
                    if low in reserved or low in {c.lower() for c in self.db_columns}:
                        continue
                    self.custom_columns.append(norm)
                    self.db_columns.append(norm)
                    added_custom = True
                if added_custom:
                    self._refresh_column_model()

            existing_ids = {r.id.lower() for r in self.rows}
            imported_count = 0
            skipped_count = 0
            pending_parent_links: list[tuple[str, str]] = []

            for raw in data_rows:
                if not any(cell.strip() for cell in raw):
                    continue
                row_map = {}
                if has_header:
                    for idx, col_name in enumerate(header):
                        if idx < len(raw):
                            row_map[col_name] = raw[idx].strip()
                            norm = self._normalize_column_name(raw_header[idx])
                            if norm:
                                row_map[norm.lower()] = raw[idx].strip()
                else:
                    for idx, col_name in enumerate(editable_cols):
                        if idx < len(raw):
                            row_map[col_name] = raw[idx].strip()

                req_id = row_map.get("id", "").strip()
                if not req_id:
                    req_id = self._generate_next_req_id()
                if req_id.lower() in existing_ids:
                    skipped_count += 1
                    continue

                vals = {col: "" for col in self.db_columns}
                vals["id"] = req_id
                vals["title"] = row_map.get("title", "").strip() or f"Imported {req_id}"
                vals["reference"] = row_map.get("reference", "").strip()
                vals["status"] = row_map.get("status", "").strip() or "Draft"
                vals["notes"] = row_map.get("notes", "").strip()
                vals["rationale"] = row_map.get("rationale", "").strip()
                # Populate custom/other known columns from CSV.
                for col in self.db_columns:
                    if col in vals and vals[col]:
                        continue
                    if col in ("id", "title", "reference", "status", "rationale", "notes"):
                        continue
                    raw_val = row_map.get(col.lower(), "")
                    if raw_val:
                        vals[col] = raw_val
                self.rows.append(
                    Requirement.from_values(
                        vals,
                        filename=requirement_filename(req_id),
                    )
                )
                existing_ids.add(req_id.lower())
                imported_count += 1

                parents_raw = row_map.get("parents", "")
                if parents_raw:
                    for p in re.split(r"[,\n]+", parents_raw):
                        p_clean = p.strip()
                        if p_clean and p_clean != req_id:
                            pending_parent_links.append((req_id, p_clean))

            for c_id, p_id in pending_parent_links:
                if p_id.lower() in existing_ids:
                    self.parent_links.add((c_id, p_id))

            self._set_dirty(True)
            self._refresh_grid_view()
            wx.CallAfter(self._refresh_column_layout, True)
            wx.MessageBox(
                f"Imported {imported_count} requirement(s) into memory. "
                f"Skipped {skipped_count} duplicate(s). Use Save and Commit to write files.",
                "Import Complete",
                wx.OK | wx.ICON_INFORMATION,
            )
        except OSError as e:
            wx.MessageBox(f"Failed to import CSV:\n{e}", "Import Error", wx.OK | wx.ICON_ERROR)

    def on_show_documentation(self, event):
        dialog = DocumentationDialog(self)
        dialog.ShowModal()
        dialog.Destroy()

    def on_show_about(self, event):
        dialog = AboutDialog(self)
        dialog.ShowModal()
        dialog.Destroy()

