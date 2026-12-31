import os, pytest
from PySide6.QtWidgets import QWidget, QVBoxLayout, QLabel, QPushButton
from widgets.overflow_row import OverflowRow
def say(*a):
    with open(os.environ["PROBE_OUT"], "a") as f: print(*a, file=f)
def make(qtbot, kind, w):
    h = QWidget(); qtbot.addWidget(h); l = QVBoxLayout(h); l.setContentsMargins(0,0,0,0)
    r = OverflowRow(h, right=(kind=="lead")); b=[]
    if kind == "lead":
        lab = QLabel("Choose a folder before starting this run"); lab.setWordWrap(True); r.set_leading(lab)
    for i, n in enumerate(("Open in Segmentation","Open in 3-D view","Pop out","Another one")):
        x = QPushButton(n); b.append(x)
        if kind == "keep" and i == 0: r.add(x, keep=True)
        elif kind == "short" and i == 0: r.add(x, hold=True, short_text=lambda: "Open")
        else: r.add(x)
    l.addWidget(r); l.addStretch(1); h.resize(w, 200); h.show(); r.show(); qtbot.wait(60)
    return h, r, b
def geo(r, b): return [(x.text(), x.x(), x.width()) for x in b if x.isVisibleTo(r)], r.more.isVisibleTo(r) and r.more.x(), (r._leading.geometry().getRect() if r._leading else None), r.height()
@pytest.mark.parametrize("kind", ["plain","keep","short","lead"])
def test_spin(qtbot, kind):
    for how in ("hidden after shown", "never shown", "page hidden"):
        h, r, b = make(qtbot, kind, 420)
        if how == "never shown":
            h2 = QWidget(); qtbot.addWidget(h2); r.setParent(h2); r.hide()
        elif how == "page hidden": h.hide()
        else: r.hide()
        qtbot.wait(100)
        n=[0]; o=r._fit
        def c(): n[0]+=1; o()
        r._fit=c; r._queue_fit(); 
        import time; t=time.process_time(); qtbot.wait(500)
        say("SPIN", kind, how, "fits in 500 ms:", n[0], "cpu", round(time.process_time()-t,2))
@pytest.mark.parametrize("kind", ["plain","keep","short","lead"])
@pytest.mark.parametrize("a,z", [(700,300),(300,700),(420,420),(420,300)])
@pytest.mark.parametrize("ch", ["none","offer","withdraw","text"])
def test_diff(qtbot, kind, a, z, ch):
    def change(r,b):
        if ch=="offer": r.set_offered(b[1], True)
        if ch=="withdraw": r.set_offered(b[1], False)
        if ch=="text": b[0].setText("Go")
    def start():
        h,r,b=make(qtbot,kind,a)
        if ch=="offer": r.set_offered(b[1], False); qtbot.wait(20)
        return h,r,b
    h,r,b=start(); change(r,b); h.resize(z,200); qtbot.wait(80); ref=geo(r,b)
    for who in ("row","page"):
        h,r,b=start(); t = r if who=="row" else h
        t.hide(); qtbot.wait(20); change(r,b); h.resize(z,200); qtbot.wait(30); t.show(); qtbot.wait(80); g=geo(r,b)
        say("DIFF" if g!=ref else "SAME", kind, a, z, ch, who, *( (ref,g) if g!=ref else ()))
