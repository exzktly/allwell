"""A plate map file to what each well was given: ``review/data/plate_map_file.py`` and ``review/domain/plate_map.py``.

Every map here is a real file, written by openpyxl or as the bytes a text file has. The plates are not square, and values
are not in plate order, so that rows read as columns or groups in well order would show.
"""

from __future__ import annotations

import datetime
import subprocess
import sys

import pytest

from review.data import plate_map_file
from review.data.plate_map_file import read_file
from review.domain.plate_map import PlateMapError, Unused, understand
from review.domain.plate_map_values import DATE_REASON, ERROR_REASON
from tests._plate_map_files import calculated, grid, put, workbook
from tests._repo_scan import REPO_ROOT


def read(path, sheet=None, **options):
    return understand(read_file(path, sheet).sheets, **options)


def text(tmp_path, content, name="map.csv", encoding="utf-8"):
    path = tmp_path / name
    path.write_bytes(content.encode(encoding))
    return path


def refusal(path, sheet=None, **options) -> str:
    with pytest.raises(PlateMapError) as caught:
        read(path, sheet, **options)
    return str(caught.value)


def values(got) -> dict:
    """``{variable: {label with unit: wells}}``, the values in their order."""
    vset = got.variables
    return {v.name: {v.display_label(x.id): " ".join(w for w in got.wells if vset.value_id_for(v.id, w) == x.id)
                     for x in v.values} for v in vset.variables}


def groups(got) -> dict:
    return {g.name: " ".join(g.wells) for g in got.groups}


# ── grids ────────────────────────────────────────────────────────────────────
def test_one_grid_per_sheet_with_titles_above_and_sheet_names(tmp_path):
    def dose(ws):
        ws["A1"] = "Experiment 12"
        grid(ws, 2, "Dose (uM)", {"A": [10, "0.5", 0], "B": ["10", None, 0.5]})
        ws["F9"] = "spare plate in the freezer"

    path = workbook(tmp_path / "map.xlsx", Layout=dose,
                    Cell_line=lambda ws: grid(ws, 1, None, {"A": ["U2OS", "HeLa", "HeLa"], "B": ["U2OS", "HeLa", "HeLa"]}))
    got = read(path)
    assert got.layout == "grid"
    assert values(got) == {"Dose": {"0 µM": "A03", "0.5 µM": "A02 B03", "10 µM": "A01 B01"},
                           "Cell line": {"U2OS": "A01 B01", "HeLa": "A02 A03 B02 B03"}}
    dose, line = got.variables.variables
    assert (dose.kind, dose.unit, [v.number for v in dose.values]) == ("number", "µM", [0, 0.5, 10])
    assert (line.kind, line.unit) == ("text", "")
    assert groups(got) == {"0 µM · HeLa": "A03", "0.5 µM · HeLa": "A02 B03", "10 µM · U2OS": "A01 B01", "HeLa (B02)": "B02"}
    assert got.groups[-1].not_stated == ("Dose",) and got.groups[0].not_stated == ()
    assert got.notes == ("The wells of 'HeLa (B02)' give no Dose. Ask the person whether that is meant, as for a vehicle that "
                         "has no dose, or a value is missing.",)
    assert [(s.variable, s.where, s.named_by) for s in got.sources] == [
        ("Dose", "Layout!A3:D5", "the title above it, Layout!A2"), ("Cell line", "Cell line!A2:D4", "the sheet's name")]
    assert got.not_used == (Unused("Layout!A1", "Experiment 12", "is outside the grid"),
                            Unused("Layout!F9", "spare plate in the freezer", "is outside the grid"))
    assert got.likely_controls == (("0 µM · HeLa", "its Dose is '0 µM'"),)


def test_grids_side_by_side_and_below_each_other_keep_their_own_titles(tmp_path):
    def fill(ws):
        grid(ws, 1, "Drug", {"B": ["X", "Y"], "C": ["X", "Y"]}, columns=[2, 3])        # the inner wells only
        put(ws, {"F2": "Dose nM", "G2": 2, "H2": 3, "F3": "b", "G3": 5, "H3": 7, "F4": "c", "G4": 5, "H4": 7})
        grid(ws, 6, "Clone", {"B": ["A", "B", "C"], "C": ["C", "A", "B"], "D": ["A"]},
             columns=[2, 3, 4])                                                         # values that are letters
        put(ws, {"A12": "A", "B12": "HeLa", "A13": "D", "B13": "U2OS"})                # a legend, not more rows

    got = read(workbook(tmp_path / "map.xlsx", Sheet1=fill))
    assert values(got) == {"Drug": {"X": "B02 C02", "Y": "B03 C03"}, "Dose": {"5 nM": "B02 C02", "7 nM": "B03 C03"},
                           "Clone": {"A": "B02 C03 D02", "B": "B03 C04", "C": "B04 C02"}}
    assert [s.named_by for s in got.sources] == ["the title above it, Sheet1!A1", "the grid's corner, Sheet1!F2",
                                                 "the title above it, Sheet1!A6"]
    assert [u.text for u in got.not_used] == ["A", "HeLa", "D", "U2OS"]


