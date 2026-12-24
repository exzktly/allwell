"""The check's pictures: contact sheets of numbered panels, and what each panel is in a file of its own.

A reader judges where the central square is without knowing what the run took for it, so a panel has a number and no other word,
the order says nothing, and the answers are not on the sheets (ruling R27). Each sheet is painted anew from pixels alone, so
no file it was made of has left anything in it.
"""

from __future__ import annotations

import base64
import hashlib
import io
import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from util.json_write import write_json_atomic

ANSWERS = "fiducial_answers.json"
#: Nanowells across a panel: the square lies within about three of the middle, and at this size its corners are seen.
ACROSS = 7.0
_ACROSS_SHEET, _DOWN_SHEET, _PANEL, _HEAD, _GAP = 3, 2, 488, 30, 6
_MOST_SHEETS = 8
#: How many panels each kind of timepoint may take, the first ones first; what is left goes to the ones the app calls good.
_SHARES = (("an anchor was set by hand", 18), ("sources_disagree", 12), ("needs a look", 9))
_FONT = Path(__file__).resolve().parents[2] / "assets" / "fonts"


def _spread(rows: list[dict], most: int) -> list[dict]:
    """At most *most* of *rows*, from the whole length of the list."""
    if len(rows) <= most:
        return rows
    return [rows[int(i * len(rows) / most)] for i in range(most)]


def sample(quality: dict) -> list[dict]:
    """The timepoints to show, in an order that says nothing of why each was taken."""
    offered = ([a for a in quality["anchors"] if a["set_by"] == "person" and a.get("class")], quality["sources_disagree"],
               quality["needs_a_look"])
    taken: dict[tuple, dict] = {}
    most = _MOST_SHEETS * _ACROSS_SHEET * _DOWN_SHEET
    for rows, (why, share) in zip((*offered, quality["good"]), (*_SHARES, ("the app calls it good", most))):
        new = [r for r in rows if r["timepoint_h"] is not None and (r["well"], r["timepoint_h"]) not in taken]
        for row in _spread(new, min(share, most - len(taken))):
            taken[row["well"], row["timepoint_h"]] = {**row, "shown_because": why}
    return sorted(taken.values(), key=lambda r: hashlib.sha256(f"{r['well']} {r['timepoint_h']}".encode()).hexdigest())


def squares(folder: Path, panels: list[tuple[dict, dict]], places: list[dict], scrub) -> int:
    """Write the sheets of *panels* ``[(timepoint, what nanowell_anchor_view answered)]`` and their answers; how many sheets."""
    answers, images = [], []
    for n, ((one, told), at) in enumerate(zip(panels, places), 1):
        shows = told["drawn"]["shows"]
        width, height = shows["right_um"] - shows["left_um"], shows["bottom_um"] - shows["top_um"]

        def on_panel(point):
            """From the panel's left and top edge, as shares of its width and height."""
            return None if point is None else [round((point[0] - shows["left_um"]) / width, 3), round((point[1] - shows["top_um"]) / height, 3)]

        images.append((str(n), base64.b64decode(told["png"])))
        answers.append({"panel": n, "file": _name("squares", (n - 1) // (_ACROSS_SHEET * _DOWN_SHEET) + 1), **{
            k: one.get(k) for k in ("well", "timepoint_h", "class", "shown_because", "square_score", "next_best_score",
                                    "runs_square_off_by")},
            "set_by_hand_at": on_panel(at["by_hand"]), "runs_square_at": on_panel(at["runs_square"]),
            "address_0_0_at": on_panel(at["origin"])})
    write_json_atomic(folder / ANSWERS, scrub({
        "about": "What each numbered panel is. The places are shares of the panel's width and height, from its left and top edge. "
                 "Judge the pictures first, and open this afterwards.",
        "nanowells_across_a_panel": ACROSS, "answers": answers}))
    return _sheets(folder, "squares", images)


def plots(folder: Path, drawn: dict[str, bytes]) -> None:
    _sheets(folder, "plots", list(drawn.items()))


def _name(stem: str, sheet: int) -> str:
    return f"{stem}_{sheet}.png"


def _sheets(folder: Path, stem: str, images: list[tuple[str, bytes]]) -> int:
    each = _ACROSS_SHEET * _DOWN_SHEET
    for sheet in range(math.ceil(len(images) / each)):
        held = images[sheet * each:(sheet + 1) * each]
        columns, rows = min(len(held), _ACROSS_SHEET), math.ceil(len(held) / _ACROSS_SHEET)
        page = Image.new("RGB", (columns * (_PANEL + _GAP) - _GAP, rows * (_PANEL + _HEAD)), "white")
        pen, font = ImageDraw.Draw(page), _font()
        for k, (title, png) in enumerate(held):
            x, y = (k % _ACROSS_SHEET) * (_PANEL + _GAP), (k // _ACROSS_SHEET) * (_PANEL + _HEAD)
            pen.text((x + 4, y + 3), title, fill="black", font=font)
            with Image.open(io.BytesIO(png)) as picture:
                seen = picture.convert("RGB")
            seen.thumbnail((_PANEL, _PANEL), Image.Resampling.LANCZOS)
            page.paste(seen, (x, y + _HEAD))
        page.save(folder / _name(stem, sheet + 1))
    return math.ceil(len(images) / each)


def _font():
    for path in sorted(_FONT.rglob("*Regular*.ttf")):
        return ImageFont.truetype(str(path), 22)
    return ImageFont.load_default()
