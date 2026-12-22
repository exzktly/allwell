"""Batch Export's Side views mode: for every export group, one figure per field of its wells, and one CSV naming what each shows.

A figure is the Segmentation page's side-views picture (``review.core.side_views_figure``, the one the page, the Playground and the
Tracking film draw) of **one field**: the XY image, an XZ strip under it and a YZ strip beside it. A batch run has no crosshair to
move and no zoom, so the choices the page offers are fixed, and the figure says what they are (Q166):

* the strips are the **maximum over the whole field** (``side_views.MAX`` over ``whole(width, height)``), so every cell in the field
  is in them and not only the ones under a crosshair nobody placed;
* the XY panel is the **plane the run measured the field on**, named in the figure's corner (``plane N``); a field the run measured
  no single plane of (a whole-volume run, or a best-focus field with no recorded plane) shows the maximum over the planes, and says so;
* Z is drawn at true micrometre scale, stretched by the smallest whole factor that brings the strip to the figure's minimum
  thickness (``side_views.plan_stretch``), and the factor and the true spacing are printed on every file. The stretch is not an option;
* no crosshair and no ``x · y`` readout: the strips are a maximum over the whole field, so no cut passes through any one point;
* the brightness is the Segmentation page's for the channel (its saved display range, ``image_view.lut_by_channel``, and its tint),
  the same for every field of the run, so two wells' figures can be compared by eye. A channel with no saved range takes the
  first drawn field's own range for the whole run (the rule the page applies to a frame it opens). The range is in the CSV.

Each file is drawn for a page (``SideInputs.publication``: white ground, the publication inks) and keeps its own type: the
Properties style pass leaves its axes alone (``plot_style.OWN_STYLE_ATTR``).

The mode is offered only on a dataset whose images are stacks (``tab_view._sync_side_views_tab``), and a run on one that is not says so.
Nothing here reads a screen: the figure is laid out at a fixed 1,000 x 650 pixels (saved at the Format's own resolution), so the
stretch a file carries is the same wherever the run was started.

**What is read.** One field's stack at a time (``frame_load.field_stack``, the one reader of a member's every plane), the label volume
of a whole-volume run for the record that the cut passes through cells (not outlined: a maximum over a region has no cut to outline),
and nothing else: no figure is drawn from a field whose stack did not decode, the run stops and names it (the same all-or-nothing
as every Batch Export run). A field of one plane has no side view and is named in the CSV's ``note`` column, not dropped.

**The CSV** is one per run (:data:`CSV_NAME`): ``group, well, field, timepoint, plane, mode, z_stretch, um_per_plane, lut_lo, lut_hi,
note, file``, a row for every field of every group's wells (``file`` empty for a field that drew none), so the numbers beside each
picture are the ones printed on it. It is written with the last group, into the same staging as the figures, so it is committed with them
or not at all. A run in which every group was skipped (every field holds one plane) draws no figure and commits nothing, and then the CSV
is written on its own into the output folder, so the fields it skipped are still listed.

**The run's cost.** One field is a decode of every plane, a percentile over the stack and a figure: a second or more at 11 x 2048².
The run is on Batch Export's worker thread (``_run.ExportRun``), as every mode's is, so the window stays live while it draws. The
prepare step lists every well's fields on the worker (:meth:`figure_count`, which keeps each listing for the run to use) and, above
:data:`CONFIRM_ABOVE` figures, asks whether to go on through ``ctl.gui`` — the one dialog, on the GUI thread, made without the run's
thread-scoped state. The progress bar then counts figures (``ctl.use_units``), and before every field ``ctl.tick`` names the field
and moves the bar, which is also where a cancel lands: the listing stops between wells, and a run stops before the next field, after
the one in hand is written (``BatchExportPanel._save_figure``'s checkpoint).

Image Browser is a removable feature and this module is imported by Batch Export, so everything it takes from the page's side comes
through ``review.core`` and ``review.data``, never from ``review.features.image_browser``.
"""

from __future__ import annotations

import csv
import logging
import re
from types import SimpleNamespace
from pathlib import Path

