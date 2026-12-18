"""
Grouped Toggle Dialog
=====================
Two-level "which stages should this run include?" dialog: each GROUP is a
checkable top-level row (an app/stage — run it or skip it), and clicking a
group's name expands it to reveal that group's own option toggles underneath.
Styled after SelectionDialog so multi-pick dialogs read the same everywhere.

Unlike SelectionDialog's root->items tree, the two levels here mean different
things: a parent checkbox decides whether the stage RUNS, a child checkbox
tunes HOW it runs. So parents are never tri-state, and unchecking a parent
greys its children AND shows them unticked (their state is kept, returned
regardless, and put back the moment the parent is ticked again).

That second half was added 2026-11-23. Before it, a skipped stage's options
went unclickable but stayed drawn as bright ticks - the checkbox style had no
disabled form - so the window read as "these will run and I cannot turn them
off" (reported against 922 Production Packets: "unselected it doesnt unselect
all of them. i cant deselect any of its children"). What is on screen now
matches what will happen: nothing under a skipped stage runs.

First used by the consolidated 922 Setup (Teams Setup -> Batch Repeater ->
Pallet Stamper master window). Reached from plugin worker threads via
``console.request_grouped_toggles`` / ``sdk.request_grouped_toggles``.

``groups`` is plain data so it marshals cleanly across threads::

    [{"key": "teams_setup", "label": "922 Teams Setup", "checked": True,
      "children": [{"key": "labels", "label": "Apply pallet labels",
                    "checked": True}]},
     ...]

A child spec may carry ``"disabled": True`` — the row renders greyed and can
never be checked, even while its parent is enabled (mirrors SelectionDialog's
``disabled_items``: advertise a shut-down or not-yet-built option without
letting anyone select it). Disabled children always report False in
``result_map()``. First used by the 911 Batch Repeater's retired legacy grabs.

A group spec may carry ``"exclusive": "<set name>"``: groups sharing it are
either/or - ticking one unticks the others, and if several open ticked only the
first keeps its tick (``sdk.exclusive_toggle_groups``). First used by 922
Production Packets, whose step 1 and step 2 are two separate runs of a batch.

``result_map()`` returns::

    {"teams_setup": {"enabled": True, "options": {"labels": True}}, ...}
"""

from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QFrame,
    QTreeWidget, QTreeWidgetItem,
)
from PySide6.QtCore import Qt

from techdeck.ui.dialog_front import bring_to_front
from techdeck.ui.dialogs.selection_dialog import _glyph_path


class _StageTree(QTreeWidget):
    """QTreeWidget that expands/collapses a top-level group ONLY when its NAME
    is clicked — never when its checkbox is ticked. So turning a stage on/off
    never changes what's unfolded (checkbox = run/skip; name = show options)."""

    def mouseReleaseEvent(self, event):
        pos = event.position().toPoint()
        idx = self.indexAt(pos)
        super().mouseReleaseEvent(event)   # let the base toggle the checkbox
        if not idx.isValid():
            return
        item = self.itemFromIndex(idx)
        if item is None or item.parent() is not None or item.childCount() == 0:
            return
        # Ignore the checkbox indicator + the expand arrow (left edge); only a
        # click on the label text folds/unfolds the group.
        r = self.visualRect(idx)
        if pos.x() <= r.left() + 24:
            return
        item.setExpanded(not item.isExpanded())


