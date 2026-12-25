#!/usr/bin/env python
"""Connect this copy of All-Well's source to Claude: ``python scripts/connect_claude.py --allow <folder> [...]``.

Run it with the Python that runs ``allwell.py``. No built app is needed. It

1. makes a small environment of its own for the MCP server (``requirements-agent.txt``), beside All-Well's other files,
2. starts the server once as Claude will, All-Well included, so that what does not work is said here and not in a log,
3. adds the server to Claude Desktop's settings file, or with ``--claude-code`` to Claude Code's.

Of the settings file only the entry ``allwell`` is changed. The file as it was is kept beside it, and one that cannot be
read is left alone. ``--dry-run`` says what would be done and does nothing, and ``--remove`` takes the entry out again.

On Windows, Claude Desktop as it is installed today keeps its settings in its package's own folder, while its *Edit Config*
button has been reported to open another file, which it does not read. So every place it may read is written.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from util.bounded_run import run_bounded  # noqa: E402
from util.json_write import write_json_atomic  # noqa: E402
from util.state_dir import gui_state_dir  # noqa: E402

NAME = "allwell"
#: The entry's name before it was that one. Connecting and removing take it out, so that nobody has All-Well twice.
EARLIER = "all-well"
FILE = "claude_desktop_config.json"
BEFORE = ".before-all-well"
REQUIREMENTS = REPO / "requirements-agent.txt"
#: The MCP server's own Python must be this or newer.
LEAST = (3, 11)

#: Run by the server's Python: start the server as Claude does, and name its tools.
_TRY = """
import asyncio, json, sys
from mcp import Client, StdioServerParameters

async def main():
    entry = json.loads(sys.argv[1])
    server = StdioServerParameters(command=entry["command"], args=entry["args"], env=entry["env"])
    async with Client(server) as client:
        print(len((await client.list_tools()).tools))

asyncio.run(asyncio.wait_for(main(), 300))
"""


#: The same, then open the dataset of the second argument. All-Well loads its larger half only for that.
_OPEN = """
import asyncio, json, sys
from mcp import Client, StdioServerParameters

async def main():
    entry = json.loads(sys.argv[1])
    server = StdioServerParameters(command=entry["command"], args=entry["args"], env=entry["env"])
    async with Client(server) as client:
        while True:
            got = await client.call_tool("open_dataset", {"path": sys.argv[2]}, read_timeout_seconds=1200)
            if got.is_error or "loading" not in (got.structured_content or {}):
                break
        said = "\\n".join(getattr(part, "text", "") for part in got.content)
        print(json.dumps({"failed": bool(got.is_error), "said": said}))

