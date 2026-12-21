"""The 3-D view's graphics verdict (``review/features/view_3d/probe_compute.py``) on recorded outputs, and the real check run as
a child process under the suite's offscreen platform, where no OpenGL context exists."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from review.features.view_3d import probe_compute as pc

REPO = Path(__file__).resolve().parent.parent


def _out(**report) -> str:
    base = {"created": True, "version": "", "renderer": "", "vendor": "", "max_3d_texture": 2048, "draw": "ok",
            "missing": "", "vispy": "0.17.0", "PyOpenGL": "4.0.0"}
    base.update(report)
    return pc.MARK + json.dumps(base) + "\n"


def test_mesa_llvmpipe_passes_and_is_software():
    v = pc.parse_probe(0, _out(version="4.5 (Compatibility Profile) Mesa 25.2.8", renderer="llvmpipe (LLVM 20.1.2)"), "", False)
    assert v.ok and v.reason == pc.OK and v.software
    assert v.max_3d == 2048 and v.sentence == ""


def test_a_mac_metal_2_1_context_passes_and_is_not_software():
    v = pc.parse_probe(0, _out(version="2.1 Metal - 76.3", renderer="Apple M1"), "", False)
    assert v.ok and not v.software


def test_version_2_0_is_too_old():
    v = pc.parse_probe(0, _out(version="2.0 Mesa", renderer="r300"), "", False)
    assert not v.ok and v.reason == pc.TOO_OLD


def test_version_1_4_is_too_old_naming_version_and_renderer():
    v = pc.parse_probe(0, _out(version="1.4 Mesa 25.2.8", renderer="llvmpipe", max_3d_texture=None, draw="not tried"), "", False)
    assert v.reason == pc.TOO_OLD
    assert v.sentence == "it provides OpenGL 1.4 Mesa 25.2.8 (llvmpipe), and 3-D view needs 2.1 or newer"


def test_opengl_es_is_refused_as_es_not_read_as_its_number():
    # A regex taking the first "\d+\.\d+" anywhere reads 3.2 here and passes.
    v = pc.parse_probe(0, _out(version="OpenGL ES 3.2 Mesa 25.2.8", renderer="Mali"), "", False)
    assert not v.ok and v.reason == pc.GLES
    assert v.sentence == "it provides OpenGL ES 3.2 Mesa 25.2.8, and 3-D view needs desktop OpenGL"


def test_version_10_1_is_newer_than_2_1():
    # As strings "10.1" < "2.1"; as a float 10.1 > 2.1 but 2.10 would read as 2.1. Integers per part.
    assert pc.parse_probe(0, _out(version="10.1 Future", renderer="x"), "", False).ok
    assert pc.gl_version("2.10 x") == (2, 10) and pc.gl_version("2.10 x") > pc.MIN_GL


def test_no_context():
    v = pc.parse_probe(0, _out(created=False, draw="not tried", max_3d_texture=None), "", False)
    assert v.reason == pc.NO_CONTEXT and v.sentence == "no OpenGL context could be created"


def test_a_crash_with_no_marked_line_names_the_signal_or_exit_code():
    assert pc.parse_probe(-11, "", "Segmentation fault", False).sentence == "the graphics check stopped (signal 11)"
    assert pc.parse_probe(5, "partial", "", False).sentence == "the graphics check stopped (exit code 5)"
    assert pc.parse_probe(5, "partial", "", False).reason == pc.CRASHED


def test_a_timeout():
    v = pc.parse_probe(None, "", "", True)
    assert v.reason == pc.TIMED_OUT and v.sentence == "the graphics check did not answer in 20 s"


def test_qt_warnings_around_the_marked_line_are_ignored():
    stdout = "qt.qpa.xcb: could not connect\nWARNING: could not determine DPI\n" + _out(
        version="4.6 NVIDIA", renderer="GeForce") + "QOpenGLWidget: something\n"
    v = pc.parse_probe(0, stdout, "lots of stderr", False)
    assert v.ok and v.renderer == "GeForce"


def test_a_failed_drawing_is_refused_with_its_error():
    v = pc.parse_probe(0, _out(version="4.5", renderer="x", draw="IndexError: list index out of range"), "", False)
    assert v.reason == pc.DRAW_FAILED
    assert v.sentence == "the test drawing failed: IndexError: list index out of range"


def test_a_missing_texture_limit_is_refused():
    v = pc.parse_probe(0, _out(version="4.5", renderer="x", max_3d_texture=None), "", False)
    assert v.reason == pc.NO_LIMIT and v.sentence == "it did not report its 3-D texture limit"


def test_missing_packages():
    v = pc.parse_probe(0, _out(version="4.5", renderer="x", max_3d_texture=None, draw="not tried",
                               missing="PyOpenGL (No module named 'OpenGL')"), "", False)
    assert v.reason == pc.NO_PACKAGES and v.sentence == "this build does not include the 3-D drawing packages"


def test_the_fallback_sentence_names_the_inspector_only_when_the_build_has_it():
    base = ("3-D view is not available on this computer: no OpenGL context could be created. Side views on the Segmentation "
            "page show this field in depth without it.")
    assert pc.fallback_sentence("no OpenGL context could be created") == base
    assert pc.fallback_sentence("no OpenGL context could be created", inspector=True) == base + " So does the cell inspector."


def test_the_details_carry_the_report_and_the_stderr_tail():
    v = pc.parse_probe(0, _out(created=False), "line1\nboom", False)
    details = json.loads(v.details)
    assert details["report"]["created"] is False
    assert details["stderr_tail"].endswith("boom")


def test_the_real_check_under_the_offscreen_platform_finds_no_context_and_never_draws():
    """The suite's QPA is offscreen, where ``QOpenGLContext.create()`` fails. A check that imported vispy before asking for a
    context would end in vispy's ``IndexError`` (a failed drawing) or a crash; this one says *no context*, exactly."""
    from review.features.view_3d.controller import probe_argv

    env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    done = subprocess.run(probe_argv(), capture_output=True, text=True, timeout=60, env=env, cwd=REPO, check=False)
    v = pc.parse_probe(done.returncode, done.stdout, done.stderr, False)
    assert done.returncode == 0, done.stderr
    assert v.reason == pc.NO_CONTEXT, v.details
    assert v.report["draw"] == "not tried"


