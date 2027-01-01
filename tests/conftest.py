"""Shared test fixtures.

The All-Well runtime is a PySide6 Qt application, so we don't try to spin
up a real ``ReviewApp`` here. Instead, fixtures expose lightweight
stand-ins that satisfy the duck-typed contract the fold-change helpers
need (``_well_paths``, ``_selections``, ``_aggregate_well``,
``_aggregate_group``, ``_compute_rep_stats``,
``_compute_rep_per_fov_stats``).

Tests are pure-logic — no Qt, no matplotlib rendering — so they run in a
plain ``python -m pytest`` with just numpy + pandas in the venv.
"""

from __future__ import annotations

import logging
import os

# Qt + matplotlib must run headless. Set before any Qt / matplotlib import —
# this conftest is an initial conftest, loaded before plugin pytest_configure.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("MPLBACKEND", "Agg")
# The dataset caches give memory back when the machine's free memory falls below a floor
# (``review/data/memory_budget.py``). How much is free depends on what else the machine is running —
# here, the other xdist workers — so a test that counts the wells a cache holds would pass or fail by
# timing. Off for the suite; ``tests/test_memory_budget.py`` turns it on where it is the subject.
os.environ.setdefault("ALLWELL_MEMORY_FLOOR_MB", "0")
# A batch export runs on a worker thread; the suite drives most of them through ``_run_batch()`` and reads the files
# straight after, so it runs the same body on the calling thread (``review/features/batch_export/_run_mixin.py``). The
# tests of the threading itself clear this.
os.environ.setdefault("ALLWELL_EXPORT_INLINE", "1")

# The offscreen container has no Helvetica; matplotlib logs a findfont warning
# per text draw, drowning the test output. The Agg fallback is harmless.
logging.getLogger("matplotlib.font_manager").setLevel(logging.ERROR)

import sys
import threading
# Bound at import: the reaper runs before a test's monkeypatches are undone, and a test that fakes
# ``time.monotonic`` must not stretch or skip its wait.
from time import monotonic as _monotonic
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from review.domain.stats_compute import compute_rep_stats
from services import remote_fetch
from services import remote_upload

from tests._lanes import (  # noqa: F401  (NANOWELL_E2E_FILES is read from here too)
    GL_FILES,
    NANOWELL_E2E_FILES,
    NANOWELL_FEATURE_FILES,
    PUBLIC_DATA_FILES,
    REMOTE_FILES,
    UI_LANE_FILES,
    parse_shard,
    shard_of,
)


# ── AggPoint helpers ────────────────────────────────────────────────────────

def make_agg(t: float, mean: float, *,
             spread: float = 0.0, frac: float = 0.5,
             n_above: int = 5, n_total: int = 10,
             frac_spread: float = 0.0,
             n_above_pf_mean: float = 0.0,
             n_above_pf_spread: float = 0.0) -> tuple:
    """Construct a 9-tuple AggPoint matching ``data_loading._aggregate_arrays``."""
    return (t, mean, spread, frac, n_above, n_total,
            frac_spread, n_above_pf_mean, n_above_pf_spread)


# ── MockApp ──────────────────────────────────────────────────────────────────

@dataclass
class MockApp:
    """Duck-typed stand-in for ``ReviewApp`` for pure-logic tests.

    Tests construct one with a ``per_well_pts`` dict mapping well token →
    list of AggPoints. The helpers compute aggregations / stats from that
    in-memory map. Replicate sets are described via ``selections``.
    """
    per_well_pts: dict[str, list[tuple]]
    selections: list[dict] = field(default_factory=list)
    fc_vs_control_on: bool = False
    fc_control_label: str = ""
    fc_vs_t0_on: bool = False
    fc_baseline_tp: str = ""
    fc_op: str = "ratio"
    fc_op_ctrl: str = "ratio"
    fc_op_t0: str = "ratio"
    fc_order: str = "ctrl_first"

    # Read by ``fold_change.fold_change_state`` etc.
    @property
    def _well_paths(self) -> dict[str, str]:
        return {w: w for w in self.per_well_pts}

    @property
    def _selections(self) -> list[dict]:
        return self.selections

    @property
    def _fc_vs_control_on(self) -> bool:
        return self.fc_vs_control_on

    @property
    def _fc_control_label(self) -> str:
        return self.fc_control_label

    @property
    def _fc_vs_t0_on(self) -> bool:
        return self.fc_vs_t0_on

    def _aggregate_well(self, label: str, *, threshold: float, use_sem: bool,
                        val_col: str,
                        fluor_gates, per_fov_spread: bool = False,
                        tp_col: str = "timepoint_hours") -> list[tuple]:
        return list(self.per_well_pts.get(label, []))

    def _aggregate_group(self, wells: list[str], *, threshold: float,
                         use_sem: bool, val_col: str, fluor_gates,
                         per_fov_spread: bool = False,
                         tp_col: str = "timepoint_hours") -> list[tuple]:
        # One well is the well, exactly as ``stats_compute.aggregate_group``
        # does it. This is not a convenience: rebuilding the point discarded
        # the per-well ``n_above`` / ``frac`` / per-FOV fields a test had set
        # and handed back ``make_agg`` defaults, so a solo well's numerator
        # came from the mock while its fold-change denominator — which reads
        # ``aggregate_well`` — came from the fixture. The two disagreed, and
        # that invented disagreement is why the batch bar Events panel was
        # left un-normalized. A fixture that diverges from production
        # manufactures bugs as readily as one that is too clean hides them.
        valid = [w for w in wells if w in self.per_well_pts]
        if len(valid) == 1:
            return self._aggregate_well(
                valid[0], threshold=threshold, use_sem=use_sem,
                val_col=val_col, fluor_gates=fluor_gates,
                per_fov_spread=per_fov_spread, tp_col=tp_col)
        # Pool-of-cells approximation for the multi-well case: average means
        # across wells per tp. The mock keeps no per-cell granularity, so this
        # collapses to "mean of per-well means" and the other AggPoint fields
        # carry ``make_agg`` defaults — do not assert on them.
        by_t: dict[float, list[float]] = {}
        for w in wells:
            for pt in self.per_well_pts.get(w, []):
                by_t.setdefault(pt[0], []).append(pt[1])
        out: list[tuple] = []
        for t in sorted(by_t):
            means = by_t[t]
            avg = sum(means) / len(means) if means else float("nan")
            out.append(make_agg(t, avg))
        return out

    def _compute_rep_stats(self, rset, target_t: float,
                           threshold: float, use_sem: bool) -> tuple:
        """Mean of per-well means + mean of per-well fracs at *target_t*."""
        well_means: list[float] = []
        well_fracs: list[float] = []
        for w in rset.wells:
            for pt in self.per_well_pts.get(w, []):
                if abs(pt[0] - target_t) < 1e-3 * max(1.0, abs(pt[0]),
                                                      abs(target_t)):
                    well_means.append(pt[1])
                    if len(pt) >= 4:
                        well_fracs.append(pt[3])
                    break
        if not well_means:
            return (float("nan"), 0.0, float("nan"), 0.0)
        gm = sum(well_means) / len(well_means)
        gf = sum(well_fracs) / len(well_fracs) if well_fracs else 0.5
        return (gm, 0.0, gf, 0.0)

    def _compute_rep_per_fov_stats(self, rset, target_t: float,
                                   threshold: float, use_sem: bool) -> tuple:
        gm, gerr, gf, ferr = compute_rep_stats(self._ctx,
            rset, target_t, threshold, use_sem,
        )
        return (gm, gerr, gf, ferr, 5.0, 0.0)

    def _get_thresh_frac_on(self, channel: str) -> float:
        return 50.0

    def _get_all_fluor_gates(self) -> dict:
        return {}

    def _use_fov_spread_active(self) -> bool:
        return False

    @property
    def _use_sem(self) -> bool:
        return True

    @property
    def _active_channel(self) -> str:
        return "gfp"

    @property
    def _active_val_col(self) -> str:
        return "gfp_mean_intensity"

    @property
    def _active_metric(self) -> str:
        return "mean_intensity"

    @property
    def _app_state(self):
        """A real ``AppState`` mirroring this MockApp's current fields.

        Controllers read state from ``app._app_state.<domain>`` after the shim
        migration. Rebuilt on every access (cheap — small dataclasses) so a
        test that mutates a MockApp field after construction (e.g.
        ``fc_vs_control_on``) is reflected the next time a controller reads it.
        """
        from review.core.app_state import AppState
        from review.features.registry import attach_feature_state
        st = AppState()
        attach_feature_state(st)
        st.channel.active_channel = "gfp"
        st.channel.active_val_col = "gfp_mean_intensity"
        st.channel.active_metric = "mean_intensity"
        st.selection.selections = self.selections
        st.selection.selected_wells = set(self.per_well_pts)
        st.dataset.well_paths = {w: w for w in self.per_well_pts}
        st.plot.use_sem = True
        # Per-FOV-replicates flag: controllers that migrated onto ``ctx.state``
        # (A8) read the toggle here instead of the ``_use_fov_spread_active``
        # method, so mirror the MockApp override field into typed state.
        st.plot.use_fov_replicates = getattr(self, "_use_fov_replicates", False)
        # Time-axis label multiplier (Properties → "Interval per timepoint").
        # Mirrored from a MockApp field for the same reason as the FOV flag
        # above: this state object is rebuilt on every access, so a test cannot
        # set it by mutating the returned AppState.
        st.plot.time_scale = getattr(self, "_time_scale", 1.0)
        st.plot.fc_vs_control_on = self.fc_vs_control_on
        # MockApp keeps a plain string as its input knob, mapped here to a
        # legacy reference — resolved by the precedence a pre-ControlRef
        # document was saved under, which is exactly what these fixtures
        # have always meant. Tests that care about the well-vs-set
        # distinction set ``st.plot.fc_control`` to a concrete ref.
        from review.domain.control_ref import ControlRef
        st.plot.fc_control = ControlRef.legacy(self.fc_control_label)
        st.plot.fc_vs_t0_on = self.fc_vs_t0_on
        st.plot.fc_baseline_tp = self.fc_baseline_tp
        # ``fc_op`` is the legacy single-op back-compat alias; setting it
        # fans out to both axes. The explicit ``fc_op_ctrl`` / ``fc_op_t0``
        # MockApp fields override afterwards when the test sets them.
        st.plot.fc_op = self.fc_op
        st.plot.fc_op_ctrl = self.fc_op_ctrl if self.fc_op_ctrl != "ratio" else st.plot.fc_op_ctrl
        st.plot.fc_op_t0 = self.fc_op_t0 if self.fc_op_t0 != "ratio" else st.plot.fc_op_t0
        st.plot.fc_order = self.fc_order
        st.plot.bar_order = getattr(self, "_bar_order", None)
        st.plot.line_order_rsets = getattr(self, "_line_order_rsets", [])
        st.plot.line_order_wells = getattr(self, "_line_order_wells", [])
        return st

    @property
    def _ctx(self):
        """A minimal ``ViewerContext``-shaped bundle over this MockApp.

        The ctx-native stats leaf (``aggregate_well`` / ``aggregate_group`` /
        ``_thresh_on_col``, A8 R-leaf) reads ``ctx.app`` for the pure-logic
        aggregation delegate, ``ctx.state`` for the typed slices, and
        ``ctx.runtime`` for the scatter/cell-gating gate flags. A SimpleNamespace
        is enough — the MockApp aggregation path is delegate-driven, so
        ``get_rows(ctx)`` is never reached here.
        """
        from types import SimpleNamespace
        from review.core.app_runtime import AppRuntime
        # ``notify`` is on the real ``ViewerContext`` unconditionally, and
        # renderers reach it to explain a shortfall — a bar plot that declines
        # to draw its significance brackets says why through
        # ``ctx.notify.set_status``. Leaving it off made this stand-in the one
        # place that path could not run, which is the fixture-diverges-from-
        # production trap: a test proving a renderer survives a stripped build
        # instead proved it survives a ctx no build ever has.
        return SimpleNamespace(app=self, state=self._app_state,
                               runtime=AppRuntime(self),
                               notify=SimpleNamespace(
                                   set_status=lambda *_a, **_k: None))

    @property
    def _selected_wells(self):
        return set(self.per_well_pts)

    def _rep_sets_active(self):
        from review.domain.batch_models import ReplicateSet
        out = []
        for s in self.selections:
            if s.get("hidden"):
                continue
            wells = [w for w in (s.get("wells") or []) if w in self._well_paths]
            if wells:
                out.append(ReplicateSet(s.get("name") or "", wells))
        return out

    def _parse_rc(self, label: str):
        # Sort wells by (row letter, col number). Good enough for "A01"-style.
        if not label:
            return (0, 0)
        return (label[0], int(label[1:]) if label[1:].isdigit() else 0)

    def _bar_current_keys(self):
        active_rsets = self._rep_sets_active()
        if active_rsets:
            return [r.name for r in active_rsets]
        return sorted(self.per_well_pts, key=self._parse_rc)

    def _rank_color_well(self, label: str) -> str:
        return "#888888"

    def _rank_color_rset(self, rset) -> str:
        return "#888888"

    def _replicate_display_label(self, rset) -> str:
        return rset.name

    def _bar_well_display_label(self, label: str) -> str:
        return label

    def _well_display_label(self, label: str) -> str:
        return label

    def _selected_labels(self):
        return list(self.per_well_pts)


