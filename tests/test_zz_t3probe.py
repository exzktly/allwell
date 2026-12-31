import os, json
from pathlib import Path
import pytest
from PySide6.QtCore import QRect, QPoint
from PySide6.QtWidgets import QApplication, QLabel, QAbstractButton, QWidget
OUT=Path("/tmp/claude-0/s/590469379016/scratchpad/review-t3")

def setw(ctx,w):
    from review.core import inspector_service as svc
    from tests._screens import pump
    h=svc.host(ctx); sp=h.dock.parentWidget(); s=sp.sizes(); i=sp.indexOf(h.dock)
    j=max((k for k in range(len(s)) if k!=i),key=lambda k:s[k])
    s[j]+=s[i]-w; s[i]=w; sp.setSizes(s); pump(QApplication.instance(),15,120)
    return h.dock.width()

def note_state(insp,tab):
    n=insp._notes[tab]; 
    return "" if n.isHidden() else n.text()

def geo(insp,tab):
    n=insp._notes[tab]; sl=insp.tabSlot(tab); hd=sl.widget(); vp=sl.viewport(); lay=hd.layout()
    w=insp.tabWidget(tab)
    m=lay.contentsMargins()
    return dict(note_h=n.height(), need=n.heightForWidth(n.width()), hidden=n.isHidden(), hw=hd.width(), vw=vp.width(), hh=hd.height(), vh=vp.height(),
       smax=sl.verticalScrollBar().maximum(), content=insp.contentHeight(vp.width())-insp.contentHeight.__self__._head.sizeHint().height()-(0 if insp._tab_row.isHidden() else insp._tab_row.sizeHint().height()),
       wid=(w.width(),w.height(),w.minimumSizeHint().height(),w.sizeHint().height()) if w else None,
       bottom=(w.mapTo(hd,QPoint(0,w.height())).y() if w else None))

@pytest.mark.slow
def test_probe(qtbot,tmp_path):
    kind=os.environ["T3KIND"]
    from tests._page_render_case import start_window
    from tests._page_datasets import build
    from tests._page_tour import tour
    from tests._screens import FakeScreen, place, pump
    from review.core import inspector_service as svc
    from widgets.inspector import Inspector
    q=QApplication.instance(); f=open(OUT/f"probe-{kind}.txt","w")
    def P(*a): print(*a,file=f,flush=True)
    cnt=[0]; o=Inspector.setTabNote
    def c(self,k,t): cnt[0]+=1; return o(self,k,t)
    Inspector.setTabNote=c
    with FakeScreen(QRect(0,0,1280,700)) as scr:
        data,wells=build(kind,tmp_path); win=start_window(q); qtbot.addWidget(win); win.show(); pump(q)
        win._review._load_path(data); pump(q,60,400); win._review._set_selected_wells(set(wells),commit=True); pump(q,40,300)
        place(win,QRect(0,0,1280,700),q); ctx=win._review._ctx; insp=svc.inspector(ctx)
        def detail(label):
            P("  DETAIL",label,"tab",insp.currentTab(),"w",type(insp.tabWidget("detail")).__name__,"note=",repr(note_state(insp,"detail")))
            if insp.tabWidget("detail") is None or not svc.is_open(ctx): return
            insp.showTab("detail")
            txt=insp._notes["detail"].text()
            for w in (280,360,640,280):
                got=setw(ctx,w); g=geo(insp,"detail"); P("   ",got,"with",g)
                wd=insp.tabWidget("detail"); hd=insp.tabSlot("detail").widget()
                def cut():
                    r=[]
                    for b in wd.findChildren(QAbstractButton):
                        if b.isVisible():
                            t=b.mapTo(wd,QPoint(0,0)); e=t+QPoint(b.width(),b.height())
                            if e.y()>wd.height() or e.x()>wd.width() or b.height()<b.minimumSizeHint().height(): r.append((b.text(),t.x(),t.y(),b.width(),b.height()))
                    return r
                P("      cut",cut())
                win.grab().save(str(OUT/f"{kind}-{label}-{got}.png")) if label else None
                insp.setTabNote("detail",""); pump(q,10,80); P("   ",got,"bare",geo(insp,"detail")); P("      cut",cut())
                insp.setTabNote("detail",txt); pump(q,10,80)
        for page in tour(win,q,kind=kind,wells=wells,phone=False):
            if "▸" in page: continue
            if "atasets" in page or "nalyze" in page: continue
            pump(q,10,150); cnt[0]=0
            P("PAGE",page,"leaf",svc.current_leaf(ctx),"open",svc.is_open(ctx),"cur",insp.currentTab(),"depth",insp.depth())
            for t in ("data","appearance","detail"): 
                P("   ",t,type(insp.tabWidget(t)).__name__,repr(note_state(insp,t)))
            if insp.tabWidget("data") is not None:
                P("    labels",[l.text() for l in insp.tabWidget("data").findChildren((QLabel)) if l.isVisible() and l.text()][:14],[b.text() for b in insp.tabWidget("data").findChildren(QAbstractButton) if b.isVisible() and b.text()][:14])
                insp.showTab("data")
                win.grab().save(str(OUT/f"{kind}-data-{page.replace('/','_')}.png"))
                for w in (280,640,360):
                    got=setw(ctx,w); g=geo(insp,"data")
                    if g["hw"]>g["vw"] or g["note_h"]<g["need"]: P("    BAD",got,g)
                P("    last",g)
            P("    setTabNote calls",cnt[0])
            if page=="Plotting/Scatter Plot" or svc.current_leaf(ctx)=="Scatter Plot":
                from review.features.scatter.cell_viewer_view import open_scatter_cell_viewer
                try:
                    if kind=="images":
                        svc.show_detail; open_scatter_cell_viewer(ctx,sorted(wells)[0],"","2",1); pump(q,30,1200); detail("scatter")
                except Exception as e: P("   ERR",repr(e))
            elif svc.current_leaf(ctx)=="Tracking" and "traces" in page.lower() or page=="Tracking":
                detail("tracking")
            elif "anowell" in page and insp.tabWidget("detail") is not None: detail("nw-"+page.replace("/","_"))
    f.close()
