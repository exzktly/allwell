"""Run the QML spike's measurements (CONTROL_SPEC_TRACKER.md §5, row Q1) and print them.

    QT_QPA_PLATFORM=offscreen python _Docs/design/qml_spike/measure.py [--only NAME ...]

Builds the Distribution page (Review) in the tests' minimal shell with the mini dataset, and the Subset tool
(Datasets) on its own, each with its controls also rendered by ``SpecPanel.qml`` in a ``QQuickWidget`` beside the
widget renderer, both on the page's one binder. Each measurement prints one line: a name, the number(s), and what
they were measured against. Nothing is asserted: the spike reports, the user decides.
"""

from __future__ import annotations

import argparse
import gc
import os
import resource
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
sys.path[:0] = [str(REPO), str(HERE)]
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QUICK_BACKEND", "software")
os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "Basic")

from PySide6.QtCore import Qt, QUrl  # noqa: E402
from PySide6.QtQuickWidgets import QQuickWidget  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

RESULTS: list[tuple[str, str]] = []


def report(name: str, text: str) -> None:
    RESULTS.append((name, text))
    print(f"{name:34s} {text}", flush=True)


def rss_mb() -> float:
    with open("/proc/self/status") as f:
        for line in f:
            if line.startswith("VmRSS:"):
                return int(line.split()[1]) / 1024
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024


def settle(n: int = 5) -> None:
    for _ in range(n):
        QApplication.processEvents()


def render(view) -> None:
    """One frame of the QML scene: a QML layout re-lays itself out on the polish before a frame, not on an event."""
    view.grabFramebuffer()
    settle()


class _Bot:
    """Enough of pytest-qt's ``qtbot`` for ``tests._minimal_shell``: it keeps the widgets alive."""

    def __init__(self) -> None:
        self.kept = []

    def addWidget(self, w) -> None:       # noqa: N802 (Qt naming)
        self.kept.append(w)

    def waitExposed(self, w, timeout: int = 1000):  # noqa: N802
        """pytest-qt's context manager: the body shows the window, then the events are let through."""
        import contextlib

        @contextlib.contextmanager
        def _cm():
            yield
            settle(10)
        return _cm()


def quick_panel(specs, binder, parent=None):
    """A ``QQuickWidget`` showing *specs* on *binder* through ``SpecPanel.qml``. Returns ``(widget, bridge)``."""
    from bridge import SpecBridge, tokens

    view = QQuickWidget(parent)
    view.setResizeMode(QQuickWidget.SizeRootObjectToView)
    bridge = SpecBridge(specs, binder, view)
    ctxt = view.rootContext()
    ctxt.setContextProperty("bridge", bridge)
    ctxt.setContextProperty("tokens", tokens())
    view.setSource(QUrl.fromLocalFile(str(HERE / "SpecPanel.qml")))
    errors = [e.toString() for e in view.errors()]
    if errors:
        raise RuntimeError("SpecPanel.qml failed to load:\n" + "\n".join(errors))
    return view, bridge


def qml_item(view, name: str):
    """The item named *name*, found through the visual tree (a Repeater's delegates are not QObject children)."""
    stack = [view.rootObject()]
    while stack:
        item = stack.pop()
        if item.objectName() == name:
            return item
        stack.extend(item.childItems())
    return None


# ── the two pages ────────────────────────────────────────────────────────────

def distribution_page(with_qml: bool = True):
    """``(ctx, window, view, bridge)``: Distribution built by its real builder on the mini dataset, the QML panel added
    to the page's splitter beside the canvas, on the page's binder (``_distribution_binder``)."""
    from review.features.distribution.controls import SPECS
    from tests._minimal_shell import build_page
    from tests.fixtures.mini_dataset import build_mini_dataset

    data = build_mini_dataset(Path(tempfile.mkdtemp(prefix="qml_spike_")) / "mini_dataset")
    ctx, window, _frame, _bands = build_page(_Bot(), "Distribution", data)
    binder = ctx.widgets.get("_distribution_binder")
    window.resize(1600, 900)
    if not with_qml:
        window.show()
        settle(10)
        return ctx, window, None, None
    view, bridge = quick_panel(SPECS, binder)
    window._h_pane.addWidget(view)
    window.show()
    settle(10)
    return ctx, window, view, bridge


