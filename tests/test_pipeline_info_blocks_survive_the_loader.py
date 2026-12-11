"""Every block the pipeline writes into ``pipeline_info.json`` that Review reads reaches ``dataset.pipeline_info``.

``review.domain.viewer_state.read_pipeline_info`` builds the dict the app holds as
``ctx.state.dataset.pipeline_info`` from a fixed list of keys, so a key it does not name is *not in the app at all*:
the reader gets ``None``, takes its "no record" branch, and every test that hand-builds ``pipeline_info`` stays
green. ``field_quality`` was left out that way — the recorded best-focus plane, Triage's field-quality and end-plane
rows, the flagged-field exclusion and Home's field-quality check were all dead in the app — and so were
``run_report`` (the incomplete-wells announcement at load) and ``run_check`` (the completeness record).

**Method.** Two lists, then an intersection.

* *What Review reads*: every ``.get("<key>")`` / ``["<key>"]`` under ``review/`` whose receiver mentions
  ``pipeline_info`` (``ctx.state.dataset.pipeline_info``, ``dataset.pipeline_info``, a parameter named
  ``pipeline_info``) or is a local assigned from an expression that does. A key written as a name
  (``FIELD_QUALITY_BLOCK``) is resolved through the pipeline's module constants. Derived on every run.
* *What the pipeline writes*: :data:`WRITTEN`, a roster, because the writers build their blocks through variables.
  It is held two ways. Each entry must still appear in the pipeline's sources (a stale entry fails), and every key
  the pipeline writes by a dict display — the ``info`` literal of ``process_microscopy.write_pipeline_info``, the
  dict handed to ``merge_into_pipeline_info`` — and ``pipeline.sidecar.USER_SIDE_BLOCKS`` must be on the roster, so
  a new block is not missed by being new.

A sidecar holding every :data:`WRITTEN` key is written to disk and loaded through ``read_pipeline_info``; each key
Review reads must come back, a block with the value written. A key that is read and deliberately not kept needs a row
in :data:`NOT_KEPT` with its reason; a row whose key is not read, or is kept, fails as stale.
"""

from __future__ import annotations

import ast
import json
from pathlib import Path

from tests._repo_scan import REPO_ROOT, parse_source, python_sources

# Top-level keys the pipeline (or a Review writer of a user-side block) puts in the sidecar, and where.
WRITTEN: dict[str, object] = {
    "schema_version": 3, "schema": "{well}_{channel}", "schema_fields": ["well", "channel"], "separator": "_",
    "well_index": 0, "channel_index": 1, "fov_index": -1, "tp_index": -1,
    "nuclear_token": "dapi", "fluor_tokens": ["gfp"], "smfish_tokens": ["cy5"],
    "available_timepoints": ["t1"], "available_fovs": ["1"],
    "segmentation_method": "stardist", "phase_token": "ph", "shape_features": ["area"],
    "qc_options": {"min_area": 3}, "execution_options": {"phase_token": "ph"},
    "cytoplasm_token": "", "min_nucleus_area_px": 20, "phase_output": "phase_tophat", "tophat_dtype": "float32",
    "nanowell": {"scheme_version": 2}, "acquisition": {"t1": {"pixel_size_um": {"x": 1.0, "y": 1.0}}},
    "tracking": {"mode": "auto"}, "z": {"handling": "best_focus", "page0_wells": ["C01"]},
    "z_previous": {"handling": "first_page"},
    "run_report": {"incomplete_wells": ["C01"], "wells": {"C01": {"groups_total": 2, "groups_covered": 1}}},
    "run_check": {"wells": {"C01": {"state": "complete"}}, "totals": {"expected": 1}},
    "field_quality": {"wells": {"C01": {"1|t1": {"best_focus_plane_index": 4}}}},
    "cell_gating": {"thresholds": {}}, "sample_definitions": {"groups": []}, "ratios": {}, "notes": {},
}

# Keys Review reads that the loader deliberately does not keep, each with the reason. Empty rows are not allowed.
NOT_KEPT: dict[str, str] = {
    "cytoplasm_token": "read only by Home > Pipeline Info, from the raw file (_raw_pipeline_info), never from "
                       "dataset.pipeline_info; the name matches the scan because the helper's name says pipeline_info.",
    "min_nucleus_area_px": "same as cytoplasm_token: Pipeline Info's own raw read.",
    "execution_options": "review.domain.channel_roles.phase_channel_token reads it as a first choice and falls back to "
                         "the top-level phase_token, which the loader keeps; Pipeline Info reads the raw file.",
    "cell_gating": "read from the sidecar file by its own loader (persistence), not through dataset.pipeline_info.",
    "sample_definitions": "read from the sidecar file by its own loader, not through dataset.pipeline_info.",
    "ratios": "read from the sidecar file by its own loader, not through dataset.pipeline_info.",
    "notes": "read from the sidecar file by its own loader, not through dataset.pipeline_info.",
}

#: Blocks whose loaded value is checked equal to the written one (the rest are normalised, so presence is checked).
BLOCKS = ("nanowell", "acquisition", "tracking", "z", "z_previous", "run_report", "run_check", "field_quality",
          "qc_options")


def _pipeline_constants() -> dict[str, str]:
    out: dict[str, str] = {}
    for path in python_sources(roots=("pipeline", "services", "util"), include_root_modules=True):
        for node in parse_source(path).body:
            if (isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant)
                    and isinstance(node.value.value, str)):
                for t in node.targets:
                    if isinstance(t, ast.Name):
                        out[t.id] = node.value.value
    return out


