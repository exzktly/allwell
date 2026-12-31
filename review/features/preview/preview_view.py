"""Preview-tab UI helpers (Qt port).

A single-well plate-map picker (a ``widgets.WellPlateSelector`` in single-select
mode) — clicking a well loads its images; clicking the selected well clears it.
State is ``app._app_state.preview.selected_well`` (a token or ``None``).
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget
from review.core.lazy import lazy as _lazy
# Lazy so the preview picker imports without Image Browser present (keeps it deletable).
update_preview = _lazy("review.features.image_browser.review_image.display_view", "update_preview")


def build_preview_picker(win, parent: QWidget) -> None:
    """Compact single-well plate-map preview picker in the sidebar."""
    from widgets.well_plate_selector import WellPlateSelector

    layout = parent.layout()
    if layout is None:
        layout = QVBoxLayout(parent)
        parent.setLayout(layout)
    # The rail's side inset is the frame's (``app_shell_view``), kept: the plate goes to the rail's shared slot, and
    # without the inset "Selected: A01" and the instruction under it started at the rail's very edge (x = 0).
    m = layout.contentsMargins()
    layout.setContentsMargins(m.left(), 0, m.right(), 0)
    layout.setSpacing(0)

    plate = WellPlateSelector(parent)
    plate.setSingleSelectionMode(True)
    plate.setRowColumnSelectable(False)
    plate.setEnabledWells([])
    # The app-wide plate geometry (widgets/plate_geometry.py): same caps, same
    # cell scale and same centring as every other plate map in the app.
    from review.core.rail_plate import mount_rail_plate
    from widgets.plate_geometry import PLATE_ALIGNMENT, apply_plate_geometry
    apply_plate_geometry(plate, role="rail")
    mount_rail_plate(win._ctx, parent, plate, alignment=PLATE_ALIGNMENT,
                     fallback_layout=layout)
    win._sidebar_preview_plate = win._ctx.widgets.register("_sidebar_preview_plate", plate)

    def _on_plate_changed(ids) -> None:
        _preview = win._app_state.feature_slice("preview")
        if _preview is None:
            return
        tok = next((w for w in ids if w in win._app_state.dataset.well_paths), None)
        if tok == _preview.selected_well:
            return
        _preview.selected_well = tok
        win._refresh_preview_picker()
        update_preview(win, tok)
    plate.selectionChanged.connect(_on_plate_changed)

    win._preview_sel_lbl = win._ctx.widgets.register(
        "_preview_sel_lbl", QLabel("No well selected", parent))
    win._preview_sel_lbl.setProperty("textRole", "help")
    win._preview_sel_lbl.setAlignment(Qt.AlignLeft)
    layout.addWidget(win._preview_sel_lbl)

    layout.addStretch(1)

    help_lbl = QLabel("Click one well to load its images", parent)
    help_lbl.setProperty("textRole", "help")
    help_lbl.setWordWrap(True)
    layout.addWidget(help_lbl)

    win._refresh_preview_picker()


def refresh_preview_picker(ctx, **_kw) -> None:
    _preview = ctx.state.feature_slice("preview")
    if _preview is None:  # Image Browser disabled — no preview state
        return
    plate = ctx.widgets.get_or_none("_sidebar_preview_plate")
    sel = _preview.selected_well
    if plate is not None:
        well_paths = ctx.state.dataset.well_paths
        plate.setEnabledWells(list(well_paths.keys()))
        plate.setSelectedWellIds([sel] if sel and sel in well_paths else [])
    lbl = ctx.widgets.get_or_none("_preview_sel_lbl")
    if lbl is not None:
        lbl.setText(f"Selected: {sel}" if sel else "No well selected")
