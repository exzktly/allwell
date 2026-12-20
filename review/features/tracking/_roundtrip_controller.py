"""The *Correct tracks* button: which field it would send, why it may not, and where Motile Tracker's Python is
(tracker row L5).

One :class:`RoundTrip` per page, registered as ``_tr_roundtrip`` (``ctx.widgets.get("_tr_roundtrip")``). It owns the
last result of checking Motile Tracker's interpreter and the button's menu. The checking runs off the GUI thread
(``core.worker_bridge.run_off_thread``); reading a well's tracks for the menu is the memoised ``track_join.load_for``,
which the page has already called for the wells it shows.

The session (row L6) is the rest of it: the bundle folder written off the GUI thread, Motile Tracker started as a
``QProcess`` the controller owns, the states ``idle``, ``starting``, ``open``, ``returned`` and ``failed``, cancel,
quitting, and a return found again after a restart. Comparing a return, and applying or discarding it, is rows L7 and
L8 (``_return_controller.ReturnOffer``).
"""

from __future__ import annotations

import json
import logging
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QProcess, QProcessEnvironment, QTimer, Signal

from pipeline import track_tables as tt
from review.data import track_join, track_store
from review.features.tracking import _viewer_phone, bundle_compute, collect, controller, roundtrip_compute
from review.features.tracking._return_controller import ReturnOffer, current_edit_ids
from review.features.tracking._editor_choice import (  # noqa: F401 -- the names the page and its tests read from here
    ALL_WELL, DEFAULT_EDITOR, EDITOR_KEY, EDITOR_NAMES, MOTILE, editor_preference, set_editor_preference,
)
from review.persistence.track_edits import EditsFormatTooNew, EditsUnreadable
from review.features.tracking._motile_env import (
    SETTING_KEY, MotileCheck, check_motile_python, child_environment, launcher_path,
)
from widgets.owned_action import owned_action

log = logging.getLogger(__name__)

#: The button's tooltip while nothing disables it.
BUTTON_TIP = "Send one field's tracks to Motile Tracker to correct them there, and bring the corrections back."

#: The button's tooltip while the in-app editor leads and nothing disables it.
EDITOR_TIP = "Correct one field's tracks in All-Well, or in Motile Tracker from the menu."


#: A field with tracks that a correction can be about: a record-failed or skipped field has none.
_FIELDS_WITH_TRACKS = ("tracked", "unverified", "stale")

#: The states in which a Motile Tracker window belongs to the page.
_SESSION_OPEN = ("starting", "open")

#: How often, in milliseconds, a running session is looked at for ``returned/done.json``.
POLL_INTERVAL_MS = 1000
#: How long, in milliseconds, a cancelled process is given to end after ``terminate()`` before it is killed.
KILL_AFTER_MS = 3000
#: How long ``shutdown`` waits for a terminated process before killing it.
SHUTDOWN_WAIT_MS = 3000
#: How many lines of ``launcher.log`` a failed session shows when the launcher left no error of its own.
LOG_TAIL_LINES = 10

#: The folder, inside the dataset's output folder, that holds one bundle folder per field sent.
ROUNDTRIP_DIR = ".aw_roundtrip"
LOG_FILE = "launcher.log"
ERROR_FILE = "launcher_error.json"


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


def field_ops(tracks: track_store.WellTracks, fov: str) -> list[dict]:
    """The saved operations that name a cell (``cell``, ``parent`` or ``child``) of field *fov* (raw token), in file order."""
    return roundtrip_compute.field_track_ops(tracks.ops, fov)


def field_op_ids(target: Target) -> list[str]:
    """The ids of the target's field's saved operations; an operation with no id cannot be withdrawn and is left out."""
    return [op["id"] for op in field_ops(target.tracks, target.fov) if isinstance(op.get("id"), str) and op["id"]]


def field_mask_op_ids(ctx, well: str, fov: str) -> list[str]:
    """The ids of the saved *outline* (mask) operations of field *fov* of *well*, in file order, read from the file itself
    (a stale or refused operation is still saved and is discarded with the rest); an operation with no id cannot be
    withdrawn and is left out. The field is compared normalised (``1`` is ``001``), as ``roundtrip_compute.edit_ids``
    does. Raises ``EditsFormatTooNew``, ``EditsUnreadable`` or ``OSError`` for a file that cannot be read."""
    from domain.image_identity import normalize_fov
    from review.persistence.mask_edits import read_mask_edits

    return [op["id"] for op in read_mask_edits(Path(ctx.state.dataset.data_dir), well)
            if isinstance(op.get("id"), str) and op["id"] and isinstance(op.get("fov"), str)
            and normalize_fov(op["fov"]) == normalize_fov(fov)]


