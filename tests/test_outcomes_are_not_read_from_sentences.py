"""Outcomes that used to be picked out of a sentence are carried by a value beside it."""

from __future__ import annotations

import pytest

pytest.importorskip("tifffile")


def test_the_montage_frame_notes_the_tiles_with_no_image(tmp_path):
    from review.features.nanowell import table_frame_compute as tfc
    from tests.test_zstack_nanowell_reads import PX, SIDE, _data

    geometry = (0.0, 0.0, PX, SIDE, 2 * SIDE + 16)
    data = _data(tmp_path)
    data.image_channels = ["GFP"]
    block = data.grids["A01"]["t0"]
    block["reason"] = "Placed from two timepoints."
    assert tfc.channel_frame(data, "A01", "t0", "GFP", geometry).note == ""     # the run's reason alone is not a shortfall
    block["tiles"] = [*block["tiles"], {**block["tiles"][0], "tile": "F9"}]
    note = tfc.channel_frame(data, "A01", "t0", "GFP", geometry).note
    assert note == "Placed from two timepoints. 1 tile(s) have no image in A01.zip and are not drawn: F9."


def test_the_scheduler_test_is_on_the_node_once_the_job_s_own_line_says_so(qtbot):
    from analyze.scheduler_test_dialog import SchedulerTestDialog
    from services.remote_srun_retry import ALLOCATION_GRANTED
    from tests.test_remote_dialogs_follow_the_design_language import _WaitingProbe

    probe = _WaitingProbe()
    dlg = SchedulerTestDialog(None, probe, "hpc")
    qtbot.addWidget(dlg)
    dlg._on_line("srun: no allocation granted yet\n")
    dlg._tick()
    assert dlg._status_lbl.text().startswith("Waiting for the scheduler to grant a node")
    dlg._on_line(f"{ALLOCATION_GRANTED} — job 7 on gpu-1\n")
    dlg._tick()
    assert dlg._status_lbl.text().startswith("Running on the node")
    dlg._close_btn.click()
    qtbot.waitUntil(probe.returned.is_set, timeout=5000)
    qtbot.wait(200)