@pytest.fixture
def mock_app():
    """Mock app with two rep-sets (A01/A02 → CTRL, B01/B02 → TREAT) and
    one solo well C01. The control rep-set means are 100 across time so
    fold-change ratios are easy to verify."""
    pts = {
        "A01": [make_agg(0.0, 100.0), make_agg(1.0, 100.0), make_agg(2.0, 100.0)],
        "A02": [make_agg(0.0, 100.0), make_agg(1.0, 100.0), make_agg(2.0, 100.0)],
        "B01": [make_agg(0.0, 100.0), make_agg(1.0, 200.0), make_agg(2.0, 400.0)],
        "B02": [make_agg(0.0, 100.0), make_agg(1.0, 200.0), make_agg(2.0, 400.0)],
        "C01": [make_agg(0.0, 50.0), make_agg(1.0, 100.0), make_agg(2.0, 200.0)],
    }
    selections = [
        {"name": "CTRL", "wells": ["A01", "A02"], "hidden": False},
        {"name": "TREAT", "wells": ["B01", "B02"], "hidden": False},
    ]
    return MockApp(per_well_pts=pts, selections=selections)


# ── No modal dialogs, ever ───────────────────────────────────────────────────
#
# A modal Qt dialog under the offscreen QPA waits for a click that will never
# come. That is not a slow test — it is an unkillable one: the block happens
# inside Qt's C++ event loop, where pytest's signal-based ``--timeout`` cannot
# reach it. The run can then only end at ``scripts/test_slow.sh``'s wall-clock
# ceiling, which kills the process before pytest writes its JUnit report, so a
# whole batch reports as failed, its innocent batch-mate goes down with it, and
# the rest of the hanging file never runs at all.
#
# ``tests/test_sample_def_autosave.py`` did exactly this by calling
# ``labels_apply_affix`` (which prompts through ``ask_name_dialog``) unpatched,
# and it went unnoticed for as long as the slow lane went unrun. The app has ~65
# such entry points, so relying on nobody ever reaching one is not a plan.
#
# So every dialog opener raises instead. A test that means to exercise a dialog
# path patches the specific call itself — its ``monkeypatch`` is applied after
# this fixture and wins. Everything else gets a named, instant failure that
# points at the call site, instead of a hang nobody can attribute.

_MODAL_CALLS = (
    ("PySide6.QtWidgets", "QMessageBox",
     ("question", "warning", "information", "critical", "about", "aboutQt")),
    ("PySide6.QtWidgets", "QInputDialog",
     ("getText", "getInt", "getDouble", "getItem", "getMultiLineText")),
    ("PySide6.QtWidgets", "QFileDialog",
     ("getOpenFileName", "getOpenFileNames", "getSaveFileName",
      "getExistingDirectory")),
    ("PySide6.QtWidgets", "QColorDialog", ("getColor",)),
    ("PySide6.QtWidgets", "QFontDialog", ("getFont",)),
    ("PySide6.QtWidgets", "QDialog", ("exec", "exec_")),
    # A context menu blocks in Qt's C++ event loop exactly as a dialog does,
    # and offscreen it never gets the click that would close it. ``QMenu.exec``
    # itself cannot be patched — Shiboken exposes it as a static/instance
    # overload, so assigning to the class attribute writes something instance
    # lookup ignores, and the entry would sit here doing nothing. Every call
    # site goes through ``widgets/menu_exec.py`` instead, which is ordinary
    # Python; ``tests/test_menu_exec_seam.py`` fails on any raw call.
    ("widgets.menu_exec", None, ("exec_menu",)),
)