def test_a_title_over_a_grid_may_be_the_plates_and_the_answer_names_the_variable(tmp_path):
    path = workbook(tmp_path / "map.xlsx", Treatment=lambda ws: grid(ws, 1, "Killing assay, plate 1", {"A": ["DMSO", "X"]}))
    got = read(path)
    assert list(values(got)) == ["Killing assay, plate 1"] and got.notes[0] == (
        "What Treatment!A2:C3 shows is called 'Killing assay, plate 1' here, after the title above it, Treatment!A1. That can be a "
        "title for the whole plate, and the sheet is named 'Treatment'. Ask the person what to call it, and give the answer in "
        "rename.")
    named = read(path, rename=[("killing assay, plate 1", " Treatment ")])
    assert values(named) == {"Treatment": {"DMSO": "A01", "X": "A02"}} and named.sources[0].variable == "Treatment"
    assert not any("rename" in note for note in named.notes)
    more = workbook(tmp_path / "more.xlsx", Clone=lambda ws: grid(ws, 1, None, {"A": ["a", "b"]}),
                    Treatment=lambda ws: grid(ws, 1, "Killing assay, plate 1", {"A": ["DMSO", "X"]}))
    assert any("rename" in note for note in read(more).notes)
    assert not any("rename" in note for note in read(more, leave_out=["Killing assay, plate 1"]).notes)
    # The sheet and the title agree, or the sheet's name says nothing: there is nothing to ask.
    for sheet in ("Dose", "Plate 1"):
        same = workbook(tmp_path / f"{sheet}.xlsx", **{sheet: lambda ws: grid(ws, 1, "Dose (nM)", {"A": [1, 2]})})
        assert not any("rename" in note for note in read(same).notes), sheet

    # Nor when the corner names the values, the sheet holds two grids, or the "sheet" is a text file's name.
    def corner(ws):
        grid(ws, 1, None, {"A": [1, 2]})
        put(ws, {"A2": "Dose"})                                 # the cell left of the column numbers

    def two(ws):
        grid(ws, 1, "Dose", {"A": [1, 2]})
        grid(ws, 6, "Clone", {"A": ["x", "y"]})

    for i, fill in enumerate((corner, two)):
        got = read(workbook(tmp_path / f"n{i}.xlsx", Treatment=fill))
        assert list(values(got))[0] == "Dose" and not any("rename" in note for note in got.notes), fill
    (tmp_path / "Treatment.csv").write_text("Killing assay,,\n,1,2\nA,DMSO,X\n")
    got = read(tmp_path / "Treatment.csv")
    assert list(values(got)) == ["Killing assay"] and not any("rename" in note for note in got.notes)


def test_a_new_name_is_for_a_variable_there_is_and_no_other_has_it(tmp_path):
    path = workbook(tmp_path / "map.xlsx", Dose=lambda ws: grid(ws, 1, None, {"A": [1, 2]}),
                    Drug=lambda ws: grid(ws, 1, None, {"A": ["x", "y"]}))
    assert list(values(read(path, rename=[("Dose", "Drug"), ("Drug", "Dose")]))) == ["Drug", "Dose"], "swapped"
    for rename, says in (([("Clone", "x")], "no variable 'Clone' to rename"), ([("Dose", " ")], "needs a name"),
                         ([("Dose", "drug")], "Two variables would be called 'drug'")):
        with pytest.raises(PlateMapError, match=says):
            read(path, rename=rename)


def test_a_grid_nobody_named_is_said_to_be_nameless(tmp_path):
    def fill(ws):
        grid(ws, 1, None, {"A": ["x", "y"], "B": ["y", "y"]})
        grid(ws, 5, None, {"A": [1, 2], "B": [2, 2]})
        put(ws, {"A5": "Plate", "C5": "7 May"})                 # two texts above it: neither is plainly the title

    got = read(workbook(tmp_path / "map.xlsx", Plate_1=fill))
    assert list(values(got)) == ["Variable", "Variable 2"]
    assert got.notes[:2] == (
        "What Plate 1!A2:C4 shows is not named in the file, so it is called 'Variable' here. Ask the person what it is.",
        "What Plate 1!A6:C8 shows is not named in the file, so it is called 'Variable 2' here. Ask the person what it is.")
    assert not any("Variable 2" in note for note in read(tmp_path / "map.xlsx", rename=[("Variable 2", "Dose")]).notes)
    # A sheet with two grids names neither.
    two = workbook(tmp_path / "two.xlsx", Dose=lambda ws: (grid(ws, 1, None, {"A": [1, 2]}), grid(ws, 5, None, {"A": [3, 4]})))
    assert list(values(read(two))) == ["Variable", "Variable 2"]


