"""Home's Run parameters card names the correction settings, not just the methods.

Reported: the card said what the background-subtraction method and the
flat-field mode were, and nothing about their parameters or the wells they
measured. Two plates corrected with `robust_mesh` at different mesh ratios
therefore produced identical receipts, and an `empty_well` correction never said
which wells it used — the one setting somebody needs to reproduce it.

Everything was already in `pipeline_info.json`: `qc_options` carries the mesh
values, the FFT cutoffs and `background_well`, and `execution_options` carries
the radii. This was a reading gap.

The settings shown are the ones the chosen method actually consults
(`pipeline.background.BACKGROUND_METHOD_PARAMS` /
`pipeline.flatfield.FLATFIELD_MODE_PARAMS`, read off the dispatch). Listing a
mesh ratio beside `sliding_disk`, which never sees one, would assert an effect
that did not happen — so the second half of these tests is what must *not*
appear.
"""

from __future__ import annotations

import types
from pathlib import Path

import pytest

from review.features.home import collect as hc
from review.core.dataset_state import DatasetState  # noqa: E402
from review.core.selection_state import SelectionState  # noqa: E402
from tests._real_state import real  # noqa: E402


def _ctx(*, qc=None, execution=None, background_radius=None):
    return types.SimpleNamespace(state=types.SimpleNamespace(
        dataset=real(DatasetState,
            data_dir=Path("/data/plate7"),
            pipeline_info={"qc_options": dict(qc or {}),
                           "execution_options": dict(execution or {}),
                           **({"background_radius": background_radius} if background_radius else {})},
            well_paths={"A01": "x"},
            well_labels={},
        ),
        selection=real(SelectionState, selections=[], plot_groups=[],
                                        notes_text=""),
    ))


def _rows(**kw):
    return {r["label"]: r for r in hc.run_parameters(_ctx(**kw))}


def _row(rows: dict, label: str) -> dict:
    """The receipt row called *label*, or a failure that says it is missing.

    A bare ``rows[label]`` raises ``KeyError``, which is what an absent row
    produces — and a ``KeyError`` from a guard measures nothing (it looks
    identical to the test itself being broken). Assert first.
    """
    assert label in rows, (
        f"the Run parameters card has no {label!r} row. It lists: "
        f"{sorted(rows)}"
    )
    return rows[label]


# ── the parameters a method consults are shown ──────────────────────────────

def test_a_morphological_method_shows_its_radius():
    rows = _rows(qc={"background": "sliding_disk"},
                 execution={"tophat_radius_nir": 100, "tophat_radius_fluor": 100})
    assert _row(rows, "Background subtraction")["value"] == "sliding disk"
    assert _row(rows, "Radius")["value"] == "100 px", (
        "the radius is the setting that decides what sliding_disk flattens, and "
        "the receipt did not carry it"
    )


def test_two_radii_are_both_named_when_they_differ():
    """One value would describe a run that did not happen."""
    rows = _rows(qc={"background": "top_hat"},
                 execution={"tophat_radius_nir": 60, "tophat_radius_fluor": 120})
    assert _row(rows, "Radius")["value"] == "60 px (nuclear), 120 px (fluorescence)"


def test_robust_mesh_shows_the_mesh_settings_it_is_built_on():
    rows = _rows(qc={"background": "robust_mesh", "mesh_ratio": 3.0,
                     "mesh_sigma": 2.5},
                 execution={"tophat_radius_nir": 80, "tophat_radius_fluor": 80})
    assert _row(rows, "Radius")["value"] == "80 px"
    assert _row(rows, "Mesh ratio")["value"] == "3"
    assert _row(rows, "Mesh sigma")["value"] == "2.5"


def test_fft_bandpass_shows_its_small_structure_cutoff():
    rows = _rows(qc={"background": "fft_bandpass", "fft_small_nir": 4,
                     "fft_small_fluor": 4},
                 execution={"tophat_radius_nir": 100, "tophat_radius_fluor": 100})
    assert _row(rows, "Small-structure cutoff")["value"] == "4 px"


def test_an_empty_well_background_names_the_wells_it_measured():
    rows = _rows(qc={"background": "empty_well", "background_well": "H12, G12"})
    assert _row(rows, "Empty well(s)")["value"] == "H12, G12"


def test_an_empty_well_flatfield_names_its_reference_wells():
    rows = _rows(qc={"flatfield": "empty_well", "background": "none",
                     "background_well": "H12"})
    assert _row(rows, "Reference well(s)")["value"] == "H12"


