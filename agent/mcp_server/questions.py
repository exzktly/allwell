"""What the person reads before they approve something, made from All-Well's own plan and not from what an agent says.

The lines of those questions, and the message a refusal gives the model. Nothing here speaks MCP, so this module can be
imported and tested in the app's own environment. What makes a form of the lines, and may refuse to, is in :mod:`agent.mcp_server.server`."""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from typing import Any

from agent.protocol import Refused


def explain(exc: Exception) -> str:
    """The message for the model, with what is available unless the message already lists it."""
    available = exc.available if isinstance(exc, Refused) else None
    if not available or "Available:" in str(exc):
        return str(exc)
    return f"{exc} Available: {', '.join(map(str, available))}."


def _size(n: int) -> str:
    for unit in ("bytes", "KB", "MB", "GB"):
        if n < 1000:
            break
        n /= 1000
    else:
        unit = "TB"
    return f"{n:.0f} {unit}" if n >= 10 or unit == "bytes" else f"{n:.1f} {unit}"


def _name(name: str) -> str:
    """*name* as a list on a form has it. A file's is quoted, so that what follows it is not read as part of it."""
    return _quote(name) if re.search(r"[/\\]|\.[A-Za-z_]\w*$|[^\w)]$", name) else name


def _quote(name: str) -> str:
    return '"' + name.replace('"', '\\"') + '"'


def _some(names: list[str], total: int | None = None) -> str:
    total = len(names) if total is None else total
    shown = [_name(name) for name in names[:24]]
    return ", ".join(shown) + (f" and {total - len(shown)} more" if total > len(shown) else "")


#: How many characters of a question Claude's chat shows (claude.com/docs/connectors/building/elicitation, *Limits*).
LONGEST_FORM = 4000


@dataclass(frozen=True)
class _Line:
    """A line of a form that can say less when the form would be too long. What a plain ``str`` says always stays.

    With *names*, those are what is lost: every one is named, wells as runs (``A01 to A12``) when that is needed. Should even
    that not fit, the line says how many it does not name. Without, the line is left out in its *turn*, and the form says how
    many of its *kind* were."""

    text: str
    kind: str = ""
    turn: int = 0
    names: tuple[str, ...] = ()
    #: How many there are, when All-Well's answer does not name them all, and where the others are.
    total: int = 0
    where: str = ""

    def words(self, *, runs: bool = False, most: int | None = None) -> str:
        if not self.names:
            return self.text
        names = list(self.names[:most])
        words = self.text + ", ".join(map(_name, _runs(names) if runs else names))
        if more := max(self.total, len(self.names)) - len(names):
            words += f" and {more} more{self.where}" + (", which this form has no room to name" if most is not None else "")
        return words


def _lost(text: str, names: list[str], total: int = 0, where: str = "") -> _Line:
    return _Line(text, names=tuple(names), total=total, where=where)


def _told(texts: list[str], kind: str, turn: int) -> list[_Line]:
    return [_Line(text, kind, turn) for text in texts]


def _notes(plan: dict) -> list[_Line]:
    return _told([f"Note: {text}" for text in plan["warnings"]], "note(s)", 4)


def _runs(names: list[str]) -> list[str]:
    """Wells in order of row and column, three or more beside each other as ``A01 to A12``. Another name stays as it is."""
    wells = sorted((len(m[1]), m[1], int(m[2]), m[0]) for m in (re.fullmatch(r"([A-Z]{1,2})([0-9]{1,2})", n) for n in names) if m)
    runs: list[list[tuple]] = []
    for well in wells:
        if runs and runs[-1][-1][1] == well[1] and runs[-1][-1][2] + 1 == well[2]:
            runs[-1].append(well)
        else:
            runs.append([well])
    named = {well[3] for well in wells}
    return [*(word for run in runs for word in ([f"{run[0][3]} to {run[-1][3]}"] if len(run) > 2 else [w[3] for w in run])),
            *(n for n in names if n not in named)]


#: What of a plan is sentences. Everything else in it that begins as a full path does is one.
SENTENCES = frozenset({"asks", "last", "told", "explains", "warnings", "summary", "differences", "next", "notes", "title", "does"})


def _places(plan: Any, key: str = "") -> set[str]:
    """Every full path *plan* names."""
    if isinstance(plan, str):
        plan = plan.partition(": ")[2] if key == "settings" else plan       # a step of a watch: "source: /data/new"
        return {plan} if key not in SENTENCES and re.match(r"/.|[A-Za-z]:[/\\]|\\\\", plan) else set()
    if isinstance(plan, dict):
        return {place for k, value in plan.items() for place in _places(value, k)}
    return {place for value in plan for place in _places(value, key)} if isinstance(plan, list) else set()


