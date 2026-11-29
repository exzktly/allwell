"""Analyze-tab per-method segmentation parameters, split from analyze/form.py.

Each segmentation routine exposes a different set of knobs, so the form shows a
one-page-per-method stack and swaps the page when the routine changes; the
StarDist detection thresholds sit below the stack because both StarDist methods
share them. ``AnalyzeSegParamsMixin`` is mixed into ``AnalyzeTabFormMixin``, so
every widget it builds lands on the ``AnalyzeTab`` instance under the same
``self._<name>`` attribute it had when this code lived in the form — the
pipeline-info restore in ``analyze/pinfo.py`` and the option collection in
``analyze.form._collect_run_options`` reach them unchanged.
"""

from __future__ import annotations

from analyze.form_controls import SEG_CHANNEL, follow_text, follow_value
from ui.controls.build import adopt

from PySide6.QtWidgets import QLabel, QSizePolicy, QVBoxLayout, QWidget

from util.channel_roles import LABELFREE_METHODS, phase_role_conflicts
from widgets.text_combo import TextCombo
from widgets.value_combo import ValueCombo
from ui import theme

#: The widths of the Segmentation channel and Cytoplasm channel fields, in pixels.
_SEG_CHANNEL_FIELD_W = 160
_CYTOPLASM_FIELD_W = 120

#: General-Cellpose models, ``(--cellpose_model value, label)``. The label says
#: which Cellpose each model needs, which the old bare list left to a tooltip:
#: the app installs Cellpose 4, and a run refuses the Cellpose 3 models by name.
CELLPOSE_MODEL_OPTIONS = (
    ("cpsam", "cpsam (Cellpose-SAM)"),
    ("cyto3", "cyto3 (needs Cellpose 3)"),
    ("cyto2", "cyto2 (needs Cellpose 3)"),
    ("cyto", "cyto (needs Cellpose 3)"),
    ("nuclei", "nuclei (needs Cellpose 3)"),
)

# The two routines that run StarDist, and therefore take its thresholds. Kept
# next to the controls that depend on it rather than imported from the pipeline:
# this is a GUI-side view of the method vocabulary, and the module must not pull
# in ``process_microscopy`` just to name two strings.
_STARDIST_METHODS = ("stardist_nuclei", "stardist_seeded_watershed_cell")
# Both take the cell diameter: general Cellpose and the label-free preset run the
# same model, and the diameter sets the scale each segments at.
_CELLPOSE_DIAMETER_METHODS = ("cellpose", "cellpose_labelfree")

#: What the Nucleus probability field starts with on a fresh form.
#:
#: The pretrained model's own threshold (~0.479) is conservative for these
#: plates, so the form ships a more sensitive starting point rather than asking
#: for it to be typed in every time. **This decides what an untouched run does**:
#: a run started without touching this field detects more nuclei — dim,
#: out-of-focus and marginal ones included — than the model's default would.
#:
#: Text, not a float, because the field is text and every rule about it (blank /
#: ``auto`` / out-of-range) is applied to text by ``parse_threshold``. Clearing
#: the field still means the model's own threshold; this is a starting value,
#: not a floor.
#:
#: The CLI's ``--stardist_prob_thresh`` deliberately keeps its own default (the
#: ``-1.0`` "use the model's" sentinel), so a script that passes no flag is
#: unaffected by this. The GUI emits the number explicitly, so a GUI run is
#: still fully described by its command line and its ``pipeline_info.json``.
DEFAULT_PROB_THRESH_TEXT = "0.2"


def _threshold_help() -> tuple[str, str]:
    """``(prob, nms)`` help text, from the pipeline's single definition.

    The Playground shows the same two strings, and two panels describing the
    same two numbers in their own words is how they drifted apart the first
    time. Imported inside the function rather than at module scope for the same
    reason the method names above are hardcoded: importing ``pipeline`` here
    would pull scipy and scikit-image into the Analyze form's import cost, and
    this runs only when the form is actually built.
    """
    from pipeline.stardist import NMS_THRESH_HELP, PROB_THRESH_HELP
    return PROB_THRESH_HELP, NMS_THRESH_HELP


