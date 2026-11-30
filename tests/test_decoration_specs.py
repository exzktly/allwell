"""*Colour by*, *Split by* and *Then by* as specs: what they offer, how the state is settled, and what a surface shows.

The band's page and the Nanowells page are pressed through their real rows in ``test_the_band_controls_are_wired.py``,
``test_nanowell_page_variables.py`` and ``test_nanowell_page_app.py``; this holds the rules without a page.
"""

from __future__ import annotations

from types import SimpleNamespace

from review.core import decoration_specs as ds


def _ctx(*, colour="", split="", sub="", ids=("line", "dose")):
    variables = [SimpleNamespace(id=i, name=i.capitalize()) for i in ids]
    plot = SimpleNamespace(colour_by_variable=colour, split_by_variable=split, sub_split_by_variable=sub)
    return SimpleNamespace(state=SimpleNamespace(plot=plot, selection=SimpleNamespace(
        variables=SimpleNamespace(variables=variables))))


def test_each_choice_offers_its_status_quo_then_the_plates_variables():
    ctx = _ctx()
    assert [(o.value, o.label) for o in ds.options(ctx, "colour_by_variable")] == [
        ("", "Plate colours"), ("line", "Line"), ("dose", "Dose")]
    assert ds.options(ctx, "split_by_variable")[0].label == "One band"
    assert ds.options(ctx, "sub_split_by_variable")[0].label == "No sub-bands"
    # A surface whose undecorated figure is not drawn in plate colours names the way back for itself.
    assert ds.options(ctx, "colour_by_variable", "Occupancy")[0].label == "Occupancy"


def test_then_by_never_offers_the_split_by_variable():
    """Sub-bands by the band's own variable are a repeated header row, not a figure anyone chose."""
    ctx = _ctx(split="line")
    assert [o.value for o in ds.options(ctx, "sub_split_by_variable")] == ["", "dose"]
    assert [o.value for o in ds.options(ctx, "split_by_variable")] == ["", "line", "dose"]


def test_settling_clears_what_the_plate_no_longer_offers_and_a_then_by_with_nothing_to_nest_in():
    ctx = _ctx(colour="gone", split="line", sub="line")
    ds.settle(ctx)
    plot = ctx.state.plot
    assert (plot.colour_by_variable, plot.split_by_variable, plot.sub_split_by_variable) == ("", "line", "")

    ctx = _ctx(split="", sub="dose")
    ds.settle(ctx)
    assert ctx.state.plot.sub_split_by_variable == "", "a Then by with no Split by is a setting the figure ignores"

    ctx = _ctx(split="line", sub="dose")
    ds.settle(ctx)
    assert ctx.state.plot.sub_split_by_variable == "dose", "a valid nesting was cleared"


def test_a_choice_is_read_as_its_status_quo_when_its_variable_is_gone():
    assert ds.read(_ctx(colour="gone"), ds.path("colour_by_variable")) == ""
    assert ds.read(_ctx(colour="dose"), ds.path("colour_by_variable")) == "dose"


def test_then_by_is_greyed_with_its_reason_while_split_by_is_off_and_every_choice_hides_without_variables():
    by_id = {s.id: s for s in ds.specs()}
    store = SimpleNamespace(ctx=_ctx())
    assert by_id["decor_sub_split_by"].disabled(store) == ds.THEN_BY_REASON
    assert by_id["decor_split_by"].disabled(store) is None
    store = SimpleNamespace(ctx=_ctx(split="line"))
    assert by_id["decor_sub_split_by"].disabled(store) is None
    assert all(s.visible(store) for s in by_id.values())
    assert not any(s.visible(SimpleNamespace(ctx=_ctx(ids=()))) for s in by_id.values())
    assert [s.label for s in ds.specs()] == ["Colour by", "Split by", "Then by"]