def _corrections(n: int, kind: str = "") -> str:
    return f"{n} {kind + ' ' if kind else ''}correction" + ("" if n == 1 else "s")


def discard_question(where: str, tracks: int, outlines: int) -> str:
    """The sentence *Discard corrections* asks before it removes anything: both counts, the field, and that it is final."""
    return (f"Discard the corrections of {where}?\n\n"
            f"This removes {_corrections(tracks, 'track')} and {_corrections(outlines, 'outline')} of this field. "
            "Other fields are not touched, and what is removed cannot be brought back except by correcting the field again.")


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


def _session_reason(session: tuple[str, str, str] | None) -> str | None:
    """Sentences 5 and 6: a session is open for some field, or a return is waiting for one."""
    if session is None:
        return None
    state, well, fov = session
    if state in _SESSION_OPEN:
        return f"{well} · field {fov} is open in Motile Tracker. Send it back from there, or cancel the session."
    if state == "returned":
        return f"Corrections for {well} · field {fov} came back and are waiting. Apply or discard them first."
    return None


#: Sentence 5b: an earlier Motile Tracker window (cancelled, or left behind by a rejected return) has not ended yet.
STILL_CLOSING = "The previous Motile Tracker window is still closing. Try again in a moment."


def disabled_reason(ctx, target: Target | None, check: MotileCheck | None,
                    session: tuple[str, str, str] | None = None, *, closing: bool = False) -> str | None:
    """Why the send action is disabled, first match wins; ``None`` when it may be pressed.

    Phone layout comes first, with the in-app editor's own reason (``_viewer_phone.editing_reason``, decision D12 and
    row U84): correcting a field in Motile Tracker is editing too, and no field or check changes that it needs the desk.
    *session* is ``(state, well, fov)`` of the round trip's session, which sentences 5 and 6 name; the node-id
    sentence comes before them and the check's after. *closing* is whether an earlier process still runs.
    """
    desk_only = _viewer_phone.editing_reason()
    if desk_only is not None:
        return desk_only
    if target is None:
        return "There are no tracks to correct in the selected wells."
    where = f"{target.well} · field {target.fov}"
    if target.tracks.field_states.get(target.fov) == "stale":
        return f"The tracks of {where} are out of date and cannot be corrected."
    reason = _images_reason(ctx, target.well) or _node_id_reason(target)
    if reason:
        return reason
    reason = _session_reason(session) or (STILL_CLOSING if closing else None)
    if reason:
        return reason
    if check is None:
        return "Checking Motile Tracker…"
    return None if check.ok else check.message


# --- The object ---------------------------------------------------------------------------------------------


