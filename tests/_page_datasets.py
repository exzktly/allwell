"""Data-filled datasets for the page-render tests, and the setup each page needs to show data.

A page that shows "No wells selected" or "Select one or more feature columns" proves
nothing about how its real content fits the screen. So the full-app render tests load
datasets that carry data for the pages they cover, select the wells, and configure the
pages whose content depends on a choice the user makes (comparison groups, feature
columns, a generated gallery). :func:`prepare` does that when the tour reaches a page.

Seven datasets, because no single one carries everything:

* ``mini`` — four wells, three timepoints, two fluorescent channels, per-cell shape features (so
  Spatial and Multivariate have columns) and an smFISH spot-count column, no images;
* ``nanowell`` — a nanowell plate with measurements, for every Nanowells page;
* ``images`` — two wells of real TIFFs with segmentation labels, for the Image Browser;
* ``tracked`` — two wells of tracked cells with their images (``tests/fixtures/tracked_dataset.py``), for the
  Tracking page's five views and its track viewer;
* ``tracked-volume`` — ``tracked`` as a whole-volume run (``depth=``, five planes, its ``z`` block written by
  ``pipeline.zstack_record.z_block_for_run``), so the Tracking film has a Z bar and the image pages stacked labels;
  the tour presses ``.`` on the film's bar (``tests/_page_tour.py``);
* ``stacks`` — the ``images`` plate with every ``in/`` member an eleven-plane Z stack and the run recorded as max
  projection (:func:`image_plate` with ``planes=``), so the Z bar, the chip and the look-only states are on the pages
  that host them; the tour presses ``.`` on each (``tests/_page_tour.py``);
* ``cho`` — the public Fluo-N3DH-CHO stacks (one well, two fields, three timepoints, five planes, run at max projection
  through the real pipeline), the one case with a real stack and a real time lapse. It needs the cached public archive
  (:func:`cho_plate`); a machine without it skips the case with the reason :func:`public_data_missing` gives.
"""

from __future__ import annotations

import csv
import io
import json
import re
import zipfile
from pathlib import Path

from tests._track_build import in_this_build

#: ``tracked`` exists for the Tracking page alone, so a build without the feature does not render it.
DATASETS = ("mini", "nanowell", "images", "stacks", "cho") + (("tracked", "tracked-volume") if in_this_build() else ())

#: The datasets that carry tracks, for the Tracking page and its film: the 2-D one and the whole-volume one.
TRACKED_KINDS = ("tracked", "tracked-volume")

#: The depth of the ``tracked-volume`` dataset (``tests/fixtures/tracked_dataset.py``'s ``depth=``) and the readout its
#: tour stop reads: the film opens on the middle page (page 3 of 5, measured) and ``.`` steps it to page 4.
TRACKED_VOLUME_PLANES = 5
TRACKED_VOLUME_READOUT = f"4 / {TRACKED_VOLUME_PLANES}"

#: The depth of the ``stacks`` dataset's members, and the readout its tour stops press ``.`` to reach (plane 2 of 11).
STACK_PLANES = 11
STACK_READOUT = f"2 / {STACK_PLANES}"

#: The same for ``cho``: the CHO frames hold five planes (``tests/test_zstack_public_cho.py::DEPTH``).
CHO_PLANES = 5
CHO_READOUT = f"2 / {CHO_PLANES}"

#: The datasets whose members are Z stacks, with the readout the tour's pressed stop reads on each.
STACK_READOUTS = {"stacks": STACK_READOUT, "cho": CHO_READOUT, "tracked-volume": TRACKED_VOLUME_READOUT}


