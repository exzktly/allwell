"""The 3-D view's controller: open the window on the Segmentation page's field, run the graphics check once a session, read and
prepare the field off the GUI thread, and keep the window's selected cell the app's focused cell.

The order of an open, each step on the GUI thread unless named:

1. ``open_view`` takes the field the Segmentation page shows (``image_browser.stack_source``) and opens or re-targets the one
   window, which shows *Checking* until the verdict is known.
2. The graphics check runs once a session, in a child process started from a worker thread (``run_probe``); its verdict is kept on
   ``View3dState``. A failing verdict shows the fallback page and nothing below happens: vispy is never imported.
3. A passing verdict builds the canvas (the first import of vispy in the app's process), then the stack and label volume are
   read on a worker (``image_browser.read_stack``), the included cells are decided here, and the shrinking and surfaces are built
   on a worker again (``collect.prepare``) before the canvas uploads them.

A result for a field that is no longer the window's target is dropped, as the track viewer drops a stale frame.
"""

from __future__ import annotations

import logging
import os
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import shiboken6

from core import phone_layout, worker_bridge
from core.safe import swallow
from review.core.cell_focus import focus_cell
from review.domain.channel_roles import image_channels
from review.features.view_3d import probe_compute as pc
from review.features.view_3d import volume_compute as vc
from review.features.view_3d.collect import Prepared, prepare
from review.features.view_3d.window_view import View3dWindow
from services.subprocess_text import TEXT_UTF8
from util import bounded_run

_logger = logging.getLogger("review")


def probe_argv() -> list[str]:
    """The command that runs the graphics check: the script by path from source, the frozen binary with ``--run-gl-probe``
    (``all_well_launcher``) in a bundle, where ``sys.executable`` is the app and not an interpreter."""
    if getattr(sys, "frozen", False):
        return [sys.executable, "--run-gl-probe"]
    return [sys.executable, str(Path(__file__).with_name("_gl_probe.py"))]


