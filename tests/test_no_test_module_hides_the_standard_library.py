"""Guard: no module in ``tests/`` has the name of a standard-library module.

A test that starts ``python tests/_some_job.py`` puts ``tests/`` first on that process's ``sys.path``, ahead of the
standard library, so a helper called ``_typing.py`` is what ``typing`` gets when it asks for its own C module. The
process dies while importing, in a file that has nothing to do with the helper.
"""
from __future__ import annotations

import sys
from pathlib import Path

TESTS = Path(__file__).resolve().parent


def hiding(folder: Path) -> list[str]:
    """The modules and packages in *folder* that the standard library also has."""
    return sorted(p.name for p in folder.iterdir()
                  if (p.suffix == ".py" or p.is_dir()) and p.stem in sys.stdlib_module_names)


def test_no_module_in_tests_has_a_standard_library_name():
    assert hiding(TESTS) == []


def test_the_check_sees_a_module_and_a_package(tmp_path):
    (tmp_path / "_typing.py").touch()
    (tmp_path / "json").mkdir()
    (tmp_path / "_brightness_typing.py").touch()
    assert hiding(tmp_path) == ["_typing.py", "json"]