def test_a_longer_grid_below_a_shorter_one_is_a_grid_of_its_own(tmp_path):
    got = read(workbook(tmp_path / "map.xlsx", Sheet1=lambda ws: (
        grid(ws, 1, "Dose", {"A": [1, 2]}), grid(ws, 5, "Drug", {"A": ["x", "y"], "B": ["y", "y"]}, columns=[3, 4]))))
    assert values(got) == {"Dose": {"1": "A01", "2": "A02"}, "Drug": {"x": "A03", "y": "A04 B03 B04"}}


def test_a_plate_drawn_as_two_grids_with_the_same_numbers_is_one(tmp_path):
    got = read(workbook(tmp_path / "map.xlsx", Dose=lambda ws: (
        grid(ws, 1, "Dose", {"A": [1, 2], "B": [2, 1]}), grid(ws, 6, "Dose", {"C": [3, 1]}))))
    assert values(got) == {"Dose": {"1": "A01 B02 C02", "2": "A02 B01", "3": "C01"}}


def named(tmp_path, *lines, name="Plate 1") -> str:
    """The variable's name for *lines* over a grid whose own two lines are the last."""
    def fill(ws):
        for line in lines:
            ws.append(line)

    return ", ".join(values(read(workbook(tmp_path / "map.xlsx", **{name: fill}))))


def test_where_a_grids_name_is_looked_for(tmp_path):
    header, row = [None, 1, 2], ["A", "x", "y"]
    assert named(tmp_path, ["Drug"], ["Row/Col", 1, 2], row) == "Drug"
    assert named(tmp_path, ["Drug"], [], header, row) == "Drug"
    assert named(tmp_path, ["Drug"], [], [], header, row) == "Variable"
    assert named(tmp_path, ["Plate 2"], header, row, name="Clone") == "Clone"
    assert named(tmp_path, header, row, name="Clone") == "Clone"
    assert named(tmp_path, header, row) == "Variable"
    # The nearest line with anything in it decides, and this one says two things.
    assert named(tmp_path, ["JD"], ["Plate", "7 May"], header, row) == "Variable"
    # The last line of the grid above, all one value, is not the title of a grid that stands one column in.
    assert named(tmp_path, ["Drug"], [None, 1, 2, 3], ["A", "x", "x", "x"], [None, None, 1, 2], [None, "B", 5, 6]) == \
        "Drug, Variable"
    path = text(tmp_path, ",1,2\nA,x,y\n", "dose.csv")
    assert list(values(read(path))) == ["Variable"], "a text file's name is not a sheet's"


def test_a_larger_plate_is_refused_not_read_as_its_corner(tmp_path):
    big = workbook(tmp_path / "384.xlsx",
                   Dose=lambda ws: grid(ws, 1, "Dose", {r: list(range(24)) for r in "ABCDEFGHIJKLMNOP"}))
    assert "runs to P24, so it is a larger plate than 96 wells" in refusal(big)
    wide = workbook(tmp_path / "wide.xlsx", Dose=lambda ws: grid(ws, 1, "Dose", {"A": list(range(13))}))
    assert "runs to A13" in refusal(wide)


@pytest.mark.parametrize("letters", [["A", "A", "B"], ["A", None, "B"], ["A", "A"]])
def test_a_grid_with_several_lines_per_row_is_refused(tmp_path, letters):
    def fill(ws):
        grid(ws, 1, "Dose", {"A": [1, 2]})
        put(ws, {f"A{3 + i}": letter for i, letter in enumerate(letters)})
        put(ws, {"B4": 5, "C4": 6, "B5": 6})

    # Between A and B, 5 and 6 could pass for the column numbers of another grid.
    says = refusal(workbook(tmp_path / "map.xlsx", Dose=fill))
    assert "is followed by another line for row" in says and "one line per plate row" in says


