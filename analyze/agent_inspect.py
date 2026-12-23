"""A folder of raw images as an AI agent is told of it before anything is run: what it is, what its names say, what is uneven.

``inspect_input`` is the readout under the Analyze page's input field with the names behind it
(``services.input_resolution_service``, ``services.run_detect``), and it is where ``analyze.agent_run`` takes the parts it
reads of a dataset from, so what is told here is what a run is planned from. It reads names, archive listings, one image a
channel of a few wells for the planes, and the acquisition record; no image is measured and nothing is written.

A folder that cannot be analysed is an answer and not a refusal: a folder of CZI files is told as that, with the way on.
"""

from __future__ import annotations

import json
import zipfile
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from agent.plans import absolute, named
from agent.protocol import InspectInput, Refused
from agent.unfinished import unfinished_addition
from analyze.nanowell_hook import nanowell_modules
from pipeline.completeness import wells_with_output
from pipeline.czi_set import natural_key
from services.input_resolution_service import (
    EMPTY_IN, GROUPED, NEEDS_ZIPPING, NO_INPUT, NOT_A_DIR, PACKED_ACTIONS, PACKED_CZI, PACKED_ND2, PACKED_OME,
    PLANES_AS_FILES, TOO_LARGE, UNREADABLE, UNRECOGNISED, InputPlan, plan_input_layout, probe_z_stacks, unfinished_dataset_note,
    z_probe_sentence,
)
from services.run_detect import DetectionError, InputNames, read_names
from util.acquisition_record import AcquisitionRecordError, read_record_file, recorded_pixel_size_um, validate_record_paths
from util.channel_roles import guess_channel_role
from util.dir_scan import files_in, subdirs_in
from util.image_exts import is_run_input_member
from util.well_token import canonical_well_label, well_archives

#: Groups of wells, kinds of one irregularity, and examples listed before the rest are counted.
MOST_GROUPS = 20
MOST_EXAMPLES = 5

KINDS = {
    GROUPED: "one archive of images per well, as All-Well reads it",
    PLANES_AS_FILES: "one archive per well, with every Z plane as a file of its own",
    NEEDS_ZIPPING: "images that are not in one archive per well",
    PACKED_CZI: "Zeiss CZI files", PACKED_ND2: "a Nikon ND2 file", PACKED_OME: "a packed OME-TIFF file",
    EMPTY_IN: "an empty input folder", UNRECOGNISED: "an input folder without well archives",
    TOO_LARGE: "a folder too large to be one plate", UNREADABLE: "a folder that could not be read",
    NO_INPUT: "a folder with no images All-Well knows",
}


# ── what a run is planned from too ──────────────────────────────────────────

@dataclass(frozen=True)
class Image:
    """What one image's name says; ``None`` for what the layout has no place for."""

    well: str | None
    field: str | None
    timepoint: str | None
    channel: str | None


def image_of(stem: str, names: InputNames) -> Image | None:
    """*stem* read by the folder's layout, or ``None`` when it has another number of parts."""
    keys, parts = names.schema.split(":"), stem.split(names.separator)
    if len(parts) != len(keys):
        return None
    slots = dict(zip(keys, parts))
    return Image(canonical_well_label(slots.get("well", "")), slots.get("fov"), slots.get("timepoint") or None,
                 slots.get("channel"))


def pixel_size_um(input_dir: Path) -> float | None:
    """The pixel size the acquisition record in *input_dir* states. Raises when there is a record that cannot be read."""
    return recorded_pixel_size_um(read_record_file(input_dir / "acquisition.json"))


def tiles_need_describing(folder: Path) -> bool:
    """Whether a nanowell run would have to be told how the tiles of a well lie. No, in a build without nanowells."""
    nanowells = nanowell_modules()
    return nanowells is not None and nanowells[1].tiles_need_describing(str(folder))


# ── the images ──────────────────────────────────────────────────────────────

def _listing(archive: Path) -> list[str] | None:
    """The images an archive lists, without their suffix, or ``None`` when it cannot be opened."""
    try:
        with zipfile.ZipFile(archive) as opened:
            return [Path(name).stem for name in opened.namelist() if is_run_input_member(name)]
    except (OSError, zipfile.BadZipFile):
        return None


