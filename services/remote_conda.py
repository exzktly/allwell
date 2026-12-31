"""How a command is built to run inside the remote's conda environment.

Extracted from ``services/remote_runner.py`` because it is a self-contained
cluster with one job, and the module it came from is under a line budget that
only moves down. Callers import from here.

The job is one question asked in four places — the single-run launch, the
batched driver, the scheduler handoff and the pre-flight probe — and the
answer has to be identical in all four or a run starts under the wrong
interpreter and fails somewhere with no traceback. It is: given a host's
``remote_python``, which conda environment does the pipeline run in, is it
named or is it an absolute prefix, what ``conda run`` argv does that produce,
and what shell guard proves it exists before anything is launched into it.

Qt-free and ``review``-free, like everything under ``services/``. It depends
on ``remote_transport._remote_quote`` and nothing else in this package, which
is what lets it sit below ``remote_runner`` rather than beside it.
"""

from __future__ import annotations

import re
from pathlib import PurePosixPath

from services.remote_config import DEFAULT_CONDA_ENV, DEFAULT_REMOTE_PYTHON
from services.remote_transport import AW_PREFIX_ARG, _remote_quote


# v5.2.13: bash snippet that locates conda.sh wherever conda is
# installed (``$HOME/miniforge3`` for bootstrap-managed installs OR
# whatever ``conda info --base`` reports for pre-existing system
# condas) and sources it. Mirrors the discovery logic in
# ``services/remote_bootstrap.py`` so the runner doesn't care which path
# bootstrap actually used.
#
# Why ``conda run --no-capture-output -n <env>`` rather than the old
# hard-coded ``host.remote_python``: on hosts where the bootstrap
# found a pre-existing system conda (HPC module, ``/opt/conda``,
# etc.) the env lives somewhere like ``/opt/conda/envs/allwell``, not
# under ``~/miniforge3``. The hard-coded path then exits 127 — the
# v5.2.12 user hit exactly this. ``conda run`` resolves the python
# from inside the env so it works regardless of conda's install
# location.
_CONDA_ACTIVATE_SNIPPET = (
    'CONDA_SH=""; '
    'if [ -f "$HOME/miniforge3/etc/profile.d/conda.sh" ]; then '
    'CONDA_SH="$HOME/miniforge3/etc/profile.d/conda.sh"; '
    'elif command -v conda >/dev/null 2>&1; then '
    '_base=$(conda info --base 2>/dev/null); '
    '[ -n "$_base" ] && [ -f "$_base/etc/profile.d/conda.sh" ] '
    '&& CONDA_SH="$_base/etc/profile.d/conda.sh"; '
    'fi; '
    'if [ -z "$CONDA_SH" ]; then '
    'echo "[remote] ERROR: cannot find conda.sh on remote" >&2; '
    'exit 127; '
    'fi; '
    '. "$CONDA_SH"'
)


def _conda_run_prefix(env_name: str = DEFAULT_CONDA_ENV) -> list[str]:
    """Argv prefix that runs the following command inside conda env
    ``env_name``. ``--no-capture-output`` makes stdout/stderr stream
    through unchanged so the existing progress parser keeps working."""
    return ["conda", "run", "--no-capture-output", "-n", env_name]


# How the pipeline's conda environment is named on the remote: either by env
# *name* (``conda run -n allwell``, resolved through conda's own envs dirs) or
# by absolute *prefix* (``conda run -p /path/to/env``).
EnvSelector = tuple[str, str]

DEFAULT_ENV_SELECTOR: EnvSelector = ("name", DEFAULT_CONDA_ENV)


