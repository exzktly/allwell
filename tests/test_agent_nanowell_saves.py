"""What a nanowell figure drawn for an agent is kept as for ``save_plot`` (``nanowell/_agent_keep.py``): the whole figure as
a picture and a vector, and a description made of what was drawn. Saving it and printing it is ``test_agent_nanowells_app.py``.
"""

from __future__ import annotations

import io

import pytest

pytest.importorskip("PySide6")

from review.domain.time_rescale import TimeRescale  # noqa: E402
from review.features.nanowell._agent_keep import caption  # noqa: E402
from tests.test_agent_nanowells import TWO, answer, ctx, plate  # noqa: E402, F401

ASKED = {"groups": TWO, "metric": "n", "timepoint_h": 10}
SHARED = ["Groups (2): Drug (B03, B01, B02); Untreated (A03, A01, A02, A04)", "Nanowells used: Drug 60 of 69; Untreated 80 of 92",
          "Base rules: Ring (steps from the centre) ≤21; Starting cells ≥6",
          "First timepoint: the earliest timepoint of every well (0 h)"]
RIM = "Cells in a nanowell whose rim is out of focus (below 0.75 of the well's sharp rims) are left out at that timepoint."


def _kept(ctx, said):  # noqa: F811
    from review.features.agent import _figures

    return _figures.find(ctx, said["figure_id"])


def test_a_beeswarm_is_kept_whole_and_described(ctx):  # noqa: F811
    from PIL import Image

    figure = _kept(ctx, answer(ctx, "draw_nanowells", **ASKED))
    assert figure.caption.splitlines() == ["Nanowells, Distribution: Cell count at 10 h, beeswarm (chosen by the app), each nanowell on its own",
                                           *SHARED, RIM]
    with Image.open(io.BytesIO(figure.png)) as image:
        assert image.size == (3000, 1950) and round(image.info["dpi"][0]) == 300
    assert figure.tab == "Nanowells" and b"<text" in figure.svg
    named = _kept(ctx, answer(ctx, "draw_nanowells", **ASKED, style="violin"))
    assert named.caption.splitlines()[0] == "Nanowells, Distribution: Cell count at 10 h, violin, each nanowell on its own"
    # The page's record could not draw it again, so nothing says it would.
    assert figure.params == {} and figure.draws_the_same is None


def test_every_part_of_a_test_is_kept_in_one_figure(ctx):  # noqa: F811
    from PIL import Image

    said = answer(ctx, "test_nanowells", **ASKED, control="Untreated", direction="higher")
    figure = _kept(ctx, said)
    assert figure.caption.splitlines() == [
        "Nanowells, Statistics, Rare responders: Cell count at 10 h, higher than Untreated", "Drug: rare responders detected",
        *SHARED, RIM]
    assert said["more_png"]
    with Image.open(io.BytesIO(figure.png)) as image:
        assert image.size[0] == 3000 and image.size[1] > 300 * 10 * len(said["more_png"])
    for heading in ("Exceedance test", "Higher Criticism", "Shape test", "Pooled shape test"):
        assert heading in figure.svg.decode(), heading


def test_the_same_request_is_one_figure_and_another_is_another(ctx):  # noqa: F811
    one, same = (answer(ctx, "draw_nanowells", **ASKED)["figure_id"] for _ in range(2))
    assert one == same != answer(ctx, "draw_nanowells", **ASKED | {"style": "violin"})["figure_id"]


def test_hours_are_the_corrected_ones(ctx):  # noqa: F811
    ctx.state.plot.time_scale, ctx.state.plot.time_offset = 4.0, 2.0
    lines = _kept(ctx, answer(ctx, "draw_nanowells", **ASKED)).caption.splitlines()
    assert "Cell count at 42 h, filename value × 4 + 2, " in lines[0]
    assert "First timepoint: the earliest timepoint of every well (2 h, filename value × 4 + 2)" in lines


def _drawn(**changed) -> dict:
    return {"kind": "K", "metric_is": "Brightness", "channel": None, "timepoint": {"h": 10.0, "name": "t_d"}, "axis": "wells",
            "style": "violin", "observation": "nanowell", "responding_above": None, "gates": [], "quality_filters": [], "settings_in_force": [],
            "nanowells": [{"group": "g", "kept": 1200, "nanowells": 3400, "wells": [{"well": "A01"}]}],
            "rules": {"base": {"applied": True, "lifted": False, "conditions": ["Ring ≤21"]}, "dataset": None, "request": None, "saved": [],
                      "first_timepoint": {"h": None, "name": None, "is": "each well's own"}}, **changed}


