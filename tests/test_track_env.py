"""Cell tracking's environment on a remote host: its requirements file, its roster and its own install step.

Everything Trackastra needs is kept apart from what Cellpose needs, so a host where tracking fails to install still runs
Cellpose in ``allwell-cellpose`` exactly as before. Held here: the file against the roster, the constraint that keeps
the Cellpose pins in force, that neither Cellpose roster names tracking, and that the file is sent to the host.
"""

from __future__ import annotations

import re
from pathlib import Path

from services import remote_bootstrap as rb
from services.remote_conda import CELLPOSE_IMPORTS
from services.remote_manifest import _REQUIRED_REMOTE_FILES

_ROOT = Path(__file__).resolve().parents[1]
_REQ = _ROOT / rb.TRACKING_REQUIREMENTS


def _requirements() -> tuple[set[str], dict[str, str]]:
    names, pins = set(), {}
    for raw in _REQ.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line or line.startswith("-"):
            continue
        name = re.split(r"[\s=<>!~;\[]", line, maxsplit=1)[0].lower()
        names.add(name)
        if "==" in line and ";" not in line:
            pins[name] = line.split("==", 1)[1].strip()
    return names, pins


def test_the_tracking_file_pins_exactly_what_the_roster_names():
    names, pins = _requirements()
    assert names == set(rb.TRACKING_REQUIRED_IMPORTS)
    assert pins == rb.TRACKING_VERSION_PINS
    assert pins == {"trackastra": "0.5.3", "motile": "0.4.0"}


def test_no_requirement_line_installs_gurobi():
    for name in (rb.CELLPOSE_REQUIREMENTS, rb.TRACKING_REQUIREMENTS):
        for raw in (_ROOT / name).read_text(encoding="utf-8").splitlines():
            line = raw.split("#", 1)[0]
            assert "gurobi" not in line.lower(), (name, raw)


def test_the_tracking_file_is_constrained_by_the_cellpose_file():
    lines = [raw.split("#", 1)[0].strip() for raw in _REQ.read_text(encoding="utf-8").splitlines()]
    first = next(line for line in lines if line)
    assert first == "-c requirements-remote-cellpose.txt"


def test_the_cellpose_rosters_do_not_name_trackastra():
    for roster in (rb.CELLPOSE_REQUIRED_IMPORTS, rb.CELLPOSE_VERSION_PINS, CELLPOSE_IMPORTS):
        assert "trackastra" not in roster and "motile" not in roster, roster


def test_the_tracking_file_is_sent_and_bundled():
    assert "requirements-remote-tracking.txt" in _REQUIRED_REMOTE_FILES
