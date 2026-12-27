"""What the person reads before they approve something, made from All-Well's own plan and not from what an agent says.

The lines of those questions, and the message a refusal gives the model. Nothing here speaks MCP, so this module can be
imported and tested in the app's own environment. A form that would be too long is refused with :class:`FormTooLong`."""

from __future__ import annotations

import re
from collections.abc import Callable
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


class FormTooLong(Exception):
    """There is no form: what the person has to read is more than a client may show. The message is for the model; the
    kit gives it to the client as a tool error."""


def _form(lines: list) -> str:
    """The form, short enough for all of it to be shown. *lines* end in an empty one and what is never touched.

    The same lines give the same words. What is lost, where the work goes and where it runs is never left out in silence: a
    form that has no room for it says so, and where even that does not fit there is no form."""
    text = _joined(lines)
    if len(text) <= LONGEST_FORM:
        return text
    left_out: dict[str, int] = {}
    for line in [None, *sorted((x for x in lines if isinstance(x, _Line) and x.kind), key=lambda x: (x.turn, -len(x.words())))]:
        if line is not None:
            lines = [x for x in lines if x is not line]
            left_out[line.kind] = left_out.get(line.kind, 0) + 1
        said = [f"NOT ON THIS FORM, which would be too long: {', '.join(f'{n} {kind}' for kind, n in left_out.items())}. The "
                "agent has the plan: ask it."] if left_out else []
        shown = [*lines[:-2], *said, *lines[-2:]]
        text = _joined(shown, runs=True)
        if len(text) <= LONGEST_FORM:
            return text
    for most in range(max((len(x.names) for x in lines if isinstance(x, _Line)), default=0) - 1, -1, -1):
        text = _joined(shown, runs=True, most=most)
        if len(text) <= LONGEST_FORM:
            return text
    raise FormTooLong(f"Nothing was started or written: what the person has to read before they approve this is over {LONGEST_FORM} "
                      "characters long, more than a client may show them. Ask them to do it in All-Well themselves, or use "
                      "shorter folder names.")


def approval_question(plan: dict) -> str:
    """What the person reads before a conversion starts, from the plan All-Well made and not from what an agent says.

    The same plan must give the same words: a newer client's answer is matched to its question, and one that had changed
    would be asked again. So it carries nothing that moves by itself, such as the free space.
    """
    return _form(approval_lines(plan))


def node_question(asked: dict) -> str:
    """What the person reads before a node is asked for, from what All-Well would ask for."""
    on, idle, wait = asked["run_on"], asked["idle_release_min"], asked["queue_wait_min"]
    amounts = [*(f"{on[key]} {word}" for key, word in (("gpus", "GPU(s)"), ("cpus", "CPUs")) if on[key]),
               *([f"{asked['memory']} of memory"] if asked["memory"] else []),
               *(["the whole node for itself"] if asked["whole_node"] else [])]
    return _form([
        f"An AI agent asks to request a node on {on['name']} and keep it between runs.", "",
        f"Host: {on['host']}", f"Partition: {on['partition'] or 'the default of the cluster'}",
        f"Asked for: {', '.join(amounts) or 'what the cluster gives when nothing is named'}",
        f"Time limit: {_minutes(asked['time_limit_min'])}, after which the cluster ends the node, even if a run is on it",
        f"Released when no run has used it for {_minutes(idle)}" if idle else
        "NOT RELEASED WHEN IDLE: this connection has that turned off, so an unused node stays until the time limit",
        "Also released when you or the agent release it, and a few minutes after this computer stops or loses its connection. "
        "Closing All-Well or the agent does not release it",
        f"If no node is free: it waits in the queue for at most {_minutes(wait)}" if wait else
        "If no node is free: it waits in the queue with no limit",
        "Runs on this host, the agent's and your own, use this node, one at a time", "",
        "A node costs what the cluster charges while it is kept, also when nothing runs on it."])