class GroupedToggleDialog(QDialog):
    """Tree of checkable groups with per-group option toggles."""

    _KEY_ROLE = Qt.ItemDataRole.UserRole

    def __init__(self, groups, *, parent=None,
                 window_title="Select Stages",
                 header="Select Stages to Run",
                 subtext="Click a name to show its options.",
                 run_button_text="Run Selected"):
        super().__init__(parent)

        from techdeck.core.plugin_sdk import exclusive_toggle_groups
        self._groups = [dict(g) for g in exclusive_toggle_groups(groups)]
        # {group key: either/or set name} for the groups that have one
        self._exclusive = {g["key"]: g["exclusive"] for g in self._groups
                           if g.get("exclusive")}
        self._suppress = False  # guards itemChanged while we grey children
        # {group key: {child key: bool}} - what a skipped stage's options were
        # set to before they were shown unticked; see _apply_child_enable
        self._kept: dict[str, dict[str, bool]] = {}

        self.setWindowTitle(window_title)
        self.setModal(True)
        self.setMinimumWidth(460)
        self.setMinimumHeight(420)

        from techdeck.ui.theme_manager import get_theme_manager
        self.theme = get_theme_manager().get_current_palette()
        self._check_img = _glyph_path("check", self.theme.accent_text)
        self._dash_img = _glyph_path("dash", self.theme.accent_text)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(12)

        header_lbl = QLabel(header)
        header_lbl.setStyleSheet("font-size: 18px; font-weight: 600;")
        layout.addWidget(header_lbl)

        if subtext:
            sub = QLabel(subtext)
            sub.setWordWrap(True)
            sub.setStyleSheet(
                f"color: {self.theme.text_secondary}; font-size: 12px;")
            layout.addWidget(sub)

        line = QFrame()
        line.setFrameShape(QFrame.Shape.HLine)
        line.setStyleSheet(f"color: {self.theme.divider};")
        layout.addWidget(line)

        self.tree = _StageTree()
        self.tree.setHeaderHidden(True)
        self.tree.setRootIsDecorated(True)
        self.tree.setIndentation(22)
        self.tree.setStyleSheet(self._tree_qss())
        layout.addWidget(self.tree, 1)

        self._parents: dict[str, QTreeWidgetItem] = {}
        self._children: dict[str, dict[str, QTreeWidgetItem]] = {}
        self._disabled_children: dict[str, set[str]] = {}
        for group in self._groups:
            gkey = group["key"]
            parent = QTreeWidgetItem(self.tree)
            parent.setText(0, group.get("label", gkey))
            parent.setFlags(Qt.ItemFlag.ItemIsUserCheckable
                            | Qt.ItemFlag.ItemIsEnabled)
            parent.setCheckState(
                0, Qt.CheckState.Checked if group.get("checked", True)
                else Qt.CheckState.Unchecked)
            parent.setData(0, self._KEY_ROLE, gkey)
            self._parents[gkey] = parent
            self._children[gkey] = {}
            self._disabled_children[gkey] = set()
            for child_spec in group.get("children", []):
                ckey = child_spec["key"]
                child = QTreeWidgetItem(parent)
                child.setText(0, child_spec.get("label", ckey))
                if child_spec.get("disabled"):
                    # No ItemIsEnabled → Qt renders the row (and its checkbox)
                    # greyed and ignores clicks; _apply_child_enable keeps it
                    # that way even while the parent is checked.
                    self._disabled_children[gkey].add(ckey)
                    child.setFlags(Qt.ItemFlag.ItemIsUserCheckable)
                    child.setCheckState(0, Qt.CheckState.Unchecked)
                else:
                    child.setFlags(Qt.ItemFlag.ItemIsUserCheckable
                                   | Qt.ItemFlag.ItemIsEnabled)
                    child.setCheckState(
                        0, Qt.CheckState.Checked if child_spec.get("checked", True)
                        else Qt.CheckState.Unchecked)
                child.setData(0, self._KEY_ROLE, ckey)
                self._children[gkey][ckey] = child

        # Groups start collapsed — clicking the name (handled by _StageTree)
        # reveals the options; ticking the checkbox never changes the fold.
        self.tree.itemChanged.connect(self._on_item_changed)

        button_row = QHBoxLayout()
        self.count_label = QLabel()
        self.count_label.setStyleSheet(
            f"color: {self.theme.text_secondary}; font-size: 12px;")
        button_row.addWidget(self.count_label)
        button_row.addStretch()

        cancel_btn = QPushButton("Cancel")
        cancel_btn.setMinimumHeight(34)
        cancel_btn.setMinimumWidth(100)
        cancel_btn.clicked.connect(self.reject)
        button_row.addWidget(cancel_btn)

        self.run_btn = QPushButton(run_button_text)
        self.run_btn.setMinimumHeight(34)
        self.run_btn.setMinimumWidth(140)
        self.run_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.run_btn.setStyleSheet(self._run_button_qss())
        self.run_btn.clicked.connect(self.accept)
        button_row.addWidget(self.run_btn)

        layout.addLayout(button_row)

        for gkey, parent in self._parents.items():
            self._apply_child_enable(gkey)
        self._update_count()
        # In FRONT of whatever app the user is in: a run prompts while
        # they are in Excel, and Windows will not hand a background
        # process the foreground (see ui/dialog_front.py).
        bring_to_front(self)

    # --- interaction ----------------------------------------------------------

    def _on_item_changed(self, item, column):
        if self._suppress:
            return
        if item.parent() is None:
            gkey = item.data(0, self._KEY_ROLE)
            self._apply_child_enable(gkey)
            # Either/or: ticking this stage unticks the others in its set.
            # Each untick comes back through here as an UNtick, so it stops.
            tag = self._exclusive.get(gkey)
            if tag and item.checkState(0) == Qt.CheckState.Checked:
                for other, other_tag in self._exclusive.items():
                    if other != gkey and other_tag == tag:
                        self._parents[other].setCheckState(
                            0, Qt.CheckState.Unchecked)
            # Ticking a stage on/off only greys/ungreys its options — it never
            # folds or unfolds the group (that's the name-click's job). An
            # unchecked stage therefore stays collapsed and skipped.
        self._update_count()

    def _apply_child_enable(self, gkey: str):
        """Grey a group's option rows, and show them unticked, while the group
        itself is unchecked. Their real state is kept in ``_kept`` and put
        back when the group is ticked again - options only READ back when the
        group is enabled, so nothing is lost by toggling the parent, and
        ``result_map`` reports the kept state either way."""
        parent = self._parents[gkey]
        enabled = parent.checkState(0) == Qt.CheckState.Checked
        off_limits = self._disabled_children[gkey]
        self._suppress = True
        try:
            if not enabled and gkey not in self._kept:
                self._kept[gkey] = {
                    ckey: child.checkState(0) == Qt.CheckState.Checked
                    for ckey, child in self._children[gkey].items()}
            restore = self._kept.pop(gkey, None) if enabled else None
            for ckey, child in self._children[gkey].items():
                flags = Qt.ItemFlag.ItemIsUserCheckable
                if enabled and ckey not in off_limits:
                    flags |= Qt.ItemFlag.ItemIsEnabled
                child.setFlags(flags)
                if not enabled:
                    child.setCheckState(0, Qt.CheckState.Unchecked)
                elif restore is not None and ckey not in off_limits:
                    child.setCheckState(
                        0, Qt.CheckState.Checked if restore.get(ckey)
                        else Qt.CheckState.Unchecked)
        finally:
            self._suppress = False

    def _update_count(self):
        enabled = [g for g in self._groups
                   if self._parents[g["key"]].checkState(0)
                   == Qt.CheckState.Checked]
        self.count_label.setText(f"{len(enabled)} of {len(self._groups)} selected")
        self.run_btn.setEnabled(len(enabled) > 0)

    # --- result --------------------------------------------------------------

    def result_map(self) -> dict:
        """{group_key: {"enabled": bool, "options": {child_key: bool}}}"""
        out = {}
        for group in self._groups:
            gkey = group["key"]
            out[gkey] = {
                "enabled": (self._parents[gkey].checkState(0)
                            == Qt.CheckState.Checked),
                # a skipped group's options are DRAWN unticked; what they
                # were set to is in _kept, and that is what is reported
                "options": {
                    ckey: (ckey not in self._disabled_children[gkey]
                           and (self._kept[gkey].get(ckey, False)
                                if gkey in self._kept
                                else child.checkState(0)
                                == Qt.CheckState.Checked))
                    for ckey, child in self._children[gkey].items()
                },
            }
        return out

    # --- styling (mirrors SelectionDialog) ------------------------------------

    def _tree_qss(self) -> str:
        t = self.theme
        return f"""
            QTreeWidget {{
                background-color: {t.surface};
                color: {t.card_text or t.text};
                border: 1px solid {t.border};
                border-radius: 8px;
                padding: 6px;
                outline: none;
            }}
            QTreeWidget::item {{ height: 28px; }}
            QTreeWidget::item:selected {{
                background-color: {t.tile_selected};
                color: {t.card_text or t.text};
                border-radius: 4px;
            }}
            QTreeView::indicator {{
                width: 18px; height: 18px;
                border: 1px solid {t.border_strong};
                border-radius: 4px;
                background: {t.background};
            }}
            QTreeView::indicator:unchecked:hover {{
                border: 1px solid {t.accent};
            }}
            QTreeView::indicator:disabled {{
                border: 1px solid {t.border};
                background: {t.surface};
            }}
            QTreeWidget::item:disabled {{ color: {t.text_secondary}; }}
            QTreeView::indicator:checked {{
                border: 1px solid {t.accent};
                background: {t.accent};
                image: url("{self._check_img}");
            }}
            QTreeView::indicator:indeterminate {{
                border: 1px solid {t.accent};
                background: {t.accent};
                image: url("{self._dash_img}");
            }}
        """

    def _run_button_qss(self) -> str:
        t = self.theme
        return f"""
            QPushButton {{
                background-color: {t.accent_two};
                color: {t.accent_two_text};
                border: none;
                border-radius: 6px;
                font-weight: 600;
            }}
            QPushButton:hover {{ background-color: {t.accent_two_hover}; }}
            QPushButton:pressed {{ background-color: {t.accent_two_pressed}; }}
            QPushButton:disabled {{
                background-color: {t.border};
                color: {t.text_secondary};
            }}
        """
