"""The Analyze input scan detects Z stacks (row P4): the probe, its readout sentence and the real input field.

The last tests build a real ``AnalyzeTab`` (not a ``ReviewApp``), so they stay in the fast lane.
"""

from __future__ import annotations

import io
import threading
import zipfile
from pathlib import Path

import numpy as np
import tifffile

from services.input_resolution_service import ZProbe, probe_z_stacks, z_probe_sentence
from tests._analyze_tab import tab  # noqa: F401  (the fixture)
from util.acquisition_record import new_record, new_timepoint, write_record


def _tif(depth: int) -> bytes:
    """One TIFF member: *depth* pages (a stack), or a single 2-D page for depth 1."""
    buf = io.BytesIO()
    data = np.zeros((depth, 8, 8) if depth > 1 else (8, 8), dtype=np.uint16)
    tifffile.imwrite(buf, data, photometric="minisblack")
    return buf.getvalue()


def _plate(root: Path, depths: dict[str, int], channels=("DAPI", "GFP")) -> Path:
    """A plate folder holding ``in/<well>.zip`` per well, each member *depths[well]* pages deep."""
    (root / "in").mkdir(parents=True)
    for well, depth in depths.items():
        with zipfile.ZipFile(root / "in" / f"{well}.zip", "w", zipfile.ZIP_DEFLATED) as zf:
            for ch in channels:
                for fov in ("f01", "f02"):
                    zf.writestr(f"Exp1_{ch}_{well}_{fov}_t01.tif", _tif(depth))
    return root


def _bf_beside_stacks(root: Path, planes: int, wells=("A01", "A02")) -> Path:
    """A plate whose brightfield image is one page and sorts first (``BF`` before ``GFP``), beside *planes*-page GFP stacks."""
    (root / "in").mkdir(parents=True)
    for well in wells:
        with zipfile.ZipFile(root / "in" / f"{well}.zip", "w", zipfile.ZIP_DEFLATED) as zf:
            for ch, depth in (("BF", 1), ("GFP", planes)):
                for fov in ("f01", "f02"):
                    zf.writestr(f"Exp1_{ch}_{well}_{fov}_t01.tif", _tif(depth))
    return root


def test_a_one_page_bf_first_by_name_beside_five_page_gfp_reads_as_five_planes(tmp_path):
    probe = probe_z_stacks(_bf_beside_stacks(tmp_path / "p", 5))
    assert (probe.planes, probe.has_stacks, probe.mixed) == (5, True, False)
    assert z_probe_sentence(probe) == "Z stacks: 5 planes"


def test_a_plate_whose_channels_are_all_one_page_still_reads_as_two_dimensional(tmp_path):
    probe = probe_z_stacks(_bf_beside_stacks(tmp_path / "p", 1))
    assert (probe.planes, probe.has_stacks, probe.unreadable) == (1, False, 0)
    assert z_probe_sentence(probe) == ""


def test_a_single_page_plate_reads_as_no_stacks(tmp_path):
    probe = probe_z_stacks(_plate(tmp_path / "p", {"A01": 1, "A02": 1}))
    assert (probe.planes, probe.sampled, probe.mixed) == (1, 2, False)
    assert not probe.has_stacks
    assert z_probe_sentence(probe) == ""


def test_a_stack_plate_reports_its_planes(tmp_path):
    root = _plate(tmp_path / "p", {"A01": 4, "A02": 4, "B01": 4, "B02": 4})
    for given in (root, root / "in"):          # the dataset folder, or the in/ folder itself
        probe = probe_z_stacks(given)
        assert probe.planes == 4 and probe.has_stacks
        assert probe.sampled == 3              # sample_wells defaults to three of the four
        assert z_probe_sentence(probe) == "Z stacks: 4 planes"
    assert probe_z_stacks(root, sample_wells=1).sampled == 1


