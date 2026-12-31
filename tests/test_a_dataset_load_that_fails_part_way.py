"""A dataset load whose saved analysis cannot all be read still finishes what it can, and says what it could not.

Driven through ``load_controller.load_directory`` with a production ``ViewerContext`` and the real persistence
registry; only the shell's widgets are stand-ins.
"""

from __future__ import annotations

import gzip
import json
import logging
import threading
import zipfile
from functools import partial
from types import SimpleNamespace

import pandas as pd
import pytest

pytest.importorskip("PySide6")

from review.core import idle_memory, load_controller, notifications, plot_hold, selection_controller  # noqa: E402
from review.core.channel_state_controller import set_ratio_metrics  # noqa: E402
from review.data.data_loading import extract_well_token  # noqa: E402
from review.data.field_exclusions import EXCLUDED_FIELD_COLUMN  # noqa: E402
from review.data.smfish_frames import saved_thresholds  # noqa: E402
from review.domain.gating_state import read_gating_params, read_nuclear_token, save_gating_to_pipeline_info  # noqa: E402
from review.domain.sample_definitions import read_sample_definitions  # noqa: E402
from review.domain.viewer_state import read_pipeline_info  # noqa: E402
from review.features.crop.region import CENTROID_COL_COL, CENTROID_ROW_COL  # noqa: E402
from review.features.home.cell_gating import controller  # noqa: E402
from review.features.home.pipeline_info.pipeline_info_compute import raw_pipeline_info  # noqa: E402
from review.persistence import _doc, cell_overrides, qc_params
from review.core import view_state_controller as view_state  # noqa: E402
from review.persistence.cell_gating import CANNOT_BE_READ
from review.core.cell_gating_controller import save_to_pipeline_info as save_cell_gating  # noqa: E402
from review.core.persistence_domains import build_persistence_registry  # noqa: E402
from tests._minimal_shell import minimal_shell  # noqa: E402
from tests.fixtures.mini_dataset import CELLS_PER_TP, build_mini_dataset  # noqa: E402


class _Bar:
    def __init__(self):
        self.visible = False

    def setVisible(self, on):
        self.visible = bool(on)

    def show(self):
        self.visible = True

    def hide(self):
        self.visible = False

    def isVisible(self):
        return self.visible

    def maximum(self):
        return 0

    def setRange(self, *_a):
        pass

    def setValue(self, *_a):
        pass

    def setMaximum(self, *_a):
        pass


@pytest.fixture
def shell(qtbot, monkeypatch):
    return build_shell(qtbot, monkeypatch)


def build_shell(qtbot, monkeypatch):
    """``(ctx, window, said)``: *said* is every text the status line was given, in order."""
    ctx, window = minimal_shell(qtbot)
    said: list[str] = []
    bar = _Bar()
    ctx.widgets.register("_progress_bar", bar)
    window._ctx, window._app_state, window._features = ctx, ctx.state, ctx.features
    window._event_bus = ctx.bus
    window._extract_well_token = extract_well_token
    window._set_ratio_metrics = partial(set_ratio_metrics, ctx)
    window._set_status = said.append
    window._hide_progress = lambda: bar.setVisible(False)
    window._rebuild_all_timepoints_cache = ctx.state.dataset.rebuild_timepoints
    window._rebuild_all_fovs_cache = ctx.state.dataset.rebuild_fovs
    window._refresh_sidebar_map = lambda: None
    window._dir_label = SimpleNamespace(setText=lambda _t: None)
    persistence = build_persistence_registry(ctx)
    window._persistence = persistence
    object.__setattr__(ctx, "persistence", persistence)
    monkeypatch.setattr(ctx.notify, "set_status", said.append)
    monkeypatch.setattr(ctx.features, "with_hook", lambda _name: [])
    monkeypatch.setattr(idle_memory, "install", lambda _ctx: None)
    return ctx, window, said


def _fail_the_load_of(monkeypatch, persistence, name):
    """Make the registry's ``load(name)`` raise; return the list of every domain the load asked for."""
    real = persistence.load
    asked: list[str] = []

    def load(domain):
        asked.append(domain)
        if domain == name:
            raise OSError(f"{domain} cannot be read")
        return real(domain)

    monkeypatch.setattr(persistence, "load", load)
    return asked


def test_a_load_that_raises_part_way_closes_its_progress_display(shell, tmp_path, monkeypatch):
    ctx, window, said = shell
    _fail_the_load_of(monkeypatch, window._persistence, "sample_variables")
    ctx.state.cell_gating.load_notice = "owed by the dataset that was open"

    with pytest.raises(OSError):
        load_controller.load_directory(ctx, build_mini_dataset(tmp_path / "mini"))

    bar = ctx.widgets.get_or_none("_progress_bar")
    assert not bar.visible, "the load raised and left its progress bar on screen"
    assert ctx.state.dataset.read_listener is None, "the load raised and its status line is still listening"
    assert said[-1].startswith("Could not finish loading "), said[-3:]
    assert ctx.state.cell_gating.load_notice is None


#: Each curation layer's persistence domain and the name the status line gives it.
LAYERS = {
    "cell_overrides": "cell overrides",
    "cell_sets": "saved cells",
    "field_exclusions": "field exclusions",
    "triage_decisions": "triage decisions",
    "qc_params": "QC thresholds",
    "crop_region": "crop region",
}


def _dataset_with_an_excluded_field(tmp_path):
    root = build_mini_dataset(tmp_path / "mini")
    (root / _doc.PERSISTENCE_FILENAME).write_text(
        '{"field_exclusions": [{"well": "A01", "fov": "1", "timepoint": "0h", "reason": "debris", "at": ""}]}')
    return root


def _cells_excluded_by_field(ctx) -> int:
    rows = ctx.state.repo.rows("A01")
    if EXCLUDED_FIELD_COLUMN not in rows:
        return 0
    return int((~rows[EXCLUDED_FIELD_COLUMN].astype(bool)).sum())


@pytest.mark.parametrize("domain", sorted(LAYERS))
def test_a_layer_that_cannot_be_read_skips_no_other_layer_and_is_named(shell, tmp_path, monkeypatch, caplog, domain):
    ctx, window, said = shell
    asked = _fail_the_load_of(monkeypatch, window._persistence, domain)

    load_controller.load_directory(ctx, _dataset_with_an_excluded_field(tmp_path))

    missed = [other for other in LAYERS if other not in asked]
    assert not missed, f"after {domain} failed to load, these layers were never read: {missed}"
    assert said[-1] == f"Loaded with 1 item(s) missing: {LAYERS[domain]}", said[-3:]
    warned = [r.getMessage() for r in caplog.records
              if r.levelno == logging.WARNING and r.getMessage().startswith("loading ")]
    assert warned == [f"loading {LAYERS[domain]} failed"], warned
    if domain != "field_exclusions":
        assert _cells_excluded_by_field(ctx) == CELLS_PER_TP, "the excluded field's cells are still counted"


def test_a_layer_that_cannot_be_applied_is_named_and_the_later_ones_are_applied(shell, tmp_path, monkeypatch):
    ctx, _window, said = shell

    def cannot(_ctx):
        raise ValueError("bad override map")

    monkeypatch.setattr(load_controller, "apply_curation_to_cache", cannot)

    load_controller.load_directory(ctx, _dataset_with_an_excluded_field(tmp_path))

    assert _cells_excluded_by_field(ctx) == CELLS_PER_TP, "the excluded field's cells are still counted"
    assert said[-1] == "Loaded with 1 item(s) missing: cell overrides", said[-3:]


def test_every_layer_that_is_read_is_also_applied_to_the_rows(shell, tmp_path):
    ctx, _window, said = shell
    root = _curated(tmp_path / "x")

    load_controller.load_directory(ctx, root)

    assert said[-1] == f"Loaded 4 well(s) — {root}", said[-3:]
    rows = ctx.state.repo.rows("A01")
    assert _left_out(rows, "Saved_Cells_Pass") == 5, "the excluded set was not applied"
    assert _left_out(rows, "QC_Pass") == len(rows), "the saved thresholds were not applied"
    assert _left_out(rows, "Crop_Pass") == len(rows) // 2, "the saved crop was not applied"
    assert _left_out(rows, EXCLUDED_FIELD_COLUMN) == CELLS_PER_TP, "the excluded field was not applied"
    assert _left_out(rows, "Curation_Pass") == 1, "the per-cell override was not applied"


def test_a_load_that_reads_every_layer_reports_none_missing(shell, tmp_path):
    ctx, _window, said = shell
    root = _dataset_with_an_excluded_field(tmp_path)

    load_controller.load_directory(ctx, root)

    assert said[-1] == f"Loaded 4 well(s) — {root}", said[-3:]


def test_the_real_app_reads_every_layer_of_an_ordinary_dataset(viewer_app, mini_dataset):
    """Through the real constructor: no layer raises there, so the load reports nothing missing."""
    viewer_app._load_path(mini_dataset)

    assert viewer_app._status_lbl.text().startswith("Loaded 4 well(s)"), viewer_app._status_lbl.text()


# ── Real files, read by the real loaders ─────────────────────────────────────

_DOC = _doc.PERSISTENCE_FILENAME
_NOT_UTF8 = b'{"name": "\xff\xfe"}'


def _write(root, files: dict) -> None:
    for name, content in files.items():
        if isinstance(content, bytes):
            (root / name).write_bytes(content)
        else:
            (root / name).write_text(content if isinstance(content, str) else json.dumps(content), encoding="utf-8")


def _curated(root):
    """Dataset X: every curation layer saved, and each of them changes which cells are counted."""
    build_mini_dataset(root)
    # Each cell is placed, the first three of a timepoint inside the saved crop and the rest outside it.
    for table in root.glob("mini_*.csv"):
        rows = pd.read_csv(table)
        rows[CENTROID_ROW_COL] = rows[CENTROID_COL_COL] = rows["nucleus_id"].map(lambda n: 10 if n <= 3 else 100)
        rows.to_csv(table, index=False)
    # A saved set is used only in a well still segmented as it was when the set was saved.
    archive = root / "A01_out.zip"
    with zipfile.ZipFile(archive, "w"):
        pass
    cells = [["A01", "1", "24", str(n)] for n in range(1, 6)]
    _write(root, {
        "cell_overrides.json": {"version": 2, "overrides": [
            {"well": "A01", "fov": "1", "tp": "48", "nucleus_id": "1", "included": "0", "seg_fp": ""}]},
        "cell_sets.json": {"version": 1, "exclude": "drop", "highlight": None, "sets": [
            {"name": "drop", "cells": cells, "fingerprints": {"A01": str(archive.stat().st_mtime_ns)}}]},
        _DOC: {
            "field_exclusions": [{"well": "A01", "fov": "1", "timepoint": "0h", "reason": "debris", "at": ""}],
            "triage_decisions": {"A01|1|0h": {"state": "accepted", "note": "", "at": ""}},
            "qc_params": {"enabled": True, "min_area": 1e6},
            "crop_region": {"region": [0, 0, 40, 40]},
        },
    })
    return root


