#!/bin/bash
# Each mutation alone in the mutation worktree, its test file run through the gate; the line printed is the pytest summary.
M=/tmp/claude-0/s/965629431244/scratchpad/r17bfix/mut
S=/tmp/claude-0/s/965629431244/scratchpad/r17bfix
cd $M
n=100
while read -r name files; do
  n=$((n+1))
  python3 $S/mutate.py $M "$name" >/dev/null || { echo "$name: DID NOT APPLY"; continue; }
  out=$(ALLWELL_TEST_WORKERS=1 timeout 900 /tmp/claude-0/s/965629431244/scratchpad/gate.sh scripts/test.sh $files --basetemp=$S/bt-$n -q -p no:cacheprovider 2>&1)
  echo "== $name: $(echo "$out" | tail -1)"
  echo "$out" | grep -E "^FAILED" | sed 's/^/   /'
  python3 $S/mutate.py $M reset
done <<'LIST'
queue tests/test_side_views_stack_reader.py tests/test_zstack_tracking_film_side_views.py
superseded tests/test_zstack_playground_side_views.py
ref_generation tests/test_zstack_playground_side_views.py
film_bar tests/test_zstack_tracking_film_side_views.py
release tests/test_zstack_playground_side_views.py
csv_per_run tests/test_batch_export_side_views_mode.py
listing tests/test_batch_export_side_views_mode.py
um_line tests/test_batch_export_side_views_mode.py tests/test_zstack_playground_side_views.py
per_field tests/test_batch_export_side_views_mode.py
pan tests/test_zstack_playground_side_views.py
clear_caches tests/test_zstack_playground_side_views.py
tick_rule tests/test_side_views_figure_text.py tests/test_zstack_tracking_film_side_views.py
tick_dpi tests/test_side_views_figure_text.py tests/test_zstack_tracking_film_side_views.py
LIST
