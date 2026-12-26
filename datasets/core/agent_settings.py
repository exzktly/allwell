"""The settings of a conversion as an AI agent sees them, read off the converter page's own controls.

A request has a field for every setting of the converter pages (``agent.protocol.ConversionSettings``), so what is offered
here is what each one *is*: its label, help and choices from the page's control specs, what it holds, and why it cannot be
used on these files. The pages build a few controls by hand, because they follow the file (the pickers of timepoints, planes
and wells); :data:`BESIDE_THE_SPECS` words those. ``tests/test_agent_dataset_tools.py`` holds both to the pages. Qt-free.
"""

from __future__ import annotations

import typing
from collections.abc import Iterator, Mapping
from typing import Any, Literal

from agent.protocol import ConversionSettings
from ui.controls.spec import ControlSpec
from util.z_words import plane_list

#: What each control of the pages is in a request, by the end of its id. ``None`` is a control that is no setting: *Open
#: dataset in Analyze*, which the conversion's answer does by naming the folder to analyse, and grouping in place, which
#: deletes the originals and is not done for an agent.
FIELDS = {
    "source": "source", "destination": "destination", "well_source": "well_source", "rows": "grid_rows",
    "cols": "grid_cols", "origin": "origin", "direction": "direction", "serpentine": "serpentine", "snake": "serpentine",
    "experiment": "experiment", "fovs": "fovs_per_well", "stride": "timepoint_stride", "z_import": "z_import",
    "z_stride": "z_plane_stride", "workers": "workers", "frame_order": "frame_order", "flip_x": "flip_x",
    "flip_y": "flip_y", "open": None, "in_place": None}
#: ``{field: (label, help)}`` of what the pages offer without a spec.
BESIDE_THE_SPECS = {
    "format": ("Kind of files", "What the source is, where its files alone do not say."),
    "use_folder": ("Convert the whole folder", "Every CZI file beside the one given is converted too, as one plate."),
    "timepoint_subset": ("Timepoints", "Convert only these. Empty converts every timepoint."),
    "z_plane_indices": ("Z planes", "Keep only these planes of each stack, counted from 0. Empty keeps every plane."),
    "well_subset": ("Wells", "Convert only these. Empty converts every well."),
    "well_order": ("Order of the wells", "Every well in the order it was imaged, in place of a grid."),
    "filename_schema": ("Parts of a file name", "What each part is, with colons between."),
    "filename_separator": ("Between the parts", "What stands between the parts of a file name."),
    "leave_out_unmatched": ("Leave out images of no well", "Go on without the images whose names give no well."),
    "well_source": ("Wells", "Whether the wells come from the files' own names or from a grid."),
    "experiment": ("Experiment name", "It begins the names of the images. Empty takes the file's name."),
    "workers": ("Worker threads", "Wells converted at the same time. 0 lets All-Well choose.")}
#: What a setting is where its control has a name and no help.
_WHAT_IT_IS = {
    "grid_rows": "The rows of wells that were imaged.", "grid_cols": "The columns of wells that were imaged.",
    "origin": "The well at the top left of the grid.", "direction": "Whether the wells were imaged along each row or down each column.",
    "serpentine": "Whether every second line was imaged backwards.",
    "flip_x": "Mirrors the layout All-Well suggests from the stage positions, left to right.",
    "flip_y": "Mirrors the layout All-Well suggests from the stage positions, top to bottom."}
#: How a default reads to a person where its value says little.
DEFAULT_READS = {
    "timepoint_subset": "all", "well_subset": "all", "z_plane_indices": "all", "experiment": "from the file's name",
    "fovs_per_well": "from the file", "workers": "automatic"}
ALWAYS_ASKED = "none, it is always asked"
#: Settings no converted image depends on. The two mirrors change only the layout All-Well suggests.
CHANGES_NO_IMAGE = frozenset({"workers", "flip_x", "flip_y"})
_KINDS = {bool: "checkbox", int: "number", str: "text", list[str]: "list", list[int]: "list"}
#: The most choices one setting lists.
MOST_CHOICES = 60


def _types() -> dict[str, Any]:
    """The type of each field's value, without the ``None`` of what nobody has said."""
    hints = typing.get_type_hints(ConversionSettings)
    return {name: next((a for a in typing.get_args(hint) if a is not type(None)), hint)
            if type(None) in typing.get_args(hint) else hint for name, hint in hints.items()}


def by_field(page: Mapping[str, ControlSpec]) -> dict[str, ControlSpec]:
    """The specs of a converter's *page*, by the field of the request each one is."""
    named = {FIELDS[spec_id.split("_", 1)[1]]: spec for spec_id, spec in page.items()}
    return {name: spec for name, spec in named.items() if name in _types()}


def settings_of(conversion: Any) -> Iterator[dict]:
    """Each setting of *conversion*'s format, in the request's order: ``{name, label, kind, value, default, …}``."""
    specs, unsaid = by_field(conversion.page()), ConversionSettings()
    for name, takes in _types().items():
        if name not in conversion.SETTINGS and name != "format":
            continue
        spec = specs.get(name)
        label, words = BESIDE_THE_SPECS.get(name, ("", ""))
        value, default = getattr(conversion.settings, name), getattr(unsaid, name)
        one = {"name": name, "label": spec.label if spec else label,
               "kind": "choice" if typing.get_origin(takes) is Literal else _KINDS[takes], "value": value, "default": default,
               "default_reads": DEFAULT_READS.get(name) or (ALWAYS_ASKED if default is None else None),
               "help": (spec.tooltip if spec and isinstance(spec.tooltip, str) else "") or words or _WHAT_IT_IS.get(name, "")}
        if typing.get_origin(takes) is Literal:
            labels = {o.value: o.label for o in spec.options} if spec else {}
            one["choices"] = [{"value": v, "label": labels[v]} if v in labels else v for v in typing.get_args(takes)]
            one["reads"] = labels.get(value)
        elif there := conversion.choices(name):
            one["choices"] = there[:MOST_CHOICES]
            if len(there) > MOST_CHOICES:
                one["choices_not_listed"] = len(there) - MOST_CHOICES
        if name == "z_plane_indices" and value:
            one["reads"] = f"{plane_list((i + 1 for i in value), words=False)} (the first plane is 1)"
        if why := conversion.no_use(name):
            one["not_now"] = why
        yield {key: said for key, said in one.items() if key in ("value", "default") or said}


def in_force(conversion: Any) -> list[dict]:
    """Each setting that is not at its default. All of them were given: what the files say needs no setting."""
    keep = ("name", "label", "value", "reads", "default", "default_reads")
    return [{**{key: one[key] for key in keep if key in one}, "from": "the request",
             "changes_results": one["name"] not in CHANGES_NO_IMAGE}
            for one in settings_of(conversion) if one["value"] != one["default"]]