def _left_out(rows, column: str) -> int:
    return int((~rows[column].astype(bool)).sum()) if column in rows else 0


#: ``(file, content, the name the status line gives the layer)``: what an unreadable file looks like on disk.
UNREADABLE = {
    "overrides truncated": ("cell_overrides.json", '{"version": 2, "overr', "cell overrides"),
    "overrides a list": ("cell_overrides.json", "[1]", "cell overrides"),
    "overrides an object without the list": ("cell_overrides.json", '{"version": 2}', "cell overrides"),
    "overrides not UTF-8": ("cell_overrides.json", _NOT_UTF8, "cell overrides"),
    "saved cells truncated": ("cell_sets.json", '{"sets": [', "saved cells"),
    "saved cells a list": ("cell_sets.json", "[1]", "saved cells"),
    "saved cells not UTF-8": ("cell_sets.json", _NOT_UTF8, "saved cells"),
    "saved cells without a list of sets": ("cell_sets.json", '{"version": 1}', "saved cells"),
    "field exclusions not a list": (_DOC, '{"field_exclusions": {"a": 1}}', "field exclusions"),
    "triage decisions not an object": (_DOC, '{"triage_decisions": [1]}', "triage decisions"),
    "thresholds a list": (_DOC, '{"qc_params": [1]}', "QC thresholds"),
    "thresholds a word": (_DOC, '{"qc_params": "large"}', "QC thresholds"),
    "thresholds an empty list": (_DOC, '{"qc_params": []}', "QC thresholds"),
    "legacy thresholds truncated": ("qc_params.json", '{"qc_params": ', "QC thresholds"),
    "crop region malformed": (_DOC, '{"crop_region": {"region": [1, 2]}}', "crop region"),
    "crop region not numbers": (_DOC, '{"crop_region": {"region": ["a", 0, 1, 1]}}', "crop region"),
    "crop scope malformed": (_DOC, '{"crop_region": {"region": [0, 0, 40, 40], "scope": [1]}}', "crop frame scope"),
    "one crop scope list malformed": (
        _DOC, '{"crop_region": {"region": [0, 0, 40, 40], "scope": {"wells": 5}}}', "crop frame scope"),
}


@pytest.mark.parametrize("case", sorted(UNREADABLE))
def test_an_unreadable_file_is_named_on_screen(shell, tmp_path, case):
    ctx, _window, said = shell
    name, content, layer = UNREADABLE[case]
    root = build_mini_dataset(tmp_path / "mini")
    _write(root, {name: content})

    load_controller.load_directory(ctx, root)

    assert said[-1] == f"Loaded with 1 item(s) missing: {layer}", said[-3:]


def test_two_unreadable_files_are_both_named(shell, tmp_path, monkeypatch):
    ctx, window, said = shell
    toasts: list[str] = []
    monkeypatch.setattr(ctx.notify, "toast", lambda msg, **_kw: toasts.append(msg))
    root = build_mini_dataset(tmp_path / "mini")
    _write(root, {"cell_overrides.json": "[1]", "cell_sets.json": '{"sets": ['})

    load_controller.load_directory(ctx, root)

    both = "Loaded with 2 item(s) missing: cell overrides; saved cells"
    assert said[-1] == both, said[-3:]
    assert toasts == [both]


def test_a_saved_view_gap_and_a_curation_gap_are_said_in_one_line(shell, tmp_path, caplog, monkeypatch):
    ctx, _window, said = shell
    root = build_mini_dataset(tmp_path / "mini")
    _write(root, {"cell_sets.json": "[1]", _DOC: {"view_state": {"schema_version": 1, "selected_wells": ["A01"]}}})

    def cannot(*_a, **_kw):
        raise ValueError("the selection cannot be set")

    monkeypatch.setattr(selection_controller, "set_selected_wells", cannot)

    load_controller.load_directory(ctx, root)

    reports = [s for s in said if "item(s) missing" in s]
    assert len(reports) == 1 and reports[0] == said[-1], reports
    assert said[-1] == "Loaded with 2 item(s) missing: selected wells; saved cells", said[-1]
    logged = [r.getMessage() for r in caplog.records if "item(s) missing" in r.getMessage()]
    assert logged == [said[-1] + "."], logged


def test_a_field_exclusion_that_cannot_be_applied_to_a_well_names_the_well(shell, tmp_path, monkeypatch):
    ctx, _window, said = shell
    monkeypatch.setattr(load_controller, "apply_field_exclusions_to_cache", lambda _ctx: ["A01", "B02"])

    load_controller.load_directory(ctx, build_mini_dataset(tmp_path / "mini"))

    assert said[-1] == "Loaded with 1 item(s) missing: field exclusions for A01, B02", said[-1]


def test_a_crop_that_cannot_be_applied_to_a_well_names_the_well(shell, tmp_path, monkeypatch):
    ctx, _window, said = shell
    real = ctx.features.query
    monkeypatch.setattr(ctx.features, "query",
                        lambda name, *a, **kw: ["A02"] if name == "crop.project_cache" else real(name, *a, **kw))

    load_controller.load_directory(ctx, build_mini_dataset(tmp_path / "mini"))

    assert said[-1] == "Loaded with 1 item(s) missing: crop region for A02", said[-1]


def test_a_gate_widget_refresh_that_fails_is_not_called_a_missing_setting(shell, tmp_path, monkeypatch):
    ctx, _window, said = shell
    real = ctx.features.call

    def call(name, *args, **kwargs):
        if name == "qc.refresh_gate_widgets":
            raise RuntimeError("widgets gone")
        return real(name, *args, **kwargs)

    monkeypatch.setattr(ctx.features, "call", call)
    root = build_mini_dataset(tmp_path / "mini")

    load_controller.load_directory(ctx, root)

    assert said[-1] == f"Loaded 4 well(s) — {root}", said[-1]


def test_the_last_status_line_is_said_after_the_phases_are_over(shell, tmp_path):
    ctx, window, said = shell
    listening: list[object] = []
    window._set_status = lambda text: (said.append(text), listening.append(ctx.state.dataset.read_listener))

    load_controller.load_directory(ctx, build_mini_dataset(tmp_path / "mini"))

    assert said[-1].startswith("Loaded 4 well(s)") and listening[-1] is None, (said[-1], listening[-1])


@pytest.mark.parametrize("layer", ["cell_overrides", "cell_sets", "field_exclusions", "triage_decisions",
                                   "qc_params", "crop_region", "cell_sets and qc_params"])
def test_a_layer_that_cannot_be_read_carries_nothing_of_the_last_dataset(shell, tmp_path, layer):
    ctx, _window, said = shell
    load_controller.load_directory(ctx, _curated(tmp_path / "x"))
    second = build_mini_dataset(tmp_path / "y")
    bad = {"cell_overrides": {"cell_overrides.json": "[1]"}, "cell_sets": {"cell_sets.json": "[1]"},
           "field_exclusions": {_DOC: {"field_exclusions": 5}}, "triage_decisions": {_DOC: {"triage_decisions": 5}},
           "qc_params": {_DOC: {"qc_params": [1]}}, "crop_region": {_DOC: {"crop_region": 5}},
           "cell_sets and qc_params": {"cell_sets.json": "[1]", _DOC: {"qc_params": [1]}}}[layer]
    _write(second, bad)

    load_controller.load_directory(ctx, second)

    assert "item(s) missing" in said[-1], said[-1]
    rows = ctx.state.repo.rows("A01")
    carried = {column: _left_out(rows, column) for column in
               ("Saved_Cells_Pass", "QC_Pass", "Crop_Pass", "Curation_Pass", EXCLUDED_FIELD_COLUMN)}
    assert not any(carried.values()), f"cells of Y are left out by what X saved: {carried}"
    assert ctx.state.qc.params is None or ctx.state.qc.params.min_area != 1e6
    assert (ctx.state.cell_sets.exclude, ctx.state.cell_sets.sets) == (None, [])
    assert not ctx.runtime.review.included_overrides
    assert not ctx.state.dataset.field_exclusions and not ctx.state.dataset.triage_decisions
    assert ctx.state.dataset.crop_region is None


def test_a_truncated_well_file_leaves_no_progress_bar_and_a_true_status_line(shell, tmp_path):
    ctx, _window, said = shell
    root = build_mini_dataset(tmp_path / "mini")
    plain = root / "mini_A02.csv"
    (root / "mini_A02.csv.gz").write_bytes(gzip.compress(plain.read_bytes())[:-40])
    plain.unlink()

    with pytest.raises(EOFError):
        load_controller.load_directory(ctx, root, label="plate")

    assert not ctx.widgets.get_or_none("_progress_bar").visible, "the progress bar is still on screen"
    assert said[-1] == "Could not finish loading plate — see the log.", said[-3:]


class _Worker:
    """A gating pass that is still running when the load ends."""

    cancelled = False

    def isRunning(self):
        return True

    def cancel(self):
        self.cancelled = True

    def wait(self, _msec):
        return False


def _logged(caplog) -> list[str]:
    return [r.getMessage() for r in caplog.records if "item(s) missing" in r.getMessage()]


def _start_a_pass(ctx, monkeypatch, *, ends_during_the_load=False):
    real = ctx.features.call

    def call(name, *args, **kwargs):
        if name == "cell_gating.start_worker":
            ctx.runtime.cell_gating.worker = _Worker()
            if ends_during_the_load:
                controller._cell_gating_on_finished(ctx)
            return None
        return real(name, *args, **kwargs)

    monkeypatch.setattr(ctx.features, "call", call)