@pytest.fixture(scope="session")
def _autouse_scratch_root(tmp_path_factory):
    """One directory per session under which the autouse fixtures below make
    their per-test scratch directories.

    They must not use ``tmp_path`` or ``tmp_path_factory.mktemp``. Both create a
    *numbered* directory, and pytest picks the number by listing every entry
    already in the base temp directory — so each call costs time proportional
    to the number of directories the session has made so far. An autouse
    fixture calls it once per test, which makes the lane's total setup time
    quadratic in its test count: measured, two ``mktemp`` calls cost 0.2 ms at
    the first test, 16 ms at the 3,000th and 30 ms at the 6,000th, and across
    the ~10,000-test lane setup came to 316 s against 259 s spent in the tests
    themselves. ``tempfile.mkdtemp`` under a fixed root costs the same at the
    last test as at the first. ``test_the_fast_lane_stays_fast.py`` holds it.
    """
    return tmp_path_factory.mktemp("autouse")


def _scratch_dir(root, prefix: str):
    from pathlib import Path
    import tempfile
    return Path(tempfile.mkdtemp(prefix=prefix + "-", dir=root))


@pytest.fixture(scope="session", autouse=True)
def _session_settings_go_to_a_scratch_file(_autouse_scratch_root):
    """The same redirect as the fixture below, for what is built *before* it.

    The per-test redirect is a function-scoped fixture, and pytest sets up a
    module- or session-scoped fixture before any function-scoped one. A window
    a test file builds once for all its tests (``test_phone_layout_app.py``'s
    ``win``) was therefore constructed against the developer's real store —
    and ``PhoneShell`` keeps the ``app_settings`` it is handed at construction.
    A ``phone_text_size=L`` left in ``~/.config/AllWell/AllWellApp.conf`` by
    running the app made that file's first test read a UI scale 1.13 times the
    expected one, and the half-finished switch it left behind failed the next.
    """
    from PySide6.QtCore import QSettings

    from core import app_settings as app_settings_module

    scratch = _scratch_dir(_autouse_scratch_root, "qsettings-session") / "AllWellApp.ini"
    mp = pytest.MonkeyPatch()
    mp.setattr(app_settings_module, "app_settings",
               lambda: QSettings(str(scratch), QSettings.IniFormat))
    yield scratch
    mp.undo()


@pytest.fixture(autouse=True)
def _settings_go_to_a_scratch_file(_autouse_scratch_root, monkeypatch):
    """No test writes the developer's real ``~/.config/AllWell/AllWellApp.conf``.

    ``core/recent_datasets``' own module docstring says the store is written the
    way it is precisely so no test mutates the machine it runs on — "a test that
    mutates the machine it runs on is not a test anyone will run twice". It did
    anyway: every full-app load test reaches ``_remember_if_it_loaded``, and a
    reviewer found ten entries in the real file after one run, enough to evict a
    developer's actual history through the ten-entry cap.

    Patched at ``core.app_settings.app_settings``, which that module calls the
    one door onto this store. ``QSettings.setPath`` was tried first and does not
    hold: with the default format already resolved, a full-app run still wrote
    the real path — measured, not assumed. Patching the door is also what the
    one broken test in this area got wrong in the other direction, aiming its
    stub at ``ctx.window._qsettings``, which nothing reads.

    A fresh ``QSettings`` per test, so a store written by one test is not read
    by the next — the isolation the ``recent_datasets`` tests build by hand, now
    true of every test including the full-app ones.
    """
    from PySide6.QtCore import QSettings

    from core import app_settings as app_settings_module

    scratch = _scratch_dir(_autouse_scratch_root, "qsettings") / "AllWellApp.ini"
    monkeypatch.setattr(
        app_settings_module, "app_settings",
        lambda: QSettings(str(scratch), QSettings.IniFormat),
    )
    yield scratch


@pytest.fixture(autouse=True)
def _scan_cache_goes_to_a_scratch_directory(_autouse_scratch_root, monkeypatch):
    """No test reads or writes the developer's real CZI scan cache.

    ``pipeline.scan_cache`` remembers a plate's parsed headers under
    ``~/.cache/allwell/czi-scans`` so that reopening a folder costs no parsing.
    Left alone, every test that scans a fixture plate would write there, and —
    worse — a test that means to measure a *cold* scan would get a hit from
    whatever an earlier test in the same session, or an earlier run on the same
    machine, happened to leave behind. Read counts are how most of the scan's
    tests assert anything, so that is the difference between a suite that
    measures the reader and one that measures the cache directory.

    A fresh directory per test rather than switching the cache off: with it
    off, the load and save on every scan path would be dead code in the lane
    and only the cache's own tests would ever exercise them.
    """
    monkeypatch.setenv("ALLWELL_SCAN_CACHE",
                       str(_scratch_dir(_autouse_scratch_root, "czi-scans")))


@pytest.fixture(scope="session", autouse=True)
def _session_pipeline_scratch(_autouse_scratch_root):
    """The same isolation for what runs before any test's own fixtures: a module- or session-scoped fixture that
    runs the pipeline (a whole nanowell run, built once for a file) is set up before the per-test fixture below,
    so it extracted into ``~/.allwell/scratch`` — shared by every xdist worker, which then deleted each other's
    ``_tmp_extract_A01`` mid-run (``FileNotFoundError`` on an extracted tile). The session root is per worker,
    because pytest gives each worker its own base temp directory."""
    previous = os.environ.get("ALLWELL_SCRATCH_DIR")
    os.environ["ALLWELL_SCRATCH_DIR"] = str(_scratch_dir(_autouse_scratch_root, "session-pipeline-scratch"))
    yield
    if previous is None:
        os.environ.pop("ALLWELL_SCRATCH_DIR", None)
    else:
        os.environ["ALLWELL_SCRATCH_DIR"] = previous


@pytest.fixture(scope="session", autouse=True)
def _app_files_go_to_a_scratch_directory(_autouse_scratch_root):
    """No test writes into the developer's real app folder (``util.state_dir.gui_state_dir``:
    ``~/.allwell`` or ``%LOCALAPPDATA%\\allwell``). Cell-pool spills, Batch Export staging, the font cache and
    the storage dialog's survey all go there, and the cell pool's start-up sweep and the storage dialog's clear
    both delete in it — on a developer's machine that is the same folder their running app uses. One folder per
    worker for the session, as ``_session_pipeline_scratch`` does, rather than one per test: what lands there is
    owned per process (``owner.pid``), and a numbered directory per test is the quadratic setup cost rule 4 of
    CLAUDE.md §2 forbids. A test about the folder's own resolution unsets the variable itself
    (``tests/test_local_storage.py``)."""
    previous = os.environ.get("ALLWELL_STATE_DIR")
    os.environ["ALLWELL_STATE_DIR"] = str(_scratch_dir(_autouse_scratch_root, "app-state"))
    yield
    if previous is None:
        os.environ.pop("ALLWELL_STATE_DIR", None)
    else:
        os.environ["ALLWELL_STATE_DIR"] = previous


@pytest.fixture(scope="session", autouse=True)
def _the_suite_runs_as_the_desktop_app():
    """Every test runs as the desktop app does (``ALLWELL_DESKTOP=1``,
    ``util.state_dir.on_the_desktop``), from the first test on.

    ``allwell.py`` sets the variable at import, so without this a worker's
    answer to "where is the default scratch / scan cache" would change part-way
    through the session, at whichever test first imported the app. A test about
    the remote-host rules unsets it itself (``tests/test_one_app_folder.py``).
    """
    previous = os.environ.get("ALLWELL_DESKTOP")
    os.environ["ALLWELL_DESKTOP"] = "1"
    yield
    if previous is None:
        os.environ.pop("ALLWELL_DESKTOP", None)
    else:
        os.environ["ALLWELL_DESKTOP"] = previous


@pytest.fixture(autouse=True)
def _pipeline_scratch_goes_to_a_scratch_directory(_autouse_scratch_root, monkeypatch):
    """No test extracts a well into the developer's real ``~/.allwell/scratch``.

    ``pipeline.io.scratch_base_for`` defaults there, and the extraction directory used to be named for the well
    alone (``_tmp_extract_<well>``) — so two tests processing ``A01`` at the same moment shared one directory,
    each deleting the other's images out from under it. It now carries the plate's stamp too
    (``pipeline.fov_checkpoint.extract_dir_for``), and a test still gets a scratch of its own, so nothing it
    leaves behind reaches another test or the developer's real folder. That happened whenever two lanes ran at once, and it is
    what every test would do to its neighbour under the parallel lane (``scripts/test.sh``, pytest-xdist).
    A test that means to measure the default resolution unsets the variable itself (``test_scratch_base.py``).
    """
    monkeypatch.setenv("ALLWELL_SCRATCH_DIR", str(_scratch_dir(_autouse_scratch_root, "pipeline-scratch")))


