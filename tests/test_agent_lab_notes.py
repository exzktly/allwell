"""``lab_notes`` and ``save_lab_note``: kept between workers, by id, and never silently lost."""

from __future__ import annotations

import pytest

import allwell_agent as A
from agent import lab_notes as N
from agent import protocol as P
from tests.test_agent_worker import _ask


@pytest.fixture(autouse=True)
def own_folder(tmp_path_factory, monkeypatch):
    """The agent's folder is one for the whole test session, and these tests count what is in it."""
    monkeypatch.setenv("ALLWELL_STATE_DIR", str(tmp_path_factory.mktemp("state")))


def save(**said) -> dict:
    return N.save(P.read_params(P.SaveLabNote, said))


def test_a_note_is_there_for_the_next_worker_and_needs_neither_dataset_nor_app():
    worker = A.Worker(lambda: pytest.fail("the app was built"))
    assert _ask(worker, "lab_notes")["result"]["notes"] == []
    saved = _ask(worker, "save_lab_note", note=" Column 12  is blank. ", topic="plate layout")["result"]["saved"]
    assert (saved["id"], saved["note"], saved["topic"]) == ("n1", "Column 12 is blank.", "plate layout")
    save(note="GFP is the reporter.", topic="channels")
    other = A.Worker(lambda: pytest.fail("the app was built"))
    assert [n["id"] for n in _ask(other, "lab_notes")["result"]["notes"]] == ["n1", "n2"]
    assert [n["id"] for n in _ask(other, "lab_notes", topic="channels")["result"]["notes"]] == ["n2"]
    assert "never use one silently" in " ".join(_ask(other, "lab_notes")["result"]["what_they_are"].split())


def test_a_note_is_replaced_in_its_place_or_removed_and_what_was_there_is_given_back():
    save(note="Blank is column 12.", topic="plate layout")
    save(note="GFP.", topic="channels")
    got = save(note="Blank is column 1.", topic="plate layout", replaces="n1")
    assert got["before"]["note"] == "Blank is column 12." and [n["id"] for n in got["notes"]] == ["n1", "n2"]
    assert got["notes"][0]["note"] == "Blank is column 1."
    got = save(remove="n1")
    assert (got["saved"], got["before"]["id"], [n["id"] for n in got["notes"]]) == (None, "n1", ["n2"])
    assert save(note="Third.", topic="other")["saved"]["id"] == "n3", "an id is not used for two notes that are both told of"


@pytest.mark.parametrize("said, words", [
    ({}, "Give the note and its topic"), ({"note": "x"}, "Give the note"), ({"note": "  ", "topic": "other"}, "Give the note"),
    ({"note": "y" * 501, "topic": "other"}, "has 501"), ({"note": "here.", "topic": "other"}, "says that already"),
    ({"remove": "n9"}, "n9"), ({"note": "z", "topic": "other", "replaces": "n9"}, "n9"), ({"remove": "n1", "note": "z"}, "cannot be combined"),
])
def test_what_is_no_note_is_refused_and_changes_nothing(said, words):
    save(note="Here.", topic="other")
    before = N.notes_path().read_bytes()
    with pytest.raises(P.Refused, match=words):
        save(**said)
    assert N.notes_path().read_bytes() == before


def test_a_file_that_cannot_be_read_is_not_written_over():
    N.notes_path().write_text('{"notes": [{"id": "n1"}]}')
    with pytest.raises(P.Refused, match="nothing was changed"):
        save(note="New.", topic="other")
    assert N.notes_path().read_text() == '{"notes": [{"id": "n1"}]}'
    assert N.every()["notes"] == [] and "could not be read" in N.every()["problem"]


def test_there_is_a_most(monkeypatch):
    monkeypatch.setattr(N, "MOST_NOTES", 1)
    save(note="One.", topic="other")
    with pytest.raises(P.Refused, match="the most that are kept"):
        save(note="Two.", topic="other")
    assert save(note="Other.", topic="other", replaces="n1")["saved"]["note"] == "Other."


def test_a_note_that_cannot_be_saved_says_so_and_all_of_them_come_with_what_they_are(monkeypatch):
    save(note="One.", topic="other")
    assert N.every() == {"notes": N.read(P.LabNotes())["notes"], "what_they_are": N.WHAT_THEY_ARE}

    def full(*_a, **_k):
        raise OSError("no space")

    monkeypatch.setattr(N, "write_json_atomic", full)
    with pytest.raises(P.Refused, match="could not be saved: no space"):
        save(note="Two.", topic="other")


def test_a_note_with_a_part_that_is_no_text_is_a_file_that_cannot_be_read():
    N.notes_path().write_text('{"notes": [{"id": "n1", "topic": "other", "note": 3, "saved": "2026-01-01"}]}')
    with pytest.raises(P.Refused, match="no text"):
        N.read(P.LabNotes())
