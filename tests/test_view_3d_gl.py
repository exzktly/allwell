"""The GL lane: the 3-D view on a real OpenGL context (Mesa's llvmpipe under Xvfb), which the fast lane cannot reach.

The fast lane runs under Qt's offscreen platform, which offers no OpenGL context, and the test stack carries no vispy; there the
window shows its fallback page and the drawing path is driven with a recording canvas (``tests/test_view_3d_window.py``). This
lane installs ``tests/requirements-gl.txt`` (the test stack plus the app's vispy and PyOpenGL pins), starts an Xvfb, and runs each
body of ``tests/_view_3d_gl_child.py`` in a child pytest with ``QT_QPA_PLATFORM=xcb`` on that display. Each body runs in its own
process because a GL context and the window's teardown are what is under test: a crash at exit must fail a test, not end a
worker, and ``MESA_GL_VERSION_OVERRIDE`` must reach the context from the start.

Without vispy, PyOpenGL or Xvfb each test skips with the reason; ``ALLWELL_GL_REQUIRED=1`` (CI's GL job sets it) makes that a
failure, because a skip in the job that exists to run these reads as run and is not.
"""

from __future__ import annotations

import importlib.util
import os
import select
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests import _view_3d_gl_child as _child  # noqa: F401  (see below)
from tests._skip_or_fail import skip_or_fail

# The child module is imported and never called here: ``scripts/lane_needed.py`` selects this lane by following imports
# from its roster file, and the bodies that drive the app live in the child, so without this import no change to the app
# would reach the lane. Importing the module (not its functions) keeps pytest from collecting the bodies here.

#: ``scripts/test.sh``'s ``--timeout 90`` is a bound on a test, and each of these starts an Xvfb client and a child pytest: the parents
#: wait for a child for up to ``CHILD_TIMEOUT_S``, so their own bound is longer than that (a bound shorter than the child's never
#: let the child's own timeout, which names the body and its output, speak).
pytestmark = pytest.mark.timeout(300)

REPO = Path(__file__).resolve().parent.parent
CHILD = "tests/_view_3d_gl_child.py"
REQUIRED = "ALLWELL_GL_REQUIRED"
#: A body builds an app, runs the real graphics check (a process of its own) and draws on the CPU: well under this.
CHILD_TIMEOUT_S = 240


def _missing() -> str:
    for module, package in (("vispy", "vispy"), ("OpenGL", "PyOpenGL")):
        if importlib.util.find_spec(module) is None:
            return f"{package} is not installed (pip install -r tests/requirements-gl.txt)"
    if shutil.which("Xvfb") is None:
        return "Xvfb is not installed (apt-get install xvfb)"
    return ""


@pytest.fixture(scope="module")
def display():
    """An Xvfb display for the module's children, started with ``-displayfd`` (it names a free display) and stopped by pid."""
    missing = _missing()
    if missing:
        skip_or_fail(missing, REQUIRED)
    read_fd, write_fd = os.pipe()
    proc = subprocess.Popen(["Xvfb", "-displayfd", str(write_fd), "-screen", "0", "1280x1024x24", "-nolisten", "tcp"],
                            pass_fds=(write_fd,), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    os.close(write_fd)
    try:
        ready, _w, _x = select.select([read_fd], [], [], 30)
        number = os.read(read_fd, 64).decode().strip() if ready else ""
        if not number:
            pytest.fail(f"Xvfb named no display within 30 s (exit code {proc.poll()})")
        yield f":{number}"
    finally:
        os.close(read_fd)
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


def _run_child(display: str, name: str, **env_extra: str) -> None:
    """Run ``tests/_view_3d_gl_child.py::<name>`` alone on *display*; fail with its output unless it exited 0 having passed one
    test."""
    env = dict(os.environ, ALLWELL_GL_CHILD="1", QT_QPA_PLATFORM="xcb", DISPLAY=display, **env_extra)
    env.pop("WAYLAND_DISPLAY", None)
    try:
        done = subprocess.run([sys.executable, "-m", "pytest", "-p", "no:cacheprovider", "-p", "no:xdist", "-q", "-m", "",
                               "-o", "addopts=", f"{CHILD}::{name}"], cwd=REPO, env=env, capture_output=True, text=True,
                              timeout=CHILD_TIMEOUT_S)
    except subprocess.TimeoutExpired as exc:
        pytest.fail(f"{name} did not finish in {CHILD_TIMEOUT_S} s:\n{(exc.stdout or b'')[-4000:]!r}")
    tail = (done.stdout + done.stderr)[-6000:]
    assert done.returncode == 0, f"{name} exited {done.returncode}:\n{tail}"
    assert "1 passed" in done.stdout and "skipped" not in done.stdout, f"{name} did not pass exactly once:\n{tail}"


def test_the_graphics_check_passes_on_llvmpipe_with_a_3d_texture_limit(display):
    _run_child(display, "test_the_check_passes_on_a_software_renderer_with_its_own_limit")


def test_opengl_1_4_is_refused_with_the_reason_and_the_app_exits_cleanly(display):
    _run_child(display, "test_an_old_opengl_is_refused_with_the_reason_and_vispy_is_never_imported",
               MESA_GL_VERSION_OVERRIDE="1.4")


def test_the_real_builder_draws_a_frame_that_is_not_blank_in_the_app_s_ink(display):
    _run_child(display, "test_the_real_builder_draws_the_field_and_the_cells_in_the_app_s_ink")


def test_a_real_click_focuses_the_front_cell_and_recolours_it(display):
    _run_child(display, "test_a_click_on_a_cell_focuses_the_one_nearest_the_eye_and_paints_it_the_accent")


def test_a_real_click_passes_through_a_cell_that_is_not_drawn(display):
    _run_child(display, "test_a_click_passes_through_a_cell_that_is_not_drawn")


def test_a_forced_limit_shrinks_xy_on_the_real_canvas(display):
    _run_child(display, "test_a_context_limit_below_the_field_shrinks_xy_and_says_so")


def test_five_opens_and_closes_then_quitting_with_it_open_exits_0(display):
    _run_child(display, "test_opening_and_closing_five_times_and_quitting_with_the_window_open_exits_cleanly")


def test_the_real_camera_keeps_the_angle_through_a_new_read_and_resets_on_an_open(display):
    _run_child(display, "test_the_angle_survives_a_new_read_of_the_field_and_an_open_resets_it")
