"""``agent.batch_export`` on a real app: Response Curves, Nanowells and side views, and its two other places, a PowerPoint
deck and Saved Plots. The bar, line and scatter kinds are ``test_agent_batch_export_app``'s.
"""

from __future__ import annotations

import csv
import dataclasses
import json
import os
import zipfile

import pytest

from agent.protocol import (
    BatchExport,
    DrawNanowells,
    DrawPlot,
    FigureGroups,
    Group,
    ListSettings,
    NanowellCondition,
    NanowellRules,
    Refused,
)
from tests._agent_worker import AgentProcess
from tests.fixtures.tracked_dataset import build_tracked_dataset
from tests.test_agent_batch_export_app import BAR, LINE, _make, _refused, _table, gated  # noqa: F401
from tests.test_agent_draw_plot_app import GROUPS, _assert_same, _files, _give_doses, _leave_a_busy_view, _let_saves_run_out, _live
from tests.test_agent_nanowells import CONTROL, COUNTS, DRUG
from tests.test_nanowell_page import _write_nanowell_dataset

pytestmark = [pytest.mark.slow, pytest.mark.timeout(600)]

CURVES, NANOWELLS, SIDES = "Response Curves", "Nanowells", "Segmentation (side views)"
PLATE = [Group("Drug", DRUG), Group("Untreated", CONTROL)]
CUT = {"nw_cut_n": "20"}


def _on_disk(folder) -> dict:
    path = folder / "persistence.json"
    return json.loads(path.read_text()) if path.exists() else {}


def test_response_curves_are_of_the_groups_together(gated, tmp_path):  # noqa: F811
    ctx, _folder = gated
    _give_doses(ctx)
    before = _live(ctx)
    said = _make(ctx, tmp_path / "o", [CURVES], variable="Dose", replicate_unit="field")
    (run,) = said["runs"]
    assert run["files"] == {"All groups": ["response_All_groups.png"]} and said["figures_made"] == 1
    assert run["timepoints_with_no_value"] == {"response_All_groups.png": {"zeta": [0.0], "alpha": [0.0, 48.0]}}
    rows = {(r["member"], float(r["timepoint"])): r for r in _table(f"{run['folder']}/response_All_groups.csv")}
    drawn = ctx.features.query("agent.draw_plot", ctx, DrawPlot(
        kind=CURVES, channel="mcherry", groups=GROUPS, variable="Dose", replicate_unit="field"))["drawn"]["values"]
    shown = {(r["group"], r["timepoint_h"]): r for r in drawn if r["value"] is not None}
    assert set(rows) == set(shown) == {("zeta", 24.0), ("zeta", 48.0), ("alpha", 24.0)}
    for key, row in rows.items():
        assert float(row["y"]) == pytest.approx(shown[key]["value"], rel=1e-5)
        assert float(row["x"]) == {"zeta": 1.0, "alpha": 10.0}[key[0]]
    # One of the groups alone, when the request says so; and a series by its name.
    one = _make(ctx, tmp_path / "p", [CURVES], variable="Dose", timepoints_h=[24.0], settings={"series": "Line"},
                figures=[FigureGroups("low", ["zeta"]), FigureGroups("both", ["alpha", "zeta"])])
    assert list(one["runs"][0]["files"]) == ["low", "both"] and "timepoints_with_no_value" not in one["runs"][0]
    assert {r["series"] for r in _table(f"{one['runs'][0]['folder']}/response_low.csv")} == {"no Line"}
    out = tmp_path / "no"
    assert "Response Curves needs variable" in _refused(ctx, out, [CURVES])
    assert "numeric variable 'Line'. Available: Dose, Other dose" in _refused(ctx, out, [CURVES], variable="Line")
    assert "Only Response Curves uses variable" in _refused(ctx, out, [BAR], variable="Dose")
    assert "variable" in _refused(ctx, out, [CURVES], variable="Dose", settings={"x_var": "Other dose"})
    _assert_same(ctx, before)