@dataclass
class _Plate:
    """Every image by its well, and what did not fit."""

    wells: dict[str, set[Image]] = field(default_factory=lambda: defaultdict(set))
    images: int = 0
    odd_names: list[str] = field(default_factory=list)
    elsewhere: list[str] = field(default_factory=list)
    unreadable: list[str] = field(default_factory=list)
    empty: list[str] = field(default_factory=list)

    def add(self, stem: str, names: InputNames | None, archive: Path | None) -> None:
        self.images += 1
        image = image_of(stem, names) if names else None
        shown = f"{archive.name}/{stem}" if archive else stem
        if image is None or image.well is None:
            if names:
                self.odd_names.append(shown)
            return
        if archive is not None and image.well != canonical_well_label(archive.stem):
            self.elsewhere.append(shown)
            return
        self.wells[image.well].add(image)


def _look(archives: list[Path], names: InputNames | None) -> _Plate:
    plate = _Plate()
    for archive in archives:
        stems = _listing(archive)
        if stems is None:
            plate.unreadable.append(archive.name)
        elif not stems:
            plate.empty.append(archive.name)
        for stem in stems or ():
            plate.add(stem, names, archive)
    if not archives and names:
        for stem in names.stems:
            plate.add(stem, names, None)
    return plate


@dataclass
class _Well:
    fields: int
    timepoints: set[str]
    channels: set[str]
    #: Combinations of the well's own fields, timepoints and channels that have no image.
    holes: list[str]


def _well(images: set[Image]) -> _Well:
    have = {(i.field, i.timepoint, i.channel) for i in images}
    fields, times, channels = ({key[n] for key in have} for n in range(3))
    holes = [" ".join(filter(None, (f, t, c))) for f in fields for t in times for c in channels if (f, t, c) not in have]
    return _Well(len(fields), times - {None}, channels - {None}, sorted(holes, key=natural_key))


def _by_wells(wells: dict[str, _Well], everything: list[str], of: str) -> list[tuple[list[str], list[str]]]:
    """``(what is missing, the wells that lack exactly that)`` for one of a well's sets."""
    lacking: dict[tuple, list[str]] = defaultdict(list)
    for name, well in wells.items():
        gone = tuple(each for each in everything if each not in getattr(well, of))
        if gone:
            lacking[gone].append(name)
    return [(list(gone), names) for gone, names in sorted(lacking.items(), key=lambda item: -len(item[1]))]


def _irregular(plate: _Plate, wells: dict[str, _Well], usual: int | None, timepoints: list[str],
               channels: list[str]) -> list[dict]:
    found: list[dict] = []

    def say(what: str, **about) -> None:
        found.append({"what": what, **about})

    if plate.unreadable:
        say("archives that cannot be opened: damaged, or still being copied", files=named(plate.unreadable))
    if plate.empty:
        say("archives without an image", files=named(plate.empty))
    for word, everything, of in (("channels", channels, "channels"), ("timepoints", timepoints, "timepoints")):
        lacking = _by_wells(wells, everything, of)
        for gone, names in lacking[:MOST_GROUPS]:
            say(f"{word} missing from some wells", **{word: named(gone)}, wells=named(names))
        if len(lacking) > MOST_GROUPS:
            say(f"{word} missing from more wells, in other combinations",
                wells=named([name for _gone, names in lacking[MOST_GROUPS:] for name in names]))
    uneven: dict[int, list[str]] = defaultdict(list)
    for name, well in wells.items():
        if well.fields != usual:
            uneven[well.fields].append(name)
    for count, names in sorted(uneven.items())[:MOST_GROUPS]:
        say("another number of fields than most wells", fields=count, most_wells_have=usual, wells=named(names))
    holes = {name: well.holes for name, well in wells.items() if well.holes}
    if holes:
        say("single images missing: the well has the field, the timepoint and the channel, and not together",
            images=sum(map(len, holes.values())), wells=named(list(holes)),
            examples=[f"{name}: {', '.join(gone[:MOST_EXAMPLES])}" for name, gone in list(holes.items())[:MOST_EXAMPLES]])
    if plate.odd_names:
        say("names that do not fit the layout, or whose well is not one of a plate", images=len(plate.odd_names),
            examples=plate.odd_names[:MOST_EXAMPLES])
    if plate.elsewhere:
        say("images named for another well than the archive they are in", images=len(plate.elsewhere),
            examples=plate.elsewhere[:MOST_EXAMPLES])
    return found


# ── the parts of the answer ─────────────────────────────────────────────────