def test_two_values_for_one_well_are_refused_naming_both(tmp_path):
    path = workbook(tmp_path / "map.xlsx", Plate_1=lambda ws: grid(ws, 1, "Dose", {"A": [1, 10], "B": [3, 4]}),
                    Plate_2=lambda ws: grid(ws, 1, "dose", {"A": [1, 30], "B": [3, 5]}))
    says = refusal(path)
    assert "two values of 'Dose' to one well: A02 is '10' (Plate 1!C3) and '30' (Plate 2!C3), B02 is" in says
    assert "A01" not in says and "name one sheet" in says
    assert values(read(path, "Plate 2")) == {"dose": {"1": "A01", "3": "B01", "5": "B02", "30": "A02"}}


# ── lists ────────────────────────────────────────────────────────────────────
def test_a_list_with_a_well_column_that_is_not_the_first(tmp_path):
    path = workbook(tmp_path / "map.xlsx", Sheet1={
        "A1": "Plate map of 3 May", "A3": "Compound", "B3": "Well", "C3": "Dose [µM]", "E3": "Notes",
        "A4": "Taxol", "B4": "B1", "C4": 10, "D4": 7,
        "A5": "DMSO", "B5": "A1, a02",
        "A6": "taxol", "B6": "B02", "C6": "10 uM",
        "A7": "Taxol", "B7": "A13", "C7": 1,
        "A8": "Taxol", "C8": 2,
        "A9": "TAXOL", "B9": "C1-C2", "C9": "n/a"})
    got = read(path)
    assert got.layout == "list"
    assert [v.label for v in got.variables.variables[0].values] == ["Taxol", "DMSO"], "first spelling, first come"
    assert values(got) == {"Compound": {"Taxol": "B01 B02 C01 C02", "DMSO": "A01 A02"}, "Dose": {"10 µM": "B01 B02"}}
    assert groups(got) == {"Taxol · 10 µM": "B01 B02", "Taxol (C01/C02)": "C01 C02", "DMSO (A01/A02)": "A01 A02"}
    assert got.likely_controls == (("DMSO (A01/A02)", "its Compound is 'DMSO'"),)
    assert len(got.not_used) == 6, "a cell that covers two wells is reported once"
    assert {(u.where, u.reason.split(",")[0]) for u in got.not_used} == {
        ("Sheet1!A7", "'A13' is not a well of a 96-well plate (A1 to H12)"), ("Sheet1!A8", "this line names no well"),
        ("Sheet1!A1", "has no heading above it"), ("Sheet1!D4", "has no heading above it"),
        ("Sheet1!C9", "was read as not stated"), ("Sheet1!E3", "heads a column with nothing in it")}
    assert next(u.text for u in got.not_used if u.where == "Sheet1!A7") == "Taxol; A13; 1"


def test_separate_row_and_column_columns(tmp_path):
    path = text(tmp_path, "Plate Row;Drug;Col\nB;X;3\nA;Y;12\n;Z;4\n")
    got = read(path)
    assert values(got) == {"Drug": {"X": "B03", "Y": "A12"}}
    assert got.not_used == (Unused("B4", "Z; 4", "this line names no well, so the line was not used"),)
    # Beside a well column they only repeat it.
    assert values(read(text(tmp_path, "Well,Row,Column,Drug\nB3,B,3,X\nA12,A,12,Y\n"))) == {"Drug": {"X": "B03", "Y": "A12"}}


def test_the_column_headed_well_wins_over_values_that_look_like_wells(tmp_path):
    rows = "Source,Well,Drug\nH1,A1,X\nH2,B1,Y\n"
    assert values(read(text(tmp_path, rows))) == {"Source": {"H1": "A01", "H2": "B01"}, "Drug": {"X": "A01", "Y": "B01"}}
    assert "more than one column of wells (A, B)" in refusal(text(tmp_path, rows.replace("Well", "Target")))
    # One value in three that looks like a well does not make a column of wells.
    lot = read(text(tmp_path, "Spot,Lot\nA2,C3\nB1,new\nB2,old\n"))
    assert values(lot) == {"Lot": {"C3": "A02", "new": "B01", "old": "B02"}}
    # The headings are the line that says Well, not the line above the first well that can be read.
    assert values(read(text(tmp_path, "Well,Drug\nA13,Z\nA1,X\n"))) == {"Drug": {"X": "A01"}}
    assert values(read(text(tmp_path, "Spot,Drug\nA2,X\nB1,Y\n"))) == {"Drug": {"X": "A02", "Y": "B01"}}


