"""What one cell of a plate map means (``review/domain/plate_map_values.py``)."""

from __future__ import annotations

import pytest

from review.domain.plate_map_values import (
    DATE_REASON, ERROR_REASON, Amount, counts_cells, names_a_blank, names_a_control, number_text, read_amount, read_unit, read_wells, split_heading,
    unusable)


@pytest.mark.parametrize("text, wells", [
    ("b3", ["B03"]),
    ("A01, A2;C3", ["A01", "A02", "C03"]),
    ("A1 A1 B1", ["A01", "B01"]),
    ("A2-A4", ["A02", "A03", "A04"]),
    ("A2 – A3", ["A02", "A03"]),
    ("A2 to A3", ["A02", "A03"]),
    ("B5-D5", ["B05", "C05", "D05"]),
    ("A1:B2", ["A01", "A02", "B01", "B02"]),
    # Both readings of the dash give the same wells: two whole rows.
    ("G1-H12", [f"{r}{c:02d}" for r in "GH" for c in range(1, 13)]),
])
def test_wells_are_read_one_or_several_to_a_cell(text, wells):
    assert read_wells(text) == (wells, "")


@pytest.mark.parametrize("text, says", [
    ("A13", "'A13' is not a well of a 96-well plate"), ("I5", "'I5' is not a well"), ("A1, mock", "'mock' is not a well"),
    ("A1-A13", "is not a well"),
    ("A5-B8", "could be a block or every well from the first to the last; write A5:B8"),
])
def test_what_is_not_plainly_a_well_says_why(text, says):
    wells, why = read_wells(text)
    assert wells == [] and says in why


@pytest.mark.parametrize("text, unit", [
    ("uM", "µM"), ("μM", "µM"), ("µM", "µM"), ("nM", "nM"), ("ug/ml", "µg/mL"), ("ng/ul", "ng/µL"), ("hrs", "h"), ("X", "x"),
    ("%", "%"), ("% v/v", "% v/v"), ("cells/well", "cells/well"),
    # Case is the unit: these are not micro- and nanomolar.
    ("UM", None), ("nm", None), ("T", None), ("", None),
])
def test_a_unit_is_spelled_one_way_or_is_none(text, unit):
    assert read_unit(text) == unit


@pytest.mark.parametrize("text, name, unit", [
    ("Dose (µM)", "Dose", "µM"), ("Dose [ug/mL]", "Dose", "µg/mL"), ("Time (hours)", "Time", "h"), ("Taxol_conc_nM", "Taxol_conc", "nM"),
    ("Dose, uM", "Dose", "µM"), ("Dose (day 3)", "Dose (day 3)", ""), ("Number of cells", "Number of cells", ""),
    ("Sample M", "Sample M", ""), ("(µM)", "(µM)", ""), ("Cell line", "Cell line", ""),
])
def test_a_heading_gives_its_name_and_a_unit_it_really_has(text, name, unit):
    assert split_heading(text) == (name, unit)


@pytest.mark.parametrize("text, amount", [
    ("10", Amount(10, "")), ("10uM", Amount(10, "µM")), ("10 µM", Amount(10, "µM")), ("-.5", Amount(-0.5, "")),
    ("1e-3 M", Amount(0.001, "M")), ("24h", Amount(24, "h")),
    ("0,5 µM", Amount(0.5, "µM", True)), ("12,50", Amount(12.5, "", True)), ("0,500", Amount(0.5, "", True)),
    ("1,000", Amount(None, "")), ("1.000", Amount(1, "")),
    ("1,000.5", Amount(1000.5, "")), ("1.000,5", Amount(1000.5, "", True)), ("1,000,000", Amount(1e6, "")),
    ("HeLa", None), ("293T", None), ("1:100", None), ("1,2,3", None), ("10,00.5", None), ("1.2.3", None), ("1e999", None),
    ("1\u0661", None),
])
def test_an_amount_is_a_number_with_a_known_unit(text, amount):
    assert read_amount(text) == amount


@pytest.mark.parametrize("text, mark, number", [
    ("1,000", ".", 1000), ("1,000", ",", 1), ("1.000", ",", 1000), ("1.000", ".", 1), ("0.5", ",", 0.5), ("0,5", ".", 0.5),
])
def test_the_persons_decimal_mark_settles_what_could_be_either(text, mark, number):
    assert read_amount(text, mark).number == number


def test_a_point_that_groups_thousands_is_not_reported_as_a_decimal_comma():
    assert read_amount("1.000", ",") == Amount(1000, "") and read_amount("1,000", ",") == Amount(1, "", True)


def test_a_point_excel_stored_is_a_decimal_point_whatever_the_person_writes():
    assert read_amount("1.125", ",").number == 1125 and read_amount("1.125", ",", exact=True).number == 1.125


@pytest.mark.parametrize("text, reason", [
    ("10-Mar", DATE_REASON), ("Mar-10", DATE_REASON), ("2024-10-01", DATE_REASON), ("2024-10-01 00:00:00", DATE_REASON),
    ("1/10/2024", DATE_REASON), ("1.10.2024", DATE_REASON), ("#n/a", ERROR_REASON), ("#DIV/0!", ERROR_REASON),
    ("Marker-1", ""), ("Decoy-2", ""), ("1/10", ""), ("10", ""), ("HeLa", ""),
])
def test_what_excel_put_there_itself_is_no_value(text, reason):
    assert unusable(text) == reason


def test_words_for_a_control():
    for word in ("DMSO", "0.1% dmso", "Vehicle", "siControl", "neg ctrl", "Untreated", "no drug", "None", "scramble"):
        assert names_a_control(word), word
    for word in ("Taxol", "uncontrolled", "nonesuch", "vehement", "0"):
        assert not names_a_control(word), word
    assert not names_a_control("hammock")


def test_a_number_is_written_as_a_person_would():
    assert [number_text(x) for x in (10.0, 0.1 + 0.2, 7, 1e-6)] == ["10", "0.3", "7", "1e-06"]


def test_words_for_a_well_without_cells():
    for word in ("blank", "Blank 1", "DMSO blank", "no cells", "No cell", "media only", "Medium alone", "PBS only", "only media", "Empty",
                 "empty well", "cell-free", "background wells"):
        assert names_a_blank(word), word
    for word in ("empty vector", "cell-free supernatant", "conditioned media", "Blankenship", "low background", "DMSO", "0", "untreated"):
        assert not names_a_blank(word), word


def test_a_variable_that_counts_cells():
    for name in ("Cells", "cells/well", "Cells per well", "Cell count", "Cells seeded per well", "Seeding density"):
        assert counts_cells(name), name
    for name in ("Cell line", "Cell type", "Dose", "Stem cells"):
        assert not counts_cells(name), name
