#!/usr/bin/env python
"""Build All-Well's extension for Claude Desktop: ``python scripts/build_mcpb.py [folder]`` (default ``dist``).

It writes ``AllWell-<version>.mcpb``, an MCP Bundle (https://github.com/modelcontextprotocol/mcpb): a zip archive holding
the MCP server of ``agent/``, the user manual it serves and a manifest. The packages it needs are not inside. The bundle
is of the ``uv`` type, so the client installs them from ``pyproject.toml`` and ``uv.lock`` on its first start.

The same tree gives the same bytes: the files go in by name, each dated 1980 and with ``\\n`` line ends. Nothing is
signed or sent anywhere. The built file is not committed.
"""

from __future__ import annotations

import json
import sys
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from version import __version__  # noqa: E402

MANUAL = "_Docs/Markdowns/README_WellViewer.md"

#: How Claude Desktop and the README's Claude Code command start the server, up to its own flags.
START = ["run", "--frozen", "--directory"]


def manifest(version: str = __version__) -> dict:
    return {
        "manifest_version": "0.4",
        "name": "all-well",
        "display_name": "All-Well",
        "version": version,
        "description": "Work with your All-Well microscopy datasets: open, check, plot and compare them.",
        "long_description": (
            "Claude opens the All-Well datasets in the folders you choose, checks them, draws plots, compares groups of "
            "wells and shows images, all worked out by the All-Well app on this computer.\n\n"
            "**You need All-Well installed**, of the same version as this extension or newer. The first start downloads "
            "the few packages the extension needs, so it needs the internet once.\n\n"
            "**What Claude sees leaves this computer.** The numbers, names, plots and pictures an answer holds go to "
            "Claude like anything else in your conversation. The image files and tables themselves stay here.\n\n"
            "**Converting files and starting an analysis need your approval**, asked on a form. Where the app you use "
            "cannot show one, All-Well refuses to start them and says so; everything else works."),
        "author": {"name": "All-Well"},
        "server": {
            "type": "uv",
            "entry_point": "start.py",
            "mcp_config": {
                "command": "uv",
                "args": [*START, "${__dirname}", "start.py", "--allow", "${user_config.allowed_folders}",
                         "--app", "${user_config.app}"],
            },
        },
        "tools_generated": True,
        "prompts_generated": True,
        "keywords": ["microscopy", "well plates", "image analysis"],
        "compatibility": {"platforms": ["darwin", "win32", "linux"], "runtimes": {"python": ">=3.11"}},
        "user_config": {
            "allowed_folders": {
                "type": "directory",
                "title": "Folders Claude may work in",
                "description": "Claude can read everything in these folders, and can write there only what you approve or "
                               "ask it to save. It cannot open anything outside them.",
                "multiple": True,
                "required": True,
            },
            "app": {
                "type": "file",
                "title": "All-Well app",
                "description": "AllWell.app on a Mac, AllWell.exe on Windows. Leave it empty to use the one in "
                               "Applications, or on Windows in Programs, Program Files or your user folder.",
                "required": False,
            },
        },
    }


def contents() -> dict[str, bytes]:
    """Every file of the bundle by its path inside."""
    server = [REPO / "agent" / "__init__.py", REPO / "agent" / "protocol.py",
              *(REPO / "agent" / "mcp_server").glob("*.py")]
    files = {path.relative_to(REPO).as_posix(): path for path in (*server, REPO / MANUAL)}
    files |= {name: REPO / "agent" / "mcpb" / name for name in ("start.py", "pyproject.toml", "uv.lock")}
    out = {name: path.read_bytes().replace(b"\r\n", b"\n") for name, path in files.items()}
    out["manifest.json"] = (json.dumps(manifest(), indent=2, ensure_ascii=False) + "\n").encode()
    return out


def build(folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    bundle = folder / f"AllWell-{__version__}.mcpb"
    with zipfile.ZipFile(bundle, "w") as archive:
        for name, data in sorted(contents().items()):
            entry = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            entry.create_system = 3         # as on macOS and Linux, wherever this runs
            entry.external_attr = 0o644 << 16
            archive.writestr(entry, data, zipfile.ZIP_DEFLATED, compresslevel=9)
    return bundle


if __name__ == "__main__":
    print(build(Path(sys.argv[1]) if len(sys.argv) > 1 else REPO / "dist"))
