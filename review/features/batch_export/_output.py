"""Where a run's figures and files go: the head of the Output form, the destinations ticked under it, the summary of
what a run will write and what is said about where it went.

Functions over a panel. The values are the panel's (``_out``, ``state.OutputState``); what differs between modes is read
from the panel's ``_summary_*`` methods and ``_has_saved_plots``."""

from __future__ import annotations

from typing import NamedTuple
from pathlib import Path
from typing import NamedTuple
import dataclasses
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QVBoxLayout,
    QWidget,
)
from review.core.lazy import lazy as _lazy
from widgets.form_grid import FormGrid
from review.features.batch_export import controls
from review.features.batch_export import _axes_block
from review.features.batch_export.state import FORMAT_HINTS, FORMATS
from review.features.batch_export._page import AttrRegistry, FormRows, form_row, hug
from ui.controls.build import render_rows
from ui import text_roles
from review.core import statistics_specs

_get_all_profile_names = _lazy("review.features.export.style", "get_all_profile_names_ctx")
_ensure_custom_export_profiles = _lazy("review.features.export.style", "ensure_custom_export_profiles_ctx")

_OUT_DIR_EDIT_MIN_W = 240
_PROG_BAR_W = 180


class _Destination(NamedTuple):
    """The "→ …" clause in two lengths: the progress label, and the status bar."""

    short: str
    long: str


def export_profile_names(panel) -> list[str]:
    names = _get_all_profile_names(panel._ctx)
    return names or ["Custom"]


def apply_export_profile_to_prefs(panel, profile_name: str) -> None:
    """Take the Style Preset *profile_name* for this panel's figures.

    Kept on the panel (``_profile_overrides``) and laid over the source plot's style when a figure is drawn
    (:meth:`_batch_style`). It used to be written into the app-wide preferences, which put a batch preset —
    Helvetica 22 at every size — on every plot in the app, and kept it there after the preset was set back."""
    # the feature can be removed: a build profile may leave it out
    from review.features.export.style import EXPORT_PROFILES

    name = str(profile_name or "Custom")
    custom_profiles = _ensure_custom_export_profiles(panel._ctx)
    overrides = EXPORT_PROFILES.get(name) or custom_profiles.get(name) or {}
    panel._profile_overrides = {**overrides, "export_profile": name}
    fmt = str(panel._batch_style().get("format", panel._out.fmt or "png")).lower()
    if fmt in FORMATS:
        panel._out.fmt = fmt


def on_export_profile_selected(panel, text: str) -> None:
    panel._out.profile = text
    apply_export_profile_to_prefs(panel, text)


def browse_out_dir(panel) -> None:
    current = panel._out.out_dir or ""
    chosen = QFileDialog.getExistingDirectory(panel, "Select output directory", current)
    if chosen:
        panel._cmd_binder.write("batch.out_dir", chosen)


