from dataclasses import replace
import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel
from review.features.tracking import strip_compute as sc, inspector_compute as ic, editor_inspector_view as view
from tests.test_tracking_editor_inspector import CENTRE, Rig, a_real_runs_columns  # noqa
from tests.test_tracking_editor_tools import TP, clean_memo, desk  # noqa
from tests.test_tracking_editor_strip import pane_click, pane_at, said
from tests.test_tracking_editor import _shown
from ui import theme
from widgets.elided_label import ElidedLabel
O="/tmp/claude-0/s/590469379016/scratchpad/review-t14b/"
@pytest.fixture
def rig(qtbot,tmp_path): return Rig(qtbot,tmp_path)
class L:
    def __init__(s,r,name): s.r=r; s.f=open(O+name+".txt","w"); s.n=name; s.i=0
    def __call__(s,step,shot=False):
        r=s.r; r.qtbot.wait(150)
        try: r.ready()
        except Exception as e: print("ready",e,file=s.f)
        e=r.editor; st=r.inspector.state()
        print(f"## {step}\n  frame {e.shown_timepoint()} msg: {e.message_text()}",file=s.f)
        for side in (sc.PREVIOUS,sc.NEXT):
            print("  ",said(e.pane(side)),e.pane(side).id_texts(),file=s.f)
        if isinstance(st,ic.CellState):
            print(f"   panel cell {st.label}: {st.parent_name}={st.parent and st.parent.text} | {st.daughters_name}={[c.text for c in st.daughters]} track {st.track_id} state {st.link_state} {st.status}",file=s.f)
        else: print("   panel",type(st).__name__, r.inspector.texts()[:14],file=s.f)
        s.f.flush()
        if shot: s.i+=1; e.window().grab().save(f"{O}{s.n}_{s.i}.png")
def at(r,i):
    r.goto(i)
    for side,o in ((sc.PREVIOUS,i-1),(sc.NEXT,i+1)):
        if 0<=o<12: pane_at(r,side,TP[o])
def pick(r,l,i):
    r.pick(l,i); at(r,i)
def test_walk(rig,qapp):
    qapp.setStyleSheet(theme.qss()); g=L(rig,"walk")
    pick(rig,2,3); g("pick 2@3 (divides)",True)
    pick(rig,2,2); g("pick 2@2 (before division)",True)
    rig.goto(4); rig.tools.cancel(); rig.tool("Cut"); rig.cell(30,12); rig.settle(4); g("cut 4@4")
    pick(rig,3,4); g("pick 3@4 after cut",True)
    pick(rig,2,3); g("pick 2@3 after cut")
    pane_click(rig,sc.NEXT,30,12); rig.settle(3); g("link 2@3 -> 4@4 via next pane (second daughter)",True)
    pick(rig,2,3); g("pick 2@3 again")
    rig.tools.undo(); rig.settle(3); g("undo"); pick(rig,2,3); g("repick 2@3")
    rig.tools.redo(); rig.settle(3); g("redo"); pick(rig,2,3); g("repick")
    rig.goto(4); rig.tools.cancel(); rig.tool("Remove from tracks"); rig.cell(*CENTRE[3](4)); rig.settle(4); g("remove 3@4 from tracks")
    pick(rig,2,3); g("pick 2@3 after removal",True)
    pick(rig,4,4); g("pick 4@4 after removal")
    pane_click(rig,sc.PREVIOUS,44,44); g("pending: 9@3 as parent of 4@4",True)
    rig.key(Qt.Key_Escape); g("esc")
def test_gap(rig,qapp):
    qapp.setStyleSheet(theme.qss()); g=L(rig,"gap")
    at(rig,7); rig.tool("Link"); rig.cell(30,12); at(rig,4); rig.cell(30,12); g("gap link 4@4 -> 4@7 pending",True); rig.cell(30,12); rig.settle(4); g("confirmed")
    pick(rig,4,4); g("pick 4@4"); pick(rig,4,7); g("pick 4@7"); pick(rig,4,6); g("pick 4@6",True)
def test_next_pending(rig,qapp):
    g=L(rig,"nextpend"); 
    at(rig,3); rig.tool("Link"); rig.cell(44,44); pane_click(rig,sc.NEXT,44,24); g("9@3 -> 8@4 via next, pending",True)
    rig.key(Qt.Key_Return); rig.settle(3); g("confirmed ordinary override")
def test_swap(rig,qapp):
    g=L(rig,"swap"); at(rig,8); rig.tool("Swap parents"); rig.cell(17,12); rig.cell(30,12); g("swap 5,4 @8",True)
    rig.tools.cancel(); at(rig,8); rig.tool("Swap parents"); rig.cell(*CENTRE[1](8)); rig.cell(30,12); g("swap 1,4 @8 ordinary",True)
def test_tip(rig):
    b=rig.tools.nav.auto_advance_button(); f=open(O+"tip.txt","w"); print(repr(b.toolTip()),file=f,flush=True); b.setChecked(True); print("on",repr(b.toolTip()),file=f); b.setChecked(False); print("off",repr(b.toolTip()),file=f)
def test_width(rig,qapp):
    qapp.setStyleSheet(theme.qss()); f=open(O+"width.txt","w"); ins=rig.inspector
    ins._scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOn)
    def m(n):
        qapp.processEvents(); w=ins._scroll.widget(); v=ins._scroll.viewport()
        print(n,"min",w.minimumSizeHint().width(),"actual",w.width(),"viewport",v.width(),"insp",ins.width(),file=f,flush=True)
        for s in ins.sections():
            p=s.findChild(QLabel,view.SUMMARY_VALUE_NAME)
            if p is not None and p.isVisibleTo(s): print("    ",s.titleText(),"|",p.text(),"| elided",getattr(p,"is_elided",lambda:None)(),"w",p.width(),p.toolTip(),file=f,flush=True)
        for l in ins.findChildren(QLabel):
            if l.isVisible() and l.text():
                right=l.mapTo(ins,l.rect().topRight()).x()-(ins.width()-v.width()-10)
                cut=not l.wordWrap() and not isinstance(l,ElidedLabel) and l.fontMetrics().horizontalAdvance(l.text())>l.width()+1
                if right>v.width() or cut: print("     CUT",l.text(),right,l.width(),file=f,flush=True)
        ins.grab().save(O+"w_"+n+".png"); f.flush()
    def both(n):
        for s in ins.sections(): s.setExpanded(True)
        m(n+"_open")
        for s in ins.sections(): s.setExpanded(False)
        m(n+"_folded")
        for s in ins.sections(): s.setExpanded(True)
    st=rig.pick(3,7); both("cell")
    ins.show_state(replace(st,status=("Created","Track edited","Removed from the tracks","Reshaped"))); both("status")
    st=rig.pick(1,5); both("cell1")
    rig.tools.cancel(); at(rig,5); rig.tools.cancel(); rig.ready(); both("summary")
    rig.tool("Swap parents"); at(rig,8); rig.cell(17,12); rig.cell(30,12); both("pair")
