"""Qt builder for the Datasets ▸ Sample Data page: one card per sample in ``catalogue.CATALOGUE``.

Each card carries the sample's name and a state chip, one line on what it exercises, its size with its source and
terms links, the host's terms and the credit it asks for (shown, with no acceptance tick: rulings S2, S7, S8), and
one row of actions: the main button (*Download and analyze*, *Make and analyze*, *Analyze with suggested settings*,
*Try again*), with *Cancel* in its place while the sample's work runs, *Open in Review* once a run has results, and
*Delete*, which asks inside the card rather than in a dialog. While work runs a progress bar and its line take the
place of the reason line; a failure's reason stays on the card until the next try.

Pure view: it shows a :class:`~datasets.demo_data.card_compute.CardState` per card and emits what was pressed; the
controller (:mod:`~datasets.demo_data.controller`) decides everything. Nothing has a fixed width, and each row of
buttons is one :class:`~widgets.overflow_row.OverflowRow`, so on a phone a row stays on one line and what does not
fit goes into its ⋯ (CLAUDE.md §7.10).
"""
from __future__ import annotations

import html

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QProgressBar, QWidget

from datasets.core.tool_page import tool_page
from datasets.demo_data.card_compute import CHECKING, CONVERTING, DOWNLOADING, CardState
from datasets.demo_data.catalogue import SampleEntry
from ui import buttons, text_roles, theme
from widgets.card import Card
from widgets.overflow_row import OverflowRow

MORE = ("Each sample is downloaded from its original host and checked against the size and checksum recorded for "
        "it, then turned into a dataset of its own. The host's terms are shown on each card; read them before you "
        "use a sample. A sample with known answers reports, after its run, whether the run found them.")
FOLDER_LINE = "Samples are kept in {folder}"
CANCEL = "Cancel"
OPEN_IN_REVIEW = "Open in Review"
DELETE = "Delete"
KEEP = "Keep"
DELETE_ASK = "Delete this sample and its results ({n} MB)?"
SOURCE = "Source"

PROGRESS_MB = "{done} of {total} MB"
CHECKING_LINE = "Checking the download…"
CONVERTING_LINE = "Converting to a plate…"
MAKING_LINE = "Drawing the plate…"
STARTING_LINE = "Starting the download…"


def _mb(n: int) -> str:
    return f"{n / 1e6:.1f}"


def meta_html(sample: SampleEntry) -> str:
    """The card's third line: size and host, then the source and each link the catalogue lists, as links drawn in
    the theme's accent (a label's links otherwise take Qt's own blue, which the dark theme cannot be read on)."""
    ink = theme.Colors.accent

    def link(label: str, url: str) -> str:
        return f'<a href="{html.escape(url)}" style="color: {ink}; text-decoration: none;">{html.escape(label)}</a>'

    links = [(SOURCE, sample.source_url)] if sample.source_url else []
    return " · ".join([html.escape(sample.size_text), *(link(label, url) for label, url in [*links, *sample.links])])


