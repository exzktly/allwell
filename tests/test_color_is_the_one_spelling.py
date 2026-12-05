"""What a user reads in the application spells it "Color" (ARCHITECTURE.md §8, *Seven rules*, rule 7, #1375).

The tracker's decision: one spelling in everything the interface shows — a label, a button, a menu, a tooltip, a
status line, a dialog, a figure's note. The code's identifiers, its comments and the documents keep whatever
spelling they have; the rule is about the interface. A site is "colour" in any form (Colour, colours, coloured,
colouring) in any string the code holds, outside a docstring and a style sheet's comment: words reach the screen
through a ``ControlSpec``'s label, a ``place=`` section name, a figure's ``ax.text``, an exception's message and a
log line as well as through the widget calls, and a guard that read only the widget calls and the ``…_TIP`` /
``…_TEXT`` constants missed 102 sites that way (UX review U10) — "Colour & split" on Plotting's band beside a
Properties section named "Colours", in the one app. A string with no space that is lower case, digits, ``_``, ``/``
and ``.``, or an object name in camel case, is a key — a state field, a settings path, a widget's name — not words, and is not read: renaming one would orphan what
was saved under it.
"""

from __future__ import annotations

import ast
import re

from tests import test_labels_are_sentence_case as _labels
from tests._design_scan import call_name, count_sites
from tests._repo_scan import parse_source, python_sources, rel

_COLOUR = re.compile(r"colour", re.IGNORECASE)
_SHOWN = {"setToolTip", "setStatusTip", "setWhatsThis", "addItem", "addItems", "insertItem", "setItemText",
          "setPlaceholderText", "setWindowTitle", "setTitle", "addTab", "setTabText", "setTabToolTip",
          "information", "warning", "critical", "question", "set_status", "showMessage"}
_WORDS_CONSTANT = re.compile(r"(_TIP|_TOOLTIP|_HELP|_TEXT)S?$")


_KEY = re.compile(r"^[a-z0-9_/.]+$")
#: An object name or a class-style key ("ImageTableColourKey", "ColourPage:"): a lower-case letter before a capital.
_CAMEL = re.compile(r"[a-z][A-Z]")


def _is_words(value: str) -> bool:
    if not _COLOUR.search(value):
        return False
    if " " in value:
        return True
    return not ("_" in value or _KEY.match(value) or _CAMEL.search(value))


def _docstrings(tree: ast.Module) -> set[int]:
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                out.add(id(first.value))
    return out


def find(_path: str, tree: ast.Module):
    docs = _docstrings(tree)
    for node in ast.walk(tree):
        # A style sheet's comment (``/* … */``) is read by no one but the next maintainer.
        if (isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs
                and "/*" not in node.value and _is_words(node.value)):
            yield node


def _find_in_widget_calls(_path: str, tree: ast.Module):
    """The narrower reading this guard began with: strings handed to a widget's text or tooltip, and the
    ``…_TIP`` / ``…_TEXT`` constants. :func:`find` reads every string, which includes all of these."""
    takers = _SHOWN | set(_labels.TEXT_ARG) | set(_labels.HELPERS)
    for node in ast.walk(tree):
        roots = []
        if isinstance(node, ast.Call) and call_name(node) in takers:
            roots = list(node.args) + [k.value for k in node.keywords]
        elif isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and _WORDS_CONSTANT.search(t.id) for t in node.targets):
            roots = [node.value]
        for root in roots:
            for n in ast.walk(root):
                if isinstance(n, ast.Constant) and isinstance(n.value, str) and _is_words(n.value):
                    yield n


def _seen():
    sources = list(python_sources())
    _labels.HELPERS.clear()
    _labels.HELPERS.update(_labels.text_helpers(parse_source(path) for path in sources))
    return count_sites(find, sources, rel)


def test_the_interface_spells_it_color():
    seen = _seen()
    assert not seen, ('write "color" in what the interface shows (ARCHITECTURE.md §8, *Seven rules*, rule 7):\n  '
                      + "\n  ".join(f"{path}: {n}" for path, n in sorted(seen.items())))


def test_a_key_is_not_words():
    assert _is_words("Colour map") and _is_words("the colours") and not _is_words("colour_limits")
    assert _is_words("Colours") and _is_words("Recolour") and not _is_words("colour")
    assert not _is_words("segmentation/colour/") and not _is_words("ImageTableColourKey")
