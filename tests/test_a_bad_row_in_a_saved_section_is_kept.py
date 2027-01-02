"""A row or value a saved section's reader would drop is named by the load, and ``persistence.json`` is copied before
the section is saved over."""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from review.core import load_controller  # noqa: E402
from review.persistence import _doc  # noqa: E402
from tests.test_a_damaged_curation_file_is_kept import _copies  # noqa: E402
from tests.test_saved_blocks_and_rows_are_kept import DOC, _dataset, _gap_line, shell  # noqa: E402, F401


def _layout(**cell):
    return {"name": "mine", "rows": 1, "cols": 2, "cells": [{"row": 0, "col": 0, "wells": ["A01"]}, cell]}


#: ``section: (a value with one bad row or value among good ones, what the load says)``.
BAD_SECTIONS = {
    "ratios": ([{"name": "r", "numerator_channel": "gfp", "denominator_channel": "nir"}, "junk"],
               "ratios: 1 of 2 records unreadable"),
    "plot_groups": ([{"id": "a", "name": "a", "wells": ["A01"]}, 7], "saved selections: 1 of 2 records unreadable"),
    "export_groups": ({"line": [{"name": "g", "members": []}, "junk"]}, "Batch Export groups: 1 of 2 records unreadable"),
    "line_order": ({"version": 1, "wells": ["A01", 5], "rsets": []}, "line order: 1 of 2 values unreadable"),
    "heatmap_layouts": ({"layouts": [_layout(row=9, col=0, wells=["A02"])], "settings": {"cmap": "magma"}},
                        "heat map layouts: 1 of 4 values unreadable"),
    "saved_plots": ([{"id": "p1"}, "junk"], "Saved Plots: 1 of 2 records unreadable"),
    "nanowell": ({"control": "c", "cohort": True, "moving": 3, "view": "nonsense"},
                 "Nanowells settings: 1 of 4 values unreadable"),
    "multivariate": ({"feature_cols": ["gfp"], "cluster_count": "many"},
                     "Multivariate settings: 1 of 2 values unreadable"),
    "view_state": ({"schema_version": 1, "use_sem": "yes", "selected_wells": ["A02"]},
                   "saved view: 1 of 2 values unreadable"),
}


def test_every_section_with_rows_has_a_case():
    assert set(BAD_SECTIONS) == set(_doc.SECTION_TYPES)


@pytest.mark.parametrize("section", sorted(BAD_SECTIONS))
def test_one_bad_row_is_named_and_the_file_is_kept_before_it_is_saved_over(shell, qtbot, tmp_path, section):
    ctx, window, said = shell
    value, line = BAD_SECTIONS[section]
    other = "ratios" if section != "ratios" else "plot_groups"
    x = _dataset(tmp_path, "x", doc={section: value, other: BAD_SECTIONS[other][0]})
    content = (x / DOC).read_bytes()

    load_controller.load_directory(ctx, x)

    assert line in _gap_line(said) and BAD_SECTIONS[other][1] in _gap_line(said), said[-3:]
    _doc.set_section(ctx, section, None)                   # what any save of it does: replace the section
    assert _copies(x) == ["persistence.unreadable-1.json"], said[-3:]
    assert (x / "persistence.unreadable-1.json").read_bytes() == content
