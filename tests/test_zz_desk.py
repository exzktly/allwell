import pytest
from tests.test_zz_app import *
from tests.test_zz_app import P,pump,goto,click,geom,point,S
@pytest.mark.timeout(400)
def test_desk(viewer_app,qtbot,tmp_path,monkeypatch):
    app=viewer_app; app.resize(1500,900); app.show()
    root=build_field_image_dataset(tmp_path/"plate"); app._load_path(root/"out"); pump(); ctx=app._ctx
    goto(app); click(ctx,3); qtbot.wait(700); v=ctx.runtime.review_image.cell_viewer
    btn=[b for b in v.findChildren(QPushButton) if b.text()=="Show in Review CSV"][0]
    QTest.mouseClick(btn,Qt.LeftButton); pump(20); app.grab().save(S+"desk_csv.png")
    from review.core import split_view
    app._set_selected_wells({"A01"},commit=True)
    split_view.enter_split(ctx,"Image Browser","Multivariate"); pump(30)
    goto(app); split_view.focus_split(ctx,"Multivariate"); pump(10)
    P("SPLIT focused leaf",svc.current_leaf(ctx),"detail",svc.inspector(ctx).tabWidget("detail"),"label visible",ctx.runtime.review_image.label.isVisible())
    click(ctx,2); qtbot.wait(500)
    P("after click",svc.current_leaf(ctx),v.title,svc.inspector(ctx).tabWidget("detail") is v,svc.inspector(ctx).currentTab(),"split",ctx.runtime.split.active)
    split_view.focus_split(ctx,"Multivariate"); pump(10); P("mv detail",svc.inspector(ctx).tabWidget("detail") is v)
    ctx.widgets.get("_review_image_fov_menu").setCurrentText("2"); pump(); split_view.focus_split(ctx,"Image Browser"); pump(10); P("field2 in pane",svc.inspector(ctx).tabWidget("detail") is v, svc.hint_for(ctx,"Segmentation"))
    ctx.widgets.get("_review_image_fov_menu").setCurrentText("1"); pump(); P("back f1",svc.inspector(ctx).tabWidget("detail") is v)
    btn.click(); pump(20); P("button in split: active",ctx.runtime.split.active,"nb",app._notebook.currentName(),svc.current_leaf(ctx)); app.grab().save(S+"split_csv.png")
    t=ctx.widgets.get("_review_csv_table"); P("table visible after split button",t.isVisible())
@pytest.mark.timeout(400)
def test_desk_csv(viewer_app,qtbot,tmp_path):
    app=viewer_app; app.resize(1500,900); app.show()
    root=build_field_image_dataset(tmp_path/"plate"); app._load_path(root/"out"); pump(); ctx=app._ctx
    app._notebook.setCurrentByName("Review CSV"); pump()
    goto(app); click(ctx,3); qtbot.wait(500); v=ctx.runtime.review_image.cell_viewer
    P("DESK2 sel",ctx.state.selection.selected_wells); app.grab().save(S+"desk2.png")
    b=[b for b in v.findChildren(QPushButton) if b.text()=="Show in Review CSV"][0]
    QTest.mouseClick(b,Qt.LeftButton); pump(20); t=ctx.widgets.get("_review_csv_table")
    P("table visible",t.isVisible(),"row",[t.item(t.currentRow(),c).text() for c in range(t.columnCount()) if t.horizontalHeaderItem(c).text()=="nucleus_id"],ctx.state.selection.selected_wells)
    app.grab().save(S+"desk2_csv.png")
