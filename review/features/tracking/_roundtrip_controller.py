"""The *Correct tracks* button: which field it would send, why it may not, and where Motile Tracker's Python is
(tracker row L5).

One :class:`RoundTrip` per page, registered as ``_tr_roundtrip`` (``ctx.widgets.get("_tr_roundtrip")``). It owns the
last result of checking Motile Tracker's interpreter and the button's menu. The checking runs off the GUI thread
(``core.worker_bridge.run_off_thread``); reading a well's tracks for the menu is the memoised ``track_join.load_for``,
which the page has already called for the wells it shows.

Row L6 adds the session (the bundle, the process, the states ``starting`` and ``open``) to this class; until then the
session is always ``idle`` and the send action says so.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QEvent, QObject

from pipeline import track_tables as tt
from review.data import track_join, track_store
from review.features.tracking import bundle_compute, collect
from review.features.tracking._motile_env import SETTING_KEY, MotileCheck, check_motile_python

log = logging.getLogger(__name__)

#: The button's tooltip while nothing disables it.
BUTTON_TIP = "Send one field's tracks to Motile Tracker to correct them there, and bring the corrections back."

#: A field with tracks that a correction can be about: a record-failed or skipped field has none.
_FIELDS_WITH_TRACKS = ("tracked", "unverified", "stale")

#: The states in which a Motile Tracker window belongs to the page (row L6).
_SESSION_OPEN = ("starting", "open")


@dataclass(frozen=True)
class Target:
    """The field the send action would send."""

    well: str
    fov: str
    tracks: track_store.WellTracks


# --- Which field --------------------------------------------------------------------------------------------


# Reading a well's tracks here happens on the GUI thread. It is normally a memo hit (the page has collected the wells it
# shows); a miss (the memo trimmed at ``track_store.MEMO_MAX_ROWS``, or a well not read yet) reads the links CSV, at a
# cost proportional to its size. It happens only when the menu opens or the button is hovered, never on refresh or
# activation.


def _focused_target(ctx, st) -> Target | None:
    if st.focus is None:
        return None
    well, track_id = st.focus
    tracks = track_join.load_for(ctx, well)     # GUI-thread read; see the note above
    table = tracks.table
    fovs = table.loc[table["track_id"] == track_id, "fov"] if len(table) else []
    return Target(well, str(fovs.iloc[0]), tracks) if len(fovs) else None


def _first_target(ctx) -> Target | None:
    """The first well of the plate selection, in well-id order, that has tracks, and its first field with tracks."""
    tracked = set(track_store.record_wells(Path(ctx.state.dataset.data_dir)))
    for well in collect.page_wells(ctx):
        if well not in tracked:
            continue
        tracks = track_join.load_for(ctx, well)     # GUI-thread read; see the note above
        fovs = sorted(f for f, state in tracks.field_states.items() if state in _FIELDS_WITH_TRACKS)
        if fovs:
            return Target(well, fovs[0], tracks)
    return None


def pick_target(ctx) -> Target | None:
    """The focused track's well and field; with no track focused, the first tracked well of the selection."""
    st = ctx.state.feature_slice("tracking")
    if st is None or not ctx.state.dataset.data_dir:
        return None
    return _focused_target(ctx, st) or _first_target(ctx)


def bundle_sources(ctx, well: str) -> tuple[Path | None, Path | None]:
    """The well's input archive and its output archive, as the frame loader finds them; ``None`` for one not found."""
    from review.data.image_discovery import find_out_well_zips_in_dir, find_plain_well_zips_in_dir

    ds = ctx.state.dataset
    in_zips = find_plain_well_zips_in_dir(Path(ds.in_dir), well) if ds.in_dir else []
    out_zips = find_out_well_zips_in_dir(Path(ds.data_dir), well) if ds.data_dir else []
    return (in_zips[0] if in_zips else None, out_zips[0] if out_zips else None)


# --- Why it may not -----------------------------------------------------------------------------------------


def _images_reason(ctx, well: str) -> str | None:
    in_zip, out_zip = bundle_sources(ctx, well)
    missing = f"in/{well}.zip" if in_zip is None else f"{well}_out.zip" if out_zip is None else None
    if missing is None:
        return None
    return (f"The images of {well} are not on this machine, so its tracks cannot be sent for correction "
            f"({missing} was not found).")


def _node_id_reason(target: Target) -> str | None:
    """Sentence 4; a record that cannot say how its cells are numbered gives the bundle writer's own sentence."""
    record = target.tracks.record or {}
    try:
        largest = bundle_compute.max_node_id(target.tracks.links, record, target.fov)
    except bundle_compute.BundleRefused as exc:
        return str(exc)
    if largest <= tt.MAX_EDITOR_NODE_ID:
        return None
    return ("This field cannot be sent for correction: its movie has more timepoints than Motile Tracker "
            "can number.")


def disabled_reason(ctx, target: Target | None, check: MotileCheck | None) -> str | None:
    """Why the send action is disabled, first match wins; ``None`` when it may be pressed.

    Row L6 inserts the two sentences about a session in progress or a return waiting between the node-id sentence
    and the check's.
    """
    if target is None:
        return "There are no tracks to correct in the selected wells."
    where = f"{target.well} · field {target.fov}"
    if target.tracks.field_states.get(target.fov) == "stale":
        return f"The tracks of {where} are out of date and cannot be corrected."
    reason = _images_reason(ctx, target.well) or _node_id_reason(target)
    if reason:
        return reason
    if check is None:
        return "Checking Motile Tracker…"
    return None if check.ok else check.message


