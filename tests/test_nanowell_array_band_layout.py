"""The Nanowells band, measured: ONE row on every view — Metric, Channel, the Where controls the view draws and Along x
where it has one, ending in Data · Appearance · Detail · Share (ARCHITECTURE.md §8, *The pages*, #1375) — and nothing else on it.

The band was three rows (the user's earlier layout: central selections, narrowings, viewing controls), then two lines
at 1,500 px; the redraw the user chose in its place is one row on every view, and every other control is a section of
the inspector's Data or Display page (``sections_panel``). Geometry, so the UI lane (local only): ``test_nanowell_display_page.py`` holds
the behaviour CI runs — where each control is, and that pressing it there does what it did on the band.

Also here, because the redesign is what exposed them: ``MplToolbar.add_group``, which puts the zoom under the figure,
and the stylesheet rule that makes a greyed button look greyed — a variant rule outranks a plain ``:disabled`` one,
so every greyed button of that variant once painted exactly as an enabled one; each of the four kinds in
``ui/buttons.py`` now carries its own disabled rule.
"""

from __future__ import annotations

from tests._nanowell_layers import choose_colour

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QPoint  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from tests.test_nanowell_full_montage import montage_page  # noqa: E402,F401
from tests.test_nanowell_page_array_layers import _toggle, qc_page  # noqa: E402,F401


@pytest.fixture
def themed():
    from ui import theme

    app = QApplication.instance()
    before = app.styleSheet()
    app.setStyleSheet(theme.qss())
    yield app
    app.setStyleSheet(before)        # app-wide: left applied, it changes later tests' layout


def _band(ctx):
    widget = ctx.widgets.get("_nw_metric_cb")
    while widget is not None and type(widget).__name__ != "ControlBand":
        widget = widget.parentWidget()
    return widget


def _rows(ctx) -> list[int]:
    """The bottom of each row of the band's shown items. Items of different heights — a control with its label above
    it, a button with none — sit on their row's bottom edge (``FlowLayout.setAlignBottom``), so bottoms a few pixels
    apart are one row; a new row ends more than half an item's height lower."""
    host = _band(ctx)._scope_host
    items = [w for w in host.children() if getattr(w, "isWidgetType", lambda: False)() and w.isVisibleTo(host)
             and w.height() > 0]                 # a line break (``flow_break``) has no height and is no row
    rows: list[int] = []
    for bottom in sorted(w.geometry().bottom() for w in items):
        if not rows or bottom - rows[-1] > 16:
            rows.append(bottom)
    return rows


def _settle(qtbot, ctx, width: int) -> None:
    from review.core import inspector_service

    # The band measured here is the row above the plot. At the desk the inspector opens by default and holds the band
    # as its Data tab (``desk_data_band``), a form rather than a row, so it is closed first: the row is what the page
    # shows with the inspector closed.
    inspector_service.close(ctx)
    ctx.window.resize(width, 900)
    qtbot.wait(200)
    QApplication.processEvents()


def _place_of(ctx, name: str) -> tuple[int, int]:
    """Where the control *name* is read on the band: its line (``_row_of``), then how far along it."""
    band = _band(ctx)
    host = band._scope_host
    widget = ctx.widgets.get(name)
    while widget.parentWidget() not in (host, band):
        widget = widget.parentWidget()
    if widget.parentWidget() is band:
        # In the band's action zone (QC's *Resolve*, a band action spec): the band is one row, asserted by the caller.
        return 0, widget.x()
    return _row_of(ctx, name), widget.x()


def _row_of(ctx, name: str) -> int:
    """Which of the band's rows (``_rows``) the control *name* sits on."""
    host = _band(ctx)._scope_host
    widget = ctx.widgets.get(name)
    while widget.parentWidget() is not host:
        widget = widget.parentWidget()
    bottoms = _rows(ctx)
    return min(k for k, bottom in enumerate(bottoms) if widget.geometry().bottom() <= bottom + 16)


