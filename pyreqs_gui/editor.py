"""Composed requirements editor window.

The window is assembled from mixins so that each source module stays small.
"""

from __future__ import annotations

import wx

from .editor_base import EditorBaseMixin
from .editor_edit import EditorEditMixin
from .editor_grid import EditorGridMixin
from .editor_repo import EditorRepoMixin
from .editor_tree import EditorTreeMixin


class RequirementsEditor(
    EditorBaseMixin,
    EditorRepoMixin,
    EditorGridMixin,
    EditorTreeMixin,
    EditorEditMixin,
    wx.Frame,
):
    BASE_COLUMNS = ["id", "title", "reference", "status", "rationale", "notes"]
    VIRTUAL_COLUMNS = ["parents", "children"]
    TREE_SASH_WIDTH = 360
