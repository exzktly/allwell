"""Playground tab — Qt builder.

``build_playground_tab(ctx, parent)`` assembles the single-frame correction
testbed: a zoomable canvas with its controls in a right-hand dock (frame
selectors, correction method + params, display options). The dock takes the
same fill, hairline and width as the Properties sidebar, and sits on the same
side, so every per-tab inspector in the pane reads as one kind of panel rather
than two. Per ARCHITECTURE.md §5.3 it reads
the app handle directly (no ``app =`` unwrap) and wires every signal to the
controller via ``functools.partial`` — no new ``runtime_app`` proxies.
"""

from __future__ import annotations

from review.features.image_browser.playground._lut_slider import build_lut_slider
from functools import partial

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtWidgets import (
    QBoxLayout, QComboBox, QHBoxLayout, QLabel,
    QScrollArea, QVBoxLayout, QWidget,
)

from ui import theme
from widgets.form_grid import FormGrid
from widgets.overflow_row import OverflowRow
from widgets.page_body import build_bandless_body
from widgets.separator import build_hline_separator
from widgets import touch_glyph
from pipeline.background import DEFAULT_BACKGROUND_METHOD
from pipeline.stardist import NMS_THRESH_HELP, PROB_THRESH_HELP  # noqa: F401  (the dock's help strings, reached as tab_view.*)
from review.features.image_browser.playground import controls
from review.features.image_browser.playground.controller import (
    playground_on_change, playground_repopulate_dropdowns,
    playground_segment_now,
    playground_focus_now,
    playground_nanowell_archive_dir, playground_nanowell_from_archive, playground_nanowell_from_frame,
    playground_sweep_now,
    playground_sweep_stop, settle_default_radius,
)
from review.features.image_browser.playground import zbar_view
from review.features.image_browser.playground.renderer import render_playground_display
from review.features.image_browser.playground.nanowell_view import build_nanowell_section
from ui import buttons
from ui.controls.binding import Binder
from ui.controls.build import ColumnRows, render_action_row, render_form, render_rows

# Pixel geometry for this module's controls. Named rather than written
# inline so the number is stated once and a reader can see what it sizes
# (ARCHITECTURE §8: never hardcode a pixel size at a call site).
# The narrowest the preview may get beside the dock before the two stack instead.
_CANVAS_MIN_W = 280
# How many characters a dock combo reserves, whatever its items say.
_COMBO_MIN_CHARS = 10
_QWIDGETSIZE_MAX = 16777215