def test_saved_plots_get_every_figure_as_its_picture(gated, tmp_path, monkeypatch):  # noqa: F811
    from review.features.agent import batch_export as asked
    from review.features.saved_plots.state import get_store

    ctx, folder = gated
    _leave_a_busy_view(ctx)
    _let_saves_run_out()
    store = get_store(ctx)
    store.ensure_loaded(ctx)
    before, doc, count = _live(ctx), _on_disk(folder), len(store.records)
    said = _make(ctx, tmp_path / "o", [BAR, LINE], timepoints_h=[], saved_plots=True, deck=True)
    assert said["figures_made"] == 8 and said["all_made"]
    filed = [(pid, title) for run in said["runs"] for of in run["saved_plots"].values() for pid, title in of.items()]
    now = _on_disk(folder)
    new = now["saved_plots"][count:]
    assert [(r["id"], r["title"]) for r in new] == filed and len(filed) == 8 == len({title for _id, title in filed})
    assert now["saved_plots"][:count] == doc.get("saved_plots", [])
    assert {k: v for k, v in now.items() if k != "saved_plots"} == {
        "schema_version": 1, **{k: v for k, v in doc.items() if k != "saved_plots"}}
    for record, tab in zip(new, [BAR] * 6 + [LINE] * 2, strict=True):
        assert (record["saved_by"], record["panel_only"], record["params"], record["tab"]) == ("agent", True, {}, tab)
        assert (folder / "saved_plots" / record["png_filename"]).stat().st_size > 5000
    alpha = next(r for r in new if r["title"].startswith("alpha") and r["tab"] == LINE)
    assert "Groups alpha (A02)" in alpha["summary"] and "zeta" not in alpha["summary"]
    assert "A cell is ON when its mcherry is > 86." in alpha["summary"]
    # The deck: a title and one slide for each figure of the kind, beside its files.
    for run, name, figures in zip(said["runs"], ("batch_export_bar.pptx", "batch_export_line.pptx"), (6, 2), strict=True):
        assert run["deck"] == name
        with zipfile.ZipFile(f"{run['folder']}/{name}") as deck:
            slides = [deck.read(n).decode() for n in deck.namelist() if n.startswith("ppt/slides/slide")]
        # A tall figure goes on over a second slide, which says so.
        slides = [s for s in slides[1:] if "(2 of 2)" not in s]
        assert len(slides) == figures
        for slide in slides:
            assert ("Groups zeta (B02, B01)" in slide) != ("Groups alpha (A02)" in slide) and "A cell is ON when" in slide
            assert "Timepoints: " not in slide, "the plotting tab's, which is another figure's"

    # Into Saved Plots alone: no file is named, and what has no value is still said.
    alone = _make(ctx, None, [BAR], saved_plots=True)
    (run,) = alone["runs"]
    assert alone["destination"] is None and "files" not in run and "folder" not in run
    assert alone["figures_made"] == 6 == sum(map(len, run["saved_plots"].values()))
    assert len(run["groups_with_no_value"]) == 3 and list(run["groups_with_no_value"].values()) == [["zeta"], ["alpha"], ["alpha"]]
    assert not any("png" in title for title in run["groups_with_no_value"])
    assert len(_on_disk(folder)["saved_plots"]) == count + 14

    # What cannot be filed is said, and the files stay; or nothing was made at all.
    disk = _files(folder)
    from review.features.agent import save_plot

    whole = save_plot._write
    monkeypatch.setattr(save_plot, "_write", lambda *a: (_ for _ in ()).throw(Refused("changed underneath")))
    half = _make(ctx, tmp_path / "half", [LINE], saved_plots=True)
    assert half["runs"][0]["files"] and half["runs"][0]["saved_plots"] == {} and not half["all_made"]
    assert [r["reason"] for r in half["not_made"]] == ["Not put in Saved Plots: changed underneath"]
    with pytest.raises(Refused, match="No figure could be made.*changed underneath"):
        _make(ctx, None, [LINE], saved_plots=True)
    monkeypatch.setattr(save_plot, "_write", whole)
    assert _files(folder) == disk and len(store.records) == count + 14, "no picture and no record is left of them"

    # A figure whose picture is missing: none of its kind is filed, so none is taken for another.
    from review.features.agent._batch_page import BatchPage

    whole_run = BatchPage.run
    monkeypatch.setattr(BatchPage, "run", lambda self, folder, *, take_captures=None, **k: whole_run(
        self, folder, take_captures=lambda made: take_captures(made[1:]), **k))
    lost = _make(ctx, tmp_path / "lost", [LINE], saved_plots=True)
    assert lost["runs"][0]["saved_plots"] == {} and "kept as a picture" in lost["not_made"][0]["reason"]
    monkeypatch.setattr(BatchPage, "run", whole_run)
    # The second of two that cannot be kept takes the first with it.
    held = save_plot._save_figure
    monkeypatch.setattr(save_plot, "_save_figure", lambda c, **k: "no room" if k["title"].startswith("alpha") else held(c, **k))
    assert _make(ctx, tmp_path / "second", [LINE], saved_plots=True)["not_made"][0]["reason"].endswith("could not be saved: no room.")
    monkeypatch.setattr(save_plot, "_save_figure", held)
    assert _files(folder) == disk and len(store.records) == count + 14

    monkeypatch.setattr(asked, "need_a_place", lambda _ctx: (_ for _ in ()).throw(Refused("a window has it open")))
    assert "a window has it open" in _refused(ctx, tmp_path / "w", [BAR], saved_plots=True)
    with pytest.raises(Refused, match="Say where the figures go"):
        _make(ctx, None, [BAR])
    with pytest.raises(Refused, match="A deck is a file"):
        _make(ctx, None, [BAR], deck=True, saved_plots=True)
    _let_saves_run_out()
    assert before.pop("records") == [r.to_dict() for r in store.records][:count] and len(store.records) == count + 14
    _assert_same(ctx, {**before, "records": [r.to_dict() for r in store.records]})
    assert _files(folder) == disk


