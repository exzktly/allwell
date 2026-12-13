from tests.test_zstack_spatial3d import _summary_with_a_marked_well, _page_on  # noqa
def test_probe(qtbot, tmp_path):
    ctx = None
    out = open("/tmp/claude-0/s/965629431244/scratchpad/p.out", "w")
    for lab in ("Control", "A02 control", "Vehicle", "DMSO ctrl", "Treated well"):
      ctx, _st = _summary_with_a_marked_well(qtbot, tmp_path / lab.replace(" ", ""), display="heatmap", label=lab)
      canvas = ctx.widgets.get("_sp_canvas"); fig = canvas.figure
      for w in (700, 512, 400, 300, 250, 200):
       for h in (300, 600):
            fig.set_size_inches(w / fig.dpi, h / fig.dpi); canvas.draw()
            out.write(repr((lab, w, h, [t.label1.get_text() for t in fig.axes[0].yaxis.get_major_ticks()]))+"\n")