def _quoting(lines: list, plan: dict) -> list:
    """*lines* with each path of *plan*, and what lies in one, in quotes. Claude shows a form as one paragraph
    (its documentation, *Limits*), where nothing else says how far a folder's name goes."""
    places = sorted(_places(plan), key=len, reverse=True)
    if not places:
        return lines
    place = re.compile(rf"""(?<![\w"/\\])(?:{"|".join(map(re.escape, places))})(?:[/\\][\w-]+(?:\.[\w-]+)*)*(?![\w"/\\-]|\.\w)""")

    def quoted(text: str) -> str:
        return place.sub(lambda found: _quote(found[0]), text)

    return [replace(line, text=quoted(line.text)) if isinstance(line, _Line) else quoted(line) for line in lines]


def _statement(line: str) -> str:
    """*line* with an end. Without one, what the next line says reads as more of it where a form is one paragraph."""
    return line if not line or re.search(r"[.!?]\)?$", line) else line + "."


def _joined(lines: list, **how) -> str:
    """The lines a person reads. A name can hold a line break or worse, and none may start a line of its own."""
    return "\n".join(_statement("".join(c if c.isprintable() else "?" for c in (
        line.words(**how) if isinstance(line, _Line) else line)).rstrip()) for line in lines)


#: What each format's files are called on the form.
SOURCES = {"czi": "CZI files", "nd2": "ND2 files", "ome_tiff": "OME-TIFF files", "loose_images": "loose images"}


def _as_told(settings: dict) -> list[str]:
    """What the images' places rest on that no file says: an answer the person gave, or one an agent gave for them."""
    if settings.get("filename_schema"):
        return [f"File names are read as: {settings['filename_schema']}, with {settings['filename_separator']!r} between the parts"]
    if settings.get("well_order"):
        return [f"Wells in the order they were imaged: {_some(settings['well_order'])}"]
    if settings.get("well_source", "grid") == "file" or not settings.get("grid_rows"):
        return []
    return [f"Wells are laid out as: {settings['grid_rows']} row(s) by {settings['grid_cols']} column(s) from "
            f"{settings['origin']}, {'along rows' if settings['direction'] == 'row' else 'down columns'}, "
            f"{'every second line backwards' if settings['serpentine'] else 'every line the same way'}"]


def approval_lines(plan: dict) -> list:
    source, dest, would = plan["source"], plan["destination"], plan["would_write"]
    what = SOURCES[source["format"]]
    lines = [f"An AI agent asks to convert {what} into an All-Well dataset.", "",
             f"From: {source['path']} ({source['files']['count']} file(s), {_size(source['bytes'])})",
             f"To: {dest['path']}",
             f"Wells to write ({len(would['wells'])}): {_some(would['wells'])}",
             *_told([f"What it makes: {plan['summary']}", *_as_told(plan["settings"])], "line(s) on what it makes", 1),
             f"Size: about {_size(would['about_bytes'])}"]
    if not dest["exists"]:
        lines.append("Already there: nothing. The folder will be made.")
    else:
        holds = dest["holds"]
        lines += _told([f"Already there: {_some(holds['names'], holds['count']) or 'an empty folder'}"],
                       "list of what is already there", 1)
    if would["keeps_wells"]:
        lines.append(f"Kept as they are: {_some(would['keeps_wells'])}")
    if would["replaces_wells"]:
        lines.append(_lost("WILL BE WRITTEN OVER: ", would["replaces_wells"]))
    return _quoting([*lines, *_settings_told(plan["settings_in_force"]), *_left_out(plan), *_notes(plan), "",
                     f"The {what} themselves are not changed."], plan)


def _left_out(plan: dict) -> list[_Line]:
    return _told([f"Left out, {left['what']}: {_some(left['names'], left['count'])}" for left in plan["left_out"]],
                 "list(s) of what is left out", 1)


def _place(run_on: dict) -> str:
    if run_on["kind"] == "this computer":
        return "this computer"
    if run_on["kind"] == "ssh":
        return f"{run_on['name']} (over ssh, host {run_on['host']})"
    asks = [f"host {run_on['host']}", f"partition {run_on['partition'] or 'the cluster default'}"]
    asks += [f"{run_on[key]} {word}" for key, word in (("gpus", "GPU(s)"), ("cpus", "CPUs")) if run_on[key]]
    asks += [f"time limit {run_on['time_limit']}"] if run_on["time_limit"] else []
    return f"{run_on['name']} (through Slurm: {', '.join(asks)}){_kept_node(run_on.get('keeps_a_node'))}"


