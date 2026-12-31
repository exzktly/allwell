"""datasets/tab.py — DatasetsTab widget, the third top-level pane.

The Datasets pane sits beside Analyze and Review. Like Review it has a left
sidebar that lists page "features"; unlike Review it has **no well picker** — the
sidebar is a plain :class:`~widgets.rail_nav.RailNav` page navigator over a
:class:`~widgets.page_stack.NamedPageStack`. It is a peer of
``AnalyzeTab``: a self-contained ``QWidget`` that owns its own ``_left_sidebar``
(which the shell's ``apply_sidebar_visibility`` shows/hides per mode).

Features are declared in one small local list (:data:`_FEATURES`) — adding a
future Datasets feature is a one-line entry, mirroring Review's feature registry
without pulling in its well/selection-scoped machinery.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QScrollArea,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from core.safe import swallowed
from ui import theme
from widgets.context_banner import ContextBanner
from services.job_kinds import INPUT_TARGETS
from widgets.rail_nav import RailNav
from widgets.page_stack import NamedPageStack
from datasets.core.tool_page import scroll_to
from datasets.concatenate.controller import ConcatenateController
from datasets.demo_data import card_compute, catalogue
from datasets.demo_data.controller import DemoDataController
from datasets.import_loose.controller import ImportLooseController
from datasets.job_queue.controller import JobQueueController
from datasets.job_queue.automation_view import QUEUE, RECIPES, AutomationPage
from datasets.job_queue.recipes_controller import RecipesController
from datasets.merge_plates.controller import MergePlatesController
from datasets.czi_import.controller import CziImportController
from datasets.nd2_import.controller import Nd2ImportController
from datasets.ome_import.controller import OmeImportController
from datasets.subset.controller import SubsetController
from datasets.validate.controller import ValidateController
from datasets.watch_folder.controller import WatchFolderController

# Kinds a Datasets controller can queue itself under — registered against the
# Job Queue page once every controller (including Analyze, injected from
# outside) has been built.
_QUEUEABLE_KINDS = ("concatenate", "ome_import", "czi_import", "nd2_import",
                    "validate", "subset", "import_loose", "merge_plates",
                    "watch_folder")


@dataclass(frozen=True)
class _Feature:
    """A Datasets-pane page: its rail label, icon, and a factory.

    ``build(tab)`` returns ``(page_widget, teardown_or_None)`` — the teardown is
    called on app close so a running worker can stop cleanly.
    """

    name: str
    icon: str
    build: Callable[["DatasetsTab"], tuple[QWidget, Callable[[], None] | None]]
    # The job-queue kind this page runs, so an edit session can find the page
    # for a job without a second name -> kind map to keep in step. None for a
    # page that is not a queueable tool (Sample Data, and Automation, which
    # holds the queue and is found by its builder, not by this field).
    kind: str | None = None
    # The eyebrow the tool is listed under in the rail (ARCHITECTURE.md §8, *The pages*): Get started, Combine,
    # Convert or Maintain. A new tool names its group; the rail draws a caption wherever the group changes.
    group: str = ""


def _build_demo_data(tab: "DatasetsTab") -> tuple[QWidget, Callable[[], None] | None]:
    """Sample Data. Its converter is Zip Loose Folder's own, passed in here because a tool imports no other tool
    (ARCHITECTURE §6b); a build without it shows the downloaded samples disabled with the reason. Analyze's answer to
    "what stops tracking on this computer" is passed the same way, duck-typed, so a sample whose settings track
    cells says so before it runs; ``None`` where Analyze or its Track cells section is absent."""
    from datasets.import_loose.apply import convert_to_new_destination

    tracking = getattr(tab._analyze_controller, "_local_tracking_problem", None)
    controller = DemoDataController(
        on_open_in_analyze=tab._open_sample_in_analyze, on_open_in_review=tab._open_in_review,
        converters={"loose": convert_to_new_destination},
        tracking_problem=tracking if callable(tracking) else None)
    tab._controllers["demo_data"] = controller
    _offer_sample_datasets(tab, controller)
    return controller.page, controller.shutdown


#: The wording of the list behind Analyze's Browse arrow (``_offer_sample_datasets``).
SAMPLE_MENU = "Sample dataset"
SAMPLE_MENU_EMPTY = "No sample datasets"
SAMPLE_MENU_TIP = ("Browse for a folder — or, from the arrow, choose a sample dataset or the output of a job in the "
                   "Job Queue.")
SAMPLE_READY = "{title} — ready"
SAMPLE_NOT_MADE = "{title} — not made yet"
SAMPLE_NOT_DOWNLOADED = "{title} — not downloaded"


def _offer_sample_datasets(tab: "DatasetsTab", controller) -> None:
    """Put "Sample dataset ▸" behind Analyze's Browse arrow, one entry per catalogue sample (ruling S4). Offered
    before the Job Queue offers its list, so it is the upper of the two. Duck-typed, like the queue's."""
    offer = getattr(tab._analyze_controller, "offer_sample_datasets", None)
    if callable(offer):
        offer(SAMPLE_MENU, lambda: _sample_entries(controller), tab.open_sample, SAMPLE_MENU_EMPTY,
              SAMPLE_MENU_TIP)


