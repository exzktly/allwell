"""Test detection's job carries the form's Z handling, and the Playground's array search reads a stack.

No tile is rendered into a run here (the rendered half is ``test_zstack_nanowell_preview.py``): the dialog is built for
real and asked for its job, the job's compute is asked what it hands ``preview_timepoint``, and the Playground's montage
is made from a small archive of stacks.
"""
from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

import numpy as np
import pytest
import tifffile
from PySide6.QtWidgets import QWidget

from pipeline.zstack import ZSpec, write_stack
from tests._nanowell_stack import phase_stack
import services.nanowell_preview_job as job_mod


class _FormState:
    filename_sep = "_"


class _Tab(QWidget):
    """The Analyze tab as the preview window asks it: the options, the schema, the phase token and the Z values."""

    def __init__(self, z_values):
        super().__init__()
        self._z_values = z_values
        self._form_state = _FormState()

    def _collect_run_options(self):
        return {}

    def _build_schema_arg(self):
        return "experiment_channel_well_fov_timepoint"

    def _phase_token(self):
        return "PHASE"

    def _z_option_values(self):
        return dict(self._z_values)


def _job_of(qtbot, monkeypatch, z_values) -> dict:
    from analyze import nanowell_section
    from analyze.domain import nanowell_fields
    from analyze.nanowell_preview import NanowellPreviewWindow

    monkeypatch.setattr(nanowell_section, "settings_from_opts", lambda opts: "settings")
    monkeypatch.setattr(nanowell_fields, "pattern_from_opts", lambda opts: None)
    tab = _Tab(z_values)
    qtbot.addWidget(tab)
    window = NanowellPreviewWindow(tab, {"A01": Path("A01.zip")}, {"A01": ["t0"]})
    qtbot.addWidget(window)
    return window._job()


def test_the_job_carries_the_forms_z_values(qtbot, monkeypatch):
    job = _job_of(qtbot, monkeypatch, {"z_handling": "plane", "z_plane_index": 5, "z_range_index": None,
                                       "z_step_every": None})
    assert job["z"] == {"handling": "plane", "plane_index": 5, "range_index": None, "step_every": 1}   # the index, not "6"
    ranged = _job_of(qtbot, monkeypatch, {"z_handling": "best_focus", "z_plane_index": None, "z_range_index": "2:8",
                                          "z_step_every": 2})
    assert ranged["z"] == {"handling": "best_focus", "plane_index": None, "range_index": [2, 8], "step_every": 2}
    none = _job_of(qtbot, monkeypatch, {"z_handling": None, "z_plane_index": None, "z_range_index": None,
                                        "z_step_every": None})
    assert none["z"]["handling"] is None
    assert job_mod.z_spec_of(ranged) == ZSpec("best_focus", None, (2, 8), 2)
    json.dumps(ranged["z"])                                              # JSON-plain
    volume = _job_of(qtbot, monkeypatch, {"z_handling": "volume", "z_plane_index": None, "z_range_index": None,
                                          "z_step_every": None, "z_step_um": 2.0, "pixel_size_um": 0.65,
                                          "z_volume_method": "linked"})
    assert volume["z"] == {"handling": "volume", "plane_index": None, "range_index": None, "step_every": 1,
                           "z_step_um": 2.0, "pixel_size_um": 0.65, "z_volume_method": "linked"}   # the plan's three inputs
    blank = _job_of(qtbot, monkeypatch, {"z_handling": "volume", "z_plane_index": None, "z_range_index": None,
                                         "z_step_every": None})
    assert blank["z"]["z_step_um"] is None and blank["z"]["pixel_size_um"] is None     # blank: from the record
    json.dumps(volume["z"])


def _compute_recording(monkeypatch, job) -> list:
    import pipeline.nanowell_preview as preview

    seen: list = []
    monkeypatch.setattr(preview, "preview_timepoint", lambda *args, **kwargs: seen.append(kwargs) or "result")
    job_mod.compute({"zip": "A01.zip", "well": "A01", "timepoint": "t0", "settings": None,
                     "schema": "experiment_channel_well_fov_timepoint", "sep": "_", "phase_token": "PHASE", **job})
    return seen