def _make_to_none(ctx, **params):
    return ctx.features.query("agent.batch_export", ctx, BatchExport(**params))


@pytest.fixture
def plate(viewer_app, tmp_path, monkeypatch):
    import allwell_agent
    from PySide6.QtWidgets import QMessageBox

    monkeypatch.setattr(QMessageBox, "warning", staticmethod(lambda _p=None, title="", text="", *_a, **_k: (_ for _ in ()).throw(
        allwell_agent._dialog(title, text))))
    folder = _write_nanowell_dataset(tmp_path / "plate", counts={w: COUNTS[w] for w in CONTROL + DRUG})
    viewer_app._load_path(folder)
    return viewer_app._ctx, folder


def _nanowells(ctx, destination, **params) -> dict:
    params = {"groups": PLATE, "settings": CUT, **params}
    return _make_to_none(ctx, kinds=[NANOWELLS], destination=str(destination), **params)


def _summary(run) -> list[dict]:
    return [r for name in run["tables"] for r in _table(f"{run['folder']}/{name}")]


def _used(ctx, **params) -> dict:
    """``{well: nanowells, median}`` of ``draw_nanowells``, over the same request."""
    said = ctx.features.query("agent.draw_nanowells", ctx, DrawNanowells(groups=PLATE, metric="n", timepoint_h=10.0, **params))
    return {r["well"]: (r["nanowells"], r["median"]) for r in said["drawn"]["values"]}


def _at_the_end(run) -> dict:
    return {r["well"]: (int(r["n_used"]), float(r["median"])) for r in _summary(run) if r["timepoint"] == "t_d" and r["metric"] == "n"}


def test_nanowells_keep_the_base_rules_and_none_of_the_pages_choices(plate, tmp_path):
    from review.features.nanowell import subset_compute as ss

    ctx, folder = plate
    st = ctx.state.feature_slice("nanowell")
    # A person's page: a window, a cut and a view of its own.
    none_saved = st.subset
    st.moving, st.view, st.thresholds = 3, "statistics", {"n": 7.0}
    _let_saves_run_out()
    held, before, files = dataclasses.asdict(st), _live(ctx), _files(folder)

    said = _nanowells(ctx, tmp_path / "o")
    (run,) = said["runs"]
    assert run["files"] == {"Drug": ["nanowell_Drug_n.png"], "Untreated": ["nanowell_Untreated_n.png"]}
    assert run["channel"] is None and run["folder"] == str(tmp_path / "o" / "nanowell") and said["timepoints_h"] is None
    assert _at_the_end(run) == _used(ctx) and {n for n, _m in _at_the_end(run).values()} == {20}
    assert {r["moving_average"] for r in _summary(run)} == {""} and {r["responding_above"] for r in _summary(run)} == {"20.0"}
    assert [(g["group"], g["kept"], g["nanowells"]) for g in said["nanowells"]["counted"]] == [("Drug", 60, 69), ("Untreated", 80, 92)]
    assert said["nanowells"]["rules"]["base"]["applied"] and said["nanowells"]["rules"]["dataset"] is None
    assert "Moving average over 3 timepoints" in said["nanowells"]["saved_page_settings_not_applied"]
    assert dataclasses.asdict(st) == held

    # An "any" list of the dataset's lets every nanowell in, and the base rules still leave out what they leave out.
    st.subset = ss.Subset((ss.Condition("ring", "ge", 20), ss.Condition("n", "ge", 0, None, "every")), "any").validated()
    every = _nanowells(ctx, tmp_path / "any")["runs"][0]
    assert {n for n, _m in _at_the_end(every).values()} == {20} and _at_the_end(every) == _used(ctx)
    # The dataset's own rule, beside the base rules.
    st.subset = ss.Subset((ss.Condition("ring", "ge", 20),)).validated()
    own = _nanowells(ctx, tmp_path / "own")
    assert {n for n, _m in _at_the_end(own["runs"][0]).values()} == {2} and _at_the_end(own["runs"][0]) == _used(ctx)
    assert own["nanowells"]["rules"]["dataset"]["conditions"] == ["Ring (steps from the centre) ≥20"]
    st.subset = none_saved
    # A request's rule, and the one way past the base rules.
    rule = NanowellRules([NanowellCondition("ring", "le", 5)])
    asked = _nanowells(ctx, tmp_path / "asked", rules=rule)["runs"][0]
    assert _at_the_end(asked) == _used(ctx, rules=rule) and {n for n, _m in _at_the_end(asked).values()} == {4}
    lifted = NanowellRules(lift_base_rules=True)
    free = _nanowells(ctx, tmp_path / "free", rules=lifted)
    assert _at_the_end(free["runs"][0]) == _used(ctx, rules=lifted) and {n for n, _m in _at_the_end(free["runs"][0]).values()} == {23}
    assert not free["nanowells"]["rules"]["base"]["applied"]
    # A rule nothing passes: said for every figure and metric.
    none = _nanowells(ctx, tmp_path / "none", rules=NanowellRules([NanowellCondition("ring", "ge", 22)]),
                      settings={**CUT, "nw_metrics": ["n", "c"], "nw_cut_c": "1"})
    assert none["runs"][0]["groups_with_no_value"] == {f"{g}, {m}": [g] for g in ("Drug", "Untreated") for m in ("n", "c")}
    _let_saves_run_out()
    assert dataclasses.asdict(st) == held
    _assert_same(ctx, before)
    assert _files(folder) == files