def build_output_header_and_io(panel, form: FormGrid) -> None:
    """The Output form: Write to, Folder, Format, Style preset, Also write.

    Each row is a spec (``controls.SPECS``) bound to ``self._out`` and rendered here under its label, the widgets
    registered under the names the panel has always given them. **Write to** is where this run's figures go —
    the first question, asked first — and three destinations, none of them privileged: a folder of image files
    used to be the base every run paid for, with the deck and the gallery as switches that could only *add* to
    it. The deck and the gallery each render their own copy straight from the figure in memory
    (``DestinationSpool.capture``) and never open the file the folder write produces, so no destination depends
    on another. **Folder** and **Format** are consequences of that row rather than settings above it, and are
    greyed — with the reason — when nothing needs them: Format describes the image files alone, and the folder is
    needed by those and by the deck, but not by the gallery, whose records live in the dataset's own
    ``saved_plots/``. The image-files box is what the per-group summary CSVs follow: they are files in that folder
    like the figures are, so a run without it saves no numbers, which the run summary says in as many words.
    """
    specs = {spec.id: spec for spec in controls.SPECS}
    binder = panel._cmd_binder
    registry = AttrRegistry(panel)
    panel._to_deck_cb = None
    panel._to_gallery_cb = None
    panel._cell_rows_cb = None
    names = export_profile_names(panel)
    if panel._out.profile not in names:
        panel._out.profile = "Custom"
    apply_export_profile_to_prefs(panel, panel._out.profile)
    panel._fmt_hint = QLabel(FORMAT_HINTS.get(panel._out.fmt, ""))
    panel._fmt_hint.setProperty("textRole", "help")

    rows = FormRows(form)
    destinations = ["to_files"] + (["to_deck", "to_gallery"] if panel._has_saved_plots() else [])
    rows.label, rows.hugged = "Write to", True
    render_rows(rows, [specs[i] for i in destinations], binder, registry=registry)
    rows.label, rows.hugged = "", False
    render_rows(rows, [specs["out_dir"], specs["out_dir_browse"]], binder, registry=registry)
    panel._out_dir_edit.setMinimumWidth(_OUT_DIR_EDIT_MIN_W)
    rows.hugged, rows.extra = True, panel._fmt_hint
    render_rows(rows, [specs["fmt"]], binder, registry=registry)
    rows.extra = None
    render_rows(rows, [specs["profile"]], binder, registry=registry)
    if panel._WRITES_CELL_ROWS:
        rows.label = "Also write"
        render_rows(rows, [specs["cell_rows"]], binder, registry=registry)
    binder.after_refresh(panel._on_output_refreshed)
    binder.refresh()


def set_destination_row_enabled(panel, on: bool) -> None:
    """Lock the Write to row (and the per-cell box) for a run's duration.

    The snapshot in :func:`destinations` is what makes a mid-run click harmless; this is what makes it *look*
    harmless, so the panel never shows a destination that is not the one the run is using. The locked controls
    say why (``controls.RUNNING``); re-enabling hands back only what the state allows, because greying is a
    predicate of the state and not a flag set on a widget.
    """
    panel._out.running = not on
    binder = getattr(panel, "_cmd_binder", None)
    if binder is not None:
        binder.refresh()


def refresh_run_summary(panel) -> None:
    """Rewrite what a run produces, from the controls as they are.

    It was a **static string**, and by the time this feature landed it was
    wrong in four ways at once: it named one figure and one CSV while the
    panel could be writing a second CSV, a slide deck and a gallery record
    per group, and drawing three of four panels. That block is the one
    place in the column that says in plain words what pressing Run does,
    and it is what a user returning after three weeks reads first — so it
    is the last text that should be guessing.

    Derived, therefore, from the same reads the run itself makes. Connected
    to every control that changes the answer (:func:`wire_run_summary`),
    because a summary that is right only until something is clicked is a
    static string with extra steps.
    """
    label = getattr(panel, "_summary_lbl", None)
    if label is None:
        return
    lines = []
    if wants_image_files(panel):
        lines.append("Each export group produces:")
        for line in figure_summary_lines(panel):
            lines.append(f"  \u2022 {line}")
        if panel._wants_cell_rows():
            lines.append("  \u2022 One raw per-cell CSV\n"
                         "    one row per cell, typically far larger than "
                         "the summary CSV")
    else:
        # The one shortfall a user chooses rather than suffers, and it is
        # still a shortfall: no figure files and — because the summary CSV
        # is a file in that same folder — none of the numbers behind them.
        # Said here, before Run, because afterwards it is an absence, and
        # an absence is what nobody notices.
        lines.append("No image files, and no CSVs: the numbers behind "
                     "each figure are not saved anywhere.")
    run_level = run_level_summary(panel)
    if run_level:
        lines.append("")
        lines.append(run_level)
    lines.append("")
    lines.extend(panel._summary_footnotes())
    label.setText("\n".join(line for line in lines if line is not None))