def test_compute_passes_a_zspec_and_an_old_job_runs(monkeypatch):
    z = {"handling": "plane", "plane_index": 3, "range_index": [1, 6], "step_every": 2}
    (kwargs,) = _compute_recording(monkeypatch, {"z": z})
    assert kwargs["z_spec"] == ZSpec("plane", 3, (1, 6), 2)                  # the range and the stride travel too
    (old,) = _compute_recording(monkeypatch, {})
    assert old["z_spec"] is None                                             # a job file from before: no handling
    (off,) = _compute_recording(monkeypatch, {"z": {"handling": None, "plane_index": None, "range_index": None,
                                                    "step_every": 1}})
    assert off["z_spec"] is None


def _volume_job(tmp_path, **z) -> dict:
    from pipeline.nanowell_run import NanowellSettings
    from tests._nanowell_stack import write_stack_archive

    write_stack_archive(tmp_path / "A01.zip", {"F0": np.zeros((5, 8, 8), dtype=np.float32)}, timepoint="0h", scratch=tmp_path)
    z = {"handling": "volume", "plane_index": None, "range_index": None, "step_every": 1, "z_step_um": None,
         "pixel_size_um": None, "z_volume_method": None, **z}
    return {"zip": tmp_path / "A01.zip", "settings": NanowellSettings("100um"), "z": z}


def test_compute_resolves_the_runs_volume_plan_from_the_forms_z_step(monkeypatch, tmp_path):
    """The plan is the run's (``resolve_volume_plan``), from the card's entries; a blank Z step takes the run's fallback and
    says the run's sentence."""
    import pipeline.nanowell_preview as preview

    seen: list = []
    monkeypatch.setattr(preview, "preview_timepoint", lambda *a, **k: seen.append((a[3], k)) or "result")
    base = {"well": "A01", "timepoint": "0h", "schema": "experiment_channel_well_fov_timepoint", "sep": "_",
            "phase_token": "PHASE"}
    # No record: the tiles are placed from the described grid, at its 0.5 µm, and that is the size the volume is measured at.
    grid = {"pattern": {"grid": [1, 1], "scan": "top-left-row", "overlap_percent": 10.0, "pixel_size_um": 0.5}}
    job_mod.compute({**base, **_volume_job(tmp_path, z_step_um=2.0), **grid})
    settings, kwargs = seen[-1]
    assert settings.volume_plan.volume_method == "3d"
    assert (settings.volume_plan.scale.z_um, settings.volume_plan.scale.x_um) == (2.0, 0.5)
    assert kwargs["plan_notes"] == []
    # A typed pixel size the tiles are not placed at is not used, and the preview says so as the run does.
    job_mod.compute({**base, **_volume_job(tmp_path, z_step_um=2.0, pixel_size_um=0.65), **grid})
    settings, kwargs = seen[-1]
    assert settings.volume_plan.scale.x_um == 0.5
    assert kwargs["plan_notes"] == [
        "The nanowell run measures at its tiles' pixel size, 0.5 µm, not the 0.65 µm entered as the pixel size: its areas, "
        "volumes and 3-D segmentation all use the one size."]
    job_mod.compute({**base, **_volume_job(tmp_path)})                       # nothing typed, no record: no Z step
    settings, kwargs = seen[-1]
    assert settings.volume_plan.volume_method == "linked"                    # the run's fallback
    assert kwargs["plan_notes"] == ["Cellpose in 3-D needs the Z step, so each plane was segmented and stitched into 3-D cells."]
    from pipeline import zstack_volume
    from pipeline.nanowell_run import NANOWELL_SEGMENTATION_METHOD

    engines: list = []
    real = zstack_volume.resolve_volume_plan_with_notes
    monkeypatch.setattr(zstack_volume, "resolve_volume_plan_with_notes",
                        lambda args, folder: engines.append((args.segmentation_method, args.z_range_index)) or real(args, folder))
    job_mod.compute({**base, **_volume_job(tmp_path, range_index=[1, 3])})
    assert engines == [(NANOWELL_SEGMENTATION_METHOD, (1, 3))]               # the run's engine; the range as the spec holds it
    job_mod.compute({**base, **_volume_job(tmp_path, handling="max")})       # any other handling has no plan
    settings, kwargs = seen[-1]
    assert settings.volume_plan is None and kwargs["plan_notes"] == []


