"""The Test detection window: one well at one timepoint, with every nanowell's address drawn on the montage.

Nobody should start a plate-wide run without seeing the addresses land. The analysis is
:func:`pipeline.nanowell_preview.preview_timepoint`, run off the GUI thread through the app's one worker bridge
(:func:`core.worker_bridge.run_off_thread`) because registration and detection on a real well take a while; this
module is the window around it and the marks drawn on the montage.

What is drawn comes from :func:`site_marks`, a pure function of the result, so the colours and what is
labelled can be tested without a screen. How a mark becomes pixels — the state palette, the outline, the address
and when there is room for it — is :mod:`ui.nanowell_sites`, shared with the Array view of Review's
Nanowells page, so a nanowell checked here before a run reads the same there after it.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QFont, QImage, QPainter, QPixmap
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QHBoxLayout, QLabel, QScrollArea, QVBoxLayout, QWidget,
)

from core.worker_bridge import run_off_thread
from widgets.card import Card
from widgets.flow_layout import FlowLayout, flow_group, sync_flow_height
from ui.nanowell_sites import FUSED_COLOUR, MIN_LABEL_DIAMETER_PX, STATE_COLOURS, gray_qimage, paint_site
from util.nanowell_anchors import origin_phrase
from widgets import form_registry
from ui import buttons, dialog_chrome, theme

#: Zoom steps offered. Addresses are written only where there is room (``ui.nanowell_sites.MIN_LABEL_DIAMETER_PX``).
ZOOMS = (("Fit", 0.0), ("50 %", 0.5), ("100 %", 1.0), ("200 %", 2.0), ("400 %", 4.0))
#: The longest side the montage is drawn at; a larger zoom of a large montage would ask Qt for a pixmap it cannot make.
MAX_PIXMAP_SIDE = 12000


@dataclass(frozen=True)
class SiteMark:
    x: float                 # montage pixels
    y: float
    radius: float
    colour: str              # a key of STATE_COLOURS
    text: str                # the address, "" for an unaddressed site
    fused: bool
    count: int | None        # cells, None where there is no count


def site_marks(result) -> list[SiteMark]:
    """The marks for a preview result's sites, in montage pixels. Empty when there is no montage.

    Positions are continuous coordinates (micrometres over the pixel size): pixel i covers [i, i+1), so a site at
    the montage origin sits at 0.0, the pixmap's top-left corner, with no half-pixel offset.
    """
    if result.montage is None or not result.um_per_px:
        return []
    scale = result.um_per_px
    marks = []
    for site in result.sites:
        colour = site["state"] if site["address"] is not None else "unaddressed"
        if colour == "measured" and not getattr(result, "counted", True):
            colour = "uncounted"            # seen, but no cell was counted anywhere: not "holding cells"
        marks.append(SiteMark((site["well_x_um"] - result.origin_um[0]) / scale,
                              (site["well_y_um"] - result.origin_um[1]) / scale,
                              site["radius_um"] / scale, colour, site["address"] or "", bool(site["fused"]),
                              site["n_cells"]))
    return marks


def summary_text(result) -> str:
    """The result as the few sentences a person checks: status, origin, overlap against what is needed, state counts."""
    if result.status != "ok" and not result.sites:
        return f"{result.status}: {result.reason}" if result.reason else result.status
    diameter = "" if result.diameter_um is None else f"nanowells {result.diameter_um:.1f} µm across, "
    lines = [f"{result.well} at {result.timepoint}: {result.tile_count} tile(s), "
             f"pitch {result.pitch_um:.1f} µm, {diameter}lattice angle {result.angle_deg:.1f}°."]
    if result.status == "ok":
        lines.append(f"Origin found from {origin_phrase(result.origin_method)} "
                     f"({result.origin_agreement or 'single source'}).")
    else:
        lines.append(f"Not addressed: {str(result.reason).rstrip('.')}. The sites found are drawn without addresses.")
    overlap = [f"{o:.0f}" if o is not None else "-" for o in result.overlap_um]
    short = any(o is not None and o < result.overlap_needed_um for o in result.overlap_um)
    lines.append(f"Overlap between tiles {overlap[0]} × {overlap[1]} µm against the {result.overlap_needed_um:.0f} µm a "
                 f"nanowell needs" + (": too short, so nanowells on the seams are fused (counted from a crop "
                                       "blended from the tiles covering them)." if short else "."))
    counts = result.counts()
    lines.append("Sites: " + ", ".join(f"{n} {k}" for k, n in sorted(counts.items())) + ".")
    lines += result.notes
    return "\n".join(lines)


def render_montage(result, zoom: float, *, show_addresses: bool = True, show_sites: bool = True) -> QPixmap:
    """The montage at *zoom* (screen pixels per montage pixel) with every site outlined and, where room allows, labelled.
    With *show_sites* off, the montage alone: the outlines cover the very edges a person checks them against."""
    image = gray_qimage(result.montage)
    pixmap = QPixmap.fromImage(image.scaled(max(int(image.width() * zoom), 1), max(int(image.height() * zoom), 1),
                                            Qt.IgnoreAspectRatio, Qt.SmoothTransformation))
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)
    font = QFont()
    font.setPixelSize(max(int(MIN_LABEL_DIAMETER_PX * 0.3), 8))
    painter.setFont(font)
    for mark in site_marks(result) if show_sites else ():
        paint_site(painter, QPointF(mark.x * zoom, mark.y * zoom), mark.radius * zoom, mark.colour, mark.text,
                   fused=mark.fused, show_label=show_addresses)
    painter.end()
    return pixmap


#: A dashed outline is drawn on the pixels of the outline whose row plus column falls in the first half of this period.
DASH_PERIOD_PX = 4


def render_crop(crop: dict, size: int = 160) -> QPixmap:
    """A crop of the image the segmenter was given (raw or rim-suppressed, ``crop["input"]``) with its segmentation
    outlined in red, scaled to *size* pixels on the long side.

    Its grey levels are its tile's ``scale``, the range the segmenter normalised the whole tile to, so a nanowell
    the segmenter saw at low contrast is drawn at low contrast; only a crop without one is stretched to its own."""
    import numpy as np
    from scipy import ndimage

    rim = np.asarray(crop["rim"], dtype=float)
    scale = crop.get("scale")
    low, high = scale if scale is not None else np.nanpercentile(rim, [1, 99])
    grey = np.clip((rim - low) / max(high - low, 1e-6), 0, 1)
    rgb = np.stack([grey] * 3, axis=-1)
    outlines = crop.get("outlines")
    if outlines is not None:
        # A Whole volume run's cells are 3-D objects: each one's footprint is outlined, dashed because the image under
        # it is the one plane the wells were located on, not the plane the cell was segmented on.
        rows, cols = np.indices(np.shape(outlines))
        edge = np.asarray(outlines, dtype=bool) & ((rows + cols) % DASH_PERIOD_PX < DASH_PERIOD_PX // 2)
    else:
        edge = ndimage.binary_dilation(crop["labels"] > 0) & ~ndimage.binary_erosion(crop["labels"] > 0)
    rgb[edge] = (1.0, 0.1, 0.1)
    data = np.ascontiguousarray((rgb * 255).astype("uint8"))
    h, w, _ = data.shape
    image = QImage(data.data, w, h, 3 * w, QImage.Format_RGB888).copy()
    return QPixmap.fromImage(image.scaled(size, size, Qt.KeepAspectRatio, Qt.FastTransformation))


class _PreviewFailed(Exception):
    """The preview raised; its message names the original exception's type, which the bridge would otherwise drop."""