def test_junk_members_are_not_probed(tmp_path):
    """The first zip entries are an AppleDouble sidecar, a .DS_Store and a directory: none stands for the plate."""
    root = tmp_path / "p"
    (root / "in").mkdir(parents=True)
    with zipfile.ZipFile(root / "in" / "A01.zip", "w") as zf:
        zf.writestr("__MACOSX/._Exp1_DAPI_A01_f01_t01.tif", b"\x00\x05\x16\x07 resource fork")
        zf.writestr(".DS_Store", b"\x00\x00")
        zf.writestr("A01/", b"")
        zf.writestr("Exp1_DAPI_A01_f01_t01.tif", _tif(3))
    probe = probe_z_stacks(root)
    assert (probe.planes, probe.sampled) == (3, 1)


def test_an_unreadable_member_is_skipped_not_counted_as_one_page(tmp_path):
    root = _plate(tmp_path / "p", {"A02": 5})
    with zipfile.ZipFile(root / "in" / "A01.zip", "w") as zf:
        zf.writestr("Exp1_DAPI_A01_f01_t01.tif", b"not a tiff at all")
    probe = probe_z_stacks(root)
    assert (probe.planes, probe.sampled, probe.mixed) == (5, 1, False)


def test_a_folder_with_no_well_archive_answers_no_stacks(tmp_path):
    (tmp_path / "empty" / "in").mkdir(parents=True)
    probe = probe_z_stacks(tmp_path / "empty")
    assert (probe.planes, probe.sampled, probe.has_stacks) == (None, 0, False)
    assert probe_z_stacks(tmp_path / "not_there").planes is None


def _z_record(**z) -> dict:
    """A record whose one timepoint states *z*, where the converters write it (never at the top level)."""
    record = new_record(source_files=["a.czi"])
    meta = new_timepoint()
    meta.update(z)
    record["timepoints"]["0h"] = meta
    record["tiles"].append({"well": "A01", "field": "f0", "timepoint": "0h", "mosaic_xy_px": None,
                            "stage_xy_um": None, "source_file": "a.czi"})
    return record


def test_a_projected_at_import_dataset_is_seen_as_such_by_the_probe_from_a_real_conversion(tmp_path):
    """The record a converter wrote, not one built by hand: the probe must read the per-timepoint keys."""
    from pipeline.czi_explode import explode_czi
    from tests._czi_fixture import plate_metadata_xml, plate_tiles, write_czi

    src = write_czi(tmp_path / "P.czi", plate_tiles(wells=1, fovs=1, timepoints=1, channels=1, z=4),
                    xml=plate_metadata_xml(scene_wells={0: "A01"}, channels=["GFP"]))
    explode_czi(src, tmp_path / "ds" / "in", experiment="E", z_import="max_projection", workers=1)
    probe = probe_z_stacks(tmp_path / "ds")
    assert (probe.z_import, probe.planes, probe.sampled, probe.has_stacks) == ("max_projection", 4, 0, False)


def test_the_acquisition_record_is_read_first(tmp_path):
    """A record saying the stacks were projected at import wins over single-page members, and says so."""
    root = _plate(tmp_path / "p", {"A01": 1, "A02": 1})
    record = _z_record(z_planes=11, z_step_um=0.5, z_import="max_projection")
    write_record(root, record)
    probe = probe_z_stacks(root)
    assert (probe.planes, probe.z_step_um, probe.z_import, probe.sampled) == (11, 0.5, "max_projection", 0)
    assert not probe.has_stacks
    assert z_probe_sentence(probe) == "Z stacks: max projection at import (11 planes)"


def test_a_kept_record_supplies_the_z_step_and_the_members_the_depth(tmp_path):
    root = _plate(tmp_path / "p", {"A01": 3})
    record = _z_record(z_planes=3, z_step_um=0.5, z_import="kept")
    write_record(root, record)
    assert z_probe_sentence(probe_z_stacks(root)) == "Z stacks: 3 planes, 0.5 µm apart"


def test_a_corrupt_record_does_not_stop_the_probe(tmp_path):
    root = _plate(tmp_path / "p", {"A01": 3})
    (root / "in" / "acquisition.json").write_text("{not json")
    assert probe_z_stacks(root).planes == 3