def test_the_preview_hands_locate_timepoint_only_two_d_images_equal_to_the_geometry_images(monkeypatch, tmp_path):
    """The preview used to pass whatever ``_read_tif`` read, which for a stack is a multi-page array."""
    import process_microscopy as pm
    from pipeline import nanowell_run as nr
    from pipeline.nanowell_preview import preview_timepoint
    from tests._nanowell_run_fixture import build_well
    from tests._nanowell_stack import stack_tiles, write_stack_archive
    from util.acquisition_record import write_record_file

    rendered, record = build_well(rows=2, cols=2, timepoint="0h")
    focus = {name: 1 + n % 3 for n, name in enumerate(rendered.images)}
    phase = stack_tiles(rendered, focus)
    plate = tmp_path / "in"
    plate.mkdir()
    write_stack_archive(plate / "A01.zip", phase, timepoint="0h", scratch=tmp_path)
    write_record_file(plate / "acquisition.json", record)
    given: dict = {}

    def locating(timepoint, record, well, images, settings, **kwargs):
        given.update(images)
        raise RuntimeError("stop here: only the images are of interest")

    monkeypatch.setattr(nr, "locate_timepoint", locating)
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    with pytest.raises(RuntimeError, match="stop here"):
        preview_timepoint(plate / "A01.zip", "A01", "0h", nr.NanowellSettings("100um"),
                          grouper=pm.find_image_groups_in_zip, parse=pm.parse_filename,
                          schema=["experiment", "channel", "well", "fov", "timepoint"], sep="_", phase_token="PHASE",
                          scratch=scratch, z_spec=ZSpec("max"))
    assert set(given) == set(phase) and all(image.ndim == 2 for image in given.values())
    for tile, stack in phase.items():
        sharp = np.asarray(stack[focus[tile]], dtype=np.float32)
        assert np.array_equal(given[tile], sharp)                                # the run's geometry image, plane by plane


def _stack_archive(tmp_path) -> tuple[Path, dict]:
    """A 2 x 2 well of five-plane stacks, each sharp on a plane that is never page 0: ``{tile: its phase stack}``."""
    from tests._nanowell_run_fixture import build_well

    rendered, record = build_well(rows=2, cols=2, rotation=9.0, radius_fraction=0.3)
    path = tmp_path / "A01.zip"
    member = tmp_path / "member.tif"
    stacks = {}
    with zipfile.ZipFile(path, "w") as zf:
        for n, (name, image) in enumerate(rendered.images.items()):
            stacks[name] = phase_stack(image, 1 + n % 3)
            write_stack(member, stacks[name], z_step_um=None)
            zf.write(member, f"exp_Phase_A01_{name}_T0.tif")
    (tmp_path / "acquisition.json").write_text(json.dumps(record))
    focus = {name: 1 + n % 3 for n, name in enumerate(rendered.images)}
    return path, {name: np.asarray(stacks[name][focus[name]], dtype=np.float32) for name in stacks}


def _located_on(monkeypatch, path, **kwargs):
    """``(montage, the images locate_timepoint was given)`` for ``montage_from_archive(path, **kwargs)``."""
    from pipeline import nanowell_run as nr
    from review.features.image_browser.playground import nanowell_compute as nc

    given: dict = {}
    real = nr.locate_timepoint

    def spy(timepoint, record, well, images, *args, **kw):
        given.update(images)
        return real(timepoint, record, well, images, *args, **kw)

    monkeypatch.setattr(nr, "locate_timepoint", spy)
    return nc.montage_from_archive(path, **kwargs), given