def test_the_frozen_app_runs_the_check_through_the_launcher_sentinel(monkeypatch):
    from review.features.view_3d.controller import probe_argv

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert probe_argv() == [sys.executable, "--run-gl-probe"]
    src = (REPO / "all_well_launcher.py").read_text(encoding="utf-8")
    assert '"--run-gl-probe"' in src, "the launcher dispatches the sentinel the frozen app's check runs by"
    branch = src.split('"--run-gl-probe"', 1)[1].split("if len(sys.argv)", 1)[0]
    assert "ensure_std_streams" in branch and "view_3d._gl_probe import main" in branch


def test_source_runs_the_check_by_path(monkeypatch):
    from review.features.view_3d.controller import probe_argv

    monkeypatch.setattr(sys, "frozen", False, raising=False)
    argv = probe_argv()
    assert argv[0] == sys.executable and Path(argv[1]).name == "_gl_probe.py" and Path(argv[1]).is_file()


def test_a_check_that_hangs_is_timed_out(monkeypatch):
    from review.features.view_3d import controller

    monkeypatch.setattr(controller, "probe_argv", lambda: [sys.executable, "-c", "import time; time.sleep(30)"])
    v = controller.run_probe(timeout_s=0.5)
    assert v.reason == pc.TIMED_OUT


@pytest.mark.parametrize("code", ["import os; os.kill(os.getpid(), 11)", "import sys; sys.exit(3)"])
def test_a_check_that_dies_is_read_as_crashed(monkeypatch, code):
    from review.features.view_3d import controller

    monkeypatch.setattr(controller, "probe_argv", lambda: [sys.executable, "-c", code])
    v = controller.run_probe(timeout_s=20)
    assert v.reason == pc.CRASHED
    assert v.sentence in ("the graphics check stopped (signal 11)", "the graphics check stopped (exit code 3)")
