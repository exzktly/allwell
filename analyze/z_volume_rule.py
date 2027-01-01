"""Why a whole-volume 3-D option cannot run on the Analyze form as it reads: the run's own rule, asked of the typed state.

The Z stack card greys a 3-D option, and the typed state shows ``linked`` / ``per_plane`` in its place, while the run would fall
back from ``3d`` to plane linking. The answer is ``pipeline.zstack_volume.plan_volume``'s, asked with the arguments the form
would give the run, so no restatement of that rule can drift from it. It lives here, below both ``analyze.form_state`` (which
answers ``z_3d_blocked`` from it) and ``analyze.z_stack_controls`` (whose rows grey their options from it), so the typed state
imports no control module."""

from __future__ import annotations

from types import SimpleNamespace

from util.acquisition_record import dataset_z, UNEVEN_KEPT_PLANES

#: Why a 3-D option is greyed (the run would fall back to plane linking). Each is the answer to one reason of
#: ``plan_volume``'s fallback.
NEEDS_Z_STEP_AND_PIXEL = "Needs the Z step and pixel size."
NEEDS_Z_STEP = "Needs the Z step."
NEEDS_PIXEL_SIZE = "Needs the pixel size."
UNEVEN_PLANES = "The kept planes are not evenly spaced."
NEEDS_TWO_PLANES = "Needs more than one plane."


def whole_number(text) -> int | None:
    """*text* as a whole number, or ``None`` when it is not one."""
    try:
        return int(str(text).strip())
    except ValueError:
        return None


def range_text(first: int, last: int) -> str:
    """``first:last`` in indices, the form of ``--z_range_index``."""
    return f"{first}:{last}"


def stride_of(text) -> int:
    """The stride typed, ``1`` for blank or one that is not a whole number of 2 or more (a problem says so)."""
    value = whole_number(text)
    return value if value is not None and value > 1 else 1


def three_d_blocked(form) -> str:
    """Why a 3-D option cannot run on *form* (an ``AnalyzeFormState``) as it reads, in the card's words, or ``""`` when it can."""
    # heavy: would load numpy, tifffile
    from pipeline.zstack import plane_index
    # heavy: would load numpy
    from pipeline.zstack_volume import NO_PIXEL_SIZE, kept_spacing, plan_volume, stated_scale

    held = form.z_range
    depth = form.z_stacks
    args = SimpleNamespace(
        z_handling="volume", z_range_index=None if held is None else range_text(plane_index(held[0]), plane_index(held[1])),
        z_step_every=stride_of(form.z_step_every), segmentation_method=form.seg_method, z_volume_method="3d",
        smfish_filter_z="3d", smfish_tokens=("smfish",), z_step_um=form.z_step_typed, pixel_size_um=form.pixel_size_typed)
    record = form.z_record
    plan = plan_volume(args, record, depth=depth if depth and depth > 1 else None)
    if not plan.fallbacks:
        return ""
    # Kept planes with no one spacing come first: no Z step typed would help, whatever the form states.
    gap, why = kept_spacing(dataset_z(record)["kept"])
    if gap is None:
        return UNEVEN_PLANES if str(why).startswith(UNEVEN_KEPT_PLANES) else NEEDS_TWO_PLANES
    stated = stated_scale(args, record)
    if stated.z_step_um is None:
        return NEEDS_Z_STEP_AND_PIXEL if stated.pixel_size_um is None else NEEDS_Z_STEP
    reason = plan.fallbacks[0]["reason"]
    if reason == NO_PIXEL_SIZE:
        return NEEDS_PIXEL_SIZE
    return UNEVEN_PLANES if str(reason).startswith(UNEVEN_KEPT_PLANES) else NEEDS_TWO_PLANES
