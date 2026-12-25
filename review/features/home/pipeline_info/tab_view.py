"""Pipeline Info tab (Home).

Loads the dataset's ``pipeline_info.json`` and presents the run parameters in a
human-readable, organised tree — schema, channels, segmentation, the Quality-
Control block (flat-field / **background method** / debris), shape features, and
execution options. This is the run's *receipt*: in particular it shows which
``background`` method the run actually used (``qc_options.background``), so there
is no ambiguity about whether a run was top_hat or sliding_disk.

Pure view: reads the already-parsed ``app._app_state.dataset.pipeline_info`` and,
for completeness, the raw ``pipeline_info.json`` from the loaded data folder.
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QObject
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QHBoxLayout, QLabel, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)
from ui import theme as _theme
from ui.text_roles import NOT_RECORDED, UNSET_INK

from .pipeline_info_compute import QUALITY, digest, raw_pipeline_info
from .pipeline_info_compute import fmt as _fmt

#: The Parameter column never takes less than this, however narrow the page.
_PARAM_COLUMN_MIN_W = 120


class _ParameterColumnFit(QObject):
    """Keeps the Parameter column from pushing the Value column out of view.

    The column is sized to its widest key, and the raw ``pipeline_info.json``
    dump has long ones — on a phone-width page that was most of the tree, and
    the Value column, the part worth reading, sat past the right edge. The
    column takes its natural width up to half the viewport (a long key then
    wraps at its spaces, the tree's rows growing to hold it) and the Value
    column keeps the rest, at any width.
    """

    def __init__(self, tree: QTreeWidget) -> None:
        super().__init__(tree)
        self._tree = tree
        tree.viewport().installEventFilter(self)

    def fit(self) -> None:
        tree = self._tree
        tree.resizeColumnToContents(0)
        cap = max(_PARAM_COLUMN_MIN_W, tree.viewport().width() // 2)
        if tree.columnWidth(0) > cap:
            tree.setColumnWidth(0, cap)

    def eventFilter(self, obj, event) -> bool:  # Qt naming
        if event.type() == QEvent.Resize:
            self.fit()
        return False


def _value_row(parent, name: str, value) -> QTreeWidgetItem:
    """A parameter's row: its value, or :data:`NOT_RECORDED` in the ink an unrecorded value takes."""
    text = _fmt(value)
    item = QTreeWidgetItem(parent, [name, text])
    if text == NOT_RECORDED:
        item.setForeground(1, QColor(getattr(_theme.Colors, UNSET_INK)))
    return item


def build_pipeline_info_subtab(ctx, parent: QWidget) -> None:
    layout = parent.layout() or QVBoxLayout(parent)
    layout.setContentsMargins(_theme.Spacing.md, _theme.Spacing.md, _theme.Spacing.md, _theme.Spacing.md)
    layout.setSpacing(_theme.Spacing.xs)

    hdr = QHBoxLayout(); hdr.setSpacing(_theme.Spacing.sm)
    title = QLabel("Pipeline info", parent)
    title.setProperty("textRole", "sectionHeading")
    hdr.addWidget(title)
    hdr.addStretch(1)
    from widgets.icon_button import IconButton as _IconButton
    # "refresh-cw", not "download": this re-reads a file already on disk in the
    # dataset folder. A download glyph promised a fetch that never happens.
    reload_ib = _IconButton("refresh-cw", parent)
    reload_ib.setToolTip("Re-read pipeline_info.json from the data folder.")
    hdr.addWidget(reload_ib)
    layout.addLayout(hdr)

    tree = QTreeWidget(parent)
    tree.setObjectName("PipelineInfoTree")
    tree.setColumnCount(2)
    tree.setHeaderLabels(["Parameter", "Value"])
    tree.setRootIsDecorated(True)
    # The alternating row colour banded every other row white, leaving the value
    # text invisible (the rows used the palette's default light alternate while
    # the text stayed light). Drop it and pin themed colours explicitly so every
    # row is the dark panel background with high-contrast text, regardless of any
    # ambient palette.
    _c = _theme.Colors
    tree.setAlternatingRowColors(True)
    tree.header().setStretchLastSection(True)
    # A key wider than its capped column wraps rather than eliding: "Filename sche…" on a phone read as a cut word.
    tree.setWordWrap(True)
    tree.setUniformRowHeights(False)
    fitter = _ParameterColumnFit(tree)
    layout.addWidget(tree, 1)

    ctx.widgets.register("_pipeline_info_tree", tree)

    def _refresh() -> None:
        tree.clear()
        info = raw_pipeline_info(ctx)
        if not info:
            QTreeWidgetItem(tree, ["(no dataset loaded)",
                                   "open a results folder to see its run parameters"])
            return

        def section(name: str, rows: list[tuple[str, object]], *, expand=True):
            node = QTreeWidgetItem(tree, [name, ""])
            f = node.font(0); f.setBold(True); node.setFont(0, f)
            for k, v in rows:
                _value_row(node, k, v)
            node.setExpanded(expand)
            return node

        for name, rows, expand in digest(ctx, info):
            node = section(name, rows, expand=expand)
            if name == QUALITY:
                bg_row = node.child(0)
                for col in (0, 1):
                    f = bg_row.font(col); f.setBold(True); bg_row.setFont(col, f)

        # Catch-all: the curated sections above are a readable digest of the
        # common fields, but they hard-code which keys to show — so anything
        # else the pipeline wrote (cellpose/track options, smfish_thresholds,
        # cell_gating, sample_definitions, timestamps, nested qc_options keys…)
        # was simply never displayed. Render the COMPLETE pipeline_info.json
        # here so the tab is a full receipt with nothing hidden.
        def _add_node(parent: QTreeWidgetItem, key: object, value: object) -> None:
            if isinstance(value, dict):
                node = QTreeWidgetItem(parent, [str(key), f"{{{len(value)}}}"])
                for k, v in value.items():
                    _add_node(node, k, v)
            elif isinstance(value, (list, tuple)) and value and any(
                isinstance(x, (dict, list, tuple)) for x in value
            ):
                node = QTreeWidgetItem(parent, [str(key), f"[{len(value)}]"])
                for i, item in enumerate(value):
                    _add_node(node, f"[{i}]", item)
            else:
                _value_row(parent, str(key), value)

        raw_node = QTreeWidgetItem(
            tree, ["All parameters (raw pipeline_info.json)", f"{{{len(info)}}}"])
        rf = raw_node.font(0); rf.setBold(True); raw_node.setFont(0, rf)
        for k in sorted(info, key=str):
            _add_node(raw_node, k, info[k])
        raw_node.setExpanded(False)

        fitter.fit()

    reload_ib.clicked.connect(lambda _=False: _refresh())
    # Live-callback stamp (AppRuntime's sanctioned case): Home's sub-tab switch
    # invokes this to re-read pipeline_info.json when the Pipeline Info sub-tab is
    # entered. Reached via ctx.runtime.pipeline_info.refresh.
    ctx.runtime.pipeline_info.refresh = _refresh
    _refresh()