#: What each view's band holds, in reading order: Metric, Channel, then the Where controls it draws, then Along x where
#: the view has one (Distribution, the user's list: Metric, Channel, Timepoint, Along x). The Subset is a section of
#: the inspector's Data tab. QC and Identity draw no nanowell's value, so neither shows Metric or Channel (asked for:
#: "if it has no role on that tab, it shouldn't be displayed"); QC has no Where either, and keeps its one action,
#: *Resolve*, on the band (the user's decision in #1375).
_CENTRAL = ("_nw_metric_cb", "_nw_channel_cb")
_BAND_BY_VIEW = {
    "distribution": (*_CENTRAL, "_nw_axis_seg"),
    "trajectories": _CENTRAL,
    "position": (*_CENTRAL, "_nw_tp_cb"),
    "statistics": (*_CENTRAL, "_nw_tp_cb"),
    "array": (*_CENTRAL, "_nw_well_cb", "_nw_tp_cb"),
    "extremes": (*_CENTRAL, "_nw_well_cb", "_nw_tp_cb"),
    "identity": ("_nw_well_cb", "_nw_tp_cb"),
    "qc": ("_nw_queue_btn",),
}


@pytest.mark.parametrize("view", sorted(_BAND_BY_VIEW))
def test_every_view_is_one_row_holding_only_its_central_controls_in_reading_order(qc_page, themed, qtbot, view):
    """One row at a wide and a narrower window, in the order Metric · Channel · Where · Along x.

    The widths are one window resized, as a person resizes it, rather than a page built per width: the page is ~2 s
    to build and a band whose order depended on the widths it had been at before would be a defect too."""
    from review.features.nanowell import controller as nwc

    ctx = qc_page
    nwc.set_view(ctx, view)
    for width in (1720, 1500, 1200):
        _settle(qtbot, ctx, width)
        band = _band(ctx)
        assert band.heightForWidth(band.width()) <= band.band_height() + 1, (view, width, band.width())
        assert len(_rows(ctx)) <= 1, (view, width, _rows(ctx))
        places = [_place_of(ctx, name) for name in _BAND_BY_VIEW[view]]
        assert [p[0] for p in places] == [0] * len(places), (view, width, places)
        assert [p[1] for p in places] == sorted(p[1] for p in places), (view, width, places)


@pytest.mark.parametrize("view", sorted(_BAND_BY_VIEW))
def test_the_band_holds_no_control_of_a_view_but_its_central_ones(qc_page, themed, qtbot, view):
    """Every control a view offers is on the band or on the Display page — and the band's are exactly the central
    ones. A control put back on the band is a second row on the view that draws it."""
    from review.features.nanowell import controller as nwc
    from review.features.nanowell.sections_panel import is_offered

    ctx = qc_page
    nwc.set_view(ctx, view)
    _settle(qtbot, ctx, 1500)
    from PySide6.QtWidgets import QAbstractButton, QAbstractSpinBox, QComboBox, QLineEdit

    from widgets.segmented_control import SegmentedControl

    host = _band(ctx).scope_host
    expected = [ctx.widgets.get(name) for name in _BAND_BY_VIEW[view]]
    shown = [w for kind in (QComboBox, QAbstractButton, QAbstractSpinBox, QLineEdit, SegmentedControl)
             for w in host.findChildren(kind) if w.isVisibleTo(host)]
    extra = [f"{type(w).__name__} {getattr(w, 'text', lambda: '')()!r}" for w in shown
             if not any(w is e or e.isAncestorOf(w) for e in expected)]
    assert not extra, f"{view}: controls on the band that belong on the Display page: {extra}"
    # A command the view keeps on the band (QC's Resolve, the user's decision in #1375) is in its action zone.
    actions = [w for w in _band(ctx).actions() if w.isVisibleTo(_band(ctx))]
    assert all(any(w is e or e.isAncestorOf(w) for w in shown + actions) for e in expected), (view, shown)
    for name in _BAND_BY_VIEW[view]:
        assert is_offered(ctx, ctx.widgets.get(name)), (view, name)


def test_a_walk_stands_in_the_well_s_place_and_adds_at_most_one_line(qc_page, themed, qtbot):
    """The walk's controls stand where Well and Timepoint were, never in front of the band. They are wider than the
    two they replace (a position, Back, Skip, One per well and Stop), so a walk may add one line at 1,500 px."""
    from review.features.nanowell import _anchor_queue as aq
    from review.features.nanowell import anchor_queue_compute as aqc

    ctx = qc_page
    st = ctx.state.feature_slice("nanowell")
    _settle(qtbot, ctx, 1500)
    lines = len(_rows(ctx))
    assert lines == 1
    # A queue standing on this well, its label as wide as a long walk makes it.
    queue = aqc.AnchorQueue([aqc.QueueItem("A01", "t_a")] * 47, index=11, data_dir=str(ctx.state.dataset.data_dir))
    st.anchor_queue = queue
    ctx.widgets.get("_nw_refresh_controls")()
    ctx.widgets.get("_nw_queue_lbl").setText("12 of 47 · B04 at 24h")
    _settle(qtbot, ctx, 1500)
    assert aq.active_queue(ctx) is queue and ctx.widgets.get("_nw_queue_lbl").isVisibleTo(ctx.window)
    assert len(_rows(ctx)) <= lines + 1, _rows(ctx)
    st.anchor_queue = None


