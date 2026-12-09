"""Bare-`QApplication` widget tests for `datasets.job_queue.view` and its rows.

The rows live in a plain box layout rather than a `QListWidget`, so the
structural assertions here go through `page._rows` (id -> JobRow) instead of
item indices — the intent of each guard is unchanged.
"""

from __future__ import annotations


from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QScrollArea  # noqa: E402

from services.job_queue import JobSpec, JobState  # noqa: E402
from datasets.job_queue.row import KIND_ICON, JobRow  # noqa: E402
from datasets.job_queue.view import ADD_KINDS, JobQueuePage  # noqa: E402


def _job(**kw):
    defaults = dict(id="j-1", kind="subset", label="Subset", spec={},
                    state=JobState.FAILED)
    defaults.update(kw)
    return JobSpec(**defaults)


def _rows(page):
    return [page._rows[job_id] for job_id in page._order]


def _actions(row):
    return [a.text() for a in row.build_menu().actions() if a.text()]


def _chain_submenu(row):
    """The "Input from" submenu, with its parent menu kept alive.

    Dropping the parent takes the C++ QMenu with it and every action under it
    becomes a dangling reference, so the caller has to hold both.
    """
    menu = row.build_menu()
    sub = next(a.menu() for a in menu.actions() if a.text() == "Input from")
    return menu, sub


# ── page shell ────────────────────────────────────────────────────────────────

def test_an_empty_queue_is_a_caption_not_a_page_height_box(qapp):
    """The "No jobs queued yet" sentence is worth keeping — it is the only
    thing on this page saying where jobs come from. The box around it was not:
    putting the sentence inside the list meant showing the list, and the list
    is a bordered panel carrying a layout stretch, so one line of text
    rendered as a page-height empty container. The caption stands on its own
    and the list appears only when it has rows."""
    page = JobQueuePage()
    assert page._list.isHidden()
    assert not page._rows
    assert not page._empty_hint.isHidden()

    page.set_jobs([_job()])
    assert not page._list.isHidden()
    assert page._empty_hint.isHidden()
    assert len(page._rows) == 1
    assert isinstance(_rows(page)[0], JobRow)

    page.set_jobs([])
    assert page._list.isHidden()
    assert not page._rows
    assert not page._empty_hint.isHidden()


def test_page_is_wrapped_in_a_scroll_area(qapp):
    """Regression guard (UX audit §8.8): Job Queue was the one Datasets page
    of seven with no QScrollArea -- a long enough job list could crush into
    whatever space was left the same way the other six were already fixed
    against."""
    page = JobQueuePage()
    outer_scroll = page.layout().itemAt(0).widget()
    assert isinstance(outer_scroll, QScrollArea)
    assert outer_scroll.widgetResizable() is True


def test_start_queue_is_the_last_header_button_after_add_and_stop(qapp):
    """The design language's queue header (ARCHITECTURE.md §8, *The pages*, #1375): the quiet commands, Add job, Stop
    job while a job runs, and the primary "Start queue" last — the order every Datasets tool's foot row takes,
    so the page's one primary action sits where every other page's does."""
    page = JobQueuePage()
    header = page._start_btn.parentWidget()
    widgets = header.items()                     # in order; the row's ⋯ (what does not fit) is not one of them
    assert widgets[-1] is page._start_btn and page._start_btn.property("variant") == "primary"
    assert widgets.index(page._add_btn) < widgets.index(page._stop_btn) < widgets.index(page._start_btn)
    assert page._clear_btn.property("variant") == page._clear_all_btn.property("variant") == "quiet"


def test_stop_appears_only_while_a_job_runs(qapp):
    page = JobQueuePage()
    assert page._stop_btn.isHidden()
    page.set_job_running(1)
    assert not page._stop_btn.isHidden() and page._stop_btn.text() == "Stop job"
    page.set_job_running(0)
    assert page._stop_btn.isHidden()


def test_add_job_menu_offers_every_kind(qapp):
    """The page can answer "how do I add one?" by itself.

    Before this the header had a button for Analyze alone, and every other
    kind had to be started from its own page — which the empty caption named
    but the page could not reach.
    """
    page = JobQueuePage()
    seen = []
    page.addKindRequested.connect(seen.append)
    menu = page.build_add_menu()
    recipes = page.recipe_actions(menu)
    kinds = [a for a in menu.actions() if not a.isSeparator() and a not in recipes]
    assert len(kinds) == len(ADD_KINDS)
    kinds[0].trigger()
    assert seen == [ADD_KINDS[0]]


