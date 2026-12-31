from tests.test_scatter_cell_popup import page,_settle,_outside
out=open("/tmp/claude-0/s/590469379016/scratchpad/review-t4/fix.txt","a")
def test_a(page,qapp):
    ctx,v,sw=page; v._jump_row.set_offered(v._show_track_btn,True)
    for h in (900,480):
        v.window().resize(1400,h); sw(280)
        print(h,v._jump_row.width(),[b.text() for b in v._jump_row.hidden_items()],_outside(v),file=out,flush=True)