def _gated(tmp_path, window):
    root = build_mini_dataset(tmp_path / "mini")
    window._cell_gating_fluor_gate_edits = {}
    window._load_gating_from_pipeline_info = lambda: window._app_state.cell_gating.fluor_gates.update(GFP=5.0)
    return root


@pytest.mark.parametrize("failed", [False, True])
def test_the_report_survives_the_gating_pass_the_load_starts(shell, tmp_path, monkeypatch, failed):
    ctx, window, said = shell
    _start_a_pass(ctx, monkeypatch)
    root = _gated(tmp_path, window)
    _write(root, {"cell_sets.json": "[1]"})
    ctx.notify.status_owner = "Line Graphs"

    load_controller.load_directory(ctx, root)
    assert ctx.notify.status_owner is None, "a tab change would clear the load's report"
    ctx.notify.status_owner = "Line Graphs"
    controller._cell_gating_on_progress(ctx, 1, 4)
    assert said[-1] == "Applying cell gating — well 1 of 4"
    if failed:
        controller._cell_gating_on_failed(ctx, "no memory")
    else:
        controller._cell_gating_on_finished(ctx)

    gap = "Loaded with 1 item(s) missing: saved cells"
    assert said[-1] == (f"Cell gating failed: no memory — {gap}" if failed else gap), said[-3:]
    assert ctx.notify.status_owner is None, "a tab change would clear the only sign"
    controller._cell_gating_on_finished(ctx)
    assert said[-1] == "Cell gating applied.", "the load's report was said again after a later pass"


def test_a_refused_save_and_the_load_report_are_both_kept(shell, tmp_path, monkeypatch):
    ctx, window, said = shell
    _start_a_pass(ctx, monkeypatch)
    root = _gated(tmp_path, window)
    _write(root, {"cell_sets.json": "[1]"})

    load_controller.load_directory(ctx, root)
    ctx.state.cell_gating.notice_after_pass = "refused"
    controller._cell_gating_on_finished(ctx)

    assert said[-1] == "Loaded with 1 item(s) missing: saved cells — refused", said[-1]


def test_a_gated_load_says_the_plots_are_waiting(shell, tmp_path, monkeypatch):
    ctx, window, said = shell
    _start_a_pass(ctx, monkeypatch)
    root = _gated(tmp_path, window)

    load_controller.load_directory(ctx, root)

    assert said[-1] == f"Loaded 4 well(s) — {root} — applying cell gating…", said[-1]
    assert ctx.state.cell_gating.load_notice is None, "nothing is missing, so the pass owes no report"


@pytest.mark.parametrize("ends_during_the_load", [False, True])
def test_no_report_is_left_owing_when_no_later_line_can_replace_it(shell, tmp_path, monkeypatch,
                                                                   ends_during_the_load):
    ctx, window, said = shell
    root = build_mini_dataset(tmp_path / "mini")
    if ends_during_the_load:
        _start_a_pass(ctx, monkeypatch, ends_during_the_load=True)
        _gated(tmp_path, window)
    _write(root, {"cell_sets.json": "[1]"})

    load_controller.load_directory(ctx, root)

    assert said[-1] == "Loaded with 1 item(s) missing: saved cells", said[-1]
    assert ctx.state.cell_gating.load_notice is None


def test_two_layers_that_raise_are_both_named(shell, tmp_path, monkeypatch):
    ctx, window, said = shell
    real = window._persistence.load

    def load(domain):
        if domain in ("cell_overrides", "triage_decisions"):
            raise OSError(f"{domain} cannot be read")
        return real(domain)

    monkeypatch.setattr(window._persistence, "load", load)

    load_controller.load_directory(ctx, build_mini_dataset(tmp_path / "mini"))

    assert said[-1] == "Loaded with 2 item(s) missing: cell overrides; triage decisions", said[-1]


def test_saved_cells_that_are_never_read_leave_nothing_of_the_last_dataset_in_the_state(shell, tmp_path, monkeypatch):
    ctx, window, _said = shell
    load_controller.load_directory(ctx, _curated(tmp_path / "x"))
    state = ctx.state.cell_sets
    state.stale, state.highlight, state.missing_highlight, state.browsing = {"drop": {"A01": 1}}, "drop", "gone", "drop"
    _fail_the_load_of(monkeypatch, window._persistence, "cell_sets")

    load_controller.load_directory(ctx, build_mini_dataset(tmp_path / "y"))

    assert (state.sets, state.stale, state.exclude) == ([], {}, None)
    assert (state.highlight, state.missing_highlight, state.browsing) == (None, None, None)


def test_a_saved_view_that_cannot_be_restored_at_all_is_named(shell, tmp_path, monkeypatch):
    ctx, _window, said = shell
    root = build_mini_dataset(tmp_path / "mini")
    _write(root, {_DOC: {"view_state": {"schema_version": 1}}})

    def cannot(*_a, **_kw):
        raise ValueError("no restore")

    monkeypatch.setattr(view_state, "restore", cannot)

    load_controller.load_directory(ctx, root)

    assert said[-1] == "Loaded with 1 item(s) missing: saved view", said[-1]


def test_a_view_restored_by_hand_still_says_what_did_not_come_back(shell, tmp_path, monkeypatch):
    ctx, _window, said = shell
    load_controller.load_directory(ctx, build_mini_dataset(tmp_path / "mini"))

    def cannot(*_a, **_kw):
        raise ValueError("the selection cannot be set")

    monkeypatch.setattr(selection_controller, "set_selected_wells", cannot)

    view_state.restore(ctx, {"selected_wells": ["A01"]})

    assert said[-1] == "Restored with 1 setting(s) missing: selected wells", said[-1]


def test_a_failed_pass_that_owes_no_load_report_shows_the_refused_save(shell):
    ctx, _window, said = shell
    ctx.state.cell_gating.notice_after_pass = "refused"

    controller._cell_gating_on_failed(ctx, "no memory")

    assert said[-1] == "refused", said


def test_thresholds_that_are_never_read_leave_none_of_the_last_datasets_in_force(shell, tmp_path, monkeypatch):
    ctx, window, _said = shell
    load_controller.load_directory(ctx, _curated(tmp_path / "x"))
    _fail_the_load_of(monkeypatch, window._persistence, "qc_params")

    load_controller.load_directory(ctx, build_mini_dataset(tmp_path / "y"))

    assert _left_out(ctx.state.repo.rows("A01"), "QC_Pass") == 0, "Y's cells are filtered by X's thresholds"


# ── persistence.json as a whole ──────────────────────────────────────────────

_ALL_OF_THE_DOC = ("everything in persistence.json (field exclusions, triage decisions, QC thresholds, crop region, "
                   "ratios, saved selections, Saved Plots, layouts, page settings and the saved view)")
_UNREAD_DOC = f"{_ALL_OF_THE_DOC}, which could not be read and will be kept beside a new one"
_FOREIGN_DOC = (f"{_ALL_OF_THE_DOC}, which was written by a different version of All-Well and is left untouched, so "
                "changes to these made now will not be saved")

#: What a wholly unusable ``persistence.json`` holds, and how the load names it. ``None``: a folder of that name.
#: What the toast, and the status line where the whole report is too long for it, say instead.
_BRIEF_DOC = "persistence.json — see the log."
_NOT_SAVED = "changes to what it holds will not be saved"
_BRIEF_FOREIGN = f"persistence.json, from a different version ({_NOT_SAVED}) — see the log."

WHOLE_FILE = {
    "empty": (b"", _UNREAD_DOC),
    "truncated": (b'{"qc_params": {"min_a', _UNREAD_DOC),
    "a list": (b"[1]", _UNREAD_DOC),
    "nested too deeply": (b"[" * 200_000, _UNREAD_DOC),
    "not UTF-8": (_NOT_UTF8, _UNREAD_DOC),
    "a folder": (None, _UNREAD_DOC),
    "permission denied": (b"{}", _UNREAD_DOC),
    "another version's": (b'{"schema_version": 99}', _FOREIGN_DOC),
}


def _toasts(window) -> list[tuple[str, str, int]]:
    shown: list[tuple[str, str, int]] = []
    window._toast = lambda msg, *, kind, msec: shown.append((msg, kind, msec))
    return shown


def _spoil_the_doc(root, monkeypatch, shape: str) -> None:
    content = WHOLE_FILE[shape][0]
    path = root / _DOC
    if content is None:
        path.mkdir()
        return
    path.write_bytes(content)
    if shape == "permission denied":
        # A mode would not stop a test run as root.
        real = open

        def guarded(file, *args, **kwargs):
            if str(file) == str(path):
                raise PermissionError(13, "Permission denied", str(path))
            return real(file, *args, **kwargs)

        monkeypatch.setattr("builtins.open", guarded)


@pytest.mark.parametrize("saved_cells_too", [False, True])
@pytest.mark.parametrize("gated", [False, True])
@pytest.mark.parametrize("shape", sorted(WHOLE_FILE))
def test_a_document_that_cannot_be_read_is_in_the_one_report(shell, tmp_path, monkeypatch, caplog, shape, gated,
                                                             saved_cells_too):
    ctx, window, said = shell
    toasts = _toasts(window)
    if gated:
        _start_a_pass(ctx, monkeypatch)
        root = _gated(tmp_path, window)
    else:
        root = build_mini_dataset(tmp_path / "mini")
    if saved_cells_too:
        _write(root, {"cell_sets.json": "[1]"})
    _spoil_the_doc(root, monkeypatch, shape)
    named = WHOLE_FILE[shape][1]
    count, also = (2, "; saved cells") if saved_cells_too else (1, "")
    brief = _BRIEF_FOREIGN if named == _FOREIGN_DOC else _BRIEF_DOC
    report = f"Loaded with {count} item(s) missing: {brief.replace(' — see', also + ' — see')}"

    load_controller.load_directory(ctx, root)

    assert len(ctx.state.dataset.well_paths) == 4, "the wells did not open"
    assert said[-1] == report, said[-1]
    assert toasts == [(report, "warn", 12000)], toasts
    assert _logged(caplog) == [f"Loaded with {count} item(s) missing: {named}{also}."], _logged(caplog)
    if gated:
        controller._cell_gating_on_progress(ctx, 1, 4)
        controller._cell_gating_on_finished(ctx)
        assert said[-1] == report, "the pass's own line replaced the report"


