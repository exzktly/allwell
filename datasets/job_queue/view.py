"""Qt builder for the Job Queue page.

A header of queue-wide actions over a list of :class:`~datasets.job_queue.row.JobRow`
rows. The page owns widgets and emits intent;
:mod:`~datasets.job_queue.controller` wires it to the real
:class:`~datasets.job_queue.controller.QueueBridge`.

The rows sit in a plain ``QVBoxLayout`` rather than a ``QListWidget``, for two
reasons that both come out of updating a row in place. A ``QListWidgetItem``'s
size hint is set once from the row's ``sizeHint()``, so a row that later shows
or hides its second line changes height while the item's hint does not, and
the rows clip or overlap. And the drag-handle reorder is
``widgets/saved_selections_list.py``'s, which hosts its own rows in a box
layout — matching it makes that a like-for-like transfer. The page already
lives in a ``QScrollArea``, so the list widget's own scrolling was redundant
anyway.
"""

from __future__ import annotations

from PySide6.QtCore import QPoint, Signal
from PySide6.QtWidgets import (
    QAbstractButton,
    QLabel,
    QMenu,
    QVBoxLayout,
    QWidget,
)

from datasets.core.import_form import FormStore
from datasets.core.tool_page import tool_page
from datasets.job_queue.controls import QUEUE_SPECS
from datasets.job_queue.state import QueueViewState
from ui.controls.binding import Binder
from ui.controls.build import build_control
from ui import theme
from services.job_kinds import FOLDER_SOURCE_KINDS, KIND_LABEL, input_targets
from services.job_queue import JobSpec, JobState, downstream_ids, lineage
from datasets.job_queue.row import JobRow
from widgets import menu_exec
from widgets.owned_action import owned_action
from ui import text_roles

# The order the "Add job" menu offers the tools in — Analyze first because
# it is the run everything else exists to prepare for or tidy up after, then
# the Datasets tools in the order their own rail lists them.
#: The Add job menu's titled section that queues a saved recipe (a section: a menu holds commands only).
FROM_A_RECIPE = "From a recipe"

ADD_KINDS = ("analyze", "concatenate", "ome_import", "czi_import",
             "nd2_import", "validate",
             "subset", "import_loose", "merge_plates", "watch_folder")

_STATE_WORD = {
    JobState.PENDING: "pending",
    JobState.RUNNING: "running",
    JobState.SUCCEEDED: "done",
    JobState.FAILED: "failed",
    JobState.CANCELLED: "cancelled",
    JobState.BLOCKED: "blocked",
    JobState.INTERRUPTED: "interrupted",
    JobState.SUSPENDED: "suspended",
}