def _sample_entries(controller) -> list[tuple[str, str]]:
    entries = []
    for sample in catalogue.CATALOGUE:
        if controller.state_of(sample.id).state == card_compute.READY:
            label = SAMPLE_READY
        else:
            label = SAMPLE_NOT_DOWNLOADED if sample.archive else SAMPLE_NOT_MADE
        entries.append((sample.id, label.format(title=sample.title)))
    return entries


def _build_concatenate(tab: "DatasetsTab") -> tuple[QWidget, Callable[[], None] | None]:
    controller = ConcatenateController(
        on_open_in_review=tab._open_in_review, on_add_to_queue=tab._add_to_queue)
    tab._controllers["concatenate"] = controller
    return controller.page, controller.shutdown


def _build_ome_import(tab: "DatasetsTab") -> tuple[QWidget, Callable[[], None] | None]:
    controller = OmeImportController(
        on_open_in_analyze=tab._open_in_analyze, on_add_to_queue=tab._add_to_queue)
    tab._controllers["ome_import"] = controller
    return controller.page, controller.shutdown


def _build_czi_import(tab: "DatasetsTab") -> tuple[QWidget, Callable[[], None] | None]:
    controller = CziImportController(
        on_open_in_analyze=tab._open_in_analyze, on_add_to_queue=tab._add_to_queue)
    tab._controllers["czi_import"] = controller
    return controller.page, controller.shutdown


def _build_nd2_import(tab: "DatasetsTab") -> tuple[QWidget, Callable[[], None] | None]:
    controller = Nd2ImportController(
        on_open_in_analyze=tab._open_in_analyze, on_add_to_queue=tab._add_to_queue)
    tab._controllers["nd2_import"] = controller
    return controller.page, controller.shutdown


def _build_validate(tab: "DatasetsTab") -> tuple[QWidget, Callable[[], None] | None]:
    controller = ValidateController(
        on_open_in_analyze=tab._open_in_analyze, on_add_to_queue=tab._add_to_queue)
    tab._controllers["validate"] = controller
    return controller.page, controller.shutdown


def _build_subset(tab: "DatasetsTab") -> tuple[QWidget, Callable[[], None] | None]:
    controller = SubsetController(
        on_open_in_review=tab._open_in_review, on_add_to_queue=tab._add_to_queue)
    tab._controllers["subset"] = controller
    return controller.page, controller.shutdown


def _build_import_loose(tab: "DatasetsTab") -> tuple[QWidget, Callable[[], None] | None]:
    controller = ImportLooseController(
        on_open_in_analyze=tab._open_in_analyze, on_add_to_queue=tab._add_to_queue)
    tab._controllers["import_loose"] = controller
    return controller.page, controller.shutdown


def _build_merge_plates(tab: "DatasetsTab") -> tuple[QWidget, Callable[[], None] | None]:
    controller = MergePlatesController(
        on_open_in_review=tab._open_in_review, on_add_to_queue=tab._add_to_queue)
    tab._controllers["merge_plates"] = controller
    return controller.page, controller.shutdown


