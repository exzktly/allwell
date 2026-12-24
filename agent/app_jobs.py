"""An agent's request, and the same work as the app's own Job Queue writes it down.

A recipe is the app's (``services/job_recipes.py``): a chain of queue entries with its input taken out. So a job keeps, beside
its own instructions, the entry a person's window would have made for it, which is what a recipe is saved from. The other way,
:func:`request_of` turns a recipe's step into the request an agent would have made itself. It then goes through that
request's own plan, and everything that refuses is met there.

**What a step asks for and a request cannot say is refused by name, never left out.** That is how an in-place mode, a repair
nobody has seen, or a setting of the Analyze form that an agent is not offered is kept from coming in with a stored recipe.
"""

from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Any

from agent import protocol as P
from agent.protocol import Refused
from services.job_kinds import KIND_LABEL
from services.run_spec import RunSpec
from util.channel_roles import LABELFREE_METHODS
from util.schema import DEFAULT_SEP

_KIND_OF = {"czi": "czi_import", "nd2": "nd2_import", "ome_tiff": "ome_import", "loose_images": "import_loose"}
_FORMAT_OF = {kind: name for name, kind in _KIND_OF.items()}


# ── what a job is in the app's queue ────────────────────────────────────────

def of_conversion(kind: str, source: Path, dest: Path, params: Any) -> dict:
    spec = {"source": str(source), "destination": str(dest)}
    if kind == "loose_images":
        spec |= {"in_place": False, "filename_schema": params.filename_schema, "filename_sep": params.filename_separator}
    else:
        spec["params"] = {k: list(v) if isinstance(v, tuple) else v for k, v in dataclasses.asdict(params).items()}
    return {"kind": _KIND_OF[kind], "spec": spec}


def of_change(tool: str, request: Any) -> dict | None:
    """``None`` for a repair: it is for one dataset, as it was that day."""
    if tool == "subset":
        spec = {"source": request.source, "destination": request.destination, "wells": request.wells,
                "timepoint_labels": request.timepoints, "fovs": request.fovs, "channels": request.channels,
                "plane_indices": request.z_plane_indices, "schema": request.filename_schema or "",
                "separator": request.filename_separator or DEFAULT_SEP, "in_place": request.in_place}
    elif tool == "concatenate":
        spec = {"dataset1": request.dataset1, "dataset2": request.dataset2, "destination": request.destination,
                "gap": request.gap or "", "in_place": request.in_place}
    elif tool == "merge_plates":
        spec = {"dataset1": request.dataset1, "dataset2": request.dataset2, "destination": request.destination,
                "remap_enabled": request.dataset2_first_well is not None, "remap_origin": request.dataset2_first_well or ""}
    else:
        return None
    return {"kind": tool, "spec": spec}


def of_run(spec: RunSpec) -> dict:
    return {"kind": "analyze", "spec": spec.to_json()}


#: The spec's keys for the datasets a kind reads.
READS = {"subset": ("source",), "concatenate": ("dataset1", "dataset2"), "merge_plates": ("dataset1", "dataset2"),
         "analyze": ("opts.raw",)}


# ── what a recipe's step is as a request ────────────────────────────────────

@dataclasses.dataclass(frozen=True)
class Step:
    """One request, by the method that plans it, and what of the step has to be found again in that plan."""

    method: str
    request: Any
    #: The Analyze options the step names. The plan's own have to be the same.
    opts: dict = dataclasses.field(default_factory=dict)


def _refuse(kind: str, why: str) -> None:
    raise Refused(f"The step \"{KIND_LABEL.get(kind, kind)}\" of this recipe cannot be done by an agent: {why} The person can run "
                  "the recipe in All-Well, on the Job Queue page.")


def refuse_in_place(kind: str, spec: dict) -> None:
    """A stored step that changes raw archives is refused for a recipe and a watch, whatever an agent may ask for by itself."""
    if spec.get("in_place"):
        _refuse(kind, "it works in place, which changes raw image files. That is never a step of other work: it needs an "
                      "approval of its own, from someone who sees what will change.")


def request_of(kind: str, spec: dict, after: list[str]) -> Step:
    """The request for a step whose folders are filled in; *after* are the jobs that make what it reads."""
    refuse_in_place(kind, spec)
    if kind in _FORMAT_OF:
        if after:
            _refuse(kind, "it converts what another step makes, and an agent's conversion starts from files that are there.")
        return Step("plan_conversion", P.PlanConversion(spec["source"], spec["destination"], _conversion(kind, spec)))
    if kind == "subset":
        return Step("plan_subset", P.PlanSubset(
            spec["source"], spec["destination"], wells=spec.get("wells"), timepoints=spec.get("timepoint_labels"),
            fovs=spec.get("fovs"), channels=spec.get("channels"), z_plane_indices=spec.get("plane_indices"),
            filename_schema=spec.get("schema") or None,
            filename_separator=spec.get("separator") if spec.get("schema") else None, after_jobs=after))
    if kind == "concatenate":
        return Step("plan_concatenate", P.PlanConcatenate(
            spec["dataset1"], spec["dataset2"], spec["destination"], gap=spec.get("gap") or None, after_jobs=after))
    if kind == "merge_plates":
        return Step("plan_merge_plates", P.PlanMergePlates(
            spec["dataset1"], spec["dataset2"], spec["destination"],
            dataset2_first_well=(spec.get("remap_origin") or None) if spec.get("remap_enabled") else None, after_jobs=after))
    if kind == "analyze":
        return _run(spec, after)
    if kind == "validate":
        _refuse(kind, "it would repair what is found without anyone having seen it." if spec.get("apply_repair") else
                "a check has no answer to wait for here. validate_dataset makes the same check when the rest is done.")
    _refuse(kind, "an agent sets a watch with plan_watch, which takes the recipe's other steps." if kind == "watch_folder" else
            "this version does not know it.")


