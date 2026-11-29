"""The Analyze pane's run footer, and the remote options it governs.

**Run is always on screen.** The form is a long scroll — measured at 1,857 px
in an 860 px window with the default sections folded — and the Run button used
to be its last row, two screens below where a user starts. The footer holds
the two decisions a user makes at the moment of starting, *where* (Run on) and
*go* (Run, + Queue, and Suspend / Stop while a run is going), and is pinned
under the scrolling form by :class:`widgets.footer_scroll_area.FooterScrollArea`,
so it neither scrolls away nor covers the form's last rows.

The remote-only options (batch size, auto-delete, dry-run cleanup) stay in the
scrolling form as its last section, shown only while a remote is chosen: three
rows of settings are form content, and a footer that grew by three rows every
time a remote was picked would take that height from the form above it.

Mixed into ``AnalyzeTabFormMixin``; every widget lands on the ``AnalyzeTab``
under the name the rest of the pane reaches for (``_remote_cb``,
``_remote_params_widget``, ``_run_btn``, …).

The Remote options boxes are control specs (``analyze.advanced_controls``). **The *Run on* pop-up is hand-built**: its
entries are the remotes in ``remotes.toml`` and the form fills them from the file when it is built and after *Manage…*
(``AnalyzeTab._reload_remotes_combo``), where a spec's options would be a list the state holds and the binder
re-applies on each refresh, which the tests that add a remote to the pop-up by hand would lose; the state's
``remote_name`` follows it (``form_controls.follow_remote``), and what reads that name reads the state.
"""

from __future__ import annotations

from analyze import advanced_controls as adv
from analyze.form_controls import MANAGE_REMOTES, follow_remote
from ui.controls.build import render_actions

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox, QHBoxLayout, QLabel, QVBoxLayout, QWidget,
)

from services.remote_batch_step import DEFAULT_UPLOAD_AHEAD, UPLOAD_AHEAD_CHOICES
from services.remote_config import default_remote_index, load_remotes
from widgets.value_combo import ValueCombo
from widgets.wrap_checkbox import WrapCheckBox
from ui import theme


