Reviewer probe (was tests/test_zz_r18rev_probe.py in the r18rev worktree, deleted after running):
two fields F001/F002 of A01 with GFP and mCherry stacks; open 3-D view on F001; _navigate.show_cell(ctx,"A01","F002","0","1");
pick "mcherry" in the window's Channel combo -> AssertionError: a channel change moved the window to F002:
"3-D view: A01 · field F002 · t 0 · MCHERRY". Cause: controller.set_channel calls image_browser.stack_source(ctx, channel),
which reads the page's *current* shown field (_HOOKS["shown_field"]), not win.src's (well, fov, tp).
