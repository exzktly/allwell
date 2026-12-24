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

from analyze.form_controls import row_choice, row_text
from analyze.z_volume_rule import range_text, stride_of, whole_number
from analyze.z_volume_rule import three_d_blocked as rule_blocked
from pipeline.zstack import EVERY_PLANE, REDUCTIONS, plane_index, plane_number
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
#: The card's run options on an input with no stacks.
NO_Z_OPTIONS = {"z_handling": None, "z_plane_index": None, "z_range_index": None, "z_step_every": None}

#: The most planes either bound of the *Planes* range takes; the section narrows it to the stack's depth.
MAX_PLANES = 9999

NO_STACKS = "This input has no Z stacks."
PROJECTED = "This dataset was projected when it was converted."

BEST_FOCUS_TIP = ("For each field and timepoint, the sharpest plane of the segmentation channel. Fields and frames "
                  "may sit at different depths.")
STEP_TIP = "Measure every 2nd, 3rd… plane of the range. Applies to every choice of Measure on."
VOLUME_TIP = ("Segments and measures each cell as one 3-D object. The classical segmenter, the seeded watershed and "
              "Cellpose can do it in 3-D; StarDist segments each plane and joins the pieces that overlap.")
Z_STEP_TIP = ("The distance between adjacent planes of the stored images, in micrometres. Blank uses the one the "
              "acquisition record holds. A step typed here is used only when the record states none.")
PIXEL_SIZE_TIP = ("The width of one pixel of the stored images, in micrometres. Blank uses the one the acquisition "
                  "record holds.")
Z_STEP_BAD = "Z step must be a number of micrometres greater than zero, or blank."
PIXEL_SIZE_BAD = "Pixel size must be a number of micrometres greater than zero, or blank."

_Z = k.card("Z stack")

#: What the volume-segmentation row's two values read for a Cellpose method (the classical segmenter's and the seeded watershed's
#: are "3-D watershed" and "Each plane, linked"): its own 3-D mode, and each plane segmented with the masks stitched.
CELLPOSE_VOLUME_WORDS = ("Native 3-D", "Each plane, stitched")


def _depth(store) -> int | None:
    """The depth of the plate's stacks the input scan found: ``1`` for none, ``None`` before it has answered."""
    return store.read("analyze.z_stacks")


def stride(store) -> int:
    """The stride typed, ``1`` for blank or one that is not a whole number of 2 or more (a problem says so)."""
    return stride_of(store.read("analyze.z_step_every"))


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
    """Whether the engine in use takes a choice of volume method: the classical segmenter, the seeded watershed and Cellpose
    (StarDist is always plane-linked)."""
    from pipeline.zstack_volume import BUILT_3D

    return store.read("analyze.seg_method") in BUILT_3D


def _whole_volume_and_method(store) -> bool:
    return _whole_volume(store) and _volume_method_applies(store)


def _whole_volume_and_smfish(store) -> bool:
    return _whole_volume(store) and bool(store.read("analyze.has_smfish"))


def three_d_blocked(store) -> str:
    """Why a 3-D option cannot run on the form as it reads, in the card's words, or ``""`` when it can (the run's own rule,
    ``analyze.z_volume_rule.three_d_blocked``, asked of the form's typed state)."""
    return rule_blocked(store.form)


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



def _step_choice(three_d: str, other: str, three_d_label: str, other_label: str,
                 cellpose_labels: tuple[str, str] | None = None):
    """The options of a 3-D-or-not row: the 3-D one is greyed, with its reason, while the run could not do it. A Cellpose
    method's own words (*cellpose_labels*, the 3-D label then the other's) replace the two given when one is the engine."""
    from util.settings_digest import CELLPOSE_METHODS

    def options(store) -> list[Option]:
        why = three_d_blocked(store)
        labels = cellpose_labels if cellpose_labels and store.read("analyze.seg_method") in CELLPOSE_METHODS else (
            three_d_label, other_label)
        return [Option(three_d, labels[0], enabled=not why, tip=why), Option(other, labels[1])]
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
    _step_choice("3d", "linked", "3-D watershed", "Each plane, linked", cellpose_labels=CELLPOSE_VOLUME_WORDS),
    tooltip="How the cells are segmented in a whole volume: as one 3-D watershed, or plane by plane with the pieces that "
            "overlap joined into one cell. Cellpose does it in its own 3-D mode, which is much slower, or on each plane "
            "with the masks stitched.", visible=_whole_volume_and_method, disabled=_no_stacks)
SMFISH_FILTER = row_choice(
    "analyze_smfish_filter_z", "smFISH filter", "analyze.smfish_filter_z_shown", _Z,
    _step_choice("3d", "per_plane", "3-D", "Each plane"),
    tooltip="How the spot filter runs in a whole volume: over the volume with the Z step and pixel size, or on each plane "
            "alone.", visible=_whole_volume_and_smfish, disabled=_no_stacks)

SPECS: tuple[ControlSpec, ...] = (MEASURE_ON, PLANE, PLANES, STEP, Z_STEP, PIXEL_SIZE, VOLUME_METHOD, SMFISH_FILTER)


def scan_facts(probe) -> dict:
    """What the scan of an input (*probe*) says of its stacks, by the form state's field."""
    depth = int(probe.planes) if probe.has_stacks else 1
    subset = bool(depth > 1 and probe.planes_subset)
    kept = (tuple(plane_number(i) for i in probe.planes_kept)
            if subset and probe.planes_kept and len(probe.planes_kept) == depth else None)
    return {"z_stacks": depth, "z_projected": probe.z_import == "max_projection" and not probe.has_stacks, "z_kept": kept,
            "z_acquired": probe.acquired_planes if subset else None, "z_kept_unknown": subset and kept is None,
            "z_record": probe.record if probe.has_stacks else None}


def option_values(store, depth: int | None) -> dict:
    """The card's run options for stacks of *depth* planes (``1``: none, ``None``: the scan has not answered), as
    ``ZStackSection._z_option_values`` describes them."""
    state = store.form
    if depth == 1 or (depth is None and not z_setting_non_default(store)):
        return dict(NO_Z_OPTIONS)
    out = dict(NO_Z_OPTIONS, z_handling=state.z_handling)
    if state.z_handling == "plane":
        number = whole_number(state.z_plane)
        if (number is not None and number >= 1 and not state.z_kept_unknown
                and (depth is None or (number in state.z_kept if state.z_kept else number <= depth))):
            out["z_plane_index"] = plane_index(number)
        return out
    held = state.z_range
    whole = (state.z_kept[0], state.z_kept[-1]) if state.z_kept else (1, depth if depth is not None else (state.z_stacks or 1))
    if held is not None and tuple(held) != whole:
        out["z_range_index"] = range_text(plane_index(held[0]), plane_index(held[1]))
    step = stride(store)
    if step > 1:
        out["z_step_every"] = step
    if state.z_handling == "volume":
        out.update(_volume_option_values(store))
    return out


def _volume_option_values(store) -> dict:
    """A whole-volume run's own options, each the value that will run (the 3-D ones read ``linked`` / ``per_plane`` with no
    Z step, as the pipeline would resolve them), each only where its engine or channel makes the choice meaningful."""
    state = store.form
    out: dict = {}
    if _volume_method_applies(store):
        out["z_volume_method"] = state.z_volume_method_shown
    if state.has_smfish:
        out["smfish_filter_z"] = state.smfish_filter_z_shown
    for key, typed in (("z_step_um", state.z_step_typed), ("pixel_size_um", state.pixel_size_typed)):
        if typed is not None:
            out[key] = typed
    return out