class _StackWhenNarrow(QObject):
    """Puts the controls dock beside the preview, or below it when the page is narrow.

    Beside the preview the dock is a fixed-width inspector, as on every other
    page. In a page too narrow for both that leaves the preview a sliver and
    pushes the dock past the right edge, so below that width the two stack: the
    preview on top, the controls under it at the page's full width. It follows
    the page's own width rather than asking which layout the app is in, so a
    wide window and a sideways phone keep the inspector and an upright phone
    gets the column.
    """

    def __init__(self, body: QWidget, canvas: QWidget, dock: QWidget) -> None:
        super().__init__(body)
        self._body, self._canvas, self._dock = body, canvas, dock
        self._narrow: bool | None = None
        body.installEventFilter(self)
        # The controls' least width changes after the page is shown — a restyle into phone layout, a LUT row whose
        # selector takes its touch form — without the body being resized, so the dock follows its content's layout
        # requests too, or it kept the width it had and its rows ran under the edge (377 px in 363 on an iPhone Duo).
        scroll = dock.findChild(QScrollArea, "PlaygroundDockScroll")
        self._content = scroll.widget() if scroll is not None else None
        if self._content is not None:
            self._content.installEventFilter(self)

    def _dock_width(self) -> int:
        """The dock's width beside the preview: ``Metrics.dock_w``, or what its
        controls need when that is more — phone layout's touch-sized rows, at a
        phone point of 1.5 px (an iPhone Duo's screens), needed 402 px of a
        fixed 360, and the dock's horizontal axis never scrolls."""
        want = theme.Metrics.dock_w
        scroll = self._dock.findChild(QScrollArea, "PlaygroundDockScroll")
        inner = scroll.widget() if scroll is not None else None
        if inner is not None:
            margins = self._dock.layout().contentsMargins()
            # The larger of the content's own minimum and one set on it, as Qt
            # takes them (``widgets/responsive_row._effective_min_width``).
            content = max(inner.minimumSizeHint().width(), inner.minimumWidth())
            need = (content + scroll.verticalScrollBar().sizeHint().width()
                    + margins.left() + margins.right())
            want = max(want, need)
        return want

    def apply(self) -> None:
        body, dock = self._body, self._dock
        width = self._dock_width()
        narrow = body.width() < width + _CANVAS_MIN_W
        if not narrow and dock.width() != width and self._narrow is False:
            dock.setFixedWidth(width)           # the controls grew (a restyle), still beside
        if narrow == self._narrow:
            return
        self._narrow = narrow
        lay = body.layout()
        if narrow:
            lay.setDirection(QBoxLayout.TopToBottom)
            dock.setMinimumWidth(0)
            dock.setMaximumWidth(_QWIDGETSIZE_MAX)
            lay.setStretchFactor(dock, 1)
        else:
            lay.setDirection(QBoxLayout.LeftToRight)
            dock.setFixedWidth(width)
            lay.setStretchFactor(dock, 0)
        lay.setStretchFactor(self._canvas, 1)
        # The dock's hairline faces the preview: its left edge beside it, its top below it.
        dock.setProperty("stacked", narrow)
        line = theme.Metrics.hairline
        dock.layout().setContentsMargins(0 if narrow else line, line if narrow else 0, 0, 0)
        dock.style().unpolish(dock)
        dock.style().polish(dock)

    def eventFilter(self, obj, event) -> bool:  # Qt naming
        if obj is self._content:
            if event.type() == QEvent.LayoutRequest:
                self.apply()
        elif event.type() == QEvent.Resize:
            self.apply()
        return False


def _dock_combo(parent: QWidget) -> QComboBox:
    """A combo for the dock that is sized to a few characters, not to its longest item.

    A dataset whose channel or frame names are long (a nanowell run's are)
    otherwise made the combo — and so the whole dock — as wide as its longest
    entry, 650 px, with no horizontal scroll bar to reach the rest. The text
    elides when it does not fit; the popup still shows every item in full.
    """
    cb = QComboBox(parent)
    _fit_dock_combo(cb)
    return cb


def _fit_dock_combo(cb: QComboBox) -> None:
    """Size *cb* to a few characters (see :func:`_dock_combo`) — the spec-built combos of the dock too."""
    from widgets.elided_combo import elide_text

    cb.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
    cb.setMinimumContentsLength(_COMBO_MIN_CHARS)
    elide_text(cb)                 # Qt clips a combo's label; this is what makes the text elide, as promised above


def _row(parent, label_text: str, *, tooltip: str = "") -> QWidget:
    """A two-column label+widget row; returns the right-hand cell.

    *tooltip* lands on the row **and its label**, not only on what the caller
    puts in the cell — the label is the word being read and the bigger target,
    and an explanation that answers only over a narrow entry box is one most
    people never find.
    """
    row = QWidget(parent)
    rl = QHBoxLayout(row)
    rl.setContentsMargins(0, theme.Metrics.hairline, 0, theme.Metrics.hairline)
    rl.setSpacing(theme.Spacing.xs)
    lbl = QLabel(label_text, row)
    lbl.setProperty("textRole", "help")
    # A floor, not a pin: the labels line up in a column at the desk, and a
    # label whose text is wider than the column at phone layout's larger text
    # takes the width it needs. Pinned, "Overlap (NMS)" and "Pixel size (µm)"
    # were clipped by 7-9 px on an unfolded foldable's screen.
    lbl.setMinimumWidth(theme.Metrics.stepper_w)
    if tooltip:
        row.setToolTip(tooltip)
        lbl.setToolTip(tooltip)
    rl.addWidget(lbl)
    cell = QWidget(row)
    QHBoxLayout(cell).setContentsMargins(0, 0, 0, 0)
    rl.addWidget(cell, 1)
    parent.layout().addWidget(row)
    return cell


