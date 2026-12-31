"""``agent.save_plot`` on a real app: a figure an agent drew, filed so that replaying its record draws it again.

One app for everything, as in ``test_agent_draw_plot_app.py``, whose dataset and busy view this uses: a person's saved view
holds settings that are on the figure too, and most of the mCherry of the dataset with no cutoffs lies under the app's own
starting cutoff of 50, so a replay that lost either would show other numbers.
"""

from __future__ import annotations

import json

import pytest

from agent.protocol import DrawPlot, Group, Refused, RemoveSavedPlot, SaveGroups, SavePlot, jsonable
from tests.test_agent_draw_plot_app import (
    GROUPS,
    _assert_same,
    _dataset,
    _files,
    _give_doses,
    _leave_a_busy_view,
    _leave_settings_that_apply,
    _let_saves_run_out,
    _live,
)
from review.core.selection_controller import sel_add

BOTH = {"channel": "mcherry", "groups": GROUPS, "timepoints_h": [24.0, 48.0], "replicate_unit": "well"}
ONE = {**BOTH, "timepoints_h": [24.0]}
#: Every kind an agent can ask for, with a request that uses what the kind has.
ASKS = {
    "Bar Plots": BOTH, "Line Graphs": {**BOTH, "timepoints_h": []},
    "Distribution": {**ONE, "replicate_unit": None},
    "Scatter Plot": {**BOTH, "channel_y": "gfp", "replicate_unit": None},
    "Heat Map": {"channel": "mcherry", "timepoints_h": [48.0], "replicate_unit": "field", "settings": {"hm_layout": "Plate (default)"}},
    "Response Curves": {**BOTH, "variable": "Dose"},
}


def _ask(ctx, method, params):
    return jsonable(ctx.features.query(f"agent.{method}", ctx, params))


def _describe(ctx):
    return jsonable(ctx.features.query("agent.describe", ctx))


def _doc(folder, name="persistence.json"):
    return json.loads((folder / name).read_text()) if (folder / name).exists() else {}


def _values(ctx, kind):
    from review.features.agent._draw_values import READERS

    return jsonable(READERS[kind](ctx))


def _replay(ctx, record):
    """What the headless report draws for *record*, and the values then on the figure."""
    drawn = ctx.features.query("saved_plots.render", ctx, record)
    assert not drawn.reason, drawn.reason
    return drawn.png, _values(ctx, record.tab)


@pytest.mark.timeout(400)
@pytest.mark.parametrize("gated", [True, False])
def test_every_kind_is_filed_as_a_plot_that_draws_itself_again(viewer_app, tmp_path, gated):
    from review.features.saved_plots.state import get_store

    folder, ctx = _dataset(tmp_path / "plate", gated=gated), viewer_app._ctx
    (folder / "persistence.json").write_text(json.dumps({"schema_version": 1, "someone's": {"else": [1, 2.0]}}))
    viewer_app._load_path(folder)
    _give_doses(ctx)
    ctx.persistence.save("sample_variables")
    _leave_a_busy_view(ctx)
    _leave_settings_that_apply(ctx)
    _let_saves_run_out()
    ctx.persistence.flush_all()
    before, info, doc = _live(ctx), _doc(folder, "pipeline_info.json"), _doc(folder)
    files = _files(folder)
    saved = {}
    # The window's own state is not written back, as in the worker, whose dataset is suspended while it is open.
    with ctx.persistence.writes_suspended(folder):
        for kind, params in ASKS.items():
            answer = _ask(ctx, "draw_plot", DrawPlot(kind=kind, **params))
            drawn = _ask(ctx, "save_plot", SavePlot(answer["figure_id"], f" {kind} of the plate "))
            assert (drawn["saved_as"], drawn["saved_as_picture_because"]) == ("plot", ""), kind
            assert drawn["title"] == f"{kind} of the plate" and drawn["kind"] == kind
            saved[kind] = (drawn, answer)
        records = {r.id: r for r in get_store(ctx).records}
        get_store(ctx).records[:] = []
        _assert_same(ctx, before)
        get_store(ctx).load(ctx)

        for kind, (answer, was) in saved.items():
            record, on_disk = records[answer["plot_id"]], (folder / "saved_plots")
            png, now = _replay(ctx, get_store(ctx).get(record.id))
            filed = (on_disk / record.png_filename).read_bytes()
            # The first one drawn after another plot can be a pixel off; the next is the filed one.
            assert png == filed or _replay(ctx, get_store(ctx).get(record.id))[0] == filed, kind
            assert (on_disk / record.svg_filename).read_bytes().lstrip().startswith(b"<?xml"), kind
            assert now["values"] == was["drawn"]["values"] and now["timepoints"] == was["drawn"]["timepoints_h"], kind
            assert "starting_cutoffs" not in record.thresholds and record.panel_only is False
            assert record.params["fold_change"]["vs_control_on"] is True, kind
            if gated:
                assert record.thresholds["fluor_gates"] == {"gfp": 165.0}

    # One new block, the plots; two files each; everything else as it was.
    assert _doc(folder, "pipeline_info.json") == info
    now = _doc(folder)
    plots = now.pop("saved_plots")
    assert now == {k: v for k, v in doc.items() if k != "saved_plots"}
    assert [(p["id"], p["saved_by"]) for p in plots] == [(a["plot_id"], "agent") for a, _was in saved.values()]
    after = _files(folder)
    new = {p for p in after if p not in files}
    assert {p.name for p in new} == {f"{a['plot_id']}.{ext}" for a, _was in saved.values() for ext in ("png", "svg")}
    assert {p for p in files if after[p] != files[p]} == {(folder / "persistence.json").relative_to(folder)}


