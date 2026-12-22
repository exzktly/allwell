"""A tracked remote run says, before it uploads, how many already-analysed wells it will not track (tracker row E2).

A well finished here under the run's settings is not sent, so the pipeline never runs it and the tracking step, which
follows a well's analysis, never sees it. The run's log says so once, with what to do, straight after its "already
finished here" line. Driven through the real ``PipelineRunner._run_pipeline_remote`` with the real staging, over a plate
whose wells are sealed (``tests/test_a_remote_rerun_skips_finished_wells.py``'s harness); only the host is a stub.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from services.remote_finished_wells import tracking_skip_note  # noqa: E402
from tests._analyze_tab import tab  # noqa: E402, F401
from tests._track_section import require_section  # noqa: E402
from tests.test_a_remote_rerun_skips_finished_wells import _opts, _plate, _record, _run  # noqa: E402

_SENTENCE = ("[remote] Tracking: these {n} well(s) are already analysed and will not be tracked. To track them, "
             "choose Redo it under If a well already has output, or name them under Force these wells.")


def test_the_sentence_names_the_count_and_the_two_ways_to_track_them():
    assert tracking_skip_note(2, True) == _SENTENCE.format(n=2)
    assert tracking_skip_note(7, True) == _SENTENCE.format(n=7)


def test_nothing_to_say_is_the_empty_string():
    assert tracking_skip_note(0, True) == ""
    assert tracking_skip_note(2, False) == ""


def _four_wells_two_sealed(tmp_path, *, sealed=("A01", "B02"), **opts):
    """A, B, C and D: A01 and B02 sealed under the run's settings, C03 and D04 with no output at all."""
    import zipfile

    inp, out = _plate(tmp_path)
    for well in ("C03", "D04"):
        with zipfile.ZipFile(inp / f"{well}.zip", "w") as zf:
            for ch in ("DAPI", "GFP"):
                zf.writestr(f"e_{ch}_{well}_1_T01.tif", b"x")
    run_opts = _opts(**opts)
    for well in sealed:
        _record(out, well, run_opts)
    return inp, out, run_opts


def _note_lines(lines):
    return [ln for ln in lines if "Tracking: these" in ln]


def test_a_tracked_run_with_two_sealed_wells_of_four_says_so_once_before_staging(tmp_path):
    inp, out, opts = _four_wells_two_sealed(tmp_path, track="greedy")
    argv_sent: list = []
    sent, lines = _run(inp, out, opts, argv_sent=argv_sent)
    assert "--track" in argv_sent[0]
    assert sent == ["C03", "D04"]                                   # the two unsealed wells are what is sent
    assert _note_lines(lines) == [_SENTENCE.format(n=2) + "\n"]     # the finished wells, not the plate's four
    # Right after the line that names them, and before anything is staged.
    finished_at = next(i for i, ln in enumerate(lines) if "2 well(s) already finished here" in ln)
    note_at = lines.index(_SENTENCE.format(n=2) + "\n")
    assert note_at == finished_at + 1
    staging = [i for i, ln in enumerate(lines) if ("scanning input" in ln or "planning" in ln or "staged" in ln)]
    assert len(staging) >= 3, lines                       # the markers exist, so "before them" is not vacuous
    assert all(note_at < i for i in staging), [lines[i] for i in staging]


def test_the_same_run_under_force_says_nothing(tmp_path):
    inp, out, opts = _four_wells_two_sealed(tmp_path, track="greedy", force=True)
    sent, lines = _run(inp, out, opts)
    assert sent == ["A01", "B02", "C03", "D04"]
    assert _note_lines(lines) == []


def test_a_run_that_does_not_track_says_nothing(tmp_path):
    inp, out, opts = _four_wells_two_sealed(tmp_path)
    sent, lines = _run(inp, out, opts)
    assert sent == ["C03", "D04"]
    assert any("2 well(s) already finished here" in ln for ln in lines)
    assert _note_lines(lines) == []


def test_a_run_with_no_finished_well_says_nothing(tmp_path):
    inp, out, opts = _four_wells_two_sealed(tmp_path, sealed=(), track="greedy")
    for well in ("A01", "B02"):                 # measured here, but under another setting: not finished
        _record(out, well, _opts(min_nucleus_area_px=999, track="greedy"))
    sent, lines = _run(inp, out, opts)
    assert sent == ["A01", "B02", "C03", "D04"]
    assert _note_lines(lines) == []


def test_the_form_states_the_rule_the_note_points_to(tab):
    # The section ships with the Tracking feature; a build that deleted its files has no note to state (row J14).
    require_section()
    from analyze.tracking_section import SECTION_NOTE
    from PySide6.QtWidgets import QLabel

    assert SECTION_NOTE == ("Wells already analysed are not tracked; to track them, choose “Redo it” for wells that "
                            "already have output.")
    assert SECTION_NOTE in [lb.text() for lb in tab.findChildren(QLabel)]


def _a_record(out, well):
    folder = out / "tracks"
    folder.mkdir(exist_ok=True)
    (folder / f"{well}_record.json").write_text('{"format_version": 1, "fields": {"1": {"status": "tracked"}}}')


def test_a_finished_well_that_already_has_tracks_is_not_counted(tmp_path):
    inp, out, opts = _four_wells_two_sealed(tmp_path, track="greedy")
    _a_record(out, "A01")                                   # tracked by an earlier run; B02 is not
    _sent, lines = _run(inp, out, opts)
    assert _note_lines(lines) == [_SENTENCE.format(n=1) + "\n"]
    assert any("2 well(s) already finished here" in ln for ln in lines)       # both are still finished


def test_when_every_finished_well_already_has_tracks_the_run_says_nothing_of_the_kind(tmp_path):
    inp, out, opts = _four_wells_two_sealed(tmp_path, track="greedy")
    _a_record(out, "A01")
    _a_record(out, "B02")
    _sent, lines = _run(inp, out, opts)
    assert _note_lines(lines) == []


def test_a_finished_well_outside_only_wells_is_not_part_of_the_run_and_not_counted(tmp_path):
    inp, out, opts = _four_wells_two_sealed(tmp_path, track="greedy", only_wells=["A01", "C03"])
    sent, lines = _run(inp, out, opts)
    assert sent == ["C03"]
    assert _note_lines(lines) == [_SENTENCE.format(n=1) + "\n"]            # A01 only; B02 is outside the scope


def test_the_finished_line_names_the_control_by_its_label(tmp_path):
    inp, out, opts = _four_wells_two_sealed(tmp_path)
    _sent, lines = _run(inp, out, opts)
    (line,) = [ln for ln in lines if "already finished here" in ln]
    assert "name them under Force these wells" in line and "Force wells" not in line


def test_a_remote_rerun_names_a_well_whose_host_was_not_ready(tmp_path):
    """The launcher's own record says the well was not tracked, so it is counted: a record is not tracks."""
    from pipeline.tracking_launch import write_not_tracked_record

    inp, out, opts = _four_wells_two_sealed(tmp_path, track="greedy")
    _a_record(out, "A01")
    write_not_tracked_record(out / "tracks", "B02", status="skipped", reason="the tracking environment is not ready")
    _sent, lines = _run(inp, out, opts)
    assert _note_lines(lines) == [_SENTENCE.format(n=1) + "\n"]
