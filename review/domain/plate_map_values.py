"""What one cell of a plate map says: which wells it names, or what amount it states.

The rules :mod:`review.domain.plate_map` reads a map by, apart from where in the file a cell stands. What an amount *is*
stays with :func:`review.domain.sample_variables.parse_number`; what this adds is the part that function leaves to the
person typing: which units it knows, whether a comma is a decimal mark, and which text Excel put there itself.

Qt-free.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from review.domain.sample_variables import parse_number
from util.well_token import canonical_well_label, expand_well_range

# ── wells ────────────────────────────────────────────────────────────────────
_RANGE = re.compile(r"\s*([-–—:]|\bto\b)\s*", re.IGNORECASE)


def read_wells(text: str) -> tuple[list[str], str]:
    """``(the wells *text* names, "")``, or ``([], why it names none)``.

    One well, several (``A1, A2``), a stretch of a row or column (``A1-A3``) or a rectangle (``A1:B6``). A dash between two
    wells that share neither is refused unless both readings give the same wells: ``A5-B8`` is a block to one person and
    "A5 onwards to B8" to another.
    """
    wells: list[str] = []
    for part in re.split(r"[,;/\s]+", _RANGE.sub(lambda m: ":" if m[1] == ":" else "-", text.strip())):
        first, dash, last = part.partition("-")
        one = canonical_well_label(part)
        found = [one] if one else expand_well_range(part.replace("-", ":"))
        if not found:
            return [], f"{part!r} is not a well of a 96-well plate (A1 to H12), the only size All-Well reads"
        if dash and len({w[1:] for w in found}) > 1:
            along = expand_well_range("A01:H12")
            low, high = sorted((along.index(found[0]), along.index(found[-1])))
            if along[low:high + 1] != found:
                return [], (f"{part!r} could be a block or every well from the first to the last; write {first}:{last} for "
                            "the block, or list the wells")
        wells += [w for w in found if w not in wells]
    return wells, ""


# ── text that is not a value ─────────────────────────────────────────────────
#: As Excel writes them. Whole words only, or the names Marker-1 and Decoy-2 would be dates.
_MONTH = "(?:jan|feb|mar|apr|may|jun|jul|aug|sept?|oct|nov|dec)"
_DATE = re.compile(rf"[0-9]{{1,2}}-{_MONTH}(?:-[0-9]{{2,4}})?|{_MONTH}-[0-9]{{1,4}}|[0-9]{{4}}-[0-9]{{2}}-[0-9]{{2}}(?:[ T].*)?"
                   r"|[0-9]{1,2}([/.])[0-9]{1,2}\1[0-9]{2,4}", re.IGNORECASE)
_ERRORS = {"#N/A", "#REF!", "#VALUE!", "#DIV/0!", "#NAME?", "#NUM!", "#NULL!", "#SPILL!", "#CALC!"}
_NOT_STATED = {"n/a", "na", "nan", "-", "–", "—"}

DATE_REASON = ("is a date. Excel turns some doses and names into dates (1-10, MARCH1), and what was typed cannot be "
               "recovered from it")
ERROR_REASON = "is an Excel error, not a value"
NOT_STATED_REASON = "was read as not stated"


def unusable(text: str) -> str:
    """Why *text* cannot be a value although the cell is not empty, or ``""``."""
    if text.upper() in _ERRORS:
        return ERROR_REASON
    return DATE_REASON if _DATE.fullmatch(text) else ""


def says_not_stated(text: str) -> bool:
    return text.casefold() in _NOT_STATED


# ── amounts ──────────────────────────────────────────────────────────────────
_CONCENTRATION = r"[mµnpf]?M|[kmµnp]?g/(?:[mµnd]?L|well)|(?:I?U)/(?:[mµ]?L|well)|%(?: ?\(?[vw]/[vw]\)?)?"
_UNIT = re.compile(rf"{_CONCENTRATION}|[kmµnp]?g|[mµn]?L|I?U|x|[kM]?Pa|h|min|s|d|cells(?:/well|/mL)?|MOI")
_SPELLED = {"hr": "h", "hrs": "h", "hour": "h", "hours": "h", "mins": "min", "minute": "min", "minutes": "min",
            "sec": "s", "secs": "s", "second": "s", "seconds": "s", "day": "d", "days": "d", "X": "x", "×": "x"}
_AMOUNT = re.compile(r"([+-]?(?:[0-9]+(?:[.,][0-9]+)*|[.,][0-9]+)(?:[eE][+-]?[0-9]+)?)\s*(.*)")
_THREES = r"[+-]?[1-9][0-9]{0,2}(?:%s[0-9]{3})+"


def read_unit(text: str) -> str | None:
    """*text* as one of the units a plate map is written in, spelled one way (``uM`` and ``μM`` as ``µM``), or ``None``."""
    text = _SPELLED.get(text.strip(), text.strip()).replace("μ", "µ")
    text = re.sub(r"^u(?=[MgLl])|(?<=/)u(?=[Ll])", "µ", text)
    text = re.sub(r"(?:^|(?<=[mµnd/]))l$", "L", text)
    return text if _UNIT.fullmatch(text) else None


def split_heading(text: str) -> tuple[str, str]:
    """``("Dose", "µM")`` for ``Dose (µM)``, ``Dose [uM]`` or ``Dose uM``; the unit is ``""`` where none is recognised.

    Without brackets only a concentration counts: ``Number of cells`` and ``Harvest day`` are names.
    """
    bracketed = re.fullmatch(r"(.*\S)\s*[(\[]([^()\[\]]+)[)\]]", text)
    if bracketed and read_unit(bracketed[2]):
        return bracketed[1], read_unit(bracketed[2])
    bare = re.fullmatch(r"(.*[^\s_,])[\s_,]+(\S+)", text)
    if bare and (unit := read_unit(bare[2])) and unit != "M" and re.fullmatch(_CONCENTRATION, unit):
        return bare[1], unit
    return text, ""


@dataclass(frozen=True)
class Amount:
    """A number and the unit written beside it. *number* is ``None`` where the comma or point could mean two things."""

    number: float | None
    unit: str
    decimal_comma: bool = False


def read_amount(text: str, decimal_mark: str | None = None, *, exact: bool = False) -> Amount | None:
    """*text* as an amount, or ``None`` when it is a name (``HeLa``, ``293T``, ``1:100``).

    ``1,000`` is a thousand to one person and one to another, so it has no number until *decimal_mark* says which. ``0,5``
    and ``1,000.5`` have one reading. *exact*: the text was written from a number, so a point is a decimal point.
    """
    match = _AMOUNT.fullmatch(text)
    unit = "" if match and not match[2] else match and read_unit(match[2])
    if unit is None or match is None:
        return None
    written, comma = match[1], False
    if not exact:
        marks = set(written) & {",", "."}
        last = max(written.rfind(","), written.rfind("."))
        if len(marks) == 2:
            mark = written[last]
        elif written.count(",") + written.count(".") > 1:
            mark = ""
        elif marks and re.fullmatch(_THREES % r"[.,]", written) and (decimal_mark or "," in marks):
            if decimal_mark is None:
                return Amount(None, unit)
            mark = decimal_mark if decimal_mark in marks else ""
        else:
            mark = "".join(marks)
        whole, _, rest = written.rpartition(mark) if mark else (written, "", "")
        if re.search("[.,]", whole) and not re.fullmatch(_THREES % "[.,]", whole):
            return None
        written = re.sub("[.,]", "", whole) + ("." + rest if mark else "")
        comma = mark == ","
    number = parse_number(written)
    # 1e999 is infinite, which no axis can hold.
    return None if number is None or number in (float("inf"), float("-inf")) else Amount(number, unit, comma)


def number_text(number: float) -> str:
    """*number* as a person would write it: ``10``, ``0.3``, and not the last bits of a binary fraction."""
    return format(number, ".15g")


# ── controls ─────────────────────────────────────────────────────────────────
_CONTROL = re.compile(r"(?<![a-z])(?:dmso|vehicle|veh|(?:si|sh|sg)?(?:control|controls|ctrl|ctl)|untreated|mock|unstimulated|scrambled?|ntc"
                      r"|no (?:treatment|drug|compound))(?![a-z])", re.IGNORECASE)


def names_a_control(label: str) -> bool:
    """Whether *label* is a word people write for the wells a treatment is compared with."""
    return bool(_CONTROL.search(label)) or label.casefold() == "none"


_BLANK = re.compile(r"(?<![a-z])(?:blanks?|no cells?|without cells|(?:media|medium|buffer|pbs)[ -](?:only|alone)|only (?:media|medium))(?![a-z])",
                    re.IGNORECASE)
#: Words that mean it only by themselves: an empty vector and a cell-free supernatant are given to cells.
_BLANK_ALONE = re.compile(r"(?:empty|cell[ -]free|media|medium|background)(?: (?:wells?|control))?", re.IGNORECASE)


def names_a_blank(label: str) -> bool:
    """Whether *label* is a word people write for a well that was given no cells."""
    return bool(_BLANK.search(label) or _BLANK_ALONE.fullmatch(label.strip()))


_CELL_COUNT = re.compile(r"cells?(?: (?:number|count|density)|(?: seeded)?(?: (?:per|/) ?well)?|/well)|seeding density", re.IGNORECASE)


def counts_cells(variable: str) -> bool:
    """Whether a variable of this name says how many cells a well was given."""
    return bool(_CELL_COUNT.fullmatch(variable.strip()))