@pytest.mark.parametrize("changed, line", [
    ({"channel": "gfp"}, "K: Brightness of gfp at 10 h, violin, each nanowell on its own"),
    ({"timepoint": None, "axis": "time"}, "K: Brightness over time, violin, each nanowell on its own"),
    ({"timepoint": {"h": None, "name": "last"}}, "K: Brightness at last, violin, each nanowell on its own"),
    ({"responding_above": 2.5}, "Responding above: 2.5"),
    ({}, "Nanowells used: g 1,200 of 3,400"),
    ({}, "First timepoint: each well's own"),
    ({"verdicts": [{"treatment": "a", "verdict": "no"}], "direction": "lower", "control": "c",
      "stratify_by": {"variable": "Donor", "is": "Each Donor's own."}}, "Stratified by Donor: Each Donor's own."),
    ({"gates": [{"kind": "fluorescence", "channel": "dapi", "keeps_above": 40.0}]}, "Cell gate: dapi above 40"),
    ({"gates": [{"kind": "scatter", "name": "G1", "x": "a", "y": "b"}]}, "Cell gate: inside G1 (a against b)"),
    ({"settings_in_force": [{"label": "Fixed cohort", "value": True}, {"label": "Image", "value": "x", "reads": "Full"},
                            {"label": "Exclude wells", "value": ["A01", "A02"]}, {"label": "Labels", "value": False}]},
     "Settings: Fixed cohort on; Image Full; Exclude wells A01, A02; Labels off"),
    ({"view": "gallery", "is": "Every nanowell.", "image_of": "GFP", "range": {"low": 1.5, "high": 9.0}, "nanowells_in_range": 1200,
      "page": 2, "pages": 3}, "From 1.5 to 9: 1,200 nanowells, page 2 of 3"),
    ({"view": "array", "is": "One well.", "image_of": "GFP"}, "K: Brightness at 10 h, image of GFP"),
    ({"test": "t-test", "compares": "groups", "comparisons": [{"a": "x", "b": "y", "p": 0.0123, "p_adjusted": 0.0246}]},
     "x vs y: p = 0.0123, adjusted 0.0246"),
    ({"test": "t-test", "compares": "groups", "comparisons": [{"a": "x", "b": "y", "p": 0.0123, "p_adjusted": None}]}, "x vs y: p = 0.0123"),
    ({"test": "t-test", "compares": "wells", "comparisons": [{"a": "x", "b": "y", "not_computed": "one value"}]},
     "x vs y: not computed: one value"),
    ({"test": "t-test", "compares": "wells", "comparisons": []}, "K: Brightness at 10 h, t-test, wells compared"),
    ({"gates": [{"kind": "fields", "keeps_fields": [1, 3]}]}, "Cell gate: fields 1, 3 only"),
])
def test_a_description_names_each_thing_that_was_in_force(changed, line):
    assert line in caption(_drawn(**changed), TimeRescale()).splitlines()


def test_a_description_names_every_rule_and_says_when_the_base_rules_were_lifted():
    rules = {"base": {"applied": False, "lifted": True, "conditions": ["Ring ≤21"]}, "dataset": None,
             "first_timepoint": {"h": 0.0, "name": "t", "is": "one"}, "request": {"match": "all", "conditions": ["c", "d"]},
             "saved": [{"match": "all", "conditions": ["e"], "name": "Mine"}]}
    lines = caption(_drawn(rules=rules), TimeRescale()).splitlines()
    said = ["Also only (the request's rule): c; d", "Also only (the saved subset Mine): e", "First timepoint: one (0 h)"]
    assert lines[-4:] == ["Base rules: Ring ≤21 (LIFTED: not applied)", *said]
    own = {**rules, "base": {**rules["base"], "lifted": False}}
    for dataset, line in (({"match": "any", "conditions": ["a", "b"], "name": None}, "a or b"),
                          ({"match": "all", "conditions": ["a", "b"], "name": "Mine"}, "a; b"),
                          ({"match": "all", "conditions": [], "name": "All nanowells"}, "All nanowells")):
        lines = caption(_drawn(rules={**own, "dataset": dataset}), TimeRescale()).splitlines()
        assert lines[-4:] == [f"The dataset's own Subset: {line}", *said]