def _build_watch_folder(tab: "DatasetsTab") -> tuple[QWidget, Callable[[], None] | None]:
    controller = WatchFolderController(on_add_to_queue=tab._add_to_queue)
    tab._controllers["watch_folder"] = controller
    return controller.page, controller.shutdown


def _build_automation(tab: "DatasetsTab") -> tuple[QWidget, Callable[[], None] | None]:
    """Automation: the Job Queue, Recipes and Runs as tabs of one page.

    Built last, like the Job Queue it holds — every other feature's controller
    already exists in ``tab._controllers`` when the queue registers them.
    """
    queue_page, queue_teardown = _build_job_queue(tab)
    queue = tab._controllers["job_queue"]
    holder: dict = {}

    def show_tab(name: str) -> None:
        tab._show_page("Automation")
        holder["page"].show_tab(name)

    recipes = RecipesController(queue.recipes, queue.bridge,
                                state_dir=tab._queue_state_dir, show_tab=show_tab)
    page = AutomationPage(queue_page, recipes.page, recipes.runs_page)
    holder["page"] = page

    def show_run(run_id: str) -> bool:
        if run_id and recipes.select_run(run_id):
            return True
        show_tab(RECIPES)
        return True

    queue.set_recipes_page_hook(show_run)
    # A recipe's "open the result in Review": the shell's hand-off, which moves
    # the window only when nobody is using the app.
    queue.bridge.review_hook = tab._on_show_in_review
    tab._controllers["recipes"] = recipes
    tab._automation = page
    return page, queue_teardown


def _build_job_queue(tab: "DatasetsTab") -> tuple[QWidget, Callable[[], None] | None]:
    """Built last — every other feature's controller already exists in
    ``tab._controllers`` by the time this registers them against the bridge."""
    controller = JobQueueController(state_dir=tab._queue_state_dir)
    for kind in _QUEUEABLE_KINDS:
        controller.register(kind, tab._controllers[kind])
    if tab._analyze_controller is not None:
        controller.register("analyze", tab._analyze_controller)
        controller.set_analyze_provider(
            tab._analyze_controller.collect_spec,
            getattr(tab._analyze_controller, "validate_for_queue", None))
        # The reverse of the injection above: Analyze's own "Add to queue" button
        # needs somewhere to send a run, and neither module imports the other.
        sink = getattr(tab._analyze_controller, "set_queue_sink", None)
        if callable(sink):
            sink(lambda spec: controller.add_job("analyze", spec))
    controller.set_session_hooks(tab._begin_session, tab._end_session)
    controller.set_reveal_hook(tab._reveal_page)
    _offer_queued_outputs(tab, controller)
    tab._controllers["job_queue"] = controller
    return controller.page, controller.shutdown


#: The wording behind each dataset input's Browse arrow. One place, so the
#: Datasets pages and Analyze say the same thing.
QUEUED_OUTPUT_MENU = "Output of a queued job"
QUEUED_OUTPUT_EMPTY = "No queued job writes a dataset yet"
QUEUED_OUTPUT_TIP = ("Browse for a folder — or, from the arrow, choose the "
                     "output of a job in the Job Queue, before it has run.")


def _offer_queued_outputs(tab: "DatasetsTab", controller) -> None:
    """Put "Output of a queued job ▸" behind every dataset input's Browse.

    The tool page is where a scientist goes to pick an input, so it is where
    a queued job's output is offered too, not only from the queue's rows.
    Derived from ``INPUT_TARGETS`` and each page's ``input_fields()``, so a
    new tool that declares its inputs is covered without an edit here.
    """
    for kind in INPUT_TARGETS:
        page = getattr(tab._controllers.get(kind), "page", None)
        fields = page.input_fields() if hasattr(page, "input_fields") else {}
        for target, field in fields.items():
            field.add_browse_alternative(
                QUEUED_OUTPUT_MENU,
                lambda k=kind: controller.queued_outputs(k),
                lambda job_id, k=kind, t=target, f=field:
                    _fill_from_queue(controller, k, t, job_id, f.set_path),
                empty_text=QUEUED_OUTPUT_EMPTY, tooltip=QUEUED_OUTPUT_TIP)
    analyze = tab._analyze_controller
    offer = getattr(analyze, "offer_queued_outputs", None)
    if callable(offer):
        offer(QUEUED_OUTPUT_MENU, lambda: controller.queued_outputs("analyze"),
              lambda job_id: _fill_from_queue(
                  controller, "analyze", "opts.raw", job_id, analyze.show_input_folder),
              QUEUED_OUTPUT_EMPTY, QUEUED_OUTPUT_TIP)


