"""``blank_wells`` of a run's settings: the form's own settings it stands for, and what is asked or said without it."""

from __future__ import annotations

import zipfile

import pytest

from agent import protocol as P
from analyze import agent_run_settings as S
from tests.test_agent_run_every_setting import PHASED, PLAIN, _data

NANOWELL = {"plate": "nanowell", "nanowell_format": "50um"}


@pytest.fixture(scope="module", autouse=True)
def images(tmp_path_factory):
    """The folder the form looks in for the wells it is told of."""
    global PLATE
    PLATE = tmp_path_factory.mktemp("plate")
    for well in ("A01", "B02"):
        with zipfile.ZipFile(PLATE / f"{well}.zip", "w") as made:
            made.writestr(f"exp_DAPI_{well}_1_0h.tif", b"")


def settled(channels=PLAIN, **said) -> S.Settled:
    return S.settle(P.RunSettings(**{"plate": "ordinary", **said}), _data(channels, 1), str(PLATE))


def about(settled: S.Settled) -> list[str]:
    return [w for w in settled.warnings if "reference" in w]


def test_an_ordinary_run_subtracts_the_background_of_all_of_them():
    got = settled(blank_wells=["a1", "B02"])
    by_name = settled(other={"analyze_background": "empty_well", "analyze_background_well": "A01, B02"})
    assert got.opts == by_name.opts and got.opts["background_well"] == "A01, B02" and got.opts["background"] == "empty_well"
    assert got.in_force == by_name.in_force and {"analyze_background", "analyze_background_well"} <= {
        one["name"] for one in got.in_force if one["from"] == "the request"}, "the person sees them before approving"


def test_a_nanowell_run_reads_confluence_against_the_one():
    got = settled(PHASED, **NANOWELL, blank_wells=["B2"])
    assert got.opts["nanowell_empty_well"] == "B02" and got.questions == [] and about(got) == []
    assert got.opts == settled(PHASED, **NANOWELL, other={"analyze_nanowell_empty_well": "B02"}).opts


def test_a_nanowell_run_given_several_asks_which():
    (question,) = settled(PHASED, **NANOWELL, blank_wells=["A01", "B02"]).questions
    assert question["settings"] == ["blank_wells"] and question["options"] == ["A01", "B02"]


def test_a_nanowell_run_without_one_says_what_is_not_measured_until_it_is_settled():
    (said,) = about(settled(PHASED, **NANOWELL))
    assert "no confluence will be measured" in said and "blank_wells" in said
    assert about(settled(PHASED, **NANOWELL, blank_wells=[])) == []
    assert about(settled(PHASED, **NANOWELL, other={"analyze_nanowell_empty_well": "B02"})) == []
    assert about(settled()) == [], "an ordinary plate has other ways to its background"
    assert settled(PHASED, **NANOWELL, blank_wells=[]).opts == settled(PHASED, **NANOWELL).opts


def test_a_reference_that_is_not_run_is_told():
    (said,) = about(settled(PHASED, **NANOWELL, blank_wells=["B02"], wells=["A01"]))
    assert "B02 is not among the wells to run" in said
    assert about(settled(PHASED, **NANOWELL, blank_wells=["B02"], wells=["A01", "B2"])) == []


@pytest.mark.parametrize("said, words", [
    ({"blank_wells": ["B02"], "other": {"analyze_background": "none"}}, "blank_wells and analyze_background in other"),
    ({"blank_wells": ["H12"]}, "H12"),
])
def test_what_cannot_be_is_refused(said, words):
    with pytest.raises(P.Refused, match=words):
        settled(**said)


def test_the_plate_is_asked_about_first():
    assert [q["settings"] for q in settled(plate=None, blank_wells=["B02"]).questions][0] == ["plate"]
