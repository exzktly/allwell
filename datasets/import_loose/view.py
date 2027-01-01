"""Qt builder for the Import Loose Folder page.

A source-folder picker, the shared filename-schema builder
(:class:`~widgets.schema_picker.SchemaPicker`, the same control the Analyze form
uses, since this page parses the very filenames Analyze will go on to read), a
live preview readout (wells × FOVs × timepoints × channels, plus unparsed/
unreadable counts and the names of a couple of files that did not match) that
updates on every keystroke from one scan shared with the plate, a destination-folder
picker (hidden when "group in place" is checked), and the usual
Analyze-style status section — a per-well plate map
(:class:`~datasets.import_loose.dashboard.ImportLooseDashboard`) with the raw
log demoted to a collapsible checkbox, the same shape
``datasets/concatenate/view.py`` and ``datasets/subset/view.py`` use.

Pure view: it owns widgets and emits intent (``runRequested``,
``openInAnalyzeRequested``); the worker wiring lives in
:mod:`~datasets.import_loose.controller`.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QLabel,
    QVBoxLayout,
    QWidget,
)

from datasets.core.tool_page import cards, foot_row, into_card, tool_page
from datasets.core.log_panel import LogPanelMixin
from core.safe import swallowed
from util.schema import DEFAULT_SCHEMA, DEFAULT_SEP
from util.schema_infer import infer_from_dir
from widgets._support import set_variant
from widgets.schema_picker import SchemaPicker
from datasets.core.dataset_fields import is_free_destination
from datasets.core.dataset_paths import (
    destination_has_unrecognized_content,
    destination_is_complete_dataset,
)
from datasets.core.import_form import FormStore, follow
from datasets.import_loose import resume
from datasets.import_loose.controls import build_specs
from datasets.import_loose.dashboard import ImportLooseDashboard
from datasets.import_loose.state import ImportLooseState
from domain.unfinished_dataset import stopped_in_place
from ui.controls import spec as k
from ui.controls.binding import Binder
from ui.controls.build import build_control, render_actions
from datasets.import_loose.import_loose_compute import (
    detection_for_grouping, scan_folder,
)
from ui import text_roles


def _is_destination(root: Path) -> str:
    """Return "" if *root* is usable as a new-destination target, else a short
    reason — the page-side early warning for the same guard
    ``apply.py::_check_new_destination`` enforces authoritatively before any
    write happens.

    The shared rule (`core.dataset_fields.is_free_destination`), the same one
    Concatenate, Subset and Merge Plates use. Its wording is shared on purpose:
    a user moving between two Datasets tools should not be told the same thing
    two different ways. Checking only `in`/`out` here, as this page used to, let
    a destination full of unrelated files through. A folder with this tool's own
    marker is judged by the page first (``ImportLoosePage._destination_problem``).
    """
    return is_free_destination(
        root,
        is_complete=destination_is_complete_dataset,
        has_unrecognized=lambda dest: destination_has_unrecognized_content(
            dest, resume.IN_PROGRESS_MARKER),
    )


class ImportLoosePage(LogPanelMixin, QWidget):
    """The Import Loose Folder feature body."""

    runRequested = Signal()
    queueRequested = Signal()
    openInAnalyzeRequested = Signal(str)
    #: The files of a folder that has just been scanned, for the controller to look at off the UI thread
    #: (:meth:`show_image_note` takes the answer).
    imagesFound = Signal(object)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._state = ImportLooseState()
        self._binder = Binder(FormStore(
            self._state, "loose",
            intents={"open": lambda: self.openInAnalyzeRequested.emit(self._state.dest_root)}))
        self._specs = build_specs(destination_rule=self._destination_problem)
        #: The last scan, so the run gate can refuse what it can already see
        #: will produce nothing. ``None`` means "not scanned yet", which is not
        #: the same as "scanned and found nothing" and must not gate the run.
        self._preview = None
        #: Set once an in-place run has succeeded here. The source folder now
        #: holds archives rather than loose images, so a second run has nothing
        #: to do and would replace this run's result with a failure.
        self._done_in_place = False
        #: ``(source, schema, separator)`` the last scan was taken with, and its
        #: result. The scan walks the whole folder on the GUI thread, so a
        #: question the page has already answered for these inputs -- the
        #: "Group in place" box being ticked, say -- reads this instead of
        #: walking a plate's worth of files again. ``None`` means "scan afresh".
        self._scan_key = None
        self._scan_result = None
        #: What is known of the images of the scan on show, and the files it is about.
        self._image_note = ""
        self._image_files: tuple | None = None
        self._build_ui()
        self.refresh_readout()

    def _spec_widget(self, spec_id: str, *, after=None):
        """The widget for the spec *spec_id*, bound to the page's binder and followed into the state on every
        change (a path field reports its own through ``stateChanged``)."""
        spec = self._specs[spec_id]
        widget, adapter = build_control(spec, None, store=self._binder.store)
        bound = self._binder.attach(spec, widget, adapter, home=spec.place.home)
        name = spec.bind.split(".", 1)[1]
        if spec.kind == k.PATH:
            widget.stateChanged.connect(lambda: setattr(self._state, name, widget.path()))
        else:
            follow(bound, self._binder.store, after)
        return widget

    def _build_ui(self) -> None:
        # Wrap in a scroll area — see datasets/concatenate/view.py's
        # _build_ui for why (the dashboard's plate map used to render
        # illegibly small at the app's default window height).
        scroll, outer = tool_page(
            self, "Zip Loose Folder",
            "Sort a folder of loose, ungrouped TIFs into one archive per well — "
            "the layout Analyze reads.",
            more="By default it writes a new folder and "
            "leaves your images where they are; tick <b>Group in place</b> to "
            "sort them where they sit and delete the loose originals instead. "
            "Analyze does this for you when it meets a folder of loose TIFs, in "
            "place and without asking, so use this page when you want to check "
            "the split first or keep the originals.", rich=True)

        self._src_field = self._spec_widget("loose_source")
        self._src_field.changed.connect(self._on_source_changed)
        outer.addWidget(self._src_field)

        # The seven rows below are the same control the Analyze form's Filename
        # Schema section uses, and there they sit under that section's title.
        # Dropped straight onto a page they are seven unlabelled rows of jargon
        # between a folder picker and a checkbox, with nothing saying they
        # describe *filenames* or what a "position" is.
        schema_heading = QLabel("How are the filenames laid out?", self)
        schema_heading.setProperty("textRole", "sectionHeading")
        outer.addWidget(schema_heading)

        schema_hint = QLabel(
            "Positions are the chunks between separator characters. In "
            "<tt>Exp01_GFP_A01_F001_24h.tif</tt> the separator is <tt>_</tt>, "
            "position 1 is the experiment and position 3 is the well.",
            self,
        )
        schema_hint.setProperty("textRole", "help")
        schema_hint.setTextFormat(Qt.RichText)
        schema_hint.setWordWrap(True)
        outer.addWidget(schema_hint)

        # This page parses the very filenames Analyze will go on to read, so
        # asking for the schema a different way here — two bare text fields
        # against Analyze's dropdowns — meant the user typed by hand what they
        # pick from a list one pane over, with no field vocabulary in front of
        # them and nothing to say which spellings the pipeline understands.
        self._schema_picker = SchemaPicker(
            self, detect_label="Detect from filenames")
        self._schema_picker.changed.connect(self._on_readout_input_changed)
        self._schema_picker.detectRequested.connect(self._detect_schema)
        outer.addWidget(self._schema_picker)

        self._schema_err = QLabel("", self)
        text_roles.set_role(self._schema_err, text_roles.HELP, tone=text_roles.FAILURE)
        self._schema_err.setWordWrap(True)
        self._schema_err.setVisible(False)
        outer.addWidget(self._schema_err)

        self._readout = QLabel("", self)
        self._readout.setProperty("textRole", "help")
        self._readout.setWordWrap(True)
        outer.addWidget(self._readout)

        self._in_place_cb = self._spec_widget(
            "loose_in_place", after=lambda: self._on_in_place_toggled(self._state.in_place))
        outer.addWidget(self._in_place_cb)

        self._in_place_warning = QLabel(
            "This deletes the original loose TIFs once each well is safely "
            "zipped. This can't be undone.", self,
        )
        text_roles.set_role(self._in_place_warning, text_roles.HELP, tone=text_roles.FAILURE)
        self._in_place_warning.setWordWrap(True)
        self._in_place_warning.setVisible(False)
        outer.addWidget(self._in_place_warning)

        self._dest_field = self._spec_widget("loose_destination")
        self._dest_field.changed.connect(self._render_readout)
        outer.addWidget(self._dest_field)

        # The foot row (datasets/core/tool_page.py): why it cannot run yet, Add to queue, the primary last.
        self._action_row = foot_row(self, "Zip folder", on_run=self.runRequested,
                                    on_queue=self.queueRequested, queue_tip="Add this run to the Job Queue instead of running it now.")
        outer.addWidget(self._action_row)
        # The page's rows in cards, as the design language's tool page has them (datasets/core/tool_page.py).
        cards(outer, ("Filenames", 2, 8))
        into_card(outer, "Folders", [self._src_field, self._dest_field])

        self._build_status_section(outer)

        (self._open_btn,) = render_actions([self._specs["loose_open"]], self._binder)
        outer.addWidget(self._open_btn, 0, Qt.AlignLeft)
        self._binder.refresh()

        # A trailing stretch outranks every 0-stretch item above it for any
        # leftover space the QScrollArea's content widget picks up filling
        # the viewport (see widgets/plate_progress.py's own Maximum policy
        # fix for why the dashboard itself no longer eats that space) — so
        # slack collects as blank page background below everything instead
        # of inflating a label, field, or the dashboard's own plate map.
        outer.addStretch(1)

    def _build_status_section(self, outer: QVBoxLayout) -> None:
        self.build_log_header(outer, "Zip output")

        self.dashboard = ImportLooseDashboard(self)
        # Hidden until the source folder scans to at least a real answer —
        # _update_status_preview() reveals it seeded with the wells the scan
        # actually found, and ImportLooseController takes over colouring it
        # once a run actually starts.
        self.dashboard.setVisible(False)
        outer.addWidget(self.dashboard)

        self.build_log_tail(outer, object_name="ImportLooseStatus", placeholder="Status will appear here.")

    # ── public API used by the controller ──────────────────────────────
    def source_path(self) -> str:
        return self._state.source

    def destination_path(self) -> str:
        return self._state.destination

    def filename_schema(self) -> str:
        return self._schema_picker.schema() or DEFAULT_SCHEMA

    def filename_sep(self) -> str:
        return self._schema_picker.separator()

    def in_place(self) -> bool:
        return self._state.in_place

    def set_source_path(self, path: str) -> None:
        self._src_field.set_path(path)

    def set_destination_path(self, path: str) -> None:
        self._dest_field.set_path(path)

    def set_in_place(self, in_place: bool) -> None:
        changed = self._state.in_place != bool(in_place)
        self._binder.write("loose.in_place", bool(in_place))
        if changed:
            self._on_in_place_toggled(self._state.in_place)

    def set_filename_schema(self, schema: str) -> None:
        self._schema_picker.setSchema(schema or DEFAULT_SCHEMA)

    def set_filename_sep(self, sep: str) -> None:
        self._schema_picker.setSeparator(sep or DEFAULT_SEP)

    def set_running(self, running: bool) -> None:
        self._run_btn.setEnabled(not running and self._can_run())
        self._queue_btn.setEnabled(not running and self._can_run())
        self._run_btn.setText("Zipping…" if running else "Zip folder")
        if running:
            # The run changes the folder; whatever scan the page holds is about
            # to describe a tree that no longer exists.
            self._forget_scan()
            self._state.dest_root = ""
            set_variant(self._run_btn, "primary")
        # Locked alongside the run (ImportLooseController._launch captures
        # source_path() once at launch and never re-reads it afterward, but
        # the field itself must not drift out from under the user mid-run
        # either — same class of bug as Subset's source/destination fields).
        # setLocked(), not setEnabled(False) — see PathField.setLocked.
        self._src_field.setLocked(running)
        self._dest_field.setLocked(running)
        self._schema_picker.setEnabled(not running)
        self._state.running = bool(running)
        self._binder.refresh()          # Group in place is locked by its spec

    def show_open_in_analyze(self, dest_root: str) -> None:
        self._state.dest_root = dest_root
        self._binder.refresh()
        if dest_root:
            # Promoted to the primary action on success, demoting Convert —
            # see ConcatenatePage.show_open_in_review for the reasoning.
            set_variant(self._open_btn, "primary")
            set_variant(self._run_btn, "default")

    def revalidate_fields(self, *, ok: bool = False) -> None:
        """Re-run the destination field's validator against current disk
        state, called once a run finishes (mirrors
        ConcatenatePage.revalidate_fields / MergePlatesPage.revalidate_fields).

        Without this, a new-destination run's own success silently disabled
        a second Convert into the same folder — the destination genuinely
        now has content, but nothing had ever re-run the validator to say
        so, so the button just went dark with no visible reason. *ok*: swap
        the validator's alarming "already has files" wording for a neutral
        note, since that's the expected result of the run that just
        succeeded, not a problem with the pick.
        """
        if self.in_place():
            return
        self._dest_field.revalidate()
        if ok and self._dest_field.message():
            self._dest_field.show_note(
                "This destination now holds the zipped dataset from "
                "that run — pick a new folder to zip again."
            )
        self._refresh_run_enabled()

    def refresh_readout(self, preview=None) -> None:
        """Describe what the current folder + schema would produce.

        *preview* lets a caller that has already scanned pass the result in;
        every input change updates this readout and the plate preview together,
        and scanning twice for one keystroke walks a whole plate's worth of
        files twice on the GUI thread.
        """
        if self._done_in_place:
            # Re-scanning here would walk a folder whose loose images are now
            # archives and report that nothing matches the schema — directly
            # above this run's own green "Grouped loose TIFs … into N zip(s)".
            # Say what is actually true of the folder instead.
            self._preview = None
            self._readout.setText(
                "This folder now holds per-well archives. Pick another folder "
                "of loose TIFs to zip.")
            self._refresh_run_enabled()
            return
        src = self.source_path()
        if not src or not Path(src).is_dir():
            self._preview = None
            self._readout.setText("Pick a folder to preview.")
            self._refresh_run_enabled()
            return
        if preview is None:
            preview = self._scan()
        self._preview = preview
        if preview.files is not self._image_files:
            self._image_files, self._image_note = preview.files, ""
            self.imagesFound.emit(preview.files)
        self._render_readout()

    def show_image_note(self, files: tuple, note: str) -> None:
        """Say *note* of the images *files*, unless the page has moved on to others."""
        if files is self._image_files and note != self._image_note:
            self._image_note = note
            self._render_readout()

    def image_notes(self) -> list[str]:
        """What would not be packed and why, and what would be and should perhaps not: images there twice, or unreadable."""
        preview = self._preview
        if preview is None:
            return []
        # Two files for one plane are refused, in a sentence of its own.
        return [note for note in (*preview.not_packed_notes(), "" if preview.problem() else preview.twice_note(),
                                  self._image_note) if note]

    def _destination_problem(self, root: Path) -> str:
        """The destination's rule: this conversion's own interrupted run is one to finish, and any other a problem."""
        found = resume.state_by_name(root, self.source_path(), self.filename_schema(), self.filename_sep())
        if found.mismatched:
            return found.hint()
        return "" if found.resumable else _is_destination(root)

    def _resume_hint(self) -> str:
        """What a run would keep of an interrupted one in the destination, or ``""``."""
        if self.in_place() or not self.destination_path() or self._state.dest_root:
            return ""
        found = resume.state_by_name(
            self.destination_path(), self.source_path(), self.filename_schema(), self.filename_sep())
        return found.hint() if found.resumable and found.wells_done else ""

    def _render_readout(self) -> None:
        """Write what the last scan found, and what is known of its images and of the destination."""
        preview = self._preview
        if preview is None:
            self._refresh_run_enabled()
            return
        lines = [preview.summary()]
        if preview.unparsed_files and (preview.matched or preview.stopped and preview.can_run()):
            # Only worth saying when some files *did* match — with nothing
            # matched the summary has already said so, and "would be left
            # alone" is reassuring phrasing for a total failure. Naming two of
            # them is the fastest way to spot a wrong separator.
            examples = ", ".join(Path(p).name for p in preview.unparsed_files[:2])
            more = "" if len(preview.unparsed_files) <= 2 else ", …"
            elsewhere = ", or are in the folder of another well," if preview.misplaced else ""
            lines.append(
                f"{len(preview.unparsed_files)} of {preview.examined} file(s) didn't match the "
                f"schema{elsewhere} and would be left alone (e.g. {examples}{more})."
            )
        if preview.problem():
            lines.append(preview.problem())
        if self._stopped_copy():
            lines.append(resume.STOPPED_COPY)
        if other := self._other_settings():
            lines.append(other)
        lines += self.image_notes()
        if self.in_place():
            # Only in the mode that acts on them. The extra scope belongs to the
            # in-place conversion — a new-destination run reads the loose files
            # and never touches a well folder — so saying it while the
            # destination mode is selected would describe something this run
            # will not do.
            note = preview.existing_folder_note()
            if note:
                lines.append(note)
        # Each clause is its own sentence; without the stop they run together
        # ("… channels: GFP 1 of 3 file(s) didn't match …").
        text = " ".join(line if line.endswith((".", "!", "?", "…")) else line + "." for line in lines)
        hint = self._resume_hint()
        self._readout.setText(f"{text}\n{hint}" if hint else text)
        self._refresh_run_enabled()

    # ── internals ────────────────────────────────────────────────────────────
    def _scan(self):
        """One walk of the source folder with the current schema + separator,
        or the previous walk's result when none of those has changed since.

        The cache is dropped (:meth:`_forget_scan`) wherever the disk can have
        moved under the page: a source pick, the Detect button, a run starting.
        """
        source = self.source_path()
        # The two modes read the same files, except in a folder an in-place run was stopped in.
        key = (source, self.filename_schema(), self.filename_sep(), self.in_place() and stopped_in_place(source))
        if key != self._scan_key or self._scan_result is None:
            self._scan_result = scan_folder(
                key[0], filename_schema=key[1], filename_sep=key[2], probe_pages=True, in_place=key[3])
            self._scan_key = key
        return self._scan_result

    def _forget_scan(self) -> None:
        self._scan_key = None
        self._scan_result = None

    def _on_readout_input_changed(self, *_args) -> None:
        # One scan feeds both the readout and the plate. They ask the same
        # question of the same folder with the same arguments, and the schema
        # and separator fields are both live per keystroke.
        src = self.source_path()
        preview = self._scan() if src and Path(src).is_dir() else None
        if not self.in_place():
            # Whether a folder holds this conversion or another depends on the source and on how its names are read.
            self._dest_field.revalidate()
        self.refresh_readout(preview)
        self._update_status_preview(preview)

    def _update_status_preview(self, preview=None) -> None:
        # Deliberately separate from refresh_readout() -- ImportLooseController
        # ._on_finished calls refresh_readout() right after a run completes
        # (to refresh the readout text/run-gate against any now-changed
        # destination state), and by then the dashboard already holds that
        # run's own final result (set_done()/set_failed(), called before
        # _on_finished). Folding this into refresh_readout() would
        # immediately overwrite that with a plain pending-coloured preview.
        # Wired instead to the specific interactive-change handlers, none of
        # which fire mid-run (every relevant field is locked for the run's
        # duration) or as part of run completion.
        src = self.source_path()
        if not src or not Path(src).is_dir():
            self.dashboard.setVisible(False)
            return
        if preview is None:
            preview = self._scan()
        if not preview.wells:
            # Nothing the current schema/separator recognises yet -- an
            # empty "Ready — 0 well(s)" plate would answer a question
            # ("what will this zip?") with "nothing", which reads the
            # same as "broken" rather than "not ready yet".
            self.dashboard.setVisible(False)
            return
        self.dashboard.reset()
        self.dashboard.set_wells(preview.wells)
        self.dashboard.set_headline(f"Ready — {len(preview.wells)} well(s) to zip.")
        self.dashboard.setVisible(True)

    def _detect_schema(self) -> None:
        """Fill the schema picker from the loose folder's own filenames.

        The same inference the Analyze pane runs when a folder is picked, which
        this page never called even though it parses the very filenames Analyze
        will go on to read. The *verdict* differs, though, and
        :func:`~datasets.import_loose.import_loose_compute.detection_for_grouping`
        owns that difference: grouping by well needs a well slot and nothing
        else, where Analyze also needs a channel.
        """
        source = self.source_path().strip()
        if not source:
            self._schema_picker.setDetection(
                "Choose a loose-TIF folder first — there are no filenames to "
                "read.", problem=True)
            return
        try:
            guess = infer_from_dir(source)
        except Exception:
            swallowed()  # a scan must never break the page
            self._schema_picker.setDetection(
                "That folder could not be read, so no layout was detected.",
                problem=True)
            return
        verdict = detection_for_grouping(guess)
        if verdict.apply:
            # Both setters emit ``changed``, and each emission is a full walk of
            # the folder on the UI thread -- the separator's, with the old
            # schema, was a scan whose answer was thrown away one line later.
            # Silence the picker while both are written and scan once.
            blocked = self._schema_picker.blockSignals(True)
            try:
                self._schema_picker.setSeparator(guess.separator)
                self._schema_picker.setSchema(guess.schema_str)
            finally:
                self._schema_picker.blockSignals(blocked)
        self._schema_picker.setDetection(verdict.message, problem=verdict.problem)
        if verdict.apply:
            # A press that applies nothing changes no input, so nothing is owed.
            self._forget_scan()
            self._on_readout_input_changed()

    def _on_source_changed(self) -> None:
        set_variant(self._run_btn, "primary")
        self._done_in_place = False        # a different folder, a fresh verdict
        self._forget_scan()                # the same path re-picked may hold new files
        self._on_readout_input_changed()

    def scanned_wells(self) -> tuple[str, ...]:
        """The wells the page's last scan found, for a run to draw while its
        own worker is still walking the folder. Empty when nothing has been
        scanned or nothing matched -- "not known", not "none to zip"."""
        preview = self._preview
        return tuple(preview.wells) if preview is not None else ()

    def confirm_counts(self) -> str:
        """The opening clause of the in-place confirmation — what this run will
        actually touch, from the scan the page already has.

        Ends with a trailing space so the caller can follow it with "directly
        in:". Falls back to a countless phrasing if nothing has been scanned,
        rather than asserting a zero it has not measured.
        """
        preview = self._preview
        if preview is not None and preview.stopped and not preview.wells:
            return "This will finish the zipping that was stopped, of the archives "
        if preview is None or not preview.wells:
            return "This will group the loose TIFs "
        return (f"This will zip {preview.matched} file(s) into "
                f"{len(preview.wells)} well archive(s) ")

    def existing_folder_note(self) -> str:
        """A sentence naming the well folders an in-place run will convert on
        top of the loose TIFs, or ``""``.

        Read by the confirmation dialog for the same reason
        :meth:`unmatched_note` is: the scope the user is consenting to delete
        within has to be stated where the consent is taken, not only in a
        readout further up the page.
        """
        preview = self._preview
        return "" if preview is None else preview.existing_folder_note()

    def unmatched_note(self) -> str:
        """A sentence naming what the run will *not* touch, or "".

        The readout says non-matching files are left alone; someone consenting
        to a delete should not have to remember that from another part of the
        page."""
        preview = self._preview
        if preview is None or not preview.unparsed_files:
            return ""
        count = len(preview.unparsed_files)
        elsewhere = ", or are in the folder of another well," if preview.misplaced else ""
        return (f"{count} file(s) that don't match the schema{elsewhere} are left "
                "where they are.")

    def mark_in_place_done(self) -> None:
        """Record that an in-place run finished here, so the page stops offering
        to do it again. The source folder now holds archives rather than loose
        images: a second run finds nothing to group, fails, and replaces the
        first run's result — including the *Open dataset in Analyze* handoff —
        with a red failure the user caused by pressing an enabled button."""
        self._done_in_place = True
        self.refresh_readout()

    def _on_in_place_toggled(self, checked: bool) -> None:
        # Disabled, not removed from the layout (UX audit P2-6) — the field
        # disappearing outright when the checkbox is toggled used to be the
        # only signal a destructive mode had just been armed; a layout jump
        # is easy to miss, especially since nothing else on the page changes
        # at the same moment. Kept visible-but-inert instead, right beside
        # an explicit inline warning that states what checking the box does.
        self._binder.refresh()          # the destination is greyed by its spec while grouping in place
        self._in_place_warning.setVisible(checked)
        # The destination's validator message goes with the field. Left behind
        # it is a red "choose an empty folder" under a greyed-out box, beside a
        # live Run button that does not use the destination at all.
        if checked:
            self._dest_field.show_note("")
        else:
            self._dest_field.revalidate()
        # The readout says different things in the two modes — only the in-place
        # conversion touches the well folders already in the source, so only it
        # states that it will. Toggling the box changed nothing about the
        # readout, so that sentence existed and was unreachable through the
        # control that decides whether it applies.
        self.refresh_readout()
        self._refresh_run_enabled()

    def _stopped_copy(self) -> bool:
        """Whether a copy is asked of a folder an in-place run was stopped in, which would leave out what it had moved."""
        return not self.in_place() and stopped_in_place(self.source_path())

    def _other_settings(self) -> str:
        """Why this in-place run would not finish the one stopped in the folder: its schema or separator was another."""
        if not self.in_place():
            return ""
        return resume.other_settings(self.source_path(), self.filename_schema(), self.filename_sep())

    def _can_run(self) -> bool:
        src = self.source_path()
        if not src or not Path(src).is_dir():
            return False
        # The same check the run itself makes, moved to where the schema is
        # typed. A schema with no "well" cannot say which archive a file belongs
        # to and one with two cannot choose, so the scan examines every file and
        # groups none — a tidy zero with no reason attached. In-place runs fail
        # harder still: they shell out to pipeline/well_plate_zipper.py, which exits 2 on
        # exactly these errors. And a schema with no "channel" produces archives
        # Analyze cannot then read, which is the only reason to build them.
        if self._schema_picker.errors():
            return False
        # The page has already scanned and knows the answer is zero. Offering a
        # run it can see will fail spends the user's click to tell them what the
        # readout above the button already says. Subset gates the same way on
        # its selected wells, Concatenate on its cross-field message.
        if self._preview is not None and not self._preview.can_run():
            return False
        # A multi-page file under a schema that names ``z`` is a stack of stacks: the readout says so, and the run
        # would refuse it.
        if self._preview is not None and self._preview.problem():
            return False
        if self.in_place():
            return not self._done_in_place and not self._other_settings()
        if self._stopped_copy():
            return False
        if self._same_folder_message():
            return False
        return bool(self.destination_path()) and self._dest_field.is_valid()

    def _same_folder_message(self) -> str:
        """Why the destination cannot be the source, or "".

        A cross-field rule, so it lives on the page rather than in the shared
        validator, which cannot see two fields at once — the same split
        Concatenate and Subset make. Writing into the source leaves the folder
        half loose images and half dataset, with the originals undeleted:
        neither what the new-destination mode promises nor what *Group in
        place* does.
        """
        src, dest = self.source_path(), self.destination_path()
        if not src or not dest:
            return ""
        try:
            same = Path(src).resolve() == Path(dest).resolve()
        except OSError:
            same = str(src) == str(dest)
        if same:
            return ("Destination must be a different folder from the source — "
                    "or tick Group in place.")
        return ""

    def _refresh_run_enabled(self) -> None:
        errors = self._schema_picker.errors()
        self._schema_err.setText("  ".join(errors))
        self._schema_err.setVisible(bool(errors))
        # A gate the user cannot see is a button that went dark for no reason.
        # The schema and destination rules each show their own message; this one
        # spans two fields, so it goes on the destination, where the fix is.
        same = self._same_folder_message()
        if same and not self.in_place():
            self._dest_field.show_warning(same)
        can_run = self._can_run()
        self._run_btn.setEnabled(can_run)
        self._queue_btn.setEnabled(can_run)