import numpy as np
from PySide6.QtWidgets import QLabel, QMessageBox, QWidget

from review.domain import side_views as sv
from review.features.batch_export import _modes
from review.features.batch_export._common import BarGroup, unique_export_stem
from review.features.batch_export._page import form_wide
from review.features.batch_export._panels import Panel
from review.features.batch_export._run import ABORT
from review.features.batch_export.tab_view import has_stacks
from review.features.batch_export.base_panel import BatchExportPanel, SkippedJob
from ui import theme
from widgets.form_grid import FormGrid

_logger = logging.getLogger("review")

#: The figure's size in pixels as it is laid out (and so the stretch is chosen); the file is saved at the Format's resolution.
LAYOUT_DPI = 100.0
FIGSIZE = (10.0, 6.5)

#: What the Plot form says about the figure (the choices a run does not offer, because Q166 fixes them).
FORM_NOTE = ("One figure per field of each group's wells. The strips are the maximum over the whole field; the image is the "
             "plane the run measured, named on the figure; Z is stretched by the factor printed on it.")
#: Why a run on a dataset of 2-D images has no side views.
NO_STACKS = "This dataset has no Z stacks, so there are no side views to export."
#: The corner line that names the XY panel, for a field the run measured on one plane (the plane's number follows in the readout) and for one it did not.
XY_MEASURED = "XY: the measured plane"
XY_PROJECTED = "XY: maximum over the planes (no single plane was measured)"
#: The CSV's ``note`` for a field of one plane.
ONE_PLANE_NOTE = "one plane: no side view"

COLUMNS = ("group", "well", "field", "timepoint", "plane", "mode", "z_stretch", "um_per_plane", "lut_lo", "lut_hi", "note", "file")
#: The run's one CSV.
CSV_NAME = "side_views_fields.csv"


#: An export that would write more figures than this asks first; one of exactly this many does not.
CONFIRM_ABOVE = 200
CONFIRM_TEXT = "This writes {n} figures. Continue?"


def _safe(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9_\-]", "_", str(text))