def test_a_document_with_a_byte_order_mark_is_read(shell, tmp_path):
    ctx, _window, said = shell
    root = _dataset_with_an_excluded_field(tmp_path)
    (root / _DOC).write_bytes(b"\xef\xbb\xbf" + (root / _DOC).read_bytes())

    load_controller.load_directory(ctx, root)

    assert said[-1] == f"Loaded 4 well(s) — {root}", said[-1]
    assert _cells_excluded_by_field(ctx) == CELLS_PER_TP, "the excluded field's cells are still counted"


def test_an_unread_document_is_reported_though_absorbing_an_old_file_replaces_it(shell, tmp_path):
    """The old ``qc_params.json`` is absorbed by a save, which sets the unreadable document aside mid-load."""
    ctx, _window, said = shell
    root = build_mini_dataset(tmp_path / "mini")
    _write(root, {_DOC: "{", "qc_params.json": {"qc_params": {"enabled": True, "min_area": 1e6}}})

    load_controller.load_directory(ctx, root)

    assert said[-1] == (f"Loaded with 1 item(s) missing: {_BRIEF_DOC} — persistence.json could not be read in full when "
                        "this dataset was opened. It was kept as persistence.unreadable-1.json before saving over it."), said[-1]


def test_a_legacy_sidecar_that_is_not_utf8_is_named_and_the_wells_open(shell, tmp_path):
    ctx, _window, said = shell
    root = build_mini_dataset(tmp_path / "mini")
    _write(root, {"ratios.json": _NOT_UTF8, "qc_params.json": _NOT_UTF8})

    load_controller.load_directory(ctx, root)

    assert said[-1] == "Loaded with 2 item(s) missing: ratios; QC thresholds", said[-1]


@pytest.mark.parametrize("name, called", [("ratios.json", "ratios"), ("heatmap_layouts.json", "heat map layouts"),
                                          ("line_order.json", "line order")])
def test_a_legacy_sidecar_left_unread_is_named_on_every_load(shell, tmp_path, name, called):
    """The others are absorbed into a new ``persistence.json``, beside which the unread one stays."""
    ctx, _window, said = shell
    root = build_mini_dataset(tmp_path / "mini")
    _write(root, {"ratios.json": [], "heatmap_layouts.json": {}, "line_order.json": {}, name: "{"})

    for _ in range(2):
        load_controller.load_directory(ctx, root)

        assert said[-1] == f"Loaded with 1 item(s) missing: {called}", said[-1]
    assert (root / _DOC).exists() and (root / name).read_text() == "{"


_ONE_RATIO = [{"name": "R", "numerator_channel": "gfp", "denominator_channel": "mcherry"}]


@pytest.mark.parametrize("name, right, wrong", [
    ("ratios.json", _ONE_RATIO, {}), ("heatmap_layouts.json", {"layouts": []}, 5), ("line_order.json", {"wells": ["A02"]}, 5)])
def test_a_legacy_sidecar_repaired_beside_a_document_is_absorbed(shell, tmp_path, name, right, wrong):
    ctx, _window, said = shell
    root = build_mini_dataset(tmp_path / "mini")
    section = _doc.LEGACY_SIDECARS[name]
    _write(root, {_DOC: {"plot_groups": []}, name: "{"})
    load_controller.load_directory(ctx, root)
    assert "missing: " in said[-1], said[-1]
    _write(root, {name: right})

    load_controller.load_directory(ctx, root)

    assert said[-1] == f"Loaded 4 well(s) — {root}", said[-1]
    saved = json.loads((root / _DOC).read_text())
    assert (saved[section], saved["plot_groups"], (root / name).exists()) == (right, [], False)
    if name == "ratios.json":
        assert [r.name for r in ctx.state.channel.ratio_metrics] == ["R"]
    other = build_mini_dataset(tmp_path / "other")
    _write(other, {_DOC: {}, name: wrong})
    load_controller.load_directory(ctx, other)
    assert said[-1] == f"Loaded with 1 item(s) missing: {_SECTIONS[section][2]}", "repaired into the wrong thing"


@pytest.mark.parametrize("doc", [b'{"plot_groups": [', b'{"schema_version": 999}'], ids=["unreadable", "foreign"])
def test_a_legacy_sidecar_is_not_absorbed_into_a_document_that_was_not_read(shell, tmp_path, doc):
    ctx, _window, _said = shell
    root = build_mini_dataset(tmp_path / "mini")
    _write(root, {_DOC: doc, "ratios.json": _ONE_RATIO})

    load_controller.load_directory(ctx, root)

    assert (root / _DOC).read_bytes() == doc and (root / "ratios.json").exists()


def test_a_legacy_sidecar_does_not_replace_the_section_a_document_has(shell, tmp_path):
    ctx, _window, _said = shell
    root = build_mini_dataset(tmp_path / "mini")
    _write(root, {_DOC: {"ratios": []}, "ratios.json": _ONE_RATIO})

    load_controller.load_directory(ctx, root)

    assert ctx.state.channel.ratio_metrics == [] and (root / "ratios.json").exists()


def test_a_legacy_sidecar_with_a_byte_order_mark_is_absorbed(shell, tmp_path):
    ctx, _window, said = shell
    root = build_mini_dataset(tmp_path / "mini")
    _write(root, {"ratios.json": b"\xef\xbb\xbf" + json.dumps(_ONE_RATIO).encode()})

    load_controller.load_directory(ctx, root)

    assert said[-1] == f"Loaded 4 well(s) — {root}", said[-1]
    assert [r.name for r in ctx.state.channel.ratio_metrics] == ["R"]


@pytest.mark.parametrize("name, called", [("ratios.json", "ratios"),
                                          ("pipeline_info.json", f"pipeline_info.json ({_NOT_SAVED}) — see the log.")])
def test_a_file_that_may_not_be_read_is_named_and_the_wells_open(shell, tmp_path, name, called):
    """A folder in its place stands for a locked or denied file: opening it raises ``OSError`` for root too."""
    ctx, _window, said = shell
    root = build_mini_dataset(tmp_path / "mini")
    (root / name).unlink(missing_ok=True)
    (root / name).mkdir()

    load_controller.load_directory(ctx, root)

    assert len(ctx.state.dataset.well_paths) == 4
    assert said[-1] == f"Loaded with 1 item(s) missing: {called}", said[-1]


def test_an_old_sidecar_beside_a_document_that_has_its_section_is_not_missing(shell, tmp_path):
    ctx, _window, said = shell
    root = build_mini_dataset(tmp_path / "mini")
    _write(root, {_DOC: {"ratios": []}, "ratios.json": "{"})

    load_controller.load_directory(ctx, root)

    assert said[-1] == f"Loaded 4 well(s) — {root}", said[-1]


_UNREAD_RUN = ("everything in pipeline_info.json (the run's record, gates, ON cutoffs, the fields of view in use, sample "
               "definitions and sample variables), which could not be read and is left untouched, so changes to these "
               "made now will not be saved")


@pytest.mark.parametrize("in_parent", [False, True])
@pytest.mark.parametrize("spoil", [
    lambda good: good[:-1] + b', "\xff": 1}', lambda good: good[:-9], lambda good: b"[" + good + b"]",
    lambda good: b"\xef\xbb\xbf" + good, lambda good: b"[" * 200_000,
], ids=["not utf8", "truncated", "a list", "byte-order mark", "nested too deeply"])
def test_an_unreadable_run_record_is_named_and_nothing_is_saved_over_it(shell, tmp_path, caplog, spoil, in_parent):
    ctx, window, said = shell
    root = build_mini_dataset(tmp_path / "mini" / "out")
    record = root / "pipeline_info.json"
    info = json.loads(record.read_text())
    info["cell_gating"] = {"fluor_gates": {"gfp": 1e9}}
    bad = spoil(json.dumps(info).encode())
    if in_parent:
        record.unlink()
        record = root.parent / "pipeline_info.json"
    record.write_bytes(bad)

    load_controller.load_directory(ctx, root)

    assert len(ctx.state.dataset.well_paths) == 4, "the wells did not open"
    assert said[-1] == f"Loaded with 1 item(s) missing: pipeline_info.json ({_NOT_SAVED}) — see the log.", said[-1]
    assert _logged(caplog) == [f"Loaded with 1 item(s) missing: {_UNREAD_RUN}."], _logged(caplog)
    ctx.state.cell_gating.fluor_gates.update(gfp=5.0)
    window._persistence.save("sample_variables")
    save_gating_to_pipeline_info(root, {"fluor_gates": {"gfp": 5.0}})
    window._persistence.flush_all()
    assert record.read_bytes() == bad, "the unreadable file was replaced"


def test_a_dataset_with_no_run_record_is_not_missing_one(shell, tmp_path):
    ctx, _window, said = shell
    root = build_mini_dataset(tmp_path / "mini")
    (root / "pipeline_info.json").unlink()

    load_controller.load_directory(ctx, root)

    assert said[-1] == f"Loaded 4 well(s) — {root}", said[-1]


@pytest.mark.parametrize("wrong", [5, "gfp", {"a": 1}, [5]], ids=repr)
def test_a_run_record_with_a_value_of_the_wrong_type_still_reads(tmp_path, caplog, wrong):
    lists = ("fluor_tokens", "smfish_tokens", "schema_fields", "available_timepoints", "available_fovs", "shape_features")
    _write(tmp_path, {"pipeline_info.json": {"schema": "s", "fov_index": 1, "tp_index": 2, "qc_options": wrong,
                                             **dict.fromkeys(lists, wrong)}})

    _extract, fluor, smfish, info = read_pipeline_info(tmp_path)

    kept = ["5"] if wrong == [5] else []
    assert (fluor, sorted(smfish)) == (kept, kept)
    assert {key: info[key] for key in lists} == dict.fromkeys(lists, kept)
    assert info["qc_options"] == (wrong if isinstance(wrong, dict) else {})
    ignored = [key for key in lists for r in caplog.records if f": {key} is not a list" in r.getMessage()]
    assert ignored == ([] if wrong == [5] else list(lists))


