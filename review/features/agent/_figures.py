"""Keep a figure drawn for an agent, and find it again by the id its answer carried.

Any request that draws can hand its figure over: build a :class:`~review.features.agent.state.DrawnFigure`, call
:func:`keep`, and put the id in the answer as ``figure_id``. The id is made from the picture and what was read from it, so
the same figure drawn twice has one.
"""

from __future__ import annotations

import hashlib
import json

from agent.protocol import Refused, jsonable
from agent.settings import DATASET, REQUEST
from review.features.agent.state import MAX_FIGURES, DrawnFigure
from util.timepoint import hours_label


def keep(ctx, figure: DrawnFigure, drawn: dict) -> str:
    """Keep *figure*, whose answer is *drawn*, and return its id."""
    held = _of_this_load(ctx)
    text = json.dumps(jsonable(drawn), sort_keys=True).encode()
    figure_id = f"fig-{hashlib.sha256(figure.png + figure.tab.encode() + text).hexdigest()[:12]}"
    held.pop(figure_id, None)
    held[figure_id] = figure
    while len(held) > MAX_FIGURES:
        del held[next(iter(held))]
    return figure_id


def find(ctx, figure_id: str) -> DrawnFigure:
    held = _of_this_load(ctx)
    if figure_id not in held:
        raise Refused(f"There is no figure {figure_id!r} to save. The last {MAX_FIGURES} figures are kept while their "
                      f"dataset stays open; draw it again and save that one.", list(held))
    return held[figure_id]


def _of_this_load(ctx) -> dict[str, DrawnFigure]:
    state, dataset = ctx.state.agent, ctx.state.dataset
    load = (str(dataset.data_dir), dataset.load_generation)
    if state.drawn_from != load:
        state.drawn_from, state.figures = load, {}
    return state.figures


# ── what a figure shows, in words ──────────────────────────────────────────

#: Past this many a caption counts the groups; their names are in the figure and in the record.
_NAMED = 12


def _when(drawn: dict) -> str:
    """The timepoints as the app writes them: corrected, with its marker, where the dataset's hours are."""
    if corrected := drawn.get("time_correction"):
        return corrected["words_for_a_person"]
    return ", ".join(map(hours_label, drawn["timepoints_h"]))


def caption(drawn: dict) -> str:
    """The description saved with a plot, from the answer that was read off the figure: never from the request."""
    metric = drawn["metric"].replace("_", " ")
    what = f"{metric} of {drawn['channel']}"
    if drawn.get("channel_y"):
        what += f" (x) against {drawn['channel_y']} (y)"
    if drawn.get("variable"):
        unit = f" ({drawn['unit']})" if drawn.get("unit") else ""
        what += f" against {drawn['variable']}{unit}"
    said = [f"{drawn['kind']}: {what}", f"at {_when(drawn)}"]
    if drawn["groups"] is not None:
        named = [f"{g['name']} ({', '.join(g['wells'])})" for g in drawn["groups"]]
        said.append(f"groups {'; '.join(named)}" if len(named) <= _NAMED else f"{len(named)} groups")
    parts = [", ".join(said), _sentence(drawn["value_is"])]
    parts += drawn["cells_counted"]["in_words"]
    parts += [words for words in drawn.get("cells_counted_y", {}).get("in_words", []) if words not in parts]
    parts += drawn["cells_counted"]["other_exclusions"]
    if saved := _set_to(drawn, DATASET):
        parts.append(f"As the dataset has it saved: {saved}")
    if asked := _set_to(drawn, REQUEST):
        parts.append(f"Set for this figure: {asked}")
    return " ".join(p if p.endswith(".") else f"{p}." for p in parts)


def _set_to(drawn: dict, source: str) -> str:
    """The settings in force that came from *source*, in words."""
    asked = [f"{row['label']} {row.get('reads') or _in_words(row['value'])}" for row in drawn.get("settings_in_force", [])
                 if row["from"] == source and not row.get("changed_nothing")]
    more = f" and {len(asked) - _NAMED} more" if len(asked) > _NAMED else ""
    return f"{', '.join(asked[:_NAMED])}{more}"


def _in_words(value) -> str:
    if isinstance(value, bool):
        return "on" if value else "off"
    if isinstance(value, dict):
        return " and ".join(f"{_in_words(v)} (panel {panel})" for panel, v in value.items())
    return ", ".join(map(str, value)) if isinstance(value, list) else str(value)


def _sentence(value_is: str) -> str:
    return f"Shown: {value_is}"
