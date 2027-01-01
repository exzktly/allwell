"""The AXES form itself: what it refuses, and what it says a run will do.

Two things shipped in the Batch Export panel that the rest of the batch tests
cannot see, because they live in the *form* rather than in the export:

**What the block refuses.** Three fields per row and no validator meant a
figure could be asked for a range it cannot have. ``min`` at or above ``max``
is a typo under columns headed ``min`` and ``max``, and matplotlib answers the
equal case by expanding the range to an interval of its own and drawing a frame
whose numbers nobody typed; a log axis bounded at zero has no position for that
bound, so matplotlib drops it and autoscales. Both produce a *file*, per group,
that looks like every other file in the folder — the shape of failure
``CLAUDE.md`` §7 exists to keep out.

**What the block promises.** "Each export group produces:" was a static string,
and by the time the panel could also write a per-cell CSV, a slide deck, a
gallery record and three of its four panels it was wrong in four ways at once.
It is derived now, which is only worth anything if it is derived from the same
reads the run makes — so these drive the real methods rather than asserting the
sentence exists.
"""
from __future__ import annotations


import pytest

from types import SimpleNamespace


from review.features.batch_export._panels import (  # noqa: E402
    AxesSpec, Panel, PanelAxis,
)
from review.features.batch_export.bar_panel import (  # noqa: E402
    BarBatchExportPanel,
)
from review.features.batch_export._axes_block import _CHECKBOX_INDICATOR_W, _FIELD_LABEL_W, _LABEL_PADDING_W  # noqa: E402
from review.features.batch_export.line_panel import LineBatchExportPanel  # noqa: E402
from review.features.batch_export.response_panel import (  # noqa: E402
    ResponseBatchExportPanel,
)
from review.features.batch_export.scatter_panel import (  # noqa: E402
    ScatterBatchExportPanel,
)
from review.core.dataset_state import DatasetState  # noqa: E402
from tests._real_state import real  # noqa: E402
from review.features.batch_export import _axes_block

_MODES = (LineBatchExportPanel, BarBatchExportPanel, ScatterBatchExportPanel,
          ResponseBatchExportPanel)


class _FormStub:
    """A panel reduced to the AXES answers, with the real methods on it.

    The methods are *borrowed off the real class* rather than copied. A copy
    would go on passing after the real one changed, which is the failure this
    whole file is about.
    """

    _run_dests = None        # no run in flight: the ticked boxes are read
    _figure_summary_lines = LineBatchExportPanel._figure_summary_lines
    _summary_figure_lead = LineBatchExportPanel._summary_figure_lead
    _summary_figure_note = LineBatchExportPanel._summary_figure_note
    _summary_csv_line = LineBatchExportPanel._summary_csv_line
    _summary_footnotes = LineBatchExportPanel._summary_footnotes
    _wants_cell_rows = LineBatchExportPanel._wants_cell_rows
    _run_level_summary = LineBatchExportPanel._run_level_summary
    _ticked_destinations = LineBatchExportPanel._ticked_destinations
    _destinations = LineBatchExportPanel._destinations
    _wants_image_files = LineBatchExportPanel._wants_image_files
    _wants_deck = LineBatchExportPanel._wants_deck
    _wants_gallery = LineBatchExportPanel._wants_gallery
    _wants_disk_output = LineBatchExportPanel._wants_disk_output
    _out_path = LineBatchExportPanel._out_path
    _refresh_run_summary = LineBatchExportPanel._refresh_run_summary

    _PANELS = LineBatchExportPanel._PANELS
    _X_ROW_LABEL = LineBatchExportPanel._X_ROW_LABEL
    _Y_ROW_LABEL = LineBatchExportPanel._Y_ROW_LABEL
    _SUMMARY_FIGURE_LEAD = LineBatchExportPanel._SUMMARY_FIGURE_LEAD
    _SUMMARY_FIGURE_NOTE = LineBatchExportPanel._SUMMARY_FIGURE_NOTE
    _SUMMARY_CSV_LINE = LineBatchExportPanel._SUMMARY_CSV_LINE

    def __init__(self, spec, *, panels=None, cells=False, gallery=False,
                 deck=False, sidebar=False, files=True):
        self._spec = spec
        if panels is not None:
            self._PANELS = panels
        # The Output form's state, which the destinations are read from. ``gallery=None`` / ``deck=None`` is a build
        # with no Saved Plots: those two destinations are then off, as the real form leaves them.
        from review.features.batch_export.state import OutputState

        self._out = OutputState(to_files=files, to_deck=bool(deck), to_gallery=bool(gallery),
                                cell_rows=bool(cells))
        self._use_sidebar_groups = sidebar
        self._summary_lbl = _Label()


