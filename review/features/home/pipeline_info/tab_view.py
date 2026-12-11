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

import json
from pathlib import Path

from PySide6.QtCore import QEvent, QObject
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QHBoxLayout, QLabel, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)
from ui import theme as _theme
from ui.text_roles import NOT_RECORDED, UNSET_INK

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


def _raw_pipeline_info(ctx) -> dict:
    """Best-effort read of the full pipeline_info.json from the loaded folder,
    falling back to the curated dict the loader already parsed."""
    ds = getattr(ctx.state, "dataset", None)
    data_dir = getattr(ds, "data_dir", None) if ds is not None else None
    if data_dir is not None:
        for cand in (Path(data_dir) / "pipeline_info.json",
                     Path(data_dir).parent / "pipeline_info.json"):
            try:
                if cand.exists():
                    data = json.loads(cand.read_text())
                    if isinstance(data, dict):
                        return data
            except (OSError, json.JSONDecodeError):
                pass
    return dict(getattr(ds, "pipeline_info", {}) or {}) if ds is not None else {}


def _acquisition_record(ctx) -> dict | None:
    """The dataset's acquisition record (the Z import's ``z_import`` and ``z_planes`` live in its timepoints), or ``None``."""
    data_dir = getattr(getattr(ctx.state, "dataset", None), "data_dir", None)
    if not data_dir:
        return None
    from review.domain.acquisition_time import read_acquisition_record
    return read_acquisition_record(data_dir)[0]


def _grid_blocks(ctx):
    """Each timepoint block of the run's nanowell grid records (``nanowells/<well>_grid.json``), one file at a time so a
    reader that stops at the first match reads one file. Nothing when the folder or a file is absent or unreadable."""
    data_dir = getattr(getattr(ctx.state, "dataset", None), "data_dir", None)
    if not data_dir:
        return
    from review.domain.viewer_state import resolve_pipeline_info_path
    folder = resolve_pipeline_info_path(Path(data_dir)).parent / "nanowells"
    for path in sorted(folder.glob("*_grid.json")):
        try:
            blocks = json.loads(path.read_text(encoding="utf-8")).get("timepoints")
        except (OSError, ValueError, AttributeError):
            continue          # an unreadable record is the Nanowells page's to report; this row is simply absent
        if isinstance(blocks, dict):
            yield from blocks.values()


# A value the run's record does not hold says so in the design language's words for it, ``not recorded``, in the
# disabled ink: a dash read as a value of its own, and a pair of unset bounds printed the literal "None, None".
# Not "not set" (#1385 review row F11e): nobody was asked for these; the pipeline did not write them.


def _fmt(value) -> str:
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, (list, tuple)):
        shown = [v for v in value if v is not None and str(v) != ""]
        if not shown:
            return NOT_RECORDED
        return ", ".join(NOT_RECORDED if v is None else str(v) for v in value)
    if isinstance(value, dict):
        return ", ".join(f"{k}={v}" for k, v in value.items()) if value else NOT_RECORDED
    s = str(value)
    return s if s not in ("", "None") else NOT_RECORDED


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
        info = _raw_pipeline_info(ctx)
        if not info:
            QTreeWidgetItem(tree, ["(no dataset loaded)",
                                   "open a results folder to see its run parameters"])
            return
        qc = dict(info.get("qc_options", {}) or {})

        def section(name: str, rows: list[tuple[str, object]], *, expand=True):
            node = QTreeWidgetItem(tree, [name, ""])
            f = node.font(0); f.setBold(True); node.setFont(0, f)
            for k, v in rows:
                _value_row(node, k, v)
            node.setExpanded(expand)
            return node

        acquisition_rows = [
            ("Schema version", info.get("schema_version")),
            ("Filename schema", info.get("schema") or info.get("schema_fields")),
            ("Separator", info.get("separator")),
        ]
        # The Z rows join Acquisition (§6.3 names them "Pipeline info rows", not a section of their own).
        from review.domain.z_view import pipeline_info_z_rows
        z_block = info.get("z")
        handling = z_block.get("handling") if isinstance(z_block, dict) else None
        dataset = getattr(ctx.state, "dataset", None)
        acquisition_rows.extend(pipeline_info_z_rows(
            z_block, _acquisition_record(ctx), _grid_blocks(ctx) if handling else None,
            wells=dict(getattr(dataset, "well_paths", None) or {})))
        section("Acquisition", acquisition_rows)
        section("Channels", [
            ("Nuclear", info.get("nuclear_token")),
            ("Fluorescent", info.get("fluor_tokens")),
            ("smFISH", info.get("smfish_tokens")),
            ("Phase", info.get("phase_token")),
            ("Cytoplasm", info.get("cytoplasm_token")),
        ])
        section("Segmentation", [
            ("Method", info.get("segmentation_method")),
            ("Min nucleus area (px)", info.get("min_nucleus_area_px")),
        ])
        # Quality Control — the run's receipt. The background method goes first
        # and is emphasised because it's the usual point of confusion.
        bg_node = section("Background and quality control", [
            ("Background method", qc.get("background", "top_hat")),
            ("Flat-field", qc.get("flatfield", "none")),
            ("Background well", qc.get("background_well")),
            # ``qc_options`` is written by ``process_microscopy`` with
            # *un-prefixed* names (``remove_debris``, ``min_area``, …); the
            # ``qc_`` prefix belongs to the CLI flags they come from, not to
            # the sidecar. Reading the prefixed names meant these three rows of
            # the run receipt showed "—" and the literal "None, None" for every
            # run ever made.
            ("Remove debris", qc.get("remove_debris")),
            ("Min/Max area (px)", [qc.get("min_area"), qc.get("max_area")]),
            ("Min solidity", qc.get("min_solidity")),
        ])
        # bold the background-method row so it reads as the headline fact
        bg_row = bg_node.child(0)
        if bg_row is not None:
            for col in (0, 1):
                f = bg_row.font(col); f.setBold(True); bg_row.setFont(col, f)
        section("Shape features", [
            ("Measured", info.get("shape_features")),
        ])
        if info.get("execution_options"):
            section("Execution", list(dict(info["execution_options"]).items()),
                    expand=False)
        section("Dataset", [
            ("Timepoints", len(info.get("available_timepoints", []) or [])),
            ("FOVs", len(info.get("available_fovs", []) or [])),
        ], expand=False)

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
