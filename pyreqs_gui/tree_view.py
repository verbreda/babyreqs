"""wxPython view helpers for the requirement hierarchy tree."""

from __future__ import annotations

import wx


class RequirementsTreeView:
    """Owns the ``wx.TreeCtrl`` and its low-level navigation helpers."""

    def __init__(self, owner, parent):
        self.owner = owner
        self.tree = wx.TreeCtrl(
            parent,
            style=wx.TR_DEFAULT_STYLE | wx.TR_HIDE_ROOT | wx.TR_FULL_ROW_HIGHLIGHT,
        )
        self.tree.AddRoot("All Requirements")
        self.tree.Bind(wx.EVT_TREE_SEL_CHANGED, owner._on_tree_sel_changed)
        self.tree.Bind(wx.EVT_TREE_ITEM_ACTIVATED, owner._on_tree_item_activated)
        self.tree.Bind(wx.EVT_TREE_ITEM_MENU, owner._on_tree_right_click)

    def iter_items(self):
        """Yield all real (non-root) items currently in the tree."""

        root = self.tree.GetRootItem()
        if not root.IsOk():
            return
        stack = []
        item, cookie = self.tree.GetFirstChild(root)
        while item.IsOk():
            stack.append(item)
            item, cookie = self.tree.GetNextChild(root, cookie)
        while stack:
            item = stack.pop()
            yield item
            child, child_cookie = self.tree.GetFirstChild(item)
            while child.IsOk():
                stack.append(child)
                child, child_cookie = self.tree.GetNextChild(item, child_cookie)

    def reveal(self, item) -> None:
        """Expand ancestors, scroll to and select a tree item."""

        root = self.tree.GetRootItem()
        parent = self.tree.GetItemParent(item)
        while parent.IsOk() and parent != root:
            if not self.tree.IsExpanded(parent):
                self.tree.Expand(parent)
            parent = self.tree.GetItemParent(parent)
        self.tree.EnsureVisible(item)
        self.tree.SelectItem(item)

    def select_data_index(self, data_idx, data_to_tree_items) -> None:
        for item in data_to_tree_items.get(data_idx, []):
            if item.IsOk():
                self.reveal(item)
                break

    def expand_all(self) -> None:
        for item in self.iter_items():
            if item.IsOk():
                self.tree.Expand(item)

    def collapse_all(self) -> None:
        for item in reversed(list(self.iter_items())):
            if item.IsOk() and self.tree.GetChildrenCount(item) > 0:
                self.tree.Collapse(item)
