"""What Review saves into ``pipeline_info.json`` is still there after the plate is run again.

A run rewrites the sidecar. ``pipeline.sidecar.USER_SIDE_BLOCKS`` names what it carries over, for a run on this computer
and for the fetch of a remote one, and the pipeline may not import ``review`` to learn what Review saves. So this file
compares the two sides:

* the rosters Review keeps of its saved blocks (provenance, the load report, analysis recipes);
* every write of the sidecar through ``update_json_atomic``, read out of the source: the block a writer stores is found
  by itself. A writer whose block is not a constant, or whose file is not the sidecar, needs a row in :data:`GENERIC`;
* every caller of ``replace_blocks`` (the agent's checked writes), whose blocks are computed: each needs a row in
  :data:`CHECKED_WRITERS` naming what it saves into the sidecar.
"""

from __future__ import annotations

import ast
import json
import subprocess
import types

import pytest

from pipeline.sidecar import PER_RUN_BLOCKS, USER_SIDE_BLOCKS
from review.domain.recipe_compute import PIPELINE_INFO, RECIPE_SCOPES
from review.domain.viewer_state import SAVED_BLOCKS
from review.persistence.provenance import STORED_AT
from services import remote_fetch
from services.remote_config import RemoteHost
from services.remote_run_state import LocalInputMode, _RemoteRun
from tests._repo_scan import parse_source, python_sources, REPO_ROOT

#: One value per block Review saves, each unlike anything a run writes.
SAVED = {
    "cell_gating": {"thresh_frac_on": {"gfp": 123.0}},
    "sample_definitions": {"schema_version": 2, "notes": "kept", "selections": []},
    "variables": {"variables": [{"name": "Dose", "values": {"A01": "10"}}]},
    "smfish_thresholds": {"cy5": 333.0},
}

#: ``update_json_atomic`` callers that store under a computed key, with why that is covered.
GENERIC = {
    "review/persistence/recipe.py": "stores the blocks of RECIPE_SCOPES, compared above",
    "review/persistence/checked_update.py": "stores what its callers hand it: CHECKED_WRITERS",
}

#: Each module that calls ``replace_blocks`` -> the sidecar blocks it saves (empty: it writes another file).
CHECKED_WRITERS: dict[str, tuple[str, ...]] = {
    "review/features/agent/cell_lists.py": (),
    "review/features/agent/save_cell_rules.py": ("cell_gating",),
    "review/features/agent/save_groups.py": ("sample_definitions",),
    "review/features/agent/save_plot.py": (),
    "review/features/agent/save_ratios.py": (),
    "review/features/home/triage/_agent_decide.py": (),
    "review/features/nanowell/_agent_save.py": (),
}


def _sources():
    for path in python_sources(include_root_modules=True):
        yield path.relative_to(REPO_ROOT).as_posix(), parse_source(path)


def _string_constants() -> dict[str, str]:
    """Module-level string names, following a name bound to another (``_KEY = SOME_KEY``)."""
    values: dict[str, ast.expr] = {
        t.id: node.value for _rel, tree in _sources() for node in tree.body
        if isinstance(node, ast.Assign) and isinstance(node.value, (ast.Constant, ast.Name))
        for t in node.targets if isinstance(t, ast.Name)}
    out: dict[str, str] = {}
    for name, value in values.items():
        seen = {name}
        while isinstance(value, ast.Name) and value.id not in seen and value.id in values:
            seen.add(value.id)
            value = values[value.id]
        if isinstance(value, ast.Constant) and isinstance(value.value, str):
            out[name] = value.value
    return out


def _calls(tree: ast.AST, name: str) -> list[ast.Call]:
    return [n for n in ast.walk(tree)
            if isinstance(n, ast.Call) and getattr(n.func, "id", getattr(n.func, "attr", None)) == name]


def _stored_keys(mutate: ast.FunctionDef, consts: dict[str, str]) -> set[str | None]:
    """The keys *mutate* stores in the document it is handed, or in a copy of it; ``None`` for a computed one."""
    docs = {mutate.args.args[0].arg}
    docs |= {t.id for n in ast.walk(mutate) if isinstance(n, ast.Assign) and isinstance(n.value, ast.Call)
             and getattr(n.value.func, "id", None) == "dict" and n.value.args
             and getattr(n.value.args[0], "id", None) in docs
             for t in n.targets if isinstance(t, ast.Name)}
    return {n.slice.value if isinstance(n.slice, ast.Constant) else consts.get(getattr(n.slice, "id", ""))
            for n in ast.walk(mutate)
            if isinstance(n, ast.Subscript) and isinstance(n.ctx, ast.Store) and getattr(n.value, "id", None) in docs}


