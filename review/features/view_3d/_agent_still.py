"""``agent.volume_image``: a still of the 3-D view from an angle, for an agent.

The field is found, read and prepared as the window does it (``image_browser.*`` services, ``collect.prepare``), and the window's own
canvas draws it, unshown, in a process of its own (``_gl_still``): the worker runs on a platform without OpenGL, and a driver that
crashes takes only the process that draws. The graphics check comes first, as it does for the window, and its sentence is the
refusal. No window is opened and the view's own state is not changed, but for the check's verdict, which holds for the session.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from dataclasses import replace
from pathlib import Path

import numpy as np

from agent.protocol import Refused, VolumeImage, jsonable
from pipeline.zstack import read_plane
from review.core.lazy import lazy
from review.data.dataset_dims import dataset_scale, source_planes
from review.data.image_repository import ImageRepository
from review.data.zip_members import read_member_bytes
from ui import theme

from . import _gl_still, controller
from . import probe_compute as pc
from . import volume_compute as vc
from .collect import Prepared, prepare

_png_base64 = lazy("review.features.agent._field_picture", "png_base64")
_images = lazy("review.features.agent.field_image", "_Images")

#: How long the drawing may take, and the most voxels read for it: software drawing of 126 million took 6 s.
DRAW_S = 60.0
MAX_VOXELS = 400_000_000
_NO_STACK = ("{channel} has no Z stack for {well}, field {fov}, {hours:g} h: it was acquired on a single plane, or its raw images are "
             "not here. field_image shows it.")


def volume_image(ctx, params: VolumeImage) -> dict:
    """The picture *params* asks for and what it shows, or :class:`Refused`."""
    _check(params)
    place = _images(ctx).place(params)
    src = _stack(ctx, place)
    if params.window_low is not None:
        src = replace(src, lut=(params.window_low, params.window_high))
    verdict = _graphics(ctx)
    prepared, failure = _prepared(ctx, src, verdict.max_3d)
    um = dataset_scale(ctx)
    picture = _draw(prepared, src, vc.voxel_scale(*um, prepared.stride, params.stretch), params)
    meshes = prepared.meshes
    lines = vc.picture_lines(prepared, src, show=params.show, stretch=params.stretch, um=um, flat_failure=failure)
    return jsonable({"png": _png_base64(picture[..., :3]), "drawn": {
        "kind": "3-D view", "well": place.well, "fov": place.fov, "timepoint_h": place.hours, "channel": place.channel,
        "show": params.show, "stretch": params.stretch, "angle": {"azimuth": params.azimuth, "elevation": params.elevation},
        "window": {"low": prepared.clim[0], "high": prepared.clim[1]},
        "stage": ctx.state.review_image.image_source, "planes": int(prepared.image.shape[0]),
        "cells_drawn": len(meshes.drawn) if meshes is not None and params.show != vc.IMAGE else None,
        "size_px": [picture.shape[1], picture.shape[0]],
        "drawn_by": verdict.renderer,
        "notes": [line for line in lines if line]}})


def _check(params: VolumeImage) -> None:
    for name, limit in (("azimuth", 180), ("elevation", 90)):
        if not -limit <= getattr(params, name) <= limit:
            raise Refused(f"{name} must be from -{limit} to {limit} degrees, not {getattr(params, name):g}.")
    low, high = params.window_low, params.window_high
    if (low is None) != (high is None) or (low is not None and low >= high):
        raise Refused("Give window_low and window_high together, the lower one first, or neither.")


def _stack(ctx, place):
    """The field as the window reads it, refused where the window would show a sentence instead of a picture."""
    source = ctx.features.service("image_browser.stack_source")
    src = source(ctx, place.channel, (place.well, place.fov, place.tp)) if source is not None else None
    if src is None:
        raise Refused(_NO_STACK.format(channel=place.channel, well=place.well, fov=place.fov, hours=place.hours))
    if uneven := vc.uneven_refusal(source_planes(ctx)[0]):
        raise Refused(uneven)
    ref = src.stack_ref
    raw = read_member_bytes(zip_path=ref.zip_path, member=ref.zip_member, logger=controller._logger) if ref.zip_path else None
    voxels = ImageRepository.page_count(ref) * read_plane(raw, 0).size if raw is not None else 0
    if voxels > MAX_VOXELS:
        raise Refused(f"This stack holds {voxels:,} voxels, and drawing more than {MAX_VOXELS:,} takes longer than one request can wait. "
                      "The person can open it in the 3-D view on the Segmentation page.")
    return src


def screen_env() -> dict[str, str]:
    """The environment the check and the drawing run in. The worker is on Qt's offscreen platform, which on Windows and macOS has no
    OpenGL, so there they run on the computer's own. On Linux offscreen draws through the X display, where there is one."""
    env = dict(os.environ)
    if sys.platform in ("win32", "darwin") and env.get("QT_QPA_PLATFORM") == "offscreen":
        del env["QT_QPA_PLATFORM"]
    return env