class ModalDialogInTest(AssertionError):
    """A test reached a modal dialog. See the note above ``_MODAL_CALLS``."""


@pytest.fixture(autouse=True)
def _no_modal_dialogs(monkeypatch):
    pytest.importorskip("PySide6")
    import importlib

    for mod_name, cls_name, methods in _MODAL_CALLS:
        try:
            mod = importlib.import_module(mod_name)
            # ``cls_name is None`` means the entry names module-level functions
            # rather than a class's methods — the menu seam is one.
            cls = mod if cls_name is None else getattr(mod, cls_name)
        except (ImportError, AttributeError):  # pragma: no cover - Qt build skew
            continue
        for method in methods:
            if not hasattr(cls, method):
                continue

            def _blocked(*_a, _c=cls_name or mod_name, _m=method, **_kw):
                raise ModalDialogInTest(
                    f"{_c}.{_m}() opened a modal dialog. Under the offscreen QPA "
                    "it would block forever and pytest's signal timeout cannot "
                    "interrupt it. Patch this call in the test with the answer "
                    "the user would give (see tests/conftest.py::_no_modal_dialogs)."
                )

            monkeypatch.setattr(cls, method, _blocked, raising=False)


# ── Headless Qt fixtures ─────────────────────────────────────────────────────
#
# These construct a real ``ReviewApp`` on the offscreen Qt platform. They
# are the foundation for structural-refactor verification: nothing exercised
# ``runtime_app.py`` before this harness existed.

@pytest.fixture
def run_refusals(monkeypatch):
    """What each refused Run / + Queue press on the Analyze form led with.

    The form reports every problem at once, under the Run button
    (``analyze.run_problems``); it used to raise only the first, in a modal
    dialog, and tests recorded those dialogs. This records the same thing —
    the first problem of each refused press, as ``(title, message)`` — so a
    test can keep asking ``refusals[-1]`` about the press it just made.
    """
    import analyze.run_problems as rp

    seen: list[tuple[str, str]] = []
    original = rp.AnalyzeRunProblemsMixin._report_run_problems

    def _record(self, problems):
        if problems:
            seen.append((problems[0].title, problems[0].message))
        return original(self, problems)

    monkeypatch.setattr(rp.AnalyzeRunProblemsMixin, "_report_run_problems", _record)
    return seen


@pytest.fixture
def tracked_dataset(tmp_path):
    """The small tracked dataset every Review-side test of cell tracking uses (``tests/fixtures/tracked_dataset.py``).

    Plain and not autouse, so it may take ``tmp_path`` (CLAUDE.md §2, rule 4).
    """
    from tests.fixtures.tracked_dataset import build_tracked_dataset
    return build_tracked_dataset(tmp_path / "tracked_dataset")


@pytest.fixture
def mini_dataset(tmp_path):
    """Materialise the deterministic mini dataset; returns its directory."""
    from tests.fixtures.mini_dataset import build_mini_dataset
    return build_mini_dataset(tmp_path / "mini_dataset")


@pytest.fixture
def viewer_app(qtbot):
    """A freshly-constructed, un-loaded ``ReviewApp``.

    Lazy centre tabs are NOT drained — callers that need every tab built
    should call ``app._drain_pending_centre_builders()`` (the smoke test
    for the drain itself depends on starting from the un-drained state).
    """
    from review.runtime_app import ReviewApp
    app = ReviewApp()
    qtbot.addWidget(app)
    return app


@pytest.fixture
def loaded_app(viewer_app, mini_dataset):
    """``ReviewApp`` with the mini dataset loaded (and all tabs drained —
    ``_load_path`` drains pending centre builders as part of loading)."""
    viewer_app._load_path(mini_dataset)
    return viewer_app


@pytest.fixture
def shell_ctx(qtbot, mini_dataset):
    """``(ctx, window)`` — the mini dataset loaded into a minimal shell.

    A production ``ViewerContext`` around a bare ``QMainWindow``, with no
    ``ReviewApp``: about 300 QObjects against the full app's 4,300, and no
    ``slow`` mark, because nothing here is retained the way a ``ReviewApp`` is.
    For a test whose subject is one feature — build its tab into a frame
    against ``ctx`` and drive it. A test whose subject is the shell (loading,
    persistence, navigation, the sidebar) keeps ``loaded_app``.
    See ``tests/_minimal_shell.py``.
    """
    from tests._minimal_shell import load_dataset, minimal_shell
    ctx, window = minimal_shell(qtbot)
    load_dataset(ctx, mini_dataset)
    return ctx, window


@pytest.fixture
def image_table_app(loaded_app):
    """``loaded_app`` with the Image Table sub-tab actually built.

    The Image Table is a lazy *sub*-tab of Image Browser: draining the centre
    builders constructs the Image Browser parent with its default sub-tab
    (Segmentation), so the Image Table's widgets (``_image_table_selector_grid``,
    ``_image_table_zoom_lbl``, …) are only created when its sub-tab is first
    shown. Tests that drive the Image Table controller need those widgets, so
    build the sub-tab explicitly here.
    """
    from review.features.image_browser.controller import build_image_browser_subtab
    app = loaded_app
    # Image Browser is a lazy-only centre tab (built on first user click, not by
    # the background drain), so force its parent build, then the sub-tab.
    build_pending = app._ctx.runtime.centre.build_pending
    if build_pending is not None:
        build_pending("Image Browser")
    sub = app._ctx.runtime.image_browser.subtabs
    assert sub is not None, "Image Browser parent tab was not built"
    idx = next((i for i in range(sub.count())
                if sub.tabText(i) == "Image Table"), None)
    assert idx is not None, "Image Table sub-tab not found"
    build_image_browser_subtab(app._ctx, idx)
    return app


@pytest.fixture
def mini_dataset_shape(tmp_path):
    """Mini dataset that additionally carries per-cell shape-feature columns."""
    from tests.fixtures.mini_dataset import build_mini_dataset
    return build_mini_dataset(tmp_path / "mini_dataset_shape", with_shape=True)


@pytest.fixture
def loaded_app_shape(viewer_app, mini_dataset_shape):
    """``ReviewApp`` loaded with the shape-feature mini dataset."""
    viewer_app._load_path(mini_dataset_shape)
    return viewer_app


@pytest.fixture
def mini_dataset_smfish(tmp_path):
    """Mini dataset carrying a ``<channel>_smfish_count`` column.

    The state a dataset is in after the smFISH tab has applied a global
    threshold and written its per-cell tallies back into the per-well CSVs.
    The count channel also has an intensity column, so the two ON cutoffs it
    now carries can be shown to be independent of each other.
    """
    from tests.fixtures.mini_dataset import build_mini_dataset
    return build_mini_dataset(tmp_path / "mini_dataset_smfish", with_smfish=True)


@pytest.fixture
def loaded_app_smfish(viewer_app, mini_dataset_smfish):
    """``ReviewApp`` loaded with the smFISH-count mini dataset."""
    viewer_app._load_path(mini_dataset_smfish)
    return viewer_app


@pytest.fixture
def mini_dataset_multifov(tmp_path):
    """Mini dataset with 3 FOVs per well/timepoint (per-FOV means differ) so the
    FOV-as-replicate stats path can be exercised."""
    from tests.fixtures.mini_dataset import build_mini_dataset
    return build_mini_dataset(tmp_path / "mini_dataset_multifov", n_fovs=3)


@pytest.fixture
def loaded_app_multifov(viewer_app, mini_dataset_multifov):
    """``ReviewApp`` loaded with the multi-FOV mini dataset."""
    viewer_app._load_path(mini_dataset_multifov)
    return viewer_app


# ── No real network tools ────────────────────────────────────────────────────

#: Binaries that reach another host. A fast-lane test that spawns one either
#: hangs on a connect timeout or sits through the transfer layer's retry
#: backoff, and on a machine with the binary present it is a test going to the
#: network. Sixteen fast-lane tests did, against host aliases (``h``,
#: ``test-host``) that exist nowhere. Four of them cost 14.0 s apiece:
#: ``_rsync_with_retry`` treats the spawn failing as transient and makes three
#: attempts with 2 + 4 + 8 s of ``time.sleep`` between them, so the price is
#: the same whether the host is unreachable or ``rsync`` is not installed.
_NETWORK_BINARIES = frozenset({"rsync", "ssh", "scp", "sftp"})