def _fill_from_queue(controller, kind: str, target: str, job_id: str, fill) -> None:
    """Link the input, put the folder that job will write in the field, then
    mark it ⧗: filling a field clears any mark on it, so the mark goes last,
    and marking it is also what makes the page re-read its inputs."""
    path = controller.link_from_page(kind, target, job_id)
    if path is None:
        return
    fill(path)
    controller.show_links(kind)


_FEATURES: tuple[_Feature, ...] = (
    _Feature(name="Sample Data", icon="download", build=_build_demo_data, group="Get started"),
    _Feature(name="Concatenate Datasets", icon="copy", build=_build_concatenate,
             kind="concatenate", group="Combine"),
    _Feature(name="Merge Plates", icon="layout-grid", build=_build_merge_plates,
             kind="merge_plates", group="Combine"),
    _Feature(name="Subset / Split", icon="boxes", build=_build_subset,
             kind="subset", group="Combine"),
    _Feature(name="Convert OME-TIFF", icon="folder-open", build=_build_ome_import,
             kind="ome_import", group="Convert"),
    _Feature(name="Convert CZI", icon="microscope", build=_build_czi_import,
             kind="czi_import", group="Convert"),
    _Feature(name="Convert ND2", icon="microscope", build=_build_nd2_import,
             kind="nd2_import", group="Convert"),
    _Feature(name="Zip Loose Folder", icon="download", build=_build_import_loose,
             kind="import_loose", group="Convert"),
    _Feature(name="Validate & Repair", icon="scan-line", build=_build_validate,
             kind="validate", group="Maintain"),
    _Feature(name="Watch Folder", icon="eye", build=_build_watch_folder,
             kind="watch_folder", group="Maintain"),
    _Feature(name="Automation", icon="waypoints", build=_build_automation, group="Maintain"),
)


#: The Sample Data page's name in the rail.
SAMPLE_PAGE = next(feat.name for feat in _FEATURES if feat.build is _build_demo_data)