def reads_of_pipeline_info() -> dict[str, list[str]]:
    """Every key Review reads off ``pipeline_info``, with where (``path:line``)."""
    consts = _pipeline_constants()
    found: dict[str, list[str]] = {}
    for path in python_sources(roots=("review",), include_root_modules=False):
        tree = parse_source(path)
        for fn in [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]:
            names = {a.arg for a in fn.args.args if a.arg == "pipeline_info"}
            for n in ast.walk(fn):
                if isinstance(n, ast.Assign) and "pipeline_info" in ast.unparse(n.value):
                    names |= {t.id for t in n.targets if isinstance(t, ast.Name)}
            for n in ast.walk(fn):
                if (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                        and n.func.attr in ("get", "pop", "setdefault") and n.args):
                    recv, arg = n.func.value, n.args[0]
                elif isinstance(n, ast.Subscript):
                    recv, arg = n.value, n.slice
                else:
                    continue
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                    key = arg.value
                elif isinstance(arg, ast.Name) and arg.id in consts:
                    key = consts[arg.id]
                else:
                    continue
                if "pipeline_info" in ast.unparse(recv) or (isinstance(recv, ast.Name) and recv.id in names):
                    found.setdefault(key, []).append(f"{path.relative_to(REPO_ROOT)}:{n.lineno}")
    return found


def keys_the_pipeline_writes_by_display() -> set[str]:
    """Keys of the dict displays the pipeline writes to the sidecar, plus ``USER_SIDE_BLOCKS``."""
    from pipeline.sidecar import USER_SIDE_BLOCKS

    consts = _pipeline_constants()
    keys = set(USER_SIDE_BLOCKS)
    tree = parse_source(REPO_ROOT / "process_microscopy.py")
    for fn in ast.walk(tree):
        if isinstance(fn, ast.FunctionDef) and fn.name == "write_pipeline_info":
            for n in ast.walk(fn):
                if (isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "info" for t in n.targets)
                        and isinstance(n.value, ast.Dict)):
                    keys |= {k.value for k in n.value.keys if isinstance(k, ast.Constant)}
    for path in python_sources(roots=("pipeline",), include_root_modules=False):
        for n in ast.walk(parse_source(path)):
            if (isinstance(n, ast.Call) and getattr(n.func, "id", getattr(n.func, "attr", "")) == "merge_into_pipeline_info"
                    and len(n.args) >= 2 and isinstance(n.args[1], ast.Dict)):
                for k in n.args[1].keys:
                    if isinstance(k, ast.Constant) and isinstance(k.value, str):
                        keys.add(k.value)
                    elif isinstance(k, ast.Name) and k.id in consts:
                        keys.add(consts[k.id])
    return keys


def _loaded(tmp_path: Path) -> dict:
    from review.domain.viewer_state import read_pipeline_info

    (tmp_path / "pipeline_info.json").write_text(json.dumps(WRITTEN))
    return read_pipeline_info(tmp_path)[3]


def test_the_roster_lists_every_block_the_pipeline_writes_by_display():
    missing = sorted(keys_the_pipeline_writes_by_display() - set(WRITTEN))
    assert not missing, f"the pipeline writes {missing} into pipeline_info.json; add them to WRITTEN"


def test_every_roster_key_is_still_in_the_pipeline():
    text = "\n".join(p.read_text(encoding="utf-8") for p in python_sources(roots=("pipeline", "review"),
                                                                           include_root_modules=True))
    text += (REPO_ROOT / "process_microscopy.py").read_text(encoding="utf-8")
    stale = sorted(k for k in WRITTEN if f'"{k}"' not in text and f"'{k}'" not in text)
    assert not stale, f"WRITTEN names {stale}, which no source mentions any more"


def test_the_scan_finds_the_reads_it_is_built_on():
    reads = reads_of_pipeline_info()
    assert "field_quality" in reads and "run_check" in reads and "z" in reads, sorted(reads)


def test_every_block_the_pipeline_writes_and_review_reads_survives_the_loader(tmp_path):
    reads = reads_of_pipeline_info()
    info = _loaded(tmp_path)
    dropped = sorted(k for k in WRITTEN if k in reads and k not in NOT_KEPT and k not in info)
    assert not dropped, (f"read_pipeline_info drops {dropped}, which the pipeline writes and Review reads "
                         f"({ {k: reads[k][:2] for k in dropped} }); keep them in review/domain/viewer_state.py "
                         f"or add a NOT_KEPT row with the reason")
    for key in BLOCKS:
        if key in reads and key not in NOT_KEPT:
            assert info[key] == WRITTEN[key], key


def test_every_not_kept_row_is_live(tmp_path):
    reads = reads_of_pipeline_info()
    info = _loaded(tmp_path)
    for key, reason in NOT_KEPT.items():
        assert reason.strip(), key
        assert key in WRITTEN, f"{key} is not a written key"
    kept = sorted(k for k in NOT_KEPT if k in info and k in reads)
    unread = sorted(k for k in NOT_KEPT if k not in reads and k not in ("cell_gating", "sample_definitions",
                                                                       "ratios", "notes"))
    assert not kept, f"NOT_KEPT rows for keys the loader now keeps: {kept}"
    assert not unread, f"NOT_KEPT rows for keys Review no longer reads: {unread}"
