"""The Rare responders test's *Stratify by* combo on the Nanowells page's Statistics view, driven through the real
page builder, on a T-cell plate stratified by its Donor variable: nothing is stratified until a variable is chosen;
with Donor chosen, each donor's groups are tested against that donor's own control and corrected within the donor;
choosing *none* goes back to one control for every group; a group whose wells come from two donors is named on the
figure and not tested; a page saved while the combo was *Donor* reads the variable named Donor as it did.

Donor 2's wells all grow faster than donor 1's, so tested against donor 1's control its untreated wells read as
responders — the figure's comparisons name which control each group was tested against, so a page that forgot to
pass the strata plan would show ``vs D1 ctrl`` where it should show ``vs D2 ctrl (Donor 2)``.
"""

from __future__ import annotations

import numpy as np
import pytest

pytest.importorskip("PySide6")

from review.features.nanowell.sections_panel import is_offered  # noqa: E402
from review.features.nanowell import rare_strata_compute as dn  # noqa: E402
from tests.test_nanowell_page import _loaded, _page, _prose, _texts, _write_nanowell_dataset  # noqa: E402
from tests.test_nanowell_rare_responders_page import _choose  # noqa: E402
from tests._rare_once import rare_analysed_once  # noqa: E402,F401  (autouse: one analysis per distinct input)

N_SITES = 60
GROUPS = {"D1 ctrl": ["A01", "A02", "A03"], "D1 drug": ["B01", "B02"],
          "D2 ctrl": ["C01", "C02", "C03"], "D2 drug": ["D01", "D02"], "mixed": ["E01", "E02"]}
DONOR = {"A": "d1", "B": "d1", "C": "d2", "D": "d2", "E01": "d1", "E02": "d2"}
MOLECULE = {"A": "ctrl", "B": "drug", "C": "ctrl", "D": "drug", "E": "drug"}


def _plate() -> dict:
    rng = np.random.default_rng(3)
    plate = {}
    for wells in GROUPS.values():
        for well in wells:
            n0 = rng.integers(1, 4, N_SITES)
            fold = rng.integers(2, 5, N_SITES) * (3 if well[0] in "CD" else 1)    # donor 2 grows faster
            nt = n0 * fold
            if well[0] == "B":
                nt[[5, 17, 33, 48]] = n0[[5, 17, 33, 48]] * 30
            plate[well] = {"t_c": [int(v) for v in n0], "t_a": [int(v) for v in nt]}
    return plate


def _variables():
    from review.domain.sample_variables import Variable, VariableSet, VariableValue

    donor = Variable("v_donor", "Donor", values=(VariableValue("d1", "1"), VariableValue("d2", "2")))
    molecule = Variable("v_mol", "Molecule", values=(VariableValue("ctrl", "control"), VariableValue("drug", "drug")))
    wells = [w for ws in GROUPS.values() for w in ws]
    return VariableSet((donor, molecule), {"v_donor": {w: DONOR.get(w, DONOR.get(w[0])) for w in wells},
                                           "v_mol": {w: MOLECULE[w[0]] for w in wells}})


@pytest.fixture
def page(qtbot, tmp_path, monkeypatch):
    from review.domain import plot_members
    from review.domain.batch_models import ReplicateSet

    monkeypatch.setattr(plot_members, "plot_replicate_sets",
                        lambda ctx: [ReplicateSet(name, wells) for name, wells in GROUPS.items()])
    ctx = _page(qtbot, _write_nanowell_dataset(tmp_path, counts=_plate()))
    ctx.state.selection.selected_wells = {w for ws in GROUPS.values() for w in ws}
    ctx.state.selection.variables = _variables()
    return ctx


def _open_rare(qtbot, ctx):
    from review.features.nanowell.tab_view import VIEWS

    st = _loaded(qtbot, ctx)
    ctx.widgets.get("_nw_view_bar").setCurrentIndex([k for k, _l in VIEWS].index("statistics"))
    _choose(ctx, "_nw_tp_cb", "t_a")
    _choose(ctx, "_nw_stats_test_cb", "rare")
    _choose(ctx, "_nw_control_cb", "D1 ctrl")
    return st


def _heads(ctx) -> list:
    return [t.replace("\n", " ") for t in _texts(ctx, "nw-rare-comparison-head:0")
            + _texts(ctx, "nw-rare-comparison-head:1")]


def _all_heads(page) -> list:
    return [t.replace("\n", " ") for i in range(4) for t in _texts(page, f"nw-rare-comparison-head:{i}")]