def _kept_node(node: dict | None) -> str:
    """What is approved with a run that leaves its node there. Empty for one whose node goes with it."""
    if not node:
        return ""
    idle = node["idle_release_min"]
    return (". A NODE IS REQUESTED AND KEPT, also if the run fails. It costs what the cluster charges until "
            + (f"no run has used it for {_minutes(idle)}, " if idle else "")
            + f"you release it, or {_minutes(node['time_limit_min'])} have passed")


def _in_words(settings: dict) -> str:
    return ", ".join(f"{name.replace('_', ' ')} {', '.join(map(str, value)) if isinstance(value, list) else value}"
                     for name, value in settings.items())


def _minutes(n: int) -> str:
    return f"{n // 60} h" if n >= 60 and n % 60 == 0 else f"{n} min"


def run_lines(plan: dict) -> list:
    """The lines of :func:`run_question`. Wells whose results are lost are all named, however many there are."""
    data, found, would = plan["dataset"], plan["found"], plan["would_do"]
    suggested = plan["settings"].get("from_the_sample", {})
    settings = {**plan["settings"]["app_defaults"], **plan["settings"]["read_from_the_dataset"], **suggested, **plan["settings"]["said"]}
    nanowell, segment = settings.get("nanowell_format"), settings["nuclear_token"]
    lines = ["An AI agent asks to run All-Well's analysis on a plate.", "",
             f"Images: {data['input']}", f"Results go to: {data['output']}"]
    if data["output_is_really"] != data["output"]:
        lines.append(f"... which is really {data['output_is_really']}")
    lines += [f"Runs on: {_place(plan['run_on'])}",
              f"Plate: {f'nanowell array, {nanowell}' if nanowell else 'ordinary'}",
              *_told([f"Cells are found in {segment}, by {settings['segmentation_method']}",
                      f"Channels measured: {', '.join(settings['fluor_tokens'])}",
                      *([f"The settings are those All-Well suggests for this sample: {_in_words(suggested)}"] if suggested else [])],
                     "line(s) on the settings", 1),
              f"Wells to run ({len(would['runs_wells'])} of {len(found['wells'])}): {_some(would['runs_wells'])}"]
    if plan.get("rerun_for_anchors") is not None:
        lines += _anchors_told(plan)
    if plan["after_job"]:
        lines.append(f"Starts when job {plan['after_job']} has ended whole, and not otherwise")
    if would["keeps_wells"]:
        lines.append(f"Kept as they are: {_some(would['keeps_wells'])}")
    lines += _settings_told(plan["settings_in_force"])
    if would["adds_to_wells"]:
        added = would["adds_to_wells"]
        lines.append(_lost(f"RESULTS THAT WILL BE ADDED TO ({len(added)}), where images are not measured yet: ", added))
    replaced = would["replaces_wells"]
    lines.append(_lost(f"RESULTS THAT WILL BE REPLACED ({len(replaced)}): ", replaced) if replaced else
                 "Results that will be replaced: none")
    return _quoting([*lines, *_notes(plan), "", "The raw images are only read."], plan)


def _anchors_told(plan: dict) -> list:
    """What a run for anchors is, and each anchor it uses. One an agent set is nobody's word but the agent's."""
    whose = {"agent": "set by an AI agent", "person": "set by a person"}
    anchors = [f"{one['well']} at {one['timepoint']} ({whose[one['set_by']]})" for one in plan["rerun_for_anchors"]]
    return ["This runs wells AGAIN, with the last run's settings, because the marks of their nanowell arrays' central square changed. "
            "Every timepoint of these wells gets its nanowell addresses anew.",
            _lost(f"Marks it uses ({len(anchors)}): ", anchors) if anchors else "Marks it uses: none. They were cleared."]


#: Settings the lines above them on the form say already.
_ON_THE_FORM = {"analyze_plate_type", "analyze_nanowell_format", "analyze_seg_method", "analyze_seg_channel",
                "analyze_only_wells",
                # ... and of a conversion, on the layout of its wells, the names of its files and the wells it writes.
                "well_source", "grid_rows", "grid_cols", "origin", "direction", "serpentine", "well_order", "well_subset",
                "filename_schema", "filename_separator", "format"}


