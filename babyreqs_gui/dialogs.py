"""Modal dialogs used by the babyreqs editor."""

from __future__ import annotations

import platform

import wx
import wx.html

from babyreqs_core import APP_NAME, DESCRIPTION, VERSION, DOCUMENTATION, render_markdown_html

from .resources import load_bitmap, load_icon


class DocumentationDialog(wx.Dialog):
    def __init__(self, parent):
        super().__init__(
            parent,
            title="babyreqs Documentation",
            size=(860, 680),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
        )
        panel = wx.Panel(self)
        sizer = wx.BoxSizer(wx.VERTICAL)

        logo = load_bitmap("babyreqs-logo.png", 96)
        if logo.IsOk():
            sizer.Add(
                wx.StaticBitmap(panel, bitmap=logo),
                0,
                wx.ALIGN_CENTRE_HORIZONTAL | wx.TOP,
                12,
            )

        self.html_ctrl = wx.html.HtmlWindow(panel, style=wx.html.HW_SCROLLBAR_AUTO)
        self.html_ctrl.SetBorders(12)
        self.html_ctrl.SetPage(render_markdown_html(DOCUMENTATION))
        self.html_ctrl.Bind(wx.html.EVT_HTML_LINK_CLICKED, self._on_link_clicked)
        sizer.Add(self.html_ctrl, 1, wx.EXPAND | wx.ALL, 10)
        panel.SetSizer(sizer)

        outer_sizer = wx.BoxSizer(wx.VERTICAL)
        outer_sizer.Add(panel, 1, wx.EXPAND)
        button_sizer = self.CreateButtonSizer(wx.CLOSE)
        if button_sizer:
            outer_sizer.Add(button_sizer, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)
        self.SetSizer(outer_sizer)

        self.Bind(wx.EVT_BUTTON, self._on_close, id=wx.ID_CLOSE)
        self.Bind(wx.EVT_CLOSE, self._on_close)
        self.SetEscapeId(wx.ID_CLOSE)
        icon = load_icon()
        if icon.IsOk():
            self.SetIcon(icon)
        self.CentreOnParent()

    def _on_link_clicked(self, event):
        href = event.GetLinkInfo().GetHref()
        if href and wx.LaunchDefaultBrowser(href):
            return
        wx.MessageBox(f"Could not open link:\n{href}", "Link Error", wx.OK | wx.ICON_ERROR)

    def _on_close(self, event):
        # Unbind all event handlers before closing
        self.Unbind(wx.EVT_CLOSE)
        self.Unbind(wx.EVT_BUTTON, id=wx.ID_CLOSE)
        # ... rest of close logic
        if self.IsModal():
            self.EndModal(wx.ID_CLOSE)
        else:
            self.Destroy()


