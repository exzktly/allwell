"""A pytest plugin that narrows a lane to the test files ``scripts/test.sh`` selected, while pytest walks ``tests/`` once.

Handing pytest a thousand test files by name costs about 0.12 s per file before any test runs, because pytest
collects each named file's directory again for every argument: 1,155 files took 142 s to collect where the whole
directory takes 12 s, and on CI each xdist worker pays it, which held the fast lane past its 15-minute cap with
nothing failing. So ``scripts/test.sh`` writes its selection to a file and runs
``pytest -p tests._lane_files --lane-files=<path>`` with no test arguments; pytest collects its ``testpaths`` and
this plugin skips every ``test_*.py`` the file does not name. Helpers, conftests and directories are never skipped
here, and a run without ``--lane-files`` is untouched.

It is a plugin loaded by name rather than a hook in ``tests/conftest.py`` so that the stand-in repositories the
harness tests build (``tests/test_change_scope.py``, ``tests/test_a_gated_lane_runs_on_what_changed.py``) carry it
by copying one file, as they copy ``scripts/test.sh``.
"""

from __future__ import annotations

from pathlib import Path

import pytest

_SELECTED = pytest.StashKey[frozenset]()


def pytest_addoption(parser):
    parser.addoption(
        "--lane-files", default=None, metavar="PATH",
        help="A file naming, one per line, the test files a narrowed lane runs (written by scripts/test.sh). "
             "Every other test_*.py is skipped at collection.")


def pytest_ignore_collect(collection_path, config):
    listed = config.getoption("--lane-files", default=None)
    if not listed or collection_path.suffix != ".py" or not collection_path.name.startswith("test_"):
        return None
    selected = config.stash.get(_SELECTED, None)
    if selected is None:
        root = Path(config.rootpath)
        lines = Path(listed).read_text(encoding="utf-8").splitlines()
        selected = frozenset((root / line.strip()).resolve() for line in lines if line.strip())
        config.stash[_SELECTED] = selected
    return True if Path(collection_path).resolve() not in selected else None