def _settings_told(in_force: list[dict]) -> list[_Line]:
    """Each setting that is not All-Well's default. Those no result depends on are the first to go when room is short."""
    def reads(value: Any) -> str:
        if isinstance(value, bool):
            return "on" if value else "off"
        if isinstance(value, list):
            return ", ".join(map(str, value)) or "none"
        return "not set" if value in ("", None) else str(value)

    lines = []
    for one in in_force:
        if one["name"] in _ON_THE_FORM or one["from"] == "the sample":     # those have a line of their own
            continue
        text = (f"{one['label']}: {reads(one.get('reads', one['value']))} (All-Well's default: "
                f"{reads(one.get('default_reads', one['default']))})")
        if one["from"] != "the request":
            text += f", from {one['from']}"
        lines.append(_Line(text, "setting(s) that change the results", 2) if one["changes_results"] else
                     _Line(text, "setting(s) that change no result", 0))
    return lines


def in_place_lines(plan: dict) -> list:
    """What the person reads before a dataset's own raw archives are changed. What is at stake, everything that is deleted or
    changed and what stays is never left out."""
    lines = [plan["asks"], "", *plan["told"]]
    lines += [_lost(f"WILL BE DELETED FOR GOOD, {gone['what']} ({gone['count']}): ", gone["names"]) for gone in plan["deletes"]]
    lines += [_lost(f"{those['what']} ({those['count']}): ", those["names"] or ["none"]) for those in plan["named"]]
    return [*lines, *_told(plan["explains"], "line(s) that explain it", 1), *_notes(plan), "", plan["last"]]


def change_lines(plan: dict) -> list:
    """The lines of :func:`change_question`."""
    if plan.get("in_place"):
        return _quoting(in_place_lines(plan), plan)
    if plan["tool"] == "repair":
        lines = ["An AI agent asks to repair the records of a dataset.", "", f"Dataset: {plan['dataset']}"]
        for repair in plan["repairs"]:
            lines += [f"Repair: {repair['does']}", _lost("  WRITES OVER: ", repair["writes"])]
        last = "The raw images are not changed."
    else:
        dest, would = plan["destination"], plan["would_write"]
        does = {"concatenate": "join two datasets in time", "merge_plates": "put two datasets on one plate",
                "subset": "copy part of a dataset"}[plan["tool"]]
        lines = [f"An AI agent asks to {does}, as a new dataset.", ""]
        lines += [f"From {s['called']}: {s['path']} ({s['wells']['count']} well(s), {s['timepoints']['count']} timepoint(s))"
                  + (f", which job {s['made_by_job']} is still making" if s["made_by_job"] else "") for s in plan["sources"]]
        size = (", as many images as are there then" if would["images"] is None else
                f", {would['images']} image(s), about {_size(would['about_bytes'])}")
        lines += [f"To: {dest['path']}", *_told(plan["told"], "line(s) on what it makes", 1),
                  f"The new dataset: {plan['summary']}{size}",
                  f"Its wells: {_some(would['wells']['names'], would['wells']['count'])}"]
        lines += [*_left_out(plan), *_told([f"Differs: {text}" for text in plan["differences"]], "difference(s)", 2)]
        lines += (_told([f"Already there: {_some(dest['holds']['names'], dest['holds']['count']) or 'an empty folder'}"],
                        "list of what is already there", 1)
                  if dest["exists"] else ["Already there: nothing. The folder will be made."])
        left = would["clears_leftovers"]
        if left["count"]:
            lines.append(_lost("WILL BE DELETED, left by an earlier attempt that did not finish: ", left["names"], left["count"],
                               ", all in its folders in and out"))
        last = "The datasets it is made from are only read."
    return _quoting([*lines, *_notes(plan), "", last], plan)


def later_lines(plan: dict) -> list:
    """What the form of a recipe says of a step in place: what it is for, and that this is not the answer to it."""
    return _quoting(["THE RECIPE STOPS HERE and asks you again before this step.", plan["asks"], f"Dataset: {plan['dataset']}",
                     *plan["told"], *_notes(plan), "How many images that is, and all it touches, is counted when the steps before "
                     "it are done, and is on the form you are then asked with"], plan)


def step_lines(answer: dict) -> list:
    """The form of a recipe's step in place: the one that change has by itself, and what goes on with it."""
    *form, _empty, last = change_lines(answer["plan"])
    then = ", ".join(f"step {later['step']} ({later['does']})" for later in answer["then"])
    again = answer["stops_again_before"]
    goes_on = [f"With your yes this starts too, as you approved it before: {then}" if then else "No other step starts with it",
               *([f"The recipe stops again before step {again}"] if again else [])]
    return [*form, *_quoting([f"This is step {answer['step']} of {answer['steps_in_all']} of the recipe {answer['recipe']}, on "
                              f"{answer['source']}. If you do not agree, the dataset stays as it is and no later step starts",
                              *goes_on], answer), "", last]
