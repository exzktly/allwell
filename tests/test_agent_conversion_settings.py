"""Every setting of a converter, listed for an agent, and what a plan says of the ones that were set (AG28).

``datasets/core/agent_settings.py`` reads them off the converter pages' own controls. The files here are those of
``tests/test_agent_conversion.py`` (CZI) and ``tests/test_agent_conversion_formats.py`` (the others).
"""

from __future__ import annotations

import dataclasses

import pytest

from agent import protocol as P
from datasets import agent_conversion as C
from datasets.core import agent_settings as S
from tests import test_agent_conversion as T
from tests import test_agent_conversion_formats as F
from tests._agent_worker import AgentProcess

own_state = T.own_state
SOURCES = {"czi": (T._source, {}), **{kind: (make, settings) for kind, (make, settings, _f) in F.FORMATS.items()}}


def _list(source, **settings) -> dict:
    return C.list_settings(P.ListConversionSettings(str(source), P.ConversionSettings(**settings)))


def _by_name(source, **settings) -> dict:
    return {one["name"]: one for one in _list(source, **settings)["settings"]}


@pytest.mark.parametrize("kind", SOURCES)
def test_every_setting_of_the_format_is_listed_and_no_other(tmp_path, kind):
    make, answers = SOURCES[kind]
    source = make(tmp_path)
    before = T._hashes(source) if kind == "czi" else F._hashes(source)
    said = _list(source, **answers)
    assert said["source"]["format"] == kind and said["source"]["path"].startswith(str(source)) and said["needs_an_answer"] == []
    names = [one["name"] for one in said["settings"]]
    assert set(names) == C.CONVERTERS[kind].SETTINGS | {"format"} and len(names) == len(set(names))
    for one in said["settings"]:
        assert one["label"] and one["help"], one
        assert one["value"] == answers.get(one["name"], getattr(P.ConversionSettings(), one["name"]))
        assert one["kind"] in ("choice", "checkbox", "number", "text", "list") and one["default"] == getattr(
            P.ConversionSettings(), one["name"])
    assert (T._hashes(source) if kind == "czi" else F._hashes(source)) == before


def test_labels_help_and_choices_are_the_pages_own_and_the_files(tmp_path):
    got = _by_name(T._source(tmp_path, z=3), timepoint_subset=["t1"], z_import="kept", z_plane_indices=[2])
    page = S.by_field(C.CziConversion(tmp_path, None, P.ConversionSettings()).page())
    for name in ("z_import", "well_source", "timepoint_stride"):
        assert got[name]["label"] == page[name].label and page[name].label
    assert got["z_import"]["help"] == page["z_import"].tooltip
    assert {c["value"]: c["label"] for c in got["z_import"]["choices"]} == {o.value: o.label for o in page["z_import"].options}
    assert got["z_import"]["reads"] == {o.value: o.label for o in page["z_import"].options}["kept"]
    assert got["timepoint_subset"]["choices"] == ["t0", "t1", "t2"] and got["timepoint_subset"]["value"] == ["t1"]
    assert got["well_subset"]["choices"] == ["B02", "A10", "A01", "C03"] and got["well_subset"]["default_reads"] == "all"
    assert got["z_plane_indices"]["reads"] == "3 (the first plane is 1)"
    assert got["timepoint_stride"]["kind"] == "number" and "choices" not in got["timepoint_stride"]


def test_a_long_list_of_choices_is_cut_and_says_by_how_many(tmp_path, monkeypatch):
    monkeypatch.setattr(S, "MOST_CHOICES", 3)
    got = _by_name(T._source(tmp_path))
    assert (got["well_subset"]["choices"], got["well_subset"]["choices_not_listed"]) == (["B02", "A10", "A01"], 1)
    assert len(got["timepoint_subset"]["choices"]) == 3 and "choices_not_listed" not in got["timepoint_subset"]