class AnalyzeRunFooterMixin:
    """Builders for the run footer and the Remote options section."""

    def _build_remote_options_section(self, parent: QWidget) -> None:
        """Every knob that only matters for a remote run, in one section.

        The whole section is shown only while a remote is selected (see
        ``_refresh_remote_controls``), so a Local run isn't cluttered with
        options that do nothing. ``_remote_params_widget`` is the section's
        container, so hiding it takes the title and hairline with the rows.
        """
        sec = self._section(parent, "Remote options")
        self._remote_params_widget = sec.parentWidget()

        # Batched mode. Any positive integer processes that many wells at a
        # time, the next batch uploading while one runs as Upload ahead says
        # (by default the whole of it: peak remote disk ≈ two batches of input
        # + ~1 well of output), at the cost of one model reload per batch.
        # ``0`` (default) is one well per worker the pipeline will start
        # (services.remote_batch_auto), so the first upload is only as big as
        # the workers need; the whole plate when the worker count cannot be
        # known before the run, and the run log says why.
        bs_row = self._row(
            sec, "Batch size",
            tooltip="Process this many wells at a time on the remote; Upload "
                    "ahead says how much of the next batch is sent while one "
                    "runs. "
                    "0 sends one well per worker, worked out from the Workers "
                    "field or the CPUs and GPUs in the scheduler command; the "
                    "run log says what it chose.")
        self._remote_batch_size_edit = self._spec_entry(bs_row, adv.BATCH_SIZE)
        self._field_note(bs_row, "wells · 0 = one per worker")
        bs_row.layout().addStretch(1)

        ua_row = self._row(
            sec, "Upload ahead",
            tooltip="What of the next batch is uploaded while one runs on the node.\n"
                    "• Whole next batch while one runs (the default): the node never waits "
                    "for an upload after the first batch; the remote holds about two "
                    "batches of input (2N wells).\n"
                    "• One well as each finishes: one well of the next batch is uploaded "
                    "in place of each finished well removed from the remote, so the remote "
                    "holds about one batch (N); the node may wait for the rest when a batch "
                    "ends. A nanowell run keeps a batch's wells until it ends, so its next "
                    "batch goes up then.\n"
                    "• Nothing ahead: each batch is uploaded only after the one before it "
                    "has finished.")
        self._remote_upload_ahead_cb = ValueCombo(UPLOAD_AHEAD_CHOICES, ua_row)
        self._remote_upload_ahead_cb.setValue(DEFAULT_UPLOAD_AHEAD)
        self._form_state.remote_upload_ahead = self._remote_upload_ahead_cb.value()    # the state starts on the default
        self._adopt_control(adv.UPLOAD_AHEAD, self._remote_upload_ahead_cb)
        ua_row.layout().addWidget(self._remote_upload_ahead_cb)
        ua_row.layout().addStretch(1)

        # ON by default, and dry-run only while auto-delete is on and a remote is chosen: both in the specs.
        self._cleanup_remote_cb = self._spec_control(sec, adv.CLEANUP_REMOTE)
        self._dry_run_cleanup_cb = self._adopt_control(adv.DRY_RUN_CLEANUP, WrapCheckBox(adv.DRY_RUN_CLEANUP.label, sec))
        sec.layout().addWidget(self._dry_run_cleanup_cb)

    def _mount_run_footer(self, scroll) -> None:
        """Build the footer and pin it under *scroll*, the form's
        :class:`~widgets.footer_scroll_area.FooterScrollArea`."""
        footer = QWidget()
        footer.setObjectName("AnalyzeRunFooter")
        self._build_run_footer(footer)
        scroll.setFooter(footer)
        self._run_footer = footer
        # The schema check also decides whether Run is enabled, and the first
        # one ran inside _build_form, before the footer's Run button existed.
        self._refresh_schema_preview()
        self._start_live_run_checks()

    def _build_run_footer(self, footer: QWidget) -> None:
        """Fill *footer*: the Run on row, then the run buttons.

        Built after the form, because the remote selector's first refresh
        shows or hides the Remote options section the form holds.
        """
        # The run's foot is a card (ARCHITECTURE.md §8, *The pages*) on the page's canvas, pinned under the form:
        # Run on and Manage…, then the commands with the primary last, then why it cannot run yet.
        from widgets.card import Card
        footer.setAttribute(Qt.WA_StyledBackground, True)
        outer = QVBoxLayout(footer)
        outer.setContentsMargins(theme.Spacing.md, theme.Spacing.sm, theme.Spacing.md, theme.Spacing.md)
        outer.setSpacing(0)
        card = Card(parent=footer)
        outer.addWidget(card)
        layout = card.body()

        # Remote-execution selector. Populated from remotes.toml in the app
        # folder so users can flip between Local and any configured SSH host
        # without restarting the GUI.
        remote_widget = QWidget(card)
        rl = QHBoxLayout(remote_widget)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(theme.Spacing.sm)
        rl.addWidget(QLabel("Run on", remote_widget))
        self._remote_cb = QComboBox(remote_widget)
        self._remote_cb.addItem("Local", userData=None)
        try:
            for name in load_remotes():
                self._remote_cb.addItem(name, userData=name)
        except (ValueError, OSError) as exc:
            # Malformed remotes.toml shouldn't bring the GUI down — just
            # surface the error in the log and stick with Local.
            self._log_q.put((
                "line",
                f"[warn] could not load remotes.toml: {exc}\n",
            ))
        # Default to the first configured remote when any exist (else Local).
        # The footer keeps that choice in sight at the moment of pressing Run,
        # which is what the default was missing when it sat at the form's foot.
        self._remote_cb.setCurrentIndex(
            default_remote_index(self._remote_cb.count()))
        rl.addWidget(self._remote_cb, 1)
        follow_remote(self)
        (self._manage_remotes_btn,) = render_actions([MANAGE_REMOTES], self._form_binder)
        self._form_binder.refresh()
        rl.addWidget(self._manage_remotes_btn)
        layout.addWidget(remote_widget)

        # Show the remote-only section only when a remote is selected; dry-run
        # only makes sense when auto-delete is on.
        self._remote_cb.currentIndexChanged.connect(self._refresh_remote_controls)
        self._refresh_remote_controls()

        layout.addWidget(self._build_run_row(card))

        # What stops the form from running, under Run: every problem, the
        # first in full; a click goes to its section (``analyze.run_problems``).
        self._run_problems_lbl = QLabel("", card)
        self._run_problems_lbl.setWordWrap(True)
        self._run_problems_lbl.setCursor(Qt.PointingHandCursor)
        self._run_problems_lbl.mousePressEvent = lambda _ev: self._go_to_run_problem()
        layout.addWidget(self._run_problems_lbl)
        self._set_status(self._run_problems_lbl, "")
