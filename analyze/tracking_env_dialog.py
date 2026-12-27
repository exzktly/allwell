"""The *Local tracking* dialog: install the software that links cells on this computer, choose its Python, then
download the linking models and test.

Opened from the *Track cells* card (``analyze.tracking_section``), which re-checks this computer when :attr:`changed`
is true afterwards. The check of a chosen Python runs off the UI thread (``analyze.tracking_local.LocalTrackingCheck``)
and both it and a download and test are told to end their child processes when the dialog closes, without waiting for
them: the worker threads end them. Ships with the Tracking feature
(``profiles/full.toml``).
"""

from __future__ import annotations

import os
import threading
import time
import weakref

import shiboken6
from PySide6.QtCore import QMimeData, QPoint, Qt, QTimer
from PySide6.QtGui import QTextBlockFormat, QTextCursor
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QPlainTextEdit,
    QScrollArea,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from analyze import dialog_controls as dc
from analyze import tracking_env_controls as tec
from analyze import tracking_local
from core.worker_bridge import run_off_thread
from services import tracking_env
from services.tracking_env import (
    LocalTracking,
    Problem,
    SetupResult,
    fact,
    install_commands,
    normalise_python,
    static_problem,
)
from ui import dialog_chrome, text_roles, theme
from ui.controls.binding import Binder
from ui.controls.build import build_control, render_foot
from widgets import form_registry
from widgets.breaking_label import BreakingLabel
from widgets.card import Card
from widgets.page_scroll_area import PageScrollArea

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
PRESS_ENTER = "Press Enter to check this Python."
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
    "selftest_unsaved": "Choose a Python in an environment you can write to, in step 2.",
    **dict.fromkeys(("selftest_failed", "test_timeout", "cancelled"), _RETRY),
}

#: Results that do not replace a saved path: the chosen file is no Python this computer can track with at all.
NOT_SAVED = frozenset({"missing_file", "no_python_in_folder", "not_python", "could_not_start", "timeout",
                       "check_failed", "wrong_arch", "wrong_version", "cancelled"})
#: Lines of the download's and the test's output that are kept, and the fewest the box has room for.
_LOG_LINES = 500
_LOG_SHOWN = 6
#: How long the typed or pasted text must be still before a path in it is taken.
_PAUSE_MS = 600
#: How long a scroll waits for the window and its cards to take their new sizes.
_SETTLE_MS = 50


def _problem_text(problem: Problem) -> str:
    return f"{fact(problem)} {HINTS.get(problem.code, '')}".strip()


def status_text(state: tec.LocalTrackingState, seconds: int = 0) -> tuple[str, str | None]:
    """The status line and its tone. *seconds* is how long the running stage has taken."""
    if state.stage:
        text = tec.STAGES[state.stage]
        return (text if state.stage == "check" else f"{text} {seconds // 60}:{seconds % 60:02d}"), None
    if state.unchecked:
        return PRESS_ENTER, None
    if state.failure is not None:
        return _problem_text(state.failure), text_roles.FAILURE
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
    return _problem_text(problem), tone


def _mono_box(box):
    """A read-only box in the theme's fixed-pitch face (the theme's ``#MonoBox`` rule)."""
    box.setReadOnly(True)
    box.setObjectName("MonoBox")
    return box


def _card(title: str, parent: QWidget) -> Card:
    """A card whose heading wraps: a step's name in one line is wider than a phone."""
    card = Card(parent=parent)
    heading = text_roles.section_heading(title, card)
    heading.setWordWrap(True)
    card.body().addWidget(heading)
    return card