def subset_page():
    """``(tab, view, bridge)``: the Subset tool built by its real view, the QML panel beside it on its binder."""
    from datasets.subset import controls as sc
    from datasets.subset.view import SubsetPage as SubsetTab
    from PySide6.QtWidgets import QHBoxLayout

    host = QWidget()
    lay = QHBoxLayout(host)
    tab = SubsetTab(host) if _takes_parent(SubsetTab) else SubsetTab()
    lay.addWidget(tab)
    specs = [s for s in vars(sc).values() if type(s).__name__ == "ControlSpec"]
    view, bridge = quick_panel(specs, tab._binder)
    lay.addWidget(view)
    host.resize(1400, 700)
    host.show()
    settle(10)
    return host, tab, view, bridge


def _takes_parent(cls) -> bool:
    import inspect

    try:
        return "parent" in inspect.signature(cls).parameters
    except (TypeError, ValueError):
        return False


MEASUREMENTS = {}


def measurement(fn):
    MEASUREMENTS[fn.__name__] = fn
    return fn


@measurement
def renders(app):
    _ctx, _w, view, bridge = distribution_page()
    root = view.rootObject()
    rows = [e["id"] for e in bridge.model]
    report("renders.distribution", f"{len(rows)} specs, root {root.width():.0f}x{root.height():.0f} px, "
                                   f"kinds {sorted({e['kind'] for e in bridge.model})}")
    host, _tab, view2, bridge2 = subset_page()
    report("renders.subset", f"{len(bridge2.model)} specs, kinds {sorted({e['kind'] for e in bridge2.model})}")


def _focus_name(app, view) -> str:
    w = app.focusWidget()
    if w is view:
        item = view.quickWindow().activeFocusItem()
        name = item.objectName() if item is not None else ""
        while item is not None and not name:
            item = item.parentItem()
            name = item.objectName() if item is not None else ""
        return f"QML:{name or '?'}"
    if w is None:
        return "none"
    return f"{type(w).__name__}:{w.property('specId') or w.objectName() or ''}"


@measurement
def tab_order(app):
    """Tab from the band's Timepoint combo through the page: does focus enter the QML panel, walk its controls in
    order, and leave it again; and does Shift+Tab come back the same way."""
    ctx, _w, view, _bridge = distribution_page()
    start = ctx.widgets.get("_distribution_tp_cb")
    start.setFocus(Qt.TabFocusReason)
    settle()
    forward = [_focus_name(app, view)]
    for _ in range(14):
        QTest.keyClick(app.focusWidget() or start, Qt.Key_Tab)
        settle(2)
        forward.append(_focus_name(app, view))
    report("tab_order.forward", " > ".join(forward))
    back = [_focus_name(app, view)]
    for _ in range(14):
        QTest.keyClick(app.focusWidget() or start, Qt.Key_Backtab, Qt.ShiftModifier)
        settle(2)
        back.append(_focus_name(app, view))
    report("tab_order.backward", " > ".join(back))
    from bridge import TabOut

    TabOut(view)
    start.setFocus(Qt.TabFocusReason)
    settle()
    fixed = [_focus_name(app, view)]
    for _ in range(14):
        QTest.keyClick(app.focusWidget() or start, Qt.Key_Tab)
        settle(2)
        fixed.append(_focus_name(app, view))
    report("tab_order.with_tab_out", " > ".join(fixed))
    back = [_focus_name(app, view)]
    for _ in range(14):
        QTest.keyClick(app.focusWidget() or start, Qt.Key_Backtab, Qt.ShiftModifier)
        settle(2)
        back.append(_focus_name(app, view))
    report("tab_order.with_tab_out_back", " > ".join(back))
    qml = [f for f in forward if f.startswith("QML:")]
    report("tab_order.summary", f"{len(qml)} of {len(forward) - 1} Tab stops were in QML; "
                                f"left QML forward: {any(not f.startswith('QML:') for f in forward[forward.index(qml[0]):]) if qml else 'never entered'}")


