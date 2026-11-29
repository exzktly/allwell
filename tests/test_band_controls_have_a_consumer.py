"""A tab only offers the SEM/SD band control if its own draw path reads the flag.

``core.statistics_panel.make_statistics_panel`` (and ``make_kept_statistics_panel``)
build the Statistics row holding the shared SEM/SD choice. The setting is
**app-global**: the spec writes it through ``core.plot_toggles.toggle_sem``, which
flips ``PlotState.use_sem`` — the flag every aggregate plot path reads. So
mounting the row on a tab whose renderer never reads that flag gives the user a
control that silently retunes *other* tabs while the figure under it does not
change.

That is what the Distribution tab did. It draws per-group histograms, KDEs and
violins and never reduces to a mean, so there is no spread for a band to
describe, and ``use_sem`` appears nowhere in its package — but its card mounted
the shared control anyway, so clicking it moved Bar Plots, Line Graphs, the
Scatter aggregate, Batch Export and the CSV export between SEM and SD.

The rule: a module that mounts the control must sit in a package that reads
``use_sem``. Package scope rather than module scope because the tab builders
legitimately split the mount (``tab_view.py``) from the consumption
(``renderer.py`` / ``controller.py`` / ``collect.py``).
"""

from __future__ import annotations

import ast

import pytest

from tests._repo_scan import REPO_ROOT, python_sources, rel
from tests._repo_scan import parse_source

#: The two builders of the Statistics row. Their own module defines them and calls neither.
_HELPERS = ("make_statistics_panel", "make_kept_statistics_panel")
_FLAG = "use_sem"


def _local_names_for_helper(tree: ast.AST) -> set[str]:
    """Every local name bound to a helper, including import aliases."""
    names = set(_HELPERS)
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                if alias.name in _HELPERS and alias.asname:
                    names.add(alias.asname)
    return names


def _calls_helper(tree: ast.AST) -> bool:
    names = _local_names_for_helper(tree)
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if isinstance(func, ast.Name) and func.id in names:
            return True
        if isinstance(func, ast.Attribute) and func.attr in _HELPERS:
            return True
    return False


def _reads_flag(tree: ast.AST) -> bool:
    """True for a real read/write of ``use_sem`` — not a docstring mention.

    ``barplot/state.py`` names the flag in its module docstring while the actual
    read lives in ``renderer.py``; a substring scan would count the prose and
    let a package that only *talks* about the flag satisfy the rule.
    """
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and node.attr == _FLAG:
            return True
        if isinstance(node, ast.Name) and node.id == _FLAG:
            return True
        if isinstance(node, ast.arg) and node.arg == _FLAG:
            return True
        if isinstance(node, ast.keyword) and node.arg == _FLAG:
            return True
    return False


def _package_of(path) -> str:
    """The directory whose sources count as one tab's implementation."""
    return rel(path.parent)


def find_bandless_consumers(mounts: dict[str, str],
                            readers: set[str]) -> list[str]:
    """The rule itself, over ``{module: package}`` mounts and reading packages.

    Split out from the repository scan so :func:`test_the_guard_bites` can hand
    it a case the repository does not currently contain.
    """
    return sorted(mod for mod, pkg in mounts.items() if pkg not in readers)


def _scan():
    mounts: dict[str, str] = {}
    readers: set[str] = set()
    for path in python_sources():
        try:
            tree = parse_source(path)
        except SyntaxError:  # pragma: no cover - a parse failure is another guard's job
            continue
        package = _package_of(path)
        if _reads_flag(tree):
            readers.add(package)
        if _calls_helper(tree):
            mounts[rel(path)] = package
    return mounts, readers


def test_every_band_control_has_a_consumer():
    mounts, readers = _scan()
    assert mounts, (
        "No module mounts the Statistics row at all. Either the helpers were "
        "renamed and this guard is now measuring nothing, or the control was "
        "removed everywhere — update the guard in the same commit."
    )
    offenders = find_bandless_consumers(mounts, readers)
    assert not offenders, (
        "These modules mount the Statistics row (the shared SEM/SD choice), but nothing in "
        "their package reads PlotState.use_sem, so the button retunes every "
        "other plot tab while their own figure is unchanged: "
        + ", ".join(offenders)
    )


def test_the_guard_bites():
    """The rule fires on a mount with no reader, and clears one with a reader."""
    mounts = {"review/features/example/tab_view.py": "review/features/example"}
    assert find_bandless_consumers(mounts, set()) == [
        "review/features/example/tab_view.py"
    ]
    assert find_bandless_consumers(mounts, {"review/features/example"}) == []


def test_an_import_alias_does_not_evade_the_guard():
    tree = ast.parse(
        "from review.core.statistics_panel import make_statistics_panel as _stats\n"
        "def build(ctx, band):\n"
        "    band.add_action(_stats(ctx, band))\n"
    )
    assert _calls_helper(tree)


def test_a_docstring_mention_is_not_a_read():
    assert not _reads_flag(ast.parse('"""Cross-tab options (use_sem, ...)."""\n'))
    assert _reads_flag(ast.parse("x = ctx.state.plot.use_sem\n"))


def test_the_distribution_tab_does_not_mount_the_band_control():
    """The reported case, pinned by name (it mounted the row's predecessor, ``make_band_controls``).

    The generic rule above would also pass if someone taught the Distribution
    package to *mention* use_sem without drawing a band. This says the control
    is not on that tab.
    """
    path = REPO_ROOT / "review/features/distribution/tab_view.py"
    tree = parse_source(path)
    assert not _calls_helper(tree), (
        "The Distribution tab mounts the Statistics row (the shared SEM/SD choice) again. Its "
        "renderer draws per-group histograms / KDEs / violins and never reduces "
        "to a mean, so the button only retunes the other plot tabs."
    )


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(pytest.main([__file__]))