class _CommandBox(QTextEdit):
    """The commands, one paragraph each with a gap between them, so that where one wraps it does not run into the next.
    The gap is the paragraph's margin, not a character: what is selected and copied is the lines alone. As tall as its
    text is at its width: no empty space under three commands, and none of them cut off."""

    def __init__(self, parent: QWidget, commands: tuple[str, ...]) -> None:
        super().__init__(parent)
        self.setAcceptRichText(False)
        self.setPlainText("\n".join(commands))
        gap = QTextBlockFormat()
        gap.setBottomMargin(theme.Spacing.md)
        cursor = QTextCursor(self.document())
        for _command in commands[:-1]:
            cursor.mergeBlockFormat(gap)
            cursor.movePosition(QTextCursor.NextBlock)
        # The text's height also changes with no resize of the box: a new type size, or the same commands wrapping
        # differently. A resize alone grew the box (the scroll bar that appears relays it out) but never shrank it,
        # so smaller type left empty space under the commands until something else happened to resize the window.
        self.document().documentLayout().documentSizeChanged.connect(
            lambda _size: QTimer.singleShot(0, self, self._fit_height))

    def createMimeDataFromSelection(self) -> QMimeData:  # noqa: N802 - Qt's name
        data = QMimeData()                 # plain text alone: a rich paste would carry the margins along
        data.setText(self.textCursor().selection().toPlainText())
        return data

    def _fit_height(self) -> None:
        # From the contents rectangle, which follows a resize at once; the viewport follows it an event later.
        frame = self.height() - self.contentsRect().height()
        wanted = int(self.document().size().height()) + frame + 1
        if wanted != self.minimumHeight() or wanted != self.maximumHeight():
            self.setFixedHeight(wanted)

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt's name
        super().resizeEvent(event)
        # After the event loop turns: inside the event the document may still hold the lines of the old width.
        QTimer.singleShot(0, self, self._fit_height)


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
        #: A check here found that the saved Python cannot be used, so the form should look too.
        self._saved_unusable = False
        #: The window has ended: the field, which can still report that it lost the focus, commits nothing now.
        self._closed = False
        self._form = weakref.ref(parent) if parent is not None else None
        #: The event of every download and test this window started, set when it closes or is deleted.
        self._cancels: list[threading.Event] = []
        self._job = None
        self._stage_started = 0.0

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
        cancels = self._cancels
        self.destroyed.connect(lambda *_: [event.set() for event in cancels])
        self._clock = QTimer(self)
        self._clock.setInterval(1000)
        self._clock.timeout.connect(self._tick)
        self._copied_timer = QTimer(self)
        self._copied_timer.setSingleShot(True)
        self._copied_timer.setInterval(2000)
        self._copied_timer.timeout.connect(self._forget_copied)
        self._pause_timer = QTimer(self)
        self._pause_timer.setSingleShot(True)
        self._pause_timer.setInterval(_PAUSE_MS)
        self._pause_timer.timeout.connect(self._on_text_still)

        layout = dialog_chrome.frame(self, "Local tracking")
        # What is between the title and the foot scrolls: three cards and a log are taller than a small screen.
        self._scroll = PageScrollArea(self)
        self._scroll.setFrameShape(QScrollArea.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        content = QWidget(self._scroll)
        cards = QVBoxLayout(content)
        cards.setContentsMargins(0, 0, 0, 0)
        cards.setSpacing(theme.Spacing.md)
        cards.addWidget(text_roles.help_text(INTRO, content))
        cards.addWidget(self._build_install_card(content))
        cards.addWidget(self._build_choose_card(content))
        cards.addWidget(self._build_test_card(content), 1)
        self._scroll.setWidget(content)
        layout.addWidget(self._scroll, 1)
        # On a phone the whole window scrolls (``ui/phone_window``), so this area inside it must not.
        form_registry.register(self._scroll, self._scroll.set_unscrolled, adapt_on_register=True)
        foot, bound = render_foot(self, [tec.CLOSE, tec.TEST], self._binder)
        self._foot = foot
        self._test_btn = bound["loctrack_test"].widget
        self._close_btn = bound["loctrack_close"].widget
        layout.addWidget(foot)
        self._path_edit.setFocus()             # where the printed path is pasted
        self._path_edit.returnPressed.connect(self._on_return)
        # Typing and pasting, not what the window writes there itself.
        self._path_edit.textEdited.connect(lambda _text: self._pause_timer.start())
        self._binder.after_refresh(self._sync)

        #: The path the field was last committed with.
        self._committed = ""
        self._see_run()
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

    def _build_install_card(self, parent: QWidget) -> Card:
        card = _card("1. Install the tracking software", parent)
        card.body().addWidget(text_roles.help_text(install_help(), card))
        self._commands = _mono_box(_CommandBox(card, install_commands()))
        card.body().addWidget(self._commands)
        self._copy_btn = self._control(tec.COPY, card)
        card.body().addWidget(self._copy_btn, 0, Qt.AlignLeft)
        return card

    def _build_choose_card(self, parent: QWidget) -> Card:
        card = _card("2. Choose its Python", parent)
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

    def _build_test_card(self, parent: QWidget) -> Card:
        card = _card("3. Download the models and test", parent)
        card.body().addWidget(text_roles.help_text(TEST_HELP, card))
        self._status_lbl = BreakingLabel(card)
        text_roles.set_role(self._status_lbl, text_roles.BODY)
        self._status_lbl.setWordWrap(True)
        self._status_lbl.selectable()
        card.body().addWidget(self._status_lbl)
        self._log = _mono_box(QPlainTextEdit(card))
        self._log.setMaximumBlockCount(_LOG_LINES)
        self._log.setMinimumHeight(self._log.fontMetrics().lineSpacing() * _LOG_SHOWN)
        self._log.setVisible(False)
        card.body().addWidget(self._log, 1)
        card.body().addStretch(0)
        return card

    # ── the path ──────────────────────────────────────────────────────────
    def _blocked(self) -> bool:
        result = self._state.result
        return result is not None and result.problem is not None and result.problem.code not in tec.CAN_TEST

    def _commit(self, text: str, *, force: bool = False) -> None:
        """Take *text* as the chosen Python: check it, and save it once the check says it is one. The path already
        committed is left alone: the field also says it has finished each time the focus leaves it."""
        if self._closed:
            return
        path, problem = normalise_python(text)
        state = self._state
        state.unchecked = False
        if not force and path == self._committed:
            state.path = path
            self._binder.refresh()
            return
        self._committed = state.path = path
        self._check.drop()
        state.failure = None
        state.checking, state.result = False, None
        if not path:
            tracking_local.save_python("")
        elif problem or (problem := static_problem(path)):
            state.result = LocalTracking(path, problem)
            self._heard(state.result)
        else:
            state.checking = True
            self._check.start(path)
        self._binder.refresh()

    def _on_return(self) -> None:
        """Enter on the path already checked asks again only if that Python could not be used (the commands may have
        been run since); one that can be tested is left alone, so that Enter starts nothing."""
        path, _problem = normalise_python(self._path_edit.text())
        if path == self._committed and self._blocked():
            self._commit(path, force=True)

    def _on_text_still(self) -> None:
        """The text has not changed for a moment, as after a paste: take it if it names a file. Text that does not is
        probably half typed, so no error is shown for it. Nothing here writes to the field, which keeps the text and the
        cursor as they are."""
        path, problem = normalise_python(self._path_edit.text())
        if path and path != self._committed and problem is None and static_problem(path) is None:
            self._commit(path)
            return
        self._state.unchecked = bool(path) and path != self._committed
        self._binder.refresh()

    def _on_path_committed(self) -> None:
        self._commit(self._state.path)

    def _on_checked(self, result: LocalTracking) -> None:
        state = self._state
        state.checking, state.result = False, result
        if result.problem is None or result.problem.code not in NOT_SAVED:
            tracking_local.save_python(result.path)
            self._checked = result
        self._heard(result)
        self._binder.refresh()

    def _heard(self, result: LocalTracking) -> None:
        if result.problem is not None and result.path == tracking_local.saved_python():
            self._saved_unusable = True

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

    # ── download and test ─────────────────────────────────────────────────
    def _on_test(self) -> None:
        """Download the models with the chosen Python and run the test, off the UI thread."""
        self._see_run()                        # a queued run may have started since the clock last looked
        state = self._state
        if state.stage or tec.test_reason(self._binder.store):
            return                             # the press refreshes the controls, which say why
        path, cancel = state.path, threading.Event()
        self._cancels.append(cancel)
        self._tested = True
        state.failure = None
        self._log.clear()
        self._log.setVisible(False)
        self._enter_stage("download")
        ref = weakref.ref(self)

        def heard(method: str, *args) -> None:
            dialog = ref()
            # A closed window's event is set, so nothing its worker still says reaches it.
            if dialog is not None and shiboken6.isValid(dialog) and not cancel.is_set():
                getattr(dialog, method)(*args)

        def work(reporter) -> SetupResult:
            return tracking_env.download_and_test(
                path, cancel=cancel, on_stage=lambda name: reporter.stage(f"stage:{name}"),
                on_line=lambda line: reporter.stage(f"line:{line}"))

        self._job = run_off_thread(work, on_done=lambda result: heard("_on_finished", path, result),
                                   on_failed=lambda message: heard("_on_raised", path, message),
                                   on_stage=lambda said: heard("_on_said", said))

    def _enter_stage(self, stage: str) -> None:
        self._state.stage = stage
        self._stage_started = time.monotonic()
        self._reveal()

    def _on_said(self, said: str) -> None:
        kind, _sep, value = said.partition(":")
        if kind == "stage":
            self._enter_stage(value)
            self._binder.refresh()
            return
        first = self._log.isHidden()
        self._log.appendPlainText(value)
        if first:
            self._log.setVisible(True)
            self._reveal()

    def _on_finished(self, path: str, result: SetupResult) -> None:
        self._state.stage = ""
        if result.problem is None:
            self._on_checked(result.status)
        else:
            self._fail(path, result.problem)
        self._show_log_end()

    def _show_log_end(self) -> None:
        """The last lines say how it ended: keep them in the box's view after the status above has grown."""
        QTimer.singleShot(0, self, self._scroll_log_to_end)

    def _scroll_log_to_end(self) -> None:
        bar = self._log.verticalScrollBar()
        bar.setValue(bar.maximum())

    def _on_raised(self, path: str, message: str) -> None:
        stage, self._state.stage = self._state.stage, ""
        problem = None
        if stage == "download":
            problem = Problem("download_failed", {"reason": message})
        elif stage == "test":
            problem = Problem("selftest_failed", {"mode": "the test itself", "reason": message})
        self._fail(path, problem)
        self._show_log_end()

    def _fail(self, path: str, problem: Problem | None) -> None:
        """Say how it failed, and check the Python again so that what the window offers stays true."""
        state = self._state
        state.failure, state.checking = problem, True
        self._check.start(path)
        self._binder.refresh()
        self._reveal()

    # ── what the controls show ────────────────────────────────────────────
    def _see_run(self) -> None:
        """Whether a run is going on this computer: the run that is going, not the present choice under *Run on*."""
        form = self._form() if self._form is not None else None
        self._state.local_run = bool(getattr(form, "_running", False)) and not getattr(form, "_run_remote", False)

    def _tick(self) -> None:
        self._see_run()
        self._binder.refresh()

    def _sync(self) -> None:
        state = self._state
        text, tone = status_text(state, int(time.monotonic() - self._stage_started))
        self._status_lbl.setText(text)
        text_roles.set_role(self._status_lbl, text_roles.BODY, tone=tone)
        self._foot.setDisabledReason("" if state.stage else tec.test_reason(self._binder.store) or "")
        self._fit()

    def _fit(self) -> None:
        """Grow the window, once the event loop turns, to what the cards need, as far as the screen allows."""
        if self.isVisible():
            QTimer.singleShot(0, self, self._grow)

    def _grow(self) -> None:
        viewport, content = self._scroll.viewport(), self._scroll.widget()
        short = content.layout().totalHeightForWidth(viewport.width()) - viewport.height()
        if short > 0:
            room = self.screen().availableGeometry().height() - 2 * theme.Spacing.xl
            self.resize(self.width(), max(self.height(), min(self.height() + short, room)))

    def _reveal(self) -> None:
        """Where the window is too short for everything, bring what a download says into view."""
        self._fit()
        # Later than the growth above and the scroll area's own answer to it, which arrive as further events.
        QTimer.singleShot(_SETTLE_MS, self, self._show_progress)

    def _show_progress(self) -> None:
        # The log first, then the status: where both do not fit, the status line is the one kept in view.
        # Not ``ensureWidgetVisible``: for a text box it shows the cursor's rectangle and not the box.
        area = self._scroll.scroller()
        content, bar = area.widget(), area.verticalScrollBar()
        for shown in (self._log, self._status_lbl):
            if not shown.isHidden():
                top = shown.mapTo(content, QPoint(0, 0)).y()
                lowest = top + shown.height() - area.viewport().height()
                bar.setValue(min(max(bar.value(), lowest), top))

    # ── the window ────────────────────────────────────────────────────────
    @property
    def changed(self) -> bool:
        """Whether the form should check this computer again: the saved path differs, a download ran, a check here found
        that the saved Python cannot be used, or one answered something else than the form last heard."""
        if self._tested or self._saved_unusable or tracking_local.saved_python() != self._saved_at_open:
            return True
        return self._checked is not None and self._checked != self._form_result_at_open

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt's name
        # Enter in the path field has committed it by the time it arrives here; it must not press the primary button.
        if event.key() in (Qt.Key_Return, Qt.Key_Enter) and self.focusWidget() is self._path_edit:
            return
        super().keyPressEvent(event)

    def showEvent(self, event) -> None:  # noqa: N802 - Qt's name
        super().showEvent(event)
        self._clock.start()
        self._fit()

    def done(self, code: int) -> None:  # Qt override
        """However the window ends (Cancel, Close, Esc, its own close), a check or a download still going is told to
        end. Nothing waits for it here, which would freeze the window. A path whose check had not answered is saved:
        the form's own check says what is wrong with it."""
        state = self._state
        if not self._closed and state.checking and static_problem(state.path) is None:
            tracking_local.save_python(state.path)
        self._closed = True
        self._pause_timer.stop()
        for event in self._cancels:
            event.set()
        self._check.drop()
        self._clock.stop()
        self._copied_timer.stop()
        super().done(code)