@pytest.fixture(autouse=True)
def _a_stub_s_axes_are_its_spec(monkeypatch):
    """A stub has no Axes fields to read: ``snapshot_axes`` answers a stub with the spec it was built from."""
    read = _axes_block.snapshot_axes
    monkeypatch.setattr(_axes_block, "snapshot_axes",
                        lambda panel: panel._spec if isinstance(panel, _FormStub) else read(panel))


class _Box:
    def __init__(self, on):
        self._on = on

    def isChecked(self):
        return self._on


class _Label:
    def __init__(self):
        self.text = ""

    def setText(self, text):
        self.text = text


def _spec(panels=LineBatchExportPanel._PANELS, **kw):
    kw.setdefault("panels", tuple((p.key, PanelAxis()) for p in panels))
    return AxesSpec(**kw)


# ── what the block refuses ──────────────────────────────────────────────────

def test_a_reversed_range_is_refused_by_the_row_that_holds_it():
    spec = _spec(x_min=48.0, x_max=0.0)
    complaints = _axes_block.axes_complaints(_FormStub(spec))
    assert len(complaints) == 1
    assert complaints[0] == "X (time, h): min (48) is not below max (0)."


def test_an_equal_pair_is_refused_too():
    """The case matplotlib answers by inventing a range of its own.

    Asserted separately from the reversed case because ``>`` rather than
    ``>=`` passes the test above and leaves this one live.
    """
    complaints = _axes_block.axes_complaints(_FormStub(_spec(x_min=10.0, x_max=10.0)))
    assert complaints == ["X (time, h): min (10) is not below max (10)."]


def test_a_well_formed_range_draws_no_complaint():
    assert _axes_block.axes_complaints(_FormStub(_spec(x_min=0.0, x_max=48.0))) == []
    # And one bound alone is a range, not half a mistake.
    assert _axes_block.axes_complaints(_FormStub(_spec(x_max=48.0))) == []
    assert _axes_block.axes_complaints(_FormStub(_spec())) == []


def test_a_log_axis_bounded_at_zero_is_refused():
    spec = _spec(x_min=0.0, x_max=48.0, x_log=True)
    complaints = _axes_block.axes_complaints(_FormStub(spec))
    assert len(complaints) == 1
    assert complaints[0].startswith("X (time, h): a log scale has no position "
                                    "for 0")


def test_a_log_axis_bounded_above_zero_is_fine():
    assert _axes_block.axes_complaints(_FormStub(_spec(x_min=1.0, x_max=48.0,
                           x_log=True))) == []
    # And the same bound on a linear axis is not a complaint either: it is
    # the *scale* that makes zero unrepresentable, not the number.
    assert _axes_block.axes_complaints(_FormStub(_spec(x_min=0.0, x_max=48.0,
                           x_log=False))) == []


def test_a_panel_row_is_named_by_its_own_panel():
    panels = tuple((p.key, PanelAxis(y_min=5.0, y_max=1.0))
                   for p in LineBatchExportPanel._PANELS if p.key == "frac")
    spec = AxesSpec(panels=panels)
    complaints = _axes_block.axes_complaints(_FormStub(spec))
    assert complaints == [
        "Fraction above cutoff: min (5) is not below max (1)."]


def test_a_single_panel_mode_names_its_row_y_rather_than_the_panel():
    """"Plot: min…" would name a thing the form does not say out loud.

    The single-panel modes label the row from ``_Y_ROW_LABEL``, and a
    complaint that used ``panel.label`` instead would name a word ("Plot")
    that appears nowhere on the screen.
    """
    stub = _FormStub(AxesSpec(panels=(("plot", PanelAxis(y_min=2.0,
                                                         y_max=1.0)),)),
                     panels=(Panel("plot", "Plot"),))
    assert _axes_block.axes_complaints(stub) == ["Y: min (2) is not below max (1)."]