class JobQueuePage(QWidget):
    """The Job Queue feature body."""

    startToggled = Signal()
    stopRequested = Signal()
    stopJobRequested = Signal(str)
    clearCompletedRequested = Signal()
    clearAllRequested = Signal()
    addKindRequested = Signal(str)
    removeRequested = Signal(str)
    moveUpRequested = Signal(str)
    moveDownRequested = Signal(str)
    moveByRequested = Signal(str, int)
    editRequested = Signal(str)
    duplicateRequested = Signal(str)
    retryRequested = Signal(str, bool)
    chainRequested = Signal(str, str)
    linkRequested = Signal(str, str, str)
    nextStepRequested = Signal(str, str, str)
    showRequested = Signal(str)
    saveRecipeRequested = Signal(str)
    recipeLogRequested = Signal(str)
    applyRecipeRequested = Signal(str)
    manageRecipesRequested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._rows: dict[str, JobRow] = {}
        self._order: list[str] = []
        #: (name, one-line chain) per saved recipe, for the Recipes menu.
        self._recipes: list[tuple[str, str]] = []
        self._state = QueueViewState()
        self._binder = Binder(FormStore(self._state, "queue", intents={
            "clear_completed": lambda: self.clearCompletedRequested.emit(),
            "clear_all": lambda: self.clearAllRequested.emit(),
            "add": lambda: self._open_add_menu(self._add_btn),
            "add_empty": lambda: self._open_add_menu(self._empty_add_btn),
            "stop": lambda: self.stopRequested.emit(),
            "start": lambda: self.startToggled.emit(),
        }))
        self._build_ui()

    def _spec_widget(self, spec_id: str):
        """The button for the action spec *spec_id*, bound to the page's binder."""
        spec = QUEUE_SPECS[spec_id]
        widget, adapter = build_control(spec, None, store=self._binder.store)
        self._binder.attach(spec, widget, adapter, home=spec.place.home)
        return widget

    def _build_ui(self) -> None:
        # Wrap in a scroll area — see datasets/concatenate/view.py's _build_ui
        # for why. A long job list would otherwise be crushed into whatever
        # space is left, the same problem the other six pages were fixed
        # against.
        self._scroll, outer = tool_page(
            self, "Job Queue",
            "Line up Analyze runs and Datasets tools to work through "
            "unattended, in order.",
            more="One job runs at a time — except that an "
            "Analyze run on a remote host, and a Watch Folder job, can each "
            "run beside one job on this computer, when they share no folder. "
            "A queued run proceeds without the interactive confirmations its "
            "own page would show, since there's no one there to ask. "
            "Pause winds the running job down and keeps what it has finished, "
            "so starting the queue again — even in a new session — carries on "
            "from there. Stop discards whatever is in flight.")

        outer.addWidget(self._build_header())
        outer.addWidget(self._build_summary())

        # The guidance for an empty queue is a plain caption, not a row inside
        # the list. Put inside, it had to bring the whole list with it — a
        # bordered box carrying a layout stretch, so one sentence rendered as
        # a page-height empty panel.
        # The empty state (ARCHITECTURE.md §8, *The pages*): a card with a heading, two lines and one button.
        from PySide6.QtCore import Qt as _Qt

        from widgets.card import Card
        self._empty_hint = Card(parent=self)
        heading = QLabel("No jobs queued", self._empty_hint)
        heading.setProperty("textRole", "sectionHeading")
        lines = QLabel(
            "Add a job here, or choose “Add to queue” on any Analyze run or Datasets tool. "
            "Jobs run one at a time, in order, without stopping to ask; once one is here, "
            "its ⋯ menu can set up the next to work on its output.", self._empty_hint)
        lines.setProperty("textRole", "help")
        lines.setWordWrap(True)
        lines.setAlignment(_Qt.AlignHCenter)
        self._empty_text = lines
        self._empty_add_btn = self._spec_widget("queue_add_empty")
        body = self._empty_hint.body()
        body.setContentsMargins(0, theme.Spacing.lg, 0, theme.Spacing.lg)
        body.addWidget(heading, 0, _Qt.AlignHCenter)
        body.addWidget(lines)
        body.addWidget(self._empty_add_btn, 0, _Qt.AlignHCenter)
        outer.addWidget(self._empty_hint)

        self._list = QWidget(self)
        self._list.setObjectName("JobQueueList")
        self._list_layout = QVBoxLayout(self._list)
        self._list_layout.setContentsMargins(0, 0, 0, 0)
        self._list_layout.setSpacing(0)
        outer.addWidget(self._list)

        # Trailing stretch so an empty page ends under its caption instead of
        # stretching whatever is left to fill the scroll area's viewport.
        outer.addStretch(1)
        self._show_empty_hint()
        self._binder.refresh()

    def _build_header(self) -> QWidget:
        # One line at any width (``widgets.overflow_row``), never a row that sets the page's least width: held on one
        # row of a box layout, the buttons stretched the rows beneath past a narrow window and pushed every status chip
        # and ⋯ off its right edge, and wrapped onto two lines they no longer read as one row. Start and Stop always
        # show; the commands that do not fit are a ⋯ menu at the end, Clear all (the blunt one) the first to go.
        from widgets.overflow_row import OverflowRow
        header = OverflowRow(self)




        self._clear_btn = self._spec_widget("queue_clear_completed")
        header.add(self._clear_btn)

        # The blunt one, beside the careful one. Clear completed keeps what is
        # still waiting; this empties the queue, so the controller asks first.
        self._clear_all_btn = self._spec_widget("queue_clear_all")
        header.add(self._clear_all_btn, overflow_first=True)
        # The page can now answer "how do I add one?" by itself. Previously
        # the only thing here was a button for Analyze specifically, and every
        # other kind had to be started from its own page.
        self._add_btn = self._spec_widget("queue_add")
        header.add(self._add_btn)
        # Pause winds the running job down and keeps its progress; this
        # discards whatever is in flight. Two buttons because they are two
        # different answers to "I want this to stop", and the destructive one
        # should never be the one reached for by default.
        self._stop_btn = self._spec_widget("queue_stop")
        header.add(self._stop_btn, keep=True)
        # The primary action last, as on every Datasets tool page's foot row (datasets/core/tool_page.py).
        self._start_btn = self._spec_widget("queue_start")
        header.add(self._start_btn, keep=True)
        return header

    def _build_summary(self) -> QWidget:
        wrap = QWidget(self)
        col = QVBoxLayout(wrap)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(theme.Spacing.xs)
        self._summary = QLabel("", self)
        self._summary.setProperty("textRole", "help")
        col.addWidget(self._summary)
        # What loading the queue had to repair. Silent before this: a queue
        # that came back from a crash with a job marked interrupted said so
        # nowhere the user could see.
        self._notes = QLabel("", self)
        text_roles.set_role(self._notes, text_roles.HELP, tone=text_roles.ATTENTION)
        self._notes.setWordWrap(True)
        self._notes.setVisible(False)
        col.addWidget(self._notes)
        return wrap

    def _open_add_menu(self, pressed=None) -> None:
        menu = self.build_add_menu()
        menu_exec.exec_transient_menu(menu, self.add_menu_anchor(pressed if pressed is not None else self.sender()))

    def add_menu_anchor(self, pressed) -> QPoint:
        """Where the Add job menu opens: under the button pressed — the header's, or the empty state's in the
        middle of the page (#1385 review row E4: it opened under the header's whichever was pressed)."""
        button = pressed if isinstance(pressed, QAbstractButton) else self._add_btn
        return button.mapToGlobal(button.rect().bottomLeft())

    def build_add_menu(self) -> QMenu:
        """The "Add job" menu, returned rather than opened.

        Same reason as ``JobRow.build_menu``: exec()ing a popup under the
        offscreen platform blocks, and pytest's signal timeout cannot
        interrupt Qt's C++ event loop.
        """
        menu = QMenu(self)
        menu.setObjectName("AddJobMenu")
        for kind in ADD_KINDS:
            act = owned_action(menu, KIND_LABEL.get(kind, kind))
            act.triggered.connect(lambda _checked=False, k=kind:
                                  self.addKindRequested.emit(k))
        # Applying a recipe adds jobs too, so it is a part of this menu rather than a *Recipes* button beside the
        # *Recipes* tab, which read as the same thing twice (design tracker P22). A titled section, not a submenu:
        # a menu holds commands only (tests/test_a_menu_holds_commands_only.py).
        menu.addSection(FROM_A_RECIPE)
        self._add_recipe_actions(menu)
        return menu

    def recipe_actions(self, menu: QMenu) -> list:
        """The actions of *menu*'s *From a recipe* section, in order: what :meth:`build_add_menu` offers for
        recipes, read back for a caller that wants only that half."""
        acts = menu.actions()
        heading = next(i for i, a in enumerate(acts) if a.isSeparator() and a.text() == FROM_A_RECIPE)
        return [a for a in acts[heading + 1:] if not a.isSeparator()]

    def _add_recipe_actions(self, menu: QMenu) -> None:
        """The queue's half of recipes only: apply one (which adds jobs here), or go to the Recipes page, which
        owns everything else about them — renaming, copying, sharing, deleting, and every run's log. Offering
        Delete here as well put the same action in two places."""
        if not self._recipes:
            note = owned_action(menu, "No recipes yet — open a queued job's ⋯ menu "
                                      "and choose “Save chain as recipe…”")
            note.setEnabled(False)
        for name, summary in self._recipes:
            act = owned_action(menu, f"Apply “{name}”…")
            act.setToolTip(summary)
            act.triggered.connect(
                lambda _checked=False, n=name: self.applyRecipeRequested.emit(n))
        owned_action(menu, "Manage recipes…").triggered.connect(self.manageRecipesRequested)

    def set_recipes(self, recipes: list[tuple[str, str]]) -> None:
        """The saved recipes the Recipes menu offers, as (name, chain)."""
        self._recipes = list(recipes)

    # ── public API used by the controller ───────────────────────────────
    def _show_empty_hint(self) -> None:
        """Swap the list out for the one-line caption."""
        self._clear_rows()
        self._list.setVisible(False)
        self._empty_hint.setVisible(True)
        self._set_has_jobs(False)

    def _set_has_jobs(self, has: bool) -> None:
        if self._state.has_jobs != has:
            self._state.has_jobs = has
            self._binder.refresh()          # the header's Add job shows once the empty state's has gone

    def _clear_rows(self) -> None:
        for row in self._rows.values():
            row.setParent(None)
            row.deleteLater()
        self._rows.clear()
        self._order.clear()

    def set_jobs(self, jobs: list[JobSpec]) -> None:
        """Render *jobs*, reusing the existing rows whenever the queue's
        membership and order are unchanged.

        The page refreshes on every ``queueChanged``, and during a run that
        includes each status-message tick. Rebuilding every row for those
        threw away the scroll position and any hover state several times a
        second; now only a genuine add, remove or reorder rebuilds.
        """
        if not jobs:
            self._show_empty_hint()
            return
        self._empty_hint.setVisible(False)
        self._list.setVisible(True)
        self._set_has_jobs(True)

        # One number per job, its place in the queue, on every row and in every
        # menu: rows used to count pending jobs only while menus counted
        # positions, so "3." named two different jobs on one screen.
        positions = {job.id: i + 1 for i, job in enumerate(jobs)}
        ids = [job.id for job in jobs]
        if ids != self._order:
            self._rebuild_rows(jobs)
        for job in jobs:
            row = self._rows.get(job.id)
            if row is not None:
                downstream = downstream_ids(jobs, job.id)
                row.update_from(job, ordinal=positions[job.id],
                                predecessors=self._sources_for(
                                    job, self._predecessors_for(job.id, jobs), jobs),
                                below=self._sources_for(
                                    job, self._below_for(job.id, jobs), jobs),
                                others=self._others_for(job.id, jobs),
                                positions=positions,
                                finished_downstream=sum(
                                    1 for j in jobs
                                    if j.id in downstream and j.state in JobState.CLEARABLE))

    @staticmethod
    def _predecessors_for(job_id: str, jobs: list[JobSpec]) -> list[tuple[str, str]]:
        """The jobs above *job_id*, as (id, label) for its "Run after" menu.

        Only the ones above: the queue refuses an order that would place a
        chained job before its predecessor, so offering the rest would be
        offering choices that cannot be made.
        """
        out: list[tuple[str, str]] = []
        for job in jobs:
            if job.id == job_id:
                break
            out.append((job.id, job.label or job.kind))
        return out

    @staticmethod
    def _sources_for(job: JobSpec, offered: list[tuple[str, str]],
                     jobs: list[JobSpec]) -> list[tuple[str, str]]:
        """*offered*, narrowed to the jobs that can be *job*'s input.

        A kind that reads a dataset can take any job's output. A kind that
        reads files — a converter, Zip loose — can take only a Watch folder
        job's, since a watched folder is the one output that is files rather
        than a dataset (``services.job_kinds.FOLDER_INPUT_TARGETS``).
        """
        if input_targets(job.kind):
            return offered
        kinds = {j.id: j.kind for j in jobs}
        return [(jid, label) for jid, label in offered
                if kinds.get(jid) in FOLDER_SOURCE_KINDS]

    @staticmethod
    def _below_for(job_id: str, jobs: list[JobSpec]) -> list[tuple[str, str]]:
        """The jobs below *job_id* it could read from by moving below them:
        not the ones that read from it, which would make a loop."""
        ids = [j.id for j in jobs]
        if job_id not in ids:
            return []
        after = jobs[ids.index(job_id) + 1:]
        readers = downstream_ids(jobs, job_id)
        return [(j.id, j.label or j.kind) for j in after if j.id not in readers]

    @staticmethod
    def _others_for(job_id: str, jobs: list[JobSpec]) -> list[tuple[str, str]]:
        """Every other job whose output could still arrive, as (id, label),
        for a next step's second dataset. Not limited to the jobs above: the
        next step is added at the end of the queue, after both. Not the jobs
        this one reads from or that read from it: combining a dataset with
        its own source, or with what was made from it, is never meant."""
        stopped = JobState.FAILURE_LIKE | {JobState.BLOCKED}
        related = lineage(jobs, job_id)
        return [(job.id, job.label or job.kind) for job in jobs
                if job.id != job_id and job.state not in stopped and job.id not in related]

    def _rebuild_rows(self, jobs: list[JobSpec]) -> None:
        self._clear_rows()
        for job in jobs:
            row = JobRow(job, self._list)
            row.removeClicked.connect(self.removeRequested)
            row.moveUpClicked.connect(self.moveUpRequested)
            row.moveDownClicked.connect(self.moveDownRequested)
            row.editClicked.connect(self.editRequested)
            row.duplicateClicked.connect(self.duplicateRequested)
            row.saveRecipeClicked.connect(self.saveRecipeRequested)
            row.recipeLogClicked.connect(self.recipeLogRequested)
            row.stopClicked.connect(self.stopJobRequested)
            row.retryClicked.connect(self.retryRequested)
            row.chainRequested.connect(self.chainRequested)
            row.linkRequested.connect(self.linkRequested)
            row.nextStepRequested.connect(self.nextStepRequested)
            row.dragMoveBy.connect(self.moveByRequested)
            row.rowClicked.connect(self.showRequested)
            self._list_layout.addWidget(row)
            self._rows[job.id] = row
        self._order = [job.id for job in jobs]

    def set_summary(self, counts: dict[str, int]) -> None:
        """The one-line tally above the list. States with no jobs are left
        out — a row of zeroes is noise, and "0 failed" is not news."""
        parts = [f"{counts.get(state, 0)} {word}"
                 for state, word in _STATE_WORD.items() if counts.get(state)]
        self._summary.setText("  ·  ".join(parts))
        self._summary.setVisible(bool(parts))
        # Offered only while there is something it would remove: a running job
        # is the one thing it leaves.
        self._state.clearable = any(n for state, n in counts.items() if state != JobState.RUNNING)
        self._binder.refresh()

    def set_repair_notes(self, notes: list[str]) -> None:
        self._notes.setText("  ".join(notes))
        self._notes.setVisible(bool(notes))

    def set_started(self, started: bool) -> None:
        self._state.started = bool(started)
        self._binder.refresh()          # the primary's label follows the state

    def set_job_running(self, running: int) -> None:
        """Stop only means something while a job is actually in flight, and
        says how many it stops: with a remote Analyze beside a local job,
        one button cancelling both must not read as cancelling one. A row's
        own ⋯ ▸ Stop this job stops just that one."""
        n = int(running)
        self._state.running_jobs = n         # Stop appears only while a job runs, and says so (its spec)
        self._binder.refresh()          # the stop button's label follows how many are running