def test_a_recipe_is_queued_from_add_job_and_the_header_has_no_recipes_button(qapp):
    """Design tracker P22: the header's *Recipes* button sat beside the *Recipes* tab and read as the same thing twice.
    Applying a recipe adds jobs, so it is *Add job*'s *From a recipe* section (a section, never a submenu), and no
    header button says *Recipes*."""
    from PySide6.QtWidgets import QPushButton

    from datasets.job_queue.view import FROM_A_RECIPE

    page = JobQueuePage()
    page.set_recipes([("Nightly", "Analyze → Concatenate")])
    applied = []
    page.applyRecipeRequested.connect(applied.append)
    menu = page.build_add_menu()
    assert not [a for a in menu.actions() if a.menu() is not None]
    assert [a.text() for a in menu.actions() if a.isSeparator() and a.text()] == [FROM_A_RECIPE]
    assert [a.text() for a in page.recipe_actions(menu)] == ["Apply “Nightly”…", "Manage recipes…"]
    next(a for a in page.recipe_actions(menu) if a.text() == "Apply “Nightly”…").trigger()
    assert applied == ["Nightly"]
    assert not [b for b in page.findChildren(QPushButton) if b.text() == "Recipes"]


def test_add_job_is_on_the_page_once(qapp):
    """Design tracker P22: while the queue is empty the empty state's *Add job* is the page's one; the header's
    shows once a job is queued and the empty state has gone."""
    page = JobQueuePage()
    page.resize(900, 700)
    page.show()
    qapp.processEvents()

    def shown_add_buttons():
        return [b for b in (page._add_btn, page._empty_add_btn) if b.isVisible()]

    assert shown_add_buttons() == [page._empty_add_btn]
    page.set_jobs([_job()])
    qapp.processEvents()
    assert shown_add_buttons() == [page._add_btn]
    page.set_jobs([])
    qapp.processEvents()
    assert shown_add_buttons() == [page._empty_add_btn]


def test_summary_omits_states_with_no_jobs(qapp):
    """"0 failed" is not news, and a row of zeroes is noise."""
    page = JobQueuePage()
    page.set_summary({JobState.PENDING: 2, JobState.FAILED: 1,
                      JobState.SUCCEEDED: 0})
    assert page._summary.text() == "2 pending  ·  1 failed"


def test_repair_notes_are_shown_when_the_load_had_to_fix_something(qapp):
    """A repair the user cannot see reads as the queue quietly losing state."""
    page = JobQueuePage()
    assert page._notes.isHidden()
    page.set_repair_notes(["j-1: was running at last save, marked interrupted"])
    assert not page._notes.isHidden()
    assert "interrupted" in page._notes.text()


# ── row ───────────────────────────────────────────────────────────────────────

def test_row_shows_a_pointing_hand_cursor_and_a_hover_hint(qapp):
    """Regression guard (UX audit P1-11): the whole row is a click target
    (rowClicked -> "show this job"), but nothing about it looked clickable —
    the default arrow cursor and no tooltip gave no affordance at all."""
    row = JobRow(_job())
    assert row.cursor().shape() == Qt.PointingHandCursor
    assert row.toolTip() != ""


def test_the_row_divider_does_not_cascade_onto_its_children(qapp):
    """Regression guard: the divider used to be a bare `border-bottom` set on
    the row widget with no selector, so Qt applied it to every child as well
    and each label, tool button and progress bar drew its own underline. The
    rule now lives in theme.qss keyed on the row's object name, and nothing
    inside the row carries a stylesheet of its own."""
    row = JobRow(_job())
    assert row.objectName() == "JobRow"
    assert row.styleSheet() == ""
    offenders = [w for w in row.findChildren(object)
                 if hasattr(w, "styleSheet") and "border-bottom" in (w.styleSheet() or "")]
    assert not offenders

    from ui import theme
    assert "QWidget#JobRow" in theme.qss()


