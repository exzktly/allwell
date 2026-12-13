"""Test detection's job carries the form's Z handling, and the Playground's array search reads a stack (row N6, stage 1).

No tile is rendered into a run here (the rendered half is ``test_zstack_nanowell_preview.py``): the dialog is built for
real and asked for its job, the job's compute is asked what it hands ``preview_timepoint``, and the Playground's montage
is made from a small archive of stacks.
"""
from __future__ import annotations

import json
import zipfile
from pathlib import Path

import numpy as np
import pytest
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


def _stack_archive(tmp_path) -> Path:
    from tests._nanowell_run_fixture import build_well

    rendered, record = build_well(rows=2, cols=2, rotation=9.0, radius_fraction=0.3)
    path = tmp_path / "A01.zip"
    member = tmp_path / "member.tif"
    with zipfile.ZipFile(path, "w") as zf:
        for n, (name, image) in enumerate(rendered.images.items()):
            write_stack(member, phase_stack(image, 1 + n % 3), z_step_um=None)
            zf.write(member, f"exp_Phase_A01_{name}_T0.tif")
    (tmp_path / "acquisition.json").write_text(json.dumps(record))
    return path


def test_playground_montage_of_a_stack_uses_best_focus_and_says_so(tmp_path):
    from review.features.image_browser.playground import nanowell_compute as nc

    montage = nc.montage_from_archive(_stack_archive(tmp_path))
    assert montage.ok, montage.reason
    assert "is not a single 2-D plane" not in montage.reason
    assert (f"Tiles are stacks: {nc.STACK_CAPTION}." in montage.notes
            and nc.STACK_CAPTION == "located on each tile's sharpest phase plane, as a Z-stack run locates them")
    assert dict(montage.facts)["Tiles"] == "4 (2 × 2 grid)"
