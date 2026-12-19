"""Row J3: what the Tracking page says about wells it could not draw.

The empty states themselves (no record, reading, no wells, stale, none usable) are tested with the page in
``tests/test_tracking_page.py``, where row J1 wrote them. This file holds the other half of the row: the four
sentences said when the page draws from *some* of the selected wells, as pure functions of which wells those are
(``caption_compute``), and the page's notice, built through the registry's own ``build`` by ``build_page``.

**What lands with row J4 and not here.** The row's last page assertions are about a drawn figure (its first caption
text, and that no line's ``gid`` names the left-out well). Nothing draws until the Traces view exists, so those two
assertions are written in J4's commit. What is asserted here is the exact text the figure will be given, built from the
same collected data and the same groups the page uses (``controller.page_coverage``).
"""

from __future__ import annotations

from dataclasses import dataclass

import pytest

from review.features.tracking import caption_compute as cc
from tests._minimal_shell import build_page
from tests.fixtures.tracked_dataset import SCHEMA, SEPARATOR, build_tracked_dataset

pytest.importorskip("tifffile")

OOM = "tracking failed (out of memory)"


@dataclass(frozen=True)
class _Status:
    kind: str
    reason: str = ""


@dataclass(frozen=True)
class _Group:
    name: str
    wells: tuple[str, ...]


USABLE = _Status("usable")


@pytest.fixture(autouse=False)
def clean_memo():
    from review.data import track_store

    track_store.clear_memo()
    yield track_store
    track_store.clear_memo()


# ── the sentences, from hand-made statuses ───────────────────────────────────────────────────────────────


def _cover_of_three():
    groups = [_Group("A01", ("A01",)), _Group("A02", ("A02",)), _Group("B01", ("B01",))]
    statuses = {"A01": USABLE, "A02": USABLE, "B01": _Status("failed", OOM)}
    return cc.coverage(groups, statuses)


def test_the_notice_says_one_well_in_the_singular_and_names_its_reason():
    cover = _cover_of_three()
    assert cc.notice_lead(cover) == "1 of 3 selected wells has no tracks."
    assert cc.notice_text(cover) == f"B01: {OOM}. The figures are drawn from the other 2, and say so."


def test_the_notice_names_five_wells_and_counts_the_rest():
    wells = [f"{r}01" for r in "ABCDEFGH"]
    statuses = {w: _Status("untracked", "not tracked in this run") for w in wells[:7]} | {wells[7]: USABLE}
    cover = cc.coverage([_Group(w, (w,)) for w in wells], statuses)
    assert cc.notice_lead(cover) == "7 of 8 selected wells have no tracks."
    assert cc.notice_text(cover) == (
        "A01: not tracked in this run. B01: not tracked in this run. C01: not tracked in this run. "
        "D01: not tracked in this run. E01: not tracked in this run. And 2 more. "
        "The figures are drawn from the other 1, and say so.")


def test_the_figure_s_first_caption_line_names_each_well_and_its_reason():
    assert cc.partial_caption(_cover_of_three()) == f"1 of 3 selected wells are not drawn: B01 ({OOM})."


def test_a_group_drawn_from_fewer_wells_than_it_has_says_so_and_a_group_with_none_drawn_does_not():
    groups = [_Group("Control", ("A01", "A02", "A03")), _Group("Treated", ("B01", "B02")),
              _Group("Whole", ("C01", "C02"))]
    statuses = {"A01": USABLE, "A02": _Status("stale", "tracks are out of date"), "A03": USABLE,
                "B01": _Status("untracked", "not tracked in this run"),
                "B02": _Status("failed", OOM), "C01": USABLE, "C02": USABLE}
    cover = cc.coverage(groups, statuses)
    assert cc.partial_caption(cover) == (
        f"3 of 7 selected wells are not drawn: A02 (tracks are out of date), B01 (not tracked in this run), "
        f"B02 ({OOM}). Control is drawn from 2 of its 3 wells.")
    assert [cc.group_label_line(g) for g in cover.groups] == ["2 of 3 wells", None, None]


def test_nothing_is_said_when_every_selected_well_is_drawn():
    cover = cc.coverage([_Group("A01", ("A01",)), _Group("A02", ("A02",))], {"A01": USABLE, "A02": USABLE})
    assert (cover.partial, cc.partial_caption(cover)) == (False, None)
    assert cc.wells_clause(cover) == "2 wells in 2 groups"
    assert cc.wells_clause(cc.coverage([_Group("A01", ("A01",))], {"A01": USABLE})) == "1 well in 1 group"


def test_the_status_line_counts_the_drawn_wells_of_the_selected_ones():
    assert cc.wells_clause(_cover_of_three()) == "2 of 3 selected wells in 3 groups"