def _conversion(kind: str, spec: dict) -> P.ConversionSettings:
    if kind == "import_loose":
        return P.ConversionSettings(format="loose_images", filename_schema=spec.get("filename_schema") or None,
                                    filename_separator=spec.get("filename_sep") or None)
    given, known = dict(spec.get("params") or {}), {f.name for f in dataclasses.fields(P.ConversionSettings)}
    if given.get("well_source") == "file" or given.get("well_order"):
        # The form keeps the grid it showed last. With wells from elsewhere it means nothing, and would be refused.
        given = {k: v for k, v in given.items() if k not in ("grid_rows", "grid_cols", "origin", "direction", "serpentine")}
    if given.get("z_import") is None:
        given.pop("z_import", None)
    unknown = sorted(k for k, v in given.items() if k not in known and v)
    if unknown:
        _refuse(kind, f"it sets {', '.join(unknown)}, which an agent's conversion cannot.")
    return P.read_params(P.ConversionSettings, {"format": _FORMAT_OF[kind], **{k: v for k, v in given.items() if k in known}})


#: Where a request's setting is in the Analyze options, for those that are numbers typed into a box.
_BOXES = {"nucleus_diameter_um": "expected_nucleus_um", "cell_diameter_px": "cellpose_diameter",
          "min_nucleus_area_px": "min_nucleus_area_px", "cell_diameter_um": "nanowell_cell_diameter_um",
          "tile_overlap_percent": "nanowell_overlap_percent", "pixel_size_um": "nanowell_pixel_size_um"}
_USED_WITH = {"nucleus_diameter_um": "classical_threshold", "min_nucleus_area_px": "stardist_seeded_watershed_cell",
              "cell_diameter_px": "cellpose"}
#: Options that say where a run reads or how the queue starts it, or that a plan settles by itself, and not what is measured.
_NOT_COMPARED = frozenset({
    "raw", "filename_schema", "filename_sep", "force", "force_wells", "incremental", "fluor_tokens", "nuclear_token", "phase_token",
    "z_handling", "scratch_dir", "compress_input_well_folders", "compress_output_well_folders", "workers", "tf_threads",
    "remote_batch_size", "remote_upload_ahead"})


def _run(spec: dict, after: list[str]) -> Step:
    opts = dict(spec.get("opts") or {})
    if opts.get("force") or opts.get("incremental") or opts.get("force_wells"):
        _refuse("analyze", "it changes results that are there already. Plan such a run with plan_run.")
    from analyze.agent_run_settings import fresh_state, options_of

    untouched = options_of(fresh_state(), 1)
    nanowell, method = opts.get("nanowell_format") or None, opts.get("segmentation_method")
    boxes = {name: opts.get(option) for name, option in _BOXES.items()
             if opts.get(option) not in ("", None, untouched.get(option)) and (bool(nanowell) == option.startswith("nanowell_"))
             and (name not in _USED_WITH or str(method).startswith(_USED_WITH[name]))}
    settings = P.read_params(P.RunSettings, {
        "plate": "nanowell" if nanowell else "ordinary", "nanowell_format": nanowell,
        "segmentation_method": None if nanowell else method,
        "segmentation_channel": None if method in LABELFREE_METHODS else opts.get("nuclear_token") or None,
        "cytoplasm_channel": opts.get("cytoplasm_token") or None,
        "wells": opts.get("only_wells") or None, "z_handling": opts.get("z_handling") or None,
        **({"tile_grid": opts["nanowell_grid"], "scan_order": opts.get("nanowell_scan") or None}
           if nanowell and opts.get("nanowell_grid") else {}),
        **{name: int(value) if name == "min_nucleus_area_px" else float(value) for name, value in boxes.items()}})
    compared = {k: v for k, v in opts.items() if k not in _NOT_COMPARED}
    if spec.get("auto_detect") is False:
        # The person chose these on the form, and the app would not read them from the input again.
        settings = dataclasses.replace(settings, channels=list(opts.get("fluor_tokens") or []) or None)
        compared |= {k: opts[k] for k in ("filename_schema", "filename_sep") if opts.get(k)}
    where = str(spec.get("remote_name") or "").strip() or "this computer"
    raw = str(opts.get("raw") or "")
    return Step("plan_run", P.PlanRun(path=None if after else raw, after_job=after[0] if after else None, settings=settings,
                                      run_on=where), compared)


def refuse_other_options(asked: dict, planned: dict) -> None:
    """Refuse a run whose recipe names an option that an agent's run would have another value for, naming each."""
    def same(a: object, b: object) -> bool:
        if a == b or (a in ("", None, [], False) and b in ("", None, [], False)) or str(a) == str(b):
            return True
        try:
            return float(str(a)) == float(str(b))       # typed into a box: 15 and 15.0
        except ValueError:
            return False

    other = [f"{name} {value!r} (it would be {planned.get(name)!r})" for name, value in sorted(asked.items())
             if not same(value, planned.get(name))]
    if other:
        _refuse("analyze", f"it was saved with settings an agent cannot give a run: {', '.join(other)}.")
