"""The QC view's controls on the band: *Wells* (a row for each well needing a look, or for every well) and the
*Resolve* group — **Problem ▾** (which class of problem to resolve, each with its count), **Resolve** (the walk of
that class), **One per well** and **Re-run anchored wells…** — which is where the walk starts and where it comes back
to (``_anchor_queue``). The walk's own controls (where it is, Back, Skip, Stop) are ``anchor_queue_view``'s band
group and ``resolve_view``'s guide card, shown on the view its timepoint is on while it runs."""

from __future__ import annotations

from types import SimpleNamespace

from PySide6.QtWidgets import QCheckBox, QPushButton

from review.features.nanowell import _anchor_queue as aq
from review.features.nanowell import _qc_controller as qcc
from review.features.nanowell import controller as nwc
from review.features.nanowell import full_montage_compute as fmc
from review.features.nanowell import qc_compute as qc
from review.features.nanowell import resolve_compute as rc
from review.features.nanowell.anchor_queue_view import PER_WELL_TIP, QUEUE_TIP
from ui import buttons

_WELLS = (("needing", "Needing a look"), ("all", "All"))
WELLS_TIP = ("Which wells get a row: only those with a timepoint that is not confirmed, or every well with a grid "
             "record. The legend counts every well either way.")
RERUN_TIP = ("Open Analyze on this dataset, limited to the wells whose anchors no run has used yet (set, moved or "
             "cleared since the well's last run), each run again in full so its timepoints are located with the "
             "anchor.")
_RERUN_NONE = ("No well has an anchor that no run has used yet: set or move one first. A well whose anchors the "
               "last run already used is not run again.")


def _button(text: str, tip: str, on_click, *, variant: str = "default") -> QPushButton:
    button = buttons.default(text)
    buttons.set_kind(button, variant)
    button.setToolTip(tip)
    if on_click is not None:
        button.clicked.connect(lambda _=False: on_click())
    return button


def build_qc_controls(ctx, band, section) -> SimpleNamespace:
    """The QC view's groups, hidden on every other view. *Resolve*, the view's one action, sits on the *band*, one
    press away like a primary action anywhere else (the user's decision on row D16); the settings of the walk —
    *Show*, *Problem*, *One per well*, *Re-run anchored wells…* — are rows of the Display page's QC *section*."""
    from widgets.segmented_control import SegmentedControl

    reg = ctx.widgets
    wells_seg = SegmentedControl()
    for key, label in _WELLS:
        wells_seg.addSegment(text=label, data=key)
    wells_seg.setToolTip(WELLS_TIP)
    wells_seg.currentChanged.connect(lambda idx: qcc.set_wells(ctx, _WELLS[idx][0]))
    reg.register("_nw_qc_wells_seg", wells_seg)
    # "Show", not "Wells": it filters the list the view draws, and "Wells" read as the Well control beside it.
    grp_wells = section.add_scope("Show", wells_seg)

    # The page's one action: primary, and saying what it walks, so the option beside it visibly changes something.
    queue_btn = _button("Resolve", QUEUE_TIP, lambda: aq.start(ctx), variant="primary")
    # An option of the walk, not an action: a checkbox, which no one presses expecting a walk to start.
    per_well = QCheckBox("One per well")
    per_well.setToolTip(PER_WELL_TIP)
    per_well.toggled.connect(lambda on: _set_per_well(ctx, on))
    walk_btn, walk_actions = _walk_button(ctx, section)
    rerun_btn = _button("Re-run anchored wells…", RERUN_TIP, lambda: nwc.rerun_anchored(ctx))
    for name, widget in (("_nw_queue_btn", queue_btn), ("_nw_qc_per_well_btn", per_well),
                         ("_nw_qc_rerun_btn", rerun_btn), ("_nw_qc_walk_btn", walk_btn)):
        reg.register(name, widget)
    # No caption: *Problem: …* and *Resolve: …* name themselves, and a "Resolve" caption read twice beside them.
    grp_anchor = section.add_scope("", walk_btn, per_well, rerun_btn)
    grp_resolve = band.add_scope("", queue_btn)
    return SimpleNamespace(wells_seg=wells_seg, queue_btn=queue_btn, per_well=per_well, rerun_btn=rerun_btn,
                           walk_btn=walk_btn, walk_actions=walk_actions, groups=(grp_wells, grp_anchor, grp_resolve),
                           signalling=(wells_seg, per_well, *walk_actions.values()))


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


def _set_per_well(ctx, on: bool) -> None:
    aq.set_per_well(ctx, on)
    nwc._call(ctx, "_nw_refresh_controls")             # the button's count follows the choice


def refresh_qc_controls(ctx, st, on_view: bool, c: SimpleNamespace) -> None:
    """Shown only on the QC view; *Resolve* greyed, saying why, when the class chosen has nothing on the plate."""
    for group in c.groups:
        group.setVisible(on_view)
    if not on_view:
        return
    c.wells_seg.setCurrentByData(st.qc_wells)
    c.per_well.setChecked(st.anchor_queue_per_well)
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
    why = qc.queue_tip(matrix, states)
    c.queue_btn.setText(qc.queue_label(matrix, st.anchor_queue_per_well, states))
    c.queue_btn.setEnabled(not why and aq.active_queue(ctx) is None)
    c.queue_btn.setToolTip(QUEUE_TIP + (f"\n\n{why}" if why else ""))
    anchored = bool(fmc.wells_to_rerun(st.data)) if st.data is not None else False
    c.rerun_btn.setEnabled(anchored)
    c.rerun_btn.setToolTip(RERUN_TIP if anchored else f"{RERUN_TIP}\n\n{_RERUN_NONE}")