def test_nothing_is_stratified_until_donor_is_chosen_and_then_each_donor_has_its_own_control(page, qtbot):
    st = _open_rare(qtbot, page)
    combo = page.widgets.get("_nw_rare_strata_cb")
    assert is_offered(page, combo)
    assert [combo.itemData(i) for i in range(combo.count())] == [dn.OFF, "v_donor", "v_mol"]
    # No variable is guessed by its name: the combo shows none, and every group is tested against the one control.
    assert st.rare_strata == dn.OFF and combo.currentData() == dn.OFF
    qtbot.waitUntil(lambda: len(_all_heads(page)) == 4, timeout=30000)
    assert all(h.endswith("vs D1 ctrl") for h in _all_heads(page)), _all_heads(page)
    assert "Not stratified" not in _prose(_texts(page, "nw-rare-line"))
    _choose(page, "_nw_rare_strata_cb", "v_donor")
    assert st.rare_strata == "v_donor"
    # The computation started on opening is not cancelled when the choice changes the key; give both time (one CPU).
    qtbot.waitUntil(lambda: len(_heads(page)) == 2 and not _texts(page, "nw-rare-comparison-head:2"), timeout=120000)
    assert _heads(page) == ["Comparison 1 of 2: D1 drug vs D1 ctrl (Donor 1)",
                            "Comparison 2 of 2: D2 drug vs D2 ctrl (Donor 2)"]
    figure = _prose(_texts(page, "nw-rare-line"))
    assert ("⚠ Not tested: mixed: not tested — its wells come from more than one Donor (1, 2): define a group per "
            "Donor.") in figure
    result = st.rare_results[next(reversed(st.rare_results))]
    assert {u.treatment: u.control_name for u in result.units} == {"D1 drug": "D1 ctrl", "D2 drug": "D2 ctrl"}
    assert {u.treatment: u.family_n for u in result.units} == {"D1 drug": 1, "D2 drug": 1}
    # The choice is the page's, saved with it.
    from review.features.nanowell.state import NanowellState

    again = NanowellState()
    again.apply_config(st.to_config())
    assert again.rare_strata == "v_donor"


def test_choosing_none_tests_every_group_against_the_one_control(page, qtbot):
    page.state.feature_slice("nanowell").rare_strata = "v_donor"
    st = _open_rare(qtbot, page)
    qtbot.waitUntil(lambda: len(_heads(page)) == 2, timeout=30000)
    _choose(page, "_nw_rare_strata_cb", dn.OFF)
    assert st.rare_strata == dn.OFF
    qtbot.waitUntil(lambda: len(_all_heads(page)) == 4, timeout=120000)
    assert all(h.endswith("vs D1 ctrl") for h in _all_heads(page)), _all_heads(page)
    assert "Not tested" not in _prose(_texts(page, "nw-rare-line"))


def test_the_combo_is_hidden_while_the_plate_has_no_variable(page, qtbot):
    from review.domain.sample_variables import VariableSet

    page.state.selection.variables = VariableSet()
    _open_rare(qtbot, page)
    assert not is_offered(page, page.widgets.get("_nw_rare_strata_cb"))
    qtbot.waitUntil(lambda: len(_all_heads(page)) == 4, timeout=30000)
    assert all(h.endswith("vs D1 ctrl") for h in _all_heads(page))
    # No variable was chosen, so there is nothing to warn of: no "Not stratified" line, no Donor named.
    figure = _prose(_texts(page, "nw-rare-line"))
    assert "Not stratified" not in figure and "Donor" not in figure


def test_a_page_saved_with_the_donor_combo_s_default_is_still_stratified_by_donor(page, qtbot):
    from review.features.nanowell.state import NanowellState

    saved = NanowellState()
    saved.apply_config({"rare_donor": ""})               # what every page saved with the Donor combo carries
    assert saved.rare_strata == dn.LEGACY_AUTO
    page.state.feature_slice("nanowell").rare_strata = saved.rare_strata
    _open_rare(qtbot, page)
    assert page.widgets.get("_nw_rare_strata_cb").currentData() == "v_donor"
    qtbot.waitUntil(lambda: len(_heads(page)) == 2, timeout=30000)
    assert _heads(page) == ["Comparison 1 of 2: D1 drug vs D1 ctrl (Donor 1)",
                            "Comparison 2 of 2: D2 drug vs D2 ctrl (Donor 2)"]
