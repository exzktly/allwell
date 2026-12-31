"""``agent.nanowell_view`` with view ``identity``: the Identity view's Blink of one well zoomed onto one nanowell, which is
what **Go to nanowell** shows (``review/features/nanowell/_agent_view.py``).

The dataset is ``tests/test_nanowell_identity_view.py``'s: ``A01`` confirmed, ``A02`` with every address of ``T1`` one
lattice step off, ``A03`` never checked, so two nanowells and two wells give different pictures. The answer is read back
from the worker's own dispatch and held against a real page on which **Go to nanowell** is pressed.
"""

from __future__ import annotations

import base64
import io

import numpy as np
import pytest
from PIL import Image

pytest.importorskip("PySide6")

from review.features.nanowell import _identity_controller as idc  # noqa: E402
from review.features.nanowell import controller as nwc  # noqa: E402
from tests._agent_request_case import agent_case  # noqa: E402
from tests.test_agent_field_image import opened  # noqa: E402
from tests.test_agent_nanowells import page_state  # noqa: E402
from tests.test_nanowell_identity_view import dataset  # noqa: E402,F401  (the fixture)
from tests.test_nanowell_page import _loaded, _page  # noqa: E402

HERE, THERE = {"q": 0, "r": 0}, {"q": 2, "r": -1}


@pytest.fixture
def case(qtbot, dataset):  # noqa: F811
    out = dataset[0]
    with agent_case(opened(qtbot, out.parent), out) as case:
        yield case


def ask(case, well="A01", center_on=HERE, **more):
    return case.ask("nanowell_view", view="identity", well=well, center_on=center_on, timepoint_h=1, **more)


def refused(case, **asked):
    return case.refused("nanowell_view", **{"view": "identity", "well": "A01", "center_on": HERE, **asked})


def pixels(png: str) -> np.ndarray:
    return np.asarray(Image.open(io.BytesIO(base64.b64decode(png))).convert("RGB"), dtype=int)


def page_drawing(qtbot, out, monkeypatch, well, site):
    """What a real page draws once *site* is selected and Go to nanowell is pressed: ``(drawn, st)``."""
    from review.domain import plot_members
    from review.domain.batch_models import ReplicateSet

    monkeypatch.setattr(plot_members, "plot_replicate_sets", lambda _ctx: [ReplicateSet(well, [well])])
    ctx = _page(qtbot, out)
    ctx.state.selection.selected_wells = {well}
    _loaded(qtbot, ctx)
    st = page_state(ctx)
    st.selected_sites = [(well, site["q"], site["r"])]
    monkeypatch.setattr(nwc, "crops_site", lambda s: s.selected_sites[0])
    nwc.go_to_site_in_blink(ctx)
    qtbot.waitUntil(lambda: st.identity_drawn is not None and st.identity_drawn.mode == "blink", timeout=30000)
    return st.identity_drawn, st


def test_the_blink_is_of_the_nanowell_asked_for_and_not_of_its_neighbour(case):
    first, second = ask(case), ask(case, center_on=THERE)
    assert first["drawn"]["nanowell"] == "A01 · nanowell 0,0" and second["drawn"]["nanowell"] == "A01 · nanowell 2,-1"
    assert "0,0" in first["drawn"]["says"] and "2,-1" in second["drawn"]["says"]
    assert not np.array_equal(pixels(first["png"]), pixels(second["png"]))
    assert first["drawn"]["zoomed"] is True
    assert len(first["more_png"]) == 1 and not np.array_equal(pixels(first["png"]), pixels(first["more_png"][0]))
    assert first["drawn"]["pictures"] == ["T0 (reference)", "T1, mapped into T0's frame"]
    assert (first["drawn"]["timepoint"]["name"], first["drawn"]["reference"]["name"]) == ("T1", "T0")
    assert first["drawn"]["verdict"] == "confirmed" and ask(case, well="A02")["drawn"]["verdict"] == "contradicted"
    assert "figure_id" not in first


def test_it_draws_what_go_to_nanowell_shows_on_the_page(qtbot, dataset, case, monkeypatch):  # noqa: F811
    kept = {}
    real = idc.draw_identity

    def seen(fig, *args, **kwargs):
        kept["drawn"] = real(fig, *args, **kwargs)
        return kept["drawn"]

    for site, well in ((THERE, "A01"), (HERE, "A02")):
        monkeypatch.setattr(idc, "draw_identity", seen)
        ask(case, well=well, center_on=site)
        monkeypatch.setattr(idc, "draw_identity", real)
        agents = kept["drawn"]
        pages, st = page_drawing(qtbot, dataset[0], monkeypatch, well, site)
        assert agents.focus.address == pages.focus.address == (site["q"], site["r"])
        assert agents.pair.timepoint == pages.pair.timepoint and agents.mode == pages.mode == "blink"
        ax, page_ax = agents.axes["map"], pages.axes["map"]
        assert st.identity_zoom
        for mine, theirs in ((ax.get_xlim(), page_ax.get_xlim()), (ax.get_ylim(), page_ax.get_ylim())):
            assert np.ptp(mine) == pytest.approx(np.ptp(theirs), rel=1e-6) and np.mean(mine) == pytest.approx(np.mean(theirs))
        home_x, _home_y = agents.home["map"]
        assert np.ptp(ax.get_xlim()) < np.ptp(home_x) / 2


def test_the_pages_timepoint_is_used_when_none_is_named(case):
    case.ctx.state.feature_slice("nanowell").timepoint = "T1"
    assert case.ask("nanowell_view", view="identity", well="A01", center_on=HERE)["drawn"]["timepoint"]["name"] == "T1"


def test_a_nanowell_neither_timepoint_has_is_refused(case):
    said = refused(case, center_on={"q": 40, "r": 40})
    assert "40,40" in said and "not addressed" in said


def test_what_cannot_be_drawn_is_refused_in_the_views_words(case):
    assert "Give center_on" in case.refused("nanowell_view", view="identity", well="A01")
    assert "Unknown well 'H12'" in refused(case, well="H12")
    assert "timepoint in hours" in refused(case, timepoint_h=7)
    never = refused(case, well="A03", timepoint_h=1)
    assert "cannot blink A03" in never and "identity check" in never
    assert "reference" in refused(case, timepoint_h=0)


@pytest.mark.parametrize("field, value", [("metric", "n"), ("groups", [{"name": "a", "wells": ["A01"]}]),
                                          ("window_low", 1), ("settings", {"cohort": True}), ("image_channel", "GFP")])
def test_a_field_the_blink_has_no_use_for_is_refused_by_name(case, field, value):
    assert f"{field} would change nothing" in refused(case, **{field: value})


def test_nothing_is_saved_and_the_persons_page_is_not_moved(case):
    st = case.ctx.state.feature_slice("nanowell")
    before = (st.view, st.well, st.identity_mode, st.identity_focus)
    ask(case, center_on=THERE)
    assert (st.view, st.well, st.identity_mode, st.identity_focus) == before