asyncio.run(main())
"""


class CannotConnect(Exception):
    """Why it was not connected, in words for the person."""


# ── the server's own environment ────────────────────────────────────────────

def python_in(env: Path) -> Path:
    if os.name == "nt" and (env / "python.exe").is_file():
        return env / "python.exe"        # one that conda or mamba made
    return env / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def _version(command: list[str]) -> tuple[int, int] | None:
    try:
        said = run_bounded([*command, "-c", "import sys; print(*sys.version_info[:2])"], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=60, check=True).stdout.split()
        return int(said[0]), int(said[1])
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return None


_NO_PYTHON = ("The part that talks to Claude needs Python 3.11 or newer. None was found, and one could not be fetched. Install "
              "Python 3.12 from python.org, which can stand beside the Python that All-Well uses, and run this again")
#: uv trusts only the certificates it brings, so behind an office network or a virus scanner that signs traffic itself its
#: downloads fail with "invalid peer certificate". These make it trust what the computer trusts; the second is the older name.
_TRUST = {"UV_SYSTEM_CERTS": "1", "UV_NATIVE_TLS": "1"}
#: ``--skip-certificate-check``, for one run and the places it downloads from: conda, mamba, uv and pip each read their own.
#: Set for the commands this script starts and written nowhere, so nothing else on the computer stops checking.
_UNCHECKED = {"CONDA_SSL_VERIFY": "false", "MAMBA_SSL_VERIFY": "false",
              "UV_INSECURE_HOST": "github.com objects.githubusercontent.com release-assets.githubusercontent.com releases.astral.sh "
                                  "pypi.org files.pythonhosted.org",
              "PIP_TRUSTED_HOST": "pypi.org files.pythonhosted.org"}


def how_to_make(env: Path, uv: str | None = None) -> list[str] | None:
    """The command that makes an empty environment at *env* with a Python that is new enough.

    All-Well's own is often 3.10. Then another one on this computer is looked for, and then uv, which
    fetches one. ``None``: there is neither, and :func:`fetch_uv` comes first.

    Before uv comes the conda or mamba that made All-Well's own environment: what worked for that on this computer and its
    network, without an administrator, works for this.
    """
    candidates = [[sys.executable], *([["py", "-3"]] if os.name == "nt" else []),
                  *([name] for name in ("python3", "python3.13", "python3.12", "python3.11", "python"))]
    for command in candidates:
        found = shutil.which(command[0])
        if found and (_version([found, *command[1:]]) or (0, 0)) >= LEAST:
            return [found, *command[1:], "-m", "venv", str(env)]
    if uv is None and (conda := conda_command()):
        return [conda, "create", "--yes", "--quiet", "--prefix", str(env), "--channel", "conda-forge", "python=3.12", "pip"]
    uv = uv or shutil.which("uv")
    return [uv, "venv", "--seed", "--python", "3.12", str(env)] if uv else None


def conda_command() -> str | None:
    """The mamba or conda of the environment this runs in, if it is one of theirs."""
    prefix = Path(sys.prefix)
    if not (prefix / "conda-meta").is_dir():
        return None
    places = [os.environ.get("MAMBA_EXE"), os.environ.get("CONDA_EXE")]
    for root in (prefix, prefix.parent.parent):        # the base environment itself, or one in its folder "envs"
        places += [root / "Library/bin/mamba.exe", root / "Scripts/conda.exe", root / "bin/mamba", root / "bin/conda"]
    found = next((str(place) for place in places if place and Path(place).is_file()), None)
    return found or shutil.which("mamba") or shutil.which("conda")


def fetch_uv(env: Path, settings: dict[str, str] | None = None) -> str:
    """uv, installed beside *env* in a folder of its own, so that nothing is added to All-Well's environment."""
    place = env.with_name(env.name + "-uv")
    if not python_in(place).is_file():
        _run([sys.executable, "-m", "venv", str(place)], _NO_PYTHON)
    _run([str(python_in(place)), "-m", "pip", "install", "--quiet", "--disable-pip-version-check", "uv"], _NO_PYTHON, settings)
    return str(python_in(place).with_name("uv.exe" if os.name == "nt" else "uv"))


def make_environment(env: Path, tell=print, *, unchecked: bool = False) -> Path:
    """The Python of the server's environment, which is made or brought up to date. *unchecked*: see :data:`_UNCHECKED`."""
    settings = {**os.environ, **_TRUST, **(_UNCHECKED if unchecked else {})}
    if unchecked:
        tell("Downloading without checking certificates, for this run only")
    python = python_in(env)
    if not python.is_file() or (_version([str(python)]) or (0, 0)) < LEAST:
        if env.exists() and any(env.iterdir()):
            raise CannotConnect(f"{env} is there, but is not an environment that works. Delete it, or give another place with "
                                "--env, and run this again.")
        tell(f"Making the environment {env}")
        command = how_to_make(env)
        if command is None:
            tell("Fetching Python 3.12 for it, since this one is older than it needs. All-Well's own stays as it is")
            command = how_to_make(env, fetch_uv(env, settings))
        elif "--prefix" in command:
            tell(f"Fetching Python 3.12 for it with {Path(command[0]).stem}. All-Well's own environment stays as it is. This can take "
                 "some minutes")
        fetched = "--seed" in command
        _run(command, _NO_PYTHON if fetched else "The environment could not be made", settings)
        python = python_in(env)        # conda puts it elsewhere on Windows, which shows only now
    tell("Installing what the server needs")
    _run([str(python), "-m", "pip", "install", "--quiet", "--disable-pip-version-check", "-r", str(REQUIREMENTS)],
         "What the server needs could not be installed", settings)
    return python


def _run(command: list[str], otherwise: str, env: dict[str, str] | None = None) -> str:
    try:
        done = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace",
                              stdin=subprocess.DEVNULL, env=env)
    except OSError as exc:
        raise CannotConnect(f"{otherwise}: {exc}") from exc
    if done.returncode:
        raise CannotConnect(f"{otherwise}. It said:\n{(done.stderr or done.stdout).strip()[-3000:]}")
    return done.stdout


# ── what Claude is told ─────────────────────────────────────────────────────

def entry_for(python: Path, app_python: str, allowed: list[Path]) -> dict:
    """The server's entry in the settings. ``PYTHONPATH`` names the source, because Claude starts it in a folder of its own."""
    return {"command": str(python),
            "args": ["-m", "agent.mcp_server", "--app-python", app_python, "--allow", *map(str, allowed)],
            "env": {"PYTHONPATH": str(REPO)}}


