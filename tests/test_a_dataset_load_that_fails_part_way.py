"""A dataset load whose saved analysis cannot all be read still finishes what it can, and says what it could not.

Driven through ``load_controller.load_directory`` with a production ``ViewerContext`` and the real persistence
registry; only the shell's widgets are stand-ins.
"""

from __future__ import annotations

import logging
from functools import partial
from types import SimpleNamespace

import pytest

pytest.importorskip("PySide6")

from review.core import idle_memory, load_controller  # noqa: E402
from review.core.channel_state_controller import set_ratio_metrics  # noqa: E402
from review.data import saved_cells_gate  # noqa: E402
from review.data.data_loading import extract_well_token  # noqa: E402
from review.data.field_exclusions import EXCLUDED_FIELD_COLUMN  # noqa: E402
from review.persistence import _doc  # noqa: E402
from review.persistence.registry import build_persistence_registry  # noqa: E402
from tests._minimal_shell import minimal_shell  # noqa: E402
from tests.fixtures.mini_dataset import CELLS_PER_TP, build_mini_dataset  # noqa: E402


class _Bar:
    def __init__(self):
        self.visible = False

    def setVisible(self, on):
        self.visible = bool(on)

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
        real(domain)

    monkeypatch.setattr(persistence, "load", load)
    return asked


def test_a_load_that_raises_part_way_closes_its_progress_display(shell, tmp_path, monkeypatch):
    ctx, window, _said = shell
    _fail_the_load_of(monkeypatch, window._persistence, "sample_variables")

    with pytest.raises(OSError):
        load_controller.load_directory(ctx, build_mini_dataset(tmp_path / "mini"))

    bar = ctx.widgets.get_or_none("_progress_bar")
    assert not bar.visible, "the load raised and left its progress bar on screen"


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
    warned = [r.getMessage() for r in caplog.records if r.name == "review.swallowed" and r.levelno == logging.WARNING]
    assert len(warned) == 1 and warned[0].endswith(f"loading {LAYERS[domain]}"), warned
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


def test_every_layer_that_is_read_is_also_applied_to_the_rows(shell, tmp_path, monkeypatch):
    ctx, _window, _said = shell
    applied: list[str] = []
    monkeypatch.setattr(saved_cells_gate, "apply_saved_cells_gate_to_cache", lambda _ctx: applied.append("saved cells"))
    real_call = ctx.features.call

    def call(name, *args, **kwargs):
        applied.append(name)
        return real_call(name, *args, **kwargs)

    monkeypatch.setattr(ctx.features, "call", call)

    load_controller.load_directory(ctx, _dataset_with_an_excluded_field(tmp_path))

    wanted = ["saved cells", "qc.recompute_all", "qc.refresh_gate_widgets", "crop.project_cache"]
    assert [name for name in applied if name in wanted][:4] == wanted, applied


def test_a_load_that_reads_every_layer_reports_none_missing(shell, tmp_path):
    ctx, _window, said = shell
    root = _dataset_with_an_excluded_field(tmp_path)

    load_controller.load_directory(ctx, root)

    assert said[-1] == f"Loaded 4 well(s) — {root}", said[-3:]


def test_the_real_app_reads_every_layer_of_an_ordinary_dataset(viewer_app, mini_dataset):
    """Through the real constructor: no layer raises there, so the load reports nothing missing."""
    viewer_app._load_path(mini_dataset)

    assert viewer_app._status_lbl.text().startswith("Loaded 4 well(s)"), viewer_app._status_lbl.text()
