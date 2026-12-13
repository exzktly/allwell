"""The Analyze form's *Z stack* card, as control specs on the typed state.

The card is rows over plain fields of ``AnalyzeFormState`` (``z_handling``, ``z_plane``, ``z_range`` and
``z_step_every``, and for a whole volume the Z step, pixel size, volume method and smFISH filter) and the facts the input
scan found (``z_stacks``, the depth of the plate's stacks, ``z_projected`` and ``z_record``, the acquisition record). They are rendered into the rows ``analyze.z_stack_section`` builds, and the form's binder keeps each on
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
from types import SimpleNamespace

from analyze.form_controls import row_choice, row_text
from pipeline.zstack import EVERY_PLANE, REDUCTIONS
from pipeline.zstack_record import HANDLING_WORDS
from ui import theme
from ui.controls import spec as k
from ui.controls.spec import ControlSpec, Option, heading

#: The values of ``--z_handling`` this card offers, as ``(value, label)``; the first is the default. They are the
#: reductions (:data:`pipeline.zstack.REDUCTIONS`) and each label is the run's own word for it
#: (:data:`pipeline.zstack_record.HANDLING_WORDS`), so the card and every sentence about a run name a handling alike.
#: *Each plane separately* is not offered yet.
HANDLINGS = tuple((handling, HANDLING_WORDS[handling]) for handling in REDUCTIONS)
#: The value offered under *Every plane*: the stack is measured whole, as one 3-D object per cell.
VOLUME_HANDLINGS = tuple((handling, HANDLING_WORDS[handling]) for handling in EVERY_PLANE)
#: Every value of ``--z_handling`` the card offers, by value.
OFFERED = dict(HANDLINGS + VOLUME_HANDLINGS)
DEFAULT_HANDLING = "max"

#: The most planes either bound of the *Planes* range takes; the section narrows it to the stack's depth.
MAX_PLANES = 9999

NO_STACKS = "This input has no Z stacks."
PROJECTED = "This dataset was projected when it was converted."

BEST_FOCUS_TIP = ("For each field and timepoint, the sharpest plane of the segmentation channel. Fields and frames "
                  "may sit at different depths.")
STEP_TIP = "Measure every 2nd, 3rd… plane of the range. Applies to every choice of Measure on."
VOLUME_TIP = ("Segments and measures each cell as one 3-D object. The classical segmenter and the seeded watershed can do "
              "it in 3-D; StarDist segments each plane and joins the pieces that overlap. A whole-volume run with a "
              "Cellpose method is not yet available.")
Z_STEP_TIP = ("The distance between adjacent planes of the stored images, in micrometres. Blank uses the one the "
              "acquisition record holds.")
PIXEL_SIZE_TIP = ("The width of one pixel of the stored images, in micrometres. Blank uses the one the acquisition "
                  "record holds.")
#: Why a 3-D option is greyed (the run would fall back to plane linking), and the value the row shows instead (``linked`` and
#: ``per_plane``). Each is the answer to one reason of ``pipeline.zstack_volume.plan_volume``'s fallback.
NEEDS_Z_STEP_AND_PIXEL = "Needs the Z step and pixel size."
NEEDS_Z_STEP = "Needs the Z step."
NEEDS_PIXEL_SIZE = "Needs the pixel size."
UNEVEN_PLANES = "The kept planes are not evenly spaced."
NEEDS_TWO_PLANES = "Needs more than one plane."
Z_STEP_BAD = "Z step must be a number of micrometres greater than zero, or blank."
PIXEL_SIZE_BAD = "Pixel size must be a number of micrometres greater than zero, or blank."

_Z = k.card("Z stack")


def _depth(store) -> int | None:
    """The depth of the plate's stacks the input scan found: ``1`` for none, ``None`` before it has answered."""
    return store.read("analyze.z_stacks")


def whole_number(text) -> int | None:
    """*text* as a whole number, or ``None`` when it is not one."""
    try:
        return int(str(text).strip())
    except ValueError:
        return None


def range_text(first: int, last: int) -> str:
    """``first:last`` in indices, the form of ``--z_range_index``."""
    return f"{first}:{last}"


def stride(store) -> int:
    """The stride typed, ``1`` for blank or one that is not a whole number of 2 or more (a problem says so)."""
    value = whole_number(store.read("analyze.z_step_every"))
    return value if value is not None and value > 1 else 1


def _no_stacks(store) -> str | None:
    """Why the card is greyed: the scan found no stacks to measure, or the dataset was projected when it was converted."""
    if _depth(store) != 1:
        return None
    return PROJECTED if store.read("analyze.z_projected") else NO_STACKS


def _one_plane(store) -> bool:
    return store.read("analyze.z_handling") == "plane"


def _not_one_plane(store) -> bool:
    return not _one_plane(store)


def _whole_volume(store) -> bool:
    return store.read("analyze.z_handling") == "volume"