def _outside_the_environment(entry: dict) -> dict[str, str]:
    """This process's variables without what an activated environment adds to ``PATH``: Claude does not start from that terminal."""
    home = Path(entry["args"][entry["args"].index("--app-python") + 1]).parent
    path = os.pathsep.join(p for p in os.environ.get("PATH", "").split(os.pathsep) if p and not Path(p).is_relative_to(home))
    return {**os.environ, "PATH": path}


def try_dataset(python: Path, entry: dict, dataset: str) -> tuple[bool, str]:
    """Open *dataset* as Claude would: whether it opened, and everything said on the way, a crash's stack included."""
    done = subprocess.run([str(python), "-c", _OPEN, json.dumps(entry), dataset], capture_output=True, text=True, encoding="utf-8",
                          errors="replace", stdin=subprocess.DEVNULL, env=_outside_the_environment(entry))
    try:
        answer = json.loads(done.stdout.strip().splitlines()[-1])
    except (IndexError, ValueError):
        answer = {"failed": True, "said": f"The try ended with code {done.returncode}."}
    return not answer["failed"], f"{done.stderr.strip()}\n{answer['said'] if answer['failed'] else 'It opened.'}".strip()


def try_it(python: Path, entry: dict) -> int:
    """How many tools the server offers. The part of All-Well that answers is started for it, and not what it loads for a dataset."""
    return int(_run([str(python), "-c", _TRY, json.dumps(entry)], "The server did not start",
                    env=_outside_the_environment(entry)).split()[-1])


# ── Claude Desktop's settings file ──────────────────────────────────────────

def settings_files() -> list[Path]:
    """Every file Claude Desktop may read its servers from on this computer.

    On Windows that depends on how it was installed: a packaged one is shown a copy of ``AppData`` of its own. So besides the
    places known, every file of that name that a Claude already keeps is one: writing to one too many does no harm.
    """
    if sys.platform == "darwin":
        folders = [Path.home() / "Library/Application Support/Claude"]
    elif os.name == "nt":
        roaming = Path(os.environ.get("APPDATA") or Path.home() / "AppData/Roaming")
        local = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local")
        packaged = [package / "LocalCache/Roaming/Claude" for package in sorted((local / "Packages").glob("*Claude*"))]
        folders = [*packaged, *(p for p in [roaming / "Claude"] if p.is_dir() or not packaged)]
        roots = [roaming, local, *(place.parents[1] / side for place in packaged for side in ("Roaming", "Local"))]
        folders += [kept.parent for root in roots for kept in sorted(root.glob(f"Claude*/{FILE}")) if kept.parent not in folders]
    else:
        folders = [Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "Claude"]
    return [folder / FILE for folder in folders]


