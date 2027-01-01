"""Zip Loose Folder stopped while zipping a folder where it stands is finished by running it there again, from the app."""

from __future__ import annotations

import json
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


def _run(folder: Path, *, in_place: bool = True, dest: str = "", stop_at=None, schema: str = SCHEMA):
    """The app's own worker, run here. *stop_at* ``(stage, n)`` asks it to stop at the n-th report of that stage."""
    worker = ImportLooseWorker(str(folder), dest, filename_schema=schema, filename_sep="_", in_place=in_place,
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


def _page(folder: Path, *, in_place: bool = True, schema: str = SCHEMA) -> ImportLoosePage:
    page = ImportLoosePage()
    page.set_in_place(in_place)
    page.set_filename_schema(schema)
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
    resume.begin_in_place(folder, SCHEMA, "_")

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

    assert not failed and json.loads(conversions.read_text(encoding="utf-8")) == {"source": "elsewhere"}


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
    resume.begin_in_place(folder, schema, "_")

    convert_in_place(folder, filename_schema=schema, filename_sep="_", move_source_tifs=True)

    with zipfile.ZipFile(folder / "in" / "A01.zip") as archive:
        assert len(archive.namelist()) == 2
    assert not unfinished_note(folder) and not list(folder.rglob("*.tif"))


# ── what lies beside an archive ─────────────────────────────────────────────

Z_SCHEMA = SCHEMA + ":z"


def _image(path: Path, value: int) -> bytes:
    path.parent.mkdir(exist_ok=True)
    tifffile.imwrite(path, np.full((4, 4), value, np.uint16))
    return path.read_bytes()


def _stopped_after_two(tmp_path) -> tuple[Path, dict[str, bytes]]:
    folder = tmp_path / "plate"
    made = _loose(folder)
    _stop(folder, "after two wells")
    return folder, made


def _z_planes(folder: Path) -> None:
    folder.mkdir()
    for w, well in enumerate(WELLS):
        for z in (1, 2, 3):
            _image(folder / f"exp_GFP_{well}_F001_t001_z{z}.tif", 10 * w + z)


def _counted(page: ImportLoosePage) -> str:
    return page.confirm_counts().strip()


@pytest.mark.parametrize("damaged", ["cut short", "a wrong byte"])
def test_a_damaged_archive_keeps_the_mark_until_it_is_moved_away(tmp_path, damaged):
    folder, made = _stopped_after_two(tmp_path)
    bad = folder / "A03.zip"
    whole = (folder / "A01.zip").read_bytes()
    at = whole.index(b".tif") + 20
    bad.write_bytes(whole[:300] if damaged == "cut short" else whole[:at] + bytes([whole[at] ^ 255]) + whole[at + 1:])

    page = _page(folder)
    if damaged == "cut short":          # what the archive's own list shows; a wrong byte is found by the run
        assert ("A03.zip is damaged, so A03/ will not be packed. Move A03.zip out of the folder first, and A03/ is zipped with "
                "the rest.") in page._readout.text()
        assert _counted(page) == "This will zip 4 file(s) into 1 well archive(s)"
    assert page._run_btn.isEnabled()
    ok, failed = _run(folder)

    assert not ok and failed[0].startswith(f"{folder} is not finished. A03: A03.zip is damaged (")
    assert failed[0].endswith("so 4 image(s) in A03/ were left there. Move A03.zip out of plate/ and run again to zip them.")
    assert stopped_in_place(folder) and len(list((folder / "A03").glob("*.tif"))) == 4 and (folder / "A04.zip").is_file()

    bad.rename(tmp_path / "A03.zip")
    assert _page(folder)._run_btn.isEnabled()
    ok, failed = _run(folder)
    assert ok and not failed and _archived(folder) == sorted(made.items()) and not unfinished_note(folder)


@pytest.mark.parametrize("layout", ["plate", "plate/in"])
def test_images_that_arrive_for_a_zipped_well_are_added_to_it(tmp_path, layout):
    folder = tmp_path / layout
    made = _loose(folder)
    _stop(folder, "after two wells")
    made["exp_GFP_A01_F002_t001.tif"] = _image(folder / "exp_GFP_A01_F002_t001.tif", 99)

    assert _counted(_page(folder)) == "This will zip 9 file(s) into 3 well archive(s)"
    ok, failed = _run(folder)

    assert not failed and ok[0].endswith(" 1 image(s) were added to a zip that already held others of the well: A01.")
    assert _archived(folder) == sorted(made.items()) and not unfinished_note(tmp_path / "plate")


def test_originals_left_beside_a_whole_archive_go_and_are_not_counted(tmp_path):
    folder, made = _stopped_after_two(tmp_path)
    name = "exp_GFP_A02_F001_t001.tif"
    (folder / "A02").mkdir()
    (folder / "A02" / name).write_bytes(made[name])                 # cut off while it deleted them

    assert _counted(_page(folder)) == "This will zip 8 file(s) into 2 well archive(s)"
    ok, failed = _run(folder)

    assert not failed and "added" not in ok[0] and _archived(folder) == sorted(made.items())


@pytest.mark.parametrize("where", ["A01.zip", "A03/"])
def test_an_image_whose_name_is_taken_is_named_and_keeps_the_mark(tmp_path, where):
    folder, made = _stopped_after_two(tmp_path)
    name = f"exp_GFP_{where[:3]}_F001_t001.tif"
    tifffile.imwrite(folder / name, np.zeros((9, 9), np.uint16))    # another image under the name

    page = _page(folder)
    assert (f"{name} will not be packed, because {where} already holds an image of that name. Take it out of the folder first, or "
            "the folder stays unfinished.") in page._readout.text()
    assert "Both would be packed" not in page._readout.text()
    assert _counted(page) == "This will zip 8 file(s) into 2 well archive(s)"
    ok, failed = _run(folder)

    left = "A01/" if where == "A01.zip" else "plate/"
    assert not ok and failed == [
        f"{folder} is not finished. {where[:3]}: {where[:3]}.zip already holds another image under the name of {name}, left in "
        f"{left}. Take what is left out of {left}, or rename it, and run again."]
    assert stopped_in_place(folder)

    (folder / ("A01" if where == "A01.zip" else ".") / name).unlink()
    assert _page(folder)._run_btn.isEnabled()
    ok, failed = _run(folder)
    assert ok and not failed and not unfinished_note(folder)
    (folder / "A01").is_dir() and (folder / "A01").rmdir()
    assert _archived(folder) == sorted(made.items())


def test_a_loose_copy_of_an_image_in_an_archive_goes(tmp_path):
    folder, made = _stopped_after_two(tmp_path)
    name = "exp_GFP_A03_F001_t001.tif"
    (folder / name).write_bytes(made[name])                         # the same image, loose and in its well's folder
    ok, failed = _run(folder)
    assert ok and not failed and _archived(folder) == sorted(made.items())


def test_a_second_folder_of_one_well_is_added_and_not_written_over_the_first(tmp_path):
    folder = tmp_path / "plate"
    made = _loose(folder)
    made["exp_GFP_A01_F009_t001.tif"] = _image(folder / "a1" / "exp_GFP_A01_F009_t001.tif", 77)
    ok, failed = _run(folder)
    assert ok and not failed and _archived(folder) == sorted(made.items())


def test_planes_beside_their_stack_go_and_a_late_one_is_named(tmp_path):
    folder = tmp_path / "plate"
    _z_planes(folder)
    _ok, failed = _run(folder, stop_at=("done", 2), schema=Z_SCHEMA)
    assert failed
    kept = "exp_GFP_A01_F001_t001_z3.tif"
    _image(folder / "A01" / kept, 3)                                # cut off while it deleted the planes
    late = "exp_GFP_A02_F001_t001_z4.tif"
    _image(folder / late, 10 + 3)                                   # as plane 3, and yet another plane

    page = _page(folder, schema=Z_SCHEMA)
    assert f"{late} will not be packed, because A02.zip already holds the stack it belongs to." in page._readout.text()
    assert _counted(page) == "This will zip 6 file(s) into 2 well archive(s)"
    ok, failed = _run(folder, schema=Z_SCHEMA)

    assert not ok and not (folder / "A01").exists() and (folder / "A02" / late).is_file()
    assert failed == [f"{folder} is not finished. A02: the stack already in A02.zip does not hold {late}, left in A02/. Take what "
                      "is left out of A02/ and run again."]

    (folder / "A02" / late).unlink()
    _image(folder / "exp_GFP_A01_F002_t001_z1.tif", 50)             # a stack A01 has not
    ok, failed = _run(folder, schema=Z_SCHEMA)
    assert ok and not failed and not unfinished_note(folder)
    with zipfile.ZipFile(folder / "in" / "A01.zip") as archive:
        assert sorted(archive.namelist()) == ["exp_GFP_A01_F001_t001.tif", "exp_GFP_A01_F002_t001.tif"]
        assert archive.comment.endswith(b"1")


# ── the settings, and the mark ──────────────────────────────────────────────

def test_other_settings_are_said_before_the_run_and_refused_by_it_and_by_the_queue(tmp_path, qtbot):
    from datasets.import_loose.controller import ImportLooseController

    folder = tmp_path / "plate"
    _z_planes(folder)
    _run(folder, stop_at=("done", 2), schema=Z_SCHEMA)
    said = (f"Zip Loose Folder was stopped while zipping this folder with the filename schema {Z_SCHEMA} and the separator “_”. "
            "Set both as they were to finish it, so that every well is read the same way.")

    page = _page(folder)
    assert said in page._readout.text() and not page._run_btn.isEnabled() and not page._queue_btn.isEnabled()
    _ok, failed = _run(folder)
    assert failed == [said]
    with pytest.raises(ValueError) as caught:
        convert_in_place(folder, filename_schema=SCHEMA, filename_sep="_", move_source_tifs=True)
    assert str(caught.value) == said

    queue = ImportLooseController()
    qtbot.addWidget(queue.page)
    with qtbot.waitSignal(queue.jobFinished, timeout=10_000) as ended:
        queue.start_from_queue({"source": str(folder), "in_place": True, "filename_schema": SCHEMA, "filename_sep": "_"})
    assert ended.args[:2] == [False, said]
    qtbot.waitUntil(lambda: not queue.is_busy() and queue._image_check is None)     # or its answer finds the page gone
    assert len(list(folder.glob("*.zip"))) == 2

    page.set_filename_schema(Z_SCHEMA)
    page._on_readout_input_changed()
    assert page._run_btn.isEnabled() and said not in page._readout.text()
    page.set_filename_sep("-")
    page._on_readout_input_changed()
    assert said in page._readout.text()


@pytest.mark.parametrize("mark", ["{}", '{"zip', '{"zipping": ""}'])
def test_a_mark_that_does_not_say_what_was_run_is_finished_and_goes(tmp_path, mark):
    folder, made = _stopped_after_two(tmp_path)
    (folder / resume.IN_PROGRESS_MARKER).write_text(mark, encoding="utf-8")

    page = _page(folder)
    assert page._run_btn.isEnabled() and "Run it again to finish." in page._readout.text()
    ok, failed = _run(folder)
    assert ok and not failed and _archived(folder) == sorted(made.items())
    assert not (folder / resume.IN_PROGRESS_MARKER).exists()


def test_a_mark_that_says_nothing_is_put_back_by_a_run_that_changed_nothing(tmp_path, monkeypatch):
    from datasets.import_loose import zipper

    folder, _made = _stopped_after_two(tmp_path)
    (folder / resume.IN_PROGRESS_MARKER).write_text("{}", encoding="utf-8")
    monkeypatch.setattr(zipper, "run_zipper", lambda *_a, **_k: (_ for _ in ()).throw(RuntimeError("zipper exited")))
    assert _run(folder)[1]
    assert (folder / resume.IN_PROGRESS_MARKER).read_text(encoding="utf-8") == "{}"


def test_an_unfinished_conversion_into_a_dataset_is_not_taken_for_a_stopped_zip(tmp_path):
    """Its archives are in ``in/`` and there are no well folders, whatever has become of its mark."""
    (tmp_path / "in").mkdir()
    with zipfile.ZipFile(tmp_path / "in" / "A01.zip", "w") as archive:
        archive.writestr("x.tif", b"x")
    for mark in ("{}", '{"sou', '{"source": "elsewhere"}'):
        (tmp_path / resume.IN_PROGRESS_MARKER).write_text(mark, encoding="utf-8")
        assert not stopped_in_place(tmp_path) and not stopped_in_place(tmp_path / "in")


def test_stacks_and_single_planes_are_never_mixed_without_a_recorded_schema(tmp_path):
    folder = tmp_path / "plate"
    _z_planes(folder)
    _run(folder, stop_at=("done", 2), schema=Z_SCHEMA)
    (folder / resume.IN_PROGRESS_MARKER).write_text("{}", encoding="utf-8")
    ok, failed = _run(folder)
    assert not ok and failed == [
        "The zips already in this folder hold Z stacks, and this schema has no z position, so the rest would be packed as single "
        "planes. Add z to the schema where the plane number stands in the names, and run again."]
    assert len(list(folder.glob("*.zip"))) == 2 and len(list(folder.glob("A0*/*.tif"))) == 6


def test_a_run_stopped_in_a_dataset_a_conversion_left_unfinished_can_be_finished(tmp_path):
    folder = tmp_path / "plate"
    made = _loose(folder)
    mark = folder / resume.IN_PROGRESS_MARKER
    mark.write_text('{"source": "elsewhere"}', encoding="utf-8")
    _stop(folder, "after two wells")
    assert stopped_in_place(folder) and _page(folder)._run_btn.isEnabled()
    ok, failed = _run(folder)
    assert ok and not failed and _archived(folder) == sorted(made.items())
    assert json.loads(mark.read_text(encoding="utf-8")) == {"source": "elsewhere"}


def test_an_image_the_schema_does_not_match_does_not_hold_up_the_last_step(tmp_path):
    folder = tmp_path / "plate"
    _loose(folder)
    assert _run(folder)[0]
    for archive in sorted((folder / "in").glob("*.zip"))[2:]:
        archive.rename(folder / archive.name)
    resume.begin_in_place(folder, SCHEMA, "_")
    _image(folder / "overview.tif", 1)

    page = _page(folder)
    assert page._run_btn.isEnabled()
    assert page._readout.text() == (
        "Zip Loose Folder was stopped while zipping this folder. Run it again to finish. Every image that matches the schema is "
        "already in an archive. 1 of 1 file(s) didn't match the schema and would be left alone (e.g. overview.tif).")
    ok, failed = _run(folder)
    assert ok and not failed and not unfinished_note(folder)
    assert len(list((folder / "in").glob("*.zip"))) == 4 and (folder / "overview.tif").is_file()


def test_a_first_run_beside_a_damaged_archive_marks_the_folder_even_if_it_changed_nothing(tmp_path):
    folder = tmp_path / "plate"
    _image(folder / "exp_GFP_A01_F001_t001.tif", 1)                  # stays loose: the well's folder has one of this name
    _image(folder / "A01" / "exp_GFP_A01_F001_t001.tif", 1)
    (folder / "A01.zip").write_bytes(b"not a zip")
    ok, failed = _run(folder)
    assert not ok and "is not finished. A01: A01.zip is damaged" in failed[0] and stopped_in_place(folder)


def test_a_late_stack_numbered_below_the_first_plane_is_left_and_named(tmp_path):
    folder = tmp_path / "plate"
    _z_planes(folder)
    _run(folder, stop_at=("done", 2), schema=Z_SCHEMA)
    late = "exp_GFP_A01_F002_t001_z0.tif"                            # the archives number their planes from 1
    _image(folder / late, 5)
    ok, failed = _run(folder, schema=Z_SCHEMA)
    assert not ok and f"does not hold {late}, left in A01/." in failed[0] and (folder / "A01" / late).is_file()
    with zipfile.ZipFile(folder / "A01.zip") as archive:
        assert archive.namelist() == ["exp_GFP_A01_F001_t001.tif"]


def test_a_plane_that_cannot_be_read_beside_its_stack_is_left_and_named(tmp_path):
    folder = tmp_path / "plate"
    _z_planes(folder)
    _run(folder, stop_at=("done", 2), schema=Z_SCHEMA)
    name = "exp_GFP_A01_F001_t001_z2.tif"
    (folder / "A01").mkdir()
    (folder / "A01" / name).write_bytes(b"cut short")
    ok, failed = _run(folder, schema=Z_SCHEMA)
    assert not ok and f"does not hold {name}, left in A01/." in failed[0] and (folder / "A01" / name).is_file()


def test_only_originals_left_beside_their_archive_can_be_finished_without_a_recorded_schema(tmp_path):
    folder = tmp_path / "plate"
    made = _loose(folder)
    _stop(folder, "after two wells")
    for well in ("A03", "A04"):
        with zipfile.ZipFile(folder / f"{well}.zip", "w") as archive:
            for path in sorted((folder / well).iterdir()):
                archive.write(path, path.name)
    (folder / resume.IN_PROGRESS_MARKER).write_text("{}", encoding="utf-8")
    page = _page(folder)
    assert page._run_btn.isEnabled() and "Every image is already in an archive." in page._readout.text()
    ok, failed = _run(folder)
    assert ok and not failed and _archived(folder) == sorted(made.items()) and not unfinished_note(folder)
