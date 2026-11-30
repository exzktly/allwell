"""The QC view's Problem row and its texts (the other controls are specs, ``_section_controls``). The QC view's controls on
the band: *Wells* (a row for each well needing a look, or for every well) and the *Resolve* group — **Problem ›** (which
class of problem to resolve, each with its count), **Resolve** (the walk of that class), **One per well** and
**Re-run anchored wells…** — which is where the walk starts and where it comes back to (``_anchor_queue``). The walk's
own controls (where it is, Back, Skip, Stop) are ``anchor_queue_view``'s band group and ``resolve_view``'s guide card,
shown on the view its timepoint is on while it runs.

*Problem* is one choice (a pop-up list, not segments: five segments are 564 px wide and the inspector is 432 or 359) in a
page of the inspector built when the row is pressed (``make_spec_panel``): one among five classes, each named with its count
on the plate and carrying its whole label as its tooltip."""

from __future__ import annotations

from types import SimpleNamespace

from PySide6.QtWidgets import QLabel

from review.features.nanowell import _qc_controller as qcc
from review.features.nanowell import controller as nwc
from review.features.nanowell import qc_compute as qc
from review.features.nanowell import resolve_compute as rc
from ui.controls import spec as k
from ui.controls.build import ColumnRows, render_rows
from ui.controls.spec import ControlSpec, Option

_WELLS = (("needing", "Needing a look"), ("all", "All"))
WELLS_TIP = ("Which wells get a row: only those with a timepoint that is not confirmed, or every well with a grid "
             "record. The legend counts every well either way.")
RERUN_TIP = ("Open Analyze on this dataset, limited to the wells whose anchors no run has used yet (set, moved or "
             "cleared since the well's last run), each run again in full so its timepoints are located with the "
             "anchor.")
RERUN_NONE = ("No well has an anchor that no run has used yet: set or move one first. A well whose anchors the "
              "last run already used is not run again.")

WALK_TIP = ("Which class of problem Resolve steps through. Each opens where it is fixed, with a card saying what is "
            "wrong, what to click and where, and what happens next. Not addressed, contradicted and inconclusive "
            "open on Array with Set anchor on: click the central square and the next one opens. Partial opens on "
            "Identity, centred on the nanowells it leaves out, to be looked at. Not located opens to be looked at, "
            "or its well excluded.")


def chosen_problem(ctx) -> str | None:
    """The class *Resolve* walks now: the page's choice, or the one the plate's counts pick when it has made none."""
    st = ctx.state.feature_slice("nanowell")
    states = rc.walk_states(qcc.matrix(ctx), st.anchor_queue_states) if st is not None else ()
    return states[0] if states else None


def problem_options(store) -> list[Option]:
    """Each class the walk can take, named with its count on the plate, whole label as its tooltip."""
    matrix = qcc.matrix(store.ctx)
    counts = matrix.counts if matrix is not None else {}
    return [Option(state, f"{rc.CLASSES[state].label.partition(' — ')[0]} ({counts.get(state, 0):,})", True,
                   rc.CLASSES[state].label) for state in rc.PICKABLE]


def set_problem(ctx, state: str) -> None:
    """Choose the class to walk: the row's summary and the figure's sentence follow it."""
    st = ctx.state.feature_slice("nanowell")
    st.anchor_queue_states = (state,)
    nwc._call(ctx, "_nw_refresh_controls")
    nwc.redraw(ctx)


PROBLEM = ControlSpec(
    id="nw_qc_problem", kind=k.CHOICE, label="Problem", place=k.data("Resolve"), bind="nanowell.qc_problem",
    options=problem_options, label_hidden="the row's own label names it")


def build_qc_controls(ctx, section) -> SimpleNamespace:
    """The QC view's *Problem* row, which the page places with the walk's settings: a page of the inspector holding the
    one choice (:data:`PROBLEM`), built when the row is pressed and deleted when it leaves."""
    from review.core.inspector_panels import make_spec_panel

    binder = ctx.widgets.get("_nw_binder")

    def build(panel, layout) -> None:
        render_rows(ColumnRows(panel, layout), [PROBLEM], binder, registry=ctx.widgets)
        # What each class means, which the choice's tooltips say one at a time: said once, in words, under it.
        said = [rc.CLASSES[s].label.partition(" — ") for s in rc.PICKABLE if " — " in rc.CLASSES[s].label]
        if said:
            lines = [f"{name}: {words[:1].upper()}{words[1:]}" for name, _sep, words in said]
            note = QLabel("\n".join(lines), panel)
            note.setProperty("textRole", "help")
            note.setWordWrap(True)
            layout.addWidget(note)
        binder.refresh()

    def summary() -> str:
        chosen = chosen_problem(ctx)
        return qc.WORDS[chosen] if chosen else ""

    walk_btn = make_spec_panel("Problem", section, build, ctx=ctx, tab="data", summary=summary)
    walk_btn.setToolTip(WALK_TIP)
    ctx.widgets.register("_nw_qc_walk_btn", walk_btn)
    return SimpleNamespace(walk_btn=walk_btn, signalling=())


def refresh_qc_controls(ctx, st, on_view: bool, c: SimpleNamespace) -> None:
    """The Problem row on the state: the class chosen in its summary and the plate's sentence in its tooltip. Only on the
    QC view."""
    if not on_view:
        return
    from review.core import inspector_panels

    states = rc.walk_states(qcc.matrix(ctx), st.anchor_queue_states)
    inspector_panels.refresh(c.walk_btn)
    c.walk_btn.setToolTip(f"{WALK_TIP}\n\nNow: {qc.walk_words(states)}.")
