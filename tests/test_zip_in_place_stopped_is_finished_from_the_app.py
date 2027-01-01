"""Zip Loose Folder stopped while zipping a folder where it stands is finished by running it there again, from the app."""

from __future__ import annotations

import zipfile
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("PySide6")
tifffile = pytest.importorskip("tifffile")

from datasets.import_loose import resume                                  # noqa: E402
from datasets.import_loose.apply import convert_in_place                  # noqa: E402
from datasets.import_loose.view import ImportLoosePage                    # noqa: E402
from datasets.import_loose.worker import ImportLooseWorker                # noqa: E402
from domain.unfinished_dataset import stopped_in_place, unfinished_note   # noqa: E402
from services.input_resolution_service import NEEDS_ZIPPING, plan_input_layout  # noqa: E402

SCHEMA = "experiment:channel:well:fov:timepoint"
WELLS = ("A01", "A02", "A03", "A04")


@pytest.fixture(autouse=True)
def app():
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def _loose(folder: Path, schema: str = SCHEMA) -> dict[str, bytes]:
    folder.mkdir(parents=True)
    made = {}
    for w, well in enumerate(WELLS):
        for channel in ("GFP", "DAPI"):
            for t in (1, 2):
                name = f"exp_{channel}_{well}_F001_t00{t}.tif"
                tifffile.imwrite(folder / name, np.full((4, 4), w * 10 + t, np.uint16))
                made[name] = (folder / name).read_bytes()
    return made


def _archived(folder: Path) -> list[tuple[str, bytes]]:
    """Every image in the finished plate's archives, a name once for each place it is."""
    searched = folder if folder.name == "in" else folder / "in"
    out = []
    for archive in sorted(searched.glob("*.zip")):
        with zipfile.ZipFile(archive) as zf:
            out += [(name, zf.read(name)) for name in zf.namelist()]
    assert not list(folder.rglob("*.tif")) and not (folder != searched and list(folder.glob("*.zip")))
    return sorted(out)


def _run(folder: Path, *, in_place: bool = True, dest: str = "", stop_at=None):
    """The app's own worker, run here. *stop_at* ``(stage, n)`` asks it to stop at the n-th report of that stage."""
    worker = ImportLooseWorker(str(folder), dest, filename_schema=SCHEMA, filename_sep="_", in_place=in_place,
                               move_source_tifs=in_place)
    ok, failed, seen, asked = [], [], [], []
    worker.succeeded.connect(lambda _dest, summary: ok.append(summary))
    worker.failed.connect(lambda message: failed.append(str(message)))
    if stop_at:
        stage, n = stop_at

        def on_stage(_well, reported):
            seen.append(reported)
            if reported == stage and seen.count(stage) == n:
                asked.append(True)

        worker.isInterruptionRequested = lambda: bool(asked)     # Qt keeps the flag only for a started thread
        worker.wellStage.connect(on_stage)
    worker.run()
    return ok, failed


def _page(folder: Path, *, in_place: bool = True) -> ImportLoosePage:
    page = ImportLoosePage()
    page.set_in_place(in_place)
    page.set_filename_schema(SCHEMA)
    page.set_filename_sep("_")
    page.set_source_path(str(folder))
    page._on_source_changed()
    return page


def _stopped_while_grouping(folder: Path) -> None:
    """As the zipper killed part way leaves it: some images moved into well folders, the rest still loose."""
    def killed(source, *_args, **_kwargs):
        for name in sorted(p.name for p in folder.glob("*_A0[12]_*.tif"))[:6]:
            well = name.split("_")[2]
            (folder / well).mkdir(exist_ok=True)
            (folder / name).rename(folder / well / name)
        raise RuntimeError("zipper exited with -15")

    from datasets.import_loose import zipper

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(zipper, "run_zipper", killed)
        with pytest.raises(RuntimeError):
            convert_in_place(folder, filename_schema=SCHEMA, filename_sep="_", move_source_tifs=True)


def _stop(folder: Path, when: str) -> None:
    if when == "grouping":
        _stopped_while_grouping(folder)
        return
    stop_at = ("writing", len(WELLS)) if when == "before the first zip" else ("done", 2)
    _ok, failed = _run(folder, stop_at=stop_at)
    assert failed and failed[0].startswith("Cancelled"), (_ok, failed)


@pytest.mark.parametrize("layout", ["plate", "plate/in"])
@pytest.mark.parametrize("when", ["grouping", "before the first zip", "after two wells"])
def test_a_stopped_run_is_finished_by_the_page_s_run(tmp_path, layout, when):
    folder, root = tmp_path / layout, tmp_path / "plate"
    made = _loose(folder)
    _stop(folder, when)
    assert unfinished_note(root) and stopped_in_place(folder)
    assert len(list(folder.glob("*.zip"))) == (2 if when == "after two wells" else 0)

    for chosen in {folder, root}:
        plan = plan_input_layout(chosen)
        assert plan.action == NEEDS_ZIPPING
        shown = "plate/in/" if layout == "plate/in" else "plate/"
        assert plan.message == (f"{shown} was stopped part way through being zipped. Finish it in Datasets → Zip loose "
                                f"folder: choose {shown}, tick Group in place and run.")

    page = _page(folder)
    assert page._run_btn.isEnabled(), page._readout.text()
    assert page._readout.text().startswith("Zip Loose Folder was stopped while zipping this folder. Run it again to finish.")

    left = 2 if when == "after two wells" else 4       # the wells still to be zipped, wherever their images are
    assert f"{left} well(s)" in page._readout.text() and "already in an archive" not in page._readout.text()

    ok, failed = _run(folder)

    assert "existing well folders" not in ok[0] and "already in the source" not in ok[0]
    assert not failed and ok[0].startswith(f"Finished zipping {folder}: 4 per-well zip(s) in "), (ok, failed)
    assert _archived(folder) == sorted(made.items())
    assert not unfinished_note(root)


