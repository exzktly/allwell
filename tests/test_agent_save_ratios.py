"""``save_ratios`` against a dataset's own files. What is saved is judged by what the app reads: the loader a window uses, the
Ratios page's own panel, and figures and tests whose numbers are counted from the CSVs. The plate has cells whose mCherry is 0
or was not measured, and GFP and mCherry of different size, so a ratio upside down gives another number everywhere."""

from __future__ import annotations

import copy
import csv
import json

import pytest

from agent import open_windows
from agent.protocol import CellRules, CompareGroups, Refused, SaveCellRules, SaveRatios, encode_result, read_params
from tests._minimal_shell import minimal_shell
from tests.fixtures.compare_dataset import CTRL, DRUG
from tests.fixtures.rules_dataset import build_rules_dataset, mean, open_rules_dataset

GFP, RED = "gfp_mean_intensity", "mcherry_mean_intensity"
MINE = {"name": "Mine", "numerator_channel": "mcherry", "numerator_metric": "mean_intensity", "denominator_channel": "dapi",
        "denominator_metric": "mean_intensity", "epsilon": 1.5, "a key of a later version": 7}
G_R = {"name": "G/R", "numerator": "gfp", "denominator": "mcherry"}
FILED = {"name": "G/R", "numerator_channel": "gfp", "numerator_metric": "mean_intensity", "denominator_channel": "mcherry",
         "denominator_metric": "mean_intensity", "epsilon": 0.0, "made_by": "agent"}


def _rows(folder, well) -> list[dict]:
    with (folder / f"mini_{well}.csv").open() as fh:
        return list(csv.DictReader(fh))