def build(kind: str, root: Path) -> tuple[Path, set[str]]:
    """The dataset folder Review loads, and the wells to select."""
    if kind == "mini":
        from tests.fixtures.mini_dataset import build_mini_dataset

        return (build_mini_dataset(root / "mini", with_shape=True, with_smfish=True),
                {"A01", "A02", "B01", "B02"})
    if kind == "nanowell":
        from tests.test_nanowell_page import COUNTS, _write_nanowell_dataset

        out = _write_nanowell_dataset(root / "nanowell")
        _give_cells_hours(out)
        return out, set(COUNTS)
    if kind == "images":
        return image_plate(root / "images") / "out", {"A01", "A02"}
    if kind == "stacks":
        return image_plate(root / "stacks", planes=STACK_PLANES, handling="max") / "out", {"A01", "A02"}
    if kind == "cho":
        return cho_plate(root / "cho"), {"A01"}
    if kind == "tracked":
        from tests.fixtures.tracked_dataset import build_tracked_dataset

        wells = ("A01", "A02")
        return build_tracked_dataset(root / "tracked", wells=wells, copies={}, with_images=True).out_dir, set(wells)
    if kind == "tracked-volume":
        from tests.fixtures.tracked_dataset import build_tracked_dataset

        wells = ("A01", "A02")
        return build_tracked_dataset(root / "tracked-volume", wells=wells, copies={}, with_images=True, pixel_size_um=0.75,
                                     depth=TRACKED_VOLUME_PLANES, z_step_um=1.0).out_dir, set(wells)
    raise ValueError(kind)


def cho_plate(root: Path) -> Path:
    """The public CHO stacks as an analysed dataset: the short form of ``tests/test_zstack_public_cho.py`` (well A01, fields
    f0 and f1, timepoints t000, t014 and t032, five planes each) built through Zip Loose Folder and run through the real
    ``process_microscopy.py`` at max projection with the classical segmenter, the arguments that file's runs use. Returns
    the output folder Review loads, laid out as ``image_plate`` does (``<root>/in`` beside ``<root>/out``), because Review
    finds a field's raw stack at ``<out>/../in``: without it the Z bar has nothing to step through. Skips (or fails under
    ``ALLWELL_PUBLIC_DATA_REQUIRED=1``) when the archive is absent."""
    import shutil

    from tests.test_zstack_public_cho import SHORT, _Plate

    plate = _Plate(SHORT, root / "work")
    done = plate.run(plate.form("multipage"), "--z_handling", "max")
    (root / "in").symlink_to(plate.form("multipage"), target_is_directory=True)
    return Path(shutil.move(str(done), str(root / "out")))


def public_data_missing(kind: str) -> tuple[str, str] | None:
    """Why *kind* cannot be built on this machine, as ``("skip" | "fail", reason)``, or ``None`` when it can.

    ``require`` skips a network that refuses, fails it under ``ALLWELL_PUBLIC_DATA_REQUIRED=1`` and fails a corrupt
    archive (``pytest.fail``, or ``PublicDataCorrupt`` if the fetcher's own exception gets out): all three are caught
    here and carried to the case that needs them, so the other datasets' cases are not taken down with it.

    Asked by the every-page test before it starts a case, so that a case needing a public archive that is not cached is
    skipped with the reason where it is reported, rather than missing from the case list or dying in its subprocess.
    ``ALLWELL_PUBLIC_DATA_REQUIRED=1`` makes the missing archive a failure instead, as everywhere else."""
    if kind != "cho":
        return None
    import pytest

    from tests._public_data import require
    from util.public_data import PublicDataCorrupt

    try:
        require("cho")
    except pytest.skip.Exception as skipped:
        return "skip", str(skipped)
    except (pytest.fail.Exception, PublicDataCorrupt) as failed:
        return "fail", str(failed)
    return None


def _give_cells_hours(out: Path) -> None:
    """The nanowell fixture labels its timepoints ``t_c``, ``t_0`` and so on, which its own tests want, and
    leaves out ``timepoint_hours``, which the plotting pages read to know there is a timepoint at all: with
    none, the Heat Map has nothing to draw and the plate's other pages offer no timepoint menu. The labels
    are numbered in order, a day apart."""
    import pandas as pd

    frames = {path: pd.read_csv(path) for path in sorted(out.glob("measurements_*.csv"))}
    labels = sorted({label for frame in frames.values() for label in frame["timepoint"].astype(str)})
    hours = {label: 24.0 * i for i, label in enumerate(labels)}
    for path, frame in frames.items():
        frame["timepoint_hours"] = frame["timepoint"].astype(str).map(hours)
        frame.to_csv(path, index=False)