def build_playground_tab(ctx, parent: QWidget) -> None:
    # The Playground is an un-migrated dev/debug builder that still stamps its
    # widgets onto the app and drives an app-native on_change. It reaches that
    # app instance through the ``window`` handle (the QMainWindow *is* the app)
    # until it gets its own ctx migration; the generic app escape hatch is gone.
    app = ctx.window
    # No control band: every Playground control lives in the right-hand dock, and an empty band reads as a row
    # of missing controls (``widgets.page_body.build_bandless_body``). The body is a row: the canvas, then the dock.
    body = build_bandless_body(parent, inset=theme.Metrics.page_inset, horizontal=True)
    on_change = partial(playground_on_change, ctx)

    # The canvas and the Z bar under it share a column; the bar is built here so the dock's phone-only Show row can drive it.
    canvas_column = QWidget(body)
    column_layout = QVBoxLayout(canvas_column)
    column_layout.setContentsMargins(0, 0, 0, 0)
    column_layout.setSpacing(0)
    z_bar = zbar_view.create_bar(ctx, canvas_column)

    # ── The controls dock (mounted on the right, below) ──────────────────────
    # Dressed as a right-hand inspector, matching ``ExportStyleSidebar``: the
    # rail fill, a hairline down its left edge, and the shared dock width.
    #
    # The controls sit in a VERTICAL scroll area inside that dock. The panel is
    # taller than a laptop window leaves for it, and a bare layout handed less
    # than its minimum height squeezes every row at once — buttons, combos,
    # entries and wrapped notes all lose the bottom of their text, which is how
    # this tab looked on a short window. Scrolling keeps each row at its full
    # height. The horizontal axis never scrolls: the dock is a fixed width and
    # the rows are built to fit it, as in the left rail (``app_shell_view``).
    dock = QWidget(parent)
    dock.setObjectName("PlaygroundDock")
    dock.setAttribute(Qt.WA_StyledBackground, True)
    dock.setFixedWidth(theme.Metrics.dock_w)
    dock_scroll = QScrollArea(dock)
    dock_scroll.setObjectName("PlaygroundDockScroll")
    dock_scroll.setWidgetResizable(True)
    dock_scroll.setFrameShape(QScrollArea.NoFrame)
    dock_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    dock_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
    dock_outer = QVBoxLayout(dock)
    # One pixel on the left so the dock's hairline is not painted over.
    dock_outer.setContentsMargins(theme.Metrics.hairline, 0, 0, 0)
    dock_outer.setSpacing(0)
    dock_outer.addWidget(dock_scroll)
    controls_panel = QWidget()
    controls_panel.setObjectName("PropertyPanel")
    controls_panel.setAttribute(Qt.WA_StyledBackground, True)
    dock_scroll.setWidget(controls_panel)
    cl = QVBoxLayout(controls_panel)
    cl.setContentsMargins(theme.Spacing.sm, theme.Spacing.sm, theme.Spacing.sm, theme.Spacing.sm)
    cl.setSpacing(theme.Spacing.xs)

    def _section(title: str) -> None:
        lbl = QLabel(title, controls_panel)
        lbl.setProperty("textRole", "sectionHeading")
        cl.addWidget(lbl)
        cl.addWidget(build_hline_separator(controls_panel))

    # The controls written as specs (``controls.SPECS``) are rendered into the dock's sections below and kept on the
    # state by one binder; each writes the state and re-renders, as the dock's handlers always did.
    store = controls.PlaygroundStore(ctx)
    binder = ctx.widgets.register("_playground_binder", Binder(store))
    specs = {spec.id: spec for spec in controls.SPECS}
    st = ctx.state.playground
    if st.background_method == "none":
        st.background_method = DEFAULT_BACKGROUND_METHOD  # the method a run uses when none is chosen
    settle_default_radius(ctx)

    def _form(*ids: str) -> None:
        grid = FormGrid(controls_panel)
        cl.addWidget(grid)
        render_form(grid, [specs[i] for i in ids], binder, registry=ctx.widgets)

    # Frame selection
    _section("Frame")
    # The frame's well is chosen on the ever-present sidebar plate (single-well
    # on this tab — see the Playground descriptor's ``single_well_selection`` +
    # ``on_selection_changed`` hook in ``features/registry.py``). No in-tab plate:
    # the one on the left rail is the picker, so we don't duplicate it here.
    _form("channel", "timepoint", "fov")
    # *Show* in a phone's controls (the bar has no room for it there); hidden at the desk, where the bar holds it.
    zbar_view.add_dock_show(ctx, z_bar, lambda text: _row(controls_panel, text))

    # A second frame source: any image file on disk (see ``controls``).
    file_row, _ = render_action_row([specs["open_image"], specs["use_dataset"]], binder, parent=controls_panel)
    file_row.setContentsMargins(0, theme.Spacing.xs, 0, theme.Spacing.xs)
    cl.addWidget(file_row)

    # Correction method
    _section("Correction")
    # This control is the master switch for everything below it: on Raw the
    # controller returns before any correction runs, and on Flat-field only the
    # background half is skipped. It heads this section, and the controls whose
    # stage ignores them are greyed with the reason (``controls``).
    #
    # It is labelled "Correct up to", not "Stage", and carries a caption saying
    # what it governs. "Stage" names a step of the pipeline — true, but it
    # describes the value rather than the effect, and the effect (half this
    # panel does nothing) is the part a reader needs before hovering anything.
    #
    # The label sits above the control rather than beside it: the three
    # segments need ~240px and the label column ~100px, which is wider than the
    # dock leaves, so side by side the segments were squeezed into each other.
    stage_lbl = QLabel("Correct up to", controls_panel)
    stage_lbl.setProperty("textRole", "help")
    cl.addWidget(stage_lbl)
    render_rows(ColumnRows(controls_panel, cl), [specs["stage"]], binder, registry=ctx.widgets)
    stage_lbl.setToolTip(controls.STAGE_TIP)
    stage_note = QLabel("decides which controls below run — “Raw” runs none",
                        controls_panel)
    stage_note.setProperty("textRole", "help")
    stage_note.setWordWrap(True)
    cl.addWidget(stage_note)

    _form("flatfield", "background", "radius", "fft_small", "mesh_ratio", "mesh_sigma", "bgwell")

    # Answers "when do things get executed?" on the panel instead of leaving it
    # to be inferred: the two halves of this tab run on completely different
    # triggers.
    run_note = QLabel("Correction re-runs as you change these. Segmentation runs "
                      "only when you press “Segment”.", controls_panel)
    run_note.setProperty("textRole", "help")
    run_note.setWordWrap(True)
    cl.addWidget(run_note)

    # Live StarDist preview — the same segmentation a pipeline run performs,
    # against the frame on screen, so the two thresholds can be chosen by
    # looking at the result instead of by re-running a plate.
    _section("Segmentation")
    _form("seg_live", "seg_prob", "seg_nms")

    # One shared row each (``widgets.overflow_row``): on one line at any width, what does not fit in a ⋯ menu.
    seg_btn_row = OverflowRow(controls_panel)
    seg_btn_row.setContentsMargins(0, theme.Spacing.xs, 0, theme.Spacing.xs)
    seg_btn = buttons.default("Segment", seg_btn_row)
    seg_btn.setToolTip("Run StarDist on the frame currently displayed.")
    hint = QLabel("Tuned here, then run the plate: type the same two values into "
                  "Analyze → Segmentation → “Nucleus probability” and “Overlap”.",
                  controls_panel)
    hint.setProperty("textRole", "help")
    hint.setWordWrap(True)

    def _on_segment() -> None:
        binder.write("playground.seg_live", True)       # Segment runs the live preview: switch it on, then run
        playground_segment_now(ctx)
    seg_btn.clicked.connect(lambda _=False: _on_segment())
    seg_btn_row.add(seg_btn)

    # The curve beside the single answer, because the Probability field above
    # is the one number on this tab with no evidence attached to it: the
    # Analyze form's default for it is a constant, and until now the only way
    # to argue with that constant was to try values one at a time and remember
    # the counts. The button draws all of them at once. It marks where the user
    # currently is and suggests nothing -- see
    # ``review.domain.threshold_sweep`` for the measurement behind that.
    # The sweep sits on a row of its own: Segment, Threshold curve…, Focus
    # distribution… and the sweep's Stop need ~390px side by side, and the
    # dock leaves ~330px, so one row squeezed all four until their labels
    # clipped. The sweep and its Stop pair naturally, so they share this one.
    sweep_row = OverflowRow(controls_panel)
    sweep_row.setContentsMargins(0, theme.Spacing.xs, 0, theme.Spacing.xs)
    sweep_btn = buttons.default("Threshold curve…", sweep_row)
    sweep_btn.setToolTip(
        "Segment the displayed frame at a range of probability thresholds and "
        "plot how many nuclei each one finds.\n"
        "Slower than Segment — it runs the detector across the whole range — "
        "and it suggests no threshold: the curve is the answer.")
    sweep_stop_btn = buttons.default("Stop", sweep_row)
    sweep_stop_btn.setToolTip(
        "Stop after the threshold now running. What was measured so far is "
        "still plotted.")
    sweep_stop_btn.setVisible(False)

    # Button state is the controller's, through ``_set_sweep_buttons``: it is
    # the half that knows when the sweep actually ended, and it has to run on
    # the failure and no-frame paths too.
    sweep_btn.clicked.connect(lambda _=False: playground_sweep_now(ctx))
    sweep_stop_btn.clicked.connect(lambda _=False: playground_sweep_stop(ctx))
    sweep_row.add(sweep_btn)
    sweep_row.add(sweep_stop_btn)

    # The second threshold this tab helps choose, beside the first. The
    # Analyze form's "Out of focus below" box is blank by default and nothing
    # in this application can fill it -- the automatic rule was measured and
    # refused (review.domain.focus_distribution) -- so this button is where
    # the number comes from, exactly as the curve beside it is where the
    # probability threshold's number comes from.
    #
    # Not given a Stop twin: the sweep is M segmentations and runs for
    # minutes, while this is one measurement per outline over a mask that
    # already exists.
    focus_btn = buttons.default("Focus distribution…", seg_btn_row)
    focus_btn.setToolTip(
        "Measure every outline on screen and plot how sharp each cell is, "
        "with your own cut marked and a live count of what it keeps and "
        "drops.\n"
        "This is one source for the Analyze form's \u201cOut of focus "
        "below\u201d number — nothing can guess it, because it depends "
        "mostly on the microscope rather than on the plate. Clipping is what "
        "breaks that: a saturated frame reads sharper than it is.\n"
        "It suggests no threshold: the distribution is the answer.")
    focus_btn.clicked.connect(lambda _=False: playground_focus_now(ctx))
    seg_btn_row.add(focus_btn)
    app._playground_focus_btn = focus_btn
    ctx.widgets.register("_playground_sweep_btn", sweep_btn)
    ctx.widgets.register("_playground_sweep_stop_btn", sweep_stop_btn)
    # Registered so ``_set_sweep_buttons`` can grey it out for the length of a
    # sweep. Segment and the sweep reach the session's one StarDist model, and
    # nothing about either looked at the other's running flag — so a Segment
    # press during a sweep started a second thread into the same object, which
    # on the first load of a session means both threads racing to fetch the
    # weights under a cross-process lock that cannot see itself. The model is
    # serialised in ``services.frame_preview`` regardless; this is what stops
    # the user ever waiting on that.
    app._playground_segment_btn = seg_btn

    cl.addWidget(seg_btn_row)
    cl.addWidget(sweep_row)

    # The count, directly under the controls that change it — this is the number
    # the two thresholds are being tuned against, and reading it out of the
    # paragraph read-out below is not the same as seeing it. Written by
    # ``controller._count_text`` from the facts of the render that just ran, so
    # it can never describe a different picture than the one on screen.
    count = QLabel("Cells: —", controls_panel)
    count.setWordWrap(True)
    count.setToolTip(
        "How many labels the current render actually drew, and — in binary mode "
        "with a usable mask — how many of them clear the threshold.\n"
        "Reads “—” rather than 0 when there is no count to give: no mask at all, "
        "or live labels that no longer describe this frame.")
    cl.addWidget(count)
    ctx.widgets.register("_playground_count", count)

    cl.addWidget(hint)

    # Display options
    _section("Display")
    _form("lut_min", "lut_max", "lut_auto")
    # The range as two handles along the frame on screen (design tracker P3): the fields hold "auto" or a number, the
    # slider sets both at once, on release, through the store as two typed values would.
    def _apply_dragged(lo: float, hi: float) -> None:
        store.set_lut(f"{lo:g}", f"{hi:g}")
        binder.refresh()

    cl.addWidget(build_lut_slider(ctx, controls_panel, _apply_dragged))

    cmap_row = _row(controls_panel, "Colormap")
    from widgets.lut_selector import LutSelector
    cmap = LutSelector(cmap_row, lut="Greys", reversed=True, default="Greys")
    from review.core.inspector_pages import wire_lut_selector
    wire_lut_selector(ctx, cmap, key="playground/colour_map")
    cmap.lutChanged.connect(lambda *_a: on_change())
    cmap_row.layout().addWidget(cmap)
    app._playground_cmap_cb = cmap

    _form("threshold", "qc_min", "qc_max", "binary", "colors", "overlay", "side_views", "side_mode")
    side_note_host = controls_panel          # the phone's one-line note under the Side views boxes (``_side_views.build`` adds it)

    # Zoom buttons
    zoom_row = QWidget(controls_panel)
    zl = QHBoxLayout(zoom_row)
    zl.setContentsMargins(0, theme.Spacing.xs, 0, theme.Spacing.xs)
    zl.addWidget(QLabel("Zoom", zoom_row))

    def _zoom(delta: float) -> None:
        st = ctx.state.playground
        st.zoom = max(0.1, min(8.0, st.zoom * delta))
        render_playground_display(ctx)
    zout = buttons.icon_button("minus", "Zoom out", zoom_row, kind=buttons.DEFAULT)
    zout.setFixedWidth(theme.Metrics.icon_btn_w)
    zout.clicked.connect(lambda _=False: _zoom(1 / 1.25))
    zin = buttons.icon_button("plus", "Zoom in", zoom_row, kind=buttons.DEFAULT)
    zin.setFixedWidth(theme.Metrics.icon_btn_w)
    zin.clicked.connect(lambda _=False: _zoom(1.25))
    zfit = touch_glyph.mark(buttons.default("Fit", zoom_row))     # a short word: a thumb wide on a phone
    zfit.clicked.connect(lambda _=False: (setattr(ctx.state.playground, "zoom", 1.0),
                                          render_playground_display(ctx)))
    zl.addWidget(zout)
    zl.addWidget(zin)
    zl.addWidget(zfit)
    zl.addStretch(1)
    cl.addWidget(zoom_row)

    # The nanowell array search: its controls and handlers live with its window.
    _section("Nanowell array")
    build_nanowell_section(ctx, controls_panel, cl, _row, archive_dir=playground_nanowell_archive_dir,
                           from_archive=playground_nanowell_from_archive, from_frame=playground_nanowell_from_frame)

    # The read-out. Everything this tab can be ambiguous about is stated here in
    # words, because none of it is visible in the picture: which mask the
    # outlines came from and whether it even fits the frame, how many labels the
    # QC filter threw away, which of binary mode's three rules drew what is on
    # screen, and the data range (the LUT auto-scales, so a correction can move
    # the data without moving the image). Selectable so a line can be pasted
    # into a bug report.
    _section("What you're looking at")
    status = QLabel("Select a frame to begin.", controls_panel)
    status.setProperty("textRole", "help")
    status.setWordWrap(True)
    status.setTextInteractionFlags(Qt.TextSelectableByMouse)
    cl.addWidget(status)
    app._playground_status = status
    cl.addStretch(1)

    # ── The canvas, then the dock — the dock is on the right ─────────────────
    canvas = QScrollArea(canvas_column)
    canvas.setWidgetResizable(False)
    canvas.setAlignment(Qt.AlignCenter)
    label = QLabel(canvas)
    label.setAlignment(Qt.AlignCenter)
    label.setMouseTracking(True)
    label.setProperty("textRole", "help")   # the reason a frame could not be shown is written here (show_canvas_message)
    canvas.setWidget(label)
    column_layout.addWidget(canvas, 1)
    zbar_view.attach(ctx, z_bar, column_layout, canvas, label)
    from review.features.image_browser.playground import _side_views
    _side_views.build(ctx, column_layout=column_layout, scroll=canvas, parent=canvas_column, note_parent=side_note_host, note_layout=cl)
    body.layout().addWidget(canvas_column, 1)
    body.layout().addWidget(dock)
    ctx.state.image_view.add_z_view_listener(zbar_view.z_view_listener(ctx, label, playground_on_change))
    _stack = _StackWhenNarrow(body, canvas_column, dock)
    _stack.apply()
    app._playground_image_canvas = canvas
    app._playground_image_label = label

    # Auto-fit: re-blit (fit-to-viewport × zoom) whenever the canvas resizes —
    # including the first real layout pass, so the image isn't stuck tiny.
    _orig_canvas_resize = canvas.resizeEvent

    def _on_canvas_resize(ev) -> None:
        _orig_canvas_resize(ev)
        render_playground_display(ctx)
        zbar_view.place_chip(ctx)
    canvas.resizeEvent = _on_canvas_resize

    # Click-drag to pan; hover (no button) shows the pixel intensity tooltip.
    from review.features.image_browser.playground.controller import (
        playground_hover, playground_pan_move, playground_pan_press,
    )

    def _on_press(ev) -> None:
        playground_pan_press(ctx, ev)

    def _on_move(ev) -> None:
        from PySide6.QtCore import Qt as _Qt
        if ev.buttons() & _Qt.LeftButton:
            playground_pan_move(ctx, ev)
        else:
            playground_hover(ctx, ev)
    label.mousePressEvent = _on_press
    label.mouseMoveEvent = _on_move

    # Which parameter rows a method takes, and which a stage reads at all, are the specs' ``visible`` and ``disabled``
    # (``controls``); the combos are sized to a few characters like every dock combo.
    for bound in binder.controls():
        if isinstance(bound.widget, QComboBox):
            _fit_dock_combo(bound.widget)
    binder.refresh()

    playground_repopulate_dropdowns(ctx)
    # No trailing on_change() here: build_playground_tab is only ever reached
    # through image_browser.controller.on_image_browser_subtab_changed, which
    # always follows with registry._activate_playground -> playground_activate
    # -> its own on_change() call. A second call here just repeated the same
    # (expensive, uncached) correction pass back to back on every first open.