def run_level_summary(panel) -> str:
    """The deck and the gallery, which are per **run** rather than per group.

    Kept out of the "Each export group produces:" bullets because neither
    is one of those: forty groups produce one deck between them. Split by
    verb rather than run together, because "writes" and "files" is the
    whole difference between the two rows that offer them — the deck lands
    in the output folder beside the figures, and the record lands in the
    application and stays with the dataset.
    """
    # Through the same predicates the run uses, not a second read of the
    # checkboxes: two answers to "is the deck being written" can drift,
    # and the summary is precisely the place a drift would be believed.
    deck = wants_deck(panel)
    gallery = wants_gallery(panel)
    clauses = []
    if deck:
        clauses.append("writes one PowerPoint deck into this folder, a "
                       "slide per group")
    if gallery:
        clauses.append("files a Saved Plots record per figure")
    if not clauses:
        return ""
    # "also" only when there is something for it to be *also* to. On a
    # deck-only run this is the whole of what the run does.
    lead = "The run also " if wants_image_files(panel) else "The run "
    return lead + ", and ".join(clauses) + "."


def figure_summary_lines(panel) -> list[str]:
    """The figure and CSV bullets, naming the panels this run will draw."""
    figure = panel._summary_figure_lead()
    total = len(panel._PANELS)
    if total > 1:
        drawn = _axes_block.snapshot_axes(panel).drawn_keys()
        if drawn and len(drawn) < total:
            names = ", ".join(p.label for p in panel._PANELS
                              if p.key in drawn)
            figure = f"{figure} \u2014 {len(drawn)} of {total} panels ({names})"
        else:
            figure = f"{figure} \u2014 all {total} panels"
    note = panel._summary_figure_note()
    if note:
        # Its own indented line rather than a comma and forty more
        # characters: the column this block lives in is about 800 px wide,
        # and a bullet that needs two of those wraps back under the "•"
        # where it reads as a second item.
        figure = f"{figure}\n    {note}"
    return [figure, panel._summary_csv_line()]


def wire_run_summary(panel) -> None:
    """Recompute the summary whenever something it states can change."""
    for box, _lo, _hi, _scale in (getattr(panel, "_panel_rows", None)
                                  or {}).values():
        if box is not None:
            box.toggled.connect(lambda _on: refresh_run_summary(panel))
    for signal in panel._extra_summary_signals():
        signal.connect(lambda *_a: refresh_run_summary(panel))
    refresh_run_summary(panel)


def ticked_destinations(panel) -> frozenset:
    """What the Output state says **right now**. See :func:`destinations`."""
    o = panel._out
    out = set()
    if o.to_files:
        out.add("files")
    for on, key in ((o.to_deck, "deck"), (o.to_gallery, "gallery"), (o.cell_rows, "cells")):
        if on:
            out.add(key)
    return frozenset(out)


def destinations(panel) -> frozenset:
    """What **this run** is writing to, fixed for its whole life.

    Snapshotted at the top of :meth:`_run_batch_jobs` for the same reason
    the spool and the axes are, and stated here rather than left implicit
    because getting it wrong destroys files. The export runs on a
    worker thread while the window stays live, so the Write to: row is live while
    an export is running; read per job, unticking **Image files** halfway
    through gave the first groups their files, the rest none, and then —
    because the commit consults the same live answer — discarded the ones
    already written and reported the run a success. Ticking it halfway
    was worse: staging had been placed in a system temp dir, so the commit
    tried to ``os.replace`` across filesystems, which is the one thing
    ``new_staging_dir`` exists to prevent.

    The row is also disabled for the duration, so the two answers cannot
    visibly disagree; this is what makes them actually agree.
    """
    chosen = panel._run_dests
    return chosen if chosen is not None else ticked_destinations(panel)


