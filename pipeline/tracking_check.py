"""Whether this Python can track: ``python -m pipeline.tracking_check``, run in the Python being asked about.

It imports each package the tracking step needs (finding one on disk is not enough, because a broken DLL passes
that) and prints one JSON object as its last line, then exits 0 whatever it found::

    {"format": 1, "python": "3.10.14", "versions": {distribution: version or ""},
     "missing": [distribution, ...], "broken": {distribution: one line},
     "weights": {model: present}, "self_test": "passed" | "missing" | "outdated"}

``weights`` is ``{}`` when :mod:`pipeline.tracking` cannot be imported (without numpy or pandas, say), and the
self-test then reads ``missing``. Only the standard library is imported at module scope, so that a Python with none
of the packages still answers. Weights are only looked at, never fetched or loaded.
"""

from __future__ import annotations

import contextlib
import importlib
import importlib.metadata
import json
import platform
import sys
from pathlib import Path

from pipeline.launcher_watch import exit_with_launcher
from util.aw_safe import swallowed

#: Each distribution the step needs and the module that proves it loads, in the order they are tried.
PACKAGES: tuple[tuple[str, str], ...] = (
    ("numpy", "numpy"), ("pandas", "pandas"), ("tifffile", "tifffile"), ("torch", "torch"),
    ("trackastra", "trackastra.model"), ("motile", "motile"),
)


def _version(distribution: str) -> str:
    try:
        return importlib.metadata.version(distribution) or ""
    except Exception:  # not installed, or its metadata cannot be read
        swallowed(f"no version for {distribution}")
        return ""


def _import_all() -> tuple[list[str], dict[str, str]]:
    """``(missing, broken)``: a package is missing only when the import could not find that package itself."""
    missing: list[str] = []
    broken: dict[str, str] = {}
    for distribution, module in PACKAGES:
        try:
            importlib.import_module(module)
        except Exception as err:  # a broken DLL is an OSError, and a bad install may raise anything
            swallowed(f"{module} did not import")
            if isinstance(err, ModuleNotFoundError) and err.name == distribution:
                missing.append(distribution)
            else:
                broken[distribution] = " ".join(f"{type(err).__name__}: {err}".split())
    return missing, broken


def _self_test_state(tracking) -> str:
    """The marker :func:`pipeline.tracking.write_selftest_marker` left in this environment, against what is installed."""
    try:
        marker = json.loads((Path(sys.prefix) / tracking.SELFTEST_MARKER_NAME).read_text(encoding="utf-8"))
        if marker["result"] != "ok":
            return "missing"
        return "passed" if marker["versions"] == tracking.linker_versions() else "outdated"
    except Exception:  # no marker, or one that cannot be read as one
        swallowed("no self-test marker")
        return "missing"


def check() -> dict:
    """What this Python holds, as the object :func:`main` prints."""
    missing, broken = _import_all()
    weights: dict[str, bool] = {}
    self_test = "missing"
    try:
        # heavy: would load numpy, pandas
        from pipeline import tracking
    except Exception:  # numpy or pandas is not there, or does not load
        swallowed("pipeline.tracking did not import")
    else:
        for model in tracking.MODELS:
            try:
                tracking.weights_path(model)
                weights[model] = True
            except Exception:  # TrackingUnavailable, or a folder that cannot be read
                swallowed(f"no weights for {model}")
                weights[model] = False
        self_test = _self_test_state(tracking)
    return {
        "format": 1,
        "python": platform.python_version(),
        "versions": {distribution: _version(distribution) for distribution, _module in PACKAGES},
        "missing": missing,
        "broken": broken,
        "weights": weights,
        "self_test": self_test,
    }


def main() -> int:
    """Print the check as the last line of standard output; whatever an import prints goes to standard error.

    Ends with its launcher, as the step does: an import that hangs must not stay for good once the app has gone.
    """
    exit_with_launcher()
    with contextlib.redirect_stdout(sys.stderr):
        found = check()
    print("\n" + json.dumps(found), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