def _run_preview(job: dict):
    """The analysis, on the worker thread. Touches no widget: the result comes back through the bridge's signal.

    It runs in a child process (:mod:`services.nanowell_preview_job`), never in this one: counting cells loads
    Cellpose and Torch, and a Torch that cannot load on Windows kills the process that imports it outright.
    """
    from services.nanowell_preview_job import PreviewFailed, run_preview

    try:
        return run_preview(job)
    except PreviewFailed as exc:          # already "Type: message", from the child
        raise _PreviewFailed(str(exc)) from exc
    except Exception as exc:
        # The bridge reports ``str(exc)`` alone; "RuntimeError: …" says more than "…" about a failure in a
        # registration or segmentation library the person did not write.
        raise _PreviewFailed(f"{type(exc).__name__}: {exc}") from exc


class NanowellPreviewWindow(QWidget):
    """Non-modal: the form stays usable (and the window can sit beside it) while a preview is up."""

    def __init__(self, tab, wells: dict[str, Path], timepoints: dict[str, list[str]]):
        super().__init__(tab, Qt.Window)
        self.setWindowTitle("Test detection")
        self.resize(980, 760)
        self._tab, self._wells, self._timepoints = tab, wells, timepoints
        #: The bridge of the preview running, ``None`` when none is. Kept so it is not collected before it delivers.
        self._bridge = None
        self._result = None
        layout = dialog_chrome.frame(self, "Test detection",
                                     detail="One well at one timepoint, every nanowell's address drawn on the montage")
        setup = Card("Tile to test", self)
        controls = QWidget(setup)
        top = FlowLayout(controls, h_spacing=theme.Spacing.sm)
        sync_flow_height(controls)
        self._well_cb = QComboBox(self)
        self._well_cb.addItems(sorted(wells))
        self._tp_cb = QComboBox(self)
        self._run_btn = buttons.primary("Run", self)
        self._run_btn.clicked.connect(lambda _=False: self.run())
        self._zoom_cb = QComboBox(self)
        for label, value in ZOOMS:
            self._zoom_cb.addItem(label, userData=value)
        self._zoom_cb.setCurrentIndex(0)
        self._sites_cb = QCheckBox("Nanowell outlines", self)
        self._sites_cb.setChecked(True)
        self._sites_cb.setToolTip("Draw each nanowell's colored outline and address over the montage. Off, the "
                                  "montage alone, to see the edges the outlines would cover.")
        # The controls flow onto as many lines as the width allows, each caption kept with its box: one fixed row of
        # nine controls made a phone's window a column of one control per line, with the montage half a screen down.
        for combo in (self._well_cb, self._tp_cb, self._zoom_cb):
            combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            combo.setMinimumContentsLength(6)
        for item in (flow_group(self, "Well", self._well_cb), flow_group(self, "Timepoint", self._tp_cb),
                     self._run_btn, self._sites_cb, flow_group(self, "Zoom", self._zoom_cb)):
            top.addWidget(item)
        setup.body().addWidget(controls)
        layout.addWidget(setup)
        self._setup_card = setup
        result = Card("Result", self)
        self._summary = QLabel("Choose a well and a timepoint, then press “Run”.", result)
        self._summary.setWordWrap(True)
        self._summary.setTextInteractionFlags(Qt.TextSelectableByMouse)
        result.body().addWidget(self._summary)
        self._legend = QLabel(self._legend_html(), result)
        self._legend.setWordWrap(True)
        result.body().addWidget(self._legend)
        self._montage_label = QLabel(self)
        self._montage_label.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        scroll = QScrollArea(self)
        scroll.setWidget(self._montage_label)
        scroll.setWidgetResizable(False)
        self._scroll = scroll
        result.body().addWidget(scroll, 1)
        self._crops = QHBoxLayout()
        result.body().addLayout(self._crops)
        layout.addWidget(result, 1)
        self._result_card, self._outer = result, layout
        # On a phone the picture comes first: the Result card above the controls, and in it the montage above the
        # summary and the legend. Under a title, the setup card and the two text lines it started 556 px down a 932 px
        # window, more than half the screen before the thing the window exists to show.
        form_registry.register(self, self._arrange_for_phone)
        self._well_cb.currentTextChanged.connect(self._fill_timepoints)
        self._zoom_cb.currentIndexChanged.connect(lambda _i: self._draw())
        self._sites_cb.toggled.connect(lambda _on: self._draw())
        self._fill_timepoints(self._well_cb.currentText())

    def _arrange_for_phone(self, on: bool) -> None:
        """Picture first on a phone (the Result card, then the controls; in the card, the montage, then its summary and
        legend); the reading order of a form at the desk."""
        outer, setup, result = self._outer, self._setup_card, self._result_card
        outer.removeWidget(setup)
        outer.removeWidget(result)
        body = result.body()
        body.removeWidget(self._scroll)
        # The title stays first; the two cards follow it in the order the layout wants.
        if on:
            outer.addWidget(result, 1)
            outer.addWidget(setup)
            body.insertWidget(0, self._scroll, 1)
        else:
            outer.addWidget(setup)
            outer.addWidget(result, 1)
            body.insertWidget(body.indexOf(self._legend) + 1, self._scroll, 1)

    def reload(self, wells: dict[str, Path], timepoints: dict[str, list[str]]) -> None:
        """Take the current input folder's wells and timepoints (the form may have changed since the window opened)."""
        self._wells, self._timepoints = wells, timepoints
        current = self._well_cb.currentText()
        self._well_cb.blockSignals(True)
        self._well_cb.clear()
        self._well_cb.addItems(sorted(wells))
        if current in wells:
            self._well_cb.setCurrentText(current)
        self._well_cb.blockSignals(False)
        self._fill_timepoints(self._well_cb.currentText())

    @staticmethod
    def _legend_html() -> str:
        keys = {"empty": "empty", "measured": "cells", "uncounted": "not counted", "occluded": "occluded",
                "clipped": "clipped", "unaddressed": "no address"}
        chips = "  ".join(f'<span style="color:{STATE_COLOURS[k]}">●</span> {v}' for k, v in keys.items())
        return chips + f'  <span style="color:{FUSED_COLOUR}">┄</span> fused (on a seam)'

    def _fill_timepoints(self, well: str) -> None:
        self._tp_cb.clear()
        self._tp_cb.addItems(self._timepoints.get(well, []))

    def _job(self) -> dict:
        from analyze.domain.nanowell_fields import pattern_from_opts
        from analyze.nanowell_section import settings_from_opts
        from services.nanowell_preview_job import z_job

        opts = self._tab._collect_run_options()
        well = self._well_cb.currentText()
        return {"zip": self._wells[well], "well": well, "timepoint": self._tp_cb.currentText(),
                "settings": settings_from_opts(opts), "pattern": pattern_from_opts(opts),
                "schema": self._tab._build_schema_arg(),
                "sep": self._tab._form_state.filename_sep, "phase_token": self._tab._phase_token(),
                "z": z_job(self._tab._z_option_values())}

    def run(self) -> None:
        if self._bridge is not None:
            return
        try:
            job = self._job()
        except ValueError as exc:
            self._summary.setText(f"The preview could not start: {exc}")
            return
        problem = self._tab._nanowell_validation_error(check_input=False, for_run=False)
        if problem:
            self._summary.setText(f"The preview could not start: {problem}")
            return
        self._run_btn.setEnabled(False)
        self._summary.setText("Running registration and detection…")
        self._bridge = run_off_thread(lambda: _run_preview(job), on_done=self._delivered(self._on_done),
                                      on_failed=self._delivered(self._on_failed))

    def _delivered(self, handler):
        """*handler*, called only while this window still exists. The window (or the whole tab) can be closed and
        deleted while a preview runs, and the result then arrives for nothing: it is dropped, never drawn into a
        deleted widget."""
        from shiboken6 import isValid

        def deliver(value) -> None:
            if not isValid(self):
                return
            self._bridge = None
            self._run_btn.setEnabled(True)
            handler(value)
        return deliver

    def _on_failed(self, message: str) -> None:
        self._result = None
        self._summary.setText(f"The preview could not run: {message}")

    def _on_done(self, result) -> None:
        self._result = result
        self._summary.setText(summary_text(result))
        self._draw()

    def _zoom(self) -> float:
        value = self._zoom_cb.currentData()
        if value:
            return float(value)
        if self._result is None or self._result.montage is None:
            return 1.0
        height, width = self._result.montage.shape
        area = self._scroll.viewport()
        return min(area.width() / width, area.height() / height, 1.0) or 1.0

    def _capped_zoom(self) -> float:
        if self._result is None or self._result.montage is None:
            return self._zoom()
        height, width = self._result.montage.shape
        return min(self._zoom(), MAX_PIXMAP_SIDE / max(height, width))

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if not self._zoom_cb.currentData() and self._result is not None:
            self._draw()                  # "Fit" follows the window

    def _draw(self) -> None:
        for i in reversed(range(self._crops.count())):
            item = self._crops.takeAt(i)
            if item.widget() is not None:
                item.widget().deleteLater()
        result = self._result
        if result is None or result.montage is None:
            self._montage_label.clear()
            return
        pixmap = render_montage(result, self._capped_zoom(), show_sites=self._sites_cb.isChecked())
        self._montage_label.setPixmap(pixmap)
        self._montage_label.resize(pixmap.size())
        for crop in result.crops:
            cell = QLabel(self)
            cell.setPixmap(render_crop(crop))
            seen = "raw image" if crop.get("input") == "raw" else "rim-suppressed"
            cell.setToolTip(f"Site {crop['label']}: {crop['n_cells']} cell(s) — {seen}, on its tile's scale as "
                            "Cellpose saw it, segmentation outlined")
            caption = QLabel(f"{crop['label']}: {crop['n_cells']} cell(s)", self)
            holder = QWidget(self)
            column = QVBoxLayout(holder)
            column.addWidget(cell)
            column.addWidget(caption)
            self._crops.addWidget(holder)
        self._crops.addStretch(1)


