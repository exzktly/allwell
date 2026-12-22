"""The *Local tracking* dialog: install the software that links cells on this computer, and choose its Python.

Opened from the *Track cells* card (``analyze.tracking_section``), which re-checks this computer when :attr:`changed`
is true afterwards. The check of a chosen Python runs off the UI thread (``analyze.tracking_local.LocalTrackingCheck``)
and is told to end its child processes when the dialog closes. Ships with the Tracking feature
(``profiles/full.toml``).
"""

from __future__ import annotations

import os
import weakref

import shiboken6
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QPlainTextEdit,
    QWidget,
)

from analyze import dialog_controls as dc
from analyze import tracking_env_controls as tec
from analyze import tracking_local
from services.tracking_env import LocalTracking, fact, install_commands, normalise_python, static_problem
from ui import dialog_chrome, text_roles
from ui.controls.binding import Binder
from ui.controls.build import build_control, render_foot
from widgets.card import Card

_IS_WINDOWS = os.name == "nt"

INTRO = ("Linking cells needs software that cannot share All-Well's own Python, so it is installed separately, once "
         "per computer.")
INSTALL_HELP = ("Install Miniforge (conda-forge.org/download) if you do not have it. Open {terminal}, paste these "
                "commands and press Enter. The download is large.")
CHOOSE_HELP = "The last command prints a path. Paste it here, or choose the file or the allwell-tracking folder."
TEST_HELP = "Downloads two linking models (about 140 MB) and links a small made-up example."
FILE_TITLE = "Choose the Python for local tracking"


def install_help() -> str:
    return INSTALL_HELP.format(terminal="Miniforge Prompt from the Start menu" if _IS_WINDOWS else "Terminal")


def path_placeholder() -> str:
    """What the path field reads while it is empty."""
    if _IS_WINDOWS:
        return r"C:\Users\you\miniforge3\envs\allwell-tracking\python.exe"
    return "~/miniforge3/envs/allwell-tracking/bin/python"


def file_filter() -> str:
    return "Python (python.exe)" if _IS_WINDOWS else "All files (*)"


NO_PATH = "Choose the Python in step 2."
CHECKING = "Checking this Python…"
HAS_SOFTWARE = "This Python has the tracking software. Press Download and test."
READY = "Local tracking is ready."
UNTESTED = "Local tracking is ready, but has not been tested. Press Download and test."

_REINSTALL = "Run the commands in step 1 again, then choose the Python they print."
_FIND_OUT = "Press Download and test to find out whether it works."
_DOWNLOAD = "Press Download and test."
_OTHER = "Choose another Python in step 2."
_RETRY = "Press Download and test to try again."

#: What to do about each problem code, said after its fact. ``unset`` has its own status line, and the dialog cannot be
#: opened when ``unsupported``.
HINTS: dict[str, str] = {
    **dict.fromkeys(("package_missing", "import_failed", "ilp_missing", "ilp_failed", "wrong_version"), _REINSTALL),
    **dict.fromkeys(("package_version", "ilp_version"), _FIND_OUT),
    **dict.fromkeys(("weights_missing", "model_missing", "volume_model_missing"), _DOWNLOAD),
    "wrong_arch": "Install the Apple Silicon version of Miniforge, then repeat step 1.",
    **dict.fromkeys(("missing_file", "no_python_in_folder", "not_python", "could_not_start", "timeout",
                     "check_failed"), _OTHER),
    "download_failed": "Check the internet connection, then try again.",
    **dict.fromkeys(("selftest_failed", "test_timeout", "cancelled"), _RETRY),
}

#: Results that do not replace a saved path: the chosen file is no Python this computer can track with at all.
NOT_SAVED = frozenset({"missing_file", "no_python_in_folder", "not_python", "could_not_start", "timeout",
                       "check_failed", "wrong_arch", "wrong_version", "cancelled"})
#: Problems that leave *Download and test* worth pressing.
_CAN_TEST = frozenset({"weights_missing", "package_version"})


