"""wxPython graphical user interface for babyreqs."""

from __future__ import annotations

from .dialogs import (
    AboutDialog,
    DocumentationDialog,
    MultiLineTextDialog,
    RelationEditorDialog,
    SaveChangesDialog,
    TitlePageDialog,
)
from .editor import RequirementsEditor
from .renderers import (
    MarkdownGridCellRenderer,
    MultilineGridCellRenderer,
    _as_wx_colour,
    _readable_text_colour,
)
from .splash import SPLASH_DURATION_MS, show_splash

__all__ = [
    "AboutDialog",
    "DocumentationDialog",
    "MarkdownGridCellRenderer",
    "MultiLineTextDialog",
    "MultilineGridCellRenderer",
    "RelationEditorDialog",
    "RequirementsEditor",
    "SPLASH_DURATION_MS",
    "SaveChangesDialog",
    "TitlePageDialog",
    "_as_wx_colour",
    "_readable_text_colour",
    "show_splash",
]
