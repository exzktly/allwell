"""``agent/pictures.py``: what was drawn is kept as files, and opened for the person on one page."""

from __future__ import annotations

import base64
import json
import os
from pathlib import Path

import pytest

import allwell_agent as W
from agent import pictures
from agent import protocol as P

PNG, JPG = base64.b64encode(b"\x89PNG\r\n\x1a\n one").decode(), base64.b64encode(b"\xff\xd8\xff\xe0 two").decode()


@pytest.fixture(autouse=True)
def own_folder(tmp_path, monkeypatch):
    monkeypatch.setenv("ALLWELL_STATE_DIR", str(tmp_path / "state"))


@pytest.fixture
def opened(monkeypatch):
    pages = []
    monkeypatch.setattr(pictures, "open_it", lambda page: pages.append(page) or True)
    return pages


def _drawn() -> dict:
    return pictures.keep("draw_plot", {"png": PNG, "more_png": [JPG], "drawn": {}})


def test_every_picture_of_an_answer_is_a_file_with_its_bytes():
    made = _drawn()
    first, second = map(Path, made["picture_files"])
    assert (first.read_bytes(), second.read_bytes()) == (base64.b64decode(PNG), base64.b64decode(JPG))
    assert (first.suffix, second.suffix) == (".png", ".jpg") and first.parent == pictures.folder()
    assert made["png"] == PNG and "show_pictures" in made["for_the_person"]


def test_the_worker_keeps_the_pictures_of_what_it_draws_and_opens_them(opened):
    methods = {"draw_plot": lambda _w, _p: {"png": PNG, "drawn": {}}, "show_pictures": W.METHODS_HERE["show_pictures"]}
    line = json.dumps({"id": 1, "method": "draw_plot", "params": {"kind": "Bar Plots", "channel": "gfp"}})
    files = json.loads(W.answer(None, methods, line))["result"]["picture_files"]
    shown = json.loads(W.answer(None, methods, json.dumps({"id": 2, "method": "show_pictures", "params": {}})))["result"]
    assert shown["pictures"] == files and shown["opened"] and [str(p) for p in opened] == [shown["page"]]


def test_the_page_has_the_files_asked_for_in_order_under_their_captions(opened):
    first, second = _drawn()["picture_files"]
    answer = pictures.show(P.ShowPictures([second, first], ["Before <b>", "After"], "B02 & B03"))
    text = Path(answer["page"]).read_text(encoding="utf-8")
    parts = ["B02 &amp; B03</h1>", "Before &lt;b&gt;", f'src="{Path(second).name}"', "After", f'src="{Path(first).name}"']
    places = [text.index(p) for p in parts]
    assert places == sorted(places) and "<b>" not in text


def test_without_files_it_is_the_newest_answers(opened):
    old, new = _drawn()["picture_files"], _drawn()["picture_files"]
    for path in old:
        os.utime(path, (1, 1))
    assert pictures.show(P.ShowPictures())["pictures"] == new


def test_a_computer_without_a_browser_is_said(monkeypatch):
    _drawn()
    monkeypatch.setattr(pictures, "open_it", lambda _page: False)
    answer = pictures.show(P.ShowPictures())
    assert not answer["opened"] and "path in page" in answer["note"]


def test_only_pictures_drawn_here_are_opened(tmp_path, opened):
    first = _drawn()["picture_files"][0]
    other = tmp_path / "mine.png"
    other.write_bytes(b"x")
    page = pictures.folder() / "a-b-c.html"
    page.write_text("x")
    for name in (str(other), str(page), str(pictures.folder() / ".." / ".." / "mine.png")):
        with pytest.raises(P.Refused, match="not a picture All-Well drew"):
            pictures.show(P.ShowPictures([name]))
    with pytest.raises(P.Refused, match="more captions"):
        pictures.show(P.ShowPictures([first], ["a", "b"]))
    Path(first).unlink()
    with pytest.raises(P.Refused, match="no longer there"):
        pictures.show(P.ShowPictures([first]))
    assert opened == []


def test_nothing_drawn_yet_is_said():
    with pytest.raises(P.Refused, match="No picture has been drawn"):
        pictures.show(P.ShowPictures())


def test_the_oldest_go_when_there_are_too_many(monkeypatch):
    monkeypatch.setattr(pictures, "MOST_KEPT", 3)
    old = _drawn()["picture_files"]
    for path in old:
        os.utime(path, (1, 1))
    new = _drawn()["picture_files"]
    assert all(Path(p).is_file() for p in new) and sum(Path(p).is_file() for p in old) == 1


def test_a_folder_that_cannot_be_written_costs_only_the_files(tmp_path):
    (tmp_path / "state").mkdir()
    (tmp_path / "state" / "pictures").write_text("in the way")
    result = {"png": PNG, "drawn": {}}
    assert pictures.keep("draw_plot", result) == result


@pytest.mark.parametrize("platform", ["win32", "darwin", "linux"])
def test_each_computer_opens_the_page_its_own_way(platform, monkeypatch, tmp_path):
    asked = []
    monkeypatch.setattr(pictures.sys, "platform", platform)
    monkeypatch.setattr(os, "startfile", lambda p: asked.append(p), raising=False)
    monkeypatch.setattr(pictures.subprocess, "run", lambda argv, **_k: asked.append(argv[1]) or type("R", (), {"returncode": 0}))
    monkeypatch.setattr(pictures.webbrowser, "open", lambda uri: asked.append(uri) or True)
    page = tmp_path / "p.html"
    assert pictures.open_it(page) is True
    assert asked == [page.as_uri() if platform == "linux" else str(page)]


def test_a_computer_that_refuses_to_open_it_is_no_error(monkeypatch, tmp_path):
    def refuse(_uri):
        raise pictures.webbrowser.Error("none")

    monkeypatch.setattr(pictures.sys, "platform", "linux")
    monkeypatch.setattr(pictures.webbrowser, "open", refuse)
    assert pictures.open_it(tmp_path / "p.html") is False


@pytest.mark.parametrize("name", ["LOCALAPPDATA", "APPDATA"])
def test_nothing_is_kept_in_appdata_where_a_browser_would_not_find_it(name, monkeypatch, tmp_path, opened):
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    monkeypatch.setenv("ALLWELL_STATE_DIR", str(tmp_path / "AppData" / "allwell" / "agent"))
    monkeypatch.setenv(name, str(tmp_path / "AppData"))
    files = _drawn()["picture_files"]
    shown = pictures.show(P.ShowPictures(files))
    assert {Path(p).parent for p in [*files, shown["page"]]} == {tmp_path / "home" / ".allwell" / "agent" / "pictures"}
    assert not (tmp_path / "AppData").exists() or not list((tmp_path / "AppData").rglob("*.png"))
