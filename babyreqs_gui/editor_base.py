"""Main window construction, menus, toolbar and shared context menus."""

from __future__ import annotations

import os
from collections import OrderedDict

import wx

from babyreqs_core import APP_NAME, STATUS_CHOICES, RequirementSet, Status, as_requirement

from .constants import APP_TITLE, HIERARCHY_FILTERS
from .grid_view import RequirementsGridView
from .models import RequirementTableModel, RequirementTreeModel
from .resources import load_icon
from .tree_view import RequirementsTreeView


class EditorBaseMixin:
    def __init__(self, initial_repo_path: str | None = None):
        super().__init__(None, title=APP_TITLE, size=(1160, 620))

        icon = load_icon()
        if icon.IsOk():
            self.SetIcon(icon)

        self.repo_path: str | None = None
        self.repository = None

        # The aggregate owns the rows and relationships.  ``rows`` and
        # ``parent_links`` below expose the historical attributes as views onto
        # it so existing command code keeps working.
        self.document = RequirementSet()
        self.table_model = RequirementTableModel(self.document)
        self.tree_model = RequirementTreeModel(self.document)

        # Files that look like requirements but could not be loaded.  They are
        # preserved verbatim on save (see ``RequirementSet.protected_files``).
        self.filtered_indices: list[int] = []

        # Tree view state. A requirement can appear more than once when it has
        # multiple parents, so both directions are tracked.
        self.tree_item_to_data: dict[wx.TreeItemId, int] = {}
        self.data_to_tree_items: dict[int, list[wx.TreeItemId]] = {}
        self._suppress_tree_event: bool = False
        self._syncing_selection: bool = False
        self._tree_has_been_populated: bool = False
        self.tree_visible: bool = True
        self.tree_sash_pos: int = self.TREE_SASH_WIDTH
        # Status visibility filters used by the toolbar toggle buttons.
        self.status_visible: dict[str, bool] = {
            status: status not in ("Deleted", "Deferred")
            for status in STATUS_CHOICES
        }
        self.status_toggle_buttons: dict[str, wx.ToggleButton] = {}
        # Hierarchy filters used by the toolbar toggle buttons. Both off shows
        # every requirement; selecting Roots and/or Leaves narrows the view.
        self.hierarchy_visible: dict[str, bool] = {
            name: False for name in HIERARCHY_FILTERS
        }
        self.hierarchy_toggle_buttons: dict[str, wx.ToggleButton] = {}
        self.toolbar_action_ids: list[int] = []

        self.db_columns: list[str] = list(self.BASE_COLUMNS)
        self.display_columns: list[str] = list(self.BASE_COLUMNS) + list(self.VIRTUAL_COLUMNS)

        self.sort_col_idx: int | None = None
        self.sort_ascending: bool = True
        self.dirty: bool = False
        self._suppress_cell_event: bool = False
        # Refreshes requested while a cell editor is open are deferred until the
        # editor closes; repainting or rebuilding the grid mid-edit closes the
        # editor (and its drop-down) out from under the user.
        self._pending_cell_refresh: tuple[int, str] | None = None
        self._pending_column_layout: bool = False
        self._pending_column_force: bool = False
        self._pending_flush_scheduled: bool = False
        # Width used for the last column reflow.  Size events also fire when
        # scrollbars or in-place editors appear; only real width changes should
        # recalculate column widths.
        self._last_grid_width: int | None = None
        self._md_cell_cache: OrderedDict[tuple[str, int, int, bool, bool], wx.Bitmap] = OrderedDict()

        self._init_ui()
        self._bind_shortcuts()
        self.Bind(wx.EVT_CLOSE, self.on_close)
        # Light theme only.
        self.Centre()

        if initial_repo_path:
            wx.CallAfter(self._open_repo, initial_repo_path)

    # -- aggregate-backed compatibility attributes ---------------------
    @property
    def rows(self):
        return self.document.requirements

    @rows.setter
    def rows(self, value):
        self.document.requirements = [as_requirement(row) for row in value]

    @property
    def parent_links(self) -> set[tuple[str, str]]:
        return self.document.parent_links

    @parent_links.setter
    def parent_links(self, value) -> None:
        self.document.parent_links = set(value)

    @property
    def protected_files(self) -> set[str]:
        return self.document.protected_files

    @protected_files.setter
    def protected_files(self, value) -> None:
        self.document.protected_files = set(value)

    @property
    def custom_columns(self) -> list[str]:
        return self.document.custom_columns

    @custom_columns.setter
    def custom_columns(self, value) -> None:
        self.document.custom_columns = list(value)

    def _init_ui(self):
        panel = wx.Panel(self)
        main_sizer = wx.BoxSizer(wx.VERTICAL)

        self._build_menu_bar()
        self._build_toolbar()

        # Split view: requirement hierarchy tree on the left, grid on the right.
        self.splitter = wx.SplitterWindow(panel, style=wx.SP_LIVE_UPDATE)
        self.tree_panel = wx.Panel(self.splitter)
        self.grid_panel = wx.Panel(self.splitter)

        tree_sizer = wx.BoxSizer(wx.VERTICAL)
        tree_header = wx.StaticText(self.tree_panel, label="Requirement Hierarchy")
        tree_header.SetFont(
            wx.Font(10, wx.FONTFAMILY_DEFAULT, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_BOLD)
        )
        tree_sizer.Add(tree_header, 0, wx.ALL, 8)

        self.tree_view = RequirementsTreeView(self, self.tree_panel)
        self.tree = self.tree_view.tree
        tree_sizer.Add(self.tree, 1, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)

        self.tree_panel.SetSizer(tree_sizer)

        grid_sizer = wx.BoxSizer(wx.VERTICAL)
        self.grid_view = RequirementsGridView(self, self.grid_panel, self.table_model)
        self.grid = self.grid_view.grid
        grid_sizer.Add(self.grid, 1, wx.EXPAND)
        self.grid_panel.SetSizer(grid_sizer)

        self.splitter.SplitVertically(self.tree_panel, self.grid_panel, self.TREE_SASH_WIDTH)
        self.splitter.SetMinimumPaneSize(240)
        self.splitter.SetSashGravity(0.0)
        self.splitter.Bind(wx.EVT_SPLITTER_SASH_POS_CHANGED, self._on_tree_sash_changed)
        main_sizer.Add(self.splitter, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 10)

        panel.SetSizer(main_sizer)

        # Two-pane Summary Status Bar
        self.CreateStatusBar(2)
        self.SetStatusWidths([180, -1])
        self.SetStatusText("No repository loaded", 0)

        self._set_controls_enabled(False)

    def _build_menu_bar(self):
        menu_bar = wx.MenuBar()
        self.id_show_in_grid = wx.NewIdRef()

        file_menu = wx.Menu()
        self.mi_open = file_menu.Append(wx.ID_ANY, "Open Repository...\tCtrl+O")
        self.mi_new_empty = file_menu.Append(wx.ID_ANY, "Create New Repository...\tCtrl+N")
        self.mi_create_sample = file_menu.Append(wx.ID_ANY, "Create Demo Requirements Repository...")
        file_menu.AppendSeparator()
        self.mi_import_csv = file_menu.Append(wx.ID_ANY, "Import CSV...\tCtrl+I")
        self.mi_export_csv = file_menu.Append(wx.ID_ANY, "Export CSV...\tCtrl+Shift+E")
        self.mi_generate_pdf = file_menu.Append(wx.ID_ANY, "Generate PDF Document...")
        self.mi_edit_title_page = file_menu.Append(wx.ID_ANY, "Edit Title Page...")
        file_menu.AppendSeparator()
        self.mi_save = file_menu.Append(wx.ID_ANY, "Save and Commit\tCtrl+S")
        file_menu.AppendSeparator()
        self.mi_exit = file_menu.Append(wx.ID_EXIT, "Exit\tCtrl+Q")
        menu_bar.Append(file_menu, "&File")

        edit_menu = wx.Menu()
        self.mi_add_row = edit_menu.Append(wx.ID_ANY, "Add Row\tInsert")
        self.mi_dup_row = edit_menu.Append(wx.ID_ANY, "Duplicate Row\tCtrl+Shift+D")
        self.mi_delete_row = edit_menu.Append(wx.ID_ANY, "Delete Selected\tCtrl+D")
        edit_menu.AppendSeparator()
        self.mi_edit_text = edit_menu.Append(wx.ID_ANY, "Edit Text...\tCtrl+E")
        self.mi_edit_parents = edit_menu.Append(wx.ID_ANY, "Edit Parents...\tCtrl+P")
        self.mi_edit_children = edit_menu.Append(wx.ID_ANY, "Edit Children...\tCtrl+Shift+P")
        edit_menu.AppendSeparator()
        self.mi_add_column = edit_menu.Append(wx.ID_ANY, "Add Custom Column...")
        self.mi_remove_column = edit_menu.Append(wx.ID_ANY, "Remove Custom Column...")
        edit_menu.AppendSeparator()
        self.mi_reload = edit_menu.Append(wx.ID_ANY, "Discard / Reload\tCtrl+R")
        menu_bar.Append(edit_menu, "&Edit")

        view_menu = wx.Menu()
        self.mi_toggle_tree = view_menu.Append(
            wx.ID_ANY, "Show Tree\tCtrl+T", kind=wx.ITEM_CHECK
        )
        self.mi_expand_tree = view_menu.Append(wx.ID_ANY, "Expand Tree")
        self.mi_collapse_tree = view_menu.Append(wx.ID_ANY, "Collapse Tree")
        menu_bar.Append(view_menu, "&View")

        help_menu = wx.Menu()
        self.mi_documentation = help_menu.Append(wx.ID_ANY, "Documentation...\tF1")
        self.mi_plantuml_status = help_menu.Append(wx.ID_ANY, "PlantUML Renderer Status...")
        help_menu.AppendSeparator()
        self.mi_about = help_menu.Append(wx.ID_ABOUT, f"About {APP_NAME}...")
        menu_bar.Append(help_menu, "&Help")

        self.SetMenuBar(menu_bar)
        self.mi_toggle_tree.Check(self.tree_visible)

        bindings = (
            (self.mi_open, self.on_open_repository),
            (self.mi_new_empty, self.on_create_empty_repository),
            (self.mi_create_sample, self.on_create_sample_repository),
            (self.mi_import_csv, self.on_import_csv),
            (self.mi_export_csv, self.on_export_csv),
            (self.mi_generate_pdf, self.on_generate_pdf),
            (self.mi_edit_title_page, self.on_edit_title_page),
            (self.mi_save, self.on_save_changes),
            (self.mi_add_row, self.on_add_row),
            (self.mi_dup_row, self.on_duplicate_row),
            (self.mi_delete_row, self.on_delete_row),
            (self.mi_edit_text, self.on_edit_text),
            (self.mi_add_column, self.on_add_custom_column),
            (self.mi_remove_column, self.on_remove_custom_column),
            (self.mi_reload, self.on_reload),
            (self.mi_toggle_tree, self.on_toggle_tree),
            (self.mi_expand_tree, self.on_expand_tree),
            (self.mi_collapse_tree, self.on_collapse_tree),
            (self.mi_documentation, self.on_show_documentation),
            (self.mi_plantuml_status, self.on_plantuml_status),
            (self.mi_about, self.on_show_about),
            (self.mi_exit, self.on_exit),
        )
        for item, handler in bindings:
            self.Bind(wx.EVT_MENU, handler, id=item.GetId())
        self.Bind(
            wx.EVT_MENU,
            lambda evt: self.on_edit_relations("parents"),
            id=self.mi_edit_parents.GetId(),
        )
        self.Bind(
            wx.EVT_MENU,
            lambda evt: self.on_edit_relations("children"),
            id=self.mi_edit_children.GetId(),
        )
        self.Bind(wx.EVT_MENU, self._on_show_in_grid, id=self.id_show_in_grid.GetId())

        self.repo_action_menu_items = (
            self.mi_import_csv,
            self.mi_export_csv,
            self.mi_generate_pdf,
            self.mi_edit_title_page,
            self.mi_save,
            self.mi_add_row,
            self.mi_dup_row,
            self.mi_delete_row,
            self.mi_edit_text,
            self.mi_edit_parents,
            self.mi_edit_children,
            self.mi_add_column,
            self.mi_remove_column,
            self.mi_reload,
        )

    def _build_toolbar(self):
        self.toolbar = wx.ToolBar(self, style=wx.TB_HORIZONTAL | wx.TB_FLAT)
        self.toolbar.SetToolBitmapSize(wx.Size(16, 16))

        def bitmap(art_id):
            return wx.ArtProvider.GetBitmap(art_id, wx.ART_TOOLBAR, wx.Size(16, 16))

        def add_action(art_id, label, help_text, handler, requires_repo=True):
            tool = self.toolbar.AddTool(
                wx.ID_ANY, label, bitmap(art_id), shortHelp=help_text
            )
            self.Bind(wx.EVT_TOOL, handler, id=tool.GetId())
            if requires_repo:
                self.toolbar_action_ids.append(tool.GetId())
            return tool

        def add_check(art_id, label, help_text, checked):
            tool = self.toolbar.AddCheckTool(
                wx.ID_ANY, label, bitmap(art_id), shortHelp=help_text
            )
            self.toolbar.ToggleTool(tool.GetId(), bool(checked))
            return tool

        # Edit commands.
        add_action(
            wx.ART_PLUS,
            "Add Row",
            "Add a new requirement row",
            self.on_add_row,
        )
        add_action(
            wx.ART_COPY,
            "Duplicate Row",
            "Duplicate the selected requirement",
            self.on_duplicate_row,
        )
        add_action(
            wx.ART_DELETE,
            "Delete Selected",
            "Mark the selected requirement deleted",
            self.on_delete_row,
        )
        add_action(
            wx.ART_EDIT,
            "Edit Text",
            "Edit the selected requirement text",
            self.on_edit_text,
        )
        add_action(
            wx.ART_GO_TO_PARENT,
            "Edit Parents",
            "Edit the selected requirement's parents",
            lambda evt: self.on_edit_relations("parents"),
        )
        add_action(
            wx.ART_GO_DOWN,
            "Edit Children",
            "Edit the selected requirement's children",
            lambda evt: self.on_edit_relations("children"),
        )
        self.toolbar.AddSeparator()

        # View commands.
        self.tool_toggle_tree = add_check(
            wx.ART_LIST_VIEW,
            "Show Tree",
            "Show or hide the requirement tree",
            self.tree_visible,
        )
        self.Bind(wx.EVT_TOOL, self.on_toggle_tree, id=self.tool_toggle_tree.GetId())
        add_action(
            wx.ART_GO_FORWARD,
            "Expand Tree",
            "Expand all tree nodes",
            self.on_expand_tree,
            requires_repo=False,
        )
        add_action(
            wx.ART_GO_BACK,
            "Collapse Tree",
            "Collapse all tree nodes",
            self.on_collapse_tree,
            requires_repo=False,
        )

        # Status filters. Deleted and Deferred start hidden.
        self.toolbar.AddSeparator()
        status_label = wx.StaticText(self.toolbar, label="Status:")
        status_label.SetToolTip("Show or hide requirements by status")
        self.toolbar.AddControl(status_label)
        for status in STATUS_CHOICES:
            button = wx.ToggleButton(self.toolbar, label=status)
            button.SetValue(self.status_visible[status])
            button.SetToolTip(f"Show requirements with status: {status}")
            button.Bind(
                wx.EVT_TOGGLEBUTTON,
                lambda evt, name=status: self._on_status_toggle(
                    name, bool(evt.GetEventObject().GetValue())
                ),
            )
            self.toolbar.AddControl(button)
            self.status_toggle_buttons[status] = button

        # Hierarchy filters. Roots/Leaves are selectors; use either or both to
        # restrict the view to top-level and/or childless requirements.
        self.toolbar.AddSeparator()
        hierarchy_label = wx.StaticText(self.toolbar, label="Hierarchy:")
        hierarchy_label.SetToolTip("Show only roots and/or leaves")
        self.toolbar.AddControl(hierarchy_label)
        for name in HIERARCHY_FILTERS:
            button = wx.ToggleButton(self.toolbar, label=name)
            button.SetValue(self.hierarchy_visible[name])
            description = "no parents" if name == "Roots" else "no children"
            button.SetToolTip(f"Show only requirements with {description}")
            button.Bind(
                wx.EVT_TOGGLEBUTTON,
                lambda evt, kind=name: self._on_hierarchy_toggle(
                    kind, bool(evt.GetEventObject().GetValue())
                ),
            )
            self.toolbar.AddControl(button)
            self.hierarchy_toggle_buttons[name] = button

        # Filter controls sit to the right of the status toggles.
        self.toolbar.AddSeparator()
        add_action(
            wx.ART_CROSS_MARK,
            "Clear Filter",
            "Clear the current filter",
            self._on_clear_filter,
        )

        self._filter_timer = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, self._on_filter_timer, self._filter_timer)

        self.txt_search = wx.TextCtrl(self.toolbar, size=(190, -1))
        self.txt_search.SetHint("Filter requirements...")
        self.txt_search.SetToolTip("Filter requirements")
        self.txt_search.Bind(wx.EVT_TEXT, self._on_filter_changed)
        self.toolbar.AddControl(self.txt_search)

        self.choice_filter_col = wx.Choice(
            self.toolbar, choices=["All Columns"], size=(140, -1)
        )
        self.choice_filter_col.SetSelection(0)
        self.choice_filter_col.SetToolTip("Filter by column")
        self.choice_filter_col.Bind(
            wx.EVT_CHOICE, lambda evt: self._refresh_grid_view()
        )
        self.toolbar.AddControl(self.choice_filter_col)

        self.toolbar.Realize()
        self.SetToolBar(self.toolbar)

    def _bind_shortcuts(self):
        id_esc = wx.NewIdRef()
        self.Bind(wx.EVT_MENU, self._on_escape, id=id_esc)
        accel_entries = [(wx.ACCEL_NORMAL, wx.WXK_ESCAPE, id_esc)]
        if getattr(self, "mi_reload", None):
            accel_entries.append((wx.ACCEL_NORMAL, wx.WXK_F5, self.mi_reload.GetId()))
        if getattr(self, "mi_documentation", None):
            accel_entries.append((wx.ACCEL_NORMAL, wx.WXK_F1, self.mi_documentation.GetId()))
        self.SetAcceleratorTable(wx.AcceleratorTable(accel_entries))

    def _set_controls_enabled(self, enabled: bool):
        for ctrl in (self.txt_search, self.choice_filter_col):
            ctrl.Enable(enabled)
        for item in self.repo_action_menu_items:
            item.Enable(enabled)
        for tool_id in self.toolbar_action_ids:
            self.toolbar.EnableTool(tool_id, enabled)
        for button in self.status_toggle_buttons.values():
            button.Enable(enabled)
        for button in self.hierarchy_toggle_buttons.values():
            button.Enable(enabled)

    # ------------------------------------------------------------------
    # Context menus
    # ------------------------------------------------------------------

    def _show_popup_menu(self, window, position, entries):
        """entries are (command_id, label, enabled) tuples or None for a separator."""
        menu = wx.Menu()
        try:
            for entry in entries:
                if entry is None:
                    menu.AppendSeparator()
                    continue
                menu_id, label, enabled = entry
                item = wx.MenuItem(menu, menu_id, label)
                menu.Append(item)
                item.Enable(enabled)
            window.PopupMenu(menu, position)
        finally:
            menu.Destroy()

    def _show_grid_context_menu(self, position):
        enabled = self.repo_path is not None
        entries = (
            (self.mi_edit_text.GetId(), "Edit Text...", enabled),
            (self.mi_edit_parents.GetId(), "Edit Parents...", enabled),
            (self.mi_edit_children.GetId(), "Edit Children...", enabled),
            None,
            (self.mi_dup_row.GetId(), "Duplicate Row", enabled),
            (self.mi_delete_row.GetId(), "Delete Selected", enabled),
            None,
            (self.mi_save.GetId(), "Save Changes", enabled),
        )
        self._show_popup_menu(self.grid, position, entries)

    def _show_tree_context_menu(self, position):
        enabled = self.repo_path is not None
        entries = (
            (self.id_show_in_grid.GetId(), "Show in Grid", enabled),
            None,
            (self.mi_edit_text.GetId(), "Edit Text...", enabled),
            (self.mi_edit_parents.GetId(), "Edit Parents...", enabled),
            (self.mi_edit_children.GetId(), "Edit Children...", enabled),
            None,
            (self.mi_dup_row.GetId(), "Duplicate Requirement", enabled),
            (self.mi_delete_row.GetId(), "Delete Requirement", enabled),
            None,
            (self.mi_expand_tree.GetId(), "Expand Tree", True),
            (self.mi_collapse_tree.GetId(), "Collapse Tree", True),
        )
        self._show_popup_menu(self.tree, position, entries)

    def _prepare_grid_context(self, row: int, col: int) -> bool:
        if not 0 <= row < len(self.filtered_indices):
            return False
        self._syncing_selection = True
        try:
            last_col = max(self.grid.GetNumberCols() - 1, 0)
            cursor_col = col if 0 <= col <= last_col else 0
            self.grid.SelectBlock(row, 0, row, last_col, False)
            self.grid.SetGridCursor(row, cursor_col)
            self._select_tree_item(self.filtered_indices[row])
        finally:
            self._syncing_selection = False
        return True

    def _on_grid_right_click(self, event):
        if self._prepare_grid_context(event.GetRow(), event.GetCol()):
            self._show_grid_context_menu(event.GetPosition())
        else:
            event.Skip()

    def _on_grid_label_right_click(self, event):
        # Row headers get the row menu; column headers keep default behaviour.
        if self._prepare_grid_context(event.GetRow(), 0):
            self._show_grid_context_menu(event.GetPosition())
        else:
            event.Skip()

    def _on_tree_right_click(self, event):
        data_idx = self.tree_item_to_data.get(event.GetItem())
        if data_idx is not None:
            self._syncing_selection = True
            try:
                self._select_grid_row(data_idx)
            finally:
                self._syncing_selection = False
        self._show_tree_context_menu(event.GetPoint())

    def _on_show_in_grid(self, event):
        data_idx = self._get_selected_data_index()
        if data_idx is None:
            return
        self._select_grid_row(data_idx)
        self.grid.SetFocus()
        self._update_status_bar()

    def _set_dirty(self, dirty: bool):
        self.dirty = dirty
        if self.repo_path:
            star = " *" if dirty else ""
            self.SetTitle(f"{APP_TITLE} - {self.repo_path}{star}")
        else:
            self.SetTitle(APP_TITLE)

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

    def on_exit(self, event):
        # Close() raises EVT_CLOSE, which on_close() uses to prompt for
        # unsaved changes before the window is allowed to close.
        self.Close()

    def on_close(self, event):
        if event.CanVeto() and not self._confirm_discard_changes():
            event.Veto()
            return
        event.Skip()