def status_text(state: tec.LocalTrackingState) -> tuple[str, str | None]:
    """The status line and its tone."""
    if state.checking:
        return CHECKING, None
    result = state.result
    if result is None or (result.problem is not None and result.problem.code == "unset"):
        return NO_PATH, None
    problem = result.problem
    if problem is None:
        if result.self_test == "passed":
            return READY, text_roles.SUCCESS
        return UNTESTED, text_roles.ATTENTION
    if problem.code == "weights_missing":
        return HAS_SOFTWARE, None
    tone = text_roles.ATTENTION if problem.code == "package_version" else text_roles.FAILURE
    return f"{fact(problem)} {HINTS.get(problem.code, '')}".strip(), tone


def _mono_box(parent: QWidget) -> QPlainTextEdit:
    box = QPlainTextEdit(parent)
    box.setReadOnly(True)
    box.setFont(QFontDatabase.systemFont(QFontDatabase.FixedFont))
    return box


class _Store(dc.DialogStore):
    """The dialog's store, which also says when the path field commits: the field writes on Enter or on leaving it,
    including the same text again."""

    def __init__(self, state, intents, on_path) -> None:
        super().__init__(state, "loctrack", intents)
        self._on_path = weakref.WeakMethod(on_path)

    def write(self, path: str, value) -> None:
        super().write(path, value)
        fn = self._on_path()
        if path == "loctrack.path" and fn is not None:
            fn()


