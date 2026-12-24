"""``draw_nanowells`` and ``test_nanowells`` asked of the real worker process, as its MCP server asks.

Slow lane: it starts the app once. What the answers hold is ``tests/test_agent_nanowells.py``; this is that they arrive
from a dataset the app opened itself, with its rules, and that nothing of one dataset is in the next one's answer.
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
from pathlib import Path

import pytest
from PIL import Image

from tests._agent_worker import AgentProcess
from tests._pdf_pages import read_pdf
from tests.fixtures import nanowell_address_dataset as painted
from tests.fixtures.compare_dataset import build_compare_dataset
from tests.test_agent_nanowells import CONTROL, COUNTS, DRUG, TWO
from tests.test_nanowell_page import _write_nanowell_dataset

pytestmark = [pytest.mark.slow, pytest.mark.timeout(300)]

EDGE = {"nanowell": {"subset": {"match": "any", "conditions": [{"field": "ring", "op": "ge", "a": 20}]},
                     "moving": 3, "control": "Drug"}}


def _snapshot(root: Path) -> dict:
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(root.rglob("*"))
            if p.is_file() and ".aw_parquet" not in p.parts}


def test_the_worker_draws_and_tests_the_open_plates_nanowells(tmp_path):
    counts = {w: COUNTS[w] for w in CONTROL + DRUG}
    plain = _write_nanowell_dataset(tmp_path / "plain", counts=counts)
    (plain / "persistence.json").unlink()
    edge = _write_nanowell_dataset(tmp_path / "edge", counts=counts)
    (edge / "persistence.json").write_text(json.dumps(EDGE))
    cells = build_compare_dataset(tmp_path / "cells")
    before = [_snapshot(p) for p in (plain, edge)]
    drawn = {"groups": TWO, "metric": "n", "timepoint_h": 10}
    with AgentProcess(tmp_path) as worker:
        assert {"draw_nanowells", "test_nanowells", "nanowell_test_design"} <= set(worker.hello["methods"])
        design = worker.ask("nanowell_test_design", control_wells=3, treatment_wells=[2])["result"]
        assert design["treatments"][0]["possible"] is False, "needs no dataset"
        assert worker.ask("draw_nanowells", **drawn)["error"]["message"].startswith("No dataset is open.")
        assert worker.ask("open_dataset", path=str(edge))["ok"]
        narrowed = worker.ask("draw_nanowells", **drawn)["result"]["drawn"]
        assert [r["nanowells"] for r in narrowed["values"]] == [3] * 7      # rings 20, 21 and 22
        for row in narrowed["values"]:                                      # each its mean over the three timepoints
            means = [sum(counts[row["well"]][tp][q] for tp in ("t_c", "t_a", "t_d")) / 3 for q in (20, 21, 22)]
            assert (row["min"], row["max"]) == pytest.approx((min(means), max(means)))
        assert narrowed["rules"]["dataset"]["conditions"] == ["Ring (steps from the centre) ≥20"]
        assert ("moving", 3, "the dataset") in {(r["name"], r["value"], r["from"]) for r in narrowed["settings_in_force"]}
        assert worker.ask("test_nanowells", **drawn, test="rare")["result"]["drawn"]["control"] == "Drug"

        assert worker.ask("open_dataset", path=str(plain))["ok"]
        answer = worker.ask("draw_nanowells", **drawn)["result"]
        assert base64.b64decode(answer["png"]).startswith(b"\x89PNG")
        assert [r["nanowells"] for r in answer["drawn"]["values"]] == [20] * 7
        assert answer["drawn"]["rules"]["dataset"] is None and answer["drawn"]["settings_in_force"] == []
        tested = worker.ask("test_nanowells", **drawn, control="Untreated", direction="higher")["result"]
        assert tested["drawn"]["verdicts"] == [{"treatment": "Drug", "verdict": "rare responders detected"}]
        assert len(tested["more_png"]) == len(tested["drawn"]["pictures"]) - 1 > 0
        assert worker.ask("test_nanowells", **drawn, control="Untreated", direction="higher")["result"]["drawn"] == tested["drawn"]

        assert worker.ask("open_dataset", path=str(cells))["ok"]
        assert "This dataset has no nanowells" in worker.ask("draw_nanowells", **drawn)["error"]["message"]
    assert [_snapshot(p) for p in (plain, edge)] == before


def test_a_nanowell_is_shown_by_its_address(tmp_path):
    """One the test's answer or a field's names is asked for as it is named there, in the plate the app opened itself."""
    root = painted.build(tmp_path / "plate")
    before = _snapshot(root)
    at = {"timepoints_h": [0], "marks": False, "window_low": 0, "window_high": 10_000, "panel_px": 120}
    with AgentProcess(tmp_path) as worker:
        assert "nanowell_image" in worker.hello["methods"]
        assert worker.ask("open_dataset", path=str(root))["ok"]
        field = worker.ask("field_image", well="A02", fov="F1", timepoint_h=0, channel="gfp")["result"]["drawn"]
        named = [{"well": "A02", "q": n["q"], "r": n["r"]} for n in field["nanowells_shown"]["listed"]]
        assert [(n["q"], n["r"]) for n in named] == [(2, 0), (22, 0)]
        answer = worker.ask("nanowell_image", nanowells=named, channel="gfp", **at)["result"]
        picture = Image.open(io.BytesIO(base64.b64decode(answer["png"])))
        for site, said in zip((painted.OTHER_TILE, painted.FAR), answer["drawn"]["nanowells"], strict=True):
            (shown,) = said["timepoints"]
            assert (said["name"], shown["tile"], shown["cells_counted"]) == (
                f"A02 · nanowell {site.q},0", "F1", site.cells[0])
            ink = painted.level("GFP", "A02", "F1", "0h", site) / 10_000 * 255
            assert picture.getpixel((shown["panel"]["x"] + 60, shown["panel"]["y"] + 85))[0] == pytest.approx(ink, abs=1)
        no = worker.ask("nanowell_image", nanowells=[{"well": "B01", "q": 0, "r": 0}], channel="gfp")["error"]
        assert "No nanowell of B01 has an address" in no["message"]
    assert _snapshot(root) == before


def test_a_beeswarm_and_an_exceedance_test_are_saved_and_printed_as_one_report(tmp_path):
    """Draw, save both, print: every part of the test's figure is in the PDF, readable, and so is what it was drawn from."""
    root = _write_nanowell_dataset(tmp_path / "plate", counts={w: COUNTS[w] for w in CONTROL + DRUG})
    (root / "persistence.json").unlink()
    drawn, dest = {"groups": TWO, "metric": "n", "timepoint_h": 10}, tmp_path / "report.pdf"
    titles = ["Cell count at 10 h, drug and control", "Exceedance test at 10 h"]
    with AgentProcess(tmp_path) as worker:
        assert worker.ask("open_dataset", path=str(root))["ok"]
        swarm = worker.ask("draw_nanowells", **drawn)["result"]
        test = worker.ask("test_nanowells", **drawn, control="Untreated", direction="higher")["result"]
        saved = [worker.ask("save_plot", figure_id=f["figure_id"], title=t)["result"] for f, t in zip((swarm, test), titles)]
        assert [s["saved_as"] for s in saved] == ["picture", "picture"]
        said = worker.ask("export_report", destination=str(dest), plots=[s["plot_id"] for s in saved])["result"]
    assert said["all_drawn"] and [p["title"] for p in said["plots"]] == titles
    assert [p["caption"] for p in said["plots"]] == [s["description"] for s in saved]
    assert all(p["smallest_text_pt"] >= 5 for p in said["plots"]), said
    pages = read_pdf(dest)
    assert len(pages) == said["pages"] and all(page.holds_everything() for page in pages)
    short, tall = said["plots"]
    assert len(short["pages"]) == 1 and len(tall["pages"]) > 1
    # The pieces are the whole picture: together as tall, at the page's scale, as the figure is.
    pieces = [box for n in tall["pages"] for box in pages[n - 1].pictures]
    with Image.open(next(f for f in saved[1]["files"] if f.endswith(".png"))) as image:
        width, height = image.size
    assert sum(h for *_xy, _w, h in pieces) / pieces[0][2] == pytest.approx(height / width, rel=0.01)
    assert "Drug: rare responders detected" in " ".join(pages[n - 1].words() for n in tall["pages"])


