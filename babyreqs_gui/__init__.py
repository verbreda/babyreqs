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

__all__ = [
    "AboutDialog",
    "DocumentationDialog",
    "MarkdownGridCellRenderer",
    "MultiLineTextDialog",
    "MultilineGridCellRenderer",
    "RelationEditorDialog",
    "RequirementsEditor",
    "SaveChangesDialog",
    "TitlePageDialog",
    "_as_wx_colour",
    "_readable_text_colour",
]