def test_a_question_that_is_open_is_told_beside_the_settings(tmp_path):
    said = _list(F._olympus(tmp_path))
    assert said["needs_an_answer"][0]["settings"][0] == "grid_rows" and said["settings"]
    by_name = {one["name"]: one for one in said["settings"]}
    assert by_name["grid_rows"]["default_reads"] == "none, it is always asked" and by_name["grid_rows"]["value"] is None


def test_files_of_an_unsettled_kind_have_no_settings_yet(tmp_path):
    source = F._nikon(tmp_path)
    (source / "b.czi").write_bytes(b"x")
    said = _list(source)
    assert said["settings"] == [] and said["source"]["format"] is None and said["needs_an_answer"][0]["settings"] == ["format"]
    assert _list(source, format="nd2")["settings"]


#: ``(make the files, the settings beside it, the setting, its value, why it changes nothing)``.
IDLE = {
    "czi folder": (lambda t: T._source(t), {}, "use_folder", True, "the source is a folder"),
    "czi alone": (lambda t: T._source(t, {"run0.czi": ("B02", "A10")}) / "run0.czi", {}, "use_folder", True,
                  "no other CZI file is beside this one"),
    "czi named wells": (lambda t: T._source(t), {}, "grid_rows", 2, 'it is for well_source "grid"'),
    "czi one plane": (lambda t: T._source(t), {}, "z_import", "kept", "the files hold one Z plane"),
    "czi one time": (lambda t: T._source(t, timepoints=1), {}, "timepoint_stride", 2, "the files hold one timepoint"),
    "nd2 one plane": (lambda t: F._nikon(t), {}, "z_import", "max_projection", "the files hold one Z plane"),
    "nd2 one time": (lambda t: F._nikon(t, n_t=1, times_ms=[0.0]), {}, "timepoint_stride", 2, "one timepoint"),
    "ome no wells": (lambda t: F._olympus(t), F.GRID, "well_source", "grid", "an OME-TIFF file names no wells"),
    "ome positions": (lambda t: F._olympus(t), F.GRID, "frame_order", "single", "this one holds each position as an image"),
    "ome order": (lambda t: F._olympus(t), {"well_order": ["B02", "B03", "B04"]}, "origin", "A01", "well_order names every well"),
    "ome one plane": (lambda t: F._olympus(t), F.GRID, "z_import", "kept", "one Z plane"),
    "loose all named": (lambda t: F._loose(t), F.SCHEMA, "leave_out_unmatched", True, "every image's name gives a well"),
}


#: Those a converter refuses itself, in a sentence of its own.
OWN_WORDS = {"czi named wells": 'grid_rows are used only with well_source "grid"',
             "ome positions": "frame_order is for a file that is one long sequence of frames",
             "ome order": "so origin cannot be given beside it"}


@pytest.mark.parametrize("case", IDLE)
def test_a_setting_that_would_change_nothing_is_refused_and_listed_with_the_reason(tmp_path, case):
    make, beside, name, value, why = IDLE[case]
    source = make(tmp_path)
    listed = _by_name(source, **beside)[name]
    assert why in listed["not_now"]
    for ask in (lambda s: C.plan(P.PlanConversion(str(source), str(tmp_path / "d"), s)),
                lambda s: C.list_settings(P.ListConversionSettings(str(source), s))):
        with pytest.raises(P.Refused) as refused:
            ask(P.ConversionSettings(**{**beside, name: value}))
        said = OWN_WORDS.get(case, f"{name} ({listed['label']}) would change nothing here: {listed['not_now']} Leave it out.")
        assert said in str(refused.value)


#: The same settings where the files do have a use for them: no reason is given, and they are taken.
IN_USE = {
    "czi folder": (lambda t: T._source(t) / "run0.czi", {}, "use_folder", True),
    "czi unnamed": (lambda t: T._source(t), {**F.GRID, "grid_cols": 4, "well_source": "grid"}, "serpentine", False),
    "czi planes": (lambda t: T._source(t, z=3), {}, "z_import", "kept"),
    "czi times": (lambda t: T._source(t), {}, "timepoint_stride", 2),
    "nd2 planes": (lambda t: F._nikon(t, n_z=3, loop_order="PTZ"), {}, "z_import", "max_projection"),
    "nd2 times": (lambda t: F._nikon(t), {}, "timepoint_stride", 2),
    "ome frames": (lambda t: F._packed(t / "scan.ome.tif"), {**F.GRID, "grid_rows": 2, "fovs_per_well": 2}, "frame_order", "single"),
    "ome grid": (lambda t: F._olympus(t), F.GRID, "direction", "row"),
    "loose with a stray": (lambda t: F._loose(t, [*F.LOOSE, "exp1-DAPI-nowell-f0-0h.tif"]), F.SCHEMA, "leave_out_unmatched", True),
}


