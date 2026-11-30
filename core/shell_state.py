"""What the window's own controls hold: the shell's typed state (Qt-free).

The title bar's mode switch and presentation toggle, the rail's current section and the phone strip's open drawer and
sheets are valued controls of the *shell*, not of any page. Their values are here, in one dataclass, and
``ui/shell_controls.py`` keeps each control on it through one binder. The owners of the things the values describe —
the central pane stack, the plot cards, the section notebook, the phone shell's sheets — report what they did with
``ShellControls.note``; the controls are written back from here, never mirrored by hand.

Qt-free on purpose (ARCHITECTURE §3: ``core/`` is the application's infrastructure; this file needs no Qt), so a test
or a headless caller can read and set it.
"""

from __future__ import annotations

from dataclasses import dataclass

from core.panes import PANE_MODES

#: The two looks every plot card takes together: Screen (the live, dark preview) and Publication (the export's).
PRESENTATIONS: tuple[str, str] = ("screen", "publication")


@dataclass
class ShellState:
    """The values of the window's controls."""

    #: The pane on show: one of :data:`core.panes.PANE_MODES`.
    mode: str = PANE_MODES[0]
    #: Whether every plot card is drawn Screen or Publication.
    presentation: str = PRESENTATIONS[0]
    #: The Review section on show (the rail's current row), by its page title.
    section: str = ""
    #: Phone layout: the left panel drawn over the page, the well picker's sheet and the page controls' sheet.
    navigator_open: bool = False
    wells_open: bool = False
    controls_open: bool = False
    #: Whether the page on show has something for the strip's Wells, Controls and Share buttons (a well picker, controls of
    #: its own, a Share menu). Reported by the phone shell each time it refreshes; a button the page cannot use is greyed,
    #: saying why, never removed.
    wells_usable: bool = True
    controls_usable: bool = True
    share_usable: bool = True
