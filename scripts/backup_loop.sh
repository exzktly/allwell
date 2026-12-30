#!/usr/bin/env bash
# Push unfinished agent work to GitHub every ten minutes, so that a usage limit, a container reclaim or a restart
# loses at most ten minutes of it (CLAUDE.md §6, "Unfinished agent work goes to GitHub every ten minutes").
#
#   scripts/backup_loop.sh            run until stopped, one pass every ten minutes; exits at once, with status 0,
#                                     when another loop is already running in this container
#   scripts/backup_loop.sh --once     one pass, then exit
#   scripts/backup_loop.sh --status   say whether a loop is running and when its last pass ended; exit 1 if none is
#
# A pass does three things, and nothing at all while no agent worktree exists under .claude/worktrees/:
#
# 1. Each agent worktree's uncommitted changes become a commit on top of that worktree's HEAD, pushed to
#    wip/<worktree directory>. The commit is built from a temporary copy of the index, so the agent's own index,
#    working tree and branch are never touched. A worktree holding an .env, credential or secret file is skipped.
# 2. Each worktree whose branch is claude/<prefix>-<batch> gets a hand-off branch per tracker row of that batch,
#    wip/<prefix>-<row id>-handoff: the branch head plus one commit adding _handoff/<row>/ with a README.md, the
#    agent's gzipped transcript, and any notes under $ALLWELL_HANDOFF_NOTES/<row>/. Transcripts and notes already on
#    the hand-off branch are carried forward, so an earlier agent's transcript survives a later agent's pass. A file
#    that holds a token or a personal e-mail address is refused and the refusal is logged.
# 3. The test-run records of the last two days go, as one commit, to wip/test-reports-<the main checkout's branch,
#    without its claude/ prefix>. Each session works on a branch of its own, so sessions running at the same time
#    never overwrite one another's records. $ALLWELL_BACKUP_REPORTS_BRANCH names another branch.
#
# The worktrees are found by globbing; there is no list to maintain. .claude/hooks/session-start.sh starts the loop
# detached in every cloud session, which is how it comes back after a container restart.
set -u

REPO="${ALLWELL_BACKUP_REPO:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
STATE="${TMPDIR:-/tmp}"
LOG="${ALLWELL_BACKUP_LOG:-$STATE/allwell-backup-loop.log}"
PIDFILE="${ALLWELL_BACKUP_PIDFILE:-$STATE/allwell-backup-loop.pid}"
REPORTS="${ALLWELL_TEST_REPORTS:-$STATE/allwell-test-reports}"
NOTES="${ALLWELL_HANDOFF_NOTES:-$STATE/allwell-handoff-notes}"
TRANSCRIPTS="${ALLWELL_AGENT_TRANSCRIPTS:-/tmp/claude-*/*/*/tasks}"
EVERY="${ALLWELL_BACKUP_EVERY:-600}"

reports_branch() {
    local own
    own=$(git -C "$REPO" branch --show-current 2>/dev/null)
    echo "${ALLWELL_BACKUP_REPORTS_BRANCH:-wip/test-reports${own:+-${own##*/}}}"
}
TOKEN='ghp_[A-Za-z0-9]{20}|github_pat_[A-Za-z0-9_]{20}|sk-ant-[A-Za-z0-9_-]{20}|Bearer [A-Za-z0-9._-]{20}'
# A transcript is JSON lines, where a decorator after a line break reads `\n@pytest.fixture`: an address may not
# start right after a backslash, or every transcript that shows a test would be refused.
EMAIL='(?<![\\A-Za-z0-9._%+-])[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+\.[A-Za-z0-9.-]*[A-Za-z]{2,}'
# Not a person's address: a no-reply sender, a git remote, and a host under a name reserved for examples and tests
# (RFC 2606), which is what a test of the remote layer writes for `user@host`.
NOT_PERSONAL='noreply@|@users\.noreply\.github\.com|@example\.(com|org|net)$|\.(example|test|invalid|localhost)$|^git@'

say() { echo "$(date -u +%FT%TZ) $*" >>"$LOG"; }

running_pid() {
    local pid
    pid=$(cat "$PIDFILE" 2>/dev/null) || return 1
    # The pid must belong to a live loop, which its command line says. A pid alone is not enough: a loop that was just
    # stopped stays in the process table until it is reaped, and after a container restart the number in a pid file
    # that survived belongs to some other program. Either would make a new loop stand down with none running.
    [ -n "$pid" ] && [ "$pid" != "$$" ] && tr '\0' ' ' <"/proc/$pid/cmdline" 2>/dev/null | grep -q 'backup_loop\.sh' &&
        echo "$pid"
}