def test_what_is_filed_says_what_it_shows_and_what_cannot_be_is_refused(viewer_app, tmp_path, monkeypatch):
    from review.features.agent import _figures, draw, save_plot
    from review.features.agent.state import MAX_FIGURES, DrawnFigure
    from review.features.saved_plots.state import SavedPlot, get_store

    folder, ctx = _dataset(tmp_path / "plate", gated=True), viewer_app._ctx
    doc = {"schema_version": 1, "someone's": {"else": 1}, "saved_plots": [
        {"id": "p1", "tab": "Bar Plots", "title": "Mine", "png_filename": "p1.png", "params": {}, "a later key": 2}]}
    (folder / "persistence.json").write_text(json.dumps(doc))
    (folder / "saved_plots").mkdir()
    (folder / "saved_plots" / "p1.png").write_bytes(b"theirs")
    viewer_app._load_path(folder)
    _let_saves_run_out()
    ctx.persistence.flush_all()
    doc = _doc(folder)
    with ctx.persistence.writes_suspended(folder):
        figure = _ask(ctx, "draw_plot", DrawPlot(kind="Bar Plots", **BOTH))["figure_id"]
        assert _ask(ctx, "draw_plot", DrawPlot(kind="Bar Plots", **BOTH))["figure_id"] == figure
        other = _ask(ctx, "draw_plot", DrawPlot(kind="Bar Plots", **ONE))["figure_id"]
        assert other != figure
        files = _files(folder)

        def refused(words, method, params):
            with pytest.raises(Refused) as said:
                _ask(ctx, method, params)
            assert words in str(said.value)
            assert _files(folder) == files and [r.id for r in get_store(ctx).records] == ["p1"]

        refused("A saved plot needs a title", "save_plot", SavePlot(figure, "  "))
        refused("There is no figure 'fig-0' to save.", "save_plot", SavePlot("fig-0", "x"))
        refused("There is no saved plot 'p9'", "remove_saved_plot", RemoveSavedPlot("p9"))
        refused("'Mine' was saved by a person, and only they can remove it", "remove_saved_plot", RemoveSavedPlot("p1"))

        # Another program's plot since: neither kind of change is made over it, and no picture is left behind.
        theirs = {**doc, "saved_plots": [*doc["saved_plots"], {"id": "p2", "saved_by": "agent"}]}
        (folder / "persistence.json").write_text(json.dumps(theirs))
        files = _files(folder)
        refused("changed by another program since it was opened here", "save_plot", SavePlot(figure, "x"))
        (folder / "persistence.json").write_text(json.dumps(doc))
        files = _files(folder)
        for flag in ("persistence_doc_foreign", "persistence_doc_degraded"):
            setattr(ctx.state.dataset, flag, True)
            refused("cannot be read by this version", "save_plot", SavePlot(figure, "x"))
            setattr(ctx.state.dataset, flag, False)

        with monkeypatch.context() as patch:
            patch.setattr(type(get_store(ctx)), "images_dir", lambda self, ctx: folder / "persistence.json" / "in a file")
            refused("The figure could not be saved: Save failed: could not write image.", "save_plot", SavePlot(figure, "x"))
        with monkeypatch.context() as patch:
            patch.setattr("review.persistence.checked_update.update_json_atomic", lambda *a, **k: False)
            refused("persistence.json could not be written, so nothing was saved", "save_plot", SavePlot(figure, "x"))
        with monkeypatch.context() as patch:
            patch.setattr(type(ctx.features), "service", lambda self, key: None)
            for call in (lambda: save_plot.save_plot(ctx, SavePlot(figure, "x")),
                         lambda: save_plot.remove_saved_plot(ctx, RemoveSavedPlot("p1"))):
                with pytest.raises(Refused, match="has no Saved Plots"):
                    call()

        # The description is of the figure, not of the request or of the page's own settings.
        kept = _ask(ctx, "save_plot", SavePlot(figure, "Reporter by dose"))
        assert kept["description"].startswith(
            "Bar Plots: mean intensity of mcherry, at 24 h, 48 h, groups zeta (B02, B01); alpha (A02). "
            "Shown: the mean, over the group's wells, of each well's mean of the ON cells; spread is the SEM of those well values. "
            "A cell counts only when its gfp is > 165. A cell is ON when its mcherry is > 86.")
        entry = _doc(folder)["saved_plots"][-1]
        assert (entry["title"], entry["summary"], entry["saved_by"]) == ("Reporter by dose", kept["description"], "agent")
        # The person's record is the same to the key.
        assert _doc(folder)["saved_plots"][0] == doc["saved_plots"][0]
        rows = _describe(ctx)["saved_plots"]
        assert {r["id"]: r["saved_by_agent"] for r in rows} == {"p1": False, kept["plot_id"]: True}

        # A figure whose record draws something else, here because its groups' record is another's, is kept as its picture.
        held = ctx.state.agent.figures
        wrong = held[figure]
        held["wrong"] = DrawnFigure(tab=wrong.tab, png=wrong.png, svg=wrong.svg, caption="c", params=held[other].params,
                                    thresholds=wrong.thresholds, draws_the_same=wrong.draws_the_same)
        # And one that never had a record, which is how a page of its own hands its figures over.
        own = DrawnFigure(tab="Nanowells", png=b"\x89PNG own", svg=b"", caption="Nanowells: cells over time.")
        held[(plain := _figures.keep(ctx, own, {"kind": "Nanowells, Lines"}))] = own
        for given, why in (("wrong", "Redrawn from its settings it shows other values."),
                           (plain, "All-Well cannot redraw this kind of Nanowells figure")):
            as_picture = _ask(ctx, "save_plot", SavePlot(given, "t"))
            assert as_picture["saved_as"] == "picture" and why in as_picture["saved_as_picture_because"]
            entry = _doc(folder)["saved_plots"][-1]
            assert (entry["panel_only"], entry["params"], entry["thresholds"]) == (True, {}, {})
            assert (folder / "saved_plots" / entry["png_filename"]).read_bytes() == held[given].png
            report = ctx.features.query("saved_plots.render", ctx, get_store(ctx).get(as_picture["plot_id"]))
            assert report.reason, "a picture was redrawn as something else"
            assert _ask(ctx, "remove_saved_plot", RemoveSavedPlot(as_picture["plot_id"]))["removed"] is True
        # Same values, another look, and a redraw that fails.
        record = SavedPlot(id="r", created_at="", tab=wrong.tab, title="", png_filename="", params=wrong.params,
                           thresholds=wrong.thresholds, panel_only=False)
        from review.features.agent._draw_state import held_view
        with held_view(ctx, wrong.tab):
            shown = draw.READERS[wrong.tab]
            draw._render(ctx, record)
            values = shown(ctx)
            assert "looks different" in draw._draws_the_same(b"other", values, ctx, record)
            assert draw._draws_the_same(wrong.png, values, ctx, record) == ""
            monkeypatch.setattr(draw, "_render", lambda ctx, record: (_ for _ in ()).throw(RuntimeError("out of ink")))
            assert "could not redraw it from its settings (out of ink)" in draw._draws_the_same(wrong.png, values, ctx, record)
            monkeypatch.undo()

        # Its own is removed with its files, and nothing else is.
        assert _ask(ctx, "remove_saved_plot", RemoveSavedPlot(kept["plot_id"]))["title"] == "Reporter by dose"
        assert [r.id for r in get_store(ctx).records] == ["p1"]
        assert _doc(folder) == doc
        assert {p: b for p, b in _files(folder).items() if p.name != "persistence.json"} == {
            p: b for p, b in files.items() if p.name != "persistence.json"}

        # Groups saved between the drawing and the saving, one with the figure's name and other wells: still that figure.
        _ask(ctx, "save_groups", SaveGroups(add=[Group("zeta", ["A01"])]))
        again = _ask(ctx, "save_plot", SavePlot(figure, "t"))
        assert again["saved_as"] == "plot"

        # Only the last few are kept, and none of them once the dataset is loaded again.
        for i in range(MAX_FIGURES):
            _figures.keep(ctx, own, {"kind": i})
        assert len(held) == MAX_FIGURES and figure not in held
        last = list(held)[-1]
    viewer_app._load_path(folder)
    with pytest.raises(Refused, match="There is no figure"):
        _ask(ctx, "save_plot", SavePlot(last, "t"))


