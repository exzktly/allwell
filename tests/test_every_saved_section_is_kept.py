"""Every saved section a load did not read is copied before it is saved over, and nothing of the last dataset goes in.

Driven through ``load_controller.load_directory`` with a production ``ViewerContext``, each domain's registered save and
real files. The list of sections is the registry's, so a new one needs a row in :data:`VALUES`.
"""

from __future__ import annotations

import json

import pytest

pytest.importorskip("PySide6")

from review.core import load_controller  # noqa: E402
from review.domain.qc_params import QCParams  # noqa: E402
from review.persistence import _doc, keep_copy  # noqa: E402
from review.persistence.registry import build_persistence_registry  # noqa: E402
from tests.fixtures.mini_dataset import build_mini_dataset  # noqa: E402
from tests.test_a_damaged_curation_file_is_kept import _copies, _copy_name  # noqa: E402
from tests.test_a_dataset_load_that_fails_part_way import build_shell  # noqa: E402

DOC = _doc.PERSISTENCE_FILENAME
#: Registry domains saved into ``pipeline_info.json``, which keeps no copy (saved blocks there are not covered).
IN_PIPELINE_INFO = {"notes", "sample_definitions", "sample_variables"}


def _ratio(mark):
    return [{"name": mark, "numerator_channel": "gfp", "denominator_channel": "nir", "epsilon": 1.0}]


#: A saved value of each section that holds *mark* somewhere the app writes back.
VALUES = {
    "ratios": _ratio,
    "plot_groups": lambda mark: [{"name": mark, "wells": ["A01"]}],
    "export_groups": lambda mark: {mark: []},
    "line_order": lambda mark: {"version": 1, "wells": [mark], "rsets": []},
    "heatmap_layouts": lambda mark: {"layouts": [{"name": mark, "rows": 1, "cols": 1, "cells": []}], "settings": {"cmap": mark}},
    "view_state": lambda mark: {"schema_version": 1, "selected_wells": [mark]},
    "nanowell": lambda mark: {"control": mark},
    "multivariate": lambda mark: {"feature_cols": [mark]},
    "field_exclusions": lambda mark: [{"well": "A01", "fov": "1", "timepoint": "0h", "reason": mark, "at": ""}],
    "triage_decisions": lambda mark: {mark: {"state": "accepted", "note": mark, "at": ""}},
    "crop_region": lambda mark: {"region": [1, 2, 3, 4] if mark == "X" else [5, 6, 7, 8]},
    "qc_params": lambda mark: {"min_area": 1111 if mark == "X" else 2222},
}


@pytest.fixture
def shell(qtbot, monkeypatch):
    return build_shell(qtbot, monkeypatch)


def _sections():
    domains = set(build_persistence_registry(None)._save)
    return sorted(domains - IN_PIPELINE_INFO - set(keep_copy.OWN_FILES))


def test_every_registered_domain_is_one_the_guard_knows():
    known = set(_doc.SECTION_TYPES) | set(keep_copy.CURATION_SECTIONS)
    assert set(_sections()) <= known, set(_sections()) - known
    assert set(_sections()) <= set(VALUES), "give the new section a value here"


def _dataset(tmp_path, name, mark):
    root = build_mini_dataset(tmp_path / name)
    content = json.dumps({"schema_version": _doc.SCHEMA_VERSION, **{key: make(mark) for key, make in VALUES.items()}}).encode()
    (root / DOC).write_bytes(content)
    return root, content


def _stop(*_a, **_k):
    raise RuntimeError("injected")


def _marks(value, mark):
    """Whether *value*, a saved section, holds anything of the dataset marked *mark*."""
    text = json.dumps(value)
    return f'"{mark}"' in text or {"Y": ("2222", "[5, 6, 7, 8]"), "X": ("1111", "[1, 2, 3, 4]")}[mark][0] in text \
        or {"Y": "[5, 6, 7, 8]", "X": "[1, 2, 3, 4]"}[mark] in text


@pytest.mark.parametrize("section", _sections())
def test_a_section_a_stopped_load_had_not_read_is_copied_and_holds_nothing_of_the_last_dataset(
        shell, qtbot, tmp_path, monkeypatch, section):
    ctx, window, said = shell
    x, content = _dataset(tmp_path, "x", "X")
    y, _ = _dataset(tmp_path, "y", "Y")
    load_controller.load_directory(ctx, y)
    for name in ("multivariate", "nanowell"):               # loaded when their page is first shown
        window._persistence.load(name)
    with monkeypatch.context() as m:
        m.setattr(load_controller, "_open_wells", _stop)
        with pytest.raises(RuntimeError, match="injected"):
            load_controller.load_directory(ctx, x)
    if section == "view_state":                             # written only when something was set since
        ctx.state.selection.selected_wells = {"A02"}
    if section == "qc_params":                              # likewise: unset thresholds write nothing
        ctx.state.qc.params = QCParams(min_area=7)
    assert _copies(x) == []

    window._persistence.save(section)
    qtbot.wait(1)

    saved = json.loads((x / DOC).read_text()).get(section)
    assert not _marks(saved, "Y"), saved
    assert _copies(x) == [_copy_name(DOC)], (saved, said[-3:])
    assert (x / _copy_name(DOC)).read_bytes() == content
    name = {**{k: n for k, (_t, n) in _doc.SECTION_TYPES.items()}, **keep_copy.CURATION_SECTIONS}[section]
    assert said[-1] == (f"persistence.json ({name}) was not read, because this dataset did not finish loading. It was "
                        "kept as persistence.unreadable-1.json before saving over it."), said[-3:]


