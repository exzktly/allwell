"""Every progress dashboard's legend, pinned to what it actually renders.

The five :class:`~widgets.plate_progress.PlateProgress` subclasses that show a
legend each described one — a bold heading, then one coloured dot beside one
label per state — by hand, in five copies of the same eighteen lines. The
rendering moved into the base and each subclass now supplies only its
``_legend_items()``.

These tests read the **rendered widgets**: the heading's text, and for each row
the dot's background colour off its style sheet and the label beside it. That
is the boundary a user sees (CLAUDE.md §7.4 #1), and it is the only assertion
that can tell a legend which draws from one which merely computes. They were
written against the five hand-written copies and passed there unchanged, which
is what makes them an equivalence proof for the extraction rather than a
description of whatever the new code happens to do.
"""

from __future__ import annotations


import pytest

pytest.importorskip("PySide6")
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QApplication, QLabel  # noqa: E402

from ui import theme  # noqa: E402
from widgets.well_plate_selector import marker_ink  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def _hex(colour) -> str:
    """A colour as one spelling, ``#rrggbb``, whatever it was written as."""
    return QColor(colour).name()


def _legend(dash) -> tuple[str, list[tuple]]:
    """The heading and the rows a dashboard's legend draws: ``(colour, label)``, or ``(colour, label, glyph, ink)``
    for a row whose swatch carries a glyph — read back off the drawn widgets: the painted swatch's own colour and
    ink (``widgets.color_mark.ColorMark``), not a style sheet."""
    from widgets.color_mark import ColorMark

    lay = dash._legend_lay
    head, rows = "", []
    for i in range(lay.count()):
        w = lay.itemAt(i).widget()
        if w is None:
            continue
        if isinstance(w, QLabel):
            head = w.text()
            continue
        swatch = next(iter(w.findChildren(ColorMark)), None)
        texts = [k.text() for k in w.findChildren(QLabel) if k.text()]
        row = (_hex(swatch.color()) if swatch else "", texts[0] if texts else "")
        if swatch is not None and swatch.text():
            row += (swatch.text(), _hex(swatch.ink()))
        rows.append(row)
    return head, rows


class _Hex:
    """``theme.Colors`` with every colour in :func:`_hex`'s spelling, so a row reads the same however a token is
    written."""

    def __getattr__(self, name: str) -> str:
        return _hex(getattr(theme.Colors, name))


C = _Hex()


def test_concatenate_legend(qapp):
    from datasets.concatenate.dashboard import ConcatDashboard

    assert _legend(ConcatDashboard()) == ("WELLS", [
        (C.text_secondary, "Pending"),
        (C.accent, "Merging"),                       # in progress is the accent; amber is a well to look at
        (C.success, "Merged"),
        (C.warn, "Merged — no CSV on one side"),
    ])


def test_import_loose_legend(qapp):
    from datasets.import_loose.dashboard import ImportLooseDashboard

    assert _legend(ImportLooseDashboard()) == ("LEGEND", [
        (C.text_secondary, "Pending"),
        (C.accent, "Zipping"),
        (C.success, "Zipped"),
    ])


def test_merge_plates_legend(qapp):
    from datasets.merge_plates.dashboard import MergePlatesDashboard

    assert _legend(MergePlatesDashboard()) == ("WELLS", [
        (C.text_secondary, "Pending"),
        (C.accent, "Merging"),
        (C.success, "Merged — dataset 1"),
        (C.accent2, "Merged — dataset 2 (marked “2”)"),
    ])


def test_validate_legend(qapp):
    from datasets.validate.dashboard import ValidateDashboard

    assert _legend(ValidateDashboard()) == ("LEGEND", [
        (C.success, "Complete"),
        (C.warn, "Partial"),
        (C.danger, "No measurements"),
        (C.text_secondary, "No output"),
    ])


def test_run_dashboard_legend_is_local_by_default(qapp):
    from widgets.run_dashboard import RunDashboard

    assert _legend(RunDashboard()) == ("WELLS", [
        (C.run_pending, "Pending"),
        (C.run_processing, "Processing"),
        (C.run_on_server, "Processed"),
        (C.run_done, "Complete"),
        (C.run_problem, "Partial / unfinished", "!", _hex(marker_ink(C.run_problem))),
        (C.run_problem, "Failed", "✕", C.run_failed_mark),
    ])


def test_run_dashboard_legend_names_the_transfer_stages_when_remote(qapp):
    """The one legend whose rows are decided at run time rather than written
    out: a remote run gains an "uploaded" row and renames two others, so an
    extraction that hoisted the list to a class constant would quietly draw a
    local legend over a remote run."""
    from widgets.run_dashboard import RunDashboard

    dash = RunDashboard()
    dash.reset(remote=True)
    assert _legend(dash) == ("WELLS", [
        (C.run_pending, "Pending"),
        (C.run_uploaded, "Uploaded"),
        (C.run_processing, "Processing"),
        (C.run_on_server, "On server"),
        (C.run_done, "Downloaded"),
        (C.run_problem, "Partial / unfinished", "!", _hex(marker_ink(C.run_problem))),
        (C.run_problem, "Failed", "✕", C.run_failed_mark),
    ])


def test_the_run_plate_paints_no_two_states_alike(qapp):
    """No two run-plate states look alike in the legend. A partial well drawn in a finished well's colour is the
    defect this exists to end (tracker B3). Failed and partial share the white problem fill on purpose and are told
    apart by their glyphs, so what must be unique is the fill and glyph together, and the problem fill is one no
    other state paints."""
    from widgets.run_dashboard import RunDashboard

    for remote in (False, True):
        dash = RunDashboard()
        dash.reset(remote=remote)
        rows = _legend(dash)[1]
        looks = [(row[0], row[2] if len(row) > 2 else None) for row in rows]
        assert len(set(looks)) == len(looks), looks
        glyphless = [colour for colour, glyph in looks if glyph is None]
        assert C.run_problem not in glyphless, rows


def test_a_rebuild_does_not_stack_a_second_copy(qapp):
    """``_build_legend`` is called again on every ``reset``. It clears the
    layout first; a version that appended would double the rows on the second
    run of a session, which is exactly the sort of thing no one notices until
    a plate has been run twice."""
    from widgets.run_dashboard import RunDashboard

    dash = RunDashboard()
    before = _legend(dash)
    dash.reset()
    assert _legend(dash) == before


def test_the_subset_dashboard_asks_for_no_legend(qapp):
    """It draws its states in the rail instead, so it opts out at construction
    and never implements the hook. The base must therefore not require one of
    every subclass — and must still fail loudly for a subclass that shows a
    legend without supplying its items."""
    from datasets.subset.dashboard import SubsetDashboard

    dash = SubsetDashboard()
    assert getattr(dash, "_legend_lay", None) is None
