"""The Rare responders figure as a reader who only has the picture meets it: its groups in the order given, a "no" only
from wells that could have shown a "yes", its plots with their room, and words that need no page around them.

Doses whose order by name (1 uM, 10 nM, 100 nM) is not their order, through the real page, one to four wells a group.
"""

from __future__ import annotations

import re

import numpy as np
import pandas as pd
import pytest

pytest.importorskip("PySide6")

from review.domain import plot_members  # noqa: E402
from review.domain.batch_models import ReplicateSet  # noqa: E402
from review.features.nanowell import rare_export_compute as rx  # noqa: E402
from review.features.nanowell import rare_report_compute as rr  # noqa: E402
from review.features.nanowell.rare_data_compute import RareParams  # noqa: E402
from tests.test_nanowell_page import _page, _texts, _write_nanowell_dataset  # noqa: E402
from tests.test_nanowell_rare_responders import _small_plate  # noqa: E402
from tests.test_nanowell_rare_responders_page import _choose, _open  # noqa: E402

DOSES = ["10 nM", "100 nM", "1 uM"]
SITES = 60


def _dose_page(qtbot, tmp_path, monkeypatch, controls: int, treated: int, hits=("1 uM",)):
    rng = np.random.default_rng(3)
    counts, groups = {}, []
    for row, name in zip("ABCD", ["DMSO", *DOSES]):
        wells = [f"{row}{i + 1:02d}" for i in range(controls if name == "DMSO" else treated)]
        groups.append(ReplicateSet(name, wells))
        for well in wells:
            n0 = rng.integers(1, 4, SITES)
            nt = n0 * rng.integers(2, 5, SITES)
            if name in hits:
                nt[:7] = n0[:7] * 30 + np.arange(7)
            counts[well] = {"t_c": [int(v) for v in n0], "t_a": [int(v) for v in nt]}
    monkeypatch.setattr(plot_members, "plot_replicate_sets", lambda ctx: groups)
    page = _page(qtbot, _write_nanowell_dataset(tmp_path, counts=counts))
    page.state.selection.selected_wells = set(counts)
    _open(qtbot, page)
    _choose(page, "_nw_stats_test_cb", "rare")
    qtbot.waitUntil(lambda: bool(_texts(page, "nw-rare-unit")), timeout=60000)
    return page


def _said(page, gid: str) -> list[str]:
    return [" ".join(t.split()) for t in _texts(page, gid)]


def test_the_page_tests_and_shows_the_doses_in_the_order_given(qtbot, tmp_path, monkeypatch):
    page = _dose_page(qtbot, tmp_path, monkeypatch, 3, 2)
    assert re.findall(r"· (.+?) \(", _said(page, "nw-rare-groups")[0]) == DOSES
    assert [_said(page, f"nw-rare-comparison-head:{i}")[0] for i in range(3)] == [
        f"Comparison {i + 1} of 3: {dose} vs DMSO" for i, dose in enumerate(DOSES)]
    st = page.state.feature_slice("nanowell")
    result = st.rare_results[next(reversed(st.rare_results))]
    assert list(result.table["treatment"]) == DOSES

    # Two groups with nothing found, from wells that could not have shown anything, and one the wells cannot decide.
    verdicts = [said.split(" — ")[0] for said in _said(page, "nw-rare-unit")]
    assert verdicts == [f"10 nM: {rx.TOO_FEW}", f"100 nM: {rx.TOO_FEW}", f"1 uM: {rr.UNDECIDED}"]
    details = page.widgets.get("_nw_details_body").text()
    assert "not detected" not in details and f"control wells — {rx.TOO_FEW}" in details

    # A picture has no Details. Why a well has no HC score is a line under the rows; the curves keep their room.
    lines = " ".join(_said(page, "nw-rare-line"))
    assert "Details" not in lines
    assert "D01, D02: no HC score, each because its most extreme nanowells are past" in lines
    panels = {ax.get_gid(): ax for ax in page.widgets.get("_nw_fig").axes}
    hc = [panels[f"nw-rare-panel:hc:{i}"] for i in range(3)]
    assert hc[2].get_title().count("\n") == 1 and "no HC score: D01, D02" in hc[2].get_title()
    assert hc[2].get_position().height > 0.85 * hc[0].get_position().height