# ── and only those ──────────────────────────────────────────────────────────

@pytest.mark.parametrize("absent", ["Mesh ratio", "Mesh sigma",
                                    "Small-structure cutoff", "Empty well(s)"])
def test_a_disk_run_does_not_claim_settings_it_never_read(absent):
    """`sliding_disk` sees a radius and nothing else. A receipt listing a mesh
    ratio beside it states that the number had an effect it did not have."""
    rows = _rows(qc={"background": "sliding_disk", "mesh_ratio": 3.0,
                     "mesh_sigma": 3.0, "fft_small_nir": 4, "fft_small_fluor": 4,
                     "background_well": "H12"},
                 execution={"tophat_radius_nir": 100, "tophat_radius_fluor": 100})
    assert absent not in rows


def test_fov_median_shows_no_parameters_at_all():
    """It subtracts a scalar — no radius, no reference well."""
    rows = _rows(qc={"background": "fov_median", "background_well": "H12"},
                 execution={"tophat_radius_nir": 100, "tophat_radius_fluor": 100})
    assert _row(rows, "Background subtraction")["value"] == "fov median"
    assert "Radius" not in rows and "Empty well(s)" not in rows


def test_gaussian_flatfield_shows_no_wells():
    """It estimates its field from the frame in front of it."""
    rows = _rows(qc={"flatfield": "gaussian", "background": "none",
                     "background_well": "H12"})
    assert "Reference well(s)" not in rows


# ── a correction that could not run says so ─────────────────────────────────

def test_an_empty_well_run_with_no_well_named_is_marked_a_warning():
    """No well means no field was built, so every frame passed through
    untouched and the output is bit-for-bit identical to a corrected one. "—"
    would read as a formatting gap rather than as the run not happening."""
    rows = _rows(qc={"background": "empty_well", "background_well": ""})
    row = _row(rows, "Empty well(s)")
    assert row["severity"] == "warn"
    assert "did not run" in row["value"]


# ── the debris row was reading keys the sidecar does not write ──────────────

def test_debris_gating_appears_for_a_run_that_used_it():
    """`write_pipeline_info` writes `remove_debris` / `min_area` / `max_area`
    into `qc_options`; the card read `qc_remove_debris` / `qc_min_area` /
    `qc_max_area`, which are the *argparse* names and are only in
    `execution_options`. The row could therefore never render."""
    rows = _rows(qc={"background": "none", "remove_debris": True,
                     "min_area": 50.0, "max_area": 5000.0})
    assert _row(rows, "Debris gating")["value"] == "area 50 – 5000 px²"


def test_debris_gating_stays_absent_for_a_run_that_did_not_use_it():
    rows = _rows(qc={"background": "none", "remove_debris": False,
                     "min_area": 50.0, "max_area": 5000.0})
    assert "Debris gating" not in rows


# ── Measured on: how each Z stack became the image a field was measured on ──────────────────────────────

def _ctx_with(info: dict):
    ctx = _ctx()
    ctx.state.dataset.pipeline_info = info
    return ctx


def _measured_on(info: dict):
    return {r["label"]: r for r in hc.run_parameters(_ctx_with(info))}.get("Measured on")


def test_measured_on_reads_the_z_block_and_names_the_planes_used():
    row = _measured_on({"z": {"handling": "best_focus", "planes_total": 11, "range_index": [2, 8], "step_every": 1}})
    assert row == {"label": "Measured on", "value": "Best-focus plane · planes 3 to 9"}


def test_measured_on_one_plane_names_the_plane_number_not_the_index():
    row = _measured_on({"z": {"handling": "plane", "plane_index": 5, "planes_total": 11}})
    assert row["value"] == "One plane (plane 6)"


def test_measured_on_falls_back_to_the_execution_options_and_words_the_stride():
    row = _measured_on({"execution_options": {"z_handling": "max", "z_range_index": "2:8", "z_step_every": 2}})
    assert row["value"] == "Max projection · planes 3 to 9, every 2nd"
    assert _measured_on({"execution_options": {"z_handling": "mean"}})["value"] == "Mean projection"


def test_a_whole_stack_range_is_not_called_narrowed():
    row = _measured_on({"z": {"handling": "max", "planes_total": 11, "range_index": [0, 10]}})
    assert row["value"] == "Max projection"