#: Each section whose loader treats a wrong type as nothing saved: a value of a wrong type, a right one, its name.
_SECTIONS = {
    "ratios": ({}, [], "ratios"), "plot_groups": ({}, [], "saved selections"),
    "export_groups": ([], {}, "Batch Export groups"), "line_order": ([], {}, "line order"),
    "heatmap_layouts": ([], {}, "heat map layouts"), "saved_plots": ({}, [], "Saved Plots"),
    "nanowell": ([], {}, "Nanowells settings"), "multivariate": ([], {}, "Multivariate settings"),
    "view_state": ([], {}, "saved view"),
}


@pytest.mark.parametrize("section", sorted(_SECTIONS))
def test_a_malformed_section_of_a_readable_document_is_named(shell, tmp_path, section):
    ctx, _window, said = shell
    wrong, _right, name = _SECTIONS[section]
    root = build_mini_dataset(tmp_path / "mini")
    _write(root, {_DOC: {section: wrong}})

    load_controller.load_directory(ctx, root)

    assert said[-1] == f"Loaded with 1 item(s) missing: {name}", said[-1]


def test_two_malformed_sections_are_named_once_each_and_the_others_are_not(shell, tmp_path):
    ctx, _window, said = shell
    root = build_mini_dataset(tmp_path / "mini")
    right = {section: value for section, (_wrong, value, _name) in _SECTIONS.items()}
    _write(root, {_DOC: {**right, "saved_plots": 5, "ratios": "x", "line_order": None}})

    load_controller.load_directory(ctx, root)

    assert said[-1] == "Loaded with 2 item(s) missing: ratios; Saved Plots", said[-1]


_READS_AGAIN = ("persistence.json could not be read when this dataset was opened and now can, so changes made here are not being "
                "saved and will be lost. Open the dataset again to use the file, then make them again.")


def _refuse_to_read(_path):
    raise PermissionError("in use by another program")


@pytest.mark.parametrize("repaired", [True, False], ids=["repaired", "first read failed once"])
def test_a_document_that_reads_again_is_not_saved_over_and_the_user_is_told(shell, tmp_path, monkeypatch, repaired):
    ctx, window, said = shell
    toasts = _toasts(window)
    root = _curated(tmp_path / "x")
    good = (root / _DOC).read_bytes()
    if repaired:
        (root / _DOC).write_bytes(good[:-5])
        load_controller.load_directory(ctx, root)
        (root / _DOC).write_bytes(good)
    else:       # a share or a sync client in the way of the first read only
        with monkeypatch.context() as once:
            once.setattr(_doc, "_load_json", _refuse_to_read)
            load_controller.load_directory(ctx, root)
    assert said[-1] == f"Loaded with 1 item(s) missing: {_BRIEF_DOC}", said[-1]
    said.clear(), toasts.clear()
    ctx.notify.status_owner = "Bar Plots"

    window._persistence.schedule_save("ratios")
    window._persistence.flush_all()
    window._persistence.save("line_order")

    assert (said, toasts) == ([_READS_AGAIN], [(_READS_AGAIN, "error", 12000)]), "said once, on both surfaces"
    assert ctx.notify.status_owner is None, "a tab change would clear it"
    assert (root / _DOC).read_bytes() == good

    load_controller.load_directory(ctx, root)

    assert said[-2:] == [f"Loaded 4 well(s) — {root}", _reopened_notice("x")], said[-3:]
    assert not ctx.state.dataset.persistence_doc_reads_again, "the next dataset would never be told"
    assert ctx.state.dataset.crop_region is not None and ctx.state.qc.params.min_area == 1e6
    assert not list(root.glob("persistence.unreadable-*")), "the repaired file was set aside"


def test_a_document_still_unreadable_is_kept_beside_the_new_one(shell, tmp_path):
    ctx, _window, _said = shell
    root = build_mini_dataset(tmp_path / "mini")
    (root / _DOC).write_bytes(b'{"ratios": [')
    load_controller.load_directory(ctx, root)

    assert _doc.set_section(ctx, "ratios", []) is True

    assert (root / "persistence.unreadable-1.json").read_bytes() == b'{"ratios": ['
    assert json.loads((root / _DOC).read_text())["ratios"] == []


def test_the_curation_files_with_a_byte_order_mark_are_read(shell, tmp_path):
    ctx, _window, said = shell
    root = _curated(tmp_path / "x")
    for name in ("cell_overrides.json", "cell_sets.json"):
        (root / name).write_bytes(b"\xef\xbb\xbf" + (root / name).read_bytes())

    load_controller.load_directory(ctx, root)

    assert said[-1] == f"Loaded 4 well(s) — {root}", said[-1]
    rows = ctx.state.repo.rows("A01")
    assert (_left_out(rows, "Saved_Cells_Pass"), _left_out(rows, "Curation_Pass")) == (5, 1)


# ── What is named, and how ───────────────────────────────────────────────────

_NINE = ["B03", "A02", "A01", "A03", "A04", "A05", "A06", "A07", "A08"]


def test_a_long_list_of_wells_is_cut_on_screen_and_whole_in_the_log(shell, tmp_path, monkeypatch, caplog):
    ctx, _window, said = shell
    monkeypatch.setattr(load_controller, "apply_field_exclusions_to_cache", lambda _ctx: _NINE)
    root = build_mini_dataset(tmp_path / "mini")
    _write(root, {"cell_sets.json": "[1]"})

    load_controller.load_directory(ctx, root)

    cut = "saved cells; field exclusions for A01, A02, A03, A04, A05, A06"
    assert said[-1] == f"Loaded with 2 item(s) missing: {cut}…", said[-1]
    logged = [r.getMessage() for r in caplog.records if "item(s) missing" in r.getMessage()]
    assert logged == [f"Loaded with 2 item(s) missing: {cut}, A07, A08, B03."], logged


def test_a_long_report_is_cut_to_six_items_on_screen(shell, tmp_path, caplog):
    ctx, window, said = shell
    toasts = _toasts(window)
    root = build_mini_dataset(tmp_path / "mini")
    names = [name for _wrong, _right, name in _SECTIONS.values()]
    _write(root, {_DOC: {section: wrong for section, (wrong, _right, _name) in _SECTIONS.items()}, "cell_sets.json": "[1]"})

    load_controller.load_directory(ctx, root)

    cut = f"Loaded with 10 item(s) missing: {'; '.join(names[:6])}… — see the log."
    assert (said[-1], [t[0] for t in toasts]) == (cut, [cut]), said[-1]
    assert _logged(caplog) == [f"Loaded with 10 item(s) missing: {'; '.join([*names, 'saved cells'])}."]


def test_seven_short_items_are_whole_on_the_status_line_and_cut_in_the_toast(shell, tmp_path):
    ctx, window, said = shell
    toasts = _toasts(window)
    root = build_mini_dataset(tmp_path / "mini")
    seven = list(_SECTIONS.items())[:7]
    _write(root, {_DOC: {section: wrong for section, (wrong, _right, _name) in seven}})

    load_controller.load_directory(ctx, root)

    names = [name for _section, (_wrong, _right, name) in seven]
    assert said[-1] == f"Loaded with 7 item(s) missing: {'; '.join(names)}", said[-1]
    assert [t[0] for t in toasts] == [f"Loaded with 7 item(s) missing: {'; '.join(names[:6])}… — see the log."]


@pytest.mark.parametrize("over", [False, True])
def test_the_status_line_has_the_whole_report_when_it_fits(over):
    gaps = [load_controller._Gap("x" * (129 + over), brief="short")]

    line = load_controller._status_gap_text(gaps)

    assert line == ("Loaded with 1 item(s) missing: short — see the log." if over
                    else f"Loaded with 1 item(s) missing: {'x' * 129}") and len(line) <= 160


def test_the_line_left_for_the_gating_pass_is_cut_too(shell, tmp_path, monkeypatch):
    ctx, window, said = shell
    monkeypatch.setattr(load_controller, "apply_field_exclusions_to_cache", lambda _ctx: _NINE)
    _start_a_pass(ctx, monkeypatch)

    load_controller.load_directory(ctx, _gated(tmp_path, window))
    controller._cell_gating_on_finished(ctx)

    assert said[-1] == "Loaded with 1 item(s) missing: field exclusions for A01, A02, A03, A04, A05, A06…", said[-1]


def test_six_wells_are_all_named(shell, tmp_path, monkeypatch):
    ctx, _window, said = shell
    monkeypatch.setattr(load_controller, "apply_field_exclusions_to_cache", lambda _ctx: _NINE[1:7])

    load_controller.load_directory(ctx, build_mini_dataset(tmp_path / "mini"))

    assert said[-1].endswith("field exclusions for A01, A02, A03, A04, A05, A06"), said[-1]


def test_thresholds_that_cannot_be_applied_to_a_well_join_the_line(shell, tmp_path, monkeypatch):
    ctx, window, said = shell
    toasts = _toasts(window)
    real = ctx.features.query
    monkeypatch.setattr(ctx.features, "query",
                        lambda name, *a, **kw: ["A02"] if name == "qc.reproject_verdicts" else real(name, *a, **kw))

    load_controller.load_directory(ctx, build_mini_dataset(tmp_path / "mini"))

    report = "Loaded with 1 item(s) missing: QC thresholds for A02"
    assert said[-1] == report, said[-1]
    assert toasts == [(report, "warn", 12000)], "the failed well is said twice"


def test_applying_the_thresholds_still_drops_what_was_computed_without_them(shell, tmp_path, monkeypatch):
    ctx, _window, _said = shell
    finished = []
    real = ctx.features.call
    monkeypatch.setattr(ctx.features, "call", lambda name, *a, **kw: (
        finished.append(name), real(name, *a, **kw))[1])

    load_controller.load_directory(ctx, build_mini_dataset(tmp_path / "mini"))

    assert "qc.finish_recompute" in finished


@pytest.mark.parametrize("key, name", [("highlight", "which saved cells are highlighted"),
                                       ("exclude", "which saved cells are left out")])
def test_a_malformed_choice_beside_the_saved_cells_is_named_and_the_sets_are_kept(shell, tmp_path, caplog, key,
                                                                                  name):
    ctx, _window, said = shell
    root = _curated(tmp_path / "x")
    saved = json.loads((root / "cell_sets.json").read_text())
    saved.update({"highlight": "drop", key: ["drop"]})
    _write(root, {"cell_sets.json": saved})

    load_controller.load_directory(ctx, root)

    assert said[-1] == f"Loaded with 1 item(s) missing: {name}", said[-1]
    assert f"Could not read {name} from {root / 'cell_sets.json'}" in [r.getMessage() for r in caplog.records]
    state = ctx.state.cell_sets
    assert [s.name for s in state.sets] == ["drop"]
    assert (state.exclude, state.highlight) == (("drop", None) if key == "highlight" else (None, "drop"))