def wants_image_files(panel) -> bool:
    """Whether this run writes a folder of per-group figures and CSVs.

    One of three destinations rather than the base every run pays for.
    Nothing about the other two needs it: ``DestinationSpool.capture``
    renders its own PNG and SVG straight from the in-memory figure, and
    never opens the file this writes — so a deck or a gallery record built
    from a run that wrote no image files is the same picture, not a
    degraded one.
    """
    return "files" in destinations(panel)


def wants_deck(panel) -> bool:
    return "deck" in destinations(panel)


def wants_gallery(panel) -> bool:
    return "gallery" in destinations(panel)


def wants_disk_output(panel) -> bool:
    """Whether anything at all lands in the output folder.

    False only for a gallery-only run, which is the one shape that touches
    no directory of the user's: its records live in the dataset's own
    ``saved_plots/``. The staging directory is still made and then
    discarded rather than committed, because committing would create the
    output folder and leave a manifest in it describing no files.
    """
    return wants_image_files(panel) or wants_deck(panel)


def build_spread_settings_rows(panel, form: FormGrid) -> None:
    """Error-band (SEM/SD) + per-FOV-points toggles as rows of the Plot form.

    Line & bar only. Previously a separate top button row above the panels;
    moved here so the spread controls sit with the rest of the export config,
    aligned like Folder / Format. They are the shared Statistics specs
    (``review.core.statistics_specs``) over the app's plot state, not batch state, on this panel's binder: the
    binder follows the state (``statistics_specs.follow``), so the rows stay in sync with the plots' own."""
    class _SpreadRows:
        """A row of the Plot form per spec; the switch has no caption of its own, and this form calls it Points."""

        def add_row(panel, caption: str, *widgets: QWidget) -> QWidget:
            form_row(form, caption or "Points", hug(*widgets))
            return widgets[0]

    spread, fov = statistics_specs.specs(grouped=False)
    # This form words the segmented control's tooltip for what a batch export draws.
    spread = dataclasses.replace(
        spread, tooltip="The spread used by line/bar batch exports: SEM (standard error of the\n"
                        "mean) or SD (standard deviation). The same choice as the plots' own.")
    render_rows(_SpreadRows(), [spread, fov], panel._cmd_binder)
    statistics_specs.follow(panel._ctx, panel._cmd_binder)
    panel._cmd_binder.refresh()


def build_foot(panel, layout: QVBoxLayout) -> None:
    """Under the forms: what each export group produces (re-derived as the controls change), and the run's
    progress and result. Export itself is in the page title (:meth:`_build_page_header`)."""

    panel._summary_lbl = text_roles.help_text("")
    panel._summary_lbl.setWordWrap(True)
    layout.addWidget(panel._summary_lbl)
    wire_run_summary(panel)
    panel._prog_lbl = text_roles.body("")
    panel._prog_lbl.setWordWrap(True)
    panel._prog_bar = QProgressBar()
    panel._prog_bar.setFixedWidth(_PROG_BAR_W)
    panel._prog_bar.setVisible(False)
    row = QHBoxLayout()
    row.addWidget(panel._prog_lbl, 1)
    row.addWidget(panel._prog_bar)
    layout.addLayout(row)


def where_it_went(panel, out_dir: Path) -> _Destination:
    """The "→ …" clause, naming somewhere this run actually wrote.

    Each mode used to build its own headline before the run, interpolating
    the output folder unconditionally — so a gallery-only run announced
    ``✓ 2 group(s) → out/`` and gave the status bar an absolute path to a
    directory that does not exist and received nothing. Worse where an
    earlier run had left a deck in that folder: the sentence then points at
    a real directory whose only content is another run's file.

    Built here, from the destinations the run actually used, because the
    modes cannot know — the answer depends on a row none of them read.
    """
    if wants_image_files(panel) or wants_deck(panel):
        return _Destination(f" → {out_dir.name}/", f" → {out_dir}")
    return _Destination(" → Saved Plots", " → Saved Plots")