def _record(place: Path, archives: list[Path], names: InputNames | None) -> tuple[dict, list[dict]]:
    """What the acquisition record gives, and what is wrong with it."""
    try:
        record = read_record_file(place / "acquisition.json")
    except (AcquisitionRecordError, OSError) as exc:
        return ({"pixel_size_um": None, "says": "There is an acquisition record and it cannot be read."},
                [{"what": "the acquisition record cannot be read, so no run can be planned", "says": str(exc)[:400]}])
    if record is None:
        return {"pixel_size_um": None, "says": "There is no acquisition record, so the pixel size is not known here."}, []
    issues = validate_record_paths(archives, record, schema=names.schema, sep=names.separator).issues if names else ()
    return ({"pixel_size_um": recorded_pixel_size_um(record), "says": "From the acquisition record beside the images."},
            [{"what": "the acquisition record and the archives disagree", "count": len(issues),
              "examples": [issue[:200] for issue in issues[:MOST_EXAMPLES]]}] if issues else [])


def _planes(place: Path, archives: list[Path], irregular: list[dict]) -> dict:
    if not archives:
        return {"z_planes": None, "says": "Not looked at: only images in well archives are opened for their planes."}
    probe = probe_z_stacks(place)
    if probe.mixed:
        irregular.append({"what": "wells whose stacks differ in depth", "deepest": probe.planes})
    looked = f"{probe.sampled} of {len(archives)} well archives were looked into." if probe.sampled else "No image was read."
    # A stack flattened when it was converted leaves single images, whatever its record says of the depth it had.
    planes = probe.planes if probe.has_stacks or probe.planes is None else 1
    return {"z_planes": planes, "says": " ".join(filter(None, (z_probe_sentence(probe), looked)))}


def _nanowells(folder: Path, out: Path, channels: list[str], usual: int | None) -> dict:
    phase = [name for name in channels if guess_channel_role(name) == "phase"]
    if (out / "nanowells").is_dir():
        answer, says = "yes", "The results here were made as a nanowell plate's."
    elif phase:
        answer, says = "possible", ("The images do not say. A nanowell run finds cells on a phase image, and there is a "
                                    "channel named like one. Ask the person.")
    else:
        answer, says = "unlikely", ("A nanowell run finds cells on a phase image, and no channel is named like one. The "
                                    "images themselves do not say.")
    return {"answer": answer, "says": says, "phase_channels": phase, "fields_per_well": usual,
            "tile_positions_recorded": not tiles_need_describing(folder) if nanowell_modules() else None}


