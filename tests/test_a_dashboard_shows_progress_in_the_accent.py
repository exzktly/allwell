"""Every Datasets run dashboard colours a well in progress in the accent and one that needs attention in amber.

The design language's third rule: accent is actionable or selected (and a job running), amber means needs attention,
green is done. Five dashboards had it the other way round — a well being written, copied, merged or converted in
amber, and Subset's *no rows matched* and Concatenate's *warned* in the accent — so a run in progress looked like a
run in trouble.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from ui import theme  # noqa: E402


def _stage(dashboard_cls, stage):
    d = dashboard_cls()
    d._well_stage = {"A01": stage}
    return d._well_color("A01")


def test_a_well_in_progress_is_the_accent(qapp):
    from datasets.concatenate.dashboard import ConcatDashboard
    from datasets.import_loose.dashboard import ImportLooseDashboard
    from datasets.merge_plates.dashboard import MergePlatesDashboard
    from datasets.subset.dashboard import well_color

    assert _stage(ImportLooseDashboard, "writing") == theme.Colors.accent
    assert _stage(MergePlatesDashboard, "merging") == theme.Colors.accent
    assert _stage(ConcatDashboard, "merging") == theme.Colors.accent
    assert well_color("copying") == theme.Colors.accent


def test_a_well_that_needs_attention_is_amber(qapp):
    from datasets.concatenate.dashboard import ConcatDashboard
    from datasets.subset.dashboard import well_color

    assert _stage(ConcatDashboard, "warned") == theme.Colors.warn
    assert well_color("empty") == theme.Colors.warn


def test_a_converting_well_is_the_accent(qapp):
    from datasets.core.converter_dashboard import ConverterDashboard

    d = ConverterDashboard()
    d._fraction = {"A01": 0.5}
    assert d._well_color("A01") == theme.Colors.accent
    assert ConverterDashboard._state_color("converting") == theme.Colors.accent


def test_concatenate_s_legend_names_its_wells_colours(qapp):
    """Each legend row is the colour its wells are drawn in. Concatenate's "merged — no CSV on one side" row stayed
    the accent while its wells turned amber, so the legend had two accent rows and no amber one (#1385 review row F2)."""
    from datasets.concatenate.dashboard import ConcatDashboard

    rows = dict((label, colour) for colour, label in ConcatDashboard()._legend_items()[1])
    for stage, label in (("merging", "merging"), ("merged", "merged"), ("warned", "merged — no CSV on one side")):
        assert rows[label] == _stage(ConcatDashboard, stage), label
