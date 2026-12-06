"""Row and relation editing commands."""

from __future__ import annotations

import re

import wx

from babyreqs_core import Requirement, requirement_filename

from .dialogs import MultiLineTextDialog, RelationEditorDialog


class EditorEditMixin:
    def on_add_row(self, event):
        if not self.repo_path:
            return
        next_id = self._generate_next_req_id()
        vals = {c: "" for c in self.db_columns}
        vals["id"] = next_id
        if "status" in vals:
            vals["status"] = "Draft"

        self.rows.append(
            Requirement.from_values(
                vals, filename=requirement_filename(vals.get("id", ""))
            )
        )
        self._set_dirty(True)
        self._refresh_grid_view()

        self._reveal_requirement(len(self.rows) - 1)

    def on_duplicate_row(self, event):
        if not self.repo_path:
            return
        data_idx = self._get_selected_data_index()
        if data_idx is None:
            wx.MessageBox("Select a requirement row to duplicate.", "No Row Selected", wx.OK | wx.ICON_INFORMATION)
            return

        vals = dict(self.rows[data_idx].values)
        next_id = self._generate_next_req_id()
        vals["id"] = next_id

        self.rows.append(
            Requirement.from_values(
                vals, filename=requirement_filename(vals.get("id", ""))
            )
        )
        self._set_dirty(True)
        self._refresh_grid_view()

        self._reveal_requirement(len(self.rows) - 1)

    def on_delete_row(self, event):
        if not self.repo_path:
            return
        data_idx = self._get_selected_data_index()
        if data_idx is None:
            return

        if self.grid.IsCellEditControlShown():
            self.grid.HideCellEditControl()

        row = self.rows[data_idx]
        if "status" in row.values and row.status.lower() != "deleted":
            row.status = "Deleted"
            self._set_dirty(True)
            self._refresh_grid_view()

    def on_edit_text(self, event):
        new_name = event.GetEventObject().GetValue().strip()
        if not new_name:
            return
        # Normalize to lowercase + remove special chars
        normalized = re.sub(r'[^a-zA-Z0-9]', '', new_name.lower())
        # ... update column name with normalized name
        if not self.repo_path:
            return
        data_idx = self._get_selected_data_index()
        if data_idx is None:
            return
        c_idx = self.grid.GetGridCursorCol()
        if c_idx < 0 or c_idx >= len(self.display_columns):
            c_idx = self.display_columns.index("notes") if "notes" in self.display_columns else 0
        col_name = self.display_columns[c_idx]
        if col_name in ("id", "parents", "children", "status"):
            fallback = "notes" if "notes" in self.display_columns else "title"
            col_name = fallback
            c_idx = self.display_columns.index(col_name)

        # Only open multiline editor for markdown/multiline fields.
        if col_name not in ("title", "notes", "rationale"):
            return

        req_id = self.rows[data_idx].values.get("id", "")
        current_val = self.rows[data_idx].values.get(col_name, "")
        dlg = MultiLineTextDialog(self, f"Edit {col_name} ({req_id})", current_val)
        if dlg.ShowModal() == wx.ID_OK:
            new_val = dlg.get_text()
            if new_val != current_val:
                self.rows[data_idx].values[col_name] = new_val
                self._set_dirty(True)
                self._refresh_grid_view()
        dlg.Destroy()

    def on_add_custom_column(self, event):
        if not self.repo_path:
            return
        with wx.TextEntryDialog(
            self,
            "Custom column name (letters, numbers, spaces, _, -):",
            "Add Custom Column",
        ) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            name = self._normalize_column_name(dlg.GetValue())
        if not name:
            wx.MessageBox("Column name cannot be empty.", "Invalid Column Name", wx.OK | wx.ICON_WARNING)
            return

        reserved = {c.lower() for c in self.BASE_COLUMNS + self.VIRTUAL_COLUMNS}
        if name.lower() in reserved or name.lower() in {c.lower() for c in self.custom_columns}:
            wx.MessageBox(f"Column '{name}' already exists or is reserved.", "Invalid Column Name", wx.OK | wx.ICON_WARNING)
            return

        self.custom_columns.append(name)
        self._refresh_column_model()
        self._set_dirty(True)
        self._refresh_grid_view()

    def on_remove_custom_column(self, event):
        if not self.repo_path:
            return
        if not self.custom_columns:
            wx.MessageBox("There are no custom columns to remove.", "Remove Custom Column", wx.OK | wx.ICON_INFORMATION)
            return
        with wx.SingleChoiceDialog(
            self,
            "Select a custom column to remove. This deletes its data from all requirements.",
            "Remove Custom Column",
            self.custom_columns,
        ) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            col = dlg.GetStringSelection()
        if not col:
            return
        res = wx.MessageBox(
            f"Remove custom column '{col}' from all requirements?",
            "Confirm Remove Column",
            wx.YES_NO | wx.ICON_WARNING,
        )
        if res != wx.YES:
            return
        self.custom_columns = [c for c in self.custom_columns if c != col]
        for row in self.rows:
            row.values.pop(col, None)
        self._refresh_column_model()
        self._set_dirty(True)
        self._refresh_grid_view()

    def _has_path(self, start_code: str, target_code: str) -> bool:
        """Returns True if target_code is reachable from start_code following child -> parent edges."""
        return self.tree_model.has_path(start_code, target_code)

    def on_edit_relations(self, mode: str):
        if not self.repo_path:
            return
        if self.grid.IsCellEditControlShown():
            self.grid.SaveEditControlValue()
            self.grid.HideCellEditControl()

        data_idx = self._get_selected_data_index()
        if data_idx is None:
            wx.MessageBox("Select a requirement row first.", "No Row Selected", wx.OK | wx.ICON_INFORMATION)
            return

        row = self.rows[data_idx]
        req_id = row.id
        req_title = row.title
        if not req_id:
            wx.MessageBox(
                "Please assign a non-empty id before linking parents or children.",
                "Missing Requirement ID",
                wx.OK | wx.ICON_WARNING,
            )
            return

        # Build candidate list excluding self and preventing direct/indirect cycles
        candidates: list[tuple[str, str]] = [
            (candidate.id, candidate.title)
            for candidate in self.tree_model.relation_candidates(req_id, mode)
        ]

        candidates.sort(key=lambda item: item[0].lower())
        if not candidates:
            wx.MessageBox(
                "No other valid requirements are available to link.",
                "No Candidates",
                wx.OK | wx.ICON_INFORMATION,
            )
            return

        current_related = set(
            self._get_parents_for(req_id) if mode == "parents" else self._get_children_for(req_id)
        )

        dlg = RelationEditorDialog(self, req_id, req_title, mode, candidates, current_related)
        if dlg.ShowModal() == wx.ID_OK:
            chosen = set(dlg.get_selected_codes())
            if chosen != current_related:
                if mode == "parents":
                    self.parent_links = {(c, p) for (c, p) in self.parent_links if c != req_id}
                    for p_code in chosen:
                        self.parent_links.add((req_id, p_code))
                else:
                    self.parent_links = {(c, p) for (c, p) in self.parent_links if p != req_id}
                    for c_code in chosen:
                        self.parent_links.add((c_code, req_id))
                self._set_dirty(True)
                self._refresh_grid_view()
        dlg.Destroy()