@measurement
def enter_and_default(app):
    """Enter in a QML text field on the Subset panel: does the panel's default action (Open subset in Review) get it,
    and what does the widget renderer do with the same key in the same field."""
    _host, tab, view, bridge = subset_page()
    fired = []
    bridge.defaultActivated.connect(fired.append)
    entry = next(e for e in bridge.model if e["isDefault"])
    report("enter.default_spec", f"{entry['id']} enabled={entry['enabled']} visible={entry['visible']} "
                                 f"(Open subset in Review is shown once a run has finished)")
    field = qml_item(view, "w_subset_schema")
    view.setFocus()
    field.forceActiveFocus()
    settle()
    QTest.keyClick(view, Qt.Key_Return)
    settle()
    report("enter.qml_text_field", f"focus {_focus_name(app, view)}; defaultActivated {fired or 'not emitted'} "
                                   f"(the action is {'enabled' if entry['enabled'] else 'greyed'}, so a press would "
                                   f"{'run' if entry['enabled'] else 'be refused'})")
    # Force the action on to see Enter run it end to end.
    bridge._model = [dict(e, enabled=True, visible=True) if e["isDefault"] else e for e in bridge._model]
    pressed = []
    bridge.press = lambda sid: pressed.append(sid)
    fired.clear()
    field.forceActiveFocus()
    QTest.keyClick(view, Qt.Key_Return)
    settle()
    report("enter.qml_enabled_default", f"defaultActivated {fired}, pressed {pressed}")
    from PySide6.QtWidgets import QLineEdit, QPushButton

    line = next(w for w in tab.findChildren(QLineEdit) if w.property("specId") == "subset_schema")
    button = next(w for w in tab.findChildren(QPushButton) if w.property("specId") == "subset_open")
    clicks = []
    button.clicked.connect(lambda: clicks.append(1))
    button.setEnabled(True)
    line.setFocus()
    settle()
    QTest.keyClick(line, Qt.Key_Return)
    settle()
    report("enter.widget_text_field", f"default button clicked {len(clicks)} time(s); isDefault={button.isDefault()} "
                                      f"autoDefault={button.autoDefault()} (a page, not a QDialog)")


@measurement
def sizes_against_homes(app):
    """The QML panel's natural size for Distribution's seven specs against the homes the widget renderer fits them
    into: the band's height and the inspector's width range (``inspector_service.MIN_WIDTH`` / ``MAX_WIDTH``)."""
    from review.core import inspector_service
    from widgets.control_band import ControlBand

    ctx, window, view, bridge = distribution_page()
    root = view.rootObject()
    band = next(b for b in window.findChildren(ControlBand))
    report("size.qml_panel", f"implicit {root.implicitWidth():.0f} x {root.implicitHeight():.0f} px for "
                             f"{sum(1 for e in bridge.model if e['visible'])} visible rows")
    report("size.widget_band", f"{band.width()} x {band.height()} px (one row: the band's Timepoint)")
    report("size.inspector_cap", f"{inspector_service.MIN_WIDTH}..{inspector_service.MAX_WIDTH} px wide; the QML "
                                 f"panel fits it: {inspector_service.MIN_WIDTH >= root.implicitWidth()}")
    row = qml_item(view, "row_mode")
    report("size.qml_row_height", f"{row.height():.0f} px a row (widget combo: "
                                  f"{ctx.widgets.get('_distribution_mode_cb').sizeHint().height()} px)")


@measurement
def touch_scale(app):
    """Phone layout's touch sizing: ``theme.set_touch_unit`` / ``apply_ui_scale`` change the tokens; QML sees them only
    when the context property is set again. Row height before and after, against 44 pt."""
    from bridge import tokens
    from core.phone_layout import TOUCH_MIN_PT, touch_px
    from ui import theme

    _ctx, _w, view, _bridge = distribution_page()
    render(view)
    before = qml_item(view, "row_mode").height()
    unit = 1.0
    theme.set_touch_unit(unit)
    theme.apply_ui_scale(1.13)
    try:
        render(view)
        stale = qml_item(view, "row_mode").height()
        t0 = time.perf_counter()
        view.rootContext().setContextProperty("tokens", tokens())
        render(view)
        repush_ms = (time.perf_counter() - t0) * 1000
        after = qml_item(view, "row_mode").height()
        report("touch.row_height", f"{before:.0f} px desk -> {stale:.0f} px before re-pushing tokens -> {after:.0f} px "
                                   f"after (target {touch_px(unit, TOUCH_MIN_PT)} px = {TOUCH_MIN_PT} pt at unit {unit})")
        report("touch.repush_cost", f"{repush_ms:.1f} ms to set the token map again, re-lay out and draw the panel")
    finally:
        theme.set_touch_unit(None)
        theme.apply_ui_scale(1.0)