class SideViewsBatchExportPanel(BatchExportPanel):
    """Batch exporter for the Segmentation page's side views."""

    _SOURCE_TAB = "Segmentation"
    _PANELS = (Panel("plot", "Plot"),)
    _SHARE_X = ()
    _X_PANELS = None
    _WRITES_CELL_ROWS = False
    _INCLUDES_SPREAD = False
    _INCLUDES_FOLD_CHANGE = False
    _CHANNEL_COMBO_ATTRS = ()

    # One run's facts, set when it starts (``_run_batch``): the brightness window and tint every figure of the run is drawn with,
    # whether any figure was drawn and whether a group failed.
    _run_window: tuple[float, float] | None = None
    _run_tint: tuple[int, int, int] = (255, 255, 255)
    _drew_any = False
    _failed = False

    def _mode_key(self) -> str:
        return "side_views"

    def _mode_title(self) -> str:
        return _modes.label("side_views")

    def _has_saved_plots(self) -> bool:
        """No deck and no gallery: a gallery record restores a Plotting page's figure, and this figure has no page to restore to."""
        return False

    def _build_output_panel(self, output: FormGrid, plot: FormGrid) -> None:
        # No Axes block (a figure of images has no axis to limit) and no per-cell rows.
        self._x_min_edit = self._x_max_edit = self._x_scale_cb = None
        self._build_output_header_and_io(output)
        note = QLabel(FORM_NOTE)
        note.setWordWrap(True)
        note.setProperty("textRole", "help")
        form_wide(plot, note)

    # ── the run ──────────────────────────────────────────────────────────────────────────────────────────

    def _run_batch(self) -> None:
        from review.data.dataset_dims import source_planes

        if self._run_is_refused():
            return
        if not has_stacks(self._ctx):
            QMessageBox.warning(self, "No Z stacks", NO_STACKS)
            return
        uneven = sv.uneven_planes(source_planes(self._ctx)[0])
        if uneven:
            QMessageBox.warning(self, "Uneven planes", uneven)
            return
        channel = str(self._ctx.state.channel.active_image_channel or "").strip()
        if not channel:
            QMessageBox.warning(self, "No channel", "Choose the image channel to draw on the Segmentation page first.")
            return
        groups = [g for g in self._groups_for_export() if g.wells]
        if not groups:
            QMessageBox.warning(self, "No groups", "Define at least one non-empty group.")
            return
        self._scan = {}
        self._snapshot = self._take_snapshot()
        self._run_window = self._page_window(channel)
        self._run_tint = self._page_tint()
        self._drew_any = False
        self._failed = False
        self._log_sample_definitions_snapshot(groups)
        used_stems: set = set()
        fmt = self._out.fmt
        rows: list[dict] = []

        def _prepare(ctl) -> object:
            """On the worker: list every well (the count needs each one's fields), ask first when it is a lot, and
            make the progress bar count figures."""
            n = self.figure_count(groups, channel, ctl)
            # Not adopted: the question runs a nested event loop, and the window's handlers inside it must see the
            # window's statistics stores, not the run's (``RunControl.gui``).
            if n > CONFIRM_ABOVE and not ctl.gui(lambda: self._ask_to_go_on(n), adopt=False):
                return ABORT
            ctl.use_units(n)
            return None

        def _progress(grp: BarGroup, step: int, total: int) -> str:
            return f"Exporting '{grp.name}' ({step}/{total})…"

        def _run_group(grp: BarGroup, write_dir: Path) -> str | None:
            step = next(i for i, g in enumerate(groups, 1) if g is grp)
            outcome = self._export_group(grp, write_dir, channel, fmt, used_stems, rows, (step, len(groups)))
            if isinstance(outcome, str) and not isinstance(outcome, SkippedJob):
                self._failed = True
            if step == len(groups) and rows and not (isinstance(outcome, str) and not isinstance(outcome, SkippedJob)):
                try:
                    self._write_rows(self._out_path(write_dir, CSV_NAME), rows)
                except OSError as exc:
                    return f"{CSV_NAME}: {exc}"
            return outcome

        # ``out_dir=None``: the folder is chosen once the run is confirmed, so declining the large-export question
        # leaves nothing behind.
        self._run_batch_jobs(jobs=groups, progress_text_fn=_progress, run_job_fn=_run_group,
                             success_text=f"Exported {len(groups)} group(s)",
                             status_text=f"Side views batch export: {len(groups)} group(s)", out_dir=None,
                             prepare_fn=_prepare, on_all_skipped=lambda: self._write_skipped_csv(rows))

    def _write_skipped_csv(self, rows: list[dict]) -> str | None:
        """On the worker, when every group was skipped (the runner committed nothing): the CSV still lists the fields it
        skipped and why, written straight into the output folder. Returns an error sentence, or ``None``."""
        if not rows or self._drew_any or self._failed:
            return None
        try:
            self._write_rows(self._out_path(self._run_out_dir, CSV_NAME), rows)
        except OSError as exc:
            return f"{CSV_NAME} not written: {exc}"
        return None

    def _page_window(self, channel: str) -> tuple[float, float] | None:
        """The Segmentation page's saved display range for *channel* (``image_view.lut_by_channel``, what the Brightness page edits),
        or ``None`` when the channel has none yet."""
        saved = self._ctx.state.image_view.lut_by_channel.get(channel.lower())
        return (float(saved[0]), float(saved[1])) if saved is not None and saved[1] > saved[0] else None

    def _page_tint(self) -> tuple[int, int, int]:
        """The Segmentation page's tint (white where the build has no such page)."""
        page = getattr(self._ctx.state, "review_image", None)
        return tuple(int(c) for c in getattr(page, "tint_color", (255, 255, 255)))

    def _take_snapshot(self) -> SimpleNamespace:
        """What the run reads of the dataset's description, taken once on the GUI thread when the run starts.

        Whether the dataset is a whole-volume run, and the pixel and plane spacing, are the start's: the worker draws
        every figure from these and never asks the context for them again. The channel (read once by ``_run_batch``
        and handed to every job), the display range and the tint (``_run_window``, ``_run_tint``) are the start's too. Each field's own planes and measured plane are read per
        field (``frame_load``), from the dataset the run started on: a dataset change cancels the run at its next
        checkpoint, so no field of another dataset is drawn.
        """
        from review.data.dataset_dims import dataset_is_volume, dataset_scale

        um_px, um_plane = dataset_scale(self._ctx)
        return SimpleNamespace(is_volume=dataset_is_volume(self._ctx), um_px=um_px, um_plane=um_plane)

    def figure_count(self, groups: list, channel: str, ctl=None) -> int:
        """How many figures the export would write: one per field of every group's wells (a well in two groups is drawn for each).
        A field of one plane is counted too, so this is the most it can write. Each well's listing is kept for the run (``_scan``),
        which draws from it rather than listing the well again. Given the run's *ctl*, stops between wells once it is cancelled."""
        total = 0
        for grp in groups:
            for well in grp.wells:
                if ctl is not None:
                    ctl.checkpoint()
                total += len(self._listing(well, channel)[1])
        return total

    def _listing(self, well: str, channel: str) -> tuple[dict, list[tuple]]:
        """``(cache, fields)`` of *well*: listed once per run (:meth:`_fields_of`) and kept in ``_scan``."""
        scan = self.__dict__.setdefault("_scan", {})
        if (well, channel) not in scan:
            cache: dict = {}
            scan[(well, channel)] = (cache, self._fields_of(cache, well, channel))
        return scan[(well, channel)]

    def _ask_to_go_on(self, n: int) -> bool:
        """Ask whether to write *n* figures. On the GUI thread: the run's worker asks through ``ctl.gui``."""
        ret = QMessageBox.question(self, "Large export", CONFIRM_TEXT.format(n=f"{n:,}"), QMessageBox.Yes | QMessageBox.No)
        return ret == QMessageBox.Yes

    def _fields_of(self, cache: dict, well: str, channel: str) -> list[tuple]:
        """``[(fov, timepoint, ref)]`` of *well*'s fields in *channel*, in the dataset's order."""
        from review.data import frame_load

        found = frame_load.load_well_channel(self._ctx, cache, well, channel.lower()) or {}
        return [(fov, tp, ref) for (fov, tp), ref in sorted(found.items(), key=lambda kv: (str(kv[0][0]), str(kv[0][1])))]

    def _export_group(self, grp: BarGroup, write_dir: Path, channel: str, fmt: str, used_stems: set, rows: list,
                      step: tuple[int, int] = (1, 1)) -> str | None:
        """Draw every field of *grp*'s wells into *write_dir*, adding a CSV row for each to *rows* (the run's)."""
        ctl = self._run_ctl
        stem = unique_export_stem("side_views_" + _safe(grp.name), used_stems)
        first = len(rows)
        drawn = 0
        listed = [(well, self._listing(well, channel)) for well in grp.wells]
        total = sum(len(fields) for _w, (_c, fields) in listed)
        done = 0
        for well, (cache, fields) in listed:
            for fov, tp, ref in fields:
                done += 1
                if ctl is not None:                              # the bar moves, the sentence names the field, and a cancel lands here
                    ctl.tick(f"Exporting '{grp.name}' ({step[0]}/{step[1]}): field {done} of {total} ({well} {fov} {tp})…")
                name = f"{stem}_{_safe(well)}_{_safe(fov)}_{_safe(tp)}.{fmt}"
                try:
                    made = self._figure_of(cache, well, fov, tp, ref, channel)
                    if isinstance(made, dict):                       # a field of one plane: a row that says so, no picture
                        rows.append({"group": grp.name, "well": well, "field": fov, "timepoint": tp, **made})
                        continue
                    fig, row = made
                    self._save_figure(fig, self._out_path(write_dir, name), fmt, group=grp,
                                      title=f"{grp.name} — {well} field {fov} {tp}")
                except Exception as exc:
                    _logger.exception("Batch export: side views of %s %s %s failed", well, fov, tp)
                    return f"{grp.name} {well} field {fov} {tp}: {exc}"
                rows.append({"group": grp.name, "well": well, "field": fov, "timepoint": tp, **row,
                             "file": name if self._out_path(write_dir, name) is not None else ""})
                drawn += 1
                self._drew_any = True
        if len(rows) == first:
            return SkippedJob(f"{grp.name}: none of its wells has an image in {channel} — nothing exported")
        if not drawn:
            return SkippedJob(f"{grp.name}: none of its fields holds more than one plane — no side views drawn")
        return None

    def _figure_of(self, cache: dict, well: str, fov: str, tp: str, ref, channel: str):
        """``(figure, csv row)`` for one field, or the row's fields (a dict) for a field with one plane. Raises when the stack does not decode."""
        from matplotlib.figure import Figure

        from review.core import side_views_figure as fig
        from review.core.frame_render import lut_to_u8, tint_rgb
        from review.data import frame_load
        from review.data.image_repository import ImageRepository

        ctx = self._ctx
        snap = self.__dict__.get("_snapshot") or self._take_snapshot()
        depth = int(ImageRepository.page_count(ref))
        if depth <= 1:
            return {"plane": "", "mode": "", "z_stretch": "", "um_per_plane": "", "lut_lo": "", "lut_hi": "", "note": ONE_PLANE_NOTE,
                    "file": ""}
        stack = frame_load.field_stack(ref)
        if stack is None or stack.shape[0] != depth:
            raise ValueError("the field's planes could not be read")
        _d, h, w = stack.shape
        zf = frame_load.resolve_frame(ctx, well=well, fov=fov, tp=tp, chan_lower=channel.lower(), depth=depth)
        page = None if snap.is_volume else zf.measured_index      # a whole-volume run measured no single plane
        xy = stack[page] if page is not None else stack.max(axis=0)
        if self._run_window is None:
            # No saved range for the channel: the first field drawn gives the run its range, as the page takes a frame's own.
            lo, hi = float(np.min(xy)), float(np.max(xy))
            self._run_window = (lo, hi if hi > lo else lo + 1.0)
        lo, hi = self._run_window
        tint = self._run_tint
        rgb = tint_rgb(lut_to_u8(xy, lo, hi), tint)
        region = sv.whole(w, h)
        x, y = sv.clamp_point(w // 2, h // 2, w, h)
        cuts = sv.side_cuts(stack, x, y, region, sv.MAX)
        um_px, um_plane = snap.um_px, snap.um_plane
        inp = fig.SideInputs(
            rgb=rgb, cuts=cuts, depth=depth, plane=page, plane_numbers=zf.numbers, aspect=sv.plane_aspect(um_px, um_plane),
            um_per_plane=um_plane, um_per_px=um_px, lut=(lo, hi), tint=tint, phone=False, crosshair=False, publication=True,
            note=f"{well} · field {fov} · {tp}\n" + (XY_MEASURED if page is not None else XY_PROJECTED))
        figure = Figure(figsize=FIGSIZE, dpi=LAYOUT_DPI, facecolor=theme.CPub.bg)
        drawn = fig.draw_side_views(figure, inp, region)
        plan = drawn["layout"]["plan"]
        number = "" if page is None else (int(zf.numbers[page]) if zf.numbers is not None else page + 1)
        row = {"plane": number if number != "" else "max", "mode": sv.MAX, "z_stretch": plan.factor,
               "um_per_plane": "" if plan.um_per_plane is None else plan.um_per_plane, "lut_lo": lo, "lut_hi": hi,
               "note": "" if plan.known else sv.stretch_lines(plan, um_px)[0]}
        return figure, row

    @staticmethod
    def _write_rows(path, rows: list[dict]) -> None:
        if path is None:
            return
        tmp = Path(str(path) + ".part")
        with open(tmp, "w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=COLUMNS)
            writer.writeheader()
            for row in rows:
                writer.writerow({c: row.get(c, "") for c in COLUMNS})
        tmp.replace(path)


def build_side_views_batch_panel(ctx, parent: QWidget | None = None):
    """Construct the panel. A function so the tab builder needs no import."""
    return SideViewsBatchExportPanel(ctx, parent, use_sidebar_groups=False)