def _volume_method_applies(store) -> bool:
    """Whether the engine in use takes a choice of volume method: the classical segmenter and the seeded watershed (Cellpose
    is always 3-D and StarDist always plane-linked)."""
    from pipeline.zstack_volume import BUILT_3D

    return store.read("analyze.seg_method") in BUILT_3D


def _whole_volume_and_method(store) -> bool:
    return _whole_volume(store) and _volume_method_applies(store)


def _whole_volume_and_smfish(store) -> bool:
    return _whole_volume(store) and bool(store.read("analyze.has_smfish"))


def three_d_blocked(store) -> str:
    """Why a 3-D option cannot run on the form as it reads, in the card's words, or ``""`` when it can.

    The answer is the run's own: the form builds the arguments the run would be given (the Z step and pixel size as typed, the
    planes chosen) and asks ``pipeline.zstack_volume.plan_volume`` against the acquisition record the input scan found, whether
    it would fall back from ``3d`` to plane linking, and why. A restatement of that rule here would drift from it."""
    from pipeline.zstack import plane_index
    from pipeline.zstack_volume import NO_PIXEL_SIZE, plan_volume, stated_scale

    held = store.read("analyze.z_range")
    depth = _depth(store)
    args = SimpleNamespace(
        z_handling="volume", z_range_index=None if held is None else range_text(plane_index(held[0]), plane_index(held[1])),
        z_step_every=stride(store), segmentation_method=store.read("analyze.seg_method"), z_volume_method="3d",
        smfish_filter_z="3d", smfish_tokens=("smfish",), z_step_um=store.read("analyze.z_step_typed"),
        pixel_size_um=store.read("analyze.pixel_size_typed"))
    record = store.read("analyze.z_record")
    plan = plan_volume(args, record, depth=depth if depth and depth > 1 else None)
    if not plan.fallbacks:
        return ""
    stated = stated_scale(args, record)
    if stated.z_step_um is None:
        return NEEDS_Z_STEP_AND_PIXEL if stated.pixel_size_um is None else NEEDS_Z_STEP
    if plan.fallbacks[0]["reason"] == NO_PIXEL_SIZE:
        return NEEDS_PIXEL_SIZE
    return UNEVEN_PLANES if str(plan.fallbacks[0]["reason"]).startswith("the kept planes are not evenly") else NEEDS_TWO_PLANES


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
    from util.z_words import plane_list

    text = plane_list(kept, words=False)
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
     *(Option(handling, label, tip=BEST_FOCUS_TIP if handling == "best_focus" else "") for handling, label in HANDLINGS),
     heading("Every plane"),
     *(Option(handling, label, tip=VOLUME_TIP) for handling, label in VOLUME_HANDLINGS)),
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



def _step_choice(three_d: str, other: str, three_d_label: str, other_label: str):
    """The options of a 3-D-or-not row: the 3-D one is greyed, with its reason, while the run could not do it."""
    def options(store) -> list[Option]:
        why = three_d_blocked(store)
        return [Option(three_d, three_d_label, enabled=not why, tip=why), Option(other, other_label)]
    return options


#: Whole volume only. Both are typed in micrometres; their placeholders (set by the card) show the recorded values.
Z_STEP = replace(row_text(
    "analyze_z_step_um", "Z step (µm)", "analyze.z_step_um", _Z, placeholder="from the acquisition record",
    visible=_whole_volume, disabled=_no_stacks, tooltip=Z_STEP_TIP), max_width=theme.Metrics.form_column_w)
PIXEL_SIZE = replace(row_text(
    "analyze_pixel_size_um", "Pixel size (µm)", "analyze.pixel_size_um", _Z, placeholder="from the acquisition record",
    visible=_whole_volume, disabled=_no_stacks, tooltip=PIXEL_SIZE_TIP), max_width=theme.Metrics.form_column_w)
#: The row binds the value as shown (``z_volume_method_shown``): ``linked`` while the run could not do the 3-D one.
VOLUME_METHOD = row_choice(
    "analyze_z_volume_method", "Volume segmentation", "analyze.z_volume_method_shown", _Z,
    _step_choice("3d", "linked", "3-D watershed", "Each plane, linked"),
    tooltip="How the cells are segmented in a whole volume: as one 3-D watershed, or plane by plane with the pieces that "
            "overlap joined into one cell.", visible=_whole_volume_and_method, disabled=_no_stacks)
SMFISH_FILTER = row_choice(
    "analyze_smfish_filter_z", "smFISH filter", "analyze.smfish_filter_z_shown", _Z,
    _step_choice("3d", "per_plane", "3-D", "Each plane"),
    tooltip="How the spot filter runs in a whole volume: over the volume with the Z step and pixel size, or on each plane "
            "alone.", visible=_whole_volume_and_smfish, disabled=_no_stacks)

SPECS: tuple[ControlSpec, ...] = (MEASURE_ON, PLANE, PLANES, STEP, Z_STEP, PIXEL_SIZE, VOLUME_METHOD, SMFISH_FILTER)