def test_mixed_depths_are_flagged(tmp_path):
    probe = probe_z_stacks(_plate(tmp_path / "p", {"A01": 3, "A02": 5, "B01": 3}))
    assert (probe.planes, probe.mixed) == (5, True)
    assert z_probe_sentence(probe) == "Z stacks: 5 planes; wells differ in depth"


def test_archives_none_of_whose_samples_can_be_read_say_so(tmp_path):
    """Looking flat would be the silent substitution: unreadable is not one page."""
    root = tmp_path / "p"
    (root / "in").mkdir(parents=True)
    with zipfile.ZipFile(root / "in" / "A01.zip", "w") as zf:
        zf.writestr("Exp1_DAPI_A01_f01_t01.tif", b"not a tiff at all")
    probe = probe_z_stacks(root)
    assert (probe.planes, probe.sampled, probe.unreadable) == (None, 0, 1)
    assert z_probe_sentence(probe) == "Z stacks: could not read a sample image"


def test_a_corrupt_record_is_named_in_the_sentence(tmp_path):
    root = _plate(tmp_path / "p", {"A01": 3})
    (root / "in" / "acquisition.json").write_text("{not json")
    probe = probe_z_stacks(root)
    assert probe.record_unreadable
    assert z_probe_sentence(probe) == (
        "Z stacks: 3 planes; the Z step could not be read (acquisition.json is unreadable)")


def test_the_readout_is_the_plans_message_then_the_sentence(tmp_path):
    from services.input_resolution_service import layout_readout, plan_input_layout

    plan = plan_input_layout(_plate(tmp_path / "p", {"A01": 3}))
    assert layout_readout(plan, probe_z_stacks(tmp_path / "p")) == f"{plan.message} Z stacks: 3 planes"
    assert layout_readout(plan, None) == plan.message
    bad = plan_input_layout(tmp_path / "nothing")
    assert layout_readout(bad, ZProbe(5, 1, False, None, None)) == bad.message


def test_an_unreadable_sample_on_an_otherwise_flat_plate_is_said(tmp_path):
    """One sampled well read as flat and one junk: the readout must not read like a plate that was fully looked at."""
    flat = ZProbe(1, 1, False, None, None, unreadable=1)
    assert z_probe_sentence(flat) == "1 sample well could not be read"
    assert z_probe_sentence(ZProbe(1, 1, False, None, None, unreadable=2)) == "2 sample wells could not be read"


def test_a_kept_record_whose_every_sample_is_unreadable_still_says_so():
    kept = ZProbe(11, 0, False, 0.5, "kept", unreadable=3)
    assert z_probe_sentence(kept) == "Z stacks: 11 planes, 0.5 µm apart; 3 sample wells could not be read"
    # a plate with nothing readable and no record already says it once, not twice
    assert z_probe_sentence(ZProbe(None, 0, False, None, None, unreadable=3)) == "Z stacks: could not read a sample image"


def test_a_corrupt_record_on_a_flat_plate_does_not_open_with_z_stacks():
    probe = ZProbe(1, 2, False, None, None, record_unreadable=True)
    assert z_probe_sentence(probe) == "The Z step could not be read (acquisition.json is unreadable)"


def test_the_sentence_names_nothing_for_no_probe():
    assert z_probe_sentence(None) == ""
    assert z_probe_sentence(ZProbe(None, 0, False, None, None)) == ""


# ── the real Analyze tab ─────────────────────────────────────────────────────

def test_the_input_field_reports_stacks_and_probes_off_the_gui_thread(tab, tmp_path, qtbot, monkeypatch):  # noqa: F811
    import pipeline.zstack as zstack

    real = zstack.page_count
    threads: list[threading.Thread] = []

    def spy(source):
        threads.append(threading.current_thread())
        return real(source)

    monkeypatch.setattr(zstack, "page_count", spy)
    root = _plate(tmp_path / "plate", {"A01": 3, "A02": 3})
    tab._input_edit.setText(str(root))
    qtbot.waitUntil(lambda: "Z stacks: 3 planes" in tab._layout_lbl.text(), timeout=10000)
    assert tab._z_probe.planes == 3
    assert threads and all(t is not threading.main_thread() for t in threads)
    assert "Using the selected folder" in tab._layout_lbl.text() or "using it as input" in tab._layout_lbl.text()


