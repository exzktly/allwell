import pytest, numpy as np
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton, QWidget
pytestmark=pytest.mark.slow
S="/tmp/claude-0/s/590469379016/scratchpad/review-t15/"
OUT=open(S+"app.txt","a")
def P(*a): print(*a,file=OUT,flush=True)
def pump(n=15):
    for _ in range(n): QApplication.processEvents()
from tests.fixtures.field_image_dataset import build_field_image_dataset
from review.core import inspector_service as svc

def point(ctx,cell):
    l=ctx.runtime.review_image.label; s=float(ctx.runtime.review_image.scale); pm=l.pixmap()
    ys,xs=np.nonzero(l._mask_arr==cell); y,x=(ys.min()+ys.max())//2,(xs.min()+xs.max())//2
    return QPoint(int((x+.5)*s)+max(0,(l.width()-pm.width())//2),int((y+.5)*s)+max(0,(l.height()-pm.height())//2))
def click(ctx,cell):
    pump(); QTest.mouseClick(ctx.runtime.review_image.label,Qt.LeftButton,Qt.NoModifier,point(ctx,cell)); pump()
def goto(app):
    from review.features.image_browser.controller import show_image_browser_subtab
    ctx=app._ctx
    show_image_browser_subtab(ctx,"Segmentation"); pump()
    ctx.state.preview.selected_well="A01"
    from review.features.image_browser.review_image.renderer import update_preview_ctx
    update_preview_ctx(ctx,"A01"); pump()
    P("raw frames known", bool(ctx.state.dataset.in_dir))

def geom(v,tag):
    host=v.parentWidget()
    bad=[]
    for w in v.findChildren(QWidget):
        if w.isVisible():
            tl=w.mapTo(v,QPoint(0,0))
            if tl.x()<0 or tl.x()+w.width()>v.width() or w.width()<w.minimumSizeHint().width(): bad.append((type(w).__name__,getattr(w,"text",lambda:"")() if hasattr(w,"text") else "",tl.x(),w.width(),w.minimumSizeHint().width()))
    vr=v.visibleRegion().boundingRect()
    P(tag,"viewer",v.size().toTuple(),"minhint",v.minimumSizeHint().toTuple(),"visible",vr.getRect(),"bad",bad,"buttons",[(b.text(),b.size().toTuple(),b.isVisible()) for b in v.findChildren(QPushButton) if not b.isHidden()])

@pytest.mark.timeout(600)
def test_phone(qapp,qtbot,tmp_path):
    from allwell import AllWellApp
    from tests._screens import PHONE_UPRIGHT,FakeScreen,place
    from core import phone_layout
    from ui import theme
    from PySide6.QtCore import QRect
    import tests._screens as SC
    P("screens",[n for n in dir(SC) if n.isupper()])
    root=build_field_image_dataset(tmp_path/"plate")
    with FakeScreen(PHONE_UPRIGHT) as screen:
        w=AllWellApp(None); w.show(); place(w,screen.rect,qapp)
        app=w._review; app._load_path(root/"out"); pump()
        w._phone.desk_button.click(); pump(30); place(w,screen.rect,qapp); P('win',w.size().toTuple())
        ctx=app._ctx
        goto(app)
        P("phone on",phone_layout.is_on(),"page",app._notebook.currentName(), "hint",svc.hint_for(ctx,"Segmentation"))
        w.grab().save(S+"phone_seg.png")
        click(ctx,3); qtbot.wait(800); v=ctx.runtime.review_image.cell_viewer
        P("viewer",v and v.title,"open",svc.is_open(ctx),"visible",v and v.isVisible())
        w.grab().save(S+"phone_detail.png"); geom(v,"upright")
        b=[b for b in v.findChildren(QPushButton) if b.text()=="Show in Review CSV"][0]
        P("PHONE2 button hidden",b.isHidden(),"visible",b.isVisible())
        w._phone.set_on(False); pump(30); w.resize(1400,800); pump(); goto(app); click(ctx,2); qtbot.wait(400)
        P("desk again: hidden",b.isHidden(),"visible",b.isVisible(),v.title)
        w._phone.set_on(True); pump(30); place(w,screen.rect,qapp); goto(app); click(ctx,3); qtbot.wait(400)
        P("phone again: visible",b.isVisible(),v.title,"on detail",svc.inspector(ctx).tabWidget("detail") is v); geom(v,"upright2")
        goto(app); pump(20)
        P("back page",app._notebook.currentName(),svc.current_leaf(ctx),"detail is v",svc.inspector(ctx).tabWidget("detail") is v)
        w._phone.set_on(False); pump(); theme.apply_ui_scale(1.0); w.close()