def test_with_enough_wells_nothing_found_is_not_detected(qtbot, tmp_path, monkeypatch):
    page = _dose_page(qtbot, tmp_path, monkeypatch, 4, 4, hits=())
    assert [said.split(". ")[0] for said in _said(page, "nw-rare-unit")] == [
        f"{dose}: {rr.NOT_DETECTED}" for dose in DOSES]


@pytest.mark.parametrize("controls, treated, said", [
    (1, 1, rr.INSUFFICIENT),
    (2, 2, f"{rx.TOO_FEW} — the deciding test needs at least 3 control wells (this design has 2)"),
    (3, 2, f"{rx.TOO_FEW} — with 3 control and 2 treated wells no effect, however strong, can be called detected: "
           "relabeling the wells gives p no lower than 0.1, and it has to be below 0.05"),
    # One in 20 is 0.05, which is not below 0.05.
    (3, 3, f"{rx.TOO_FEW} — with 3 control and 3 treated wells no effect, however strong, can be called detected: "
           "relabeling the wells gives p no lower than 0.05, and it has to be below 0.05"),
    (4, 3, rr.NOT_DETECTED),
    (3, 4, rr.NOT_DETECTED),
    (4, 4, rr.NOT_DETECTED),
])
def test_a_no_is_said_only_of_wells_that_could_have_shown_a_yes(tmp_path, controls, treated, said):
    result = rr.analyse(_small_plate(spiked=False, n_ctrl=controls, n_treat=treated), RareParams(control="ctrl"))
    unit = result.units[0]
    assert rx.headline(unit, result.prepared.params).startswith(f"drug: {said}. ")
    # The rule's own answer is unchanged, in the result and in the table, beside the words a reader is given.
    assert unit.interpretation == (rr.INSUFFICIENT if controls == 1 else rr.NOT_DETECTED)
    rx.write(result, tmp_path)
    table = pd.read_csv(tmp_path / "rare_per_treatment.csv")
    assert (table["interpretation"][0], table["verdict"][0]) == (unit.interpretation, said.split(" — ")[0])


@pytest.mark.parametrize("controls, treated", [(2, 2), (3, 2), (3, 3), (4, 4)])
def test_what_was_found_keeps_its_verdict(controls, treated):
    """Nanowells past the cutoff: undecided or detected, never "too few wells to detect"."""
    result = rr.analyse(_small_plate(spiked=True, n_ctrl=controls, n_treat=treated), RareParams(control="ctrl"))
    unit = result.units[0]
    assert rx.verdict(unit, result.prepared.params) == unit.interpretation == (
        rr.DETECTED if controls == 4 else rr.UNDECIDED)


def test_a_condition_the_order_does_not_name_comes_last_by_name():
    params = RareParams(order=("10 nM", "100 nM", "1 uM"))
    assert params.in_order({"1 uM", "b", "100 nM", "a", "10 nM"}) == ["10 nM", "100 nM", "1 uM", "a", "b"]
    assert RareParams().in_order({"1 uM", "100 nM", "10 nM"}) == ["1 uM", "10 nM", "100 nM"]


def test_a_group_the_exclusions_emptied_is_named_in_the_order_given():
    table = _small_plate(spiked=False)
    empty = [table[table["condition"] == "drug"].assign(condition=dose, well_id=f"E0{i}", n0=0)
             for i, dose in enumerate(DOSES)]
    table = pd.concat([table, *empty], ignore_index=True)
    result = rr.analyse(table, RareParams(control="ctrl", order=("drug", *DOSES)))
    lost = [w.split(":")[0] for w in result.warnings if "excluded before testing" in w]
    assert lost == DOSES


def test_more_than_three_wells_without_a_score_are_counted_in_the_title():
    from matplotlib.figure import Figure

    from review.features.nanowell import _rare_render as rd

    result = rr.analyse(_small_plate(spiked=False, n_ctrl=4, n_treat=5), RareParams(control="ctrl"))
    unit = result.units[0]
    for w in unit.treated[:4]:
        unit.hc[w.key].curve_x, unit.hc[w.key].reason = np.array([]), "no HC score: because of the test"
    ax = Figure().add_subplot()
    rd.draw_hc(ax, unit, heading=False)
    assert ax.get_title().split("\n") == ["color: drug wells · grey: control", "no HC score: 4 of 5 wells"]