def test_a_window_that_opens_the_dataset_during_the_check_stops_the_save(viewer_app, tmp_path, monkeypatch):
    """Redrawing the figure takes seconds, and its pictures are written before the list that names them."""
    from agent import open_windows
    from core.open_datasets import WindowRecord
    from review.features.agent import save_plot
    from review.features.saved_plots.state import get_store

    folder, ctx, window = _dataset(tmp_path / "plate", gated=False), viewer_app._ctx, WindowRecord()
    with ctx.persistence.writes_suspended(folder):
        viewer_app._load_path(folder)
        figure = _ask(ctx, "draw_plot", DrawPlot(kind="Bar Plots", **BOTH))["figure_id"]
        kept = _ask(ctx, "save_plot", SavePlot(figure, "kept"))["plot_id"]
        files, checked = _files(folder), []

        def meanwhile(_ctx, _figure):
            checked.append(True)
            window.holds(folder)
            return ""

        monkeypatch.setattr(save_plot, "_why_not_redrawn", meanwhile)
        # Seen in the middle of it, and the second time before anything is drawn.
        for _ in range(2):
            with pytest.raises(Refused) as refused:
                _ask(ctx, "save_plot", SavePlot(figure, "t"))
            assert str(refused.value) == open_windows.REFUSED and _files(folder) == files
        assert checked == [True] and [r.id for r in get_store(ctx).records] == [kept]
        with pytest.raises(Refused) as refused:
            _ask(ctx, "remove_saved_plot", RemoveSavedPlot(kept))
        assert str(refused.value) == open_windows.REFUSED and _files(folder) == files
        window.close()
        assert _ask(ctx, "remove_saved_plot", RemoveSavedPlot(kept))["note"] == open_windows.SAVED


