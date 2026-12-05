"""A page's own rules join the application sheet before it is first applied (#1385 review row D1).

A page that registered its rules (``ui.component_qss.register_pane_sheet``) from its own module did so at that
module's lazy import, the first time the page opened, and the registration re-applied the whole application sheet:
``QApplication.setStyleSheet`` re-polishes every live widget, about five seconds in a window of 3,000 widgets the
first time Image Table or Batch Export was opened. Each page's rules now live in a module its descriptor names
(``FeatureDescriptor.sheet``), imported by ``registry.register_pane_sheets`` before the sheet is built.
"""

from __future__ import annotations

import ast

import pytest

pytest.importorskip("PySide6")

from tests._repo_scan import parsed_sources, rel  # noqa: E402


def _registering_modules() -> set[str]:
    """Every module that calls ``register_pane_sheet``, as a dotted path."""
    found = set()
    for path, tree in parsed_sources():
        if rel(path) == "ui/component_qss.py":
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                fn = node.func
                name = fn.attr if isinstance(fn, ast.Attribute) else getattr(fn, "id", "")
                if name == "register_pane_sheet":
                    found.add(rel(path)[:-3].replace("/", "."))
    return found


def test_every_module_that_registers_a_pane_sheet_is_named_by_its_page():
    from review.features.registry import build_feature_registry

    named = {d.sheet for d in build_feature_registry().all() if d.sheet}
    registering = _registering_modules()
    assert registering, "no module registers a pane sheet, so this measures nothing"
    assert registering == named, (
        f"registers a pane sheet without a descriptor naming it (joins the sheet late): {sorted(registering - named)}; "
        f"named but registers nothing: {sorted(named - registering)}")


_PROBE = """
import importlib, os, sys
sys.path.insert(0, os.getcwd())
from PySide6.QtWidgets import QApplication
app = QApplication([])
from review.features.registry import register_pane_sheets
from ui import theme
register_pane_sheets()
theme.apply_app_stylesheet(app, theme.qss())
applied = []
QApplication.setStyleSheet = lambda self, sheet: applied.append(len(sheet))
for module in ("review.features.image_browser.image_table.builder_view",
               "review.features.batch_export.base_panel", "review.features.home.labels.tab_view"):
    importlib.import_module(module)
print("APPLIED", len(applied))
"""


def test_opening_the_pages_applies_the_sheet_no_more():
    """With the pages' rules registered first, importing the pages — what opening one does — sets no application
    sheet. In a fresh interpreter, because a page already imported by another test registers nothing."""
    import os
    import subprocess
    import sys

    from tests._repo_scan import REPO_ROOT

    env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    out = subprocess.run([sys.executable, "-c", _PROBE], cwd=REPO_ROOT, env=env, capture_output=True, text=True,
                         timeout=120)
    assert out.returncode == 0, out.stderr[-2000:]
    assert "APPLIED 0" in out.stdout, f"opening a page re-applied the whole application sheet: {out.stdout[-300:]}"