def test_with_no_well_drawn_the_coverage_is_not_partial():
    cover = cc.coverage([_Group("A01", ("A01",))], {"A01": _Status("stale", "tracks are out of date")})
    assert (cover.partial, len(cover.left_out)) == (False, 1)


# ── the page ─────────────────────────────────────────────────────────────────────────────────────────────


def _page(qtbot, tmp_path, **kwargs):
    ds = build_tracked_dataset(tmp_path / "ds", wells=("A01", "A02", "B01"), fovs=("001",), gap_fov=None, **kwargs)
    return build_page(qtbot, "Tracking", ds.out_dir)[0]


def _select_and_collect(qtbot, ctx, *wells):
    from review.features.tracking import controller

    st = ctx.state.feature_slice("tracking")
    ctx.state.selection.selected_wells = set(wells)
    controller.tr_on_selection_changed(ctx)
    qtbot.waitUntil(lambda: st.bridge is None and st.data is not None and set(wells) <= set(st.data), timeout=10000)
    return st


def test_a_page_drawn_from_two_of_three_wells_says_which_one_is_left_out(qtbot, tmp_path, clean_memo):
    from review.features.tracking import controller
    from widgets.notice import ATTENTION

    ctx = _page(qtbot, tmp_path, failed=("B01",))
    notice = ctx.widgets.get_or_none("_tr_notice")
    assert notice.isHidden()                                        # nothing is said before a collection lands
    _select_and_collect(qtbot, ctx, "A01", "A02", "B01")
    assert controller.tracking_empty_reason(ctx) is None
    assert not notice.isHidden()
    assert (notice.severity(), notice.action_button()) == (ATTENTION, None)
    assert notice.lead() == "1 of 3 selected wells has no tracks."
    assert notice.text() == f"B01: {OOM}. The figures are drawn from the other 2, and say so."
    # the rest of what the figure and status line will say, from the same groups and collected data
    cover = controller.page_coverage(ctx)
    assert cc.partial_caption(cover) == f"1 of 3 selected wells are not drawn: B01 ({OOM})."
    assert cc.wells_clause(cover) == "2 of 3 selected wells in 3 groups"


def test_the_notice_follows_the_selection(qtbot, tmp_path, clean_memo):
    ctx = _page(qtbot, tmp_path, failed=("B01",))
    notice = ctx.widgets.get_or_none("_tr_notice")
    _select_and_collect(qtbot, ctx, "A01", "A02", "B01")
    assert not notice.isHidden()
    _select_and_collect(qtbot, ctx, "A01", "A02")                   # every selected well is drawn: nothing to say
    assert notice.isHidden()
    _select_and_collect(qtbot, ctx, "B01")                          # none is drawn: the empty state speaks instead
    assert notice.isHidden()


def test_deselecting_wells_changes_the_notice_without_a_new_collection(qtbot, tmp_path, clean_memo):
    from review.features.tracking import controller

    ctx = _page(qtbot, tmp_path, failed=("B01",))
    notice = ctx.widgets.get_or_none("_tr_notice")
    _select_and_collect(qtbot, ctx, "A01", "A02", "B01")
    assert not notice.isHidden()
    ctx.state.selection.selected_wells = {"A01", "A02"}             # B01 is still in the collected data
    controller.tr_redraw(ctx)
    assert notice.isHidden()
    ctx.state.selection.selected_wells = {"A02", "B01"}
    controller.tr_redraw(ctx)
    assert not notice.isHidden()
    assert notice.lead() == "1 of 2 selected wells has no tracks."


def test_a_selected_well_not_yet_read_is_not_reported_as_having_no_tracks(qtbot, tmp_path, clean_memo):
    from review.features.tracking import controller

    ctx = _page(qtbot, tmp_path, failed=("B01",))
    notice = ctx.widgets.get_or_none("_tr_notice")
    st = _select_and_collect(qtbot, ctx, "A01", "B01")             # a partial draw: the notice is showing
    assert not notice.isHidden()
    st.data.pop("A02", None)
    ctx.state.selection.selected_wells = {"A01", "A02", "B01"}      # A02 chosen, its tracks not read yet
    assert controller.page_coverage(ctx) is None
    controller.tr_redraw(ctx)
    assert notice.isHidden()                                        # the old notice is not left saying "1 of 2"



def _caption_texts(ctx):
    texts = ctx.widgets.get("_tr_fig").texts
    return [t.get_text() for t in sorted((t for t in texts if (t.get_gid() or "").startswith("caption:")),
                                         key=lambda t: t.get_gid())]


