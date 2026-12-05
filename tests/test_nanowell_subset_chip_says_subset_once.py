"""The Nanowells status line's Subset chip names the subset the way a figure does, with "Subset: " said once.

``Subset.label`` already begins "Subset: " for any subset but a Starting-cells filter, and the chip added the word
again, so a custom subset read "Subset: Subset: Starting cells ≥ 2 and …". The chip now reads ``figure_label``, which
also names a saved subset by its name, as the figure drawn under it does.
"""

from __future__ import annotations

from types import SimpleNamespace

from review.features.nanowell import status_view
from review.features.nanowell.state import NanowellState
from review.features.nanowell.subset_compute import START, Condition, Subset


def _ctx(st):
    return SimpleNamespace(state=SimpleNamespace(feature_slice=lambda name: st))


def _chip(subset, saved=None):
    st = NanowellState()
    st.view = "statistics"
    st.subset = subset
    if saved is not None:
        st.saved_subsets = saved
    return status_view.chip_texts(_ctx(st))["subset"]


def test_a_custom_subset_says_subset_once():
    subset = Subset((Condition(START, "ge", 2.0), Condition(START, "le", 5.0)))
    chip = _chip(subset)
    assert chip.startswith("Subset: ") and not chip.startswith("Subset: Subset"), chip
    assert chip == f"{subset.label()} {status_view.CHEVRON}"


def test_a_starting_cells_filter_is_prefixed_once():
    subset = Subset.starting(2, 5)
    assert _chip(subset) == f"Subset: {subset.label()} {status_view.CHEVRON}"


def test_a_saved_subset_is_named_on_its_chip():
    subset = Subset((Condition(START, "ge", 2.0), Condition(START, "le", 5.0)))
    assert _chip(subset, {"Mid": subset}) == f"Subset: “Mid” {status_view.CHEVRON}"