def _graphics(ctx) -> pc.GlVerdict:
    held = ctx.state.view_3d
    if held.verdict is None or not held.verdict.ok:
        held.verdict = controller.run_probe(env=screen_env())
    if not held.verdict.ok:
        raise Refused(pc.fallback_sentence(held.verdict.sentence, inspector=controller.inspector_in_build(ctx))
                      + " For a picture here, ask field_image for a plane or a projection.")
    return held.verdict


def _prepared(ctx, src, limit: int) -> tuple[Prepared, str]:
    """``(the field ready to draw, why its flat-field could not be built)``."""
    flat, failure = ctx.features.query("image_browser.flat_plan", ctx, src)
    if flat[3]:
        raise Refused("The Segmentation page's Stage is flat-field, whose image is still being built for this field. Ask again in a "
                      "minute, or have the person choose another Stage there.")
    read = ctx.features.query("image_browser.read_stack", ctx, src, flat)
    if read is None:
        raise Refused(vc.unreadable_line("the stack did not decode"))
    stack, labels, ids = read
    if deep := vc.too_deep(stack.shape[0], limit):
        raise Refused(deep)
    included = ctx.features.query("image_browser.included_ids", ctx, src, ids) if labels is not None and ids is not None else ()
    return prepare(stack, labels, included, max_3d=limit, focused=None, lut=src.lut, volume=src.volume, um=dataset_scale(ctx)), failure


def still_argv(folder: Path) -> list[str]:
    if getattr(sys, "frozen", False):
        return [sys.executable, "--run-gl-still", str(folder)]
    return [sys.executable, str(Path(_gl_still.__file__)), str(folder)]


def _draw(prepared: Prepared, src, scale: tuple, params: VolumeImage) -> np.ndarray:
    from services.subprocess_text import TEXT_UTF8
    from util.bounded_run import run_bounded
    from util.state_dir import gui_temp_dir

    meshes = prepared.meshes
    surfaces = {} if meshes is None else {"vertices": meshes.vertices, "faces": meshes.faces, "face_label": meshes.face_label}
    with tempfile.TemporaryDirectory(prefix="allwell_still_", dir=str(gui_temp_dir())) as scratch:
        folder = Path(scratch)
        np.savez(folder / _gl_still.FIELD, image=prepared.image, clim=prepared.clim, tint=src.tint, scale=scale, show=params.show,
                 angle=(params.azimuth, params.elevation), cell_colour=theme.Colors.cell_outline, **surfaces)
        try:
            done = run_bounded(still_argv(folder), capture_output=True, timeout=DRAW_S, env=screen_env(), check=False, **TEXT_UTF8)
        except subprocess.TimeoutExpired:
            raise Refused(f"Drawing this stack took longer than {DRAW_S:g} s and was stopped. {_graphics_words(src)}") from None
        made = folder / _gl_still.PICTURE
        if done.returncode or not made.is_file():
            why = next((line for line in reversed(done.stderr.splitlines()) if line.strip()), f"exit code {done.returncode}")
            raise Refused(f"The graphics check passed, and drawing this stack then failed: {why}. {_graphics_words(src)}")
        return np.load(made)


def _graphics_words(src) -> str:
    return f"field_image shows planes and projections of {src.channel} without 3-D graphics."