@pytest.mark.parametrize("case", IN_USE)
def test_the_same_setting_is_taken_where_the_files_have_a_use_for_it(tmp_path, case):
    make, beside, name, value = IN_USE[case]
    source = make(tmp_path)
    assert "not_now" not in _by_name(source, **beside)[name]
    settings = {**beside, name: value}
    plan = C.plan(P.PlanConversion(str(source), str(tmp_path / "d"), P.ConversionSettings(**settings)))
    assert plan["needs_an_answer"] == [], plan["needs_an_answer"]
    assert {one["name"] for one in plan["settings_in_force"]} == {
        n for n, v in settings.items() if v != getattr(P.ConversionSettings(), n)}


def test_a_plan_says_each_setting_that_is_not_the_default(tmp_path):
    source = T._source(tmp_path, z=3)
    settings = {"timepoint_subset": ["t0", "t2"], "z_import": "kept", "z_plane_indices": [0, 2], "workers": 2, "well_subset": []}
    in_force = {one["name"]: one for one in T._plan(source, tmp_path / "d", **settings)["settings_in_force"]}
    assert set(in_force) == {"timepoint_subset", "z_import", "z_plane_indices", "workers"}, "what is as All-Well has it is not"
    assert in_force["timepoint_subset"] == {
        "name": "timepoint_subset", "label": "Timepoints", "value": ["t0", "t2"], "default": [], "default_reads": "all",
        "from": "the request", "changes_results": True}
    assert in_force["z_plane_indices"]["reads"] == "1, 3 (the first plane is 1)"
    assert in_force["workers"]["changes_results"] is False and in_force["z_import"]["changes_results"] is True
    assert T._plan(T._source(tmp_path), tmp_path / "e")["settings_in_force"] == []


def test_nothing_is_said_to_be_in_force_while_a_question_is_open(tmp_path):
    assert F._plan(F._olympus(tmp_path), tmp_path / "d", fovs_per_well=2)["settings_in_force"] is None


def test_what_cannot_be_listed_is_refused(tmp_path):
    source = T._source(tmp_path)
    for given, settings, says in ((tmp_path / "gone", {}, "does not exist"), ("scans", {}, "source"),
                                  (source, {"filename_schema": "well"}, "filename_schema cannot be used here"),
                                  (source, {"workers": -1}, "must be a positive whole number")):
        with pytest.raises(P.Refused, match=says):
            _list(given, **settings)


def test_the_real_worker_lists_the_settings(tmp_path):
    source = T._source(tmp_path)
    with AgentProcess(tmp_path) as worker:
        said = worker.ask("list_conversion_settings", source=str(source), settings={"timepoint_stride": 2})
    assert said["ok"], said
    assert {one["name"]: one["value"] for one in said["result"]["settings"]}["timepoint_stride"] == 2


def test_what_the_pages_build_without_a_spec_is_a_field_and_is_worded():
    fields = {f.name for f in dataclasses.fields(P.ConversionSettings)}
    specs = set().union(*(S.by_field(c(None, None, P.ConversionSettings()).page()) for c in C.CONVERTERS.values()))
    assert set(S.BESIDE_THE_SPECS) <= fields and fields <= specs | set(S.BESIDE_THE_SPECS)
    assert {n for n in fields if n in specs and n in S.BESIDE_THE_SPECS} == {"experiment", "workers", "well_source"}
    assert S.CHANGES_NO_IMAGE | set(S.DEFAULT_READS) <= fields
