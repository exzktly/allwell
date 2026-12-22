#!/usr/bin/env bash
S=/tmp/claude-0/s/965629431244/scratchpad/r30rev4; R=$S/mut/run5.sh
$R M-est-every review/features/cell_inspector/collect.py 'field = sv.stack_gaussian_field(stack, tuple(planes), z_block)' 'field = sv.gaussian_field(stack)' tests/test_cell_inspector_app.py -k "service_leaves"
$R M-est-norefuse review/features/cell_inspector/collect.py '            return None, True' '            return None, False' tests/test_cell_inspector_app.py -k "service_leaves"
$R M-est-raw review/features/cell_inspector/collect.py '        field, failed = _flat_field(ctx, stack, planes, flat)' '        field, failed = flat[0], flat[2]' tests/test_cell_inspector_app.py -k "service_leaves or flat"
$R M-wait-nomeasured review/features/image_browser/review_image/collect.py 'stack_ref=stack_ref, measured=measured)' 'stack_ref=stack_ref)' tests/test_cell_inspector_app.py tests/test_side_views_page.py
echo CHAIN-DONE >> $S/mut/results4.txt