def test_a_list_whose_values_look_like_a_grid_is_still_a_list(tmp_path):
    got = read(text(tmp_path, "Drug,Low,High,Well\nZ,1,2,B2\nA,3,4,B3\nB,5,6,A1\n"))
    assert got.layout == "list" and values(got)["Drug"] == {"Z": "B02", "A": "B03", "B": "A01"}
    # Without a column that says Well, too.
    got = read(text(tmp_path, "Spot,Drug,Dose\nB2,Z,1\nB3,A,10\n"))
    assert got.layout == "list" and values(got)["Drug"] == {"Z": "B02", "A": "B03"}
    got = read(text(tmp_path, "Row,Column,Dose\nA,1,2\nB,1,3\n"))
    assert got.layout == "list" and values(got) == {"Dose": {"2": "A01", "3": "B01"}}


def test_a_list_without_headings_is_said_to_be_nameless(tmp_path):
    got = read(text(tmp_path, "B1\tTaxol\t5\nA1\tDMSO\t0\n", "map.txt"))
    assert values(got) == {"Variable": {"Taxol": "B01", "DMSO": "A01"}, "Variable 2": {"0": "A01", "5": "B01"}}
    assert "What B1:B2 shows is not named" in got.notes[0]


def test_one_well_written_two_ways_is_one_well(tmp_path):
    same = text(tmp_path, "Well,Dose (uM)\nA1,10\nA01,10 µM\nB1,5\n")
    assert values(read(same)) == {"Dose": {"5 µM": "B01", "10 µM": "A01"}}
    says = refusal(text(tmp_path, "Well,Dose\nA1,10\nB1,5\nA01,5\n"))
    assert "A01 is '10' (B2) and '5' (B4)" in says and "B01" not in says


# ── numbers, units and commas ────────────────────────────────────────────────
def doses(tmp_path, *cells, heading="Dose", **options):
    lines = [f"{heading}\tWell"] + [f"{cell}\tA{i}" for i, cell in enumerate(cells, 1)]
    return read(text(tmp_path, "\n".join(lines), "map.tsv"), **options)


def test_a_dose_series_with_a_vehicle_stays_a_number(tmp_path):
    got = doses(tmp_path, "10 uM", "0 nM", "0.5", "DMSO", "10")
    dose, = got.variables.variables
    assert (dose.kind, dose.unit) == ("number", "µM")
    assert [(v.label, v.number) for v in dose.values] == [("DMSO", None), ("0", 0), ("0.5", 0.5), ("10", 10)]
    # The unit belongs to an amount, never to the vehicle.
    assert list(groups(got)) == ["DMSO", "0 µM", "0.5 µM", "10 µM"]
    assert got.notes == ("In 'Dose', 0.5, 10 had no unit and was read as µM, like the values that have one.",)
    assert [c[0] for c in got.likely_controls] == ["DMSO", "0 µM"]


@pytest.mark.parametrize("heading, cells, labels", [
    ("Dose", ["100 nM", "1 µM", "0"], ["100 nM", "1 µM", "0"]),
    ("Dose (nM)", ["100", "1 uM", "50"], ["100 nM", "1 µM", "50 nM"]),
])
def test_mixed_units_are_never_one_scale(tmp_path, heading, cells, labels):
    got = doses(tmp_path, *cells, heading=heading)
    dose, = got.variables.variables
    assert (dose.kind, dose.unit, [(v.label, v.number) for v in dose.values]) == ("text", "", [(x, None) for x in labels])
    assert "more than one unit (nM, µM), so it was read as text and has no number scale" in got.notes[0]


def test_a_zero_keeps_the_unit_it_has_when_nothing_else_has_one(tmp_path):
    assert list(groups(doses(tmp_path, "0 uM", "DMSO"))) == ["DMSO", "0 µM"]


def test_a_heading_whose_unit_the_values_contradict_is_said(tmp_path):
    got = doses(tmp_path, "10 µM", "5 µM", heading="Dose (nM)")
    assert list(groups(got)) == ["5 µM", "10 µM"]
    assert got.notes[0] == "The heading of 'Dose' says nM and its values say µM, which was used."


@pytest.mark.parametrize("cells", [("10", "HeLa", "10"), ("10", "0.1% DMSO", "10")])
def test_amounts_among_names_are_text(tmp_path, cells):
    dose, = (got := doses(tmp_path, *cells)).variables.variables
    assert dose.kind == "text" and [v.number for v in dose.values] == [None, None]
    assert f"holds both amounts and names ({cells[1]})" in got.notes[0]


def test_names_that_start_with_a_number_are_names(tmp_path):
    got = doses(tmp_path, "293T", "3T3", "1,000 beads", heading="Line")
    assert got.variables.variables[0].kind == "text" and got.notes[:-1] == ()