class NetworkToolInTest(BaseException):
    """A test spawned a real network binary. See ``_no_real_network_tools``.

    Derived from ``BaseException`` rather than ``Exception`` on purpose. The
    transfer layer is built to survive a flaky network, so it catches broadly
    and retries: ``_rsync_with_retry`` swallows ``OSError`` and loops, and
    ``pull_small_file`` answers ``False`` for every failure by design. A guard
    the code under test is engineered to absorb reports nothing and changes
    nothing, which is worse than no guard at all.
    """


@pytest.fixture(autouse=True)
def _no_real_network_tools(monkeypatch):
    """Fail a test that shells out to ``rsync`` / ``ssh`` / ``scp`` / ``sftp``.

    The remote layer's tests drive real code paths with the transport mocked
    at one seam or another, and it is easy to leave a second seam open: the
    settings-marker pull and the CSV listing are both a level below the
    ``Fetcher._rsync`` / ``_rsync_glob`` methods the tests patch, so they went
    to the real binaries. That is slow, and it is a test reaching the network
    from CI — patch the seam the code actually uses instead.

    Hooked at ``Popen.__init__`` rather than on ``subprocess.run``, because
    ``run``, ``check_output`` and ``check_call`` all construct a ``Popen``, and
    a module that did ``from subprocess import run`` would slip past a patch on
    the attribute. Spawning anything else — the interpreter itself, a shell —
    is untouched.
    """
    import subprocess

    original = subprocess.Popen.__init__

    def guarded(self, args, *rest, **kwargs):
        argv = args
        if isinstance(argv, (str, bytes, os.PathLike)):
            argv = [argv]
        name = os.path.basename(os.fsdecode(argv[0])) if argv else ""
        # `rsync --version` is how `resolve_rsync_binary` finds a usable
        # binary. It is local, it is instant, and it reaches nobody.
        probe = [os.fsdecode(a) for a in argv[1:]] == ["--version"]
        if name in _NETWORK_BINARIES and not probe:
            raise NetworkToolInTest(
                f"this test spawned {name!r}, which reaches another host. It "
                "will hang on a connect timeout or sit through the transfer "
                "layer's retry backoff, and in CI it is a test going to the "
                "network. Patch the seam the code under test calls — "
                "`Fetcher._pull_settings_marker`, `Fetcher._list_remote_glob`, "
                "`services.remote_transport.pull_small_file` — rather than "
                "letting the call reach the binary "
                "(see tests/conftest.py::_no_real_network_tools). "
                f"argv: {list(argv)!r}")
        return original(self, args, *rest, **kwargs)

    monkeypatch.setattr(subprocess.Popen, "__init__", guarded)


@pytest.fixture
def launch_script_written(monkeypatch):
    """A batched run's launch script is written without an ssh: the call records ``(pidfile, script)`` and returns
    the path it would have written.

    The tests that drive ``_BatchedRemoteProcess._launch_driver`` patch ``subprocess.Popen`` for the driver's own ssh;
    the write that comes first (``services.remote_launch_script``) is another ssh, which must not reach the binary.
    ``tests/test_launch_script.py`` drives the write itself, through the transport seam, and does not use this.
    The list is the fixture's value.
    """
    from services import remote_launch_script, remote_process

    class Written(list):
        """``(pidfile, script)`` per write. ``install`` patches again after a test's own ``monkeypatch.undo()``.

        ``commands`` is ``(path, script, command)`` per ``launch_command`` the run built: the line it then spawns."""

        def __init__(self) -> None:
            super().__init__()
            self.commands: list[tuple[str, str, str]] = []

        def install(self, patcher) -> None:
            def record(host, remote_pidfile, script):
                self.append((remote_pidfile, script))
                return remote_launch_script.launch_script_path(remote_pidfile)

            real_command = remote_launch_script.launch_command

            def command(path, script):
                out = real_command(path, script)
                self.commands.append((path, script, out))
                return out

            patcher.setattr(remote_process, "write_launch_script", record)
            patcher.setattr(remote_process, "launch_command", command)

    written = Written()
    written.install(monkeypatch)
    yield written
    # Every script a run wrote was launched by the command made for it: a run that wrote the script and then sent
    # the composed command some other way (the old line) built no such command.
    for pidfile, script in written:
        path = remote_launch_script.launch_script_path(pidfile)
        assert (path, script) in [(p, s) for p, s, _c in written.commands], (
            f"the script written to {path} was never launched through launch_command")


@pytest.fixture
def offline_transport(monkeypatch):
    """Answer the remote layer's ssh/rsync primitives as an unreachable host.

    The remote tests drive real ``RemoteRunner`` / ``Fetcher`` code with the
    transport patched one seam at a time, and the seams below the patched one
    went to the binaries: ``_verify_local_manifest`` lists the remote's
    completed wells over ssh, and ``_fetch_one`` pulls a settings marker with
    rsync. Sixteen fast-lane tests reached the network that way, and the four
    that reached ``rsync`` paid the transfer layer's 2 + 4 + 8 s retry backoff
    for it — 56 s of the lane.

    What they got from those calls was a failure, because there is no host
    called ``h`` or ``test-host``; this states that answer instead of
    discovering it. A test that needs a *successful* remote answer patches the
    same seam itself, and its patch wins over this one.

    Modules opt in with ``pytestmark = pytest.mark.usefixtures(...)`` rather
    than this being autouse, so a test that means to exercise the real binary
    against a real host still can.
    """
    import subprocess

    from services import remote_transport

    def unreachable_script(self, script: str, *, check: bool):
        cmd = ["ssh", "<offline in tests>"]
        if check:
            raise subprocess.CalledProcessError(255, cmd, "", _OFFLINE_STDERR)
        return subprocess.CompletedProcess(cmd, 255, "", _OFFLINE_STDERR)

    monkeypatch.setattr(remote_upload.DatasetCache, "_ssh_script",
                        unreachable_script)
    # The Fetcher's CSV listing runs its own ssh rather than going through
    # `DatasetCache`, so patching the one above does not cover it. ``None``
    # paths are what a failed listing produces (`services.remote_listing`):
    # the remote's contents are unknown, which is not the same answer as an
    # empty list — and a `None` total is "the size is unknown, draw no dial".
    monkeypatch.setattr(remote_fetch.Fetcher, "_list_remote_glob",
                        lambda self, src_glob: (src_glob.split(":", 1)[0], None, None))
    # Compressing a well's plain CSVs before they move is its own ssh; an
    # unreachable host leaves them as they are, which is what a failed script
    # does in production too (the CSV is then fetched uncompressed).
    monkeypatch.setattr(remote_fetch, "compress_remote_csvs",
                        lambda host, remote_output_dir, well, log: None)

    # `pull_small_file` answers False for every failure by design — that is
    # already the documented shape of "the file did not come back".
    monkeypatch.setattr(remote_transport, "pull_small_file",
                        lambda *a, **k: False)
    # `remote_fetch` imports the name, so it holds its own reference and the
    # patch above does not reach the Fetcher's call. Both are set: the one the
    # caller under test actually reads, and the definition, so a module that
    # starts importing it later is covered too.
    monkeypatch.setattr(remote_fetch, "pull_small_file",
                        lambda *a, **k: False)


#: What ssh prints when the alias does not resolve. The tests that used to
#: spawn it really did get this.
_OFFLINE_STDERR = "ssh: Could not resolve hostname: Name or service not known"


# ── Widget reaping ───────────────────────────────────────────────────────────

def _cpp_id(widget) -> int | None:
    """Address of a widget's C++ object, or ``None`` if it has already gone.

    Identity has to come from the C++ side. A ``QWidget`` whose C++ half has
    been deleted still has a live Python wrapper, and calling anything on that
    wrapper — including ``id()``'s neighbours like ``==`` — is what raises
    ``RuntimeError: Internal C++ object already deleted``. The address is
    stable for the object's lifetime and is safe to read while it lives.
    """
    import shiboken6

    if not shiboken6.isValid(widget):
        return None
    return shiboken6.getCppPointer(widget)[0]


#: How long the widget reaper waits for each thread a test left running.
_THREAD_JOIN_SECONDS = 2.0


def _is_a_pending_timer(thread) -> bool:
    """A ``threading.Timer`` that has not finished: its function runs at the end
    of its own interval, so waiting a bounded time here neither stops it nor
    makes it fire sooner — it only costs the test the bound."""
    return isinstance(thread, threading.Timer) and not thread.finished.is_set()


