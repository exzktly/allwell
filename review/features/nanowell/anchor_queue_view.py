"""The *Resolve* walk's band controls: the group shown while a walk runs, on the view its timepoint is shown on (where
it is, Back, Skip, One per well, Stop), with keys for the three a long walk presses most (:data:`KEYS`). It leads the
view's own controls, in the place of Well and Timepoint, which the walk drives and its label names — so a walk adds
nothing to the band's width. The button that starts the walk is on the QC view (``qc_view``), the card that says what
to do is ``resolve_view``'s, and the walk itself is ``_anchor_queue``."""

from __future__ import annotations

from types import SimpleNamespace

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QLabel

from review.features.nanowell import _anchor_queue as aq
from review.features.nanowell._section_controls import render_setting
from ui import buttons


#: The keys for Back, Skip and Stop. A walk is fifty clicks on the canvas, and reaching for a button between each is
#: most of its time. They live on the page the band is built in (its plot area), with a window context, and are
#: enabled only while the Queue group is shown (:func:`refresh_queue_controls`): during a walk, on the view its
#: timepoint is shown on. Not on the group itself: a key acts only while its widget is on screen, and the group is
#: not while the band is the inspector's Data tab with the walk's guide over it, or the phone's Controls sheet is
#: closed. Arrow keys still reach a text field that has focus (Qt lets an editor claim them first).
KEYS = {"back": Qt.Key_Left, "skip": Qt.Key_Right, "stop": Qt.Key_Escape}
_KEY_NAMES = {"back": "←", "skip": "→", "stop": "Esc"}


def _shortcut(host, name: str, on_key) -> QShortcut:
    shortcut = QShortcut(QKeySequence(KEYS[name]), host)
    shortcut.setContext(Qt.WindowShortcut)
    shortcut.setEnabled(False)                      # until a walk shows its group (``refresh_queue_controls``)
    shortcut.activated.connect(on_key)
    return shortcut


def build_queue_controls(ctx, band) -> SimpleNamespace:
    """The *Resolve* walk's own group, shown only while it runs: where it is, Back, Skip and Stop, each with a key."""
    position = QLabel("")
    position.setToolTip("Where the Resolve walk is. ← Back · → Skip · Esc Stop.")
    # Back is the symbol with its tooltip, not the word (ARCHITECTURE.md §8, *Revised against the published guidance*).
    back = buttons.icon_button("arrow-left", f"Back: show the previous timepoint in the queue; a click there "
                               f"replaces its anchor ({_KEY_NAMES['back']}).", kind=buttons.DEFAULT,
                               on_click=lambda: aq.step(ctx, -1))
    skip = render_setting(ctx, "queue_skip", "_nw_queue_skip_btn")
    stop = render_setting(ctx, "queue_stop", "_nw_queue_stop_btn")
    per_well = render_setting(ctx, "queue_per_well", "_nw_queue_per_well_btn")
    for name, widget in (("_nw_queue_lbl", position), ("_nw_queue_back_btn", back)):
        ctx.widgets.register(name, widget)
    group = band.add_scope("Queue", position, back, skip, per_well, stop)
    group.setVisible(False)
    # Back's key follows Back's button: nothing before the first item.
    host = band.parentWidget() or group
    keys = {"back": _shortcut(host, "back", lambda: back.isEnabled() and aq.step(ctx, -1)),
            "skip": _shortcut(host, "skip", lambda: aq.step(ctx, +1)),
            "stop": _shortcut(host, "stop", lambda: aq.stop(ctx))}
    ctx.widgets.register("_nw_queue_keys", keys)
    return SimpleNamespace(group=group, position=position, back=back, skip=skip, stop=stop, per_well=per_well,
                           keys=keys)


def refresh_queue_controls(ctx, on_walk_view: bool, c: SimpleNamespace) -> None:
    """The walk's group: shown while a walk runs, on the view its timepoint is shown on, saying where it is."""
    queue = aq.active_queue(ctx)
    walking = on_walk_view and queue is not None
    c.group.setVisible(walking)
    for shortcut in c.keys.values():
        shortcut.setEnabled(walking)
    if queue is not None:
        c.position.setText(queue.position_text())
        c.back.setEnabled(queue.index > 0)