def image_plate(root: Path, *, size: int = 64,
                boxes=((10, 24, 10, 24), (36, 54, 30, 50)), planes: int = 1, handling: str | None = None) -> Path:
    """Two wells × DAPI/GFP, one field, real TIFFs in the pipeline's in/out layout — enough for the Image
    Table to draw a grid. Returns *root*; the dataset Review loads is ``root / "out"``. *size* is the field's
    side in pixels and *boxes* the cells' ``(y0, y1, x0, x1)``, nucleus 1 first.

    With ``planes > 1`` every ``in/`` member is a minisblack ``ZYX`` stack whose plane *k* holds ``10 * (k + 1)``
    inside a centred disc and ``k`` outside it (``tests.fixtures.zstack_stacks.stack_array``, so the planes, a
    projection and page 0 all differ), the ``out/`` frames are the reduction *handling* names (``max``, ``mean``,
    ``best_focus`` — the plane the sidecar records — or ``plane``, plane 2), and the sidecar carries the run's ``z``
    block (``pipeline.zstack_record.z_block_for_run``) and, for ``best_focus``, each field's recorded plane. GFP is
    also the plate's smFISH channel, so the smFISH page has a field and a Z bar to show. The default ``planes=1``
    writes the 2-D plate every other caller has always had."""
    import numpy as np
    import pytest

    tifffile = pytest.importorskip("tifffile")

    def tif(a, **write):
        b = io.BytesIO()
        tifffile.imwrite(b, a, **write)
        return b.getvalue()

    (root / "in").mkdir(parents=True)
    (root / "out").mkdir()
    info = {"schema": "experiment:channel:well:fov:timepoint", "separator": "_",
            "schema_fields": ["experiment", "channel", "well", "fov", "timepoint"],
            "well_index": 2, "channel_index": 1, "fov_index": 3, "tp_index": 4,
            "nuclear_token": "dapi", "fluor_tokens": ["dapi", "gfp"],
            "available_timepoints": ["0h"], "available_fovs": ["F001"]}
    stacks = planes > 1
    if stacks:
        from pipeline.field_quality_record import FOCUS_PLANE_KEY
        from pipeline.zstack_record import z_block_for_run
        from tests.fixtures.zstack_stacks import stack_array

        opts = {"z_handling": handling}
        if handling == "plane":
            opts["z_plane_index"] = _PAGE_PLANE
        info["z"] = z_block_for_run(opts, planes_total=planes, z_step_um=None)
        info["smfish_tokens"] = ["gfp"]
        if handling == "best_focus":
            info["field_quality"] = {"wells": {well: {"fields": [
                {"fov": "F001", "timepoint": "0h", FOCUS_PLANE_KEY: _PAGE_FOCUS}]} for well in ("A01", "A02")}}
    (root / "out" / "pipeline_info.json").write_text(json.dumps(info))
    lab = np.zeros((size, size), np.int32)
    for i, (y0, y1, x0, x1) in enumerate(boxes, start=1):
        lab[y0:y1, x0:x1] = i
    for well in ("A01", "A02"):
        rows = []
        with zipfile.ZipFile(root / "in" / f"{well}.zip", "w") as zin, \
                zipfile.ZipFile(root / "out" / f"{well}_out.zip", "w") as zout:
            for ch, peak in (("DAPI", 3000), ("GFP", 900)):
                img = np.where(lab > 0, peak, 100).astype(np.uint16)
                stem = f"exp_{ch}_{well}_F001_0h"
                if stacks:
                    stack = stack_array(planes, size=(size, size))
                    zin.writestr(stem + ".tif", tif(stack, photometric="minisblack", metadata={"axes": "ZYX"}))
                    img = _reduced(stack, handling)
                else:
                    zin.writestr(stem + ".tif", tif(img))
                zout.writestr(stem + "_tophat.tif", tif(img))
                if stacks and ch == "GFP":
                    zout.writestr(stem + "_smfish.tif", tif(img))
                    zout.writestr(stem + "_labels.tif", tif(lab))
            zout.writestr(f"exp_DAPI_{well}_F001_0h_labels.tif", tif(lab))
        for i in range(1, len(boxes) + 1):
            rows.append({"filename": f"exp_DAPI_{well}_F001_0h.tif", "experiment": "exp",
                         "channel": "dapi", "well": well, "fov": "F001",
                         "timepoint": "0h", "timepoint_hours": 0.0, "nucleus_id": i,
                         "area_px": int((lab == i).sum()), "gfp_mean_intensity": 900.0,
                         "dapi_mean_intensity": 3000.0,
                         **({"gfp_smfish_count": i} if stacks else {})})
        with (root / "out" / f"measurements_{well}.csv").open("w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)
    return root


#: The plane the ``plane`` handling is asked for (plane number 3) and the one a ``best_focus`` run records, as indexes.
_PAGE_PLANE, _PAGE_FOCUS = 2, 4


def _reduced(stack, handling: str | None):
    """The frame a run with *handling* writes to ``out/``, worked out here with numpy alone: the fixture states what
    the answer is, and never asks the pipeline for it."""
    if handling == "mean":
        return stack.mean(axis=0).astype(stack.dtype)
    if handling == "plane":
        return stack[_PAGE_PLANE]
    if handling == "best_focus":
        return stack[_PAGE_FOCUS]
    if handling in (None, "max"):
        return stack.max(axis=0) if handling == "max" else stack[0]
    raise ValueError(handling)


def press(win, text: str) -> bool:
    """Click the first enabled button whose text contains *text*, wherever it is (a control band hidden behind
    the phone's Controls sheet is still a button)."""
    from PySide6.QtWidgets import QAbstractButton

    for button in win.findChildren(QAbstractButton):
        try:
            if text in button.text() and button.isEnabled():
                button.click()
                return True
        except RuntimeError:
            continue
    return False


def assert_image_table_drew(kind: str, cells, status: str) -> None:
    """Fail, naming *kind*, when the Image Table's grid is not a grid of real images: a cell with no well or no
    channel is the "(no image)" placeholder the tour would then photograph as if it were the page, and the status
    line must read ``generated N of N`` (every cell drawn, none short)."""
    flat = [cell for row in cells for cell in row]
    blank = [cell for cell in flat if not cell.get("well") or not cell.get("chan")]
    assert flat and not blank, f"{kind}: the Image Table grid has {len(blank)} of {len(flat)} cells with no well or channel"
    match = re.search(r"generated (\d+) of (\d+)", status)
    assert match and match[1] == match[2] == str(len(flat)), f"{kind}: the Image Table status reads {status!r}, not 'generated {len(flat)} of {len(flat)}'"


def prepare(win, qapp, kind: str, page: str, wells: set[str]) -> None:
    """Give *page* the choices that make it draw data, if it needs any. *page* is ``"Section/Sub-page"`` or
    ``"Section"`` as the tour names it; *wells* are the dataset's wells."""
    from tests._screens import pump

    ctx = win._review._ctx
    if page == "Plotting/Heat Map":
        press(win, "Auto-populate from selection")
    elif page == "Statistics":
        from review.domain.batch_models import BarGroup
        from review.features.stats import controller as stats

        ordered = sorted(wells)
        half = max(1, len(ordered) // 2)
        win._review._app_state.stats.groups = [BarGroup("Ctrl", solo_wells=ordered[:half]),
                                               BarGroup("Drug", solo_wells=ordered[half:] or ordered[:half])]
        stats.stats_refresh_group_list(ctx)
        stats.stats_refresh_map(ctx)
        ctx.runtime.stats.run()
    elif page == "Multivariate":
        from review.features.multivariate import controller as mvctl
        from review.features.multivariate.collect import available_feature_columns

        families = available_feature_columns(ctx)
        mvctl.mv_set_features(ctx, families.get("Intensity", [])[:2] + families.get("Shape", [])[:1])
    elif page == "Saved Plots":
        from matplotlib.figure import Figure

        fig = Figure(figsize=(4, 3))
        axes = fig.add_subplot(111)
        axes.plot([0, 1, 2], [1, 3, 2])
        axes.set_title("A saved plot")
        # ``ctx.figures.save`` is the Save-As *file* dialog, which blocks for ever in a child process that has
        # no test fixture to refuse it; the gallery is filled by handing it the rendered bytes.
        import io

        from review.features.saved_plots.controller import save_figure_to_gallery

        buf = io.BytesIO()
        fig.savefig(buf, format="png", dpi=100)
        save_figure_to_gallery(ctx, tab="Distribution", title="A saved plot", png_bytes=buf.getvalue())
    elif page == "Saved Cells":
        # A set with a long name and source, a gate in force and one not, so the lists are drawn full.
        from review.core.cell_sets import add_set
        from review.features.saved_cells.controller import refresh

        well = sorted(wells)[0]
        add_set(ctx, [(well, "F001", "0h", 1), (well, "F001", "0h", 2)],
                source="lasso · Spatial map", name="Rounded mitotic cells")
        cg = ctx.state.cell_gating
        cg.scatter_gates = [
            {"x0": 0, "y0": 0, "x1": 1, "y1": 1, "x_col": "gfp_mean_intensity",
             "y_col": "dapi_mean_intensity", "name": "Gate 1", "wells": [well]},
            {"x0": 0, "y0": 0, "x1": 1, "y1": 1, "x_col": "gfp_mean_intensity",
             "y_col": "area", "name": "Gate 2", "wells": []}]
        cg.use_scatter_gates, cg.gating_choices = True, {"Gate 1"}
        refresh(ctx)
    elif kind in TRACKED_KINDS and page.startswith("Tracking/"):
        # The viewer is in the inspector's Detail tab, and shows nothing until a track is focused (decision 17).
        import time

        from review.features.tracking import controller as tracking

        # The page reads each well's tracks on a worker and shows "Reading tracks…" until they land; a page measured
        # before then is measured on that empty state.
        state = ctx.state.feature_slice("tracking")
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline and (state.bridge is not None or state.data is None
                                               or not wells <= set(state.data)):
            pump(qapp, 10, 100)
        tracking.set_focus(ctx, "A01", 6)
    elif kind in ("images", "stacks", "cho") and page == "Image Browser/Image Table":
        from review.features.image_browser.image_table import controller as table

        table.image_table_repopulate_dropdowns(ctx)
        # The table's channel tokens are the upper-case ones the dataset's files carry (NUC, NUC+SEG), and a
        # lower-case token matches none of them: the grid then holds six cells with no well and no channel.
        win._review._app_state.image_table.active_channels = {"NUC", "NUC+SEG"} if kind == "cho" else {"DAPI", "GFP"}
        table.image_table_apply_dims_preset(ctx, ["well"], ["channel"])
        table.image_table_generate(ctx)
        pump(qapp, 10, 100)
        assert_image_table_drew(kind, ctx.runtime.image_table.cells, win._status_lbl_app.text())
    elif kind in ("images", "stacks", "cho") and page == "Image Browser/Cell Browser":
        from review.features.image_browser.cell_browser import controller as cell_browser

        cell_browser.apply_filters(ctx, live_sync=True)
    elif kind in ("images", "stacks", "cho") and page == "Image Browser/Playground":
        press(win, "Use dataset")
    pump(qapp, 30, 600)