def _conda_env_selector(remote_python: str) -> tuple[EnvSelector, str]:
    """Resolve a host's ``remote_python`` to a ``conda run`` selector.

    Returns the selector plus a warning to show the user (empty when there is
    nothing to say).

    The Remotes dialog offers a **Remote python** field, and the run path used
    to ignore it entirely — every run was hard-coded to ``conda run -n allwell``
    no matter what the host was configured with. A user who pointed that field
    at a different environment (which is the only reason to touch it) got their
    setting silently dropped and the run died on the remote with conda's own
    ``EnvironmentLocationNotFound: not a conda environment``, naming a path they
    had never configured. The field is honoured here instead.

    Left at its default the field is only a *placeholder*, not a fact — the
    bootstrap creates the env inside whichever conda it found, which on a host
    with a pre-existing system conda is not under ``~/miniforge3``. So the
    default keeps the name selector and lets conda resolve it, which is what
    makes a system-conda install work at all.

    A value that is not shaped like ``<env>/bin/python`` cannot name an
    environment; rather than guess, the name selector is kept and the caller is
    told the setting was not usable.
    """
    value = (remote_python or "").strip()
    if not value or value == DEFAULT_REMOTE_PYTHON:
        return DEFAULT_ENV_SELECTOR, ""
    path = PurePosixPath(value)
    if path.parent.name == "bin" and path.name.startswith("python"):
        return ("prefix", str(path.parent.parent)), ""
    return DEFAULT_ENV_SELECTOR, (
        f"configured Remote python {value!r} is not shaped like "
        f"'<env>/bin/python', so it cannot name a conda environment; "
        f"falling back to the env named {DEFAULT_CONDA_ENV!r}"
    )


def _conda_run_prefix_for(selector: EnvSelector) -> list[str]:
    """``conda run`` argv prefix for *selector* (``-n name`` or ``-p prefix``; for ``prefer``, the prefix the env
    guard resolved on the remote, ``"$AW_PREFIX"``)."""
    kind, value = selector
    if kind == "prefer":
        return ["conda", "run", "--no-capture-output", "-p", AW_PREFIX_ARG]
    return ["conda", "run", "--no-capture-output",
            "-p" if kind == "prefix" else "-n", value]


#: The env a Cellpose run uses when the host has it (``services.remote_bootstrap.CELLPOSE_ENV_NAME``): a Torch new
#: enough to run Cellpose-SAM in bfloat16, which the ``allwell`` env cannot hold beside TensorFlow 2.13.
CELLPOSE_CONDA_ENV = "allwell-cellpose"
#: ``--segmentation_method`` values that run Cellpose (``pipeline.parallelism.CELLPOSE_METHODS``).
_CELLPOSE_METHODS = ("cellpose", "cellpose_labelfree")


def runs_tracking(argv) -> bool:
    """Whether a pipeline argv tracks the cells of each finished well: ``--track`` is in it."""
    return any(str(a) == "--track" or str(a).startswith("--track=") for a in argv)


#: What a run's ``track`` says besides ``True``: it tracks a whole volume, so its host needs the self-test's 3-D case too.
TRACK_VOLUME = "volume"


def tracking_need(argv) -> bool | str:
    """``False`` for a run that does not track, :data:`TRACK_VOLUME` for one that tracks a ``--z_handling volume`` run, ``True``
    for any other tracked run: the value the launch guard's ``track`` takes."""
    if not runs_tracking(argv):
        return False
    return TRACK_VOLUME if _flag_value(argv, "--z_handling") == "volume" else True


def _flag_value(argv, flag: str) -> str | None:
    """The value of ``--flag value`` or ``--flag=value`` in *argv* (the first one), or ``None`` when absent or valueless."""
    words = [str(a) for a in argv]
    for i, word in enumerate(words):
        if word == flag:
            return words[i + 1] if i + 1 < len(words) else None
        if word.startswith(flag + "="):
            return word.split("=", 1)[1]
    return None


def runs_cellpose(argv) -> bool:
    """Whether a pipeline argv segments with Cellpose: a nanowell run (its count is Cellpose's), or a Cellpose method."""
    words = [str(a) for a in argv]
    if "--nanowell_format" in words or any(a.startswith("--nanowell_format=") for a in words):
        return True
    return _flag_value(words, "--segmentation_method") in _CELLPOSE_METHODS


def describe_env(selector: EnvSelector) -> str:
    """*selector* for the run log: ``name allwell``, ``prefix /path``, or which env ``prefer`` picks from."""
    kind, value = selector
    if kind == "prefer":
        first, second = value.split()
        return f"{first} where the host has it, else {second}"
    return f"{kind} {value}"