holds_a_secret() {
    grep -qE "$TOKEN" "$1" && return 0
    grep -oP "$EMAIL" "$1" | grep -vqE "$NOT_PERSONAL"
}

snapshot() {
    local wt="$1" name head tree commit idx
    name=$(basename "$wt")
    head=$(git -C "$wt" rev-parse -q --verify HEAD) || return 0
    if git -C "$wt" ls-files --others --modified --exclude-standard | grep -qiE '(^|/)\.env|credential|secret'; then
        say "SKIP $name: it holds an .env, credential or secret file"
        return 0
    fi
    idx=$(mktemp)
    cp "$(git -C "$wt" rev-parse --absolute-git-dir)/index" "$idx" 2>/dev/null
    GIT_INDEX_FILE="$idx" git -C "$wt" add -A >/dev/null 2>&1
    tree=$(GIT_INDEX_FILE="$idx" git -C "$wt" write-tree 2>/dev/null)
    rm -f "$idx"
    [ -n "$tree" ] || return 0
    if [ "$tree" = "$(git -C "$wt" rev-parse 'HEAD^{tree}')" ]; then
        commit=$head
    else
        commit=$(git -C "$wt" commit-tree "$tree" -p "$head" -m "Snapshot of the uncommitted work in $name") || return 0
    fi
    if git -C "$wt" push -q -f origin "$commit:refs/heads/wip/$name" >>"$LOG" 2>&1; then
        say "pushed wip/$name $commit"
    else
        say "FAILED to push wip/$name"
    fi
}

put() {  # put <index file> <path in the tree> <file on disk>
    local sha
    sha=$(git -C "$REPO" hash-object -w "$3") || return 1
    GIT_INDEX_FILE="$1" git -C "$REPO" update-index --add --cacheinfo "100644,$sha,$2"
}

rows_of() {  # the row ids a batch holds, from the "Rounds" table of any tracker at <commit>
    local commit="$1" batch="$2" tracker
    for tracker in $(git -C "$REPO" ls-tree --name-only "$commit" _Docs/Markdowns/ 2>/dev/null | grep '_TRACKER\.md$'); do
        git -C "$REPO" show "$commit:$tracker" | awk -F'|' -v b="\`$batch\`" 'index($3, b) { print $4 }'
    done | grep -oE '\b[A-Z]{1,3}[0-9]+[a-z]?\b' | sort -u
}