def test_long_detail_is_elided_not_hard_clipped(qapp):
    """Regression guard: a long job message used to be cut off mid-character
    by a bare setMaximumWidth(240) with no visual sign anything was missing —
    the full text was reachable only via the tooltip, itself undiscoverable.
    The elision is now against the width the label is actually given, so it
    tracks the pane instead of a magic number."""
    long_message = (
        "Predecessor j-9 (dataset root /very/long/path/that/would/never/fit) "
        "failed with: schema mismatch between dataset 1 and dataset 2"
    )
    row = JobRow(_job(message=long_message))
    row.resize(300, 48)
    row._detail.resize(200, 16)
    row._apply_elision()
    assert row._detail.text() != long_message
    assert row._detail.text().endswith("…")
    assert row._detail.toolTip() == f"Failed — {long_message}"


def test_detail_line_is_hidden_when_there_is_nothing_to_say(qapp):
    """An empty second line would leave every row taller for nothing. A
    pending job: a failed one always has something to say, its reason or
    that none was reported (tests/test_job_queue_failure_reason.py)."""
    row = JobRow(_job(spec={}, message="", state=JobState.PENDING))
    assert row._detail.isHidden()


def test_detail_line_names_the_predecessor_by_label_not_by_id(qapp):
    """A ten-hex-character job id tells the user nothing about which job
    this one is waiting for."""
    job = _job(id="j-2", chain_from="j-1")
    row = JobRow(job)
    row.update_from(job, predecessors=[("j-1", "Concatenate — A + B")])
    assert "Concatenate — A + B" in row._detail.toolTip()


def test_every_row_carries_its_place_in_the_queue(qapp):
    """Regression guard (UX audit P2-11): "strictly serial … in order" was
    the blurb's own promise, but nothing on the page said what order. Rows
    used to number pending jobs only, while the menus that name jobs number
    them by place — so "3." meant two different jobs on one screen (UX
    review 2, L1). Every row now carries its place, the number every menu
    and message uses."""
    page = JobQueuePage()
    page.set_jobs([
        _job(id="j-1", state=JobState.SUCCEEDED),
        _job(id="j-2", state=JobState.PENDING),
        _job(id="j-3", state=JobState.PENDING),
        _job(id="j-4", state=JobState.RUNNING),
    ])
    assert [row._ordinal.text() for row in _rows(page)] == ["1.", "2.", "3.", "4."]


def test_running_row_shows_an_indeterminate_progress_bar(qapp):
    """Regression guard (UX audit P2-11): the running row looked identical
    to an idle pending row until it finished -- no per-job percentage is
    ever reported, so an indeterminate bar is the only signal available
    that says "this one specifically is active right now"."""
    assert not JobRow(_job(state=JobState.RUNNING))._progress.isHidden()
    assert JobRow(_job(state=JobState.PENDING))._progress.isHidden()


def test_every_kind_icon_is_a_real_glyph(qapp):
    """make_pixmap substitutes alert-triangle for an unknown glyph name, which
    renders perfectly and reads as a deliberate warning beside an otherwise
    healthy row — so a typo here ships silently."""
    from widgets.icons import has_glyph

    missing = [name for name in KIND_ICON.values() if not has_glyph(name)]
    assert not missing, f"these would render as a warning triangle: {missing}"


# ── row menu ──────────────────────────────────────────────────────────────────

def test_move_actions_hidden_on_terminal_rows_shown_otherwise(qapp):
    """Regression guard (UX audit P2-11): up/down/reorder controls appeared
    on every row including finished ones, where reordering means nothing."""
    for state in (JobState.SUCCEEDED, JobState.FAILED, JobState.CANCELLED,
                  JobState.BLOCKED):
        assert "Move up" not in _actions(JobRow(_job(state=state))), state

    # Suspended and interrupted rows still have a future — the queue picks them
    # up again — so where they sit in the order still matters.
    for state in (JobState.PENDING, JobState.RUNNING,
                  JobState.SUSPENDED, JobState.INTERRUPTED):
        assert "Move up" in _actions(JobRow(_job(state=state))), state


def test_retry_is_offered_only_on_a_finished_job(qapp):
    """A pending job is already waiting and a running one is already going."""
    assert "Retry" in _actions(JobRow(_job(state=JobState.FAILED)))
    assert "Retry" not in _actions(JobRow(_job(state=JobState.PENDING)))
    assert "Retry" not in _actions(JobRow(_job(state=JobState.RUNNING)))


def test_edit_is_disabled_while_the_job_runs(qapp):
    """Its spec has already been handed to a runner."""
    menu = JobRow(_job(state=JobState.RUNNING)).build_menu()
    edit = next(a for a in menu.actions() if a.text() == "Edit…")
    assert not edit.isEnabled()


