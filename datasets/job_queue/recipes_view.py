"""Qt builder for the Recipes page.

Recipes are plans; the Job Queue holds the jobs a plan becomes. This page is
where the plans live — the saved recipes, each one's steps and what they do,
renaming, copying, sharing and deleting them — and where you go from a plan to
its runs, which the Runs tab beside it lists.

Pure view: it owns widgets and emits intent; ``recipes_controller`` wires it
to :class:`~datasets.job_queue.recipe_actions.RecipeActions` and the queue.
"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from datasets.core.import_form import FormStore
from datasets.core.tool_page import tool_page
from datasets.job_queue.controls import OPEN_RESULT
from datasets.job_queue.state import RecipePageState
from ui.controls.binding import Binder
from ui.controls.build import build_control
from ui import theme
from datasets.core.log_panel import hrule as _hrule
from widgets.flow_layout import FlowLayout
from ui import buttons

#: The recipe list's ceiling: enough for a handful of rows before it scrolls,
#: so the selected recipe's steps below stay on screen.
_RECIPE_LIST_MAX_H = 160

#: How a templated path reads on this page: what it stands for, not the token.
_PLACEHOLDER_WORDS = (("{source_parent}", "‹input's folder›"),
                      ("{source_name}", "‹input name›"),
                      ("{source}", "‹input›"))


def readable(text: str) -> str:
    """*text* with the recipe's placeholders written as words."""
    for token, words in _PLACEHOLDER_WORDS:
        text = text.replace(token, words)
    return text