def test_a_flat_plate_adds_no_sentence_and_a_stale_answer_is_dropped(tab, tmp_path, qtbot, monkeypatch):  # noqa: F811
    stacks = _plate(tmp_path / "stacks", {"A01": 3})
    flat = _plate(tmp_path / "flat", {"A01": 1})
    gate = threading.Event()
    import services.input_resolution_service as svc

    real = svc.probe_z_stacks
    import analyze.domain.input as inp

    def slow(folder, **kw):
        if "stacks" in str(folder):
            gate.wait(10)           # the first folder's answer arrives after the user moved on
        return real(folder, **kw)

    monkeypatch.setattr(inp, "probe_z_stacks", slow)
    tab._input_edit.setText(str(stacks))
    qtbot.waitUntil(lambda: tab._z_probe_running.endswith("in") and "stacks" in tab._z_probe_running, timeout=10000)
    tab._input_edit.setText(str(flat))     # the stacks probe is still in flight
    gate.set()
    qtbot.waitUntil(lambda: tab._z_probe is not None and tab._z_probe_folder.endswith("in") and
                    "flat" in tab._z_probe_folder, timeout=10000)
    assert tab._z_probe.planes == 1
    assert "Z stacks" not in tab._layout_lbl.text()
    assert "in" in tab._layout_lbl.text()          # still the plan's own readout, not blanked


def test_switching_to_a_flat_plate_forgets_the_stacks_answer(tab, tmp_path, qtbot):  # noqa: F811
    stacks = _plate(tmp_path / "stacks", {"A01": 3})
    flat = _plate(tmp_path / "flat", {"A01": 1})
    tab._input_edit.setText(str(stacks))
    qtbot.waitUntil(lambda: "Z stacks: 3 planes" in tab._layout_lbl.text(), timeout=10000)
    tab._input_edit.setText(str(flat))
    assert tab._z_probe is None and "Z stacks" not in tab._layout_lbl.text()
    qtbot.waitUntil(lambda: tab._z_probe is not None, timeout=10000)
    assert tab._z_probe.planes == 1 and "Z stacks" not in tab._layout_lbl.text()


def test_clearing_the_field_forgets_the_answer(tab, tmp_path, qtbot):  # noqa: F811
    tab._input_edit.setText(str(_plate(tmp_path / "stacks", {"A01": 3})))
    qtbot.waitUntil(lambda: tab._z_probe is not None, timeout=10000)
    tab._input_edit.setText("")
    assert tab._z_probe is None and tab._z_probe_folder == ""


def test_the_probe_carries_the_planes_an_import_kept(tmp_path):
    root = _plate(tmp_path / "p", {"A01": 3})
    write_record(root, _z_record(z_planes=9, z_import="kept", z_plane_indices_kept=[0, 4, 8]))
    probe = probe_z_stacks(root)
    assert (probe.planes_kept, probe.planes_subset) == ((0, 4, 8), True)
    assert (probe.planes, probe.acquired_planes) == (3, 9)          # three pages held, nine acquired
    whole = probe_z_stacks(_plate(tmp_path / "q", {"A01": 3}))
    assert (whole.planes_kept, whole.planes_subset, whole.acquired_planes) == (None, False, None)


def test_timepoints_cut_differently_still_report_a_subset(tmp_path):
    root = _plate(tmp_path / "p", {"A01": 3})
    record = _z_record(z_planes=9, z_import="kept", z_plane_indices_kept=[0, 4, 8])
    second = new_timepoint()
    second.update(z_planes=9, z_import="kept", z_plane_indices_kept=[0, 2, 4])
    record["timepoints"]["1h"] = second
    record["tiles"].append({**record["tiles"][0], "timepoint": "1h"})
    write_record(root, record)
    probe = probe_z_stacks(root)
    assert (probe.planes_kept, probe.planes_subset) == (None, True)       # no single answer, but a cut all the same
