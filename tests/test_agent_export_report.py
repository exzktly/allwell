"""``export_report``: an agent writes the saved plots to one PDF, and to nothing else.

On a stored dataset with real pictures and the app's own feature registry, up to the file on disk; the PDF is read back.
``tests/test_agent_export_report_app.py`` drives the worker process with the real app.
"""

from __future__ import annotations

import json
import os
from types import SimpleNamespace

import pytest

pytest.importorskip("PySide6")

from agent import protocol as P  # noqa: E402
from review.core.app_runtime import AppRuntime  # noqa: E402
from review.core.dataset_state import DatasetState  # noqa: E402
from review.features.agent.export_report import export_report  # noqa: E402
from review.features.registry import build_feature_registry  # noqa: E402
from tests._pdf_pages import read_pdf  # noqa: E402
from tests.test_saved_plots_report_pages import _figure, _flat  # noqa: E402


@pytest.fixture
def plate(tmp_path):
    """``(ctx, root)``: a dataset in the in/ and out/ layout with three saved plots, the newest one's picture blank."""
    root = tmp_path / "exp1"
    pictures = root / "out" / "saved_plots"
    pictures.mkdir(parents=True)
    (root / "in").mkdir()
    for name, width in (("p1", 7), ("p2", 8)):
        _figure(pictures, name, width, 5)
    _flat(pictures / "p3.png")
    plots = [{"id": f"p{n}", "created_at": f"2026-01-0{n}T00:00:00", "tab": "Line Graphs", "title": title,
              "png_filename": f"p{n}.png", "svg_filename": f"p{n}.svg", "summary": f"Tab: Line Graphs\nnumber {n}", "params": {}}
             for n, title in ((1, "First"), (2, "Second"), (3, "Empty one"))]
    (root / "out" / "persistence.json").write_text(json.dumps({"schema_version": 1, "saved_plots": plots}))
    ctx = SimpleNamespace(runtime=AppRuntime(SimpleNamespace()), features=build_feature_registry(),
                          state=SimpleNamespace(dataset=DatasetState(data_dir=root / "out")))
    return ctx, root


def _ask(ctx, destination, **more):
    return export_report(ctx, P.read_params(P.ExportReport, {"destination": str(destination), **more}))