def test_the_first_plot_of_a_dataset_makes_the_file(viewer_app, tmp_path):
    folder, ctx = _dataset(tmp_path / "plate", gated=False), viewer_app._ctx
    with ctx.persistence.writes_suspended(folder):
        viewer_app._load_path(folder)
        answer = _ask(ctx, "draw_plot", DrawPlot(kind="Bar Plots", **BOTH))
        assert not (folder / "persistence.json").exists()
        _ask(ctx, "save_plot", SavePlot(answer["figure_id"], "t"))
    assert set(_doc(folder)) == {"schema_version", "saved_plots"} and _doc(folder)["schema_version"] == 1


def _saved_uncut(ctx, plot_id: str) -> None:
    """Make the saved plot one that was drawn of every cell, as an earlier agent's record says it was."""
    from review.features.saved_plots.state import get_store

    get_store(ctx).get(plot_id).thresholds["starting_cutoffs"] = False


def test_a_restored_figure_leaves_the_window_its_starting_cutoffs_afterwards(viewer_app, tmp_path):
    """Restore on a plot saved without starting cutoffs shows it as it was drawn, uncut; the next dataset, and the person's own
    plots, are cut as the app cuts them."""
    from review.domain.cutoffs import get_thresh_frac_on
    from review.features.saved_plots.controller import regenerate_missing_vectors, restore_saved_plot
    from review.features.saved_plots.state import get_store

    folder, ctx = _dataset(tmp_path / "plate", gated=False), viewer_app._ctx
    viewer_app._load_path(folder)
    sel_add(viewer_app._ctx, name="all", wells=["A01", "B02"], replicates=None, source="user", make_current=True)
    viewer_app._notebook.setCurrentByName("Bar Plots")
    ctx.runtime.saved_plots.cards_by_tab["Bar Plots"].saveFigureToGallery()
    person = get_store(ctx).records[-1]
    assert "starting_cutoffs" not in person.thresholds and person.saved_by == ""
    answer = _ask(ctx, "draw_plot", DrawPlot(kind="Bar Plots", **BOTH))
    plot = _ask(ctx, "save_plot", SavePlot(answer["figure_id"], "t"))["plot_id"]
    restore_saved_plot(ctx, plot)
    assert get_thresh_frac_on(ctx, "mcherry") == 50.0, "an agent's plot is cut as a person's is"
    _saved_uncut(ctx, plot)

    restore_saved_plot(ctx, plot)
    assert get_thresh_frac_on(ctx, "mcherry") == float("-inf")
    # The person's plot is redrawn with the cut it had, for an export, and what is on screen is put back after it.
    person.svg_filename = ""
    assert regenerate_missing_vectors(ctx, get_store(ctx), [person])
    assert get_thresh_frac_on(ctx, "mcherry") == float("-inf")
    # A figure saved from what is on screen now is of uncut cells too, and says so.
    ctx.runtime.saved_plots.cards_by_tab["Bar Plots"].saveFigureToGallery()
    assert get_store(ctx).records[-1].thresholds["starting_cutoffs"] is False
    restore_saved_plot(ctx, person.id)
    assert get_thresh_frac_on(ctx, "mcherry") == 50.0
    restore_saved_plot(ctx, plot)
    ctx.state.selection.v2_writes_disabled = True
    viewer_app._load_path(_dataset(tmp_path / "next", gated=False))
    assert get_thresh_frac_on(ctx, "mcherry") == 50.0
    assert ctx.state.selection.v2_writes_disabled is False, "one unreadable file stopped every later dataset's groups"


def test_an_uncut_figure_is_redrawn_uncut_where_the_cell_gating_page_was_never_built(viewer_app, tmp_path, monkeypatch):
    """Building the page writes the starting cutoff for every channel, and restoring a figure's cutoffs builds it. Built
    after they are in place, it would cut a figure that was drawn uncut."""
    from review.domain import cutoffs
    from review.core import channel_state_controller as channels
    from review.persistence.cell_gating import restore_gating_block

    ctx = viewer_app._ctx
    viewer_app._load_path(_dataset(tmp_path / "plate", gated=False))
    build, built = channels.ensure_cell_gating_tab_built, []

    def first_time(ctx):
        # The page this app has is built already, so what building it writes is written here.
        if not built:
            built.append(True)
            ctx.state.cell_gating.thresh_frac_on["mcherry"] = 50.0
        return build(ctx)

    monkeypatch.setattr(channels, "ensure_cell_gating_tab_built", first_time)
    restore_gating_block(ctx, {"starting_cutoffs": False})
    assert built and cutoffs.get_thresh_frac_on(ctx, "mcherry") == float("-inf")