def test_an_unticked_panel_s_fields_are_not_refused():
    """It is not drawn, so its numbers describe nothing.

    Refusing over them would block a run on a value that has no effect on any
    file it writes.
    """
    panels = (("mean", PanelAxis(included=True)),
              ("frac", PanelAxis(included=False, y_min=5.0, y_max=1.0)))
    assert _axes_block.axes_complaints(_FormStub(AxesSpec(panels=panels))) == []


def test_every_bad_row_is_reported_in_one_pass():
    panels = (("mean", PanelAxis(y_min=9.0, y_max=1.0)),
              ("frac", PanelAxis(y_min=0.0, y_max=1.0, y_log=True)))
    complaints = _axes_block.axes_complaints(_FormStub(AxesSpec(x_min=5.0, x_max=1.0,
                                    panels=panels)))
    assert len(complaints) == 3
    assert complaints[0].startswith("X (time, h):")
    assert complaints[1].startswith("Value:")
    assert complaints[2].startswith("Fraction above cutoff:")


# ── what the block promises ─────────────────────────────────────────────────

def test_the_summary_names_the_panels_a_partial_run_will_draw():
    # A *middle* panel, deliberately. Dropping the last one leaves the kept
    # keys in ``_PANELS`` order either way, so a summary that listed the
    # declared panels rather than the drawn ones would produce the same
    # string — the fixture has to make the right and wrong answers differ
    # before any assertion over it can measure anything (CLAUDE.md §7.8).
    panels = tuple((p.key, PanelAxis(included=(p.key != "frac")))
                   for p in LineBatchExportPanel._PANELS)
    stub = _FormStub(AxesSpec(panels=panels))
    stub._refresh_run_summary()
    assert ("One figure — 3 of 4 panels (Value, N above cutoff, CDF)"
            in stub._summary_lbl.text), stub._summary_lbl.text
    # And not the "all N panels" wording, which is the answer the
    # undropped run gives and would satisfy a looser assertion.
    assert "all 4 panels" not in stub._summary_lbl.text
    assert "Fraction above cutoff" not in stub._summary_lbl.text


def test_a_run_that_keeps_every_panel_says_so_rather_than_listing_them():
    stub = _FormStub(_spec())
    stub._refresh_run_summary()
    assert "One figure — all 4 panels" in stub._summary_lbl.text


def test_the_per_cell_csv_bullet_appears_only_when_it_is_asked_for():
    off = _FormStub(_spec())
    off._refresh_run_summary()
    assert "raw per-cell CSV" not in off._summary_lbl.text
    on = _FormStub(_spec(), cells=True)
    on._refresh_run_summary()
    assert "One raw per-cell CSV" in on._summary_lbl.text


def test_the_two_run_level_outputs_are_named_only_when_they_are_ticked():
    none = _FormStub(_spec())
    none._refresh_run_summary()
    assert "The run also" not in none._summary_lbl.text

    gallery = _FormStub(_spec(), gallery=True)
    gallery._refresh_run_summary()
    assert ("The run also files a Saved Plots record per figure."
            in gallery._summary_lbl.text)
    assert "PowerPoint" not in gallery._summary_lbl.text

    deck = _FormStub(_spec(), deck=True)
    deck._refresh_run_summary()
    assert ("The run also writes one PowerPoint deck into this folder, a "
            "slide per group." in deck._summary_lbl.text)
    assert "Saved Plots" not in deck._summary_lbl.text


def test_the_deck_and_the_gallery_are_told_apart_by_their_verbs():
    """"Writes" is the output folder; "files" is the application.

    That is the whole distinction the two rows exist to draw — the deck is a
    file beside the figures, subject to the same folder, the same staging and
    the same stale-file warning, and the gallery record is not. A summary that
    ran them together under one verb would undo the row split it describes.
    """
    both = _FormStub(_spec(), gallery=True, deck=True)
    both._refresh_run_summary()
    text = both._summary_lbl.text
    assert ("The run also writes one PowerPoint deck into this folder, a "
            "slide per group, and files a Saved Plots record per figure."
            in text)
    # And neither is a bullet under "Each export group produces:", because
    # forty groups produce one deck between them.
    bullets = [ln for ln in text.splitlines() if ln.startswith("  \u2022")]
    assert not any("PowerPoint" in ln or "Saved Plots" in ln
                   for ln in bullets), bullets


