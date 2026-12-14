"""The three converters' forms offer ``Z stacks``, state its cost, stop promising a projection, and keep the choice.

Builds the real controller of each converter page (``Nd2ImportController``, ``CziImportController``,
``OmeImportController``) and drives the real combo: ``setCurrentIndex`` fires the binding, which is the only way a
person changes it. A test that called ``set_params`` and read ``params()`` back would pass with the binding unwired.

The fixtures differ where the answers must: the stack sources hold 11 planes in an acquisition whose pixel values name
their own plane, the flat ones hold one, so a page that offered the row for every source, or never offered it, or
carried the stored choice into a flat source's params, fails one of the two.
"""

from __future__ import annotations

import time
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from PySide6.QtWidgets import QApplication, QLabel

tifffile = pytest.importorskip("tifffile")

from tests._czi_fixture import plate_metadata_xml, plate_tiles, write_czi  # noqa: E402
from tests._nd2_fixture import write_nd2  # noqa: E402

DEPTH = 11
SIDE = 6
TAIL_KEPT = f"{DEPTH} Z-planes, kept · about {DEPTH}× the size"
NO_STEP = " · Z step not recorded in the source"
TAIL_PROJECTED = f"{DEPTH} Z-planes, max projection"


def _settle(page, timeout_s: float = 20.0) -> None:
    """Spin the event loop until a converter page's background scan (ND2 and CZI) has landed."""
    deadline = time.monotonic() + timeout_s
    while getattr(page, "is_scanning", lambda: False)() and time.monotonic() < deadline:
        QApplication.processEvents()
        time.sleep(0.002)
    QApplication.processEvents()
    assert not getattr(page, "is_scanning", lambda: False)(), "the source scan never finished"


def _nd2(tmp_path, planes):
    folder = tmp_path / "nd2"
    folder.mkdir(exist_ok=True)
    kw = {"n_z": planes, "loop_order": "PTZ"} if planes > 1 else {}
    return write_nd2(folder / f"Z{planes}.nd2", n_pos=2, n_t=1, n_c=1, well_names=["A01", "A02"],
                     channel_names=["DAPI"], **kw)


def _czi(tmp_path, planes):
    # A folder of its own per depth: the page widens a lone file to its folder when the folder looks like one plate.
    folder = tmp_path / f"czi{planes}"
    folder.mkdir(exist_ok=True)
    tiles = plate_tiles(wells=2, fovs=1, timepoints=1, channels=1, z=planes)
    return write_czi(folder / f"Z{planes}.czi", tiles,
                     xml=plate_metadata_xml(scene_wells={0: "A01", 1: "A02"}, channels=["GFP"]))


def _ome(tmp_path, planes):
    folder = tmp_path / "ome"
    folder.mkdir(exist_ok=True)
    path = folder / f"Z{planes}.ome.tif"
    with tifffile.TiffWriter(str(path), ome=True) as tw:
        for pos in range(2):
            data = np.full((1, 1, planes, SIDE, SIDE), pos * 100, np.uint16)
            data += np.arange(planes, dtype=np.uint16).reshape(1, 1, planes, 1, 1)
            tw.write(data, photometric="minisblack", metadata={"axes": "TCZYX", "Channel": {"Name": ["DAPI"]}})
    return path


def _drive_packed(page, src, dest) -> None:
    page.set_source_path(str(src))
    page.set_destination_path(str(dest))
    _settle(page)


def _drive_ome(page, src, dest) -> None:
    page.set_source_path(str(src))
    page._rows_edit.setText("1")
    page._cols_edit.setText("2")
    page.set_destination_path(str(dest))
    page.refresh_readout()


@pytest.fixture(params=["nd2", "czi", "ome"])
def fmt(request, qapp):
    if request.param == "nd2":
        from datasets.nd2_import.controller import Nd2ImportController as Controller
        make, drive = _nd2, _drive_packed
    elif request.param == "czi":
        from datasets.czi_import.controller import CziImportController as Controller
        make, drive = _czi, _drive_packed
    else:
        from datasets.ome_import.controller import OmeImportController as Controller
        make, drive = _ome, _drive_ome
    controllers = []

    def build():
        ctrl = Controller(on_open_in_analyze=lambda *_a: None, on_add_to_queue=lambda *_a: None)
        controllers.append(ctrl)
        return ctrl

    try:
        yield SimpleNamespace(name=request.param, build=build, make=make, drive=drive)
    finally:
        for ctrl in controllers:
            ctrl.shutdown()
            ctrl.page.deleteLater()