def desktop_is_open() -> bool:
    """Whether a Claude is running. It may be Claude Code, whose program has the same name on Windows."""
    asked = ["tasklist", "/FI", "IMAGENAME eq claude.exe", "/NH"] if os.name == "nt" else ["pgrep", "-x", "Claude"]
    try:
        done = run_bounded(asked, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
    except (OSError, subprocess.SubprocessError):
        return False
    return "claude.exe" in done.stdout.lower() if os.name == "nt" else done.returncode == 0


def wait_until_closed(tell=print, ask=input) -> None:
    """Have the person quit Claude Desktop first: while it runs it writes its settings from memory, and an entry added is lost."""
    if not desktop_is_open():
        return
    where = "near the clock (it may be behind the ^ arrow)" if os.name == "nt" else "in the menu bar"
    tell(f"Claude Desktop seems to be open, and would write over the change. Quit it from its icon {where}: closing its window is "
         "not enough. If only Claude Code is open, go on.")
    if sys.stdin is not None and sys.stdin.isatty():
        with contextlib.suppress(EOFError):
            ask("Then press Enter here: ")


def read_settings(path: Path) -> dict:
    """What *path* holds. One that is not understood is refused, because writing it would lose what it holds."""
    if not path.exists() or not path.read_text(encoding="utf-8-sig").strip():
        return {}
    try:
        held = json.loads(path.read_text(encoding="utf-8-sig"))
    except ValueError as exc:
        raise CannotConnect(f"{path} is not valid JSON ({exc}), so it was left as it is. Correct it, and run this again.") from exc
    if not isinstance(held, dict) or not isinstance(held.get("mcpServers", {}), dict):
        raise CannotConnect(f"{path} is not laid out as Claude's settings are, so it was left as it is.")
    return held


def with_entry(held: dict, entry: dict | None) -> dict:
    """*held* with *entry* as this server's, or without one."""
    servers = {name: value for name, value in held.get("mcpServers", {}).items() if name not in (NAME, EARLIER)}
    if entry is not None:
        servers[NAME] = entry
    return {**held, "mcpServers": servers}


def write_settings(path: Path, entry: dict | None, tell=print) -> None:
    held = read_settings(path)
    new = with_entry(held, entry)
    had = {NAME, EARLIER} & set(held.get("mcpServers", {}))
    if new == held or (entry is None and not had):
        tell(f"Nothing to change in {path}")
        return
    if path.exists() and not had:       # else the file kept earlier is the one without it
        kept = path.with_name(path.name + BEFORE)
        shutil.copy2(path, kept)
        tell(f"Kept the settings as they were in {kept}")
    write_json_atomic(path, new)
    tell(f"{'Took All-Well out of' if entry is None else 'Added All-Well to'} {path}")


# ── what is wrong, when Claude has no All-Well tool ─────────────────────────

def log_files() -> list[Path]:
    """The logs Claude Desktop keeps of this server, newest last."""
    if sys.platform == "darwin":
        folders = [Path.home() / "Library/Logs/Claude"]
    else:
        folders = [path.parent / "logs" for path in settings_files()]
        if os.name == "nt":
            folders += [Path(os.environ.get(name) or "") / "Claude/logs" for name in ("APPDATA", "LOCALAPPDATA") if os.environ.get(name)]
    found = {log.resolve() for folder in folders for name in (NAME, EARLIER) for log in folder.glob(f"*{name}*.log")}
    return sorted(found, key=lambda log: log.stat().st_mtime)


def check(tell=print, dataset: str | None = None) -> bool:
    """Say what each settings file holds for All-Well, whether that starts, and what Claude logged of it. Changes nothing."""
    works = False
    tell(f"Claude is {'running' if desktop_is_open() else 'not running'}")
    for path in settings_files():
        tell(f"\n{path}")
        if not path.is_file():
            tell("  is not there")
            continue
        tell(f"  last written {datetime.fromtimestamp(path.stat().st_mtime):%Y-%m-%d %H:%M:%S}")
        try:
            servers = read_settings(path).get("mcpServers", {})
        except CannotConnect as exc:
            tell(f"  PROBLEM: {exc}")
            continue
        if EARLIER in servers:
            tell(f"  it has the earlier name, {EARLIER}. Connecting again renames it")
        entry = servers.get(NAME, servers.get(EARLIER))
        if entry is None:
            tell("  PROBLEM: it has no allwell in it")
            continue
        works = _check_entry(entry, tell, dataset) or works
    logs = log_files()
    if not logs:
        tell("\nClaude has logged nothing of All-Well, so it has not tried to start it")
    else:
        lines = logs[-1].read_text(encoding="utf-8", errors="replace").splitlines()
        tell(f"\nThe end of {logs[-1]}:\n" + "\n".join("  " + line[:400] for line in lines[-25:]))
    return works


def _check_entry(entry, tell, dataset: str | None) -> bool:
    try:
        python, given = Path(entry["command"]), list(map(str, entry["args"]))
        allowed = given[given.index("--allow") + 1:]
        given[given.index("--app-python") + 1], entry["env"]
    except (KeyError, TypeError, ValueError, IndexError):
        tell(f"  PROBLEM: allwell is not written as it should be: {json.dumps(entry)[:600]}")
        return False
    tell("  allwell may read: " + ", ".join(allowed))
    missing = [name for name in [str(python), *allowed] if not Path(name).exists()]
    for name in missing:
        tell(f"  PROBLEM: there is no {name}")
    if missing:
        return False
    try:
        tell(f"  OK: it starts, and offers {try_it(python, entry)} tools")
    except CannotConnect as exc:
        tell(f"  PROBLEM: {exc}")
        return False
    if dataset is None:
        return True
    tell("  Opening the dataset as Claude would. A large plate can take minutes")
    opened, said = try_dataset(python, entry, os.path.abspath(dataset))
    kept = gui_state_dir() / "open-check.txt"
    kept.write_text(said, encoding="utf-8")
    tell("  OK: it opened" if opened else "  PROBLEM: it did not open. The end of what was said:\n"
         + "\n".join("    " + line[:300] for line in said.splitlines()[-40:]) + f"\n  All of it is in {kept}")
    return opened


# ── Claude Code ─────────────────────────────────────────────────────────────

def _claude_code(*arguments: str) -> list[str]:
    claude = shutil.which("claude")
    if claude is None:
        raise CannotConnect("Claude Code's command, claude, was not found on this computer.")
    return [claude, "mcp", *arguments]


def write_claude_code(entry: dict | None, tell=print) -> None:
    there = [name for name in (NAME, EARLIER)
             if subprocess.run(_claude_code("get", name), capture_output=True, stdin=subprocess.DEVNULL).returncode == 0]
    for name in there:
        _run(_claude_code("remove", "--scope", "user", name), "Claude Code did not take the earlier entry out")
    if entry is not None:
        _run(_claude_code("add-json", "--scope", "user", NAME, json.dumps({"type": "stdio", **entry})),
             "Claude Code did not take the server")
    tell("Added All-Well to Claude Code" if entry is not None else "Took All-Well out of Claude Code" if there
        else "All-Well was not in Claude Code")


# ── the command ─────────────────────────────────────────────────────────────

def _allowed(names: list[str]) -> list[Path]:
    folders = [Path(name).expanduser().resolve() for name in names]
    for folder in folders:
        if not folder.is_dir():
            raise CannotConnect(f"--allow: {folder} is not a folder.")
    return folders


def connect(args: argparse.Namespace, tell=print) -> None:
    files = [] if args.claude_code else settings_files()
    if args.remove:
        for path in files:
            tell(f"Would take All-Well out of {path}") if args.dry_run else write_settings(path, None, tell)
        if args.claude_code:
            tell("Would take All-Well out of Claude Code") if args.dry_run else write_claude_code(None, tell)
        return
    if not args.allow:
        raise CannotConnect("Say which folders Claude may work in, with --allow. It can read everything in them.")
    allowed = _allowed(args.allow)
    for path in files:
        read_settings(path)         # before anything is installed
    if args.claude_code:
        _claude_code()
    env = Path(args.env).expanduser().resolve()
    entry = entry_for(python_in(env), os.path.abspath(args.app_python), allowed)
    if args.dry_run:
        tell(f"Would make or update the environment {env}, try the server, and add to "
            f"{'Claude Code' if args.claude_code else ' and '.join(map(str, files))}:")
        tell(json.dumps({"mcpServers": {NAME: entry}}, indent=2))
        return
    python = make_environment(env, tell, unchecked=args.skip_certificate_check)
    entry = entry_for(python, os.path.abspath(args.app_python), allowed)        # where it is shows only once it is made
    tell("Starting All-Well once to try it. This can take a minute")
    tell(f"It works: {try_it(python, entry)} tools are offered")
    if files:
        wait_until_closed(tell)
    for path in files:
        write_settings(path, entry, tell)
    for path in files:
        if read_settings(path).get("mcpServers", {}).get(NAME) != entry:
            raise CannotConnect(f"Something wrote over {path} at once. Quit Claude Desktop completely and run this again.")
    if args.claude_code:
        write_claude_code(entry, tell)
    tell("Claude can read everything in: " + ", ".join(map(str, allowed)))
    tell("Start a new Claude Code session to use it." if args.claude_code else
         "Now open Claude Desktop, and ask it: Which All-Well tools do you have? If it has none, quit it completely, run this "
         "again, and look under Settings, Desktop app, Extensions, Manage, whether allwell is listed.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Connect this copy of All-Well's source to Claude. Run it with the Python that "
                                                 "runs allwell.py.")
    parser.add_argument("--allow", nargs="+", metavar="FOLDER", help="the folders Claude may work in")
    parser.add_argument("--claude-code", action="store_true", help="connect Claude Code instead of Claude Desktop")
    parser.add_argument("--app-python", default=sys.executable, metavar="PYTHON",
                        help="the Python that runs allwell.py, when it is not the one running this")
    parser.add_argument("--env", default=str(gui_state_dir() / "agent-env"), metavar="FOLDER",
                        help="where to keep the server's own environment (default: %(default)s)")
    parser.add_argument("--skip-certificate-check", action="store_true",
                        help="download without checking who is at the other end, for this run only. For a network whose own "
                             "certificate the downloads do not accept")
    parser.add_argument("--dry-run", action="store_true", help="say what would be done, and do nothing")
    parser.add_argument("--check", action="store_true", help="say what Claude Desktop's settings hold for All-Well, whether it "
                                                              "starts, and what Claude logged of it, and change nothing")
    parser.add_argument("--dataset", metavar="FOLDER", help="with --check: also open this dataset as Claude would")
    parser.add_argument("--remove", action="store_true", help="take All-Well out of Claude's settings again")
    args = parser.parse_args(argv)
    try:
        if args.check:
            return 0 if check(dataset=args.dataset) else 1
        connect(args)
    except CannotConnect as exc:
        print(f"Not connected. {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