def test_no_row_for_a_plate_with_no_stacks_and_plane_1_for_one_that_had_them():
    assert _measured_on({"execution_options": {"z_handling": None}}) is None
    assert _measured_on({}) is None
    assert _measured_on({"z": {"handling": None, "planes_total": 11}}) == {"label": "Measured on", "value": "Plane 1 (earlier version)"}


def test_a_dataset_projected_at_import_reads_the_same_in_the_receipt_and_in_pipeline_info():
    """Home's run summary and Pipeline info's row are one function's answer, the import-projected case included."""
    from review.domain.z_view import pipeline_info_z_rows
    from util.acquisition_record import new_record, new_timepoint

    record = new_record()
    record["timepoints"]["0h"] = {**new_timepoint(), "z_import": "max_projection", "z_planes": 11}
    record["tiles"] = [{"well": "A01", "field": "F001", "timepoint": "0h", "mosaic_xy_px": [0, 0], "stage_xy_um": [0.0, 0.0]}]
    receipt = hc._measured_on_row({}, {}, record)
    assert receipt == {"label": "Measured on", "value": "max projection at import (11 planes)"}
    assert dict(pipeline_info_z_rows(None, record))["Measured on"] == receipt["value"]
    block = {"handling": "max", "planes_total": 11, "range_index": [2, 8], "step_every": 2}
    assert dict(pipeline_info_z_rows(block, None))["Measured on"] == hc._measured_on_row({"z": block}, {})["value"] \
        == "Max projection · planes 3 to 9, every 2nd"


def test_the_receipt_reads_the_acquisition_record_beside_the_dataset(tmp_path):
    """The wiring: ``run_parameters`` hands the dataset's own acquisition record (the copy ``DatasetState.begin_load`` read when the
    dataset opened) to the row (a dataset the converter projected)."""
    from review.core.dataset_state import DatasetState
    from util.acquisition_record import new_record, new_timepoint, write_record

    record = new_record()
    record["timepoints"]["0h"] = {**new_timepoint(), "z_import": "max_projection", "z_planes": 11}
    record["tiles"] = [{"well": "A01", "field": "F001", "timepoint": "0h", "mosaic_xy_px": [0, 0], "stage_xy_um": [0.0, 0.0]}]
    (tmp_path / "in").mkdir()
    write_record(tmp_path, record)
    ctx = _ctx_with({})
    dataset = DatasetState()
    dataset.begin_load(tmp_path)
    dataset.pipeline_info = {}
    ctx.state.dataset = dataset
    row = {r["label"]: r for r in hc.run_parameters(ctx)}.get("Measured on")
    assert row == {"label": "Measured on", "value": "max projection at import (11 planes)"}


def test_a_block_that_covers_every_well_with_results_reads_page_0_on_home_and_in_pipeline_info():
    from review.domain.z_view import pipeline_info_z_rows

    block = {"handling": "max", "planes_total": 3, "page0_wells": ["C01", "C02"]}
    ctx = _ctx_with({"z": block})
    ctx.state.dataset.well_paths = {"C01": "x", "C02": "y"}
    receipt = {r["label"]: r for r in hc.run_parameters(ctx)}["Measured on"]["value"]
    assert receipt == "Plane 1 (earlier version)"
    assert dict(pipeline_info_z_rows(block, None, wells=["C01", "C02"]))["Measured on"] == receipt
    # A well with results that was not kept at page 0: the handling stands on both pages.
    ctx.state.dataset.well_paths = {"C01": "x", "C02": "y", "C03": "z"}
    assert {r["label"]: r for r in hc.run_parameters(ctx)}["Measured on"]["value"] == "Max projection"


def _block(source, um):
    return {c: {"radius_px": 297, "source": source, "radius_um": um} for c in ("nir", "fluor")}


def test_a_radius_the_run_scaled_says_so_and_a_typed_one_does_not():
    execution = {"tophat_radius_nir": 297, "tophat_radius_fluor": 297}
    rows = _rows(qc={"background": "robust_mesh"}, execution=execution, background_radius=_block("scaled", 60.0))
    assert _row(rows, "Radius")["value"] == "297 px (60 µm, from the pixel size)"
    rows = _rows(qc={"background": "robust_mesh"}, execution=execution, background_radius=_block("typed", None))
    assert _row(rows, "Radius")["value"] == "297 px"
    rows = _rows(qc={"background": "robust_mesh"}, execution=execution)        # a sidecar from before the block
    assert _row(rows, "Radius")["value"] == "297 px"
