#!/bin/bash
# usage: mut.sh <n> <file> <python-replace-old> <new> <tests...>
cd /home/user/allwell/.claude/worktrees/r18
n=$1; f=$2; old=$3; new=$4; shift 4
python - "$f" "$old" "$new" <<'PY'
import sys
p,o,n=sys.argv[1:]
s=open(p).read()
assert s.count(o)>=1, f"NOT FOUND: {o!r}"
open(p,"w").write(s.replace(o,n,1))
PY
[ $? -ne 0 ] && { git checkout -- "$f"; exit 9; }
ALLWELL_TEST_WORKERS=1 /tmp/claude-0/s/965629431244/scratchpad/r18rev3/../gate.sh timeout 900 scripts/test.sh "$@" --basetemp=/tmp/claude-0/s/965629431244/scratchpad/r18rev3/bt-m$n -p no:randomly > /tmp/claude-0/s/965629431244/scratchpad/r18rev3/mut$n.log 2>&1
echo "M$n: $(grep -E '^(FAILED|ERROR)' /tmp/claude-0/s/965629431244/scratchpad/r18rev3/mut$n.log | head -5 | cut -c1-200)"
grep -E "^E +[A-Za-z]*Error" /tmp/claude-0/s/965629431244/scratchpad/r18rev3/mut$n.log | sort | uniq -c | head -4
tail -1 /tmp/claude-0/s/965629431244/scratchpad/r18rev3/mut$n.log
git checkout -- "$f"
