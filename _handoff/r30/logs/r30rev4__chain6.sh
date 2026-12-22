#!/usr/bin/env bash
S=/tmp/claude-0/s/965629431244/scratchpad/r30rev4; R=$S/mut/run5.sh
$R M-shown-tp review/features/image_browser/review_image/_navigate.py '            tp_cb.currentText().strip() if tp_cb is not None else "")' '            "")' tests/test_cell_inspector_app.py -k "edit_mode"
$R M-shown-fov review/features/image_browser/review_image/_navigate.py '    return (fov_menu.currentText().strip() if fov_menu is not None else "",' '    return ("",' tests/test_cell_inspector_app.py -k "edit_mode"
cd $S/mut4 && out=$(ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_cell_inspector_app.py -k "edit_mode or right_click" -q -p no:cacheprovider --basetemp=$S/bt-ctl 2>&1); rm -rf $S/bt-ctl
echo "CONTROL: $(echo "$out" | grep -E 'passed|failed' | tail -1)" >> $S/mut/results4.txt
