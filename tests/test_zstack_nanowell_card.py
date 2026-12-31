"""Nanowell mode with *Whole volume* on the Analyze card and the command line, and the cost its preflight states.

The card is the real ``AnalyzeTab`` with nanowell mode on and *Whole volume* chosen; what is asserted is what reached the run
(the problems, the argv, the logged preflight line) and the cost function's own numbers against figures worked out here from
``m8``'s record, not read back from the code under test.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from analyze.nanowell_preflight import nanowell_input_report  # noqa: E402
from pipeline.nanowell_parallel import NanowellVolumeCost, nanowell_volume_cost  # noqa: E402
from tests._analyze_tab import tab  # noqa: E402, F401
from tests.test_nanowell_cli import SCHEMA  # noqa: E402
from tests.test_nanowell_form import _argv, _plate, _use_nanowell_schema  # noqa: E402
from util.acquisition_record import new_record, new_timepoint, read_record_file, write_record_file  # noqa: E402

#: M8 (``_Docs/Markdowns/Z_STACK_TRACKER.md`` §4, an NVIDIA L4): 32 nanowell crops of 160 px at anisotropy 3 made Cellpose run 335 network tiles at 5 planes and 353
#: at 11 (17.3 s and 18.2 s a crop), and the slower measured time a tile is 0.052 s.
M8_TILES = {5: 335, 11: 353}
SECONDS_A_TILE = 0.052
#: ``m8`` read 1,506 MB for a crop at 5 and at 11 planes, but loading the model peaked at 2,345 MB, so a crop worker is budgeted the
#: load's 2.35 GB. A field's figure is 4.5 GB.
GPU_BYTES_CROPS = 2_350_000_000
GPU_BYTES_FIELD = 4_500_000_000
MOSAIC = [(0.0, 0.0), (630.0, 0.0), (0.0, 630.0), (630.0, 630.0)]     # 2 x 2 tiles of 700 px with the declared 10 % overlap


def _record(planes: int, *, wells=("A01", "A02"), timepoints=("0h",), step=2.25) -> dict:
    """A record of *wells* x a 2 x 2 mosaic of 700 px tiles at 0.75 um, 10 % overlap, whose stacks hold *planes* planes *step* um
    apart (anisotropy 3 at 2.25, ``m8``'s)."""
    record = new_record(source_files=["a.czi"])
    for tp in timepoints:
        meta = new_timepoint()
        meta.update(pixel_size_um={"x": 0.75, "y": 0.75}, tile_size_px={"x": 700, "y": 700}, z_planes=planes, z_step_um=step,
                    declared_overlap_percent={"x": 10.0, "y": 10.0})
        record["timepoints"][tp] = meta
        for well in wells:
            for k, xy in enumerate(MOSAIC):
                record["tiles"].append({"well": well, "field": f"F{k}", "timepoint": tp, "mosaic_xy_px": list(xy),
                                        "stage_xy_um": None, "source_file": "a.czi"})
    return record


#: A custom format whose nanowell is 98.75 um across: a crop of it at 0.75 um is the 160 px ``m8`` measured (2 x 1.2 x 49.375 / 0.75 =
#: 158 px, and the window's two inclusive pixels). 22.5 um over 0.75 um is the 30 px Cellpose's model scale, so the volume is not
#: resampled and ``m8``'s tile counts hold.
OPTS = {"nanowell_format": "custom", "nanowell_pitch_um": "172", "nanowell_diameter_um": "98.75",
        "nanowell_cell_diameter_um": "22.5", "z_handling": "volume"}


def _sites_the_run_measures(record: dict, well="A01", timepoint="0h", pitch=172.0, diameter=98.75) -> tuple[int, int]:
    """``(nanowells of the lattice over one placed (well, timepoint) that sit on no seam, all of its nanowells)``, worked from the run's own
    ``ownership_report`` at the 8 offsets of the lattice the estimate uses (written out here, not read from it), each the largest over
    the offsets, as the estimate states "up to"."""
    import math

    import numpy as np

    from pipeline.tile_grid import ownership_report, place_from_record, tiles_from_record

    tiles, size, pixel, overlap = tiles_from_record(record, well, timepoint)
    plan = place_from_record(tiles, tile_size_px=size, pixel_size_um=pixel, declared_overlap_percent=overlap)
    rects = [p.rectangle() for p in plan.placements]
    step_y = pitch * math.sqrt(3) / 2
    left, top = min(r.left for r in rects), min(r.top for r in rects)
    right, bottom = max(r.right for r in rects), max(r.bottom for r in rects)
    owned = []
    for k in range(8):
        points = []
        for j, y in enumerate(np.arange(top + diameter + step_y * ((k * 3) % 8) / 8, bottom - diameter, step_y)):
            xs = np.arange(left + diameter + (pitch / 2 if j % 2 else 0.0) + pitch * k / 8, right - diameter, pitch)
            points += [(x, y) for x in xs]
        fused = len(ownership_report(plan, np.array(points), diameter, diameter / 10).fused_indices)
        owned.append((len(points), fused))
    total = max(t for t, _f in owned)
    return total - max(f for _t, f in owned), total


def _seam_tiles_the_run_blends(record: dict, well="A01", timepoint="0h", pitch=172.0, diameter=98.75, by_phase=False):
    """How many seam tiles a run blends over one placed (well, timepoint), at most (the largest over the 8 lattice offsets; *by_phase*
    gives each offset's): its blend sites at the 8 lattice offsets, binned the way
    ``nanowell_seams.seam_tiles`` bins them (a bin as wide as a real tile less ``2 * (radius + surround)``, never under a pitch), written
    out here rather than read from the estimate."""
    import math

    import numpy as np

    from pipeline.nanowell_measure import template_half
    from pipeline.tile_grid import ownership_report, place_from_record, tiles_from_record

    tiles, size, pixel, overlap = tiles_from_record(record, well, timepoint)
    plan = place_from_record(tiles, tile_size_px=size, pixel_size_um=pixel, declared_overlap_percent=overlap)
    rects = [p.rectangle() for p in plan.placements]
    width, height = rects[0].right - rects[0].left, rects[0].bottom - rects[0].top
    px = float(pixel["x"])
    reach = 2 * (diameter / 2 + template_half(diameter / 2 / px) * px + 0.5 * pitch)
    step = (max(width - reach, pitch), max(height - reach, pitch))
    step_y = pitch * math.sqrt(3) / 2
    left, top = min(r.left for r in rects), min(r.top for r in rects)
    right, bottom = max(r.right for r in rects), max(r.bottom for r in rects)
    counts = []
    for k in range(8):
        points = []
        for j, y in enumerate(np.arange(top + diameter + step_y * ((k * 3) % 8) / 8, bottom - diameter, step_y)):
            xs = np.arange(left + diameter + (pitch / 2 if j % 2 else 0.0) + pitch * k / 8, right - diameter, pitch)
            points += [(x, y) for x in xs]
        blend = ownership_report(plan, np.array(points), diameter, diameter / 10).blend_indices
        counts.append(len({(math.floor(points[i][0] / step[0]), math.floor(points[i][1] / step[1])) for i in blend}))
    return counts if by_phase else max(counts)


_NO_SEAM, ALL_SITES = _sites_the_run_measures(_record(11))
PER_PLAN = ALL_SITES                      # a seam site is measured too: from a seam tile blended from its covering tiles


def test_the_fixture_has_seam_sites_and_the_cost_counts_them():
    """The lattice has sites on a seam, and the volume run measures them (each from a seam tile), so the cost counts every site."""
    assert 0 < _NO_SEAM < ALL_SITES == PER_PLAN


@pytest.mark.parametrize("planes", [5, 11])
def test_the_volume_cost_follows_the_network_tiles_not_a_per_plane_figure(planes):
    cost = nanowell_volume_cost(_record(planes), OPTS, planes=planes, depth=planes)
    crops = 2 * PER_PLAN                                              # two wells, one timepoint
    assert cost.crops == crops
    assert cost.seconds == pytest.approx(crops * M8_TILES[planes] * SECONDS_A_TILE)
    assert cost.gpu_bytes == GPU_BYTES_CROPS
    assert (cost.wells, cost.tiles, cost.planes, cost.timepoints, cost.scope, cost.native_3d) == (
        2, 4, planes, 1, "nanowells", True)


def test_five_planes_and_eleven_cost_differently_and_not_in_proportion():
    five = nanowell_volume_cost(_record(5), OPTS, planes=5, depth=5)
    eleven = nanowell_volume_cost(_record(11), OPTS, planes=11, depth=11)
    assert eleven.seconds > five.seconds                                  # a cost that ignores the planes would be equal
    assert eleven.seconds / five.seconds == pytest.approx(353 / 335)      # and one per plane would be 11 / 5


def test_every_timepoint_is_segmented():
    cost = nanowell_volume_cost(_record(11, timepoints=("0h", "1h", "2h")), OPTS, planes=11, depth=11)
    assert cost.timepoints == 3 and cost.crops == 3 * 2 * PER_PLAN
    assert cost.seconds == pytest.approx(3 * 2 * PER_PLAN * 353 * SECONDS_A_TILE)


def test_a_whole_tile_scope_costs_every_tile_and_every_seam_tile():
    """Under ``--nanowell_segment_scope tile`` the run segments each 700 x 700 tile whole in 3-D and takes no crops: the unit
    is the tile (rescale 1, anisotropy 3, 11 planes: 33 x 700 x 700, 3 tiles along 700 in Y and X, 1 along 33). Each seam tile the
    run blends for the sites on a seam is segmented whole too, so it is counted beside the 4 placed tiles of each of the 2 wells."""
    from math import ceil

    seam_tiles = _seam_tiles_the_run_blends(_record(11))
    assert seam_tiles > 0, "the fixture's lattice has blend sites, or this test measures nothing"
    cost = nanowell_volume_cost(_record(11), {**OPTS, "nanowell_segment_scope": "tile"}, planes=11, depth=11)
    along = ceil(1.2 * 700 / 256)
    tiles = 33 * along * along + 700 * 1 * along + 700 * 1 * along
    assert (cost.scope, cost.crops, cost.gpu_bytes) == ("tile", 2 * (4 + seam_tiles), GPU_BYTES_FIELD)
    assert cost.seam_tiles == 2 * seam_tiles                         # the sentence splits the tiles into placed and seam
    assert cost.seconds == pytest.approx(2 * (4 + seam_tiles) * tiles * SECONDS_A_TILE)


def test_without_a_z_step_the_planes_are_stitched_and_cost_by_the_megapixel():
    cost = nanowell_volume_cost(_record(11, step=None), OPTS, planes=11, depth=11)
    assert (cost.native_3d, cost.gpu_bytes) == (False, 2_000_000_000)
    assert cost.seconds == pytest.approx(2 * PER_PLAN * 2.55 * 11 * 160 * 160 / 1e6)


def test_a_record_that_does_not_say_enough_costs_nothing():
    record = _record(11)
    del record["timepoints"]["0h"]["tile_size_px"]
    assert nanowell_volume_cost(record, OPTS, planes=11, depth=11) is None
    assert nanowell_volume_cost(_record(11), {**OPTS, "nanowell_format": ""}, planes=11, depth=11) is None
    unplaced = _record(11)
    for tile in unplaced["tiles"]:
        tile["mosaic_xy_px"] = None
    assert nanowell_volume_cost(unplaced, OPTS, planes=11, depth=11) is None


def _sentence(cost: NanowellVolumeCost) -> str:
    from analyze.z_cost import nanowell_volume_sentence

    return nanowell_volume_sentence(cost)


def test_the_sentence_states_the_time_the_nanowells_the_tiles_the_planes_and_the_gpu_memory():
    cost = nanowell_volume_cost(_record(11), OPTS, planes=11, depth=11)
    crops = 2 * PER_PLAN
    assert cost.seconds == pytest.approx(crops * 353 * SECONDS_A_TILE)
    minutes = round(crops * 353 * SECONDS_A_TILE / 60)
    assert _sentence(cost) == (f"About {minutes} minutes for up to {crops:,} nanowells in 2 wells (4 tiles \u00d7 11 planes), "
                               "segmentation on one GPU (measured on an NVIDIA L4), and about 2.4 GB of GPU memory at a time.")


def test_the_sentence_names_the_timepoints_when_there_are_several():
    cost = nanowell_volume_cost(_record(11, timepoints=("0h", "1h")), OPTS, planes=11, depth=11)
    assert f"for up to {4 * PER_PLAN:,} nanowells in 2 wells over 2 timepoints (4 tiles" in _sentence(cost)


def test_the_seam_tile_count_is_the_largest_over_the_lattice_offsets_not_their_mean():
    """The fixture's well A01 bins 0, 0, 0, 0, 3, 3, 6 and 7 seam tiles at its eight offsets (mean 2): the count the cost states
    is the 7, so "up to" is true of every offset; the mean would be below what four of the eight lattices blend."""
    from pipeline.nanowell_seams import seam_tile_estimate, seam_surround_um
    from pipeline.tile_grid import place_from_record, tiles_from_record

    record = _record(11)
    by_phase = _seam_tiles_the_run_blends(record, by_phase=True)
    assert sorted(by_phase) == [0, 0, 0, 0, 3, 3, 6, 7] and round(sum(by_phase) / 8) == 2
    tiles, size, pixel, overlap = tiles_from_record(record, "A01", "0h")
    plan = place_from_record(tiles, tile_size_px=size, pixel_size_um=pixel, declared_overlap_percent=overlap)
    surround = seam_surround_um(98.75, 172.0, float(pixel["x"]))
    assert seam_tile_estimate(plan, 172.0, 98.75, 9.875, surround) == 7


def test_the_seam_surround_is_one_function_the_run_and_the_cost_both_call(monkeypatch):
    """The surround a seam tile keeps (the crop half-width and half a pitch) decides the bins, so the run and the card's count must
    not each write it: the value is the formula, and replacing the function changes the count the cost states."""
    import pipeline.nanowell_seams as seams
    from pipeline.nanowell_measure import template_half

    assert seams.seam_surround_um(98.75, 172.0, 0.75) == template_half(98.75 / 2 / 0.75) * 0.75 + 0.5 * 172.0
    tile = {**OPTS, "nanowell_segment_scope": "tile"}
    honest = nanowell_volume_cost(_record(11), tile, planes=11, depth=11).seam_tiles
    monkeypatch.setattr(seams, "seam_surround_um", lambda diameter, pitch, px: 0.0)
    assert nanowell_volume_cost(_record(11), tile, planes=11, depth=11).seam_tiles != honest


def test_a_whole_tile_scope_is_worded_without_crops():
    sentence = _sentence(nanowell_volume_cost(_record(11), {**OPTS, "nanowell_segment_scope": "tile"}, planes=11, depth=11))
    seam_tiles = _seam_tiles_the_run_blends(_record(11))
    assert (f"for up to {2 * (4 + seam_tiles)} tiles ({2 * 4} placed and up to {2 * seam_tiles} seam tiles) in 2 wells "
            "(4 tiles a well \u00d7 11 planes), segmentation of each whole tile on one GPU") in sentence
    assert "nanowells" not in sentence and sentence.endswith("and about 4.5 GB of GPU memory at a time.")


@pytest.mark.parametrize("seconds, words", [(0.2, "1 second"), (1.4, "1 second"), (1.6, "2 seconds"), (90, "2 minutes"),
                                            (3744, "62 minutes"), (7200, "2 hours")])
def test_a_duration_is_singular_when_the_number_is_one(seconds, words):
    from analyze.z_cost import _duration

    number, unit = _duration(seconds)
    assert f"{number:g} {unit}" == words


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
    """The logged line, against figures worked here: the nanowells the run's ownership rule leaves to measure on the plate's own
    layout, and ``m8``'s seconds a network tile over the tiles Cellpose runs for one crop (30 px at 4.3 um: ``ceil(2 x 1.2 x 50 /
    4.3) + 2``; 19.5 um cells at 4.3 um are 4.5 px, so the volume is resampled by 30 / 4.53 and anisotropy is 2.25 / 4.3)."""
    from math import ceil

    root = _on_the_card(tab, qtbot, tmp_path, monkeypatch)
    logged: list[str] = []
    monkeypatch.setattr(tab, "_log_line", lambda text, tag="INFO": logged.append(text))
    assert tab._validate_run_request() is not None
    record = read_record_file(root / "in" / "acquisition.json")
    crops, _all = _sites_the_run_measures(record, "A01", "0h", 172.0, 100.0)
    rescale = 30 / (19.5 / 4.3)
    z, side = int(11 * (2.25 / 4.3) * rescale), int(30 * rescale)
    along = lambda n: 1 if n <= 256 else ceil(1.2 * n / 256)                      # noqa: E731
    tiles = z * along(side) ** 2 + 2 * side * along(z) * along(side)
    seconds = crops * tiles * SECONDS_A_TILE
    expected = (f"Nanowells: About {seconds / 3600:.1f} hours for up to {crops:,} nanowells in 1 well (4 tiles \u00d7 11 planes), "
                "segmentation on one GPU (measured on an NVIDIA L4), and about 2.4 GB of GPU memory at a time.")
    assert expected in logged, logged


def test_the_cards_own_per_field_cost_is_not_shown_for_a_nanowell_run(tab, qtbot, tmp_path, monkeypatch):
    _on_the_card(tab, qtbot, tmp_path, monkeypatch)
    assert tab._z_cost_lbl.isHidden()


def test_the_report_adds_the_volume_line_only_for_a_volume(tmp_path):
    root = _volume_plate(tmp_path)
    base = {"filename_schema": ":".join(SCHEMA), "filename_sep": "_", "nanowell_format": "100um", "nanowell_margin_um": ""}
    _problems, volume = nanowell_input_report(str(root), {**base, "z_handling": "volume"})
    _problems, best = nanowell_input_report(str(root), {**base, "z_handling": "best_focus"})
    assert len(volume) == len(best) + 1 and volume[:len(best)] == best
    assert volume[-1].startswith("About ") and volume[-1].endswith("of GPU memory at a time.")


def _volume_prep(native: bool, scope: str = "nanowells"):
    from types import SimpleNamespace

    import numpy as np

    from pipeline.zstack_volume import VolumePlan, VolumeScale

    scale = VolumeScale(2.25, 0.75, 0.75) if native else VolumeScale(None, 0.75, 0.75)
    plan = VolumePlan("3d" if native else "linked", None, scale)
    return SimpleNamespace(cellpose=True, stack_planes=0, stack_itemsize=2, volume=object(), settings=SimpleNamespace(volume_plan=plan, segment_scope=scope),
                           located=SimpleNamespace(pixel_size_um=0.75), images={"F0": np.zeros((100, 100), np.float32)})


def test_free_gpu_memory_does_not_raise_the_tile_threads_the_host_memory_holds_to_one(monkeypatch):
    """The GPU holds one crop at a time per worker (the segmenter is serialised and ``segment_many`` loops), so a volume run's
    tile threads are decided by the host's memory alone: with 40 GB of GPU free and room for one tile on the host, one tile."""
    import pipeline.nanowell_parallel as parallel
    import pipeline.nanowell_run as run
    import pipeline.parallelism as parallelism

    prep = _volume_prep(True)
    pixels = prep.images["F0"].size
    held = 2 * prep.images["F0"].nbytes
    monkeypatch.setattr(parallel, "thread_budget", lambda environ=None: 4)
    monkeypatch.setattr(parallel, "gpu_in_use", lambda environ=None: True)
    monkeypatch.setattr(parallelism, "visible_gpu_free_bytes", lambda: [40_000_000_000])
    monkeypatch.setattr(run, "_thread_share", lambda: held + int(1.5 * pixels * run.TILE_WORK_BYTES_PER_PX))
    threads, why = run._tile_threads_why(prep)
    assert (threads, why.startswith("memory:")) == (1, True)


def test_a_seam_tile_of_a_stack_costs_its_covering_stacks_in_the_tile_threads(monkeypatch):
    """A thread that blends a seam tile of an 11-plane stack holds up to four covering tiles' stacks as read and the seam tile's
    blend (its output and working set), so a share that holds two threads' tile reads and work holds only one once a seam tile is among the timepoint's images."""
    import numpy as np

    import pipeline.nanowell_parallel as parallel
    import pipeline.nanowell_run as run

    prep = _volume_prep(True)
    pixels = prep.images["F0"].size
    prep.stack_planes, prep.stack_itemsize = 11, 2
    held = 2 * prep.images["F0"].nbytes
    per_thread = pixels * run.TILE_WORK_BYTES_PER_PX + run._stack_bytes(11, pixels, 2)
    monkeypatch.setattr(parallel, "thread_budget", lambda environ=None: 4)
    monkeypatch.setattr(parallel, "gpu_in_use", lambda environ=None: True)
    monkeypatch.setattr(run, "_thread_share", lambda: held + int(2.5 * per_thread))
    assert run._tile_threads_why(prep)[0] == 2                       # no seam tile: two threads' reads fit
    prep.images["seam:0"] = np.zeros((100, 100), np.float32)
    held = 2 * sum(img.nbytes for img in prep.images.values())
    monkeypatch.setattr(run, "_thread_share", lambda: held + int(2.5 * per_thread))
    assert run._seam_blend_bytes(11, prep.images['F0'].shape, 2, pixel_size_um=0.75) == (
        4 * 11 * pixels * 2 + 11 * pixels * 4 + pixels * run.SEAM_BLEND_BYTES_PER_PX)
    assert run._tile_threads_why(prep)[0] == 1                       # a seam tile's blend is counted: not two


def test_the_tile_threads_blend_a_seam_tile_at_the_pixel_size_the_timepoint_was_located_at(monkeypatch):
    """``_tile_threads_why`` hands ``_seam_blend_bytes`` the located pixel size (``prep.located.pixel_size_um``), which decides the
    blend's square: a 450² seam tile is blended on a 451² square at 0.7 µm (``ceil(450 / 0.7)`` rounds up past it, so the square and a
    copy are counted) and on a 450² one at 1.0 µm. The share is set to exactly twice what one thread costs at 1.0 µm, so a pixel size
    taken as 1.0 instead of the located 0.7 holds two threads where the blend's real square holds one."""
    import numpy as np

    import pipeline.nanowell_parallel as parallel
    import pipeline.nanowell_run as run

    prep = _volume_prep(True)
    prep.located.pixel_size_um = 0.7
    prep.stack_planes, prep.stack_itemsize = 11, 2
    prep.images["seam:0"] = np.zeros((450, 450), np.float32)
    pixels, held = 450 * 450, 2 * sum(img.nbytes for img in prep.images.values())

    def per_thread(pixel_size_um):
        return (pixels * run.TILE_WORK_BYTES_PER_PX + run._stack_bytes(11, pixels, 2)
                + run._seam_blend_bytes(11, (450, 450), 2, pixel_size_um=pixel_size_um))

    assert per_thread(0.7) - per_thread(1.0) == 11 * (451 ** 2 - 450 ** 2) * 4 + 451 ** 2 * run.SEAM_BLEND_BYTES_PER_PX \
        - 450 ** 2 * run.SEAM_BLEND_BYTES_PER_PX + 11 * 450 ** 2 * 4              # the two figures differ by the larger square and its copy
    monkeypatch.setattr(parallel, "thread_budget", lambda environ=None: 4)
    monkeypatch.setattr(parallel, "gpu_in_use", lambda environ=None: True)
    monkeypatch.setattr(run, "_thread_share", lambda: held + 2 * per_thread(1.0))
    threads, why = run._tile_threads_why(prep)
    assert threads == 1
    assert why.startswith("memory:")
    prep.located.pixel_size_um = 1.0
    assert run._tile_threads_why(prep)[0] == 2                       # at 1.0 µm the same share holds two: the pixel size is read


def test_a_nanowell_crop_run_caps_its_wells_on_the_crop_figure_not_the_field_figure(monkeypatch):
    """``fit_volume_workers`` (the run's cap on wells in parallel) reads the same key the preflight states: 2.35 GB for crops (the
    model load's peak, N14), so a GPU with 9 GB free holds 3 wells where the field's 4.5 GB would hold 2, and one with 4.5 GB
    free holds 1 where the crops' own 1.5 GB (or the 2.0 GB once budgeted) would hold 2; a whole-tile scope keeps the field's."""
    import logging

    import pipeline.parallelism as parallelism
    from pipeline.zstack_volume import VolumePlan, VolumeScale, fit_volume_workers

    monkeypatch.setattr(parallelism, "visible_gpu_free_bytes", lambda: [9_000_000_000])
    plan = VolumePlan("3d", None, VolumeScale(2.25, 0.75, 0.75))
    log = logging.getLogger("n7")

    def cap(spec):
        kwargs = {"z_spec": None} if spec is None else {"z_spec": None, "_nanowell": spec}
        return fit_volume_workers(plan, kwargs, [], 8, 1, log, segmentation_method="cellpose", available=10 ** 12)

    assert cap({"segment_scope": "nanowells"}) == 3
    assert cap({"segment_scope": "tile"}) == 2
    assert cap(None) == 2                                           # a plate run: the field figure
    monkeypatch.setattr(parallelism, "visible_gpu_free_bytes", lambda: [4_500_000_000])
    assert cap({"segment_scope": "nanowells"}) == 1                 # every worker loads the model first: 2.35 GB each
    monkeypatch.setattr(parallelism, "visible_gpu_free_bytes", lambda: [9_000_000_000])

    # The options as the run builds them: the default whole-tile scope leaves segment_scope out of the options, and an
    # absent scope is the tile scope, so it must keep the field figure.
    from pipeline.cli_args import build_parser, nanowell_options_from_args

    def run_spec(*flags):
        args = build_parser().parse_args(["--input_dir", "in", "--output_dir", "out", "--z_handling", "volume",
                                          "--nanowell_format", "100um", "--phase_token", "BF", *flags])
        def refused(message):
            raise AssertionError(message)

        return nanowell_options_from_args(args, refused)

    assert cap(run_spec("--nanowell_segment_scope", "tile")) == 2
    assert cap(run_spec("--nanowell_segment_scope", "nanowells")) == 3




@pytest.mark.parametrize("planes, width, height, pixel_size", [
    (3, 600, 600, 1.0), (9, 600, 600, 1.0), (60, 600, 450, 1.0), (11, 1024, 768, 1.0),
    (3, 1024, 512, 1.0),                                      # a rectangle of a quarter the square's pixels: copy and square both counted
    (3, 200, 200, 1.0), (60, 200, 200, 1.0), (3, 256, 256, 1.0), (60, 300, 300, 1.0),     # small tiles: 200² is the smallest the figure claims
    (120, 450, 450, 0.7), (80, 504, 504, 0.2),                 # squares whose crop rounds up to a pixel more than the tile: S + 1 square, copied
])
def test_the_seam_blend_figure_covers_what_a_blend_holds_when_measured(planes, width, height, pixel_size):
    """``SEAM_BLEND_BYTES_PER_PX`` is a measurement, not a guess: blending a seam tile from four uint16 tiles with ``tracemalloc``
    holds no more above the tiles' own stacks than ``_seam_blend_bytes`` states for the output and the working set, square and
    non-square alike (the blend asks for a square of the longer side, and a rectangle is copied out of it; a figure counted on the
    tile's own pixels held 614 MiB where it stated 462 at 2048 x 1536 and 11 planes), and at a pixel size where the crop rounds up
    to a pixel more than the tile's side, which makes a square tile's blend a square plus a copy (1092 MiB held against 878 stated
    for 1536 x 1536 and 60 planes at 0.2 µm; the 450² case at 0.7 µm is the same shape, smaller). The figure is an upper bound,
    not a fit: it stays above half of what is held. It measures a **warm** blend, as a run pays: locating has imported
    ``scipy.ndimage`` and the seam tiles' 2-D geometry blend has run ``fused_crop`` before any stack is blended, so a first blend
    in a fresh process (which holds 14 MiB at 256² and 3 planes, mostly the import) is not the figure's subject; 200² is the
    smallest size claimed."""
    import tracemalloc

    import scipy.ndimage  # noqa: F401  # what locating has already imported by the time a stack is blended

    import numpy as np

    import pipeline.nanowell_run as run
    from pipeline.nanowell_seams import _blended_loader

    px = pixel_size
    rng = np.random.default_rng(0)
    rects = {f"t{i}": (x * px, y * px, (x + width) * px, (y + height) * px)
             for i, (x, y) in enumerate([(0, 0), (width - 148, 0), (0, height - 148), (width - 148, height - 148)])}
    stacks = {t: rng.integers(0, 60000, (planes, height, width), dtype=np.uint16) for t in rects}
    frames = {"seam:0": (((width - 74.0) * px, (height - 74.0) * px), (width * px, height * px))}
    load = _blended_loader(lambda t: stacks[t], frames, rects, px)
    tracemalloc.start()
    tracemalloc.reset_peak()
    before = tracemalloc.get_traced_memory()[0]
    out = load("seam:0")
    peak = tracemalloc.get_traced_memory()[1] - before
    tracemalloc.stop()
    assert out.shape == (planes, height, width) and out.dtype == np.float32
    stated = (run._seam_blend_bytes(planes, (height, width), 2, pixel_size_um=px)
              - run.SEAM_BLEND_TILES * planes * width * height * 2)
    assert peak <= stated, (peak, stated)
    assert peak > stated / 2, "the figure is far above what a blend holds: it would cap threads for memory they do not use"


def test_a_square_whose_crop_rounds_up_is_counted_on_the_larger_square_and_its_copy():
    """``fused_crop`` makes ``ceil(side / pixel)`` pixels across, which is one more than the tile's side where the division lands
    just above it (504 pixels of 0.2 µm, 450 of 0.7 µm): the blend is then a 505² (451²) square from which the 504² (450²)
    tile is copied, and the figure counts both; at a pixel size that divides exactly (1.0) the same tile is a square and no copy."""
    import pipeline.nanowell_run as run

    c, o = run.SEAM_BLEND_BYTES_PER_PX, run.SEAM_BLEND_OUTPUT_ITEMSIZE
    rounds = run._seam_blend_bytes(10, (504, 504), 2, pixel_size_um=0.2)
    assert rounds == 4 * 10 * 504 ** 2 * 2 + 10 * 505 ** 2 * o + 505 ** 2 * c + 10 * 504 ** 2 * o
    assert run._seam_blend_bytes(40, (450, 450), 2, pixel_size_um=0.7) == (
        4 * 40 * 450 ** 2 * 2 + 40 * 451 ** 2 * o + 451 ** 2 * c + 40 * 450 ** 2 * o)
    assert run._seam_blend_bytes(10, (504, 504), 2, pixel_size_um=1.0) == 4 * 10 * 504 ** 2 * 2 + 10 * 504 ** 2 * o + 504 ** 2 * c


def test_a_non_square_seam_tile_is_counted_on_its_square_and_its_copy():
    """The blend's square (the longer side squared) carries the output and the working set, and a rectangle adds the copy cut
    from the square; a square tile adds none."""
    import pipeline.nanowell_run as run

    c, o = run.SEAM_BLEND_BYTES_PER_PX, run.SEAM_BLEND_OUTPUT_ITEMSIZE
    figure = lambda planes, shape: run._seam_blend_bytes(planes, shape, 2, pixel_size_um=1.0)      # noqa: E731
    assert figure(11, (1536, 2048)) == 4 * 11 * 1536 * 2048 * 2 + 11 * 2048 ** 2 * o + 2048 ** 2 * c + 11 * 1536 * 2048 * o
    assert figure(11, (2048, 1536)) == figure(11, (1536, 2048))     # whichever way it lies
    assert figure(11, (1024, 1024)) == 4 * 11 * 1024 ** 2 * 2 + 11 * 1024 ** 2 * o + 1024 ** 2 * c
    assert figure(1, (1536, 2048)) == 0




def test_a_record_that_holds_no_depth_is_costed_at_the_files_depth():
    """The record states the Z step but not the depth: the form passes the files' depth, so the planes measured (every one, or
    every second) are named, the spacing is known and native 3-D is costed, never a fall back to stitching for want of a depth."""
    record = _record(11)
    record["timepoints"]["0h"]["z_planes"] = None
    assert nanowell_volume_cost(record, OPTS, planes=11, depth=11).native_3d
    strided = nanowell_volume_cost(record, {**OPTS, "z_step_every": 2}, planes=6, depth=11)
    assert strided.native_3d and strided.planes == 6


def test_the_seam_site_estimate_is_the_worst_lattice_offset_not_the_mean():
    """The two counts are each the largest over the eight offsets, as the "up to" the cost sentence says; the fixture's offsets
    disagree, so a mean (or any one offset) is a different number."""
    import numpy as np

    from pipeline.tile_grid import lattice_phases, ownership_report, place_from_record, seam_site_estimate, tiles_from_record

    pitch, diameter = 172.0, 98.75
    tiles, size, pixel, overlap = tiles_from_record(_record(11), "A01", "0h")
    plan = place_from_record(tiles, tile_size_px=size, pixel_size_um=pixel, declared_overlap_percent=overlap)
    rects = [p.rectangle() for p in plan.placements]
    phases = list(lattice_phases(rects, pitch, diameter, 8))
    fused = [len(ownership_report(plan, points, diameter, diameter / 10).fused_indices) for points in phases]
    totals = [len(points) for points in phases]
    assert len(set(fused)) > 1 and max(fused) != round(float(np.mean(fused))), "the offsets must disagree to tell max from mean"
    assert seam_site_estimate(plan, pitch, diameter, diameter / 10) == (max(fused), max(totals))