class RoundTrip(QObject):
    """What the *Correct tracks* button and its menu read and write: Motile Tracker's Python, the last check of it,
    and the session (the bundle, the process, its state).

    Four attributes are the seam a test may assign after the page is built: ``launcher`` (the script the process is
    started with; ``None`` means :func:`launcher_path`, read each time a session starts), ``process_factory`` (a
    callable taking the parent and returning the process object; default ``QProcess``, read each time a session
    starts), ``check`` and ``motile_python``.

    The status line has one owner, ``controller.refresh_status``: this object keeps the session's sentence
    (:meth:`status_text`), emits ``status_changed`` when it changes, and never sets the label itself.
    """

    status_changed = Signal()

    def __init__(self, ctx, editor_opener, parent=None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        #: The last result of :func:`check_motile_python`; ``None`` while it runs or before it has.
        self.check: MotileCheck | None = None
        #: ``idle``, ``starting``, ``open``, ``returned`` or ``failed``.
        self.state = "idle"
        self.launcher: Path | None = None
        self.process_factory = QProcess
        #: What *Correct in All-Well…* calls with ``(well, fov)``: the in-app editor's opener, handed in by
        #: :func:`build_correct_button` (the one place a ``RoundTrip`` is built), so it is always set. A test may
        #: assign a recording stand-in after the page is built.
        self.editor_opener = editor_opener
        #: The field the session is about and its bundle folder; ``None`` while ``idle``.
        self.well: str | None = None
        self.fov: str | None = None
        self.bundle: Path | None = None
        #: What ``read_returned`` read when a live session's return landed; row L7 compares it. ``None`` otherwise.
        self.returned = None
        self.page = None                                       # the page's widget and its band (the notice's place)
        self.band = None
        self.button = None
        self.menu = None
        self._key: tuple[str, float | None] | None = None     # (path, mtime) the held ``check`` is for
        self._token = 0
        self._bridge = None
        self._proc = None
        self._program = ""
        self._started = False
        self._in_voxels = False         # the field just sent had no scale to send (``bundle_compute.SENTENCE_IN_VOXELS``)
        self._ended = False
        self._validating = False
        self._status = ""
        self._live: list = []                                  # every process started and not yet finished
        self._epoch = 0                                        # raised when a session ends, so a late result is dropped
        self._jobs: list = []                                  # the bridges of the session's off-thread jobs
        #: The notice that offers a return, and *Apply* and *Discard* (rows L7 and L8).
        self._return = ReturnOffer(self)
        self._poll = QTimer(self)
        self._poll.timeout.connect(self._poll_tick)
        # ``destroyed`` is emitted before the children are deleted; the lambda holds the list and not ``self``.
        self.destroyed.connect(lambda *_a, live=self._live: _stop_for_good(live))
        from PySide6.QtWidgets import QApplication

        app = QApplication.instance()
        if app is not None:
            app.aboutToQuit.connect(self.shutdown)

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

    def status_text(self) -> str:
        """The session's sentence for the status line, or ``""``."""
        return self._status

    def _say(self, text: str) -> None:
        self._status = text
        self.status_changed.emit()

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
            target = pick_target(self.ctx)
            reason = disabled_reason(self.ctx, target, self.check, self._session(), closing=self._closing())
            self.button.setToolTip(self._button_tip(editor_preference(), self._editor_reason(target), reason))
        return False

    def _about_to_show(self) -> None:
        self.ensure_check()
        self.rebuild_menu()

    def rebuild_menu(self) -> None:
        """Rebuild the menu and the button's tooltip from the page as it is now."""
        if self.menu is None or not _alive(self.menu):
            return
        target = pick_target(self.ctx)
        reason = disabled_reason(self.ctx, target, self.check, self._session(), closing=self._closing())
        for stale in self.menu.actions():
            stale.deleteLater()  # owned by the menu (owned_action), so clear() alone would leave each one alive
        self.menu.clear()
        label = (f"Correct {target.well} · field {target.fov} in Motile Tracker" if target
                 else "Correct tracks in Motile Tracker")
        editor_label = (f"Correct {target.well} · field {target.fov} in All-Well…" if target
                        else "Correct tracks in All-Well…")
        editor_reason = self._editor_reason(target)
        preferred = editor_preference()
        # The preferred editor's action leads the menu and its reason is the button's tooltip; the other follows it.
        for which in ((ALL_WELL, MOTILE) if preferred == ALL_WELL else (MOTILE, ALL_WELL)):
            if which == ALL_WELL:
                action = owned_action(self.menu, editor_label)
                action.setEnabled(editor_reason is None)
                action.setToolTip(editor_reason or "")
                if target is not None:
                    action.triggered.connect(lambda _=False, t=target: self.open_editor(t.well, t.fov))
            else:
                action = owned_action(self.menu, label)
                action.setEnabled(reason is None)
                action.setToolTip(reason or "")
                if target is not None:
                    action.triggered.connect(lambda _=False, t=target: self.send_field(t.well, t.fov))
        if self.state in _SESSION_OPEN:
            owned_action(self.menu, "Cancel the Motile Tracker session").triggered.connect(
                lambda _=False: self.cancel_session())
        # a field with a Motile Tracker session open is not discardable: L7 judges its returned operations against the
        # bundle's base, and a withdrawal underneath would change what "unchanged" means
        in_session = (self.state in (*_SESSION_OPEN, "returned") and target is not None
                      and (self.well, self.fov) == (target.well, target.fov))
        discardable = bool(target is not None and not in_session and (field_op_ids(target) or self._mask_ids(target)))
        if discardable:
            owned_action(self.menu, f"Discard corrections of {target.well} · field {target.fov}").triggered.connect(
                lambda _=False, t=target: self.ask_discard(t.well, t.fov))
        owned_action(self.menu, "Set Motile Tracker location…").triggered.connect(lambda _=False: self.choose_location())
        self.button.setToolTip(self._button_tip(preferred, editor_reason, reason))

    def _editor_reason(self, target) -> str | None:
        """Why *Correct in All-Well…* is disabled; ``None`` when it may be pressed. Phone layout (decision D12) comes first:
        no field being chosen or editor attached changes that the editor is for the desk."""
        desk_only = _viewer_phone.editing_reason()
        if desk_only is not None:
            return desk_only
        return None if target is not None else "There are no tracks to correct in the selected wells."

    @staticmethod
    def _button_tip(preferred: str, editor_reason: str | None, motile_reason: str | None) -> str:
        """The button's tooltip: the reason its leading action is disabled, else what the button does."""
        if preferred == ALL_WELL:
            return editor_reason or EDITOR_TIP
        return motile_reason or BUTTON_TIP

    def open_editor(self, well: str, fov: str) -> None:
        """The slot of *Correct in All-Well…*: hand the field to the in-app editor."""
        self.editor_opener(well, fov)

    def _mask_ids(self, target) -> list[str]:
        """The field's saved outline operations for the menu: ``[]`` for a file that cannot be read (said when pressed)."""
        try:
            return field_mask_op_ids(self.ctx, target.well, target.fov)
        except (EditsFormatTooNew, EditsUnreadable, OSError) as exc:
            log.warning("Discard corrections of %s: the outline corrections cannot be read: %s", target.well, exc)
            return []

    def ask_discard(self, well: str, fov: str) -> None:
        """The menu's *Discard corrections* slot: say how many track and outline corrections of the field would go, ask,
        and on *Yes* remove them through :meth:`discard_corrections`. The counts are read when the item is pressed, not
        when the menu was built, so the question names what is saved now. *No* (the default) removes nothing."""
        from PySide6.QtWidgets import QMessageBox

        where = f"{well} · field {fov}"
        tracks = track_join.load_for(self.ctx, well)
        ids = [op["id"] for op in field_ops(tracks, fov) if isinstance(op.get("id"), str) and op["id"]]
        try:
            mask_ids = field_mask_op_ids(self.ctx, well, fov)
        except (EditsFormatTooNew, EditsUnreadable, OSError) as exc:
            log.warning("Discard corrections of %s: %s", where, exc)
            self._say(f"The corrections of {where} could not be discarded: {str(exc).rstrip('.')}.")
            return
        if not ids and not mask_ids:
            self._say(f"There are no corrections of {where} to discard.")
            return
        answer = QMessageBox.question(
            self.ctx.window, "Discard corrections?", discard_question(where, len(ids), len(mask_ids)),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.discard_corrections(well, fov, ids, mask_ids)

    def discard_corrections(self, well: str, fov: str, ids: list[str], mask_ids: list[str] | None = None) -> None:
        """Withdraw these track operations (*ids*) and outline operations (*mask_ids*) through the one write path of each
        and say what went. It asks nothing: :meth:`ask_discard` is what asks.

        The track operations go first (one may name a cell an outline operation created), then the outline operations. The
        sentence counts the ids that are no longer saved, not the ids asked for, says so when some remain, and says when an
        operation with no id is left in the field. A file that cannot be rewritten is said in the sentence, not raised.
        """
        from review.persistence._io import WritesSuspended

        mask_ids = list(mask_ids or [])
        where = f"{well} · field {fov}"
        try:
            controller.withdraw_track_ops(self.ctx, well, ids)
        except (EditsFormatTooNew, EditsUnreadable, WritesSuspended, OSError) as exc:
            log.warning("Discard corrections of %s: %s", where, exc)
            self._say(f"The corrections of {where} could not be discarded: {str(exc).rstrip('.')}.")
            return
        tracks = track_join.load_for(self.ctx, well)
        left = {op.get("id") for op in tracks.ops}
        removed = sum(1 for i in ids if i not in left)
        unnamed = sum(1 for op in field_ops(tracks, fov) if not (isinstance(op.get("id"), str) and op["id"]))
        kind = "track" if mask_ids else ""
        if removed == len(ids):
            what = _corrections(removed, kind)
        else:
            what = None
            short = f"{len(ids) - removed} of {_corrections(len(ids), kind)} of {where} could not be removed."
        if mask_ids:
            try:
                gone = controller.withdraw_mask_ops(self.ctx, well, mask_ids)
            except (EditsFormatTooNew, EditsUnreadable, WritesSuspended, OSError) as exc:
                log.warning("Discard corrections of %s: %s", where, exc)
                self._say(f"{_corrections(removed, 'track').capitalize()} of {where} discarded, but the outline corrections "
                          f"could not be: {str(exc).rstrip('.')}.")
                return
            if what is not None and gone == len(mask_ids):
                total = removed + gone
                sentence = (f"{what} and {_corrections(gone, 'outline')} of {where} "
                            f"{'was' if total == 1 else 'were'} discarded.")
            else:
                parts = [short] if what is None else []
                if gone != len(mask_ids):
                    parts.append(f"{len(mask_ids) - gone} of {_corrections(len(mask_ids), 'outline')} of {where} "
                                 "could not be removed.")
                sentence = " ".join(parts)
        elif what is not None:
            sentence = f"{what} of {where} {'was' if removed == 1 else 'were'} discarded."
        else:
            sentence = short
        if unnamed:
            sentence += f" {_corrections(unnamed)} with no id cannot be discarded here."
        self._say(sentence)

    # -- The session --

    def _session(self) -> tuple[str, str, str] | None:
        if self.well is None or self.fov is None:
            return None
        return self.state, self.well, self.fov

    def _where(self) -> str:
        return f"{self.well} · field {self.fov}"

    def _root(self) -> Path | None:
        data_dir = self.ctx.state.dataset.data_dir
        return Path(data_dir) / ROUNDTRIP_DIR if data_dir else None

    def _set_state(self, state: str, status: str | None = None) -> None:
        self.state = state
        if state != "failed":
            self._hide_notice()
        if state != "returned":
            self._return.hide()
        if state == "idle":
            self.well = self.fov = self.bundle = self.returned = None
        if status is not None:
            self._say(status)

    def _notice(self):
        """The failure notice, built the first time it is needed and placed under the band."""
        from widgets.notice import FAILURE, Notice

        notice = self.ctx.widgets.get_or_none("_tr_session_notice")
        if notice is not None and _alive(notice):
            return notice
        notice = Notice("", "", self.page, severity=FAILURE, close_tip="Dismiss")
        layout = self.page.layout() if self.page is not None else None
        if layout is not None:
            layout.insertWidget(layout.indexOf(self.band) + 1, notice)
        notice.closed.connect(self._dismissed)
        self.ctx.widgets.register("_tr_session_notice", notice)
        return notice

    def _hide_notice(self) -> None:
        notice = self.ctx.widgets.get_or_none("_tr_session_notice")
        if notice is not None and _alive(notice):
            notice.hide()

    def _dismissed(self) -> None:
        if self.state == "failed":
            self._set_state("idle")

    def _fail(self, lead: str, text: str) -> None:
        """Enter ``failed``: a failure notice with *lead* and *text*, the folder left where it is."""
        log.warning("Motile Tracker session for %s: %s %s", self.well, lead, text)
        self._poll.stop()
        self._release_process(stop=True)
        self._validating = False
        self.state = "failed"
        notice = self._notice()
        notice.setMessage(lead, text)
        notice.show()
        self._say("")                       # the session's sentence goes; the page's own summary stays

    def send_field(self, well: str, fov: str) -> None:
        """The menu action's slot: write the field's bundle off the GUI thread, then start Motile Tracker on it."""
        if self.state in (*_SESSION_OPEN, "returned"):
            log.info("Correct tracks pressed for %s field %s with a session in state %s", well, fov, self.state)
            return
        root = self._root()
        if root is None:
            return
        tracks = track_join.load_for(self.ctx, well)
        reason = disabled_reason(self.ctx, Target(well, fov, tracks), self.check, closing=self._closing())
        if reason:
            self._say(reason)
            return
        bundle = root / f"{well}_{fov or 'nofov'}"
        self._epoch += 1
        self.well, self.fov, self.bundle = well, fov, bundle
        self._hide_notice()
        if (bundle / bundle_compute.RETURNED_DIR / bundle_compute.DONE_FILE).exists():
            # An unapplied return is never overwritten (decision 9): offer it again, write nothing.
            self._enter_returned()
            return
        try:
            track_ids, _mask_ids = current_edit_ids(self.ctx, well, fov, tracks)   # the bundle records its own applied mask ids
        except (EditsFormatTooNew, EditsUnreadable, OSError) as exc:
            self._set_state("idle")
            self._say(f"The mask corrections of {well} cannot be read ({str(exc).rstrip('.')}), so the field cannot be "
                      "sent.")
            return
        self._set_state("starting", f"Preparing {self._where()} for Motile Tracker…")
        in_zip, out_zip = bundle_sources(self.ctx, well)
        out_dir = Path(self.ctx.state.dataset.data_dir)
        record = tracks.record or {}
        session = uuid.uuid4().hex
        created_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

        def job() -> bundle_compute.BundleInfo | None:
            from util.safe_delete import safe_rmtree

            if (bundle / bundle_compute.RETURNED_DIR / bundle_compute.DONE_FILE).exists():
                return None                 # a return arrived since the press: it is never removed
            safe_rmtree(bundle, inside=root)
            bundle.mkdir(parents=True)
            schema, sep, _nuclear = bundle_compute.naming(record)
            checksums = tt.frame_checksums(out_zip, schema=schema, sep=sep)
            return bundle_compute.write_bundle(
                bundle, well=well, fov=fov, in_zip=in_zip, out_zip=out_zip, record=record, cells=tracks.links,
                frame_checksums=checksums, session=session, created_at=created_at,
                track_op_ids=sorted(track_ids), out_dir=out_dir)

        epoch = self._epoch

        def written(info) -> None:
            if epoch != self._epoch or not _alive(self):
                return
            if info is None:
                self._enter_returned()
            else:
                self._in_voxels = bool(getattr(info, "in_voxels", False))
                self._start_process(bundle)

        def failed(message: str) -> None:
            if epoch == self._epoch and _alive(self):
                self._fail("The field could not be prepared for Motile Tracker.", message)

        from core.worker_bridge import run_off_thread

        self._submit(run_off_thread, job, written, failed)

    def _start_process(self, bundle: Path) -> None:
        proc = self.process_factory(self)
        env = QProcessEnvironment()
        for key, value in child_environment().items():
            env.insert(key, value)
        proc.setProcessEnvironment(env)
        proc.setWorkingDirectory(str(bundle))
        proc.setProcessChannelMode(QProcess.MergedChannels)
        proc.setStandardOutputFile(str(bundle / LOG_FILE))
        self._proc, self._started, self._ended = proc, False, False
        self._live.append(proc)
        proc.started.connect(lambda: self._on_started(proc))
        proc.errorOccurred.connect(lambda _error: self._on_error(proc))
        proc.finished.connect(lambda code, status: self._on_finished(proc, code, status))
        proc.finished.connect(lambda *_a: self._forget(proc))
        proc.finished.connect(proc.deleteLater)
        self._program = self.motile_python
        proc.start(self._program, [str(self.launcher or launcher_path()), str(bundle)])

    def _usable(self, proc) -> bool:
        """Whether a signal of *proc* is for the current session of a controller that still exists."""
        return proc is self._proc and _alive(self) and _alive(self._poll)

    def _on_started(self, proc) -> None:
        if not self._usable(proc):
            return
        self._started = True
        sentence = f"{self._where()} is open in Motile Tracker. Press Send back to All-Well there when you are done."
        if self._in_voxels:
            sentence += f" {bundle_compute.SENTENCE_IN_VOXELS}"
        self._set_state("open", sentence)
        self._poll.start(POLL_INTERVAL_MS)

    def _on_error(self, proc) -> None:
        # An error after the start is followed by ``finished``, which says what happened; one before it is the only
        # signal there will be.
        if not self._usable(proc) or self._started:
            return
        self._fail("Motile Tracker could not be started.", f"{self._program}: {proc.errorString()}")

    def _return_present(self) -> bool:
        return self.bundle is not None and (
            self.bundle / bundle_compute.RETURNED_DIR / bundle_compute.DONE_FILE).is_file()

    def _poll_tick(self) -> None:
        if self.state == "open" and not self._validating and self._return_present():
            self._read_return()

    def _on_finished(self, proc, exit_code: int, exit_status) -> None:
        if not self._usable(proc):
            return
        self._ended = True
        self._poll.stop()
        if self._validating:
            return                       # the read that is running decides what the session became
        if self._return_present():
            self._read_return()
            return
        bundle = self.bundle
        if exit_code == 0 and exit_status == QProcess.NormalExit:
            self._fail("Motile Tracker was closed without sending anything back.", "Nothing was changed.")
            return
        lines = _log_tail(bundle / LOG_FILE, LOG_TAIL_LINES) if bundle is not None else []
        body = _launcher_message(bundle) or "\n".join(lines)
        self._fail("The Motile Tracker session failed.",
                   (body + "\n" if body else "") + f"The full log is {bundle / LOG_FILE}.")

    def _read_return(self) -> None:
        """``returned/done.json`` is there: read the whole return off the GUI thread, then enter ``returned`` or fail."""
        from core.worker_bridge import run_off_thread

        self._validating = True
        self._poll.stop()
        bundle, epoch = self.bundle, self._epoch

        def landed(result) -> None:
            if epoch != self._epoch or not _alive(self):
                return
            self._validating = False
            if result is None:                  # the file went again
                if self._ended:
                    self._fail("Motile Tracker was closed without sending anything back.", "Nothing was changed.")
                else:
                    self._poll.start(POLL_INTERVAL_MS)
                return
            self.returned = result
            self._release_process(stop=False)
            self._enter_returned()

        def rejected(message: str) -> None:
            if epoch == self._epoch and _alive(self):
                self._fail("The corrections could not be read.", message)

        self._submit(run_off_thread, lambda: bundle_compute.read_returned(bundle), landed, rejected)

    def _enter_returned(self) -> None:
        self._set_state("returned", f"Corrections for {self._where()} came back from Motile Tracker.")
        self._return.offer()

    def _release_process(self, *, stop: bool) -> None:
        """Let go of the current process. With *stop* a process still running is asked to end and killed after
        ``KILL_AFTER_MS``; without it, it is left to end by itself (it has just sent its return). Either way a
        running one is deleted when it finishes (``_start_process`` arranged that)."""
        proc, self._proc = self._proc, None
        if proc is None or not _alive(proc):
            return
        if proc.state() == QProcess.NotRunning:
            self._forget(proc)
            proc.deleteLater()
        elif stop:
            proc.terminate()
            QTimer.singleShot(KILL_AFTER_MS, lambda: _kill_if_running(proc))

    def _forget(self, proc) -> None:
        if proc in self._live:
            self._live.remove(proc)

    def _closing(self) -> bool:
        """Whether a process other than the current session's is still running (cancelled, or left by a failure)."""
        self._live[:] = [p for p in self._live if _alive(p) and p.state() != QProcess.NotRunning]
        return any(p is not self._proc for p in self._live)

    def _submit(self, run_off_thread, job, on_done, on_failed) -> None:
        """Run *job* off the GUI thread, holding its bridge only until its result has landed."""
        box: dict = {"landed": False}

        def forget() -> None:
            box["landed"] = True
            if box.get("bridge") in self._jobs:
                self._jobs.remove(box["bridge"])

        def done(result) -> None:
            forget()
            on_done(result)

        def failed(message: str) -> None:
            forget()
            on_failed(message)

        box["bridge"] = run_off_thread(job, on_done=done, on_failed=failed)
        if not box["landed"]:
            self._jobs.append(box["bridge"])

    # -- Ending a session --

    def cancel_session(self) -> None:
        self.cancel()

    def cancel(self) -> None:
        """End the session: ask the process to stop, kill it if it has not by ``KILL_AFTER_MS``, keep the folder."""
        if self.state not in _SESSION_OPEN:
            return
        where = self._where()
        self._epoch += 1
        self._poll.stop()
        self._validating = False
        self._release_process(stop=True)
        self._set_state("idle", f"The Motile Tracker session for {where} was cancelled. Nothing was changed.")

    def shutdown(self) -> None:
        """Stop the process for good (the application is quitting, or the dataset changed) and keep the folder."""
        self._epoch += 1
        self._poll.stop()
        self._validating = False
        proc, self._proc = self._proc, None
        if proc is None or not _alive(proc):
            return
        proc.terminate()
        if not proc.waitForFinished(SHUTDOWN_WAIT_MS):
            proc.kill()
            proc.waitForFinished(SHUTDOWN_WAIT_MS)

    def dataset_changed(self) -> None:
        """A dataset was loaded (or the page was built): end any session, then offer a return the folder holds."""
        self.shutdown()
        self._set_state("idle", "")
        self.offer_waiting_return()

    def offer_waiting_return(self) -> bool:
        """Enter ``returned`` for the first folder under ``.aw_roundtrip`` (in name order) that holds a return;
        ``False`` when there is none. Row L7 calls this again after each Apply or Discard, so the others follow."""
        root = self._root()
        if root is None or not root.is_dir():
            return False
        for folder in sorted(p for p in root.iterdir() if p.is_dir()):
            if not (folder / bundle_compute.RETURNED_DIR / bundle_compute.DONE_FILE).is_file():
                continue
            named = _named_by(folder)
            if named is None:
                log.warning("The return in %s names no well and field, so it is not offered", folder)
                continue
            self.well, self.fov, self.bundle = named[0], named[1], folder
            self._enter_returned()
            return True
        return False


def _stop_for_good(live: list) -> None:
    """The controller is being destroyed: silence and kill every process it started, so none outlives the page."""
    for proc in list(live):
        if _alive(proc):
            proc.blockSignals(True)
            proc.kill()
            proc.waitForFinished(SHUTDOWN_WAIT_MS)
    live.clear()


def _kill_if_running(proc) -> None:
    if _alive(proc) and proc.state() != QProcess.NotRunning:
        proc.kill()


def _named_by(folder: Path) -> tuple[str, str] | None:
    """The well and field a bundle folder was written for, read from its ``bundle.json``."""
    from core.safe import swallow

    with swallow("read a bundle's manifest to name its return"):
        data = json.loads((folder / bundle_compute.MANIFEST_FILE).read_text(encoding="utf-8"))
        well, fov = data.get("well"), data.get("fov")
        if isinstance(well, str) and isinstance(fov, str):
            return well, fov
    return None


def _launcher_message(bundle: Path | None) -> str:
    """The ``message`` of ``launcher_error.json``, or ``""`` when the launcher left none that reads."""
    from core.safe import swallow

    if bundle is None:
        return ""
    with swallow("read the launcher's error file"):
        message = json.loads((bundle / ERROR_FILE).read_text(encoding="utf-8")).get("message")
        if isinstance(message, str):
            return message.strip()
    return ""


def _log_tail(path: Path, lines: int) -> list[str]:
    from core.safe import swallow

    with swallow("read the launcher's log"):
        return path.read_text(encoding="utf-8", errors="replace").splitlines()[-lines:]
    return []


def _alive(obj) -> bool:
    import shiboken6

    return shiboken6.isValid(obj)


def build_correct_button(ctx, band, page, editor_opener) -> None:
    """The *Correct tracks* button, added to *band*'s actions, with its :class:`RoundTrip` registered as
    ``_tr_roundtrip`` and the button as ``_tr_correct_btn``. *editor_opener* is what *Correct in All-Well…* calls with
    ``(well, fov)``."""
    from review.core.ui_helpers import make_action_menu_button

    button, menu = make_action_menu_button("Correct tracks", band, BUTTON_TIP)
    round_trip = RoundTrip(ctx, editor_opener, parent=page)
    round_trip.page, round_trip.band = page, band
    round_trip.status_changed.connect(lambda: controller.refresh_status(ctx))
    round_trip.attach(button, menu)
    # Phone layout turning on or off changes whether the editor may open: the menu entry, the button's tooltip and the
    # page's note are all re-derived, not fitted once when the page is built (CLAUDE.md section 7.10 #2).
    _viewer_phone.follow(round_trip, lambda _on: (round_trip.rebuild_menu(), controller.refresh_status(ctx)))
    band.add_action(button)
    ctx.widgets.register("_tr_correct_btn", button)
    ctx.widgets.register("_tr_roundtrip", round_trip)