@pytest.fixture
def plate(tmp_path):
    folder = build_rules_dataset(tmp_path / "plate")
    for path in folder.glob("mini_*.csv"):
        rows = _rows(folder, path.stem[5:])
        for i, row in enumerate(rows):
            row[RED] = "0" if i % 5 == 1 else "" if i % 7 == 2 else row[RED]
        with path.open("w", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
    (folder / "persistence.json").write_text(json.dumps({"schema_version": 1, "ratios": [MINE], "line_order": {"x": 1}}))
    return folder


@pytest.fixture
def opened(qtbot):
    """``opened(folder)``: the app with *folder* loaded and its ratios, gates and filters read as a load reads them."""
    from review.core.channel_state_controller import set_ratio_metrics
    from review.core import cell_gating_controller
    from review.persistence import ratios
    from review.persistence.registry import PersistenceRegistry

    def _open(folder):
        ctx, window = minimal_shell(qtbot)
        window._app_state = ctx.state
        window._set_ratio_metrics = lambda made: set_ratio_metrics(ctx, made)
        object.__setattr__(ctx, "persistence", PersistenceRegistry(ctx))
        ctx.persistence.register("ratios", save=ratios.save_to_data_dir)
        window._persistence = ctx.persistence
        open_rules_dataset(ctx, folder)
        cell_gating_controller.reread(ctx)
        ratios.load_from_data_dir(ctx)
        return ctx
    return _open


@pytest.fixture
def ctx(opened, plate):
    return opened(plate)


def save(ctx, **asked) -> dict:
    return json.loads(encode_result(1, ctx.features.query("agent.save_ratios", ctx, read_params(SaveRatios, asked))))["result"]


def on_disk(plate) -> dict:
    return json.loads((plate / "persistence.json").read_text())


def refusal(ctx, plate, **asked) -> str:
    before, held = (plate / "persistence.json").read_bytes(), copy.deepcopy(ctx.state.channel.ratio_metrics)
    with pytest.raises(Refused) as caught:
        save(ctx, **asked)
    assert (plate / "persistence.json").read_bytes() == before and ctx.state.channel.ratio_metrics == held
    return str(caught.value)


def _values(plate, well, *, epsilon=0.0, hours=None) -> list[float | None]:
    """GFP / mCherry of each cell that counts, from the CSV."""
    out = []
    for row in _rows(plate, well):
        if int(row["qc_touches_border"]) or hours is not None and float(row["timepoint_hours"]) != hours:
            continue
        red = max(float(row[RED]), epsilon) if row[RED] else 0.0
        out.append(float(row[GFP]) / red if red else None)
    return out


def _table(ctx, qtbot):
    from PySide6.QtWidgets import QWidget

    from review.features.home.ratios.tab_view import build_ratios_inline_panel

    parent = QWidget()
    qtbot.addWidget(parent)
    panel = build_ratios_inline_panel(ctx, parent)
    panel.the_parent = parent
    return panel


def _shown(panel) -> list[tuple]:
    table = panel._table
    return [(table.cellWidget(r, 0).text(), *(table.cellWidget(r, c).currentText() for c in range(1, 5)), table.cellWidget(r, 5).value())
            for r in range(table.rowCount())]


# ── making one ─────────────────────────────────────────────────────────────
def test_a_ratio_is_filed_as_the_page_files_one_and_the_page_shows_it(ctx, opened, plate, qtbot):
    was = on_disk(plate)
    got = save(ctx, add=[{**G_R, "numerator": "GFP"}])
    assert on_disk(plate) == {**was, "ratios": [MINE, FILED]}, "a person's entry stays, what this build does not know included"
    assert (got["before"]["ratios"], got["after"]["ratios"]) == ([MINE], [MINE, FILED])
    window = opened(plate)
    assert _shown(_table(window, qtbot)) == [("Mine", "mcherry", "mean_intensity", "dapi", "mean_intensity", 1.5),
                                             ("G/R", "gfp", "mean_intensity", "mcherry", "mean_intensity", 0.0)]
    listed = {c["name"]: c for c in window.features.query("agent.describe", window)["channels"] if c["kind"] == "ratio"}
    assert {name: c["made_by_agent"] for name, c in listed.items()} == {"ratio:Mine": False, "ratio:G/R": True}


def test_the_answer_counts_the_cells_without_a_value_and_names_the_cutoff(ctx, plate):
    wells = list(ctx.state.dataset.well_paths)
    cells = [v for w in wells for v in _values(plate, w)]
    none = sum(v is None for v in cells)
    kept = sum(v is None for w in wells for v in _values(plate, w, epsilon=2.0))
    blank = sum(not r[RED] and not int(r["qc_touches_border"]) for w in wells for r in _rows(plate, w))
    assert 0 < blank == kept < none < len(cells)
    plain, floored = save(ctx, add=[G_R, {**G_R, "name": "floored", "epsilon": 2}])["ratios"]
    assert (plain["cells"], plain["cells_without_a_value"], plain["on_cutoff"]) == (len(cells), none, 50.0)
    assert (floored["cells"], floored["cells_without_a_value"]) == (len(cells), blank)
    assert (plain["is"], floored["is"]) == (f"{GFP} / {RED}", f"{GFP} / max({RED}, 2)")
    said = " ".join(plain["in_words"])
    assert f"{none} of the {len(cells)} cells" in said and "an epsilon above 0" in said and "almost no cell is ON" in said
    assert "save_cell_rules" in said and "'ratio:G/R'" in said
    assert "an epsilon above 0" not in " ".join(floored["in_words"])
    whole = save(ctx, add=[{"name": "all", "numerator": "gfp", "denominator": "dapi"}])["ratios"][0]
    assert whole["cells_without_a_value"] == 0 and "has none" not in " ".join(whole["in_words"])


def test_it_is_tested_in_the_same_session_and_takes_a_cutoff(ctx, plate):
    save(ctx, add=[G_R])

    def compare(statistic) -> dict:
        asked = {"channel": "ratio:G/R", "groups": [{"name": "c", "wells": CTRL}, {"name": "d", "wells": DRUG}], "timepoint_h": 24.0,
                 "test": "t-test (Welch, unequal var)", "replicate_unit": "well", "statistic": statistic}
        return {g["name"]: g for g in ctx.features.query("agent.compare_groups", ctx, read_params(CompareGroups, asked))["groups"]}

    def each(wells, of) -> list[float]:
        measured = {w: [v for v in _values(plate, w, hours=24.0) if v is not None] for w in wells}
        return sorted(of(values) for values in measured.values() if values)

    got = compare("mean_all")
    for name, wells in (("c", CTRL), ("d", DRUG)):
        assert sorted(r["value"] for r in got[name]["replicates"]) == pytest.approx(each(wells, mean)), "GFP over mCherry, cell by cell"
    saved = ctx.features.query("agent.save_cell_rules", ctx, SaveCellRules(cells=CellRules(on_cutoffs={"ratio:G/R": 1.25})))
    assert {"channel": "ratio:G/R", "on_above": 1.25} in saved["now"]["cutoffs"]
    assert sorted(r["value"] for r in compare("fraction_on")["c"]["replicates"]) == pytest.approx(each(CTRL, lambda v: mean([x > 1.25 for x in v])))


# ── changing, removing, putting back ───────────────────────────────────────
def test_an_agents_ratio_is_changed_removed_and_put_back(ctx, plate):
    start = on_disk(plate)
    first = save(ctx, add=[G_R, {**G_R, "name": "other", "denominator": "dapi"}])
    ctx.features.query("agent.save_cell_rules", ctx, SaveCellRules(cells=CellRules(on_cutoffs={"ratio:G/R": 1.25})))
    changed = save(ctx, change=[{"name": "G/R", "new_name": " R/G ", "numerator": "mcherry", "denominator": "gfp", "epsilon": 0.5}])
    turned = {**FILED, "name": "R/G", "numerator_channel": "mcherry", "denominator_channel": "gfp", "epsilon": 0.5}
    assert on_disk(plate)["ratios"] == [MINE, turned, first["after"]["ratios"][2]], "in its place"
    assert [r["name"] for r in changed["ratios"]] == ["R/G"] and changed["no_longer_there"] == ["G/R"]
    # As on the page, the cutoff stays under the old name, and the ratio under its new one starts at 50.
    assert changed["ratios"][0]["on_cutoff"] == 50.0 and changed["still_named_elsewhere"] == [{"name": "ratio:G/R", "in": ["cell_gating"]}]
    back = save(ctx, restore=changed["before"])
    assert on_disk(plate)["ratios"] == first["after"]["ratios"]
    assert back["ratios"][0]["on_cutoff"] == 1.25 and "almost no cell" not in " ".join(back["ratios"][0]["in_words"])
    gone = save(ctx, remove=["G/R", "other"])
    assert on_disk(plate)["ratios"] == [MINE] and gone["no_longer_there"] == ["G/R", "other"] and gone["ratios"] == []
    save(ctx, restore=first["before"])
    assert on_disk(plate) == start


def test_a_changed_ratio_is_stated_again_and_a_setting_that_shows_its_label_is_named(opened, plate):
    settings = {"view_state": {"scatter": {"ch_x": "GFP/MCHERRY"}}, "saved_plots": [{"id": "p", "params": {"ch_x": "GFP/MCHERRY"}}]}
    (plate / "persistence.json").write_text(json.dumps({**on_disk(plate), **settings}))
    ctx = opened(plate)
    save(ctx, add=[G_R])
    changed = save(ctx, change=[{"name": "G/R", "epsilon": 2.0}])
    assert [(r["name"], r["is"]) for r in changed["ratios"]] == [("G/R", f"{GFP} / max({RED}, 2)")] and changed["still_named_elsewhere"] == []
    assert save(ctx, remove=["G/R"])["still_named_elsewhere"] == [{"name": "GFP/MCHERRY", "in": ["view_state"]}]


def test_a_dataset_without_ratios_is_as_it_was_after_a_restore(opened, plate):
    (plate / "persistence.json").unlink()
    ctx = opened(plate)
    got = save(ctx, add=[G_R])
    assert got["before"]["ratios"] is None and on_disk(plate) == {"schema_version": 1, "ratios": [FILED]}
    save(ctx, restore=got["before"])
    assert "ratios" not in on_disk(plate) and ctx.state.channel.ratio_metrics == []


def test_a_restore_that_went_through_a_client_gives_the_same_file(ctx, plate):
    held = save(ctx, add=[G_R])["after"]
    save(ctx, remove=["G/R"])
    held["ratios"][1]["epsilon"] = 0
    save(ctx, restore=held)
    assert '"epsilon": 0.0' in (plate / "persistence.json").read_text() and on_disk(plate)["ratios"] == [MINE, FILED]


# ── whose it is ────────────────────────────────────────────────────────────
def test_a_persons_ratio_is_refused_by_name(ctx, plate):
    save(ctx, add=[G_R])
    for asked in ({"change": [{"name": "Mine", "epsilon": 2}]}, {"remove": ["Mine"]}):
        said = refusal(ctx, plate, **asked)
        assert "'Mine' is the person's" in said and "Ratios page" in said and "Made by an agent: G/R" in said


@pytest.mark.parametrize(("column", "value"), [(0, "mine now"), (1, "dapi"), (5, 3.0)])
def test_a_ratio_the_person_edits_becomes_theirs_and_another_keeps_its_mark(ctx, plate, qtbot, column, value):
    save(ctx, add=[G_R, {**G_R, "name": "left alone", "epsilon": 0.25}])
    before = {"dataset": str(plate), "ratios": on_disk(plate)["ratios"]}
    panel = _table(ctx, qtbot)
    cell = panel._table.cellWidget(1, column)
    {0: lambda: cell.setText(value), 1: lambda: cell.setCurrentText(value), 5: lambda: cell.setValue(value)}[column]()
    panel._on_apply()
    assert [r.made_by for r in ctx.state.channel.ratio_metrics] == ["", "", "agent"]
    ctx.persistence.save("ratios")
    assert ["made_by" in r for r in on_disk(plate)["ratios"]] == [False, False, True]
    name = ctx.state.channel.ratio_metrics[1].name
    assert "is the person's" in refusal(ctx, plate, remove=[name])
    assert "The person's own ratios are not what they were" in refusal(ctx, plate, restore=before)


def test_a_version_that_does_not_know_the_mark_reads_the_ratio(ctx):
    """An earlier build took these keys by name and left any other alone, as this one leaves ``a key of a later version``."""
    from review.domain.ratio_models import ratios_from_dict

    (read,) = ratios_from_dict([{**FILED, "one more": 1}])
    assert (read.key(), read.numerator_col(), read.denominator_col(), read.made_by) == ("ratio:G/R", GFP, RED, "agent")
    assert ratios_from_dict([{**FILED, "made_by": None}])[0].made_by == ""


# ── what is refused ────────────────────────────────────────────────────────
@pytest.mark.parametrize(("asked", "said"), [
    ({}, "Nothing was asked for"),
    ({"add": [{**G_R, "numerator": "cy5"}]}, "cy5"),
    ({"add": [{**G_R, "denominator": "cy5"}]}, "cy5"),
    ({"add": [{**G_R, "numerator_metric": "median_intensity"}]}, "Unknown ratio metric 'median_intensity'"),
    ({"add": [{**G_R, "denominator_metric": "max_intensity"}]}, "No cell of this dataset has a max_intensity of mcherry"),
    ({"add": [{**G_R, "name": "  "}]}, "needs a name"),
    ({"add": [{**G_R, "name": "ratio:G/R"}]}, "without 'ratio:'"),
    ({"add": [{**G_R, "name": "Mine"}]}, "Duplicate ratio name: 'Mine'"),
    ({"add": [G_R, G_R]}, "Duplicate ratio name: 'G/R'"),
    ({"add": [{**G_R, "epsilon": -1.0}]}, "epsilon is a number from 0"),
    ({"add": [{**G_R, "epsilon": 2e9}]}, "epsilon is a number from 0"),
    ({"add": [{**G_R, "epsilon": 0.0000001}]}, "at most 6 decimals"),
    ({"remove": ["nothing"]}, "nothing"),
    ({"remove": ["there"], "change": [{"name": "there", "epsilon": 1.0}]}, "named twice"),
    ({"remove": ["there", "there"]}, "named twice"),
    ({"change": [{"name": "there", "epsilon": 1.0}, {"name": "there", "epsilon": 2.0}]}, "named twice"),
    ({"change": [{"name": "there"}]}, "like that already"),
    ({"change": [{"name": "there", "new_name": "Mine"}]}, "Duplicate ratio name"),
    ({"change": [{"name": "there", "numerator": "cy5"}]}, "cy5"),
])
def test_what_the_page_has_no_place_for_is_refused_and_nothing_is_changed(ctx, plate, asked, said):
    save(ctx, add=[{**G_R, "name": "there"}])
    assert said in refusal(ctx, plate, **asked)


def test_a_restore_that_is_not_an_earlier_before_is_refused(ctx, plate):
    was = save(ctx, add=[G_R])["after"]
    assert "cannot be combined" in refusal(ctx, plate, restore=was, remove=["G/R"])
    assert "the dataset that is open is" in refusal(ctx, plate, restore={**was, "dataset": "/elsewhere"})
    for bad in ([MINE, FILED, FILED], [MINE, {**FILED, "numerator_channel": "GFP"}], [MINE, {**FILED, "more": 1}]):
        assert "not the before of an earlier answer" in refusal(ctx, plate, restore={**was, "ratios": bad})
    for theirs in ([FILED], None, [{**MINE, "epsilon": 9.0}, FILED], [{**MINE, "made_by": "agent"}, FILED]):
        said = refusal(ctx, plate, restore={**was, "ratios": theirs})
        assert "The person's own ratios" in said or "not the before" in said


def test_it_is_refused_beside_a_window_and_after_another_programs_change(ctx, plate, monkeypatch):
    with monkeypatch.context() as patch:
        patch.setattr(open_windows, "windows_with", lambda *_f: 1)
        assert refusal(ctx, plate, add=[G_R]) == open_windows.REFUSED
    (plate / "persistence.json").write_text(json.dumps({**on_disk(plate), "ratios": []}))
    assert "changed by another program" in refusal(ctx, plate, add=[G_R])


def test_settings_in_an_older_form_are_left_for_the_app(ctx, plate):
    (plate / "persistence.json").unlink()
    (plate / "line_order.json").write_text("{}")
    with pytest.raises(Refused, match="older form"):
        save(ctx, add=[G_R])
    assert not (plate / "persistence.json").exists()
    (plate / "line_order.json").unlink()
    for mark in ("persistence_doc_degraded", "persistence_doc_foreign"):
        setattr(ctx.state.dataset, mark, True)
        with pytest.raises(Refused, match="cannot be read by this version"):
            save(ctx, add=[G_R])
        setattr(ctx.state.dataset, mark, False)