def _open(fmt, tmp_path, planes):
    """A controller whose page has read a source of *planes* planes."""
    ctrl = fmt.build()
    fmt.drive(ctrl.page, fmt.make(tmp_path, planes), tmp_path / f"dest{planes}")
    return ctrl


def _choose(page, value: str) -> None:
    combo = page._z_import_cb
    combo.setCurrentIndex(combo.findData(value))
    _settle(page)


def _offered(page) -> tuple[bool, bool]:
    """``(the combo is shown, its label is shown)`` as far as the page itself goes: not explicitly hidden."""
    return page._z_import_cb.isVisibleTo(page), page._z_label.isVisibleTo(page)


def test_z_rows_are_hidden_for_a_two_d_source_and_shown_for_a_stack(fmt, tmp_path):
    page = _open(fmt, tmp_path, 1).page
    assert _offered(page) == (False, False), "the Z stacks row is offered for a source of one plane"
    assert page._z_label.text() == "Z stacks"
    stacked = _open(fmt, tmp_path, DEPTH).page
    assert _offered(stacked) == (True, True), "the Z stacks row is not offered for a source of 11 planes"
    assert [stacked._z_import_cb.itemText(i) for i in range(stacked._z_import_cb.count())] == [
        "Keep all planes", "Max projection only"]
    # The same page moves from a stack to a flat source and back: the row follows the file, not the first read.
    stacked.set_source_path(str(fmt.make(tmp_path, 1)))
    _settle(stacked)
    assert _offered(stacked) == (False, False), "the row stayed after the page moved to a source of one plane"


def test_the_choice_reaches_the_params(fmt, tmp_path):
    page = _open(fmt, tmp_path, DEPTH).page
    assert page.params().z_import == "kept"
    _choose(page, "max_projection")
    got = page.params().z_import
    assert got == "max_projection", f"params().z_import is {got!r} after choosing Max projection only"
    _choose(page, "kept")
    assert page.params().z_import == "kept"
    # A source of one plane carries no choice, whatever the stored state says (I1: an interrupted 2-D run resumes).
    flat = _open(fmt, tmp_path, 1).page
    flat._state.z_import = "max_projection"
    assert flat.params().z_import is None, "a 2-D source's params carry a Z choice"
    assert flat.raw_fields().z_import is None


def test_the_readout_states_planes_and_cost(fmt, tmp_path):
    page = _open(fmt, tmp_path, DEPTH).page
    verdict = page._verdict.text()
    # The ND2 fixture states its Z step; the CZI and OME ones do not, and a kept stack at no stated step says so.
    assert verdict.endswith(TAIL_KEPT if fmt.name == "nd2" else TAIL_KEPT + NO_STEP), verdict
    _choose(page, "max_projection")
    verdict = page._verdict.text()
    assert verdict.endswith(TAIL_PROJECTED), verdict
    assert "about" not in verdict
    flat = _open(fmt, tmp_path, 1).page
    assert "Z-plane" not in flat._verdict.text(), flat._verdict.text()


def test_the_help_no_longer_promises_a_projection(fmt, tmp_path):
    page = fmt.build().page
    texts = [label.text() for label in page.findChildren(QLabel)]
    assert not [text for text in texts if "max-projected" in text.lower()], "a help text still promises a projection"
    assert any("Z stacks are kept whole unless you choose Max projection only" in text for text in texts)
    tip = page._z_import_cb.toolTip()
    assert tip == ("Keep all planes stores the whole stack, so Analyze can choose how to combine it. "
                   "Max projection only keeps one image per stack and cannot be undone.")


