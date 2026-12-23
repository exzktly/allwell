#!/bin/bash
# Save every reviewer subagent's transcript (gzipped) to the zstack/agent-transcripts branch and push.
set -e
D=/root/.claude/projects/-home-user-allwell/d14424ed-93a8-5454-9af6-eff5ec299f1a/subagents
W=/tmp/claude-0/s/965629431244/scratchpad/wt_transcripts
cd /home/user/allwell
git fetch -q origin zstack/agent-transcripts
[ -d "$W" ] || git worktree add -q --detach "$W" origin/zstack/agent-transcripts
cd "$W"; git checkout -q --detach origin/zstack/agent-transcripts
mkdir -p reviews
n=0
for m in "$D"/*.meta.json; do
  a=$(basename "$m" .meta.json); j="$D/$a.jsonl"
  desc=$(python3 -c "import json,sys;print(json.load(open(sys.argv[1])).get('description',''))" "$m")
  :
  [ -f "$j" ] || continue
  if grep -qE 'gh[pousr]_[A-Za-z0-9]{30,}|sk-ant-[A-Za-z0-9]|@icloud\.com' "$j"; then echo "SKIP (sensitive pattern) $a $desc"; continue; fi
  gzip -n -c "$j" > "reviews/$a.jsonl.gz.new"
  if ! cmp -s "reviews/$a.jsonl.gz.new" "reviews/$a.jsonl.gz" 2>/dev/null; then mv "reviews/$a.jsonl.gz.new" "reviews/$a.jsonl.gz"; cp "$m" "reviews/$a.meta.json"; n=$((n+1)); else rm "reviews/$a.jsonl.gz.new"; fi
done
mkdir -p orchestrator
for f in /tmp/claude-0/s/965629431244/scratchpad/*.md /tmp/claude-0/s/965629431244/scratchpad/round1_state.txt /tmp/claude-0/s/965629431244/scratchpad/save_transcripts.sh; do
  [ -f "$f" ] || continue
  grep -qE 'gh[pousr]_[A-Za-z0-9]{30,}|sk-ant-[A-Za-z0-9]|@icloud\.com' "$f" && { echo "SKIP $f"; continue; }
  cp "$f" orchestrator/
done
git add -A orchestrator
python3 - <<'P'
import json,glob,os
rows=[]
for m in sorted(glob.glob("reviews/*.meta.json")):
    d=json.load(open(m)); rows.append(f"| `{os.path.basename(m)[:-10]}` | {d.get('description','')} |")
open("reviews/INDEX.md","w").write("# Reviewer transcripts\n\nGzipped JSONL transcripts of the Z-stack row reviewers, saved so an interrupted review can be resumed or handed to a fresh reviewer (`gunzip -c reviews/<id>.jsonl.gz`).\n\n| Agent | Task |\n|---|---|\n"+"\n".join(rows)+"\n")
P
git add -A reviews
if git diff --cached --quiet; then echo "no change"; else
  git commit -q -m "Save reviewer transcripts ($n updated)

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_012qFvb5fYpGtEmFmfb11pUm"
  git push -q origin HEAD:zstack/agent-transcripts && echo "pushed $n: $(git rev-parse --short HEAD)"
fi

# Test-run records go to GitHub on every pass too (wip/test-reports).
bash /tmp/claude-0/s/965629431244/scratchpad/save_test_reports.sh
