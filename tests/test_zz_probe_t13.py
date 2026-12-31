import json, os
import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QLabel, QAbstractButton, QWidget
from review.core import inspector_service as svc
from review.core.band_fixed_actions import group_of
from review.features.tracking import controller
from review.features.tracking.state import VIEWS
from tests._minimal_shell import build_page
from tests.fixtures.tracked_dataset import build_tracked_dataset
from widgets.list_row import painter_of, two_line_painter_of
S = "/tmp/claude-0/s/590469379016/scratchpad/review-t13"
TAG = os.environ.get("PROBE_TAG", "head")
def settle(n=6):
    for _ in range(n): QApplication.processEvents()
def who(w):
    if w is None: return None
    t = w.text() if hasattr(w, "text") else ""
    lr = isinstance(w, QAbstractButton) and bool(painter_of(w) or two_line_painter_of(w))
    return f"{type(w).__name__}:{w.objectName()}:{t}:{'LISTROW' if lr else ''}"
def out(name, obj):
    with open(f"{S}/{TAG}-{name}.json", "w") as f: json.dump(obj, f, indent=1, default=str)
def read(band):
    box = band.form().section_box("Data")
    seen = [(h.y(), h.height(), h.text()) for h in box.findChildren(QLabel, "ControlSheetSectionTitle") if h.parentWidget() is box and h.isVisible()]
    for row, _i in band.form().rows("Data"):
        if row.isVisible():
            seen.append((row.y(), row.height(), "  " + " | ".join(w.text() for w in row.findChildren(QLabel) if w.parentWidget() is row)))
    return sorted(seen)

@pytest.fixture
def tracking(qtbot, tmp_path):
    ds = build_tracked_dataset(tmp_path / "ds", wells=("A01",), fovs=("001",), gap_fov=None)
    ctx, window, _f, _b = build_page(qtbot, "Tracking", ds.out_dir)
    st = ctx.state.feature_slice("tracking")
    ctx.state.selection.selected_wells = {"A01"}
    controller.tr_on_selection_changed(ctx)
    qtbot.waitUntil(lambda: st.bridge is None and st.data is not None and "A01" in st.data, timeout=10000)
    settle()
    return ctx, window, ctx.widgets.get("_tr_control_band")

def test_row_geometry(tracking):
    ctx, win, band = tracking
    svc.close(ctx); settle()
    bar = ctx.widgets.get("_tr_view_bar")
    res = {}
    for width in (1400, 1100, 900, 760, 640):
        win.resize(width, 800); settle()
        for i, v in enumerate(VIEWS):
            bar.setCurrentIndex(i); settle()
            res[f"{width}-{v}"] = dict(band=band.height(), w=band.width(), items=[(it.x(), it.y(), it.width()) for it in band.scopeItems() if it.isVisible()])
            if v == "motility": band.grab().save(f"{S}/shots/{TAG}-row-{width}-{v}.png")
    out("row", res)

def test_form(tracking, qtbot):
    ctx, win, band = tracking
    bar = ctx.widgets.get("_tr_view_bar")
    log = {}
    log["focus-start"] = who(QApplication.focusWidget()); log["open"] = svc.is_open(ctx)
    svc.close(ctx); settle(); log["focus-closed"] = who(QApplication.focusWidget())
    group_of(band).segment("data").click(); settle()
    log["focus-opened"] = who(QApplication.focusWidget())
    insp = svc.inspector(ctx)
    for width in (None, 280):
        if width: insp.setFixedWidth(width); settle()
        for i, v in enumerate(VIEWS):
            bar.setCurrentIndex(i); settle()
            log[f"{width}-{v}"] = read(band)
            insp.grab().save(f"{S}/shots/{TAG}-form-{width}-{v}.png")
    win.grab().save(f"{S}/shots/{TAG}-win.png")
    # stress: open/close/switch, count syncs and headings
    calls = [0]
    from widgets.control_band_form import BandForm
    orig = BandForm.sync
    def counted(self): calls[0] += 1; return orig(self)
    BandForm.sync = counted
    try:
        for n in range(3):
            svc.close(ctx); settle()
            log[f"left-{n}"] = [h.text() for h in band.findChildren(QLabel, "ControlSheetSectionTitle")]
            for i in (4, 0, 2, 5, 1, 3): bar.setCurrentIndex(i); settle(2)
            bar.setCurrentIndex(0)
            group_of(band).segment("data").click(); settle()
            for i in (4, 0, 2, 5, 1, 3, 0): bar.setCurrentIndex(i); settle(2)
            log[f"form-{n}"] = read(band); log[f"calls-{n}"] = calls[0]
            box = band.form().section_box("Data")
            log[f"titles-{n}"] = len(box.findChildren(QLabel, "ControlSheetSectionTitle"))
    finally: BandForm.sync = orig
    out("form", log)