def test_both_choices_beside_the_saved_cells_are_named(shell, tmp_path):
    ctx, _window, said = shell
    root = _curated(tmp_path / "x")
    saved = json.loads((root / "cell_sets.json").read_text())
    _write(root, {"cell_sets.json": {**saved, "exclude": 5, "highlight": ["drop"]}})

    load_controller.load_directory(ctx, root)

    assert said[-1] == ("Loaded with 1 item(s) missing: which saved cells are left out and which saved cells are "
                        "highlighted"), said[-1]


def test_overrides_that_are_not_utf8_are_answered_rather_than_raised(shell, tmp_path):
    ctx, _window, _said = shell
    _write(tmp_path, {"cell_overrides.json": _NOT_UTF8})
    ctx.state.dataset.data_dir = tmp_path

    assert cell_overrides.load_from_data_dir(ctx) is False
    assert cell_overrides.load_overrides(tmp_path) == {}


@pytest.mark.parametrize("content", [_NOT_UTF8, "[" * 200_000], ids=["not utf8", "nested too deeply"])
def test_old_thresholds_that_cannot_be_read_are_answered_rather_than_raised(shell, tmp_path, content):
    ctx, _window, _said = shell
    _write(tmp_path, {"qc_params.json": content})
    ctx.state.dataset.data_dir = tmp_path

    assert qc_params.load_from_data_dir(ctx) is False


@pytest.mark.parametrize("read, nothing", [
    (read_gating_params, None), (read_nuclear_token, ""), (read_sample_definitions, None), (saved_thresholds, {}),
    (read_pipeline_info, (None, [], set(), {})),
    (lambda root: raw_pipeline_info(SimpleNamespace(state=SimpleNamespace(dataset=SimpleNamespace(
        data_dir=root, pipeline_info={"as": "loaded"})))), {"as": "loaded"}),
], ids=["gating", "nuclear token", "sample definitions", "smFISH thresholds", "run record", "run record page"])
@pytest.mark.parametrize("content", [_NOT_UTF8, "[" * 200_000], ids=["not utf8", "nested too deeply"])
def test_a_run_record_that_cannot_be_read_reads_as_absent_and_is_logged(tmp_path, caplog, read, nothing, content):
    _write(tmp_path, {"pipeline_info.json": content})

    assert read(tmp_path) == nothing
    assert any(r.levelno == logging.WARNING and "pipeline_info.json" in r.getMessage() for r in caplog.records)


def test_the_focus_cut_dropped_for_the_last_dataset_is_forgotten(shell, tmp_path, monkeypatch):
    ctx, window, _said = shell
    load_controller.load_directory(ctx, build_mini_dataset(tmp_path / "x"))
    ctx.state.qc.focus_cut_reset_from = 0.4
    _fail_the_load_of(monkeypatch, window._persistence, "qc_params")

    load_controller.load_directory(ctx, build_mini_dataset(tmp_path / "y"))

    assert ctx.state.qc.focus_cut_reset_from is None


# ── One toast ────────────────────────────────────────────────────────────────

def test_every_notice_a_load_owes_is_in_its_one_toast(shell, tmp_path, monkeypatch):
    ctx, window, said = shell
    toasts = _toasts(window)
    monkeypatch.setattr(load_controller, "unfinished_note", lambda _d: "the run did not finish")
    monkeypatch.setattr(load_controller, "_report_incomplete_wells",
                        lambda c: c.notify.toast("2 wells are incomplete", kind="error", msec=9000))
    root = build_mini_dataset(tmp_path / "mini" / "out")
    _write(root, {"cell_sets.json": "[1]"})

    load_controller.load_directory(ctx, root)

    report = "Loaded with 1 item(s) missing: saved cells"
    assert toasts == [(f"2 wells are incomplete\nthe run did not finish\n{report}", "error", 12000)], toasts
    assert said[-1] == report, said[-1]


def test_the_one_toast_shows_both_notices_and_leaves_the_status_line_alone(shell, monkeypatch):
    """Through the window's own toast, which writes its message to the status line as well."""
    from PySide6.QtWidgets import QLabel

    from review.core.ui_helpers import toast
    from widgets.toast import Toast

    ctx, window, _said = shell
    window._status_lbl = QLabel("the report", window)
    window._set_status = window._status_lbl.setText
    window._toast = partial(toast, ctx)
    window.resize(1200, 800)
    window.show()

    with ctx.notify.one_toast():
        ctx.notify.toast("the first notice", kind="warn", msec=9000)
        ctx.notify.toast("the second notice", kind="info", msec=12000)
        assert not window.findChildren(Toast)

    shown = window.findChildren(Toast)
    assert [t._label.text() for t in shown] == ["the first notice\nthe second notice"]
    label = shown[0]._label
    assert label.height() >= 2 * label.fontMetrics().height(), "one of the two lines is cut off"
    assert window._status_lbl.text() == "the report"
    ctx.notify.toast("later")
    assert len(window.findChildren(Toast)) == 2, "a toast after the load was held"


def test_a_toast_is_held_no_longer_than_the_load(shell, tmp_path, monkeypatch):
    ctx, window, _said = shell
    toasts = _toasts(window)
    _fail_the_load_of(monkeypatch, window._persistence, "sample_variables")

    with pytest.raises(OSError):
        load_controller.load_directory(ctx, build_mini_dataset(tmp_path / "mini"))

    ctx.notify.toast("later")
    assert toasts == [("later", "info", 3500)]


def test_a_toast_that_offers_an_action_is_not_held():
    shown: list[tuple] = []
    notify = notifications.NotificationService(SimpleNamespace(window=SimpleNamespace(
        _toast=lambda msg, **kw: shown.append((msg, kw["action"])))))
    undo = ("Undo", print)

    with notify.one_toast():
        notify.toast("deleted", action=undo)
        assert shown == [("deleted", undo)]


def test_every_kind_of_toast_can_be_held():
    window = SimpleNamespace(_toast=lambda *_a, **kw: kinds.append(kw["kind"]))
    kinds: list[str] = []
    notify = notifications.NotificationService(SimpleNamespace(window=window))
    for less, more in zip(notifications._KINDS, notifications._KINDS[1:]):
        with notify.one_toast():
            for kind in (less, more, less):
                notify.toast("a", kind=kind)
    assert kinds == ["success", "warn", "warning", "error", "danger"]


@pytest.mark.parametrize("kinds", [("mystery", "warn"), ("warn", "mystery")])
def test_a_kind_of_toast_nobody_listed_is_the_least_pressing(kinds):
    shown: list[tuple] = []
    notify = notifications.NotificationService(SimpleNamespace(window=SimpleNamespace(
        _toast=lambda msg, **kw: shown.append((msg, kw["kind"])))))
    with notify.one_toast():
        for kind in kinds:
            notify.toast(kind, kind=kind)
    assert shown == [("\n".join(kinds), "warn")]


# ── A gating pass of the dataset being closed ────────────────────────────────

class _HeldPass:
    """Real gating passes, the first of which stops inside its first well until :meth:`go`."""

    def __init__(self, monkeypatch):
        self.reached, self._go, self.calls = threading.Event(), threading.Event(), 0
        real = controller.apply_fluor_gating

        def gate(df, **config):
            self.calls += 1
            if self.calls == 1:
                self.reached.set()
                assert self._go.wait(20)
            return real(df, **config)

        monkeypatch.setattr(controller, "apply_fluor_gating", gate)

    def go(self):
        self._go.set()


def _two_datasets(tmp_path, window, *, y_gated: bool):
    """X with a gate no cell passes, and Y with a gate every cell passes or with none."""
    x, y = build_mini_dataset(tmp_path / "x"), build_mini_dataset(tmp_path / "y")
    window._cell_gating_fluor_gate_edits = {}
    slice_ = window._app_state

    def saved_gates():
        if slice_.dataset.data_dir == x:
            slice_.cell_gating.fluor_gates.update(GFP=1e9)
        elif y_gated:
            slice_.cell_gating.fluor_gates.update(GFP=0.001)

    window._load_gating_from_pipeline_info = saved_gates
    return x, y


@pytest.mark.parametrize("y_gated", [False, True])
def test_a_pass_still_running_neither_gates_nor_speaks_for_the_next_dataset(shell, tmp_path, monkeypatch, qtbot,
                                                                            y_gated):
    ctx, window, said = shell
    x, y = _two_datasets(tmp_path, window, y_gated=y_gated)
    _write(y, {"cell_sets.json": "[1]"})
    held = _HeldPass(monkeypatch)
    load_controller.load_directory(ctx, x)
    of_x = ctx.runtime.cell_gating.worker
    assert held.reached.wait(20)

    load_controller.load_directory(ctx, y)
    held.go()
    qtbot.waitUntil(lambda: not of_x.isRunning() and not ctx.runtime.cell_gating.worker.isRunning(), timeout=20000)
    qtbot.wait(100)

    gated_out = {well: _left_out(ctx.state.repo.rows(well), "Included") for well in ctx.state.dataset.well_paths}
    assert not any(gated_out.values()), f"cells of Y left out by the gates of X: {gated_out}"
    applied = ctx.state.cell_gating.applied_gating
    assert (applied["fluor_gates"]["gfp"] == 0.001) if y_gated else (applied is None), applied
    assert said[-1] == "Loaded with 1 item(s) missing: saved cells", said[-3:]
    assert plot_hold.held_for(ctx) == ""


def test_a_line_already_sent_by_a_cancelled_pass_is_not_shown(shell, tmp_path, monkeypatch, qtbot):
    ctx, window, said = shell
    x, y = _two_datasets(tmp_path, window, y_gated=False)
    _write(y, {"cell_sets.json": "[1]"})
    load_controller.load_directory(ctx, x)
    of_x = ctx.runtime.cell_gating.worker
    assert of_x.wait(20000), "X's pass is over, and its signals wait for the event loop"

    load_controller.load_directory(ctx, y)
    qtbot.wait(100)

    assert said[-1] == "Loaded with 1 item(s) missing: saved cells", said[-3:]