def test_a_comma_that_could_be_either_is_asked_about(tmp_path):
    with pytest.raises(PlateMapError, match=r"In 'Dose', '1,000' \(A2\) could be a number of thousands or a decimal") as caught:
        doses(tmp_path, "1,000", "500", "12.5")
    assert "give decimal_mark" in str(caught.value)
    numbers = {mark: [v.number for v in doses(tmp_path, "1,000", "500", "12.5", decimal_mark=mark).variables.variables[0].values]
               for mark in ".,"}
    assert numbers == {".": [12.5, 500, 1000], ",": [1, 12.5, 500]}
    # Among names it is a name, and nothing is asked.
    assert values(doses(tmp_path, "1,000", "HeLa")) == {"Dose": {"1,000": "A01", "HeLa": "A02"}}


def test_a_decimal_comma_makes_the_points_beside_it_doubtful(tmp_path):
    got = doses(tmp_path, "0,5", "12,5", "3")
    assert [v.number for v in got.variables.variables[0].values] == [0.5, 3, 12.5]
    assert got.notes[0] == "In 'Dose', a comma was read as the decimal mark: 0,5, 12,5."
    with pytest.raises(PlateMapError, match=r"'1\.500' \(A3\) could be"):
        doses(tmp_path, "0,5", "1.500", "2.5")
    assert [v.number for v in doses(tmp_path, "1.500", "2.5").variables.variables[0].values] == [1.5, 2.5]


# ── what Excel does to a map ─────────────────────────────────────────────────
def test_merged_cells_hold_their_value_for_every_well_they_cover(tmp_path):
    def fill(ws):
        grid(ws, 1, "Drug", {"A": ["X", None, "Y"], "B": ["Y", None, "X"]})
        for area in ("A1:D1", "B3:C3", "B4:B4"):
            ws.merge_cells(area)

    got = read(workbook(tmp_path / "map.xlsx", Sheet1=fill))
    assert values(got) == {"Drug": {"X": "A01 A02 B03", "Y": "A03 B01"}}            # B02 is empty, not merged
    assert got.notes == ("The merged cell B3:C3 ('X') was read as the value of each well it covers: A01, A02.",)
    assert got.not_used == ()

    listed = workbook(tmp_path / "list.xlsx", Sheet1=lambda ws: put(
        ws, {"A1": "Well", "B1": "Drug", "A2": "A2", "A3": "B1", "A4": "A1", "B2": "X", "B4": "Y", "D1": "made by JD", "H4": "x"},
        merge=["B2:B3", "D1:F1", "H8:I9"]))
    got = read(listed)
    assert values(got) == {"Drug": {"X": "A02 B01", "Y": "A01"}}
    assert [u.where for u in got.not_used] == ["Sheet1!D1", "Sheet1!H4"], "a merged cell is reported once"


def test_a_formula_gives_its_stored_value_and_says_when_there_is_none(tmp_path):
    path = calculated(workbook(tmp_path / "map.xlsx", Dose=lambda ws: grid(
        ws, 1, "Dose", {"A": ["=5*2", 10, 5], "B": ["=5*3", 5, None]})), {"5*2": "10"})
    got = read(path)
    assert values(got) == {"Dose": {"5": "A03 B02", "10": "A01 A02"}}
    assert got.wells == ("A01", "A02", "A03", "B01", "B02")
    assert list(got.unreadable) == ["B01"] and "whose result is not stored in the file" in got.unreadable["B01"]
    assert [(u.where, u.text) for u in got.not_used] == [("Dose!B4", "=5*3")]


def test_dates_and_errors_are_no_values_and_keep_their_wells_out_of_the_groups(tmp_path):
    def fill(ws):
        grid(ws, 1, "Dose", {"A": [10, datetime.datetime(2024, 10, 1), "#N/A"], "B": [10, datetime.time(1, 10), 5]})
        ws["E3"], ws["E3"].data_type = "#FIELD!", "e"           # newer than the list of errors a text file is read by
        ws["E2"] = 4
        grid(ws, 6, "Line", {"A": ["HeLa"] * 3, "B": ["HeLa"] * 3})

    got = read(workbook(tmp_path / "map.xlsx", Sheet1=fill))
    # The three would otherwise be pooled as one group of HeLa that were given no dose.
    assert groups(got) == {"5 · HeLa": "B03", "10 · HeLa": "A01 B01"}
    assert set(got.unreadable) == {"A02", "A03", "A04", "B02"} and set(got.wells) >= set(got.unreadable)
    assert got.not_used == (Unused("Sheet1!C3", "2024-10-01", DATE_REASON), Unused("Sheet1!D3", "#N/A", ERROR_REASON),
                            Unused("Sheet1!E3", "#FIELD!", ERROR_REASON),
                            Unused("Sheet1!C4", "01:10:00", DATE_REASON))