@measurement
def palette_tokens(app):
    """A theme switch: the panel's fill against ``Colors.card`` before and after, with and without re-pushing."""
    from bridge import tokens
    from ui import theme

    _ctx, _w, view, _bridge = distribution_page()
    theme.apply_theme("grey")
    view.rootContext().setContextProperty("tokens", tokens())
    settle()
    label = qml_item(view, "caption_mode")
    before_tokens = tokens()
    first = label.property("color").name()
    other = "blue"
    theme.apply_theme(other)
    try:
        moved = sorted(k for k, v in tokens().items() if before_tokens.get(k) != v)
        stale = label.property("color").name()
        view.rootContext().setContextProperty("tokens", tokens())
        settle()
        after = label.property("color").name()
        report("palette.tokens_that_move", f"switching to {other!r} changes {moved or 'none'} of the tokens QML reads")
        fill = view.rootObject().property("color").name()
        report("palette.panel_fill", f"after re-push the panel is {fill}; Colors.card is {theme.Colors.card.lower()} "
                                     f"({'matches' if fill.lower() == theme.Colors.card.lower() else 'DIFFERS'})")
        report("palette.caption_text", f"{first} -> {stale} before re-push -> {after} after")
    finally:
        theme.apply_theme("grey")


def _wait_for(pred, timeout_s: float = 5.0) -> float | None:
    t0 = time.perf_counter()
    while time.perf_counter() - t0 < timeout_s:
        QApplication.processEvents()
        if pred():
            return (time.perf_counter() - t0) * 1000
    return None


@measurement
def latency_and_memory(app):
    """Time from a user's change to the canvas's next draw, through QML and through the widget, and the memory a QML
    panel costs. Each latency is the median of five toggles of Log x axis."""
    import statistics

    from PySide6.QtWidgets import QAbstractButton

    from review.features.distribution.controls import SPECS
    from ui.controls.build import ColumnRows, render_rows

    distribution_page(with_qml=False)            # warm: imports, fonts, matplotlib, one page and its data
    gc.collect()
    base = rss_mb()
    ctx, window, _none, _ = distribution_page(with_qml=False)
    gc.collect()
    page = rss_mb()
    binder = ctx.widgets.get("_distribution_binder")
    host = QWidget()
    from PySide6.QtWidgets import QVBoxLayout

    render_rows(ColumnRows(host, QVBoxLayout(host)), SPECS, binder)
    host.show()
    settle(10)
    gc.collect()
    widget_panel = rss_mb()
    view, bridge = quick_panel(SPECS, binder)
    window._h_pane.addWidget(view)
    settle(10)
    render(view)
    gc.collect()
    first = rss_mb()
    v2, _b2 = quick_panel(SPECS, binder)
    window._h_pane.addWidget(v2)
    settle(10)
    render(v2)
    gc.collect()
    second = rss_mb()
    report("memory.rss", f"a second page +{page - base:.1f} MB; its seven specs as widgets +{widget_panel - page:.1f} MB; "
                         f"the first QML panel (engine, Controls, scene graph) +{first - widget_panel:.1f} MB; "
                         f"a second QML panel +{second - first:.1f} MB")
    canvas = ctx.widgets.get("_distribution_canvas")
    draws = []
    canvas.mpl_connect("draw_event", lambda _e: draws.append(time.perf_counter()))
    qml_ms, widget_ms, qml_update_ms = [], [], []
    def switch():
        return qml_item(view, "w_log_x")

    ids_before = id(switch())
    widget_switch = next(w for w in window.findChildren(QAbstractButton) if w.property("specId") == "log_x") \
        if any(w.property("specId") == "log_x" for w in window.findChildren(QAbstractButton)) else None
    for _ in range(5):
        n = len(draws)
        t0 = time.perf_counter()
        bridge.write("log_x", not bool(switch().property("checked")))
        ms = _wait_for(lambda n=n: len(draws) > n)
        qml_ms.append(ms if ms is not None else float("nan"))
        settle()
        # A change made elsewhere: how long until the QML switch shows it.
        want = not bool(switch().property("checked"))
        t0 = time.perf_counter()
        ctx.widgets.get("_distribution_binder").write("distribution.log_x", want)
        ms = _wait_for(lambda want=want: bool(switch().property("checked")) == want)
        qml_update_ms.append(ms if ms is not None else float("nan"))
        if widget_switch is not None:
            n = len(draws)
            t0 = time.perf_counter()
            widget_switch.click()
            ms = _wait_for(lambda n=n: len(draws) > n)
            widget_ms.append(ms if ms is not None else float("nan"))
    del t0
    report("model.delegates_rebuilt", f"the switch item is a new object after refreshes: {id(switch()) != ids_before}; "
                                      f"the bridge re-read its model {bridge.reads} times")
    report("latency.qml_write_to_draw", f"median {statistics.median(qml_ms):.0f} ms ({', '.join(f'{x:.0f}' for x in qml_ms)})")
    report("latency.widget_click_to_draw", (f"median {statistics.median(widget_ms):.0f} ms ({', '.join(f'{x:.0f}' for x in widget_ms)})"
                                            if widget_ms else "the Log x switch is on the Appearance page, not built here"))
    report("latency.state_to_qml", f"median {statistics.median(qml_update_ms):.1f} ms from Binder.write elsewhere to the QML "
                                   f"switch showing it")