def test_the_summary_says_where_groups_come_from():
    inline = _FormStub(_spec())
    inline._refresh_run_summary()
    assert "Groups are defined in the Groups card." in inline._summary_lbl.text
    sidebar = _FormStub(_spec(), sidebar=True)
    sidebar._refresh_run_summary()
    assert ("Groups come from Home → Sample Map → Replicates."
            in sidebar._summary_lbl.text)


def test_the_bar_mode_s_figure_count_follows_its_span_toggle():
    """The one mode whose *number of files per group* is a control.

    With the toggle off a group of four timepoints comes out as four files,
    and the old static text said "One bar figure per timepoint" either way.
    """
    stub = _FormStub(_spec(BarBatchExportPanel._PANELS),
                     panels=BarBatchExportPanel._PANELS)
    stub._summary_figure_lead = BarBatchExportPanel._summary_figure_lead.__get__(
        stub)
    from review.features.batch_export.state import BarOptions

    stub._bar = BarOptions(multi_tp=False)
    assert stub._summary_figure_lead() == "One figure per selected timepoint"
    stub._bar = BarOptions(multi_tp=True)
    assert (stub._summary_figure_lead()
            == "One figure spanning every selected timepoint")


def test_the_scatter_mode_s_figure_count_follows_its_split_toggle():
    stub = _FormStub(AxesSpec(panels=(("plot", PanelAxis()),)),
                     panels=ScatterBatchExportPanel._PANELS)
    lead = ScatterBatchExportPanel._summary_figure_lead.__get__(stub)
    from review.features.batch_export.state import ScatterOptions

    stub._scat = ScatterOptions(split_tp=True)
    assert lead() == "One scatter figure per selected timepoint"
    stub._scat = ScatterOptions(split_tp=False)
    assert lead() == "One scatter figure spanning every selected timepoint"


# ── what each mode declares ─────────────────────────────────────────────────

def test_only_the_categorical_mode_hides_the_x_row():
    """A bar figure's x is one position per member, not a number.

    ``xlim(0, 48)`` over three bars crushes them into the left of every frame
    in the run, so the row is not offered rather than offered and ignored.
    """
    assert BarBatchExportPanel._X_IS_NUMERIC is False
    for cls in (LineBatchExportPanel, ScatterBatchExportPanel,
                ResponseBatchExportPanel):
        assert cls._X_IS_NUMERIC is True, cls.__name__


def test_only_the_scatter_modes_decline_the_scale_column():
    """They own a ``log10(v + 1)`` of their own, which keeps cells at zero.

    Two controls for one axis is worse than either, and the one to keep is the
    one that is not lossy.
    """
    assert ScatterBatchExportPanel._AXES_SCALE_OFFERED is False
    for cls in (LineBatchExportPanel, BarBatchExportPanel,
                ResponseBatchExportPanel):
        assert cls._AXES_SCALE_OFFERED is True, cls.__name__


def test_the_modes_whose_axes_are_a_choice_place_the_block_themselves():
    """Scatter and Response pick what their axes *are* before bounding them.

    Above those rows the block asked for a range on an axis the user had not
    chosen, and Scatter carried two rows labelled "X:" meaning different
    things.
    """
    import inspect
    for cls in (ScatterBatchExportPanel, ResponseBatchExportPanel):
        source = inspect.getsource(cls._build_output_panel)
        assert "_build_output_tail" in source, cls.__name__
        # After the rows that choose the axes, not before them.
        chooser = "_build_axis_row" if cls is ScatterBatchExportPanel else "_build_variable_rows"
        assert source.index(chooser) < source.index("_build_output_tail"), cls.__name__


def test_every_mode_names_its_own_x_axis():
    """"X:" over a row of numbers says nothing about what unit to type."""
    labels = {cls: cls._X_ROW_LABEL for cls in _MODES}
    assert labels[LineBatchExportPanel] == "X (time, h)"
    assert labels[ResponseBatchExportPanel] == "X (dose)"
    assert labels[ScatterBatchExportPanel] == "X range"
    # And no two modes with different x axes share a label by inheritance.
    assert len({labels[LineBatchExportPanel], labels[ResponseBatchExportPanel],
                labels[ScatterBatchExportPanel]}) == 3


