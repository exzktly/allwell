#!/usr/bin/env bash
# usage: mut.sh <name> <file> <sed-expr> <tests...>
M=/tmp/claude-0/s/965629431244/scratchpad/r18rev5/mut
S=/tmp/claude-0/s/965629431244/scratchpad/r18rev5
name=$1; file=$2; expr=$3; shift 3
cd $M && git checkout -q -- . && sed -i "$expr" "$file" && git diff --stat | tail -1
n=$(git diff --numstat | wc -l); [[ $n == 0 ]] && { echo "$name: SED DID NOTHING"; exit 1; }
ALLWELL_TEST_WORKERS=1 /tmp/claude-0/s/965629431244/scratchpad/gate.sh scripts/test.sh "$@" --basetemp=$S/bt-$name -p no:randomly > $S/mut-$name.log 2>&1
echo "$name: $(grep -E '^(FAILED|ERROR)|[0-9]+ (passed|failed)' $S/mut-$name.log | tail -6 | tr '\n' ' ')"
git checkout -q -- .
