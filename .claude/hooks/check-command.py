#!/usr/bin/env python3
"""A ``PreToolUse`` hook: it stops the commands that break CLAUDE.md's rules for running tests and working in parallel.

Each of these was a written rule, read at the start of every session, and was broken all the same, usually late in a long
session whose beginning had been summarised. A command stopped here is not run; the reason and what to do instead go back
to whoever sent it. ``RULES`` below is the whole list. Subagents pass through the same hook.

It reads the command as a shell would split it, so text that only mentions a forbidden command (a commit message, a
here-document, a quoted note) is let through. What it cannot read it lets through as well: it is there to catch a slip,
not to contain anyone, and a hook that stopped good commands would be switched off. It does not see inside script files.

Exit status 2 with a reason on stderr stops the call (https://code.claude.com/docs/en/hooks); 0 lets it run.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

_ASSIGNMENT = re.compile(r"^[A-Za-z_]\w*=")
_HEREDOC = re.compile(r"(<<-?\s*(['\"]?)(\w+)\2[^\n]*\n).*?(?:^\s*\3\s*$|\Z)", re.S | re.M)
#: Words that may stand before the command they run.
_WRAPPERS = {"env", "nohup", "setsid", "exec", "time", "nice", "command", "if", "then", "else", "elif", "do", "while",
             "until", "!", "{"}
_LANES = {"--nanowell", "--nanowell-features", "--remote", "--public-data", "--gl", "--ui", "--no-ui"}
#: A word that is nothing but a variable or a command's output, with no ``${name:?}`` to stop it when it is empty.
_BARE_VALUE = re.compile(r"^(?:\$\(\)|\$\w+|\$[@*]|\$\{[^}:?]+\})$")
#: Agent types that change no file, or that share the caller's checkout on purpose.
_NEEDS_NO_WORKTREE = {"Explore", "Plan", "claude-code-guide", "web-fetch", "statusline-setup", "fork"}


def _closing(text: str, start: int) -> int:
    """Where the ``)`` that closes the substitution whose body begins at *start* stands."""
    depth = 1
    for i in range(start, len(text)):
        depth += {"(": 1, ")": -1}.get(text[i], 0)
        if depth == 0:
            return i
    raise ValueError("a substitution is not closed")


def commands(text: str) -> list[list[str]]:
    """The simple commands in *text*, each as its words without their quotes; a substitution's own commands come too,
    and it stands as ``$()`` in the word that held it. Raises ``ValueError`` for text it cannot follow."""
    text = _HEREDOC.sub(r"\1", text).replace("\\\n", " ")
    found: list[list[str]] = []
    words: list[str] = []
    word: str | None = None
    quote = ""
    i = 0
    while i < len(text):
        c = text[i]
        if quote == "'":
            if c == "'":
                quote = ""
            else:
                word = (word or "") + c
        elif c == "\\":
            word = (word or "") + text[i + 1:i + 2]
            i += 1
        elif text.startswith("$(", i) and not text.startswith("$((", i):
            end = _closing(text, i + 2)
            found += commands(text[i + 2:end])
            word = (word or "") + "$()"
            i = end
        elif c == '"':
            quote = "" if quote else '"'
            word = word or ""
        elif quote:
            word = (word or "") + c
        elif c == "'":
            quote = "'"
            word = word or ""
        elif c == "#" and word is None:
            i = text.find("\n", i)
            if i < 0:
                break
            continue
        elif c in " \t\r" or c in ";&|()\n`":
            if word is not None:
                words.append(word)
                word = None
            if c not in " \t\r" and words:
                found.append(words)
                words = []
        else:
            word = (word or "") + c
        i += 1
    if quote:
        raise ValueError("a quotation is not closed")
    if word is not None:
        words.append(word)
    return found + ([words] if words else [])


def _unredirected(words: list[str]) -> list[str]:
    """*words* without the files that output goes to or input comes from."""
    return [word for before, word in zip(["", *words], words)
            if not re.match(r"^\d*[<>]", word) and not re.match(r"^\d*(?:>>?|<)$", before)]


class Run:
    """One simple command: the variables set for it, whether ``timeout`` limits it, and its words."""

    def __init__(self, words: list[str]) -> None:
        self.sets: list[str] = []
        self.limited = False
        while words:
            if _ASSIGNMENT.match(words[0]):
                self.sets.append(words[0])
                words = words[1:]
            elif words[0] in _WRAPPERS:
                words = words[1:]
            elif words[0] == "timeout":
                self.limited = True
                words = words[1:]
                while words and words[0].startswith("-"):
                    words = words[2:] if words[0] in ("-s", "-k", "--signal", "--kill-after") else words[1:]
                words = words[1:]                       # the duration
            else:
                break
        if words and words[0] == "export":
            self.sets += words[1:]
        self.words = words
        self.name = os.path.basename(words[0]) if words else ""
        script = words[1:] if self.name in ("bash", "sh") else words
        #: The arguments of ``scripts/test.sh`` when this command runs it, else ``None``.
        self.tests = _unredirected(script[1:]) if script and script[0].endswith("scripts/test.sh") else None

    def runs_a_whole_lane(self) -> bool:
        args = self.tests
        return args is not None and not any(".py" in a or a.startswith(("tests/", "--files-from", "$")) for a in args) \
            and not any(a in ("--collect-only", "--co", "--help") for a in args)


def _bare_pytest(run: Run, _call: dict) -> bool:
    named = run.name in ("pytest", "py.test") or (
        run.name.startswith("python") and any(pair == ("-m", "pytest") for pair in zip(run.words, run.words[1:])))
    return named and "--version" not in run.words


def _stash(run: Run, _call: dict) -> bool:
    if run.name != "git" or "stash" not in run.words:
        return False
    rest = run.words[run.words.index("stash") + 1:]
    verb = next((w for w in rest if not w.startswith("-")), "")
    return verb in ("", "pop") and "-m" not in rest


def _outside_its_worktree(run: Run, call: dict) -> bool:
    if run.tests is None or not call.get("agent_id"):
        return False
    main = Path(call["project"]).resolve()
    here = Path(call["directory"]).resolve()
    return (main / ".claude" / "worktrees").is_dir() and here.is_relative_to(main) \
        and not here.is_relative_to(main / ".claude" / "worktrees")


def _files_that_may_be_missing(run: Run, _call: dict) -> bool:
    """Whether an argument may turn out empty where a test file should stand. After ``-m`` or ``-k`` empty means "no
    filter", and ``--files-from`` checks its list itself."""
    return any((word == "" or _BARE_VALUE.match(word)) and before not in ("-m", "-k", "--files-from")
               for before, word in zip(["", *(run.tests or [])], run.tests or []))


