"""The QC view's Problem popover and its texts (the other controls are specs, ``_section_controls``). The QC view's controls on the band: *Wells* (a row for each well needing a look, or for every well) and the
*Resolve* group — **Problem ›** (which class of problem to resolve, each with its count), **Resolve** (the walk of
that class), **One per well** and **Re-run anchored wells…** — which is where the walk starts and where it comes back
to (``_anchor_queue``). The walk's own controls (where it is, Back, Skip, Stop) are ``anchor_queue_view``'s band
group and ``resolve_view``'s guide card, shown on the view its timepoint is on while it runs."""

from __future__ import annotations

from types import SimpleNamespace

from review.features.nanowell import _qc_controller as qcc
from review.features.nanowell import controller as nwc
from review.features.nanowell import qc_compute as qc
from review.features.nanowell import resolve_compute as rc

_WELLS = (("needing", "Needing a look"), ("all", "All"))
WELLS_TIP = ("Which wells get a row: only those with a timepoint that is not confirmed, or every well with a grid "
             "record. The legend counts every well either way.")
RERUN_TIP = ("Open Analyze on this dataset, limited to the wells whose anchors no run has used yet (set, moved or "
             "cleared since the well's last run), each run again in full so its timepoints are located with the "
             "anchor.")
RERUN_NONE = ("No well has an anchor that no run has used yet: set or move one first. A well whose anchors the "
              "last run already used is not run again.")


def build_qc_controls(ctx, section) -> SimpleNamespace:
    """The QC view's *Problem* popover, which the page places with the walk's settings. *Show*, **Resolve**, **One per
    well** and **Re-run anchored wells…** are specs (``_section_controls``); the Problem popover is a radio page of
    classes, each with its count, and stays hand-built."""
    walk_btn, walk_actions = _walk_button(ctx, section)
    ctx.widgets.register("_nw_qc_walk_btn", walk_btn)
    return SimpleNamespace(walk_btn=walk_btn, walk_actions=walk_actions, signalling=tuple(walk_actions.values()))


def _walk_button(ctx, parent):
    """*Problem*: which class of problem *Resolve* walks, one at a time, each listed with its count on the plate
    (``resolve_compute.PICKABLE``) — a row whose page is a choice of one, not a menu of ticks. Not addressed,
    contradicted and inconclusive open with *Set anchor* on; partial opens on Identity to be looked at; not located
    opens to be looked at, or its well excluded."""
    from PySide6.QtWidgets import QButtonGroup, QLabel, QRadioButton

    from review.core.inspector_panels import make_popover_button

    shown = {"value": ""}
    button, page, lay = make_popover_button("Problem", parent, ctx=ctx, tab="data",
                                            summary=lambda: shown["value"])
    button._aw_problem_value = shown                     # what refresh_qc_controls writes the chosen class into
    button.setToolTip(WALK_TIP)
    group = QButtonGroup(page)
    actions = {}
    for state in rc.PICKABLE:
        name, _sep, said = rc.CLASSES[state].label.partition(" — ")
        radio = QRadioButton(name, page)
        radio.setToolTip(rc.CLASSES[state].label)
        group.addButton(radio)
        radio.clicked.connect(lambda _on=False, state=state: _set_walk(ctx, state))
        ctx.widgets.register(f"_nw_qc_walk_{state}", radio)
        lay.addWidget(radio)
        if said:
            note = QLabel(said[:1].upper() + said[1:], page)
            note.setProperty("textRole", "help")
            note.setWordWrap(True)
            lay.addWidget(note)
        actions[state] = radio
    return button, actions


def _set_walk(ctx, state: str) -> None:
    st = ctx.state.feature_slice("nanowell")
    st.anchor_queue_states = (state,)
    nwc._call(ctx, "_nw_refresh_controls")             # the button's count and the figure's sentence follow it
    nwc.redraw(ctx)


WALK_TIP = ("Which class of problem Resolve steps through. Each opens where it is fixed, with a card saying what is "
            "wrong, what to click and where, and what happens next. Not addressed, contradicted and inconclusive "
            "open on Array with Set anchor on: click the central square and the next one opens. Partial opens on "
            "Identity, centred on the nanowells it leaves out, to be looked at. Not located opens to be looked at, "
            "or its well excluded.")


def refresh_qc_controls(ctx, st, on_view: bool, c: SimpleNamespace) -> None:
    """The Problem popover on the state: the class chosen ticked and each class's count on its row. Only on the QC
    view."""
    if not on_view:
        return
    matrix = qcc.matrix(ctx)
    states = rc.walk_states(matrix, st.anchor_queue_states)
    chosen = states[0] if states else None
    for state, action in c.walk_actions.items():
        blocked = action.blockSignals(True)
        action.setChecked(state == chosen)
        action.blockSignals(blocked)
        # The class and its count on the choice, what it means on a wrapped line under it (``_walk_button``): the
        # whole label on one line was 480 px, wider than a phone's Controls sheet, which then scrolled sideways.
        name = rc.CLASSES[state].label.partition(" — ")[0]
        action.setText(f"{name} ({matrix.counts.get(state, 0) if matrix is not None else 0:,})")
    from review.core import inspector_panels
    c.walk_btn._aw_problem_value["value"] = qc.WORDS[chosen] if chosen else ""
    inspector_panels.refresh(c.walk_btn)
    c.walk_btn.setToolTip(f"{WALK_TIP}\n\nNow: {qc.walk_words(states)}.")