def test_nanowell_metrics_views_and_refusals(plate, tmp_path):
    from review.features.agent._batch_page import FIELDS, PAGE, Wanted, _named, batch_page

    ctx, _folder = plate
    out = tmp_path / "no"

    def refused(**params) -> str:
        with pytest.raises(Refused) as why:
            _nanowells(ctx, out, **params)
        assert not out.exists()
        return str(why.value)

    two = {**CUT, "nw_metrics": ["n", "signal"], "nw_cut_signal": "900"}
    said = _nanowells(ctx, tmp_path / "o", settings=two, figures=[FigureGroups("both", ["Untreated", "Drug"])])
    (run,) = said["runs"]
    assert run["channel"] == "gfp" and run["files"] == {"both": ["nanowell_both_n.png", "nanowell_both_signal.png"]}
    assert {(r["metric"], r["channel"], r["responding_above"]) for r in _summary(run)} == {("n", "GFP", "20.0"), ("signal", "GFP", "900.0")}
    # A map is of one well.
    maps = _nanowells(ctx, tmp_path / "maps", settings={**CUT, "nw_view": "array"})
    assert [len(v) for v in maps["runs"][0]["files"].values()] == [len(DRUG), len(CONTROL)] and maps["figures_made"] == 7
    with batch_page(ctx, Wanted(NANOWELLS, {"Drug": ["Drug"]}, {"Drug": DRUG}, [], "", settings={**CUT, "nw_view": "array"})) as page:
        assert page.count() == len(DRUG)
        on_it = {_named(page.panel, b.spec).id for b in page.panel._cmd_binder.controls() if b.spec.valued}
    listed = json.dumps(ctx.features.query("agent.list_settings", ctx, ListSettings(kind=PAGE + NANOWELLS)))
    assert {i for i in on_it if f'"{i}"' not in listed} <= set(FIELDS) and "nw_moving" in on_it

    assert "Responding above" in refused(settings={})
    assert "growth_rate cannot be drawn here" in refused(
        settings={"nw_metrics": ["growth_rate"], "nw_cut_growth_rate": "1", "nw_view": "trajectories"})
    assert "Unknown channel with nanowell measurements 'dapi'" in refused(settings=two, channels=["dapi"])
    assert "channels does not apply" in refused(channels=["gfp"])
    assert "rules" in refused(settings={**CUT, "nw_subset": False})
    assert "nw_timepoint" in refused(timepoints_h=[10.0])
    assert "its replicates are wells" in refused(replicate_unit="field")
    with pytest.raises(Refused, match="Only Nanowells uses rules"):
        _make_to_none(ctx, kinds=[BAR], destination=str(out), groups=PLATE, rules=NanowellRules())


