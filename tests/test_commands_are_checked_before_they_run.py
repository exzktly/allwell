"""``.claude/hooks/check-command.py`` stops the commands that break the rules for running tests and working in parallel.

The rules are in CLAUDE.md, every session reads them, and sessions broke them all the same. Each rule has the command it
must stop here, beside near misses it must let through: a hook that stops good commands gets switched off. The hook is
driven as the harness drives it, as a process given the call as JSON.
"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
HOOK = REPO / ".claude" / "hooks" / "check-command.py"


def _call(tool: str, given: dict, project: Path, **more) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k != "CLAUDE_CODE_REMOTE"}
    env.update(CLAUDE_PROJECT_DIR=str(project), **more.pop("env", {}))
    call = {"tool_name": tool, "tool_input": given, "cwd": str(project), **more}
    return subprocess.run([sys.executable, str(HOOK)], input=json.dumps(call), capture_output=True, text=True, env=env,
                          timeout=30)


STOPPED = [
    ("pytest tests/test_x.py", "never pytest itself"),
    ("cd /repo && QT_QPA_PLATFORM=offscreen python -m pytest -q", "never pytest itself"),
    ("timeout 110 scripts/test.sh tests/test_x.py", "No `timeout`"),
    ("ALLWELL_TEST_WORKERS=1 timeout -k 5 110 bash scripts/test.sh tests/test_x.py | tail -3", "No `timeout`"),
    ("scripts/test.sh", "run_in_background"),
    ("ruff check . && ALLWELL_FULL_LANE=1 scripts/test.sh --remote > /tmp/log 2>&1", "run_in_background"),
    ("scripts/test.sh $(git diff --name-only main -- tests)", "--files-from"),
    ("scripts/test.sh $files -q", "--files-from"),
    ('scripts/test.sh "$@"', "--files-from"),
    ('scripts/test.sh ""', "--files-from"),
    ("ALLWELL_TEST_GATE=0 scripts/test.sh tests/test_x.py", "gate stays on"),
    ("export ALLWELL_TEST_GATE_HELD=1; scripts/test.sh tests/test_x.py", "gate stays on"),
    ("until ! pgrep -f test_foo; do sleep 20; done", "process id"),
    ("pkill -9 -f test_foo", "process id"),
    ("rm -rf /tmp/pytest-of-root/pytest-15*", "Never delete"),
    ("find /tmp/aw-bt -mindepth 1 -delete", "Never delete"),
    ("git stash", "shared by every worktree"),
    ("git -C /repo stash pop -q", "shared by every worktree"),
    ('bash -c "pytest tests/test_x.py"', "never pytest itself"),
    ('echo "$(python -m pytest -q)"', "never pytest itself"),
]
LET_THROUGH = [
    "scripts/test.sh tests/test_x.py tests/test_y.py",
    'scripts/test.sh tests/test_app_smoke.py -m "" > $LOG 2>&1',
    "scripts/test.sh tests/$f.py",
    "scripts/test.sh ${files:?no test files}",
    "scripts/test.sh --files-from $LIST",
    "scripts/test.sh --remote --collect-only -q | tail -1",
    "timeout 60 python scripts/lane_status.py --lane fast",
    "pip install pytest && python -m pip show pytest",
    "grep -n pytest scripts/test.sh; bash -n scripts/test.sh",
    'git commit -m "Run pytest through scripts/test.sh; never pkill -f"',
    "cat >> notes.md <<'EOF'\npytest tests/\ngit stash\nit's not run\nEOF\nls",
    "# pytest would be wrong here, don't\nls",
    "git stash list; git stash push -u -m mine; git stash apply abc123",
    "pgrep -x python; kill 1234",
    "rm -rf /tmp/scratch/mine; ls /tmp/pytest-of-root",
]


@pytest.mark.parametrize("command, why", STOPPED, ids=[c for c, _ in STOPPED])
def test_a_command_that_breaks_a_rule_is_stopped_with_what_to_do_instead(command, why):
    run = _call("Bash", {"command": command}, REPO)
    assert run.returncode == 2 and why in run.stderr, (run.returncode, run.stderr)


@pytest.mark.parametrize("command", LET_THROUGH)
def test_a_command_that_keeps_the_rules_runs(command):
    run = _call("Bash", {"command": command}, REPO)
    assert (run.returncode, run.stderr) == (0, ""), run.stderr


def test_every_rule_stops_something_here(tmp_path):
    """So a rule added without a case, or one that no command reaches, is seen."""
    spec = importlib.util.spec_from_file_location("check_command", HOOK)
    hook = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(hook)
    said = [_call("Bash", {"command": command}, REPO).stderr for command, _ in STOPPED]
    unused = [reason for _, reason in hook.RULES if not any(reason in text for text in said)]
    assert [reason[:20] for reason in unused] == ["An agent runs tests "], "the one rule with a test of its own"


def test_a_whole_lane_runs_in_the_background():
    run = _call("Bash", {"command": "scripts/test.sh --nanowell", "run_in_background": True}, REPO)
    assert (run.returncode, run.stderr) == (0, "")


def test_an_agent_runs_tests_in_its_own_worktree_only(tmp_path):
    mine = tmp_path / ".claude" / "worktrees" / "agent-1"
    mine.mkdir(parents=True)
    tests = "scripts/test.sh tests/test_x.py"
    assert "its own worktree" in _call("Bash", {"command": tests}, tmp_path, agent_id="a").stderr
    assert "its own worktree" in _call("Bash", {"command": f"cd {tmp_path} && {tests}"}, tmp_path, agent_id="a",
                                       cwd=str(mine)).stderr
    for allowed in (_call("Bash", {"command": f"cd {mine} && {tests}"}, tmp_path, agent_id="a"),
                    _call("Bash", {"command": tests}, tmp_path, agent_id="a", cwd=str(mine)),
                    _call("Bash", {"command": tests}, tmp_path)):                     # the session itself
        assert allowed.returncode == 0, allowed.stderr


def test_an_agent_that_can_change_files_starts_in_a_worktree():
    assert "isolation" in _call("Agent", {"prompt": "fix it"}, REPO).stderr
    assert _call("Agent", {"prompt": "fix it", "isolation": "worktree"}, REPO).returncode == 0
    assert _call("Agent", {"prompt": "find it", "subagent_type": "Explore"}, REPO).returncode == 0


@pytest.mark.parametrize("says, code", [("backup loop running, pid 5", 0), ("backup loop NOT running", 2)])
def test_an_agent_in_the_cloud_starts_only_while_its_work_is_backed_up(tmp_path, says, code):
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "backup_loop.sh").write_text(f"echo '{says}'\n")
    given = {"prompt": "fix it", "isolation": "worktree"}
    assert _call("Agent", given, tmp_path, env={"CLAUDE_CODE_REMOTE": "true"}).returncode == code
    assert _call("Agent", given, tmp_path).returncode == 0


def test_a_call_it_cannot_read_is_let_through_and_says_so():
    run = _call("Bash", {"command": "echo 'unfinished"}, REPO)
    assert run.returncode == 0 and "let through unread" in run.stderr


def test_the_hook_is_registered_and_a_checkout_without_it_still_works(tmp_path):
    """python3 exits 2 for a file that is not there, which would stop every command in a checkout that lacks the hook."""
    entries = json.loads((REPO / ".claude" / "settings.json").read_text())["hooks"]["PreToolUse"]
    [entry] = [e for e in entries if any("check-command.py" in h["command"] for h in e["hooks"])]
    assert {"Bash", "Agent"} <= set(entry["matcher"].split("|"))
    for project, code in ((REPO, 2), (tmp_path, 0)):
        run = subprocess.run(["sh", "-c", entry["hooks"][0]["command"]], capture_output=True, text=True, timeout=30,
                             input=json.dumps({"tool_name": "Bash", "tool_input": {"command": "git stash pop"}}),
                             env={**os.environ, "CLAUDE_PROJECT_DIR": str(project)})
        assert run.returncode == code, run.stderr
