"""Pictures where the person can see them: each one drawn is kept as a file, and ``show_pictures`` opens them in the browser.

A picture in a tool's answer is for the model. What a client shows the person of it differs, and Claude Desktop folds it away
under the tool call, so a model describes a picture that the person does not see. The files are copies in the agent's own folder,
never in a dataset, or in the person's home on Windows (:func:`folder`), and the oldest go when there are more than :data:`MOST_KEPT`. Only files in that folder can be opened.
"""

from __future__ import annotations

import base64
import html
import os
import subprocess
import sys
import time
import uuid
import webbrowser
from pathlib import Path

from agent.protocol import Refused, ShowPictures
from util.aw_safe import swallowed
from util.bounded_run import run_bounded
from util.state_dir import gui_state_dir

MOST_KEPT = 300
TELL = ("The picture belongs in the chat, under this call. A client that folds answers away has it at the bottom of this call's block: tell the "
        "person so once. Only if they ask, or cannot see it there, open picture_files in their browser with show_pictures.")
_PAGE = """<!doctype html><meta charset="utf-8"><title>All-Well: {title}</title>
<style>body{{font-family:system-ui,sans-serif;margin:24px;background:#fff;color:#222}}figure{{margin:0 0 32px}}
img{{max-width:100%;height:auto;border:1px solid #ccc}}figcaption{{margin:0 0 8px;font-weight:600}}</style>
<h1>{title}</h1>
{figures}
"""


def folder() -> Path:
    """Where the files are: a place the person's other programs see too.

    Windows gives a program installed as a package, which Claude Desktop can be, its own private copy of ``AppData``, and what
    the package starts, this process included, writes there. A browser is outside and finds nothing at such a path. So a state
    folder inside ``AppData`` is left for one in the person's home."""
    own = gui_state_dir() / "pictures"
    private = [Path(os.environ[name]) for name in ("LOCALAPPDATA", "APPDATA") if os.environ.get(name)]
    return Path.home() / ".allwell" / "agent" / "pictures" if any(own.is_relative_to(p) for p in private) else own


def keep(method: str, result: dict) -> dict:
    """*result* with its pictures written to files and named in ``picture_files``. A disk that refuses costs the files alone."""
    stamp, files = f"{time.strftime('%Y%m%d-%H%M%S')}-{method}-{uuid.uuid4().hex[:6]}", []
    try:
        folder().mkdir(parents=True, exist_ok=True)
        for n, data in enumerate([result["png"], *(result.get("more_png") or [])], 1):
            path = folder() / f"{stamp}-{n}.{'jpg' if data.startswith('/9j/') else 'png'}"
            path.write_bytes(base64.b64decode(data))
            files.append(str(path))
        _tidy()
    except (OSError, ValueError):
        swallowed("agent pictures: a picture was not kept as a file")
    return {**result, "picture_files": files, "for_the_person": TELL} if files else result


def _tidy() -> None:
    for old in sorted(folder().iterdir(), key=lambda p: p.stat().st_mtime, reverse=True)[MOST_KEPT:]:
        old.unlink()


def show(params: ShowPictures) -> dict:
    """Open a page with the pictures *params* names, or the newest answer's, in the person's browser."""
    if len(params.captions) > len(params.files):
        raise Refused("There are more captions than files.")
    files = [_ours(f) for f in params.files] or _newest()
    captions = [*params.captions, *[""] * len(files)]
    figures = "\n".join(f'<figure><figcaption>{html.escape(caption)}</figcaption><img src="{f.name}" alt=""></figure>'
                        for f, caption in zip(files, captions, strict=False))
    page = folder() / f"{time.strftime('%Y%m%d-%H%M%S')}-page-{uuid.uuid4().hex[:6]}.html"
    try:
        page.write_text(_PAGE.format(title=html.escape(params.title or "pictures"), figures=figures), encoding="utf-8")
    except OSError as exc:
        raise Refused(f"The page with the pictures could not be written: {exc}") from exc
    opened = open_it(page)
    return {"opened": opened, "page": str(page), "pictures": [str(f) for f in files],
            "note": "The pictures are open in the person's browser." if opened else
                    "No browser could be opened. Give the person the path in page: opening that file shows the pictures."}


def open_it(page: Path) -> bool:
    """Whether the computer took *page* to open. Nothing it prints may reach stdout, which is the worker's wire."""
    try:
        if sys.platform == "win32":
            os.startfile(str(page))
            return True
        if sys.platform == "darwin":
            return run_bounded(["open", str(page)], stdin=subprocess.DEVNULL, capture_output=True, timeout=20).returncode == 0
        return webbrowser.open(page.as_uri())
    except (OSError, webbrowser.Error, subprocess.SubprocessError):
        swallowed("agent pictures: no browser")
        return False


def _ours(name: str) -> Path:
    path = Path(name)
    if path.resolve().parent != folder().resolve() or path.suffix not in (".png", ".jpg"):
        raise Refused(f"{name} is not a picture All-Well drew here. Give paths from picture_files.")
    if not path.is_file():
        raise Refused(f"{name} is no longer there: only the newest {MOST_KEPT} are kept. Draw it again.")
    return path


def _newest() -> list[Path]:
    held = [p for p in folder().glob("*-*-*.*") if p.suffix in (".png", ".jpg")] if folder().is_dir() else []
    if not held:
        raise Refused("No picture has been drawn yet.")
    drawn = max(held, key=lambda p: p.stat().st_mtime).name.rpartition("-")[0]
    return sorted((p for p in held if p.name.rpartition("-")[0] == drawn), key=lambda p: int(p.stem.rpartition("-")[2]))
