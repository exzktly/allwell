"""``scripts/backup_loop.sh`` pushes an agent worktree's unfinished work, and a session start brings the loop back.

A worker stopped by a usage limit, a container reclaim or a restart loses what it had not pushed. The loop is the
safeguard, and it failed silently once before: a hand-kept list of worktrees was broken by an edit and nothing was saved
for ten hours while it was believed to be running. These tests hold what a pass must do (the uncommitted file reaches
the remote, the agent's own index and branch are untouched, a second agent's pass keeps the first agent's transcript)
and the two ways the loop comes back by itself: the session-start hook starts it, and a second copy stands down.
"""
from __future__ import annotations

import gzip
import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
LOOP = ROOT / "scripts" / "backup_loop.sh"
TRACKER = """# A tracker

| Round | Batch | Rows, in order | Files it owns |
|---|---|---|---|
| 1 | `a-pipe` | Q1, Q2 | `x.py` |
| 1 | `b-other` | Q3 | `y.py` |

| Id | Item | Depends | State | Evidence |
|---|---|---|---|---|
| Q1 | first |  | in progress |  |
| Q2 | second | Q1 | open |  |
| Q3 | third |  | open |  |
"""


def _git(where: Path, *args: str) -> str:
    done = subprocess.run(["git", "-C", str(where), *args], capture_output=True, text=True, check=True,
                          env={**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
                               "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com"})
    return done.stdout.strip()


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A repository with a bare ``origin`` and one agent worktree on ``claude/quality-a-pipe`` holding unsaved work."""
    origin = tmp_path / "origin.git"
    subprocess.run(["git", "init", "-q", "--bare", str(origin)], check=True)
    work = tmp_path / "work"
    subprocess.run(["git", "init", "-q", "-b", "main", str(work)], check=True)
    (work / "_Docs" / "Markdowns").mkdir(parents=True)
    (work / "_Docs" / "Markdowns" / "DEMO_TRACKER.md").write_text(TRACKER)
    (work / "x.py").write_text("old = 1\n")
    _git(work, "add", "-A")
    _git(work, "commit", "-q", "-m", "base")
    _git(work, "remote", "add", "origin", str(origin))
    _git(work, "worktree", "add", "-q", "-b", "claude/quality-a-pipe", str(work / ".claude" / "worktrees" / "agent-abc"))
    agent = work / ".claude" / "worktrees" / "agent-abc"
    (agent / "x.py").write_text("new = 2\n")
    (agent / "untracked.py").write_text("fresh = 3\n")
    return work


def _pass(repo: Path, tmp_path: Path, transcripts: Path) -> str:
    env = {**os.environ, "ALLWELL_BACKUP_REPO": str(repo), "ALLWELL_BACKUP_LOG": str(tmp_path / "loop.log"),
           "ALLWELL_BACKUP_PIDFILE": str(tmp_path / "loop.pid"), "ALLWELL_TEST_REPORTS": os.environ.get("ALLWELL_TEST_REPORTS_FOR_TEST", str(tmp_path / "none")),
           "ALLWELL_HANDOFF_NOTES": str(tmp_path / "notes"), "ALLWELL_AGENT_TRANSCRIPTS": str(transcripts),
           "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@example.com"}
    subprocess.run([str(LOOP), "--once"], check=True, env=env, timeout=120)
    return (tmp_path / "loop.log").read_text()


def test_a_pass_pushes_the_unsaved_work_and_leaves_the_agent_alone(repo: Path, tmp_path: Path):
    agent = repo / ".claude" / "worktrees" / "agent-abc"
    head, status = _git(agent, "rev-parse", "HEAD"), _git(agent, "status", "--porcelain")
    log = _pass(repo, tmp_path, tmp_path / "transcripts")
    origin = tmp_path / "origin.git"
    assert _git(origin, "show", "wip/agent-abc:x.py") == "new = 2", log
    assert _git(origin, "show", "wip/agent-abc:untracked.py") == "fresh = 3", log
    assert _git(origin, "rev-parse", "wip/agent-abc^") == head, "the snapshot sits on the agent's own HEAD"
    assert (_git(agent, "rev-parse", "HEAD"), _git(agent, "status", "--porcelain")) == (head, status)


def test_each_row_of_the_batch_gets_a_hand_off_branch_and_no_other_row_does(repo: Path, tmp_path: Path):
    transcripts = tmp_path / "transcripts"
    transcripts.mkdir()
    (transcripts / "abc.output").write_text('{"line": "what the agent did"}\n')
    log = _pass(repo, tmp_path, transcripts)
    origin = tmp_path / "origin.git"
    heads = set(_git(origin, "for-each-ref", "--format=%(refname:short)", "refs/heads/wip/quality-*").split())
    assert heads == {"wip/quality-q1-handoff", "wip/quality-q2-handoff"}, log
    readme = _git(origin, "show", "wip/quality-q1-handoff:_handoff/Q1/README.md")
    assert "| Q1 | first |  | in progress |  |" in readme
    packed = subprocess.run(["git", "-C", str(origin), "show", "wip/quality-q1-handoff:_handoff/Q1/transcripts/abc.jsonl.gz"],
                            capture_output=True, check=True).stdout
    assert gzip.decompress(packed).decode() == '{"line": "what the agent did"}\n'


def test_a_later_agent_s_pass_keeps_the_earlier_agent_s_transcript(repo: Path, tmp_path: Path):
    transcripts = tmp_path / "transcripts"
    transcripts.mkdir()
    (transcripts / "abc.output").write_text("first agent\n")
    _pass(repo, tmp_path, transcripts)
    (transcripts / "abc.output").unlink()
    _git(repo, "worktree", "move", str(repo / ".claude" / "worktrees" / "agent-abc"),
         str(repo / ".claude" / "worktrees" / "agent-def"))
    (transcripts / "def.output").write_text("second agent\n")
    log = _pass(repo, tmp_path, transcripts)
    kept = _git(tmp_path / "origin.git", "ls-tree", "-r", "--name-only", "wip/quality-q1-handoff", "_handoff/Q1/transcripts")
    assert kept.split() == ["_handoff/Q1/transcripts/abc.jsonl.gz", "_handoff/Q1/transcripts/def.jsonl.gz"], log


def test_a_transcript_holding_a_personal_address_or_a_token_is_refused_and_said_so(repo: Path, tmp_path: Path):
    transcripts = tmp_path / "transcripts"
    transcripts.mkdir()
    (transcripts / "abc.output").write_text("written by noreply@anthropic.com for someone@icloud.com\n")
    log = _pass(repo, tmp_path, transcripts)
    names = _git(tmp_path / "origin.git", "ls-tree", "-r", "--name-only", "wip/quality-q1-handoff", "_handoff")
    assert names.split() == ["_handoff/Q1/README.md"]
    assert "REFUSED the transcript of abc for Q1" in log
    # What a transcript that shows a test looks like: JSON, so the decorator follows an escaped line break.
    (transcripts / "abc.output").write_text('{"text": "by noreply@anthropic.com for lab@big.example\\n\\n@pytest.fixture\\ndef f(): ..."}\n')
    _pass(repo, tmp_path, transcripts)
    names = _git(tmp_path / "origin.git", "ls-tree", "-r", "--name-only", "wip/quality-q1-handoff", "_handoff")
    assert "_handoff/Q1/transcripts/abc.jsonl.gz" in names.split(), "a no-reply address, a host under a reserved example name and a decorator are not personal addresses"


def test_the_test_records_go_to_a_branch_named_for_the_session_s_own_branch(repo: Path, tmp_path: Path):
    """Two sessions' loops run at once, each force-pushing: a shared branch would hold only the last one's records."""
    _git(repo, "checkout", "-q", "-b", "claude/some-session-x1")
    records = tmp_path / "records"
    records.mkdir()
    (records / "fast-abc-1.results").write_text("tests/test_a.py::test_one passed\n")
    (records / "notes.txt").write_text("not a record\n")
    os.environ["ALLWELL_TEST_REPORTS_FOR_TEST"] = str(records)
    try:
        log = _pass(repo, tmp_path, tmp_path / "transcripts")
    finally:
        del os.environ["ALLWELL_TEST_REPORTS_FOR_TEST"]
    origin = tmp_path / "origin.git"
    heads = set(_git(origin, "for-each-ref", "--format=%(refname:short)", "refs/heads/wip/test-reports*").split())
    assert heads == {"wip/test-reports-some-session-x1"}, log
    assert _git(origin, "ls-tree", "--name-only", "wip/test-reports-some-session-x1").split() == ["fast-abc-1.results.gz"]


def test_a_second_loop_stands_down_while_one_is_running(tmp_path: Path):
    running = subprocess.Popen(["bash", "-c", "sleep 60; :", "scripts/backup_loop.sh"])
    try:
        pidfile = tmp_path / "loop.pid"
        pidfile.write_text(str(running.pid))
        env = {**os.environ, "ALLWELL_BACKUP_PIDFILE": str(pidfile), "ALLWELL_BACKUP_LOG": str(tmp_path / "log")}
        done = subprocess.run([str(LOOP)], capture_output=True, text=True, env=env, timeout=20)
        assert (done.returncode, done.stdout.strip()) == (0, f"backup loop already running, pid {running.pid}")
        assert pidfile.read_text() == str(running.pid), "the running loop's pid file is left alone"
    finally:
        running.kill()
        running.wait()


def test_a_pid_file_naming_some_other_live_program_is_not_a_running_loop(tmp_path: Path):
    """After a container restart the number in a surviving pid file belongs to another program, here this test."""
    pidfile = tmp_path / "loop.pid"
    pidfile.write_text(str(os.getpid()))
    env = {**os.environ, "ALLWELL_BACKUP_PIDFILE": str(pidfile), "ALLWELL_BACKUP_LOG": str(tmp_path / "log")}
    done = subprocess.run([str(LOOP), "--status"], capture_output=True, text=True, env=env, timeout=20)
    assert done.returncode == 1 and done.stdout.startswith("backup loop NOT running"), done.stdout


def test_status_fails_when_no_loop_is_running(tmp_path: Path):
    env = {**os.environ, "ALLWELL_BACKUP_PIDFILE": str(tmp_path / "absent.pid"), "ALLWELL_BACKUP_LOG": str(tmp_path / "log")}
    done = subprocess.run([str(LOOP), "--status"], capture_output=True, text=True, env=env, timeout=20)
    assert done.returncode == 1 and done.stdout.startswith("backup loop NOT running")


def test_the_session_start_hook_starts_the_loop_before_anything_that_can_fail():
    hook = (ROOT / ".claude" / "hooks" / "session-start.sh").read_text()
    start = hook.index("setsid nohup scripts/backup_loop.sh >/dev/null 2>&1 </dev/null &")
    assert hook.index('if [ "${CLAUDE_CODE_REMOTE:-}" != "true" ]') < start, "a developer's own machine starts no loop"
    assert start < hook.index("install_qt_system_libs.sh"), "an install that fails must not skip the loop"
    assert os.access(LOOP, os.X_OK), "the hook starts the loop only when it is executable"