@measurement
def matplotlib_with_qml_focused(app):
    """With a QML control holding focus: does a click on the canvas reach matplotlib, where does focus go, and where
    does the next key press land."""
    ctx, _w, view, _bridge = distribution_page()
    canvas = ctx.widgets.get("_distribution_canvas")
    seen = []
    canvas.mpl_connect("button_press_event", lambda e: seen.append(("press", e.button)))
    canvas.mpl_connect("key_press_event", lambda e: seen.append(("key", e.key)))
    view.setFocus()
    qml_item(view, "w_bins").forceActiveFocus()
    settle()
    before = _focus_name(app, view)
    QTest.mouseClick(canvas, Qt.LeftButton, Qt.NoModifier, canvas.rect().center())
    settle()
    after_click = _focus_name(app, view)
    QTest.keyClick(app.focusWidget() or canvas, Qt.Key_L)
    settle()
    report("mpl.round_trip", f"focus {before} -> click canvas -> focus {after_click}; matplotlib saw {seen or 'nothing'}")
    # The same with a widget control focused, for comparison.
    seen.clear()
    ctx.widgets.get("_distribution_tp_cb").setFocus()
    settle()
    before = _focus_name(app, view)
    QTest.mouseClick(canvas, Qt.LeftButton, Qt.NoModifier, canvas.rect().center())
    settle()
    after_click = _focus_name(app, view)
    QTest.keyClick(app.focusWidget() or canvas, Qt.Key_L)
    settle()
    report("mpl.round_trip_widget", f"focus {before} -> click canvas -> focus {after_click}; matplotlib saw "
                                    f"{seen or 'nothing'} (canvas focus policy {canvas.focusPolicy().name})")