def direct_writes(sources) -> dict[str, set[str | None]]:
    """Module -> the keys its ``update_json_atomic`` mutations store."""
    consts = _string_constants()
    found: dict[str, set[str | None]] = {}
    for rel, tree in sources:
        for call in _calls(tree, "update_json_atomic"):
            name = call.args[1].id if isinstance(call.args[1], ast.Name) else None
            mutations = [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == name]
            keys = set().union(*(_stored_keys(m, consts) for m in mutations)) if mutations else {None}
            found.setdefault(rel, set()).update(keys)
    return found


def test_every_block_review_keeps_a_roster_of_is_carried_over():
    rostered = {key for name, key in STORED_AT if name == PIPELINE_INFO} | set(SAVED_BLOCKS)
    rostered |= {key for scope in RECIPE_SCOPES for name, key in scope.blocks if name == PIPELINE_INFO}
    assert not rostered - set(USER_SIDE_BLOCKS), (
        f"Review saves {sorted(rostered - set(USER_SIDE_BLOCKS))} into pipeline_info.json and a re-run drops it: "
        "add it to pipeline.sidecar.USER_SIDE_BLOCKS")


def unlisted(writes: dict[str, set[str | None]]) -> dict[str, list]:
    """The stores of *writes* that neither the list nor a :data:`GENERIC` row covers."""
    bad = {rel: sorted(k or "<computed>" for k in keys
                       if k not in USER_SIDE_BLOCKS and k not in PER_RUN_BLOCKS and not (k is None and rel in GENERIC))
           for rel, keys in writes.items()}
    return {rel: keys for rel, keys in bad.items() if keys}


def test_every_block_a_writer_stores_is_carried_over():
    writes = direct_writes(_sources())
    assert not unlisted(writes), (
        f"stored in pipeline_info.json and dropped by a re-run: {unlisted(writes)}. Add the block to "
        "pipeline.sidecar.USER_SIDE_BLOCKS, or give the module a GENERIC row saying why not")
    assert set(GENERIC) <= set(writes), f"stale GENERIC rows: {set(GENERIC) - set(writes)}"


def test_the_scan_finds_a_new_writer_of_a_new_block():
    new = ast.parse('MY_KEY = "plate_notes"\n'
                    "def save(path):\n"
                    "    def _add(doc):\n"
                    "        merged = dict(doc)\n"
                    "        merged['brand_new'] = 1\n"
                    "        return merged\n"
                    "    update_json_atomic(path, _add)\n"
                    "def other(path):\n"
                    "    update_json_atomic(path, lambda d: d)\n")
    assert unlisted(direct_writes([("review/x.py", new)])) == {"review/x.py": ["<computed>", "brand_new"]}


def test_every_checked_writer_is_rostered_and_its_blocks_carried_over():
    callers = {rel for rel, tree in _sources() if _calls(tree, "replace_blocks")}
    assert callers == set(CHECKED_WRITERS), "say in CHECKED_WRITERS what each saves into pipeline_info.json"
    assert {k for keys in CHECKED_WRITERS.values() for k in keys} <= set(USER_SIDE_BLOCKS)


def _folder(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    (tmp_path / "in").mkdir()
    (out / "pipeline_info.json").write_text(json.dumps({**SAVED, "schema": "stale"}))
    return out


def _assert_kept(out):
    after = json.loads((out / "pipeline_info.json").read_text())
    assert {k: after.get(k) for k in SAVED} == SAVED
    assert after["schema"] != "stale", "the run's own entries are rewritten"


def test_a_run_on_this_computer_keeps_every_saved_block(tmp_path):
    import process_microscopy as pm

    out = _folder(tmp_path)
    pm.write_pipeline_info(
        out, input_dir=tmp_path / "in", filename_schema="experiment:channel:well:fov:timepoint", filename_sep="_",
        nuclear_token="NIR", fluor_tokens=["GFP"], smfish_tokens=["cy5"], segmentation_method="stardist_nuclei",
        cytoplasm_token="", min_nucleus_area_px=50)
    _assert_kept(out)


@pytest.mark.usefixtures("offline_transport")
def test_the_fetch_of_a_remote_run_keeps_every_saved_block(tmp_path, monkeypatch):
    out = _folder(tmp_path)
    run = _RemoteRun(run_id="r1", cache_key="k", remote_input_dir="/r/in", remote_output_dir="/r/out",
                     remote_pidfile="/r/pid", local_output_dir=out, local_input_mode=LocalInputMode.ZIP)
    cache = types.SimpleNamespace(_ssh_script=lambda *a, **k: subprocess.CompletedProcess([], 0, "", ""))
    verifier = remote_fetch.FetchedOutputVerifier(RemoteHost(name="t", ssh_alias="cluster"), run, cache, None)

    def _host_sidecar(src, dest, **_kw):
        if str(src).endswith("pipeline_info.json"):
            dest.write_text(json.dumps({"schema": "well:channel"}))
            return True
        return False

    monkeypatch.setattr(verifier, "_rsync_optional", _host_sidecar)
    monkeypatch.setattr(remote_fetch, "pull_nanowell_results", lambda *a, **k: ())
    verifier.verify(True, log=lambda _m: None)
    _assert_kept(out)