def test_a_queued_job_keeps_the_choice(fmt, tmp_path):
    ctrl = _open(fmt, tmp_path, DEPTH)
    _choose(ctrl.page, "max_projection")
    spec = ctrl.collect_spec()
    assert spec["params"]["z_import"] == "max_projection"

    fresh = fmt.build()
    fresh.show_job(spec)
    # Before any scan has read the file again: a queued job is shown and launched back to back, so what it would
    # run with is read now.
    assert fresh.page.params().z_import == "max_projection", "a queued job lost its Z choice before the scan landed"
    _settle(fresh.page)
    assert fresh.page._z_import_cb.currentText() == "Max projection only"
    assert fresh.page.params().z_import == "max_projection"
    assert fresh.collect_spec()["params"]["z_import"] == "max_projection"


def test_a_recipe_keeps_the_choice(fmt, tmp_path):
    from services.job_queue import JobQueue, JobSpec
    from services.job_recipes import instantiate, recipe_from_chain

    ctrl = _open(fmt, tmp_path, DEPTH)
    _choose(ctrl.page, "max_projection")
    kind = {"nd2": "nd2_import", "czi": "czi_import", "ome": "ome_import"}[fmt.name]
    queue = JobQueue()
    spec = ctrl.collect_spec()
    spec["destination"] = str(Path(spec["source"]).with_suffix("").parent / "Z11_dataset")   # named after the input
    queue.add(JobSpec(id="c", kind=kind, label="c", spec=spec))
    recipe = recipe_from_chain("r", queue.jobs, "c")
    assert recipe.steps[0].spec["params"]["z_import"] == "max_projection"
    ((job, _links),) = instantiate(recipe, str(tmp_path / "next" / "plate.nd2"), lambda: "n")
    assert job.spec["params"]["z_import"] == "max_projection"


def test_locked_while_converting(fmt, tmp_path):
    from datasets.core.packed_form import RUNNING

    page = _open(fmt, tmp_path, DEPTH).page
    assert page._z_import_cb.isEnabled()
    page.set_running(True)
    assert not page._z_import_cb.isEnabled() and RUNNING in page._z_import_cb.toolTip()
    page.set_running(False)
    assert page._z_import_cb.isEnabled()


@pytest.mark.parametrize("depths, range_phrase, refused", [
    ((4, 3), "3 to 4 Z-planes", "GFP 4 against GFP 3"),
    # The flat file first: the first file alone says "no stack", and the row, the refusal's way out and the cost
    # sentence all have to come from the whole set.
    ((1, 4), "1 to 4 Z-planes", "GFP 1 against GFP 4"),
])
def test_a_split_set_of_different_depth_is_refused_by_the_page_and_joined_by_the_choice_it_names(
        qapp, tmp_path, depths, range_phrase, refused):
    """Convert CZI: the refusal names the control as the page shows it, and choosing it reads the files again."""
    from datasets.czi_import.controller import CziImportController

    folder = tmp_path / "depths"
    folder.mkdir()
    for name, well, depth in (("a_A01.czi", "A01", depths[0]), ("b_A02.czi", "A02", depths[1])):
        write_czi(folder / name, plate_tiles(wells=1, fovs=1, timepoints=1, channels=1, z=depth),
                  xml=plate_metadata_xml(scene_wells={0: well}, channels=["GFP"]))
    ctrl = CziImportController(on_open_in_analyze=lambda *_a: None, on_add_to_queue=lambda *_a: None)
    try:
        page = ctrl.page
        page.set_source_path(str(folder))
        page.set_destination_path(str(tmp_path / "dest"))
        _settle(page)
        refusal = page._verdict.text()
        assert f"disagree about the number of Z-planes per channel: {refused}" in refusal, refusal
        # The row is offered although the read was refused: it is where the way out is.
        assert _offered(page) == (True, True)
        assert page._z_label.text() == "Z stacks"
        assert page._z_import_cb.itemText(page._z_import_cb.findData("max_projection")) == "Max projection only"
        assert "set Z stacks to Max projection only" in refusal
        assert not page._run_btn.isEnabled()

        _choose(page, "max_projection")
        joined = page._verdict.text()
        assert "disagree" not in joined, joined
        assert joined.endswith(f"{range_phrase}, max projection"), joined
        assert f"{range_phrase} max-projected" in page._readout.text(), page._readout.text()
        assert page._run_btn.isEnabled()

        _choose(page, "kept")
        assert "disagree about the number of Z-planes per channel" in page._verdict.text()
    finally:
        ctrl.shutdown()
        ctrl.page.deleteLater()