#: (what it catches, the reason given back). Each has a case in tests/test_commands_are_checked_before_they_run.py.
RULES = [
    (_bare_pytest,
     "Run tests through scripts/test.sh, never pytest itself: it keeps the full-app tests out, queues the run with the "
     "others in this container and records it. One file: scripts/test.sh tests/test_x.py"),
    (lambda run, _call: run.limited and run.tests is not None,
     "No `timeout` around scripts/test.sh: a run waits for its turn first, and the limit ends it there with nothing run. "
     "Start it in the background and wait for its notice."),
    (_files_that_may_be_missing,
     "These test files come from a variable or another command, and if that is empty the whole lane runs instead. Put the "
     "names in a file and use scripts/test.sh --files-from <file>, or write ${files:?no test files}."),
    (lambda run, call: run.runs_a_whole_lane() and not call["background"],
     "A whole lane takes longer than a foreground command may: start it with run_in_background, and follow it with "
     "`python scripts/lane_status.py --watch --every 25 --lane <name>` under the Monitor tool."),
    (lambda run, _call: any(s.startswith(("ALLWELL_TEST_GATE=0", "ALLWELL_TEST_GATE_HELD=")) for s in run.sets),
     "The test gate stays on: it is what keeps runs side by side from using up the container's memory."),
    (_outside_its_worktree,
     "An agent runs tests in its own worktree, not in the main checkout, whose files are someone else's: cd into your "
     "worktree first."),
    (lambda run, _call: run.name == "killall" or (
        run.name in ("pkill", "pgrep") and any(re.match(r"-\w*f|--full", w) for w in run.words[1:])),
     "Matching processes by their command line also finds the shell that asks, and other agents' runs. Use the process id: "
     "`python scripts/lane_status.py` prints a run's."),
    (lambda run, _call: run.name in ("rm", "rmdir", "find") and (run.name != "find" or "-delete" in run.words)
        and any(re.search(r"/tmp/(?:pytest-of-|aw-bt)|/allwell-test-gate", w) for w in run.words),
     "Never delete under /tmp/pytest-of-*, /tmp/aw-bt or the gate's folder: other runs are using them, and scripts/test.sh "
     "clears finished ones itself."),
    (_stash,
     "The stash is shared by every worktree, so a bare `git stash` or `git stash pop` can take another agent's work. Commit "
     "to a branch, or use `git stash push -m <tag>` and `git stash apply <sha>`."),
]


def refusal(call: dict) -> str | None:
    """Why the Bash call may not run, or ``None``."""
    given = call.get("tool_input") or {}
    state = {"agent_id": call.get("agent_id"), "project": os.environ.get("CLAUDE_PROJECT_DIR") or call.get("cwd") or ".",
             "directory": call.get("cwd") or ".", "background": bool(given.get("run_in_background"))}
    pending = commands(given.get("command") or "")
    while pending:
        run = Run(pending.pop(0))
        if run.name == "cd" and len(run.words) > 1:
            state["directory"] = os.path.join(state["directory"], run.words[1])
        elif run.name in ("bash", "sh") and "-c" in run.words[:-1]:
            pending = commands(run.words[run.words.index("-c") + 1]) + pending
        for broken, reason in RULES:
            if broken(run, state):
                return reason
    return None


def agent_refusal(call: dict) -> str | None:
    """Why an agent may not start yet, or ``None``."""
    given = call.get("tool_input") or {}
    if given.get("subagent_type") in _NEEDS_NO_WORKTREE:
        return None
    if given.get("isolation") not in ("worktree", "remote"):
        return ("Start this agent with isolation \"worktree\": agents that share a checkout run tests on, and commit, one "
                "another's half-finished files. An agent that only reads can be of type Explore.")
    loop = Path(os.environ.get("CLAUDE_PROJECT_DIR") or call.get("cwd") or ".") / "scripts" / "backup_loop.sh"
    if os.environ.get("CLAUDE_CODE_REMOTE") and loop.is_file():
        said = subprocess.run(["bash", str(loop), "--status"], capture_output=True, text=True, timeout=10).stdout
        if "loop running" not in said:
            return ("The backup loop is not running, so this agent's work would exist only in this container. Start it: "
                    "setsid nohup scripts/backup_loop.sh >/dev/null 2>&1 </dev/null &")
    return None


def main() -> int:
    try:
        call = json.load(sys.stdin)
        reason = agent_refusal(call) if call.get("tool_name") in ("Agent", "Task") else refusal(call)
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        print(f"check-command: let through unread ({exc})", file=sys.stderr)
        return 0
    if reason is None:
        return 0
    print(f"Not run (CLAUDE.md, .claude/hooks/check-command.py). {reason}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
