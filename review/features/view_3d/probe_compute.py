"""The verdict on this computer's graphics, read from what the GL check (``_gl_probe.py``, run in a process of its own) printed.

Why a separate process: below OpenGL 2.1 vispy's first draw ends the process with a segmentation fault (measured with
``MESA_GL_VERSION_OVERRIDE=1.4``), and with no context at all (Qt's offscreen platform) it raises an ``IndexError`` deep in
``vispy/gloo/glir.py``. A native crash would take All-Well's window with it, so the app's own process never imports vispy or
PyOpenGL until a child process has drawn with them and said so. This module only reads the child's output: no Qt, no GL.

The child prints one line, ``ALLWELL_GL_PROBE {json}``, among whatever Qt writes to the same streams; :func:`parse_probe` finds
that line and turns it, the exit code and whether it timed out into a :class:`GlVerdict` with one reason and one sentence.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

MARK = "ALLWELL_GL_PROBE "

#: The oldest OpenGL the window draws with: vispy's shaders are GLSL 1.20 and ``glTexImage3D`` is in 2.1.
MIN_GL = (2, 1)

#: How long the check may take before it is given up on (a driver that hangs on context creation).
TIMEOUT_S = 20

#: Renderers that draw on the CPU: the window opens on them and says turning may be slow.
SOFTWARE_RENDERERS = ("llvmpipe", "softpipe", "apple software renderer", "microsoft basic render", "swiftshader",
                      "gdi generic")

# The reasons, each one sentence's worth (S-F2 … S-F9), finished by :func:`fallback_sentence`.
OK = "ok"
NO_CONTEXT = "no_context"
TOO_OLD = "too_old"
GLES = "gles"
NO_LIMIT = "no_limit"
DRAW_FAILED = "draw_failed"
NO_PACKAGES = "no_packages"
CRASHED = "crashed"
TIMED_OUT = "timed_out"


@dataclass(frozen=True)
class GlVerdict:
    """What the check found. ``ok`` only when a context was made, it is desktop OpenGL 2.1 or newer, it reported its 3-D texture
    limit and a test drawing of every visual the window uses succeeded. ``reason`` is one of the module's reason names and
    ``sentence`` the words for it (``""`` when ``ok``). ``details`` is what *Copy details* copies."""

    ok: bool
    reason: str
    sentence: str
    version: str = ""
    renderer: str = ""
    max_3d: int | None = None
    software: bool = False
    details: str = ""
    report: dict = field(default_factory=dict)


def gl_version(text: str) -> tuple[int, int] | None:
    """``(major, minor)`` from the start of a ``GL_VERSION`` string (``4.5 (Compatibility Profile) Mesa 25.2.8`` → ``(4, 5)``,
    ``2.1 Metal - 76.3`` → ``(2, 1)``), compared as integers so 10.1 is newer than 2.1. ``None`` for anything else, including an
    ``OpenGL ES …`` string (whose number is not at the start)."""
    m = re.match(r"\s*(\d+)\.(\d+)", text or "")
    return (int(m.group(1)), int(m.group(2))) if m else None


def is_gles(text: str) -> bool:
    return bool(re.match(r"\s*OpenGL\s+ES\b", text or "", re.IGNORECASE))


def is_software(renderer: str) -> bool:
    low = (renderer or "").lower()
    return any(name in low for name in SOFTWARE_RENDERERS)


def find_report(stdout: str) -> dict | None:
    """The JSON of the marked line in *stdout*, ``None`` when there is none or it does not parse. Qt writes its own warnings to
    the same streams, so the whole output is never parsed."""
    for line in reversed((stdout or "").splitlines()):
        at = line.find(MARK)
        if at < 0:
            continue
        try:
            report = json.loads(line[at + len(MARK):])
        except ValueError:
            return None
        return report if isinstance(report, dict) else None
    return None


def _reason_words(reason: str, *, version: str = "", renderer: str = "", error: str = "", code: int | None = None) -> str:
    if reason == NO_CONTEXT:
        return "no OpenGL context could be created"
    if reason == TOO_OLD:
        return f"it provides OpenGL {version} ({renderer}), and 3-D view needs 2.1 or newer"
    if reason == GLES:
        es = re.sub(r"(?i)^\s*OpenGL\s+ES\s*", "", version).strip() or version
        return f"it provides OpenGL ES {es}, and 3-D view needs desktop OpenGL"
    if reason == NO_LIMIT:
        return "it did not report its 3-D texture limit"
    if reason == DRAW_FAILED:
        return f"the test drawing failed: {error}"
    if reason == NO_PACKAGES:
        return "this build does not include the 3-D drawing packages"
    if reason == CRASHED:
        if code is not None and code < 0:
            return f"the graphics check stopped (signal {-code})"
        return f"the graphics check stopped (exit code {code})"
    if reason == TIMED_OUT:
        return f"the graphics check did not answer in {TIMEOUT_S} s"
    return reason


def fallback_sentence(reason_words: str, *, inspector: bool = False) -> str:
    """S-F1: why there is no 3-D view, and what in this build shows the field in depth without it. The Segmentation page's side
    views are in every build (the page cannot be removed); the cell inspector is named only in a build that has it."""
    tail = " So does the cell inspector." if inspector else ""
    return (f"3-D view is not available on this computer: {reason_words}. "
            f"Side views on the Segmentation page show this field in depth without it.{tail}")


def parse_probe(returncode: int | None, stdout: str, stderr: str, timed_out: bool) -> GlVerdict:
    """The verdict on one run of the check (see the module docstring). The first failure in the order the check works decides
    the reason: timed out, no report (crashed), no context, ES, too old, packages missing, no texture limit, the drawing."""
    tail = "\n".join((stderr or "").splitlines()[-20:])
    report = find_report(stdout)
    details = json.dumps({"returncode": returncode, "timed_out": timed_out, "report": report, "stderr_tail": tail},
                         indent=1, sort_keys=True)

    def refuse(reason: str, **words) -> GlVerdict:
        r = report or {}
        return GlVerdict(False, reason, _reason_words(reason, **words), str(r.get("version") or ""),
                         str(r.get("renderer") or ""), None, is_software(str(r.get("renderer") or "")), details, r)

    if timed_out:
        return refuse(TIMED_OUT)
    if report is None:
        return refuse(CRASHED, code=returncode)
    version = str(report.get("version") or "")
    renderer = str(report.get("renderer") or "")
    if not report.get("created"):
        return refuse(NO_CONTEXT)
    if is_gles(version):
        return refuse(GLES, version=version)
    number = gl_version(version)
    if number is None or number < MIN_GL:
        return refuse(TOO_OLD, version=version or "unknown", renderer=renderer or "unknown renderer")
    draw = report.get("draw")
    if report.get("missing"):
        return refuse(NO_PACKAGES)
    limit = report.get("max_3d_texture")
    if not isinstance(limit, int) or isinstance(limit, bool) or limit <= 0:
        return refuse(NO_LIMIT)
    if draw != "ok":
        return refuse(DRAW_FAILED, error=str(draw or "not tried"))
    return GlVerdict(True, OK, "", version, renderer, int(limit), is_software(renderer), details, report)