def cellpose_env_selector(base: EnvSelector, argv) -> EnvSelector:
    """The env a run with *argv* uses: for a Cellpose run on a host left at the default env, ``prefer`` — the Cellpose
    env where the remote has it, ``allwell`` where it does not (decided by the guard on the remote, so a host not yet
    bootstrapped for it still runs, in float32); otherwise *base*. A host whose Remote python names an env keeps it:
    that is an explicit choice, and nothing here can know what that env holds."""
    if base != DEFAULT_ENV_SELECTOR or not runs_cellpose(argv):
        return base
    return ("prefer", f"{CELLPOSE_CONDA_ENV} {DEFAULT_CONDA_ENV}")


#: What the pipeline imports at module scope, through every first-party module
#: ``process_microscopy`` imports at module scope — so an env that cannot import
#: one of these cannot start a run at all — plus ``imagecodecs``, which
#: ``tifffile`` loads to decode a compressed TIFF and which is the module that
#: broke in the field (an installed-but-unimportable build after numpy moved).
#: ``tests/test_remote_env_readiness.py`` holds the roster against the source.
PIPELINE_IMPORTS: tuple[str, ...] = (
    "numpy", "scipy", "skimage", "tifffile", "imageio", "imagecodecs",
)
#: What a Cellpose run additionally imports in the ``allwell-cellpose`` env.
CELLPOSE_IMPORTS: tuple[str, ...] = ("cellpose", "torch", "pandas")
#: What the tracking step additionally imports in that env, beyond what ``PIPELINE_IMPORTS`` and ``CELLPOSE_IMPORTS``
#: already probe. ``geff`` is the module the step writes its graph file with; it is not in
#: ``services.remote_bootstrap.TRACKING_REQUIRED_IMPORTS`` because it has no requirement line of its own and arrives as
#: a dependency of Trackastra, so the install probe (which checks what the requirements file pins) does not name it,
#: while readiness checks everything the step imports. That it imports under this name is to confirm on a real host.
TRACKING_IMPORTS: tuple[str, ...] = ("trackastra", "motile", "geff")
#: The self-test's marker, in the env's prefix (so removing the env removes it); written by ``pipeline.tracking``.
TRACK_SELFTEST_MARKER = ".allwell_track_selftest"
#: The distributions whose installed versions the marker must name, and match, for the env to be ready.
TRACK_MARKER_DISTS: tuple[str, ...] = ("trackastra", "motile", "torch")
#: The self-test's 3-D case (``pipeline.tracking.SELFTEST_VOLUME_MODE``), which a host must have passed to track a whole volume.
TRACK_VOLUME_SELFTEST_MODE = "volume"

#: Imports each module named on its command line, in order, and on the first
#: that fails prints ``module: ExceptionType: message`` and exits 1. Importing,
#: not ``importlib.util.find_spec``: a module that is present but cannot be
#: imported — a compiled extension built against another numpy — is found by
#: ``find_spec`` and then kills the run on its first ``import``. No quotes,
#: dollar signs or backslashes: it is embedded in a double-quoted shell string,
#: inside a single-quoted one.
_IMPORT_PROBE_PY = (
    "import importlib, sys\n"
    "for m in sys.argv[1:]:\n"
    "    try:\n"
    "        importlib.import_module(m)\n"
    "    except BaseException as e:\n"
    "        print(m + chr(58), type(e).__name__ + chr(58), str(e).strip()[:300])\n"
    "        sys.exit(1)\n"
)


