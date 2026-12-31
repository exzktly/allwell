"""The heat map restores the timepoint the user chose, not a combo position.

The Heat Map draws exactly one timepoint, and the saved settings block used to
name it by ``tp_index`` — the position of the item in a combo that
``refresh_heatmap_timepoints`` rebuilds from the plate's own timepoints. The
documented add-timepoints workflow re-runs a plate with extra timepoints and
reloads it, which renumbers every position: a heat map saved showing 72 h came
back showing whatever now sits third in the list, with nothing to indicate the
substitution.

These drive the two real halves — ``_collect_settings`` at save and
``apply_persisted_settings`` at restore — with the timepoint set changing in
between, which is the sequence the app performs and the only one in which the
defect is visible.
"""

from __future__ import annotations

import logging
from types import SimpleNamespace

from review.core.widget_registry import WidgetRegistry
from review.features.heatmap.state import HeatmapState
from review.features.heatmap import _saved_settings
from review.persistence import heatmap_layouts


class _Scale:
    """The scale combo's surface: ``apply_persisted_settings`` takes any one of three widgets as proof that the tab
    is built."""

    def count(self) -> int:
        return 1


def _shown(ctx, hm) -> float | None:
    """The timepoint the page draws for this state: what its Timepoint control shows."""
    from review.features.heatmap.controller import shown_timepoint

    return shown_timepoint(ctx)


def _plate(timepoints: list[float], selected: int):
    """A heat-map tab showing *selected* out of *timepoints*: the shared focus timepoint is the choice."""
    hm = HeatmapState()
    hm.tp_values = list(timepoints)
    plot = SimpleNamespace(focus_timepoint=float(timepoints[selected]))
    slices = {"heatmap": hm}
    app = SimpleNamespace(_app_state=SimpleNamespace(feature_slice=slices.get, plot=plot))
    # Bound to the app, the way ``runtime_app`` builds it: ``register`` also
    # stamps ``app._heatmap_scale_cb``, the handle ``_collect_settings`` reads
    # to know the tab is built. Hand-setting that attribute instead would test
    # a wiring the app does not have.
    registry = WidgetRegistry(app)
    # apply_persisted_settings bails unless one of the three "tab is built"
    # widgets exists; the scale combo is the cheapest of them.
    registry.register("_heatmap_scale_cb", _Scale())
    ctx = SimpleNamespace(
        widgets=registry,
        state=SimpleNamespace(feature_slice=slices.get, heatmap=hm, plot=plot),
    )
    return app, ctx, hm


def test_adding_timepoints_still_restores_the_saved_timepoint():
    app, ctx, hm = _plate([24.0, 48.0, 72.0], selected=2)
    assert _shown(ctx, hm) == 72.0
    settings = heatmap_layouts._collect_settings(app)

    # The plate is re-run with two earlier timepoints and reopened.
    _app2, ctx2, hm2 = _plate([0.0, 6.0, 24.0, 48.0, 72.0], selected=0)
    hm2.persisted_settings = settings
    _saved_settings.apply_persisted_settings(ctx2)

    assert _shown(ctx2, hm2) == 72.0, (
        "the heat map came back on a different timepoint than the one saved "
        f"({_shown(ctx2, hm2)}); the saved settings were {settings!r}"
    )


def test_a_saved_timepoint_this_plate_lacks_restores_nothing_and_says_so(caplog):
    app, _ctx, _hm = _plate([24.0, 48.0, 72.0], selected=2)
    settings = heatmap_layouts._collect_settings(app)

    # A plate that never had 72 h. Falling back to the index would land on
    # 12 h, which looks exactly like a successful restore.
    _app2, ctx2, hm2 = _plate([4.0, 8.0, 12.0], selected=0)
    hm2.persisted_settings = settings
    with caplog.at_level(logging.INFO, logger="review"):
        _saved_settings.apply_persisted_settings(ctx2)

    assert _shown(ctx2, hm2) == 4.0, (
        "a saved timepoint this plate does not have must leave the page on "
        f"its default, not on {_shown(ctx2, hm2)}"
    )
    assert any("saved timepoint" in r.getMessage() for r in caplog.records), (
        "the substitution was silent; records were "
        f"{[r.getMessage() for r in caplog.records]}"
    )


def test_a_file_written_without_a_value_still_restores_by_index():
    """Backwards compatibility: settings saved before ``tp_value`` existed."""
    _app, ctx, hm = _plate([24.0, 48.0, 72.0], selected=0)
    hm.persisted_settings = {"tp_index": 2}

    _saved_settings.apply_persisted_settings(ctx)

    assert _shown(ctx, hm) == 72.0


def test_a_legacy_index_past_the_end_is_clamped():
    _app, ctx, hm = _plate([24.0, 48.0], selected=0)
    hm.persisted_settings = {"tp_index": 9}

    _saved_settings.apply_persisted_settings(ctx)

    assert _shown(ctx, hm) == 48.0


def test_the_restored_timepoint_is_the_one_distribution_shows_too():
    """The timepoint is the shared focus timepoint (``review/core/timepoint_sync.py``): restoring it moves what the
    other single-timepoint page agrees on, rather than a position only this page holds."""
    _app, ctx, hm = _plate([24.0, 48.0, 72.0], selected=0)
    hm.persisted_settings = {"tp_value": 48.0}

    _saved_settings.apply_persisted_settings(ctx)

    assert ctx.state.plot.focus_timepoint == 48.0