@pytest.mark.parametrize("cls", _MODES)
def test_every_mode_can_answer_the_summary_from_its_own_declarations(cls):
    """A mode that inherits the line stack's words describes another figure.

    Cheap to get wrong silently: the base's note names "one line per group
    member", which is not what a bar or a dose-response figure draws.
    """
    assert cls._SUMMARY_CSV_LINE
    if cls is not LineBatchExportPanel:
        # Declared on the mode itself, not merely truthy: inherited, all three
        # promise "per-member time-series data" for a bar, a scatter and a
        # dose-response CSV, and `assert cls._SUMMARY_CSV_LINE` is happy with
        # every one of them.
        assert "_SUMMARY_CSV_LINE" in cls.__dict__, cls.__name__
        assert (cls._SUMMARY_FIGURE_NOTE
                != LineBatchExportPanel._SUMMARY_FIGURE_NOTE), cls.__name__


# ── the refusal reaches the user, and the column fits its labels ────────────


class _RefusalStub(_FormStub):
    """Enough of a panel for the pre-run guard, which needs a dialog parent."""

    _run_is_refused = LineBatchExportPanel._run_is_refused
    # No export is running in these tests of the other pre-flight checks; the refusal of a second start has its own
    # tests (test_batch_export_runs_off_the_gui_thread).
    _another_run_is_active = lambda self: False  # noqa: E731


def test_a_run_asking_for_an_impossible_range_is_refused_before_any_job(
        monkeypatch):
    """Asserted on the guard's answer *and* on the dialog it raised.

    The guard returning True is what stops the run; the dialog is what tells
    the user which row to fix. An implementation that refused silently would
    satisfy the first half alone, and a user would press Run and watch nothing
    happen.
    """
    from review.features.batch_export import base_panel as mod

    seen = []
    monkeypatch.setattr(mod.QMessageBox, "warning",
                        lambda *a, **k: seen.append(a))
    stub = _RefusalStub(_spec(x_min=48.0, x_max=0.0))
    assert _axes_block.axes_block_refuses_the_run(stub) is True
    assert len(seen) == 1
    assert seen[0][1] == "Axis limits"
    assert "X (time, h): min (48) is not below max (0)." in seen[0][2]


def test_a_run_with_a_sound_axes_block_is_not_refused(monkeypatch):
    from review.features.batch_export import base_panel as mod

    seen = []
    monkeypatch.setattr(mod.QMessageBox, "warning",
                        lambda *a, **k: seen.append(a))
    stub = _RefusalStub(_spec(x_min=0.0, x_max=48.0))
    assert _axes_block.axes_block_refuses_the_run(stub) is False
    assert seen == []


def test_an_empty_selection_is_still_refused_by_its_own_message(monkeypatch):
    """The two refusals say different things, and both still fire.

    Folding the limit check in beside the panel check is exactly where one of
    them gets lost.
    """
    from review.features.batch_export import base_panel as mod

    seen = []
    monkeypatch.setattr(mod.QMessageBox, "warning",
                        lambda *a, **k: seen.append(a))
    panels = tuple((p.key, PanelAxis(included=False))
                   for p in LineBatchExportPanel._PANELS)
    stub = _RefusalStub(AxesSpec(panels=panels))
    assert _axes_block.axes_block_refuses_the_run(stub) is True
    assert seen[0][1] == "No panels"


def test_the_axes_label_column_is_wide_enough_for_the_names_in_it(qapp):
    """Measured, because at a guessed 108 px the line stack clipped two rows.

    Qt clips a fixed-width label silently, so "Fraction above cutoff" rendered
    as "Fraction abov" and read as a name rather than as a truncation.
    """
    from PySide6.QtWidgets import QWidget

    host = QWidget()
    try:
        for cls in _MODES:
            host._PANELS = cls._PANELS
            width = _axes_block.axes_label_width(host)
            metrics = host.fontMetrics()
            widest = max(metrics.horizontalAdvance(p.label)
                         for p in cls._PANELS)
            if len(cls._PANELS) > 1:
                # A stacked mode's label sits beside a checkbox indicator.
                assert width > widest, cls.__name__
            assert width >= widest, cls.__name__
            # And an upper bound, because ">= widest" alone is satisfied by
            # any number: a column nine thousand pixels wide clips nothing
            # and pushes every field off the screen instead.
            ceiling = max(_FIELD_LABEL_W, widest + _CHECKBOX_INDICATOR_W + 2 * _LABEL_PADDING_W)
            assert width <= ceiling, cls.__name__
    finally:
        host.deleteLater()