def _close_pyplot_figures_being_reaped(before: frozenset) -> None:
    """Let pyplot close the figures whose windows the reaper is about to delete.

    ``widgets/plot_card.py`` switches matplotlib to QtAgg when it is imported, so a test that later draws through
    ``plt.figure()`` in the same worker gets a Qt figure window — a top-level the reaper deletes — while pyplot's
    figure registry still holds its manager. The next ``matplotlib.use("Agg")`` in that worker then closes every
    figure, reaches the deleted toolbar, and raises ``RuntimeError: Internal C++ object (NavigationToolbar2QT)
    already deleted`` — in whichever test happens to come next, so it read as twelve unrelated failures in CI and
    passed in a local run that put the files on different workers. Closed through pyplot first, the manager is
    gone from the registry before its window is.
    """
    import sys

    helpers = sys.modules.get("matplotlib._pylab_helpers")
    if helpers is None:
        return
    for manager in list(helpers.Gcf.get_all_fig_managers()):
        window = getattr(manager, "window", None)
        addr = _cpp_id(window) if window is not None else None
        if addr is not None and addr not in before:
            helpers.Gcf.destroy(manager)


@pytest.fixture(scope="module", autouse=True)
def _a_file_gives_the_application_style_sheet_back(request):
    """Put the application's style sheet back to what it was before the file, when the file ends.

    Dozens of files apply ``theme.qss()`` to the ``QApplication`` for a module fixture, or from a test's own
    ``finally``, and a few leave it there (``test_a_focused_button_shows_a_ring.py``'s ``palette`` fixture ends by
    applying the blue theme's sheet). The fast lane runs whole files one after another in a worker, so the next
    file's widgets were laid out under a sheet it never asked for. That is how
    ``test_analyze_phone_view.py::test_progress_on_a_short_screen_fits_the_page_without_scrolling`` (bare-sheet floor
    520 px; 541 px under the application's sheet) failed in every full local lane while passing alone.

    The restore is per *file*, not per test, because several files apply the sheet in a module-scoped fixture and
    rely on it for all their tests. It runs after that file's own fixtures and per-test reaping (a module-scoped
    autouse fixture is set up first, so torn down last), which matters: clearing the sheet while a widget it styled is
    alive, then setting a sheet again, is the crash ``test_no_test_clears_the_application_sheet.py`` describes. A file
    holding a ``slow`` full-app test is left alone, since its ``ReviewApp`` is never reaped (see the reaper below).
    Before any ``QApplication`` exists the sheet is empty, which is what a file that creates one starts from.
    """
    try:
        from PySide6.QtWidgets import QApplication
    except ImportError:      # pragma: no cover - no Qt in this environment
        yield
        return
    app = QApplication.instance()
    before = "" if app is None else app.styleSheet()
    yield
    app = QApplication.instance()
    if app is None or app.styleSheet() == before:
        return
    module = request.module
    if any(item.get_closest_marker("slow") is not None
           for item in request.session.items if getattr(item, "module", None) is module):
        return
    app.setStyleSheet(before)


def _colour_tokens() -> dict | None:
    """The colour tokens now on ``ui.theme.Colors`` (the active palette), or ``None`` if ``ui.theme`` was never imported.

    ``theme.apply_theme`` writes the palette onto the class's attributes, process-wide, so a test that applies the grey
    palette and does not put the blue baseline back leaves every later test on the worker drawing grey. One shallow copy
    of a ~200-entry ``vars()``, about ten microseconds, and it sees a palette applied by name, one a startup helper
    applied, and a token set by hand alike."""
    theme = sys.modules.get("ui.theme")
    if theme is None:
        return None
    return {k: v for k, v in vars(theme.Colors).items() if not k.startswith("__") and isinstance(v, str)}


def _layout_state() -> tuple:
    """``(phone layout on, touch unit, colour tokens)``: the process-wide switches a test turns on and must turn off.

    Read only from modules already imported — a module nobody imported cannot have been changed — so a test that never
    touches the phone layout or the theme pays a few dict lookups and no import."""
    phone = sys.modules.get("core.phone_layout")
    theme = sys.modules.get("ui.theme")
    return (
        bool(phone.is_on()) if phone is not None else False,
        theme.touch_unit() if theme is not None else None,
        _colour_tokens(),
    )


def _changed_tokens(before: dict | None, after: dict | None) -> str:
    """``Colors.canvas '#0B0F17' -> '#141618'`` for the first few tokens that differ (the page ground first), or ``""``."""
    if before is None or after is None or before == after:
        return ""
    changed = [f"Colors.{k} {before.get(k)!r} -> {after.get(k)!r}"
               for k in sorted(set(before) | set(after), key=lambda k: (k != "canvas", k)) if before.get(k) != after.get(k)]
    return "; ".join(changed[:3]) + (f"; and {len(changed) - 3} more" if len(changed) > 3 else "")


def _give_layout_state_back(tokens: dict | None = None) -> None:
    """Put the switches back to the desk without notifying listeners (the widgets they would reach are being reaped), and
    the colour tokens back to *tokens* (the palette the test or file started with)."""
    phone = sys.modules.get("core.phone_layout")
    theme = sys.modules.get("ui.theme")
    if phone is not None:
        phone._state["on"] = False
    if theme is not None:
        theme.set_touch_unit(None)
        if tokens is not None:
            for name, value in tokens.items():
                if getattr(theme.Colors, name, None) != value:
                    setattr(theme.Colors, name, value)
            theme.refresh_legacy_palette()


@pytest.fixture(autouse=True)
def _a_test_leaves_the_layout_as_it_found_it(request):
    """Fail the test that leaves phone layout, the touch unit or the colour palette changed, naming it (CLAUDE.md §2,
    fast-lane rules 12 and 13).

    ``phone_layout.set_on(False)`` flips the flag and nothing else: the touch unit ``ui.theme`` adds to the application
    sheet is dropped only by ``PhoneShell.set_on(False)``. A test that ended with the bare flag reset left the touch sheet
    on, and every file run after it on the same worker laid out under phone padding (a button row of 395 px where 264
    were free) while passing alone. The palette is the same kind of state: ``theme.apply_theme`` / ``apply_startup_palette``
    write the grey palette onto ``Colors``, and a fixture that did not apply the blue baseline again left two later files
    reading ``#141618`` where they expected ``#0B0F17``. The failure turns up in the victim, files away from the cause, so
    the leak is caught where it is made: this fixture compares the state at the end of each test with the state at its
    start, fails the test that changed it, and then restores the desk so one leak is one failure and not a failure in every
    test after it.

    Relative to the start, not absolute, so a module-scoped fixture that holds phone layout or a palette for a whole file
    is not reported against each of its tests (a module-scoped fixture is set up before this one and torn down after it).
    The cost is a few ``sys.modules`` lookups, two attribute reads and one shallow copy of the colour tokens per test."""
    before = _layout_state()
    yield
    after = _layout_state()
    if before[2] is None:           # the test was the first to import ui.theme: there was no palette to change
        after = (*after[:2], None)
    if after == before:
        return
    _give_layout_state_back(before[2])
    palette = _changed_tokens(before[2], after[2])
    pytest.fail(
        f"{request.node.nodeid} left the layout changed: phone layout {before[0]} -> {after[0]}, touch unit "
        f"{before[1]} -> {after[1]}, palette {palette or 'unchanged'}. Leave through the shell (PhoneShell.set_on(False)), "
        "not only phone_layout.set_on(False): the touch sheet stays on the application and the next files on this worker "
        "are laid out under it; and put the palette back (theme.apply_theme('blue')) after applying one.",
        pytrace=False)


def _visible_window_addresses() -> frozenset:
    """C++ addresses of the visible top-level windows right now (empty before any ``QApplication`` exists)."""
    try:
        from PySide6.QtWidgets import QApplication
    except ImportError:      # pragma: no cover - no Qt in this environment
        return frozenset()
    app = QApplication.instance()
    if app is None:
        return frozenset()
    return frozenset(a for a in (_cpp_id(w) for w in app.topLevelWidgets() if w.isVisible()) if a is not None)


def _hide_windows_this_file_left_visible(before: frozenset) -> list[str]:
    """Hide each parentless top-level window that is visible now and was not when the file started; return their class names.

    A module-scoped fixture is out of the per-test reaper's reach (the reaper keeps whatever existed when its test began,
    which includes a module fixture's window), so a fixture that showed a window and never closed it left that window
    visible, under the cursor, for every file after it on the worker: a later file's first window then got no Enter event
    from a pointer move (``test_a_double_click_leaves_no_button_down.py`` failed in whole-lane runs, passing alone, behind
    ``test_analyze_help_section.py``'s ``AnalyzeTab``). Hidden, not deleted: a window kept by a session fixture or a full-app
    test's object web is not freed behind its owner (``_reap_widgets_the_test_created``), only taken off the screen.
    """
    try:
        from PySide6.QtWidgets import QApplication
    except ImportError:      # pragma: no cover - no Qt in this environment
        return []
    app = QApplication.instance()
    if app is None:
        return []
    hidden = []
    for widget in list(app.topLevelWidgets()):
        addr = _cpp_id(widget)
        if addr is None or addr in before or widget.parentWidget() is not None or not widget.isVisible():
            continue
        hidden.append(type(widget).__name__)
        widget.hide()
    return hidden