# Shell helpers for locating and validating a conda env on the remote. Shared
# with ``services/remote_bootstrap.py`` so the runner's pre-launch check and the
# bootstrap's create-or-skip decision cannot disagree about whether an
# environment exists — the state where they *did* disagree is the one that
# stranded users (see :func:`_conda_env_guard`).
#
# Validity is conda's own test, ``is_conda_environment()``: a prefix is an
# environment iff it holds ``conda-meta/history``. A directory without that file
# is not an environment no matter what it contains, and conda refuses both to
# run in it and to create over it.
#
# Readiness is more than validity: the bootstrap creates an env, then
# pip-installs into it detached, and that install can fail, still be running,
# or have left a module that will not import. ``aw_env_ready`` asks all three,
# reading the install's own markers (``.<tag>_failed`` / ``.<tag>_running`` in
# ``~/.allwell-staging``, ``services/remote_bootstrap.pip_install_script``) and
# then importing what the pipeline needs; it leaves the reason in
# ``AW_NOT_READY``. A ``.<tag>_running`` pid is only checked with ``kill -0``,
# which on a compute node cannot see a login node's process — the import probe
# is what catches a half-finished install there.
CONDA_ENV_SHELL_HELPERS = r"""
aw_env_prefix() {
    conda env list 2>/dev/null | awk -v n="$1" '$1 == n { print $NF }' | head -1
}
aw_env_is_valid() {
    [ -n "$1" ] && [ -f "$1/conda-meta/history" ]
}
aw_env_ready() {
    AW_NOT_READY=""
    _aw_p="$1"; _aw_tag="$2"; shift 2
    if ! aw_env_is_valid "$_aw_p"; then
        AW_NOT_READY="it is not a conda environment"; return 1
    fi
    _aw_st="$HOME/.allwell-staging"
    if [ -n "$_aw_tag" ] && [ -f "$_aw_st/.${_aw_tag}_failed" ]; then
        AW_NOT_READY="the last pip install into it failed (its log is ~/.allwell-staging/.${_aw_tag}_install.log)"
        return 1
    fi
    if [ -n "$_aw_tag" ] && [ -f "$_aw_st/.${_aw_tag}_running" ] && kill -0 "$(cat "$_aw_st/.${_aw_tag}_running" 2>/dev/null)" 2>/dev/null; then
        AW_NOT_READY="a pip install into it is still running"
        return 1
    fi
    _aw_why="$("$_aw_p/bin/python" -c "__IMPORT_PROBE_PY__" "$@" 2>/dev/null)"
    _aw_rc=$?
    if [ "$_aw_rc" -ne 0 ]; then
        AW_NOT_READY="its python cannot import what the pipeline needs (${_aw_why:-python exited $_aw_rc})"
        return 1
    fi
    return 0
}
aw_cellpose_env_ready() {
    # Ready for a Cellpose run: everything the pipeline imports, plus Cellpose and Torch, and no live or failed
    # install of the env (the pip_cellpose markers).
    aw_env_ready "$1" pip_cellpose __PIPELINE_IMPORTS__ __CELLPOSE_IMPORTS__
}
aw_env_stale_dir() {
    for _c in "$HOME/.conda/envs/$1" "$(conda info --base 2>/dev/null)/envs/$1"; do
        if [ -d "$_c" ] && [ ! -f "$_c/conda-meta/history" ]; then
            printf '%s\n' "$_c"
            return 0
        fi
    done
    return 1
}
""".replace("__IMPORT_PROBE_PY__", _IMPORT_PROBE_PY) \
    .replace("__PIPELINE_IMPORTS__", " ".join(PIPELINE_IMPORTS)) \
    .replace("__CELLPOSE_IMPORTS__", " ".join(CELLPOSE_IMPORTS))


#: Compares the self-test marker with what is installed. ``argv[1]`` is the marker path, ``argv[2]`` the key holding a
#: ``{distribution: version}`` map, ``argv[3:]`` the distributions. Prints one reason and exits 1 when the marker is
#: missing or unreadable, when a distribution is not installed, or on the first version that differs from the one the
#: self-test passed on; exits 0 otherwise. It is embedded in a double-quoted shell string, so it holds no double
#: quote, dollar sign, backslash or backtick (single quotes are safe there).
_TRACK_MARKER_PY = (
    "import importlib.metadata as m, json, sys\n"
    "try:\n"
    "    rec = json.load(open(sys.argv[1]))[sys.argv[2]]\n"
    "    rec.get\n"
    "except BaseException:\n"
    "    print('no self-test marker')\n"
    "    sys.exit(1)\n"
    "for w in [a[1:] for a in sys.argv[3:] if a.startswith('=')]:\n"
    "    if rec.get(w) != 'ok':\n"
    "        print('the tracking self-test has no 3-D case; run Bootstrap')\n"
    "        sys.exit(1)\n"
    "for d in [a for a in sys.argv[3:] if not a.startswith('=')]:\n"
    "    try:\n"
    "        v = m.version(d)\n"
    "    except m.PackageNotFoundError:\n"
    "        print(d + ' is not installed')\n"
    "        sys.exit(1)\n"
    "    if v != rec.get(d):\n"
    "        print(d + ' is ' + v + ', the self-test passed on ' + str(rec.get(d)))\n"
    "        sys.exit(1)\n"
)