# ── image files are one destination, not the base every run pays for ───────

def test_a_run_with_no_destination_is_refused(monkeypatch):
    """Nothing ticked produces nothing, so it is stopped before the first job.

    Its own message, separate from the AXES refusals: "every panel is
    unticked" and "no destination is ticked" send the user to two different
    rows.
    """
    from review.features.batch_export import base_panel as mod

    seen = []
    monkeypatch.setattr(mod.QMessageBox, "warning",
                        lambda *a, **k: seen.append(a))
    stub = _RefusalStub(_spec(), files=False)
    assert stub._run_is_refused() is True
    assert seen[0][1] == "No destination"


def test_one_destination_is_enough_whichever_it_is(monkeypatch):
    """None of the three is privileged, so any one of them clears the check."""
    from review.features.batch_export import base_panel as mod

    seen = []
    monkeypatch.setattr(mod.QMessageBox, "warning",
                        lambda *a, **k: seen.append(a))
    for kw in ({"files": True}, {"files": False, "deck": True},
               {"files": False, "gallery": True}):
        stub = _RefusalStub(_spec(), **kw)
        assert stub._run_is_refused() is False, kw
    assert seen == []


def test_no_output_path_is_built_for_a_run_that_writes_no_files(tmp_path):
    """``None`` rather than a path somewhere harmless.

    A run told to write no files must not create one — not even a temporary
    one it deletes afterwards — so every caller gets ``None`` and skips its
    write.
    """
    off = _FormStub(_spec(), files=False)
    assert off._out_path(tmp_path, "batch_Drug_A.csv") is None
    on = _FormStub(_spec(), files=True)
    assert on._out_path(tmp_path, "batch_Drug_A.csv") == \
        tmp_path / "batch_Drug_A.csv"


def test_the_per_cell_csv_follows_the_folder_it_would_sit_in():
    """It is a file in that folder, so it cannot outlive the folder's absence.

    Asserted on ``_wants_cell_rows`` rather than on the checkbox's enabled
    state: greying the control is the cue, but the run has to agree with the
    cue, and a run that wrote the file anyway would put it in a directory the
    user asked to be left alone.
    """
    on = _FormStub(_spec(), cells=True, files=True)
    assert on._wants_cell_rows() is True
    off = _FormStub(_spec(), cells=True, files=False)
    assert off._wants_cell_rows() is False


def test_only_a_gallery_only_run_skips_the_output_folder_entirely():
    """The deck is a file, so it still needs somewhere to go."""
    assert _FormStub(_spec(), files=False, gallery=True)._wants_disk_output() \
        is False
    assert _FormStub(_spec(), files=False, deck=True)._wants_disk_output() \
        is True
    assert _FormStub(_spec(), files=True)._wants_disk_output() is True


def test_a_run_that_saves_no_numbers_says_so_before_it_is_started():
    """The one shortfall a user chooses — and still a shortfall.

    An absence is what nobody notices afterwards, so it is stated in the block
    above the Run button rather than left to be discovered in the folder.
    """
    stub = _FormStub(_spec(), files=False, gallery=True)
    stub._refresh_run_summary()
    text = stub._summary_lbl.text
    assert ("No image files, and no CSVs: the numbers behind each figure are "
            "not saved anywhere." in text)
    # And the per-group bullets are gone, rather than describing files that
    # will not exist.
    assert "Each export group produces:" not in text
    assert "One CSV with per-member time-series data" not in text
    # A gallery-only run is the whole of what it does, so not "also".
    assert "The run files a Saved Plots record per figure." in text


def test_the_bullets_come_back_with_the_image_files():
    stub = _FormStub(_spec(), files=True, gallery=True)
    stub._refresh_run_summary()
    text = stub._summary_lbl.text
    assert "Each export group produces:" in text
    assert "not saved anywhere" not in text
    assert "The run also files a Saved Plots record per figure." in text


# ── the folder is created only by a run that writes into it ────────────────

