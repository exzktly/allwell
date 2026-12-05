"""Scatter's **Save plot data…** writes what the figure draws, or nothing.

Under **Observations: Nanowells** the Scatter pages draw nanowells — the aggregate page well medians over nanowells,
the per-cell page each nanowell — while ``export_scatter_agg_data`` and ``export_scatter_data`` collect cells. Both
used to write that cell data and report success, so the CSV beside the figure described a population the figure does
not show. They now decline with a warning saying why, and the cell collector is never reached.

The context is a stub, but whether the page draws nanowells is decided by the real
``observation_band.effective_observations`` over it — the same question the redraw asks — so the test cannot pass
by agreeing with a stub about what "nanowells" means.
"""

from __future__ import annotations

import types

import pytest

pytest.importorskip("PySide6")


def _ctx(observations: str):
    """A nanowell dataset in a build with the Nanowells feature, with *observations* chosen on the band."""
    leaf = types.SimpleNamespace(observations=("cells", "nanowells"))     # as the registry declares both Scatter pages
    return types.SimpleNamespace(
        window=None,
        state=types.SimpleNamespace(
            plot=types.SimpleNamespace(observations=observations, use_sem=True, use_fov_replicates=False),
            dataset=types.SimpleNamespace(well_paths={"A01": "A01"}, pipeline_info={"nanowell": {}}),
        ),
        runtime=types.SimpleNamespace(scatter=types.SimpleNamespace(
            agg_tp_selections={"24.0": True}, tp_selections={"24.0": True})),
        features=types.SimpleNamespace(get=lambda _title: leaf, service=lambda _name: object()),
        widgets=types.SimpleNamespace(get_or_none=lambda _name: object()),
        notify=types.SimpleNamespace(set_status=lambda _m: None),
    )


@pytest.fixture
def spied(monkeypatch):
    """Both cell collectors replaced by spies that record a call and collect nothing; warnings recorded."""
    from review.features.export import service as EX

    calls: list[str] = []
    warned: list[str] = []

    def collector(name):
        def collect(*_a, **_k):
            calls.append(name)
            return {}                       # nothing collected: the exporter then stops at "No data to export"
        return collect

    monkeypatch.setattr(EX, "_warn", lambda _w, _t, message: warned.append(message))
    monkeypatch.setattr(EX, "_scatter_agg_stats", lambda _c: ("Mean Fluorescence GFP", "Fraction On GFP"))
    monkeypatch.setattr(EX, "_scatter_collect_agg_data", collector("aggregate"))
    monkeypatch.setattr(EX, "_scatter_collect_data", collector("per-cell"))
    monkeypatch.setattr(EX, "_scatter_axis_channel", lambda _c, _axis: "GFP")
    monkeypatch.setattr(EX, "_scatter_axis_metric_key", lambda _c, _axis: "mean_intensity")
    monkeypatch.setattr(EX, "_scatter_col_for_axis", lambda _c, ch, metric: f"{ch}_{metric}")
    monkeypatch.setattr(EX, "_scatter_points_gated", lambda _c: False)
    monkeypatch.setattr(EX, "figure_names_map", lambda _c: {})
    import review.core.channel_state_controller as CSC
    monkeypatch.setattr(CSC, "get_fluor_gate", lambda _c, _ch: None)
    return EX, calls, warned


@pytest.mark.parametrize("export, title", [("export_scatter_agg_data", "Scatter Plot"),
                                           ("export_scatter_data", "Scatter Plot")])
def test_a_scatter_drawing_nanowells_does_not_export_cells(spied, export, title):
    from review.core.observation_band import effective_observations

    EX, calls, warned = spied
    ctx = _ctx("nanowells")
    assert effective_observations(ctx, title) == "nanowells", "the fixture must be a page that draws nanowells"
    getattr(EX, export)(ctx)
    assert calls == [], f"{export} collected cell data for a figure that draws nanowells"
    assert warned == [EX.SCATTER_EXPORT_NOT_NANOWELLS]


@pytest.mark.parametrize("export, reached", [("export_scatter_agg_data", "aggregate"),
                                             ("export_scatter_data", "per-cell")])
def test_a_scatter_drawing_cells_still_exports_them(spied, export, reached):
    """The control case: the same dataset under Observations: Cells reaches the cell collector."""
    EX, calls, warned = spied
    getattr(EX, export)(_ctx("cells"))
    assert calls == [reached]
    assert EX.SCATTER_EXPORT_NOT_NANOWELLS not in warned