@pytest.mark.parametrize("page", ["Line Graphs", "Bar Plots", "Scatter Plot", "Distributions", "Heatmap", "Response Curves", "Statistics", "Spatial", "Cell Gating"])
def test_focus(qtbot, tmp_path, page):
    from tests.fixtures.mini_dataset import build_mini_dataset
    log = {}
    try:
        ctx, win, _f, bands = build_page(qtbot, page, build_mini_dataset(tmp_path / "m"))
    except Exception as e:
        out("focus-" + page.replace(" ", ""), repr(e)); return
    win.activateWindow(); settle()
    log["start"] = who(QApplication.focusWidget()); log["open"] = svc.is_open(ctx)
    svc.sync(ctx); settle(); log["sync"] = who(QApplication.focusWidget()); log["open2"] = svc.is_open(ctx)
    insp = svc.inspector(ctx)
    for t in ("data", "appearance"):
        try: log["tab-" + t] = svc.open_tab(ctx, t)
        except Exception as e: log["tab-" + t] = repr(e)
        settle(); log["focus-" + t] = who(QApplication.focusWidget())
        insp.grab().save(f"{S}/shots/{TAG}-{page.replace(' ','')}-{t}.png")
    rows = [b for b in insp.findChildren(QAbstractButton) if b.isVisible() and (painter_of(b) or two_line_painter_of(b))]
    log["rows"] = [b.text() for b in rows]
    if rows:
        from PySide6.QtTest import QTest
        QTest.mouseClick(rows[0], Qt.LeftButton); settle(); log["after click"] = who(QApplication.focusWidget())
        log["depth"] = insp.depth()
        svc.pop(ctx); settle(); log["after back"] = who(QApplication.focusWidget())
        insp.grab().save(f"{S}/shots/{TAG}-{page.replace(' ','')}-back.png")
        rows[0].setFocus(Qt.TabFocusReason); settle()
        insp.grab().save(f"{S}/shots/{TAG}-{page.replace(' ','')}-ring.png")
    svc.close(ctx); settle(); log["closed"] = who(QApplication.focusWidget())
    out("focus-" + page.replace(" ", ""), log)

@pytest.fixture(autouse=True)
def styled(qapp):
    from ui import theme
    old = qapp.styleSheet(); qapp.setStyleSheet(theme.qss()); yield; qapp.setStyleSheet(old)

@pytest.mark.parametrize("page", ["Line Graphs", "Bar Plots", "Scatter Plot", "Tracking"])
def test_rows(qtbot, tmp_path, page):
    from PySide6.QtTest import QTest
    from tests.fixtures.mini_dataset import build_mini_dataset
    ctx, win, _f, bands = build_page(qtbot, page, build_mini_dataset(tmp_path / "m"))
    win.activateWindow(); settle(); log = {}; tag = page.replace(" ", "")
    svc.open_tab(ctx, "data"); settle(); log["opened"] = who(QApplication.focusWidget())
    insp = svc.inspector(ctx)
    rows = [b for b in insp.findChildren(QAbstractButton) if b.isVisible() and (painter_of(b) or two_line_painter_of(b))]
    log["rows"] = [b.text() for b in rows]
    insp.grab().save(f"{S}/shots/{TAG}-{tag}-data.png")
    for i, r in enumerate(rows[:3]):
        r.setFocus(Qt.TabFocusReason); settle()
        assert r.hasFocus()
        insp.grab().save(f"{S}/shots/{TAG}-{tag}-ring{i}.png"); r.grab().save(f"{S}/shots/{TAG}-{tag}-rowring{i}.png")
        QTest.mouseClick(r, Qt.LeftButton); settle()
        log[f"clicked{i}"] = (r.text(), insp.depth(), who(QApplication.focusWidget()))
        inner = [b for b in insp.findChildren(QAbstractButton) if b.isVisible() and (painter_of(b) or two_line_painter_of(b))]
        log[f"inner{i}"] = [b.text() for b in inner]
        insp.grab().save(f"{S}/shots/{TAG}-{tag}-page{i}.png")
        if insp.depth(): svc.pop(ctx); settle()
        log[f"back{i}"] = who(QApplication.focusWidget())
        insp.grab().save(f"{S}/shots/{TAG}-{tag}-back{i}.png")
        if inner:
            pass
    svc.close(ctx); settle(); svc.open_tab(ctx, "data"); settle(); log["reopened"] = who(QApplication.focusWidget())
    out("rows-" + tag, log)