def _wells_and_timepoints(tab) -> tuple[dict[str, Path], dict[str, list[str]], str]:
    """The wells with an archive in the form's input folder, each well's timepoints from the record, and a problem if any."""
    from analyze.nanowell_preflight import wells_directory
    from util.well_token import canonical_well_label, well_archives
    from pipeline.nanowell_task import timepoint_order
    from util.acquisition_record import AcquisitionRecordError, read_record_file

    raw = tab._form_state.input_dir.strip()
    if not raw:
        return {}, {}, "No input folder selected."
    folder = wells_directory(raw)
    # Keyed by the well the run calls it, from the run's own enumeration (roll-up review X8).
    zips = {canonical_well_label(p.stem): p for p in well_archives(folder)}
    if not zips:
        return {}, {}, f"No well archives were found in {folder}."
    try:
        record = read_record_file(folder / "acquisition.json")
    except AcquisitionRecordError as exc:
        return {}, {}, f"The acquisition record cannot be used: {exc}"
    if record is None:
        from analyze.domain.nanowell_fields import pattern_from_opts

        if pattern_from_opts(tab._collect_run_options()) is None:
            return {}, {}, (f"There is no acquisition record ({folder / 'acquisition.json'}); describe the tile grid "
                            "to place the tiles without one.")
        timepoints = {well: _archive_timepoints(path, tab) for well, path in zips.items()}
        return {w: p for w, p in zips.items() if timepoints[w]}, timepoints, ""
    timepoints = {well: timepoint_order(record, well) for well in zips}
    return {w: p for w, p in zips.items() if timepoints[w]}, timepoints, ""