class AboutDialog(wx.Dialog):
    """Show application name, release version and runtime details."""

    def __init__(self, parent):
        super().__init__(
            parent,
            title=f"About {APP_NAME}",
            size=(460, 420),
            style=wx.DEFAULT_DIALOG_STYLE,
        )
        panel = wx.Panel(self)
        sizer = wx.BoxSizer(wx.VERTICAL)

        logo = load_bitmap("babyreqs-icon.png", 96)
        if logo.IsOk():
            sizer.Add(
                wx.StaticBitmap(panel, bitmap=logo),
                0,
                wx.ALIGN_CENTRE_HORIZONTAL | wx.TOP,
                16,
            )

        title = wx.StaticText(panel, label=APP_NAME)
        title_font = title.GetFont()
        title_font.SetPointSize(title_font.GetPointSize() + 8)
        title_font.MakeBold()
        title.SetFont(title_font)
        sizer.Add(title, 0, wx.ALIGN_CENTRE_HORIZONTAL | wx.TOP, 10)

        version = wx.StaticText(panel, label=f"Version {VERSION}")
        version_font = version.GetFont()
        version_font.MakeBold()
        version.SetFont(version_font)
        sizer.Add(version, 0, wx.ALIGN_CENTRE_HORIZONTAL | wx.TOP, 4)

        description = wx.StaticText(
            panel,
            label=DESCRIPTION,
            style=wx.ALIGN_CENTRE_HORIZONTAL,
        )
        description.Wrap(400)
        sizer.Add(
            description,
            0,
            wx.ALIGN_CENTRE_HORIZONTAL | wx.LEFT | wx.RIGHT | wx.TOP,
            12,
        )

        sizer.Add(wx.StaticLine(panel), 0, wx.EXPAND | wx.LEFT | wx.RIGHT, 18)

        details = wx.StaticText(
            panel,
            label=(
                f"Python {platform.python_version()}\n"
                f"wxPython {wx.version()}\n"
                "License: MIT"
            ),
        )
        details.SetForegroundColour(
            wx.SystemSettings.GetColour(wx.SYS_COLOUR_GRAYTEXT)
        )
        sizer.Add(details, 0, wx.LEFT | wx.RIGHT | wx.TOP, 18)
        sizer.AddStretchSpacer()

        panel.SetSizer(sizer)

        outer_sizer = wx.BoxSizer(wx.VERTICAL)
        outer_sizer.Add(panel, 1, wx.EXPAND)
        button_sizer = self.CreateButtonSizer(wx.OK)
        if button_sizer:
            outer_sizer.Add(button_sizer, 0, wx.EXPAND | wx.ALL, 10)
        self.SetSizer(outer_sizer)

        icon = load_icon()
        if icon.IsOk():
            self.SetIcon(icon)
        self.CentreOnParent()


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

        hint = wx.StaticText(
            panel,
            label=(
                "Tip: Markdown supported (bold, lists, tables, $math$, ```plantuml blocks). "
                "Ctrl+Enter to apply."
            ),
        )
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
        req_id: str,
        req_title: str,
        mode: str,
        candidates: list[tuple[str, str]],
        selected_codes: set[str],
    ):
        role_label = "Parent" if mode == "parents" else "Child"
        super().__init__(
            parent,
            title=f"Edit {role_label} Requirements for {req_id}",
            size=(540, 420),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
        )
        self.candidates = candidates  # list of (req_id, title)
        panel = wx.Panel(self)
        sizer = wx.BoxSizer(wx.VERTICAL)

        header = wx.StaticText(
            panel,
            label=f"{req_id}: {req_title or '(Untitled)'}\nSelect {role_label.lower()} requirements:",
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


class SaveChangesDialog(wx.Dialog):
    """Preview the staged diff and choose a commit message."""

    def __init__(self, parent, diff: str, warnings: list[str], default_message: str):
        super().__init__(
            parent,
            title="Save and Commit Requirements",
            size=(820, 620),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
        )
        panel = wx.Panel(self)
        sizer = wx.BoxSizer(wx.VERTICAL)

        sizer.Add(wx.StaticText(panel, label="Commit message:"), 0, wx.ALL, 6)
        self.txt_message = wx.TextCtrl(panel, value=default_message)
        sizer.Add(self.txt_message, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 6)

        if warnings:
            warning_text = "Notes:\n" + "\n".join(f"  - {item}" for item in warnings)
            warning = wx.StaticText(panel, label=warning_text)
            warning.SetForegroundColour(wx.Colour(140, 29, 24))
            sizer.Add(warning, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 6)

        sizer.Add(wx.StaticText(panel, label="Changes to be committed:"), 0, wx.LEFT | wx.RIGHT, 6)
        self.txt_diff = wx.TextCtrl(
            panel,
            value=diff or "(no changes)",
            style=wx.TE_MULTILINE | wx.TE_READONLY | wx.TE_RICH2 | wx.HSCROLL,
        )
        font = wx.Font(9, wx.FONTFAMILY_TELETYPE, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_NORMAL)
        self.txt_diff.SetFont(font)
        sizer.Add(self.txt_diff, 1, wx.EXPAND | wx.ALL, 6)

        panel.SetSizer(sizer)
        outer = wx.BoxSizer(wx.VERTICAL)
        outer.Add(panel, 1, wx.EXPAND)
        buttons = self.CreateButtonSizer(wx.OK | wx.CANCEL)
        if buttons:
            outer.Add(buttons, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)
        self.SetSizer(outer)
        self.txt_message.SetFocus()
        self.txt_message.SelectAll()
        self.CentreOnParent()

    def get_message(self) -> str:
        return self.txt_message.GetValue().strip()


class TitlePageDialog(wx.Dialog):
    """Edit the title and fields printed on the PDF title page."""

    def __init__(
        self,
        parent,
        title: str,
        subtitle: str,
        fields: list[tuple[str, str]],
    ):
        super().__init__(
            parent,
            title="Edit Title Page",
            size=(660, 540),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
        )
        panel = wx.Panel(self)
        sizer = wx.BoxSizer(wx.VERTICAL)

        heading = wx.FlexGridSizer(cols=2, hgap=8, vgap=6)
        heading.AddGrowableCol(1, 1)
        heading.Add(
            wx.StaticText(panel, label="Title:"),
            0,
            wx.ALIGN_CENTER_VERTICAL,
        )
        self.txt_title = wx.TextCtrl(panel, value=title)
        heading.Add(self.txt_title, 1, wx.EXPAND)
        heading.Add(
            wx.StaticText(panel, label="Subtitle:"),
            0,
            wx.ALIGN_CENTER_VERTICAL,
        )
        self.txt_subtitle = wx.TextCtrl(panel, value=subtitle)
        heading.Add(self.txt_subtitle, 1, wx.EXPAND)
        sizer.Add(heading, 0, wx.EXPAND | wx.ALL, 10)

        sizer.Add(
            wx.StaticText(panel, label="Additional fields:"),
            0,
            wx.LEFT | wx.RIGHT | wx.TOP,
            10,
        )

        self.grid = wx.grid.Grid(panel)
        row_count = max(len(fields), 1)
        self.grid.CreateGrid(row_count, 2)
        self.grid.SetColLabelValue(0, "Field")
        self.grid.SetColLabelValue(1, "Value")
        self.grid.SetColSize(0, 190)
        self.grid.SetColSize(1, 410)
        self.grid.SetRowLabelSize(0)
        for row, (label, value) in enumerate(fields):
            self.grid.SetCellValue(row, 0, label)
            self.grid.SetCellValue(row, 1, value)
        sizer.Add(self.grid, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 10)

        field_buttons = wx.BoxSizer(wx.HORIZONTAL)
        self.btn_add_field = wx.Button(panel, label="Add Field")
        self.btn_remove_field = wx.Button(panel, label="Remove Field")
        field_buttons.Add(self.btn_add_field, 0, wx.RIGHT, 6)
        field_buttons.Add(self.btn_remove_field, 0)
        sizer.Add(field_buttons, 0, wx.ALL, 10)

        hint = wx.StaticText(
            panel,
            label=(
                "Saved to title.yaml and committed. Use File > Generate PDF "
                "Document... to see the result."
            ),
        )
        hint.SetForegroundColour(wx.Colour(90, 90, 90))
        sizer.Add(hint, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)

        panel.SetSizer(sizer)

        outer = wx.BoxSizer(wx.VERTICAL)
        outer.Add(panel, 1, wx.EXPAND)
        buttons = self.CreateButtonSizer(wx.OK | wx.CANCEL)
        if buttons:
            outer.Add(buttons, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)
        self.SetSizer(outer)

        self.Bind(wx.EVT_BUTTON, self._on_add_field, self.btn_add_field)
        self.Bind(wx.EVT_BUTTON, self._on_remove_field, self.btn_remove_field)
        self.Bind(wx.EVT_BUTTON, self._on_ok, id=wx.ID_OK)

        self.CentreOnParent()
        self.txt_title.SetFocus()

    def _on_add_field(self, event):
        row = self.grid.GetNumberRows()
        self.grid.AppendRows(1)
        self.grid.SetGridCursor(row, 0)
        self.grid.MakeCellVisible(row, 0)
        self.grid.SetFocus()
        self.grid.EnableCellEditControl()

    def _on_remove_field(self, event):
        row = self.grid.GetGridCursorRow()
        if row < 0:
            row = self.grid.GetNumberRows() - 1
        if row < 0:
            return
        if self.grid.GetNumberRows() > 1:
            self.grid.DeleteRows(row)
        else:
            self.grid.SetCellValue(row, 0, "")
            self.grid.SetCellValue(row, 1, "")

    def _validation_error(self) -> str:
        seen: set[str] = set()
        for row in range(self.grid.GetNumberRows()):
            label = self.grid.GetCellValue(row, 0).strip()
            value = self.grid.GetCellValue(row, 1).strip()
            if not label:
                if value:
                    return f"Field {row + 1} has a value but no name."
                continue
            key = label.lower()
            if key in seen:
                return f"Duplicate field name: {label}."
            seen.add(key)
        return ""

    def get_metadata(self) -> dict:
        metadata: dict = {}
        title = self.txt_title.GetValue().strip()
        subtitle = self.txt_subtitle.GetValue().strip()
        if title:
            metadata["title"] = title
        if subtitle:
            metadata["subtitle"] = subtitle
        fields: dict[str, str] = {}
        for row in range(self.grid.GetNumberRows()):
            label = self.grid.GetCellValue(row, 0).strip()
            value = self.grid.GetCellValue(row, 1).strip()
            if label and value:
                fields[label] = value
        if fields:
            metadata["fields"] = fields
        return metadata

    def _on_ok(self, event):
        if self.grid.IsCellEditControlShown():
            self.grid.SaveEditControlValue()
            self.grid.HideCellEditControl()
        error = self._validation_error()
        if error:
            wx.MessageBox(error, "Title Page", wx.OK | wx.ICON_WARNING)
            return
        self.EndModal(wx.ID_OK)


