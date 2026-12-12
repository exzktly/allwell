"""The Analyze form's *Z stack* card, as control specs on the typed state.

The card is four rows over four plain fields of ``AnalyzeFormState`` (``z_handling``, ``z_plane``, ``z_range`` and
``z_step_every``) and the two facts the input scan found (``z_stacks``, the depth of the plate's stacks, and
``z_projected``). They are rendered into the rows ``analyze.z_stack_section`` builds, and the form's binder keeps each on
its state in both directions, so a run reads the state and a restore that sets a control from code reaches the state
through the same change signal a click does.

*Measure on* offers the four ways to turn a stack into one image per field (the caption says so); the flags they become
are ``--z_handling``, ``--z_plane_index``, ``--z_range_index`` and ``--z_step_every``
(``services.pipeline_service._emit_z_flags``). *Plane* is offered only for *One plane*; *Planes* and *Use every nth
plane* narrow the planes every other handling considers, so they are hidden for *One plane*.

What decides whether a row is on screen is in the spec (``visible``), and every row is greyed, with the reason, on an
input the scan found to hold no stacks: the card itself is hidden then, except while it holds a restored setting the run
would drop (:func:`z_setting_dropped`), which is the one case it stays on screen, greyed and saying why. Plane numbers
are 1-based on screen and are the acquisition's own, which on a dataset a converter cut with only some of the planes is not
the file's page count (a dataset keeping planes 3 to 9 of 11 offers 3 to 9); the flags carry 0-based acquisition indices,
and ``pipeline.zstack.plane_number`` / ``plane_index`` are the only conversion.
"""

from __future__ import annotations

from dataclasses import replace

from analyze.form_controls import row_choice, row_text
from pipeline.zstack import REDUCTIONS
from pipeline.zstack_record import HANDLING_WORDS
from ui import theme
from ui.controls import spec as k
from ui.controls.spec import ControlSpec, Option, heading

#: The values of ``--z_handling`` this card offers, as ``(value, label)``; the first is the default. They are the
#: reductions (:data:`pipeline.zstack.REDUCTIONS`) and each label is the run's own word for it
#: (:data:`pipeline.zstack_record.HANDLING_WORDS`), so the card and every sentence about a run name a handling alike.
#: *Whole volume* and *Each plane separately* are not offered yet.
HANDLINGS = tuple((handling, HANDLING_WORDS[handling]) for handling in REDUCTIONS)
DEFAULT_HANDLING = "max"

#: The most planes either bound of the *Planes* range takes; the section narrows it to the stack's depth.
MAX_PLANES = 9999

NO_STACKS = "This input has no Z stacks."
PROJECTED = "This dataset was projected when it was converted."

BEST_FOCUS_TIP = ("For each field and timepoint, the sharpest plane of the segmentation channel. Fields and frames "
                  "may sit at different depths.")
STEP_TIP = "Measure every 2nd, 3rd… plane of the range. Applies to every choice of Measure on."

_Z = k.card("Z stack")


def _depth(store) -> int | None:
    """The depth of the plate's stacks the input scan found: ``1`` for none, ``None`` before it has answered."""
    return store.read("analyze.z_stacks")


def _no_stacks(store) -> str | None:
    """Why the card is greyed: the scan found no stacks to measure, or the dataset was projected when it was converted."""
    if _depth(store) != 1:
        return None
    return PROJECTED if store.read("analyze.z_projected") else NO_STACKS


def _one_plane(store) -> bool:
    return store.read("analyze.z_handling") == "plane"


def _not_one_plane(store) -> bool:
    return not _one_plane(store)


def z_setting_non_default(store) -> bool:
    """Whether a row on screen holds something other than a fresh form's value."""
    if store.read("analyze.z_handling") != DEFAULT_HANDLING:
        return True
    if _one_plane(store):
        return bool(str(store.read("analyze.z_plane")).strip())
    return not z_range_is_whole(store) or bool(str(store.read("analyze.z_step_every")).strip())


def z_bounds(store) -> tuple[int, int] | None:
    """The first and last plane NUMBER on offer: the acquisition's own numbers for a dataset a converter cut (planes 3 to 9
    of 11 offers 3 and 9), else ``1`` and the depth the scan found; ``None`` before it has answered."""
    kept = store.read("analyze.z_kept")
    if kept:
        return kept[0], kept[-1]
    depth = _depth(store)
    return None if depth is None else (1, depth)


def z_words(store) -> str:
    """The planes on offer as a person reads them: ``1 to 11``, or ``3 to 9 of 11`` for a dataset that kept planes 3 to 9
    of the 11 acquired."""
    kept = store.read("analyze.z_kept")
    if not kept:
        return f"1 to {_depth(store)}"
    from pipeline.zstack import numbers_text

    text = numbers_text([n - 1 for n in kept])
    acquired = store.read("analyze.z_acquired")
    return f"{text} of {acquired}" if acquired else text


def z_range_is_whole(store) -> bool:
    """Whether the range holds the whole stack: nothing chosen, or the first plane to the last of the stack the scan
    last found (the boxes put back to their ends by hand read as the same thing)."""
    held = store.read("analyze.z_range")
    return held is None or tuple(held) == z_bounds(store)


def z_setting_dropped(store) -> bool:
    """A non-default setting was restored onto an input with no stacks, so the run would drop it (the counterpart of
    ``qc_controls.focus_cut_dropped``)."""
    return _depth(store) == 1 and z_setting_non_default(store)


def _planes_tip(store) -> str:
    depth = _depth(store)
    shown = f"{z_words(store)} (all)" if depth and depth > 1 else "all"
    return f"The planes to consider: {shown}. Narrow them to measure only part of the stack."


MEASURE_ON = row_choice(
    "analyze_z_handling", "Measure on", "analyze.z_handling", _Z,
    (heading("One image per stack"),
     *(Option(handling, label, tip=BEST_FOCUS_TIP if handling == "best_focus" else "") for handling, label in HANDLINGS)),
    tooltip="How each stack becomes the one image a field is measured on.", disabled=_no_stacks)
#: The field is a ceiling, not a fixed width: it takes the room its placeholder needs and yields on a phone.
PLANE = replace(row_text(
    "analyze_z_plane", "Plane", "analyze.z_plane", _Z, placeholder="1 to 11", visible=_one_plane,
    disabled=_no_stacks, tooltip="The plane every field is measured on, counted from 1 as the acquisition counted them."),
    max_width=theme.Metrics.form_column_w)
PLANES = ControlSpec(
    id="analyze_z_range", kind=k.RANGE, label="Planes", place=_Z, bind="analyze.z_range", minimum=1,
    maximum=MAX_PLANES, tooltip=_planes_tip, visible=_not_one_plane, disabled=_no_stacks,
    label_hidden="the row's own label names it")
STEP = replace(row_text(
    "analyze_z_step_every", "Use every nth plane", "analyze.z_step_every", _Z, placeholder="all", tooltip=STEP_TIP,
    visible=_not_one_plane, disabled=_no_stacks), max_width=theme.Metrics.form_column_w)

SPECS: tuple[ControlSpec, ...] = (MEASURE_ON, PLANE, PLANES, STEP)