# --- The object ---------------------------------------------------------------------------------------------


class RoundTrip(QObject):
    """What the *Correct tracks* button and its menu read and write: Motile Tracker's Python, the last check of it,
    and the session's state (always ``idle`` until row L6)."""

    def __init__(self, ctx, parent=None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        #: The last result of :func:`check_motile_python`; ``None`` while it runs or before it has.
        self.check: MotileCheck | None = None
        #: ``idle``, ``starting``, ``open``, ``returned`` or ``failed`` (row L6).
        self.state = "idle"
        self.button = None
        self.menu = None
        self._key: tuple[str, float | None] | None = None     # (path, mtime) the held ``check`` is for
        self._token = 0
        self._bridge = None

    # -- Motile Tracker's Python --

    @property
    def motile_python(self) -> str:
        from core.app_settings import app_settings

        value = app_settings().value(SETTING_KEY, "")
        return value if isinstance(value, str) else ""

    def _signature(self) -> tuple[str, float | None]:
        path = self.motile_python
        try:
            return path, Path(path).stat().st_mtime if path else None
        except OSError:
            return path, None

    def ensure_check(self) -> None:
        """Run the check when none is held for the current path and file time, unless it is already running."""
        key = self._signature()
        if self.check is not None and self._key in (None, key):
            self._key = key                        # a result put here by hand is taken as the current one
            return
        if self.check is None and self._bridge is not None and self._key == key:
            return
        self._start(key, announce=False)

    def _start(self, key: tuple[str, float | None], *, announce: bool) -> None:
        from core.worker_bridge import run_off_thread

        self.check = None
        self._key = key
        self._token += 1
        token = self._token

        def landed(result: MotileCheck) -> None:
            if token != self._token or not _alive(self):
                return
            self.check, self._bridge = result, None
            if announce:
                self._say(result.message)
            self.rebuild_menu()

        def failed(message: str) -> None:
            landed(MotileCheck(False, f"Motile Tracker could not be checked ({message})."))

        self._bridge = run_off_thread(lambda: check_motile_python(key[0]), on_done=landed, on_failed=failed)

    def set_motile_python(self, path: str) -> None:
        """Store *path* as Motile Tracker's Python, check it, and say what the check found in the status line."""
        from core.app_settings import app_settings

        app_settings().setValue(SETTING_KEY, path)
        self._start(self._signature(), announce=True)
        self.rebuild_menu()

    def choose_location(self) -> None:
        from PySide6.QtWidgets import QFileDialog

        current = self.motile_python
        path, _filter = QFileDialog.getOpenFileName(
            self.ctx.window, "Choose the Python that has Motile Tracker installed", current)
        if path:
            self.set_motile_python(path)

    def _say(self, text: str) -> None:
        status = self.ctx.widgets.get_or_none("_tr_status")
        if status is not None:
            status.setText(text)

    # -- The menu --

    def attach(self, button, menu) -> None:
        self.button, self.menu = button, menu
        menu.setToolTipsVisible(True)
        menu.aboutToShow.connect(self._about_to_show)
        button.installEventFilter(self)

    def eventFilter(self, obj, event) -> bool:
        """Set the button's tooltip when it is about to be shown, so it states why sending is disabled as of now."""
        if obj is self.button and event.type() == QEvent.ToolTip:
            self.ensure_check()
            reason = disabled_reason(self.ctx, pick_target(self.ctx), self.check)
            self.button.setToolTip(reason or BUTTON_TIP)
        return False

    def _about_to_show(self) -> None:
        self.ensure_check()
        self.rebuild_menu()

    def rebuild_menu(self) -> None:
        """Rebuild the menu and the button's tooltip from the page as it is now."""
        if self.menu is None or not _alive(self.menu):
            return
        target = pick_target(self.ctx)
        reason = disabled_reason(self.ctx, target, self.check)
        self.menu.clear()
        label = (f"Correct {target.well} · field {target.fov} in Motile Tracker" if target
                 else "Correct tracks in Motile Tracker")
        send = self.menu.addAction(label)
        send.setEnabled(reason is None)
        send.setToolTip(reason or "")
        if target is not None:
            send.triggered.connect(lambda _=False, t=target: self.send_field(t.well, t.fov))
        if self.state in _SESSION_OPEN:
            self.menu.addAction("Cancel the Motile Tracker session").triggered.connect(
                lambda _=False: self.cancel_session())
        self.menu.addAction("Set Motile Tracker location…").triggered.connect(lambda _=False: self.choose_location())
        self.button.setToolTip(reason or BUTTON_TIP)

    # -- The session (row L6 fills these) --

    def send_field(self, well: str, fov: str) -> None:
        self._say("Sending a field to Motile Tracker is not available yet.")
        log.info("Correct tracks pressed for %s field %s before the session exists", well, fov)

    def cancel_session(self) -> None:
        log.info("Cancel pressed with no session to cancel")


def _alive(obj) -> bool:
    import shiboken6

    return shiboken6.isValid(obj)


def build_correct_button(ctx, band, page) -> None:
    """The *Correct tracks* button, added to *band*'s actions, with its :class:`RoundTrip` registered as
    ``_tr_roundtrip`` and the button as ``_tr_correct_btn``."""
    from review.core.ui_helpers import make_action_menu_button

    button, menu = make_action_menu_button("Correct tracks", band, BUTTON_TIP)
    round_trip = RoundTrip(ctx, parent=page)
    round_trip.attach(button, menu)
    band.add_action(button)
    ctx.widgets.register("_tr_correct_btn", button)
    ctx.widgets.register("_tr_roundtrip", round_trip)