handoff() {  # handoff <row> <branch> <prefix> <head commit> <agent id>
    local row="$1" branch="$2" prefix="$3" head="$4" agent="$5" low target idx tmp tree commit f mode sha path
    low=$(echo "$row" | tr 'A-Z' 'a-z')
    target="wip/$prefix-$low-handoff"
    idx=$(mktemp -u)
    tmp=$(mktemp -d)
    GIT_INDEX_FILE="$idx" git -C "$REPO" read-tree "$head" || { rm -rf "$tmp"; return 0; }
    if git -C "$REPO" fetch -q origin "refs/heads/$target" 2>/dev/null; then
        git -C "$REPO" ls-tree -r FETCH_HEAD "_handoff/$row/transcripts" "_handoff/$row/notes" 2>/dev/null |
            while read -r mode _ sha path; do
                GIT_INDEX_FILE="$idx" git -C "$REPO" update-index --add --cacheinfo "$mode,$sha,$path"
            done
    fi
    {
        echo "# Hand-off for row $row"
        echo
        echo "Built $(date -u +%FT%TZ) from branch \`$branch\` at \`$head\`, which is this commit's parent."
        echo "The row's brief, the rulings that bind it and the rules for workers are in its tracker under"
        echo "\`_Docs/Markdowns/\` on this branch."
        echo
        echo "## The row as the tracker on this branch states it"
        echo
        git -C "$REPO" grep -hE "^\| $row \|" "$head" -- '_Docs/Markdowns/*_TRACKER.md' || echo "(no tracker here has it)"
        echo
        echo "## The last commits on this branch"
        echo
        git -C "$REPO" log -15 --format='- %h %s' "$head"
        echo
        echo "## What comes next"
        echo
        echo "If the row's State above is \`open\` or \`in progress\`, finish its brief. If it is \`review\`, an agent"
        echo "that did not build it reviews it with the review brief in the tracker."
    } >"$tmp/README.md"
    put "$idx" "_handoff/$row/README.md" "$tmp/README.md"
    for f in $TRANSCRIPTS/"$agent".output; do
        [ -f "$f" ] || continue
        if holds_a_secret "$f"; then
            say "REFUSED the transcript of $agent for $row: it holds a token or a personal e-mail address"
            continue
        fi
        gzip -c "$f" >"$tmp/$agent.jsonl.gz" && put "$idx" "_handoff/$row/transcripts/$agent.jsonl.gz" "$tmp/$agent.jsonl.gz"
    done
    for f in "$NOTES/$row"/*; do
        [ -f "$f" ] || continue
        if holds_a_secret "$f"; then
            say "REFUSED the note $f: it holds a token or a personal e-mail address"
            continue
        fi
        put "$idx" "_handoff/$row/notes/$(basename "$f")" "$f"
    done
    tree=$(GIT_INDEX_FILE="$idx" git -C "$REPO" write-tree) &&
        commit=$(git -C "$REPO" commit-tree "$tree" -p "$head" -m "Hand-off folder for row $row") &&
        if git -C "$REPO" push -q -f origin "$commit:refs/heads/$target" >>"$LOG" 2>&1; then
            say "pushed $target"
        else
            say "FAILED to push $target"
        fi
    rm -rf "$tmp" "$idx"
}

handoffs() {
    local wt="$1" branch head rest prefix batch agent row rows
    branch=$(git -C "$wt" branch --show-current)
    case "$branch" in claude/*-*) ;; *) return 0 ;; esac
    head=$(git -C "$wt" rev-parse HEAD)
    rest=${branch#claude/}
    prefix=${rest%%-*}
    batch=${rest#*-}
    agent=$(basename "$wt")
    agent=${agent#agent-}
    # A worktree that branched before its batch was written into the tracker is read from the main checkout's.
    rows=$(rows_of "$head" "$batch")
    [ -n "$rows" ] || rows=$(rows_of "$(git -C "$REPO" rev-parse HEAD)" "$batch")
    for row in $rows; do
        handoff "$row" "$branch" "$prefix" "$head" "$agent"
    done
}

reports() {
    [ -d "$REPORTS" ] || return 0
    local work idx tree commit target
    target=$(reports_branch)
    work=$(mktemp -d)
    idx=$(mktemp -u)
    find "$REPORTS" -maxdepth 1 -type f \( -name '*.results' -o -name '*.collected' -o -name '*.mem' \) -mtime -2 \
        -exec sh -c 'gzip -c "$1" > "$2/$(basename "$1").gz"' _ {} "$work" \;
    if [ -n "$(ls -A "$work")" ]; then
        GIT_INDEX_FILE="$idx" GIT_WORK_TREE="$work" git -C "$REPO" add -A >/dev/null 2>&1
        tree=$(GIT_INDEX_FILE="$idx" git -C "$REPO" write-tree) &&
            commit=$(git -C "$REPO" commit-tree "$tree" -m "Test-run records of the last two days") &&
            git -C "$REPO" push -q -f origin "$commit:refs/heads/$target" >>"$LOG" 2>&1 &&
            say "pushed $target"
    fi
    rm -rf "$work" "$idx"
}

one_pass() {
    local wt found=0
    for wt in "$REPO"/.claude/worktrees/*; do
        [ -d "$wt" ] && git -C "$wt" rev-parse --git-dir >/dev/null 2>&1 || continue
        found=1
        snapshot "$wt"
        handoffs "$wt"
    done
    if [ "$found" = 1 ]; then
        reports
        say "pass done"
    else
        say "idle: no agent worktree"
    fi
}

case "${1:-}" in
    --once)
        one_pass
        ;;
    --status)
        if pid=$(running_pid); then
            echo "backup loop running, pid $pid; last line: $(tail -1 "$LOG" 2>/dev/null)"
        else
            echo "backup loop NOT running; last line: $(tail -1 "$LOG" 2>/dev/null)"
            exit 1
        fi
        ;;
    "")
        if pid=$(running_pid); then
            echo "backup loop already running, pid $pid"
            exit 0
        fi
        echo $$ >"$PIDFILE"
        say "loop started, pid $$"
        while :; do
            one_pass
            sleep "$EVERY"
        done
        ;;
    *)
        echo "usage: $0 [--once | --status]" >&2
        exit 2
        ;;
esac