def _files(root) -> dict:
    return {str(p.relative_to(root)): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def test_every_plot_is_written_and_a_blank_one_is_named(plate, tmp_path):
    ctx, root = plate
    before = _files(root)
    said = _ask(ctx, tmp_path / "r.pdf")
    pages = read_pdf(tmp_path / "r.pdf")
    assert (said["path"], said["title"], said["pages"]) == (str(tmp_path / "r.pdf"), "Saved Plots Report", len(pages))
    assert [(p["id"], p["title"], p["pages"], p["drawn"]) for p in said["plots"]] == [
        ("p3", "Empty one", [2], False), ("p2", "Second", [3], True), ("p1", "First", [4], True)]
    for plot in said["plots"]:
        page = pages[plot["pages"][0] - 1]
        assert plot["title"] in page.text and " ".join(plot["caption"].split()) in page.words()
    assert said["all_drawn"] is False and said["plots"][0]["smallest_text_pt"] is None
    assert said["not_drawn"] == ["Empty one (page 2): its picture is blank: nothing was drawn in it"]
    assert said["plots"][0]["reason"] in pages[1].words() and said["plots"][1]["reason"] is None
    assert said["plots"][1]["smallest_text_pt"] >= 5 and said["replaced_an_earlier_report"] is False
    assert "exp1" in pages[0].text, "the cover names the dataset, not its out folder"
    assert _files(root) == before, "the dataset is not changed"
    assert os.listdir(tmp_path / "exp1" / "in") == [] and sorted(os.listdir(tmp_path)) == ["exp1", "r.pdf"]
    json.dumps(said)


def test_the_plots_asked_for_come_in_the_order_asked(plate, tmp_path):
    said = _ask(plate[0], tmp_path / "r.pdf", plots=["p1", "p2"], title="  For   Ana ")
    assert [p["id"] for p in said["plots"]] == ["p1", "p2"] and said["all_drawn"] and said["not_drawn"] == []
    assert said["title"] == "For Ana" and "For Ana" in read_pdf(tmp_path / "r.pdf")[0].text


def _set(root):
    (root / "raw").mkdir()
    (root / "raw" / "A01.CZI").write_bytes(b"x")
    (root / "folder.pdf").mkdir()
    (root / "other.pdf").write_bytes(b"%PDF-1.4 somebody's own")
    (root / "notes.pdf").write_text("not a PDF")
    (root / "loop").symlink_to(root / "in")
    (root / "in" / "A01").mkdir()


@pytest.mark.parametrize("more, words", [
    ({"destination": "r.pdf"}, "is not an absolute path"),
    ({"destination": "{root}/r.png"}, "does not end in .pdf"),
    ({"destination": "{root}/folder.pdf"}, "is a folder"),
    ({"destination": "{root}/new/r.pdf"}, "does not exist"),
    ({"destination": "{root}/in/r.pdf"}, "holds raw images"),
    ({"destination": "{root}/in/A01/r.pdf"}, "holds raw images"),
    ({"destination": "{root}/loop/r.pdf"}, "holds raw images"),
    ({"destination": "{root}/raw/r.pdf"}, "holds raw images"),
    ({"destination": "{root}/other.pdf"}, "is not a report All-Well wrote"),
    ({"destination": "{root}/other.pdf", "replace": True, "approved": True}, "is not a report All-Well wrote"),
    ({"destination": "{root}/notes.pdf", "replace": True, "approved": True}, "is not a report All-Well wrote"),
    ({"plots": ["p1", "p9"]}, "Unknown saved plot 'p9'. Available: p3, p2, p1"),
    ({"plots": ["p1", "p2", "p1"]}, "'p1' is listed more than once"),
    ({"title": "x" * 201}, "The title has 201 characters"),
])
def test_what_is_refused_writes_nothing(plate, more, words):
    ctx, root = plate
    _set(root)
    before = _files(root)
    more = {"destination": "{root}/r.pdf", **more}
    with pytest.raises(P.Refused, match=words.replace("(", r"\(")):
        _ask(ctx, more.pop("destination").replace("{root}", str(root)), **more)
    assert _files(root) == before


def test_a_dataset_with_no_saved_plots_has_no_report(plate, tmp_path):
    ctx, root = plate
    (root / "out" / "persistence.json").write_text('{"schema_version": 1}')
    with pytest.raises(P.Refused, match="has no saved plots"):
        _ask(ctx, tmp_path / "r.pdf")


def test_a_folder_that_cannot_be_written_is_said(plate, tmp_path, monkeypatch):
    def refused(**_how):
        raise PermissionError(13, "Permission denied")
    monkeypatch.setattr("tempfile.mkstemp", refused)
    with pytest.raises(P.Refused, match="cannot be written to: Permission denied"):
        _ask(plate[0], tmp_path / "r.pdf")


def test_an_earlier_report_is_replaced_only_when_asked_and_approved(plate, tmp_path):
    ctx, _root = plate
    dest = tmp_path / "r.pdf"
    _ask(ctx, dest, title="The first")
    first = dest.read_bytes()
    with pytest.raises(P.Refused, match="is already there: an earlier report. Choose another name, or set replace"):
        _ask(ctx, dest)
    plan = _ask(ctx, dest, replace=True, plots=["p1"])
    assert plan["would_replace"]["path"] == str(dest) and plan["would_replace"]["bytes"] == len(first)
    assert plan["plots"] == [{"id": "p1", "title": "First"}] and plan == _ask(ctx, dest, replace=True, plots=["p1"])
    assert dest.read_bytes() == first
    with pytest.raises(P.Refused, match="set replace"):
        _ask(ctx, dest, approved=True)
    said = _ask(ctx, dest, replace=True, approved=True, plots=["p1"])
    assert said["replaced_an_earlier_report"] is True and len(read_pdf(dest)) == 2


def test_a_plan_to_replace_nothing_writes_nothing(plate, tmp_path):
    assert _ask(plate[0], tmp_path / "r.pdf", replace=True)["would_replace"] is None
    assert not (tmp_path / "r.pdf").exists()


def test_a_report_that_fails_leaves_the_earlier_one(plate, tmp_path, monkeypatch):
    ctx, _root = plate
    dest = tmp_path / "r.pdf"
    _ask(ctx, dest)
    first = dest.read_bytes()
    from review.features.saved_plots import _report

    def broken(*_a, **_k):
        raise OSError("disk full")
    monkeypatch.setattr(_report, "draw_plot", broken)
    with pytest.raises(OSError, match="disk full"):
        _ask(ctx, dest, replace=True, approved=True)
    assert dest.read_bytes() == first and sorted(os.listdir(tmp_path)) == ["exp1", "r.pdf"]


def test_the_file_can_be_read_by_whoever_reads_a_new_file_there(plate, tmp_path):
    _ask(plate[0], tmp_path / "r.pdf")
    (tmp_path / "plain").write_text("")
    assert (tmp_path / "r.pdf").stat().st_mode == (tmp_path / "plain").stat().st_mode


def test_the_window_writes_the_same_report(plate, tmp_path, monkeypatch):
    """Through the Export menu's own function, which says what it wrote and what it could not."""
    from review.features.saved_plots import controller
    ctx, _root = plate
    said = []
    ctx.notify = SimpleNamespace(set_status=said.append)
    monkeypatch.setattr(controller, "_export_destination", lambda *_a, **_k: str(tmp_path / "w.pdf"))
    controller.export_report_pdf(ctx)
    _ask(ctx, tmp_path / "a.pdf")
    mine, theirs = (["".join(p.text.split("Generated")[:1]) for p in read_pdf(tmp_path / n)] for n in ("w.pdf", "a.pdf"))
    assert mine == theirs
    assert said == ["Saved Plots report → w.pdf (3 plots, 4 pages; 1 could not be drawn, each named on its page)"]


def test_the_reader_of_a_report_finds_a_page_that_ends_in_a_carriage_return():
    """About one page in 256 does, and a report was then said to have a page too few."""
    import zlib

    from tests._pdf_pages import _drawing_commands

    page = next(p for p in (b"/DeviceRGB CS %d" % n for n in range(100_000)) if zlib.compress(p).endswith(b"\r"))
    assert _drawing_commands(b"stream\n" + zlib.compress(page) + b"\nendstream") == [page.decode()]
