#!/usr/bin/env bash
S=/tmp/claude-0/s/965629431244/scratchpad/r30rev4; R=$S/mut/run5.sh
$R M-edit review/features/image_browser/review_image/controller.py '    fov, tp = _navigate.shown_field(ctx)
    if ctx.state.review_image.include_edit_mode:' '    fov, tp = _navigate.shown_field(ctx)
    if _navigate.inspect_on_right_click(ctx, event, fov, tp, nid):
        return
    if ctx.state.review_image.include_edit_mode:' tests/test_cell_inspector_app.py -k "edit_mode or right_click"
$R M-roster-drop tests/test_feature_services_partition.py '    ".render_saved": (' '    ".render_saved_x": (' tests/test_feature_services_partition.py
$R M-roster-fn tests/test_feature_services_partition.py '"review/features/saved_plots/controller.py", "render_service_for",' '"review/features/saved_plots/controller.py", "restore_service_for",' tests/test_feature_services_partition.py
$R M-ink review/features/cell_inspector/renderer.py 'return fig.text(x, y, s, color=color or theme.Colors.text_secondary, fontsize=fontsize or theme.PlotType.small, **kw)' 'kw.setdefault("color", theme.Colors.text_secondary); return fig.text(x, y, s, fontsize=fontsize or theme.PlotType.small, **kw)' tests/test_theme_ink_artists_are_tagged.py
$R M-shown-tp review/features/image_browser/review_image/_navigate.py '            tp_cb.currentText().strip() if tp_cb is not None else "")' '            "")' tests/test_cell_inspector_app.py tests/test_review_image_click_guard.py tests/test_show_cell_in_segmentation.py
echo CHAIN-DONE >> $S/mut/results4.txt