class _OutDirStub(_FormStub):
    """``_resolve_out_dir`` off the real class, with the Output state it reads."""

    _resolve_out_dir = LineBatchExportPanel._resolve_out_dir

    def __init__(self, text, data_dir, **kw):
        super().__init__(_spec(), **kw)
        self._out.out_dir = str(text)
        self._ctx = SimpleNamespace(
            state=SimpleNamespace(dataset=real(DatasetState, data_dir=data_dir)))


def test_a_gallery_only_run_does_not_create_the_folder_it_will_not_use(
        qapp, tmp_path):
    """The creation happened before the runner ever asked the question.

    ``_resolve_out_dir`` is called by every mode's ``_run_batch`` *before*
    ``_run_batch_jobs``, and it used to ``mkdir(parents=True)``
    unconditionally — so a gallery-only run made two levels of empty
    directory named for an export that never touched them. The runner's own
    care not to create it was measured one step past this call, which is
    exactly the seam CLAUDE.md §7.6 warns about.
    """
    target = tmp_path / "exports" / "run7"
    stub = _OutDirStub(target, tmp_path, files=False, gallery=True)
    assert stub._resolve_out_dir() == target
    assert not target.exists()
    assert not target.parent.exists()


def test_a_run_that_writes_files_still_creates_its_folder(qapp, tmp_path):
    target = tmp_path / "exports" / "run7"
    stub = _OutDirStub(target, tmp_path, files=True)
    assert stub._resolve_out_dir() == target
    assert target.is_dir()


def test_a_deck_only_run_creates_the_folder_because_the_deck_goes_in_it(
        qapp, tmp_path):
    target = tmp_path / "exports" / "deck"
    stub = _OutDirStub(target, tmp_path, files=False, deck=True)
    assert stub._resolve_out_dir() == target
    assert target.is_dir()


# ── the greying is a predicate of the state, with its reason ──────────────

def _disabled(out, spec_id):
    """The reason the spec *spec_id* is greyed for Output state *out*, or ``None`` — through the real spec."""
    from review.features.batch_export import controls

    from review.features.batch_export.controls import PanelStore

    store = PanelStore(SimpleNamespace(_out=out, _groups=[]))
    spec = next(sp for sp in controls.SPECS if sp.id == spec_id)
    return spec.disabled(store)


def _state(**kw):
    from review.features.batch_export.state import OutputState

    return OutputState(**kw)


def test_format_is_greyed_when_no_image_files_are_written():
    """Four answers to a question this run does not ask."""
    from review.features.batch_export.controls import NO_FILES_FOR_FORMAT

    assert _disabled(_state(to_files=False, to_gallery=True), "fmt") == NO_FILES_FOR_FORMAT
    assert _disabled(_state(to_files=True), "fmt") is None, "and it comes back"


def test_the_folder_is_greyed_only_when_nothing_lands_in_it():
    """The deck is a file, so it keeps the folder alive."""
    from review.features.batch_export.controls import NO_FOLDER

    for spec_id in ("out_dir", "out_dir_browse"):
        assert _disabled(_state(to_files=False, to_gallery=True), spec_id) == NO_FOLDER
        assert _disabled(_state(to_files=False, to_deck=True), spec_id) is None


def test_the_per_cell_checkbox_is_greyed_with_the_folder_it_writes_into():
    from review.features.batch_export.controls import NO_FILES_FOR_CELLS

    assert _disabled(_state(to_files=False, to_gallery=True), "cell_rows") == NO_FILES_FOR_CELLS
    assert _disabled(_state(to_files=True), "cell_rows") is None


def test_re_enabling_after_a_run_does_not_hand_back_a_greyed_control():
    """The row is locked for a run and unlocked after it.

    Unlocking must not undo the greying that still holds for another reason — the per-cell checkbox belongs to
    a folder this run is still not writing. Greying is a predicate of the state, so it cannot.
    """
    from review.features.batch_export.controls import NO_FILES_FOR_CELLS, RUNNING

    out = _state(to_files=False, to_gallery=True, running=True)
    assert _disabled(out, "to_files") == RUNNING
    assert _disabled(out, "cell_rows") == RUNNING
    out.running = False
    assert _disabled(out, "to_files") is None and _disabled(out, "to_gallery") is None
    assert _disabled(out, "cell_rows") == NO_FILES_FOR_CELLS, "still no folder for it to write into"
