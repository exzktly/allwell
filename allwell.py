"""
allwell.py
-----------
Composition root for the All-Well application (PySide6).

Tabs:
  * Review  - ReviewApp (from review package runtime)
  * Analyze - AnalyzeTab (from analyze/tab.py)

Run:
    python allwell.py [--data_dir /path/to/results]
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path
import html as _htmllib
import re
import logging as _logging

# Startup diagnostics FIRST — before PySide6 — so a silent launch failure (a
# native crash in the Qt DLL import, a Qt platform-plugin abort, or a cold-cache
# matplotlib font-scan hang) leaves a trail on disk instead of an empty terminal.
# See startup.boot_diag: it truncates a per-launch log and arms faulthandler onto it.
from startup import boot_diag as _boot_diag
_boot_diag.arm_faulthandler()
_boot_diag.install_excepthook()
_boot_diag.boot(f"start pid={__import__('os').getpid()} python={sys.version.split()[0]} platform={sys.platform}")
# Exported for every child process (the remote bootstrap records it, with
# whether the file exists, in its own log), so a crash log that is not where it
# is expected can be traced from a file the user can find.
__import__("os").environ["ALLWELL_BOOT_LOG"] = str(_boot_diag.log_path())
# Marks this process, and every process it starts on this machine, as the
# desktop app: only then do the pipeline's scratch and scan cache live in the
# app's folder. A pipeline on a remote host never sees it and keeps its old
# folders (util.state_dir.on_the_desktop).
__import__("os").environ["ALLWELL_DESKTOP"] = "1"
_boot_diag.boot(f"boot log: {_boot_diag.log_path()}")

_boot_diag.boot("importing PySide6 (Qt DLLs) …")
from PySide6.QtCore import QEvent, QObject, Qt, QTimer, QRectF
from PySide6.QtGui import (
    QBrush, QColor, QDesktopServices, QIcon, QKeySequence, QPainter, QPen, QPixmap, QRadialGradient,
    QShortcut, QTextDocument,
)
from PySide6.QtWidgets import (
    QApplication, QComboBox, QFileDialog, QFrame, QHBoxLayout, QLabel, QMainWindow, QMessageBox,
    QStyleOptionComboBox, QTextBrowser, QTextEdit as _QTextEdit, QVBoxLayout, QWidget,
)
_boot_diag.boot("PySide6 imported OK")

from ui import help_topics
from ui import theme as theme_v2
from core.log_view import append_entry, entries_text, log_formatter
from core.open_datasets import WindowRecord
from core.panes import pane_index
from core.worker_bridge import arm_exit_past_running_threads, end_past_running_jobs
from core import gui_busy as _gui_busy
from core import user_activity as _user_activity
from version import __version__ as _APP_VERSION
from widgets.brand_tile import BrandTile
from widgets.icon_button import IconButton
from core.safe import swallow, swallowed

# Pixel geometry for this module's controls. Named rather than written
# inline so the number is stated once and a reader can see what it sizes
# (ARCHITECTURE §8: never hardcode a pixel size at a call site).
_WINDOW_MIN_W = 1100
_WINDOW_MIN_H = 800

# Global tab-scoped debug toggles.
REVIEW_TAB_DEBUG = False
ANALYZE_TAB_DEBUG = False
REVIEW_BAR_DEBUG = False
REVIEW_SCATTER_DEBUG = False
REVIEW_IMAGE_DEBUG = False
REVIEW_IMAGE_LOAD_DEBUG = False
REVIEW_IMAGE_CHANNEL_SWITCH_DEBUG = False
MOVIE_MONTAGE_LOAD_DEBUG = False
CELL_GATING_DEBUG = False


def _save_review_before_close(review) -> None:
    """Write everything the Review pane holds unsaved, as the window closes (``review/core/window_close.py``)."""
    if review is None or not hasattr(review, "_persistence"):
        return
    # start-up: deferred so that the program starts sooner
    from review.core.window_close import save_before_close
    save_before_close(review)


#: The Application Log drawer's share of the window's height. Most of it: the
#: drawer is opened to read the log, and at 0.4 it showed a handful of entries.
LOG_DRAWER_HEIGHT_FRACTION = 0.7

#: What the window says while a close waits for a stopped run to let go of what it holds.
CLOSE_WAIT_NOTICE = ("Stopping the Analyze run before closing — waiting for it to release "
                     "its remote job and files (up to 25 s).")


def _stop_analyze_runner(analyze, notice=None) -> None:
    """Stop an in-flight pipeline run on the Analyze pane at app close.

    ``AnalyzeTab`` is mounted as a *child* widget, so in Qt its own
    ``closeEvent`` never fires — quitting mid-run therefore orphaned the local
    pipeline subprocess (and its process group) and, for a remote run, killed
    the worker thread before its cleanup ``finally`` could ``scancel`` the SLURM
    job / remove the remote staging + local scratch (audit L1). The app root's
    ``closeEvent`` calls this so the runner is stopped from a live top-level
    window instead.

    The bounded wait that follows the stop blocks the GUI thread, so before it
    starts *notice* (when given) is called with :data:`CLOSE_WAIT_NOTICE` and
    may return a callable that takes the notice down again once the wait ends.
    The close passes :meth:`AllWellApp._show_close_notice`; without one the
    window simply sat unresponsive for up to the wait's 25 s with nothing on
    screen saying why.
    """
    if analyze is None:
        return
    # Stop the self-rescheduling log poller re-arming its QTimer (audit L2).
    try:
        analyze._alive = False
    except Exception:
        swallowed()
    runner = getattr(analyze, "_runner", None)
    if runner is None:
        return
    try:
        # A run that is winding down after Suspend is left to finish: the
        # pipeline suspends itself when the app goes (`watch_parent`), while a
        # Stop here is a hard kill that throws away the wells in flight — the
        # work Suspend was pressed to keep.
        #
        # Keyed on `is_busy`, not `is_running`: the subprocess does not exist
        # yet while the input is still uploading, and a close then stopped
        # nothing. And the stop is *waited for*, bounded — the remote kill and
        # `scancel` run on a daemon thread that the interpreter would otherwise
        # end before its ssh reached the host, leaving the SLURM job running.
        busy = getattr(runner, "is_busy", None)
        if busy is None:
            busy = getattr(runner, "is_running", False)
        if busy and not getattr(runner, "was_suspended", False):
            runner.stop()
            wait = getattr(runner, "wait_for_teardown", None)
            if callable(wait):
                _wait_with_notice(wait, notice)
    except Exception:
        swallowed()


#: What the window says while a close gives back the nodes the user kept granted (Manage Remotes → Request a node).
GRANTED_CLOSE_NOTICE = "Releasing the granted node(s) before closing (up to 10 s)."


def _release_granted_nodes(notice=None) -> None:
    """Give back every node this window asked for (``services.remote_hold.release_all``), so a node kept granted is
    never left billing after the app that asked for it has gone. Run after the Analyze run is stopped, so the run's own
    step is closed first. Does nothing, and shows no notice, when there is no granted node."""
    try:
        # start-up: deferred so that the program starts sooner
        from services.remote_hold import live_nodes, release_all

        if any(n.active for n in live_nodes()):
            _wait_with_notice(lambda: release_all("All-Well is closing"), notice, GRANTED_CLOSE_NOTICE)
    except Exception:
        swallowed()


def _wait_with_notice(wait, notice, text: str = CLOSE_WAIT_NOTICE) -> None:
    """Run the blocking *wait* with *notice* shown for its duration (see :func:`_stop_analyze_runner`)."""
    dismiss = None
    if notice is not None:
        try:
            dismiss = notice(text)
        except Exception:
            swallowed()
    try:
        wait()
    finally:
        if callable(dismiss):
            try:
                dismiss()
            except Exception:
                swallowed()


def _gh_slug(text: str) -> str:
    """GitHub-style heading slug — matches the anchors the README's TOC links to.

    Lower-case, drop everything except word chars / spaces / hyphens (so an
    em-dash in a heading collapses to the double hyphen GitHub produces), then
    spaces → hyphens.
    """
    s = _htmllib.unescape(text).strip().lower()
    s = re.sub(r"[^\w\s-]", "", s)
    return s.replace(" ", "-")


def _render_manual_html(md_text: str) -> str:
    """Render the README markdown to HTML with GitHub-slug heading anchors.

    Qt's ``QTextBrowser.setMarkdown`` keeps the table-of-contents' ``#slug`` link
    *targets* but emits no matching heading anchors, so every TOC / cross-ref link
    lands nowhere (the reported "links don't work"). Round-trip through a
    QTextDocument and inject an ``<a name="slug">`` at each heading so anchor
    navigation resolves.
    """
    doc = QTextDocument()
    doc.setMarkdown(md_text)
    html_text = doc.toHtml()

    def _inject(m):
        heading_text = re.sub(r"<[^>]+>", "", m.group(2))
        return f'{m.group(1)}<a name="{_gh_slug(heading_text)}"></a>{m.group(2)}{m.group(3)}'

    return re.sub(r"(<h[1-6][^>]*>)(.*?)(</h[1-6]>)", _inject, html_text, flags=re.S)


#: ``## <title>`` sections dropped from the *in-app* help manual — a running app
#: is already installed, so install/build instructions are noise in the drawer;
#: "Where to read next" points at repo docs that aren't shipped to the drawer.
_HELP_DROP_H2 = ("Install", "Building the macOS bundle", "Where to read next")
#: Contents-index link texts that belong to those dropped sections.
_HELP_DROP_TOC = set(_HELP_DROP_H2) | {
    "macOS pre-built app", "Running from source", "Windows (from source)"}


def _strip_install_help(md_text: str) -> str:
    """Remove the installation / build sections (and their Contents entries) from
    the in-app help manual. If the app launched it's already installed, so those
    instructions don't belong in the running app's help drawer."""
    h1_2 = re.compile(r"^#{1,2} ")
    h2 = re.compile(r"^## (.+?)\s*$")
    toc_head = re.compile(r"^## Contents\s*$", re.IGNORECASE)
    link = re.compile(r"\[([^\]]+)\]\(#[^)]*\)")
    lines = md_text.splitlines(keepends=True)
    out: list[str] = []
    i = 0
    in_contents = False
    while i < len(lines):
        line = lines[i]
        if toc_head.match(line):
            in_contents = True
        elif in_contents and h2.match(line):
            in_contents = False
        m = h2.match(line)
        if m and m.group(1).strip() in _HELP_DROP_H2:
            i += 1
            while i < len(lines) and not h1_2.match(lines[i]):
                i += 1
            continue
        # Drop Contents entries that link only to the dropped sections.
        if in_contents:
            texts = [t.strip() for t in link.findall(line)]
            if texts and all(t in _HELP_DROP_TOC for t in texts):
                i += 1
                continue
        out.append(line)
        i += 1
    return "".join(out)



class _ModeBarWidthSync(QObject):
    """Re-syncs the title bar whenever a mode's left panel is resized or toggled.

    Declared at module scope and parented to the window it reports to, rather
    than inside ``_install_mode_bar_sync`` closing over it: see
    ``tests/test_qt_subclasses_live_at_module_scope.py``.
    """

    def __init__(self, window) -> None:
        super().__init__(window)
        self._window = window

    def eventFilter(self, _obj, event) -> bool:  # Qt naming
        if event.type() in (QEvent.Resize, QEvent.Show, QEvent.Hide):
            self._window.sync_mode_bar()
        return False

def _log_line_tone(line: str) -> str:
    """Badge tone for one line formatted by the log drawer's handler.

    That handler's format is ``"<time>  <LEVEL>  <logger>  <message>"``, so the
    level is the second field — read from there rather than searched for, since
    a message is free to contain the word "ERROR" on a line that is not one.
    """
    parts = line.split(None, 2)
    level = parts[1] if len(parts) > 1 else ""
    if level in ("ERROR", "CRITICAL"):
        return "danger"
    if level == "WARNING":
        return "warn"
    return "accent"


class AllWellApp(QMainWindow):
    """Root window containing the Review and Analyze notebook tabs."""

    def __init__(self, data_path: Path | None = None, *,
                 start_in_phone_layout: bool = False) -> None:
        super().__init__()
        self.setWindowTitle("All-Well")
        self.resize(1640, 980)
        self.setMinimumSize(_WINDOW_MIN_W, _WINDOW_MIN_H)
        self._phone = None  # ui.phone_shell.PhoneShell, built in _build_ui
        self._analyze_phone = None  # analyze.phone_view.AnalyzePhoneView

        self._review: QWidget | None = None
        self._analyze: QWidget | None = None

        # Every page's rules join the application sheet before a single widget
        # is built. A pane sheet registered after the build re-applies the whole
        # sheet (``ui.component_qss.register_pane_sheet``), and each application
        # re-polishes every widget alive: three late registrations cost about
        # 11 of a 13-second launch. ``main`` has normally registered them
        # already, before its first ``setStyleSheet``; then this is a no-op.
        # start-up: deferred so that the program starts sooner
        from review import register_pane_sheets
        register_pane_sheets()

        self._build_ui()
        self._install_shortcuts()
        self._apply_stylesheet()
        self._restore_window_state()
        if self._phone is not None:
            # ``main`` scaled the tokens before this window was built, so every
            # widget already has phone-sized text; only the layout is left.
            if start_in_phone_layout:
                self._phone.set_on(True, restyle=False)
            self._phone.fit_window()
        # Defer the icon render — it builds 8 QPainter pixmaps and that
        # work was blocking first paint. Queue it after the event loop
        # picks up; the window briefly shows the default Qt icon, which
        # is fine.
        QTimer.singleShot(0, self._install_app_icon)

        if data_path is not None and self._review is not None:
            self._load_in_review_later(data_path, delay_ms=150)

    # ── UI construction ──────────────────────────────────────────────────
    def _apply_stylesheet(self) -> None:
        # Single source of truth for the app stylesheet — see ui/theme.py. The
        # active theme's tokens are already applied by ``main`` (via
        # ``theme.select_theme_from_env``) before this runs, so ``qss()`` here
        # reflects the selected theme (ALLWELL_THEME); default is grey.
        # Every page's own rules already joined the sheet in ``__init__``, before
        # the build: one that joins later re-applies the whole sheet (review D1).
        theme_v2.apply_app_stylesheet(QApplication.instance(), theme_v2.qss())

    def _build_ui(self) -> None:
        # start-up: deferred so that the program starts sooner
        from analyze.tab import AnalyzeTab
        from datasets.tab import DatasetsTab
        from review import ReviewApp

        root = QWidget(objectName="AppRoot")
        rl = QVBoxLayout(root)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(0)
        self.setCentralWidget(root)

        # Header bar — v2: BrandTile + wordmark + dataset chip + status dot +
        # action IconButtons (Open / Help). Per DECISIONS_NEEDED #4 we keep
        # the native frame, so this is the app-shell strip.
        header = QWidget(objectName="ShellHeader")
        hl = QHBoxLayout(header)
        hl.setContentsMargins(theme_v2.Spacing.md, theme_v2.Spacing.sm, theme_v2.Spacing.md, theme_v2.Spacing.sm)
        hl.setSpacing(theme_v2.Spacing.sm)
        hl.addWidget(BrandTile(side=24))
        title = QLabel("All-Well")
        title.setProperty("textRole", "pageTitle")
        hl.addWidget(title)

        # Phase 10 (B2): version pill next to wordmark.
        self._version_pill = QLabel(f"v{_APP_VERSION}")
        self._version_pill.setObjectName("VersionPill")
        # Brand pill. Reads the theme-swappable ``brand`` / ``brand_fg`` tokens.
        # No registered theme overrides either today — both ``blue`` and the
        # default ``grey`` leave it a transparent pill with white text — but the
        # tokens exist so a theme can recolour it without touching this builder.
        hl.addWidget(self._version_pill)
        self._header = header
        self._header_layout = hl

        hl.addSpacing(theme_v2.Spacing.md)
        # Review / Analyze / Datasets — the app's top-level interface switch.
        # It is a ``ModeBar``, not the ``SegmentedControl`` the rest of the app
        # uses for view toggles: these three are separate applications sharing a
        # window, and switching between them replaces the whole interface. Every
        # segment is a filled control at all times so the bar says that at rest,
        # rather than reading as a third strip of tabs (see widgets/mode_bar.py).
        # start-up: deferred so that the program starts sooner
        from widgets.mode_bar import ModeBar as _ModeBar
        self._mode_seg = _ModeBar()
        self._mode_seg.addSegment("Review", icon="eye", data="review")
        self._mode_seg.addSegment("Analyze", icon="sliders-horizontal", data="analyze")
        self._mode_seg.addSegment("Datasets", icon="boxes", data="datasets")
        # The rail's width is only the starting value, for the first paint:
        # ``sync_mode_bar`` then sizes the bar to what its segments need.
        self._mode_seg.setFixedWidth(theme_v2.Metrics.rail_w)
        hl.addWidget(self._mode_seg)

        hl.addStretch(1)

        # Every action in this cluster acts on the loaded dataset or on the
        # plots Review draws from it, so the cluster belongs to Review and to no
        # other mode. It is built here, where those handlers live, and then
        # mounted at this header row's right end (``_mount_review_actions``),
        # on the same line as the wordmark and version, so the page tabs in the
        # band below keep that band's full width;
        # ``_sync_review_actions`` takes it off screen in Analyze and Datasets,
        # where every one of them would be a control with nothing to act on.
        # The help button is deliberately NOT one of them — see below.
        self._review_actions = QWidget()
        ra = QHBoxLayout(self._review_actions)
        ra.setContentsMargins(0, 0, 0, 0)
        ra.setSpacing(theme_v2.Spacing.xs)

        # Phase 10 (B3): refresh action.
        self._refresh_btn = IconButton("refresh-cw")
        self._refresh_btn.setToolTip("Reload the active dataset")
        ra.addWidget(self._refresh_btn)

        # Global "presentation mode" toggle: flips every PlotCard in the app
        # between Screen (dark live-preview) and Publication (canonical
        # white-bg export). Per-card toggles still work; this is the master.
        # v2 default: Screen mode (dark live-preview). The Presentation
        # toggle still flips into Publication (canonical white-bg export).
        self._present_mode = "screen"
        self._present_btn = IconButton("image")
        self._present_btn.setCheckable(True)
        # Presentation mode is opt-in: unchecked (inactive) is the default Screen
        # (dark) look; checking it flips all plots to the Publication export look.
        self._present_btn.setChecked(False)
        self._present_btn.setToolTip("Presentation mode: toggle all plots screen ↔ publication")
        ra.addWidget(self._present_btn)

        # Copy analysis, reveal folder, storage and the two resets are not
        # icons in this cluster any more: they are *Dataset tools*, the last
        # group of the dataset menu at the head of the rail and a list behind
        # ⋯ in phone layout (``_dataset_tools``, ``ui/dataset_tools.py``).

        # The help drawer is the one control up here that is not about a loaded
        # dataset: it opens a manual documenting all three modes, and Analyze
        # and Datasets are exactly where a user is most likely to want it. So it
        # sits OUTSIDE ``_review_actions`` and is mounted after it, keeping the
        # band's rightmost slot in every mode while the cluster beside it comes
        # and goes. Left inside the cluster it inherited that gating and simply
        # vanished in the two modes with no other route to the drawer but
        # ``Ctrl+/``, which a user has no way to discover from an empty band.
        self._help_btn = IconButton("info")
        self._help_btn.setToolTip("Open the help drawer")

        self._storage_dialog = None

        # Remote node status, and the way into Manage Remotes, from every mode:
        # a granted node bills by the hour whichever pane is showing, and the
        # Analyze footer's "Manage remotes" link is out of sight everywhere
        # else. The dot is green for a node granted, yellow for one asked for
        # and not ready yet, grey for none (ui/remote_node_button.py).
        # start-up: deferred so that the program starts sooner
        from ui.remote_node_button import RemoteNodeButton
        self._remote_node_btn = RemoteNodeButton()
        # What an AI agent may use and do, and what it is doing: it is about the whole app, so it is here in every mode too.
        self._mcp_btn = IconButton("terminal-square",
                                   tooltip="MCP: connect Claude to All-Well, and decide what it may use and do")
        self._mcp = None  # its window's controller, built on first open
        self._help_drawer = None  # built lazily on first open
        self._help_content = None
        self._help_manual_view = None  # None in trimmed builds without the manual

        rl.addWidget(header)

        # Phase 11: the outer Review/Analyze QStackedWidget is gone — Analyze
        # now lives inside ReviewApp's central pane stack so that the
        # left rail (mode-seg + section nav + plate + saved) stays visible
        # in both modes. The mode-seg itself moved into ReviewApp's
        # sidebar above the SECTION header.
        self._central_host = QWidget()
        self._central_host.setObjectName("CentralHost")
        ch_layout = QVBoxLayout(self._central_host)
        ch_layout.setContentsMargins(0, 0, 0, 0)
        ch_layout.setSpacing(0)
        rl.addWidget(self._central_host, 1)

        self._review = ReviewApp(parent=None)
        self._review._app_state.dataset.window_record = WindowRecord()
        ch_layout.addWidget(self._review, 1)
        # Back-compat for code paths that read self._nb (legacy after the
        # outer-stack retirement) — point it at ReviewApp's central
        # pane stack so e.g. ``self._nb.setCurrentIndex(0)`` still means
        # "show Review".
        self._nb = self._review._central_pane_stack
        self._nb.currentChanged.connect(self._on_tab_change)
        self._review.modeChanged.connect(self._on_review_mode_changed)
        self._follow_review_loads()
        self._adopt_title_bar_controls()

        # The directory-name label that used to live in ReviewApp's
        # topbar is hidden; its slot now hosts the Review / Analyze
        # SegmentedControl (re-parented out of the outer header).
        try:
            self._review._dir_label.hide()
        except Exception:
            swallowed()  # was: pass (silent except)
        review_topbar = getattr(self._review, "_top_bar", None)
        if review_topbar is not None and review_topbar.layout() is not None:
            review_topbar.layout().insertWidget(0, self._mode_seg)
        self._mount_review_actions(header)
        # Window style W1 (ARCHITECTURE.md §8, *The window*): the shell's regions on the window's ground, the page a rounded
        # panel beside them, no dividing lines.
        # start-up: deferred so that the program starts sooner
        from ui import shell_frame
        shell_frame.install(self._review)

        self._analyze = AnalyzeTab(
            parent=None,
            on_pipeline_complete=self._on_analyze_pipeline_complete,
        )
        self._review.mountAnalyzePane(self._analyze)

        # Datasets pane — third top-level mode. Its own left rail lists the
        # dataset-level features; it has no well picker. A completed
        # concatenation hands its output to Review via _open_dataset_in_review;
        # the OME-TIFF converter hands its produced input folder to Analyze via
        # _open_dataset_in_analyze. The already-built AnalyzeTab is injected so
        # the Datasets pane's Job Queue page can queue and start Analyze runs
        # without datasets/tab.py importing analyze.tab.
        self._datasets = DatasetsTab(
            parent=None,
            on_open_in_review=self._open_dataset_in_review,
            on_show_in_review=self._show_result_in_review,
            on_open_in_analyze=self._open_dataset_in_analyze,
            on_reveal_analyze=self._reveal_analyze_pane,
            on_reveal_datasets=self._reveal_datasets_pane,
            analyze_controller=self._analyze,
        )
        self._review.mountDatasetsPane(self._datasets)
        if self._datasets.has_sample_datasets():
            # The dataset menu's "Sample datasets…"; the key is ``app_shell_view.SAMPLE_DATASETS_KEY``.
            self._review._ctx.widgets.register("_sample_datasets", self._datasets.show_sample_datasets)
        self._install_mode_bar_sync()
        # Noted from launch, so a recipe opening its result in Review can tell whether
        # someone is using the app before it moves the window.
        _user_activity.install()

        # Status bar v2: status / kbd hints / Log tray IconButton.
        # start-up: deferred so that the program starts sooner
        from widgets.kbd_hint import KbdHint as _KbdHint
        statusbar = QWidget(objectName="StatusBar")
        self._statusbar = statusbar
        sb_layout = QHBoxLayout(statusbar)
        sb_layout.setContentsMargins(theme_v2.Spacing.md, theme_v2.Spacing.xs,
                                     theme_v2.Spacing.md, theme_v2.Spacing.xs)
        sb_layout.setSpacing(theme_v2.Spacing.sm)
        # The embedded Review widget builds its own status strip
        # (status_view.build_bottom) with a "Ready." label + progress bar. That
        # duplicates this shell's bar — two stacked "Ready." lines. Adopt the
        # Review's live label + progress bar into this single bottom bar and hide
        # the inner strip, so status/progress show here and appear only once.
        self._status_lbl_app = getattr(self._review, "_status_lbl", None) \
            or QLabel("Ready.")
        self._status_lbl_app.setProperty("textRole", "label")
        sb_layout.addWidget(self._status_lbl_app)
        # The focused cell's chip, adopted for the same reason as the label.
        _focus_chip = getattr(self._review, "_focus_chip", None)
        if _focus_chip is not None:
            sb_layout.addWidget(_focus_chip)
        sb_layout.addStretch(1)
        _review_progress = getattr(self._review, "_progress_bar", None)
        if _review_progress is not None:
            sb_layout.addWidget(_review_progress)
        _inner_footer = getattr(self._review, "_status_footer", None)
        if _inner_footer is not None:
            _inner_footer.hide()
        # Kbd hints — each one is a real shortcut wired in _install_shortcuts.
        # ("Search ⌘K" used to sit here but no global search exists; replaced
        #  with the help-drawer toggle, which is a real binding.)
        # Kept in a list so phone layout can take them away: a phone over
        # remote desktop has no keyboard to press them on.
        self._status_hints: list[QWidget] = []
        for label, hint in (("Open", "⌘O"), ("Help", "⌘/"), ("Export", "⌘E")):
            l = QLabel(label)
            l.setProperty("textRole", "label")
            sb_layout.addWidget(l)
            kbd = _KbdHint(hint)
            sb_layout.addWidget(kbd)
            sb_layout.addSpacing(theme_v2.Spacing.xs)
            self._status_hints += [l, kbd]
        # Application-log tray button (far-right of the status bar). Opens the
        # shell log drawer (_toggle_log_drawer); also bound to ⌘/Ctrl+L. Mirrors
        # the title-bar help-drawer button (self._help_btn).
        self._log_btn = IconButton("terminal-square")
        self._log_btn.setToolTip("Open the application log (⌘L)")
        self._log_btn.clicked.connect(self._toggle_log_drawer)
        sb_layout.addWidget(self._log_btn)
        # "!" pip on the log button: raised by a line that arrives while the
        # drawer is shut (_append_log_line), cleared when the drawer opens.
        # start-up: deferred so that the program starts sooner
        from widgets.notice_badge import NoticeBadge
        self._log_badge = NoticeBadge(self._log_btn)
        rl.addWidget(statusbar)
        self._log_drawer = None  # lazy
        self._log_ring: list[str] = []
        # Capture logs from startup (not lazily on first drawer-open) so the
        # drawer shows history the moment it opens — and onto the right logger.
        self._attach_log_ring_buffer()
        self._build_page_history(review_topbar)
        self._build_phone_shell(review_topbar)
        # One top bar at the desk (window style W1): the mode switch and the ‹ › arrows beside the name, the
        # band they sit in for phone layout hidden. After the phone shell, which counts its own insertions into
        # the band from where these sit in it.
        # start-up: deferred so that the program starts sooner
        from ui import shell_frame
        shell_frame.lend_to_header(
            self._header_layout, self._header_layout.indexOf(self._version_pill) + 2, review_topbar,
            [self._mode_seg, getattr(self, "_history_back_btn", None),
             getattr(self, "_history_forward_btn", None)])

    # ── phone layout ─────────────────────────────────────────────────────
    def _build_phone_shell(self, band) -> None:
        """Hand phone layout (``ui/phone_shell.py``) the widgets it rearranges.

        This is the one place that knows where each of them lives, so the
        shell itself imports no pane.
        """
        # start-up: deferred so that the program starts sooner
        from core.app_settings import app_settings
        from review.core.tab_controller import set_sidebar_collapsed
        import review.core.inspector_service as inspector_service
        from ui.phone_shell import PhoneHandles, PhoneShell

        review = self._review
        nav = getattr(review, "_section_nav", None)

        def _mode() -> str:
            return review.currentMode() if hasattr(review, "currentMode") else "review"

        def _set_navigator(open_: bool) -> None:
            set_sidebar_collapsed(review._ctx, not open_)
            self.sync_mode_bar()
            if self._phone is not None:
                self._phone.refresh()

        def _relayout() -> None:
            # Re-announce the mode: its two listeners are exactly the syncs a
            # layout change needs — Split View closes and re-decides its
            # toggle, and this window re-syncs the mode bar and the cluster.
            review.modeChanged.emit(_mode())

        def _current_page_bar():
            notebook = getattr(review, "_notebook", None)
            bars = getattr(review, "_page_tabs_bar_by_name", {})
            return bars.get(notebook.currentName()) if notebook is not None else None

        def _dashboards() -> list:
            dash = getattr(self._analyze, "_dashboard", None)
            return [dash] if dash is not None else []

        def _well_picker() -> list:
            # The rail's one plate slot (``review/core/rail_plate.py``) while it
            # shows a plate for the page on screen, and the main frame's All /
            # None footer under it while that frame is the page's — the Image
            # Table's and Segmentation's pickers carry their own.
            # Read by its registry key, not through ``rail_plate``: a module
            # inside Review is not imported from out here.
            # start-up: deferred so that the program starts sooner
            from widgets.well_plate_selector import WellPlateSelector
            widgets = review._ctx.widgets
            slot = widgets.get_or_none("_sidebar_plate_slot")
            plates = slot.findChildren(WellPlateSelector) if slot is not None else []
            if not any(not p.isHidden() for p in plates):
                return []
            footer = widgets.get_or_none("_sel_count_lbl")
            main = widgets.get_or_none("_sidebar_main_frame")
            shown = footer is not None and main is not None and not main.isHidden()
            return [slot, footer] if shown else [slot]

        # Gone from the phone's top bar: the publication look, both resets,
        # copy-analysis and reveal-folder — three of them destructive, a
        # fat-finger target on a phone, and none of them for reading results —
        # and Refresh and Help, which move into the ⋯ menu so the bar's
        # remaining controls can be thumb-sized. The status bar goes too; its
        # log "!" is mirrored onto ⋯.
        desk_only = [w for w in (
            getattr(self, "_present_btn", None), getattr(self, "_refresh_btn", None),
            getattr(self, "_help_btn", None), getattr(self, "_statusbar", None),
            # The desk's ‹ › sit after the mode bar; phone layout has its own
            # Back beside ☰ (and Forward in ⋯), so these step aside.
            getattr(self, "_history_back_btn", None),
            getattr(self, "_history_forward_btn", None),
        ) if w is not None]

        # Analyze's phone form: the form as the page, the run a strip above it
        # (analyze/phone_view.py). The pane builds it; it follows phone layout
        # on its own, and the shell only asks it for its views.
        self._analyze_phone = getattr(getattr(self, "_analyze", None), "_phone_view", None)
        drawer = self._build_rail_drawer(band)
        dash = getattr(self._analyze, "_dashboard", None)
        analyze_page = dash.parentWidget() if dash is not None else None
        handles = PhoneHandles(
            header=getattr(self, "_header", None),
            band=band,
            mode_bar=getattr(self, "_mode_seg", None),
            shell=getattr(self, "_shell", None),
            band_insert_at=0,
            desk_only=desk_only,
            page_tabs_host=getattr(review, "_page_tabs_host", None),
            current_page_bar=_current_page_bar,
            mode=_mode,
            navigator_open=lambda: not getattr(review, "_sidebar_collapsed", False),
            set_navigator=_set_navigator,
            relayout=_relayout,
            dashboards=_dashboards,
            reload=self._on_refresh_clicked,
            show_help=self._toggle_help_drawer,
            show_log=self._toggle_log_drawer,
            log_badge=getattr(self, "_log_badge", None),
            band_roots=lambda: [getattr(review, "_notebook", None), self._analyze],
            rail_nav=nav,
            phone_hidden_sections=tuple(review._ctx.features.hidden_on_phone()),
            rail_drawer=drawer,
            analyze_body=analyze_page.layout() if analyze_page is not None else None,
            analyze_rule=getattr(self._analyze, "_log_sep", None),
            status_text=lambda: self._status_lbl_app.text() if self._status_lbl_app else "",
            pages=getattr(review, "_notebook", None),
            fit_roots=lambda: [getattr(self, "_datasets", None)],
            tool_names=lambda: (self._datasets.tool_names()
                                if getattr(self, "_datasets", None) is not None else []),
            current_tool=lambda: (self._datasets.current_tool_name()
                                  if getattr(self, "_datasets", None) is not None else ""),
            show_tool=lambda name: (self._datasets.show_tool(name)
                                    if getattr(self, "_datasets", None) is not None else None),
            page_views=lambda: (self._analyze_phone.views()
                                if self._analyze_phone is not None else []),
            page_view=lambda: (self._analyze_phone.current()
                               if self._analyze_phone is not None else ""),
            show_page_view=lambda name: (self._analyze_phone.show_view(name)
                                         if self._analyze_phone is not None else None),
            well_picker=_well_picker,
            history=getattr(self, "_history", None),
            centre_split=getattr(review, "_h_pane", None),
            wells_count=lambda: len(review._ctx.state.selection.selected_wells or ()),
            inspector=lambda: inspector_service.inspector(review._ctx),
            fill_inspector=lambda: inspector_service.fill(review._ctx),
            dataset_tools=self._dataset_tools,
            manage_remotes=self._open_manage_remotes,
            open_mcp=self._open_mcp_window,
        )
        self._phone = PhoneShell(self, handles, settings=app_settings)
        # Review's dataset menu lists these as its last group; the key is
        # ``app_shell_view.DATASET_TOOLS_KEY``.
        review._ctx.widgets.register("_dataset_tools", self._dataset_tools)
        # The Controls sheet is the phone's host for Review's one inspector.
        inspector_service.set_phone_host(review._ctx, self._phone)
        # Among the small icon buttons at the header row's right end, just
        # before help: like help, in every mode, since Analyze (watching a run)
        # is the commonest reason to be on a phone. Phone layout hides the
        # header row and this button with it; the way back is ⋯ › Desktop.
        header = getattr(self, "_header", None)
        head_lay = header.layout() if header is not None else None
        if head_lay is not None:
            help_btn = getattr(self, "_help_btn", None)
            at = head_lay.indexOf(help_btn) if help_btn is not None else -1
            head_lay.insertWidget(at if at >= 0 else head_lay.count(),
                                  self._phone.desk_button)
        if nav is not None:
            # A section tapped in the open drawer is a request to see it: the
            # drawer closes. Wells tapped on the plate below the sections keep
            # it open, since picking several in a row is normal.
            nav.itemClicked.connect(lambda _key: self._phone.close_drawer())
        # The drawer also closes from inside (its dimmed strip, Esc); ☰ shows
        # whichever state it is in.
        drawer.opened.connect(self._phone.refresh)
        drawer.closed.connect(self._phone.refresh)

    def _build_rail_drawer(self, band):
        """Phone layout's side rail (``ui/phone_drawer.py``), told where each
        pane's left panel lives, and registered with Review, whose
        ``apply_sidebar_visibility`` drives it."""
        # start-up: deferred so that the program starts sooner
        from core import phone_layout
        from review.core.tab_controller import set_sidebar_collapsed
        from ui.phone_drawer import DRAWER_KEY, RailDrawer
        review = self._review

        def _panels() -> dict:
            # Not Analyze's form in phone layout: there it is the page
            # (analyze/phone_view.py), not a panel to slide out.
            analyze_form = (None if phone_layout.is_on() else
                            getattr(getattr(self, "_analyze", None), "_left_sidebar", None))
            found = (("review", getattr(review, "_sidebar_root", None)),
                     ("analyze", analyze_form),
                     ("datasets", getattr(getattr(self, "_datasets", None), "_left_sidebar", None)))
            return {m: p for m, p in found if p is not None}

        def _below_band() -> int:
            # Under the top bar itself, covering any strip below it: the strip's
            # page menu and Controls belong to the page the rail hides.
            if band is not None:
                return band.geometry().bottom() + 1
            pane = getattr(review, "_h_pane", None)
            return pane.geometry().top() if pane is not None else 0

        def _closed_inside() -> None:
            if phone_layout.is_on() and not getattr(review, "_sidebar_collapsed", False):
                set_sidebar_collapsed(review._ctx, True)

        if review._ctx.widgets.has(DRAWER_KEY):
            return review._ctx.widgets.get(DRAWER_KEY)
        return review._ctx.widgets.register(DRAWER_KEY, RailDrawer(
            review, panels=_panels, top_inset=_below_band,
            on_closed_inside=_closed_inside))

    def showEvent(self, event) -> None:  # Qt naming
        super().showEvent(event)
        if self._phone is not None and not getattr(self, "_phone_watching", False):
            self._phone_watching = True
            self._phone.watch_screen()

    def _install_shortcuts(self) -> None:
        """Global ⌘/Ctrl shortcuts the statusbar + help drawer advertise.

        - ⌘O / Ctrl+O — open dataset (matches the titlebar Open button).
        - ⌘E / Ctrl+E — export figure (drives the active plot card's
          ``save_figure`` toolbar action).
        - ⌘← / Ctrl+← — Back (the ‹ button; ``ui/page_history.py``).
        - ⌘→ / Ctrl+→ — Forward (the › button).
        - ⌘/ / Ctrl+/ — toggle the help drawer (matches the header ? button).
        - ⌘L / Ctrl+L — toggle the application log drawer (matches the
          status-bar log button).
        - ⌘B / Ctrl+B — collapse / expand the left sidebar (matches the
          top-bar panel button; drives whichever sidebar belongs to the
          active mode).
        - ⌘W / Ctrl+W — close the window.

        Every shortcut here is surfaced somewhere in the chrome (statusbar
        key-hints or the help drawer's Keyboard-shortcuts list); keep the two
        in sync so the UI never advertises a binding that isn't wired.
        """
        QShortcut(QKeySequence("Ctrl+O"), self, activated=self._open_dataset)
        QShortcut(QKeySequence("Ctrl+E"), self, activated=self._export_active_figure)
        QShortcut(QKeySequence("Ctrl+Left"), self, activated=self._tab_history_back)
        QShortcut(QKeySequence("Ctrl+Right"), self, activated=self._tab_history_forward)
        QShortcut(QKeySequence("Ctrl+/"), self, activated=self._toggle_help_drawer)
        QShortcut(QKeySequence("Ctrl+L"), self, activated=self._toggle_log_drawer)
        QShortcut(QKeySequence("Ctrl+B"), self, activated=self._toggle_sidebar)
        QShortcut(QKeySequence("Ctrl+W"), self, activated=self.close)

    def _toggle_sidebar(self) -> None:
        """Collapse / expand the left sidebar (⌘B), same path as the top-bar button.

        Routed through the Review pane's proxy because
        ``tab_controller.toggle_sidebar`` already drives whichever sidebar
        belongs to the active mode — the Review rail in Review, the Analyze
        tab's form sidebar in Analyze — so the shortcut works in both.
        """
        review = getattr(self, "_review", None)
        if review is not None and hasattr(review, "_toggle_sidebar"):
            review._toggle_sidebar()

    def _tab_history_back(self) -> None:
        history = getattr(self, "_history", None)
        if history is not None:
            history.back()

    def _tab_history_forward(self) -> None:
        history = getattr(self, "_history", None)
        if history is not None:
            history.forward()

    # ── Back / Forward ──────────────────────────────────────────────────
    def _build_page_history(self, band) -> None:
        """Back and Forward through the places the window has been
        (``ui/page_history.py``): a place is the mode, and in Review the
        section and its page tab. Recorded on every mode switch, section change
        and page-tab change, whichever control made it — the rail, the page
        menu, a shortcut, code. The desk's ‹ › sit right after the mode bar, at
        the head of the page tabs, like a browser's beside its address."""
        # start-up: deferred so that the program starts sooner
        from ui.page_history import PageHistory
        review = self._review
        self._history = PageHistory(self, location=self._history_place,
                                    go=self._history_go)
        self._history_back_btn = self._history.make_button("back")
        self._history_forward_btn = self._history.make_button("forward")
        lay = band.layout() if band is not None else None
        if lay is not None:
            at = lay.indexOf(self._mode_seg) + 1
            lay.insertWidget(at, self._history_back_btn)
            lay.insertWidget(at + 1, self._history_forward_btn)
        review.modeChanged.connect(self._history.record)
        notebook = getattr(review, "_notebook", None)
        if notebook is not None:
            notebook.currentChanged.connect(self._history.record)
        self._history.changed.connect(self._watch_page_bars)
        self._watch_page_bars()
        self._history.record()

    def _on_page_tab_changed(self, _index: int = 0) -> None:
        if self._phone is not None:
            self._phone.page_changed()

    def _watch_page_bars(self) -> None:
        """Record a page-tab change in any section, a section built later
        included: each bar is connected the first time it is seen."""
        for bar in getattr(self._review, "_page_tabs_bar_by_name", {}).values():
            if bar is not None and not bar.property("_awHistory"):
                bar.setProperty("_awHistory", True)
                bar.currentChanged.connect(self._history.record)
                # The phone's page button names the page on screen, so it follows a page tab changed by
                # code too (QC Triage's "Open in Segmentation", the tabs' own shortcuts), not only the menu.
                bar.currentChanged.connect(self._on_page_tab_changed)

    def _history_place(self) -> tuple:
        """Where the window is: ``(mode,)``, or ``("review", section, page)``."""
        review = self._review
        mode = review.currentMode() if hasattr(review, "currentMode") else "review"
        if mode != "review":
            return (mode,)
        section = review._notebook.currentName() if review._notebook is not None else ""
        bar = getattr(review, "_page_tabs_bar_by_name", {}).get(section)
        page = bar.tabText(bar.currentIndex()) if bar is not None and bar.count() else ""
        return ("review", section, page)

    def _history_go(self, place: tuple) -> None:
        """Go back to *place*, the way a user would have got there."""
        review = self._review
        mode = place[0]
        current = review.currentMode() if hasattr(review, "currentMode") else "review"
        if mode != current:
            self._on_titlebar_mode_seg(pane_index(mode))
        if mode == "review" and len(place) == 3:
            _mode, section, page = place
            if section:
                review._notebook.setCurrentByName(section)
            bar = getattr(review, "_page_tabs_bar_by_name", {}).get(section)
            if bar is not None and page:
                for i in range(bar.count()):
                    if bar.tabText(i) == page:
                        bar.setCurrentIndex(i)
                        break
        if self._phone is not None:
            self._phone.page_changed()
            self._phone.refresh()

    def _export_active_figure(self) -> None:
        review = getattr(self, "_review", None)
        if review is None:
            return
        # start-up: deferred so that the program starts sooner
        from review.core.plot_card_actions import PLOT_CARD_ATTRS
        for attr in PLOT_CARD_ATTRS:
            card = getattr(review, attr, None)
            if card is None or not card.isVisible():
                continue
            toolbar = getattr(card, "toolbar", None)
            if toolbar is not None:
                try:
                    toolbar.save()
                except Exception:
                    swallowed()  # was: pass (silent except)
            return

    def _install_app_icon(self) -> None:
        """96-well plate icon whose lit wells spell A W across the fluorescence spectrum."""
        # Dark-field fluorescence aesthetic: dark plate body so glowing wells pop.
        C_BG_TOP    = QColor("#0c1728")
        C_BG_BOT    = QColor("#050c18")
        C_BG_STROKE = QColor("#1c2e50")
        C_PLATE     = QColor("#16223a")   # dark slate plate body
        C_PLATE_EDGE = QColor("#253550")
        C_NOTCH     = QColor("#0f1a2c")
        C_EMPTY     = QColor("#0a1220")   # near-black empty wells
        # Vivid, saturated fluorescence colours for lit wells.
        C_BLUE   = QColor("#4d9cff")
        C_CYAN   = QColor("#00e0e0")
        C_GREEN  = QColor("#3de870")
        C_YELLOW = QColor("#ffe033")
        C_RED    = QColor("#ff4444")
        C_WHITE  = QColor("#c8e4ff")   # cool blue-white crossbar

        # 1-indexed (row, col). Same design as _Docs/icons/icon_1_plate_grid.svg.
        pattern = {
            (1, 3): C_BLUE,   (1, 7): C_BLUE,    (1, 12): C_BLUE,
            (2, 2): C_BLUE,   (2, 4): C_BLUE,    (2, 7): C_BLUE,   (2, 12): C_BLUE,
            (3, 2): C_CYAN,   (3, 4): C_CYAN,    (3, 7): C_CYAN,   (3, 12): C_CYAN,
            (4, 1): C_GREEN,  (4, 5): C_GREEN,   (4, 7): C_GREEN,  (4, 12): C_GREEN,
            (5, 1): C_GREEN,  (5, 2): C_GREEN,   (5, 3): C_WHITE,
            (5, 4): C_GREEN,  (5, 5): C_GREEN,   (5, 7): C_GREEN,  (5, 12): C_GREEN,
            (6, 1): C_YELLOW, (6, 5): C_YELLOW,  (6, 7): C_YELLOW,
            (6, 9): C_YELLOW, (6, 10): C_YELLOW, (6, 12): C_YELLOW,
            (7, 1): C_RED,    (7, 5): C_RED,     (7, 7): C_RED,
            (7, 8): C_RED,    (7, 11): C_RED,    (7, 12): C_RED,
            (8, 1): C_RED,    (8, 5): C_RED,     (8, 8): C_RED,    (8, 11): C_RED,
        }

        def _render(size: int) -> QPixmap:
            pm = QPixmap(size, size)
            pm.fill(Qt.transparent)
            p = QPainter(pm)
            p.setRenderHint(QPainter.Antialiasing, True)

            s = size / 1024.0  # authored on a 1024×1024 grid

            # Rounded squircle background.
            bg_rect = QRectF(72 * s, 72 * s, 880 * s, 880 * s)
            bg_grad = QRadialGradient(bg_rect.center(), bg_rect.height() * 0.65)
            bg_grad.setColorAt(0.0, C_BG_TOP)
            bg_grad.setColorAt(1.0, C_BG_BOT)
            p.setBrush(QBrush(bg_grad))
            p.setPen(QPen(C_BG_STROKE, max(1.0, 3 * s)))
            p.drawRoundedRect(bg_rect, 200 * s, 200 * s)

            # Dark plate body with notched corner.
            plate_rect = QRectF(140 * s, 220 * s, 744 * s, 584 * s)
            p.setBrush(QBrush(C_PLATE))
            p.setPen(QPen(C_PLATE_EDGE, max(1.0, 4 * s)))
            p.drawRoundedRect(plate_rect, 36 * s, 36 * s)
            p.setPen(Qt.NoPen)
            p.setBrush(QBrush(C_NOTCH))
            p.drawRect(QRectF(140 * s, 220 * s, 100 * s, 36 * s))

            # 96 wells — 8 rows × 12 cols.
            xs = [200 + i * 56 for i in range(12)]
            ys = [276 + i * 64 for i in range(8)]
            r_well = 22 * s
            for row in range(1, 9):
                for col in range(1, 13):
                    cx = xs[col - 1] * s
                    cy = ys[row - 1] * s
                    colour = pattern.get((row, col))
                    if colour is None:
                        # Empty well: dark pit with a faint top-left specular hint.
                        grad = QRadialGradient(
                            cx - 0.3 * r_well, cy - 0.3 * r_well, r_well * 1.3
                        )
                        grad.setColorAt(0.0, C_EMPTY.lighter(160))
                        grad.setColorAt(0.4, C_EMPTY)
                        grad.setColorAt(1.0, C_EMPTY.darker(120))
                        p.setBrush(QBrush(grad))
                        p.setPen(Qt.NoPen)
                        p.drawEllipse(QRectF(cx - r_well, cy - r_well,
                                             r_well * 2, r_well * 2))
                    else:
                        # Lit well: white-hot centre radiating to vivid fluorescent colour.
                        grad = QRadialGradient(cx, cy - 0.25 * r_well, r_well * 1.05)
                        grad.setColorAt(0.0, Qt.white)
                        grad.setColorAt(0.30, colour.lighter(160))
                        grad.setColorAt(1.0, colour)
                        p.setBrush(QBrush(grad))
                        p.setPen(Qt.NoPen)
                        p.drawEllipse(QRectF(cx - r_well, cy - r_well,
                                             r_well * 2, r_well * 2))

            p.end()
            return pm

        icon = QIcon()
        for sz in (16, 24, 32, 48, 64, 128, 256, 512):
            icon.addPixmap(_render(sz))
        self.setWindowIcon(icon)
        app = QApplication.instance()
        if app is not None:
            app.setWindowIcon(icon)

    def _follow_review_loads(self) -> None:
        """Name the dataset on the window whenever a load of the Review pane ends, whoever asked for it (either tab,
        the command line, Home's Reload)."""
        if self._review is not None:
            self._review._app_state.dataset.after_load = self._update_dataset_chip

    def _update_dataset_chip(self) -> None:
        """Name the dataset Review holds, with its well and timepoint counts, in the window title (which the host OS
        renders at the top of the window) and in the status bar; with no wells held, the title is the app's own name.
        A status line holding what a load had to report is left as it is."""
        dataset = self._review._app_state.dataset
        name, tail = "", ""
        if dataset.has_data:
            name = dataset.display_name
            for count, noun in ((len(dataset.well_paths), "well"), (len(dataset.all_timepoints_cache), "timepoint")):
                if count:
                    tail += f" · {count} {noun}{'' if count == 1 else 's'}"
        self.setWindowTitle(f"All-Well — {name}{tail}" if name else "All-Well")
        if hasattr(self, "_status_lbl_app") and dataset.reported_for is None:
            self._status_lbl_app.setText(f"Loaded: {name}{tail}" if name else "Ready.")

    def _adopt_title_bar_controls(self) -> None:
        """Bind the title bar's controls to the shell's state and binder (``ui/shell_controls.py``).

        The mode bar, the presentation toggle, Refresh, Help, MCP and the remote-node indicator keep their looks and kinds; what
        each does is registered here, where the handlers live, and the state they show follows what the panes report."""
        shell = self._shell = self._review._shell
        shell.on("mode", lambda mode: self._on_titlebar_mode_seg(pane_index(mode)))
        shell.on("presentation", self._set_presentation)
        shell.on("refresh", self._on_refresh_clicked)
        shell.on("help", self._toggle_help_drawer)
        shell.on("remote", self._open_manage_remotes)
        shell.on("mcp", self._open_mcp_window)
        for key, widget in (("mode", self._mode_seg), ("present", self._present_btn),
                            ("refresh", self._refresh_btn), ("help", self._help_btn),
                            ("remote", self._remote_node_btn), ("mcp", self._mcp_btn)):
            shell.adopt(key, widget)
        shell.note(mode=self._review.currentMode())

    def _set_presentation(self, presentation: str) -> None:
        """The presentation toggle chose *presentation*: every plot card takes it, and the state records it. The
        presentation already in force is not applied again: re-theming every plot to the look it has is work for nothing."""
        if presentation == self._present_mode:
            return
        self._on_present_toggled(presentation == "publication")
        self._shell.note(presentation=presentation)

    def _on_present_toggled(self, on: bool) -> None:
        """Flip every known PlotCard's plotTheme together."""
        # Checked (active) = Publication (presentation); unchecked = Screen (dark).
        self._present_mode = "publication" if on else "screen"
        self._present_btn.setToolTip(
            f"Presentation mode: currently {self._present_mode} — click to toggle"
        )
        if self._review is None:
            return
        # start-up: deferred so that the program starts sooner
        from review.core.plot_card_actions import PLOT_CARD_ATTRS
        for attr in PLOT_CARD_ATTRS:
            card = getattr(self._review, attr, None)
            if card is None or not hasattr(card, "setPlotTheme"):
                continue
            try:
                card.setPlotTheme(self._present_mode)
            except Exception:
                swallowed()  # was: pass (silent except)

    def _toggle_help_drawer(self) -> None:
        """Show / hide a v2 Drawer with quick help. Lazy-built on first call."""
        if self._help_drawer is None:
            # start-up: deferred so that the program starts sooner
            from widgets.drawer import Drawer
            drawer = Drawer(self, width_hint=700)
            # The drawer hosts a single content widget: a short fixed quick-help
            # section at the top, and (when bundled) the reference manual in a
            # self-scrolling QTextBrowser that fills the rest. The manual owns its
            # own scrollbar so its links can scroll to anchors and its height
            # tracks the viewport exactly — no outer scroll area pinning the
            # browser to its document height (the old source of the trailing gap).

            content = QWidget(drawer)
            cl = QVBoxLayout(content)
            cl.setContentsMargins(theme_v2.Spacing.md, theme_v2.Spacing.md,
                                  theme_v2.Spacing.md, theme_v2.Spacing.md)
            cl.setSpacing(0)

            # Quick help + the reference manual render into ONE self-scrolling
            # QTextBrowser, so the whole drawer is a single scrollable pane rather
            # than a fixed header band above a separately-scrolling document.
            _credit_style = (
                f"color:{theme_v2.Colors.text_secondary};font-style:italic;"
                f"font-size:{theme_v2.Typography.caption_size}px;"
            )
            quick_help_html = (
                "<h1>All-Well — quick help</h1>"
                f'<p style="{_credit_style}">Constructed by Zak Singer, 2026</p>'
                "<p><b>Typical workflow</b><br>"
                "1. Put every raw image in a folder called <tt>in/</tt> at "
                "the root of the dataset directory.<br>"
                "2. Open the <b>Analyze</b> tab, point it at that "
                "directory, set the filename schema + channel tokens, and "
                "click <i>Run Pipeline</i>. The pipeline writes results to "
                "a sibling <tt>out/</tt> folder and computes ThreshFracOn "
                "defaults as its last step.<br>"
                "3. When the run finishes the app jumps to <b>Review</b>. "
                "Open the <b>Cell Gating</b> tab (on <b>Home</b>) "
                "to inspect the per-channel CDFs and tune "
                "the Cell Area / FluorGating / ThreshFracOn thresholds. "
                "Hit <i>Auto-threshold all channels</i> any time to "
                "re-derive ThreshFracOn defaults.<br>"
                "4. Define replicate groups (Home → Sample Map → Replicates) "
                "and explore the data on the plotting tabs (Line / Bar / "
                "Scatter / Distribution / Heat Map).</p>"
                "<p><b>Review tab</b> — explore an already-analyzed dataset: "
                "Line / Bar / Scatter / Distribution / Heat Map plots, "
                "per-cell Segmentation review, and the rendered Image Table.</p>"
                "<p><b>Analyze tab</b> — run the segmentation + measurement "
                "pipeline on a fresh dataset.</p>"
                "<p><b>Header buttons</b> — Open a results directory, toggle "
                "presentation mode (all plots Screen ↔ Publication), or this "
                "help drawer.</p>"
                "<p><b>Style panel</b> — the per-card sliders button on every "
                "plot opens the export-style sidebar; click again to hide.</p>"
                "<p><b>Keyboard shortcuts</b><br>"
                "<tt>⌘O</tt> / <tt>Ctrl+O</tt> — Open results directory<br>"
                "<tt>⌘E</tt> / <tt>Ctrl+E</tt> — Export the active figure "
                "(drives the visible plot card's save-figure action)<br>"
                "<tt>⌘←</tt> / <tt>Ctrl+←</tt> — Back to the previously "
                "viewed section tab<br>"
                "<tt>⌘→</tt> / <tt>Ctrl+→</tt> — Forward to the next section "
                "tab in history<br>"
                "<tt>⌘/</tt> / <tt>Ctrl+/</tt> — Toggle this help drawer<br>"
                "<tt>⌘L</tt> / <tt>Ctrl+L</tt> — Toggle the application log "
                "drawer<br>"
                "<tt>⌘B</tt> / <tt>Ctrl+B</tt> — Collapse / expand the left "
                "sidebar<br>"
                "<tt>⌘W</tt> / <tt>Ctrl+W</tt> — Close window</p>"
            )

            # README manual — rendered from the bundled Markdown file so the full
            # reference is reachable without leaving the app. Source tree keeps it
            # under _Docs/Markdowns/; PyInstaller bundles it to Markdowns/ at the
            # app root — try both. Missing file → quick help only (trimmed builds).
            base = Path(__file__).resolve().parent
            candidates = help_topics.readme_candidates(base)
            readme_text = ""
            readme_path = candidates[-1]
            for _candidate in candidates:
                try:
                    readme_text = _candidate.read_text(encoding="utf-8")
                    readme_path = _candidate
                    break
                except OSError:
                    continue
            # Under an active (thin) profile, trim the manual to the profile's
            # features so running from source (ALLWELL_PROFILE=thin) shows the
            # same feature help a thin *binary* ships. Idempotent — a binary's
            # README is already trimmed at build time.
            #
            # A failure here must not break the drawer, but it must not pass
            # unremarked either. The untrimmed manual documents tabs a reduced
            # build does not have, and the help drawer is exactly where a user
            # goes to find out what their build can do — so falling back to it
            # silently answers that question wrongly. `core.profile` already
            # takes the trouble to announce a reduced profile at WARNING for
            # the same reason; this is the other half of that.
            if readme_text:
                try:
                    # optional: the build script is not part of every installation
                    from scripts.profile_build import trim_readme_for_profile
                    # start-up: deferred so that the program starts sooner
                    from core.profile import active_profile
                    _prof = active_profile()
                    readme_text = trim_readme_for_profile(
                        readme_text, _prof.features, _prof.subtabs)
                except Exception:
                    _logging.getLogger("review").warning(
                        "Could not trim the manual to the active feature "
                        "profile; showing the full manual, which may describe "
                        "features this build does not have.", exc_info=True)
                    readme_text = (
                        "> **Note:** this build runs a reduced feature profile, "
                        "and the manual below could not be trimmed to it — some "
                        "sections describe features this build does not have.\n\n"
                    ) + readme_text
                # A running app is already installed — drop install/build help.
                readme_text = _strip_install_help(readme_text)

            manual_view = QTextBrowser(content)
            # Render code / ASCII-diagram blocks at a smaller monospace size so
            # the wide box-art (the ~80-col window + pipeline diagrams) fits the
            # drawer width without wrapping — wrapping shears the box-drawing
            # characters into unreadable garbage. Prose keeps its default size.
            manual_view.document().setDefaultStyleSheet("pre, code { font-size: 9pt; }")
            if readme_text:
                manual_view.setSearchPaths([str(readme_path.parent)])
                # Render markdown -> HTML with injected heading anchors so the
                # README's TOC / cross-reference #slug links resolve, then splice
                # the quick help + a rule in at the top of the same document.
                manual_html = _render_manual_html(readme_text)
                prefix = quick_help_html + "<hr/>"
                combined, n = re.subn(r"(<body[^>]*>)", lambda m: m.group(1) + prefix,
                                      manual_html, count=1)
                manual_view.setHtml(combined if n else prefix + manual_html)
            else:
                manual_view.setHtml(quick_help_html)
            manual_view.setObjectName("HelpManual")
            # One browser owns the scrolling and fills the drawer (stretch=1), so
            # anchor links scroll and there's no pinned-height trailing gap.
            manual_view.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
            manual_view.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            manual_view.setFrameShape(QFrame.NoFrame)

            # Route links ourselves: external URLs open in the system browser,
            # in-document ``#slug`` anchors scroll the manual. (QTextBrowser's
            # default openLinks would try to setSource() to relative targets and
            # either fail or blank the document.)
            manual_view.setOpenLinks(False)

            def _help_anchor_clicked(url, _mv=manual_view) -> None:
                frag = url.fragment()
                if url.scheme() in ("http", "https", "mailto"):
                    QDesktopServices.openUrl(url)
                elif frag or url.toString().startswith("#"):
                    _mv.scrollToAnchor(frag or url.toString().lstrip("#"))
                # relative file links (e.g. ARCHITECTURE.md) aren't bundled —
                # ignore rather than blank the manual.

            manual_view.anchorClicked.connect(_help_anchor_clicked)
            cl.addWidget(manual_view, 1)
            self._help_manual_view = manual_view

            drawer.setContentWidget(content)
            self._help_drawer = drawer
            self._help_content = content
        if self._help_drawer.isVisible():
            self._help_drawer.close()
        else:
            self._help_drawer.open()
            # Once the drawer is laid out, jump to the help section that
            # matches the page the user is currently looking at. Deferred a short
            # beat so the manual browser is laid out (its scrollbar range valid)
            # before scrollToAnchor runs.
            QTimer.singleShot(60, self._scroll_help_to_current_section)

    def _help_section_for_current_page(self) -> str:
        """Heading text in the reference manual that best matches the page the
        user is currently viewing, or ``""`` when it can't be determined.

        All three modes answer this, each asking its own pane which page is
        showing; the maps live in ``ui.help_topics``. A pane that cannot say
        (nothing built yet, scrolled above the first section) falls back to its
        mode's overview heading rather than to another mode's page.
        """
        review = getattr(self, "_review", None)
        if review is None:
            return ""
        mode = review.currentMode() if hasattr(review, "currentMode") else "review"
        if mode == "analyze":
            return self._analyze_help_section()
        if mode == "datasets":
            return self._datasets_help_section()
        return self._review_help_section(review)

    def _analyze_help_section(self) -> str:
        """The Analyze form section the user has scrolled to, else the overview."""
        pane = getattr(self, "_analyze", None)
        section = ""
        if pane is not None and hasattr(pane, "current_help_section"):
            section = pane.current_help_section() or ""
        return help_topics.ANALYZE_SECTION_HELP.get(
            section, help_topics.MODE_OVERVIEW["analyze"])

    def _datasets_help_section(self) -> str:
        """The Datasets tool showing now, else the mode overview."""
        pane = getattr(self, "_datasets", None)
        page = ""
        if pane is not None and hasattr(pane, "current_help_page"):
            page = pane.current_help_page() or ""
        return help_topics.DATASETS_PAGE_HELP.get(
            page, help_topics.MODE_OVERVIEW["datasets"])

    def _review_help_section(self, review) -> str:
        """The Review leaf tab's own heading, else the Review overview.

        Every route out of here that cannot name a leaf lands on the overview
        rather than on ``""``: an empty target leaves the drawer at the top of a
        2600-line manual, which reads as the scroll having failed rather than as
        "no more specific page than the mode itself".
        """
        overview = help_topics.MODE_OVERVIEW["review"]
        ctx = getattr(review, "_ctx", None)
        if ctx is None:
            return overview
        try:
            # start-up: deferred so that the program starts sooner
            from review.core.tab_controller import current_centre_tab
            leaf = current_centre_tab(ctx) or ""
        except Exception:
            return overview
        pages = help_topics.SECTION_BY_PAGE
        if leaf == "Home":
            # Home is a notebook and `current_centre_tab` stops at the page, so
            # without this every one of its tabs lands on the top of the Home
            # chapter. Ask Home which tab is showing and prefer that heading;
            # Overview has none of its own and correctly falls through to "Home".
            with swallow("help: home sub-tab"):
                # ``current_help_subject`` answers with the Sample Map tab's
                # current *layer* where there is one, since each has a heading
                # of its own under the tab's — without which the layer entries
                # in ``SECTION_BY_PAGE`` had no reader at all.
                # start-up: deferred so that the program starts sooner
                from review.features.home.controller import current_help_subject
                sub = current_help_subject(ctx)
                if sub in pages:
                    return pages[sub]
        if leaf in pages:
            return pages[leaf]
        # Fall back to a loose match so renamed/prefixed leaves ("Spatial Map",
        # "Bar Plots (split)") still resolve to a section.
        for key, section in pages.items():
            if key.lower() in leaf.lower():
                return section
        # Unknown leaf → land on the Review-mode overview heading.
        return overview

    def _scroll_help_to_current_section(self) -> None:
        """Scroll the open help drawer so the heading for the current page sits
        at the top of the manual. No-op if the drawer/manual isn't built or the
        page can't be resolved. The manual is a self-scrolling browser, so this
        just jumps to the heading's injected anchor (same GitHub slugs the TOC
        links use)."""
        mv = getattr(self, "_help_manual_view", None)
        if mv is None:
            return
        target = self._help_section_for_current_page()
        if not target:
            return
        mv.scrollToAnchor(_gh_slug(target))

    def _current_data_dir(self) -> Path | None:
        """Return the directory of the dataset currently loaded in the
        embedded Review pane, or ``None`` when nothing is loaded.

        The canonical source is ``review._app_state.dataset.data_dir``
        (set by ``review/core/load_controller.py``). An older ``_data_dir``
        attribute was never actually assigned, so callers that consulted it
        always behaved as if no dataset were loaded."""
        review = getattr(self, "_review", None)
        if review is None:
            return None
        state = getattr(review, "_app_state", None)
        dataset = getattr(state, "dataset", None) if state is not None else None
        cur = getattr(dataset, "data_dir", None) if dataset is not None else None
        # Fall back to the legacy attribute in case a future refactor restores
        # it, so this helper never regresses below the old behaviour.
        if not cur:
            cur = getattr(review, "_data_dir", None)
        return cur

    def _current_dataset_root(self) -> Path | None:
        """The path to feed back to ``_load_path`` to reopen the current
        dataset. For an ``in/`` + ``out/`` layout the loaded ``data_dir`` is the
        ``out/`` folder, but ``_load_path`` wants the *root* (the folder holding
        both), so it can re-detect the layout and re-bind the raw ``in/`` images.
        Mirrors the reconstruction in ``_on_analyze_pipeline_complete``. Returns
        ``None`` when nothing is loaded."""
        cur = self._current_data_dir()
        if not cur:
            return None
        cur = Path(cur)
        if cur.name.lower() == "out" and (cur.parent / "in").is_dir():
            return cur.parent
        return cur

    # ── mode bar ─────────────────────────────────────────────────────────
    def sync_mode_bar(self) -> None:
        """Size the mode bar for where it is.

        At the desk it is the header's pill beside the application's name (window style W1, design language,
        ARCHITECTURE.md §8, *The window*): always shown, whatever the rail does, at the width its three segments need. In phone layout it is
        one control on the phone's own bar, unpinned.
        """
        bar = getattr(self, "_mode_seg", None)
        if bar is None:
            return
        # start-up: deferred so that the program starts sooner
        from core import phone_layout
        if phone_layout.is_on():
            # Phone layout: the bar is a control of its own on a band of
            # several, not the head of a left column. It is always there — the
            # left panel is closed most of the time — at its own width.
            bar.setVisible(True)
            # Unpinned: the band's spacer takes the slack, and the bar is laid
            # out at its size hint *when the layout runs* — a width pinned
            # here was measured before a restyle had grown its labels.
            bar.setMinimumWidth(0)
            bar.setMaximumWidth(16_777_215)   # Qt's QWIDGETSIZE_MAX
            return
        # At the desk the bar is the header's pill beside the application's name (window style W1), not the head
        # of the left column, so it stays when the rail collapses and is as wide as its three segments need.
        bar.setVisible(True)
        width = bar.sizeHint().width()
        if bar.width() != width:
            bar.setFixedWidth(width)

    # ── the Review action cluster ────────────────────────────────────────
    def _mount_review_actions(self, row) -> None:
        """Mount the top-right icons at the right end of the header row.

        The header row holds the wordmark and the version pill and is otherwise
        empty, so the icons go there: Split View's toggle (and its right-pane
        picker), the Review-only dataset cluster, the remote-node indicator,
        Storage, and Help last. They
        used to sit at the right end of the mode band below, where every icon
        took width from the page tabs sharing that band — on a narrow window
        the tab strip scrolled while the header above it stood empty.

        Split View builds its toggle into the Review band itself
        (``review/core/split_view.py``); it is re-parented here rather than
        built here, so the feature stays one-line removable and keeps its own
        show/hide logic, which acts on the widget wherever it sits.

        The header row ends in a stretch (``_build_ui``), so everything added
        here lands hard right. Help goes on last, so it keeps the rightmost
        slot in every mode while the cluster in front of it appears and
        disappears with the mode.
        """
        layout = row.layout()
        if layout is None:
            return
        split = getattr(getattr(getattr(getattr(self, "_review", None),
                                        "_ctx", None), "runtime", None),
                        "split", None)
        for w in (getattr(split, "toggle_btn", None),
                  getattr(split, "pane_combo", None),
                  getattr(self, "_review_actions", None),
                  getattr(self, "_remote_node_btn", None),
                  getattr(self, "_mcp_btn", None),
                  getattr(self, "_help_btn", None)):
            if w is not None:
                # Re-parenting by hand first: a widget that already belongs to
                # another layout must leave it, or that layout keeps a dead
                # item and the band below would still reserve its width.
                old = w.parentWidget()
                old_layout = old.layout() if old is not None else None
                if old_layout is not None and old is not row:
                    old_layout.removeWidget(w)
                layout.addWidget(w)
        self._sync_review_actions()

    def _sync_review_actions(self) -> None:
        """Show the dataset action cluster in Review only.

        Every one of them — reload, presentation mode, reset saved state,
        reveal the folder, reset the view — acts on the loaded dataset or on the
        plots drawn from it. In Analyze and Datasets they are controls with
        nothing behind them, so the cluster goes off screen there.

        The help button is not part of the cluster and is never hidden: the
        manual it opens covers all three modes, and the Analyze and Datasets
        panes are where a user most needs it.
        """
        box = getattr(self, "_review_actions", None)
        if box is None:
            return
        review = getattr(self, "_review", None)
        mode = review.currentMode() if hasattr(review, "currentMode") else "review"
        box.setVisible(mode == "review")

    def _install_mode_bar_sync(self) -> None:
        """Re-sync the bar whenever a mode's left panel is resized or toggled."""
        watcher = _ModeBarWidthSync(self)
        self._mode_bar_sync = watcher   # keep a reference alive
        panels = [getattr(self._review, "_sidebar_root", None)]
        panels += [getattr(getattr(self, name, None), "_left_sidebar", None)
                   for name in ("_analyze", "_datasets")]
        for panel in panels:
            if panel is not None:
                panel.installEventFilter(watcher)
        self.sync_mode_bar()

    # ── Phase 10 / 11 handlers ───────────────────────────────────────────
    def _on_titlebar_mode_seg(self, idx: int) -> None:
        """Titlebar mode-seg → ReviewApp's central pane stack.

        Segment order (Review, Analyze, Datasets) matches the central-pane stack
        index order, so the segment index maps straight through.
        """
        review = getattr(self, "_review", None)
        if review is None:
            return
        if self._phone is not None:
            # A mode picked with the side rail out: show that mode's page,
            # not its rail.
            self._phone.close_drawer()
        stack = getattr(review, "_central_pane_stack", None)
        if stack is not None and 0 <= idx < stack.count() and stack.currentIndex() != idx:
            stack.setCurrentIndex(idx)
        # The new mode's left panel is a different width from the old one's,
        # and the action cluster belongs to Review alone.
        self.sync_mode_bar()
        self._sync_review_actions()
        if self._phone is not None:
            self._phone.refresh()

    def _on_review_mode_changed(self, mode: str) -> None:
        """Mirror ReviewApp's mode change into the titlebar seg + status."""
        # The state holds the mode and the binder shows it in the bar (``ui/shell_controls.py``).
        shell = getattr(self, "_shell", None)
        if shell is not None:
            shell.note(mode=mode)
        self.sync_mode_bar()
        self._sync_review_actions()
        if self._phone is not None:
            self._phone.refresh()
        # Status dot now reflects dataset state (set by _update_dataset_chip),
        # not the Review/Analyze mode toggle — that's already shown by the
        # SegmentedControl itself.

    def _on_refresh_clicked(self) -> None:
        # Re-load the active dataset (Review's _load_path is the canonical
        # entry point).
        review = self._review
        if review is None or not hasattr(review, "_load_path"):
            return
        cur = self._current_dataset_root()
        if cur:
            try:
                review._load_path(Path(cur))
            except Exception:
                swallowed()  # was: pass (silent except)

    def _on_reset_view_clicked(self) -> None:
        """Reset the view tier — see ``core/reset_scopes_view.prompt_reset_view``."""
        review = self._review
        if review is None:
            return
        # start-up: deferred so that the program starts sooner
        from review.core.reset_scopes_view import prompt_reset_view
        prompt_reset_view(review._ctx)

    def _on_reset_saves_clicked(self) -> None:
        """Reset analysis decisions, chosen from a checklist, then reload.

        The scopes and what each one clears live in
        ``review/core/reset_scopes.py``; this handler only supplies
        the reload. It used to delete ``persistence.json`` and name the cleared
        state in its own dialog text, which is how that text came to promise two
        things the action did not do — manual cell curation, which lives in
        ``cell_overrides.json``, and plot groups, whose second copy in
        ``pipeline_info.json`` the reload restored immediately afterwards.
        """
        review = self._review
        if review is None:
            return
        cur = self._current_data_dir()
        if not cur:
            QMessageBox.information(
                self, "No dataset", "Load a dataset before resetting.")
            return

        # start-up: deferred so that the program starts sooner
        from review.core.reset_scopes_view import prompt_reset_analysis
        prompt_reset_analysis(review._ctx, reload_after=self._reload_current_dataset)

    def _open_storage_dialog(self) -> None:
        """Show the storage dialog, offering the open dataset's row cache too.

        Non-modal, and one dialog for the window's life: a click while it is
        open raises it; a click after it was closed shows the same one again
        with a fresh survey, rather than building another beside the hidden
        one. It asks which dataset is open each time it lists or clears.
        """
        # start-up: deferred so that the program starts sooner
        from ui.local_storage_view import StorageDialog

        dialog = self._storage_dialog
        if dialog is None:
            self._storage_dialog = StorageDialog(
                self, dataset_dir=self._current_dataset_root,
                run_active=lambda: bool(getattr(self._analyze, "_running", False)))
            self._storage_dialog.show()
            return
        if not dialog.isVisible():
            dialog.refresh()
            dialog.show()
        dialog.raise_()
        dialog.activateWindow()

    def _open_mcp_window(self) -> None:
        """Show the MCP window (``ui/mcp_window/``): one for this window's life, which stands beside it."""
        if self._mcp is None:
            # start-up: deferred so that the program starts sooner
            from ui.mcp_window.controller import McpController
            self._mcp = McpController(self)
        self._mcp.open()

    def _open_manage_remotes(self) -> None:
        """Open Manage Remotes from the header's remote-node indicator.

        Analyze's own opener is used, so the dialog is the same one the Analyze
        footer opens and "Run on" is rebuilt from disk when it closes, whichever
        mode it was opened from. The indicator is redrawn at once afterwards:
        a node released in the dialog should not stay green for two seconds.
        """
        analyze = getattr(self, "_analyze", None)
        if analyze is None:
            return
        try:
            analyze.open_manage_remotes()
        finally:
            btn = getattr(self, "_remote_node_btn", None)
            if btn is not None:
                btn.update_status()

    def _reload_current_dataset(self) -> None:
        """Reopen the dataset Review has loaded, so live state is re-read from
        disk — what a reset and a copy of analysis both need afterwards."""
        review = self._review
        cur = self._current_data_dir()
        if review is None or not cur:
            return
        root = self._current_dataset_root() or cur
        if hasattr(review, "_load_path"):
            review._load_path(Path(root))

    def _on_copy_analysis_clicked(self) -> None:
        """Offer copying analysis in (from a dataset or a recipe file) or saving it out.

        The menu, the dialogs, the fit check and the writes live in
        ``review/core/recipe_view.py``; this handler only supplies the reload
        and where the menu appears.
        """
        review = self._review
        if review is None:
            return
        # start-up: deferred so that the program starts sooner
        from review.core.recipe_view import copy_analysis_menu
        menu = copy_analysis_menu(review._ctx, self,
                                  reload_after=self._reload_current_dataset)
        # Under the dataset's own button, whose menu this was chosen from (it
        # has closed, so one menu is open); in phone layout that button is in
        # the rail's drawer, and the menu opens in the middle of the window.
        btn = getattr(review, "_dataset_btn", None)
        at = (btn.mapToGlobal(btn.rect().bottomLeft()) if btn is not None and btn.isVisible()
              else self.mapToGlobal(self.rect().center()))
        # ``popup``, not ``exec``: the menu must not block the event loop.
        menu.popup(at)

    def _dataset_tools(self) -> list:
        """The commands about the open dataset, in the order they are listed."""
        # start-up: deferred so that the program starts sooner
        from ui.dataset_tools import Tool
        return [
            Tool("Copy analysis…",
                 "Copy sample definitions, gating, ratio metrics, Batch Export groups and "
                 "saved plots from another dataset or a recipe file, with a preview of "
                 "what fits — or save this dataset's analysis as a recipe file.",
                 self._on_copy_analysis_clicked),
            Tool("Reveal folder",
                 "Show the current dataset's folder in your file manager.",
                 self._reveal_dataset_in_file_manager),
            Tool("Storage…",
                 "See how much space the app's logs, caches and temporary files take, "
                 "and clear them. Your data and analysis are not touched.",
                 self._open_storage_dialog),
            Tool("Reset view…",
                 "Reset selected wells, fold-change, per-tab controls, plot and figure "
                 "preferences, and the heatmap and Image Table layout. Sample "
                 "definitions, gating and curation are left alone.",
                 self._on_reset_view_clicked, destructive=True),
            Tool("Reset analysis…",
                 "Choose what to discard: sample definitions, gating, curation, ratio "
                 "metrics, smFISH thresholds, Batch Export groups. Your image and CSV "
                 "files are never touched.",
                 self._on_reset_saves_clicked, destructive=True),
        ]

    def _toggle_log_drawer(self) -> None:
        if self._log_drawer is None:
            # start-up: deferred so that the program starts sooner
            from widgets.drawer import Drawer
            # A wide, horizontal log panel that rises from the bottom edge (log
            # lines are long — a narrow side panel wrapped/clipped them).
            drawer = Drawer(self, edge="bottom", height_fraction=LOG_DRAWER_HEIGHT_FRACTION)
            body = QWidget(drawer)
            bl = QVBoxLayout(body)
            bl.setContentsMargins(0, 0, 0, 0)
            bl.setSpacing(theme_v2.Spacing.sm)
            head = QLabel("Application log")
            head.setProperty("textRole", "sectionHeading")
            bl.addWidget(head)
            # Where the crash record lives. It sits in a hidden folder, and the
            # one time anybody needs it is after the app has died — so the path
            # is named here, selectable, rather than only in the docs.
            where = QLabel(
                f"Startup and crash log: {_boot_diag.log_path()} — after a crash "
                f"the next launch keeps it as {_boot_diag.log_path().name}.1",
                body,
            )
            where.setWordWrap(True)
            where.setTextInteractionFlags(Qt.TextSelectableByMouse)
            where.setProperty("textRole", "label")
            bl.addWidget(where)
            self._log_view = _QTextEdit(body)
            self._log_view.setReadOnly(True)
            self._log_view.setObjectName("AppLogView")
            # A plain bar maps up to 500 entries onto the drawer's short track,
            # so a drag on it moved many lines per pixel; this one moves at
            # most one line per pixel of drag (widgets/fine_scroll_bar.py).
            # start-up: deferred so that the program starts sooner
            from widgets.fine_scroll_bar import FineScrollBar
            view = self._log_view
            view.setVerticalScrollBar(FineScrollBar(
                Qt.Vertical, view, max_rate=lambda: view.fontMetrics().lineSpacing()))
            bl.addWidget(self._log_view, 1)
            drawer.setContentWidget(body)
            self._log_drawer = drawer
            self._attach_log_ring_buffer()
        # Re-fill from ring buffer each open in case the drawer was rebuilt.
        try:
            self._log_view.setPlainText(entries_text(self._log_ring[-500:]))
        except Exception:
            swallowed()  # was: pass (silent except)
        if self._log_drawer.isVisible():
            self._log_drawer.close()
        else:
            self._log_drawer.open()
            badge = getattr(self, "_log_badge", None)
            if badge is not None:
                badge.clear()

    def _append_log_line(self, text: str) -> None:
        """Append one formatted record to the open drawer view (main-thread only).

        The "is the drawer even open?" test lives here rather than in the
        handler that produces the line, because the handler runs on whichever
        thread logged the record and ``isVisible()`` reads Qt widget state.
        Deciding it here means one thread — this one — ever asks.
        """
        try:
            drawer = getattr(self, "_log_drawer", None)
            if drawer is None or not drawer.isVisible():
                badge = getattr(self, "_log_badge", None)
                if badge is not None:
                    badge.notify(_log_line_tone(text))
                return
            view = getattr(self, "_log_view", None)
            if view is not None:
                append_entry(view, text)
        except Exception:
            swallowed()

    def _attach_log_ring_buffer(self) -> None:
        """Install a logging.Handler that keeps the last N records in
        ``self._log_ring`` (so the Log drawer has history to show) and appends
        new records live while the drawer is open.

        The whole app logs under the ``"review"`` logger, which sets
        ``propagate = False`` (see ``core/status_view.build_bottom``) — so a
        handler on the *root* logger, as this used to be, never receives those
        records and the drawer stays empty. Attach directly to ``"review"``
        (plus root, for the few ``__name__`` loggers under ``services/`` that
        still propagate). Every other ``allwell.*`` logger propagates to root
        too, which is how the warnings and errors that the Analyze and Datasets
        panes show in their own logs get here (``core/log_mirror.py``), along
        with uncaught exceptions and Qt warnings (``startup/boot_diag.py``).
        Called once at startup so records emitted before the
        drawer is first opened are captured. Idempotent."""
        if getattr(self, "_log_ring_attached", False):
            return

        # start-up: deferred so that the program starts sooner
        from core.worker_bridge import GuiLogRelay

        ring = self._log_ring
        # Built on the GUI thread (this method is only reached from the drawer
        # toggle and from startup), which is what makes its queued signal land
        # there. Records reach this handler on whichever thread logged them —
        # the remote runner's batch loop and fetcher both log from their own —
        # so nothing below may touch a widget.
        relay = GuiLogRelay(self._append_log_line)
        self._log_relay = relay

        class _RingHandler(_logging.Handler):
            def emit(self, record):
                try:
                    line = self.format(record)
                    ring.append(line)
                    if len(ring) > 1000:
                        del ring[:500]
                    # Unconditionally; ``_append_log_line`` decides on the GUI
                    # thread whether the drawer wants it.
                    relay.post(line)
                except Exception:
                    swallowed()  # was: pass (silent except)

        h = _RingHandler()
        h.setFormatter(log_formatter("%(asctime)s  %(levelname)-7s  %(name)s  %(message)s"))
        # Default level is WARNING — that hides every ``logger.info`` call
        # (progress streams, status updates, …). Lower the handler and each
        # target logger to INFO so the user sees what the app is doing.
        h.setLevel(_logging.INFO)
        for _name in ("review", ""):
            lg = _logging.getLogger(_name)
            if lg.level == _logging.NOTSET or lg.level > _logging.INFO:
                lg.setLevel(_logging.INFO)
            lg.addHandler(h)
        # Python ``warnings.warn`` calls (numpy, pandas, matplotlib, our own)
        # print to stderr by default, which a double-clicked app does not
        # have. Captured, they arrive on ``py.warnings``, which propagates to
        # the root handler above.
        _logging.captureWarnings(True)
        self._log_ring_attached = True

    def _open_dataset(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Open results directory")
        if not d:
            return
        self._nb.setCurrentIndex(0)
        if self._review is not None:
            self._load_in_review_later(Path(d))

    def _reveal_dataset_in_file_manager(self) -> None:
        """Reveal the currently-loaded dataset's folder in the host file
        manager (Finder on macOS, Explorer on Windows, the default file
        manager via ``xdg-open`` on Linux). Falls back to the standard
        Open-directory dialog when no dataset is loaded yet."""
        # The previously-loaded directory lives on
        # ``review._app_state.dataset.data_dir`` (set by
        # ``review/core/load_controller.py``). Earlier code consulted a
        # never-set ``_data_dir``/``_loaded_path`` attribute and therefore
        # always fell into the "open a dataset" dialog branch.
        cur = self._current_data_dir()
        if cur is None or not Path(cur).exists():
            # Nothing loaded — fall through to the "load a dataset" path so
            # the button still does something useful on a cold start.
            self._open_dataset()
            return
        path = str(Path(cur))
        try:
            if sys.platform == "darwin":
                import subprocess
                subprocess.Popen(["open", "-R", path])
            elif sys.platform.startswith("win"):
                import subprocess
                subprocess.Popen(["explorer", "/select,", path])
            else:
                from PySide6.QtCore import QUrl
                from PySide6.QtGui import QDesktopServices
                # ``xdg-open`` doesn't have a generic "reveal/select" mode;
                # open the containing folder so the user can spot the item.
                target = path if Path(path).is_dir() else str(Path(path).parent)
                QDesktopServices.openUrl(QUrl.fromLocalFile(target))
        except Exception:
            # Last-resort fallback — open the folder in Qt's default way.
            try:
                from PySide6.QtCore import QUrl
                from PySide6.QtGui import QDesktopServices
                QDesktopServices.openUrl(QUrl.fromLocalFile(path))
            except Exception:
                swallowed()  # was: pass (silent except)

    def _on_tab_change(self, idx: int) -> None:
        if self._review is None:
            return
        # QStackedWidget has no tabText — index 0 is Review, 1 is Analyze,
        # 2 is Datasets (matches the order they were added to self._nb and to
        # the mode-seg).
        if idx == 0:
            QTimer.singleShot(50, self._nudge_review)
        # ReviewApp's own mode-seg syncs via its _on_central_pane_changed;
        # nothing to do at this layer.

    def _on_analyze_pipeline_complete(self, output_dir: Path) -> None:
        if self._review is None:
            return
        dataset_path = output_dir
        if output_dir.name.lower() == "out" and (output_dir.parent / "in").is_dir():
            dataset_path = output_dir.parent
        self._nb.setCurrentIndex(0)
        self._load_in_review_later(dataset_path)

    def _load_in_review_later(self, dataset_path: Path, *, delay_ms: int = 50) -> None:
        """Load *dataset_path* into Review on a later event-loop turn, safely.

        Every hand-off to Review is deferred so the pane switch paints first,
        which puts the load inside a ``QTimer`` callback — and an exception
        escaping a Qt callback aborts the whole process under PySide6 >= 6.5.
        That is how a Suspend took the window down: the half-written output
        folder was handed to Review, the load raised, and the traceback named
        nothing but this timer. A dataset that will not load must cost the
        load, never the application and whatever run is going in it.
        """
        review = self._review
        if review is None:
            return
        # The load itself runs from a timer, so its own "asked by" line could name only the timer: who asked is
        # written here, when it is asked.
        _boot_diag.boot(f"dataset load: {dataset_path} asked for (by {_boot_diag.caller_chain()}); "
                        f"opens in {delay_ms} ms")

        def _load() -> None:
            try:
                review._load_path(dataset_path)
            except Exception:
                swallowed(f"loading {dataset_path} into Review failed",
                          level=logging.WARNING)

        # A timer still fires inside GUI-thread work that pumps the event loop
        # (an Image Table Generate drawing its progress bar), and a load there
        # would reset the dataset under the work: it waits for the work to end.
        QTimer.singleShot(delay_ms, lambda: _gui_busy.after_busy("review_dataset_load", _load))

    def _show_result_in_review(self, dataset_path: Path, *, when_idle: bool) -> str:
        """Load a recipe run's finished result into Review, as its recipe asked.

        *when_idle* is the unattended hand-off's manners: the window moves to Review
        only if nobody is using the app (``core.user_activity``). Someone
        working in Analyze or Datasets keeps their pane and the result loads
        behind them; someone looking at another dataset in Review is left
        alone entirely, since loading would replace what they are reading.
        Returns ``"switched"``, ``"loaded"``, ``"held"`` or ``"unavailable"``.
        """
        if self._review is None:
            return "unavailable"
        _user_activity.install()
        outcome = _user_activity.review_hand_off(
            when_idle=when_idle, idle=when_idle and _user_activity.is_idle(),
            on_review=self._nb.currentIndex() == 0)
        if outcome == "held":
            return outcome
        self._load_in_review_later(dataset_path)
        if outcome == "switched":
            self._nb.setCurrentIndex(0)
        return outcome

    def _open_dataset_in_review(self, dataset_path: Path) -> None:
        """Load a dataset root into Review and switch to it (from Datasets)."""
        if self._review is None:
            return
        self._nb.setCurrentIndex(0)
        self._load_in_review_later(dataset_path)

    def _reveal_analyze_pane(self) -> bool:
        """Switch to the Analyze pane and change nothing on it.

        The Job Queue's counterpart to :meth:`_open_dataset_in_analyze`, for a
        click on a row whose job is already running: Analyze has no rail entry
        in the Datasets pane to switch to, so getting the user to that job's
        progress means changing pane. Nothing else is touched — the pane is
        mid-run and its fields *are* the run's own progress display.

        The stack watcher installed by ``_install_mode_bar_sync`` re-syncs the
        mode bar off the index change, which is why this needs no explicit
        ``sync_mode_bar()`` (and why ``_open_dataset_in_analyze`` needs none
        either).
        """
        if self._analyze is None:
            return False
        self._nb.setCurrentIndex(1)
        return True

    def _reveal_datasets_pane(self) -> bool:
        """Switch to the Datasets pane and change nothing on it.

        The return leg of an Analyze queue session: "Add job → Analyze" and
        a queued Analyze row's Edit… take the user to the Analyze pane, and
        saving or cancelling brings them back to the Job Queue they started
        from rather than leaving them on a form that no longer stands for a job.
        """
        datasets = getattr(self, "_datasets", None)
        if datasets is None:
            return False
        index = self._nb.indexOf(datasets)
        if index < 0:
            return False
        self._nb.setCurrentIndex(index)
        return True

    def _open_dataset_in_analyze(
        self, dataset_path: Path, pipeline_info: dict | None = None,
        *, incremental: bool = False, force_wells: list[str] | None = None,
        only_wells: list[str] | None = None, settings_source: str = "",
    ) -> None:
        """Point the Analyze pane at a dataset folder and switch to it.

        Two callers, both handing Analyze a folder that is an Analyze *input*:

        * the Datasets OME-TIFF converter, whose output is a raw ``in/``
          dataset. When it assigned channel roles it passes a minimal
          ``pipeline_info``-shaped dict (nuclear/fluor/phase) so those fields
          arrive pre-filled.
        * Validate & Repair's **Complete this run in Analyze**, which passes the
          dataset's own recorded ``out/pipeline_info.json`` — so the run that
          finishes a partial one is configured exactly as the run that started
          it — together with ``incremental=True``, the run mode that processes
          the missing FOV-groups instead of skipping every well that already
          has output, and ``only_wells`` — the wells that still need work — so
          the run touches nothing that is already whole.

        The input field is written **after** the settings are applied, not
        before: a full sidecar's ``execution_options`` carries the ``input_dir``
        recorded on whatever machine ran the pipeline, and letting that win
        would point Analyze at a path that need not exist here. The folder the
        caller names is the one the user just picked, so it is authoritative.

        **The handoff has to be legible on arrival.** Everything it changes is
        either a field whose new value is indistinguishable from the old one at
        a glance, or — for *Fill in what's missing*, the setting that decides
        whether the run completes anything at all — a choice inside Run scope,
        a section that is folded by default. A correct handoff therefore looked exactly like
        landing on an untouched Analyze tab. So the section is unfolded and the
        run dashboard states what was set up, naming the dataset.

        *settings_source* says where *pipeline_info* came from when a caller made
        it (a sample dataset's suggested settings) rather than reading the
        dataset's sidecar; empty means the sidecar. Settings with a source also
        untick both run-time detection boxes (*Detect schema & channels* and
        *Also add channels found*), which would otherwise replace the channels
        those settings name.
        """
        if self._analyze is None:
            return
        self._nb.setCurrentIndex(1)
        if pipeline_info and hasattr(self._analyze, "_apply_pipeline_info"):
            self._analyze._apply_pipeline_info(pipeline_info)
        if pipeline_info and settings_source:
            # Settings a caller made (a sample's suggested settings) name the schema and every channel, and run-time
            # detection is not part of them: left ticked from earlier work, either box replaces those channels when
            # Run is pressed, or refuses the run (CHO's files carry one channel, the segmentation one).
            for name in ("_auto_detect_cb", "_add_detected_channels_cb"):
                box = getattr(self._analyze, name, None)
                if box is not None:
                    box.setChecked(False)
        edit = getattr(self._analyze, "_input_edit", None)
        if edit is not None:
            edit.setEnabled(True)
            if pipeline_info and hasattr(self._analyze, "z_restore_sets_input"):
                with self._analyze.z_restore_sets_input():   # the sidecar's restore waits for this folder's scan
                    edit.setText(str(dataset_path))
            else:
                edit.setText(str(dataset_path))
        # Run scope is the handoff's decision, all of it, so every control in it
        # is written whether or not the caller names a value. The sidecar just
        # applied restores what *its* run was told (Redo it / Fill in what's
        # missing, Force these wells), and anything left on the form from
        # earlier is still there: either would otherwise quietly narrow,
        # unforce, re-force or refuse the run this handoff is setting up.
        existing = getattr(self._analyze, "_existing_output_cb", None)
        if existing is not None:
            existing.setValue("incremental" if incremental else "skip")
        forced = [str(w).strip() for w in (force_wells or []) if str(w).strip()]
        force_edit = getattr(self._analyze, "_force_wells_edit", None)
        if force_edit is not None:
            force_edit.setText(", ".join(forced))
        only = [str(w).strip() for w in (only_wells or []) if str(w).strip()]
        only_edit = getattr(self._analyze, "_only_wells_edit", None)
        if only_edit is not None:
            only_edit.setText(", ".join(only))
        skip_edit = getattr(self._analyze, "_skip_wells_edit", None)
        if skip_edit is not None:
            skip_edit.setText("")
        if incremental or forced or only:
            reveal = getattr(self._analyze, "reveal_section", None)
            if callable(reveal):
                reveal("Run scope")
        refresh = getattr(self._analyze, "_refresh_output", None)
        if callable(refresh):
            refresh()
        self._announce_analyze_handoff(
            dataset_path, bool(pipeline_info), incremental, forced, only,
            settings_source=settings_source)

    def _announce_analyze_handoff(
        self, dataset_path: Path, applied_settings: bool, incremental: bool,
        force_wells: list[str] | None = None, only_wells: list[str] | None = None,
        *, settings_source: str = "",
    ) -> None:
        """State on the Analyze dashboard what the handoff just configured.

        Says whether the settings actually came from the dataset — a handoff
        whose sidecar could not be read still opens the folder, and a user who
        can't tell that apart from a fully configured one will press Run on a
        form holding whatever was in it before.
        """
        bits = [f"Opened {dataset_path.name}"]
        loaded = (f"settings filled from {settings_source}" if settings_source
                  else "settings loaded from its pipeline_info.json")
        bits.append(
            loaded if applied_settings
            else "settings NOT loaded — check the schema, channel tokens and "
                 "CSV prefix before running"
        )
        if only_wells:
            bits.append(
                f"only the {len(only_wells)} well(s) that need work will run "
                f"({', '.join(only_wells[:6])}{'…' if len(only_wells) > 6 else ''})"
                " — every other well is left as it is")
        if incremental:
            bits.append("Incremental is on, so only missing FOVs are processed")
        if force_wells:
            bits.append(
                f"{len(force_wells)} well(s) will be reprocessed in full "
                f"({', '.join(force_wells[:6])}"
                f"{'…' if len(force_wells) > 6 else ''}) — an incremental run "
                "would skip them"
            )
        dashboard = getattr(self._analyze, "_dashboard", None)
        if dashboard is not None:
            try:
                dashboard.set_status(" — ".join(bits) + ".")
            except Exception:
                swallowed()

    def _nudge_review(self) -> None:
        if self._review is None:
            return
        if hasattr(self._review, "_redraw"):
            try:
                self._review._redraw()
            except Exception:
                swallowed()  # was: pass (silent except)
        try:
            # start-up: deferred so that the program starts sooner
            from review.features.barplot.controller import redraw_bars
            redraw_bars(self._review)
        except Exception:
            swallowed()  # was: pass (silent except)

    def _confirm_close(self) -> bool:
        """Ask, once, before a close stops work that is running.

        A Datasets job is asked about in either layout. An Analyze run is asked about in phone layout only: at the desk
        closing is a deliberate act, while on a phone the window's close button is a corner of a maximized window under
        the thumb, and watching a run is what the phone is there for. When both are running, one question names both.

        A question that could not be asked is not consent (ARCHITECTURE §15):
        if the dialog raises, the answer is "no" and the window stays open
        with the work going. Letting the exception out would leave Qt's close
        event accepted, closing the window having skipped every teardown step
        ``closeEvent`` runs after this question.
        """
        # start-up: deferred so that the program starts sooner
        from core import phone_layout
        datasets = getattr(self, "_datasets", None)
        jobs = datasets.running_jobs() if datasets is not None else []
        analysis = _analyze_run_busy(self._analyze)
        if not jobs and not (analysis and phone_layout.is_on()):
            return True
        title, text = _close_question(jobs, analysis)
        try:
            answer = QMessageBox.question(
                self, title, text,
                QMessageBox.Close | QMessageBox.Cancel, QMessageBox.Cancel)
        except Exception:
            swallowed("the close confirmation could not be "
                      "asked; keeping the window open",
                      level=logging.WARNING)
            return False
        return answer == QMessageBox.Close

    def _qsettings(self):
        """This window's settings handle. See ``core/app_settings``.

        Kept as a method because two of this class's own methods call it, but
        it no longer *defines* where the settings are: a feature reaching for
        ``_qsettings`` on the object it happens to hold is how the
        recent-datasets list came to read every value as absent, since
        ``ctx.window`` is the review widget and this is the main window that
        contains it.
        """
        # start-up: deferred so that the program starts sooner
        from core.app_settings import app_settings
        return app_settings()

    def _restore_window_state(self) -> None:
        """Restore the main window geometry + splitter sizes saved from the
        previous session. Silent no-op the first time a user runs the app."""
        try:
            s = self._qsettings()
            geom = s.value("window/geometry")
            if geom is not None:
                self.restoreGeometry(geom)
            state = s.value("window/state")
            if state is not None:
                self.restoreState(state)
            # Splitter geometry lives inside the Review widget.
            if self._review is not None:
                h_pane = getattr(self._review, "_h_pane", None)
                if h_pane is not None:
                    sizes = s.value("review/h_pane_sizes")
                    if sizes is not None:
                        # QSettings serialises lists of int as list[str] on some
                        # backends; normalise.
                        try:
                            h_pane.setSizes([int(x) for x in sizes])
                        except Exception:
                            swallowed()  # was: pass (silent except)
        except Exception:
            swallowed()  # was: pass (silent except)

    def _save_window_state(self) -> None:
        # The geometry and splitter sizes saved here are the *desk* layout's.
        # Phone layout's maximized one-column window, or any window on a
        # phone-shaped desktop, would open the next desk launch in that shape.
        # start-up: deferred so that the program starts sooner
        from core import phone_layout
        screen = self.screen()
        avail = screen.availableGeometry() if screen is not None else None
        if phone_layout.is_on() or (
                avail is not None
                and phone_layout.is_phone_shaped(avail.width(), avail.height(),
                                                 screen.devicePixelRatio())):
            return
        try:
            s = self._qsettings()
            s.setValue("window/geometry", self.saveGeometry())
            s.setValue("window/state", self.saveState())
            if self._review is not None:
                h_pane = getattr(self._review, "_h_pane", None)
                if h_pane is not None:
                    s.setValue("review/h_pane_sizes", h_pane.sizes())
            # Written now: a close over a job that does not stop ends the process without destroying this object.
            s.sync()
        except Exception:
            swallowed()  # was: pass (silent except)

    def _show_close_notice(self, text: str):
        """Put *text* on screen before the close blocks the GUI thread; returns its dismisser.

        A toast held fully opaque (its fade-in would not run while the thread
        is blocked) plus the wait cursor, painted at once by a single event
        pass, because nothing else will be until the wait is over.
        """
        # start-up: deferred so that the program starts sooner
        from widgets.toast import Toast

        toast = Toast.show_message(self, text, kind="warn", msec=60_000)
        toast.hold_opaque()
        QApplication.setOverrideCursor(Qt.WaitCursor)
        QApplication.processEvents()

        def dismiss() -> None:
            QApplication.restoreOverrideCursor()
            toast.close()

        return dismiss

    def closeEvent(self, event) -> None:
        if not self._confirm_close():
            event.ignore()
            return
        self._save_window_state()
        _save_review_before_close(self._review)
        # Stop any in-flight Analyze run — AnalyzeTab's own closeEvent never
        # fires (it's a child widget), so without this a mid-run quit leaks the
        # local subprocess / remote SLURM allocation + scratch (audit L1). Also
        # stops the log poller re-arming (L2).
        _stop_analyze_runner(self._analyze, notice=self._show_close_notice)
        # A node the user kept granted (Manage Remotes) is given back, after the run on it has been stopped.
        _release_granted_nodes(notice=self._show_close_notice)
        # Datasets pane is also a child widget: stop any in-flight concatenate
        # worker before teardown so a mid-run quit doesn't leave a live thread.
        datasets = getattr(self, "_datasets", None)
        if datasets is not None and hasattr(datasets, "shutdown"):
            try:
                datasets.shutdown()
            except Exception:
                swallowed()
        # Review pane is also a child widget: signal its smFISH worker to abort
        # and disconnect the app-global focus watcher on close (audit L3/L4).
        if self._review is not None:
            try:
                # start-up: deferred so that the program starts sooner
                from review.runtime_app import teardown_review_pane
                teardown_review_pane(self._review)
            except Exception:
                swallowed()
            # Last: until all of the above has stopped, this window may still write in the dataset.
            self._review._app_state.dataset.window_record.close()
        super().closeEvent(event)

def _close_question(jobs: list[str], analysis: bool) -> tuple[str, str]:
    """The title and text that ask before closing over *jobs*, Datasets pages with a job running, and an Analyze run."""
    if not jobs:
        return ("Stop the running analysis?",
                "An analysis is running. Closing All-Well stops it.\n\nClose anyway?")
    names = [*jobs, "an analysis"] if analysis else list(jobs)
    if len(names) == 1:
        return ("Stop the running job?", f"{names[0]} is running. Closing All-Well stops it.\n\nClose anyway?")
    return ("Stop the running jobs?",
            f"{', '.join(names[:-1])} and {names[-1]} are running. Closing All-Well stops them.\n\nClose anyway?")


def _analyze_run_busy(analyze) -> bool:
    """Is an Analyze run in flight that closing the window would stop?"""
    runner = getattr(analyze, "_runner", None)
    if runner is None:
        return False
    busy = getattr(runner, "is_busy", None)
    if busy is None:
        busy = getattr(runner, "is_running", False)
    return bool(busy) and not getattr(runner, "was_suspended", False)


def _install_combobox_popup_widener() -> None:
    """Patch QComboBox.showPopup so the popup view sizes itself to the
    widest item text instead of inheriting the field's width — dropdown
    items elsewhere in the app were being clipped at the field width."""
    if getattr(QComboBox, "aw_popup_widened", False):
        return
    QComboBox.aw_popup_widened = True
    _original_show = QComboBox.showPopup

    def _wide_show(self) -> None:  # Qt API name
        view = self.view()
        if view is not None:
            fm = view.fontMetrics()
            max_w = 0
            for i in range(self.count()):
                w = fm.horizontalAdvance(self.itemText(i))
                if w > max_w:
                    max_w = w
            opt = QStyleOptionComboBox()
            self.initStyleOption(opt)
            scrollbar_w = view.verticalScrollBar().sizeHint().width() if view.verticalScrollBar() else 0
            extra = 28 + scrollbar_w   # padding + scrollbar room
            target = max(self.width(), max_w + extra)
            view.setMinimumWidth(target)
        _original_show(self)

    QComboBox.showPopup = _wide_show


def _phone_layout_at_startup(app) -> bool:
    """Start in phone layout? And if so, scale the size tokens now.

    Only when the user left it on *and* the screen is still one phone layout
    keeps (``phone_layout.keeps_phone_layout``: phone-shaped or near-square): a
    preference saved on the phone must not open the next desk launch as a
    phone. Scaling here — after the theme, before any widget exists — builds
    every widget at the phone's text size, including the ones that freeze a
    size at construction, at no cost; a live switch pays ~6 s for the same.
    """
    # start-up: deferred so that the program starts sooner
    from core import phone_layout
    from core.app_settings import app_settings
    try:
        s = app_settings()
        if not phone_layout.parse_bool(s.value(phone_layout.KEY_ON, False)):
            return False
        screen = app.primaryScreen()
        if screen is None:
            return False
        avail = screen.availableGeometry()
        if not phone_layout.keeps_phone_layout(avail.width(), avail.height(),
                                               screen.devicePixelRatio()):
            return False
        size = phone_layout.parse_text_size(
            s.value(phone_layout.KEY_TEXT_SIZE, phone_layout.DEFAULT_TEXT_SIZE))
        g = screen.geometry()
        unit = phone_layout.phone_unit(g.width(), g.height())
        theme_v2.apply_ui_scale(
            phone_layout.type_scale(unit, size, theme_v2.desk_body_size()))
        theme_v2.set_touch_unit(unit)
        return True
    except Exception:
        swallowed()
        return False


def use_bundled_fonts(app) -> None:
    """Make the bundled Inter / JetBrains Mono the application's fonts, as every launch does.

    Called by :func:`main` before any widget exists, and by the page-render test
    (``tests/_page_render_case.py``), which builds the window without ``main``. Left
    out there, the test measured whatever face the machine's fontconfig gives the
    generic "Sans Serif" — Inter in one container, DejaVu Sans on the CI runner —
    rather than the face the app ships, and reported clipping no user sees.
    """
    # Collapse both font-family tokens to single resolvable names so Qt's
    # QSS parser doesn't walk alias tables and warn at startup
    # ("qt.qpa.fonts: Populating font family aliases took NN ms. Replace
    # uses of missing font family ...").
    #
    # ``Typography.family`` is the proportional UI face, ``family_mono`` the
    # fixed-pitch face. Prefer the bundled Inter / JetBrains Mono (consistent
    # across platforms) and fall back to the OS default-app / fixed-pitch
    # families when the bundled files are unavailable. The CSS-style generics
    # ``sans-serif`` / ``monospace`` are NOT in Qt's font registry, so leaving
    # them there triggers the alias walk on every widget that uses QSS.
    # start-up: deferred so that the program starts sooner
    from startup.app_fonts import register_qt_fonts as _register_qt_fonts
    _ui_family, _mono_family = _register_qt_fonts()
    try:
        theme_v2.Typography.family = _ui_family or app.font().family()
    except Exception:
        theme_v2.Typography.family = _ui_family or ""
    # Widgets that read the app default font directly (not just via QSS) should
    # use the bundled face too — re-family the existing app font (keeps size).
    if _ui_family:
        _appfont = app.font()
        _appfont.setFamily(_ui_family)
        app.setFont(_appfont)
    try:
        from PySide6.QtGui import QFontDatabase as _QFontDatabase
        theme_v2.Typography.family_mono = _mono_family or _QFontDatabase.systemFont(
            _QFontDatabase.SystemFont.FixedFont
        ).family()
    except Exception:
        theme_v2.Typography.family_mono = _mono_family or ""


def main() -> None:
    # A pass still inside a well when the process ends must not abort it. First, so it runs after the other handlers.
    exit_status = arm_exit_past_running_threads(1)
    # Restrict matplotlib to the bundled fonts BEFORE anything imports it (the
    # first plot pulls matplotlib.figure -> font_manager). Skips matplotlib's
    # full system-font enumeration, which can cost minutes on first launch on a
    # Windows 365 Cloud PC. On a cold cache it seeds a placeholder font list so
    # that importing font_manager does not scan before the restriction exists
    # (see startup/mpl_bootstrap.py). Defensive: never blocks startup. The boot
    # log brackets it, so a stall here is visible as the last-reached milestone.
    _boot_diag.boot("mpl_bootstrap.configure() — limiting matplotlib font scan …")
    try:
        # start-up: deferred so that the program starts sooner
        from startup import mpl_bootstrap
        mpl_bootstrap.configure()
    except Exception:
        swallowed()
    _boot_diag.boot("mpl_bootstrap done")
    # The figure settings the plots are laid out against, over any matplotlibrc on the machine
    # (startup/mpl_rc.py): a site file's figure.dpi of 200 doubled every figure's text.
    # start-up: deferred so that the program starts sooner
    from startup import mpl_rc
    mpl_rc.pin()

    # faulthandler is already armed onto the boot log by startup.boot_diag at import
    # time; nothing more to do here.

    # Surface any misconfigured ALLWELL_* overrides once at startup (audit
    # X12) instead of letting a mistyped scratch/remotes path fall back
    # silently and only misbehave much later, mid-run.
    try:
        # start-up: deferred so that the program starts sooner
        from services.env import log_env_validation
        log_env_validation()
    except Exception:
        swallowed()  # diagnostics-only; never block startup

    # start-up: deferred so that the program starts sooner
    from core import debug_flags as _debug_flags

    # All ten, not the four that happened to be wired: a flag this file does not
    # set keeps whatever ``debug_flags`` ships, so editing the constant above had
    # no effect for six of them and two of those shipped ON.
    # ``tests/test_debug_flags_default_off.py`` holds both halves.
    for _flag in _debug_flags.FLAG_NAMES:
        # ``.get`` with the module's own value as the fallback, not
        # ``globals()[...]``: a roster that drifts ahead of this file's
        # constants would otherwise be a KeyError during ``main()``, i.e. the
        # app failing to start over a debug toggle.
        # ``tests/test_debug_flags_default_off.py`` keeps the two in step; this
        # is what happens on the day it does not.
        setattr(_debug_flags, _flag,
                globals().get(_flag, getattr(_debug_flags, _flag)))

    ap = argparse.ArgumentParser(
        description="All-Well: pipeline runner + well viewer",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    ap.add_argument("--data_dir", type=Path, default=None,
                    help="Pre-load a results directory into the Review tab on startup.")
    ap.add_argument("--theme", default=None, choices=theme_v2.available_themes(),
                    help="Palette for this launch (overrides the ALLWELL_THEME env var and the "
                         f"palette chosen in the app). Unset uses those, else {theme_v2.DEFAULT_THEME}.")
    args = ap.parse_args()

    _boot_diag.boot("creating QApplication (loads Qt platform plugin) …")
    app = QApplication.instance() or QApplication(sys.argv)
    _boot_diag.boot("QApplication created OK")
    _boot_diag.install_qt_cross_thread_trace()
    # A window that stops responding writes every thread's stack to the boot log.
    _boot_diag.install_hang_recorder(app)
    _install_combobox_popup_widener()
    use_bundled_fonts(app)
    # Apply the palette BEFORE building any widgets, so qss() and every widget's
    # cached inline QSS pick up its tokens: --theme, else ALLWELL_THEME, else the
    # user's stored choice, else the default (ui/palette_setting.py).
    # start-up: deferred so that the program starts sooner
    from ui.palette_setting import apply_startup_palette
    _active_theme = apply_startup_palette(args.theme)
    _boot_diag.boot(f"theme applied: {_active_theme}")
    _start_phone = _phone_layout_at_startup(app)
    # Every page's rules join the sheet before its first application, so no
    # later registration re-applies it (``AllWellApp.__init__`` says why).
    # start-up: deferred so that the program starts sooner
    from review import register_pane_sheets
    register_pane_sheets()
    app.setStyleSheet(theme_v2.qss())
    _boot_diag.boot("building main window (AllWellApp) …")
    win = AllWellApp(data_path=args.data_dir, start_in_phone_layout=_start_phone)
    _boot_diag.boot("main window built; showing")
    win.show()
    # After the window: its log drawer's handler now exists, so a previous
    # session that crashed or was killed is announced there, with its log's path.
    _boot_diag.announce_previous_ending()
    _boot_diag.boot("entering Qt event loop (startup complete)")
    exit_code = app.exec()
    # Only reached when the event loop returns. A session killed from outside —
    # out of memory, Force Quit — never writes this, and the next launch keeps
    # its log because of that (startup.boot_diag._ended_uncleanly).
    _boot_diag.mark_clean_exit()
    exit_status[0] = exit_code
    end_past_running_jobs(exit_status)
    sys.exit(exit_code)


if __name__ == "__main__":
    main()