class RecipesPage(QWidget):
    """The Recipes feature body."""

    recipeSelected = Signal(str)
    showRunsRequested = Signal(str)
    #: (recipe name, on) — "open the result in Review" toggled.
    openResultToggled = Signal(str, bool)
    applyRequested = Signal(str)
    renameRequested = Signal(str)
    duplicateRequested = Signal(str)
    exportRequested = Signal(str)
    deleteRequested = Signal(str)
    importRequested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._current = ""
        self._build_ui()

    def _build_ui(self) -> None:
        scroll, outer = tool_page(
            self, "Recipes",
            "A recipe is a chain of jobs saved as a plan — a watch, a conversion "
            "and an Analyze run, say — that you apply to each new acquisition.",
            more="Applying one "
            "adds its jobs to the Job Queue. Save a recipe from any queued job's "
            "⋯ menu: “Save chain as recipe…”.")

        top = QWidget(self)
        tl = FlowLayout(top, h_spacing=theme.Spacing.sm, v_spacing=theme.Spacing.xs)
        self._import_btn = buttons.default("Import…", self)
        self._import_btn.setToolTip("Add a recipe exported from All-Well, here or elsewhere.")
        self._import_btn.clicked.connect(self.importRequested)
        tl.addWidget(self._import_btn)
        outer.addWidget(top)

        self._empty = QLabel(
            "No recipes yet. Set a chain up in the Job Queue, then choose "
            "“Save chain as recipe…” from one of its jobs' ⋯ menu.", self)
        self._empty.setProperty("textRole", "help")
        self._empty.setWordWrap(True)
        outer.addWidget(self._empty)

        self._list = QListWidget(self)
        self._list.setObjectName("RecipeList")
        self._list.setMaximumHeight(_RECIPE_LIST_MAX_H)
        self._list.currentItemChanged.connect(self._on_current_changed)
        outer.addWidget(self._list)

        self._detail = QWidget(self)
        dl = QVBoxLayout(self._detail)
        dl.setContentsMargins(0, 0, 0, 0)
        dl.setSpacing(theme.Spacing.sm)
        self._name = QLabel("", self._detail)
        self._name.setProperty("textRole", "sectionHeading")
        self._name.setWordWrap(True)
        dl.addWidget(self._name)
        self._origin = QLabel("", self._detail)
        self._origin.setProperty("textRole", "help")
        self._origin.setWordWrap(True)
        dl.addWidget(self._origin)

        actions = QWidget(self._detail)
        al = FlowLayout(actions, h_spacing=theme.Spacing.sm, v_spacing=theme.Spacing.xs)
        self._buttons: dict[str, QPushButton] = {}
        for key, text, variant, signal in (
                ("apply", "Apply to…", "primary", self.applyRequested),
                ("rename", "Rename…", "default", self.renameRequested),
                ("duplicate", "Duplicate", "default", self.duplicateRequested),
                ("export", "Export…", "default", self.exportRequested),
                ("delete", "Delete…", "destructive", self.deleteRequested)):
            button = buttons.default(text, actions)
            button.setProperty("variant", variant)
            button.clicked.connect(lambda _checked=False, s=signal: s.emit(self._current))
            al.addWidget(button)
            self._buttons[key] = button
        dl.addWidget(actions)

        steps_title = QLabel("Steps", self._detail)
        steps_title.setProperty("textRole", "sectionHeading")
        dl.addWidget(steps_title)
        self._steps = QLabel("", self._detail)
        self._steps.setObjectName("RecipeSteps")
        self._steps.setWordWrap(True)
        self._steps.setTextFormat(Qt.PlainText)
        self._steps.setTextInteractionFlags(Qt.TextSelectableByMouse)
        dl.addWidget(self._steps)
        self._notes = QLabel("", self._detail)
        self._notes.setProperty("textRole", "help")
        self._notes.setWordWrap(True)
        dl.addWidget(self._notes)

        self._state = RecipePageState()
        self._binder = Binder(FormStore(
            self._state, "recipe",
            on_write=lambda _path, on: self.openResultToggled.emit(self._current, bool(on))))
        widget, adapter = build_control(OPEN_RESULT, None, store=self._binder.store)
        self._binder.attach(OPEN_RESULT, widget, adapter, home=OPEN_RESULT.place.home)
        self._open_result = widget
        self._open_result.setObjectName("RecipeOpenResult")
        dl.addWidget(self._open_result)
        self._open_result_note = QLabel(
            "This recipe has no Analyze step, so there is no result to open.", self._detail)
        self._open_result_note.setProperty("textRole", "help")
        self._open_result_note.setWordWrap(True)
        dl.addWidget(self._open_result_note)

        dl.addWidget(_hrule(self._detail))
        self._runs_line = QLabel("", self._detail)
        self._runs_line.setProperty("textRole", "help")
        self._runs_line.setWordWrap(True)
        dl.addWidget(self._runs_line)
        self._runs_btn = buttons.default("Show runs", self._detail)
        self._runs_btn.setToolTip("Every time this recipe was applied, with each run's log.")
        self._runs_btn.clicked.connect(lambda: self.showRunsRequested.emit(self._current))
        dl.addWidget(self._runs_btn, 0, Qt.AlignLeft)
        outer.addWidget(self._detail)
        outer.addStretch(1)
        self._binder.refresh()

    # ── public API used by the controller ──────────────────────────────
    def set_recipes(self, recipes: list[tuple[str, str]], select: str = "") -> None:
        """Show (name, chain) per recipe and select *select* (or keep the
        current one, or the first)."""
        wanted = select or self._current
        self._list.blockSignals(True)
        self._list.clear()
        for name, summary in recipes:
            item = QListWidgetItem(name)
            item.setData(Qt.UserRole, name)
            item.setToolTip(summary)
            self._list.addItem(item)
        self._list.blockSignals(False)
        names = [name for name, _summary in recipes]
        self._empty.setVisible(not names)
        self._list.setVisible(bool(names))
        self._detail.setVisible(bool(names))
        target = wanted if wanted in names else (names[0] if names else "")
        if target:
            self._list.setCurrentRow(names.index(target))
            self._on_current_changed(self._list.currentItem(), None)
        else:
            self._current = ""

    def current_recipe(self) -> str:
        return self._current

    def show_recipe(self, name: str, origin: str, steps: list[str], notes: list[str]) -> None:
        self._name.setText(name)
        self._origin.setText(origin)
        self._steps.setText("\n".join(f"{i + 1}. {line}" for i, line in enumerate(steps)))
        self._notes.setText(" ".join(notes))
        self._notes.setVisible(bool(notes))

    def set_open_result(self, on: bool, available: bool) -> None:
        """The checkbox's state for the selected recipe, without echoing it
        back as a toggle; *available* is whether it has an Analyze step."""
        self._state.open_available = bool(available)
        self._state.open_result = bool(on) and bool(available)
        self._binder.refresh()          # shown, never echoed back as a toggle: the binder does not report it
        self._open_result_note.setVisible(not available)

    def open_result_box(self) -> QCheckBox:
        return self._open_result

    def set_runs_line(self, text: str, has_runs: bool) -> None:
        """One line about the selected recipe's runs, and whether to offer them."""
        self._runs_line.setText(text)
        self._runs_btn.setVisible(has_runs)

    def runs_line(self) -> str:
        return self._runs_line.text()

    def steps_text(self) -> str:
        return self._steps.text()

    def button(self, key: str) -> QPushButton:
        return self._buttons[key]

    # ── internals ────────────────────────────────────────────────────────────
    def _on_current_changed(self, current, _previous) -> None:
        self._current = str(current.data(Qt.UserRole)) if current is not None else ""
        if self._current:
            self.recipeSelected.emit(self._current)