def test_side_views_are_counted_and_a_flat_field_is_said(viewer_app, tmp_path, monkeypatch):
    from review.data.image_repository import ImageRepository
    from review.features.batch_export.side_views_panel import SideViewsBatchExportPanel

    ds = build_tracked_dataset(tmp_path / "ds", wells=("A01", "A02"), fovs=("001",), gap_fov=None, copies={}, n_timepoints=3,
                               with_images=True, pixel_size_um=0.75, depth=5, z_step_um=1.0)
    viewer_app._load_path(ds.out_dir)
    ctx = viewer_app._ctx
    before, raw = _live(ctx), _files(ds.in_dir)
    groups = [Group("b", ["A02"]), Group("a", ["A01"])]
    said = _make_to_none(ctx, kinds=[SIDES], destination=str(tmp_path / "o"), groups=groups, channels=["gfp"])
    (run,) = said["runs"]
    assert run["files"] == {g: [f"side_views_{g}_{w}_001_{t}.png" for t in ("00h00m", "00h30m", "01h00m")]
                            for g, w in (("b", "A02"), ("a", "A01"))}
    with open(f"{run['folder']}/{run['tables'][0]}", newline="") as fh:
        rows = list(csv.DictReader(fh))
    assert [r["file"] for r in rows] == [n for names in run["files"].values() for n in names]
    # The first field drawn is 0 h of A02: background 100 to 140, its cell 1000 to 1040, the most of each over the planes.
    assert {(r["lut_lo"], r["lut_hi"]) for r in rows} == {("140.0", "1040.0")} and "fields_of_one_plane_not_drawn" not in run
    whole = SideViewsBatchExportPanel._figure_of

    def flat_at_half_an_hour(self, cache, well, fov, tp, *rest):
        with monkeypatch.context() as patch:
            if tp == "00h30m":
                patch.setattr(ImageRepository, "page_count", staticmethod(lambda _ref: 1))
            return whole(self, cache, well, fov, tp, *rest)

    monkeypatch.setattr(SideViewsBatchExportPanel, "_figure_of", flat_at_half_an_hour)
    flat = _make_to_none(ctx, kinds=[SIDES], destination=str(tmp_path / "flat"), groups=groups, channels=["gfp"])["runs"][0]
    assert flat["figures_made"] == 4 and flat["fields_of_one_plane_not_drawn"] == 2
    for more, words in (({"saved_plots": True}, "not into Saved Plots"), ({"deck": True}, "goes into no deck"),
                        ({"timepoints_h": [0.5]}, "draws every field"), ({"channels": ["yfp"]}, "channel for Segmentation (side views)")):
        with pytest.raises(Refused) as why:
            _make_to_none(ctx, **{"kinds": [SIDES], "destination": str(tmp_path / "n"), "groups": groups, "channels": ["gfp"], **more})
        assert words in str(why.value) and not (tmp_path / "n").exists()
    _assert_same(ctx, before)
    assert _files(ds.in_dir) == raw


def test_the_worker_makes_a_batch_and_a_pdf_of_it(tmp_path):
    from tests.test_agent_draw_plot_app import _dataset

    data = _dataset(tmp_path / "ds", gated=True)
    ask = {"kinds": [BAR, LINE], "channels": ["mcherry"], "groups": [dataclasses.asdict(g) for g in GROUPS]}
    with AgentProcess(tmp_path) as worker:
        assert "batch_export" in worker.hello["methods"]
        assert worker.ask("batch_export", **ask, destination=str(tmp_path / "o"))["error"]["message"].startswith("No dataset is open.")
        assert worker.ask("open_dataset", path=str(data))["ok"]
        # The page's own dialog, as a refusal.
        none = worker.ask("batch_export", **ask, destination=str(tmp_path / "o"), settings={
            f"axes_{k}_included": False for k in ("mean", "frac", "n")})
        assert not none["ok"] and not (tmp_path / "o").exists()
        said = worker.ask("batch_export", **ask, destination=str(tmp_path / "o"), saved_plots=True)["result"]
        assert said["figures_made"] == 8 and said["all_made"]
        for run in said["runs"]:
            assert {n for names in run["files"].values() for n in names} <= set(os.listdir(run["folder"]))
        plots = [pid for run in said["runs"] for of in run["saved_plots"].values() for pid in of]
        pdf = worker.ask("export_report", destination=str(tmp_path / "all.pdf"), plots=plots)
        assert pdf["ok"], pdf
        assert (tmp_path / "all.pdf").stat().st_size > 20000