@measurement
def dialogs_and_menus(app):
    """A folder dialog opened from a QML Browse…, a QML ComboBox popup near the panel's edge, and a native QMenu opened
    at a QML item: where each lands against the window and the QML widget."""
    from PySide6.QtWidgets import QFileDialog, QMenu

    host, _tab, view, bridge = subset_page()
    opened = []

    def browse(spec_id):
        dlg = QFileDialog(view.window(), "Choose a folder")
        dlg.setFileMode(QFileDialog.Directory)
        dlg.setOption(QFileDialog.DontUseNativeDialog, False)
        dlg.open()
        settle()
        opened.append((dlg.isVisible(), dlg.parentWidget() is view.window(), dlg.windowModality(), dlg.geometry()))
        dlg.reject()

    bridge.browseRequested.connect(browse)
    btn = qml_item(view, "browse_subset_source")
    centre = btn.mapToScene(btn.boundingRect().center()).toPoint()
    QTest.mouseClick(view, Qt.LeftButton, Qt.NoModifier, centre)
    settle()
    report("dialog.from_qml", f"Browse… opened {len(opened)} dialog(s); "
                              + (f"visible={opened[0][0]}, parented to the window={opened[0][1]}, modality={opened[0][2].name}"
                                 if opened else "none"))
    # A QML ComboBox popup lives in the QQuickWidget's scene: measure it against the widget's own rect.
    _ctx, _w, dview, dbridge = distribution_page()
    shown = []
    dbridge.popupShown.connect(lambda *a: shown.append(a))
    dview.resize(dview.width(), 200)           # a short panel: the Layout combo's list has less room below it than it needs
    settle()
    combo = qml_item(dview, "w_layout")
    at = combo.mapToScene(combo.boundingRect().center()).toPoint()
    QTest.mouseClick(dview, Qt.LeftButton, Qt.NoModifier, at)
    settle()
    if shown:
        _sid, x, y, w, h = shown[0]
        cy = combo.mapToScene(combo.boundingRect().topLeft()).y()
        n = len(next(e for e in dbridge.model if e["id"] == "layout")["options"])
        report("menu.qml_combo_popup", f"combo at y={cy:.0f}; its {n}-entry list drawn at {x:.0f},{y:.0f} {w:.0f}x{h:.0f} "
                                       f"in a {dview.width()}x{dview.height()} QQuickWidget; bottom {y + h:.0f}: "
                                       f"{'inside the widget' if y + h <= dview.height() + 0.5 else 'CUT OFF at the widget edge'}. "
                                       f"A QML popup is drawn in the QQuickWidget's own scene and can never extend past it")
    else:
        report("menu.qml_combo_popup", "the click did not open the popup")
    # A panel shorter than the list: the list cannot leave the widget, so it is cut to fit and scrolls.
    QTest.keyClick(dview, Qt.Key_Escape)        # close the first list, or the next click only closes it
    settle()
    shown.clear()
    dview.resize(dview.width(), 60)
    settle()
    render(dview)
    combo = qml_item(dview, "w_timepoint")
    n = len(next(e for e in dbridge.model if e["id"] == "timepoint")["options"])
    QTest.mouseClick(dview, Qt.LeftButton, Qt.NoModifier, combo.mapToScene(combo.boundingRect().center()).toPoint())
    settle()
    render(dview)
    if shown:
        _sid, x, y, w, h = shown[0]
        report("menu.qml_combo_popup_short", f"a {n}-entry list (~{n * 40} px) in a {dview.height()} px QQuickWidget is drawn "
                                             f"{h:.0f} px tall at y={y:.0f}: it is squeezed into the widget and scrolls; a "
                                             f"widget QComboBox's list is a top-level window and shows all {n}")
    menu = QMenu(view)
    menu.addAction("One")
    menu.addAction("Two")
    item = qml_item(view, "w_subset_open")
    at = view.mapToGlobal(item.mapToScene(item.boundingRect().bottomLeft()).toPoint())
    menu.popup(at)
    settle()
    report("menu.native_at_qml_item", f"QMenu opened at {menu.pos().x()},{menu.pos().y()} for a QML item at "
                                      f"{at.x()},{at.y()}; visible={menu.isVisible()} (a top-level window: not clipped)")
    menu.close()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--only", nargs="*")
    args = parser.parse_args()
    app = QApplication.instance() or QApplication(sys.argv)
    from ui import theme

    theme.apply_app_stylesheet(app, theme.qss())
    for name, fn in MEASUREMENTS.items():
        if args.only and name not in args.only:
            continue
        try:
            fn(app)
        except Exception as exc:  # a spike reports what broke and goes on to the next measurement
            import traceback

            report(name, f"FAILED: {type(exc).__name__}: {exc}")
            traceback.print_exc()
        gc.collect()


if __name__ == "__main__":
    main()