@pytest.fixture(scope="module", autouse=True)
def _a_file_leaves_the_desk_layout(request):
    """At the end of a file, phone layout is off, the touch unit unset and the palette the one the file started with,
    whoever left it otherwise (a module fixture's own ``finally`` included, which the per-test check above cannot see)."""
    tokens = _colour_tokens()
    windows = _visible_window_addresses()
    yield
    left = _hide_windows_this_file_left_visible(windows)
    if left:     # hidden so later files are unaffected, and named so the leak is fixed where it is made
        import warnings
        warnings.warn(f"[window-leak] {request.node.nodeid} left visible windows at its end (hidden): {', '.join(left)}", stacklevel=1)
    state = _layout_state()
    palette = _changed_tokens(tokens, state[2])
    if state[:2] == (False, None) and not palette:
        return
    _give_layout_state_back(tokens)
    pytest.fail(f"{request.module.__name__} ended in phone layout (on={state[0]}, touch unit={state[1]}) or on another "
                f"palette ({palette or 'unchanged'}); the next file on this worker would be laid out under it.",
                pytrace=False)


@pytest.fixture(autouse=True)
def _reap_widgets_the_test_created(request):
    """Delete the top-level widgets a test leaves behind, when the test ends.

    Nothing in Qt reclaims them. A ``QWidget`` with no parent is owned by the
    application, and the fast lane runs in one process, so every widget every
    test has ever built is still alive, still registered with the
    ``QApplication``, and still matched against the style sheet. Measured on
    the forty ``tests/test_a*.py`` files alone: 93,446 live widgets by the end
    of them, 2,425 of those top-level.

    That number is not merely untidy, it is the lane's largest single cost.
    ``QApplication.setStyleSheet`` re-polishes every live widget in the
    process, so the five files that install the app sheet paid for the whole
    accumulated population each time they did it — 73 s, 63 s, 35 s, 35 s and
    9 s of setup, for fixtures that cost between 0.03 s and 0.93 s when their
    files are run on their own. Reaping brings the same call back to 0.2 s and
    takes about five minutes off the lane.

    **Only widgets the test itself created are reaped.** The snapshot is taken
    when this fixture is set up, which — because pytest instantiates
    higher-scoped fixtures first — is after any session-, module- or
    class-scoped fixture has built its widgets. Those survive, as they must:
    a module-scoped ``AnalyzeTab`` shared by seven tests is deleted out from
    under the second one otherwise, and the failure reads
    ``RuntimeError: Internal C++ object (QScrollArea) already deleted`` from a
    line that never touched it.

    The deletion is immediate (``shiboken6.delete``) rather than deferred
    (``QWidget.deleteLater``). ``deleteLater`` posts an event that only an
    event loop delivers, and the lane runs almost entirely without one, so the
    widgets would simply queue up instead — which is the state this fixture
    exists to end.

    This runs for every test, including the pure-logic ones: without PySide6
    installed, or before any test has needed a ``QApplication``, it does
    nothing at all.
    """
    if request.node.get_closest_marker("slow") is not None:
        # Never the full-app tests. Their `ReviewApp` is the object web
        # §10.4 describes — ~1,800 QObjects wired to each other by
        # signal→bound-method connections, closures holding `app`, and children
        # keeping an `_app` back-reference — and deleting its top-levels out
        # from under all of that segfaults the interpreter during teardown,
        # after the tests themselves have passed. The lane those run in is
        # short-lived processes precisely because the leak cannot be undone
        # in-process; this fixture is for the fast lane's standalone widgets.
        yield
        return

    try:
        from PySide6.QtWidgets import QApplication
    except ImportError:      # pragma: no cover - no Qt in this environment
        yield
        return

    app = QApplication.instance()
    before = frozenset() if app is None else frozenset(
        addr for addr in (_cpp_id(w) for w in app.topLevelWidgets())
        if addr is not None)
    threads_before = frozenset(threading.enumerate())

    yield

    # Let a background thread the test started finish before deleting the
    # widgets it reports to. The Analyze pane's pre-run coverage scan
    # (`aw-preflight-scan`) emits its answer from a daemon thread; a delete on
    # this thread while that emit is in flight crashes the interpreter, which
    # under xdist reads as "node down: Not properly terminated" and a worker
    # that takes its whole test file down with it. The emit's own
    # `except RuntimeError` covers a receiver that is already gone, not one
    # being deleted at that instant. Bounded, so a thread that never ends
    # costs this test seconds rather than the lane its timeout — a long-lived
    # worker (the persistence writer, a remote probe's runner) never ends, so
    # seven tests in the lane each pay the full wait.
    # A QThread shows up here as a `_DummyThread`, which cannot be joined; Qt's
    # own threads are not what this waits for.
    #
    # Nor is a `threading.Timer` still counting down. The one the app starts is
    # `services.subprocess_kill`'s 5 s SIGKILL escalation, which fires on its own
    # clock whether or not anything waits for it: joining it only made eight
    # tests in the lane pay the full bound each (16 s of worker time), and it
    # fired afterwards all the same.
    #
    # One deadline for all of them, not the bound per thread: they run side by
    # side, so each still has the whole window to finish in, and a test that
    # leaves an idle pool behind (`pipeline.nanowell_parallel`'s eight threads)
    # pays the bound once rather than eight times over (16 s for one test).
    deadline = _monotonic() + _THREAD_JOIN_SECONDS
    for thread in threading.enumerate():
        if (thread not in threads_before and thread is not threading.current_thread()
                and not isinstance(thread, threading._DummyThread)
                and not _is_a_pending_timer(thread)):
            thread.join(timeout=max(0.0, deadline - _monotonic()))

    # Re-read the instance: a test may have been the one to create it.
    app = QApplication.instance()
    if app is None:
        return
    _close_pyplot_figures_being_reaped(before)
    delete_new_windows(app, before)


def delete_new_windows(app, before: set) -> None:
    """Delete every window *app* has that is not in *before* (C++ addresses), each exactly once.

    A window with a parent goes with that parent when the parent's window is itself being deleted: a combo box's
    popup list is a top-level ``QFrame`` whose parent is the combo. Listing the windows wraps it in Python, and deleting
    its combo's window first frees it behind the wrapper's back, so deleting it afterwards is a second delete of freed
    memory — a segfault that takes a whole worker down (``tests/test_the_reaper_deletes_only_parentless_windows.py``).
    A window whose parent outlives the test (a dialog parented to a window made before it) is deleted itself, first,
    or it would be left running into the tests after it — unless it is a popup or a tooltip. A combo box's popup list
    and a menu are popups their surviving owner keeps and uses again: deleting one frees it behind the owner, and the
    owner's next use is a segfault in whichever test comes next. Such a popup is only hidden. So every choice is made,
    by asking each window its parent and its type, before any is deleted."""
    import shiboken6
    from PySide6.QtCore import Qt

    fresh = []
    for widget in list(app.topLevelWidgets()):
        addr = _cpp_id(widget)
        if addr is not None and addr not in before:
            fresh.append((addr, widget))
    fresh_addrs = {addr for addr, _w in fresh}
    orphans, kept_by_survivor = [], []
    for _addr, widget in fresh:
        parent = widget.parentWidget()
        if parent is None:
            orphans.append(widget)
        elif _cpp_id(parent.window()) not in fresh_addrs:
            if widget.windowType() in (Qt.WindowType.Popup, Qt.WindowType.ToolTip):
                widget.hide()                        # its owner stays and will show it again: never delete it
            else:
                kept_by_survivor.append(widget)      # its parent stays: nothing else would delete it
    for widget in kept_by_survivor + orphans:
        if shiboken6.isValid(widget):
            shiboken6.delete(widget)


