#!/usr/bin/env bash
X=/tmp/claude-0/s/965629431244/scratchpad/r18rev5/mut.sh
W="tests/test_view_3d_window.py tests/test_view_3d_window_reads.py"
$X stretch2 review/features/view_3d/state.py 's/stretch: int = 1/stretch: int = 2/' $W tests/test_view_3d_compute.py
$X nopolish review/features/image_browser/cell_browser/controller.py '401s/thumb.style().polish(thumb)/pass/' tests/test_cell_browser_rings_the_focused_cell.py
$X noelse review/features/view_3d/window_view.py '313s/if cell is None or/if True or/' $W
$X nodrop review/features/view_3d/controller.py '295s/win.drop_dataset(channels(ctx))/pass/' $W
$X nouneven review/features/view_3d/controller.py '213s/if refusal:/if False:/' $W
$X pagetint review/features/image_browser/review_image/_side_views_page.py '484s/tuple(view.get_tint(chan) or (255, 255, 255))/tuple(ri.tint_color)/' $W
$X nostale review/features/view_3d/controller.py '246s/if win.src is not src:/if False:/' $W