class DatasetsTab(QWidget):
    """Left: page rail. Right: the active feature's page."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        on_open_in_review: Callable[[Path], None] | None = None,
        on_show_in_review: Callable[..., str] | None = None,
        on_open_in_analyze: Callable[..., None] | None = None,
        on_reveal_analyze: Callable[[], bool] | None = None,
        on_reveal_datasets: Callable[[], bool] | None = None,
        analyze_controller: object | None = None,
        queue_state_dir: Path | None = None,
    ) -> None:
        super().__init__(parent)
        self._on_open_in_review = on_open_in_review
        self._on_open_in_analyze = on_open_in_analyze
        # "Load this finished result in Review, moving the window only if
        # nobody is using the app" — a recipe's open-the-result hand-off
        # (AllWellApp._show_result_in_review). None without a shell.
        self._on_show_in_review = on_show_in_review
        # "Switch to the Analyze pane, change nothing on it." Analyze is the one
        # queueable kind with no rail entry here, so revealing its page means
        # leaving this pane entirely, which only the shell can do. None when a
        # DatasetsTab is built without a shell (tests, and the Datasets-only
        # profiles): _reveal_page then reports that it could not get there
        # rather than pretending it did.
        self._on_reveal_analyze = on_reveal_analyze
        # The way back: "switch to this pane". An Analyze edit session is the
        # one that takes the user out of it, so ending one has to bring them
        # back to the queue their job is now on. None without a shell, where
        # there is no other pane to have left.
        self._on_reveal_datasets = on_reveal_datasets
        # The already-built AnalyzeTab, injected by allwell.py the same way
        # on_open_in_review/on_open_in_analyze are — duck-typed to
        # datasets.job_queue.controller.QueueableController via
        # AnalyzeRunMixin, never imported by name here (keeps this module
        # and everything under datasets/job_queue/ free of an analyze.tab
        # import).
        self._analyze_controller = analyze_controller
        # None in production (the Job Queue persists under
        # services.remote_config.default_state_dir()); tests override it so
        # a DatasetsTab built offscreen never touches the real user config dir.
        self._queue_state_dir = queue_state_dir
        self._controllers: dict[str, object] = {}
        self._teardowns: list[Callable[[], None]] = []
        #: ``(page name, controller)`` of every page that has a controller of its own, in the rail's order.
        self._page_controllers: list[tuple[str, object]] = []
        self._session_banner: ContextBanner | None = None
        # The banner's own sentence, kept so a refused save can restate it
        # with the reason appended rather than stacking reasons on each try.
        self._session_message = ""
        self._pages_by_kind: dict[str | None, QWidget] = {}
        self._build_ui()

    def _add_to_queue(self, kind: str, spec: dict) -> None:
        job_queue = self._controllers.get("job_queue")
        if job_queue is not None:
            job_queue.add_job(kind, spec)

    # ── queue navigation ─────────────────────────────────────────────────────
    def _reveal_page(self, kind: str) -> bool:
        """Show *kind*'s page and change nothing on it. Returns whether it worked.

        Deliberately not :meth:`_begin_session` with the banner left off. That
        one exists to stand a page in for a job being *edited*, and it is
        reached only after the queue controller has decided a session may
        start; this is the plain "take me to that tool" half, which a click on
        a running row needs precisely because its page must not be written to.
        Keeping them separate is what lets the running case navigate without
        populating.

        The return value is not decoration: Analyze has no rail entry here, so
        reaching it depends on a shell callback that need not exist. The caller
        says why the click did nothing rather than leaving it silent, which is
        the defect this whole path was reported for.
        """
        page_name = self._page_name_for(kind)
        if page_name is None:
            if self._on_reveal_analyze is None:
                return False
            return bool(self._on_reveal_analyze())
        self._show_page(page_name)
        return True

    # ── queue edit sessions ──────────────────────────────────────────────────
    def _begin_session(self, kind: str, message: str) -> bool:
        """Show *kind*'s page with a banner saying it is standing in for a job.

        The Job Queue controller decides when a session may start and what
        saving one means; this only knows how to get the user to the right
        page and put the strip on it. Without the strip the page looks exactly
        as it always does, and the only way to finish would be to guess.

        Returns whether the page is now in front of the user, so the session
        can be dropped and the refusal reported when it is not.
        """
        page_name = self._page_name_for(kind)
        if page_name is None:
            # Analyze lives in a different pane entirely, so there is no rail
            # entry to switch to. The banner goes onto its form column, where
            # the resume banner already sits, and the shell switches panes —
            # both "+ Add job → Analyze" and a queued Analyze row's Edit… start
            # here, from the Job Queue page, so without the switch the whole
            # session happened on a pane nobody was looking at and the click
            # appeared to do nothing.
            layout = self._analyze_form_layout()
            if layout is None or not self._reveal_page(kind):
                return False
            self._show_session_banner(layout, message)
            return True
        self._show_page(page_name)
        page = self._pages_by_kind.get(kind)
        self._show_session_banner(page.layout() if page is not None else None, message)
        return True

    def _drop_session_banner(self) -> None:
        if self._session_banner is not None:
            self._session_banner.setParent(None)
            self._session_banner.deleteLater()
            self._session_banner = None

    def _cancel_session(self) -> None:
        """The banner's Cancel. Goes through the controller rather than
        tearing the banner down directly — the controller owns whether a
        session exists, and dropping only the strip would leave it believing
        one was still live and willing to save it later."""
        kind = self._session_kind()
        job_queue = self._controllers.get("job_queue")
        if job_queue is not None:
            job_queue.end_session()
        else:
            self._end_session()
        self._return_from_analyze(kind)

    def _end_session(self, _kind: str = "") -> None:
        """The controller reporting a session is over: take the banner down
        wherever it is and go back to the queue page.

        Deliberately does not change pane. A session also ends when its job
        starts running, and a user on the Analyze pane at that moment is
        watching that very run; only the banner's own buttons, which the user
        pressed, take them back (:meth:`_return_from_analyze`)."""
        self._drop_session_banner()
        # By its builder: Sample Data has no kind either, and comes first.
        queue_page = next((feat.name for feat in _FEATURES if feat.build is _build_automation), None)
        if queue_page is not None:
            self._show_page(queue_page)
            automation = getattr(self, "_automation", None)
            if automation is not None:
                automation.show_tab(QUEUE)

    def _return_from_analyze(self, kind: str | None) -> None:
        """After the banner's Save or Cancel ended an Analyze session, go back
        to the Job Queue the session was opened from — the job the user just
        added is there, and the Analyze form no longer stands for anything."""
        if kind == "analyze" and self._on_reveal_datasets is not None:
            self._on_reveal_datasets()

    def _session_kind(self) -> str | None:
        job_queue = self._controllers.get("job_queue")
        session = job_queue.session() if job_queue is not None else None
        return session[0] if session else None

    def _show_session_banner(self, layout, message: str) -> None:
        """Insert the strip at the top of *layout*.

        Index 0 for every Datasets page: each one's own layout holds a single
        QScrollArea, so this lands above the scrolling content rather than
        inside it and stays put while the page scrolls.
        """
        self._drop_session_banner()
        if layout is None:
            return
        job_queue = self._controllers.get("job_queue")
        session = job_queue.session() if job_queue is not None else None
        confirm = "Save changes" if session and session[1] else "Add to queue"
        self._session_message = message
        banner = ContextBanner(message, confirm)
        banner.confirmed.connect(self._save_session)
        banner.cancelled.connect(self._cancel_session)
        layout.insertWidget(0, banner)
        self._session_banner = banner

    def _save_session(self) -> None:
        kind = self._session_kind()
        job_queue = self._controllers.get("job_queue")
        # A refused save (Analyze's form failed validation) keeps the session
        # and the user on the form they need to correct.
        if job_queue is None:
            return
        try:
            saved = job_queue.save_session()
        except Exception as exc:
            # Escaping this slot, the exception went to stderr and the button
            # appeared dead. Say it on the banner the user is looking at.
            swallowed("saving a Job Queue session")
            self._show_save_refusal(kind, error=f"{type(exc).__name__}: {exc}")
            return
        if saved:
            self._return_from_analyze(kind)
        elif job_queue.session() is not None:
            self._show_save_refusal(kind)

    def _show_save_refusal(self, kind: str | None, *, error: str = "") -> None:
        """Say on the banner why its confirm button queued nothing.

        Analyze's validator reports a refused form in the line under its Run
        button, which is at the bottom of the form while this banner is at the
        top — so pressing "Add to queue" on a form with any problem appeared to
        do nothing at all. The reason goes here, beside the button that was
        pressed, as well as there.
        """
        banner = self._session_banner
        if banner is None:
            return
        reason = error
        if not reason and kind == "analyze":
            summary = getattr(self._analyze_controller, "run_problem_summary", None)
            reason = summary() if callable(summary) else ""
        text = "Not added to the queue"
        text += f" — {reason}" if reason else "."
        if kind == "analyze" and not error:
            text += " Every problem is listed under Run."
        banner.setText(f"{self._session_message}\n{text}")

    def current_help_page(self) -> str:
        """Rail label of the tool page showing now, or ``""`` before build.

        The help drawer asks for this so it can open on that tool's section of
        the manual. The label doubles as the ``RailNav`` key and as the
        ``ui.help_topics.DATASETS_PAGE_HELP`` key, so no second name map exists to
        drift out of step.
        """
        nav = getattr(self, "_nav", None)
        if nav is None:
            return ""
        return nav.currentKey() or ""

    def open_tool(self, kind: str, *, dataset_path: str = "") -> bool:
        """Show one tool's page, optionally pointed at a dataset already.

        Another pane can send the user here — Review's Home page offers to
        check a dataset whose run left no completeness record — and landing on
        whichever tool happened to be showing, with an empty folder field, is a
        button that does less than it says. Returns False when this build has
        no such tool, so the caller can tell "done" from "nothing happened".
        """
        page_name = self._page_name_for(kind)
        if page_name is None:
            return False
        self._show_page(page_name)
        # Every tool's page is built with the pane, so there is nothing to
        # force here — but not every tool takes a dataset path, and one that
        # does not simply gets shown.
        setter = getattr(self._pages_by_kind.get(kind), "set_dataset_path", None)
        if dataset_path and callable(setter):
            setter(str(dataset_path))
        return True

    def _show_page(self, page_name: str) -> None:
        """Move the rail and the page stack together.

        Both halves, always: the rail is the only thing that says which tool is
        showing, so a caller that set one and forgot the other would leave the
        pane displaying one page and claiming another. Four entry points reach
        this — a queue row's click, an edit session, another pane's handoff,
        and the return to the queue — and they cannot drift apart while it is
        spelled once.
        """
        self._nav.setCurrentKey(page_name)
        self._pages.setCurrentByName(page_name)

    def tool_names(self) -> list[str]:
        """Every tool's page name, in the rail's order."""
        return [feat.name for feat in _FEATURES]

    def current_tool_name(self) -> str:
        return self._pages.currentName()

    def show_tool(self, name: str) -> None:
        """Show the tool named *name* — rail and page together."""
        if name in self.tool_names():
            self._show_page(name)

    def _page_name_for(self, kind: str | None) -> str | None:
        for feat in _FEATURES:
            if feat.kind == kind:
                return feat.name
        return None

    def _analyze_form_layout(self):
        """Where an Analyze session's banner goes.

        The form column rather than the tab's own layout: that is where the
        resume banner already sits, so the two stack in one place instead of
        one of them straddling the splitter.
        """
        return getattr(self._analyze_controller, "_form_layout", None)

    # ── layout ───────────────────────────────────────────────────────────────
    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        splitter = QSplitter(Qt.Horizontal, self)
        outer.addWidget(splitter, 1)

        splitter.addWidget(self._build_sidebar())
        splitter.setStretchFactor(0, 0)

        # No band: a tool page is a form, its controls in cards and its actions in a foot row (design language,
        # ARCHITECTURE.md §8, *The pages*; datasets/core/tool_page.py), so a band here held nothing — an empty strip across the top of every
        # page (``tests/_layout_checks.no_empty_band``).
        page_host = QWidget(self)
        host_layout = QVBoxLayout(page_host)
        host_layout.setContentsMargins(0, 0, 0, 0)
        self._pages = NamedPageStack(page_host)
        host_layout.addWidget(self._pages, 1)
        splitter.addWidget(page_host)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([260, 900])

        group = None
        for feat in _FEATURES:
            if feat.group != group:
                group = feat.group
                self._nav.addCaption(group)
            self._nav.addItem(feat.name, icon=feat.icon, key=feat.name)
            known = set(self._controllers)
            page, teardown = feat.build(self)
            self._page_controllers += [(feat.name, c) for key, c in self._controllers.items() if key not in known]
            self._pages.addPage(feat.name, page)
            self._pages_by_kind[feat.kind] = page
            if teardown is not None:
                self._teardowns.append(teardown)

        self._nav.currentChanged.connect(self._pages.setCurrentByName)
        if _FEATURES:
            self._show_page(_FEATURES[0].name)

    def _build_sidebar(self) -> QWidget:
        # Matches Review's own rail (review/core/app_shell_view.py): the
        # RailNav sits in a zero-margin layout so its row highlight and left
        # accent bar reach the panel's true edges (RailNav's own QSS already
        # insets the row body by 6px/4px — an outer container margin here
        # would stack on top of that and pull the highlight away from the
        # edge, which is what a themed.Spacing margin around the whole panel
        # previously did).
        #
        # **No caption above the rail.** This carried a "DATASETS" label under
        # a comment saying it matched Review, and Review has no such thing:
        # its rail head is the *dataset control*, and its own comment records
        # why — "the rail's items are self-evidently sections". The same is
        # true here, and the pane is already named by the title bar's mode
        # switcher, so the label restated the one thing on screen that was
        # never in doubt while taking a row from the tool list. Analyze has
        # none either.
        panel = QWidget(self)
        panel.setObjectName("Sidebar")
        panel.setFixedWidth(theme.Metrics.rail_w)
        col = QVBoxLayout(panel)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)

        self._nav = RailNav(panel)
        col.addWidget(self._nav)
        col.addStretch(1)

        # A scroll area keeps the rail usable if the feature list ever outgrows
        # the panel height, matching the Review/Analyze sidebars.
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setWidget(panel)
        scroll.setFixedWidth(theme.Metrics.rail_w)
        self._left_sidebar = scroll  # shell left-rail toggle hides/shows this
        return scroll

    # ── callbacks ────────────────────────────────────────────────────────────
    def _open_in_review(self, dest_root: str) -> None:
        if self._on_open_in_review is not None and dest_root:
            self._on_open_in_review(Path(dest_root))

    def _open_in_analyze(
        self, dataset_root: str, pipeline_info: dict | None = None,
        *, incremental: bool = False, force_wells: list[str] | None = None,
        only_wells: list[str] | None = None, settings_source: str = "",
    ) -> None:
        """Hand a folder to the Analyze pane.

        *pipeline_info* is a ``pipeline_info``-shaped settings dict to pre-fill
        the form with — the OME-TIFF converter passes the channel roles it
        assigned, Validate & Repair passes the dataset's whole recorded
        sidecar. *incremental* asks Analyze for the run mode that fills in a
        partial run's missing FOV-groups rather than skipping wells that
        already have output. *only_wells* limits that run to the wells that
        need it; ``None`` hands over no subset, and the field is cleared.
        *settings_source* names where *pipeline_info* came from when it is not
        the dataset's own ``pipeline_info.json`` (``the sample “CHO nuclei”``),
        so the arrival message does not claim it did.
        """
        if self._on_open_in_analyze is not None and dataset_root:
            self._on_open_in_analyze(
                Path(dataset_root), pipeline_info or {}, incremental=incremental,
                force_wells=list(force_wells or []),
                only_wells=list(only_wells or []), settings_source=settings_source)

    # ── sample datasets (the entry points outside the page, ruling S4) ──────
    def open_sample(self, sample_id: str) -> None:
        """A sample picked from Analyze's Browse arrow: a prepared one is handed to Analyze as its card does it;
        any other opens its card."""
        controller = self._controllers.get("demo_data")
        if controller is None:
            return
        if controller.state_of(sample_id).state == card_compute.READY:
            controller.hand_off(sample_id)
        else:
            self.show_sample_datasets(sample_id)

    def show_sample_datasets(self, sample_id: str | None = None) -> bool:
        """Show the Sample Data page, with *sample_id*'s card at the top of the view. ``False`` in a build without
        it."""
        controller = self._controllers.get("demo_data")
        if controller is None:
            return False
        if self._on_reveal_datasets is not None:
            self._on_reveal_datasets()
        self._show_page(SAMPLE_PAGE)
        card = controller.page.cards.get(sample_id) if sample_id else None
        if card is not None:
            QTimer.singleShot(0, card, lambda: scroll_to(card))     # after the page has been laid out
        return True

    def has_sample_datasets(self) -> bool:
        return "demo_data" in self._controllers

    def _open_sample_in_analyze(self, dataset_root: str, preset: dict | None = None, *,
                                settings_source: str = "") -> None:
        """The Sample Data page's hand-off: the same one every tool makes, then Analyze is told which sample filled
        the form, so it can count the settings changed since and offer them again."""
        self._open_in_analyze(dataset_root, preset, settings_source=settings_source)
        show = getattr(self._analyze_controller, "show_sample_strip", None)
        if preset and callable(show) and self._on_open_in_analyze is not None:
            show(catalogue.entry(Path(dataset_root).name).title, preset, str(Path(dataset_root)))

    def running_jobs(self) -> list[str]:
        """The pages whose job closing the window would stop, a queued one included: the queue runs it on its page."""
        return list(dict.fromkeys(name for name, controller in self._page_controllers
                                  if getattr(controller, "has_running_job", lambda: False)()))

    def shutdown(self) -> None:
        """Stop any running feature workers (called on app close)."""
        for teardown in self._teardowns:
            teardown()