@pytest.mark.parametrize("fails", [False, True])
def test_the_end_a_cancelled_pass_had_already_sent_is_not_shown(shell, tmp_path, monkeypatch, qtbot, fails):
    ctx, _window, said = shell
    load_controller.load_directory(ctx, build_mini_dataset(tmp_path / "mini"))
    if fails:
        def cannot(_df, **_config):
            raise ValueError("no memory")
        monkeypatch.setattr(controller, "apply_fluor_gating", cannot)
    worker = controller.cell_gating_start_gating_worker(ctx)
    assert worker.wait(20000) and worker.ended and bool(worker.error) is fails, "its signals wait for the event loop"
    before = list(said)

    load_controller._stop_the_outgoing_gating_pass(ctx)
    qtbot.wait(100)

    assert said == before


def test_a_report_owed_by_a_pass_run_at_once_instead_is_said_then(shell, tmp_path, monkeypatch, qtbot):
    ctx, window, said = shell
    x, _y = _two_datasets(tmp_path, window, y_gated=False)
    _write(x, {"cell_sets.json": "[1]"})
    held = _HeldPass(monkeypatch)
    load_controller.load_directory(ctx, x)
    of_x = ctx.runtime.cell_gating.worker
    assert held.reached.wait(20)
    said.append("something else")

    controller.cell_gating_recompute_now(ctx)

    assert said[-1] == "Loaded with 1 item(s) missing: saved cells", said[-1]
    held.go()
    assert of_x.wait(20000)
    controller.cell_gating_start_gating_worker(ctx)
    qtbot.waitUntil(lambda: said[-1] == "Cell gating applied.", timeout=20000)


def test_a_report_owed_by_a_pass_that_has_just_ended_is_still_said_last(shell, tmp_path, qtbot):
    ctx, window, said = shell
    x, _y = _two_datasets(tmp_path, window, y_gated=False)
    _write(x, {"cell_sets.json": "[1]"})
    load_controller.load_directory(ctx, x)
    assert ctx.runtime.cell_gating.worker.wait(20000), "the pass is over, and its signals wait for the event loop"

    controller.cell_gating_recompute_now(ctx)
    qtbot.wait(100)

    assert said[-1] == "Loaded with 1 item(s) missing: saved cells", said[-3:]


def test_a_pass_run_at_once_says_nothing_of_its_own(shell, tmp_path):
    ctx, _window, said = shell
    load_controller.load_directory(ctx, build_mini_dataset(tmp_path / "mini"))
    before = list(said)

    controller.cell_gating_recompute_now(ctx)

    assert said == before


def _not_saved(name: str) -> str:
    return (f"WARNING — {name} could not be saved to disk (pipeline_info.json refused the update; see the log). The edit "
            "stays in memory for this session and will be lost when it ends. See the log.")


@pytest.mark.parametrize("content", [b"{", _NOT_UTF8, b"[1]"], ids=["truncated", "not UTF-8", "a list"])
def test_a_refused_gating_edit_is_said_on_screen(shell, tmp_path, content):
    ctx, window, said = shell
    toasts = _toasts(window)
    root = build_mini_dataset(tmp_path / "mini")
    (root / "pipeline_info.json").write_bytes(content)
    load_controller.load_directory(ctx, root)
    toasts.clear()
    ctx.state.cell_gating.thresh_frac_on["GFP"] = 12.0

    refused_for_a_move = save_cell_gating(ctx)

    assert not refused_for_a_move, "the edit stays in the session, so the caller applies it"
    assert said[-1] == CANNOT_BE_READ, said[-1]
    assert toasts == [(CANNOT_BE_READ, "error", 8000)], toasts
    assert (root / "pipeline_info.json").read_bytes() == content
    controller._cell_gating_on_finished(ctx)
    assert said[-1] == CANNOT_BE_READ, "the pass's own line replaced the warning"


@pytest.mark.parametrize("present", [True, False], ids=["readable", "absent"])
def test_a_gating_edit_that_is_not_refused_says_nothing(shell, tmp_path, present):
    ctx, _window, said = shell
    root = build_mini_dataset(tmp_path / "mini")
    if not present:
        (root / "pipeline_info.json").unlink()
    load_controller.load_directory(ctx, root)
    before = list(said)
    ctx.state.cell_gating.thresh_frac_on["GFP"] = 12.0

    save_cell_gating(ctx)

    assert said == before, said[len(before):]
    assert ctx.state.cell_gating.notice_after_pass is None
    assert (root / "pipeline_info.json").exists() == present


def _left_notice(name: str) -> str:
    return (f"{name}: persistence.json could not be read when it was opened and later could, so changes made there were not "
            f"saved. Open {name} again to use the file, then make them again.")


def _reopened_notice(name: str) -> str:
    return f"Changes to {name} made before it was reopened were not saved; make them again."


def _repaired_after_opening(shell, tmp_path):
    """Dataset ``first`` opened with a damaged document, which is then repaired on disk; a second plate beside it."""
    ctx, window, said = shell
    toasts = _toasts(window)
    root = _curated(tmp_path / "first")
    good = (root / _DOC).read_bytes()
    (root / _DOC).write_bytes(good[:-5])
    load_controller.load_directory(ctx, root)
    (root / _DOC).write_bytes(good)
    said.clear(), toasts.clear()
    return ctx, window, said, toasts, root, build_mini_dataset(tmp_path / "second")


@pytest.mark.parametrize("edit", [None, "saved", "pending", "saved then pending"])
@pytest.mark.parametrize("same", [True, False], ids=["reopened", "left"])
def test_the_refused_save_is_said_only_where_it_is_true(shell, tmp_path, same, edit):
    ctx, window, said, toasts, root, other = _repaired_after_opening(shell, tmp_path)
    if edit in ("saved", "saved then pending"):
        window._persistence.save("line_order")
        assert said == [_READS_AGAIN], said
    if edit in ("pending", "saved then pending"):
        window._persistence.schedule_save("ratios")
    said.clear(), toasts.clear()
    ctx.notify.status_owner = "Bar Plots"
    opened = root if same else other

    load_controller.load_directory(ctx, opened)

    loaded = f"Loaded 4 well(s) — {opened}"
    notice = "" if edit is None else _reopened_notice("first") if same else _left_notice("first")
    assert not any(_READS_AGAIN in line for line in said), said
    assert toasts == ([(notice, "error", 12000)] if notice else []), toasts
    assert said[-1] == (notice or loaded), said[-3:]
    if notice:
        assert ctx.notify.status_owner is None, "a tab change would clear it"
        assert loaded in said, said

    said.clear(), toasts.clear()
    load_controller.load_directory(ctx, opened)
    assert (said[-1], toasts) == (loaded, []), "said again on the next load"


def test_reopening_through_a_symbolic_link_is_not_leaving(shell, tmp_path):
    ctx, window, said, toasts, root, _other = _repaired_after_opening(shell, tmp_path)
    window._persistence.save("line_order")
    link = tmp_path / "link"
    link.symlink_to(root, target_is_directory=True)
    toasts.clear()

    load_controller.load_directory(ctx, link)

    assert toasts == [(_reopened_notice("first"), "error", 12000)], toasts


def test_a_refused_save_that_a_later_one_made_good_is_not_said(shell, tmp_path):
    ctx, window, said, toasts, root, other = _repaired_after_opening(shell, tmp_path)
    good = (root / _DOC).read_bytes()
    window._persistence.save("line_order")
    (root / _DOC).write_bytes(good[:-5])
    window._persistence.save("line_order")
    assert "line_order" in json.loads((root / _DOC).read_text()), "the second save did not land"
    toasts.clear()

    load_controller.load_directory(ctx, other)

    assert toasts == [], toasts


def test_the_refused_save_and_the_new_plates_missing_items_are_both_said_after_its_gating_pass(shell, tmp_path, monkeypatch):
    ctx, window, said, toasts, _root, other = _repaired_after_opening(shell, tmp_path)
    window._persistence.save("line_order")
    said.clear(), toasts.clear()
    _start_a_pass(ctx, monkeypatch)
    window._cell_gating_fluor_gate_edits = {}
    window._load_gating_from_pipeline_info = lambda: window._app_state.cell_gating.fluor_gates.update(GFP=5.0)
    _write(other, {"cell_sets.json": "[1]"})
    gap = "Loaded with 1 item(s) missing: saved cells"
    both = f"{gap} — {_left_notice('first')}"

    load_controller.load_directory(ctx, other)

    assert said[-1] == both, said[-3:]
    assert toasts == [(f"{gap}\n{_left_notice('first')}", "error", 12000)], toasts
    controller._cell_gating_on_finished(ctx)
    assert said[-1] == both, "the pass's own line replaced it"


def test_the_refused_save_is_said_when_the_next_plate_fails_to_load(shell, tmp_path, monkeypatch):
    ctx, window, said, toasts, _root, other = _repaired_after_opening(shell, tmp_path)
    window._persistence.save("line_order")
    said.clear(), toasts.clear()
    _fail_the_load_of(monkeypatch, window._persistence, "sample_variables")

    with pytest.raises(OSError):
        load_controller.load_directory(ctx, other)

    assert said[-1] == f"Could not finish loading {other} — see the log. — {_left_notice('first')}", said[-3:]
    assert toasts == [(_left_notice("first"), "error", 12000)], toasts


def test_a_null_section_does_not_stop_the_old_file_being_absorbed(shell, tmp_path):
    ctx, _window, said = shell
    root = build_mini_dataset(tmp_path / "mini")
    _write(root, {_DOC: {"ratios": None}, "ratios.json": _ONE_RATIO})

    load_controller.load_directory(ctx, root)

    assert said[-1] == f"Loaded 4 well(s) — {root}", said[-1]
    assert json.loads((root / _DOC).read_text())["ratios"] == _ONE_RATIO
    assert not (root / "ratios.json").exists()


def test_a_null_section_beside_an_unreadable_old_file_is_named(shell, tmp_path):
    ctx, _window, said = shell
    root = build_mini_dataset(tmp_path / "mini")
    _write(root, {_DOC: {"ratios": None}, "ratios.json": "{"})

    load_controller.load_directory(ctx, root)

    assert said[-1] == "Loaded with 1 item(s) missing: ratios", said[-1]


