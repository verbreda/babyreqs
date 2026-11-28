#!/usr/bin/env python3
import csv
import re
import sqlite3
import sys
import wx
import wx.grid as gridlib


STATUS_CHOICES = ["Draft", "In Review", "Active", "Deferred", "Deleted"]


class MultiLineTextDialog(wx.Dialog):
    def __init__(self, parent, title: str, initial_text: str):
        super().__init__(
            parent,
            title=title,
            size=(520, 340),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
        )
        panel = wx.Panel(self)
        sizer = wx.BoxSizer(wx.VERTICAL)

        self.text_ctrl = wx.TextCtrl(
            panel,
            value=initial_text,
            style=wx.TE_MULTILINE | wx.TE_WORDWRAP | wx.TE_PROCESS_ENTER,
        )
        sizer.Add(self.text_ctrl, 1, wx.EXPAND | wx.ALL, 10)

        hint = wx.StaticText(panel, label="Tip: Press Ctrl+Enter to apply changes.")
        sizer.Add(hint, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)

        panel.SetSizer(sizer)

        outer_sizer = wx.BoxSizer(wx.VERTICAL)
        outer_sizer.Add(panel, 1, wx.EXPAND)
        btn_sizer = self.CreateButtonSizer(wx.OK | wx.CANCEL)
        if btn_sizer:
            outer_sizer.Add(btn_sizer, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)
        self.SetSizer(outer_sizer)

        self.text_ctrl.Bind(wx.EVT_KEY_DOWN, self._on_key_down)
        self.CentreOnParent()
        self.text_ctrl.SetFocus()
        self.text_ctrl.SetInsertionPointEnd()

    def _on_key_down(self, event):
        if event.ControlDown() and event.GetKeyCode() in (wx.WXK_RETURN, wx.WXK_NUMPAD_ENTER):
            self.EndModal(wx.ID_OK)
        else:
            event.Skip()

    def get_text(self) -> str:
        return self.text_ctrl.GetValue()


class RelationEditorDialog(wx.Dialog):
    def __init__(
        self,
        parent,
        req_code: str,
        req_title: str,
        mode: str,
        candidates: list[tuple[str, str]],
        selected_codes: set[str],
    ):
        role_label = "Parent" if mode == "parents" else "Child"
        super().__init__(
            parent,
            title=f"Edit {role_label} Requirements for {req_code}",
            size=(540, 420),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
        )
        self.candidates = candidates  # list of (req_code, title)
        panel = wx.Panel(self)
        sizer = wx.BoxSizer(wx.VERTICAL)

        header = wx.StaticText(
            panel,
            label=f"{req_code}: {req_title or '(Untitled)'}\nSelect {role_label.lower()} requirements:",
        )
        sizer.Add(header, 0, wx.ALL, 10)

        choices = [f"{code} — {title}" if title else code for code, title in candidates]
        self.check_list = wx.CheckListBox(panel, choices=choices)
        for idx, (code, _) in enumerate(candidates):
            if code in selected_codes:
                self.check_list.Check(idx, True)

        sizer.Add(self.check_list, 1, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)

        panel.SetSizer(sizer)

        outer_sizer = wx.BoxSizer(wx.VERTICAL)
        outer_sizer.Add(panel, 1, wx.EXPAND)
        btn_sizer = self.CreateButtonSizer(wx.OK | wx.CANCEL)
        if btn_sizer:
            outer_sizer.Add(btn_sizer, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)
        self.SetSizer(outer_sizer)

        self.CentreOnParent()

    def get_selected_codes(self) -> list[str]:
        result = []
        for idx, (code, _) in enumerate(self.candidates):
            if self.check_list.IsChecked(idx):
                result.append(code)
        return result