@pytest.mark.parametrize("name", ["cell_overrides.json", "cell_sets.json"])
def test_the_files_of_their_own_are_noted_by_a_stopped_load(shell, tmp_path, monkeypatch, name):
    ctx, _window, _said = shell
    x, _ = _dataset(tmp_path, "x", "X")
    with monkeypatch.context() as m:
        m.setattr(load_controller, "_open_wells", _stop)
        with pytest.raises(RuntimeError, match="injected"):
            load_controller.load_directory(ctx, x)

    assert name in ctx.state.dataset.damaged_files


def test_a_late_failure_notes_what_is_loaded_after_it_and_a_later_load_of_that_settles_it(shell, tmp_path, monkeypatch):
    ctx, window, _said = shell
    x, _ = _dataset(tmp_path, "x", "X")
    with monkeypatch.context() as m:
        m.setattr(load_controller, "recalculate_threshold", _stop)
        with pytest.raises(RuntimeError, match="injected"):
            load_controller.load_directory(ctx, x)

    assert set(ctx.state.dataset.damaged_sections) == {"multivariate", "nanowell"}

    window._persistence.load("nanowell")                    # the page is shown: what is saved is on screen
    assert set(ctx.state.dataset.damaged_sections) == {"multivariate"}
    window._persistence.save("nanowell")
    assert _copies(x) == []


def test_a_saved_plot_is_read_when_used_and_is_not_noted(shell, tmp_path, monkeypatch):
    ctx, _window, _said = shell
    x, _ = _dataset(tmp_path, "x", "X")
    doc = json.loads((x / DOC).read_text())
    doc["saved_plots"] = []
    (x / DOC).write_text(json.dumps(doc))
    with monkeypatch.context() as m:
        m.setattr(load_controller, "_open_wells", _stop)
        with pytest.raises(RuntimeError, match="injected"):
            load_controller.load_directory(ctx, x)

    assert "saved_plots" not in ctx.state.dataset.damaged_sections


def test_a_section_of_the_wrong_type_is_noted_when_the_load_stops_before_checking_types(shell, tmp_path, monkeypatch):
    ctx, _window, _said = shell
    x = build_mini_dataset(tmp_path / "x")
    (x / DOC).write_text(json.dumps({"saved_plots": {"a": 1}}))
    with monkeypatch.context() as m:
        m.setattr(load_controller, "_open_wells", _stop)
        with pytest.raises(RuntimeError, match="injected"):
            load_controller.load_directory(ctx, x)

    assert ctx.state.dataset.damaged_sections["saved_plots"].why == keep_copy.UNREAD


def test_the_last_datasets_settings_are_dropped_before_the_next_is_read(shell, tmp_path, monkeypatch):
    ctx, window, _said = shell
    y, _ = _dataset(tmp_path, "y", "Y")
    load_controller.load_directory(ctx, y)
    assert [r.name for r in ctx.state.channel.ratio_metrics] == ["Y"]
    for name in ("multivariate", "nanowell"):
        window._persistence.load(name)
    heatmap = ctx.state.feature_slice("heatmap")
    heatmap.log_scale, heatmap.restored_layout = True, object()
    reloaded = []
    panel = type("Panel", (), {"_reload_persisted_groups": lambda self: reloaded.append(
        dict(ctx.runtime.batch_export.export_groups_doc))})()
    ctx.runtime.batch_export.inline_state = {"panels": {"bar": panel}}
    from review.data import data_loading
    monkeypatch.setattr(data_loading, "reset_missing_area_warnings", _stop)  # the first thing after the settings

    with pytest.raises(RuntimeError, match="injected"):
        load_controller.load_directory(ctx, build_mini_dataset(tmp_path / "x"))

    assert ctx.state.channel.ratio_metrics == []
    assert ctx.runtime.heatmap.layouts == [] and not heatmap.persisted_settings and heatmap.restored_layout is None
    assert heatmap.log_scale is False, "the heat map settings were not read, so they are the defaults"
    assert ctx.runtime.batch_export.export_groups_doc == {} and reloaded == [{}]
    assert ctx.state.feature_slice("multivariate").feature_cols == []
    assert ctx.state.feature_slice("nanowell").control == ""


def test_a_load_that_finishes_leaves_the_heat_map_settings_on_screen(shell, tmp_path):
    ctx, _window, _said = shell
    load_controller.load_directory(ctx, build_mini_dataset(tmp_path / "y"))
    ctx.state.feature_slice("heatmap").log_scale = True

    load_controller.load_directory(ctx, build_mini_dataset(tmp_path / "x"))

    assert ctx.state.feature_slice("heatmap").log_scale is True


def test_a_failure_after_the_heat_map_settings_were_read_keeps_them(shell, tmp_path, monkeypatch):
    ctx, _window, _said = shell
    x, _ = _dataset(tmp_path, "x", "X")
    with monkeypatch.context() as m:
        m.setattr(load_controller, "recalculate_threshold", _stop)
        with pytest.raises(RuntimeError, match="injected"):
            load_controller.load_directory(ctx, x)

    assert ctx.state.feature_slice("heatmap").persisted_settings == {"cmap": "X"}
