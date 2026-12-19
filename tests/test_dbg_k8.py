from tests.test_zstack_tracking_film import *
def test_dbg(qtbot, tmp_path):
    ctx, _ds = _open_volume(qtbot, tmp_path, drop_label_page=3)
    from review.features.tracking import controller
    controller.set_focus(ctx, "A01", 6)
    v = ctx.widgets.get("_tr_viewer")
    qtbot.wait(3000)
    print("LOADED", v.loaded_count(), v._missing, v._note.text(), [ (l.problem, l.crop is None) for l in v._loaded.values()])
