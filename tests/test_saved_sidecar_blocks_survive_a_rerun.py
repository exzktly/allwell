"""What Review saves into ``pipeline_info.json`` is still there after the plate is run again.

A run rewrites the sidecar. ``pipeline.sidecar.USER_SIDE_BLOCKS`` names what it carries over, for a run on this computer
and for the fetch of a remote one, and the pipeline may not import ``review`` to learn what Review saves. So this file
compares the two sides:

* the rosters Review keeps of its saved blocks (provenance, the load report, analysis recipes);
* every call of ``update_json_atomic``, read out of the source. A mutation's ``doc["key"] = ...`` stores (in the
  document, or a ``dict(doc)`` of it) are compared with the list. A mutation with no such store, whatever it does instead,
  fails unless :data:`REMOVES` says it only removes; a store under a computed key needs a :data:`GENERIC` row. A mutation
  that stores one listed key that way and adds another by a different spelling is not seen;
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
from services.remote_fetch_sidecar import fetch_over_sidecar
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

#: Mutations that store nothing, ``(module, function)``, with why.
REMOVES = {
    ("review/persistence/smfish.py", "_drop_block"): "Reset takes the spot thresholds out of the sidecar",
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


def _local_names(tree: ast.AST, name: str) -> set[str]:
    """What the function *name* is called in a module: its own name and every ``import ... as`` of it."""
    return {name} | {a.asname for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)
                     for a in n.names if a.name == name and a.asname}


def _calls(tree: ast.AST, name: str) -> list[ast.Call]:
    names = _local_names(tree, name)
    return [n for n in ast.walk(tree)
            if isinstance(n, ast.Call) and getattr(n.func, "id", getattr(n.func, "attr", None)) in names]


def _constant(trees: dict[str, ast.AST], rel: str, name: str, seen: frozenset = frozenset()) -> str | None:
    """The string *name* stands for in module *rel*: assigned there, else imported into it."""
    if (rel, name) in seen or rel not in trees:
        return None
    seen |= {(rel, name)}
    for node in trees[rel].body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", None) == name for t in node.targets):
            if isinstance(node.value, ast.Name):
                return _constant(trees, rel, node.value.id, seen)
            value = getattr(node.value, "value", None)
            return value if isinstance(value, str) else None
    for node in ast.walk(trees[rel]):
        if isinstance(node, ast.ImportFrom) and node.module and not node.level:
            for alias in node.names:
                if (alias.asname or alias.name) == name:
                    return _constant(trees, node.module.replace(".", "/") + ".py", alias.name, seen)
    return None


def _stored_keys(mutate: ast.FunctionDef, constant) -> set[str | None]:
    """The keys *mutate* stores by subscript in the document it is handed, or in a ``dict`` of it; ``None`` for a
    computed one."""
    docs = {mutate.args.args[0].arg}
    docs |= {t.id for n in ast.walk(mutate) if isinstance(n, ast.Assign) and isinstance(n.value, ast.Call)
             and getattr(n.value.func, "id", None) == "dict" and n.value.args
             and getattr(n.value.args[0], "id", None) in docs
             for t in n.targets if isinstance(t, ast.Name)}
    return {n.slice.value if isinstance(n.slice, ast.Constant) else constant(getattr(n.slice, "id", ""))
            for n in ast.walk(mutate)
            if isinstance(n, ast.Subscript) and isinstance(n.ctx, ast.Store) and getattr(n.value, "id", None) in docs}


def direct_writes(given) -> tuple[dict[str, set[str | None]], set[tuple[str, str]]]:
    """``(module -> the keys its mutations store, the mutations that store none)`` over the *given* modules."""
    trees = {**dict(_sources()), **dict(given)}
    found: dict[str, set[str | None]] = {}
    storeless: set[tuple[str, str]] = set()
    for rel, tree in given:
        for call in _calls(tree, "update_json_atomic"):
            passed = call.args[1] if len(call.args) > 1 else next((k.value for k in call.keywords if k.arg == "mutate"), None)
            name = getattr(passed, "id", None)
            keys = found.setdefault(rel, set())
            mutations = [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == name]
            if not mutations:
                keys.add(None)
            for mutate in mutations:
                stored = _stored_keys(mutate, lambda key, rel=rel: _constant(trees, rel, key))
                keys |= stored
                if not stored:
                    storeless.add((rel, mutate.name))
    return found, storeless


def test_every_block_review_keeps_a_roster_of_is_carried_over():
    rostered = {key for name, key in STORED_AT if name == PIPELINE_INFO} | set(SAVED_BLOCKS)
    rostered |= {key for scope in RECIPE_SCOPES for name, key in scope.blocks if name == PIPELINE_INFO}
    assert not rostered - set(USER_SIDE_BLOCKS), (
        f"Review saves {sorted(rostered - set(USER_SIDE_BLOCKS))} into pipeline_info.json and a re-run drops it: "
        "add it to pipeline.sidecar.USER_SIDE_BLOCKS")


def unlisted(writes: tuple[dict[str, set[str | None]], set[tuple[str, str]]]) -> dict[str, list]:
    """What of :func:`direct_writes` neither the list nor a :data:`GENERIC` or :data:`REMOVES` row covers."""
    keys_of, storeless = writes
    bad = {rel: sorted(k or "<computed>" for k in keys
                       if k not in USER_SIDE_BLOCKS and k not in PER_RUN_BLOCKS and not (k is None and rel in GENERIC))
           for rel, keys in keys_of.items()}
    for rel, name in sorted(storeless - set(REMOVES)):
        bad[rel] = [*bad.get(rel, []), f"<{name} stores no key>"]
    return {rel: keys for rel, keys in bad.items() if keys}


def test_every_block_a_writer_stores_is_carried_over():
    writes = direct_writes(list(_sources()))
    assert not unlisted(writes), (
        f"possibly stored in pipeline_info.json and dropped by a re-run: {unlisted(writes)}. Add the block to "
        "pipeline.sidecar.USER_SIDE_BLOCKS and store it as doc[KEY], or give a GENERIC or REMOVES row saying why not")
    assert set(GENERIC) <= set(writes[0]), f"stale GENERIC rows: {set(GENERIC) - set(writes[0])}"
    assert set(REMOVES) <= writes[1], f"stale REMOVES rows: {set(REMOVES) - writes[1]}"


#: ``(the import, the mutation's body, what the scan makes of it)``.
SPELLINGS = [
    ("", "doc['brand_new'] = 1", ["brand_new"]),
    ("", "merged = dict(doc)\n        merged['brand_new'] = 1", ["brand_new"]),
    ("", "doc.update(brand_new=1)", ["<_add stores no key>"]),
    ("", "return {**doc, 'brand_new': 1}", ["<_add stores no key>"]),
    ("", "doc.setdefault('brand_new', 1)", ["<_add stores no key>"]),
    ("", "out = doc.copy()\n        out['brand_new'] = 1", ["<_add stores no key>"]),
    ("", "out: dict = dict(doc)\n        out['brand_new'] = 1", ["<_add stores no key>"]),
    # A name two modules give two values: the one this module imports is meant, and its own comes before an import.
    ("from review.persistence.sample_variables import BLOCK_KEY", "doc[BLOCK_KEY] = 1", []),
    ("from review.persistence.sample_variables import BLOCK_KEY\nBLOCK_KEY = 'brand_new'", "doc[BLOCK_KEY] = 1",
     ["brand_new"]),
    ("from review.persistence.sample_variables import BLOCK_KEY as K", "doc[K] = 1", []),
]


@pytest.mark.parametrize(("head", "body", "found"), SPELLINGS)
def test_the_scan_finds_a_new_writer_however_it_is_spelled(head, body, found):
    new = ast.parse(f"{head}\ndef save(path):\n    def _add(doc):\n        {body}\n    update_json_atomic(path, _add)\n")
    assert unlisted(direct_writes([("review/x.py", new)])).get("review/x.py", []) == found


@pytest.mark.parametrize("call", [
    "from review.persistence._io import update_json_atomic as put\n    put(path, _add)",
    "update_json_atomic(path, mutate=_add)",
])
def test_the_scan_follows_an_alias_and_a_keyword(call):
    new = ast.parse(f"def save(path):\n    def _add(doc):\n        doc['brand_new'] = 1\n    {call}\n")
    assert unlisted(direct_writes([("review/x.py", new)])) == {"review/x.py": ["brand_new"]}


def test_a_mutation_that_is_not_a_named_function_is_computed():
    new = ast.parse("update_json_atomic(path, lambda d: d)\n")
    assert unlisted(direct_writes([("review/x.py", new)])) == {"review/x.py": ["<computed>"]}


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


@pytest.mark.usefixtures("offline_transport")
def test_a_save_made_while_the_sidecar_is_on_its_way_is_kept(tmp_path, monkeypatch):
    out = _folder(tmp_path)
    run = _RemoteRun(run_id="r1", cache_key="k", remote_input_dir="/r/in", remote_output_dir="/r/out",
                     remote_pidfile="/r/pid", local_output_dir=out, local_input_mode=LocalInputMode.ZIP)
    cache = types.SimpleNamespace(_ssh_script=lambda *a, **k: subprocess.CompletedProcess([], 0, "", ""))
    verifier = remote_fetch.FetchedOutputVerifier(RemoteHost(name="t", ssh_alias="cluster"), run, cache, None)
    saved_meanwhile = {"version": 1, "variables": [], "assignments": {"saved": "meanwhile"}}

    def _host_sidecar(src, dest, **_kw):
        if str(src).endswith("pipeline_info.json"):
            local = json.loads((out / "pipeline_info.json").read_text())        # Review saves during the download
            (out / "pipeline_info.json").write_text(json.dumps({**local, "variables": saved_meanwhile}))
            dest.write_text(json.dumps({"schema": "well:channel"}))
            return True
        return False

    monkeypatch.setattr(verifier, "_rsync_optional", _host_sidecar)
    monkeypatch.setattr(remote_fetch, "pull_nanowell_results", lambda *a, **k: ())
    verifier.verify(True, log=lambda _m: None)

    after = json.loads((out / "pipeline_info.json").read_text())
    assert after["variables"] == saved_meanwhile and after["schema"] != "stale"
    assert sorted(p.name for p in out.iterdir() if "pipeline_info" in p.name) == ["pipeline_info.json"]


@pytest.mark.usefixtures("offline_transport")
def test_a_sidecar_that_did_not_arrive_whole_is_not_put_in_place(tmp_path):
    info = tmp_path / "pipeline_info.json"
    info.write_text('{"schema": "local"}')

    def _cut_off(dest):
        dest.write_text('{"sch')
        return False

    _prior, pulled = fetch_over_sidecar(info, _cut_off)

    assert not pulled and info.read_text() == '{"schema": "local"}'
    assert sorted(p.name for p in tmp_path.iterdir()) == ["pipeline_info.json"]