# ── the guards on the page's own state ───────────────────────────────────────

def _interrupted_kept_folder(fmt, src, dest):
    """*dest* holding one well of the stacked *src*, with the run marker a kept (resolved) run writes."""
    import json

    from datasets.core import convert_marker as marker

    if fmt.name == "nd2":
        from datasets.nd2_import import apply
        from datasets.nd2_import.nd2_import_compute import (
            _MAPPING_FIELDS, IN_PROGRESS_MARKER, ConversionParams, resolved_params)
        from pipeline.nd2_read import read_nd2_layout

        apply.convert(src, dest, ConversionParams())
        sig = marker.mapping_signature(src, resolved_params(ConversionParams(), read_nd2_layout(src)), _MAPPING_FIELDS)
    else:
        from datasets.czi_import import apply
        from datasets.czi_import.czi_import_compute import (
            IN_PROGRESS_MARKER, ConversionParams, _signature, resolved_params)
        from pipeline.czi_set import read_czi_set

        apply.convert(src, dest, ConversionParams())
        sig = _signature(src, resolved_params(ConversionParams(), read_czi_set(src)))
    (dest / "in" / "A02.zip").unlink()
    (dest / marker.DONE_MARKER).unlink()
    (dest / IN_PROGRESS_MARKER).write_text(json.dumps(sig))
    assert sig["z_import"] == "kept"


def test_a_queued_job_is_judged_by_its_own_choice_before_the_scan_lands(fmt, tmp_path):
    """A kept job shown against its own kept in-progress marker is a resume, not a refusal, while its scan is
    still on its worker thread (``start_from_queue`` shows a job and launches it back to back)."""
    if fmt.name == "ome":
        pytest.skip("the OME page reads its file synchronously")
    src = fmt.make(tmp_path, 3)
    dest = tmp_path / "dest_job"
    _interrupted_kept_folder(fmt, src, dest)
    first = fmt.build()
    first.page.set_source_path(str(src))
    _settle(first.page)
    spec = first.collect_spec()
    spec["destination"] = str(dest)
    assert spec["params"]["z_import"] == "kept"

    fresh = fmt.build()
    fresh.show_job(spec)
    assert fresh.page.is_scanning(), "the scan landed before the check: the test measures nothing"
    shown = fresh.page._dest_rule(str(dest))
    assert shown == "", f"a queued kept job against its own kept marker is refused before its scan lands: {shown!r}"


def test_the_previous_files_choice_does_not_travel_to_the_next_file(fmt, tmp_path):
    """Chosen on one file, then a second is picked and a job is queued before its scan lands: the job carries no
    Z choice, since the second file may hold no stack (the choice stands on the form, not in the job)."""
    if fmt.name == "ome":
        pytest.skip("the OME page reads its file synchronously and derives the offer on every refresh")
    page = _open(fmt, tmp_path, DEPTH)
    _choose(page.page, "max_projection")
    assert page.collect_spec()["params"]["z_import"] == "max_projection"
    page.page.set_source_path(str(fmt.make(tmp_path, 1)))
    assert page.page.is_scanning(), "the scan landed before the check: the test measures nothing"
    assert page.collect_spec()["params"]["z_import"] is None
    assert page.page._state.z_import == "max_projection", "the stored choice persists across sources"
    _settle(page.page)
    assert page.collect_spec()["params"]["z_import"] is None


def test_a_job_shown_before_its_file_can_be_read_keeps_its_choice(qapp, tmp_path):
    """OME: the file is not there to read (yet), so nothing can say whether it holds a stack; the job's own
    choice stands."""
    from datasets.ome_import.controller import OmeImportController

    ctrl = OmeImportController(on_open_in_analyze=lambda *_a: None, on_add_to_queue=lambda *_a: None)
    try:
        spec = {"source": str(tmp_path / "not_yet_here.ome.tif"), "destination": str(tmp_path / "dest"),
                "params": {"grid_rows": 1, "grid_cols": 2, "z_import": "max_projection"}}
        ctrl.show_job(spec)
        assert ctrl.page.params().z_import == "max_projection"
        assert ctrl.collect_spec()["params"]["z_import"] == "max_projection"
    finally:
        ctrl.shutdown()
        ctrl.page.deleteLater()
