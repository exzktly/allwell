"""Which editor *Correct tracks* leads with: the app setting ``tracking/editor``, All-Well's own or Motile Tracker.

A leaf of the Tracking feature, so the page's control store (``controls.py``) and its reads (``_page_reads.py``), which
the controller imports, can read and write the setting without importing the round-trip controller, which imports the
controller in turn.
"""

from __future__ import annotations

from core import app_settings as settings      # looked up per call, so a test's scratch settings file is honoured

#: The QSettings key holding which editor the button leads with, beside ``tracking/motile_python``, and its two values.
EDITOR_KEY = "tracking/editor"
ALL_WELL = "all-well"
MOTILE = "motile-tracker"
#: What the default is: All-Well's own editor needs nothing installed.
DEFAULT_EDITOR = ALL_WELL
EDITOR_NAMES = {ALL_WELL: "All-Well", MOTILE: "Motile Tracker"}


def editor_preference() -> str:
    """The stored editor, :data:`ALL_WELL` or :data:`MOTILE`; anything else (unset, hand-edited) reads as the default."""
    value = settings.app_settings().value(EDITOR_KEY, DEFAULT_EDITOR)
    return value if value in EDITOR_NAMES else DEFAULT_EDITOR


def set_editor_preference(editor: str) -> None:
    if editor not in EDITOR_NAMES:
        raise ValueError(f"unknown editor {editor!r}")
    settings.app_settings().setValue(EDITOR_KEY, editor)