def _archive_timepoints(path: Path, tab) -> list[str]:
    """A well's timepoints read from its archive's member names, in time, for a dataset with no record."""
    import zipfile

    from pipeline.incremental_keys import fov_keys_from_member_names
    from util.timepoint import parse_hours

    try:
        with zipfile.ZipFile(path) as zf:
            names = [Path(n).name for n in zf.namelist()]
    except (OSError, zipfile.BadZipFile):
        return []
    found = {tp for _fov, tp in fov_keys_from_member_names(names, schema=tab._build_schema_arg(),
                                                            sep=tab._form_state.filename_sep, skip_hidden=True,
                                                            images_only=True)}
    return sorted(found, key=lambda tp: (parse_hours(tp) is None, parse_hours(tp) or 0.0, tp))


def open_preview(tab) -> NanowellPreviewWindow | None:
    """Open (or raise) the Test detection window for *tab*'s input; say why not on the section's status line."""
    problems = tab._nanowell_validation_error(check_input=False, for_run=False)
    if problems:
        tab._nanowell_status.setText(problems)
        return None
    wells, timepoints, problem = _wells_and_timepoints(tab)
    if problem:
        tab._nanowell_status.setText(problem)
        return None
    tab._nanowell_status.setText("")
    window = getattr(tab, "_nanowell_preview_window", None)
    if window is None:
        window = NanowellPreviewWindow(tab, wells, timepoints)
        tab._nanowell_preview_window = window
    else:
        window.reload(wells, timepoints)
    window.show()
    window.raise_()
    return window