def _results(out: Path) -> dict:
    """The results beside the images, by the wells they are of."""
    info: dict = {}
    if (out / "pipeline_info.json").is_file():
        try:
            read = json.loads((out / "pipeline_info.json").read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            return {"exist": None, "wells": None, "says": f"The results folder's record cannot be read ({type(exc).__name__})."}
        info = read if isinstance(read, dict) else {}
    options = info.get("execution_options")
    prefix = str(options.get("csv_prefix") or "measurements") if isinstance(options, dict) else "measurements"
    wells = sorted(wells_with_output(out, prefix), key=natural_key) if out.is_dir() else []
    if not wells and not info:
        return {"exist": False, "wells": named([]), "says": "No results are beside these images."}
    return {"exist": True, "wells": named(wells),
            "says": "Results are beside these images. Whether they are whole is validate_dataset's question."}


def _loose_in(folder: Path) -> Path | None:
    """The folder whose own images are loose: *folder*, or the ``in`` inside it."""
    return next((place for place in (folder, folder / "in") if place.is_dir() and any(
        p.suffix.lower() in (".tif", ".tiff") and not p.name.startswith(".") for p in files_in(place))), None)


def _only_once_converted(action: str) -> str:
    """In place of the page's own words, which send a person to its converter pages: the agent has a tool for it."""
    return f"All-Well does not analyse {KINDS[action]} directly: plan_conversion makes a dataset from what is here first."


def _way_on(folder: Path, plan: InputPlan, stopped_by: str | None) -> dict:
    source = folder if plan.action in PACKED_ACTIONS else _loose_in(folder) if plan.action == NEEDS_ZIPPING else None
    if source:
        return {"tool": "plan_conversion", "source": str(source),
                "says": "They must become a dataset before they can be analysed. plan_conversion says what that would do."}
    if plan.runnable and stopped_by is None:
        return {"tool": "plan_run", "path": str(folder), "says": "It can be analysed. plan_run says what that would do."}
    if plan.action == NEEDS_ZIPPING:
        return {"tool": None, "says": "The images lie in folders inside it, which plan_conversion does not look into. The person "
                                      "must zip them in All-Well first, on the page `problem` names."}
    return {"tool": None, "says": "It cannot be analysed as it is: see `problem`."}


def _files(folder: Path) -> dict:
    """What lies directly in the folder, by kind of file, and the folders in it."""
    files = [folder] if folder.is_file() else [p for p in files_in(folder) if not p.name.startswith(".")]
    kinds = Counter(p.suffix.lower() or "no suffix" for p in files)
    inside = [] if folder.is_file() else [p.name for p in subdirs_in(folder) if not p.name.startswith(".")]
    return {"files": dict(kinds.most_common(MOST_GROUPS)), "bytes": sum(p.stat().st_size for p in files),
            "folders": named(sorted(inside, key=natural_key))}


def inspect_input(request: InspectInput) -> dict:
    """What the folder at ``request.path`` is, before any run."""
    folder = absolute(request.path, "path")
    plan = plan_input_layout(folder)
    if plan.action == NOT_A_DIR:
        raise Refused(f"There is no folder {folder}." if not folder.exists() else
                      f"{folder} is one file, and nothing here says that it is a whole scan. Give the folder that holds the images. "
                      "If it is a TIFF file that holds a whole scan, call plan_conversion with it.")
    answer = {"path": str(folder), "is": KINDS[plan.action], "can_be_analysed": False,
              "problem": None if plan.runnable else _only_once_converted(plan.action) if plan.action in PACKED_ACTIONS else plan.message}
    if plan.action == UNREADABLE:
        return {**answer, "way_on": _way_on(folder, plan, None)}
    answer["holds"] = _files(folder)
    if plan.action in PACKED_ACTIONS:
        return {**answer, "way_on": _way_on(folder, plan, None)}

    named_in = folder.name.lower() == "in"
    place = folder if named_in or not (folder / "in").is_dir() else folder / "in"
    out = plan.output_dir or (folder.parent if named_in else folder) / "out"
    names, stopped_by = None, unfinished_addition(place) if plan.runnable else plan.message
    if plan.action in (GROUPED, NEEDS_ZIPPING):
        try:
            names = read_names(folder)
        except DetectionError as exc:
            stopped_by = stopped_by or str(exc)
    if names and plan.runnable:
        # As a run is planned: judged again now that the names can be read.
        plan = plan_input_layout(folder, schema=names.schema, sep=names.separator)
        stopped_by = stopped_by or (None if plan.runnable else plan.message)
    archives = well_archives(place) if plan.action in (GROUPED, PLANES_AS_FILES) else []
    plate = _look(archives, names)
    wells = {name: _well(plate.wells[name]) for name in sorted(plate.wells, key=natural_key)}
    timepoints = sorted({t for well in wells.values() for t in well.timepoints}, key=natural_key)
    channels = [c for c in (names.channels if names else ()) if any(c in well.channels for well in wells.values())]
    counts = Counter(well.fields for well in wells.values())
    usual = max(counts, key=lambda n: (counts[n], n)) if counts else None
    irregular = _irregular(plate, wells, usual, timepoints, channels)
    record, wrong = _record(place, archives, names)
    irregular += wrong
    unfinished = unfinished_dataset_note(place)
    if unfinished:
        irregular.append({"what": unfinished})
    if wrong and record["pixel_size_um"] is None:
        stopped_by = stopped_by or wrong[0]["what"]
    planes = _planes(place, archives, irregular)
    return {
        **answer, "is": KINDS[plan.action], "can_be_analysed": stopped_by is None, "problem": stopped_by,
        "dataset": {"input": str(place), "output": str(out)},
        "names": None if names is None else {"layout": names.schema, "separator": names.separator},
        "images": plate.images, "archives": len(archives),
        "wells": named(list(wells) or sorted({canonical_well_label(a.stem) for a in archives}, key=natural_key)),
        "fields_per_well": usual, "timepoints": named(timepoints), "channels": channels,
        "planes": planes, "pixel_size": record,
        "irregular": irregular, "nothing_irregular": bool(wells) and not irregular,
        "nanowell_plate": _nanowells(folder, out, channels, usual) if names else None,
        "results": _results(out),
        "way_on": _way_on(folder, plan, stopped_by),
        "not_looked_at": "The pixels: an image that is blank, out of focus or cut short is not found here.",
    }
