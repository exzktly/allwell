"""Nanowell mode with *Whole volume* on the Analyze card and the command line, and the cost its preflight states (row N7).

The card is the real ``AnalyzeTab`` with nanowell mode on and *Whole volume* chosen; what is asserted is what reached the run
(the problems, the argv, the logged preflight line) and the cost function's own numbers against figures worked out here from
M8's record, not read back from the code under test.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from analyze.nanowell_preflight import nanowell_input_report  # noqa: E402
from pipeline.nanowell_measure import CROP_BATCH  # noqa: E402
from pipeline.nanowell_parallel import NanowellVolumeCost, nanowell_volume_cost  # noqa: E402
from tests._analyze_tab import tab  # noqa: E402, F401
from tests.test_nanowell_cli import SCHEMA  # noqa: E402
from tests.test_nanowell_form import _argv, _plate, _use_nanowell_schema  # noqa: E402
from util.acquisition_record import new_record, new_timepoint, read_record_file, write_record_file  # noqa: E402

#: M8 (tracker §4, an NVIDIA L4): 32 nanowell crops of 160 px at anisotropy 3 made Cellpose run 335 network tiles at 5 planes
#: and 353 at 11, and the slower measured time a tile is 0.052 s (17.3 s and 18.2 s a crop, 0.0516 s a tile).
M8_TILES = {5: 335, 11: 353}
SECONDS_A_TILE = 0.052
GPU_BYTES_3D = 4_500_000_000


def _record(planes: int, *, wells=("A01", "A02"), tiles: int = 4, timepoints=("0h",)) -> dict:
    """A record of *wells* x *tiles* tiles of 700 px at 0.75 um (a 525 um tile; a crop of a 100 um nanowell is then the 160 px M8
    measured) whose stacks hold *planes* planes 2.25 um apart (anisotropy 3, M8's)."""
    record = new_record(source_files=["a.czi"])
    for tp in timepoints:
        meta = new_timepoint()
        meta.update(pixel_size_um={"x": 0.75, "y": 0.75}, tile_size_px={"x": 700, "y": 700}, z_planes=planes, z_step_um=2.25)
        record["timepoints"][tp] = meta
        for well in wells:
            for k in range(tiles):
                record["tiles"].append({"well": well, "field": f"F{k}", "timepoint": tp, "mosaic_xy_px": None,
                                        "stage_xy_um": None, "source_file": "a.czi"})
    return record


#: 22.5 um over 0.75 um is the 30 px Cellpose's model scale, so the volume is not resampled and M8's tile counts hold.
OPTS = {"nanowell_format": "100um", "nanowell_cell_diameter_um": "22.5", "z_handling": "volume"}
#: 2 wells x 4 tiles x ceil(525 um squared / (172 um pitch's 25,621 um squared a nanowell)) = 11 nanowells a tile.
CROPS = 2 * 4 * 11


@pytest.mark.parametrize("planes", [5, 11])
def test_the_volume_cost_follows_the_network_tiles_not_a_per_plane_figure(planes):
    cost = nanowell_volume_cost(_record(planes), OPTS, planes=planes)
    assert cost.seconds == pytest.approx(CROPS * M8_TILES[planes] * SECONDS_A_TILE)
    assert cost.gpu_bytes == GPU_BYTES_3D
    assert (cost.wells, cost.tiles, cost.planes, cost.timepoints, cost.crops, cost.batch, cost.native_3d) == (
        2, 4, planes, 1, CROPS, CROP_BATCH, True)
    # Cellpose's resampled volume is 3 * planes deep and 160 x 160: 135 bytes a voxel of it (M2).
    assert cost.host_bytes == 135 * (3 * planes) * 160 * 160


def test_five_planes_and_eleven_cost_differently_and_not_in_proportion():
    five = nanowell_volume_cost(_record(5), OPTS, planes=5)
    eleven = nanowell_volume_cost(_record(11), OPTS, planes=11)
    assert eleven.seconds > five.seconds                                  # a cost that ignores the planes would be equal
    assert eleven.seconds / five.seconds == pytest.approx(353 / 335)      # and one per plane would be 11 / 5


def test_every_timepoint_is_segmented():
    cost = nanowell_volume_cost(_record(11, timepoints=("0h", "1h", "2h")), OPTS, planes=11)
    assert cost.timepoints == 3 and cost.seconds == pytest.approx(3 * CROPS * 353 * SECONDS_A_TILE)


def test_without_a_z_step_the_planes_are_stitched_and_cost_by_the_megapixel():
    record = _record(11)
    for meta in record["timepoints"].values():
        meta["z_step_um"] = None
    cost = nanowell_volume_cost(record, OPTS, planes=11)
    assert (cost.native_3d, cost.gpu_bytes, cost.host_bytes) == (False, 2_000_000_000, 0)
    assert cost.seconds == pytest.approx(CROPS * 2.55 * 11 * 160 * 160 / 1e6)


def test_a_record_that_does_not_say_enough_costs_nothing():
    record = _record(11)
    del record["timepoints"]["0h"]["tile_size_px"]
    assert nanowell_volume_cost(record, OPTS, planes=11) is None
    assert nanowell_volume_cost(_record(11), {**OPTS, "nanowell_format": ""}, planes=11) is None


def _sentence(cost: NanowellVolumeCost) -> str:
    from analyze.z_cost import nanowell_volume_sentence

    return nanowell_volume_sentence(cost)


def test_the_sentence_states_the_time_the_tiles_the_planes_and_the_gpu_memory():
    cost = nanowell_volume_cost(_record(11), OPTS, planes=11)
    assert CROPS * 353 * SECONDS_A_TILE == pytest.approx(cost.seconds)    # 88 crops x 353 tiles x 0.052 s = 1,615 s
    assert _sentence(cost) == ("About 27 minutes for 2 wells (4 tiles \u00d7 11 planes) and about 114 MB of memory and "
                               "4.5 GB of GPU memory per batch of 32.")             # 135 x 33 x 160 x 160 bytes, and 4.5e9


def test_the_sentence_names_the_timepoints_when_there_are_several():
    cost = nanowell_volume_cost(_record(11, timepoints=("0h", "1h")), OPTS, planes=11)
    assert _sentence(cost).startswith("About 54 minutes for 2 wells over 2 timepoints (4 tiles × 11 planes) and about ")


# ── through the real Analyze tab ─────────────────────────────────────────────

def _volume_plate(tmp_path, planes: int = 11):
    root, _ = _plate(tmp_path)
    path = root / "in" / "acquisition.json"
    record = read_record_file(path)
    for meta in record["timepoints"].values():
        meta.update(z_planes=planes, z_step_um=2.25)
    write_record_file(path, record)
    return root


def _on_the_card(tab, qtbot, tmp_path, monkeypatch):
    """The nanowell plate with a record of 11-plane stacks. The fixture's members are single pages, so the input scan's
    reading of an archive's depth answers what an 11-page member would (the record, and every other reader, say 11)."""
    import services.input_resolution_service as scan

    monkeypatch.setattr(scan, "_archive_depth", lambda _archive: (11, 0))
    root = _volume_plate(tmp_path)
    _use_nanowell_schema(tab)
    tab._input_edit.setText(str(root))
    qtbot.waitUntil(lambda: tab._form_state.z_stacks == 11 and tab._z_probe is not None, timeout=10000)
    tab._nanowell_cb.setChecked(True)
    combo = tab._z_handling_combo
    combo.setCurrentIndex(combo.findData("volume"))
    return root


def test_whole_volume_with_nanowell_is_offered_and_runs_the_flags(tab, qtbot, tmp_path, monkeypatch):
    _on_the_card(tab, qtbot, tmp_path, monkeypatch)
    assert [p.message for p in tab._run_problems() if p.section == "Z stack"] == []
    argv = _argv(tab)
    assert argv[argv.index("--z_handling") + 1] == "volume"
    assert argv[argv.index("--nanowell_format") + 1] == "100um"


def test_the_preflight_states_time_and_gpu_memory(tab, qtbot, tmp_path, monkeypatch):
    root = _on_the_card(tab, qtbot, tmp_path, monkeypatch)
    logged: list[str] = []
    monkeypatch.setattr(tab, "_log_line", lambda text, tag="INFO": logged.append(text))
    assert tab._validate_run_request() is not None
    record = read_record_file(root / "in" / "acquisition.json")
    opts = tab._collect_run_options()
    cost = nanowell_volume_cost(record, opts, planes=11)
    line = f"Nanowells: {_sentence(cost)}"
    assert line in logged
    # The 2-D twin of the same plate (a page-0 run) has no such line, and the fixture's planes change the minutes.
    assert cost.seconds != nanowell_volume_cost(record, opts, planes=1).seconds
    assert cost.planes == 11 and cost.wells == 1


def test_the_cards_own_per_field_cost_is_not_shown_for_a_nanowell_run(tab, qtbot, tmp_path, monkeypatch):
    _on_the_card(tab, qtbot, tmp_path, monkeypatch)
    assert tab._z_cost_lbl.isHidden()


def test_the_report_adds_the_volume_line_only_for_a_volume(tmp_path):
    root = _volume_plate(tmp_path)
    base = {"filename_schema": ":".join(SCHEMA), "filename_sep": "_", "nanowell_format": "100um", "nanowell_margin_um": ""}
    _problems, volume = nanowell_input_report(str(root), {**base, "z_handling": "volume"})
    _problems, best = nanowell_input_report(str(root), {**base, "z_handling": "best_focus"})
    assert len(volume) == len(best) + 1 and volume[:len(best)] == best
    assert volume[-1].startswith("About ") and "GPU memory per batch of 32." in volume[-1]


def _volume_prep(native: bool):
    from types import SimpleNamespace

    from pipeline.zstack_volume import VolumePlan, VolumeScale

    scale = VolumeScale(2.25, 0.75, 0.75) if native else VolumeScale(None, 0.75, 0.75)
    plan = VolumePlan("3d" if native else "linked", None, scale)
    return SimpleNamespace(cellpose=True, volume=object(), settings=SimpleNamespace(volume_plan=plan), images={})


@pytest.mark.parametrize("native, free, held", [(True, 9_000_000_000, 2), (True, 8_900_000_000, 1),
                                                (False, 9_000_000_000, 4), (False, 5_000_000_000, 2)])
def test_the_run_holds_its_tiles_to_the_batches_the_gpus_have_memory_for(monkeypatch, native, free, held):
    """The GPU limit reads the very bytes the preflight sentence states (4.5 GB native, 2.0 GB stitched)."""
    import pipeline.nanowell_parallel as parallel
    import pipeline.parallelism as parallelism
    from pipeline.nanowell_run import _tile_threads_why

    monkeypatch.setattr(parallel, "thread_budget", lambda environ=None: 4)
    monkeypatch.setattr(parallel, "gpu_in_use", lambda environ=None: True)
    monkeypatch.setattr(parallelism, "visible_gpu_free_bytes", lambda: [free])
    threads, why = _tile_threads_why(_volume_prep(native))
    assert threads == held
    if held < 4:
        assert why.startswith(f"GPU memory: the GPUs hold {held} batch(es)")
