"""A dataset load whose saved analysis cannot all be read still finishes what it can, and says what it could not.

Driven through ``load_controller.load_directory`` with a production ``ViewerContext`` and the real persistence
registry; only the shell's widgets are stand-ins.
"""

from __future__ import annotations

import gzip
import json
import logging
import zipfile
from functools import partial
from types import SimpleNamespace

import pandas as pd
import pytest

pytest.importorskip("PySide6")

from review.core import idle_memory, load_controller, selection_controller  # noqa: E402
from review.core.channel_state_controller import set_ratio_metrics  # noqa: E402
from review.data.data_loading import extract_well_token  # noqa: E402
from review.data.field_exclusions import EXCLUDED_FIELD_COLUMN  # noqa: E402
from review.features.crop.region import CENTROID_COL_COL, CENTROID_ROW_COL  # noqa: E402
from review.features.home.cell_gating import controller  # noqa: E402
from review.persistence import _doc, view_state  # noqa: E402
from review.persistence.registry import build_persistence_registry  # noqa: E402
from tests._minimal_shell import minimal_shell  # noqa: E402
from tests.fixtures.mini_dataset import CELLS_PER_TP, build_mini_dataset  # noqa: E402


class _Bar:
    def __init__(self):
        self.visible = False

    def setVisible(self, on):
        self.visible = bool(on)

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
    assert said[-1] == f"Restored with 1 setting(s) missing: {LAYERS[domain]}", said[-3:]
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
    assert said[-1] == "Restored with 1 setting(s) missing: cell overrides", said[-3:]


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

    assert said[-1] == f"Restored with 1 setting(s) missing: {layer}", said[-3:]


def test_two_unreadable_files_are_both_named(shell, tmp_path, monkeypatch):
    ctx, window, said = shell
    toasts: list[str] = []
    monkeypatch.setattr(ctx.notify, "toast", lambda msg, **_kw: toasts.append(msg))
    root = build_mini_dataset(tmp_path / "mini")
    _write(root, {"cell_overrides.json": "[1]", "cell_sets.json": '{"sets": ['})

    load_controller.load_directory(ctx, root)

    both = "Restored with 2 setting(s) missing: cell overrides, saved cells"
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

    reports = [s for s in said if "setting(s) missing" in s]
    assert len(reports) == 1 and reports[0] == said[-1], reports
    assert said[-1] == "Restored with 2 setting(s) missing: selected wells, saved cells", said[-1]
    logged = [r.getMessage() for r in caplog.records if "setting(s) missing" in r.getMessage()]
    assert logged == [said[-1] + "."], logged


def test_a_field_exclusion_that_cannot_be_applied_to_a_well_names_the_well(shell, tmp_path, monkeypatch):
    ctx, _window, said = shell
    monkeypatch.setattr(load_controller, "apply_field_exclusions_to_cache", lambda _ctx: ["A01", "B02"])

    load_controller.load_directory(ctx, build_mini_dataset(tmp_path / "mini"))

    assert said[-1] == "Restored with 1 setting(s) missing: field exclusions for A01, B02", said[-1]


def test_a_crop_that_cannot_be_applied_to_a_well_names_the_well(shell, tmp_path, monkeypatch):
    ctx, _window, said = shell
    real = ctx.features.query
    monkeypatch.setattr(ctx.features, "query",
                        lambda name, *a, **kw: ["A02"] if name == "crop.project_cache" else real(name, *a, **kw))

    load_controller.load_directory(ctx, build_mini_dataset(tmp_path / "mini"))

    assert said[-1] == "Restored with 1 setting(s) missing: crop region for A02", said[-1]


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

    assert "setting(s) missing" in said[-1], said[-1]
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

    def isRunning(self):
        return True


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

    gap = "Restored with 1 setting(s) missing: saved cells"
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

    assert said[-1] == "Restored with 1 setting(s) missing: saved cells — refused", said[-1]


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

    assert said[-1] == "Restored with 1 setting(s) missing: saved cells", said[-1]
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

    assert said[-1] == "Restored with 2 setting(s) missing: cell overrides, triage decisions", said[-1]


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

    assert said[-1] == "Restored with 1 setting(s) missing: saved view", said[-1]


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