def run_probe(timeout_s: float = pc.TIMEOUT_S, env: dict[str, str] | None = None) -> pc.GlVerdict:
    """Worker thread: run the graphics check in a child process with *env*, else this process's environment (so ``QT_QPA_PLATFORM``,
    ``DISPLAY`` and any ``MESA_*`` setting apply to it too) and read its verdict."""
    try:
        # UTF-8, not the locale (a renderer's name is not always ASCII, and Windows decodes cp1252), and bounded: on Windows a
        # plain ``subprocess.run`` can wait past its timeout for pipes a grandchild holds (``util.bounded_run``).
        done = bounded_run.run_bounded(probe_argv(), capture_output=True, timeout=timeout_s, env=env or dict(os.environ), check=False,
                           **TEXT_UTF8)
    except subprocess.TimeoutExpired as exc:
        out = exc.stdout.decode(errors="replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
        err = exc.stderr.decode(errors="replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
        return pc.parse_probe(None, out, err, True)
    except OSError as exc:
        return pc.parse_probe(None, "", f"{type(exc).__name__}: {exc}", False)
    return pc.parse_probe(done.returncode, done.stdout, done.stderr, False)


def _state(ctx):
    return ctx.state.view_3d


def inspector_in_build(ctx) -> bool:
    """Whether this build has the cell inspector (R30), which the fallback and phone sentences then name."""
    return ctx.features.get("Cell Inspector") is not None


def can_open(ctx) -> bool:
    """Whether an entry control may open the window: never in phone layout (the 3-D view is desk-only)."""
    return not phone_layout.is_on()


def channels(ctx) -> list[str]:
    """The image channels the *Channel* combo offers: the quantified ones, then the nuclear stain, the list the track viewer and
    Scatter's cell viewer offer (``review.domain.channel_roles.image_channels``)."""
    return image_channels(ctx.state.channel.fluor_channels, ctx.state.dataset.pipeline_info)


def open_view(ctx, channel: str | None = None) -> bool:
    """The ``view_3d.open`` service: open (or re-target) the window on the field the Segmentation page shows, in the page's image
    channel or in *channel* (the track viewer passes its film's). A *channel* with no stack in the field opens the page's channel
    instead and the window says so. ``False`` when there is no such field, or in phone layout."""
    if not can_open(ctx):
        return False
    source = ctx.features.service("image_browser.stack_source")
    src = source(ctx, channel) if source is not None else None
    note = ""
    if src is None and channel and source is not None:
        src = source(ctx, None)
        note = vc.channel_fallback_line(str(channel), src.channel) if src is not None else ""
    if src is None:
        return False
    st = _state(ctx)
    win = st.window
    if win is None:
        win = View3dWindow(ctx.window, ctx, on_check=check, on_pick=picked, on_channel=set_channel,
                           on_stage=restage, passing=bool(getattr(st.verdict, "ok", False)))
        st.window = win
        win.destroyed.connect(lambda *_a, closed=win: _forget(ctx, closed))
    win.set_channels(channels(ctx), src.channel)
    win.forget_view()                              # opening a field resets the view
    win.target(src)
    win.channel_note = note
    win.show()
    win.raise_()
    win.activateWindow()
    if st.verdict is None:
        check(ctx)
    else:
        _apply_verdict(ctx)
    return True


def set_channel(ctx, channel: str) -> None:
    """The *Channel* combo changed: re-target the window on the same field (its own ``(well, fov, tp)``, not the one the
    Segmentation page shows now) in *channel* and read it again."""
    st = _state(ctx)
    win = st.window
    if win is None or win.frame is None:
        return
    source = ctx.features.service("image_browser.stack_source")
    here = win.frame                                   # the window's own field, wherever the Segmentation page has moved since
    src = source(ctx, channel, here) if source is not None else None
    if src is None:
        # No target: whatever is still under way for the old channel (a read, a flat-field build, the graphics check) finds
        # the window's target gone and draws nothing over this line.
        win.drop_target(channel)
        win.show_message(vc.no_channel_line(channel))
        return
    win.target(src)
    if st.verdict is not None and st.verdict.ok:
        load(ctx)


def restage(ctx) -> None:
    """The Segmentation page's Stage changed while the window is open: read the window's field again, in its own channel, so
    the picture and its raw-planes and flat-field lines follow the Stage (the cell inspector card does the same). The note that
    the film's channel has no stack here stays."""
    win = _state(ctx).window
    if win is None or win.frame is None:
        return
    note = win.channel_note
    set_channel(ctx, win.channel)
    win.channel_note = note


def _forget(ctx, closed) -> None:
    """A window was deleted: forget it, unless another window has been opened since (its deletion is deferred, so it can land
    after the next open)."""
    with swallow("3-D view: forgetting the closed window failed"):
        st = _state(ctx)
        if st.window is closed:
            st.window = None


def _run(st, fn, done) -> None:
    """Run *fn* off the GUI thread and call *done* with its outcome there. The bridge is held until it delivers (a bridge nobody
    holds never does) and forgotten when it has, so ``View3dState.bridges`` holds only the jobs under way."""
    mine: list = []

    def delivered(result=None) -> None:
        if mine and mine[0] in st.bridges:
            st.bridges.remove(mine[0])
        done(result)

    bridge = worker_bridge.run_off_thread(fn, on_done=delivered, on_failed=delivered)
    mine.append(bridge)
    st.bridges.append(bridge)


def check(ctx) -> None:
    """Run the graphics check (again): the window shows *Checking* until the verdict lands."""
    st = _state(ctx)
    if st.checking:
        return
    st.checking = True
    if st.window is not None:
        st.window.show_checking()

    def landed(verdict=None) -> None:
        st.checking = False
        if not isinstance(verdict, pc.GlVerdict):
            verdict = pc.parse_probe(None, "", str(verdict or "the check could not be started"), False)
        st.verdict = verdict
        _logger.info("3-D view: graphics check: %s (%s, %s)", verdict.reason, verdict.version, verdict.renderer)
        _apply_verdict(ctx)

    _run(st, run_probe, landed)


def _apply_verdict(ctx) -> None:
    st = _state(ctx)
    win = st.window
    if win is None or st.verdict is None:
        return
    if not st.verdict.ok:
        win.show_fallback(st.verdict, pc.fallback_sentence(st.verdict.sentence, inspector=inspector_in_build(ctx)))
        return
    win.show_canvas(st.verdict)
    load(ctx)


def max_3d(ctx) -> int:
    st = _state(ctx)
    return int(st.max_3d_override or st.verdict.max_3d)


def load(ctx) -> None:
    """Read and prepare the window's target field (steps 3 of the module docstring)."""
    # heavy: would load tifffile
    from review.data.dataset_dims import source_planes

    st = _state(ctx)
    win = st.window
    src = win.src if win is not None else None
    if src is None:
        return
    refusal = vc.uneven_refusal(source_planes(ctx)[0])
    if refusal:
        win.show_message(refusal)
        return
    read = ctx.features.service("image_browser.read_stack")
    if read is None:
        return
    win.flat_failure = ""
    win.show_message(vc.READING)
    _when_flat_is_ready(ctx, win, src, read)


def _when_flat_is_ready(ctx, win, src, read) -> None:
    """Start the read once the flat-field the Stage divides out is built (at once off the flat-field Stage), so the 3-D view draws
    the pixels the XY image shows. While it is being built (once per field, shared with the page's own preview) the window waits
    as the waiter ``("view_3d", id(win))``: the build calls it back when it lands, including after a dataset swap, and it asks
    again (``collect.flatfield_field_async``). A build that fails is said (``win.flat_failure``) and the planes are drawn as read."""
    if not shiboken6.isValid(win) or win.src is not src:
        return                                          # another field is the target now
    plan = ctx.features.service("image_browser.flat_plan")
    flat, failure = (plan(ctx, src, lambda: _when_flat_is_ready(ctx, win, src, read), ("view_3d", id(win)))
                     if plan is not None else (vc.NO_FLAT, ""))
    if flat[3]:
        win.show_message(vc.FLAT_BUILDING)
        return
    win.flat_failure = failure
    win.show_message(vc.READING)
    _read(ctx, win, src, read, flat)


def _read(ctx, win, src, read, flat) -> None:
    st = _state(ctx)

    def read_landed(result=None) -> None:
        if win.src is not src:
            return                                      # another field is the target now
        if not isinstance(result, tuple):
            win.show_message(vc.unreadable_line(str(result or "the stack did not decode")))
            return
        stack, labels, ids = result
        deep = vc.too_deep(stack.shape[0], max_3d(ctx))
        if deep:
            win.show_message(deep)
            return
        included = ()
        if labels is not None and ids is not None:
            include = ctx.features.service("image_browser.included_ids")
            included = include(ctx, src, ids) if include is not None else tuple(int(i) for i in ids if int(i) > 0)
        limit = max_3d(ctx)
        # heavy: would load tifffile
        from review.data.dataset_dims import dataset_scale

        focused = win.focused_here()                    # the cell focused now, not when the read started
        um = dataset_scale(ctx)

        def build():
            return prepare(stack, labels, included, max_3d=limit, focused=focused, lut=src.lut, volume=src.volume, um=um)

        _run(st, build, lambda result=None: prepared_landed(result, included, focused, um))

    def prepared_landed(result, included, centred_on, um) -> None:
        if win.src is not src:
            return
        if not isinstance(result, Prepared):
            win.show_message(vc.unreadable_line(str(result or "the field could not be prepared")))
            return
        now = win.focused_here()
        meshes = result.meshes
        if now == centred_on or meshes is None or not meshes.left_out:
            win.show_prepared(result)                   # the order only decides which cells the face budget leaves out
            return

        # the surfaces only, from the shrunk labels: the image is as it was, and the order measures distance in micrometres
        # as the first build's did (``order_spacing``), not in voxels
        spacing = vc.order_spacing(um[0], um[1], result.stride)

        def rebuild():
            return replace(result, meshes=vc.build_meshes(result.labels, included, focused=now, budget=meshes.budget,
                                                          spacing=spacing))

        _run(st, rebuild, lambda again=None: prepared_landed(again, included, now, um))

    _run(st, lambda: read(ctx, src, flat), read_landed)


def picked(ctx, nid: int | None) -> None:
    """A click in the window landed on cell *nid*: it becomes the app's focused cell (``None``: nothing is changed)."""
    win = _state(ctx).window
    if nid is None or win is None or win.src is None:
        return
    focus_cell(ctx, win.src.well, win.src.fov, win.src.tp, nid)


def on_dataset_loaded(ctx) -> None:
    """Another dataset was loaded while the window is open: its field and everything read from it belong to the dataset that was
    open, so the window lets them go and says so (:data:`~volume_compute.DATASET_CHANGED`). No read starts with the old target: a
    read, a prepare or a flat-field waiter still under way for it finds the window's target gone and does nothing."""
    win = _state(ctx).window
    if win is None or not shiboken6.isValid(win):
        return
    win.drop_dataset(channels(ctx))
    win.show_message(vc.DATASET_CHANGED)


def phone_note(ctx) -> str:
    """The ``view_3d.phone_note`` service: S-P1, naming the cell inspector only in a build that has it."""
    return vc.phone_note(inspector_in_build(ctx))