class AnalyzeSegParamsMixin:
    """Builds the per-method segmentation parameter controls."""

    def _build_seg_param_stack(self, sec: QWidget) -> None:
        """The per-method parameter pages plus the shared StarDist thresholds.

        Called from ``_build_channel_tokens_section`` right after the fluorescent
        channel rows, so the parameters sit directly under the method picker that
        selects them.
        """
        # Per-method parameter panel — swapped by _refresh_segmentation_hints so
        # only the selected routine's controls are shown.
        from widgets.page_stack import CurrentPageStack
        # Sized to the current method's page alone; see CurrentPageStack.
        self._seg_param_stack = CurrentPageStack(sec)
        # A QStackedWidget's height is the max over *all* pages, so the short
        # default (StarDist, no params) would still reserve the tall Cellpose
        # page's height — a big empty gap under the channel-tokens section.
        # Collapse it to the current page by giving the hidden pages a vertical
        # size policy of Ignored, re-applied on every page switch.
        self._seg_param_stack.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        self._seg_param_stack.currentChanged.connect(
            lambda _=None: self._collapse_seg_param_stack())
        # The StarDist thresholds live outside the stack (both StarDist methods
        # take them), so their visibility rides the same page change rather than
        # needing a second hook in _refresh_segmentation_hints.
        self._seg_param_stack.currentChanged.connect(
            lambda _=None: self._sync_stardist_param_rows())
        self._seg_param_stack.currentChanged.connect(
            lambda _=None: self._sync_cellpose_diameter_row())
        sec.layout().addWidget(self._seg_param_stack)

        def _page() -> QWidget:
            p = QWidget()
            v = QVBoxLayout(p)
            v.setContentsMargins(0, 0, 0, 0)
            v.setSpacing(theme.Spacing.xs)
            return p

        # StarDist (nuclei): no extra parameters beyond the shared thresholds.
        self._seg_param_stack.addPage("stardist_nuclei", _page())

        # StarDist + watershed: cytoplasm token + min nucleus area.
        ws = _page()
        cyto_cell = self._row(ws, "Cytoplasm channel")
        self._cytoplasm_edit = TextCombo(cyto_cell)
        self._cytoplasm_edit.setFixedWidth(_CYTOPLASM_FIELD_W)
        follow_text(self, "cytoplasm_token", self._cytoplasm_edit)
        self._cytoplasm_edit.setToolTip("The cytoplasm stain as it appears in the filenames: type it, or pick one of the "
                                        "channels listed above.")
        cyto_cell.layout().addWidget(self._cytoplasm_edit)
        cyto_cell.layout().addStretch(1)
        self._cytoplasm_edit.textChanged.connect(lambda _: self._refresh_segmentation_hints())
        area_cell = self._row(ws, "Min nucleus area")
        self._min_nucleus_area_edit = self._entry(area_cell, "50", width=60)
        follow_text(self, "min_nucleus_area", self._min_nucleus_area_edit)
        _px = QLabel("pixels", area_cell)
        _px.setProperty("textRole", "help")
        area_cell.layout().addWidget(_px)
        area_cell.layout().addStretch(1)
        self._min_nucleus_area_edit.textChanged.connect(lambda _: self._refresh_segmentation_hints())
        self._seg_param_stack.addPage("stardist_seeded_watershed_cell", ws)

        # Cellpose (general): model and an optional second (nucleus) channel for
        # cyto models. Segments the Segmentation channel above (fluorescent or
        # brightfield). The diameter and the two thresholds are rows shared with
        # the label-free preset, built below the stack.
        cp = _page()
        m_cell = self._row(cp, "Model")
        self._cellpose_model_cb = ValueCombo(CELLPOSE_MODEL_OPTIONS, cp)
        self._cellpose_model_cb.setFixedWidth(self._SEG_METHOD_CB_W)
        self._form_state.cellpose_model = self._cellpose_model_cb.value()
        follow_value(self, "cellpose_model", self._cellpose_model_cb)
        self._cellpose_model_cb.setToolTip(
            "cpsam: Cellpose-SAM, Cellpose 4's model, which the app installs. cyto3, cyto2, cyto and nuclei are "
            "Cellpose 3's and run only where Cellpose 3 is installed; on Cellpose 4 a run refuses them by name.")
        m_cell.layout().addWidget(self._cellpose_model_cb)
        m_cell.layout().addStretch(1)
        n_cell = self._row(cp, "Nucleus channel (optional)")
        self._cellpose_nuclei_channel_edit = self._entry(n_cell, "", width=80)
        follow_text(self, "cellpose_nuclei_channel", self._cellpose_nuclei_channel_edit)
        n_cell.layout().addStretch(1)
        self._seg_param_stack.addPage("cellpose", cp)

        # Label-free (Cellpose preset on the Phase channel). Its parameters — the
        # diameter and the flow / cell-prob thresholds — are the shared rows
        # below the stack.
        lf = _page()
        lf_lbl = QLabel("Segments the channel marked 'Phase' above with Cellpose-SAM (cpsam), which reads "
                        "brightfield and phase contrast.", lf)
        lf_lbl.setProperty("textRole", "help")
        lf_lbl.setWordWrap(True)
        lf.layout().addWidget(lf_lbl)
        self._labelfree_note = lf_lbl
        # Nanowell mode's cell count, which is its own Cellpose call (``pipeline.nanowell_run``) with its own model,
        # input and cell size, and reads none of this section's other settings. Its rows are built here by the
        # Nanowells section (``nanowell_section._build_nanowell_count_rows``) and shown only in nanowell mode, so the
        # settings that decide how cells are segmented sit with the rest of segmentation.
        self._nanowell_count_box = QWidget(lf)
        box = QVBoxLayout(self._nanowell_count_box)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(theme.Spacing.xs)
        lf.layout().addWidget(self._nanowell_count_box)
        self._nanowell_count_box.hide()
        self._seg_param_stack.addPage("cellpose_labelfree", lf)

        # Classical (Otsu + watershed): no extra parameters.
        self._seg_param_stack.addPage("classical_threshold", _page())

        self._build_cellpose_diameter_row(sec)
        self._build_stardist_threshold_rows(sec)
        self._watch_labelfree_handover()

    # ── the segmentation channel across a switch to label-free ───────────────

    def _watch_labelfree_handover(self) -> None:
        """Keep the segmentation channel in the run when the method becomes label-free.

        A label-free run segments the channel marked Phase, and the pipeline puts that channel in the
        segmentation slot (``pipeline.cli_args.apply_labelfree_preset``), overwriting whatever the
        "Segmentation channel" field held. That field is hidden for label-free, and a folder scan never lists
        the segmentation channel among the fluorescent channels as well, so a channel that was only there —
        EGFP, on a plate whose scan made it the segmentation channel and put Bright in the list — vanished
        from the screen *and* from the run: never segmented, never measured, with nothing saying so.

        So switching to label-free moves that channel into the fluorescent-channel rows
        (:meth:`_hand_segmentation_channel_to_rows`), and switching back takes the row away again
        (:meth:`_take_segmentation_channel_back`); the hidden field keeps its value throughout. Only a channel
        that is real moves: one a folder scan or a loaded run put there, or one the user typed
        (``_seg_channel_known``). The field's starting text is a default, not a channel this input is known to
        carry, and listing it would ask the run for images that may not exist.
        """
        self._last_seg_method = self._seg_method()
        self._seg_method_cb.currentIndexChanged.connect(lambda _i: self._on_seg_method_switched())
        self._nuclear_token_edit.textEdited.connect(lambda _t: setattr(self, "_seg_channel_known", True))

    def _on_seg_method_switched(self) -> None:
        old, new = getattr(self, "_last_seg_method", ""), self._seg_method()
        self._last_seg_method = new
        if getattr(self, "_seg_handover_paused", False):
            return
        if new in LABELFREE_METHODS and old not in LABELFREE_METHODS:
            self._hand_segmentation_channel_to_rows()
        elif old in LABELFREE_METHODS and new not in LABELFREE_METHODS:
            self._take_segmentation_channel_back()

    def _hand_segmentation_channel_to_rows(self) -> None:
        """List the segmentation channel among the fluorescent channels, if it is real and not there yet."""
        token = self._form_state.nuclear_token.strip()
        if not token or not getattr(self, "_seg_channel_known", False):
            return
        if token.lower() in {t.lower() for t in self._fluor_tokens_list()}:
            return
        first = self._fluor_rows[0][0] if self._fluor_rows else None
        if first is not None and len(self._fluor_rows) == 1 and not self._form_state.channels[0].name.strip():
            first.setText(token)
        else:
            self._fluor_add_row(token)
        self._labelfree_moved_token = token

    def _take_segmentation_channel_back(self) -> None:
        """Remove the row :meth:`_hand_segmentation_channel_to_rows` added, unless the user has marked it since."""
        token = getattr(self, "_labelfree_moved_token", "")
        self._labelfree_moved_token = ""
        if not token or len(self._fluor_rows) <= 1:
            return
        for (edit, _smfish, _phase, remove_btn), chan in zip(self._fluor_rows, self._form_state.channels):
            if chan.name.strip() == token and not chan.smfish and not chan.phase:
                self._fluor_remove_row(edit.parentWidget(), remove_btn)
                return

    def _restore_seg_method(self, method) -> None:
        """Set the method a scan, a saved run or a queued job states, without a label-free handover.

        The restore replaces the channels right after setting the method, so a handover here would move the
        *previous* dataset's segmentation channel into rows that are about to be overwritten;
        :meth:`_settle_labelfree_handover` runs once the new channels are in.
        """
        idx = self._seg_method_cb.findData(method) if method else -1
        if idx < 0:
            return
        self._seg_handover_paused = True
        try:
            self._seg_method_cb.setCurrentIndex(idx)
        finally:
            self._seg_handover_paused = False

    def _note_seg_channel(self, token) -> None:
        """A segmentation channel a scan or a run named is real, not the field's starting default."""
        if token:
            self._seg_channel_known = True

    def _settle_labelfree_handover(self, *, hand_over: bool = False) -> None:
        """After the channels were rewritten: start the handover afresh from them.

        A row moved for the previous dataset means nothing for this one. With *hand_over* — a folder scan, which
        names the segmentation channel and leaves it out of the fluorescent list — an input scanned while the
        method is already label-free has that channel listed now, since no switch will come to do it. A queued
        job or a saved run being loaded passes no *hand_over*: the channels it records are the ones that run
        used, and the edit-a-job round trip must reproduce them exactly (``tests/test_analyze_job_edit.py``).
        """
        self._labelfree_moved_token = ""
        self._last_seg_method = self._seg_method()
        if hand_over and self._last_seg_method in LABELFREE_METHODS:
            self._hand_segmentation_channel_to_rows()

    def _build_cellpose_diameter_row(self, sec: QWidget) -> None:
        """The cell diameter, shared by both Cellpose methods.

        It lives outside the stack, like the StarDist thresholds, because the
        label-free preset needs it as much as general Cellpose does, and the
        label-free page had no way to set it at all.

        What it does is Cellpose's (``CellposeModel.eval``, 3.1): a diameter *d*
        resizes every image by ``diam_mean / d`` before segmenting, where
        ``diam_mean`` is the cell size the model was trained at (30 px for the
        cyto models, which is the ``model diam_mean`` line Cellpose logs). The
        time per field therefore scales with ``(30 / d)²`` — 15 px is about four
        times slower, 60 px about four times faster. At 0 nothing is resized and
        nothing is estimated: this path builds ``CellposeModel``, which has no
        size model, so the image is segmented as if its cells were 30 px.
        """
        tip = ("Typical cell diameter in pixels. Cellpose resizes each image so "
               "cells this size become the 30 px its model was trained on, so "
               "smaller values are slower (15 px: about 4x) and larger ones "
               "faster. 0 skips the resize and segments as if cells were 30 px.")
        d_cell = self._row(sec, "Cell diameter", tooltip=tip)
        self._cellpose_diameter_edit = self._entry(d_cell, "0", width=70)
        follow_text(self, "cellpose_diameter", self._cellpose_diameter_edit)
        self._cellpose_diameter_edit.setToolTip(tip)
        self._field_note(d_cell, "px · 0 = 30")
        d_cell.layout().addStretch(1)
        # _row() returns the right-hand cell; the label is in its parent, so the
        # parent row is what gets hidden.
        self._cellpose_diameter_row = d_cell.parentWidget()
        self._build_cellpose_threshold_rows(sec)
        self._sync_cellpose_diameter_row()

    def _build_cellpose_threshold_rows(self, sec: QWidget) -> None:
        """Cellpose's flow and cell-probability thresholds, shared by both Cellpose methods like the diameter.

        The label-free preset runs the same ``model.eval`` call, so it reads both thresholds as much as general
        Cellpose does; while they sat on the general page only, a brightfield run had no way to lower the
        cell-probability cut, which is what recovers large, faint cells (dendritic cells beside T cells) that the
        model scores just under 0 and so leaves out entirely.
        """
        flow_tip = ("How far a mask's shape may disagree with the flows Cellpose predicted before the mask is "
                    "thrown away. Higher keeps more, and more irregular, cells. Cellpose's default is 0.4.")
        f_cell = self._row(sec, "Flow threshold", tooltip=flow_tip)
        self._cellpose_flow_thr_edit = self._entry(f_cell, "0.4", width=70)
        follow_text(self, "cellpose_flow_threshold", self._cellpose_flow_thr_edit)
        self._cellpose_flow_thr_edit.setToolTip(flow_tip)
        f_cell.layout().addStretch(1)
        prob_tip = ("The cell-probability floor for calling a pixel part of a cell. Lower (-1, -2) finds faint or "
                    "low-contrast cells the default misses, at the risk of more background objects. Cellpose's "
                    "default is 0.")
        c_cell = self._row(sec, "Cell-prob threshold", tooltip=prob_tip)
        self._cellpose_cellprob_thr_edit = self._entry(c_cell, "0.0", width=70)
        follow_text(self, "cellpose_cellprob_threshold", self._cellpose_cellprob_thr_edit)
        self._cellpose_cellprob_thr_edit.setToolTip(prob_tip)
        c_cell.layout().addStretch(1)
        # As with the diameter, the label sits in the parent of the cell _row() returns.
        self._cellpose_threshold_rows = (f_cell.parentWidget(), c_cell.parentWidget())

    def _sync_cellpose_diameter_row(self) -> None:
        """Show the diameter and the two thresholds only for the methods that run Cellpose — and not in nanowell
        mode, whose count takes its cell size in micrometres and its two thresholds from its own rows
        (``nanowell_cell_diameter_um``, ``nanowell_flow_threshold``, ``nanowell_cellprob_threshold``) and reads none
        of these."""
        nanowell = getattr(self, "_nanowell_cb", None)
        shown = (self._seg_method() in _CELLPOSE_DIAMETER_METHODS
                 and not (nanowell is not None and nanowell.isChecked()))
        rows = (getattr(self, "_cellpose_diameter_row", None), *getattr(self, "_cellpose_threshold_rows", ()))
        for row in rows:
            if row is not None:
                row.setVisible(shown)

    def _build_stardist_threshold_rows(self, sec: QWidget) -> None:
        """The two StarDist detection thresholds, shared by both StarDist pages.

        Blank means "use the threshold baked into the pretrained weights", which
        is what the pipeline does with its negative sentinel.

        The two fields start differently, and the asymmetry is deliberate.
        Overlap starts blank, so an untouched form runs the model's own NMS.
        Probability starts at :data:`DEFAULT_PROB_THRESH_TEXT` — the model's own
        value is conservative for these plates — so an untouched form runs a
        **more sensitive detection** than the pretrained default. Clearing the
        field returns to the model's.
        """
        prob_help, nms_help = _threshold_help()
        # The help goes on the row too, so hovering the words "Nucleus
        # probability" answers — not only hovering the narrow entry box.
        prob_cell = self._row(sec, "Nucleus probability", tooltip=prob_help)
        self._stardist_prob_thresh_edit = self._entry(
            prob_cell, DEFAULT_PROB_THRESH_TEXT, width=70)
        self._stardist_prob_thresh_edit.setPlaceholderText("auto")
        follow_text(self, "stardist_prob_thresh", self._stardist_prob_thresh_edit)
        self._stardist_prob_thresh_edit.setToolTip(prob_help)
        prob_cell.layout().addWidget(self._info_icon(prob_cell, prob_help))
        prob_cell.layout().addStretch(1)

        nms_cell = self._row(sec, "Overlap (NMS)", tooltip=nms_help)
        self._stardist_nms_thresh_edit = self._entry(nms_cell, "", width=70)
        self._stardist_nms_thresh_edit.setPlaceholderText("auto")
        follow_text(self, "stardist_nms_thresh", self._stardist_nms_thresh_edit)
        self._stardist_nms_thresh_edit.setToolTip(nms_help)
        nms_cell.layout().addWidget(self._info_icon(nms_cell, nms_help))
        nms_cell.layout().addStretch(1)

        hint = QLabel(f"Probability starts at {DEFAULT_PROB_THRESH_TEXT}, more "
                      "sensitive than the pretrained model; blank = the model's "
                      "own threshold. Lower finds more (dimmer) nuclei; higher "
                      "overlap keeps more touching nuclei apart. Tune against a "
                      "real frame in Review → Image Browser → Playground.", sec)
        hint.setProperty("textRole", "help")
        hint.setWordWrap(True)
        sec.layout().addWidget(hint)

        # _row() returns the right-hand cell; the label lives in its parent, so
        # visibility is toggled on the parent rows (the same trap the QC section
        # documents — hiding only the cell strands the label).
        self._stardist_param_rows = (prob_cell.parentWidget(),
                                     nms_cell.parentWidget(), hint)
        self._sync_stardist_param_rows()

    def _sync_stardist_param_rows(self) -> None:
        """Show the StarDist thresholds only for the routines that use them."""
        rows = getattr(self, "_stardist_param_rows", None)
        if not rows:
            return
        on = self._seg_method() in _STARDIST_METHODS
        for w in rows:
            w.setVisible(on)

    # ── hints + validation for the selected routine ──────────────────────────

    def _segmentation_validation_errors(self, *, channels: bool = True,
                                        phase: bool | None = None) -> list[str]:
        """What stops the selected routine running, as user-facing sentences.

        *channels* False skips every check that compares the form's channel
        tokens with each other — the segmentation channel, the Phase mark —
        because the channel list is settled when the run starts, and
        ``services.run_detect.channel_option_errors`` asks the same questions
        of the list it settles on. What detection cannot supply (a cytoplasm
        token for watershed, a positive minimum area) is still required here.

        *phase* (default: *channels*) is whether the label-free method's
        Phase mark is required on the form. Only full run-time detection can
        supply one; adding the input's channels to the listed ones adds them
        as quantified only, so with that option alone the mark is still the
        form's to set, and a run without it would fail on the pipeline's
        ``--phase_token`` check after launching.
        """
        if phase is None:
            phase = channels
        errors: list[str] = []
        method = self._seg_method()
        if method == "stardist_seeded_watershed_cell":
            cyto = self._form_state.cytoplasm_token.strip()
            nuc = self._form_state.nuclear_token.strip()
            if not cyto:
                errors.append("Watershed mode requires a cytoplasm channel.")
            if channels and cyto and cyto == nuc:
                errors.append("The cytoplasm channel must differ from the segmentation channel.")
            try:
                area = int(self._form_state.min_nucleus_area.strip())
                if area <= 0:
                    errors.append("Minimum nucleus area must be a positive integer.")
            except ValueError:
                errors.append("Minimum nucleus area must be a positive integer.")
        elif method == "cellpose_labelfree" and phase:
            if not self._phase_token():
                errors.append(
                    "Label-free segmentation requires exactly one channel marked "
                    "'Phase' (the brightfield image to segment).")
        if channels:
            errors.extend(self._phase_collision_errors(method))
        return errors

    def _phase_collision_errors(self, method: str) -> list[str]:
        """Reject a Phase channel that is also a segmentation input.

        The rule itself lives in :func:`util.channel_roles.phase_role_conflicts`,
        shared with ``process_microscopy``'s argument validation — the CLI and
        remote runs never pass through this form.
        """
        phase = self._phase_token()
        slots = phase_role_conflicts(
            method, phase_token=phase,
            nuclear_token=self._form_state.nuclear_token,
            cytoplasm_token=self._form_state.cytoplasm_token,
        )
        label = {"nuclear": "segmentation channel", "cytoplasm": "cytoplasm channel"}
        return [
            f"Channel '{phase}' is marked 'Phase' and is also the {label[slot]}. "
            "Phase/brightfield images skip background correction, so this routine "
            "would segment an uncorrected image — pick a different "
            f"{label[slot]}, or switch to the Label-free method."
            for slot in slots
        ]

    def _collapse_seg_param_stack(self) -> None:
        """Size the per-method parameter stack to its *current* page only.

        A ``QStackedWidget`` reports the max sizeHint over all pages, so without
        this the empty StarDist page reserves the tall Cellpose page's height
        (the gap the user saw under channel tokens). Giving every non-current
        page a vertically-Ignored policy drops it from the size hint — but not
        from the stacked layout's height-for-width, which still took the
        maximum over every page, so a page holding a wrapped label (watershed,
        label-free) kept the gap. The stack is a ``CurrentPageStack`` for that
        reason, which answers every size question from the current page; the
        policies here remain so a plain stack would still be sized sensibly.
        """
        stack = getattr(self, "_seg_param_stack", None)
        if stack is None:
            return
        cur = stack.currentIndex()
        for i in range(stack.count()):
            page = stack.widget(i)
            pol = page.sizePolicy()
            pol.setVerticalPolicy(
                QSizePolicy.Preferred if i == cur else QSizePolicy.Ignored)
            page.setSizePolicy(pol)
        stack.adjustSize()
        stack.updateGeometry()

    def _build_segmentation_channel_field(self, row, section) -> None:
        """The Segmentation channel field in *row*, with the line under it that says what the text is.

        A dropdown of the channels listed above that is also a text field: the segmentation channel is usually a
        separate one (a nuclear stain no row lists), so any name can be typed, and a listed channel can be picked."""
        self._nuclear_token_edit = TextCombo(row)
        self._nuclear_token_edit.setText("NIR")
        # The state follows the field on every change, typed or set, before anything reacts to it.
        adopt(SEG_CHANNEL, self._nuclear_token_edit, self._form_binder)    # a spec: the state follows every change
        self._nuclear_token_edit.setFixedWidth(_SEG_CHANNEL_FIELD_W)
        row.layout().addWidget(self._nuclear_token_edit)
        # What the typed name is, as a notice (``widgets.notice``): a caution in the attention severity when the
        # name is not a listed channel, plain information when it is.
        from widgets.notice import Notice
        self._seg_channel_note = Notice(parent=section)
        self._seg_channel_note.hide()
        section.layout().addWidget(self._seg_channel_note)
        self._nuclear_token_edit.textChanged.connect(lambda _: self._refresh_seg_channel_options())

    def _refresh_seg_channel_options(self, phase_locked: bool | None = None) -> None:
        """Offer the channels listed above in the segmentation and cytoplasm fields, and say whether the one typed is
        among them. Without that the field read as asking for a new name or for one already entered, and nothing said
        which: a name no row lists is a separate channel, the one the cells are found in."""
        edit = getattr(self, "_nuclear_token_edit", None)
        note = getattr(self, "_seg_channel_note", None)
        if edit is None or note is None or not hasattr(self, "_fluor_rows"):
            return
        listed = self._fluor_tokens_list()
        for field in (edit, getattr(self, "_cytoplasm_edit", None)):
            if field is not None:
                field.set_options(listed)
        if phase_locked is None:
            phase_locked = self._seg_method() == "cellpose_labelfree" if hasattr(self, "_seg_method_cb") else False
        token = self._form_state.nuclear_token.strip()
        if not token or phase_locked:
            note.setVisible(False)
            return
        if token.lower() in {t.lower() for t in listed}:
            note.setSeverity("information")
            note.setMessage(f"{token} is also one of the channels listed above.")
        else:
            note.setSeverity("attention")
            note.setMessage(f"{token} is not one of the channels listed above.",
                            "It is a separate channel, the one the cells are found in. Pick a listed channel from "
                            "the dropdown to segment that one instead.")
        note.setVisible(True)

    def _refresh_segmentation_hints(self) -> None:
        # The hint label is built under the picker, before the method pages it
        # validates against; the section's own last call is the first that runs.
        if not hasattr(self, "_segmentation_hint_lbl") or not hasattr(self, "_cytoplasm_edit"):
            return
        method = self._seg_method()
        # Show only the selected routine's parameter page.
        if hasattr(self, "_seg_param_stack"):
            self._seg_param_stack.setCurrentByName(method)
            self._collapse_seg_param_stack()
        # The Label-free preset segments the Phase channel — the explicit
        # Segmentation-channel field doesn't apply there (it's taken at runtime).
        phase_locked = method == "cellpose_labelfree"
        self._refresh_seg_channel_options(phase_locked)
        if hasattr(self, "_nuclear_row_widget"):
            # ``_row`` returns the right-hand cell; the words "Segmentation channel" are in its parent, so the parent
            # row is what is hidden. Hiding the cell alone left that label standing under the method selector with
            # no field beside it.
            cell = self._nuclear_row_widget
            row = cell.parentWidget()
            (row if row is not None and row.objectName() == "AnalyzeFormRow" else cell).setVisible(not phase_locked)
        errors = self._segmentation_validation_errors(
            channels=not self._channels_settled_at_run(), phase=not self._auto_detect_on())
        if errors:
            self._set_status(self._segmentation_hint_lbl, "  ".join(errors), error=True)
            return
        nanowell = getattr(self, "_nanowell_cb", None)
        if nanowell is not None and nanowell.isChecked():
            # The method selector is hidden in nanowell mode, so a hint on when to pick it is a hint about
            # nothing on screen. What still matters — no channel marked Phase — is an error, shown above.
            self._set_status(self._segmentation_hint_lbl, "")
            return
        # Each hint leads with *when to use this* so a first-time user can pick.
        hint = {
            "stardist_nuclei": "Best default for a nuclear stain (DAPI/Hoechst/NIR): StarDist segments the 'Segmentation channel' above into nuclei.",
            "stardist_seeded_watershed_cell": "Use for whole-cell (cytoplasm) measurements: StarDist seeds + a cytoplasm mask; also quantifies the cytoplasm channel.",
            "cellpose": "Use for non-nuclear or tricky morphologies: Cellpose on the 'Segmentation channel' above (fluorescent or brightfield).",
            "cellpose_labelfree": "Use when there's no stain at all: Cellpose-SAM (cpsam) on the channel marked 'Phase' — label-free. Set the cell diameter when your cells are far from 30 px.",
            "classical_threshold": "Fast model-free fallback for clean, separated objects: Otsu threshold + watershed on the 'Segmentation channel' above.",
        }.get(method, "")
        self._set_status(self._segmentation_hint_lbl, hint)

    def _restore_stardist_thresholds(self, d: dict) -> None:
        """Put a prior run's recorded thresholds back into the two fields.

        The sidecar records the pipeline's negative sentinel for "the model's own
        default", which this form spells as an empty field. Writing ``-1.0`` into
        the box would read as a real threshold — and would be one the next run
        then had to reject — so the sentinel is translated back to blank.
        """
        for attr, key in (("_stardist_prob_thresh_edit", "stardist_prob_thresh"),
                          ("_stardist_nms_thresh_edit", "stardist_nms_thresh")):
            widget = getattr(self, attr, None)
            if widget is None or key not in d:
                continue
            try:
                value = float(d[key])
            except (TypeError, ValueError):
                continue
            widget.setText("" if value < 0 else f"{value:g}")

    def _stardist_threshold_values(self) -> tuple[str, str]:
        """The two threshold fields as raw text (blank = model default).

        Returned as text rather than floats so ``build_pipeline_args`` applies
        the one blank/auto/out-of-range rule for every caller, instead of this
        form inventing a second one.
        """
        return (self._form_state.stardist_prob_thresh.strip(), self._form_state.stardist_nms_thresh.strip())
