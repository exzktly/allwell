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
from pathlib import Path

from core.safe import swallow
from review.features.view_3d import probe_compute as pc
from review.features.view_3d import volume_compute as vc

_logger = logging.getLogger("review")


def probe_argv() -> list[str]:
    """The command that runs the graphics check: the script by path from source, the frozen binary with ``--run-gl-probe``
    (``all_well_launcher``) in a bundle, where ``sys.executable`` is the app and not an interpreter."""
    if getattr(sys, "frozen", False):
        return [sys.executable, "--run-gl-probe"]
    return [sys.executable, str(Path(__file__).with_name("_gl_probe.py"))]


def run_probe(timeout_s: float = pc.TIMEOUT_S) -> pc.GlVerdict:
    """Worker thread: run the graphics check in a child process with this process's environment (so ``QT_QPA_PLATFORM``,
    ``DISPLAY`` and any ``MESA_*`` setting apply to it too) and read its verdict."""
    try:
        done = subprocess.run(probe_argv(), capture_output=True, text=True, timeout=timeout_s, env=dict(os.environ),
                              check=False)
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
    from core import phone_layout

    return not phone_layout.is_on()


def open_view(ctx) -> bool:
    """The ``view_3d.open`` service: open (or re-target) the window on the field the Segmentation page shows. ``False`` when
    there is no such field, or in phone layout."""
    if not can_open(ctx):
        return False
    source = ctx.features.service("image_browser.stack_source")
    src = source(ctx) if source is not None else None
    if src is None:
        return False
    from review.features.view_3d.window_view import View3dWindow

    st = _state(ctx)
    win = st.window
    if win is None:
        win = View3dWindow(ctx.window, ctx, passing=bool(getattr(st.verdict, "ok", False)))
        st.window = win
        win.destroyed.connect(lambda *_a, closed=win: _forget(ctx, closed))
    win.target(src)
    win.show()
    win.raise_()
    win.activateWindow()
    if st.verdict is None:
        check(ctx)
    else:
        _apply_verdict(ctx)
    return True


def _forget(ctx, closed) -> None:
    """A window was deleted: forget it, unless another window has been opened since (its deletion is deferred, so it can land
    after the next open)."""
    with swallow("3-D view: forgetting the closed window failed"):
        st = _state(ctx)
        if st.window is closed:
            st.window = None


def check(ctx) -> None:
    """Run the graphics check (again): the window shows *Checking* until the verdict lands."""
    from core.worker_bridge import run_off_thread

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

    st.bridges.append(run_off_thread(run_probe, on_done=landed, on_failed=landed))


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
    from core.worker_bridge import run_off_thread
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
    win.show_message(vc.READING)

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
        from review.features.view_3d.collect import prepare

        def build():
            return prepare(stack, labels, included, max_3d=limit, focused=src.focused, lut=src.lut)

        st.bridges.append(run_off_thread(build, on_done=prepared_landed, on_failed=prepared_landed))

    def prepared_landed(result=None) -> None:
        if win.src is not src:
            return
        from review.features.view_3d.collect import Prepared

        if not isinstance(result, Prepared):
            win.show_message(vc.unreadable_line(str(result or "the field could not be prepared")))
            return
        win.show_prepared(result)

    st.bridges.append(run_off_thread(lambda: read(ctx, src), on_done=read_landed, on_failed=read_landed))


def picked(ctx, nid: int | None) -> None:
    """A click in the window landed on cell *nid*: it becomes the app's focused cell (``None``: nothing is changed)."""
    from review.core.cell_focus import focus_cell

    win = _state(ctx).window
    if nid is None or win is None or win.src is None:
        return
    focus_cell(ctx, win.src.well, win.src.fov, win.src.tp, nid)


def phone_note(ctx) -> str:
    """The ``view_3d.phone_note`` service: S-P1, naming the cell inspector only in a build that has it."""
    return vc.phone_note(inspector_in_build(ctx))
