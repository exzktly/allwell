cd /tmp/claude-0/s/965629431244/scratchpad/r31rev2/merged
export ALLWELL_TEST_WORKERS=1
for pair in "tests/test_review_image_flatfield.py tests/test_cell_browser_tab.py" "tests/test_cell_browser_focus_selection.py tests/test_cell_browser_group_sync.py" "tests/test_cell_browser_lut_editor.py tests/test_cell_browser_plate_sync_split.py" "tests/test_image_browser_tab.py tests/test_review_image_lut.py" "tests/test_review_image_binary_regression.py tests/test_review_image_outlines_a_created_cell.py" "tests/test_show_cell_in_segmentation.py tests/test_saved_cells_page.py" "tests/test_control_band_adoption.py tests/test_image_browser_registry_a8.py" "tests/test_feature_removal.py" "tests/test_empty_state_lazy_build.py tests/test_the_inspector_follows_to_a_page_built_on_its_visit.py"; do
  echo "=== $pair"
  timeout 1200 scripts/test.sh $pair -m "" -q -p no:cacheprovider 2>&1 | grep -E "passed|failed|error|FAILED|ERROR" | tail -15
done
echo ALLDONE