class RequirementsEditor(wx.Frame):
    TABLE_NAME = "requirements"
    REL_TABLE_NAME = "requirement_parents"
    BASE_COLUMNS = ["id", "req_code", "title", "reference", "status", "notes"]
    VIRTUAL_COLUMNS = ["parents", "children"]

    def __init__(self, initial_db_path: str | None = None):
        super().__init__(None, title="Requirements SQLite Editor", size=(1160, 620))

        self.db_path: str | None = None
        self.conn: sqlite3.Connection | None = None

        # Each entry in self.rows is a dict:
        # {
        #   "rowid": int | None,
        #   "values": {col_name: str, ...},
        # }
        self.rows: list[dict] = []
        # Directed edges: set of (child_code, parent_code)
        self.parent_links: set[tuple[str, str]] = set()
        self.filtered_indices: list[int] = []

        self.db_columns: list[str] = list(self.BASE_COLUMNS)
        self.display_columns: list[str] = list(self.BASE_COLUMNS) + list(self.VIRTUAL_COLUMNS)

        self.sort_col_idx: int | None = None
        self.sort_ascending: bool = True
        self.dirty: bool = False
        self._suppress_cell_event: bool = False

        self._init_ui()
        self._bind_shortcuts()
        self.Bind(wx.EVT_CLOSE, self.on_close)
        self.Centre()

        if initial_db_path:
            wx.CallAfter(self._connect_db, initial_db_path)

    def _init_ui(self):
        panel = wx.Panel(self)
        main_sizer = wx.BoxSizer(wx.VERTICAL)

        # Top Toolbar
        top_bar = wx.BoxSizer(wx.HORIZONTAL)

        self.btn_open = wx.Button(panel, label="Open / New DB...")
        self.btn_open.Bind(wx.EVT_BUTTON, self.on_open_database)

        self.btn_create_sample = wx.Button(panel, label="Create Sample DB")
        self.btn_create_sample.Bind(wx.EVT_BUTTON, self.on_create_sample_database)

        self.btn_import_csv = wx.Button(panel, label="Import CSV...")
        self.btn_import_csv.Bind(wx.EVT_BUTTON, self.on_import_csv)

        self.btn_export_csv = wx.Button(panel, label="Export CSV...")
        self.btn_export_csv.Bind(wx.EVT_BUTTON, self.on_export_csv)

        top_bar.Add(self.btn_open, 0, wx.ALL | wx.ALIGN_CENTER_VERTICAL, 5)
        top_bar.Add(self.btn_create_sample, 0, wx.ALL | wx.ALIGN_CENTER_VERTICAL, 5)
        top_bar.AddStretchSpacer(1)
        top_bar.Add(self.btn_import_csv, 0, wx.ALL | wx.ALIGN_CENTER_VERTICAL, 5)
        top_bar.Add(self.btn_export_csv, 0, wx.ALL | wx.ALIGN_CENTER_VERTICAL, 5)
        main_sizer.Add(top_bar, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.TOP, 5)

        # Search / Filter Bar
        filter_bar = wx.BoxSizer(wx.HORIZONTAL)

        filter_bar.Add(wx.StaticText(panel, label="Filter:"), 0, wx.LEFT | wx.ALIGN_CENTER_VERTICAL, 5)
        self.txt_search = wx.TextCtrl(panel, size=(240, -1))
        self.txt_search.SetHint("Type to filter requirements...")
        self.txt_search.Bind(wx.EVT_TEXT, lambda evt: self._refresh_grid_view())

        filter_bar.Add(self.txt_search, 0, wx.ALL | wx.ALIGN_CENTER_VERTICAL, 5)
        filter_bar.Add(wx.StaticText(panel, label="Column:"), 0, wx.LEFT | wx.ALIGN_CENTER_VERTICAL, 5)

        self.choice_filter_col = wx.Choice(panel, choices=["All Columns"])
        self.choice_filter_col.SetSelection(0)
        self.choice_filter_col.Bind(wx.EVT_CHOICE, lambda evt: self._refresh_grid_view())
        filter_bar.Add(self.choice_filter_col, 0, wx.ALL | wx.ALIGN_CENTER_VERTICAL, 5)

        self.btn_clear_filter = wx.Button(panel, label="Clear")
        self.btn_clear_filter.Bind(wx.EVT_BUTTON, self._on_clear_filter)
        filter_bar.Add(self.btn_clear_filter, 0, wx.ALL | wx.ALIGN_CENTER_VERTICAL, 5)

        self.lbl_match_count = wx.StaticText(panel, label="")
        filter_bar.AddStretchSpacer(1)
        filter_bar.Add(self.lbl_match_count, 0, wx.RIGHT | wx.ALIGN_CENTER_VERTICAL, 8)
        main_sizer.Add(filter_bar, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, 5)

        # Grid
        self.grid = gridlib.Grid(panel)
        self.grid.CreateGrid(0, 0)
        self.grid.EnableEditing(True)
        self.grid.SetRowLabelSize(42)
        self.grid.SetDefaultRowSize(26, resizeExistingRows=True)
        self.grid.Bind(gridlib.EVT_GRID_CELL_CHANGED, self._on_cell_changed)
        self.grid.Bind(gridlib.EVT_GRID_LABEL_LEFT_CLICK, self._on_header_click)
        self.grid.Bind(gridlib.EVT_GRID_CELL_LEFT_DCLICK, self._on_cell_dclick)
        self.grid.Bind(wx.EVT_SIZE, self._on_grid_resize)
        main_sizer.Add(self.grid, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 10)

        # Bottom Toolbar
        bottom_bar = wx.BoxSizer(wx.HORIZONTAL)

        self.btn_add_row = wx.Button(panel, label="Add Row")
        self.btn_add_row.Bind(wx.EVT_BUTTON, self.on_add_row)

        self.btn_dup_row = wx.Button(panel, label="Duplicate Row")
        self.btn_dup_row.Bind(wx.EVT_BUTTON, self.on_duplicate_row)

        self.btn_delete_row = wx.Button(panel, label="Delete Selected")
        self.btn_delete_row.Bind(wx.EVT_BUTTON, self.on_delete_row)

        self.btn_edit_text = wx.Button(panel, label="Edit Text...")
        self.btn_edit_text.Bind(wx.EVT_BUTTON, self.on_edit_text)

        self.btn_edit_parents = wx.Button(panel, label="Edit Parents...")
        self.btn_edit_parents.Bind(wx.EVT_BUTTON, lambda evt: self.on_edit_relations("parents"))

        self.btn_edit_children = wx.Button(panel, label="Edit Children...")
        self.btn_edit_children.Bind(wx.EVT_BUTTON, lambda evt: self.on_edit_relations("children"))

        self.btn_reload = wx.Button(panel, label="Discard / Reload")
        self.btn_reload.Bind(wx.EVT_BUTTON, self.on_reload)

        self.btn_save = wx.Button(panel, label="Save Changes")
        self.btn_save.Bind(wx.EVT_BUTTON, self.on_save_changes)

        bottom_bar.Add(self.btn_add_row, 0, wx.ALL, 4)
        bottom_bar.Add(self.btn_dup_row, 0, wx.ALL, 4)
        bottom_bar.Add(self.btn_delete_row, 0, wx.ALL, 4)
        bottom_bar.Add(self.btn_edit_text, 0, wx.ALL, 4)
        bottom_bar.Add(self.btn_edit_parents, 0, wx.ALL, 4)
        bottom_bar.Add(self.btn_edit_children, 0, wx.ALL, 4)
        bottom_bar.AddStretchSpacer(1)
        bottom_bar.Add(self.btn_reload, 0, wx.ALL, 4)
        bottom_bar.Add(self.btn_save, 0, wx.ALL, 4)
        main_sizer.Add(bottom_bar, 0, wx.EXPAND | wx.ALL, 5)

        panel.SetSizer(main_sizer)

        # Two-pane Summary Status Bar
        self.CreateStatusBar(2)
        self.SetStatusWidths([180, -1])
        self.SetStatusText("No database loaded", 0)

        self._set_controls_enabled(False)

    def _bind_shortcuts(self):
        id_open = wx.NewIdRef()
        id_save = wx.NewIdRef()
        id_find = wx.NewIdRef()
        id_new_row = wx.NewIdRef()
        id_dup_row = wx.NewIdRef()
        id_del_row = wx.NewIdRef()
        id_edit_text = wx.NewIdRef()
        id_reload = wx.NewIdRef()
        id_esc = wx.NewIdRef()

        self.Bind(wx.EVT_MENU, self.on_open_database, id=id_open)
        self.Bind(wx.EVT_MENU, self.on_save_changes, id=id_save)
        self.Bind(wx.EVT_MENU, self._focus_search, id=id_find)
        self.Bind(wx.EVT_MENU, self.on_add_row, id=id_new_row)
        self.Bind(wx.EVT_MENU, self.on_duplicate_row, id=id_dup_row)
        self.Bind(wx.EVT_MENU, self.on_delete_row, id=id_del_row)
        self.Bind(wx.EVT_MENU, self.on_edit_text, id=id_edit_text)
        self.Bind(wx.EVT_MENU, self.on_reload, id=id_reload)
        self.Bind(wx.EVT_MENU, self._on_escape, id=id_esc)

        accel = wx.AcceleratorTable([
            (wx.ACCEL_CTRL, ord("O"), id_open),
            (wx.ACCEL_CTRL, ord("S"), id_save),
            (wx.ACCEL_CTRL, ord("F"), id_find),
            (wx.ACCEL_CTRL, ord("N"), id_new_row),
            (wx.ACCEL_CTRL | wx.ACCEL_SHIFT, ord("D"), id_dup_row),
            (wx.ACCEL_CTRL, ord("D"), id_del_row),
            (wx.ACCEL_CTRL, ord("E"), id_edit_text),
            (wx.ACCEL_CTRL, ord("R"), id_reload),
            (wx.ACCEL_NORMAL, wx.WXK_F5, id_reload),
            (wx.ACCEL_NORMAL, wx.WXK_ESCAPE, id_esc),
        ])
        self.SetAcceleratorTable(accel)

    def _set_controls_enabled(self, enabled: bool):
        for ctrl in (
            self.btn_import_csv,
            self.btn_export_csv,
            self.txt_search,
            self.choice_filter_col,
            self.btn_clear_filter,
            self.btn_add_row,
            self.btn_dup_row,
            self.btn_delete_row,
            self.btn_edit_text,
            self.btn_edit_parents,
            self.btn_edit_children,
            self.btn_reload,
            self.btn_save,
        ):
            ctrl.Enable(enabled)

    def _set_dirty(self, dirty: bool):
        self.dirty = dirty
        if self.db_path:
            star = " *" if dirty else ""
            self.SetTitle(f"Requirements SQLite Editor - {self.db_path}{star}")
        else:
            self.SetTitle("Requirements SQLite Editor")

    def _confirm_discard_changes(self) -> bool:
        if not self.dirty:
            return True
        dlg = wx.MessageDialog(
            self,
            "You have unsaved changes. Would you like to save them before continuing?",
            "Unsaved Changes",
            wx.YES_NO | wx.CANCEL | wx.ICON_WARNING,
        )
        dlg.SetYesNoCancelLabels("Save", "Discard", "Cancel")
        res = dlg.ShowModal()
        dlg.Destroy()
        if res == wx.ID_YES:
            return self.save_changes()
        if res == wx.ID_NO:
            return True
        return False

    def _ensure_schema(self, conn: sqlite3.Connection):
        cursor = conn.cursor()
        cursor.execute("PRAGMA foreign_keys = ON;")
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS requirements (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                req_code TEXT NOT NULL UNIQUE,
                title TEXT NOT NULL,
                reference TEXT,
                status TEXT DEFAULT 'Draft',
                notes TEXT
            )
        """)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS requirement_parents (
                child_req_code TEXT NOT NULL,
                parent_req_code TEXT NOT NULL,
                PRIMARY KEY (child_req_code, parent_req_code),
                CHECK (child_req_code <> parent_req_code)
            )
        """)
        cursor.execute('PRAGMA table_info("requirements")')
        if "reference" not in [row[1] for row in cursor.fetchall()]:
            cursor.execute('ALTER TABLE "requirements" ADD COLUMN "reference" TEXT')
        conn.commit()

    def on_open_database(self, event):
        if not self._confirm_discard_changes():
            return
        with wx.FileDialog(
            self,
            "Open or Create SQLite Database",
            wildcard="SQLite Files (*.db;*.sqlite;*.sqlite3)|*.db;*.sqlite;*.sqlite3|All Files (*.*)|*.*",
            style=wx.FD_OPEN,
        ) as dlg:
            if dlg.ShowModal() == wx.ID_OK:
                self._connect_db(dlg.GetPath())

    def on_create_sample_database(self, event):
        if not self._confirm_discard_changes():
            return
        with wx.FileDialog(
            self,
            "Save Sample Requirements Database",
            defaultFile="requirements_sample.db",
            wildcard="SQLite Files (*.db;*.sqlite)|*.db;*.sqlite",
            style=wx.FD_SAVE | wx.FD_OVERWRITE_PROMPT,
        ) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            path = dlg.GetPath()

        try:
            conn = sqlite3.connect(path)
            self._ensure_schema(conn)
            cursor = conn.cursor()
            cursor.executemany(
                """
                INSERT OR IGNORE INTO requirements (req_code, title, reference, status, notes)
                VALUES (?, ?, ?, ?, ?)
                """,
                [
                    ("REQ-001", "System shall authenticate users via SSO", "SPEC-SSO-01", "Active", "SAML 2.0 and OIDC"),
                    ("REQ-002", "Support role-based access control", "SPEC-RBAC-02", "In Review", "Admin, Editor, Viewer roles"),
                    ("REQ-003", "Export audit logs to CSV format", "SPEC-AUDIT-03", "Draft", "Include timestamps and user IDs"),
                    ("REQ-004", "Dashboard load time under 2 seconds", "PERF-004", "Active", "Tested with 10k records"),
                ],
            )
            cursor.executemany(
                """
                INSERT OR IGNORE INTO requirement_parents (child_req_code, parent_req_code)
                VALUES (?, ?)
                """,
                [
                    ("REQ-002", "REQ-001"),
                    ("REQ-003", "REQ-002"),
                ],
            )
            conn.commit()
            conn.close()
            self._connect_db(path)
        except sqlite3.Error as e:
            wx.MessageBox(f"Failed to create sample DB:\n{e}", "Database Error", wx.OK | wx.ICON_ERROR)

    def _connect_db(self, path: str):
        if self.conn:
            self.conn.close()
            self.conn = None

        try:
            conn = sqlite3.connect(path)
            self._ensure_schema(conn)
            self.conn = conn
            self.db_path = path
            self.sort_col_idx = None
            self.sort_ascending = True
            self._set_controls_enabled(True)
            self.load_requirements()
        except sqlite3.Error as e:
            wx.MessageBox(f"Could not open database:\n{e}", "Connection Error", wx.OK | wx.ICON_ERROR)

    def load_requirements(self):
        if not self.conn:
            return

        if self.grid.IsCellEditControlShown():
            self.grid.SaveEditControlValue()
            self.grid.HideCellEditControl()

        try:
            cursor = self.conn.cursor()
            cursor.execute(f'PRAGMA table_info("{self.TABLE_NAME}")')
            col_info = cursor.fetchall()
            db_names = [col[1] for col in col_info if col[1] != "priority"]
            self.db_columns = [c for c in self.BASE_COLUMNS if c in db_names]
            self.db_columns += [c for c in db_names if c not in self.db_columns]
            self.display_columns = list(self.db_columns) + list(self.VIRTUAL_COLUMNS)

            col_list = ", ".join([f'"{c}"' for c in self.db_columns])
            cursor.execute(f'SELECT rowid, {col_list} FROM "{self.TABLE_NAME}"')
            raw_rows = cursor.fetchall()

            self.rows = []
            for r in raw_rows:
                rowid = r[0]
                vals = {}
                for idx, col_name in enumerate(self.db_columns):
                    v = r[idx + 1]
                    vals[col_name] = "" if v is None else str(v)
                self.rows.append({"rowid": rowid, "values": vals})

            cursor.execute(
                f'SELECT child_req_code, parent_req_code FROM "{self.REL_TABLE_NAME}"'
            )
            self.parent_links = {(row[0], row[1]) for row in cursor.fetchall() if row[0] and row[1]}

            # Update filter column dropdown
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
        except sqlite3.Error as e:
            wx.MessageBox(f"Failed to load requirements:\n{e}", "Load Error", wx.OK | wx.ICON_ERROR)

    def _get_parents_for(self, req_code: str) -> list[str]:
        if not req_code:
            return []
        return sorted([p for (c, p) in self.parent_links if c == req_code])

    def _get_children_for(self, req_code: str) -> list[str]:
        if not req_code:
            return []
        return sorted([c for (c, p) in self.parent_links if p == req_code])

    def _get_cell_display_value(self, row_dict: dict, col_name: str) -> str:
        req_code = row_dict["values"].get("req_code", "").strip()
        if col_name == "parents":
            return ", ".join(self._get_parents_for(req_code))
        if col_name == "children":
            return ", ".join(self._get_children_for(req_code))
        return row_dict["values"].get(col_name, "")

    @staticmethod
    def _is_deleted_row(row_dict: dict) -> bool:
        return row_dict["values"].get("status", "").strip().lower() == "deleted"

    def _sort_key(self, val: str):
        if val == "":
            return (2, 0, "")
        try:
            return (0, float(val), "")
        except ValueError:
            return (1, 0, val.lower())

    def _refresh_grid_view(self):
        if self.grid.IsCellEditControlShown():
            self.grid.SaveEditControlValue()
            self.grid.HideCellEditControl()

        search_term = self.txt_search.GetValue().strip().lower()
        filter_col = self.choice_filter_col.GetStringSelection()

        # Filter indices
        indices = list(range(len(self.rows)))
        if search_term:
            matched = []
            for idx in indices:
                row_dict = self.rows[idx]
                if filter_col and filter_col != "All Columns":
                    val = self._get_cell_display_value(row_dict, filter_col).lower()
                    if search_term in val:
                        matched.append(idx)
                else:
                    if any(
                        search_term in self._get_cell_display_value(row_dict, c).lower()
                        for c in self.display_columns
                    ):
                        matched.append(idx)
            indices = matched

        # Sort indices
        if self.sort_col_idx is not None and 0 <= self.sort_col_idx < len(self.display_columns):
            sort_col_name = self.display_columns[self.sort_col_idx]
            indices.sort(
                key=lambda i: self._sort_key(self._get_cell_display_value(self.rows[i], sort_col_name)),
                reverse=not self.sort_ascending,
            )

        self.filtered_indices = indices

        self._suppress_cell_event = True
        self.grid.BeginBatch()
        try:
            if self.grid.GetNumberRows() > 0:
                self.grid.DeleteRows(0, self.grid.GetNumberRows())
            if self.grid.GetNumberCols() > 0:
                self.grid.DeleteCols(0, self.grid.GetNumberCols())

            self.grid.AppendCols(len(self.display_columns))
            for c_idx, col_name in enumerate(self.display_columns):
                label = "Parents" if col_name == "parents" else ("Children" if col_name == "children" else col_name)
                if self.sort_col_idx == c_idx:
                    label += " ▲" if self.sort_ascending else " ▼"
                self.grid.SetColLabelValue(c_idx, label)

            if self.filtered_indices:
                self.grid.AppendRows(len(self.filtered_indices))
                for grid_r, data_idx in enumerate(self.filtered_indices):
                    row_dict = self.rows[data_idx]
                    is_deleted = self._is_deleted_row(row_dict)
                    for c_idx, col_name in enumerate(self.display_columns):
                        val = self._get_cell_display_value(row_dict, col_name)
                        self.grid.SetCellValue(grid_r, c_idx, val)
                        self._style_cell(grid_r, c_idx, col_name, val, is_deleted)

            self._auto_stretch_columns()
        finally:
            self.grid.EndBatch()
            self._suppress_cell_event = False

        self.lbl_match_count.SetLabel(f"Showing {len(self.filtered_indices)} of {len(self.rows)}")
        self._update_status_bar()

    def _style_cell(self, grid_r: int, c_idx: int, col_name: str, val: str, is_deleted: bool = False):
        font = self.grid.GetDefaultCellFont()
        font.SetStrikethrough(is_deleted and col_name != "status")
        self.grid.SetCellFont(grid_r, c_idx, font)

        if col_name in ("id", "req_code", "parents", "children"):
            self.grid.SetReadOnly(grid_r, c_idx, True)
            return

        if col_name == "status":
            self.grid.SetCellEditor(grid_r, c_idx, gridlib.GridCellChoiceEditor(STATUS_CHOICES, allowOthers=True))

    def _auto_stretch_columns(self):
        num_cols = self.grid.GetNumberCols()
        if num_cols == 0:
            return
        self.grid.AutoSizeColumns(setAsMin=False)
        available = self.grid.GetClientSize().GetWidth() - self.grid.GetRowLabelSize() - 4
        if available <= 0:
            return
        total = sum(self.grid.GetColSize(c) for c in range(num_cols))
        if total < available:
            extra = (available - total) // num_cols
            for c in range(num_cols):
                self.grid.SetColSize(c, self.grid.GetColSize(c) + extra)

    def _on_grid_resize(self, event):
        event.Skip()
        wx.CallAfter(self._auto_stretch_columns)

    def _update_status_bar(self):
        total = len(self.rows)
        self.SetStatusText(f"Total: {total} requirement{'s' if total != 1 else ''}", 0)

        s_counts = {s: 0 for s in STATUS_CHOICES}
        for r in self.rows:
            sv = r["values"].get("status", "").strip()
            for s in STATUS_CHOICES:
                if sv.lower() == s.lower():
                    s_counts[s] += 1

        s_parts = [f"{k}: {s_counts[k]}" for k in ("Draft", "Active")]
        for extra in ("In Review", "Deferred", "Deleted"):
            if s_counts[extra] > 0:
                s_parts.append(f"{extra}: {s_counts[extra]}")
        self.SetStatusText(f"Status — {' | '.join(s_parts)}", 1)

    def _generate_next_req_code(self) -> str:
        max_num = 0
        pad_width = 3
        pattern = re.compile(r"^REQ-(\d+)$", re.IGNORECASE)
        for r in self.rows:
            code = r["values"].get("req_code", "").strip()
            m = pattern.match(code)
            if m:
                digits = m.group(1)
                num = int(digits)
                if num > max_num:
                    max_num = num
                if len(digits) > pad_width:
                    pad_width = len(digits)
        next_num = max_num + 1
        return f"REQ-{next_num:0{pad_width}d}"

    def _get_selected_data_index(self) -> int | None:
        sel = self.grid.GetSelectedRows()
        grid_r = sel[0] if sel else self.grid.GetGridCursorRow()
        if grid_r < 0 or grid_r >= len(self.filtered_indices):
            return None
        return self.filtered_indices[grid_r]

    def _on_cell_changed(self, event):
        if self._suppress_cell_event:
            return
        grid_r = event.GetRow()
        c_idx = event.GetCol()
        if grid_r < 0 or grid_r >= len(self.filtered_indices):
            return
        col_name = self.display_columns[c_idx]
        if col_name in ("id", "req_code", "parents", "children"):
            return

        data_idx = self.filtered_indices[grid_r]
        new_val = self.grid.GetCellValue(grid_r, c_idx)

        self.rows[data_idx]["values"][col_name] = new_val
        self._style_cell(grid_r, c_idx, col_name, new_val, self._is_deleted_row(self.rows[data_idx]))
        self._set_dirty(True)
        self._update_status_bar()
        if col_name == "status":
            wx.CallAfter(self._refresh_grid_view)

    def _on_header_click(self, event):
        col = event.GetCol()
        if col < 0:
            event.Skip()
            return
        if self.sort_col_idx == col:
            self.sort_ascending = not self.sort_ascending
        else:
            self.sort_col_idx = col
            self.sort_ascending = True
        self._refresh_grid_view()

    def _on_cell_dclick(self, event):
        grid_r = event.GetRow()
        c_idx = event.GetCol()
        if grid_r < 0 or c_idx < 0 or c_idx >= len(self.display_columns):
            event.Skip()
            return
        col_name = self.display_columns[c_idx]
        if col_name == "parents":
            self.on_edit_relations("parents")
            return
        if col_name == "children":
            self.on_edit_relations("children")
            return
        if col_name in ("title", "notes"):
            self.on_edit_text(None)
            return
        event.Skip()

    def on_add_row(self, event):
        if not self.conn:
            return
        next_code = self._generate_next_req_code()
        vals = {c: "" for c in self.db_columns}
        vals["req_code"] = next_code
        if "status" in vals:
            vals["status"] = "Draft"

        self.rows.append({"rowid": None, "values": vals})
        self._set_dirty(True)
        self._refresh_grid_view()

        new_data_idx = len(self.rows) - 1
        if new_data_idx in self.filtered_indices:
            grid_r = self.filtered_indices.index(new_data_idx)
            title_col = self.display_columns.index("title") if "title" in self.display_columns else 1
            self.grid.MakeCellVisible(grid_r, title_col)
            self.grid.SetGridCursor(grid_r, title_col)

    def on_duplicate_row(self, event):
        if not self.conn:
            return
        data_idx = self._get_selected_data_index()
        if data_idx is None:
            wx.MessageBox("Select a requirement row to duplicate.", "No Row Selected", wx.OK | wx.ICON_INFORMATION)
            return

        src = self.rows[data_idx]["values"]
        next_code = self._generate_next_req_code()
        vals = dict(src)
        if "id" in vals:
            vals["id"] = ""
        vals["req_code"] = next_code

        self.rows.append({"rowid": None, "values": vals})
        self._set_dirty(True)
        self._refresh_grid_view()

        new_data_idx = len(self.rows) - 1
        if new_data_idx in self.filtered_indices:
            grid_r = self.filtered_indices.index(new_data_idx)
            title_col = self.display_columns.index("title") if "title" in self.display_columns else 1
            self.grid.MakeCellVisible(grid_r, title_col)
            self.grid.SetGridCursor(grid_r, title_col)

    def on_delete_row(self, event):
        if not self.conn:
            return
        data_idx = self._get_selected_data_index()
        if data_idx is None:
            return

        if self.grid.IsCellEditControlShown():
            self.grid.HideCellEditControl()

        row_vals = self.rows[data_idx]["values"]
        if "status" in row_vals and row_vals["status"].strip().lower() != "deleted":
            row_vals["status"] = "Deleted"
            self._set_dirty(True)
            self._refresh_grid_view()

    def on_edit_text(self, event):
        if not self.conn:
            return
        data_idx = self._get_selected_data_index()
        if data_idx is None:
            return
        c_idx = self.grid.GetGridCursorCol()
        if c_idx < 0 or c_idx >= len(self.display_columns):
            c_idx = self.display_columns.index("notes") if "notes" in self.display_columns else 0
        col_name = self.display_columns[c_idx]
        if col_name in ("id", "req_code", "parents", "children"):
            col_name = "notes" if "notes" in self.display_columns else "title"
            c_idx = self.display_columns.index(col_name)

        req_code = self.rows[data_idx]["values"].get("req_code", "")
        current_val = self.rows[data_idx]["values"].get(col_name, "")
        dlg = MultiLineTextDialog(self, f"Edit {col_name} ({req_code})", current_val)
        if dlg.ShowModal() == wx.ID_OK:
            new_val = dlg.get_text()
            if new_val != current_val:
                self.rows[data_idx]["values"][col_name] = new_val
                self._set_dirty(True)
                self._refresh_grid_view()
        dlg.Destroy()

    def _has_path(self, start_code: str, target_code: str) -> bool:
        """Returns True if target_code is reachable from start_code following child -> parent edges."""
        visited = set()
        stack = [start_code]
        while stack:
            curr = stack.pop()
            if curr == target_code:
                return True
            if curr in visited:
                continue
            visited.add(curr)
            for (c, p) in self.parent_links:
                if c == curr and p not in visited:
                    stack.append(p)
        return False

    def on_edit_relations(self, mode: str):
        if not self.conn:
            return
        if self.grid.IsCellEditControlShown():
            self.grid.SaveEditControlValue()
            self.grid.HideCellEditControl()

        data_idx = self._get_selected_data_index()
        if data_idx is None:
            wx.MessageBox("Select a requirement row first.", "No Row Selected", wx.OK | wx.ICON_INFORMATION)
            return

        row_vals = self.rows[data_idx]["values"]
        req_code = row_vals.get("req_code", "").strip()
        req_title = row_vals.get("title", "").strip()
        if not req_code:
            wx.MessageBox(
                "Please assign a non-empty req_code before linking parents or children.",
                "Missing Requirement Code",
                wx.OK | wx.ICON_WARNING,
            )
            return

        # Build candidate list excluding self and preventing direct/indirect cycles
        candidates: list[tuple[str, str]] = []
        for r in self.rows:
            other_code = r["values"].get("req_code", "").strip()
            other_title = r["values"].get("title", "").strip()
            if not other_code or other_code == req_code:
                continue
            if mode == "parents":
                # Adding edge (req_code -> other_code) would create cycle if other_code already reaches req_code
                if self._has_path(other_code, req_code):
                    continue
            else:
                # Adding edge (other_code -> req_code) would create cycle if req_code already reaches other_code
                if self._has_path(req_code, other_code):
                    continue
            candidates.append((other_code, other_title))

        candidates.sort(key=lambda item: item[0].lower())
        if not candidates:
            wx.MessageBox(
                "No other valid requirements are available to link.",
                "No Candidates",
                wx.OK | wx.ICON_INFORMATION,
            )
            return

        current_related = set(
            self._get_parents_for(req_code) if mode == "parents" else self._get_children_for(req_code)
        )

        dlg = RelationEditorDialog(self, req_code, req_title, mode, candidates, current_related)
        if dlg.ShowModal() == wx.ID_OK:
            chosen = set(dlg.get_selected_codes())
            if chosen != current_related:
                if mode == "parents":
                    self.parent_links = {(c, p) for (c, p) in self.parent_links if c != req_code}
                    for p_code in chosen:
                        self.parent_links.add((req_code, p_code))
                else:
                    self.parent_links = {(c, p) for (c, p) in self.parent_links if p != req_code}
                    for c_code in chosen:
                        self.parent_links.add((c_code, req_code))
                self._set_dirty(True)
                self._refresh_grid_view()
        dlg.Destroy()

    def on_reload(self, event):
        if not self.conn:
            return
        if self.dirty:
            res = wx.MessageBox(
                "Discard all unsaved changes and reload from database?",
                "Confirm Reload",
                wx.YES_NO | wx.ICON_WARNING,
            )
            if res != wx.YES:
                return
        self.load_requirements()

    def on_save_changes(self, event):
        self.save_changes()

    def save_changes(self) -> bool:
        if not self.conn:
            return False

        if self.grid.IsCellEditControlShown():
            self.grid.SaveEditControlValue()
            self.grid.HideCellEditControl()

        # Validate non-empty title & unique req_code
        seen_codes: set[str] = set()
        valid_codes: set[str] = set()
        for idx, r in enumerate(self.rows, start=1):
            code = r["values"].get("req_code", "").strip()
            title = r["values"].get("title", "").strip()
            if not code:
                wx.MessageBox(f"Row {idx} is missing a req_code.", "Validation Error", wx.OK | wx.ICON_ERROR)
                return False
            if not title:
                wx.MessageBox(f"Requirement '{code}' must have a non-empty title.", "Validation Error", wx.OK | wx.ICON_ERROR)
                return False
            key = code.lower()
            if key in seen_codes:
                wx.MessageBox(f"Duplicate req_code found: '{code}'.", "Validation Error", wx.OK | wx.ICON_ERROR)
                return False
            seen_codes.add(key)
            valid_codes.add(code)

        cursor = self.conn.cursor()
        try:
            # Remove deleted rows
            existing_rowids = {r["rowid"] for r in self.rows if r["rowid"] is not None}
            cursor.execute(f'SELECT rowid FROM "{self.TABLE_NAME}"')
            db_rowids = {row[0] for row in cursor.fetchall()}
            for del_rowid in db_rowids - existing_rowids:
                cursor.execute(f'DELETE FROM "{self.TABLE_NAME}" WHERE rowid = ?', (del_rowid,))

            editable_cols = [c for c in self.db_columns if c != "id"]
            for r in self.rows:
                rowid = r["rowid"]
                vals = []
                for c in editable_cols:
                    v = r["values"].get(c, "")
                    if c in ("req_code", "title"):
                        v = v.strip()
                    vals.append(None if v == "" else v)

                if rowid is None:
                    cols_str = ", ".join([f'"{c}"' for c in editable_cols])
                    placeholders = ", ".join(["?"] * len(editable_cols))
                    cursor.execute(
                        f'INSERT INTO "{self.TABLE_NAME}" ({cols_str}) VALUES ({placeholders})',
                        vals,
                    )
                    r["rowid"] = cursor.lastrowid
                else:
                    set_clause = ", ".join([f'"{c}" = ?' for c in editable_cols])
                    cursor.execute(
                        f'UPDATE "{self.TABLE_NAME}" SET {set_clause} WHERE rowid = ?',
                        vals + [rowid],
                    )

            # Sync requirement_parents table
            cursor.execute(f'DELETE FROM "{self.REL_TABLE_NAME}"')
            clean_links = sorted(
                (c, p)
                for (c, p) in self.parent_links
                if c in valid_codes and p in valid_codes and c != p
            )
            if clean_links:
                cursor.executemany(
                    f'INSERT INTO "{self.REL_TABLE_NAME}" (child_req_code, parent_req_code) VALUES (?, ?)',
                    clean_links,
                )

            self.conn.commit()
            self.load_requirements()
            return True
        except sqlite3.Error as e:
            self.conn.rollback()
            wx.MessageBox(f"Failed to save changes:\n{e}", "Save Error", wx.OK | wx.ICON_ERROR)
            return False

    def on_export_csv(self, event):
        if not self.conn:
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

    def on_import_csv(self, event):
        if not self.conn:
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

            header = [h.strip().lower() for h in reader[0]]
            editable_cols = [c for c in self.db_columns if c != "id"]
            has_header = any(h in editable_cols or h in ("id", "parents", "children") for h in header)
            data_rows = reader[1:] if has_header else reader

            existing_codes = {r["values"].get("req_code", "").strip().lower() for r in self.rows}
            imported_count = 0
            skipped_count = 0
            pending_parent_links: list[tuple[str, str]] = []

            cursor = self.conn.cursor()
            for raw in data_rows:
                if not any(cell.strip() for cell in raw):
                    continue
                row_map = {}
                if has_header:
                    for idx, col_name in enumerate(header):
                        if idx < len(raw):
                            row_map[col_name] = raw[idx].strip()
                else:
                    for idx, col_name in enumerate(editable_cols):
                        if idx < len(raw):
                            row_map[col_name] = raw[idx].strip()

                code = row_map.get("req_code", "").strip()
                if not code:
                    code = self._generate_next_req_code()
                if code.lower() in existing_codes:
                    skipped_count += 1
                    continue

                title = row_map.get("title", "").strip() or f"Imported {code}"
                reference = row_map.get("reference", "").strip() or None
                status = row_map.get("status", "").strip() or "Draft"
                notes = row_map.get("notes", "").strip() or None

                cursor.execute(
                    """
                    INSERT INTO requirements (req_code, title, reference, status, notes)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (code, title, reference, status, notes),
                )
                existing_codes.add(code.lower())
                imported_count += 1

                parents_raw = row_map.get("parents", "")
                if parents_raw:
                    for p in parents_raw.split(","):
                        p_clean = p.strip()
                        if p_clean and p_clean != code:
                            pending_parent_links.append((code, p_clean))

            for c_code, p_code in pending_parent_links:
                if p_code.lower() in existing_codes:
                    cursor.execute(
                        f'INSERT OR IGNORE INTO "{self.REL_TABLE_NAME}" (child_req_code, parent_req_code) VALUES (?, ?)',
                        (c_code, p_code),
                    )

            self.conn.commit()
            self.load_requirements()
            wx.MessageBox(
                f"Imported {imported_count} requirement(s). Skipped {skipped_count} duplicate(s).",
                "Import Complete",
                wx.OK | wx.ICON_INFORMATION,
            )
        except (OSError, sqlite3.Error) as e:
            self.conn.rollback()
            wx.MessageBox(f"Failed to import CSV:\n{e}", "Import Error", wx.OK | wx.ICON_ERROR)

    def _focus_search(self, event):
        if self.txt_search.IsEnabled():
            self.txt_search.SetFocus()
            self.txt_search.SelectAll()

    def _on_clear_filter(self, event):
        self.txt_search.SetValue("")
        self.choice_filter_col.SetSelection(0)
        self._refresh_grid_view()

    def _on_escape(self, event):
        if self.grid.IsCellEditControlShown():
            self.grid.HideCellEditControl()
        elif self.txt_search.GetValue():
            self._on_clear_filter(None)

    def on_close(self, event):
        if event.CanVeto() and not self._confirm_discard_changes():
            event.Veto()
            return
        if self.conn:
            self.conn.close()
        event.Skip()


if __name__ == "__main__":
    app = wx.App(False)
    db_arg = sys.argv[1] if len(sys.argv) > 1 else None
    frame = RequirementsEditor(initial_db_path=db_arg)
    frame.Show()
    app.MainLoop()