def test_a_run_stopped_with_only_the_move_left_is_finished_too(tmp_path):
    folder = tmp_path / "plate"
    made = _loose(folder)
    _ok, failed = _run(folder)
    assert not failed
    for archive in sorted((folder / "in").glob("*.zip"))[2:]:     # half moved into in/, as a cut off process leaves it
        archive.rename(folder / archive.name)
    resume.begin_in_place(folder)

    page = _page(folder)
    assert page._run_btn.isEnabled(), page._readout.text()
    assert page._readout.text() == ("Zip Loose Folder was stopped while zipping this folder. Run it again to finish. "
                                    "Every image is already in an archive.")
    assert page.confirm_counts() == "This will finish the zipping that was stopped, of the archives "

    ok, failed = _run(folder)

    assert not failed, failed
    assert _archived(folder) == sorted(made.items()) and not unfinished_note(folder)


@pytest.mark.parametrize("layout", ["plate", "plate/in"])
def test_well_folders_without_the_mark_are_answered_as_before(tmp_path, layout):
    folder = tmp_path / layout
    _loose(folder)
    for path in sorted(folder.glob("*.tif")):
        (folder / path.name.split("_")[2]).mkdir(exist_ok=True)
        path.rename(folder / path.name.split("_")[2] / path.name)

    page = _page(folder)
    assert not page._run_btn.isEnabled()
    assert page._readout.text().startswith("No images directly in this folder")
    ok, failed = _run(folder)
    assert not ok and failed[0].startswith("No files matched the filename schema")
    assert "convert them first" in plan_input_layout(folder).message


def test_a_copy_of_a_stopped_folder_is_refused_by_the_page_and_the_worker(tmp_path):
    folder = tmp_path / "plate"
    _loose(folder)
    _stopped_while_grouping(folder)

    page = _page(folder, in_place=False)
    page.set_destination_path(str(tmp_path / "copy"))
    page.refresh_readout()
    assert not page._run_btn.isEnabled() and resume.STOPPED_COPY in page._readout.text()

    _ok, failed = _run(folder, in_place=False, dest=str(tmp_path / "copy"))
    assert failed == [resume.STOPPED_COPY] and not (tmp_path / "copy").exists()
    with pytest.raises(ValueError, match="stopped while zipping"):
        from datasets.import_loose.apply import convert_to_new_destination

        convert_to_new_destination(folder, tmp_path / "copy", filename_schema=SCHEMA, filename_sep="_")

    page.set_in_place(True)
    assert page._run_btn.isEnabled()

    for path in sorted(folder.glob("*.tif")):       # and with nothing left loose, the worker says the same
        (folder / path.name.split("_")[2]).mkdir(exist_ok=True)
        path.rename(folder / path.name.split("_")[2] / path.name)
    _ok, failed = _run(folder, in_place=False, dest=str(tmp_path / "copy"))
    assert failed == [resume.STOPPED_COPY]


def test_an_in_place_run_leaves_the_mark_of_a_conversion_into_the_dataset(tmp_path):
    folder = tmp_path / "plate"
    _loose(folder)
    conversions = folder / resume.IN_PROGRESS_MARKER
    conversions.write_text('{"source": "elsewhere"}', encoding="utf-8")

    _ok, failed = _run(folder)

    assert not failed and conversions.read_text(encoding="utf-8") == '{"source": "elsewhere"}'


def test_a_second_stop_before_anything_moves_leaves_the_first_run_s_mark(tmp_path, monkeypatch):
    from datasets.import_loose import zipper

    folder = tmp_path / "plate"
    _loose(folder)
    _stopped_while_grouping(folder)

    def killed(*_args, **_kwargs):
        raise RuntimeError("zipper exited with -15")

    monkeypatch.setattr(zipper, "run_zipper", killed)
    _ok, failed = _run(folder)

    assert failed and stopped_in_place(folder) and unfinished_note(folder)


def test_stacks_split_by_a_stop_are_checked_as_one_folder(tmp_path):
    """Planes of one channel already moved would make its lowest plane differ from the others', which is refused."""
    schema = "experiment:channel:well:fov:timepoint:z"
    folder = tmp_path / "plate"
    folder.mkdir()
    for channel in ("GFP", "DAPI"):
        for z in (0, 1, 2):
            tifffile.imwrite(folder / f"exp_{channel}_A01_F001_t001_z{z}.tif", np.full((4, 4), z, np.uint16))
    (folder / "A01").mkdir()
    moved = "exp_GFP_A01_F001_t001_z0.tif"
    (folder / moved).rename(folder / "A01" / moved)
    resume.begin_in_place(folder)

    convert_in_place(folder, filename_schema=schema, filename_sep="_", move_source_tifs=True)

    with zipfile.ZipFile(folder / "in" / "A01.zip") as archive:
        assert len(archive.namelist()) == 2
    assert not unfinished_note(folder) and not list(folder.rglob("*.tif"))