def test_no_layer_choice_moves_a_band_control(qc_page, themed, qtbot):
    """Stronger than showing or hiding: a control greyed in place can still move if a sibling resizes. The Array
    view's layers, colouring, image and positions are on the Display page now, so what they must not move is the band."""
    ctx = qc_page
    _settle(qtbot, ctx, 1500)
    names = ("_nw_metric_cb", "_nw_channel_cb", "_nw_subset_cb", "_nw_well_cb", "_nw_tp_cb", "_nw_fit_btn",
             "_nw_overlays_btn")

    from review.core import inspector_service

    def where():
        # Measured in the row: the layer pages these steps open are pages of the inspector, and at the desk the open
        # inspector holds the band as its Data tab (``desk_data_band``), so it is closed to put the band back first.
        inspector_service.close(ctx)
        QApplication.processEvents()
        return {n: ctx.widgets.get(n).mapTo(ctx.window, QPoint()) for n in names}

    before = where()
    for key in ("nanowells", "addresses", "values", "tiles", "anchor", "record"):
        _toggle(ctx, key)
        assert where() == before, key
        _toggle(ctx, key)
    for colour in ("state", "metric"):
        choose_colour(ctx, colour)
        assert where() == before, colour
    image = ctx.widgets.get("_nw_image_cb")
    for key in ("off", "tiles", "montage"):
        image.setCurrentIndex([image.itemData(i) for i in range(image.count())].index(key))
        assert where() == before, key
    positions = ctx.widgets.get("_nw_positions_seg")
    positions.setCurrentIndex(1)
    assert where() == before, "lattice"
    positions.setCurrentIndex(0)
    ctx.widgets.get("_nw_overlays_btn").click()
    assert where() == before, "overlays"


# ── what the redesign needed of the shared widgets ───────────────────────────
def test_a_toolbar_group_sits_after_the_built_in_buttons_and_hides_with_its_separator(qtbot):
    from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
    from matplotlib.figure import Figure
    from PySide6.QtWidgets import QPushButton, QWidget

    from widgets.mpl_toolbar import MplToolbar

    host = QWidget()
    canvas = FigureCanvasQTAgg(Figure())
    canvas.setParent(host)
    toolbar = MplToolbar(canvas, host)
    qtbot.addWidget(host)
    host.resize(600, 60)
    toolbar.resize(600, 30)
    host.show()
    qtbot.waitExposed(host)
    home_x, save_x = toolbar._home.x(), toolbar._save.x()
    button = QPushButton("Fit")
    group = toolbar.add_group(button)
    QApplication.processEvents()
    assert button.x() + group.x() > save_x                          # after the built-in buttons
    separators = [w for w in group.children() if getattr(w, "objectName", lambda: "")() == "MplToolbarSep"]
    assert len(separators) == 1
    group.hide()
    QApplication.processEvents()
    assert not separators[0].isVisibleTo(toolbar)
    assert (toolbar._home.x(), toolbar._save.x()) == (home_x, save_x)
    called = []
    toolbar.setHomeHandler(lambda: called.append(1))
    toolbar._home.click()
    assert called == [1]


def test_a_greyed_secondary_button_is_painted_greyed(themed, qtbot):
    from PySide6.QtWidgets import QPushButton

    from ui import theme

    on, off = QPushButton("Clear anchor"), QPushButton("Clear anchor")
    for button in (on, off):
        button.setProperty("variant", "default")
        qtbot.addWidget(button)
        button.resize(120, 30)
        button.show()
    off.setEnabled(False)
    qtbot.waitExposed(off)
    # A disabled button of any kind keeps the control fill and greys its edge and its label
    # (ui/buttons.py): read the edge off the grab, and the label's ink off the palette the sheet set.
    from PySide6.QtGui import QPalette

    edge = QPoint(0, 15)
    assert off.grab().toImage().pixelColor(edge).name() == theme.Colors.hairline.lower()
    assert on.grab().toImage().pixelColor(edge).name() == theme.Colors.button_edge.lower()
    assert off.palette().color(QPalette.ButtonText).name() == theme.Colors.text_disabled.lower()
    assert on.palette().color(QPalette.ButtonText).name() == theme.Colors.text_primary.lower()