def pytest_collection_modifyitems(config, items):
    """Auto-mark full-app Qt tests ``slow``.

    Constructing the full ``ReviewApp`` (the ``viewer_app`` fixture and its
    ``loaded_app`` / ``loaded_app_shape`` dependents) is slow under the offscreen
    QPA platform, so these integration tests don't belong in the fast CI lane.
    Marking by fixture (rather than by hand on each test) keeps ``-m "not slow"``
    a fast, reliable, auto-maintained gate; the full-app tests run in the
    local/manual full pass. The lightweight ``mock_app`` fixture is unaffected.

    The rosters in ``tests/_lanes.py`` mark their files for their own lanes:
    ``nanowell_e2e``, ``nanowell_feature``, ``remote_lane``, ``public_data`` and ``gl_lane`` (each run by its
    own ``scripts/test.sh`` flag, and only when a change can reach it), and
    ``ui_lane`` (the layout tests the local fast lane runs and CI's leaves out
    with ``--no-ui``).
    """
    slow = pytest.mark.slow
    nanowell = pytest.mark.nanowell_e2e
    rosters = ((NANOWELL_E2E_FILES, nanowell),
               (NANOWELL_FEATURE_FILES, pytest.mark.nanowell_feature),
               (REMOTE_FILES, pytest.mark.remote_lane),
               (PUBLIC_DATA_FILES, pytest.mark.public_data),
               (GL_FILES, pytest.mark.gl_lane),
               (UI_LANE_FILES, pytest.mark.ui_lane))
    for item in items:
        if "viewer_app" in getattr(item, "fixturenames", ()):
            item.add_marker(slow)
        name = Path(str(item.fspath)).name
        for roster, mark in rosters:
            if name in roster:
                item.add_marker(mark)
    # CI splits its fast lane across jobs: ALLWELL_SHARD=k/N keeps the files tests._lanes.shard_of gives job k.
    # Read once and taken out of the environment, so a test that runs pytest in a subprocess (to count what a
    # lane collects, say) collects its own files whole rather than this job's half of them.
    shard = parse_shard(os.environ.pop("ALLWELL_SHARD", ""))
    if shard is not None:
        k, n = shard
        kept = [item for item in items if shard_of(Path(str(item.fspath)).name, n) == k]
        dropped = [item for item in items if shard_of(Path(str(item.fspath)).name, n) != k]
        if dropped:
            config.hook.pytest_deselected(items=dropped)
            items[:] = kept


@pytest.fixture(autouse=True)
def _isolated_run_journal_index(_autouse_scratch_root, monkeypatch):
    """No test writes to the developer's real journal index. Ever.

    ``run_journal.index_path()`` is ``~/.config/allwell/run_index.json``, capped
    at fifty entries and shared by every test in the lane. A test that opens a
    journal without redirecting it evicts the user's own unfinished-run entries,
    and their resume banner stops offering their own plates. That has now
    happened twice.

    Autouse *here* rather than per-module because the second occurrence came
    from a module-local fixture: a new test file that imported the helpers from
    an existing one re-ran its tests without inheriting its underscore-named
    fixture, and wrote four entries into the real file. The helpers this covers
    are exactly the ones new remote tests will import, so the isolation has to
    live where importing cannot lose it.
    """
    from services import run_journal

    state = _scratch_dir(_autouse_scratch_root, "aw_state")
    monkeypatch.setattr(
        run_journal, "index_path", lambda: state / "run_index.json")


#: The background threads a spawned remote run owns, by the type that owns
#: them: how to tell one that has been asked to stop from one that was
#: abandoned, and how to stop it.
#:
#: Both entries answer the same question — "is this run's thread still
#: reaching the network after its test ended?" — and for a long time only the
#: first was asked. A `Fetcher` leak was swept while the `_UploadHeartbeat`
#: started beside it, in the same `spawn`, was not, so the guard below walked
#: past the one whose own docstring says an outliving beat "tells the remote a
#: dead run is alive, holds the node for the full deadline, and keeps the
#: orphan sweep from ever sweeping". Anything else this class of run starts
#: belongs here too, rather than in a second predicate.
_RUN_THREAD_OWNERS = {
    # `_loop` drains the pull queue; `_sidecar_loop` re-pulls
    # `pipeline_info.json` on a timer. Both call rsync.
    "Fetcher": (lambda o: o._stop.is_set() and o._sidecar_done.is_set(),
                lambda o: o.cancel()),
    # `_run` touches the remote heartbeat file over ssh on a timer.
    "_UploadHeartbeat": (lambda o: o._stop.is_set(),
                         lambda o: o.stop()),
}


def _live_run_threads():
    """Threads a spawned remote run left beating, with how to stop each.

    Every one is a daemon, so nothing reaps them when a test ends, and every
    one reaches the network on a timer. A test that drives the real `spawn`
    and never stops what it started therefore leaves a process-wide timer that
    fires inside whatever test is running fifteen seconds later.

    The owner comes off the thread's own target, which for a bound method is
    the instance it was taken from. That is private, and it is the only way to
    get from a leaked thread back to the object that can stop it without
    production code keeping a registry for the tests' benefit.

    Returns `(thread, owner, stop)` triples, so a caller stops a thread
    without restating which method does it for which type.
    """
    out = []
    for t in threading.enumerate():
        target = getattr(t, "_target", None)
        owner = getattr(target, "__self__", None)
        entry = _RUN_THREAD_OWNERS.get(type(owner).__name__) if owner else None
        if entry is None:
            continue
        asked_to_stop, stop = entry
        if asked_to_stop(owner):
            continue    # on its way out, not abandoned
        out.append((t, owner, stop))
    return out


def _stop_live_run_threads():
    """Stop every run thread still beating, and report what was stopped."""
    leaked = _live_run_threads()
    for _thread, owner, stop in leaked:
        stop(owner)
    for thread, _owner, _stop in leaked:
        thread.join(timeout=5)
    return leaked


@pytest.fixture(autouse=True)
def _no_test_leaves_a_run_thread_running():
    """Stop any run thread a test left beating, and fail the test that left it.

    This is not hygiene for its own sake. Eight fetchers leaked out of one
    file, sixteen threads between them, and one of the sidecar pollers landed
    inside `test_remote_midrun_sidecar`'s half-second window minutes later —
    appending a pull to *that* test's call list and failing an assertion about
    a poller it had no connection to. In CI, where the ordering and the timing
    differ from a local run, it presented as a test failing for no reason it
    named.

    A leaked `_UploadHeartbeat` is the same failure with a worse blast radius:
    it spawns a real `ssh` from inside an unrelated test, which the
    `_no_real_network_tools` guard can only report as a thread-level warning,
    since the call is not on the test's own stack.

    Stopping them here rather than only reporting them keeps one leak from
    cascading into every later file. The failure is raised afterwards so the
    test that leaked is the one that carries it.
    """
    yield
    # The predicate is *asked to stop*, not *finished stopping*. A thread that
    # was cancelled a microsecond ago is still alive and is not a leak, so
    # judging on liveness alone failed every test that had cleaned up
    # correctly — the fixture teardown that stops them runs just before this.
    leaked = _stop_live_run_threads()
    assert not leaked, (
        "this test left a spawned run's thread going. Each reaches the (faked) "
        "network on a timer, so it fires inside later tests, in a file that "
        "has no idea it exists. Stop it — `verify_and_cleanup`, or the "
        "`stop_fetchers` fixture, which stops both the Fetcher and the upload "
        "heartbeat (`RemoteRunner.cancel` is a different thing: it takes the "
        "ssh process). Leaked: "
        + ", ".join(f"{t.name} ({type(o).__name__})" for t, o, _ in leaked))


@pytest.fixture
def stop_fetchers():
    """Register a spawned ``RemoteRunner`` so its ``Fetcher`` is stopped.

    Yields a one-argument callable; hand it every runner a test drives through
    the real ``RemoteRunner.spawn``. A spawned run owns a ``Fetcher`` with two
    daemon threads — the pull-queue drain and the sidecar poller — both of
    which call rsync on a timer and are reaped by nothing.

    A fixture rather than ``request.addfinalizer`` because the ordering
    matters: an item-level finalizer runs *after* every fixture teardown, so
    the autouse guard above would see the threads still uncancelled and fail
    the tests that had in fact cleaned up. A fixture the test requests is set
    up after that guard and therefore torn down before it.
    """
    started = []
    yield started.append
    for runner in started:
        fetcher = getattr(runner, "_fetcher", None)
        if fetcher is not None:
            # `RemoteRunner.cancel` is a different thing — it takes the ssh
            # process. The `Fetcher` is what holds the threads.
            fetcher.cancel()
    # A spawned run also starts an upload heartbeat, and it hangs off the
    # process object rather than the runner, so there is no attribute to reach
    # for here. It is swept the same way the autouse guard finds one — from
    # the live thread back to its owner — so that both know one definition of
    # what a run's threads are.
    _stop_live_run_threads()
