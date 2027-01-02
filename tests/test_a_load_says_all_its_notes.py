"""Every note one load has for the status line stands on it together, the most serious first.

Driven through ``load_controller.load_path`` and the real ``pipeline_info.json`` reader; what is asserted is the line left on the status bar when the load ends.
"""

from __future__ import annotations

import json
from functools import partial

import pytest

pytest.importorskip("PySide6")

from review.core import load_controller  # noqa: E402
from review.domain.viewer_state import read_pipeline_info  # noqa: E402
from tests.fixtures.mini_dataset import build_mini_dataset  # noqa: E402
from tests.test_a_dataset_load_that_fails_part_way import build_shell  # noqa: E402

GAP = "Loaded with 1 item(s) missing: saved cells"
INCOMPLETE = "1 well(s) are incomplete (A01) — 2 FOV-group(s) missing from their results — see the log."
FOV = "1 well(s) have unusable FOV labels (A02) — per-field statistics are undefined for them."
REFUSED = "What was left behind was not saved."


@pytest.fixture
def shell(qtbot, monkeypatch):
    ctx, window, said = build_shell(qtbot, monkeypatch)
    window._read_pipeline_info = partial(read_pipeline_info, check_parent=True)
    window._load_directory = partial(load_controller.load_directory, ctx)
    return ctx, window, said


def _plate(tmp_path, *, gap=False, incomplete=False, unfinished=False):
    root = build_mini_dataset(tmp_path / "mini" / "out")
    if gap:
        (root / "cell_sets.json").write_text("[1]")
    if incomplete:
        path = root / "pipeline_info.json"
        info = json.loads(path.read_text())
        info["run_report"] = {"incomplete_wells": ["A01"], "wells": {"A01": {"groups_total": 4, "groups_covered": 2}}}
        path.write_text(json.dumps(info))
    if unfinished:
        (tmp_path / "mini" / ".aw_concat_in_progress").touch()
    return root


def _untrusted_a02(monkeypatch):
    """A02's filenames do not identify its fields: the verdict the load's report reads."""
    from review.data import data_loading

    real = data_loading.record_fov_verdict

    def record(ctx, well, frame):
        real(ctx, well, frame)
        if well == "A02":
            ctx.state.dataset.fov_integrity[well] = type("Verdict", (), {"trusted": False, "reason": "one label"})()

    monkeypatch.setattr(data_loading, "record_fov_verdict", record)


def test_a_missing_item_and_an_incomplete_well_are_both_left_on_the_line(shell, tmp_path):
    ctx, _window, said = shell

    load_controller.load_path(ctx, _plate(tmp_path, gap=True, incomplete=True))

    assert said[-1] == f"{GAP} — {INCOMPLETE}"
    assert ctx.notify.status_owner is None


def test_every_note_of_one_load_stands_together_the_most_serious_first(shell, tmp_path, monkeypatch):
    ctx, _window, said = shell
    _untrusted_a02(monkeypatch)
    monkeypatch.setattr(load_controller, "_save_the_outgoing_dataset", lambda _ctx: REFUSED)
    root = _plate(tmp_path, gap=True, incomplete=True, unfinished=True)
    note = load_controller.unfinished_note(root.parent)

    load_controller.load_path(ctx, root)

    assert said[-1] == f"{GAP} — {REFUSED} — {note} — {INCOMPLETE} — {FOV}"


def test_two_notes_with_nothing_missing_are_both_said(shell, tmp_path, monkeypatch):
    ctx, _window, said = shell
    _untrusted_a02(monkeypatch)

    load_controller.load_path(ctx, _plate(tmp_path, incomplete=True))

    assert said[-1] == f"{INCOMPLETE} — {FOV}"


def test_a_load_with_nothing_to_report_ends_on_its_loaded_line(shell, tmp_path):
    ctx, _window, said = shell
    root = _plate(tmp_path)

    load_controller.load_path(ctx, root)

    assert said[-1] == f"Loaded 4 well(s) — {root}", said[-3:]