def storage_question(asked: dict) -> str:
    """What the person reads before folders on a host are deleted: each of them, and what is lost."""
    on, lines = asked["run_on"], []
    for folder in asked["folders"]:
        run = folder["kind"] == "run"
        about = [f"{folder['size']}", f"{'a run' if run else 'the uploaded images'} of {folder['project'] or 'a plate it has no name for'}",
                 f"last used {folder['last_used']}"]
        if run:
            about.append("results downloaded" if folder["results_downloaded"] else "ITS RESULTS WERE NEVER CONFIRMED AS DOWNLOADED")
        if folder["local_output"]:
            about.append(f"results on this computer go to {_quote(folder['local_output'])}")
        if folder["kept_forever"]:
            about.append("MARKED TO BE KEPT in All-Well")
        lines.append(f"{folder['folder']}: {', '.join(about)}")
    others = asked["other_computers"]
    return _form([
        f"An AI agent asks to DELETE {len(lines)} folder(s), {asked['size']}, that All-Well keeps on {on['name']}.", "",
        f"Host: {on['host']}", f"In: {asked['staging_folder']}", *lines, "", *asked["loses"],
        *([f"Made from another computer ({_some(others)}). Whether a run there still needs them is not known here"] if others else []),
        "Your images and results on this computer are not touched. A folder found in use at that moment is left alone", "",
        "This cannot be undone."])


def counts_question(asked: dict) -> str:
    """What the person reads before spot counts are written into a dataset's tables: at which threshold, and over what."""
    wells, had, before = asked["wells_to_write"], asked["wells_with_counts"], asked["threshold_before"]
    columns = " and ".join(filter(None, (asked["column"], asked["also"])))
    if had:
        there = [_lost(f"WRITTEN OVER, the counts of {asked['channel']} there now in {len(had)} well(s): ", had),
                 "The threshold they were made with was never recorded. THEY CANNOT BE BROUGHT BACK" if before is None else
                 f"The dataset records the threshold {before:.12g} for them. Counting again at {before:.12g} brings them back, "
                 "unless an older All-Well made them: with two smFISH channels it could count the first one's images for both"]
    else:
        there = [f"No well has counts of {asked['channel']} yet, so none are lost. The new columns cannot be taken out again by the agent"]
    without = asked["wells_without_images"]
    return _form([
        f"An AI agent asks to count the smFISH spots of every cell and WRITE the counts into {len(wells)} table(s), one for each of "
        f"{len(wells)} well(s).", "",
        f"Dataset: {_quote(asked['folder'])}", f"Channel: {asked['channel']}", f"Threshold: {asked['threshold']:.12g}",
        f"Columns written: {columns}", *there,
        *([_lost(f"Not counted, for want of images, {len(without)} well(s): ", without)] if without else []), "",
        "Every plot, gate and filter that uses these counts changes with them. Your images and the other columns are not touched."])


def run_question(plan: dict) -> str:
    """What the person reads before a run starts, under the same rules as :func:`approval_question`."""
    return _form(run_lines(plan))


def changed_question(before: list, now: list) -> str:
    """The form of the lines *now*, which is asked because they are not what the person answered a moment ago, saying first
    what is different. The form itself follows whole, so of what does not fit, what was said before goes first, and what is new before any note."""
    def marked(mark: str, lines: list, others: list, kind: str, turn: int) -> list[_Line]:
        lines = [line if isinstance(line, _Line) else _Line(line) for line in lines if line not in others]
        return [replace(line, text=f"{mark}: {line.text}", kind=kind, turn=turn) for line in lines]

    return _form(["You were asked about this a moment ago. Something changed before your answer was used, so nothing was "
                  "started.", *marked("NEW", now, before, "line(s) that say again what is new", 3),
                  *marked("NO LONGER SO", before, now, "line(s) on what is no longer so", 0), "", *now])