def test_run_after_offers_only_the_jobs_above_this_one(qapp):
    """The queue refuses an order placing a chained job before its
    predecessor, so offering the rest would be offering impossible choices."""
    job = _job(id="j-3")
    row = JobRow(job)
    row.update_from(job, predecessors=[("j-1", "First"), ("j-2", "Second")])
    _menu, sub = _chain_submenu(row)
    labels = [a.text() for a in sub.actions() if a.text()]
    assert labels == ["Nothing (use the folder on its page)", "First", "Second"]


def test_run_after_emits_the_chosen_predecessor(qapp):
    job = _job(id="j-2")
    row = JobRow(job)
    row.update_from(job, predecessors=[("j-1", "First")])
    seen = []
    row.chainRequested.connect(lambda a, b: seen.append((a, b)))
    _menu, sub = _chain_submenu(row)
    next(a for a in sub.actions() if a.text() == "First").trigger()
    assert seen == [("j-2", "j-1")]


def test_run_after_nothing_unchains(qapp):
    row = JobRow(_job(id="j-2", chain_from="j-1"))
    seen = []
    row.chainRequested.connect(lambda a, b: seen.append((a, b)))
    _menu, sub = _chain_submenu(row)
    next(a for a in sub.actions() if a.text().startswith("Nothing")).trigger()
    assert seen == [("j-2", "")]


# ── row reuse and drag ────────────────────────────────────────────────────────

def test_unchanged_membership_reuses_the_same_row_widgets(qapp):
    """The page refreshes on every queueChanged, which during a run includes
    each status-message tick. Rebuilding every row for those threw away the
    scroll position and any hover state several times a second."""
    page = JobQueuePage()
    jobs = [_job(id="j-1", state=JobState.RUNNING), _job(id="j-2")]
    page.set_jobs(jobs)
    before = _rows(page)

    jobs[0].message = "processing well A1"
    page.set_jobs(jobs)
    assert _rows(page) == before
    assert "processing well A1" in page._rows["j-1"]._detail.toolTip()


def test_a_changed_order_does_rebuild(qapp):
    page = JobQueuePage()
    jobs = [_job(id="j-1"), _job(id="j-2")]
    page.set_jobs(jobs)
    page.set_jobs(list(reversed(jobs)))
    assert page._order == ["j-2", "j-1"]


def test_dragging_the_handle_reorders_and_does_not_also_open_the_job(qapp):
    """The row is a click target and the handle is inside it, so a drag that
    ended in a plain mouseReleaseEvent would both reorder the job and open
    its page underneath the reorder."""
    row = JobRow(_job())
    row.resize(400, 40)
    moves, clicks = [], []
    row.dragMoveBy.connect(lambda job_id, steps: moves.append((job_id, steps)))
    row.rowClicked.connect(clicks.append)

    row._drag_y0 = 0.0
    row._drag_steps = 2
    row._handle_release(None)
    assert moves == [("j-1", 2)]
    assert clicks == []


def test_a_plain_click_still_opens_the_job(qapp):
    from PySide6.QtCore import QEvent, QPointF
    from PySide6.QtGui import QMouseEvent

    row = JobRow(_job())
    clicks = []
    row.rowClicked.connect(clicks.append)
    event = QMouseEvent(QEvent.MouseButtonRelease, QPointF(200, 10),
                        Qt.LeftButton, Qt.LeftButton, Qt.NoModifier)
    row.mouseReleaseEvent(event)
    assert clicks == ["j-1"]


def test_the_empty_state_s_add_job_opens_its_menu_under_itself(qapp, monkeypatch):
    """Each Add job opens the menu under itself; the empty state's opened it under the header's (#1385 review row E4)."""
    import datasets.job_queue.view as view

    opened = []
    monkeypatch.setattr(view.menu_exec, "exec_transient_menu", lambda menu, pos: opened.append(pos))
    page = JobQueuePage()
    page.resize(900, 700)
    page.show()
    qapp.processEvents()
    for button in (page._empty_add_btn, page._add_btn):
        button.click()
        assert opened[-1] == button.mapToGlobal(button.rect().bottomLeft())
    assert opened[0] != opened[1], "the two buttons are in one place, so this measures nothing"
    page.close()