#: The tracking readiness helper, kept out of :data:`CONDA_ENV_SHELL_HELPERS` on purpose: that constant is inlined into
#: every run's command by ``_conda_env_guard``, where the Windows command-line limit leaves no room for it. A run that
#: tracks appends this one to the guard; it calls ``aw_cellpose_env_ready`` and ``aw_env_ready``, which the shared
#: helpers define.
TRACK_ENV_SHELL_HELPERS = r"""
aw_track_env_ready() {
    # Ready for cell tracking: ready for a Cellpose run, no live or failed tracking install (the pip_tracking markers)
    # and its imports present, and a self-test that passed on the versions that are installed now. A second argument
    # "volume" (a run that tracks a whole volume) also needs the self-test's 3-D case in the marker.
    aw_cellpose_env_ready "$1" || return 1
    aw_env_ready "$1" pip_tracking __TRACKING_IMPORTS__ || return 1
    _aw_why="$("$1/bin/python" -c "__TRACK_MARKER_PY__" \
        "$1/__TRACK_MARKER__" versions __TRACK_MARKER_DISTS__ 2>/dev/null)"
    if [ $? -ne 0 ]; then
        AW_NOT_READY="the tracking self-test has not passed for what is installed (${_aw_why:-no answer})"
        return 1
    fi
    if [ "$2" = "__TRACK_VOLUME__" ]; then
        _aw_why="$("$1/bin/python" -c "__TRACK_MARKER_PY__" \
            "$1/__TRACK_MARKER__" modes =__TRACK_VOLUME_MODE__ 2>/dev/null)"
        if [ $? -ne 0 ]; then
            AW_NOT_READY="${_aw_why:-the tracking self-test has no 3-D case; run Bootstrap}"
            return 1
        fi
    fi
    return 0
}
""".replace("__TRACKING_IMPORTS__", " ".join(TRACKING_IMPORTS)) \
    .replace("__TRACK_MARKER_PY__", _TRACK_MARKER_PY) \
    .replace("__TRACK_MARKER_DISTS__", " ".join(TRACK_MARKER_DISTS)) \
    .replace("__TRACK_VOLUME_MODE__", TRACK_VOLUME_SELFTEST_MODE) \
    .replace("__TRACK_VOLUME__", TRACK_VOLUME) \
    .replace("__TRACK_MARKER__", TRACK_SELFTEST_MARKER)


