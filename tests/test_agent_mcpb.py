"""The extension for Claude Desktop (``scripts/build_mcpb.py``): what is in it, that it starts, and its manifest.

``tests/fixtures/mcpb-manifest-v0.4.schema.json`` is the MCPB project's own schema for the manifest version used
(https://github.com/modelcontextprotocol/mcpb, ``schemas/``), unchanged. Its check needs ``jsonschema``, which the MCP
server's environment has and the suite's has not, so it runs in the CI job ``agent``.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tomllib
import zipfile

import pytest

from scripts import build_mcpb
from tests._repo_scan import REPO_ROOT

MCPB = REPO_ROOT / "agent" / "mcpb"


@pytest.fixture
def bundle(tmp_path):
    return build_mcpb.build(tmp_path / "built")


def test_the_manifest_is_one_the_specification_allows():
    jsonschema = pytest.importorskip("jsonschema")
    schema = json.loads((REPO_ROOT / "tests" / "fixtures" / "mcpb-manifest-v0.4.schema.json").read_text())
    jsonschema.Draft7Validator(schema).validate(build_mcpb.manifest())
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.Draft7Validator(schema).validate({**build_mcpb.manifest(), "colour": "red"})


def test_the_person_is_asked_for_folders_and_the_app():
    asked = build_mcpb.manifest()["user_config"]
    assert {k: (v["type"], v.get("multiple", False), v["required"]) for k, v in asked.items()} == {
        "allowed_folders": ("directory", True, True), "app": ("file", False, False)}
    assert build_mcpb.manifest()["server"]["type"] == "uv"


def test_the_same_tree_gives_the_same_bytes(bundle, tmp_path):
    os.utime(MCPB / "start.py")
    assert build_mcpb.build(tmp_path / "again").read_bytes() == bundle.read_bytes()
    with zipfile.ZipFile(bundle) as archive:
        assert {(e.date_time, e.create_system, e.external_attr >> 16) for e in archive.infolist()} == {
            ((1980, 1, 1, 0, 0, 0), 3, 0o644)}


def test_a_checkout_with_windows_line_ends_gives_the_same_bytes(bundle, tmp_path, monkeypatch):
    there = tmp_path / "checkout"
    with zipfile.ZipFile(bundle) as archive:
        for name in set(archive.namelist()) - {"manifest.json"}:
            top = name in ("start.py", "pyproject.toml", "uv.lock")
            path = there / ("agent/mcpb" if top else "") / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(archive.read(name).replace(b"\n", b"\r\n"))
    monkeypatch.setattr(build_mcpb, "REPO", there)
    assert build_mcpb.build(tmp_path / "again").read_bytes() == bundle.read_bytes()


def test_the_bundle_holds_the_server_and_nothing_else_of_all_wells(bundle):
    with zipfile.ZipFile(bundle) as archive:
        names = archive.namelist()
        manifest = json.loads(archive.read("manifest.json"))
    server = {p.relative_to(REPO_ROOT).as_posix() for p in (REPO_ROOT / "agent" / "mcp_server").glob("*.py")}
    assert set(names) == server | {"agent/__init__.py", "agent/protocol.py", "manifest.json", "pyproject.toml", "start.py",
                                   "uv.lock", "_Docs/Markdowns/README_WellViewer.md"}
    assert manifest["server"]["entry_point"] in names
    assert bundle.name == f"AllWell-{manifest['version']}.mcpb"


def _start(bundle, tmp_path, *flags) -> subprocess.CompletedProcess:
    """Unpack the bundle and start it, with nothing installed and nothing of this repository in reach."""
    with zipfile.ZipFile(bundle) as archive:
        archive.extractall(tmp_path / "ext")
    entry = build_mcpb.manifest()["server"]["entry_point"]
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"} | {"HOME": str(tmp_path), "COLUMNS": "200"}
    return subprocess.run([sys.executable, "-S", str(tmp_path / "ext" / entry), *flags], cwd=tmp_path, env=env,
                          capture_output=True, text=True, timeout=60)


def test_it_starts_by_itself_and_without_an_app_says_what_to_do(bundle, tmp_path):
    """An option left empty reaches the server as the manifest's own placeholder: Claude Desktop's code does that."""
    args = build_mcpb.manifest()["server"]["mcp_config"]["args"]
    flags = [str(tmp_path) if a == "${user_config.allowed_folders}" else a for a in args[args.index("start.py") + 1:]]
    assert flags == ["--allow", str(tmp_path), "--app", "${user_config.app}"]
    (tmp_path / "Applications").mkdir()
    done = _start(bundle, tmp_path, *flags)
    assert done.returncode == 2 and done.stdout == ""
    said = " ".join(done.stderr.split())
    assert "no installed All-Well was found in" in said and "in Claude Desktop: the All-Well extension's settings" in said


def test_from_the_bundle_a_python_is_no_substitute_for_the_app(bundle, tmp_path):
    done = _start(bundle, tmp_path, "--allow", str(tmp_path), "--app-python", sys.executable)
    assert done.returncode == 2 and "--app-python needs All-Well's source" in done.stderr


def test_the_packages_are_those_of_the_servers_own_environment():
    wanted = [line.split("#")[0].strip() for line in (REPO_ROOT / "requirements-agent.txt").read_text().splitlines()]
    project = tomllib.loads((MCPB / "pyproject.toml").read_text())["project"]
    assert project["dependencies"] == [w for w in wanted if w]
    locked = {p["name"]: p for p in tomllib.loads((MCPB / "uv.lock").read_text())["package"]}
    assert f"mcp=={locked['mcp']['version']}" == project["dependencies"][0]
    assert int(re.match(r"2\.(\d+)", locked["pydantic"]["version"])[1]) >= 12
    away = {p["source"].get("registry") for p in locked.values()} - {None, "https://pypi.org/simple"}
    assert not away, f"packages from somewhere else than PyPI: {away}"
