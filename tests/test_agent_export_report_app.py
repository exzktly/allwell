"""An agent's report through the real worker process and the real app: two saved plots, one PDF, read back."""

from __future__ import annotations

import pytest

from tests._agent_worker import AgentProcess
from tests._pdf_pages import read_pdf
from tests.test_agent_worker_app import _configured, _edit, _snapshot
from tests.test_saved_plots_report_pages import _figure

pytestmark = [pytest.mark.slow, pytest.mark.timeout(300)]


def test_the_worker_writes_the_saved_plots_to_a_pdf(tmp_path):
    root = _configured(tmp_path / "exp1")
    pictures = root / "out" / "saved_plots"
    pictures.mkdir()
    _figure(pictures, "p1", 7, 5)
    _figure(pictures, "p2", 11.4, 22.6, sections=6)
    shared = {"active_channel": "gfp", "active_metric": "mean_intensity", "use_sem": True, "selected_wells": ["A01", "B01"]}
    plot = {"created_at": "2026-01-01T00:00:00", "svg_filename": "p1.svg", "png_filename": "p1.png", "tab": "Bar Plots"}
    _edit(root / "out" / "persistence.json", saved_plots=[
        {**plot, "id": "p1", "title": "GFP at 48 h", "params": {**shared, "tabs": {"Bar Plots": {"timepoint": "48"}}}},
        {**plot, "id": "p2", "title": "Line Graphs", "tab": "Line Graphs", "svg_filename": "p2.svg", "png_filename": "p2.png",
         "summary": "Tab: Line Graphs\nSettings: a=1", "params": {**shared, "tabs": {}}}])
    before = _snapshot(root)
    dest = tmp_path / "report.pdf"
    with AgentProcess(tmp_path) as worker:
        assert worker.ask("export_report", destination=str(dest))["error"]["message"].startswith("No dataset is open.")
        listed = worker.ask("open_dataset", path=str(root))["result"]["saved_plots"]
        assert {p["id"]: p["title"] for p in listed} == {"p1": "GFP at 48 h", "p2": "GFP Mean Intensity over time by well"}
        said = worker.ask("export_report", destination=str(dest), plots=["p2", "p1"], title="Plate 1")["result"]
        error = worker.ask("export_report", destination=str(root / "in" / "r.pdf"))["error"]
        assert error["kind"] == "refused" and "holds raw images" in error["message"]
    pages = read_pdf(dest)
    assert len(pages) == said["pages"] and all(page.holds_everything() for page in pages)
    tall, short = said["plots"]
    assert (tall["title"], short["title"]) == ("GFP Mean Intensity over time by well", "GFP at 48 h")
    assert len(tall["pages"]) > 1 and short["pages"] == [said["pages"]] and said["all_drawn"]
    assert min(tall["smallest_text_pt"], short["smallest_text_pt"]) >= 5
    *drawn, settings = (pages[n - 1] for n in tall["pages"])
    assert len(drawn) > 1 and all(tall["title"] in page.words() and page.pictures for page in drawn)
    assert "Settings: a=1" not in tall["caption"] and "Measurement: GFP Mean Intensity" in settings.text
    assert "Plate 1" in pages[0].text and _snapshot(root) == before