def _conda_env_guard(selector: EnvSelector, *, track: bool | str = False) -> str:
    """Bash that aborts with an actionable message if *selector* has no usable env.

    Without this the run reaches ``conda run`` and dies on conda's own
    ``EnvironmentLocationNotFound: not a conda environment: <path>`` — a line
    with no ``[remote]`` prefix, no host name, and no hint that the fix is to
    bootstrap the host. It is also indistinguishable, in a scrolling log, from
    an error the *pipeline* raised, which sends the diagnosis to the wrong
    machine entirely.

    Two states have to be told apart, because the fix differs and conda's own
    message conflates them:

    *No environment.* The host was never bootstrapped. Bootstrap it.

    *A directory that is not an environment.* Something exists at the prefix but
    holds no ``conda-meta/history`` — an env creation that failed part-way,
    which on a cluster is most often a full home-directory quota. This is the
    worse state: conda will neither run in it nor ``conda create`` over it, so
    the run fails *and* a plain re-bootstrap fails behind it. The message names
    the directory, because that is the thing that has to go.

    The check runs on the remote, immediately before the pipeline launches, so
    on a scheduler-backed host it runs **inside the allocation** — the compute
    node is where the env has to exist, and it is not always the login node's
    filesystem.

    With *track* (``True``, or :data:`TRACK_VOLUME` for a run that tracks a whole volume, whose host must also have
    passed the self-test's 3-D case) the guard ends by resolving the interpreter the tracking step runs under (:func:`_track_resolve`),
    for every kind of selector: ``AW_TRACK_PY`` is the Cellpose environment's python when that environment is ready
    for tracking, and empty when it is not, with a note. It never sets the guard's own failure and never exits: an
    environment that cannot track leaves the well measured, and the launcher marks it not tracked.
    """
    kind, value = selector
    value_q = _remote_quote(value)
    if kind == "prefer":
        # The first env when it is a usable environment, else the second, saying which and why; the second is then
        # checked like any named env, so a host with neither still fails with the guard's own message.
        first, second = value.split()
        first_q, second_q = _remote_quote(first), _remote_quote(second)
        resolve = (
            f'AW_PREFIX="$(aw_env_prefix {first_q})"; AW_TAG=pip; AW_CHECKED=""; '
            f'if aw_cellpose_env_ready "$AW_PREFIX"; then AW_CHECKED=1; '
            f'echo "[remote] conda env: {first} (Cellpose, Torch with bfloat16)"; '
            f'else AW_WHY="$AW_NOT_READY"; AW_PREFIX="$(aw_env_prefix {second_q})"; '
            f'echo "[remote] note: env {first} is not installed, or not ready, on $(hostname) ($AW_WHY), so Cellpose '
            f'runs in {second} (float32). Run Analyze -> Remotes -> Bootstrap to install it."; fi; '
            f'AW_STALE="$(aw_env_stale_dir {second_q} || true)"'
        )
        what = f"conda env {second}"
        missing_fix = ('Run Analyze -> Remotes -> Bootstrap for this host to '
                       'create it, or set Remote python to an existing env '
                       'python.')
        ready_fix = _bootstrap_ready_fix(second)
    elif kind == "prefix":
        # The prefix is given, so there is nothing to look up: it either is an
        # environment, is a directory that is not one, or is absent.
        resolve = (
            f'AW_PREFIX={value_q}; AW_TAG=""; AW_CHECKED=""; '
            f'AW_STALE=""; '
            f'if [ -d "$AW_PREFIX" ] && ! aw_env_is_valid "$AW_PREFIX"; then '
            f'AW_STALE="$AW_PREFIX"; fi'
        )
        what = f'conda env prefix {value}'
        # No double quotes anywhere in these strings: they are interpolated
        # into a double-quoted bash ``echo``, where a stray " ends the string
        # and the message arrives mangled (or the shell fails to parse it).
        missing_fix = ('Set this hosts Remote python to the env python, or run '
                       'Analyze -> Remotes -> Bootstrap to create the env.')
        ready_fix = ('Install what it cannot import into the env this hosts '
                     'Remote python points at, or point Remote python at a '
                     'working env.')
    else:
        # The bootstrap's install markers describe the env it manages, so they
        # are read only for that one; any other named env is judged on whether
        # it imports what the pipeline needs.
        tag = "pip" if value == DEFAULT_CONDA_ENV else ""
        resolve = (
            f'AW_PREFIX="$(aw_env_prefix {value_q})"; AW_TAG={tag}; AW_CHECKED=""; '
            f'AW_STALE="$(aw_env_stale_dir {value_q} || true)"'
        )
        what = f"conda env {value}"
        missing_fix = ('Run Analyze -> Remotes -> Bootstrap for this host to '
                       'create it, or set Remote python to an existing env '
                       'python.')
        ready_fix = (_bootstrap_ready_fix(value) if tag else
                     'Install what it cannot import into that env, or set '
                     'Remote python to a working env python.')
    # The guard never deletes: a run is not the time to modify the host, and
    # what is inside that directory is unreadable to us. Print the one command
    # that unblocks it and let the user decide.
    stale_fix = ('ACTION REQUIRED: remove that directory yourself, then re-run '
                 'Analyze -> Remotes -> Bootstrap to rebuild the env:')
    named = re.sub(r'([\\"$`])', r'\\\1', what)    # echoed inside double quotes: a path's `$(…)` must not run
    return (
        f'{CONDA_ENV_SHELL_HELPERS} '
        f'{resolve}; '
        f'if ! aw_env_is_valid "$AW_PREFIX"; then '
        f'echo "[remote] ERROR: {named} is not usable on $(hostname)." >&2; '
        f'if [ -n "$AW_STALE" ]; then '
        f'echo "[remote] $AW_STALE exists but is not a conda environment '
        f'(no conda-meta/history)." >&2; '
        f'echo "[remote] An env creation failed part-way — on a cluster a full '
        f'home-directory quota is the usual cause. conda will neither run in '
        f'it nor create over it." >&2; '
        f'echo "[remote] {stale_fix}" >&2; '
        f'echo "[remote]     rm -rf $AW_STALE" >&2; '
        f'echo "[remote] Check the quota first (quota -s, or du -sh \\$HOME) — '
        f'if that is what stopped the install, it will stop the next one too." '
        f'>&2; '
        f'else '
        f'echo "[remote] {missing_fix}" >&2; '
        f'fi; '
        f'echo "[remote] conda base: $(conda info --base 2>/dev/null || '
        f'echo unknown)" >&2; '
        f'echo "[remote] environments conda can see:" >&2; '
        # Prefix conda's own listing too. Every line of this block has to be
        # attributable to the remote at a glance — an unprefixed listing in the
        # middle of a labelled block reads like local output, which is the
        # confusion the whole guard exists to remove.
        f"conda env list 2>/dev/null | sed 's/^/[remote]   /' >&2 || true; "
        f'exit 127; '
        f'fi; '
        # Valid is not ready: a bootstrap whose pip install failed, is still
        # running, or left a module that will not import passed the check
        # above, and the run then died on ModuleNotFoundError after its queue
        # wait and its upload.
        f'if [ -z "$AW_CHECKED" ] && ! aw_env_ready "$AW_PREFIX" "$AW_TAG" {" ".join(PIPELINE_IMPORTS)}; then '
        f'echo "[remote] ERROR: {named} on $(hostname) is not ready to run the pipeline: $AW_NOT_READY." >&2; '
        f'echo "[remote] {ready_fix}" >&2; '
        f'exit 127; '
        f'fi' + (f'\n{TRACK_ENV_SHELL_HELPERS}{_track_resolve(track)}' if track else '')
    )