def test_settings_pictures_and_a_save_go_through_the_worker(tmp_path):
    """A setting of the page, a picture it draws, and saving how it opens and putting that back, in the app itself."""
    root = painted.build(tmp_path / "plate")
    before = _snapshot(root)
    out = root / "out"
    asked = {"groups": [{"name": "One", "wells": ["A01"]}, {"name": "Two", "wells": ["A02"]}], "metric": "n", "timepoint_h": 24}
    with AgentProcess(tmp_path) as worker:
        assert {"nanowell_view", "save_nanowell_settings"} <= set(worker.hello["methods"])
        assert worker.ask("open_dataset", path=str(root))["ok"]
        listed = worker.ask("list_settings", kind="Nanowells", group="Smoothing")["result"]
        assert "moving" in {row["name"] for row in listed["settings"]}
        got = worker.ask("draw_nanowells", **asked, settings={"moving": 2})["result"]["drawn"]
        # 24 h is the second timepoint, so each value is its mean with 0 h: 6 and 9 cells, 7 and 8.
        assert [(r["well"], r["min"], r["max"]) for r in got["values"]] == [("A01", 7.5, 7.5), ("A02", 7.5, 7.5)]
        assert [(r["name"], r["from"]) for r in got["settings_in_force"]] == [("moving", "the request")]
        plain = worker.ask("draw_nanowells", **asked)["result"]["drawn"]
        assert [(r["min"], r["max"]) for r in plain["values"]] == [(8.0, 9.0)] * 2 and plain["settings_in_force"] == []
        gallery = worker.ask("nanowell_view", view="gallery", **asked, value_low=9, settings={"popout_layout": "hex"})["result"]
        assert base64.b64decode(gallery["png"]).startswith(b"\x89PNG")
        assert [(r["well"], r["q"], r["r"]) for r in gallery["drawn"]["shown"]] == [("A01", 0, 0), ("A02", 0, 0)]
        assert _snapshot(root) == before, "nothing was saved yet"

        saved = worker.ask("save_nanowell_settings", settings={"moving": 2})["result"]
        assert json.loads((out / "persistence.json").read_text())["nanowell"]["moving"] == 2
        assert worker.ask("open_dataset", path=str(root))["ok"]
        again = worker.ask("draw_nanowells", **asked)["result"]["drawn"]
        assert again["values"] == got["values"]
        assert [(r["name"], r["from"]) for r in again["settings_in_force"]] == [("moving", "the dataset")]
        assert worker.ask("save_nanowell_settings", restore=saved["before"])["result"]["restored"] is True
        assert "nanowell" not in json.loads((out / "persistence.json").read_text())
    after = _snapshot(root)
    assert {k: v for k, v in after.items() if not k.endswith("persistence.json")} == {
        k: v for k, v in before.items() if not k.endswith("persistence.json")}