def replace_question(plan: dict) -> str:
    """What the person reads before an earlier report is written over. Like the others, it says only what cannot move."""
    there, plots = plan["would_replace"], plan["plots"]
    return _form(_quoting([
        "An AI agent asks to write over an earlier report of All-Well's.", "", f"WILL BE WRITTEN OVER: {there['path']}",
        f"Written: {there['written_at']} ({_size(there['bytes'])})",
        *_told([f"With a report of {len(plots)} saved plot(s): {_some([p['title'] for p in plots])}"],
               "line on the new report's plots", 1), "",
        "The dataset and its saved plots are not changed."], plan))


def change_question(plan: dict) -> str:
    """What the person reads before Concatenate, Subset, Merge plates, a repair or a change in place starts, under the rules
    of :func:`approval_question`."""
    return _form(change_lines(plan))


def sample_question(plan: dict) -> str:
    """What the person reads before a sample dataset is downloaded and made. The licence is there whole, in its own words."""
    download, makes, disk = plan["download"], plan["makes"], plan["disk_needed"]
    if download is None:
        lines = ["An AI agent asks to make one of All-Well's sample datasets.", "", f"Sample: {plan['title']}",
                 "Download: none. It is drawn on this computer"]
    else:
        here = download["bytes_already_here"]
        rest = download["bytes"] - here
        lines = ["An AI agent asks to download one of All-Well's sample datasets.", "", f"Sample: {plan['title']}",
                 f"Download: {_size(rest)} from {download['host']} ({download['from']}), the file {download['address']}" if rest else
                 f"Download: none. The file, {_size(here)} from {download['host']} ({download['from']}), is on this computer already"]
        if rest and here:
            lines.append(f"Another {_size(here)} of it is on this computer already")
        lines += [f"The file is kept in {download['kept_in']}, All-Well's own folder for its samples",
                  "What is sent: a plain request for that file, with nothing about you or your data in it"] if rest else [
                  f"The file is in {download['kept_in']}, All-Well's own folder for its samples"]
    lines.append(f"The dataset is made in: {plan['destination']}")
    if makes is not None:
        lines.append(f"What it makes: {len(makes['wells'])} well(s), {makes['fields']} field(s), channel(s) {_some(makes['channels'])}, "
                     f"{makes['timepoints']} timepoint(s), {makes['z_planes']} Z plane(s), about {_size(disk['dataset_bytes'])}")
    if plan["unpacks_beside_it"]:
        lines.append("While it works, the images it takes from the file are in a new folder beside the dataset's. It removes that at "
                     "the end, and any such folder there that an earlier one was killed over")
    if plan["terms"]:
        lines.append(" ".join(plan["terms"].split("\n")))
    if plan["credit"]:
        lines.append(plan["credit"])
    return _form(_quoting([*lines, "", "None of your own files is read or changed."], plan))


def recipe_question(plan: dict) -> str:
    """What the person reads before a recipe starts: every step as its own question has it, a job called by its step."""
    asks = {"plan_conversion": approval_lines, "plan_run": run_lines}
    number = {step["job_id"]: f"step {n}" for n, step in enumerate(plan["steps"], 1)}

    def called(line: Any) -> Any:
        if isinstance(line, _Line):
            return replace(line, text=called(line.text))
        for job_id, step in number.items():
            line = line.replace(f"job {job_id}", step).replace(job_id, step)
        return line

    stops = [n for n, step in enumerate(plan["steps"], 1) if step["plan"].get("not_asked_yet")]
    answers = ([f"THIS ANSWER IS NOT FOR STEP {' OR '.join(map(str, stops))}, which changes raw image files in place. The recipe stops "
                "before each such step. You then have to come back and answer again, on a form that says what will be deleted or "
                "added. Until you do, it goes no further"] if stops else [])
    whose = "Your answer is for the other steps" if stops else "One answer is for all of it"
    lines = _quoting([f"An AI agent asks to run a recipe {plan['saved_by']} saved, with {len(number)} step(s): {plan['recipe']}",
                      f"On: {plan['source']}", *answers,
                      f"{whose}. A step starts only when the one before it ended whole"], plan)
    for n, step in enumerate(plan["steps"], 1):
        lines_of = later_lines if n in stops else asks.get(step["method"], change_lines)
        first, *others = lines_of(step["plan"])
        lines += ["", f"STEP {n} OF {len(number)}. {called(first)}", *map(called, others)]
    return _form(lines)