#: What a run that tracks adds to the end of the launch guard (``track=True``): the interpreter the tracking step runs
#: under, or none. It uses double quotes freely: every caller either runs the guard as it is or hands the whole script
#: to ``shlex.quote`` or ``pack_for_login_shell``, so no quote in it is ever read by an enclosing string.
_TRACK_RESOLVE_TEMPLATE = (
    'AW_TRACK_PY=""\n'
    '_aw_tp="$(aw_env_prefix __CELLPOSE_ENV__)"\n'
    'if aw_track_env_ready "$_aw_tp" __TRACK_NEED__; then AW_TRACK_PY="$_aw_tp/bin/python"\n'
    'else echo "[remote] note: tracking is not available on $(hostname): wells will be measured and not tracked '
    '($AW_NOT_READY). Run Analyze, Remotes, Bootstrap."\n'
    'fi\n'
    'export AW_TRACK_PY'
).replace("__CELLPOSE_ENV__", CELLPOSE_CONDA_ENV)


def _track_resolve(track: bool | str) -> str:
    """:data:`_TRACK_RESOLVE_TEMPLATE` for *track*: a whole-volume run's readiness check also asks for the 3-D case."""
    return _TRACK_RESOLVE_TEMPLATE.replace("__TRACK_NEED__", TRACK_VOLUME if track == TRACK_VOLUME else '""')


def _bootstrap_ready_fix(env: str) -> str:
    """What to do about a bootstrap-managed env that exists but is not ready.

    Bootstrap first, since it re-runs a failed or interrupted install. A module
    that is installed at its pinned version but will not import is left alone
    by pip, so the second step is the one that rebuilds it. No quotes: this is
    interpolated into a double-quoted ``echo``.
    """
    return (f'Run Analyze -> Remotes -> Bootstrap for this host to finish '
            f'installing it. If Bootstrap then reports the env complete and this '
            f'error comes back, remove the env on the host (conda env remove -n '
            f'{env}) and Bootstrap again.')