class LocalTrackingDialog(QDialog):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Local tracking")
        dialog_chrome.size_within_screen(self, 640, 700)
        self._saved_at_open = tracking_local.saved_python()
        form = getattr(parent, "_form_state", None)
        self._form_result_at_open = getattr(form, "track_local_result", None)
        self._checked: LocalTracking | None = None
        self._tested = False

        self._state = tec.LocalTrackingState()
        self._binder = Binder(_Store(self._state, {
            "copy": self._on_copy, "browse": self._on_browse, "test": self._on_test, "close": self.reject},
            self._on_path_committed))
        ref = weakref.ref(self)

        def deliver(result: LocalTracking) -> None:
            dialog = ref()
            if dialog is not None and shiboken6.isValid(dialog):
                dialog._on_checked(result)

        self._check = tracking_local.LocalTrackingCheck(deliver)
        self.destroyed.connect(self._check.drop)
        self._copied_timer = QTimer(self)
        self._copied_timer.setSingleShot(True)
        self._copied_timer.setInterval(2000)
        self._copied_timer.timeout.connect(self._forget_copied)

        layout = dialog_chrome.frame(self, "Local tracking")
        layout.addWidget(text_roles.help_text(INTRO, self))
        layout.addWidget(self._build_install_card())
        layout.addWidget(self._build_choose_card())
        layout.addWidget(self._build_test_card(), 1)
        foot, bound = render_foot(self, [tec.CLOSE, tec.TEST], self._binder)
        self._foot = foot
        self._test_btn = bound["loctrack_test"].widget
        self._close_btn = bound["loctrack_close"].widget
        layout.addWidget(foot)
        self._binder.after_refresh(self._sync)

        #: The path the field was last committed with.
        self._committed = ""
        if self._saved_at_open:
            self._commit(self._saved_at_open, force=True)
        else:
            self._binder.refresh()

    # ── building ──────────────────────────────────────────────────────────
    def _control(self, spec, parent: QWidget) -> QWidget:
        widget, adapter = build_control(spec, parent, store=self._binder.store)
        self._binder.attach(spec, widget, adapter)
        if spec.kind == "action":
            widget.setAutoDefault(False)      # Enter is the primary's, never a button in the body
        return widget

    def _build_install_card(self) -> Card:
        card = Card("1. Install the tracking software", self)
        card.body().addWidget(text_roles.help_text(install_help(), card))
        self._commands = _mono_box(card)
        self._commands.setPlainText("\n".join(install_commands()))
        card.body().addWidget(self._commands)
        self._copy_btn = self._control(tec.COPY, card)
        card.body().addWidget(self._copy_btn, 0, Qt.AlignLeft)
        return card

    def _build_choose_card(self) -> Card:
        card = Card("2. Choose its Python", self)
        card.body().addWidget(text_roles.help_text(CHOOSE_HELP, card))
        row = QHBoxLayout()
        row.addWidget(text_roles.field_label("Python", card))
        self._path_edit = self._control(tec.PATH, card)
        self._path_edit.setPlaceholderText(path_placeholder())
        row.addWidget(self._path_edit, 1)
        self._browse_btn = self._control(tec.BROWSE, card)
        row.addWidget(self._browse_btn)
        card.body().addLayout(row)
        return card

    def _build_test_card(self) -> Card:
        card = Card("3. Download the models and test", self)
        card.body().addWidget(text_roles.help_text(TEST_HELP, card))
        self._status_lbl = text_roles.body("", card)
        self._status_lbl.setWordWrap(True)
        self._status_lbl.setTextInteractionFlags(Qt.TextSelectableByMouse)
        card.body().addWidget(self._status_lbl)
        card.body().addStretch(1)
        return card

    # ── the path ──────────────────────────────────────────────────────────
    def _blocked(self) -> bool:
        result = self._state.result
        return result is not None and result.problem is not None and result.problem.code not in _CAN_TEST

    def _commit(self, text: str, *, force: bool = False) -> None:
        """Take *text* as the chosen Python: check it, and save it once the check says it is one. A path that is
        already checked and can be tested is left alone, so that Enter in the field starts nothing."""
        path, problem = normalise_python(text)
        state = self._state
        if not force and path == self._committed and not self._blocked():
            state.path = path
            self._binder.refresh()
            return
        self._committed = state.path = path
        self._check.drop()
        state.checking, state.result = False, None
        if not path:
            tracking_local.save_python("")
        elif problem or (problem := static_problem(path)):
            state.result = LocalTracking(path, problem)
        else:
            state.checking = True
            self._check.start(path)
        self._binder.refresh()

    def _on_path_committed(self) -> None:
        self._commit(self._state.path)

    def _on_checked(self, result: LocalTracking) -> None:
        state = self._state
        state.checking, state.result = False, result
        if result.problem is None or result.problem.code not in NOT_SAVED:
            tracking_local.save_python(result.path)
            self._checked = result
        self._binder.refresh()

    def _on_browse(self) -> None:
        folder = os.path.dirname(self._state.path)
        start = folder if folder and os.path.isdir(folder) else os.path.expanduser("~")
        path, _ = QFileDialog.getOpenFileName(self, FILE_TITLE, start, file_filter(),
                                              options=QFileDialog.Option.DontResolveSymlinks)
        if path:
            self._commit(path, force=True)

    # ── the other buttons ─────────────────────────────────────────────────
    def _on_copy(self) -> None:
        QApplication.clipboard().setText("\n".join(install_commands()))
        self._state.copied = True
        self._copied_timer.start()

    def _forget_copied(self) -> None:
        self._state.copied = False
        self._binder.refresh()

    def _on_test(self) -> None:
        """Download the models and run the test."""

    # ── what the controls show ────────────────────────────────────────────
    def _sync(self) -> None:
        text, tone = status_text(self._state)
        self._status_lbl.setText(text)
        text_roles.set_role(self._status_lbl, text_roles.BODY, tone=tone)

    # ── the window ────────────────────────────────────────────────────────
    @property
    def changed(self) -> bool:
        """Whether the form should check this computer again: the saved path differs, a download ran, or a check here
        answered something else than the form last heard."""
        if self._tested or tracking_local.saved_python() != self._saved_at_open:
            return True
        return self._checked is not None and self._checked != self._form_result_at_open

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt's name
        # Enter in the path field has committed it by the time it arrives here; it must not press the primary button.
        if event.key() in (Qt.Key_Return, Qt.Key_Enter) and self.focusWidget() is self._path_edit:
            return
        super().keyPressEvent(event)

    def showEvent(self, event) -> None:  # noqa: N802 - Qt's name
        super().showEvent(event)
        dialog_chrome.fit_to_content(self, width=self.width(), grow_only=True)

    def done(self, code: int) -> None:  # Qt override
        """However the window ends, a check still running is told to end."""
        self._check.drop()
        self._copied_timer.stop()
        super().done(code)