def step_question(answer: dict) -> str:
    """What the person reads when a recipe has stopped before a step in place."""
    return _form(step_lines(answer))


def watch_question(plan: dict) -> str:
    """What the person reads before a watch is set up. It is the only time they are asked, so it names all that may follow."""
    new = "after something in it has changed and then nothing" if plan["waits_for_new_files"] else "when nothing in it"
    lines = ["An AI agent asks to watch a folder and to start work by itself when the files are there.", "",
             f"Folder watched: {plan['folder']}",
             f"Starts {new} has changed for {plan['settled_after_quiet_minutes']:g} minute(s), once"]
    if plan["gives_up_after_hours"]:
        lines.append(f"Gives up after {plan['gives_up_after_hours']:g} hour(s)")
    if plan["recipe"]:
        lines.append(f"What it does is the recipe {plan['recipe']}")
    for n, step in enumerate(plan["steps"], 1):
        lines += ["", f"Step {n}: {step['does']}" + (f" ({step['on']})" if step["on"] else ""), *_told(step["settings"], "line(s) on the settings", 1),
                  f"Writes: {step['writes']}"]
        if step["runs_on"]:
            lines.append(f"Runs on: {_place(step['runs_on'])}")
    lines += ["", "Every other setting is read from the files or is All-Well's default.",
              _lost("May read: ", plan["folders"]["reads"]),
              _lost("May write, and only where nothing is yet: ", plan["folders"]["writes"]),
              "YOU WILL NOT BE ASKED AGAIN. If anything would be otherwise, or needs an answer, nothing is started.",
              plan["must_stay_running"], *_notes(plan), "", "The files in the folder are only read."]
    return _form(_quoting(lines, plan))


class _QuestionsAsked:
    """The questions asked about work that can follow a job, so that an answer is not lost to a change that is not of the work.

    On a client of the newer protocol the question is worked out once more when the person has answered, and their answer
    counts only if it is word for word the one they saw. A job that ends meanwhile puts notes about its images in place of the
    note that it is running, and the number of them where it was not known. Where all else is the same they approved this
    work, and a run's start answers with the notes. The plan's id covers what the question does not say. A call of its own is always asked afresh."""

    def __init__(self) -> None:
        #: By plan: the facts of the question last asked, the question as the plan gave it, and as it was shown.
        self._asked: dict[str, tuple[list, list, str]] = {}

    @staticmethod
    def _but_for_the_job(plan: dict) -> dict:
        """*plan* without what the end of the job it follows changes."""
        plan = {**plan, "warnings": []}
        if plan.get("after_jobs"):
            plan["sources"] = [{**source, "made_by_job": None} for source in plan["sources"]]
            plan["would_write"] = {**plan["would_write"], "images": None, "about_bytes": None}
        return plan

    def question(self, lines_of: Callable, plan_id: str, plan: dict, *, answering: bool) -> str:
        """The form of the lines *lines_of* makes of *plan*."""
        facts, question = lines_of(self._but_for_the_job(plan)), lines_of(plan)
        before = self._asked.get(plan_id) if answering else None
        if before is None:
            shown = _form(question)
        else:
            facts_before, question_before, shown_before = before
            if question == question_before or facts == facts_before and (plan.get("after_job") or plan.get("after_jobs")):
                question, shown = question_before, shown_before
            else:
                shown = changed_question(question_before, question)
        self._asked[plan_id] = facts, question, shown
        return shown