def test_a_number_is_read_as_its_format_shows_it(tmp_path):
    path = workbook(tmp_path / "map.xlsx", Dose=lambda ws: put(
        ws, {"A1": "Well", "B1": "Serum", "C1": "Dose", "D1": "Solvent", "E1": "Fixed", "A2": "B1", "B2": 0.01125, "C2": 1.125,
             "D2": 5, "E2": True, "A3": "A1", "B3": 0.025, "C3": 10, "D3": 7, "E3": False},
        formats={"D2": '0"% v/v"', "D3": '0"% v/v"', "B2": "0%", "B3": "0.0%", "C2": '0.0" µM"', "C3": '0.0" µM"'}))
    assert values(read(path, decimal_mark=",")) == {"Serum": {"1.125 %": "B01", "2.5 %": "A01"},
                                                    "Dose": {"1.125 µM": "B01", "10 µM": "A01"},
                                                    "Solvent": {"5 % v/v": "B01", "7 % v/v": "A01"},
                                                    "Fixed": {"TRUE": "B01", "FALSE": "A01"}}


def test_hidden_sheets_and_sheets_without_a_map_are_named(tmp_path):
    def hidden(ws):
        grid(ws, 1, "Dose", {"A": [1, 2]})
        ws.sheet_state = "hidden"

    path = workbook(tmp_path / "map.xlsx", Drug=lambda ws: grid(ws, 1, None, {"A": ["X", "Y"]}), Old=hidden,
                    Protocol={"A1": "Fix for 10 min"}, Sheet4={})
    got = read(path)
    assert list(values(got)) == ["Drug"]
    assert [(u.where, u.reason) for u in got.not_used] == [
        ("Old", "is hidden; name it as the sheet to read it"), ("Protocol", "holds no plate grid and no list of wells"),
        ("Sheet4", "is empty")]
    assert list(values(read(path, "Old"))) == ["Dose"]
    with pytest.raises(PlateMapError) as caught:
        read(path, "Missing")
    assert caught.value.available == ["Drug", "Old", "Protocol", "Sheet4"]
    says = refusal(path, "Protocol")
    assert says.startswith("No plate map was found: 'Protocol' holds no plate grid and no list of wells. A map is a grid")


def test_a_format_on_the_sheets_last_cell_does_not_make_it_endless(tmp_path):
    def fill(ws):
        grid(ws, 1, "Drug", {"A": ["X", "Y"]})
        ws["XFD1048576"].number_format = "0.00"
        ws.merge_cells("A1:XFD1")
        ws["A9"] = "spare"
        ws.merge_cells("A9:A9000")

    path = workbook(tmp_path / "map.xlsx", Sheet1=fill)
    assert len(read_file(path).sheets[0].cells) < 20
    assert values(read(path)) == {"Drug": {"X": "A01", "Y": "A02"}}


# ── the file itself ──────────────────────────────────────────────────────────
@pytest.mark.parametrize("delimiter, encoding, kind", [
    ("\t", "utf-16", "tab-delimited text (UTF-16)"), (",", "utf-8-sig", "comma-delimited text (UTF-8)"),
    (";", "cp1252", "semicolon-delimited text (Windows-1252)"), ("\t", "utf-8", "tab-delimited text (UTF-8)")])
def test_text_is_read_whatever_its_name_delimiter_and_encoding(tmp_path, delimiter, encoding, kind):
    rows = ["Well|Dose|Line", "B1|10 µM|HeLa, p5", "A1|5 µM|U2OS; p5"]
    path = text(tmp_path, "\r\n".join('"' + r.replace("|", f'"{delimiter}"') + '"' for r in rows), "map.xlsx", encoding)
    assert read_file(path).kind == kind
    assert values(read(path)) == {"Dose": {"5 µM": "A01", "10 µM": "B01"}, "Line": {"HeLa, p5": "B01", "U2OS; p5": "A01"}}


def test_the_delimiter_is_the_one_that_cuts_every_line_alike(tmp_path):
    assert values(read(text(tmp_path, "Well;Dose\nA1;0,5\nA2;1\n"))) == {"Dose": {"0.5": "A01", "1": "A02"}}
    assert values(read(text(tmp_path, "Well,Drug\nA1;A2,X\nB1,Y\n"))) == {"Drug": {"X": "A01 A02", "Y": "B01"}}


@pytest.mark.parametrize("content", ["Well,Dose\nA1,0,5\nA2,1\n", "A1,0,5\nA2,1,5\n", "Dose,1,2\nA,0,5,1,5\n"])
def test_a_decimal_comma_cut_by_a_comma_delimiter_is_refused(tmp_path, content):
    assert "If a comma is the decimal mark" in refusal(text(tmp_path, content))


