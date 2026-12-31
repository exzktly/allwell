"""A dataset whose load failed is not saved over when it is left: only what the user set since is written.

Driven through ``load_controller.load_directory`` with a production ``ViewerContext``, the real persistence registry and
real files.
"""

from __future__ import annotations

import json

import pytest

pytest.importorskip("PySide6")

from review.core import load_controller  # noqa: E402
from review.core.window_close import save_before_close  # noqa: E402
from review.data import data_loading  # noqa: E402
from review.persistence import _doc  # noqa: E402
from tests.fixtures.mini_dataset import build_mini_dataset  # noqa: E402
from tests.test_a_dataset_load_that_fails_part_way import build_shell  # noqa: E402


@pytest.fixture
def shell(qtbot, monkeypatch):
    return build_shell(qtbot, monkeypatch)


def _files(root) -> dict[str, bytes]:
    return {str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def _saved_with_a_view(ctx, tmp_path):
    """Dataset X, saved by the application itself with a view that is nothing like the default, and dataset Y."""
    x, y = build_mini_dataset(tmp_path / "x"), build_mini_dataset(tmp_path / "y")
    load_controller.load_directory(ctx, x)
    plot = ctx.state.plot
    plot.use_fov_replicates = True
    plot.use_sem = False
    plot.time_scale = 2.0
    plot.show_value_labels = True
    ctx.state.selection.selected_wells = {"A02", "B01"}
    ctx.state.selection.notes_text = "plate from Tuesday"
    load_controller.load_directory(ctx, y)
    view = json.loads((x / _doc.PERSISTENCE_FILENAME).read_text())["view_state"]
    assert view["use_fov_replicates"] is True and view["selected_wells"] == ["A02", "B01"], view
    return x, y


def _raise(*_a, **_k):
    raise RuntimeError("injected")


def _fail_domain(persistence, name):
    real = persistence.load

    def load(domain):
        if domain == name:
            _raise()
        return real(domain)
    return load


#: Each phase of a load, as ``(target, attribute, replacement)`` built from ``(ctx, window)``.
PHASES = {
    "clearing the last dataset": lambda ctx, window: (data_loading, "reset_missing_area_warnings", _raise),
    "reading the wells": lambda ctx, window: (load_controller, "_open_wells", _raise),
    "restoring saved analysis": lambda ctx, window: (load_controller, "_persistence_doc_gaps", _raise),
    "rebuilding fields of view": lambda ctx, window: (window, "_rebuild_all_fovs_cache", _raise),
    "sample variables": lambda ctx, window: (window._persistence, "load",
                                             _fail_domain(window._persistence, "sample_variables")),
    "curation layers": lambda ctx, window: (load_controller, "_load_curation_layers", _raise),
    "ratio metrics": lambda ctx, window: (load_controller, "set_ratio_metrics", _raise),
    "heat map layouts": lambda ctx, window: (window._persistence, "load",
                                             _fail_domain(window._persistence, "heatmap_layouts")),
    "channels and gates": lambda ctx, window: (load_controller, "recalculate_threshold", _raise),
    "ratio panel": lambda ctx, window: (load_controller, "refresh_ratio_panel", _raise),
    "gating pass": lambda ctx, window: (load_controller, "_kick_off_gating_owing", _raise),
    "preparing tabs": lambda ctx, window: (ctx.features, "with_hook", _raise),
    "drawing plots": lambda ctx, window: (load_controller, "_hand_plots_to_gating_or_release", _raise),
    "last lines": lambda ctx, window: (load_controller, "_say_loaded", _raise),
}


def _fail_to_load(ctx, window, monkeypatch, x, phase):
    with monkeypatch.context() as m:
        target, name, value = PHASES[phase](ctx, window)
        m.setattr(target, name, value)
        with pytest.raises(RuntimeError, match="injected"):
            load_controller.load_directory(ctx, x)


@pytest.mark.parametrize("leaving", ["switch", "close"])
@pytest.mark.parametrize("phase", sorted(PHASES))
def test_no_file_of_a_dataset_that_failed_to_load_changes_when_it_is_left(shell, tmp_path, monkeypatch, phase, leaving):
    ctx, window, _said = shell
    x, y = _saved_with_a_view(ctx, tmp_path)
    before = _files(x)

    _fail_to_load(ctx, window, monkeypatch, x, phase)
    if leaving == "switch":
        load_controller.load_directory(ctx, y)
    else:
        save_before_close(window)

    after = _files(x)
    changed = sorted(name for name in before.keys() | after.keys() if before.get(name) != after.get(name))
    assert not changed, f"leaving a dataset that failed in {phase!r} rewrote {changed}: " + str(
        {name: after.get(name) for name in changed})


@pytest.mark.parametrize("phase", ["reading the wells", "drawing plots"])
def test_what_is_set_after_a_failed_load_is_saved_and_the_rest_of_the_view_stays(shell, tmp_path, monkeypatch, phase):
    ctx, window, _said = shell
    x, y = _saved_with_a_view(ctx, tmp_path)
    before = json.loads((x / _doc.PERSISTENCE_FILENAME).read_text())["view_state"]
    _fail_to_load(ctx, window, monkeypatch, x, phase)

    ctx.state.plot.response_color_mode = "sentinel"
    ctx.state.selection.selected_wells = {"A01"}
    load_controller.load_directory(ctx, y)

    after = json.loads((x / _doc.PERSISTENCE_FILENAME).read_text())["view_state"]
    assert after == {**before, "response_color_mode": "sentinel", "selected_wells": ["A01"]}


def test_nothing_is_written_when_the_view_could_not_be_taken(shell, tmp_path, monkeypatch):
    ctx, window, _said = shell
    x, y = _saved_with_a_view(ctx, tmp_path)
    before = _files(x)
    from review.core import view_state_controller as view_state

    with monkeypatch.context() as m:
        m.setattr(view_state, "snapshot", _raise)
        _fail_to_load(ctx, window, monkeypatch, x, "reading the wells")
    ctx.state.selection.selected_wells = {"A01"}
    load_controller.load_directory(ctx, y)

    assert _files(x) == before


def test_the_next_dataset_is_saved_as_usual(shell, tmp_path, monkeypatch):
    ctx, window, _said = shell
    x, y = _saved_with_a_view(ctx, tmp_path)
    _fail_to_load(ctx, window, monkeypatch, x, "reading the wells")
    load_controller.load_directory(ctx, y)

    assert ctx.state.dataset.view_at_failed_load is None
    ctx.state.plot.use_fov_replicates = True
    load_controller.load_directory(ctx, x)

    assert json.loads((y / _doc.PERSISTENCE_FILENAME).read_text())["view_state"]["use_fov_replicates"] is True


def test_nothing_of_the_last_dataset_is_carried_into_the_one_that_failed(shell, tmp_path, monkeypatch):
    ctx, window, _said = shell
    x, y = _saved_with_a_view(ctx, tmp_path)
    ctx.runtime.view_state.pending = {"Heat Map": {"of": "dataset Y"}}
    ctx.runtime.view_state.absent_wells = {"H12"}

    _fail_to_load(ctx, window, monkeypatch, x, "reading the wells")

    assert ctx.runtime.view_state.pending is None
    ctx.state.selection.selected_wells = {"A01"}
    load_controller.load_directory(ctx, y)
    assert json.loads((x / _doc.PERSISTENCE_FILENAME).read_text())["view_state"]["selected_wells"] == ["A01"]


def test_a_dataset_that_had_no_saved_view_gets_only_what_was_set(shell, tmp_path, monkeypatch):
    ctx, window, _said = shell
    x, y = build_mini_dataset(tmp_path / "x"), build_mini_dataset(tmp_path / "y")
    _fail_to_load(ctx, window, monkeypatch, x, "reading the wells")
    ctx.state.plot.use_sem = not ctx.state.plot.use_sem
    chosen = ctx.state.plot.use_sem
    load_controller.load_directory(ctx, y)

    saved = json.loads((x / _doc.PERSISTENCE_FILENAME).read_text())["view_state"]
    assert saved == {"schema_version": 1, "use_sem": chosen}


def test_a_reset_of_the_view_after_a_failed_load_saves_the_reset(shell, tmp_path, monkeypatch):
    from review.core import view_state_controller as view_state

    ctx, window, _said = shell
    x, _y = _saved_with_a_view(ctx, tmp_path)
    _fail_to_load(ctx, window, monkeypatch, x, "reading the wells")

    view_state.reset(ctx)

    saved = json.loads((x / _doc.PERSISTENCE_FILENAME).read_text())["view_state"]
    assert (saved["use_fov_replicates"], saved["selected_wells"], saved["time_scale"]) == (False, [], 1.0), saved


def test_a_page_that_was_never_opened_keeps_its_saved_block(shell, tmp_path, monkeypatch):
    """A block that appears on a page nobody opened holds that page's defaults."""
    from review.core import view_failed_load as failed_load
    from review.core import view_state_controller as view_state

    ctx, window, _said = shell
    x, _y = _saved_with_a_view(ctx, tmp_path)
    _fail_to_load(ctx, window, monkeypatch, x, "reading the wells")
    now = view_state.snapshot(ctx)
    now["tabs"] = {**now["tabs"], "A page built since": {"rows": 1}}

    assert failed_load.only_what_was_set(ctx, {"tabs": {}}, now) is None


def test_a_page_is_taken_as_it_opened_the_first_time_only(shell, tmp_path, monkeypatch):
    from review.core import view_failed_load as failed_load
    from review.core import view_state_controller as view_state

    ctx, window, _said = shell
    x, _y = _saved_with_a_view(ctx, tmp_path)
    _fail_to_load(ctx, window, monkeypatch, x, "reading the wells")
    page = {"rows": 1}
    monkeypatch.setattr(view_state, "snapshot", lambda _ctx: {"tabs": {"A page": dict(page)}})

    failed_load.note_page_opened(ctx, "A page")
    page["rows"] = 2                                    # set by the user, then the page is opened again
    failed_load.note_page_opened(ctx, "A page")

    assert ctx.state.dataset.view_at_failed_load["tabs"]["A page"] == {"rows": 1}
