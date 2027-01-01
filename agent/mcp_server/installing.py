"""What All-Well's source needs to run on this computer: what is there, what is missing, and putting it there.

For a copy of the source. An installed app carries all of it. Two halves, both of the standard library alone, because they run
where nothing else is there yet:

* **Looking.** :func:`missing` in the Python it is asked in, and :func:`look` in another one. Nothing is imported or changed.
* **Installing.** ``python -m agent.mcp_server.installing``, by hand or started by the MCP server once the person approved it.
  It makes an environment of its own, ``allwell-env`` in All-Well's local folder, and installs :data:`BASE` and
  ``requirements.txt`` into it. Everything it fetches is named here and in that file: an agent passes no package, address or
  command. The Python the person has is read and never changed. The state is kept beside the environment, so that a server started
  later finds what an earlier one began, and a second start goes on with a half-made environment.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

from agent.mcp_server.detach import detached_kwargs

REPO = Path(__file__).resolve().parents[2]
REQUIREMENTS = REPO / "requirements.txt"
#: Whether this is a copy of the source. The extension brings only the server, and there the person installs the app.
HAS_SOURCE = REQUIREMENTS.is_file()

#: What the app cannot start or open a dataset without, as the module it imports: the package.
NEEDED = {"numpy": "numpy", "pandas": "pandas", "scipy": "scipy", "skimage": "scikit-image", "matplotlib": "matplotlib", "PIL": "pillow",
          "tifffile": "tifffile", "PySide6": "PySide6", **({"tomli": "tomli"} if sys.version_info < (3, 11) else {})}
#: What one part of the app needs, and that part.
PARTS = {"imagecodecs": ("imagecodecs", "reading compressed images"), "pyarrow": ("pyarrow", "tracking, and opening a dataset quickly"),
         "duckdb": ("duckdb", "tracking"), "openpyxl": ("openpyxl", "plate maps in Excel files"), "nd2": ("nd2", "converting ND2 files"),
         "umap": ("umap-learn", "UMAP plots"), "sklearn": ("scikit-learn", "PCA and UMAP plots"), "vispy": ("vispy", "the 3-D view"),
         "torch": ("torch", "finding cells with Cellpose on this computer"),
         "cellpose": ("cellpose", "finding cells with Cellpose on this computer"),
         "tensorflow": ("tensorflow", "finding cells with StarDist on this computer"),
         "stardist": ("stardist", "finding cells with StarDist on this computer")}

#: Installed before ``requirements.txt``, which does not name them. README, *Running from source*, installs the same ones.
BASE = ("setuptools==69.5.1", "wheel", "numpy>=1.24,<1.25", "scipy<1.14", "scikit-image<0.25", "matplotlib<3.10", "pillow", "imageio", "h5py")
#: TensorFlow 2.13 and numba 0.57 have no build for a newer one.
PYTHON = "3.10"
#: Measured on Linux, where the packages for an NVIDIA card are most of it. Windows and macOS need less.
DOWNLOAD_GB, DISK_GB = 3.4, 7.4

#: uv trusts only the certificates it brings, so behind an office network or a virus scanner that signs traffic itself its
#: downloads fail with "invalid peer certificate". These make it trust what the computer trusts; the second is the older name.
TRUST = {"UV_SYSTEM_CERTS": "1", "UV_NATIVE_TLS": "1"}
#: ``--skip-certificate-check``, for one run and the places it downloads from: conda, mamba, uv and pip each read their own.
#: Set for the commands started here and written nowhere, so nothing else on the computer stops checking. Only a person at a
#: terminal can ask for it: no tool of the server does.
UNCHECKED = {"CONDA_SSL_VERIFY": "false", "MAMBA_SSL_VERIFY": "false",
             "UV_INSECURE_HOST": "github.com objects.githubusercontent.com release-assets.githubusercontent.com releases.astral.sh "
                                 "pypi.org files.pythonhosted.org",
             "PIP_TRUSTED_HOST": "pypi.org files.pythonhosted.org"}

RUNNING, DONE, FAILED = "running", "done", "failed"


class CannotInstall(Exception):
    """Why it was not installed, in words for the person."""


# ── looking ─────────────────────────────────────────────────────────────────

def missing(modules=NEEDED) -> list[str]:
    """The packages of *modules* that this Python does not have. Finds them without importing them."""
    return [NEEDED[m] if m in NEEDED else PARTS[m][0] for m in modules if importlib.util.find_spec(m) is None]


def look(python: str) -> dict | None:
    """What *python* has: its version, the packages it lacks and the parts that need them. ``None`` when it does not run."""
    # start-up: the extension's bundle holds agent/mcp_server and no util
    from util.bounded_run import run_bounded

    code = ("import json, sys; sys.path.insert(0, sys.argv[1]); from agent.mcp_server import installing as i; "
            "print(json.dumps({'python': '%d.%d.%d' % sys.version_info[:3], 'missing': i.missing(), 'parts': i.missing(i.PARTS)}))")
    try:
        done = run_bounded([python, "-c", code, str(REPO)], capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=60, stdin=subprocess.DEVNULL, **quietly())
        return json.loads(done.stdout.strip().splitlines()[-1])
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return None


def needed_for(package: str) -> str:
    return next((part for name, part in PARTS.values() if name == package), "starting All-Well")


def quietly() -> dict:
    """``subprocess`` keywords that keep a console window from flashing up on Windows."""
    return {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)} if os.name == "nt" else {}


# ── where it goes ───────────────────────────────────────────────────────────

def home() -> Path:
    # start-up: the extension's bundle holds agent/mcp_server and no util
    from util.state_dir import gui_state_dir        # of the source, which is there whenever something can be installed

    return Path(gui_state_dir())


def _state_file() -> Path:
    return home() / "allwell-install.json"


def log_file() -> Path:
    return home() / "allwell-install.log"


def state() -> dict:
    """What the last install said of itself, or ``{}``. One that says it is running and has gone is given as failed."""
    try:
        held = json.loads(_state_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(held, dict):
        return {}
    if held.get("state") == RUNNING:
        # start-up: the extension's bundle holds agent/mcp_server and no util
        from util.process_identity import still_running

        if not still_running(int(held.get("pid") or 0), held.get("began")):
            return {**held, "state": FAILED, "error": "It stopped before it was done, as when the computer was restarted."}
    return held


def _keep(**facts) -> None:
    path, new = _state_file(), _state_file().with_suffix(".new")
    new.write_text(json.dumps(facts, indent=1), encoding="utf-8")
    os.replace(new, path)


def installed_python() -> str | None:
    """The Python of an install that was finished, if it is still there."""
    held = state() if HAS_SOURCE else {}
    python = held.get("python") or ""
    return python if held.get("state") == DONE and Path(python).is_file() else None


def python_in(env: Path) -> Path:
    if os.name == "nt" and (env / "python.exe").is_file():
        return env / "python.exe"        # one that conda or mamba made
    return env / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def the_environment() -> Path:
    """Where it goes: ``allwell-env``, or the next number when that is there and has no Python that could be gone on with.
    Nothing is deleted to make room."""
    for n in range(1, 100):
        env = home() / ("allwell-env" if n == 1 else f"allwell-env-{n}")
        if python_in(env).is_file() or not env.exists() or not any(env.iterdir()):
            return env
    raise CannotInstall(f"{home()} has too many folders named allwell-env. Delete those you do not use.")


def conda_beside(prefix: Path) -> str | None:
    """The mamba or conda that made the environment at *prefix*, if it is one of theirs."""
    if not (prefix / "conda-meta").is_dir():
        return None
    places = [os.environ.get("MAMBA_EXE"), os.environ.get("CONDA_EXE")]
    for root in (prefix, prefix.parent.parent):        # the base environment itself, or one in its folder "envs"
        places += [root / "Library/bin/mamba.exe", root / "Scripts/conda.exe", root / "bin/mamba", root / "bin/conda"]
    found = next((str(place) for place in places if place and Path(place).is_file()), None)
    return found or shutil.which("mamba") or shutil.which("conda")


# ── installing ──────────────────────────────────────────────────────────────

def _prefix_of(python: Path) -> Path:
    return python.parent if (python.parent / "conda-meta").is_dir() else python.parent.parent


def _is_right(command: list[str]) -> bool:
    # start-up: the extension's bundle holds agent/mcp_server and no util
    from util.bounded_run import run_bounded

    try:
        said = run_bounded([*command, "-c", "import sys; print('%d.%d' % sys.version_info[:2])"], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=60, stdin=subprocess.DEVNULL, **quietly()).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return False
    return said == PYTHON


def how_to_make(env: Path, app_python: str | None) -> tuple[list[str], str] | None:
    """The command that makes an environment with Python 3.10 at *env*, and what does it. ``None``: uv has to be fetched first.

    The conda or mamba that made the person's own environment first: what worked for that on this computer and its network works
    for this."""
    if app_python and (conda := conda_beside(_prefix_of(Path(app_python)))):
        return ([conda, "create", "--yes", "--quiet", "--prefix", str(env), "--channel", "conda-forge", f"python={PYTHON}", "pip"],
                Path(conda).stem)
    for command in ([app_python], ["py", f"-{PYTHON}"], [f"python{PYTHON}"]):
        found = shutil.which(command[0]) if command[0] else None
        if found and _is_right([found, *command[1:]]):
            return [found, *command[1:], "-m", "venv", str(env)], "the Python 3.10 on this computer"
    uv = shutil.which("uv")
    return ([uv, "venv", "--seed", "--python", PYTHON, str(env)], "uv") if uv else None


def _run(command: list[str], settings: dict[str, str], log) -> None:
    log.write(f"\n$ {subprocess.list2cmdline(command)}\n".encode())
    log.flush()
    try:
        done = subprocess.run(command, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, env=settings, cwd=home(), **quietly())
    except OSError as exc:
        raise CannotInstall(f"{command[0]} could not be started: {exc}") from exc
    if done.returncode:
        raise CannotInstall(_why(log_file()))


def _why(log: Path) -> str:
    """The end of *log* in a sentence or two, with what helps for the one failure that a network causes."""
    lines = [line.strip() for line in log.read_text(encoding="utf-8", errors="replace").splitlines()[-60:] if line.strip()]
    errors = [line for line in lines if re.search(r"error|failed|no space", line, re.I)]
    said = " ".join((errors or lines)[-3:])[-900:]
    if re.search(r"certificate", "\n".join(lines), re.I):
        said += (" The network puts a certificate of its own in the way. The person can ask their IT department for it, or, on a network they trust, "
                 f"run this themselves in a terminal, in the folder {REPO}: python -m agent.mcp_server.installing --skip-certificate-check")
    return said


def install(app_python: str | None = None, *, unchecked: bool = False, tell=print) -> Path:
    """Make the environment and fill it. Returns its Python. Raises :class:`CannotInstall`, which the state then says too."""
    # start-up: the extension's bundle holds agent/mcp_server and no util
    from util.process_identity import process_started

    env = the_environment()
    facts = {"state": RUNNING, "pid": os.getpid(), "began": process_started(os.getpid()), "since": time.time(), "folder": str(env)}
    settings = {**os.environ, **TRUST, **(UNCHECKED if unchecked else {}), "PYTHONUTF8": "1"}
    pip = ["-m", "pip", "install", "--disable-pip-version-check", "--no-input", "--progress-bar", "off"]

    def step(number: int, words: str) -> None:
        tell(f"{number} of 4: {words}")
        _keep(**facts, step=number, steps=4, doing=words)

    with open(log_file(), "wb") as log:
        try:
            step(1, "making an environment with Python 3.10")
            if not python_in(env).is_file():
                made = how_to_make(env, app_python)
                if made is None:
                    place = env.with_name("allwell-env-uv")
                    _run([sys.executable, "-m", "venv", str(place)], settings, log)
                    _run([str(python_in(place)), *pip, "uv"], settings, log)
                    uv = python_in(place).with_name("uv.exe" if os.name == "nt" else "uv")
                    made = [str(uv), "venv", "--seed", "--python", PYTHON, str(env)], "uv"
                _run(made[0], settings, log)
            python = python_in(env)
            step(2, "installing what the other packages are built on")
            _run([str(python), *pip, *BASE], settings, log)
            step(3, "downloading and installing All-Well's packages, which is most of the work")
            _run([str(python), *pip, "--no-build-isolation", "-r", str(REQUIREMENTS)], settings, log)
            step(4, "looking whether everything is there")
            found = look(str(python))
            if found is None or found["missing"]:
                raise CannotInstall("The packages were installed, and still missing is: "
                                    + ", ".join(found["missing"] if found else ["a Python that runs"]) + ".")
        except (CannotInstall, OSError) as exc:
            _keep(**{**facts, "state": FAILED, "error": str(exc)})
            raise CannotInstall(str(exc)) from exc
    _keep(**{**facts, "state": DONE, "python": str(python), "took_minutes": round((time.time() - facts["since"]) / 60, 1)})
    return python


def start(app_python: str | None) -> None:
    """Install in a process of its own, which outlives this one. Raises :class:`CannotInstall` when one is at it."""
    if state().get("state") == RUNNING:
        raise CannotInstall("It is being installed already.")
    free = shutil.disk_usage(home()).free / 1e9
    if free < DISK_GB + 2:
        raise CannotInstall(f"There is too little room: {home()} has {free:.0f} GB free, and this takes up to {DISK_GB} GB.")
    command = [sys.executable, "-m", "agent.mcp_server.installing", *(["--app-python", app_python] if app_python else [])]
    child = subprocess.Popen(command, cwd=REPO, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **detached_kwargs())
    until = time.monotonic() + 15
    while time.monotonic() < until:        # until it has said so itself, so that the next look at it finds it
        if state().get("pid") == child.pid:
            return
        if child.poll() is not None:
            break
        time.sleep(0.05)
    raise CannotInstall(f"The install did not start (code {child.poll()}).")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m agent.mcp_server.installing",
                                     description="Install what All-Well's source needs into an environment of its own.")
    parser.add_argument("--app-python", default=sys.executable, help="the Python All-Well has been run with, which is not changed: the "
                        "mamba or conda that made it is used for this too")
    parser.add_argument("--skip-certificate-check", action="store_true", help="download without checking who is at the other end, for this "
                        "run only, on a network you trust")
    args = parser.parse_args(argv)
    try:
        if state().get("state") == RUNNING:
            raise CannotInstall("It is being installed already.")
        print(f"This can take half an hour. All that is said on the way is in {log_file()}")
        python = install(args.app_python, unchecked=args.skip_certificate_check)
    except CannotInstall as exc:
        print(f"Not installed. {exc}", file=sys.stderr)
        return 1
    print(f"Installed. All-Well's Python is now {python}. Quit Claude Desktop completely and open it again.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