def test_two_numbers_under_their_own_headings_are_two_values(tmp_path):
    assert list(values(read(text(tmp_path, "Batch,1,2\nWell,Dose,Hour\nA1,0,5\nA2,1,5\n")))) == ["Dose", "Hour"]


def test_what_is_no_plate_map_file_says_what_to_do(tmp_path, monkeypatch):
    def binary(data, name="map.xlsx"):
        (tmp_path / name).write_bytes(data)
        return tmp_path / name

    assert "old Excel workbook (.xls) or one with a password" in refusal(binary(b"\xd0\xcf\x11\xe0\xa1\xb1"))
    assert "could not be read as an Excel workbook (BadZipFile" in refusal(binary(b"PK\x03\x04 torn"))
    assert "neither an Excel workbook nor a text file" in refusal(binary(b"%PDF-1.7\0\0\xff"))
    assert "is not a file" in refusal(tmp_path)
    assert "has no sheets" in refusal(text(tmp_path, "Well,Dose\nA1,1\n"), "Sheet1")
    assert "gives no well a value: B2 ('#N/A') is an Excel error" in refusal(text(tmp_path, "Well,Dose\nA1,#N/A\n"))
    assert "could not be read as delimited text" in refusal(text(tmp_path, "Well,Dose\nA1," + "x" * 200_000))
    monkeypatch.setattr(plate_map_file, "MAX_BYTES", 10)
    assert "too large for a plate map" in refusal(text(tmp_path, "Well,Dose\nA1,1\n"))

    def locked(_self):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(plate_map_file, "MAX_BYTES", 10_000)
    monkeypatch.setattr(plate_map_file.Path, "read_bytes", locked)
    assert "could not be read (Permission denied). If it is open in another program" in refusal(tmp_path / "map.csv")


def test_without_openpyxl_excel_is_refused_and_text_still_read(tmp_path, monkeypatch):
    path = workbook(tmp_path / "map.xlsx", Drug=lambda ws: grid(ws, 1, None, {"A": ["X", "Y"]}))
    monkeypatch.setitem(sys.modules, "openpyxl", None)
    assert "openpyxl package is not installed" in refusal(path)
    assert values(read(text(tmp_path, "Well,Drug\nA1,X\n"))) == {"Drug": {"X": "A01"}}


def test_openpyxl_and_qt_are_not_loaded_until_they_are_needed():
    ran = subprocess.run([sys.executable, "-c", "import sys, review.data.plate_map_file, review.features.agent.plate_map\n"
                          "print([m for m in ('openpyxl', 'PySide6') if m in sys.modules])"],
                         cwd=REPO_ROOT, capture_output=True, text=True, timeout=60, check=True)
    assert ran.stdout.strip() == "[]"


# ── groups ───────────────────────────────────────────────────────────────────
def test_a_variable_that_labels_wells_can_be_left_out(tmp_path):
    path = text(tmp_path, "Well,Drug,Replicate\nB1,X,1\nA1,X,2\nA2,Y,1\n")
    got = read(path)
    assert [g.wells for g in got.groups] == [("B01",), ("A01",), ("A02",)]
    assert "No two wells hold the same values" in got.notes[-1]
    left = read(path, leave_out=["replicate"])
    assert groups(left) == {"X": "A01 B01", "Y": "A02"} and left.notes == ()
    assert left.not_used == (Unused("Replicate", "", "was left out as asked"),)
    assert [s.variable for s in left.sources] == ["Drug"]
    with pytest.raises(PlateMapError, match="no variable 'Dose' to leave out") as caught:
        read(path, leave_out=["Dose"])
    assert caught.value.available == ["Drug", "Replicate"]


def test_one_well_is_not_told_that_no_two_agree(tmp_path):
    assert read(text(tmp_path, "Well,Drug\nA1,X\n")).notes == ()


def test_a_value_every_well_has_suggests_no_control(tmp_path):
    got = read(text(tmp_path, "Well,Solvent,Drug\nA1,DMSO,X\nA2,DMSO,0\nA3,DMSO,none\n"))
    assert got.likely_controls == (("DMSO · 0", "its Drug is '0'"), ("DMSO · none", "its Drug is 'none'"))


def test_a_variable_with_no_value_at_all_is_not_made(tmp_path):
    got = read(text(tmp_path, "Well,Drug,Dose\nA1,X,-\nA2,X,-\n"))
    assert list(values(got)) == ["Drug"] and groups(got) == {"X": "A01 A02"}
    assert got.unreadable == {} and got.not_used[-1] == Unused("Dose", "", "gives no well a value")
