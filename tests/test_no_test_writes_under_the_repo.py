"""No test writes, renames, moves or deletes a file under the repository root.

``test_bootstrap_dialog_streams_subprocess_stdout`` renamed the real ``services/remote_bootstrap.py`` aside and wrote a
shim at that path for the length of the test. The suite runs one file per xdist worker, so another worker importing the
real file in that window ran the shim (CI run 50705775925, ``AttributeError`` at line 4 of the shim). Nothing in the
test's own result showed it: it passed, and a different test failed. A test's files go in ``tmp_path`` or a scratch
directory; the repository is read only.

The scan is ``tests/_repo_writes.py`` (what it decides and what it cannot is written there). It reads every ``.py`` under
``tests/`` through ``_repo_scan.parse_source``. A site that is entitled to write is exempted **by site** — file and
function — in ``EXEMPT`` with its reason, and ``test_every_exemption_is_still_a_real_write`` fails when an entry stops
describing one, so an entry cannot outlive the code it excused. ``tests/test_guards_bite.py`` hands the scan the shape that
shipped and the clean shapes.
"""

from __future__ import annotations

from tests._repo_scan import REPO_ROOT, parse_source
from tests._repo_writes import repo_writes

#: (path relative to the repository, enclosing function) -> why this site may write there.
EXEMPT: dict[tuple[str, str], str] = {
    ("tests/test_phone_layout_snapshot.py", "test_phone_layout_shows_what_the_baseline_recorded"): (
        "Rewrites the committed phone-layout baseline, and only when a person sets ALLWELL_WRITE_PHONE_SNAPSHOT=1 "
        "on an unchanged tree to record a new one; the test then skips. A run without the variable never writes."
    ),
    ("tests/visual/render_views.py", "grab"): (
        "The visual-audit renderer is a script a person runs (python -m tests.visual.render_views), not a test: "
        "it saves its PNGs into the audit folder on purpose, and pytest never collects it."
    ),
}


def _found() -> list[tuple[str, int, str, str]]:
    out = []
    for path in sorted((REPO_ROOT / "tests").rglob("*.py")):
        rel = path.relative_to(REPO_ROOT).as_posix()
        for line, where, what in repo_writes(parse_source(path)):
            out.append((rel, line, where, what))
    return out


def test_no_test_writes_under_the_repository_root():
    bad = [f"{rel}:{line} in {where}: {what}" for rel, line, where, what in _found()
           if (rel, where) not in EXEMPT]
    assert not bad, (
        "a test must not write, rename, move or delete under the repository root; other xdist workers read those "
        "files at the same moment (use tmp_path, or point the code at a scratch tree: "
        "monkeypatch services.remote_runner.repo_root). Sites:\n  " + "\n  ".join(bad))


def test_every_exemption_is_still_a_real_write():
    live = {(rel, where) for rel, _line, where, _what in _found()}
    stale = sorted(set(EXEMPT) - live)
    assert not stale, f"exemptions that no longer excuse a write (delete them): {stale}"
    assert all(len(reason) > 40 for reason in EXEMPT.values()), "every exemption states its reason"