def test_playground_montage_of_a_stack_uses_best_focus_and_says_so(tmp_path, monkeypatch):
    from review.features.image_browser.playground import nanowell_compute as nc

    path, sharp = _stack_archive(tmp_path)
    montage, given = _located_on(monkeypatch, path)
    assert montage.ok, montage.reason
    assert (f"Tiles are stacks: {nc.STACK_CAPTION}." in montage.notes
            and nc.STACK_CAPTION == "located on each tile's sharpest phase plane, as a Z-stack run locates them")
    assert set(given) == set(sharp)
    for tile, image in sharp.items():                           # the sharp plane of each tile, never its page 0
        assert np.array_equal(given[tile], image)
    assert dict(montage.facts)["Tiles"] == "4 (2 × 2 grid)"


def test_a_dataset_that_read_page_zero_is_searched_on_page_zero_and_does_not_say_otherwise(tmp_path, monkeypatch):
    from review.features.image_browser.playground import nanowell_compute as nc

    path, sharp = _stack_archive(tmp_path)
    montage, given = _located_on(monkeypatch, path, z_spec=nc.DATASET_READ_PAGE_0)
    assert montage.ok, montage.reason
    assert not any("sharpest phase plane" in note for note in montage.notes)
    assert set(given) == set(sharp)
    with zipfile.ZipFile(path) as zf:                           # each tile's page 0 as stored, read independently
        page_zero = {tile: tifffile.imread(io.BytesIO(zf.read(f"exp_Phase_A01_{tile}_T0.tif")), key=0)
                     for tile in sharp}
    for tile, image in sharp.items():
        assert np.array_equal(given[tile], np.asarray(page_zero[tile], dtype=given[tile].dtype))
        assert not np.array_equal(given[tile], image)           # and page 0 is not the sharp plane


def test_the_controller_passes_the_datasets_own_handling_or_its_page_zero(tmp_path, monkeypatch):
    import types

    import review.features.image_browser.playground.controller as pc

    recorded: list = []
    monkeypatch.setattr(pc._nanowell_compute, "montage_from_archive",
                        lambda path, **kw: recorded.append(kw["z_spec"]) or types.SimpleNamespace(ok=False, reason=""))
    monkeypatch.setattr(pc, "_start_nanowell_search", lambda ctx, job, what: job())
    archive = tmp_path / "A01.zip"

    def ctx(info):
        dataset = types.SimpleNamespace(in_dir=tmp_path, pipeline_info=info)
        return types.SimpleNamespace(state=types.SimpleNamespace(dataset=dataset))

    pc.playground_nanowell_from_archive(ctx({"z": {"handling": "plane", "plane_index": 3}}), archive)
    pc.playground_nanowell_from_archive(ctx({}), archive)                       # a dataset that recorded no handling
    pc.playground_nanowell_from_archive(types.SimpleNamespace(state=types.SimpleNamespace(
        dataset=types.SimpleNamespace(in_dir=None, pipeline_info=None))), archive)   # no dataset
    assert recorded[0] == ZSpec("plane", 3, None, 1)
    from review.features.image_browser.playground import nanowell_compute as nc

    assert recorded[1] is nc.DATASET_READ_PAGE_0 and recorded[2] is None


def test_a_footprint_outline_is_drawn_dashed_and_a_two_d_outline_whole(qtbot):
    from analyze.nanowell_preview import render_crop

    ring = np.zeros((20, 20), dtype=bool)
    ring[4:16, 4:16] = True
    ring[5:15, 5:15] = False
    labels = np.zeros((20, 20), dtype=int)
    labels[5:15, 5:15] = 1

    def red(crop) -> np.ndarray:
        image = render_crop(crop, size=20).toImage()                        # 20 px: one crop pixel to one drawn pixel
        return np.array([[image.pixelColor(x, y).red() > 200 and image.pixelColor(x, y).green() < 60
                          for x in range(20)] for y in range(20)])

    base = {"rim": np.zeros((20, 20)), "labels": labels, "scale": (0.0, 1.0)}
    dashed = red({**base, "outlines": ring})
    from ui.dash_mask import look_only_dash_mask

    keep = ring & look_only_dash_mask(*ring.shape)                          # the pixels the shared look-only rule selects
    assert (ring & ~keep).any() and keep.any()                              # the fixture has dashes and gaps
    assert np.array_equal(dashed, keep)                                     # exactly those, not merely some of the ring
    whole = red(base)                                                       # no footprints: the labels' own edge, solid
    assert whole.sum() > dashed.sum()