class SampleCard(Card):
    """One sample. ``show_state`` and ``show_progress`` are all the controller calls."""

    def __init__(self, sample: SampleEntry, parent: QWidget | None = None) -> None:
        self.chip = text_roles.help_text("")
        self.chip.setObjectName("SampleStateChip")
        super().__init__(sample.title, parent, commands=(self.chip,))
        self.sample = sample
        body = self.body()

        self.exercises = text_roles.body(sample.exercises, self)
        self.exercises.setWordWrap(True)
        body.addWidget(self.exercises)
        self.meta = text_roles.help_text(meta_html(sample), self)
        self.meta.setTextFormat(Qt.RichText)
        self.meta.setOpenExternalLinks(True)
        self.meta.setWordWrap(True)
        body.addWidget(self.meta)
        terms = "\n".join(t for t in (sample.terms, sample.attribution) if t)
        self.terms = text_roles.help_text(terms, self)
        self.terms.setWordWrap(True)
        self.terms.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.terms.setVisible(bool(terms))
        body.addWidget(self.terms)

        self.note = text_roles.help_text("", self)
        self.note.setWordWrap(True)
        text_roles.set_tone(self.note, text_roles.ATTENTION)
        self.note.hide()
        body.addWidget(self.note)

        self._progress_row = QWidget(self)
        progress = QHBoxLayout(self._progress_row)
        progress.setContentsMargins(0, 0, 0, 0)
        self.bar = QProgressBar(self._progress_row)
        self.bar.setTextVisible(False)
        progress.addWidget(self.bar, 1)
        self.progress_text = text_roles.help_text("", self._progress_row)
        self.progress_text.setWordWrap(True)
        progress.addWidget(self.progress_text, 1)
        self._progress_row.hide()
        body.addWidget(self._progress_row)

        self.reason = text_roles.help_text("", self)
        self.reason.setWordWrap(True)
        self.reason.hide()
        body.addWidget(self.reason)
        self.diagnostic = text_roles.body("", self)
        self.diagnostic.setWordWrap(True)
        self.diagnostic.hide()
        body.addWidget(self.diagnostic)

        self.actions = OverflowRow(self)
        self.main = buttons.default("", self.actions)
        self.cancel = buttons.default(CANCEL, self.actions)
        self.review = buttons.default(OPEN_IN_REVIEW, self.actions)
        self.delete = buttons.quiet(DELETE, self.actions)
        self.actions.add(self.main, keep=True)
        self.actions.add(self.cancel, keep=True)
        self.actions.add(self.review)
        self.actions.add(self.delete, overflow_first=True)
        body.addWidget(self.actions)

        self.confirm = OverflowRow(self)
        self.ask = text_roles.body("", self.confirm)
        self.ask.setWordWrap(True)
        self.confirm.set_leading(self.ask)
        self.confirm_delete = buttons.destructive(DELETE, self.confirm)
        self.keep = buttons.default(KEEP, self.confirm)
        self.confirm.add(self.confirm_delete, keep=True)
        self.confirm.add(self.keep, keep=True)
        self.confirm.hide()
        body.addWidget(self.confirm)
        self.keep.clicked.connect(self.close_confirm)
        self.state: CardState | None = None

    # ── what the controller calls ────────────────────────────────────────────
    def show_state(self, state: CardState) -> None:
        self.state = state
        self.meta.setText(meta_html(self.sample))     # again, so a theme changed since keeps its links readable
        self.chip.setText(state.chip)
        text_roles.set_tone(self.chip, state.chip_tone)
        working = state.cancellable
        self.main.setText(state.action)
        self.main.setEnabled(state.action_enabled)
        self.main.setToolTip(state.action_reason)
        self.actions.set_offered(self.main, not working)
        self.actions.set_offered(self.cancel, working)
        self.cancel.setEnabled(True)
        self.actions.set_offered(self.review, state.can_review and not working)
        self.actions.set_offered(self.delete, state.can_delete and not working)
        self._progress_row.setVisible(working)
        if not working:
            self.bar.setRange(0, 1)
            self.bar.setValue(0)
        reason = "\n".join(t for t in (state.reason, state.action_reason if not state.action_enabled else "") if t)
        self.reason.setText(reason)
        text_roles.set_tone(self.reason, text_roles.FAILURE if state.reason and state.chip_tone == "failure" else None)
        self.reason.setVisible(bool(reason))
        self.diagnostic.setText(state.diagnostic)
        text_roles.set_tone(self.diagnostic, state.diagnostic_tone)
        self.diagnostic.setVisible(bool(state.diagnostic))
        self.note.setText(state.note)
        self.note.setVisible(bool(state.note))
        if working or not state.can_delete:
            self.close_confirm()

    def show_progress(self, stage: str, done: int | None = None, total: int | None = None) -> None:
        """The bar and its line for *stage*: bytes for a download or a check, a moving bar for a conversion."""
        if stage in (DOWNLOADING, CHECKING) and total:
            self.bar.setRange(0, 1000)
            self.bar.setValue(int(1000 * (done or 0) / total))
            line = PROGRESS_MB.format(done=_mb(done or 0), total=_mb(total))
            self.progress_text.setText(CHECKING_LINE if stage == CHECKING else line)
        else:
            self.bar.setRange(0, 0)
            self.progress_text.setText({DOWNLOADING: STARTING_LINE,
                                        CHECKING: CHECKING_LINE, CONVERTING: CONVERTING_LINE}.get(stage, MAKING_LINE))

    def say(self, text: str) -> None:
        """Put *text* on the reason line in the failure tone until the next state: a press that was refused."""
        self.reason.setText(text)
        text_roles.set_tone(self.reason, text_roles.FAILURE)
        self.reason.setVisible(bool(text))

    def ask_delete(self, held_bytes: int) -> None:
        """The inline confirmation, in place of the action row."""
        self.ask.setText(DELETE_ASK.format(n=_mb(held_bytes)))
        self.actions.hide()
        self.confirm.show()

    def close_confirm(self) -> None:
        self.confirm.hide()
        self.actions.show()


class SampleDataPage(QWidget):
    """The page: a title, its help, where samples are kept, and a card per sample."""

    actionPressed = Signal(str)       # sample id: the card's main button
    cancelPressed = Signal(str)
    deletePressed = Signal(str)       # asks; the card then confirms inline
    deleteConfirmed = Signal(str)
    reviewPressed = Signal(str)
    shown = Signal()

    def __init__(self, samples: tuple[SampleEntry, ...], folder: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._scroll, outer = tool_page(
            self, "Sample data",
            "Small datasets with settings that suit them, for trying All-Well or checking an install. A run takes a "
            "few minutes.", more=MORE)
        self.folder_line = text_roles.help_text(FOLDER_LINE.format(folder=folder), self)
        self.folder_line.setWordWrap(True)
        self.folder_line.setTextInteractionFlags(Qt.TextSelectableByMouse)
        outer.addWidget(self.folder_line)
        self.cards: dict[str, SampleCard] = {}
        for sample in samples:
            card = SampleCard(sample, self)
            sid = sample.id
            card.main.clicked.connect(lambda _c=False, s=sid: self.actionPressed.emit(s))
            card.cancel.clicked.connect(lambda _c=False, s=sid: self.cancelPressed.emit(s))
            card.delete.clicked.connect(lambda _c=False, s=sid: self.deletePressed.emit(s))
            card.confirm_delete.clicked.connect(lambda _c=False, s=sid: self.deleteConfirmed.emit(s))
            card.review.clicked.connect(lambda _c=False, s=sid: self.reviewPressed.emit(s))
            outer.addWidget(card)
            self.cards[sid] = card
        outer.addStretch(1)

    def showEvent(self, event) -> None:  # noqa: N802 — Qt naming
        super().showEvent(event)
        self.shown.emit()