def test_the_drawn_figure_names_the_well_it_left_out_first(qtbot, tmp_path, clean_memo):
    """The test carried from row J3: B01 failed, A01 and A02 are drawn, and the figure, its first caption line and the
    status line all say which well was left out."""
    ctx = _page(qtbot, tmp_path, failed=("B01",))
    _select_and_collect(qtbot, ctx, "A01", "A02", "B01")
    ctx.window.show()
    from review.features.tracking import controller
    controller.tr_redraw(ctx)
    assert _caption_texts(ctx)[0] == "1 of 3 selected wells are not drawn: B01 (tracking failed (out of memory))."
    assert ctx.widgets.get("_tr_status").text().startswith("2 of 3 selected wells in 3 groups")
    gids = [ln.get_gid() for ax in ctx.widgets.get("_tr_fig").axes for ln in ax.get_lines()]
    assert any(g.startswith("track:A01:") for g in gids) and any(g.startswith("track:A02:") for g in gids)
    assert not any("B01" in g for g in gids)
    assert len(ctx.widgets.get("_tr_fig").axes) == 2                                         # B01's group has nothing to draw


# ── a well with some fields tracked and one that was not (row K15) ───────────────────────────────────────────


FIELD_REASON = "too large to track: even uncut it needs 1 MB to be linked"


def _skip_field(out_dir, well, fov, reason=FIELD_REASON):
    """Rewrite one field of a written record as the step writes a field it skipped, and nothing else."""
    import json

    from pipeline import track_tables as tt

    path = out_dir / tt.TRACKS_DIR / f"{well}_record.json"
    record = json.loads(path.read_text())
    record["fields"][fov] = tt.untracked_field("skipped", reason, timepoints=record["fields"][fov]["timepoints"])
    path.write_text(json.dumps(record))


def test_coverage_names_the_fields_of_a_drawn_well_that_were_not_tracked():
    from review.features.tracking.collect import WellStatus

    groups = [_Group("A01", ("A01",)), _Group("A02", ("A02",))]
    cover = cc.coverage(groups, {"A01": WellStatus("usable", "", (("002", "too large"),)), "A02": USABLE})
    assert cover.fields_left_out == (("A01", "002", "too large"),) and cover.has_notice and not cover.partial
    assert cc.notice_lead(cover) == "1 of 2 selected wells has a field that was not tracked."
    assert cc.notice_text(cover) == "A01 field 002: too large. The figures are drawn from the fields that were tracked."
    # the lead counts wells, not fields: one well with two untracked fields is one well
    two = cc.coverage(groups, {"A01": WellStatus("usable", "", (("002", "too large"), ("003", "too large"))), "A02": USABLE})
    assert len(two.fields_left_out) == 2
    assert cc.notice_lead(two) == "1 of 2 selected wells has a field that was not tracked."
    # a well that is not drawn is named by its own reason, and its fields are not listed twice
    both = cc.coverage(groups, {"A01": WellStatus("usable", "", (("002", "too large"),)), "A02": _Status("failed", OOM)})
    assert cc.notice_lead(both) == "1 of 2 selected wells has no tracks."
    assert cc.notice_text(both) == (
        f"A02: {OOM}. A01 field 002: too large. The figures are drawn from the other 1, and say so.")


def test_the_page_says_which_field_of_a_drawn_well_was_not_tracked(qtbot, tmp_path, clean_memo):
    """Built through the page's own builder and the real collection: A01 has fields 001 (tracked) and 002 (skipped), A02
    both tracked. Every selected well is drawn, and the notice still says what is missing from A01."""
    from review.features.tracking import controller
    from review.features.tracking.collect import well_status
    from review.data import track_store

    ds = build_tracked_dataset(tmp_path / "ds", wells=("A01", "A02"), fovs=("001", "002"), gap_fov=None)
    _skip_field(ds.out_dir, "A01", "002")
    ctx = build_page(qtbot, "Tracking", ds.out_dir)[0]
    notice = ctx.widgets.get_or_none("_tr_notice")
    st = _select_and_collect(qtbot, ctx, "A01", "A02")
    assert st.data["A01"].status.kind == st.data["A02"].status.kind == "usable"
    assert st.data["A01"].status.untracked == (("002", FIELD_REASON),) and st.data["A02"].status.untracked == ()
    assert controller.tracking_empty_reason(ctx) is None
    assert not notice.isHidden()
    assert notice.lead() == "1 of 2 selected wells has a field that was not tracked."
    assert notice.text() == f"A01 field 002: {FIELD_REASON}. The figures are drawn from the fields that were tracked."
    # the well whose every field was skipped keeps its own sentence, which reads the same record the same way
    _skip_field(ds.out_dir, "A01", "001")
    clean_memo.clear_memo()
    shown = well_status(track_store.load_well_tracks(ds.out_dir, "A01", schema=SCHEMA, sep=SEPARATOR))
    assert (shown.kind, shown.reason) == ("failed", f"tracking skipped ({FIELD_REASON[:80]})")