def test_a_refused_save_after_an_earlier_one_was_left_behind_is_judged_on_its_own(shell, tmp_path):
    """Second time round on the same window: the edit is said as it is made, and a later reopening with no edit says nothing."""
    ctx, window, said, _toasts_shown, root, other = _repaired_after_opening(shell, tmp_path)
    window._persistence.save("line_order")
    load_controller.load_directory(ctx, other)          # leaves ``first``, with an edit lost
    good = (root / _DOC).read_bytes()
    (root / _DOC).write_bytes(good[:-5])
    load_controller.load_directory(ctx, root)
    (root / _DOC).write_bytes(good)
    said.clear()

    load_controller.load_directory(ctx, root)           # no edit this time

    assert said[-1] == f"Loaded 4 well(s) — {root}", said[-3:]

    load_controller.load_directory(ctx, other)
    (root / _DOC).write_bytes(good[:-5])
    load_controller.load_directory(ctx, root)
    (root / _DOC).write_bytes(good)
    said.clear()

    window._persistence.save("line_order")

    assert said == [_READS_AGAIN], said


# ── One bad record, or value, inside a readable file ─────────────────────────


def _override(nid, **changes):
    return {"well": "A01", "fov": "1", "tp": "48", "nucleus_id": str(nid), "included": "0", "seg_fp": "", **changes}


def test_an_override_that_cannot_be_used_is_counted_and_the_others_apply(shell, tmp_path):
    ctx, _window, said = shell
    root = build_mini_dataset(tmp_path / "mini")
    with zipfile.ZipFile(root / "A01_out.zip", "w"):
        pass
    bad = ["row", _override(3, well=""), _override(4, fov=None), _override(5, included=None),
           _override(6, included="yes"), _override(7, included=True), _override(8, nucleus_id="")]
    # A row of an earlier segmentation is left out on purpose, and one for a well not loaded here is kept: neither counts.
    ignored = [_override(9, seg_fp="1"), _override(1, well="H12")]
    _write(root, {"cell_overrides.json": {"version": 2, "overrides": [_override(1), _override(2, included=0), *bad, *ignored]}})

    load_controller.load_directory(ctx, root)

    assert said[-1] == "Loaded with 1 item(s) missing: cell overrides: 7 of 11 records unreadable", said[-1]
    assert sorted((well, nid, val) for (well, _f, _t, nid), val in ctx.runtime.review.included_overrides.items()) == [
        ("A01", "1", "0"), ("A01", "2", "0"), ("H12", "1", "0")]
    assert _left_out(ctx.state.repo.rows("A01"), "Curation_Pass") == 2, "an unusable row excluded its cell"


def test_a_file_whose_every_override_is_unusable_says_so(shell, tmp_path):
    ctx, _window, said = shell
    root = build_mini_dataset(tmp_path / "mini")
    _write(root, {"cell_overrides.json": {"version": 2, "overrides": [_override(1, included="maybe")]}})

    load_controller.load_directory(ctx, root)

    assert said[-1] == "Loaded with 1 item(s) missing: cell overrides: 1 of 1 record unreadable", said[-1]


_CELL = ["A01", "1", "24", "1"]


def test_saved_cell_sets_and_cells_that_cannot_be_used_are_counted(shell, tmp_path):
    ctx, _window, said = shell
    root = build_mini_dataset(tmp_path / "mini")
    good = {"name": "good", "cells": [_CELL, ["A01", "1", "24", 2], ["A01"], 5, "abcd", ["A01", "1", None, "3"]]}
    bad = ["row", {"cells": [_CELL]}, {"name": "c", "cells": 5}, {"name": 3}, {"name": "f", "cells": [], "fingerprints": [1]}]
    _write(root, {"cell_sets.json": {"version": 1, "exclude": "good", "highlight": None, "sets": [good, *bad]}})

    load_controller.load_directory(ctx, root)

    assert said[-1] == ("Loaded with 2 item(s) missing: saved cells: 5 of 6 sets unreadable; "
                        "saved cells: 4 of 6 cells unreadable"), said[-1]
    (only,) = ctx.state.cell_sets.sets
    assert (only.name, sorted(only.cells), ctx.state.cell_sets.exclude) == (
        "good", [("A01", "1", "24", "1"), ("A01", "1", "24", "2")], "good")


def test_a_left_out_set_that_is_not_there_is_named(shell, tmp_path):
    ctx, _window, said = shell
    root = build_mini_dataset(tmp_path / "mini")
    _write(root, {"cell_sets.json": {"version": 1, "exclude": "gone", "highlight": "also gone",
                                     "sets": [{"name": "good", "cells": [_CELL]}, 7]}})

    load_controller.load_directory(ctx, root)

    assert said[-1] == ("Loaded with 2 item(s) missing: which saved cells are left out and which saved cells are "
                        "highlighted; saved cells: 1 of 2 sets unreadable"), said[-1]


def test_field_exclusions_and_triage_decisions_that_cannot_be_used_are_counted_together(shell, tmp_path):
    ctx, _window, said = shell
    root = build_mini_dataset(tmp_path / "mini")
    exclusion = {"well": "A01", "fov": "1", "timepoint": "0h", "reason": "debris", "at": ""}
    _write(root, {_DOC: {
        "field_exclusions": [exclusion, "junk", {"fov": "1"}, {**exclusion, "well": "H12"}],
        "triage_decisions": {"a": {"state": "accepted"}, "b": {"state": "open"}, "c": 5},
    }})

    load_controller.load_directory(ctx, root)

    assert said[-1] == ("Loaded with 2 item(s) missing: field exclusions: 2 of 4 records unreadable; "
                        "triage decisions: 2 of 3 records unreadable"), said[-1]
    assert sorted(well for well, _f, _t in ctx.state.dataset.field_exclusions) == ["A01", "H12"]
    assert list(ctx.state.dataset.triage_decisions) == ["a"]
    assert _cells_excluded_by_field(ctx) == CELLS_PER_TP


@pytest.mark.parametrize("key, wrong", [
    ("min_area", "large"), ("max_area", "5"), ("min_area", True), ("min_solidity", -1), ("max_region_area", [1]),
    ("min_circularity", float("nan")), ("max_circularity", {}), ("focus_min", "0.1"), ("enabled", "false"),
    ("max_area", float("inf")),
    ("exclude_border_cells", 1), ("exclude_flagged_fields", None), ("exclude_soft_cells", "no"),
    ("exclude_soft_nanowells", 0), ("nanowell_focus_fraction", "0.5"), ("nanowell_focus_fraction", 7),
    ("population", "1"), ("population", 1.5), ("size_unit", 5), ("size_classes", "big")])
def test_a_threshold_of_the_wrong_type_is_named_and_left_unset(shell, tmp_path, key, wrong):
    ctx, _window, said = shell
    root = build_mini_dataset(tmp_path / "mini")
    _write(root, {_DOC: {"qc_params": {key: wrong}}})
    load_controller.load_directory(ctx, root)
    unset = qc_params.QCParams.from_dict({})
    total = 1

    assert said[-1] == f"Loaded with 1 item(s) missing: QC thresholds: 1 of {total} value unreadable", said[-1]
    got = getattr(ctx.state.qc.params, key)
    assert got == (True if key == "exclude_border_cells" else getattr(unset, key)), got
    assert json.loads((root / _DOC).read_text())["qc_params"].keys() == {key}


def test_the_good_thresholds_beside_a_bad_one_are_in_force(shell, tmp_path):
    ctx, _window, said = shell
    root = build_mini_dataset(tmp_path / "mini")
    saved = {"enabled": True, "min_area": "large", "max_area": 1e6, "min_solidity": 0, "newer_key": "x",
             "size_classes": [7, {"label": "DC", "min_area": "350", "max_area": 1200}]}
    _write(root, {_DOC: {"qc_params": saved}})

    load_controller.load_directory(ctx, root)

    assert said[-1] == "Loaded with 1 item(s) missing: QC thresholds: 3 of 8 values unreadable", said[-1]
    params = ctx.state.qc.params
    assert (params.enabled, params.min_area, params.max_area, params.min_solidity) == (True, None, 1e6, None)
    assert [(c.label, c.min_area, c.max_area) for c in params.size_classes.classes] == [("", None, None), ("DC", None, 1200.0)]


def test_files_with_nothing_dropped_say_nothing(shell, tmp_path):
    ctx, _window, said = shell
    root = _curated(tmp_path / "x")
    doc = json.loads((root / _DOC).read_text())
    doc["qc_params"] = {**qc_params.QCParams(enabled=True, min_area=1.0, population=1).to_dict(),
                        "size_classes": [{"label": "T", "min_area": 80, "max_area": None, "unit": "µm³"}]}
    _write(root, {_DOC: doc})

    load_controller.load_directory(ctx, root)

    assert said[-1] == f"Loaded 4 well(s) — {root}", said[-1]


def test_a_saved_view_from_a_version_that_cannot_be_brought_up_is_named(shell, tmp_path):
    ctx, _window, said = shell
    root = build_mini_dataset(tmp_path / "mini")
    _write(root, {_DOC: {"view_state": {"schema_version": 999}}})

    load_controller.load_directory(ctx, root)

    assert said[-1] == "Loaded with 1 item(s) missing: saved view", said[-1]


@pytest.mark.parametrize("key, name", [("cell_gating", "gates and ON cutoffs"), ("sample_definitions", "sample definitions"),
                                       ("variables", "sample variables")])
def test_a_saved_block_of_the_wrong_type_in_the_run_record_is_named(shell, tmp_path, key, name):
    ctx, _window, said = shell
    root = build_mini_dataset(tmp_path / "mini")
    _write(root, {"pipeline_info.json": {**json.loads((root / "pipeline_info.json").read_text()), key: 5}})

    load_controller.load_directory(ctx, root)

    assert said[-1] == f"Loaded with 1 item(s) missing: {name}", said[-1]


def test_entries_of_the_run_record_of_the_wrong_type_are_named_in_one_item(shell, tmp_path):
    ctx, _window, said = shell
    root = build_mini_dataset(tmp_path / "mini")
    info = json.loads((root / "pipeline_info.json").read_text())
    _write(root, {"pipeline_info.json": {**info, "run_check": [1], "shape_features": "area", "tracking": None}})

    load_controller.load_directory(ctx, root)

    assert said[-1] == "Loaded with 1 item(s) missing: pipeline_info.json entries run_check, shape_features", said[-1]
