#!/usr/bin/env bash
# usage: run.sh NAME FILE OLD NEW TESTSPEC...
S=/tmp/claude-0/s/965629431244/scratchpad/r30rev4
cd /tmp/claude-0/s/965629431244/scratchpad/r30rev4/mut4 || exit 1
name=$1 file=$2 old=$3 new=$4; shift 4
python3 - "$file" "$old" "$new" <<'PY' || { echo "$name: PATTERN NOT FOUND" >> $S/mut/results4.txt; exit 0; }
import sys; f,o,n=sys.argv[1:4]; s=open(f).read()
if s.count(o)!=1: sys.exit(1)
open(f,'w').write(s.replace(o,n))
PY
n=$RANDOM
out=$(ALLWELL_TEST_WORKERS=1 scripts/test.sh "$@" -q -p no:cacheprovider --basetemp=$S/bt-m$n 2>&1)
git checkout -q -- "$file"; rm -rf $S/bt-m$n
summary=$(echo "$out" | grep -E "^(FAILED|ERROR)|passed|failed" | tr '\n' ' ' | cut -c1-600)
echo "$name: $summary" >> $S/mut/results4.txt
