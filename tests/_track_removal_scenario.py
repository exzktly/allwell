"""What a ``ReviewApp`` does with J13's tracked dataset, observed as plain data (tracker row J14).

``tests/test_track_feature_removable.py`` runs :func:`observe` in this interpreter (a profile without Tracking, a
blocker over every file the feature owns) and in a fresh one over a copy of the tree with those files deleted
(``tests/_track_removal_child.py``). Both ask the same questions of the same dataset, so a build that works only
because the test process happens to have a module cached cannot pass in one and fail in the other unseen.

Nothing here knows whether Tracking is in the build: it reports what it found, and the caller says what it expected.
It uses no ``qtbot`` and no fixture, because the fresh interpreter has no pytest session.

The one thing this file must not do is import anything the feature owns, or it would put the module it observes
into ``sys.modules`` and the observation would be the cause of what it reports. The names it needs from the feature
are written out below and held against the real ones by the test of the present case.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

#: The columns the join writes (``review.data.track_join.TRACK_COLUMNS``), spelled out so the scenario never imports
#: the join. ``test_the_present_build_...`` asserts this is the join's own tuple, in order.
TRACK_COLUMNS = (
    "track_id", "parent_track_id", "root_track_id", "generation", "track_n_cells", "spans_movie", "step_px",
    "track_edited",
)

#: The cell the tests name: nucleus 3 of ``A01``, field ``001``, at ``02h30m``, which is position 1 of track 6.
CELL = ("A01", "001", "02h30m", 3)


def build_dataset(dest: Path):
    """J13's dataset with images, two wells and one field, so Scatter's cell viewer can show a frame."""
    from tests.fixtures.tracked_dataset import build_tracked_dataset

    return build_tracked_dataset(dest, wells=("A01", "A02"), fovs=("001",), gap_fov=None, copies={},
                                 with_images=True)


def tracks_snapshot(out_dir: Path) -> dict[str, bytes]:
    """Every file under ``<out_dir>/tracks``, by name, with its bytes."""
    folder = Path(out_dir) / "tracks"
    return {p.name: p.read_bytes() for p in sorted(folder.glob("*"))} if folder.is_dir() else {}


def wait_until(predicate, *, timeout: float = 15.0) -> None:
    """Pump Qt's event loop until *predicate* holds, or raise ``TimeoutError``."""
    from PySide6.QtWidgets import QApplication

    deadline = time.monotonic() + timeout
    while not predicate():
        if time.monotonic() > deadline:
            raise TimeoutError("the condition did not hold in time")
        QApplication.processEvents()
        time.sleep(0.01)


def _rows(ctx, well: str):
    from review.data.data_loading import get_rows

    return get_rows(ctx, well)


def _row_of(ctx, well, fov, timepoint, nucleus_id) -> int:
    import numpy as np

    from domain.image_identity import normalize_fov

    rows = _rows(ctx, well)
    hit = ((rows["fov"].astype(str).map(normalize_fov) == normalize_fov(fov))
           & (rows["timepoint"].astype(str) == timepoint) & (rows["nucleus_id"].astype(int) == nucleus_id))
    return int(np.flatnonzero(hit.to_numpy())[0])


def _scatter_button(ctx):
    """Scatter's *Show track* button for ``CELL``: ``None`` when the viewer has none, else whether it is shown."""
    from review.features.scatter.cell_viewer_view import open_scatter_cell_viewer

    well, fov, timepoint, nucleus = CELL
    open_scatter_cell_viewer(ctx, well, "", str(nucleus), _row_of(ctx, well, fov, timepoint, nucleus))
    viewer = ctx.runtime.scatter.cell_viewer
    wait_until(lambda: viewer._img_label.text() != "Loading…")
    button = viewer._show_track_btn
    return None if button is None else button.isVisibleTo(viewer)


def form_facts() -> dict:
    """The Analyze form, built, given a tracked run's settings and asked for a remote run's spec and argument list. The
    settings are applied *before* the spec is collected: collected first, a form that ignored them would read the same."""
    from pathlib import Path

    from analyze.tab import AnalyzeTab
    from analyze.tracking_hook import NoTrackingSection
    from services.pipeline_service import build_pipeline_args

    tab = AnalyzeTab(parent=None)
    tab._form_state.remote_name = "cluster"
    tab._apply_pipeline_info({"execution_options": {"track": "greedy", "segmentation_method": "cellpose"}})
    spec = tab._collect_run_spec()
    argv = build_pipeline_args(Path("pm.py"), Path("in"), Path("out"), spec.opts)
    return {
        "form_has_the_stand_in": isinstance(tab, NoTrackingSection),
        "track_options": sorted(k for k in spec.opts if k.startswith("track")),
        "track_flags": [a for a in argv if a.startswith("--track")],
    }


def observe(app, ds, owned_prefixes: tuple[str, ...]) -> dict:
    """Load *ds* into *app*, drive every page, and report what the build did with the tracks.

    The dataset is loaded through ``app._load_path``, the pages are driven by the removal tests' own ``_exercise``
    (every notebook page and every sub-tab), and the facts are read from the app and not derived from its inputs.
    """
    from tests.test_feature_removal import _exercise

    before = tracks_snapshot(ds.out_dir)
    app._load_path(ds.out_dir)
    ctx = app._ctx
    ctx.state.dataset.in_dir = ds.in_dir
    _exercise(app)
    ctx.state.selection.selected_wells = {CELL[0]}
    rows = _rows(ctx, CELL[0])
    cell_row = _row_of(ctx, *CELL)
    facts = {
        "cell_track_id": int(rows["track_id"].iloc[cell_row]) if "track_id" in rows.columns else None,
        "tracking_feature": app._features.get("Tracking") is not None,
        "tracking_slice": app._app_state.feature_slice("tracking") is not None,
        "pages": list(app._notebook.pageNames()),
        "rows": len(rows),
        "track_columns": [c for c in TRACK_COLUMNS if c in rows.columns],
        "services": {key: app._features.service(key) is not None
                     for key in ("tracking.show_track", "tracking.track_of")},
        "scatter_show_track": _scatter_button(ctx),
    }
    facts["page_before"] = app._notebook.currentName()
    shown = ctx.features.query("tracking.show_track", ctx, *CELL, default=None)
    facts["show_track"] = shown
    facts["current_page"] = app._notebook.currentName()
    facts["tracks_unchanged"] = tracks_snapshot(ds.out_dir) == before
    facts["tracks_files"] = sorted(before)
    facts["owned_modules_loaded"] = sorted(m for m in sys.modules if m.startswith(owned_prefixes))
    return facts
