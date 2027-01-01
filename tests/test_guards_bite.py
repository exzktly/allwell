"""Every AST guard is shown catching a violation, and clearing a clean file.

`scripts/prove_guard.sh` proves a guard the day it is written, by watching it
fail on a base branch that still violates the rule. That proof cannot live in
CI: once the fix merges, the rule *holds* on the base and the script correctly
reports "passed on the base" forever after. So the authoring-time proof expires,
and nothing afterwards ever demonstrates that these guards still bite.

This is the durable half. Each case hands a guard a synthetic file containing
the violation it exists to prevent and asserts it fires, then hands it a clean
one and asserts it does not. Both directions matter: a guard that fails on
everything would pass a test that only checks the first half, and a guard whose
scan silently walks past its input would pass one that only checks the second.

The violations are not invented. Every one is a shape that either shipped in
this repository or was demonstrated to slip past an earlier version of the
guard — the conditional `setFrameShape`, the aliased `QFrame`, the wrapped pixel
literal, the `[0-9]` spelling of `\\d`, the roster with a non-card string mixed
in. Reproducing them here is what stops a future simplification of a guard from
quietly reopening the hole.
"""

from __future__ import annotations

import ast
import importlib
from pathlib import Path

import shutil

import pytest
from tests._repo_scan import parse_source

_REPO_ROOT = Path(__file__).resolve().parents[1]


def _write(tmp_path: Path, name: str, body: str) -> Path:
    path = tmp_path / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body)
    return path


def _run_scan(monkeypatch, module_name: str, test_name: str, files: list[Path]):
    """Point *module*'s scan at *files* and run one of its tests.

    Returns the `AssertionError` it raised, or `None` if it passed. The guards
    reach the tree through `tests._repo_scan.python_sources`, imported into
    their own namespace, so replacing that one attribute redirects the scan
    without touching the rule itself. `rel` goes with it: it renders a path
    relative to the repo root, and a temp file is not under it.
    """
    module = importlib.import_module(module_name)
    monkeypatch.setattr(module, "python_sources", lambda **kw: list(files), raising=False)
    for attr in ("rel", "_rel"):
        if hasattr(module, attr):
            monkeypatch.setattr(module, attr, lambda p: str(p), raising=False)
    try:
        getattr(module, test_name)()
    except AssertionError as exc:
        return exc
    return None


def _run_rooted_scan(monkeypatch, module_name: str, test_name: str, root: Path,
                     extra: dict | None = None):
    """The same, for the two guards that walk from `REPO_ROOT` themselves."""
    module = importlib.import_module(module_name)
    monkeypatch.setattr(module, "REPO_ROOT", root, raising=False)
    for name, value in (extra or {}).items():
        monkeypatch.setattr(module, name, value, raising=False)
    try:
        getattr(module, test_name)()
    except AssertionError as exc:
        return exc
    return None


# ── dividers ────────────────────────────────────────────────────────────────

DIVIDER_VIOLATIONS = {
    "plain": "def build(p):\n    f = QFrame(p)\n    f.setFrameShape(QFrame.HLine)\n",
    # Batch Export's split rule picks its shape at run time; the first version
    # of the scan only understood a plain attribute argument.
    "conditional": ("def build(p, stack):\n    f = QFrame(p)\n"
                    "    f.setFrameShape(QFrame.HLine if stack else QFrame.VLine)\n"),
    # `QFrame` is imported under an alias in home/groups/tab_view.py.
    "aliased": "def build(p):\n    f = _QFrame(p)\n    f.setFrameShape(_QFrame.HLine)\n",
    # The shape and the shadow OR'd into setFrameStyle is the same act.
    "frame_style": "def build(p):\n    f = QFrame(p)\n    f.setFrameStyle(QFrame.HLine | QFrame.Plain)\n",
}


@pytest.mark.parametrize("shape", sorted(DIVIDER_VIOLATIONS))
def test_divider_guard_catches_an_unnamed_frame(tmp_path, monkeypatch, shape):
    bad = _write(tmp_path, "bad_divider.py", DIVIDER_VIOLATIONS[shape])
    exc = _run_scan(monkeypatch, "tests.test_divider_naming",
                    "test_no_unnamed_divider_frames", [bad])
    assert exc is not None, f"the {shape} divider violation went uncaught"
    assert "bad_divider.py" in str(exc)


def test_divider_guard_clears_a_named_frame(tmp_path, monkeypatch):
    good = _write(tmp_path, "good_divider.py",
                  'def build(p):\n    f = QFrame(p)\n'
                  '    f.setObjectName("Separator")\n'
                  '    f.setFrameShape(QFrame.HLine)\n')
    assert _run_scan(monkeypatch, "tests.test_divider_naming",
                     "test_no_unnamed_divider_frames", [good]) is None


# ── rcParams ────────────────────────────────────────────────────────────────

RC_VIOLATIONS = {
    # How Save figure, the batch writer and the clipboard each entered one before the lock.
    "aliased": "import matplotlib as _mpl\n\ndef save(fig):\n    with _mpl.rc_context({}):\n        fig.savefig('x')\n",
    "plain": "import matplotlib\n\ndef save(fig):\n    with matplotlib.rc_context({}):\n        fig.savefig('x')\n",
    "pyplot": "import matplotlib.pyplot as plt\n\ndef save(fig):\n    with plt.rc_context({}):\n        fig.savefig('x')\n",
}


@pytest.mark.parametrize("shape", sorted(RC_VIOLATIONS))
def test_rc_context_guard_catches_an_unlocked_context(tmp_path, monkeypatch, shape):
    bad = _write(tmp_path, "bad_rc.py", RC_VIOLATIONS[shape])
    exc = _run_scan(monkeypatch, "tests.test_rc_context_is_locked",
                    "test_no_save_enters_rc_context_except_through_the_lock", [bad])
    assert exc is not None and "bad_rc.py" in str(exc), f"the {shape} rc_context went uncaught"


def test_rc_context_guard_clears_the_locked_one(tmp_path, monkeypatch):
    good = _write(tmp_path, "good_rc.py",
                  "from widgets.rc_lock import rc_overrides\n\ndef save(fig):\n"
                  "    with rc_overrides({}):\n        fig.savefig('x')\n")
    assert _run_scan(monkeypatch, "tests.test_rc_context_is_locked",
                     "test_no_save_enters_rc_context_except_through_the_lock", [good]) is None


VECTOR_SAVE_VIOLATIONS = {
    # The image table's Export…: the format comes from the file name the user chose.
    "format_from_a_variable": "def save(fig, out, fmt):\n    fig.savefig(out, format=fmt)\n",
    # The cell inspector's picture: an SVG literal, written beside a locked-looking PNG.
    "svg_literal": "def save(fig, buf):\n    fig.savefig(buf, format='png')\n    fig.savefig(buf, format='svg')\n",
    # The Saved Plots report: a PdfPages page, no format at all.
    "pdfpages": "def page(pdf, fig):\n    pdf.savefig(fig)\n",
    # A lock taken around something else, the save beside it rather than inside.
    "beside_the_lock": ("from widgets.rc_lock import rc_overrides\n\ndef save(fig, out):\n"
                        "    with rc_overrides():\n        pass\n    fig.savefig(out, format='svg')\n"),
}


@pytest.mark.parametrize("shape", sorted(VECTOR_SAVE_VIOLATIONS))
def test_vector_save_guard_catches_an_unlocked_save(tmp_path, monkeypatch, shape):
    bad = _write(tmp_path, "bad_save.py", VECTOR_SAVE_VIOLATIONS[shape])
    exc = _run_scan(monkeypatch, "tests.test_rc_context_is_locked",
                    "test_every_save_that_may_write_a_vector_format_holds_the_lock", [bad])
    assert exc is not None and "bad_save.py" in str(exc), f"the {shape} save went uncaught"


def test_vector_save_guard_clears_a_locked_save_and_a_png(tmp_path, monkeypatch):
    good = _write(tmp_path, "good_save.py",
                  "from widgets.rc_lock import rc_overrides as locked_rc\n\ndef save(fig, out, fmt):\n"
                  "    fig.savefig(out, format='png', dpi=300)\n"
                  "    with locked_rc({'svg.fonttype': 'none'}):\n        fig.savefig(out, format=fmt)\n")
    assert _run_scan(monkeypatch, "tests.test_rc_context_is_locked",
                     "test_every_save_that_may_write_a_vector_format_holds_the_lock", [good]) is None


# ── colours and pixel sizes ─────────────────────────────────────────────────

def test_colour_guard_catches_an_inline_hex(tmp_path, monkeypatch):
    bad = _write(tmp_path, "bad_colour.py", 'ACCENT = "#FF6B35"\n')
    exc = _run_scan(monkeypatch, "tests.test_hardcoded_tokens",
                    "test_no_inline_hex_colours", [bad])
    assert exc is not None and "bad_colour.py" in str(exc)


def test_colour_guard_clears_a_token_read(tmp_path, monkeypatch):
    good = _write(tmp_path, "good_colour.py", "ACCENT = theme.Colors.accent\n")
    assert _run_scan(monkeypatch, "tests.test_hardcoded_tokens",
                     "test_no_inline_hex_colours", [good]) is None


EMBEDDED_HEX_VIOLATIONS = {
    # The two that shipped in analyze/remote_dialog.py: a hex inside a longer
    # f-string, which the whole-literal `^…$` match walked straight past.
    "fstring": ('def paint(lbl, alias):\n'
                '    lbl.setText(f"<span style=\'color: #4caf50;\'>ok {alias}</span>")\n'),
    "plain": 'STYLE = "QLabel { color: #e57373; }"\n',
    "qss_block": ('def qss():\n'
                  '    return """\n    QFrame { background: #1A2230; }\n    """\n'),
}


@pytest.mark.parametrize("shape", sorted(EMBEDDED_HEX_VIOLATIONS))
def test_colour_guard_catches_a_hex_embedded_in_a_longer_string(
        tmp_path, monkeypatch, shape):
    bad = _write(tmp_path, "bad_embedded.py", EMBEDDED_HEX_VIOLATIONS[shape])
    exc = _run_scan(monkeypatch, "tests.test_hardcoded_tokens",
                    "test_no_inline_hex_colours", [bad])
    assert exc is not None, f"the {shape} embedded hex went uncaught"
    assert "bad_embedded.py" in str(exc)


def test_a_file_level_colour_exemption_does_not_cover_an_embedded_hex(
        tmp_path, monkeypatch):
    """The two allowlists have different granularities, on purpose.

    ``COLOUR_ALLOWLIST`` is per *file* and was written for an icon painter,
    where every whole literal in the file is a colour by design.
    ``EMBEDDED_HEX_ALLOWLIST`` is per *site*. Letting the file-level exemption
    also cover the embedded scan is CLAUDE.md §7.5 #10 — allowlist the site, not
    the file — broken inside the file that documents the rule, and it made the
    one place a buried hex is hardest to see the one place the scan could not
    look.
    """
    import tests.test_hardcoded_tokens as guard

    bad = _write(tmp_path, "exempt_file.py",
                 'PALETTE = ["#FF6B35", "#1A2230"]\n'
                 'STYLE = "QLabel { color: #e57373; }"\n')
    monkeypatch.setattr(guard, "COLOUR_ALLOWLIST", {str(bad)})
    exc = _run_scan(monkeypatch, "tests.test_hardcoded_tokens",
                    "test_no_inline_hex_colours", [bad])
    assert exc is not None, (
        "a hex embedded in a string went uncaught because the file carried a "
        "whole-literal exemption")
    assert "#e57373" in str(exc)
    # ...and the exemption still does what it is for.
    assert "#FF6B35" not in str(exc) and "#1A2230" not in str(exc), (
        f"the file-level exemption stopped covering whole literals: {exc}")


def test_colour_guard_clears_a_hex_named_in_a_docstring(tmp_path, monkeypatch):
    """Prose that names a colour is documentation, not paint — this repository's
    own guard file names four in its comments. Flagging those would push the
    guard's own authors toward writing vaguer notes."""
    good = _write(tmp_path, "good_docstring.py",
                  '"""The [active] rule alone gives #98a2b3, which is wrong."""\n'
                  "COLOUR = theme.Colors.accent\n")
    assert _run_scan(monkeypatch, "tests.test_hardcoded_tokens",
                     "test_no_inline_hex_colours", [good]) is None


PIXEL_VIOLATIONS = {
    "bare": "def build(w):\n    w.setFixedWidth(137)\n",
    # The evasion an earlier version walked past ten times: the literal is a
    # floor inside a `max()`, which is still a size written at the call site.
    "wrapped": "def build(w, fm):\n    w.setMinimumWidth(max(137, fm.height()))\n",
    "arithmetic": "def build(w, n):\n    w.setFixedHeight(137 * n)\n",
}


@pytest.mark.parametrize("shape", sorted(PIXEL_VIOLATIONS))
def test_pixel_guard_catches_a_literal(tmp_path, monkeypatch, shape):
    bad = _write(tmp_path, "bad_pixels.py", PIXEL_VIOLATIONS[shape])
    exc = _run_scan(monkeypatch, "tests.test_hardcoded_tokens",
                    "test_no_inline_pixel_sizes", [bad])
    assert exc is not None, f"the {shape} pixel violation went uncaught"
    assert "bad_pixels.py" in str(exc)


def test_pixel_guard_clears_a_named_size(tmp_path, monkeypatch):
    good = _write(tmp_path, "good_pixels.py",
                  "_FIELD_W = 137\n\n\ndef build(w):\n    w.setFixedWidth(_FIELD_W)\n")
    assert _run_scan(monkeypatch, "tests.test_hardcoded_tokens",
                     "test_no_inline_pixel_sizes", [good]) is None


# ── named pixel constants (ratchet) ──────────────────────────────────────────
PIXEL_CONSTANT_VIOLATIONS = {
    "width": "_ZOOM_LBL_W = 60\n",
    "annotated": "_FIELD_WIDTH: int = 90\n",
    "unprefixed": "ROW_H = 24\n",
    "px": "_GAP_PX = 6\n",
    "class body": "class Panel:\n    _FIELD_W = 90\n",
    "chained": "_LO_W = _HI_W = 56\n",
    "unpacked": "_LO_W, _HI_W = 56, 56\n",
    "under an if": "import sys\nif sys.platform == 'darwin':\n    _FIELD_W = 90\n",
}


@pytest.mark.parametrize("shape", sorted(PIXEL_CONSTANT_VIOLATIONS))
def test_pixel_constant_ratchet_catches_a_new_named_size(tmp_path, monkeypatch, shape):
    bad = _write(tmp_path, "bad_constants.py", PIXEL_CONSTANT_VIOLATIONS[shape])
    exc = _run_scan(monkeypatch, "tests.test_pixel_constants_only_move_down",
                    "test_no_file_holds_more_pixel_constants_than_its_budget", [bad])
    assert exc is not None, f"the {shape} pixel constant went uncaught"
    assert "bad_constants.py" in str(exc)


def test_pixel_constant_ratchet_clears_what_is_not_a_named_pixel_size(tmp_path, monkeypatch):
    """A count of characters, a ratio, a flag, a name that only starts like a size, and a local in a function."""
    good = _write(tmp_path, "good_constants.py",
                  "_BOUND_CHARS = 4\n_ASPECT_W = 1.5\n_SHOW_W = True\n_W_WIDGET = 3\n"
                  "\n\ndef build(w):\n    _LOCAL_W = 60\n    w.setFixedWidth(_LOCAL_W)\n")
    assert _run_scan(monkeypatch, "tests.test_pixel_constants_only_move_down",
                     "test_no_file_holds_more_pixel_constants_than_its_budget", [good]) is None


# ── hand-built inputs (ratchet) ──────────────────────────────────────────────
HAND_BUILT_VIOLATIONS = {
    "call": "from PySide6.QtWidgets import QComboBox\n\n\ndef build(parent):\n    return QComboBox(parent)\n",
    "qualified": "from PySide6 import QtWidgets\n\n\ndef build(parent):\n    return QtWidgets.QLineEdit(parent)\n",
    "subclass": "from PySide6.QtWidgets import QCheckBox\n\n\nclass _Box(QCheckBox):\n    pass\n\n\n"
                "def build():\n    return _Box()\n",
    # The app's own wrappers, which is how a pane actually builds a spin box or a value combo.
    "app spin box": "from widgets.spin_box import SpinBox\n\n\ndef build(parent):\n    return SpinBox(parent)\n",
    "app combo": "from widgets.value_combo import ValueCombo\n\n\ndef build():\n    return ValueCombo()\n",
    "aliased": "from PySide6.QtWidgets import QLineEdit as Field\n\n\ndef build():\n    return Field()\n",
}


@pytest.mark.parametrize("shape", sorted(HAND_BUILT_VIOLATIONS))
def test_hand_built_input_ratchet_catches_a_new_input(tmp_path, monkeypatch, shape):
    bad = _write(tmp_path, "bad_inputs.py", HAND_BUILT_VIOLATIONS[shape])
    exc = _run_scan(monkeypatch, "tests.test_hand_built_inputs_only_move_down",
                    "test_no_pane_file_hand_builds_more_inputs_than_its_budget", [bad])
    assert exc is not None, f"the {shape} input went uncaught"
    assert "bad_inputs.py" in str(exc)


def test_hand_built_input_ratchet_clears_a_type_check_and_a_spec(tmp_path, monkeypatch):
    good = _write(tmp_path, "good_inputs.py",
                  "from PySide6.QtWidgets import QComboBox\nfrom ui.controls.spec import ControlSpec\n\n\n"
                  "def is_combo(w):\n    return isinstance(w, QComboBox)\n\n\n"
                  "SPEC = ControlSpec(id='metric', kind='choice', label='Metric', place=None)\n")
    assert _run_scan(monkeypatch, "tests.test_hand_built_inputs_only_move_down",
                     "test_no_pane_file_hand_builds_more_inputs_than_its_budget", [good]) is None


# ── well tokens ─────────────────────────────────────────────────────────────

WELL_VIOLATIONS = {
    "canonical_spelling": 'import re\n_RE = re.compile(r"^([A-Ha-h])(\\d{1,2})$")\n',
    # The spelling an earlier version did not know.
    "digit_class": 'import re\n_RE = re.compile(r"^([A-H])([0-9]{1,2})$")\n',
    "unanchored_fullmatch": 'import re\n\n\ndef ok(n):\n    return re.fullmatch(r"[A-H]\\d{1,2}", n)\n',
    # `re.match` anchors the start itself, so a tail-anchored pattern is a
    # whole-token judge here — not the sanctioned trailing extractor.
    "match_tail_anchored": 'import re\n\n\ndef ok(t):\n    return re.match(r"([A-Ha-h])(\\d{1,2})$", t)\n',
}


@pytest.mark.parametrize("shape", sorted(WELL_VIOLATIONS))
def test_well_token_guard_catches_a_local_parser(tmp_path, monkeypatch, shape):
    bad = _write(tmp_path, "bad_well.py", WELL_VIOLATIONS[shape])
    exc = _run_scan(monkeypatch, "tests.test_well_token_single_parser",
                    "test_no_module_keeps_its_own_whole_token_well_regex", [bad])
    assert exc is not None, f"the {shape} well parser went uncaught"
    assert "bad_well.py" in str(exc)


WELL_SANCTIONED = {
    # A trailing token on a longer stem, read with `re.search` — §15 names this
    # as a separate operation and it must stay allowed.
    "trailing_extractor": 'import re\n\n\ndef well(s):\n    return re.search(r"([A-Ha-h])(\\d{1,2})$", s)\n',
    "filename_shape": 'import re\n_RE = re.compile(r"^([A-Ha-h])(\\d{1,2})_out\\.zip$")\n',
    "log_scraper": 'import re\n_RE = re.compile(r"\\[remote\\] . ([A-Ha-h]\\d{1,2}): up to date")\n',
}


@pytest.mark.parametrize("shape", sorted(WELL_SANCTIONED))
def test_well_token_guard_clears_the_sanctioned_shapes(tmp_path, monkeypatch, shape):
    good = _write(tmp_path, "good_well.py", WELL_SANCTIONED[shape])
    assert _run_scan(monkeypatch, "tests.test_well_token_single_parser",
                     "test_no_module_keeps_its_own_whole_token_well_regex", [good]) is None


# ── the plot-card roster ────────────────────────────────────────────────────

def test_roster_guard_catches_a_restated_list(tmp_path, monkeypatch):
    bad = _write(tmp_path, "bad_roster.py",
                 'def f(win):\n    for attr in ("_line_card", "_bar_card", "_heatmap_card"):\n'
                 "        pass\n")
    exc = _run_scan(monkeypatch, "tests.test_plot_card_roster",
                    "test_the_shell_imports_the_roster_rather_than_restating_it", [bad])
    assert exc is not None and "bad_roster.py" in str(exc)


def test_roster_guard_catches_a_list_with_a_stray_string(tmp_path, monkeypatch):
    """The shape an `all()` check short-circuited past."""
    bad = _write(tmp_path, "bad_roster_mixed.py",
                 'ITEMS = ("_line_card", "_bar_card", "something_else")\n')
    exc = _run_scan(monkeypatch, "tests.test_plot_card_roster",
                    "test_the_shell_imports_the_roster_rather_than_restating_it", [bad])
    assert exc is not None and "bad_roster_mixed.py" in str(exc)


def test_roster_guard_clears_an_unrelated_name_list(tmp_path, monkeypatch):
    """`btn_card` in an `__all__` is not a roster — it has no leading underscore."""
    good = _write(tmp_path, "good_roster.py", '__all__ = ["btn_card", "btn_primary"]\n')
    assert _run_scan(monkeypatch, "tests.test_plot_card_roster",
                     "test_the_shell_imports_the_roster_rather_than_restating_it",
                     [good]) is None


# ── the Qt-free layers ──────────────────────────────────────────────────────

QT_FREE_VIOLATIONS = {
    "direct_qt": "from PySide6.QtWidgets import QComboBox\n",
    # A widget import pulls Qt transitively — the hole the services contract
    # already plugs, and the reason `widgets` is forbidden alongside Qt itself.
    "via_widgets": "from widgets.stepper import Stepper\n",
    "function_local": "def build():\n    from PySide6.QtCore import Qt\n    return Qt\n",
}


@pytest.mark.parametrize("shape", sorted(QT_FREE_VIOLATIONS))
def test_qt_free_guard_catches_qt_in_domain(tmp_path, monkeypatch, shape):
    _write(tmp_path, "review/domain/bad_qt.py", QT_FREE_VIOLATIONS[shape])
    module = importlib.import_module("tests.test_qt_free_layers")
    exc = _run_rooted_scan(
        monkeypatch, "tests.test_qt_free_layers", "test_qt_free_layers_import_no_qt",
        tmp_path, {"QT_FREE_ROOTS": {"review/domain": module.QT_FREE_ROOTS["review/domain"]},
                   "ALLOWLIST": set()})
    assert exc is not None, f"the {shape} Qt import went uncaught"
    assert "bad_qt.py" in str(exc)


def test_qt_free_guard_clears_pure_logic(tmp_path, monkeypatch):
    _write(tmp_path, "review/domain/good.py", "import math\n\n\ndef f(x):\n    return math.sqrt(x)\n")
    module = importlib.import_module("tests.test_qt_free_layers")
    assert _run_rooted_scan(
        monkeypatch, "tests.test_qt_free_layers", "test_qt_free_layers_import_no_qt",
        tmp_path, {"QT_FREE_ROOTS": {"review/domain": module.QT_FREE_ROOTS["review/domain"]},
                   "ALLOWLIST": set()}) is None


# ── Datasets tool isolation ─────────────────────────────────────────────────

def test_tool_isolation_guard_catches_a_cross_tool_import(tmp_path, monkeypatch):
    _write(tmp_path, "datasets/subset/subset_compute.py",
           "from datasets.concatenate.concatenate_compute import known_channel_tokens\n")
    module = importlib.import_module("tests.test_datasets_tool_isolation")
    monkeypatch.setattr(module, "_tool_packages", lambda: ["subset", "concatenate"])
    exc = _run_rooted_scan(monkeypatch, "tests.test_datasets_tool_isolation",
                           "test_no_tool_imports_another_tool", tmp_path,
                           {"DATASETS": tmp_path / "datasets"})
    assert exc is not None and "subset_compute.py" in str(exc)


def test_tool_isolation_guard_clears_a_common_import(tmp_path, monkeypatch):
    _write(tmp_path, "datasets/subset/subset_compute.py",
           "from datasets.core.dataset_paths import known_channel_tokens\n")
    module = importlib.import_module("tests.test_datasets_tool_isolation")
    monkeypatch.setattr(module, "_tool_packages", lambda: ["subset", "concatenate"])
    assert _run_rooted_scan(monkeypatch, "tests.test_datasets_tool_isolation",
                            "test_no_tool_imports_another_tool", tmp_path,
                            {"DATASETS": tmp_path / "datasets"}) is None


# ── the Analyze layout readout ───────────────────────────────────────────────
# The shipped shape: the readout composed its own sentence from its own copy of
# the layout rules, and promised "using as input" over a run that then raised
# "Cannot determine input layout". The f-string variant is the one that survived
# the first pass of the fix — a label written from an interpolated literal is
# still a second opinion about the layout, ``✓`` prefix and all.

@pytest.mark.parametrize("shape", [
    'self._layout_lbl.setText("✓ Found in/ subfolder — using as input")',
    'self._layout_lbl.setText(f"✓ Will group {n} loose TIFs in in/")',
    'tab._layout_lbl.setText("No TIF files or in/ folder found.")',
])
def test_layout_readout_guard_catches_a_hand_written_verdict(
        tmp_path, monkeypatch, shape):
    _write(tmp_path, "analyze_tab.py",
           f"def _refresh_output(self):\n    {shape}\n")
    exc = _run_scan(monkeypatch, "tests.test_layout_readout_single_source",
                    "test_the_layout_readout_is_not_written_in_the_gui",
                    [tmp_path / "analyze_tab.py"])
    assert exc is not None, f"the guard walked past {shape!r}"
    assert "analyze_tab.py" in str(exc)


@pytest.mark.parametrize("shape", [
    "self._layout_lbl.setText(plan.message)",
    'self._layout_lbl.setText("")',
    "self._layout_lbl.setText(msg)",
])
def test_layout_readout_guard_clears_a_quoted_value(tmp_path, monkeypatch, shape):
    _write(tmp_path, "analyze_tab.py",
           f"def _refresh_output(self):\n    {shape}\n")
    assert _run_scan(monkeypatch, "tests.test_layout_readout_single_source",
                     "test_the_layout_readout_is_not_written_in_the_gui",
                     [tmp_path / "analyze_tab.py"]) is None


# ── ON-cutoff sweep ──────────────────────────────────────────────────────────
#
# Every plot path must reach its ON cutoff through `on_cutoff_for_column`, or a
# spot tally gets measured against a fluorescence threshold that sits above the
# whole range a tally can occupy — the plot then draws nothing at all.
#
# All four shapes below are real. The bare call is what most of the converted
# sites looked like; the aliased import is how both batch-export panels spell
# it; `app._get_thresh_frac_on` is the god-object shim in `runtime_app`. The
# fourth — binding the accessor to a local and calling it on the next line — is
# the one that matters most here: the first version of this guard matched
# `ast.Call` and reported a clean sweep straight past two sites written that
# way, which is also the shape a deliberate evasion would take.

@pytest.mark.parametrize("shape", [
    "    threshold = get_thresh_frac_on(ctx, ctx.state.channel.active_channel)",
    "    threshold = _get_thresh_frac_on(self._ctx, key)",
    "    threshold = app._get_thresh_frac_on(channel)",
    "    read = get_thresh_frac_on\n    threshold = read(ctx)",
    "    threshold = get_thresh_count_on(ctx, channel)",
])
def test_on_cutoff_guard_catches_a_raw_accessor(tmp_path, monkeypatch, shape):
    _write(tmp_path, "controller.py", f"def redraw_foo(ctx):\n{shape}\n")
    exc = _run_scan(monkeypatch, "tests.test_on_cutoff_sweep",
                    "test_no_path_picks_its_own_on_cutoff",
                    [tmp_path / "controller.py"])
    assert exc is not None, f"the guard walked past {shape!r}"
    assert "redraw_foo" in str(exc)


# The four shapes a reviewer used to walk straight past an earlier version of
# this guard. Each stayed green; each is now a case.

@pytest.mark.parametrize("shape", [
    "from x import get_thresh_frac_on as fetch_cutoff\nfetch_cutoff(ctx, ch)",
    '_raw = _lazy("review.core.channel_state_controller", "get_thresh_frac_on")',
    'threshold = getattr(csc, "get_thresh_frac_on")(ctx, ch)',
    'threshold = vars(csc)["get_thresh_count_on"](ctx, ch)',
])
def test_on_cutoff_guard_catches_an_indirect_reach(tmp_path, monkeypatch, shape):
    _write(tmp_path, "controller.py", f"{shape}\n")
    exc = _run_scan(monkeypatch, "tests.test_on_cutoff_sweep",
                    "test_no_path_picks_its_own_on_cutoff",
                    [tmp_path / "controller.py"])
    assert exc is not None, f"the guard walked past {shape!r}"


def test_on_cutoff_exemption_is_not_shared_by_bare_name(tmp_path, monkeypatch):
    """An exemption belongs to one closure, not to every closure of that name.

    ``refresh_thresh_frac_quick_edit._sync`` legitimately reads a raw accessor:
    it picks between the two by the same predicate the resolver uses. Keyed on
    the bare ``_sync``, that exemption covered any closure of that name anywhere
    in a 1,300-line module — including one added later by a plot path, which is
    precisely the reach the rule exists to catch.
    """
    src = ("def refresh_thresh_frac_quick_edit(ctx):\n"
           "    def _sync(attr):\n"
           "        return get_thresh_frac_on(ctx, attr)\n"
           "\n"
           "def redraw_something(ctx):\n"
           "    def _sync(attr):\n"
           "        return get_thresh_frac_on(ctx, attr)\n")
    path = _write(tmp_path, "channel_state_controller.py", src)
    module = importlib.import_module("tests.test_on_cutoff_sweep")
    monkeypatch.setattr(module, "python_sources", lambda **kw: [path])
    monkeypatch.setattr(
        module, "rel",
        lambda p: "review/core/channel_state_controller.py")
    try:
        module.test_no_path_picks_its_own_on_cutoff()
    except AssertionError as exc:
        message = str(exc)
    else:
        pytest.fail("the guard walked past a second _sync closure")
    assert "redraw_something._sync" in message
    assert "refresh_thresh_frac_quick_edit._sync" not in message


def test_on_cutoff_roster_rejects_a_name_that_does_not_exist(monkeypatch):
    """The roster's own liveness check fires on a symbol nothing defines."""
    module = importlib.import_module("tests.test_on_cutoff_sweep")
    monkeypatch.setattr(module, "GUARDED", ("get_thresh_frac_on", "no_such_accessor"))
    with pytest.raises(AssertionError, match="no_such_accessor"):
        module.test_guarded_names_are_real()


@pytest.mark.parametrize("shape", [
    "    threshold = on_cutoff_for_column(ctx, val_col)",
    "    threshold = on_cutoff_for_column(ctx, val_col, channel=ch_x)",
    "    threshold = _on_cutoff_for_column(self._ctx, col, channel=key)",
])
def test_on_cutoff_guard_clears_the_resolver(tmp_path, monkeypatch, shape):
    _write(tmp_path, "controller.py", f"def redraw_foo(ctx):\n{shape}\n")
    assert _run_scan(monkeypatch, "tests.test_on_cutoff_sweep",
                     "test_no_path_picks_its_own_on_cutoff",
                     [tmp_path / "controller.py"]) is None

# ── selection messages on axes ──────────────────────────────────────────────
# Every shape below either shipped in this repository or slipped past an earlier
# version of the guard. The direct ``ax.text`` call is what four of the five
# copies looked like; the message handed to ``draw_bar_empty_state`` is the one
# the first version could not see, and it was the worst instance — Bar Plots
# painted it onto three axes in a loop. The module-constant form is how
# Distribution and Line Graphs actually reached their message, so a guard reading
# only literal call arguments would have cleared both.

AXES_SELECTION_VIOLATIONS = {
    "direct": 'def draw(ax):\n    ax.text(0.5, 0.5, "No wells selected. Select wells to plot.")\n',
    "helper": ('MSG = "No wells or well groups selected.\\nSelect wells on the left panel."\n'
               "def draw(ctx, a, b):\n    draw_bar_empty_state(ctx, a, b, MSG)\n"),
    "constant": ('PROMPT = "Select one or more wells to summarise."\n'
                 "def draw(ax):\n    ax.text(0.5, 0.5, PROMPT)\n"),
    "suptitle": 'def draw(fig):\n    fig.suptitle("Choose wells on the plate to begin.")\n',
    "keyword": 'def draw(ax):\n    ax.text(0.5, 0.5, s="Pick a well to view its images.")\n',
}


@pytest.mark.parametrize("shape", sorted(AXES_SELECTION_VIOLATIONS))
def test_axes_selection_guard_catches_a_painted_prompt(tmp_path, monkeypatch, shape):
    bad = _write(tmp_path, "bad_renderer.py", AXES_SELECTION_VIOLATIONS[shape])
    exc = _run_scan(monkeypatch, "tests.test_no_axes_selection_message",
                    "test_no_interactive_renderer_paints_a_selection_message", [bad])
    assert exc is not None, f"the {shape} selection prompt went uncaught"
    assert "bad_renderer.py" in str(exc)


@pytest.mark.parametrize("shape", [
    # Not about the plate selection — these are the per-plot causes the
    # placeholder cannot know about, and they must stay on the axes.
    'def draw(ax):\n    ax.text(0.5, 0.5, "No timepoints loaded.")\n',
    'def draw(ax):\n    ax.text(0.5, 0.5, "Select a timepoint above")\n',
    'def draw(ax):\n    ax.text(0.5, 0.5, "No smFISH/mask pair found for this frame.")\n',
    # Reporting a computed result that happens to mention wells is not a prompt.
    'def draw(fig):\n    _draw_message(fig, "The summary produced no wells or timepoints.")\n',
    # A title naming the well being shown is not asking for one.
    'def draw(ax, well):\n    ax.set_title(f"{well} - t=0 h")\n',
])
def test_axes_selection_guard_clears_a_non_prompt(tmp_path, monkeypatch, shape):
    good = _write(tmp_path, "good_renderer.py", shape)
    assert _run_scan(monkeypatch, "tests.test_no_axes_selection_message",
                     "test_no_interactive_renderer_paints_a_selection_message",
                     [good]) is None


# ── help topics ─────────────────────────────────────────────────────────────
#
# The help-topic guard cannot be proven with `scripts/prove_guard.sh`: the maps
# it reads live in `ui/help_topics.py`, a module the base branch does not have
# at that path, so
# the run there dies on an import before measuring anything. This is the whole
# proof it gets, so both rules are exercised in both directions.

_FAKE_README = """# Manual

## Datasets mode — dataset-level tools

### Merge Plates

## Analyze mode — running the pipeline

### 1. Filename schema
"""

_FAKE_DATASETS_TAB = '''
_FEATURES = (
    _Feature(name="Merge Plates", icon="layout-grid", build=_b, kind="merge_plates"),
    _Feature(name="Brand New Tool", icon="boxes", build=_b, kind="brand_new"),
)
'''

_FAKE_ANALYZE_FORM = '''
class Form:
    def _build(self, parent):
        self._section(parent, "Filename schema")
        self._section(parent, "Brand New Section", collapsible=True)
'''


def _help_topics_root(tmp_path: Path) -> Path:
    """A synthetic repo root holding the three files the guard reads."""
    _write(tmp_path, "_Docs/Markdowns/README_WellViewer.md", _FAKE_README)
    _write(tmp_path, "datasets/tab.py", _FAKE_DATASETS_TAB)
    _write(tmp_path, "analyze/form.py", _FAKE_ANALYZE_FORM)
    return tmp_path


def test_help_topic_guard_catches_a_datasets_tool_with_no_topic(tmp_path, monkeypatch):
    """The shape that shipped: seven Datasets tools, zero topic keys."""
    root = _help_topics_root(tmp_path)
    exc = _run_rooted_scan(monkeypatch, "tests.test_help_topics",
                           "test_every_datasets_tool_has_a_topic", root)
    assert exc is not None, "an unmapped Datasets tool went uncaught"
    assert "Brand New Tool" in str(exc)


def test_help_topic_guard_catches_an_analyze_section_with_no_topic(tmp_path, monkeypatch):
    root = _help_topics_root(tmp_path)
    exc = _run_rooted_scan(monkeypatch, "tests.test_help_topics",
                           "test_every_analyze_section_has_a_topic", root)
    assert exc is not None, "an unmapped Analyze form section went uncaught"
    assert "Brand New Section" in str(exc)


def test_help_topic_guard_catches_a_topic_naming_no_heading(monkeypatch):
    """A value that matches no heading scrolls nowhere, silently.

    Run against the *real* manual, with one entry repointed. A synthetic README
    holding a handful of headings would fail this guard on every topic at once,
    with or without the repointing — the case would go green while proving
    nothing about the entry it claims to be testing.
    """
    from ui import help_topics
    from tests import test_help_topics as guard

    guard.test_every_topic_names_a_real_heading()      # clean before
    monkeypatch.setitem(help_topics.DATASETS_PAGE_HELP, "Merge Plates",
                        "No Such Heading")
    with pytest.raises(AssertionError) as caught:
        guard.test_every_topic_names_a_real_heading()
    assert "No Such Heading" in str(caught.value)
    assert "Merge Plates" in str(caught.value), "the failure must name the key at fault"


def test_help_topic_guard_catches_a_duplicated_heading(tmp_path, monkeypatch):
    """Two identical headings share one anchor, so one topic aims at the other's
    page."""
    root = tmp_path
    _write(root, "_Docs/Markdowns/README_WellViewer.md",
           _FAKE_README + "\n### Merge Plates\n")
    exc = _run_rooted_scan(monkeypatch, "tests.test_help_topics",
                           "test_headings_are_unique", root)
    assert exc is not None and "Merge Plates" in str(exc)


def test_help_topic_guard_clears_the_real_tree(monkeypatch):
    """The other direction: against the repository itself every rule holds, so
    the guard is measuring rather than failing on everything."""
    import tests.test_help_topics as guard
    guard.test_every_datasets_tool_has_a_topic()
    guard.test_every_analyze_section_has_a_topic()
    guard.test_every_topic_names_a_real_heading()
    guard.test_headings_are_unique()
    guard.test_no_topic_keys_for_pages_that_no_longer_exist()


# ── the dataset-health roster ───────────────────────────────────────────────

HEALTH_ROSTER_VIOLATIONS = {
    # What actually shipped: datasets/validate/dashboard.py carried its own
    # copy of the four states before the predicate was extracted. Running the
    # guard against that file (restored from the base branch) named it at
    # line 17, which is the measurement this case makes durable.
    "tuple": '_WELL_STATES = ("complete", "partial", "missing", "no_output")\n',
    "list": 'STATES = ["complete", "partial", "missing", "no_output"]\n',
    "set": 'STATES = {"complete", "partial", "missing", "no_output"}\n',
    # Three of four. A roster that has already dropped a state is more
    # suspect than a complete one, not less — §7.5 records one that went
    # six-of-eight stale without anyone noticing.
    "stale": '_STATES = ("complete", "partial", "no_output")\n',
    # Mixed in with unrelated strings, the shape the plot-card roster guard
    # was defeated by on its first version.
    "diluted": 'ORDER = ("header", "complete", "partial", "missing", "footer")\n',
}


@pytest.mark.parametrize("shape", sorted(HEALTH_ROSTER_VIOLATIONS))
def test_health_roster_guard_catches_a_second_copy(tmp_path, monkeypatch, shape):
    bad = _write(tmp_path, "bad_health.py", HEALTH_ROSTER_VIOLATIONS[shape])
    exc = _run_scan(monkeypatch, "tests.test_no_second_completeness_predicate",
                    "test_no_module_restates_the_dataset_health_roster", [bad])
    assert exc is not None, f"the {shape} roster went uncaught"
    assert "bad_health.py" in str(exc)


HEALTH_ROSTER_CLEAN = {
    # The import the sweep put in dashboard.py's place.
    "import": "from pipeline.completeness import HEALTH_STATES as _WELL_STATES\n",
    # A legend pairs each state with its label. One state per inner tuple, so
    # this is presentation rather than a second roster, and it must stay legal
    # — dashboard.py builds two of these and a colour map besides.
    "legend": ('ROWS = (("complete", "Complete"), ("partial", "Partial"),\n'
               '        ("missing", "No measurements"), ("no_output", "No output"))\n'),
    "colour_map": ('COLORS = {"complete": theme.Colors.success,\n'
                   '          "partial": theme.Colors.warn,\n'
                   '          "missing": theme.Colors.danger,\n'
                   '          "no_output": theme.Colors.text_secondary}\n'),
    # A single state named in passing.
    "one_state": 'if state == "no_output":\n    pass\n',
}


@pytest.mark.parametrize("shape", sorted(HEALTH_ROSTER_CLEAN))
def test_health_roster_guard_clears_presentation_and_imports(tmp_path, monkeypatch, shape):
    good = _write(tmp_path, "good_health.py", HEALTH_ROSTER_CLEAN[shape])
    assert _run_scan(monkeypatch, "tests.test_no_second_completeness_predicate",
                     "test_no_module_restates_the_dataset_health_roster",
                     [good]) is None, f"the {shape} shape was wrongly flagged"


# ── heat-map hover readout ──────────────────────────────────────────────────
#
# The heat-map guard walks its own directory rather than the repo tree, so it
# is redirected through `_HEATMAP_DIR` instead of `python_sources`. Its two AST
# checks read `tab_view.py` and `controller.py` by name from that directory, so
# every case below writes files under those names.

def _run_heatmap_scan(monkeypatch, tmp_path, test_name):
    return _run_rooted_scan(monkeypatch, "tests.test_heatmap_no_hover_readout",
                            test_name, tmp_path,
                            extra={"_HEATMAP_DIR": tmp_path})


def test_heatmap_guard_catches_a_reinstated_status_label(tmp_path, monkeypatch):
    _write(tmp_path, "tab_view.py",
           'def build(ctx, reg):\n'
           '    reg.register("_heatmap_status_lbl", QLabel(""))\n')
    exc = _run_heatmap_scan(monkeypatch, tmp_path,
                            "test_no_hover_status_widget_in_the_heatmap_tab")
    assert exc is not None and "tab_view.py" in str(exc)


def test_heatmap_guard_clears_a_band_without_a_status_label(tmp_path, monkeypatch):
    _write(tmp_path, "tab_view.py",
           'def build(ctx, reg):\n'
           '    reg.register("_heatmap_tp_cb", LabeledComboBox("Timepoint"))\n')
    assert _run_heatmap_scan(monkeypatch, tmp_path,
                             "test_no_hover_status_widget_in_the_heatmap_tab") is None


def test_heatmap_guard_catches_motion_dispatch_to_a_hover_handler(tmp_path, monkeypatch):
    _write(tmp_path, "tab_view.py",
           'def _on_canvas_motion(ctx, evt):\n'
           '    on_heatmap_label_drag_motion(ctx, evt)\n'
           '    on_heatmap_motion(ctx, evt)\n')
    exc = _run_heatmap_scan(monkeypatch, tmp_path,
                            "test_canvas_motion_only_drives_the_label_drag")
    assert exc is not None and "on_heatmap_motion" in str(exc)


def test_heatmap_guard_clears_motion_dispatch_to_the_drag_alone(tmp_path, monkeypatch):
    _write(tmp_path, "tab_view.py",
           'def _on_canvas_motion(ctx, evt):\n'
           '    on_heatmap_label_drag_motion(ctx, evt)\n')
    assert _run_heatmap_scan(monkeypatch, tmp_path,
                             "test_canvas_motion_only_drives_the_label_drag") is None


def test_heatmap_guard_catches_a_reinstated_hover_handler(tmp_path, monkeypatch):
    _write(tmp_path, "controller.py",
           'def on_heatmap_motion(ctx, event):\n    return None\n')
    exc = _run_heatmap_scan(monkeypatch, tmp_path,
                            "test_controller_exposes_no_hover_motion_handler")
    assert exc is not None and "on_heatmap_motion" in str(exc)


def test_heatmap_guard_clears_a_controller_with_click_handlers_only(tmp_path, monkeypatch):
    _write(tmp_path, "controller.py",
           'def on_heatmap_click(ctx, event):\n    return None\n')
    assert _run_heatmap_scan(monkeypatch, tmp_path,
                             "test_controller_exposes_no_hover_motion_handler") is None


# ── nested removable sub-packages ───────────────────────────────────────────
#
# The container guard walks the tree itself and reads `profiles/full.toml`, so
# a synthetic case has to supply both: a catalog naming a nested removable unit
# and a source tree that either violates it or does not.

_NESTED_CATALOG = (
    'name = "full"\n\n'
    '[[feature]]\n'
    'name = "Ratios"\n'
    'parent = "Home"\n'
    'paths = ["review/features/home/ratios"]\n'
)


def _nested_tree(tmp_path: Path, container_body: str) -> Path:
    (tmp_path / "profiles").mkdir(parents=True, exist_ok=True)
    (tmp_path / "profiles" / "full.toml").write_text(_NESTED_CATALOG)
    pkg = tmp_path / "review" / "features" / "home"
    (pkg / "ratios").mkdir(parents=True, exist_ok=True)
    (pkg / "ratios" / "tab_view.py").write_text("PANEL = 1\n")
    (pkg / "controller.py").write_text(container_body)
    return tmp_path


def _run_nested_scan(monkeypatch, root: Path, test_name: str, exempt=frozenset()):
    """Point the container guard at *root* and run one of its tests.

    It derives its scan surface from `tests/_repo_scan.python_sources`, imported
    into its own namespace, so redirecting that plus `REPO_ROOT` / `REVIEW`
    aims the whole rule at the synthetic tree.
    """
    files = [q for q in sorted((root / "review").rglob("*.py"))]
    return _run_rooted_scan(
        monkeypatch, "tests.test_architecture_contracts", test_name, root,
        extra={"REVIEW": root / "review",
               "python_sources": lambda **kw: files,
               "_DISPATCH_EXEMPT": set(exempt)})


_GUARD = "test_a_container_feature_does_not_import_its_own_removable_sub_packages"

#: Every shape that reaches a nested removable sub-package from its container.
#: The first is the one the guard was written for; the rest are evasions a
#: reviewer demonstrated against the first version of it, and the function-local
#: one is the shape that actually shipped a defect on this branch — the guard
#: used to *clear* it.
NESTED_VIOLATIONS = {
    "module_scope": "from review.features.home.ratios.tab_view import PANEL\n",
    "function_local": ("def build(ctx, frame):\n"
                       "    from review.features.home.ratios.tab_view import PANEL\n"
                       "    return PANEL\n"),
    "plain_import": "import review.features.home.ratios.tab_view as rv\n",
    "relative": "from .ratios.tab_view import PANEL\n",
    "try_wrapped": ("try:\n"
                    "    from review.features.home.ratios.tab_view import PANEL\n"
                    "except ImportError:\n"
                    "    PANEL = None\n"),
    "aliased": "from review.features.home.ratios.tab_view import PANEL as _p\n",
}


@pytest.mark.parametrize("shape", sorted(NESTED_VIOLATIONS))
def test_nested_guard_catches_every_reach_into_a_sub_package(
        tmp_path, monkeypatch, shape):
    root = _nested_tree(tmp_path, NESTED_VIOLATIONS[shape])
    exc = _run_nested_scan(monkeypatch, root, _GUARD)
    assert exc is not None, f"the {shape} reach went uncaught"
    assert "controller.py" in str(exc) and "Ratios" in str(exc)


def test_nested_guard_names_a_function_local_reach_as_still_fatal(
        tmp_path, monkeypatch):
    """The message has to say why deferring does not help, or the next reader
    'fixes' the failure by indenting the import."""
    root = _nested_tree(tmp_path, NESTED_VIOLATIONS["function_local"])
    exc = _run_nested_scan(monkeypatch, root, _GUARD)
    assert "function-local" in str(exc)


def test_nested_guard_clears_a_module_inside_the_sub_package_itself(
        tmp_path, monkeypatch):
    """A sub-package importing its own siblings is not a removability problem —
    the whole directory goes at once."""
    root = _nested_tree(tmp_path, "STUB = 1\n")
    (root / "review" / "features" / "home" / "ratios" / "controller.py"
     ).write_text("from review.features.home.ratios.tab_view import PANEL\n")
    assert _run_nested_scan(monkeypatch, root, _GUARD) is None


def test_nested_guard_clears_a_listed_dispatch_site(tmp_path, monkeypatch):
    """The one sanctioned reach: a container selecting a builder by tab name,
    whose branch is unreachable once the tab is gone."""
    root = _nested_tree(tmp_path, NESTED_VIOLATIONS["function_local"])
    assert _run_nested_scan(
        monkeypatch, root, _GUARD,
        exempt={("review/features/home/controller.py",
                 "review.features.home.ratios")}) is None


def test_nested_exemption_liveness_catches_an_entry_that_no_longer_bites(
        tmp_path, monkeypatch):
    """An exemption naming an import that has since been repaired must be
    reported, or it outlives the violation it was written for."""
    root = _nested_tree(tmp_path, "STUB = 1\n")
    exc = _run_nested_scan(
        monkeypatch, root, "test_the_dispatch_exemption_still_describes_real_imports",
        exempt={("review/features/home/controller.py",
                 "review.features.home.ratios")})
    assert exc is not None and "no longer describe" in str(exc)


# ── Home sub-tab help topics ────────────────────────────────────────────────

_HOME_REGISTRY_SRC = (
    "FEATURES = (\n"
    '    FeatureDescriptor(name="Home", group="Review"),\n'
    '    FeatureDescriptor(name="Ratios", parent="Home", build=_build_ratios),\n'
    ")\n"
)


def _run_home_topic_scan(monkeypatch, tmp_path, topics: dict):
    from ui import help_topics

    (tmp_path / "review" / "features").mkdir(parents=True, exist_ok=True)
    (tmp_path / "review" / "features" / "registry.py").write_text(
        _HOME_REGISTRY_SRC)
    monkeypatch.setattr(help_topics, "SECTION_BY_PAGE", topics)
    return _run_rooted_scan(monkeypatch, "tests.test_help_topics",
                            "test_every_home_subtab_has_a_topic", tmp_path)


def test_home_topic_guard_catches_a_subtab_with_no_topic(tmp_path, monkeypatch):
    exc = _run_home_topic_scan(monkeypatch, tmp_path, {"Home": "Home"})
    assert exc is not None and "Ratios" in str(exc)


def test_home_topic_guard_clears_a_subtab_that_has_one(tmp_path, monkeypatch):
    assert _run_home_topic_scan(
        monkeypatch, tmp_path, {"Home": "Home", "Ratios": "Ratios"}) is None


# ── timers inside a logging handler ─────────────────────────────────────────

# Both shipped shapes, plus the two spellings that would have slipped past a
# guard written to match only the first. `nested_in_a_function` is how the shell
# defines `_RingHandler` — inside the method that installs it, invisible to a
# scan that reads `tree.body`. `aliased` is that same site's `import QTimer as
# _QTimer`. `deferred_in_a_lambda` and `constructed` are the two other ways to
# bind a timer to the emitting thread.
LOG_TIMER_VIOLATIONS = {
    "module_level": (
        "class _GUILogHandler(logging.Handler):\n"
        "    def emit(self, record):\n"
        "        QTimer.singleShot(0, lambda: self._append(record))\n"),
    "nested_in_a_function": (
        "def install(app):\n"
        "    class _RingHandler(logging.Handler):\n"
        "        def emit(self, record):\n"
        "            QTimer.singleShot(0, lambda: app.append(record))\n"),
    "aliased": (
        "class _H(logging.Handler):\n"
        "    def emit(self, record):\n"
        "        _QTimer.singleShot(0, lambda: self._append(record))\n"),
    "deferred_in_a_lambda": (
        "class _H(Handler):\n"
        "    def emit(self, record):\n"
        "        run_later(lambda: QTimer.singleShot(0, self._append))\n"),
    "constructed": (
        "class _H(logging.Handler):\n"
        "    def emit(self, record):\n"
        "        t = QTimer()\n"
        "        t.timeout.connect(self._append)\n"),
    "start_timer": (
        "class _H(logging.Handler):\n"
        "    def emit(self, record):\n"
        "        self.startTimer(0)\n"),
}


@pytest.mark.parametrize("shape", sorted(LOG_TIMER_VIOLATIONS))
def test_log_handler_guard_catches_a_timer_in_emit(tmp_path, monkeypatch, shape):
    bad = _write(tmp_path, "bad_handler.py", LOG_TIMER_VIOLATIONS[shape])
    exc = _run_scan(monkeypatch, "tests.test_log_handler_marshalling",
                    "test_no_timer_inside_a_logging_handler_emit", [bad])
    assert exc is not None, f"the {shape} timer violation went uncaught"
    assert "bad_handler.py" in str(exc)


LOG_TIMER_CLEAN = {
    # The sanctioned route: a GuiLogRelay built on the GUI thread.
    "relay": (
        "class _H(logging.Handler):\n"
        "    def emit(self, record):\n"
        "        self._relay.post(self.format(record))\n"),
    # A timer outside emit is fine — that method runs where it was called from,
    # and the rule is about the thread emit() is entered on.
    "timer_outside_emit": (
        "class _H(logging.Handler):\n"
        "    def emit(self, record):\n"
        "        self._relay.post(record.msg)\n"
        "    def flush_later(self):\n"
        "        QTimer.singleShot(0, self.flush)\n"),
    # A plain class with an emit method is not a logging handler.
    "not_a_handler": (
        "class Sparkline:\n"
        "    def emit(self, value):\n"
        "        QTimer.singleShot(0, lambda: self._draw(value))\n"),
}


@pytest.mark.parametrize("shape", sorted(LOG_TIMER_CLEAN))
def test_log_handler_guard_clears_the_sanctioned_shapes(tmp_path, monkeypatch, shape):
    good = _write(tmp_path, "good_handler.py", LOG_TIMER_CLEAN[shape])
    assert _run_scan(monkeypatch, "tests.test_log_handler_marshalling",
                     "test_no_timer_inside_a_logging_handler_emit", [good]) is None


# ── the Events total stays out of drawing code ──────────────────────────────
#
# The violations are the real shapes. `compute_rep_n_above` — a near-synonym of
# `compute_rep_n_above_stats` differing only by an absent suffix — was read by
# the Line tab's numerator and by both fold-change denominators, so the two
# tabs drew different numbers for the same replicate set and a set divided by
# itself came out at 1/n. Its replacement is named for its consumer, and this
# is what keeps that meaning from eroding.

EVENTS_TOTAL_VIOLATIONS = {
    "from-import": (
        "from review.domain.stats_compute import compute_rep_n_above_total\n"
        "def draw(ctx, rset, t):\n"
        "    return compute_rep_n_above_total(ctx, rset, t)\n"
    ),
    # The attribute spelling, which a from-import guard alone would walk past.
    "attribute": (
        "from review.domain import stats_compute as sc\n"
        "def draw(ctx, rset, t):\n"
        "    return sc.compute_rep_n_above_total(ctx, rset, t)\n"
    ),
    # Aliased on import — the shape that hides the name from a text search.
    "aliased": (
        "from review.domain.stats_compute import (\n"
        "    compute_rep_n_above_total as _n,\n"
        ")\n"
        "def draw(ctx, rset, t):\n"
        "    return _n(ctx, rset, t)\n"
    ),
}

EVENTS_TOTAL_CLEAN = (
    "from review.domain.stats_compute import compute_rep_n_above_stats\n"
    "def draw(ctx, rset, t):\n"
    "    mean, spread = compute_rep_n_above_stats(ctx, rset, t, True)\n"
    "    return mean, spread\n"
)


@pytest.mark.parametrize("shape", sorted(EVENTS_TOTAL_VIOLATIONS))
def test_events_total_guard_catches(tmp_path, monkeypatch, shape):
    f = _write(tmp_path, "review/features/barplot/renderer.py",
               EVENTS_TOTAL_VIOLATIONS[shape])
    exc = _run_scan(monkeypatch, "tests.test_events_total_isolation",
                    "test_the_events_total_stays_out_of_drawing_code", [f])
    assert exc is not None, f"the {shape} spelling walked past the guard"


def test_events_total_guard_clears_the_plotted_statistic(tmp_path, monkeypatch):
    f = _write(tmp_path, "review/features/barplot/renderer.py",
               EVENTS_TOTAL_CLEAN)
    exc = _run_scan(monkeypatch, "tests.test_events_total_isolation",
                    "test_the_events_total_stays_out_of_drawing_code", [f])
    assert exc is None, f"the guard fired on the statistic every panel draws: {exc}"


# ── the fold-change request is read by name, never unpacked ─────────────────
#
# The shapes below are the ones that really shipped. Both were live defects on
# a branch whose CI was green, because both sit on paths only the slow lane
# reaches — a `TypeError` on every bar redraw, and a helper every caller of
# "is fold change on?" goes through.

FC_UNPACK_VIOLATIONS = {
    # `barplot/renderer._set_frac_ylim`, verbatim.
    "attribute-call": (
        "from review.domain import fold_change as _fc\n"
        "def f(ctx):\n"
        "    fc_on, _, fc_t0 = _fc.fold_change_state(ctx)\n"
        "    return fc_on or fc_t0\n"
    ),
    # `fold_change.is_active`, verbatim — the bare-name spelling, which a guard
    # matching only on the attribute form would walk past.
    "bare-call": (
        "def f(ctx):\n"
        "    vs_ctrl, _, vs_t0 = fold_change_state(ctx)\n"
        "    return vs_ctrl or vs_t0\n"
    ),
    # The coercion helper produces the same object from a caller's argument.
    "coerce": (
        "from review.domain import fold_change as _fc\n"
        "def f(fc_state):\n"
        "    on, label, t0 = _fc.coerce_fc_state(fc_state)\n"
        "    return on, label, t0\n"
    ),
    # A list target unpacks exactly the same way and reads as deliberate.
    "list-target": (
        "def f(ctx):\n"
        "    [on, label, t0] = fold_change_state(ctx)\n"
        "    return on\n"
    ),
}

FC_UNPACK_CLEAN = (
    "from review.domain import fold_change as _fc\n"
    "def f(ctx):\n"
    "    fc = _fc.fold_change_state(ctx)\n"
    "    if fc.per_member:\n"
    "        return fc.control_map_dict\n"
    "    return fc.active and fc.control\n"
)


@pytest.mark.parametrize("shape", sorted(FC_UNPACK_VIOLATIONS))
def test_fc_unpack_guard_catches(tmp_path, monkeypatch, shape):
    f = _write(tmp_path, "review/features/barplot/renderer.py",
               FC_UNPACK_VIOLATIONS[shape])
    exc = _run_scan(monkeypatch, "tests.test_fc_state_is_not_unpacked",
                    "test_the_fold_change_request_is_read_by_name", [f])
    assert exc is not None, f"the {shape} spelling walked past the guard"


def test_fc_unpack_guard_clears_reading_it_by_name(tmp_path, monkeypatch):
    f = _write(tmp_path, "review/features/barplot/renderer.py",
               FC_UNPACK_CLEAN)
    exc = _run_scan(monkeypatch, "tests.test_fc_state_is_not_unpacked",
                    "test_the_fold_change_request_is_read_by_name", [f])
    assert exc is None, f"the guard fired on the correct spelling: {exc}"


FC_UNPACK_METHOD_VIOLATION = (
    "class Panel:\n"
    "    def run(self):\n"
    "        fc_vs_ctrl, fc_ctrl_lbl, fc_vs_t0 = self._fc_state()\n"
    "        return fc_vs_ctrl\n"
)


def test_fc_unpack_guard_sees_the_panels_own_accessor(tmp_path, monkeypatch):
    """The spelling both Batch Export panels carried before the typed object.

    A guard that only knew the two module-level producers would have been
    blind to exactly the shape it was written for.
    """
    f = _write(tmp_path, "review/features/batch_export/bar_panel.py",
               FC_UNPACK_METHOD_VIOLATION)
    exc = _run_scan(monkeypatch, "tests.test_fc_state_is_not_unpacked",
                    "test_the_fold_change_request_is_read_by_name", [f])
    assert exc is not None, "the method-call spelling walked past the guard"


# ── no function reads a name nothing binds ──────────────────────────────────
#
# The shapes below are the two that really shipped, plus the closure and
# comprehension forms a hand-rolled AST walk gets wrong — those must stay
# *clear*, or the guard drowns in false positives and gets deleted.

UNBOUND_VIOLATIONS = {
    # `barplot/renderer._set_frac_ylim`, after the tuple unpack was replaced.
    "renamed-binding": (
        "def f(ctx):\n"
        "    fc = get_state(ctx)\n"
        "    if fc_on or fc_t0:\n"
        "        return\n"
    ),
    # `base_panel._render_group_figure`: a method, so a scan that only walks
    # module-level functions never reaches it.
    "inside-a-method": (
        "class Panel:\n"
        "    def render(self, fc_state):\n"
        "        fc = coerce(fc_state)\n"
        "        return fc_vs_ctrl and fc.active\n"
    ),
}

UNBOUND_CLEAN = {
    # A closure reading its enclosing function's locals.
    "closure": (
        "def outer(ctx, threshold):\n"
        "    def inner(key):\n"
        "        return ctx.get(key), threshold\n"
        "    return inner\n"
    ),
    # A comprehension reading the enclosing scope.
    "comprehension": (
        "def f(items, gate):\n"
        "    return [i for i in items if i > gate]\n"
    ),
    # `except … as` and `global`.
    "except-and-global": (
        "COUNT = 0\n"
        "def f():\n"
        "    global COUNT\n"
        "    try:\n"
        "        COUNT += 1\n"
        "    except ValueError as exc:\n"
        "        return str(exc)\n"
    ),
    # A method reading its own module's globals and its own class.
    "module-globals": (
        "import math\n"
        "LIMIT = 3\n"
        "class C:\n"
        "    def f(self):\n"
        "        return math.sqrt(LIMIT) + self.x\n"
    ),
}


@pytest.mark.parametrize("shape", sorted(UNBOUND_VIOLATIONS))
def test_unbound_name_guard_catches(shape):
    from tests.test_no_unbound_names import offenders_in
    found = offenders_in(UNBOUND_VIOLATIONS[shape], "probe.py")
    assert found, f"the {shape} spelling walked past the guard"


@pytest.mark.parametrize("shape", sorted(UNBOUND_CLEAN))
def test_unbound_name_guard_clears(shape):
    """A false positive here gets the guard deleted, so these matter as much
    as the violations do."""
    from tests.test_no_unbound_names import offenders_in
    found = offenders_in(UNBOUND_CLEAN[shape], "probe.py")
    assert not found, f"the guard fired on a legitimate {shape}: {found}"


# ── the context-menu seam ────────────────────────────────────────────────────
#
# Both spellings matter. The direct `menu.exec(...)` is the hang the guard
# exists to prevent; the by-name import is subtler — it leaves the seam in
# place and still unpatchable, because the function is bound into the importing
# module's globals before the fixture ever runs.

MENU_VIOLATIONS = {
    "direct-exec": (
        "def open_it(menu, btn):\n"
        "    menu.exec(btn.mapToGlobal(btn.rect().bottomLeft()))\n"
    ),
    "exec-underscore": (
        "def open_it(menu, pos):\n"
        "    menu.exec_(pos)\n"
    ),
    "attribute-menu": (
        "class W:\n"
        "    def open_it(self, pos):\n"
        "        self._menu.exec(pos)\n"
    ),
    "imported-by-name": (
        "from widgets.menu_exec import exec_menu\n"
        "def open_it(menu, pos):\n"
        "    return exec_menu(menu, pos)\n"
    ),
}

MENU_CLEAN = {
    "through-the-seam": (
        "from widgets import menu_exec\n"
        "def open_it(menu, btn):\n"
        "    return menu_exec.exec_menu(\n"
        "        menu, btn.mapToGlobal(btn.rect().bottomLeft()))\n"
    ),
    # A dialog's exec is the *other* guard's business, and is patchable.
    "a-dialog-not-a-menu": (
        "def ask(dlg):\n"
        "    return dlg.exec()\n"
    ),
}


@pytest.mark.parametrize("shape", sorted(MENU_VIOLATIONS))
def test_menu_seam_guard_catches(tmp_path, monkeypatch, shape):
    path = _write(tmp_path, f"probe_{shape}.py", MENU_VIOLATIONS[shape])
    exc = _run_scan(monkeypatch, "tests.test_menu_exec_seam",
                    "test_no_module_opens_a_context_menu_directly", [path])
    assert exc is not None, f"the {shape} spelling walked past the guard"


@pytest.mark.parametrize("shape", sorted(MENU_CLEAN))
def test_menu_seam_guard_clears(tmp_path, monkeypatch, shape):
    path = _write(tmp_path, f"probe_{shape}.py", MENU_CLEAN[shape])
    exc = _run_scan(monkeypatch, "tests.test_menu_exec_seam",
                    "test_no_module_opens_a_context_menu_directly", [path])
    assert exc is None, f"the guard fired on a legitimate {shape}: {exc}"


# ── swallow / swallowed ──────────────────────────────────────────────────────
#
# `with swallowed():` raises AttributeError: __enter__ *before* its body, so
# the guarded work never runs at all. It shipped in
# `fold_change_controls_view._open_editor`, where it meant the per-sample
# control editor could not be opened by the one control that opens it.

SAFE_VIOLATIONS = {
    # The shape that shipped.
    "with-swallowed": (
        "from core.safe import swallowed\n"
        "def f(ctx):\n"
        "    with swallowed():\n"
        "        risky(ctx)\n"
    ),
    # Same thing reached through the module, which a name-only check misses.
    "with-swallowed-qualified": (
        "from core import safe\n"
        "def f(ctx):\n"
        "    with safe.swallowed('note'):\n"
        "        risky(ctx)\n"
    ),
    # The mirror image: the context manager called and dropped.
    "swallow-as-statement": (
        "from core.safe import swallow\n"
        "def f(ctx):\n"
        "    swallow('note')\n"
        "    risky(ctx)\n"
    ),
    # A suppression logged where nothing was suppressed.
    "swallowed-outside-except": (
        "from core.safe import swallowed\n"
        "def f(gate):\n"
        "    if gate is None:\n"
        "        swallowed('no gate')\n"
    ),
}

SAFE_CLEAN = {
    "with-swallow": (
        "from core.safe import swallow\n"
        "def f(ctx):\n"
        "    with swallow('note'):\n"
        "        risky(ctx)\n"
    ),
    # The overwhelmingly common correct use, and the one a naive rule would
    # flag: `swallowed()` as a bare statement, inside a handler.
    "swallowed-in-except": (
        "from core.safe import swallowed\n"
        "def f(ctx):\n"
        "    try:\n"
        "        risky(ctx)\n"
        "    except Exception:\n"
        "        swallowed('note')\n"
    ),
    # Nested a level down inside the handler — still covered.
    "swallowed-nested-in-except": (
        "from core.safe import swallowed\n"
        "def f(items):\n"
        "    try:\n"
        "        risky(items)\n"
        "    except Exception:\n"
        "        for _ in items:\n"
        "            swallowed('note')\n"
    ),
    # The pipeline-side twin, used correctly.
    "aw_safe-context-manager": (
        "from util.aw_safe import swallow\n"
        "def f(p):\n"
        "    with swallow('io'):\n"
        "        p.unlink()\n"
    ),
}


@pytest.mark.parametrize("shape", sorted(SAFE_VIOLATIONS))
def test_safe_helper_guard_catches(shape):
    from tests.test_safe_helpers_used_right import offenders_in
    found = offenders_in(SAFE_VIOLATIONS[shape], "probe.py")
    assert found, f"the {shape} spelling walked past the guard"


@pytest.mark.parametrize("shape", sorted(SAFE_CLEAN))
def test_safe_helper_guard_clears(shape):
    """A false positive gets this guard deleted, so the clean cases matter as
    much as the violations — `swallowed()` in an except block is the norm."""
    from tests.test_safe_helpers_used_right import offenders_in
    found = offenders_in(SAFE_CLEAN[shape], "probe.py")
    assert not found, f"the guard fired on a legitimate {shape}: {found}"


# ── the raw kept list of a dataset_z result ──────────────────────────────────

KEPT_VIOLATIONS = {
    "subscript of a bound result": (
        "from util.acquisition_record import dataset_z\n"
        "def f(record):\n"
        "    z = dataset_z(record)\n"
        "    return z['z_plane_indices_kept']\n"
    ),
    "get on a bound result": (
        "def f(record):\n"
        "    z = dataset_z(record) if record else {}\n"
        "    return z.get('z_plane_indices_kept')\n"
    ),
    "subscript of the call": (
        "def f(record):\n"
        "    return dataset_z(record)['z_plane_indices_kept']\n"
    ),
    "get on a module-qualified call": (
        "def f(record):\n"
        "    return acquisition_record.dataset_z(record).get('z_plane_indices_kept')\n"
    ),
    "a bound result read inside a function nested in the binder": (
        "def f(record):\n"
        "    z = dataset_z(record)\n"
        "    def g():\n"
        "        return z['z_plane_indices_kept']\n"
        "    return g\n"
    ),
}
KEPT_CLEAN = {
    "the normalised key": (
        "def f(record):\n"
        "    z = dataset_z(record)\n"
        "    return z['kept']\n"
    ),
    "the raw key of a timepoint": (
        "def f(record):\n"
        "    z = dataset_z(record)\n"
        "    return [m.get('z_plane_indices_kept') for m in record['timepoints'].values()]\n"
    ),
    "the raw key of a dict that is not a dataset_z result": (
        "def f(meta):\n"
        "    return meta['z_plane_indices_kept']\n"
    ),
    # The name ``z`` is a dataset_z result in ``f`` only: another function's ``z`` is its own dict.
    "the same name bound to another dict in another function": (
        "def f(record):\n"
        "    z = dataset_z(record)\n"
        "    return z['kept']\n"
        "def g(meta):\n"
        "    z = dict(meta)\n"
        "    return z['z_plane_indices_kept']\n"
    ),
}


@pytest.mark.parametrize("shape", sorted(KEPT_VIOLATIONS))
def test_kept_planes_guard_catches(shape):
    from tests.test_zstack_shared_helpers import offenders_in
    assert offenders_in(KEPT_VIOLATIONS[shape], "probe.py"), f"the {shape} spelling walked past the guard"


@pytest.mark.parametrize("shape", sorted(KEPT_CLEAN))
def test_kept_planes_guard_clears(shape):
    from tests.test_zstack_shared_helpers import offenders_in
    found = offenders_in(KEPT_CLEAN[shape], "probe.py")
    assert not found, f"the guard fired on a legitimate {shape}: {found}"


# ── the viewers' Z steps: one owner each ─────────────────────────────────────

Z_VIEWER_VIOLATIONS = {
    "an acquisition plane mapped to a page inline": (
        "def f(numbers, measured_index):\n"
        "    return numbers.index(measured_index + 1)\n"
    ),
    "the held test of the inline mapping": (
        "def f(numbers, measured_index):\n"
        "    return measured_index + 1 in numbers\n"
    ),
    "the inline mapping through an attribute": (
        "def f(zf):\n"
        "    return zf.numbers.index(3)\n"
    ),
    "a bar's planes set by hand": (
        "def f(bar, depth):\n"
        "    bar.set_planes(depth, measured_index=None)\n"
    ),
    "a bar constructed by hand": (
        "def f(ctx, parent):\n"
        "    return ctx.widgets.register('k', ZBar(ctx, parent))\n"
    ),
    "a bar constructed through its module": (
        "def f(ctx, parent):\n"
        "    return z_bar_view.ZBar(ctx, parent)\n"
    ),
    "a bar marked unavailable by hand": (
        "def f(bar):\n"
        "    bar.set_unavailable('no input')\n"
    ),
    "a read built acquisition by hand": (
        "def f(i):\n"
        "    return ZRead('plane', i, acquisition=True)\n"
    ),
    "a read marked acquisition by hand": (
        "def f(read, kept):\n"
        "    return replace(read, acquisition=True, kept=kept)\n"
    ),
    "a has-stacks test from the field's depth and the handling": (
        "def f(z_block, depth):\n"
        "    return ZField(bool(z_block.get('handling')) or depth > 1, depth)\n"
    ),
    "a has-stacks keyword from the z block's existence": (
        "def f(info, depth):\n"
        "    return PlaygroundZ(stacks=depth > 1 or bool(info.get('z')), depth=depth)\n"
    ),
    "a has-stacks keyword from the handling": (
        "def f(handling, ref):\n"
        "    return PlaygroundZ(stacks=ref is not None and bool(handling), depth=1)\n"
    ),
}
Z_VIEWER_CLEAN = {
    "a name that is not the numbering": (
        "def f(pages, i):\n"
        "    return pages.index(i + 1)\n"
    ),
    "a membership test that is not the held test": (
        "def f(numbers, x):\n"
        "    return x in numbers\n"
    ),
    "the one per-dataset rule": (
        "def f(ctx, depth):\n"
        "    return ZField(dataset_offers_z_bar(ctx), depth)\n"
    ),
    "a loose file's own depth, with no run": (
        "def f(depth):\n"
        "    return PlaygroundZ(stacks=depth > 1, depth=depth)\n"
    ),
    "the bar's own sync": (
        "def f(bar, z):\n"
        "    bar.sync(stacks=True, depth=z.depth)\n"
    ),
    "a read replaced without marking it": (
        "def f(read):\n"
        "    return replace(read, acquisition=False)\n"
    ),
    "a plain read built directly": (
        "def f(i):\n"
        "    return ZRead('plane', i)\n"
    ),
    "a read marked by the one helper": (
        "def f(read, kept):\n"
        "    return measured_read(read, kept)\n"
    ),
}


# ── a second walk of a dataset's first image to count its planes ─────────────

FIRST_IMAGE_VIOLATIONS = {
    "an archive walked by name, pages counted": (
        "def depth(archive):\n"
        "    with zipfile.ZipFile(archive) as zf:\n"
        "        for name in zf.namelist():\n"
        "            with zf.open(name) as fh:\n"
        "                return page_count(fh)\n"
    ),
    "an archive walked by infolist, qualified call": (
        "def depth(archive):\n"
        "    member = next(i for i in zf.infolist() if is_run_input_member(i.filename))\n"
        "    return zstack.page_count(zf.open(member))\n"
    ),
    "a folder globbed, pages counted": (
        "def depth(folder):\n"
        "    return page_count(next(Path(folder).rglob('*.tif')))\n"
    ),
    "the review repository's refs, counted": (
        "def depth(repo, well):\n"
        "    for ref in repo.images_for_well(well, 'gfp')[0].values():\n"
        "        return ImageRepository.page_count(ref)\n"
    ),
    "a walk inside a nested function": (
        "def outer():\n"
        "    def depth(zf):\n"
        "        return imgref_page_count(zf.namelist()[0])\n"
        "    return depth\n"
    ),
}
FIRST_IMAGE_CLEAN = {
    "the shared probe": (
        "def depth(archive):\n"
        "    return first_member_depth(archive)\n"
    ),
    "a page count of a file in hand": (
        "def depth(path):\n"
        "    return page_count(path)\n"
    ),
    "a listing that counts nothing": (
        "def names(zf):\n"
        "    return sorted(zf.namelist())\n"
    ),
}


@pytest.mark.parametrize("shape", sorted(Z_VIEWER_VIOLATIONS))
def test_z_viewer_guard_catches(shape):
    from tests.test_zstack_shared_helpers import z_viewer_offenders_in
    assert z_viewer_offenders_in(Z_VIEWER_VIOLATIONS[shape], "review/probe.py"), f"the {shape} spelling walked past the guard"


@pytest.mark.parametrize("shape", sorted(Z_VIEWER_CLEAN))
def test_z_viewer_guard_clears(shape):
    from tests.test_zstack_shared_helpers import z_viewer_offenders_in
    found = z_viewer_offenders_in(Z_VIEWER_CLEAN[shape], "review/probe.py")
    assert not found, f"the guard fired on a legitimate {shape}: {found}"


@pytest.mark.parametrize("owner, source", [
    ("review/data/dataset_dims.py", "def f(numbers, i):\n    return numbers.index(i + 1)\n"),
    ("review/core/z_bar_view.py", "def f(bar, ctx):\n    bar.set_planes(1)\n    return ZBar(ctx)\n"),
    ("review/domain/z_view.py", "def f(read, kept):\n    return replace(read, acquisition=True, kept=kept)\n"),
    ("review/core/z_bar_view.py", "def f(self):\n    self.set_unavailable('x')\n"),
    ("review/domain/z_view.py", "def f(i):\n    return ZRead('plane', i, acquisition=True)\n"),
])
def test_z_viewer_guard_lets_each_owner_do_its_own_step(owner, source):
    from tests.test_zstack_shared_helpers import z_viewer_offenders_in
    assert not z_viewer_offenders_in(source, owner)


# ── the words of a chip and a label: one assembly ────────────────────────────

Z_WORDS_VIOLATIONS = {
    "a chip_text call by name": (
        "from review.domain.z_view import chip_text\n"
        "def f(view, block):\n"
        "    return chip_text(view, z_block=block, field_record=None)\n"
    ),
    "a chip_text call through its module": (
        "def f(view, block):\n"
        "    return z_view.chip_text(view, z_block=block, field_record=None)\n"
    ),
    "a chip_text call through an alias": (
        "from review.domain.z_view import chip_text as words\n"
        "def f(view, block):\n"
        "    return words(view, z_block=block, field_record=None)\n"
    ),
    "a label_token call": (
        "def f(view, block):\n"
        "    return label_token(view, z_block=block, field_record=None)\n"
    ),
    "a label_token call through an alias": (
        "from review.domain.z_view import label_token as token\n"
        "def f(view, block):\n"
        "    return token(view, z_block=block, field_record=None)\n"
    ),
}

Z_WORDS_CLEAN = {
    "the shared assembly": (
        "from review.data.frame_load import field_chip\n"
        "def f(ctx, view):\n"
        "    return field_chip(ctx, view, well='A01', fov='1', tp='0')\n"
    ),
    "the shared label": (
        "def f(ctx, view):\n"
        "    return field_label(ctx, view, well='A01')\n"
    ),
    "the tiles note and the tuning sentence, which are not a field's chip": (
        "def f(block, view):\n"
        "    return tiles_note(block), tuning_text(view, z_block=block, field_record=None)\n"
    ),
    "a function that is only named chip_text": (
        "def f(chip_text):\n"
        "    return chip_text\n"
    ),
}


@pytest.mark.parametrize("shape", sorted(Z_WORDS_VIOLATIONS))
def test_z_words_guard_catches(shape):
    from tests.test_zstack_shared_helpers import z_words_offenders_in
    assert z_words_offenders_in(Z_WORDS_VIOLATIONS[shape], "probe.py"), f"the {shape} spelling walked past the guard"


@pytest.mark.parametrize("shape", sorted(Z_WORDS_CLEAN))
def test_z_words_guard_clears(shape):
    from tests.test_zstack_shared_helpers import z_words_offenders_in
    found = z_words_offenders_in(Z_WORDS_CLEAN[shape], "probe.py")
    assert not found, f"the guard fired on a legitimate {shape}: {found}"


@pytest.mark.parametrize("owner", ["review/domain/z_view.py", "review/data/frame_load.py"])
def test_z_words_guard_lets_each_owner_call_the_words(owner):
    from tests.test_zstack_shared_helpers import z_words_offenders_in
    assert not z_words_offenders_in("def f(v, b):\n    return chip_text(v, z_block=b, field_record=None)\n", owner)


STEP_WORDING_VIOLATIONS = {
    "a_plain_string": 'text = "11 planes, 0.5 µm apart"\n',
    "an_fstring_piece": 'def f(step):\n    return f"{step:g} µm apart"\n',
    "a_concatenated_piece": 'def f(step):\n    return str(step) + " µm apart"\n',
}
STEP_WORDING_CLEAN = {
    "the_helper_call": "from util.z_words import step_clause\ndef f(step):\n    return step_clause(step)\n",
    "a_docstring_quoting_it": 'def f():\n    """Reads ``µm apart`` from the helper."""\n',
    "another_unit": 'text = "120 µm across"\n',
}


@pytest.mark.parametrize("shape", sorted(STEP_WORDING_VIOLATIONS))
def test_step_wording_guard_catches(shape):
    from tests.test_zstack_shared_helpers import step_wording_offenders_in
    assert step_wording_offenders_in(STEP_WORDING_VIOLATIONS[shape], "probe.py"), f"the {shape} spelling walked past the guard"


@pytest.mark.parametrize("shape", sorted(STEP_WORDING_CLEAN))
def test_step_wording_guard_clears(shape):
    from tests.test_zstack_shared_helpers import step_wording_offenders_in
    found = step_wording_offenders_in(STEP_WORDING_CLEAN[shape], "probe.py")
    assert not found, f"the guard fired on a legitimate {shape}: {found}"


def test_step_wording_guard_lets_the_helper_own_the_words():
    from tests.test_zstack_shared_helpers import step_wording_offenders_in
    assert not step_wording_offenders_in('x = "0.5 µm apart"\n', "util/z_words.py")


@pytest.mark.parametrize("shape", sorted(FIRST_IMAGE_VIOLATIONS))
def test_first_image_walk_guard_catches(shape):
    from tests.test_zstack_shared_helpers import first_image_walks
    assert first_image_walks(FIRST_IMAGE_VIOLATIONS[shape], "probe.py"), f"the {shape} spelling walked past the guard"


@pytest.mark.parametrize("shape", sorted(FIRST_IMAGE_CLEAN))
def test_first_image_walk_guard_clears(shape):
    from tests.test_zstack_shared_helpers import first_image_walks
    found = first_image_walks(FIRST_IMAGE_CLEAN[shape], "probe.py")
    assert not found, f"the guard fired on a legitimate {shape}: {found}"


# ── a disabled feature's state slice ─────────────────────────────────────────
#
# `AppState.__getattr__` raises for a removable feature's slice when that
# feature is not in FEATURES. The bar renderer reached `ctx.state.stats` behind
# a `getattr` default, which cannot help — the default covers a missing
# attribute on an object that already exists, and reaching the object is what
# raises. A profile build without Statistics hit it on every bar redraw.

SLICE_VIOLATIONS = {
    "plain-attribute": (
        "def draw(ctx):\n"
        "    return ctx.state.stats.pairwise\n"
    ),
    "behind-a-getattr-default": (
        "def draw(ctx):\n"
        "    return list(getattr(ctx.state.stats, 'pairwise', []) or [])\n"
    ),
    "assignment-into-the-slice": (
        "def restore(ctx, groups):\n"
        "    ctx.state.stats.groups = groups\n"
    ),
    "another-removable-feature": (
        "def draw(ctx):\n"
        "    return ctx.state.multivariate.loadings\n"
    ),
}

SLICE_CLEAN = {
    "through-feature-slice": (
        "def draw(ctx):\n"
        "    st = ctx.state.feature_slice('stats')\n"
        "    if st is None:\n"
        "        return []\n"
        "    return list(getattr(st, 'pairwise', []) or [])\n"
    ),
    # Kept-forever slices cannot be absent, so they are not the subject.
    "a-slice-that-is-never-removed": (
        "def draw(ctx):\n"
        "    return ctx.state.bar.tp_selections\n"
    ),
    # A same-named attribute on something that is not the state bundle.
    "not-the-state-bundle": (
        "def draw(run):\n"
        "    return run.results.stats.mean\n"
    ),
}


@pytest.mark.parametrize("shape", sorted(SLICE_VIOLATIONS))
def test_feature_slice_attribute_guard_catches(tmp_path, monkeypatch, shape):
    path = _write(tmp_path, f"probe_{shape}.py", SLICE_VIOLATIONS[shape])
    exc = _run_scan(monkeypatch, "tests.test_disabled_feature_slices",
                    "test_no_code_outside_a_feature_reaches_its_slice_by_attribute",
                    [path])
    assert exc is not None, f"the {shape} spelling walked past the guard"


@pytest.mark.parametrize("shape", sorted(SLICE_CLEAN))
def test_feature_slice_attribute_guard_clears(tmp_path, monkeypatch, shape):
    """The kept-forever case matters most: flagging `state.bar` would push
    every caller through a `None` check for something that cannot be None."""
    path = _write(tmp_path, f"probe_{shape}.py", SLICE_CLEAN[shape])
    exc = _run_scan(monkeypatch, "tests.test_disabled_feature_slices",
                    "test_no_code_outside_a_feature_reaches_its_slice_by_attribute",
                    [path])
    assert exc is None, f"the guard fired on a legitimate {shape}: {exc}"


# ── deleting a directory the archive only partly covers ──────────────────────
#
# The shape that shipped is the indirect one: the two worst sites never named
# ``atomic_zip`` in the function that did the deleting, they zipped through a
# one-line helper in the same module. A guard that only looked for a literal
# ``atomic_zip`` beside the ``rmtree`` found two of the four sites and read as
# a completed sweep.

UNARCHIVED_DELETE_VIOLATIONS = {
    # Zips an extension-filtered subset, then removes the whole folder.
    "direct": (
        "import shutil\n"
        "from util.zip_write import atomic_zip\n"
        "def pack(folder, target):\n"
        "    tifs = [p for p in folder.iterdir() if p.suffix == '.tif']\n"
        "    with atomic_zip(target) as zf:\n"
        "        for t in tifs:\n"
        "            zf.write(t, arcname=t.name)\n"
        "    shutil.rmtree(folder, ignore_errors=True)\n"
    ),
    # The archive write is one call away, in the same module.
    "through-a-local-helper": (
        "import shutil\n"
        "from util.zip_write import atomic_zip\n"
        "def _zip_it(folder, target):\n"
        "    with atomic_zip(target) as zf:\n"
        "        for t in folder.glob('*.tif'):\n"
        "            zf.write(t, arcname=t.name)\n"
        "def stage(folder, target):\n"
        "    _zip_it(folder, target)\n"
        "    shutil.rmtree(folder)\n"
    ),
    # Two hops, still the same module.
    "through-two-local-helpers": (
        "from util.zip_write import atomic_zip\n"
        "from pipeline.io import remove_directory\n"
        "def _write(target, files):\n"
        "    with atomic_zip(target) as zf:\n"
        "        for f in files:\n"
        "            zf.write(f, arcname=f.name)\n"
        "def _pack(folder, target):\n"
        "    _write(target, list(folder.glob('*.tif')))\n"
        "def consume(folder, target):\n"
        "    _pack(folder, target)\n"
        "    remove_directory(folder)\n"
    ),
}

UNARCHIVED_DELETE_CLEAN = {
    # The fixed shape: delete what was archived, keep the rest.
    "routes-through-the-helper": (
        "from util.zip_write import atomic_zip, replace_folder_with_archive\n"
        "def pack(folder, target):\n"
        "    tifs = [p for p in folder.iterdir() if p.suffix == '.tif']\n"
        "    with atomic_zip(target) as zf:\n"
        "        for t in tifs:\n"
        "            zf.write(t, arcname=t.name)\n"
        "    replace_folder_with_archive(folder, tifs)\n"
    ),
    # Writes an archive and removes nothing.
    "no-removal": (
        "from util.zip_write import atomic_zip\n"
        "def pack(folder, target):\n"
        "    with atomic_zip(target) as zf:\n"
        "        for t in folder.glob('*.tif'):\n"
        "            zf.write(t, arcname=t.name)\n"
    ),
    # Removes a directory and writes no archive — most of the tree.
    "no-archive": (
        "import shutil\n"
        "def clear(dest):\n"
        "    shutil.rmtree(dest, ignore_errors=True)\n"
    ),
    # A name this module never binds is not followed, whatever the repo-wide
    # closure knows about that name elsewhere. The guard is handed
    # `compress_images_to_zip` as a known writer and must still clear this,
    # because nothing here imports or defines it.
    "known-writer-name-but-no-binding": (
        "import shutil\n"
        "def stage(folder, target):\n"
        "    obj.compress_images_to_zip(folder, target)\n"
        "    shutil.rmtree(folder)\n"
    ),
    # The propagation is module-local on purpose: a same-named helper in some
    # other module must not make this function an archive writer.
    "same-name-helper-lives-elsewhere": (
        "import shutil\n"
        "from somewhere.else_ import _zip_it\n"
        "def stage(folder, target):\n"
        "    _zip_it(folder, target)\n"
        "    shutil.rmtree(folder)\n"
    ),
}


#: Handed to the guard as the repo-wide closure, so the two shapes below that
#: turn on an imported writer are measured against a name it really knows.
_KNOWN_WRITERS = frozenset({"compress_images_to_zip"})


@pytest.mark.parametrize("shape", sorted(UNARCHIVED_DELETE_VIOLATIONS))
def test_unarchived_delete_guard_catches(shape):
    from tests.test_no_unarchived_delete import offenders_in
    found = offenders_in(UNARCHIVED_DELETE_VIOLATIONS[shape], "probe.py",
                         _KNOWN_WRITERS)
    assert found, f"the {shape} spelling walked past the guard"


@pytest.mark.parametrize("shape", sorted(UNARCHIVED_DELETE_CLEAN))
def test_unarchived_delete_guard_clears(shape):
    from tests.test_no_unarchived_delete import offenders_in
    found = offenders_in(UNARCHIVED_DELETE_CLEAN[shape], "probe.py",
                         _KNOWN_WRITERS)
    assert not found, f"the guard fired on a legitimate {shape}: {found}"


def test_unarchived_delete_guard_follows_a_writer_across_an_import():
    """The shape that blinded this guard when `compress_images_to_zip` moved.

    `process_well_zip_task` reached `atomic_zip` only through a function that
    left `process_microscopy.py` for `pipeline/io.py`. The module-local
    closure stopped following it there, both real pairings in that file went
    unseen, and the suite went **greener** rather than red.
    """
    from tests.test_no_unarchived_delete import offenders_in
    source = (
        "import shutil\n"
        "from pipeline.io import compress_images_to_zip\n"
        "def pack_and_clear(folder, target):\n"
        "    compress_images_to_zip(folder, target)\n"
        "    shutil.rmtree(folder)\n"
    )
    assert not offenders_in(source, "probe.py"), (
        "without the repo-wide closure there is nothing to follow")
    assert offenders_in(source, "probe.py", _KNOWN_WRITERS), (
        "an imported archive writer the module binds must still be followed")


# ── figures registered without a stable preference key ───────────────────────
#
# The guard reads `_FIG_PREF_KEY_MAP` from the real module, so what these
# exercise is the half that can drift silently: which call sites the scan
# recognises as registering a figure, and which lookalikes it must not.

FIGURE_REGISTRATION_SEEN = {
    "plain-register": (
        "def build(ctx, frame):\n"
        "    reg = ctx.widgets\n"
        "    reg.register('_sp_fig', card.figure)\n"
    ),
    "register-through-the-context": (
        "def build(ctx, frame):\n"
        "    ctx.widgets.register('_mv_fig', card.figure)\n"
    ),
    "register-used-as-an-expression": (
        "def build(ctx, frame):\n"
        "    fig = reg.register('_stats_fig', _StatsFigure(figsize=(5, 2.8)))\n"
        "    return fig\n"
    ),
}

FIGURE_REGISTRATION_UNSEEN = {
    # `_is_line_fig` is a predicate on the export sidebar, not a figure, and it
    # appears as a bare literal elsewhere in the tree. Matching every string
    # that ends in `_fig` would drag it in and demand a key for it.
    "a-bare-literal-that-is-not-a-registration": (
        "def f(app, fig):\n"
        "    if getattr(app, '_line_fig', None) is fig:\n"
        "        return '_is_line_fig'\n"
    ),
    "registering-something-that-is-not-a-figure": (
        "def build(ctx, frame):\n"
        "    ctx.widgets.register('_sp_canvas', card.canvas)\n"
    ),
}


@pytest.mark.parametrize("shape", sorted(FIGURE_REGISTRATION_SEEN))
def test_figure_pref_key_guard_sees(shape):
    from tests.test_figure_pref_keys import _registered_figure_names
    found = _registered_figure_names(FIGURE_REGISTRATION_SEEN[shape])
    assert found, f"the {shape} spelling registered a figure the guard cannot see"


@pytest.mark.parametrize("shape", sorted(FIGURE_REGISTRATION_UNSEEN))
def test_figure_pref_key_guard_ignores(shape):
    from tests.test_figure_pref_keys import _registered_figure_names
    found = _registered_figure_names(FIGURE_REGISTRATION_UNSEEN[shape])
    assert not found, f"the guard read a {shape} as a figure registration: {found}"


# ── a function that can return None but does not say so ──────────────────────

OPTIONAL_RETURN_VIOLATIONS = {
    "bare-return": (
        "def f(xs):\n"
        "    if not xs:\n"
        "        return\n"
        "    return xs[0]\n"
    ),
    "explicit-none": (
        "def f(xs):\n"
        "    if not xs:\n"
        "        return None\n"
        "    return xs[0]\n"
    ),
    "none-after-the-value": (
        "def f(xs):\n"
        "    for x in xs:\n"
        "        if x:\n"
        "            return x\n"
        "    return None\n"
    ),
    "inside-a-method": (
        "class C:\n"
        "    def f(self, xs):\n"
        "        if not xs:\n"
        "            return None\n"
        "        return xs[0]\n"
    ),
}

OPTIONAL_RETURN_CLEAN = {
    "declared": (
        "def f(xs) -> int | None:\n"
        "    if not xs:\n"
        "        return None\n"
        "    return xs[0]\n"
    ),
    "declared-with-Optional": (
        "from typing import Optional\n"
        "def f(xs) -> Optional[int]:\n"
        "    if not xs:\n"
        "        return\n"
        "    return xs[0]\n"
    ),
    "never-returns-none": (
        "def f(xs):\n"
        "    if not xs:\n"
        "        return 0\n"
        "    return xs[0]\n"
    ),
    "only-returns-none": (
        "def f(xs):\n"
        "    if not xs:\n"
        "        return\n"
        "    return\n"
    ),
    # The None belongs to a nested function, not to this one. Counting it would
    # flag every factory whose inner callable can return None.
    "the-none-is-a-nested-functions": (
        "def outer(xs):\n"
        "    def inner():\n"
        "        return None\n"
        "    return inner\n"
    ),
    # Falling off the end is the same defect and is deliberately out of scope:
    # separating a real fall-off from an unreachable one needs flow analysis,
    # and a guard with false positives gets deleted.
    "implicit-fall-off-is-not-claimed": (
        "def f(xs):\n"
        "    for x in xs:\n"
        "        if x:\n"
        "            return x\n"
    ),
}


@pytest.mark.parametrize("shape", sorted(OPTIONAL_RETURN_VIOLATIONS))
def test_optional_return_guard_catches(shape):
    from tests.test_optional_returns_declared import offenders_in
    found = offenders_in(OPTIONAL_RETURN_VIOLATIONS[shape], "probe.py")
    assert found, f"the {shape} spelling walked past the guard"


@pytest.mark.parametrize("shape", sorted(OPTIONAL_RETURN_CLEAN))
def test_optional_return_guard_clears(shape):
    from tests.test_optional_returns_declared import offenders_in
    found = offenders_in(OPTIONAL_RETURN_CLEAN[shape], "probe.py")
    assert not found, f"the guard fired on a legitimate {shape}: {found}"


# ── text columns of a loaded plate ──────────────────────────────────────────

TEXT_COLUMN_VIOLATIONS = {
    # The shape that shipped: five call sites normalised the FOV column this
    # way, and every one raised on the first plate whose fields are not
    # numbered from one.
    "direct-fov-fill": 'def f(df):\n    return df["fov"].fillna("1")\n',
    # The `.loc[mask, "timepoint"]` spelling, whose slice is a tuple — the
    # barplot renderer's fallback read the timepoint column that way.
    "loc-tuple-slice": 'def f(df, m):\n    return df.loc[m, "timepoint"].fillna("")\n',
    # A category-preserving call in between changes nothing: `copy()` returns a
    # categorical, so the fill still validates against the category list.
    "through-a-copy": 'def f(df):\n    return df["fov"].copy().fillna("1")\n',
}

TEXT_COLUMN_CLEAN = {
    # `astype` has already widened the column away from the categorical, so
    # there is no category list left to validate against.
    "after-astype": 'def f(df):\n    return df["fov"].astype(str).fillna("")\n',
    # A numeric column is never stored as categories.
    "numeric-column": 'def f(df):\n    return df["QC_Pass"].fillna(1)\n',
    # The helper is the sanctioned route.
    "through-the-helper": "def f(df):\n    return fov_text(df)\n",
}


@pytest.mark.parametrize("shape", sorted(TEXT_COLUMN_VIOLATIONS))
def test_text_column_guard_catches(shape):
    from tests.test_text_column_access import offenders_in
    found = offenders_in(TEXT_COLUMN_VIOLATIONS[shape], "probe.py")
    assert found, f"the {shape} spelling walked past the guard"


@pytest.mark.parametrize("shape", sorted(TEXT_COLUMN_CLEAN))
def test_text_column_guard_clears(shape):
    from tests.test_text_column_access import offenders_in
    found = offenders_in(TEXT_COLUMN_CLEAN[shape], "probe.py")
    assert not found, f"the guard fired on a legitimate {shape}: {found}"


# ── one definition of a run's remote directory ──────────────────────────────

_RUN_DIR_GUARD = (
    "tests.test_one_definition_of_the_run_dir",
    "test_only_the_funnel_spells_the_run_directory",
)

#: The guard refuses to run without its anchor — a scan surface with no funnel
#: in it means it has nothing to compare against, and it says so rather than
#: passing. Each synthetic source therefore carries the definition, which is
#: also what the real repo looks like.
_FUNNEL_STUB = (
    'def remote_run_dir(host, run_id):\n'
    '    return f"{host.remote_staging_dir}/runs/{run_id}"\n\n\n'
)

RUN_DIR_VIOLATIONS = {
    # The plain tenth site, in whatever module an extraction put it.
    "f-string": 'def d(host, run_id):\n'
                '    return f"{host.remote_staging_dir}/runs/{run_id}/out"\n',
    # A different spelling of the run id — three were in use, and a fourth
    # would have been just as invisible to a guard keyed on the interpolation.
    "attribute-spelling": 'def d(host, run):\n'
                          '    return f"{host.remote_staging_dir}/runs/{run.run_id}"\n',
    # Implicit concatenation, which is one JoinedStr with the static parts split.
    "split-literal": 'def d(host, run_id):\n'
                     '    return (f"{host.remote_staging_dir}/ru"\n'
                     '            f"ns/{run_id}/out")\n',
    # The four spellings that are not f-strings at all. Reading only
    # `ast.JoinedStr` made each of these a way around the rule, and
    # `PurePosixPath` is already imported in the module the guard holds.
    "percent-format": 'def d(staging, run_id):\n'
                      '    return "%s/runs/%s" % (staging, run_id)\n',
    "str-format": 'def d(staging, run_id):\n'
                  '    return "{}/runs/{}".format(staging, run_id)\n',
    "concatenation": 'def d(staging, run_id):\n'
                     '    return staging + "/runs/" + run_id\n',
    "posixpath-join": 'import posixpath\n'
                      'def d(staging, run_id):\n'
                      '    return posixpath.join(staging, "runs", run_id)\n',
    "purepath-div": 'from pathlib import PurePosixPath\n'
                    'def d(staging, run_id):\n'
                    '    return str(PurePosixPath(staging) / "runs" / run_id)\n',
}

RUN_DIR_CLEAN = {
    # The dataset address, which is a different thing with its own definition.
    "dataset-dir": 'def d(host, key):\n'
                   '    return f"{host.remote_staging_dir}/datasets/{key}"\n',
    # A path that merely mentions runs in prose.
    "prose": 'MSG = "look under runs/ on the host"\n',
    # A bare "runs" outside a path-building position is a word. The rule is
    # keyed on where the segment sits, not on the word itself, or every
    # sentence in the codebase that uses it would be a violation.
    "runs-as-a-word": 'HEADING = "runs"\nLABEL = ("runs", "wells")\n',
    # A join that is not building a run directory.
    "unrelated-join": 'def f(parts):\n    return "/".join(parts)\n',
    # The dataset address again, in the slash-free spelling.
    "dataset-join": 'import posixpath\n'
                    'def d(staging, key):\n'
                    '    return posixpath.join(staging, "datasets", key)\n',
}


@pytest.mark.parametrize("shape", sorted(RUN_DIR_VIOLATIONS))
def test_run_dir_guard_catches(tmp_path, monkeypatch, shape):
    bad = _write(tmp_path, f"bad_rundir_{shape}.py",
                 _FUNNEL_STUB + RUN_DIR_VIOLATIONS[shape])
    exc = _run_scan(monkeypatch, *_RUN_DIR_GUARD, [bad])
    assert exc is not None and bad.name in str(exc), (
        f"the {shape} spelling walked past the guard")


@pytest.mark.parametrize("shape", sorted(RUN_DIR_CLEAN))
def test_run_dir_guard_clears(tmp_path, monkeypatch, shape):
    good = _write(tmp_path, f"good_rundir_{shape}.py",
                  _FUNNEL_STUB + RUN_DIR_CLEAN[shape])
    assert _run_scan(monkeypatch, *_RUN_DIR_GUARD, [good]) is None, (
        f"the guard fired on a legitimate {shape}")

def test_run_dir_guard_refuses_without_its_anchor(tmp_path, monkeypatch):
    """Every case above prepends the funnel, so none of them tests the anchor.

    The guard fails closed: a scan surface with no ``remote_run_dir`` in it
    means the funnel was renamed or moved out from under the guard, so it has
    nothing to compare offenders against and cannot know whether it found
    every spelling or simply read the wrong tree. Reporting *no violations*
    from that position is the fail-open shape this whole file exists to
    prevent.

    The surface here is deliberately **clean**. Feeding it a violation makes
    the guard fire for the ordinary reason, and the test then passes whether
    the anchor exists or not — which is how the first draft of this test
    measured nothing.
    """
    orphan = _write(tmp_path, "orphan_rundir.py", RUN_DIR_CLEAN["dataset-dir"])
    exc = _run_scan(monkeypatch, *_RUN_DIR_GUARD, [orphan])
    assert exc is not None, (
        "the guard passed on a scan surface with no funnel in it at all — it "
        "failed open, which is the one outcome it must not have")
    assert "remote_run_dir" in str(exc), (
        "the guard fired, but not about its missing anchor. Its message must "
        f"name the funnel it could not find; it said: {exc}")



# ── the run journal's well-state vocabulary ─────────────────────────────────

_JOURNAL_GUARD = (
    "tests.test_no_second_journal_vocabulary",
    "test_no_module_restates_the_journal_well_states",
)

JOURNAL_ROSTER_VIOLATIONS = {
    # The plain restatement — what a second reader would write for itself.
    "tuple": 'STATES = ("uploaded", "analysed", "fetched", "skipped")\n',
    # A list, and one state short of the real roster. A copy that has already
    # fallen behind is the case the three-name threshold exists to catch: it is
    # more suspect than a complete one, not less.
    "stale-list": 'for s in ["fetched", "skipped", "failed"]:\n    pass\n',
    # A set comprehension's source, which is still a literal collection.
    "set": 'TERMINAL = {"fetched", "failed", "not-fetched"}\n',
    # The shape that got past the first version of this guard. A dict of words
    # is presentation — until the module holding it never consults the
    # canonical roster, at which point it *is* the module's only list of the
    # states, and `_reconcile_fetch` proved what that costs by iterating one to
    # build a tally that then silently dropped every state it did not spell.
    # The evasion the first exemption allowed: the roster is spelled out, and
    # the only mention of WELL_STATES is prose. A whole-file substring test
    # read that as "consults the canonical roster" and waved the module
    # through — including `remote_runner.py`, where the defect happened.
    "roster-named-only-in-a-comment": (
        '# Ordered to match WELL_STATES.\n'
        'PHRASES = {"fetched": "fetched", "skipped": "skipped",\n'
        '           "failed": "failed", "not-fetched": "not fetched"}\n'
    ),
    "unanchored-label-dict": (
        'PHRASES = {"fetched": "fetched", "skipped": "skipped",\n'
        '           "failed": "failed", "not-fetched": "not fetched"}\n'
        'parts = [PHRASES[k] for k in PHRASES]\n'
    ),
}

JOURNAL_ROSTER_CLEAN = {
    # One state in a comparison is ordinary code, not a roster.
    "single-state": 'def f(rec):\n    return rec.state == "fetched"\n',
    # Two states grouped for one count — below the threshold, and the shape
    # `_well_tally` and the resume banner both legitimately use.
    "pair": 'DONE = ("analysed", "fetched")\n',
    # Labels: each state sits alone inside its own pair, so pairing a state
    # with the words shown for it is presentation, not a second definition.
    "label-pairs": (
        'ROWS = (("fetched", "Fetched"), ("skipped", "Skipped"),\n'
        '        ("failed", "Failed"), ("not-fetched", "Never fetched"))\n'
    ),
    # The same dict, in a module that does reach for the canonical roster. The
    # words are still presentation, and the order and completeness now come
    # from the one place that can supply them — which is the whole distinction.
    "anchored-label-dict": (
        'from services.run_journal import WELL_STATES\n'
        'PHRASES = {"fetched": "fetched", "skipped": "skipped",\n'
        '           "failed": "failed", "not-fetched": "not fetched"}\n'
        'parts = [PHRASES.get(k, k) for k in WELL_STATES]\n'
    ),
}


@pytest.mark.parametrize("shape", sorted(JOURNAL_ROSTER_VIOLATIONS))
def test_journal_vocabulary_guard_catches(tmp_path, monkeypatch, shape):
    bad = _write(tmp_path, f"bad_journal_{shape}.py",
                 JOURNAL_ROSTER_VIOLATIONS[shape])
    exc = _run_scan(monkeypatch, *_JOURNAL_GUARD, [bad])
    assert exc is not None and bad.name in str(exc), (
        f"the {shape} spelling walked past the guard")


@pytest.mark.parametrize("shape", sorted(JOURNAL_ROSTER_CLEAN))
def test_journal_vocabulary_guard_clears(tmp_path, monkeypatch, shape):
    good = _write(tmp_path, f"good_journal_{shape}.py",
                  JOURNAL_ROSTER_CLEAN[shape])
    assert _run_scan(monkeypatch, *_JOURNAL_GUARD, [good]) is None, (
        f"the guard fired on a legitimate {shape}")


# ── names that appear only in an annotation ─────────────────────────────────
#
# `from __future__ import annotations` is on every module here, so an
# annotation is stored as a string and never compiled as a load. The compiler
# never sees the name, which means `symtable` above cannot either, and ruff
# cannot because F821 is in this repo's ignore list. Extracting a module
# dropped a `Callable, Iterable` import down to `Callable` that way: the
# annotation still read `Iterable[Path | str]`, nothing raised at import or at
# call, and the whole fast lane stayed green.

ANNOTATION_VIOLATIONS = {
    # The shape that shipped: the annotation survives the import that fed it.
    "dropped-import": (
        "from collections.abc import Callable\n"
        "def f(also: Iterable[str] = ()) -> None: ...\n"
    ),
    # A return annotation, which is a separate node from the arguments.
    "return": "def f() -> Mapping[str, int]: ...\n",
    # A module-level annotated assignment.
    "annassign": "rows: Sequence[int] = []\n",
    # Nested inside a subscript, where a name is easiest to overlook.
    "nested": "def f(x: dict[str, Nowhere]) -> None: ...\n",
    # Keyword-only and *args/**kwargs carry annotations of their own.
    "kwonly": "def f(*rest: Nowhere, flag: bool = False) -> None: ...\n",
}

ANNOTATION_CLEAN = {
    # The same annotation, with the import it needs.
    "imported": (
        "from collections.abc import Callable, Iterable\n"
        "def f(also: Iterable[str] = ()) -> None: ...\n"
    ),
    # A TYPE_CHECKING import is the idiomatic way to annotate without paying
    # the runtime cost, and it binds the name as far as this guard is
    # concerned — flagging it would make the guard unusable.
    "type-checking": (
        "from typing import TYPE_CHECKING\n"
        "if TYPE_CHECKING:\n"
        "    from pathlib import Path\n"
        "def f(p: Path) -> None: ...\n"
    ),
    # A string forward reference resolves against a namespace this file cannot
    # see, so it is not this guard's to judge.
    "forward-ref": 'def f(x: "SomethingLater") -> None: ...\n',
    # Builtins and PEP 604 unions need no import at all.
    "builtin-union": "def f(x: str | None) -> list[int]: ...\n",
    # A class defined in the same module is bound by its own definition.
    "own-class": (
        "class Row: ...\n"
        "def f(r: Row) -> Row: return r\n"
    ),
    # An attribute path only loads its root, which is imported.
    "attribute": (
        "import collections.abc as abc\n"
        "def f(x: abc.Iterable) -> None: ...\n"
    ),
}


@pytest.mark.parametrize("shape", sorted(ANNOTATION_VIOLATIONS))
def test_annotation_name_guard_catches(shape):
    from tests.test_no_unbound_names import annotation_offenders_in
    found = annotation_offenders_in(ANNOTATION_VIOLATIONS[shape], "probe.py")
    assert found, f"the {shape} spelling walked past the guard"


@pytest.mark.parametrize("shape", sorted(ANNOTATION_CLEAN))
def test_annotation_name_guard_clears(shape):
    """The first cut of this guard allowlisted every name in `dir(typing)`,
    which swallows `Iterable`, `Callable`, `Mapping` and `Sequence` — exactly
    the names a dropped import loses. It passed on the real defect it was
    written for. A clean case that is too generous is how that happens."""
    from tests.test_no_unbound_names import annotation_offenders_in
    found = annotation_offenders_in(ANNOTATION_CLEAN[shape], "probe.py")
    assert not found, f"the guard fired on a legitimate {shape}: {found}"
# ── replacing a live JSON file by truncating it ─────────────────────────────

_ATOMIC_JSON_GUARD = (
    "tests.test_dataset_tool_integrity",
    "test_no_live_json_file_is_replaced_by_truncating_it",
)

#: Every spelling that truncates a destination holding JSON. The first is the
#: shape that shipped; the rest were each measured walking past an earlier
#: version of the guard, which matched only a literal `json.dumps` argument to
#: `write_text`.
ATOMIC_JSON_VIOLATIONS = {
    "direct": (
        'import json\n'
        'def save(p, x):\n'
        '    p.write_text(json.dumps(x, indent=2))\n'
    ),
    # The payload bound to a name first — one refactor away from the above.
    "two-step": (
        'import json\n'
        'def save(p, x):\n'
        '    payload = json.dumps(x, indent=2)\n'
        '    p.write_text(payload)\n'
    ),
    # `from json import dumps`, so the call has no `json.` prefix to match on.
    "bare-dumps": (
        'from json import dumps\n'
        'def save(p, x):\n'
        '    p.write_text(dumps(x))\n'
    ),
    # The payload is the *receiver* of `.encode()`, not an argument to it, so a
    # guard that only walks a call's arguments never reaches the `dumps`.
    "write-bytes": (
        'import json\n'
        'def save(p, x):\n'
        '    p.write_bytes(json.dumps(x).encode("utf-8"))\n'
    ),
    # The streaming form, straight onto the destination.
    "open-and-dump": (
        'import json\n'
        'def save(p, x):\n'
        '    with open(p, "w", encoding="utf-8") as fh:\n'
        '        json.dump(x, fh, indent=2)\n'
    ),
}

#: Shapes the guard must NOT fire on. Every one of these is real code in this
#: repository, and an earlier draft reported all of them as defects — a guard
#: whose failures are mostly false is a guard that gets deleted.
ATOMIC_JSON_CLEAN = {
    # The helper itself.
    "the-helper": (
        'from util.json_write import write_json_atomic\n'
        'def save(p, x):\n'
        '    write_json_atomic(p, x)\n'
    ),
    # A hand-rolled stage-and-rename: doing by hand what the helper does.
    "tmp-then-replace": (
        'import json, os\n'
        'def save(p, x):\n'
        '    tmp = p.with_suffix(".tmp")\n'
        '    tmp.write_text(json.dumps(x, indent=2))\n'
        '    os.replace(tmp, p)\n'
    ),
    # mkstemp + fdopen: the handle is a staging file, so streaming into it is
    # the rule rather than a breach of it.
    "mkstemp-and-dump": (
        'import json, os, tempfile\n'
        'def save(p, x):\n'
        '    fd, tmp = tempfile.mkstemp(dir=str(p.parent))\n'
        '    with os.fdopen(fd, "w") as fh:\n'
        '        json.dump(x, fh, indent=2)\n'
        '    os.replace(tmp, p)\n'
    ),
    # The staging write in a nested helper, the rename in its parent — the
    # shape `review/persistence/_io.atomic_write_json` uses, because its
    # rename is wrapped in a retry. Judging each nested `def` separately splits
    # the pair in half and reports the repo's most careful writer as a defect.
    "nested-write-parent-rename": (
        'import json, os\n'
        'def save(p, x):\n'
        '    tmp = p.with_suffix(".tmp")\n'
        '    def _write():\n'
        '        with open(tmp, "w") as fh:\n'
        '            json.dump(x, fh)\n'
        '    _write()\n'
        '    os.replace(tmp, p)\n'
    ),
    # Not JSON at all.
    "plain-text": (
        'def save(p, text):\n'
        '    p.write_text(text)\n'
    ),
}


@pytest.mark.parametrize("shape", sorted(ATOMIC_JSON_VIOLATIONS))
def test_atomic_json_guard_catches(tmp_path, monkeypatch, shape):
    bad = _write(tmp_path, f"bad_json_{shape}.py", ATOMIC_JSON_VIOLATIONS[shape])
    exc = _run_scan(monkeypatch, *_ATOMIC_JSON_GUARD, [bad])
    assert exc is not None and bad.name in str(exc), (
        f"the {shape} spelling walked past the guard")


@pytest.mark.parametrize("shape", sorted(ATOMIC_JSON_CLEAN))
def test_atomic_json_guard_clears(tmp_path, monkeypatch, shape):
    good = _write(tmp_path, f"good_json_{shape}.py", ATOMIC_JSON_CLEAN[shape])
    assert _run_scan(monkeypatch, *_ATOMIC_JSON_GUARD, [good]) is None, (
        f"the guard fired on a legitimate {shape}")


# ── the Qt-free layers, reached one hop away ────────────────────────────────

#: Every way a "Qt-free" module has reached Qt without importing it itself.
#: These are shapes that were *measured* walking past an earlier draft of
#: ``test_a_qt_free_layer_stays_importable_without_qt``, not invented ones.
TRANSITIVE_QT_VIOLATIONS = {
    # The shape that shipped: a pure module importing a core module that
    # imports PySide6.
    "plain-hop": (
        "review/core/_bite_hop.py",
        "from PySide6.QtCore import QTimer\n",
        "from review.core._bite_hop import QTimer\n",
    ),
    # An import inside a module-level ``if`` still runs at import time. A draft
    # that walked only ``tree.body`` never saw it.
    "guarded-by-if": (
        "review/core/_bite_hop.py",
        "from PySide6.QtCore import QTimer\n",
        'import os\nif os.environ.get("NEVER") != "1":\n'
        "    from review.core._bite_hop import QTimer\n",
    ),
    # ``try/except ImportError`` around it, likewise.
    "guarded-by-try": (
        "review/core/_bite_hop.py",
        "from PySide6.QtCore import QTimer\n",
        "try:\n    from review.core._bite_hop import QTimer\n"
        "except ImportError:\n    QTimer = None\n",
    ),
    # The endpoint is ``widgets``, not Qt itself — importing a widget pulls Qt
    # transitively, which is why the direct check forbids it too. A draft that
    # terminated only on QT_ROOTS walked straight through this.
    "endpoint-is-widgets": (
        "review/core/_bite_hop.py",
        "from widgets.rail_nav import RailNav\n",
        "from review.core._bite_hop import RailNav\n",
    ),
}

#: And the shapes it must NOT fire on — a function-local import of a
#: Qt-touching module is the *fix* for this class of defect.
TRANSITIVE_QT_CLEAN = {
    "function-local-hop": (
        "review/core/_bite_hop.py",
        "from PySide6.QtCore import QTimer\n",
        "def f():\n    from review.core._bite_hop import QTimer\n"
        "    return QTimer\n",
    ),
    "hop-to-a-pure-module": (
        "review/core/_bite_hop.py",
        "VALUE = 1\n",
        "from review.core._bite_hop import VALUE\n",
    ),
}


def _qt_chain(tmp_path, monkeypatch, hop_rel, hop_src, pure_src):
    """Point the transitive guard's module resolver at a temp tree."""
    import tests.test_qt_free_layers as guard

    (tmp_path / "review" / "core").mkdir(parents=True)
    (tmp_path / "review" / "domain").mkdir(parents=True)
    (tmp_path / hop_rel).write_text(hop_src)
    (tmp_path / "review" / "domain" / "_bite_pure.py").write_text(pure_src)
    monkeypatch.setattr(guard, "REPO_ROOT", tmp_path)
    return guard._qt_path_from("review.domain._bite_pure")


@pytest.mark.parametrize("shape", sorted(TRANSITIVE_QT_VIOLATIONS))
def test_transitive_qt_guard_catches(tmp_path, monkeypatch, shape):
    chain = _qt_chain(tmp_path, monkeypatch, *TRANSITIVE_QT_VIOLATIONS[shape])
    assert chain is not None and len(chain) > 1, (
        f"the {shape} spelling reaches Qt but the guard found no chain")


@pytest.mark.parametrize("shape", sorted(TRANSITIVE_QT_CLEAN))
def test_transitive_qt_guard_clears(tmp_path, monkeypatch, shape):
    chain = _qt_chain(tmp_path, monkeypatch, *TRANSITIVE_QT_CLEAN[shape])
    assert chain is None, (
        f"the guard fired on a legitimate {shape}: {chain}")


# ── feature_slice names ─────────────────────────────────────────────────────

FEATURE_SLICE_VIOLATIONS = {
    "literal": 'def f(ctx):\n    return ctx.state.feature_slice("barplot")\n',
    # A module constant, one assignment away from the literal form.
    "module-constant": (
        '_NAME = "barplot"\n'
        "def f(ctx):\n    return ctx.state.feature_slice(_NAME)\n"
    ),
    # The bound method — the call has no ``feature_slice`` attribute on it.
    "bound-method": (
        "def f(ctx):\n    fn = ctx.state.feature_slice\n"
        '    return fn("barplot")\n'
    ),
}

FEATURE_SLICE_CLEAN = {
    "registered-name": 'def f(ctx):\n    return ctx.state.feature_slice("bar")\n',
    "registered-via-constant": (
        '_NAME = "heatmap"\n'
        "def f(ctx):\n    return ctx.state.feature_slice(_NAME)\n"
    ),
    # A genuinely dynamic name cannot be judged, and guessing would produce
    # false failures on the one call site that legitimately varies.
    "dynamic-name": (
        "def f(ctx, name):\n    return ctx.state.feature_slice(name)\n"
    ),
}


def _slice_offenders(tmp_path, monkeypatch, body):
    import tests.test_feature_slice_names as guard

    path = tmp_path / "probe.py"
    path.write_text(body)
    monkeypatch.setattr(guard, "python_sources", lambda **kw: [path])
    monkeypatch.setattr(guard, "rel", lambda p: p.name)
    try:
        guard.test_every_feature_slice_lookup_names_a_registered_slice()
    except AssertionError as exc:
        return str(exc)
    return None


@pytest.mark.parametrize("shape", sorted(FEATURE_SLICE_VIOLATIONS))
def test_feature_slice_guard_catches(tmp_path, monkeypatch, shape):
    got = _slice_offenders(tmp_path, monkeypatch, FEATURE_SLICE_VIOLATIONS[shape])
    assert got is not None and "barplot" in got, (
        f"the {shape} spelling walked past the guard")


@pytest.mark.parametrize("shape", sorted(FEATURE_SLICE_CLEAN))
def test_feature_slice_guard_clears(tmp_path, monkeypatch, shape):
    got = _slice_offenders(tmp_path, monkeypatch, FEATURE_SLICE_CLEAN[shape])
    assert got is None, f"the guard fired on a legitimate {shape}: {got}"


# ── one definition of an image ──────────────────────────────────────────────

_IMAGE_EXT_VIOLATIONS = {
    "bare_tuple": 'SUFFIXES = (".tif", ".tiff")\n',
    "set_literal": 'EXTS = {".tif", ".tiff", ".png"}\n',
    "glob_patterns": 'PATS = ("*.tif", "*.tiff", "*.TIF", "*.TIFF")\n',
    "no_leading_dot": 'OK = ["tif", "tiff"]\n',
    "mixed_case": 'E = (".TIF", ".Tiff")\n',
    # Found by a reviewer driving synthetic sources at the guard, not by
    # anything that had gone wrong. None of them was in this roster.
    "dict_keys": 'X = {".tif": 1, ".tiff": 2}\n',
    "dict_values": 'X = {"a": ".tif", "b": ".tiff"}\n',
    "tuple_concat": 'X = (".tif",) + (".tiff",)\n',
    "set_union": 'X = frozenset({".tif"}) | frozenset({".tiff"})\n',
    "frozenset_call": 'X = frozenset({".tif", ".tiff"})\n',
}


@pytest.mark.parametrize("shape", sorted(_IMAGE_EXT_VIOLATIONS))
def test_image_ext_guard_catches_a_second_spelling(tmp_path, monkeypatch, shape):
    """Every spelling that has actually appeared in this repo.

    `glob_patterns` is `datasets/import_loose/zipper.TIF_GLOB`,
    `no_leading_dot` is `pipeline/auto_threshold`'s, and `mixed_case` is the
    one nobody wrote yet — included because a guard that reads the suffix
    without lowering it is a guard one `.TIF` away from blind.
    """
    import tests.test_one_definition_of_an_image as guard

    monkeypatch.setattr(guard, "_GOVERNED", ("",), raising=False)
    bad = _write(tmp_path, f"bad_{shape}.py", _IMAGE_EXT_VIOLATIONS[shape])
    exc = _run_scan(monkeypatch, "tests.test_one_definition_of_an_image",
                    "test_no_second_spelling_of_the_image_extension_set", [bad])

    assert exc is not None, f"{shape} slipped past the guard"
    assert "util.image_exts" in str(exc)


def test_image_ext_guard_clears_a_caller_that_uses_the_funnel(tmp_path, monkeypatch):
    import tests.test_one_definition_of_an_image as guard

    monkeypatch.setattr(guard, "_GOVERNED", ("",), raising=False)
    good = _write(tmp_path, "good_exts.py",
                  "from util.image_exts import is_run_input_member\n"
                  "def f(n):\n    return is_run_input_member(n)\n")
    assert _run_scan(monkeypatch, "tests.test_one_definition_of_an_image",
                     "test_no_second_spelling_of_the_image_extension_set",
                     [good]) is None


def test_image_ext_guard_clears_a_marked_site(tmp_path, monkeypatch):
    """The marker is the exemption, and it must actually exempt."""
    import tests.test_one_definition_of_an_image as guard

    monkeypatch.setattr(guard, "_GOVERNED", ("",), raising=False)
    ok = _write(tmp_path, "marked.py",
                'W = (".tif", ".png")  # aw-image-exts-ok: what we write\n')
    assert _run_scan(monkeypatch, "tests.test_one_definition_of_an_image",
                     "test_no_second_spelling_of_the_image_extension_set",
                     [ok]) is None


def test_image_ext_guard_does_not_fire_on_a_single_mention(tmp_path, monkeypatch):
    """One suffix is a mention; two is a set. Without this the guard reddens
    every `endswith(".tif")` and gets switched off."""
    import tests.test_one_definition_of_an_image as guard

    monkeypatch.setattr(guard, "_GOVERNED", ("",), raising=False)
    fine = _write(tmp_path, "single.py",
                  'def f(n):\n    return n.endswith(".tif")\n')
    assert _run_scan(monkeypatch, "tests.test_one_definition_of_an_image",
                     "test_no_second_spelling_of_the_image_extension_set",
                     [fine]) is None


def test_image_ext_guard_still_misses_a_split_string(tmp_path, monkeypatch):
    """A known hole, recorded rather than left to be rediscovered.

    `".tif .tiff".split()` builds the same set out of one string constant, and
    the guard reads collection *literals*. Closing it would mean matching on
    the contents of arbitrary strings, which reddens docstrings and log lines —
    a guard that cries wolf is a guard somebody switches off (this file's
    `test_image_ext_guard_does_not_fire_on_a_single_mention` is the same
    judgement in the other direction).

    This test asserts the hole so the trade-off is visible. If a future change
    closes it, this fails and should simply be deleted.
    """
    import tests.test_one_definition_of_an_image as guard

    monkeypatch.setattr(guard, "_GOVERNED", ("",), raising=False)
    evasion = _write(tmp_path, "split_evasion.py", 'X = ".tif .tiff".split()\n')
    assert _run_scan(monkeypatch, "tests.test_one_definition_of_an_image",
                     "test_no_second_spelling_of_the_image_extension_set",
                     [evasion]) is None, (
        "the guard now catches a split string — good; delete this test")
# ── ruff's F821 (undefined-name) ────────────────────────────────────────────
#
# F821 was in ``pyproject.toml``'s ignore list, justified by false positives on
# quoted forward-reference annotations whose names are imported lazily in
# workers. Ruff resolves those correctly now (every such site in this tree
# declares the name under ``if TYPE_CHECKING:``) and the tree has zero hits, so
# the rule is enforced — closing the blind spot CLAUDE.md §7.5 #11 records,
# where deleting an ``app = ctx.window`` bridge left ``app`` unbound in three
# functions and lint stayed green.
#
# Re-adding "F821" to the ignore list is a one-line edit that nothing else would
# notice. ``test_f821_is_enforced_by_the_lint_config`` is what notices, and it
# reads the config rather than running anything, so it holds in **every**
# environment — including CI's pytest job, which installs
# ``tests/requirements-dev.txt`` and has no ``ruff`` binary at all (ruff runs
# there as its own job, with its own pin). The subprocess cases below add the
# behavioural half — that ruff really does flag these shapes and really does
# clear the TYPE_CHECKING spelling — and skip where the binary is absent. The
# first draft had only those, so the whole block failed in CI on a missing
# executable; the rule they guard is decidable from the config, and that is
# where the durable assertion belongs.

_RUFF = shutil.which("ruff")

F821_VIOLATIONS = {
    "plain unbound name": "def f():\n    return app\n",
    "unbound after a deleted binding": (
        "def f(ctx):\n"
        "    return ctx.window\n"
        "\n"
        "def g():\n"
        "    return app.state\n"
    ),
    "unbound in a comprehension": "def f(rows):\n    return [r for r in rows if r in missing]\n",
}

F821_CLEAN = {
    # The pattern the ignore entry was justified by, spelled the way this
    # codebase actually spells it: a ``TYPE_CHECKING`` import, which costs
    # nothing at runtime and gives ruff the name. A *bare* quoted reference to
    # a name imported only inside a worker function does trip F821 — that is
    # the one thing enforcement changes, and the fix at such a site is this
    # import, or a targeted per-line suppression, not turning the rule back off.
    "lazy worker annotation via TYPE_CHECKING": (
        "from __future__ import annotations\n"
        "\n"
        "from typing import TYPE_CHECKING\n"
        "\n"
        "if TYPE_CHECKING:\n"
        "    from stardist.models import StarDist2D\n"
        "\n"
        "def f(model: 'StarDist2D | None' = None):\n"
        "    return model\n"
    ),
    "ordinary bound name": "def f(ctx):\n    app = ctx.window\n    return app\n",
    "module import": "import os\n\ndef f():\n    return os.getcwd()\n",
}


def _lint_config() -> dict:
    import tomllib

    data = tomllib.loads((_REPO_ROOT / "pyproject.toml").read_text())
    return data.get("tool", {}).get("ruff", {}).get("lint", {})


def test_f821_is_enforced_by_the_lint_config():
    """The durable half: no binary, so it holds wherever the suite runs."""
    lint = _lint_config()
    ignored = set(lint.get("ignore", []))
    assert "F821" not in ignored, (
        "F821 (undefined-name) is back in pyproject.toml's ignore list. That is "
        "the blind spot CLAUDE.md 7.5 #11 records: an unbound name left behind "
        "by a rename passes lint. A site that genuinely needs a quoted "
        "forward reference declares the name under `if TYPE_CHECKING:`, or "
        "takes a per-line suppression."
    )
    selected = set(lint.get("select", []))
    assert selected & {"F", "F8", "F82", "F821", "ALL"}, (
        f"nothing in select={sorted(selected)} reaches F821, so ignoring it "
        "would be beside the point — the rule is not switched on"
    )


def _f821_offenders(tmp_path, body):
    """Run the repo's own ruff config over *body*; return its F821 output."""
    import subprocess

    path = tmp_path / "probe.py"
    path.write_text(body)
    proc = subprocess.run(
        [_RUFF, "check", "--no-cache", "--select", "F821",
         "--config", str(_REPO_ROOT / "pyproject.toml"), str(path)],
        capture_output=True, text=True, cwd=str(_REPO_ROOT),
    )
    return proc.stdout if "F821" in proc.stdout else None


@pytest.mark.skipif(_RUFF is None, reason="no ruff binary (CI runs it as its own job)")
@pytest.mark.parametrize("shape", sorted(F821_VIOLATIONS))
def test_f821_guard_catches(tmp_path, shape):
    got = _f821_offenders(tmp_path, F821_VIOLATIONS[shape])
    assert got is not None, (
        f"ruff did not flag the {shape} spelling under this repo's own config"
    )


@pytest.mark.skipif(_RUFF is None, reason="no ruff binary (CI runs it as its own job)")
@pytest.mark.parametrize("shape", sorted(F821_CLEAN))
def test_f821_guard_clears(tmp_path, shape):
    got = _f821_offenders(tmp_path, F821_CLEAN[shape])
    assert got is None, f"ruff fired F821 on a legitimate {shape}: {got}"


# ── file dialogs ────────────────────────────────────────────────────────────

DIALOG_VIOLATIONS = {
    "literal": ('def go(ctx):\n'
                '    QFileDialog.getSaveFileName(None, "t", "", "*")\n'),
    # The spelling the third site used, and the one a literal-only check reads
    # as compliant: the None is bound to a name on the line above the call.
    "via_local": ('def go(ctx):\n'
                  '    parent = None\n'
                  '    QFileDialog.getSaveFileName(parent, "t", "", "*")\n'),
    "directory": ('def go(ctx):\n'
                  '    QFileDialog.getExistingDirectory(None, "t", "")\n'),
}


@pytest.mark.parametrize("shape", sorted(DIALOG_VIOLATIONS))
def test_dialog_guard_catches_an_unparented_call(tmp_path, monkeypatch, shape):
    bad = _write(tmp_path, f"bad_dialog_{shape}.py", DIALOG_VIOLATIONS[shape])
    exc = _run_scan(monkeypatch, "tests.test_file_dialogs_are_parented",
                    "test_no_unparented_file_dialog", [bad])
    assert exc is not None and f"bad_dialog_{shape}.py" in str(exc)


DIALOG_CLEARED = {
    "window": ('def go(ctx):\n'
               '    QFileDialog.getSaveFileName(ctx.window, "t", "", "*")\n'),
    # A parameter defaulting to None still passes: the caller decides, and
    # `widgets/path_field.py` is built exactly this way on purpose.
    "forwarded": ('def go(ctx, parent=None):\n'
                  '    QFileDialog.getSaveFileName(parent, "t", "", "*")\n'),
    # Reassigned to a real window after a None initialiser — not a violation.
    "reassigned": ('def go(ctx, stacked):\n'
                   '    parent = None\n'
                   '    parent = ctx.window\n'
                   '    QFileDialog.getSaveFileName(parent, "t", "", "*")\n'),
}


@pytest.mark.parametrize("shape", sorted(DIALOG_CLEARED))
def test_dialog_guard_clears_a_parented_call(tmp_path, monkeypatch, shape):
    good = _write(tmp_path, f"good_dialog_{shape}.py", DIALOG_CLEARED[shape])
    assert _run_scan(monkeypatch, "tests.test_file_dialogs_are_parented",
                     "test_no_unparented_file_dialog", [good]) is None


# ── the two halves of the Time correction ───────────────────────────────────

_TIME_RESCALE_GUARD = (
    "tests.test_time_rescale_is_swept",
    "test_only_the_four_owners_read_the_time_fields_apart",
)

TIME_RESCALE_VIOLATIONS = {
    # The shape every converted call site had: reach through the context for
    # the multiplier and format with it, silently dropping the offset.
    "attribute-chain": 'def draw(ctx, t):\n'
                       '    return fmt(t, ctx.state.plot.time_scale)\n',
    # The same read one hop shorter, as the batch-export panels spelled it.
    "self-ctx": 'class P:\n'
                '    def draw(self, t):\n'
                '        return fmt(t, self._ctx.state.plot.time_scale)\n',
    # The offset alone is exactly as wrong as the factor alone: an axis
    # shifted but not scaled, marked as fully corrected.
    "offset-only": 'def draw(ctx, t):\n'
                   '    return fmt(t, ctx.state.plot.time_offset)\n',
    # `getattr` is the spelling an attribute-only scan walks straight past,
    # and it is the spelling the sidebar itself uses — so it is the one a
    # copy-paste out of the sidebar would carry into a renderer.
    "getattr-string": 'def draw(plot, t):\n'
                      '    return fmt(t, getattr(plot, "time_scale", 1.0))\n',
    # Reading both is still a violation: two reads is two chances to drift,
    # and `rescale_for` is one line. The rule is the funnel, not the count.
    "both-fields": 'def draw(ctx, t):\n'
                   '    return fmt(t, ctx.state.plot.time_scale,\n'
                   '               ctx.state.plot.time_offset)\n',
}

TIME_RESCALE_CLEAN = {
    # The funnel, which is what the sweep converted every site to.
    "rescale-for": 'from review.domain.time_rescale import rescale_for\n'
                   'def draw(ctx, t):\n'
                   '    return fmt(t, rescale_for(ctx.state.plot))\n',
    # A local named for what it holds. The guard is keyed on the *fields*, not
    # on the word "time", so an ordinary variable is not a violation.
    "local-name": 'def draw(ctx, t):\n'
                  '    rescale = time_rescale_for(ctx.state.plot)\n'
                  '    return fmt(t, rescale)\n',
    # An unrelated attribute that merely reads similarly.
    "near-miss-attr": 'def draw(ctx):\n    return ctx.state.plot.time_window\n',
    # Prose mentioning the setting, which every docstring in the area does.
    "prose": 'MSG = "the Time section holds an interval and an offset"\n',
}


@pytest.mark.parametrize("shape", sorted(TIME_RESCALE_VIOLATIONS))
def test_time_rescale_sweep_guard_catches(tmp_path, monkeypatch, shape):
    bad = _write(tmp_path, f"bad_timerescale_{shape}.py",
                 TIME_RESCALE_VIOLATIONS[shape])
    exc = _run_scan(monkeypatch, *_TIME_RESCALE_GUARD, [bad])
    assert exc is not None and bad.name in str(exc), (
        f"the {shape} spelling walked past the guard")


@pytest.mark.parametrize("shape", sorted(TIME_RESCALE_CLEAN))
def test_time_rescale_sweep_guard_clears(tmp_path, monkeypatch, shape):
    good = _write(tmp_path, f"good_timerescale_{shape}.py",
                  TIME_RESCALE_CLEAN[shape])
    assert _run_scan(monkeypatch, *_TIME_RESCALE_GUARD, [good]) is None, (
        f"the guard fired on a legitimate {shape}")


# ── the Save-menu guards ─────────────────────────────────────────────────────
#
# Two rules, one for each half of what the builder guarantees: that every plot
# tab goes through it (so the eight menus cannot drift apart again, and none can
# quietly lack the raw-cell export), and that the three figure actions all act
# on the caller's own card (so Split View does not send Bar Plots' "Copy SVG" to
# the line figure). Both are AST scans over the tab builders, and both have an
# evasion worth pinning: ``_with_caret`` appends the caret, so a menu button
# labelled "Save" renders identically to "Save ▾" and a scan for the caret alone
# would miss it.

SAVE_MENU_VIOLATIONS = {
    # A tab assembling the menu itself, with the caret.
    "hand-rolled-caret":
        'def build(ctx, band):\n'
        '    btn, menu = make_action_menu_button("Save ▾", band)\n'
        '    add_menu_action(menu, "Save figure…", lambda: f(ctx))\n',
    # The same, relying on _with_caret to add the caret for it.
    "hand-rolled-bare":
        'def build(ctx, band):\n'
        '    btn, menu = make_action_menu_button("Save", band)\n'
        '    add_menu_action(menu, "Save figure…", lambda: f(ctx))\n',
    # The pre-unification spelling, which is the same menu under its old name.
    "hand-rolled-export":
        'def build(ctx, band):\n'
        '    btn, menu = make_action_menu_button("Export ▾", band)\n'
        '    add_menu_action(menu, "Export CSV…", lambda: f(ctx))\n',
}

SAVE_MENU_CLEAN = {
    # A non-plot menu built with the same helper — the Preview panel has one.
    "other-menu":
        'def build(ctx, band):\n'
        '    btn, menu = make_action_menu_button("Display ▾", band)\n',
    # The sanctioned shape.
    "builder":
        'def build(ctx, band):\n'
        '    btn, menu, act = build_plot_save_menu(\n'
        '        ctx, band, card_key="_x_card", data_label="Save plot data…",\n'
        '        data_cb=lambda: d(ctx), cells_cb=lambda: c(ctx))\n',
}


def _save_menu_offenders(paths):
    """Replays test_plot_save_menu's scan: a hand-rolled save/export menu."""
    import ast

    out = []
    for path in paths:
        tree = parse_source(path)
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Call)
                    and getattr(node.func, "id", "") == "make_action_menu_button"
                    and node.args):
                continue
            first = node.args[0]
            if not (isinstance(first, ast.Constant)
                    and isinstance(first.value, str)):
                continue
            if first.value.replace("▾", "").strip().lower() in ("save", "export"):
                out.append(f"{path.name}:{node.lineno}")
    return out


@pytest.mark.parametrize("shape", sorted(SAVE_MENU_VIOLATIONS))
def test_save_menu_guard_catches(tmp_path, shape):
    bad = _write(tmp_path, f"bad_savemenu_{shape}.py", SAVE_MENU_VIOLATIONS[shape])
    assert _save_menu_offenders([bad]), (
        f"the {shape} spelling walked past the Save-menu guard")


@pytest.mark.parametrize("shape", sorted(SAVE_MENU_CLEAN))
def test_save_menu_guard_clears(tmp_path, shape):
    good = _write(tmp_path, f"good_savemenu_{shape}.py", SAVE_MENU_CLEAN[shape])
    assert not _save_menu_offenders([good]), (
        f"the Save-menu guard fired on a legitimate {shape}")


CARD_KEY_VIOLATIONS = {
    # No card named at all — the items fall back to "the first visible card".
    "no-card-key":
        'def build(ctx, band):\n'
        '    build_plot_save_menu(ctx, band, data_label="d",\n'
        '        data_cb=lambda: d(ctx), cells_cb=lambda: c(ctx))\n',
    # A computed key, which cannot be read here and so cannot be checked.
    "computed-card-key":
        'def build(ctx, band):\n'
        '    build_plot_save_menu(ctx, band, card_key=key_for(ctx),\n'
        '        data_label="d", data_cb=lambda: d(ctx), cells_cb=lambda: c(ctx))\n',
    # No cells callback — the entry a tab could otherwise quietly lack.
    "no-cells-cb":
        'def build(ctx, band):\n'
        '    build_plot_save_menu(ctx, band, card_key="_x_card",\n'
        '        data_label="d", data_cb=lambda: d(ctx))\n',
}


def _card_key_offenders(paths):
    """Replays the per-tab half of test_export_menu_acts_on_its_own_card."""
    import ast

    out = []
    for path in paths:
        tree = parse_source(path)
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Call)
                    and getattr(node.func, "id", "") == "build_plot_save_menu"):
                continue
            names = {kw.arg: kw.value for kw in node.keywords}
            key = names.get("card_key")
            if key is None or not (isinstance(key, ast.Constant)
                                   and isinstance(key.value, str)):
                out.append(f"{path.name}:{node.lineno}:card_key")
            if "cells_cb" not in names:
                out.append(f"{path.name}:{node.lineno}:cells_cb")
    return out


@pytest.mark.parametrize("shape", sorted(CARD_KEY_VIOLATIONS))
def test_card_key_guard_catches(tmp_path, shape):
    bad = _write(tmp_path, f"bad_cardkey_{shape}.py", CARD_KEY_VIOLATIONS[shape])
    assert _card_key_offenders([bad]), (
        f"the {shape} spelling walked past the card-key guard")


def test_card_key_guard_clears(tmp_path):
    good = _write(tmp_path, "good_cardkey.py", SAVE_MENU_CLEAN["builder"])
    assert not _card_key_offenders([good]), (
        "the card-key guard fired on a correctly-built menu")


# ── the retired Export CSV button, named in prose ───────────────────────────

#: Two shapes of the defect that shipped: the label inside a tooltip constant,
#: and the same words inside a long multi-line help string. The second is what
#: actually survived the rename, so it is not the optional one.
RETIRED_EXPORT_VIOLATIONS = {
    "tooltip": 'BTN_TIP = "Export CSV writes one row per (well, timepoint)."\n',
    "long_help": (
        'HELP = (\n'
        '    "Pick Heatmap for a matrix or Line plot for one series per "\n'
        '    "well. Export CSV writes one long-format row per (well, "\n'
        '    "timepoint) with every summary column at once."\n'
        ')\n'
    ),
    "cased": 'TIP = "Click export csv to write the summary."\n',
}

#: The same sentences after the rename. Present so the guard is not merely a
#: ban on the word "export": a tab may still say Batch Export, and does.
RETIRED_EXPORT_CLEAN = (
    'BTN_TIP = "Save summary data… writes one row per (well, timepoint)."\n'
    'OTHER = "The Batch Export tab writes every well at once."\n'
)


def _retired_export_offenders(monkeypatch, root: Path):
    """Run the guard with its feature tree pointed at *root*."""
    module = importlib.import_module("tests.test_plot_save_menu")
    monkeypatch.setattr(module, "FEATURES", root, raising=False)
    try:
        module.test_no_plot_tab_still_describes_the_retired_export_button(
            "spatial/tab_view.py")
    except AssertionError as exc:
        return exc
    return None


@pytest.mark.parametrize("shape", sorted(RETIRED_EXPORT_VIOLATIONS))
def test_retired_export_guard_catches(tmp_path, monkeypatch, shape):
    _write(tmp_path, "spatial/tab_view.py", RETIRED_EXPORT_VIOLATIONS[shape])
    assert _retired_export_offenders(monkeypatch, tmp_path), (
        f"the {shape} spelling walked past the retired-Export-CSV guard")


def test_retired_export_guard_clears_the_renamed_prose(tmp_path, monkeypatch):
    _write(tmp_path, "spatial/tab_view.py", RETIRED_EXPORT_CLEAN)
    assert _retired_export_offenders(monkeypatch, tmp_path) is None, (
        "the guard fired on prose that already names the Save menu")

# ── the bar colour mode ─────────────────────────────────────────────────────

_BAR_MODE_GUARD = "tests.test_bar_render_callers_pass_color_mode"
_BAR_MODE_TEST = "test_every_bar_render_call_states_the_colour_mode"


@pytest.mark.parametrize("shape", [
    # The plain call — one surface honouring the mode, the other dropping it.
    "_render_bar_items(ax_mean=a, ax_frac=b, items=xs, threshold=1.0)\n",
    # Spelled through the alias the Batch Export panel actually imports it
    # under. An earlier draft matched only the bare name and was blind to
    # exactly the call site the rule exists for.
    "_bar_render_items(ax_mean=a, ax_frac=b, items=xs)\n",
    # Reached as an attribute on the module rather than imported by name.
    "controller.render_bar_items(ax_mean=a, ax_frac=b, items=xs)\n",
])
def test_bar_colour_guard_catches_a_call_that_drops_the_mode(
        tmp_path, monkeypatch, shape):
    bad = _write(tmp_path, "bad_bar_call.py", shape)
    exc = _run_scan(monkeypatch, _BAR_MODE_GUARD, _BAR_MODE_TEST, [bad])
    assert exc is not None and "bad_bar_call.py" in str(exc)


def test_bar_colour_guard_clears_a_call_that_states_the_mode(tmp_path, monkeypatch):
    good = _write(tmp_path, "good_bar_call.py",
                  "_render_bar_items(ax_mean=a, ax_frac=b, items=xs,\n"
                  "                  bar_color=mono_bar_color(ctx.state.plot))\n")
    assert _run_scan(monkeypatch, _BAR_MODE_GUARD, _BAR_MODE_TEST, [good]) is None


def test_bar_colour_guard_clears_a_kwargs_passthrough(tmp_path, monkeypatch):
    """A wrapper forwarding ``**kw`` did not make the decision — its own caller
    did. Flagging it would push the keyword onto a function that has no ``ctx``
    to resolve it from."""
    good = _write(tmp_path, "good_bar_passthrough.py",
                  "def wrap(**kw):\n    return render_bar_items(**kw)\n")
    assert _run_scan(monkeypatch, _BAR_MODE_GUARD, _BAR_MODE_TEST, [good]) is None


def test_bar_colour_guard_clears_an_unrelated_call(tmp_path, monkeypatch):
    good = _write(tmp_path, "good_unrelated.py",
                  "render_line_items(ax=a, items=xs)\n")
    assert _run_scan(monkeypatch, _BAR_MODE_GUARD, _BAR_MODE_TEST, [good]) is None


@pytest.mark.parametrize("shape", [
    # The keyword is present and the mode is still dropped. A presence check
    # waves this through, and an adversarial review found it did: every batch
    # bar PNG for a plate reverts to plate colours while the screen stays grey,
    # with the whole suite green.
    "_render_bar_items(ax_mean=a, items=xs, bar_color=None)\n",
    # Decided statically — a literal is a call site that never read the state.
    '_render_bar_items(ax_mean=a, items=xs, bar_color="#727880")\n',
    "_render_bar_items(ax_mean=a, items=xs, bar_color=SOME_CONSTANT)\n",
])
def test_bar_colour_guard_catches_a_keyword_that_does_not_resolve_the_mode(
        tmp_path, monkeypatch, shape):
    bad = _write(tmp_path, "bad_bar_value.py", shape)
    exc = _run_scan(monkeypatch, _BAR_MODE_GUARD, _BAR_MODE_TEST, [bad])
    assert exc is not None and "bad_bar_value.py" in str(exc)


@pytest.mark.parametrize("shape", [
    "_render_bar_items(ax_mean=a, items=xs, "
    "bar_color=mono_bar_color(ctx.state.plot))\n",
    # The alias the Batch Export panel imports it under.
    "_render_bar_items(ax_mean=a, items=xs, "
    "bar_color=_mono_bar_color(self._ctx.state.plot))\n",
    # Reached as an attribute on the module.
    "_render_bar_items(ax_mean=a, items=xs, "
    "bar_color=bar_colors.mono_bar_color(ctx.state.plot))\n",
])
def test_bar_colour_guard_clears_a_keyword_that_resolves_the_mode(
        tmp_path, monkeypatch, shape):
    good = _write(tmp_path, "good_bar_value.py", shape)
    assert _run_scan(monkeypatch, _BAR_MODE_GUARD, _BAR_MODE_TEST, [good]) is None


# ── the dataset's display name is derived in one place ───────────────────────

_DATASET_NAME_GUARD = "tests.test_dataset_name_is_derived_once"
_DATASET_NAME_TEST = "test_nothing_re_derives_the_dataset_name"


@pytest.mark.parametrize("shape", [
    # The bare local, which is how Home's masthead had it.
    'name = data_dir.name\n',
    # Reached through the state object, spelled out at the call site.
    'name = ctx.state.dataset.data_dir.name\n',
    # Wrapped in a Path first, which is how the Saved Plots export had it and
    # which a guard matching only the bare attribute walks straight past.
    'name = Path(data_dir).name\n',
    # The conditional form both real sites actually used.
    'name = data_dir.name if data_dir is not None else ""\n',
])
def test_dataset_name_guard_catches_a_hand_derived_name(tmp_path, monkeypatch, shape):
    bad = _write(tmp_path, "bad_dataset_name.py", shape)
    exc = _run_scan(monkeypatch, _DATASET_NAME_GUARD, _DATASET_NAME_TEST, [bad])
    assert exc is not None and "bad_dataset_name.py" in str(exc)


def test_dataset_name_guard_clears_the_shared_rule(tmp_path, monkeypatch):
    good = _write(tmp_path, "good_dataset_name.py",
                  "name = dataset_display_name(data_dir)\n")
    assert _run_scan(monkeypatch, _DATASET_NAME_GUARD, _DATASET_NAME_TEST,
                     [good]) is None


def test_dataset_name_guard_clears_a_batch_export_destination(tmp_path, monkeypatch):
    """Batch Export's ``out_dir`` is the folder the *user* chose to write into,
    and its name is exactly what those status lines mean to say. An earlier
    roster carrying both spellings of "output directory" flagged all four of
    them."""
    good = _write(tmp_path, "good_out_dir.py",
                  'self._prog_lbl.setText(f"done -> {out_dir.name}/")\n')
    assert _run_scan(monkeypatch, _DATASET_NAME_GUARD, _DATASET_NAME_TEST,
                     [good]) is None


def test_dataset_name_guard_clears_an_unrelated_name_read(tmp_path, monkeypatch):
    good = _write(tmp_path, "good_unrelated_name.py",
                  "label = record.name\nother = Path(csv_path).name\n")
    assert _run_scan(monkeypatch, _DATASET_NAME_GUARD, _DATASET_NAME_TEST,
                     [good]) is None


# ── artists drawn in the plot's ink follow a theme change ────────────────────

_THEME_INK_GUARD = "tests.test_theme_ink_artists_are_tagged"
_THEME_INK_TEST = "test_every_ink_coloured_artist_follows_the_theme"


@pytest.mark.parametrize("shape", [
    # The ink taken by subscript and handed straight to a text.
    'def d(ax):\n    ax.text(0, 0, "x", color=tokens_for(ax)[1])\n',
    # Through a local, which is how the significance brackets had it.
    'def d(ax):\n    fg = tokens_for(ax)[1]\n'
    '    ax.text(0, 0, "x", color=fg)\n',
    # Through a tuple unpack, which is how the Distribution tab had it.
    'def d(ax):\n    _bg, _t, muted, _g, _s = tokens_for(ax)\n'
    '    ax.text(0, 0, "x", color=muted)\n',
    # An annotate rather than a text.
    'def d(ax):\n    fg = tokens_for(ax)[1]\n'
    '    ax.annotate("x", xy=(0, 0), color=fg)\n',
    # A line — the bracket itself.
    'def d(ax):\n    fg = tokens_for(ax)[1]\n'
    '    ax.plot([0, 1], [0, 1], color=fg)\n',
    # A figure-level footnote.
    'def d(fig, ax):\n    _b, _t, muted, _g, _s = tokens_for(ax)\n'
    '    fig.text(0.5, 0, "x", color=muted)\n',
])
def test_theme_ink_guard_catches_an_untagged_ink_artist(tmp_path, monkeypatch, shape):
    bad = _write(tmp_path, "bad_theme_ink.py", shape)
    exc = _run_scan(monkeypatch, _THEME_INK_GUARD, _THEME_INK_TEST, [bad])
    assert exc is not None and "bad_theme_ink.py" in str(exc)


@pytest.mark.parametrize("shape", [
    # Wrapped at the call.
    'def d(ax):\n    fg = tokens_for(ax)[1]\n'
    '    follows_theme(ax.text(0, 0, "x", color=fg))\n',
    # Tagged through the name it was bound to. An `ax.plot` returns a list, so
    # there is no artist to wrap until it has been unpacked — and a guard that
    # saw only the wrapped spelling flagged the very bracket the rule is for.
    'def d(ax):\n    fg = tokens_for(ax)[1]\n'
    '    (line,) = ax.plot([0, 1], [0, 1], color=fg)\n'
    '    follows_theme(line)\n',
    # The muted role.
    'def d(ax):\n    _b, _t, muted, _g, _s = tokens_for(ax)\n'
    '    follows_theme(ax.text(0, 0, "x", color=muted), muted=True)\n',
])
def test_theme_ink_guard_clears_a_tagged_artist(tmp_path, monkeypatch, shape):
    good = _write(tmp_path, "good_theme_ink.py", shape)
    assert _run_scan(monkeypatch, _THEME_INK_GUARD, _THEME_INK_TEST,
                     [good]) is None


def test_theme_ink_guard_clears_a_data_colour(tmp_path, monkeypatch):
    """A data colour must never be tagged — repainting one would substitute the
    theme's ink for a value the plot is using to mean something."""
    good = _write(tmp_path, "good_data_colour.py",
                  'def d(ax, colour):\n'
                  '    ax.plot([0, 1], [0, 1], color=colour)\n'
                  '    ax.text(0, 0, "x", color="#4C9AFF")\n')
    assert _run_scan(monkeypatch, _THEME_INK_GUARD, _THEME_INK_TEST,
                     [good]) is None


def test_theme_ink_guard_clears_a_title(tmp_path, monkeypatch):
    """``set_title`` is a named part of an Axes and ``setPlotTheme`` already
    repaints it; requiring a tag there would be noise."""
    good = _write(tmp_path, "good_title.py",
                  'def d(ax):\n    ax.set_title("t", color=tokens_for(ax)[1])\n')
    assert _run_scan(monkeypatch, _THEME_INK_GUARD, _THEME_INK_TEST,
                     [good]) is None


# ── the scatter value-label overlay ─────────────────────────────────────────
# Two guards hold a switch that is global: every surface drawing a scatter
# either labels its points or says why it cannot, and none of them invents the
# overlay state it draws from. Both shapes below are the ones the fix could
# regress into — a call site that hardcodes the pair, and a surface quietly
# dropped from the roster.

_SCATTER_LABEL_GUARD = "tests.test_scatter_value_labels"
_CALL_SITE_TEST = "test_the_overlay_state_is_read_from_the_plot_state_at_every_call_site"
_ROSTER_TEST = "test_every_scatter_surface_answers_the_overlay"


@pytest.mark.parametrize("shape", [
    # A hardcoded pair: labels on an export whose switch is off.
    'def draw(ax, data):\n    annotate_agg_points((True, ""), ax, data)\n',
    # A pair read from somewhere that is not the plot state.
    'def draw(ax, data, prefs):\n'
    '    annotate_agg_points(prefs["labels"], ax, data)\n',
    # No settings at all.
    'def draw(ax, data):\n    note_value_labels_unavailable()\n',
])
def test_value_label_call_site_guard_catches_an_invented_setting(
        tmp_path, monkeypatch, shape):
    bad = _write(tmp_path, "bad_value_labels.py", shape)
    exc = _run_scan(monkeypatch, _SCATTER_LABEL_GUARD, _CALL_SITE_TEST, [bad])
    assert exc is not None, "a call site inventing its own overlay state went uncaught"
    assert "bad_value_labels.py" in str(exc)


@pytest.mark.parametrize("shape", [
    # Bound to a local first — how both real call sites are written, because
    # the same pair also decides the headroom and must answer once.
    'def draw(ctx, ax, data):\n'
    '    labels = value_label_settings(ctx)\n'
    '    annotate_agg_points(labels, ax, data)\n',
    # Read inline, under the alias the Batch Export panel imports it as.
    'def draw(ctx, ax):\n'
    '    note_value_labels_unavailable(_value_label_settings(ctx), ax)\n',
])
def test_value_label_call_site_guard_clears_a_pair_from_the_state(
        tmp_path, monkeypatch, shape):
    good = _write(tmp_path, "good_value_labels.py", shape)
    assert _run_scan(monkeypatch, _SCATTER_LABEL_GUARD, _CALL_SITE_TEST,
                     [good]) is None


def test_scatter_roster_catches_a_surface_that_ignores_the_switch(
        tmp_path, monkeypatch):
    _write(tmp_path, "panel.py",
           'def _run_scatter_agg_job(self, ax, data):\n'
           '    for d in data.values():\n'
           '        ax.errorbar(d["x"], d["y"])\n')
    exc = _run_rooted_scan(
        monkeypatch, _SCATTER_LABEL_GUARD, _ROSTER_TEST, tmp_path,
        extra={"_LABELLED_SITES": (
            ("panel.py", "_run_scatter_agg_job", "annotate_agg_points"),)})
    assert exc is not None, "a scatter surface drawing unlabelled points went uncaught"
    assert "_run_scatter_agg_job" in str(exc)


def test_scatter_roster_clears_a_surface_that_answers_it(tmp_path, monkeypatch):
    _write(tmp_path, "panel.py",
           'def _run_scatter_agg_job(self, ctx, ax, data):\n'
           '    _annotate_agg_points(_value_label_settings(ctx), ax, data)\n')
    assert _run_rooted_scan(
        monkeypatch, _SCATTER_LABEL_GUARD, _ROSTER_TEST, tmp_path,
        extra={"_LABELLED_SITES": (
            ("panel.py", "_run_scatter_agg_job", "annotate_agg_points"),)}) is None


def test_scatter_roster_rejects_a_function_that_no_longer_exists(
        tmp_path, monkeypatch):
    """A roster entry that has stopped describing a real site is
    indistinguishable from one that was never needed."""
    _write(tmp_path, "panel.py", 'def _some_other_job(self):\n    return None\n')
    exc = _run_rooted_scan(
        monkeypatch, _SCATTER_LABEL_GUARD, _ROSTER_TEST, tmp_path,
        extra={"_LABELLED_SITES": (
            ("panel.py", "_run_scatter_agg_job", "annotate_agg_points"),)})
    assert exc is not None and "no longer exists" in str(exc)


# ── text-mode subprocess decoding ───────────────────────────────────────────

_DECODE_GUARD = "tests.test_subprocess_text_decoding"
_DECODE_TEST = "test_text_mode_subprocesses_declare_utf8"

TEXT_DECODE_VIOLATIONS = {
    # The plain shape: text mode with no codec named.
    "keyword": 'import subprocess\n\n'
               'def probe(cmd):\n'
               '    return subprocess.run(cmd, capture_output=True, text=True)\n',
    # The older spelling of the same flag.
    "universal_newlines": 'import subprocess\n\n'
                          'def probe(cmd):\n'
                          '    return subprocess.run(cmd, universal_newlines=True)\n',
    # Popen, which is where the damage lands: the decode error is raised out of
    # a reader thread's iterator rather than at the call.
    "popen": 'import subprocess\n\n'
             'def stream(cmd):\n'
             '    return subprocess.Popen(cmd, stdout=subprocess.PIPE, text=True)\n',
    # The Analyze spawn helpers build their kwargs as a dict first, so the flag
    # is a string key one indirection away from the call.
    "kwargs_dict": 'import subprocess\n\n'
                   'def stream(cmd):\n'
                   '    kwargs = {"stdout": subprocess.PIPE, "text": True}\n'
                   '    return subprocess.Popen(cmd, **kwargs)\n',
}


def test_text_decode_guard_sees_a_call_through_run_bounded(tmp_path, monkeypatch):
    """``run_bounded`` takes ``subprocess.run``'s arguments, so a locale decode through it is the same defect."""
    bad = _write(tmp_path, "bad_decode.py", 'from util.bounded_run import run_bounded\n\n'
                                            'def probe(cmd):\n'
                                            '    return run_bounded(cmd, capture_output=True, text=True, timeout=5)\n')
    exc = _run_scan(monkeypatch, _DECODE_GUARD, _DECODE_TEST, [bad])
    assert exc is not None and "bad_decode.py" in str(exc)


# ── a captured subprocess's timeout holds on Windows ────────────────────────

_TIMEOUT_GUARD = "tests.test_subprocess_timeouts_return_on_windows"
_TIMEOUT_TEST = "test_no_captured_subprocess_can_outlive_its_timeout"

TIMEOUT_VIOLATIONS = {
    # The heartbeat's own shape before the fix (remote_transport.ssh_control).
    "capture_output": 'import subprocess\n\n'
                      'def beat(cmd):\n'
                      '    return subprocess.run(cmd, capture_output=True, timeout=75)\n',
    "stdout_pipe": 'import subprocess\n\n'
                   'def probe(cmd):\n'
                   '    return subprocess.run(cmd, stdout=subprocess.PIPE, timeout=5)\n',
    "check_output": 'import subprocess\n\n'
                    'def probe(cmd):\n'
                    '    return subprocess.check_output(cmd, timeout=5)\n',
    "aliased_module": 'import subprocess as sp\n\n'
                      'def probe(cmd):\n'
                      '    return sp.run(cmd, capture_output=True, timeout=5)\n',
    "imported_run": 'from subprocess import run\n\n'
                    'def probe(cmd):\n'
                    '    return run(cmd, capture_output=True, timeout=5)\n',
    # What ``subprocess.run`` does on Windows, written out by hand.
    "hand_rolled": 'import subprocess\n\n'
                   'def probe(cmd):\n'
                   '    p = subprocess.Popen(cmd, stdout=subprocess.PIPE)\n'
                   '    try:\n'
                   '        return p.communicate(timeout=5)\n'
                   '    except subprocess.TimeoutExpired:\n'
                   '        p.kill()\n'
                   '        return p.communicate()\n',
}


@pytest.mark.parametrize("shape", sorted(TIMEOUT_VIOLATIONS))
def test_timeout_guard_catches_a_capture_that_can_outlive_its_timeout(tmp_path, monkeypatch, shape):
    bad = _write(tmp_path, "bad_timeout.py", TIMEOUT_VIOLATIONS[shape])
    exc = _run_scan(monkeypatch, _TIMEOUT_GUARD, _TIMEOUT_TEST, [bad])
    assert exc is not None, f"the {shape} timeout violation went uncaught"
    assert "bad_timeout.py" in str(exc)


@pytest.mark.parametrize("shape", [
    'from util.bounded_run import run_bounded\n\n'
    'def beat(cmd):\n'
    '    return run_bounded(cmd, capture_output=True, timeout=75)\n',
    # Nothing captured: the pipes a grandchild could hold do not exist.
    'import subprocess\n\n'
    'def probe(cmd):\n'
    '    return subprocess.run(cmd, stdout=subprocess.DEVNULL, timeout=5)\n',
    # No timeout: nothing to outlive.
    'import subprocess\n\n'
    'def probe(cmd):\n'
    '    return subprocess.run(cmd, capture_output=True)\n',
    'import subprocess\n\n'
    'def probe(cmd):\n'
    '    return subprocess.run(cmd, capture_output=True, timeout=None)\n',
])
def test_timeout_guard_clears_a_bounded_or_uncaptured_call(tmp_path, monkeypatch, shape):
    good = _write(tmp_path, "good_timeout.py", shape)
    assert _run_scan(monkeypatch, _TIMEOUT_GUARD, _TIMEOUT_TEST, [good]) is None


@pytest.mark.parametrize("shape", sorted(TEXT_DECODE_VIOLATIONS))
def test_text_decode_guard_catches_a_locale_decode(tmp_path, monkeypatch, shape):
    bad = _write(tmp_path, "bad_decode.py", TEXT_DECODE_VIOLATIONS[shape])
    exc = _run_scan(monkeypatch, _DECODE_GUARD, _DECODE_TEST, [bad])
    assert exc is not None, f"the {shape} locale-decode violation went uncaught"
    assert "bad_decode.py" in str(exc)


@pytest.mark.parametrize("shape", [
    # The shared spelling, splatted into the call.
    'import subprocess\n\n'
    'from services.subprocess_text import TEXT_UTF8\n\n'
    'def probe(cmd):\n'
    '    return subprocess.run(cmd, capture_output=True, **TEXT_UTF8)\n',
    # Spelled out, which is what services/remote_bootstrap.py must do (stdlib-only).
    'import subprocess\n\n'
    'def probe(cmd):\n'
    '    return subprocess.run(cmd, text=True, encoding="utf-8", errors="replace")\n',
    # The same, one indirection away in a kwargs dict.
    'import subprocess\n\n'
    'from services.subprocess_text import TEXT_UTF8\n\n'
    'def stream(cmd):\n'
    '    kwargs = {"stdout": subprocess.PIPE, **TEXT_UTF8}\n'
    '    return subprocess.Popen(cmd, **kwargs)\n',
    # Binary mode, decoded explicitly afterwards — not a text-mode call at all.
    'import subprocess\n\n'
    'def probe(cmd):\n'
    '    out = subprocess.run(cmd, capture_output=True).stdout\n'
    '    return out.decode("utf-8", errors="replace")\n',
])
def test_text_decode_guard_clears_a_named_codec(tmp_path, monkeypatch, shape):
    good = _write(tmp_path, "good_decode.py", shape)
    assert _run_scan(monkeypatch, _DECODE_GUARD, _DECODE_TEST, [good]) is None


# ── the one door onto a well's rows ─────────────────────────────────────────
#
# Three spellings, because the first version of this guard matched on the call
# name alone and the aliased import walked straight through it — the same shape
# as the aliased `QFrame` above, which is why CLAUDE.md §7.5 names it.

def _door_offenders(tmp_path, name, body):
    from tests.test_parquet_cache import load_well_csv_call_sites

    path = _write(tmp_path, name, body)
    return load_well_csv_call_sites([(path, parse_source(path))])


@pytest.mark.parametrize("shape", [
    "from review.data.data_loading import load_well_csv\n"
    "def f(p):\n    return load_well_csv(p)\n",

    "from review.data import data_loading as dl\n"
    "def f(p):\n    return dl.load_well_csv(p)\n",

    "from review.data.data_loading import load_well_csv as _read\n"
    "def f(p):\n    return _read(p)\n",
])
def test_the_door_guard_catches_every_spelling_of_the_bypass(tmp_path, shape):
    assert _door_offenders(tmp_path, "bad_door.py", shape), (
        "a call site that skips the Parquet cache went unseen; it parses the "
        "CSV on every load and, worse, could cache an already-projected frame"
    )


def test_the_door_guard_clears_the_sanctioned_call(tmp_path):
    """Going through the door is what the rule asks for, and an unrelated
    function whose name merely ends the same way is not a violation."""
    good = ("from review.data.data_loading import read_well_frame\n"
            "def f(p):\n    return read_well_frame(p)\n"
            "def g(p):\n    return maybe_load_well_csv_later(p)\n")
    assert _door_offenders(tmp_path, "good_door.py", good) == []


def test_the_door_guard_does_not_fire_on_an_unused_alias(tmp_path):
    """An import with no call is a lint problem, not a bypass — and a guard
    that reported it would be reporting something ruff already owns."""
    body = ("from review.data.data_loading import load_well_csv as _read\n"
            "def f(p):\n    return p\n")
    assert _door_offenders(tmp_path, "unused_alias.py", body) == []


# ── a short artifact says it is short ───────────────────────────────────────
#
# The pairing guard: every function that appends the scale-bar clause must
# append the truncated-inventory clause too. The shape it exists for is the one
# that shipped — four surfaces reporting a refused bar, one of them reporting a
# short image list — because a line that names one shortfall and stays silent
# about the other convinces the reader it is telling them what is wrong.

_SHORT_ARTIFACT_GUARD = "tests.test_both_shortfalls_travel_together"

_BOTH = ('def save(ctx):\n'
         '    ctx.notify.set_status("saved" + partial_scan_clause(ctx)\n'
         '                          + scale_bar_refusal_clause(ctx))\n')
_BAR_ONLY = ('def save(ctx):\n'
             '    ctx.notify.set_status("saved" + scale_bar_refusal_clause(ctx))\n')
_PARTIAL_ONLY = ('def save(ctx):\n'
                 '    ctx.notify.set_status("saved" + partial_scan_clause(ctx))\n')
_NEITHER = 'def save(ctx):\n    ctx.notify.set_status("saved")\n'


def _run_pairing_guard(monkeypatch, tmp_path, body, *, surfaces=("surface.py::save",)):
    module = importlib.import_module(_SHORT_ARTIFACT_GUARD)
    path = _write(tmp_path, "surface.py", body)
    monkeypatch.setattr(module, "_MODULES", (str(path),))
    monkeypatch.setattr(module, "_SURFACES",
                        frozenset(f"{path}::{s.split('::')[1]}" for s in surfaces))
    try:
        module.test_the_two_clauses_travel_together()
        module.test_every_export_surface_is_covered()
    except AssertionError as exc:
        return exc
    return None


def test_the_pairing_guard_catches_a_surface_reporting_only_the_bar(
        tmp_path, monkeypatch):
    """The shape that actually shipped: four surfaces, one clause between them."""
    exc = _run_pairing_guard(monkeypatch, tmp_path, _BAR_ONLY)
    assert exc is not None, "a half-reporting surface went uncaught"
    assert "save" in str(exc)


def test_the_pairing_guard_catches_the_mirror_image(tmp_path, monkeypatch):
    """The other direction too. A guard that only understands one order would
    pass the day someone drops the bar clause instead."""
    exc = _run_pairing_guard(monkeypatch, tmp_path, _PARTIAL_ONLY)
    assert exc is not None, "a surface reporting only the short list went uncaught"


def test_the_pairing_guard_clears_a_surface_reporting_both(tmp_path, monkeypatch):
    assert _run_pairing_guard(monkeypatch, tmp_path, _BOTH) is None


def test_the_pairing_guard_notices_a_roster_entry_that_reports_nothing(
        tmp_path, monkeypatch):
    """A named surface that has stopped reporting is indistinguishable from one
    that never needed to — which is how the original asymmetry survived."""
    exc = _run_pairing_guard(monkeypatch, tmp_path, _NEITHER)
    assert exc is not None, "a surface that reports neither clause went uncaught"


# ── one CSV save dialog ─────────────────────────────────────────────────────

_CSV_GUARD = "tests.test_one_csv_save_dialog"

_INLINE_FILTER = (
    'def export(ctx):\n'
    '    out, _ = QFileDialog.getSaveFileName(\n'
    '        ctx.window, "Export", "x.csv", "CSV files (*.csv)")\n'
)
#: The shape that shipped, and the one the first version of the guard walked
#: past: the filter is a module constant, so no `.csv` literal appears inside
#: the call at all.
_CONSTANT_FILTER = (
    '_CSV_FILTER = "CSV files (*.csv);;All files (*.*)"\n'
    'def export(ctx):\n'
    '    out, _ = QFileDialog.getSaveFileName(\n'
    '        ctx.window, "Export", "x", _CSV_FILTER)\n'
)
_KEYWORD_FILTER = (
    'def export(ctx):\n'
    '    out, _ = QFileDialog.getSaveFileName(\n'
    '        ctx.window, "Export", "x", filter="CSV files (*.csv)")\n'
)
#: A save dialog for something that is not a CSV. The rule is about one CSV
#: picker, not about banning `getSaveFileName`, and a guard that fired here
#: would be unusable.
_OTHER_FORMAT = (
    'def export(ctx):\n'
    '    out, _ = QFileDialog.getSaveFileName(\n'
    '        ctx.window, "Export", "x.png", "PNG (*.png)")\n'
)
_THROUGH_THE_HELPER = (
    'def export(ctx):\n'
    '    path = ask_save_csv(ctx, "Export", "x.csv")\n'
)


def _run_csv_guard(monkeypatch, tmp_path, body, name="controller.py"):
    return _run_scan(monkeypatch, _CSV_GUARD,
                     "test_only_csv_export_opens_a_csv_save_dialog",
                     [_write(tmp_path, name, body)])


def test_the_csv_dialog_guard_catches_an_inline_filter(tmp_path, monkeypatch):
    exc = _run_csv_guard(monkeypatch, tmp_path, _INLINE_FILTER)
    assert exc is not None, "a second CSV Save-As went uncaught"


def test_the_csv_dialog_guard_catches_a_filter_held_in_a_constant(
        tmp_path, monkeypatch):
    """The site that shipped. A guard reading only the literals inside the call
    found the two that inlined their filter and reported the sweep complete."""
    exc = _run_csv_guard(monkeypatch, tmp_path, _CONSTANT_FILTER)
    assert exc is not None, "a constant-held CSV filter went uncaught"


def test_the_csv_dialog_guard_catches_a_keyword_filter(tmp_path, monkeypatch):
    exc = _run_csv_guard(monkeypatch, tmp_path, _KEYWORD_FILTER)
    assert exc is not None, "a keyword-argument CSV filter went uncaught"


def test_the_csv_dialog_guard_leaves_other_formats_alone(tmp_path, monkeypatch):
    assert _run_csv_guard(monkeypatch, tmp_path, _OTHER_FORMAT) is None


def test_the_csv_dialog_guard_clears_a_caller_using_the_helper(
        tmp_path, monkeypatch):
    assert _run_csv_guard(monkeypatch, tmp_path, _THROUGH_THE_HELPER) is None


# ── the group-by seam ───────────────────────────────────────────────────────

_SEAM_GUARD = "tests.test_group_by_variable"

_RAW_POOLING = (
    'from review.domain.selections_model import active_replicate_sets\n'
    'def redraw(ctx):\n'
    '    return active_replicate_sets(ctx.state.selection.selections, {})\n'
)
#: The spelling that genuinely shipped: the import is aliased, so a guard
#: matching the imported name misses the call.
_ALIASED_POOLING = (
    'from review.domain.selections_model import (\n'
    '    active_replicate_sets as _pool)\n'
    'def redraw(ctx):\n'
    '    return _pool(ctx.state.selection.selections, {})\n'
)
#: The sibling that was missed by the first sweep. A value has no hidden flag,
#: so under a variable grouping the two lists are the same — which is exactly
#: why a caller reaching for this one keeps pooling by the user's groups.
_LOADED_POOLING = (
    'from review.domain.selections_model import replicate_sets_loaded\n'
    'def redraw(ctx):\n'
    '    return replicate_sets_loaded(ctx.state.selection.selections, {})\n'
)
_THROUGH_THE_SEAM = (
    'from review.domain.plot_members import plot_replicate_sets\n'
    'def redraw(ctx):\n'
    '    return plot_replicate_sets(ctx)\n'
)
#: The seam's own body, which must be allowed to name what it replaces.
_THE_SEAM_ITSELF = (
    'from review.domain.selections_model import active_replicate_sets\n'
    'def plot_replicate_sets(ctx):\n'
    '    return active_replicate_sets(ctx.state.selection.selections, {})\n'
)


def _run_seam_guard(monkeypatch, tmp_path, body, name="controller.py"):
    return _run_scan(monkeypatch, _SEAM_GUARD,
                     "test_no_tab_reaches_past_the_seam_for_its_grouping",
                     [_write(tmp_path, name, body)])


def test_the_seam_guard_catches_a_tab_pooling_the_old_way(tmp_path, monkeypatch):
    assert _run_seam_guard(monkeypatch, tmp_path, _RAW_POOLING) is not None


def test_the_seam_guard_catches_an_aliased_import(tmp_path, monkeypatch):
    """One tab really did alias it. Matching the call rather than the import is
    what makes that visible."""
    assert _run_seam_guard(monkeypatch, tmp_path, _ALIASED_POOLING) is not None


def test_the_seam_guard_catches_the_hidden_including_sibling(
        tmp_path, monkeypatch):
    """The first sweep converted every ``active_replicate_sets`` site and left
    four ``replicate_sets_loaded`` ones, and the Heat Map then averaged the
    whole plate into every dose cell."""
    assert _run_seam_guard(monkeypatch, tmp_path, _LOADED_POOLING) is not None


def test_the_seam_guard_clears_a_tab_going_through_the_seam(tmp_path, monkeypatch):
    assert _run_seam_guard(monkeypatch, tmp_path, _THROUGH_THE_SEAM) is None


def test_the_seam_guard_lets_the_seam_name_what_it_replaces(tmp_path, monkeypatch):
    """The exemption is per *function*, not per file — a file-level one is what
    let ``member_replicate_sets`` keep the old pooling beside the substitution
    that replaced it."""
    assert _run_seam_guard(monkeypatch, tmp_path, _THE_SEAM_ITSELF) is None


# ── a test may not invent an app attribute ──────────────────────────────────

_INVENTED_GUARD = "tests.test_no_invented_app_attributes"

_INVENTS_ON_THE_APP = (
    'def test_x(loaded_app, monkeypatch):\n'
    '    monkeypatch.setattr(loaded_app, "_qsettings", None, raising=False)\n'
)
#: The same invention one dot further in. The guard's first version matched
#: only a bare Name and walked straight past this.
_INVENTS_ONE_DOT_IN = (
    'def test_x(loaded_app, monkeypatch):\n'
    '    monkeypatch.setattr(loaded_app.ctx.window, "_qsettings", None,\n'
    '                        raising=False)\n'
)
_PATCHES_A_MODULE = (
    'def test_x(monkeypatch):\n'
    '    monkeypatch.setattr(some_module, "_hook", None, raising=False)\n'
)
_PATCHES_THE_APP_WITHOUT_THE_FLAG = (
    'def test_x(loaded_app, monkeypatch):\n'
    '    monkeypatch.setattr(loaded_app, "_notebook", None)\n'
)


def _run_invented_guard(monkeypatch, tmp_path, body):
    """The guard globs a directory rather than going through `python_sources`,
    so it is redirected by binding its own collector to the temp root."""
    module = importlib.import_module(_INVENTED_GUARD)
    _write(tmp_path, "test_probe.py", body)
    collect = module._offenders
    monkeypatch.setattr(module, "_offenders", lambda: collect(tmp_path))
    try:
        module.test_no_test_invents_an_attribute_on_a_real_app()
    except AssertionError as exc:
        return exc
    return None


def test_the_invented_attribute_guard_catches_the_shape_that_shipped(
        tmp_path, monkeypatch):
    """Recent Datasets shipped dead because a full-app test created the very
    attribute the feature was missing, then verified the feature against it."""
    assert _run_invented_guard(monkeypatch, tmp_path, _INVENTS_ON_THE_APP) is not None


def test_the_invented_attribute_guard_catches_it_one_dot_in(
        tmp_path, monkeypatch):
    """``loaded_app.ctx.window`` is just as much the shipped application's
    attribute surface, and the first version of the guard could not see it."""
    assert _run_invented_guard(monkeypatch, tmp_path, _INVENTS_ONE_DOT_IN) is not None


def test_the_invented_attribute_guard_leaves_a_module_patch_alone(
        tmp_path, monkeypatch):
    """``raising=False`` on a module is the case the flag is *for*: a lazily
    imported symbol, an optional hook. A guard that fired here would be
    unusable and would be turned off."""
    assert _run_invented_guard(monkeypatch, tmp_path, _PATCHES_A_MODULE) is None


def test_the_invented_attribute_guard_allows_patching_what_exists(
        tmp_path, monkeypatch):
    assert _run_invented_guard(
        monkeypatch, tmp_path, _PATCHES_THE_APP_WITHOUT_THE_FLAG) is None


# ── the two coverage lanes ──────────────────────────────────────────────────

_LANES_GUARD = "tests.test_the_lanes_combine"

#: What shipped: the fast lane on the bare default name, which `combine`
#: writes *to* and never reads, so its data is discarded by the merge step.
_FAST_ON_THE_DEFAULT = 'export COVERAGE_FILE="${COVERAGE_FILE:-.coverage}"\n'
#: The subtler one. `Coverage.erase()` in parallel mode unlinks
#: `<data_file>.*`, so a fast lane at `.coverage` sweeps `.coverage.slow-1-1`
#: on the way past — two strings that differ and still destroy each other.
_FAST_SWEEPS_SLOW = 'export COVERAGE_FILE="${COVERAGE_FILE:-.coverage.}"\n'
_FAST_OK = 'export COVERAGE_FILE="${COVERAGE_FILE:-.coverage.fast}"\n'
_SLOW_OK = 'export COVERAGE_FILE=".coverage.slow-${SHARD_INDEX}-${N}"\n'


def _run_lanes_guard(monkeypatch, tmp_path, fast, slow, test_name):
    module = importlib.import_module(_LANES_GUARD)
    monkeypatch.setattr(module, "FAST", _write(tmp_path, "test.sh", fast))
    monkeypatch.setattr(module, "SLOW", _write(tmp_path, "test_slow.sh", slow))
    try:
        getattr(module, test_name)()
    except AssertionError as exc:
        return exc
    return None


def test_the_lane_guard_catches_the_fast_lane_on_the_default_name(
        tmp_path, monkeypatch):
    exc = _run_lanes_guard(monkeypatch, tmp_path, _FAST_ON_THE_DEFAULT, _SLOW_OK,
                           "test_the_fast_lane_writes_under_a_name_of_its_own")
    assert exc is not None, "a lane back on .coverage went uncaught"


def test_the_lane_guard_catches_one_prefix_sweeping_the_other(
        tmp_path, monkeypatch):
    """The property, not "the two strings differ" — which the sweeping pair
    also satisfies, and which is how the second defect survived the first fix."""
    exc = _run_lanes_guard(monkeypatch, tmp_path, _FAST_SWEEPS_SLOW, _SLOW_OK,
                           "test_neither_lane_can_erase_the_other_s_data")
    assert exc is not None, "a prefix that sweeps the other lane went uncaught"


def test_the_lane_guard_clears_two_lanes_under_their_own_names(
        tmp_path, monkeypatch):
    for name in ("test_the_fast_lane_writes_under_a_name_of_its_own",
                 "test_neither_lane_can_erase_the_other_s_data",
                 "test_the_lane_scripts_do_not_share_one_prefix"):
        assert _run_lanes_guard(
            monkeypatch, tmp_path, _FAST_OK, _SLOW_OK, name) is None, name


# ── the Qt-free, geometry-free half of sample variables ─────────────────────

_PURITY_GUARD = "tests.test_sample_variables"

_PURE = 'from dataclasses import replace\ndef fill(vset, lines):\n    return vset\n'
_IMPORTS_GEOMETRY = (
    'from review.domain.plate_layout import wells_in_fill_lines\n'
    'def fill(vset, wells):\n'
    '    return wells_in_fill_lines(wells, "row")\n'
)
_IMPORTS_QT = 'from PySide6.QtWidgets import QWidget\ndef fill(vset):\n    return None\n'
_IMPORTS_A_FEATURE = (
    'from review.features.home.variables import controller\n'
    'def fill(vset):\n'
    '    return controller\n'
)


def _run_purity_guard(monkeypatch, tmp_path, body):
    """The guard reads one module by its ``__file__``, so the redirect points
    that module's path at a synthetic file."""
    module = importlib.import_module(_PURITY_GUARD)
    path = _write(tmp_path, "sample_variables.py", body)
    monkeypatch.setattr(module.sv, "__file__", str(path))
    try:
        module.test_this_module_knows_nothing_about_plate_geometry_or_Qt()
    except AssertionError as exc:
        return exc
    return None


@pytest.mark.parametrize("body,why", [
    (_IMPORTS_GEOMETRY, "a second definition of 'along columns'"),
    (_IMPORTS_QT, "Qt in the module the fast lane drives by a list"),
    (_IMPORTS_A_FEATURE, "the domain reaching up into a feature"),
])
def test_the_purity_guard_catches_each_forbidden_import(
        tmp_path, monkeypatch, body, why):
    assert _run_purity_guard(monkeypatch, tmp_path, body) is not None, why


def test_the_purity_guard_clears_a_module_that_orders_nothing(
        tmp_path, monkeypatch):
    assert _run_purity_guard(monkeypatch, tmp_path, _PURE) is None


# ── a constructor is not handed a property it computes ──────────────────────

_DERIVED_GUARD = "tests.test_no_constructor_takes_a_derived_property"

#: What shipped: `wells` is a read-only property unioning `members` and
#: `solo_wells`, so this raises the moment the line runs.
_PASSES_DERIVED = 'def f(g):\n    return BarGroup(name=g.name, wells=["A01"])\n'
#: The same, through the aliased import the two shipped sites used.
_PASSES_DERIVED_ALIASED = (
    'from review.domain.batch_models import BarGroup as _BarGroup\n'
    'def f(g):\n    return _BarGroup(name=g.name, wells=["A01"])\n'
)
_CORRECT = 'def f(g):\n    return BarGroup(g.name, solo_wells=["A01"])\n'
#: A different class with a `wells` *parameter* is not this rule's business.
_OTHER_CLASS = 'def f():\n    return ReplicateSet(name="x", wells=["A01"])\n'


def _run_derived_guard(monkeypatch, tmp_path, body):
    return _run_scan(monkeypatch, _DERIVED_GUARD,
                     "test_no_constructor_is_passed_a_property_it_computes",
                     [_write(tmp_path, "controller.py", body)])


def test_the_derived_property_guard_catches_the_shape_that_shipped(
        tmp_path, monkeypatch):
    assert _run_derived_guard(monkeypatch, tmp_path, _PASSES_DERIVED) is not None


def test_the_derived_property_guard_sees_through_an_alias(tmp_path, monkeypatch):
    """Both shipped sites imported it as ``_BarGroup``. A guard matching only
    the bare name would have reported the sweep clean."""
    exc = _run_derived_guard(monkeypatch, tmp_path, _PASSES_DERIVED_ALIASED)
    assert exc is not None


def test_the_derived_property_guard_clears_the_real_constructor(
        tmp_path, monkeypatch):
    assert _run_derived_guard(monkeypatch, tmp_path, _CORRECT) is None


def test_the_derived_property_guard_leaves_a_real_parameter_alone(
        tmp_path, monkeypatch):
    """``ReplicateSet`` genuinely takes ``wells``. A guard that fired on any
    ``wells=`` anywhere would be unusable and would be turned off."""
    assert _run_derived_guard(monkeypatch, tmp_path, _OTHER_CLASS) is None

# ── the scan surface itself ─────────────────────────────────────────────────
#
# The guard that notices when a package is invisible to every other guard. Its
# own failure mode is the one it exists to catch, one level up: a scan-surface
# check that walks past a missing root reports a clean tree and retires sixty
# guards without a word. So it is handed synthetic roots holding the exact two
# shapes — a package absent from the roster, and a roster entry with no package.

def _scan_surface_root(tmp_path: Path, dirs: dict) -> Path:
    """A synthetic repo root whose directories hold the given Python files."""
    for name, files in dirs.items():
        for fname in files:
            _write(tmp_path, f"{name}/{fname}", "x = 1\n")
    return tmp_path


def test_scan_surface_guard_catches_an_unscanned_package(tmp_path, monkeypatch):
    """The shape that shipped: `analyze/` moved in, PACKAGE_ROOTS did not."""
    root = _scan_surface_root(tmp_path, {"listed": ["a.py"], "orphan": ["b.py"]})
    exc = _run_rooted_scan(monkeypatch, "tests.test_scan_surface_is_complete",
                           "test_every_application_package_is_scanned", root,
                           extra={"PACKAGE_ROOTS": ("listed",)})
    assert exc is not None, "a package no guard can see went uncaught"
    assert "orphan" in str(exc)


def test_scan_surface_guard_clears_a_fully_listed_tree(tmp_path, monkeypatch):
    root = _scan_surface_root(tmp_path, {"listed": ["a.py"], "also": ["b.py"]})
    assert _run_rooted_scan(monkeypatch, "tests.test_scan_surface_is_complete",
                            "test_every_application_package_is_scanned", root,
                            extra={"PACKAGE_ROOTS": ("listed", "also")}) is None


def test_scan_surface_guard_ignores_a_directory_with_no_python(tmp_path, monkeypatch):
    """`assets/` and friends are not packages and must not be demanded."""
    root = _scan_surface_root(tmp_path, {"listed": ["a.py"]})
    (root / "assets").mkdir()
    (root / "assets" / "logo.png").write_bytes(b"")
    assert _run_rooted_scan(monkeypatch, "tests.test_scan_surface_is_complete",
                            "test_every_application_package_is_scanned", root,
                            extra={"PACKAGE_ROOTS": ("listed",)}) is None


def test_scan_surface_guard_catches_a_roster_entry_with_no_package(tmp_path, monkeypatch):
    """A renamed or deleted package leaves an entry matching nothing."""
    root = _scan_surface_root(tmp_path, {"listed": ["a.py"]})
    exc = _run_rooted_scan(monkeypatch, "tests.test_scan_surface_is_complete",
                           "test_every_scanned_root_still_exists", root,
                           extra={"PACKAGE_ROOTS": ("listed", "gone")})
    assert exc is not None, "a roster entry naming nothing went uncaught"
    assert "gone" in str(exc)


# ── one word per concept ────────────────────────────────────────────────────

#: Every shape that was live in the tree before the vocabulary sweep, plus the
#: two the pattern must *not* claim. The near-miss cases matter as much as the
#: hits: "a plot grouped by Dose" is a plot pooled by a sample variable, and
#: `plot_groups` is the persistence key the rule deliberately leaves alone.
VOCABULARY_CASES = {
    "heading": ('def build(p):\n'
                '    return CollapsibleSection("Plot Groups", p)\n', True),
    "singular": ('def add(n):\n    return f"Plot Group {n}"\n', True),
    "sentence": ('def hint():\n'
                 '    return "Select wells before adding a Plot Group."\n', True),
    "lowercase": ('LABEL = "Plot groups"\n', True),
    "mid_sentence": ('DETAIL = "Well labels, groups, notes, and plot groups."\n', True),
    "parenthesised": ('def line(n):\n    return f"{n} plot group(s)"\n', True),
    # Not this feature: a plot pooled by a sample variable.
    "grouped_by": ('def note(v):\n    return f"A plot grouped by {v} draws one bar per value."\n',
                   False),
    # The symbol and the persistence key keep their spelling on purpose.
    "symbol": ('SECTION = "plot_groups"\n', False),
    # Documentation naming the key is what the exemption exists for.
    "docstring": ('"""Saved selections live in the plot groups section."""\n', False),
}


@pytest.mark.parametrize("shape", sorted(VOCABULARY_CASES))
def test_vocabulary_guard_catches_only_the_user_facing_spelling(
        tmp_path, monkeypatch, shape):
    body, should_fire = VOCABULARY_CASES[shape]
    path = _write(tmp_path, f"vocab_{shape}.py", body)
    exc = _run_scan(monkeypatch, "tests.test_one_word_per_concept",
                    "test_no_user_facing_string_calls_a_saved_selection_a_plot_group",
                    [path])
    if should_fire:
        assert exc is not None, f"the {shape} spelling went uncaught"
        assert f"vocab_{shape}.py" in str(exc)
    else:
        assert exc is None, f"the {shape} shape is not this feature and must clear"


def test_vocabulary_guard_reads_the_live_docs(tmp_path, monkeypatch):
    """The docs half walks from `REPO_ROOT`, so it needs its own case."""
    _write(tmp_path, "_Docs/Markdowns/README_WellViewer.md",
           "- **Plot Groups** — the drawer under the plate map.\n")
    _write(tmp_path, "_Docs/Markdowns/ARCHITECTURE.md",
           "Saved selections live in `persistence.json::plot_groups`.\n")
    exc = _run_rooted_scan(monkeypatch, "tests.test_one_word_per_concept",
                           "test_the_live_docs_use_one_word_for_each", tmp_path)
    assert exc is not None, "a manual still naming the drawer a Plot Group went uncaught"
    assert "README_WellViewer.md:1" in str(exc)
    assert "ARCHITECTURE.md" not in str(exc), (
        "the persistence key is not a violation — the rule stops at what a user reads"
    )


# ── the Properties-panel roster ─────────────────────────────────────────────
#
# ``tests/test_properties_panel_keys.py`` ties a tab's Properties button to the
# roster the panel opener looks its key up in. Both halves are string literals
# at opposite ends of the app, so the shape that shipped — a tab asking for a
# key the roster has never carried — has no symbol to grep and no import to
# break. These drive the guard's own helpers over synthetic trees, so the rule
# keeps biting once the real offender is fixed and ``prove_guard`` can no
# longer show it failing on the base branch.

def _panel_key_guard():
    import tests.test_properties_panel_keys as mod
    return mod


def _keys_from(monkeypatch, panel_src: str, tab_src: str):
    """Run the guard's two readers over a synthetic two-file tree."""
    import ast
    from pathlib import Path

    mod = _panel_key_guard()
    trees = [
        (Path("review/features/export/style.py"), ast.parse(panel_src)),
        (Path("review/features/fake/tab_view.py"), ast.parse(tab_src)),
    ]
    monkeypatch.setattr(mod, "_trees", lambda: trees)
    return mod


_PANEL_WITH = '''
def open_export_style_panel(win, plot_key):
    mapping = {"line": ("_line_fig", "_line_canvas", "line_figure")}
    return mapping.get(plot_key)
'''


def test_properties_guard_catches_a_button_for_a_key_the_roster_lacks(monkeypatch):
    """The shape that shipped: the Response tab's inert Properties button."""
    mod = _keys_from(monkeypatch, _PANEL_WITH,
                     'make_style_button(ctx, band, "response")')
    with pytest.raises(AssertionError) as exc:
        mod.test_every_properties_button_names_a_panel_that_exists()
    assert "response" in str(exc.value)


def test_properties_guard_reads_the_key_passed_by_keyword(monkeypatch):
    """``figure_key=`` is the same call; a positional-only reader misses it."""
    mod = _keys_from(monkeypatch, _PANEL_WITH,
                     'make_style_button(ctx, band, figure_key="ghost")')
    with pytest.raises(AssertionError) as exc:
        mod.test_every_properties_button_names_a_panel_that_exists()
    assert "ghost" in str(exc.value)


def test_properties_guard_clears_a_tab_whose_key_is_in_the_roster(monkeypatch):
    mod = _keys_from(monkeypatch, _PANEL_WITH,
                     'make_style_button(ctx, band, "line")')
    mod.test_every_properties_button_names_a_panel_that_exists()


def test_properties_guard_refuses_a_key_it_cannot_read(monkeypatch):
    """A non-literal key is unprotected, and silence would read as a pass."""
    mod = _keys_from(monkeypatch, _PANEL_WITH,
                     'make_style_button(ctx, band, chosen_key)')
    with pytest.raises(AssertionError) as exc:
        mod.test_every_properties_button_names_a_panel_that_exists()
    assert "non-literal" in str(exc.value)


def test_properties_guard_notices_when_it_can_see_neither_half(monkeypatch):
    """An empty roster passes every key at once — that must fail loudly."""
    mod = _keys_from(monkeypatch, "x = 1", "y = 2")
    with pytest.raises(AssertionError):
        mod.test_the_guard_can_see_both_halves()


# ── the roster is complete, not merely written once ─────────────────────────

_ROSTER_COMPLETE_TEST = "test_the_roster_holds_every_plot_card_the_app_builds"


def test_roster_guard_catches_a_card_the_roster_omits(tmp_path, monkeypatch):
    """The Response Curves shape: a feature registers a PlotCard and the roster
    never hears about it, so the Screen/Publication toggle skips the tab."""
    bad = _write(tmp_path, "bad_missing_card.py",
                 "def build(ctx, parent):\n"
                 "    card = PlotCard(parent, figsize=(4, 3))\n"
                 '    ctx.widgets.register("_nobody_knows_card", card)\n'
                 "    return card\n")
    exc = _run_scan(monkeypatch, "tests.test_plot_card_roster",
                    _ROSTER_COMPLETE_TEST, [bad])
    assert exc is not None and "_nobody_knows_card" in str(exc)


def test_roster_guard_ignores_a_registration_with_no_plot_card(tmp_path, monkeypatch):
    """The file filter is `PlotCard(` — a module registering a widget whose name
    happens to end in `_card` is not a plot tab and must not be demanded."""
    good = _write(tmp_path, "good_no_plot_card.py",
                  "def build(ctx, parent):\n"
                  '    ctx.widgets.register("_some_tile_card", QFrame(parent))\n')
    assert _run_scan(monkeypatch, "tests.test_plot_card_roster",
                     _ROSTER_COMPLETE_TEST, [good]) is None


# ── a free artist left on matplotlib's default black ────────────────────────

_BLACK_INK_TEST = "test_no_free_artist_is_left_on_matplotlibs_default_black"


@pytest.mark.parametrize("shape", [
    # The omission caption Response drew under its axes.
    'def d(ax, caption):\n'
    '    ax.text(0.0, -0.18, caption, transform=ax.transAxes, fontsize="small")\n',
    # Its empty state — the drawing whose entire job is to be read.
    'def d(ax, reason):\n'
    '    ax.text(0.5, 0.5, reason, ha="center", va="center", wrap=True)\n',
    # An annotate rather than a text.
    'def d(ax):\n    ax.annotate("x", xy=(0, 0))\n',
    # A figure-level footnote, which belongs to no axes.
    'def d(fig):\n    fig.text(0.5, 0.0, "note")\n',
])
def test_black_ink_guard_catches_an_uncoloured_artist(tmp_path, monkeypatch, shape):
    bad = _write(tmp_path, "bad_black_ink.py", shape)
    exc = _run_scan(monkeypatch, _THEME_INK_GUARD, _BLACK_INK_TEST, [bad])
    assert exc is not None and "bad_black_ink.py" in str(exc)


@pytest.mark.parametrize("shape", [
    # Coloured from the theme and tagged — the fixed shape.
    'def d(ax, caption):\n'
    '    follows_theme(ax.text(0, 0, caption, color=tokens_for(ax)[2]),\n'
    '                  muted=True)\n',
    # A data colour is still a colour: this rule is only about having none.
    'def d(ax, colour):\n    ax.text(0, 0, "x", color=colour)\n',
    # The short spelling matplotlib also accepts.
    'def d(ax):\n    ax.text(0, 0, "x", c="#4C9AFF")\n',
    # A receiver that is not a plot surface — a QLabel, say — draws no artist.
    'def d(widget):\n    widget.text()\n',
    # `set_title` is a named part of an Axes; `setPlotTheme` repaints it.
    'def d(ax):\n    ax.set_title("t")\n',
])
def test_black_ink_guard_clears_a_coloured_or_unrelated_call(tmp_path, monkeypatch, shape):
    good = _write(tmp_path, "good_black_ink.py", shape)
    assert _run_scan(monkeypatch, _THEME_INK_GUARD, _BLACK_INK_TEST, [good]) is None


# ── the staging-path guard ─────────────────────────────────────────────────
#
# Every spelling here is one a reviewer actually used to revert the nine-site
# consolidation while the guard stayed green. The guard is
# ``tests/test_batch_export_destinations.py::
# test_every_job_output_path_is_built_by_the_one_function``; its
# base-branch proof expires the day it merges, so these are what keep it
# honest afterwards.
STAGING_JOIN_CASES = {
    "plain": ("csv_path = write_dir / name\n", True),
    "path_cast": ("csv_path = Path(write_dir) / name\n", True),
    "joinpath": ("csv_path = write_dir.joinpath(name)\n", True),
    "path_joinpath": ("csv_path = Path(write_dir).joinpath(name)\n", True),
    "os_path_join": ("csv_path = os.path.join(write_dir, name)\n", True),
    "f_string": ('csv_path = Path(f"{write_dir}/{name}")\n', True),
    "attribute": ("csv_path = write_dir.parent / name\n", True),
    # The staging directory under the name the runner gives it.
    "staging": ("deck = staging / name\n", True),
    # The sanctioned route, and the two directories that are not staging.
    "through_out_path": ("csv_path = self._out_path(write_dir, name)\n", False),
    "other_dir": ("csv_path = other_dir / name\n", False),
    "display_only": ('label = f"\u2192 {out_dir}"\n', False),
}


@pytest.mark.parametrize("shape", sorted(STAGING_JOIN_CASES))
def test_staging_path_guard_sees_every_spelling_of_a_join(shape):
    import ast

    body, should_fire = STAGING_JOIN_CASES[shape]
    joins = _staging_join_predicate()
    tree = ast.parse(body)
    hit = any(joins(node) for node in ast.walk(tree))
    if should_fire:
        assert hit, f"the {shape} spelling went uncaught: {body!r}"
    else:
        assert not hit, f"the {shape} shape must clear: {body!r}"


def _staging_join_predicate():
    """The guard's own predicate, loaded from the guard rather than copied.

    A copy would go on passing after the real one changed, which is the whole
    failure this file exists to prevent.
    """
    from pathlib import Path as _P

    src = (_P(__file__).parent / "test_batch_export_destinations.py").read_text()
    head = src.split(
        "def test_every_job_output_path_is_built_by_the_one_function")[0]
    ns: dict = {}
    exec(compile(head, "guard", "exec"), ns)  # noqa: S102 — the guard's own source
    return ns["_joins_a_staging_dir"]


# ── a spread cell that cannot say "not computed" ────────────────────────────

_SPREAD_GUARD = ("tests.test_a_spread_reaches_a_csv_as_a_number_or_a_blank",
                 "test_no_exporter_formats_a_spread_without_a_blank_for_undefined")

SPREAD_BAD = {
    # The shape that shipped in the scatter aggregate exporters.
    "plain key": 'def row(x_err):\n    return {"x_err": f"{float(x_err):.8g}"}\n',
    # Three shapes an earlier draft of the guard walked straight past, each of
    # them a real site in this repo: the fold-change columns are appended by
    # subscript assignment (which is where a literal ``nan`` was found), the
    # Heat Map keys its error column by a variable, and the Line CSV's own
    # spread column is an f-string key whose fixed text is only "__".
    "subscript": ('def row(r, band, spread):\n'
                  '    r[f"fold_change_{band}"] = f"{spread:.6f}"\n'),
    "name key": ('def row(err_name, e):\n'
                 '    return {err_name: f"{e:.6f}"}\n'),
    "key with no fixed text": ('def row(band, ch, metric, spread):\n'
                               '    return {f"{band}_{ch}_{metric}": f"{spread:.6f}"}\n'),
    "band-prefixed key": 'def row(v):\n    return {"sem_gfp_mean_intensity": f"{v:.6f}"}\n',
    # The line and bar writers build their headers from the band label, so a
    # future violation is as likely to be keyed by an f-string as by a literal.
    "f-string key": ('def row(s, band):\n'
                     '    return {f"err_frac_{band}": f"{float(s):.6f}"}\n'),
    "error spelling": 'def row(e):\n    return {"gfp_error": f"{e:.6f}"}\n',
}

SPREAD_GOOD = {
    # The two shapes the app actually uses.
    "conditional": ('def row(s):\n'
                    '    return {"fraction_sd": f"{s:.6f}" if s == s else ""}\n'),
    "helper call": 'def row(s):\n    return {"x_err": spread_cell(s)}\n',
    # The metadata columns beside them are strings, not intervals.
    "metadata": 'def row(band):\n    return {"spread_kind": f"{band}"}\n',
    # A value column formatted unconditionally is none of this guard's business.
    "a value": 'def row(v):\n    return {"mean_gfp": f"{v:.6f}"}\n',
    # A payload key spelled exactly ``error`` carries a failure message, not an
    # error bar — ``spatial/controller.py`` writes one from an exception, and
    # the first draft of the guard flagged it.
    "an error message": ('def run(payload, exc):\n'
                         '    payload["error"] = f"Analysis failed: {exc}"\n'),
    # The subscript shape done right.
    "subscript, guarded": ('def row(r, band, spread):\n'
                           '    r[f"fold_change_{band}"] = spread_cell(spread)\n'),
}


@pytest.mark.parametrize("shape", sorted(SPREAD_BAD))
def test_spread_guard_catches_an_unconditional_format(tmp_path, monkeypatch, shape):
    bad = _write(tmp_path, f"bad_spread_{shape.replace(' ', '_')}.py", SPREAD_BAD[shape])
    exc = _run_scan(monkeypatch, *_SPREAD_GUARD, [bad])
    assert exc is not None, f"the {shape} spelling went uncaught"
    assert "bad_spread" in str(exc)


@pytest.mark.parametrize("shape", sorted(SPREAD_GOOD))
def test_spread_guard_clears_the_sanctioned_shapes(tmp_path, monkeypatch, shape):
    good = _write(tmp_path, f"good_spread_{shape.replace(' ', '_')}.py", SPREAD_GOOD[shape])
    assert _run_scan(monkeypatch, *_SPREAD_GUARD, [good]) is None


# ── the Response timepoint guard ────────────────────────────────────────────
#
# `test_response_curves_honour_the_time_correction.py` holds the rule that no
# Response figure names an hour outside the correcting helpers. Its first draft
# recognised exactly one spelling — ``f"t={x:g}"`` — so a reviewer got five
# other shapes past it, and its own regex matched the ``t`` of ``dict = {``.
# Both halves are pinned here, because the `prove_guard.sh` proof for that file
# expires the day it merges and this is what survives.

RESPONSE_HOUR_BAD = {
    "the converted shape": 'def label(t):\n    return f"t={t:g}"\n',
    "a formatter that is not :g": 'def label(t):\n    return f"t={format(t, \'g\')}"\n',
    "no conversion at all": 'def label(t):\n    return f"t={t}"\n',
    "concatenation": 'def label(t):\n    return "t=" + str(t)\n',
    "percent format": 'def label(t):\n    return "t=%g" % t\n',
    "the spaced spelling": 'def label(t):\n    return f"t = {t:g} h"\n',
}

RESPONSE_HOUR_GOOD = {
    # Routed through a formatter that applies the correction.
    "scaled helper": 'def label(t, r):\n    return f"t={_scaled_tp(t, r)}"\n',
    "collect helper": 'def label(t):\n    return f"t={_tp(t)}"\n',
    "domain helper": 'def label(t, r):\n    return f"t={format_scaled(t, r)}"\n',
    # The lookbehind: an annotated dict assignment ends in ``t = {``, on the
    # ``t`` of ``dict``, and the first draft of the guard flagged it.
    "an annotated dict": 'def build():\n    style: dict = {"marker": "o"}\n',
    "a plain dict": 'def build():\n    out: dict = {}\n',
    # A timepoint that is not being named to the user.
    "a data key": 'def pick(rows, t):\n    return rows[t]\n',
}


def _response_hour_offenders(source: str) -> list[str]:
    """Run the guard's own patterns over *source*, as the guard runs them."""
    import ast as _ast

    import tests.test_response_curves_honour_the_time_correction as mod
    tree = _ast.parse(source)
    hits: list[str] = []
    for node in _ast.walk(tree):
        if isinstance(node, _ast.JoinedStr):
            rendered = _ast.unparse(node)
            if mod._RAW_HOUR.search(rendered) and not mod._is_approved(rendered):
                hits.append(rendered)
    for line in source.splitlines():
        if ((mod._CONCAT_HOUR.search(line) or mod._RAW_HOUR.search(line))
                and not mod._is_approved(line)):
            hits.append(line.strip())
    return hits


@pytest.mark.parametrize("shape", sorted(RESPONSE_HOUR_BAD))
def test_response_hour_guard_catches_every_spelling(shape):
    assert _response_hour_offenders(RESPONSE_HOUR_BAD[shape]), (
        f"the {shape!r} spelling of a raw hour went uncaught")


@pytest.mark.parametrize("shape", sorted(RESPONSE_HOUR_GOOD))
def test_response_hour_guard_clears_the_sanctioned_shapes(shape):
    offenders = _response_hour_offenders(RESPONSE_HOUR_GOOD[shape])
    assert not offenders, f"the {shape!r} shape was wrongly flagged: {offenders}"


# ── root placement ──────────────────────────────────────────────────────────
#
# `tests/test_root_holds_only_entry_points.py` has three rules, and two of them
# already held on the base branch, so `scripts/prove_guard.sh` can only ever
# prove the first. These are the cases for all three, driven against a synthetic
# root so they keep biting after the fix has merged.

def _root_guard(monkeypatch, test_name: str, root: Path, extra: dict | None = None):
    return _run_rooted_scan(monkeypatch, "tests.test_root_holds_only_entry_points",
                            test_name, root, extra)


def _fake_root(tmp_path: Path, *, modules: list[str], required: list[str]) -> Path:
    """A synthetic repository root: some root `.py` files and a build script."""
    for name in modules:
        _write(tmp_path, name, '"""Stub."""\n')
    body = "REQUIRED=(\n" + "".join(f'    "{p}"\n' for p in required) + ")\n"
    _write(tmp_path, "_Docs/_Installation/build_all_well.sh", body)
    return tmp_path


@pytest.mark.parametrize("loose", ["theme.py", "datasets_tab.py", "helpers.py"])
def test_root_guard_catches_a_loose_module(tmp_path, monkeypatch, loose):
    """The shape that shipped: a library module living beside the entry points."""
    root = _fake_root(tmp_path, modules=["allwell.py", loose], required=[])
    exc = _root_guard(monkeypatch, "test_no_loose_module_at_the_repository_root", root,
                      {"ROOT_MODULES": {"allwell.py": "entry point"}})
    assert exc is not None, f"a loose {loose} at the root went uncaught"
    assert loose in str(exc)


def test_root_guard_clears_a_root_of_entry_points_only(tmp_path, monkeypatch):
    root = _fake_root(tmp_path, modules=["allwell.py", "version.py"], required=[])
    exc = _root_guard(monkeypatch, "test_no_loose_module_at_the_repository_root", root,
                      {"ROOT_MODULES": {"allwell.py": "entry point",
                                        "version.py": "repository metadata"}})
    assert exc is None, f"an entry-point-only root was wrongly flagged: {exc}"


def test_root_guard_catches_a_roster_entry_whose_file_has_gone(tmp_path, monkeypatch):
    """A stale allowlist entry is a permission under a name that has left."""
    root = _fake_root(tmp_path, modules=["allwell.py"], required=[])
    exc = _root_guard(monkeypatch, "test_the_roster_names_nothing_that_has_gone", root,
                      {"ROOT_MODULES": {"allwell.py": "entry point",
                                        "analyze_tab.py": "long gone"}})
    assert exc is not None, "a roster entry naming a missing file went uncaught"
    assert "analyze_tab.py" in str(exc)


def test_root_guard_catches_a_build_roster_requiring_a_missing_file(tmp_path, monkeypatch):
    """The shape that shipped: `analyze_tab.py`, required long after it moved."""
    root = _fake_root(tmp_path, modules=["allwell.py"],
                      required=["allwell.py", "analyze_tab.py"])
    module = importlib.import_module("tests.test_root_holds_only_entry_points")
    monkeypatch.setattr(module, "_BUILD_SCRIPT",
                        root / "_Docs" / "_Installation" / "build_all_well.sh")
    exc = _root_guard(monkeypatch,
                      "test_the_build_script_requires_only_files_that_exist", root)
    assert exc is not None, "a build roster requiring a missing file went uncaught"
    assert "analyze_tab.py" in str(exc)


#: Rosters the guard must refuse to read, and the phrase that says *why* it
#: refused. Asserting the phrase rather than merely "it raised" is the point: the
#: guard has a floor assertion ("parsed no entries") that also fires on a renamed
#: array, so a parse that returned an empty list instead of raising would still
#: produce an AssertionError mentioning `REQUIRED=(`, and a case checking only
#: that much passes against both implementations. Mutating the parse to return
#: `[]` left the first version of these cases green.
UNPARSEABLE_ROSTERS = {
    # The array was renamed or moved — nothing to read at all.
    "renamed": ('FILES=(\n    "x.py"\n)\n', "moved or was renamed"),
    # It parses one entry and then the file ends: the shape that reports the
    # paths it happened to reach as if they were the whole roster.
    "unclosed": ('REQUIRED=(\n    "allwell.py"\n', "ran off the end"),
}


@pytest.mark.parametrize("shape", sorted(UNPARSEABLE_ROSTERS))
def test_root_guard_notices_a_build_roster_it_cannot_parse(tmp_path, monkeypatch, shape):
    """An unparseable roster must fail, and say which way it was unreadable."""
    body, phrase = UNPARSEABLE_ROSTERS[shape]
    _write(tmp_path, "_Docs/_Installation/build_all_well.sh", body)
    module = importlib.import_module("tests.test_root_holds_only_entry_points")
    monkeypatch.setattr(module, "_BUILD_SCRIPT",
                        tmp_path / "_Docs" / "_Installation" / "build_all_well.sh")
    exc = _root_guard(monkeypatch,
                      "test_the_build_script_requires_only_files_that_exist", tmp_path)
    assert exc is not None, f"a {shape!r} REQUIRED array passed silently"
    assert phrase in str(exc), (
        f"a {shape!r} roster failed, but not for the reason claimed — expected "
        f"{phrase!r} in: {exc}")


# ── frozen-dispatch imports ─────────────────────────────────────────────────
#
# `tests/test_zipper_frozen_dispatch.py` checks that every `--run-*` branch in
# `all_well_launcher._dispatch` imports something that exists. The rule held on
# the base branch, so `scripts/prove_guard.sh` cannot prove it; these are the
# cases, driven against a synthetic launcher.
#
# The third one is the reason this block exists. The guard's first version
# decided "submodule or symbol?" by asking whether the submodule file existed,
# which made a *moved* submodule indistinguishable from a symbol import — so it
# recorded the parent package, found that the parent exists, and passed. It
# survived four mutations and fell to the fifth.

_FAKE_LAUNCHER_HEAD = '''import sys


def _dispatch() -> None:
'''

DISPATCH_IMPORT_BAD = {
    # A submodule that does not exist under a package that does — the shape a
    # move inside the tree leaves behind.
    "gone_submodule": '''    if len(sys.argv) > 1 and sys.argv[1] == "--run-zipper":
        from pipeline import zipper_that_moved_away
        zipper_that_moved_away.main()
        return
''',
    # A module that does not exist under a package that does, imported plainly.
    "gone_dotted_module": '''    if len(sys.argv) > 1 and sys.argv[1] == "--run-zipper":
        import pipeline.zipper_that_moved_away
        pipeline.zipper_that_moved_away.main()
        return
''',
    # A symbol that does not exist inside a module that does.
    "gone_symbol": '''    if len(sys.argv) > 1 and sys.argv[1] == "--run-zipper":
        from pipeline.well_plate_zipper import no_such_entry
        no_such_entry()
        return
''',
}

DISPATCH_IMPORT_GOOD = {
    # A real first-party submodule import.
    "real_submodule": '''    if len(sys.argv) > 1 and sys.argv[1] == "--run-zipper":
        from pipeline import well_plate_zipper
        well_plate_zipper.main()
        return
''',
    # Stdlib, which the check is not entitled to judge — `importlib.util` read as
    # a missing submodule of the first-party `util` package is what made the
    # domain of this predicate explicit.
    "stdlib_lookalike": '''    if len(sys.argv) > 1 and sys.argv[1] == "--run-zipper":
        import importlib.util
        from pipeline import well_plate_zipper
        well_plate_zipper.main()
        return
''',
    # A symbol (not a submodule) out of a real first-party module.
    "real_symbol": '''    if len(sys.argv) > 1 and sys.argv[1] == "--run-zipper":
        from util.frozen_io import ensure_std_streams
        from pipeline import well_plate_zipper
        ensure_std_streams()
        well_plate_zipper.main()
        return
''',
}


def _dispatch_offenders(monkeypatch, tmp_path: Path, body: str) -> dict:
    """Run the guard's collector over a synthetic launcher and return what fails.

    The synthetic launcher is written into `tmp_path`, but `REPO_ROOT` stays the
    real one: the rule is "does this import resolve *against this repository*",
    and pointing it at an empty tree would make every import unresolvable and
    every case pass for the wrong reason.
    """
    import importlib

    module = importlib.import_module("tests.test_zipper_frozen_dispatch")
    fake = _write(tmp_path, "all_well_launcher.py", _FAKE_LAUNCHER_HEAD + body)
    real_root = module.REPO_ROOT

    class _Root:
        """Hands back the synthetic launcher, everything else the real tree."""

        def __truediv__(self, other):
            return fake if other == "all_well_launcher.py" else real_root / other

        def joinpath(self, *parts):
            return real_root.joinpath(*parts)

        def iterdir(self):
            return real_root.iterdir()

        def glob(self, pat):
            return real_root.glob(pat)

    monkeypatch.setattr(module, "REPO_ROOT", _Root(), raising=False)
    return {s: sorted(m for m in mods if not module._resolves(m))
            for s, mods in module._dispatch_imports().items()}


@pytest.mark.parametrize("shape", sorted(DISPATCH_IMPORT_BAD))
def test_dispatch_import_guard_catches_an_import_that_cannot_resolve(
        tmp_path, monkeypatch, shape):
    broken = _dispatch_offenders(monkeypatch, tmp_path, DISPATCH_IMPORT_BAD[shape])
    assert any(v for v in broken.values()), (
        f"the {shape!r} dispatch import resolved against the tree, so a frozen "
        f"run would die on ModuleNotFoundError with nothing to have warned: {broken}")


@pytest.mark.parametrize("shape", sorted(DISPATCH_IMPORT_GOOD))
def test_dispatch_import_guard_clears_a_working_dispatch(tmp_path, monkeypatch, shape):
    broken = _dispatch_offenders(monkeypatch, tmp_path, DISPATCH_IMPORT_GOOD[shape])
    offenders = {k: v for k, v in broken.items() if v}
    assert not offenders, f"the {shape!r} dispatch was wrongly flagged: {offenders}"


def test_the_zipper_branch_is_pinned_by_name_not_only_by_resolution(
        tmp_path, monkeypatch):
    """The resolution check has one blind spot, and a second assertion covers it.

    `import WellPlateZipper` — the exact line the move left stale — cannot be
    caught by asking whether the import resolves: once the file leaves the root,
    `WellPlateZipper` is no longer a first-party top-level name, and a vanished
    first-party name is indistinguishable from a third-party one that simply is
    not installed here. Widening the check to flag every unknown top-level import
    would flag `PySide6` and `numpy` too.

    So the `--run-zipper` branch is *also* pinned positively: it must import
    something named `well_plate_zipper`. That is what actually fires on the stale
    line, and this is the case proving it does.
    """
    import importlib

    module = importlib.import_module("tests.test_zipper_frozen_dispatch")
    stale = '''    if len(sys.argv) > 1 and sys.argv[1] == "--run-zipper":
        import WellPlateZipper
        WellPlateZipper.main()
        return
'''
    broken = _dispatch_offenders(monkeypatch, tmp_path, stale)
    assert not any(v for v in broken.values()), (
        "the resolution check reported the stale root import — if it can now see "
        "a vanished top-level name, this case and the docstring above are out of "
        "date, and the second assertion may no longer be needed")

    # The assertion that does catch it, run over the same synthetic launcher.
    fake = _write(tmp_path, "all_well_launcher.py", _FAKE_LAUNCHER_HEAD + stale)
    real_root = module.REPO_ROOT

    class _Root:
        def __truediv__(self, other):
            return fake if other == "all_well_launcher.py" else real_root / other

        def joinpath(self, *parts):
            return real_root.joinpath(*parts)

        def iterdir(self):
            return real_root.iterdir()

        def glob(self, pat):
            return real_root.glob(pat)

    monkeypatch.setattr(module, "REPO_ROOT", _Root(), raising=False)
    named = module._dispatch_imports()["--run-zipper"]
    assert not any(m.endswith("well_plate_zipper") for m in named), (
        f"the stale branch imports {named}, which already names the zipper — "
        "this case is no longer reproducing the shape it was written for")


# ── the spec's own imports ──────────────────────────────────────────────────
#
# `tests/test_spec_ships_every_first_party_module.py` gained a check over the
# imports the spec makes, after a stale `import theme` shipped in it: PyInstaller
# executes the spec as Python, so the import aborts the build — but only for a
# build that takes the branch it sits in (`ALLWELL_THEME=<name>`), which is why
# the default build stayed green and nothing said a word.
#
# Its first version copied a "skip anything not first-party" filter from the
# dispatch guard, which made it blind to exactly that line: a module that has
# *gone* is not a first-party name either. Both mutations passed. The default is
# now inverted — not stdlib and not on a short allowlist means it must resolve
# here — and these are the cases.

SPEC_IMPORT_BAD = {
    # The line that shipped.
    "gone_root_module": "import theme as _thememod\n",
    # A first-party package that moved.
    "gone_package": "from build.profile_build import compute_exclusions\n",
    # A third-party import nobody declared.
    "undeclared_third_party": "import numpy\n",
}

SPEC_IMPORT_GOOD = {
    "stdlib": "import importlib.util\n",
    "allowlisted_external": "from PyInstaller.utils.hooks import collect_all\n",
    "real_first_party_symbol": "from scripts.profile_build import bundle_name\n",
    "real_first_party_submodule": "from ui import theme as _thememod\n",
}


def _spec_import_offenders(monkeypatch, tmp_path: Path, line: str):
    """Run the spec guard's import collector over a synthetic spec."""
    import importlib

    module = importlib.import_module(
        "tests.test_spec_ships_every_first_party_module")
    fake = _write(tmp_path, "all_well.spec", line)
    monkeypatch.setattr(module, "SPEC", fake, raising=False)
    return [(ln, m) for ln, m in module._spec_repo_imports()
            if not module._is_module(m)]


@pytest.mark.parametrize("shape", sorted(SPEC_IMPORT_BAD))
def test_spec_import_guard_catches_an_import_that_cannot_resolve(
        tmp_path, monkeypatch, shape):
    offenders = _spec_import_offenders(monkeypatch, tmp_path, SPEC_IMPORT_BAD[shape])
    assert offenders, (
        f"the {shape!r} spec import resolved, so PyInstaller would abort while "
        "executing the spec with nothing here to have warned")


@pytest.mark.parametrize("shape", sorted(SPEC_IMPORT_GOOD))
def test_spec_import_guard_clears_a_legitimate_import(tmp_path, monkeypatch, shape):
    offenders = _spec_import_offenders(monkeypatch, tmp_path, SPEC_IMPORT_GOOD[shape])
    assert not offenders, f"the {shape!r} spec import was wrongly flagged: {offenders}"


# ── the launcher dispatches to the module it imported ───────────────────────
#
# Importing the zipper is not dispatching to it. A branch that imports
# `well_plate_zipper` and then calls `process_microscopy.main()` passed every
# import-side assertion; a frozen grouping run would start a pipeline run
# instead, which looks like work happening rather than like a failure.

DISPATCH_CALL_BAD = {
    "calls_the_wrong_module": '''    if len(sys.argv) > 1 and sys.argv[1] == "--run-zipper":
        from pipeline import well_plate_zipper
        import process_microscopy
        process_microscopy.main()
        return
''',
    "calls_nothing": '''    if len(sys.argv) > 1 and sys.argv[1] == "--run-zipper":
        from pipeline import well_plate_zipper
        return
''',
}


def _dispatch_calls(monkeypatch, tmp_path: Path, body: str) -> dict:
    import importlib

    module = importlib.import_module("tests.test_zipper_frozen_dispatch")
    fake = _write(tmp_path, "all_well_launcher.py", _FAKE_LAUNCHER_HEAD + body)
    real_root = module.REPO_ROOT

    class _Root:
        def __truediv__(self, other):
            return fake if other == "all_well_launcher.py" else real_root / other

        def joinpath(self, *parts):
            return real_root.joinpath(*parts)

        def iterdir(self):
            return real_root.iterdir()

        def glob(self, pat):
            return real_root.glob(pat)

    monkeypatch.setattr(module, "REPO_ROOT", _Root(), raising=False)
    return module._dispatch_main_calls()


@pytest.mark.parametrize("shape", sorted(DISPATCH_CALL_BAD))
def test_dispatch_call_guard_catches_a_branch_that_runs_the_wrong_thing(
        tmp_path, monkeypatch, shape):
    called = _dispatch_calls(monkeypatch, tmp_path, DISPATCH_CALL_BAD[shape])
    zipper_calls = [n for n in called.get("--run-zipper", [])
                    if "well_plate_zipper" in n]
    assert not zipper_calls, (
        f"the {shape!r} branch reads as dispatching to the zipper when it does "
        f"not: {called}")


def test_dispatch_call_guard_clears_a_correct_branch(tmp_path, monkeypatch):
    called = _dispatch_calls(monkeypatch, tmp_path, DISPATCH_IMPORT_GOOD["real_submodule"])
    assert any("well_plate_zipper" in n for n in called.get("--run-zipper", [])), (
        f"a correct dispatch was not recognised: {called}")


# ── the structural-placement guards ─────────────────────────────────────────
#
# The five guards this branch added were each proved by mutating HEAD, which is
# the right proof at the time and the wrong one afterwards: once the fix merges
# the rule holds on the base for ever, so that proof can never be re-run. These
# are the durable half — a synthetic tree carrying the violation, and the same
# tree without it.


def _run_placement_scan(monkeypatch, root: Path, module_name: str, test_name: str,
                        extra: dict | None = None):
    """Aim a `python_sources`-driven guard at a synthetic tree."""
    files = sorted(p for p in root.rglob("*.py") if "__pycache__" not in p.parts)
    return _run_rooted_scan(
        monkeypatch, module_name, test_name, root,
        extra={"python_sources": lambda **kw: files,
               # `parse_source` rather than a direct `ast.parse` of the file: each
               # synthetic tree lives in its own `tmp_path`, so nothing is shared
               # between cases and the cache costs nothing — and
               # `test_the_fast_lane_stays_fast` forbids a guard reading and
               # parsing a file itself, without knowing these are one-offs.
               "parse_source": parse_source,
               **(extra or {})})


#: Every shape that reaches into another pane's module. The plain import is the
#: one the guard was written for; the rest are the forms that hid from the
#: *textual* sweeps on this branch — a parenthesised multi-line import is what
#: slipped past the separator lift, and a function-local one is what the
#: `analyze/seg_params.py` NamedPageStack import actually was.
CROSS_PANE_VIOLATIONS = {
    "module_scope": "from review.core.thing import Thing\n",
    "parenthesised": "from review.core.thing import (\n    Thing,\n)\n",
    "function_local": "def build():\n    from review.core.thing import Thing\n    return Thing\n",
    "plain_import": "import review.core.thing\n",
    "aliased": "from review.core.thing import Thing as _T\n",
}


@pytest.mark.parametrize("shape", sorted(CROSS_PANE_VIOLATIONS))
def test_placement_guard_catches_a_cross_pane_import(tmp_path, monkeypatch, shape):
    """`datasets/` reaching into `review/` must fire, in every import shape."""
    (tmp_path / "review" / "core").mkdir(parents=True)
    (tmp_path / "review" / "core" / "thing.py").write_text("Thing = 1\n", encoding="utf-8")
    (tmp_path / "datasets").mkdir()
    (tmp_path / "datasets" / "tool.py").write_text(
        CROSS_PANE_VIOLATIONS[shape], encoding="utf-8")

    exc = _run_placement_scan(
        monkeypatch, tmp_path, "tests.test_a_module_lives_at_its_widest_use",
        "test_no_module_inside_a_pane_is_imported_from_outside_it",
        extra={"ALLOWED": {}, "PANE_ENTRY_POINTS": {}})
    assert exc is not None, f"the {shape} shape was not caught"
    assert "review/core/thing.py" in str(exc), str(exc)


def test_placement_guard_clears_a_pane_importing_itself(tmp_path, monkeypatch):
    """A module reaching its own pane's sibling is not a crossing."""
    (tmp_path / "review" / "core").mkdir(parents=True)
    (tmp_path / "review" / "core" / "thing.py").write_text("Thing = 1\n", encoding="utf-8")
    (tmp_path / "review" / "user.py").write_text(
        "from review.core.thing import Thing\n", encoding="utf-8")

    exc = _run_placement_scan(
        monkeypatch, tmp_path, "tests.test_a_module_lives_at_its_widest_use",
        "test_no_module_inside_a_pane_is_imported_from_outside_it",
        extra={"ALLOWED": {}, "PANE_ENTRY_POINTS": {}})
    assert exc is None, f"a pane importing itself was wrongly reported: {exc}"


#: `from X import name` where X does not define `name`. The parenthesised form
#: is the one that shipped broken on this branch and survived `ruff`, the whole
#: guard family and every targeted file — the fast lane found it at collection.
UNRESOLVED_IMPORT_VIOLATIONS = {
    "module_scope": "from pkg.mod import gone\n",
    "parenthesised": "from pkg.mod import (\n    here,\n    gone,\n)\n",
    "aliased": "from pkg.mod import gone as _g\n",
    "function_local": "def f():\n    from pkg.mod import gone\n",
}


@pytest.mark.parametrize("shape", sorted(UNRESOLVED_IMPORT_VIOLATIONS))
def test_import_resolution_guard_catches_a_departed_symbol(tmp_path, monkeypatch, shape):
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "__init__.py").write_text("", encoding="utf-8")
    (tmp_path / "pkg" / "mod.py").write_text("here = 1\n", encoding="utf-8")
    (tmp_path / "user.py").write_text(
        UNRESOLVED_IMPORT_VIOLATIONS[shape], encoding="utf-8")

    exc = _run_placement_scan(
        monkeypatch, tmp_path, "tests.test_first_party_imports_resolve",
        "test_every_first_party_import_names_something_that_exists",
        extra={"_FIRST_PARTY": {"pkg", "user"}})
    assert exc is not None, f"the {shape} shape was not caught"
    assert "`gone`" in str(exc) and "pkg.mod" in str(exc), str(exc)


def test_import_resolution_guard_clears_a_module_that_serves_names_dynamically(
        tmp_path, monkeypatch):
    """A module-scope `__getattr__` can serve any name, so it must not accuse.

    This is the fail-closed half, and it is the half that decides whether the
    guard is usable: `review/__init__.py` serves `ReviewApp` through exactly
    this mechanism.
    """
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "__init__.py").write_text("", encoding="utf-8")
    (tmp_path / "pkg" / "mod.py").write_text(
        "def __getattr__(name):\n    return 1\n", encoding="utf-8")
    (tmp_path / "user.py").write_text("from pkg.mod import anything\n", encoding="utf-8")

    exc = _run_placement_scan(
        monkeypatch, tmp_path, "tests.test_first_party_imports_resolve",
        "test_every_first_party_import_names_something_that_exists",
        extra={"_FIRST_PARTY": {"pkg", "user"}})
    assert exc is None, f"a dynamic module was wrongly accused: {exc}"


#: The module-object spelling of the same fact: the import resolves (the module
#: is still there) and only the attribute read off it is gone. Four call sites
#: in four files shipped this way when `selections_model` was split, past `ruff`,
#: past the guard family, and past the name-by-name half of the import guard.
MODULE_ATTR_VIOLATIONS = {
    "module_scope": "from pkg import mod\nmod.gone()\n",
    "aliased": "from pkg import mod as _m\n_m.gone()\n",
    "function_local": "def f():\n    from pkg import mod as _m\n    return _m.gone()\n",
    "private_name": "from pkg import mod as _m\n_m._gone()\n",
    # `import pkg.mod as alias` — the spelling the guard's first version did not
    # scan at all, worth 26 unchecked reads across 8 first-party sites.
    "import_as": "import pkg.mod as _m\n_m.gone()\n",
    # The same module imported under the same alias in several functions is this
    # repository's dominant lazy-import idiom (`services/remote_runner.py` binds
    # `run_journal` six times). The guard's first version dropped every
    # multi-bound alias and so walked past exactly this.
    "consistent_multi_binding": (
        "def a():\n    from pkg import mod as _m\n    return _m.here()\n"
        "def b():\n    from pkg import mod as _m\n    return _m.gone()\n"),
}


@pytest.mark.parametrize("shape", sorted(MODULE_ATTR_VIOLATIONS))
def test_module_attribute_guard_catches_a_departed_symbol(tmp_path, monkeypatch, shape):
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "__init__.py").write_text("", encoding="utf-8")
    (tmp_path / "pkg" / "mod.py").write_text("def here():\n    return 1\n", encoding="utf-8")
    (tmp_path / "user.py").write_text(
        MODULE_ATTR_VIOLATIONS[shape], encoding="utf-8")

    exc = _run_placement_scan(
        monkeypatch, tmp_path, "tests.test_first_party_imports_resolve",
        "test_every_module_attribute_resolves",
        extra={"_FIRST_PARTY": {"pkg", "user"}})
    assert exc is not None, f"the {shape} shape was not caught"
    assert "pkg.mod" in str(exc), str(exc)


def test_module_attribute_guard_clears_a_name_that_means_two_modules(
        tmp_path, monkeypatch):
    """The fail-closed half, and the one that decides whether the guard is usable.

    `review/features/stats/controller.py` binds `_st` to `scipy.stats` in one
    function and to `review.domain.stats_tests` in another. The scan has no
    notion of scope, so a name bound more than once has to be skipped — reading
    the second module's definitions against the first module's call sites
    accused four scipy functions of not existing, which is how this case was
    found.
    """
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "__init__.py").write_text("", encoding="utf-8")
    (tmp_path / "pkg" / "mod.py").write_text("def here():\n    return 1\n", encoding="utf-8")
    (tmp_path / "user.py").write_text(
        "def a():\n"
        "    import math as _m\n"
        "    return _m.sqrt(4)\n"
        "def b():\n"
        "    from pkg import mod as _m\n"
        "    return _m.here()\n",
        encoding="utf-8")

    exc = _run_placement_scan(
        monkeypatch, tmp_path, "tests.test_first_party_imports_resolve",
        "test_every_module_attribute_resolves",
        extra={"_FIRST_PARTY": {"pkg", "user"}})
    assert exc is None, f"a twice-bound alias was wrongly accused: {exc}"


#: Ways a module binds a name at module scope. The seam guard holding
#: `domain/selections_format.py` apart from `review/domain/selections_model.py`
#: collected only `def`/`class` in its first version and only
#: `def`/`class`/`Assign`/`AnnAssign` in its second — a reviewer got the last
#: three of these past it in one pass, which is CLAUDE.md §7.5 #2 twice over:
#: a guard hardened against the one case someone named is hardened against one
#: case. The last entry is what must NOT be collected, since a name bound
#: inside a `def` is that function's, not the module's.
MODULE_SCOPE_BINDINGS = {
    "plain_assign": ("SCHEMA_VERSION = 3\n", True),
    "annotated_assign": ("SCHEMA_VERSION: int = 3\n", True),
    "tuple_target": ("SCHEMA_VERSION, _unused = 3, 0\n", True),
    "starred_target": ("SCHEMA_VERSION, *_rest = (3, 0)\n", True),
    "for_target": ("for SCHEMA_VERSION in (3,):\n    pass\n", True),
    "nested_in_if": ("if True:\n    SCHEMA_VERSION = 3\n", True),
    "nested_def": ("if True:\n    def SCHEMA_VERSION():\n        return 3\n", True),
    "with_target": ("import contextlib\n"
                    "with contextlib.suppress(Exception) as SCHEMA_VERSION:\n"
                    "    pass\n", True),
    "except_target": ("try:\n    pass\nexcept Exception as SCHEMA_VERSION:\n"
                      "    pass\n", True),
    "augmented": ("SCHEMA_VERSION = 1\nSCHEMA_VERSION += 2\n", True),
    # Not module scope, and collecting it would accuse two modules of sharing a
    # name because each happens to have a local called `wells`.
    "function_local": ("def f():\n    SCHEMA_VERSION = 3\n    return SCHEMA_VERSION\n",
                       False),
    # Not a definition at all: Review's half *imports* well_rank and
    # _clean_wells, which is the borrow the seam guard exists to bless.
    "import_is_not_a_definition": ("from json import dumps as SCHEMA_VERSION\n", False),
}


@pytest.mark.parametrize("shape", sorted(MODULE_SCOPE_BINDINGS))
def test_the_seam_guard_sees_every_module_scope_binding(tmp_path, monkeypatch, shape):
    from tests import test_selections_format_is_shared as seam

    source, should_see = MODULE_SCOPE_BINDINGS[shape]
    (tmp_path / "mod.py").write_text(source, encoding="utf-8")
    monkeypatch.setattr(seam, "REPO_ROOT", tmp_path)

    seen = "SCHEMA_VERSION" in seam._module_level_names("mod.py")
    assert seen is should_see, (
        f"the {shape} shape: the scan "
        f"{'missed' if should_see else 'wrongly collected'} SCHEMA_VERSION")


#: A path assembled from several literals where only the basename followed the
#: file. The `.txt` case is the one the first version of the guard could not
#: see at all, because it only inspected chains ending in `.py`.
SPLIT_PATH_VIOLATIONS = {
    "python_module": ('from pathlib import Path\n'
                      'p = Path("/x") / "scripts" / "mover.py"\n'),
    "data_file": ('from pathlib import Path\n'
                  'p = Path("/x") / "_Docs" / "manifest.txt"\n'),
    "three_segments": ('from pathlib import Path\n'
                       'p = Path("/x") / "a" / "b" / "mover.py"\n'),
}


@pytest.mark.parametrize("shape", sorted(SPLIT_PATH_VIOLATIONS))
def test_split_literal_guard_catches_a_stale_directory(tmp_path, monkeypatch, shape):
    (tmp_path / "services").mkdir()
    (tmp_path / "services" / "mover.py").write_text("", encoding="utf-8")
    (tmp_path / "manifest.txt").write_text("", encoding="utf-8")
    (tmp_path / "user.py").write_text(SPLIT_PATH_VIOLATIONS[shape], encoding="utf-8")

    exc = _run_placement_scan(
        monkeypatch, tmp_path, "tests.test_split_literal_paths_resolve",
        "test_a_path_written_as_several_literals_still_exists",
        extra={"_EXTRA_SOURCES": ()})
    assert exc is not None, f"the {shape} shape was not caught"
    assert "user.py" in str(exc), str(exc)


def test_split_literal_guard_clears_a_path_that_is_not_a_repository_file(
        tmp_path, monkeypatch):
    """A basename that names nothing here is not a claim about this repository.

    The premise keeps the guard quiet on remote paths and temp directories; a
    basename it cannot find is one it knows nothing about.
    """
    (tmp_path / "user.py").write_text(
        'from pathlib import Path\np = Path("~") / "allwell" / "not_here.txt"\n',
        encoding="utf-8")

    exc = _run_placement_scan(
        monkeypatch, tmp_path, "tests.test_split_literal_paths_resolve",
        "test_a_path_written_as_several_literals_still_exists",
        extra={"_EXTRA_SOURCES": ()})
    assert exc is None, f"a non-repository path was wrongly accused: {exc}"


# ── the focus column's comparability claim ──────────────────────────────────

FOCUS_CLAIM_VIOLATIONS = {
    # The wording that actually shipped, in four tooltips at once. A guard
    # built as a list of banned phrases passes this, which is why the rule is
    # positional instead.
    "tooltip": ('def build(w):\n'
                '    w.setToolTip(\n'
                '        "Adds a per-cell focus column. It is comparable "\n'
                '        "between cells, fields, wells and plates.")\n'),
    # The manual's form of it.
    "manual": ('def build(w):\n'
               '    w.setToolTip("Find an out-of-focus cut once for your "\n'
               '                 "microscope; the same for every plate taken "\n'
               '                 "the same way.")\n'),
    # A module docstring, which is where the retraction did reach once and
    # then stopped.
    "docstring": '"""The focus cut. It depends on the microscope, not the plate."""\n',
    # A comment block, which no string-constant walk would see.
    "comment": ('# Per-cell focus, comparable between plates, so one cut\n'
                '# serves the whole instrument.\n'
                'X = 1\n'),
}


@pytest.mark.parametrize("shape", sorted(FOCUS_CLAIM_VIOLATIONS))
def test_focus_claim_guard_catches_an_unqualified_claim(tmp_path, monkeypatch, shape):
    bad = _write(tmp_path, "bad_focus_claim.py", FOCUS_CLAIM_VIOLATIONS[shape])
    exc = _run_scan(
        monkeypatch, "tests.test_focus_claims_stay_measured",
        "test_no_source_file_claims_comparability_without_the_clipping_caveat",
        [bad])
    assert exc is not None, f"the {shape} focus claim went uncaught"
    assert "bad_focus_claim.py" in str(exc)


FOCUS_CLAIM_CLEARED = {
    # The claim with its caveat is the sentence this repository wants to write.
    "qualified": ('def build(w):\n'
                  '    w.setToolTip("Per-cell focus is comparable between "\n'
                  '                 "plates. Clipping is the exception: a "\n'
                  '                 "saturated frame reads sharper.")\n'),
    # The caveat may land in the next block -- a docstring routinely states
    # the claim in one paragraph and qualifies it in the next.
    "caveat_next_block": ('"""Focus, comparable between plates."""\n'
                          '# Saturation is the exception.\n'
                          'X = 1\n'),
    # A line-wrapped caveat is still a caveat. The guard's own first draft
    # missed this and reported a clean file as an offender.
    "wrapped_caveat": ('def build(w):\n'
                       '    w.setToolTip("Out-of-focus cuts carry between "\n'
                       '                 "plates, exposure\\n"\n'
                       '                 "permitting.")\n'),
    # "focus" alone is not this subject: a shared focus TIMEPOINT is
    # "comparable across tabs" and has nothing to do with the metric.
    "focus_timepoint": ('# Shared focus timepoint, stored as hours so it is\n'
                        '# comparable across tabs.\n'
                        'focus_timepoint = None\n'),
}


@pytest.mark.parametrize("shape", sorted(FOCUS_CLAIM_CLEARED))
def test_focus_claim_guard_clears_what_it_should(tmp_path, monkeypatch, shape):
    good = _write(tmp_path, "good_focus_claim.py", FOCUS_CLAIM_CLEARED[shape])
    assert _run_scan(
        monkeypatch, "tests.test_focus_claims_stay_measured",
        "test_no_source_file_claims_comparability_without_the_clipping_caveat",
        [good]) is None, f"the {shape} case was wrongly flagged"


# ── facade consumer scan ────────────────────────────────────────────────────
#
# `tests/_facade_scan.consumers_of` decides which names a facade still has to
# carry. An import-only version of it once reported eleven remote-runner
# re-exports as unused while a test still cleared `rr._transit_refused`
# through the module. Each access form below must be seen; dropping any one
# from the scan reopens that hole.

FACADE_REACHES = {
    "from_import": "from services.remote_runner import _target\n",
    "aliased_attribute": ("import services.remote_runner as rr\n"
                          "rr._target.clear()\n"),
    "from_package_attribute": ("from services import remote_runner\n"
                               "remote_runner._target = 1\n"),
    "dotted_attribute": ("import services.remote_runner\n"
                         "services.remote_runner._target()\n"),
    "named_setattr": ("import services.remote_runner as rr\n"
                      "def test(monkeypatch):\n"
                      "    monkeypatch.setattr(rr, '_target', None)\n"),
    "patch_object": ("from unittest.mock import patch\n"
                     "from services import remote_runner as RR\n"
                     "with patch.object(RR, '_target'):\n"
                     "    pass\n"),
    "string_target": ("from unittest.mock import patch\n"
                      "with patch('services.remote_runner._target'):\n"
                      "    pass\n"),
    "import_module": ("import importlib\n"
                      "m = importlib.import_module('services.remote_runner')\n"
                      "m._target\n"),
    # Reaches `_target` and walks on: how forty patches of
    # `"services.remote_runner.subprocess.run"` went unseen by the scan.
    "deep_string_target": ("def test(monkeypatch):\n"
                           "    monkeypatch.setattr("
                           "'services.remote_runner._target.run', None)\n"),
}


# The review of #946 (finding 4) added the next three: inline import_module,
# and relative imports from inside the facade's own package, which
# `qc/`, `crop/` and `batch_export/` already use.
FACADE_REACHES.update({
    "inline_import_module": ("import importlib\n"
                             "importlib.import_module('services.remote_runner')._target\n"),
})

#: Written inside the facade's own package, as `services/probe.py`.
FACADE_RELATIVE_REACHES = {
    "relative_from_import": "from .remote_runner import _target\n",
    "relative_package_alias": ("from . import remote_runner as rr\n"
                               "rr._target()\n"),
}


@pytest.mark.parametrize("shape", sorted(FACADE_REACHES))
def test_facade_scan_sees_every_access_form(tmp_path, shape):
    from tests._facade_scan import consumers_of
    path = _write(tmp_path, "reach.py", FACADE_REACHES[shape])
    users = consumers_of("services.remote_runner", [path])
    assert "_target" in users, f"the {shape} reach was not seen: {users}"


@pytest.mark.parametrize("shape", sorted(FACADE_RELATIVE_REACHES))
def test_facade_scan_resolves_relative_imports(tmp_path, shape):
    from tests._facade_scan import consumers_of
    path = _write(tmp_path, "services/probe.py", FACADE_RELATIVE_REACHES[shape])
    users = consumers_of("services.remote_runner", [path], root=tmp_path)
    assert "_target" in users, f"the {shape} reach was not seen: {users}"


def test_a_relative_import_of_another_module_is_not_a_reach(tmp_path):
    from tests._facade_scan import consumers_of
    path = _write(tmp_path, "pipeline/probe.py", "from .remote_runner import _target\n")
    users = consumers_of("services.remote_runner", [path], root=tmp_path)
    assert "_target" not in users


def test_module_level_names_reads_conditional_imports(tmp_path):
    from tests._facade_scan import module_level_names
    path = _write(tmp_path, "facade.py",
                  "try:\n    from owner import fast\nexcept ImportError:\n"
                  "    from owner import slow as fast\n"
                  "if True:\n    from owner import other\n")
    assert module_level_names(path) == {"fast": "import", "other": "import"}


def test_a_one_word_string_is_not_a_read_of_a_reexport(tmp_path):
    """Any string that parsed as a bare name counted as the module reading it,
    so a dead re-export that also appeared in a log message or a dict key was
    never reported. String annotations and __all__ still count."""
    from tests._facade_scan import reexports
    path = _write(tmp_path, "facade.py",
                  "from __future__ import annotations\n"
                  "from owner import dead, annotated, listed\n"
                  "__all__ = ['listed']\n"
                  "LOG = 'dead'\n"
                  "def f(x: 'annotated') -> None:\n    pass\n")
    assert reexports(path) == {"dead"}


FACADE_NON_REACHES = {
    "other_module_attribute": ("import services.remote_transport as rr\n"
                               "rr._target.clear()\n"),
    "prefix_named_module": ("from unittest.mock import patch\n"
                            "with patch('services.remote_runner_extra._target'):\n"
                            "    pass\n"),
    "setattr_on_other_object": ("def test(monkeypatch, obj):\n"
                                "    monkeypatch.setattr(obj, '_target', 1)\n"),
}


@pytest.mark.parametrize("shape", sorted(FACADE_NON_REACHES))
def test_facade_scan_clears_what_is_not_a_reach(tmp_path, shape):
    from tests._facade_scan import consumers_of
    path = _write(tmp_path, "not_reach.py", FACADE_NON_REACHES[shape])
    users = consumers_of("services.remote_runner", [path])
    assert "_target" not in users, f"the {shape} case was wrongly counted"


# ── total allowlisted complexity ────────────────────────────────────────────
#
# The per-function ratchet stops a new function crossing CC 40 but let an
# allowlisted one grow without limit. The total-debt ceiling is what notices
# an existing debt function gaining a branch, and its not-slack twin is what
# stops a decomposition's saving being spent later.

def _scores_shifted(module, delta: int):
    real = module._functions_over_threshold()
    victim = sorted(module.ALLOWLIST)[0]
    shifted = dict(real)
    shifted[victim] = real[victim] + delta
    return lambda: shifted


def test_total_cc_guard_catches_an_allowlisted_function_growing(monkeypatch):
    module = importlib.import_module("tests.test_complexity_ratchet")
    monkeypatch.setattr(module, "_functions_over_threshold", _scores_shifted(module, +1))
    with pytest.raises(AssertionError, match="grew from"):
        module.test_total_allowlisted_complexity_does_not_grow()


def test_total_cc_guard_catches_an_unbanked_saving(monkeypatch):
    module = importlib.import_module("tests.test_complexity_ratchet")
    monkeypatch.setattr(module, "_functions_over_threshold", _scores_shifted(module, -1))
    with pytest.raises(AssertionError, match="lower"):
        module.test_complexity_debt_budget_is_not_slack()


def test_total_cc_guard_clears_the_real_tree():
    module = importlib.import_module("tests.test_complexity_ratchet")
    module.test_total_allowlisted_complexity_does_not_grow()
    module.test_complexity_debt_budget_is_not_slack()


# ── Qt subclasses live at module scope ──────────────────────────────────────

QT_LOCAL_CLASS_VIOLATIONS = {
    # The shape that kept every closed ReviewApp alive (Home notes).
    "builder_local_widget": ("from PySide6.QtWidgets import QPlainTextEdit\n"
                             "def build(ctx, frame):\n"
                             "    class _Notes(QPlainTextEdit):\n"
                             "        def focusOutEvent(self, e):\n"
                             "            ctx.save()\n"
                             "    return _Notes(frame)\n"),
    "method_local_filter": ("from PySide6.QtCore import QObject\n"
                            "class Window:\n"
                            "    def install(self):\n"
                            "        class _Sync(QObject):\n"
                            "            pass\n"
                            "        return _Sync()\n"),
    "module_attribute_base": ("from PySide6 import QtWidgets\n"
                              "def build():\n"
                              "    class _W(QtWidgets.QWidget):\n"
                              "        pass\n"),
}


@pytest.mark.parametrize("shape", sorted(QT_LOCAL_CLASS_VIOLATIONS))
def test_qt_local_class_guard_catches_a_function_local_subclass(
        tmp_path, monkeypatch, shape):
    bad = _write(tmp_path, "bad_qt_local.py", QT_LOCAL_CLASS_VIOLATIONS[shape])
    exc = _run_scan(monkeypatch, "tests.test_qt_subclasses_live_at_module_scope",
                    "test_no_qt_subclass_is_declared_inside_a_function", [bad])
    assert exc is not None, f"the {shape} case slipped past"


QT_LOCAL_CLASS_CLEAN = {
    "module_scope_widget": ("from PySide6.QtWidgets import QPlainTextEdit\n"
                            "class _Notes(QPlainTextEdit):\n"
                            "    def __init__(self, ctx, parent):\n"
                            "        super().__init__(parent)\n"
                            "        self._ctx = ctx\n"),
    "function_local_plain_class": ("import logging\n"
                                   "def capture():\n"
                                   "    class _Collect(logging.Handler):\n"
                                   "        pass\n"),
}


@pytest.mark.parametrize("shape", sorted(QT_LOCAL_CLASS_CLEAN))
def test_qt_local_class_guard_clears_what_it_should(tmp_path, monkeypatch, shape):
    good = _write(tmp_path, "good_qt_local.py", QT_LOCAL_CLASS_CLEAN[shape])
    assert _run_scan(monkeypatch, "tests.test_qt_subclasses_live_at_module_scope",
                     "test_no_qt_subclass_is_declared_inside_a_function",
                     [good]) is None, f"the {shape} case was wrongly flagged"


# ── a patch reaches the module whose code reads the name ────────────────────

def _inert_patch_tree(tmp_path: Path, test_body: str, extra_app: str = ""):
    _write(tmp_path, "pkg/__init__.py", "")
    owner = _write(tmp_path, "pkg/owner.py", "def is_alive(pid):\n    return True\n")
    facade = _write(tmp_path, "pkg/facade.py",
                    "from pkg.owner import is_alive  # noqa: F401\n")
    app = [owner, facade]
    if extra_app:
        app.append(_write(tmp_path, "pkg/caller.py", extra_app))
    test = _write(tmp_path, "tests/test_synthetic.py", test_body)
    return app, [test]


def _run_inert_patch_guard(monkeypatch, tmp_path, app, tests):
    module = importlib.import_module("tests.test_no_patch_misses_its_target")
    for fn in (module._module_paths, module._reexports_of, module._read_at_call_time):
        fn.cache_clear()
    monkeypatch.setattr(module, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(module, "python_sources", lambda **kw: list(app))
    monkeypatch.setattr(module, "_test_files", lambda: list(tests))
    try:
        module.test_no_test_patches_a_name_its_module_only_re_exports()
    except AssertionError as exc:
        return exc
    finally:
        for fn in (module._module_paths, module._reexports_of, module._read_at_call_time):
            fn.cache_clear()
    return None


INERT_PATCHES = {
    "named_setattr": ("import pkg.facade as fa\n"
                      "def test_x(monkeypatch):\n"
                      "    monkeypatch.setattr(fa, 'is_alive', lambda p: False)\n"),
    "patch_object": ("from unittest.mock import patch\n"
                     "from pkg import facade\n"
                     "def test_x():\n"
                     "    with patch.object(facade, 'is_alive'):\n"
                     "        pass\n"),
    "string_target": ("from unittest.mock import patch\n"
                      "def test_x():\n"
                      "    with patch('pkg.facade.is_alive'):\n"
                      "        pass\n"),
    "attribute_store": ("import pkg.facade as fa\n"
                        "def test_x():\n"
                        "    fa.is_alive = lambda p: False\n"),
}


@pytest.mark.parametrize("shape", sorted(INERT_PATCHES))
def test_inert_patch_guard_catches_a_patch_of_a_bare_re_export(
        tmp_path, monkeypatch, shape):
    app, tests = _inert_patch_tree(tmp_path, INERT_PATCHES[shape])
    assert _run_inert_patch_guard(monkeypatch, tmp_path, app, tests) is not None, (
        f"the {shape} patch of a re-export slipped past")


LIVE_PATCHES = {
    # The owner is patched: its own code reads the name.
    "patch_the_owner": ("import pkg.owner as ow\n"
                        "def test_x(monkeypatch):\n"
                        "    monkeypatch.setattr(ow, 'is_alive', lambda p: False)\n"),
}


@pytest.mark.parametrize("shape", sorted(LIVE_PATCHES))
def test_inert_patch_guard_clears_a_patch_that_reaches_the_code(
        tmp_path, monkeypatch, shape):
    app, tests = _inert_patch_tree(tmp_path, LIVE_PATCHES[shape])
    assert _run_inert_patch_guard(monkeypatch, tmp_path, app, tests) is None


def test_inert_patch_guard_clears_a_re_export_read_at_call_time(tmp_path, monkeypatch):
    """A caller that looks the name up through the facade when it runs makes
    the facade's binding live, so patching it there is real."""
    app, tests = _inert_patch_tree(
        tmp_path, INERT_PATCHES["named_setattr"],
        extra_app=("def check(pid):\n"
                   "    from pkg.facade import is_alive\n"
                   "    return is_alive(pid)\n"))
    assert _run_inert_patch_guard(monkeypatch, tmp_path, app, tests) is None


# ── connected actions are created on the Python side ─────────────────────────
#
# `tests/test_connected_actions_are_owned.py`: an `addAction(text)` result whose
# signal is connected leaks its wrapper after the menu is gone. The rebound
# shape is the one that slipped past the first version, which kept only the last
# binding of each name.

CONNECTED_ACTION_SHAPES = {
    "chained": ("def f(menu):\n"
                "    menu.addAction('x').triggered.connect(lambda: None)\n"),
    "bound": ("def f(menu):\n"
              "    a = menu.addAction('x')\n"
              "    a.triggered.connect(lambda: None)\n"),
    "rebound": ("def f(menu, other):\n"
                "    a = menu.addAction('x')\n"
                "    a.triggered.connect(lambda: None)\n"
                "    a = other.addAction('y')\n"
                "    a.toggled.connect(lambda: None)\n"),
    # The shapes the first version walked past (review of #946, finding 5).
    "attribute_across_methods": ("class W:\n"
                                 "    def build(self, menu):\n"
                                 "        self._act = menu.addAction('x')\n"
                                 "    def wire(self):\n"
                                 "        self._act.triggered.connect(lambda: None)\n"),
    "indexed_signal": ("def f(menu):\n"
                       "    a = menu.addAction('x')\n"
                       "    a.triggered[bool].connect(lambda c: None)\n"),
    "annotated": ("def f(menu):\n"
                  "    a: object = menu.addAction('x')\n"
                  "    a.triggered.connect(lambda: None)\n"),
    "walrus": ("def f(menu):\n"
               "    if (a := menu.addAction('x')):\n"
               "        a.triggered.connect(lambda: None)\n"),
    "handed_to_a_helper": ("def _wire(action):\n"
                           "    action.triggered.connect(lambda: None)\n"
                           "def f(menu):\n"
                           "    _wire(menu.addAction('x'))\n"),
    "bound_then_handed_to_a_helper": ("def _wire(action, cb):\n"
                                      "    action.toggled.connect(cb)\n"
                                      "def f(menu):\n"
                                      "    a = menu.addAction('x')\n"
                                      "    _wire(a, print)\n"),
}

CONNECTED_ACTION_CLEAN = {
    "owned": ("from widgets.owned_action import owned_action\n"
              "def f(menu):\n"
              "    owned_action(menu, 'x').triggered.connect(lambda: None)\n"),
    "slot_overload": ("def f(menu):\n"
                      "    menu.addAction('x', lambda: None)\n"),
    "compared_after_exec": ("def f(menu):\n"
                            "    a = menu.addAction('x')\n"
                            "    return menu.exec() is a\n"),
    "handed_to_a_helper_that_does_not_connect": (
        "def _keep(action, store):\n"
        "    store.append(action)\n"
        "def f(menu, store):\n"
        "    _keep(menu.addAction('x'), store)\n"),
    "attribute_never_connected": ("class W:\n"
                                  "    def build(self, menu):\n"
                                  "        self._act = menu.addAction('x')\n"
                                  "        self._act.setEnabled(False)\n"),
}


@pytest.mark.parametrize("shape", sorted(CONNECTED_ACTION_SHAPES))
def test_the_connected_action_guard_fires(shape):
    import ast as _ast
    from tests.test_connected_actions_are_owned import connected_unowned_actions
    src = CONNECTED_ACTION_SHAPES[shape]
    found = connected_unowned_actions(_ast.parse(src))
    expected = [i for i, line in enumerate(src.splitlines(), 1) if "addAction" in line]
    assert found == expected, f"the {shape} shape reported {found}, not {expected}"


@pytest.mark.parametrize("shape", sorted(CONNECTED_ACTION_CLEAN))
def test_the_connected_action_guard_clears_safe_shapes(shape):
    import ast as _ast
    from tests.test_connected_actions_are_owned import connected_unowned_actions
    assert connected_unowned_actions(_ast.parse(CONNECTED_ACTION_CLEAN[shape])) == []


# ── lazy targets resolve ─────────────────────────────────────────────────────
#
# `tests/test_lazy_targets_resolve.py` reads `lazy` / `lazy_names` calls by
# their strings, literal or held by module-level names; each spelling the
# codebase uses must be seen. A name set inside a function is not a target it
# can resolve, and the resolve test refuses that call.

LAZY_TARGET_SHAPES = {
    "lazy": ("_x = lazy('review.core.lazy', 'gone')\n", ["gone"]),
    "private_lazy": ("_x = _lazy('review.core.lazy', 'gone')\n", ["gone"]),
    "lazy_names": ("a, b = lazy_names('review.core.lazy', 'lazy', 'gone')\n",
                   ["lazy", "gone"]),
    "module_attribute": ("import review.core.lazy as L\n"
                         "_x = L.lazy('review.core.lazy', 'gone')\n", ["gone"]),
    "built_from_variables": ("m = 'review.core.lazy'\n_x = lazy(m, 'gone')\n", ["gone"]),
    "built_with_an_f_string": ("m = 'review.core'\n_x = lazy(f'{m}.lazy', 'gone')\n", ["gone"]),
    "set_inside_a_function": ("def f():\n    m = 'review.core.lazy'\n    return lazy(m, 'gone')\n", []),
    "registry_hook": ("h = lambda: _import_attr('review.core.lazy', 'gone')\n",
                      ["gone"]),
    "registry_projector": ("p = _lazy_projector('review.core.lazy', 'gone', a=1)\n",
                           ["gone"]),
}


@pytest.mark.parametrize("shape", sorted(LAZY_TARGET_SHAPES))
def test_the_lazy_target_scan_sees_each_spelling(shape):
    import ast as _ast
    from tests.test_lazy_targets_resolve import lazy_targets
    src, names = LAZY_TARGET_SHAPES[shape]
    assert [n for _l, _m, n in lazy_targets(_ast.parse(src))] == names


# ── frozen facades ───────────────────────────────────────────────────────────
#
# `tests/test_plotting_facades_are_frozen.py` lets a facade serve a name it
# imports only as a declared re-export, but lets a test patch one the facade
# itself calls (a binding seam). Each consumer below reaches `helper`, which the
# synthetic facade imports from `pkg.owner`; `called` is imported and called.

FROZEN_FACADE_SRC = (
    "from pkg.owner import helper, called\n"
    "def run():\n"
    "    return called()\n"
)

FROZEN_FACADE_REACHES = {
    "from_import": ("from pkg.facade import helper\n", True),
    "attribute_read": ("import pkg.facade as f\nf.helper()\n", True),
    "lazy_target": ("x = lazy('pkg.facade', 'helper')\n", True),
    "patch_of_a_name_it_never_calls": (
        "import pkg.facade as f\n"
        "def test(monkeypatch):\n"
        "    monkeypatch.setattr(f, 'helper', None)\n", True),
    "string_patch_of_a_name_it_never_calls": (
        "p = patch('pkg.facade.helper')\n", True),
    "binding_seam_patch": (
        "import pkg.facade as f\n"
        "def test(monkeypatch):\n"
        "    monkeypatch.setattr(f, 'called', None)\n", False),
    "binding_seam_string_patch": ("p = patch('pkg.facade.called')\n", False),
    "from_the_owner": ("from pkg.owner import helper\n", False),
}


@pytest.mark.parametrize("shape", sorted(FROZEN_FACADE_REACHES))
def test_the_frozen_facade_guard_judges_each_reach(tmp_path, shape):
    from tests.test_plotting_facades_are_frozen import (
        _reaches, undeclared_reaches)
    facade = _write(tmp_path, "facade.py", FROZEN_FACADE_SRC)
    src, flagged = FROZEN_FACADE_REACHES[shape]
    consumer = _write(tmp_path, "consumer.py", src)
    reaches = _reaches("pkg.facade", [facade, consumer], facade)
    assert bool(undeclared_reaches(facade, (), reaches)) is flagged
    # Declaring the name is the one way to serve a read of it.
    assert not undeclared_reaches(facade, ("helper", "called"), reaches)


def test_the_frozen_facade_guard_finds_an_undeclared_reexport(tmp_path):
    from tests._facade_scan import reexports
    facade = _write(tmp_path, "facade.py", FROZEN_FACADE_SRC)
    assert reexports(facade) == {"helper"}


# ── per-open menus are disposed of ───────────────────────────────────────────
#
# `tests/test_menu_exec_seam.py` requires a menu built in the function that
# opens it to go through `exec_transient_menu`, and flags a raw `.exec()` on
# any name bound to a `*Menu(...)` construction, whatever the name is.

PER_OPEN_MENU_SHAPES = {
    "built_then_exec_menu": ("def f(b):\n    menu = QMenu(b)\n"
                             "    menu_exec.exec_menu(menu, pos)\n", [3]),
    "built_by_a_helper": ("def f(self):\n    m = self.build_menu()\n"
                          "    menu_exec.exec_menu(m, pos)\n", [3]),
    "transient_is_clean": ("def f(b):\n    menu = QMenu(b)\n"
                           "    menu_exec.exec_transient_menu(menu, pos)\n", []),
    "persistent_menu_is_clean": ("def f(self):\n"
                                 "    menu_exec.exec_menu(self._menu, pos)\n", []),
}


@pytest.mark.parametrize("shape", sorted(PER_OPEN_MENU_SHAPES))
def test_the_per_open_menu_guard_judges_each_shape(shape):
    import ast as _ast
    from tests.test_menu_exec_seam import per_open_menus_left_alive
    src, lines = PER_OPEN_MENU_SHAPES[shape]
    assert per_open_menus_left_alive(_ast.parse(src)) == lines


def test_a_raw_exec_on_a_menu_not_named_menu_is_seen(tmp_path):
    import ast as _ast
    from tests.test_menu_exec_seam import _menus_built_in
    tree = _ast.parse("def f(b):\n    m = QMenu(b)\n    m.exec(pos)\n")
    assert _menus_built_in(tree) == {"m"}


# ── a child in a POSIX session leads a Windows process group too ────────────

SPAWN_VIOLATIONS = {
    # The shape that shipped in both ssh spawns: Stop's CTRL_BREAK_EVENT then
    # reached the whole console on Windows and ended the app.
    "posix_only_keyword": (
        "import os, subprocess\n\n\ndef spawn(argv):\n"
        "    return subprocess.Popen(argv, start_new_session=(os.name == 'posix'))\n"),
    "posix_only_kwargs_dict": (
        "import os, subprocess\n\n\ndef spawn(argv):\n    kw = {}\n"
        "    if os.name == 'posix':\n        kw['start_new_session'] = True\n"
        "    return subprocess.Popen(argv, **kw)\n"),
}

SPAWN_SANCTIONED = {
    "helper": (
        "import subprocess\nfrom services.subprocess_kill import own_process_group_kwargs\n\n\n"
        "def spawn(argv):\n    return subprocess.Popen(argv, **own_process_group_kwargs())\n"),
    "both_halves": (
        "import os, subprocess\n\n\ndef spawn(argv):\n    kw = {}\n"
        "    if os.name == 'posix':\n        kw['start_new_session'] = True\n    else:\n"
        "        kw['creationflags'] = getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0)\n"
        "    return subprocess.Popen(argv, **kw)\n"),
}


@pytest.mark.parametrize("shape", sorted(SPAWN_VIOLATIONS))
def test_spawn_group_guard_catches_a_posix_only_session(tmp_path, monkeypatch, shape):
    bad = _write(tmp_path, "bad_spawn.py", SPAWN_VIOLATIONS[shape])
    exc = _run_scan(monkeypatch, "tests.test_spawned_processes_lead_their_own_group",
                    "test_a_new_session_comes_with_a_new_windows_group", [bad])
    assert exc is not None, f"the {shape} spawn went uncaught"
    assert "bad_spawn.py" in str(exc)


@pytest.mark.parametrize("shape", sorted(SPAWN_SANCTIONED))
def test_spawn_group_guard_clears_a_spawn_with_both_groups(tmp_path, monkeypatch, shape):
    good = _write(tmp_path, "good_spawn.py", SPAWN_SANCTIONED[shape])
    assert _run_scan(monkeypatch, "tests.test_spawned_processes_lead_their_own_group",
                     "test_a_new_session_comes_with_a_new_windows_group", [good]) is None


# ── the bounded row cache's readers (tests/test_row_cache_readers.py) ────────
#
# The attribute spelling is the one the first roster was built from; the
# ``getattr`` spelling is the one it missed — ten readers, among them the plate
# map's quality markers and the Spatial tab, that only that second spelling
# reached.
ROW_CACHE_READER_VIOLATIONS = {
    "attribute": "def plate_total(ctx):\n    return sum(len(df) for df in ctx.state.dataset.cache.values())\n",
    "getattr": "def plate_total(ctx):\n"
               "    cache = getattr(ctx.state.dataset, 'cache', None) or {}\n"
               "    return sum(len(df) for df in cache.values())\n",
}


@pytest.mark.parametrize("shape", sorted(ROW_CACHE_READER_VIOLATIONS))
def test_row_cache_reader_guard_catches_an_unlisted_reader(tmp_path, monkeypatch, shape):
    path = _write(tmp_path, "reader.py", ROW_CACHE_READER_VIOLATIONS[shape])
    exc = _run_scan(monkeypatch, "tests.test_row_cache_readers",
                    "test_every_reader_of_the_row_cache_is_on_the_roster", [path])
    assert exc is not None and "reader.py::plate_total" in str(exc)


def test_row_cache_reader_guard_clears_a_read_through_get_rows(tmp_path, monkeypatch):
    path = _write(tmp_path, "reader.py",
                  "def plate_total(ctx):\n"
                  "    return sum(len(get_rows(ctx, w)) for w in ctx.state.dataset.well_paths)\n"
                  "def other(ctx):\n    return ctx.state.stats_cache.cache\n")
    assert _run_scan(monkeypatch, "tests.test_row_cache_readers",
                     "test_every_reader_of_the_row_cache_is_on_the_roster", [path]) is None


# ── font sizes come from the type tokens ────────────────────────────────────

FONT_SIZE_VIOLATIONS = {
    # The shapes that shipped: a QSS template with whole and half pixels (the
    # Image Table shelf's 12.5px slipped past a whole-number pattern), and a
    # literal inside an f-string whose other values were tokens.
    "half_pixel": 'QSS = "QLabel#T { color: $c; font-size: 12.5px; }"\n',
    "whole": 'QSS = "QLabel#T { font-size:11px; }"\n',
    "fstring": ('def qss(c):\n'
                '    return f"color: {c.text}; font-size: 11px; font-weight: 600;"\n'),
    "shorthand": 'QSS = "QLabel { font: bold 9pt; }"\n',
}


@pytest.mark.parametrize("shape", sorted(FONT_SIZE_VIOLATIONS))
def test_font_size_guard_catches_a_literal(tmp_path, monkeypatch, shape):
    bad = _write(tmp_path, f"bad_font_{shape}.py", FONT_SIZE_VIOLATIONS[shape])
    exc = _run_scan(monkeypatch, "tests.test_font_sizes_come_from_tokens",
                    "test_no_literal_font_size_in_a_stylesheet", [bad])
    assert exc is not None and f"bad_font_{shape}.py" in str(exc)


def test_font_size_guard_clears_a_token_and_a_docstring(tmp_path, monkeypatch):
    good = _write(tmp_path, "good_font.py",
                  '"""A docstring may say font-size: 11px when explaining."""\n'
                  'def qss(t):\n'
                  '    return f"font-size: {t.caption_size}px; padding: 3px;"\n'
                  'TPL = "QLabel { font-size: ${fs_small}px; }"\n')
    assert _run_scan(monkeypatch, "tests.test_font_sizes_come_from_tokens",
                     "test_no_literal_font_size_in_a_stylesheet", [good]) is None


# ── narrow silent handlers on the pipeline side ──────────────────────────────
#
# `pipeline/run_report.py::_unseal` withdrew a well's completion seal inside
# `except OSError: pass`. The silent-except guard flagged only broad handlers,
# so a seal that could not be removed went unrecorded and a remote resume
# adopted the partial output under it as a finished well.

NARROW_SILENT_VIOLATIONS = {
    # The shape that shipped.
    "oserror-pass": (
        "def _unseal(p):\n"
        "    try:\n"
        "        p.unlink(missing_ok=True)\n"
        "    except OSError:\n"
        "        pass\n"
    ),
    # A tuple of specific types is still a handler that does nothing.
    "tuple-pass": (
        "def f(p):\n"
        "    try:\n"
        "        p.unlink()\n"
        "    except (OSError, ValueError):\n"
        "        pass\n"
    ),
}

NARROW_SILENT_CLEAN = {
    "swallowed": (
        "from util.aw_safe import swallowed\n"
        "def f(p):\n"
        "    try:\n"
        "        p.unlink()\n"
        "    except OSError:\n"
        "        swallowed('note')\n"
    ),
    # Skipping one item of a loop is a decision the loop's result shows.
    "continue-in-a-loop": (
        "def f(paths):\n"
        "    out = []\n"
        "    for p in paths:\n"
        "        try:\n"
        "            out.append(p.read_text())\n"
        "        except OSError:\n"
        "            continue\n"
        "    return out\n"
    ),
}


def _run_narrow_scan(tmp_path, monkeypatch, rel_name: str, body: str):
    module = importlib.import_module("tests.test_no_silent_except")
    scan = importlib.import_module("tests._repo_scan")
    path = _write(tmp_path, rel_name, body)
    monkeypatch.setattr(scan, "python_sources", lambda **kw: [path])
    monkeypatch.setattr(scan, "rel", lambda p: str(Path(p).relative_to(tmp_path)))
    try:
        module.test_no_silent_narrow_except_in_pipeline()
    except AssertionError as exc:
        return exc
    return None


@pytest.mark.parametrize("shape", sorted(NARROW_SILENT_VIOLATIONS))
def test_narrow_silent_guard_catches_a_pipeline_handler(tmp_path, monkeypatch, shape):
    exc = _run_narrow_scan(tmp_path, monkeypatch, "pipeline/bad_handler.py", NARROW_SILENT_VIOLATIONS[shape])
    assert exc is not None and "pipeline/bad_handler.py" in str(exc), f"the {shape} handler walked past the guard"


def test_narrow_silent_guard_reads_process_microscopy(tmp_path, monkeypatch):
    exc = _run_narrow_scan(tmp_path, monkeypatch, "process_microscopy.py", NARROW_SILENT_VIOLATIONS["oserror-pass"])
    assert exc is not None and "process_microscopy.py" in str(exc)


@pytest.mark.parametrize("shape", sorted(NARROW_SILENT_CLEAN))
def test_narrow_silent_guard_clears(tmp_path, monkeypatch, shape):
    exc = _run_narrow_scan(tmp_path, monkeypatch, "pipeline/good_handler.py", NARROW_SILENT_CLEAN[shape])
    assert exc is None, f"the guard fired on a legitimate {shape}: {exc}"


# ── a state module is a dataclass container ─────────────────────────────────

STATE_MACHINERY_VIOLATIONS = {
    # The shape that shipped in review/core/stats_cache_state.py: a hand-written
    # store class with a lock beside the dataclass.
    "store_class": ("import threading\nfrom dataclasses import dataclass\n\n\n"
                    "class Store:\n    def __init__(self):\n"
                    "        self._lock = threading.RLock()\n\n\n"
                    "@dataclass\nclass S:\n    x: int = 0\n"),
    "env_parse": "import os\n\nBUDGET = os.environ.get('X', '')\n",
    "function_local": "def budget():\n    from os import environ\n    return environ\n",
    "plain_class": "class Holder:\n    pass\n",
}


@pytest.mark.parametrize("shape", sorted(STATE_MACHINERY_VIOLATIONS))
def test_state_module_guard_catches_machinery(tmp_path, monkeypatch, shape):
    bad = _write(tmp_path, f"bad_{shape}_state.py", STATE_MACHINERY_VIOLATIONS[shape])
    exc = _run_scan(monkeypatch, "tests.test_state_modules_hold_no_machinery",
                    "test_state_modules_hold_only_dataclasses_and_no_machinery", [bad])
    assert exc is not None and f"bad_{shape}_state.py" in str(exc), shape


def test_state_module_guard_clears_dataclasses_enums_and_other_modules(tmp_path, monkeypatch):
    good = _write(tmp_path, "good_state.py",
                  "from dataclasses import dataclass, field\nfrom enum import Enum\n\n\n"
                  "class Mode(str, Enum):\n    A = 'a'\n\n\n"
                  "@dataclass(frozen=True)\nclass S:\n    xs: list = field(default_factory=list)\n")
    # Not a state module, so its machinery is its own business.
    store = _write(tmp_path, "population_store.py", STATE_MACHINERY_VIOLATIONS["store_class"])
    assert _run_scan(monkeypatch, "tests.test_state_modules_hold_no_machinery",
                     "test_state_modules_hold_only_dataclasses_and_no_machinery",
                     [good, store]) is None


# ── the plot hold's reasons go through plot_hold's constants ────────────────

HOLD_LITERAL_VIOLATIONS = {
    # The two shapes that shipped (home/controller.py, core/ui_helpers.py).
    "getattr": ('def f(ctx):\n    return getattr(getattr(ctx.state, "plot", None), '
                '"held_for", "") == "gating"\n'),
    "attribute": 'def f(win):\n    return win._app_state.plot.held_for == "gating"\n',
    "accessor_reversed": 'def f(ctx, plot_hold):\n    return "loading" != plot_hold.held_for(ctx)\n',
}


@pytest.mark.parametrize("shape", sorted(HOLD_LITERAL_VIOLATIONS))
def test_hold_literal_guard_catches_a_bare_reason(tmp_path, monkeypatch, shape):
    bad = _write(tmp_path, f"bad_hold_{shape}.py", HOLD_LITERAL_VIOLATIONS[shape])
    exc = _run_scan(monkeypatch, "tests.test_plot_hold_reasons_are_named",
                    "test_no_reader_compares_the_hold_to_a_bare_reason_string", [bad])
    assert exc is not None and f"bad_hold_{shape}.py" in str(exc), shape


STATISTICS_BANK_VIOLATIONS = {
    # The shape both registrants had: append straight onto the bank of buttons.
    "fov_append": "def wire(ctx, btn):\n    ctx.runtime.fov.btns.append(btn)\n",
    "sem_append": "def wire(ctx, seg):\n    ctx.runtime.sem.btns.append(seg)\n",
    # Reading the bank to set each member by hand.
    "sem_read": "def sync(ctx):\n    return [b for b in ctx.runtime.sem.btns]\n",
}


@pytest.mark.parametrize("shape", sorted(STATISTICS_BANK_VIOLATIONS))
def test_statistics_bank_guard_catches_a_bank_of_buttons(tmp_path, monkeypatch, shape):
    bad = _write(tmp_path, f"bad_{shape}.py", STATISTICS_BANK_VIOLATIONS[shape])
    exc = _run_scan(monkeypatch, "tests.test_the_statistics_controls_are_specs",
                    "test_nothing_keeps_a_bank_of_statistics_buttons", [bad])
    assert exc is not None and f"bad_{shape}.py" in str(exc), shape


def test_statistics_bank_guard_clears_the_observer_banks(tmp_path, monkeypatch):
    good = _write(tmp_path, "good_observers.py",
                  "def wire(ctx, f):\n    ctx.runtime.sem.observers.append(f)\n"
                  "    ctx.runtime.fov.observers.append(f)\n")
    assert _run_scan(monkeypatch, "tests.test_the_statistics_controls_are_specs",
                     "test_nothing_keeps_a_bank_of_statistics_buttons", [good]) is None


def test_statistics_switch_guard_catches_a_second_switch_by_hand(tmp_path, monkeypatch):
    bad = _write(tmp_path, "bad_switch.py",
                 "from widgets.toggle_switch import ToggleSwitch\n\n\n"
                 "def make(parent):\n    return ToggleSwitch('Spread across FOVs', parent)\n")
    exc = _run_scan(monkeypatch, "tests.test_the_statistics_controls_are_specs",
                    "test_nothing_builds_the_per_fov_switch_by_hand", [bad])
    assert exc is not None and "bad_switch.py" in str(exc)


def test_hold_literal_guard_clears_the_constant_and_the_empty_default(tmp_path, monkeypatch):
    good = _write(tmp_path, "good_hold.py",
                  "from review.core import plot_hold\n\n\n"
                  "def f(ctx, plot):\n"
                  "    a = plot_hold.held_for(ctx) == plot_hold.HOLD_GATING\n"
                  "    b = getattr(plot, 'held_for', '') == ''\n"
                  "    c = plot.mode == 'gating'\n"
                  "    return a, b, c\n")
    assert _run_scan(monkeypatch, "tests.test_plot_hold_reasons_are_named",
                     "test_no_reader_compares_the_hold_to_a_bare_reason_string",
                     [good]) is None


# ── the app-wide Properties style ────────────────────────────────────────────

APP_WIDE_STYLE_VIOLATIONS = {
    # What Batch Export's Style Preset did: write a preset into the dict every plot reads.
    "write_through_helper": ("from review.core.plot_style import _ensure_export_style_prefs\n"
                             "def apply(ctx, overrides):\n    _ensure_export_style_prefs(ctx).update(overrides)\n"),
    # What Scatter did: read the shared dict instead of its own figure's.
    "read_the_field": "def size(ctx):\n    return (ctx.state.export_prefs.style_prefs or {}).get('marker_size')\n",
}


@pytest.mark.parametrize("shape", sorted(APP_WIDE_STYLE_VIOLATIONS))
def test_app_wide_style_guard_catches_a_reach(tmp_path, monkeypatch, shape):
    bad = _write(tmp_path, "bad_style.py", APP_WIDE_STYLE_VIOLATIONS[shape])
    exc = _run_scan(monkeypatch, "tests.test_app_wide_style_is_read_only",
                    "test_nothing_but_its_owners_reaches_the_app_wide_style", [bad])
    assert exc is not None, f"the {shape} reach went uncaught"
    assert "bad_style.py" in str(exc)


def test_app_wide_style_guard_clears_a_figure_s_own_style(tmp_path, monkeypatch):
    good = _write(tmp_path, "good_style.py", (
        "from review.core.plot_style import figure_prefs\n"
        "def size(ctx, fig):\n    return figure_prefs(ctx, fig)['marker_size']\n"))
    assert _run_scan(monkeypatch, "tests.test_app_wide_style_is_read_only",
                     "test_nothing_but_its_owners_reaches_the_app_wide_style", [good]) is None


# ── a Datasets run starts through _start_worker ─────────────────────────────

def test_run_start_guard_catches_a_bare_worker_start(tmp_path, monkeypatch):
    bad = _write(tmp_path, "bad_controller.py",
                 "class C:\n    def _launch(self):\n        worker = W()\n"
                 "        self._worker = worker\n        worker.start()\n")
    exc = _run_scan(monkeypatch, "tests.test_queue_adopts_a_page_run",
                    "test_every_datasets_run_starts_through_start_worker", [bad])
    assert exc is not None and "bad_controller.py" in str(exc)


def test_run_start_guard_catches_self_worker_start(tmp_path, monkeypatch):
    bad = _write(tmp_path, "bad_controller.py",
                 "class C:\n    def _launch(self):\n        self._worker = W()\n"
                 "        self._worker.start()\n")
    assert _run_scan(monkeypatch, "tests.test_queue_adopts_a_page_run",
                     "test_every_datasets_run_starts_through_start_worker", [bad]) is not None


def test_run_start_guard_clears_start_worker(tmp_path, monkeypatch):
    good = _write(tmp_path, "good_controller.py",
                  "class C:\n    def _launch(self):\n        self._start_worker(W())\n")
    assert _run_scan(monkeypatch, "tests.test_queue_adopts_a_page_run",
                     "test_every_datasets_run_starts_through_start_worker", [good]) is None


# ── one definition of a finished well (tracker P4) ──────────────────────────

#: The shapes "is this well finished" was answered in outside the definition: the pre-flight's remote `ls` glob,
#: the batched resume's `endswith` on a listed name, verification's `removesuffix("_out")`, a local `Path.glob`, a
#: regex, and a suffix tuple.
FINISHED_WELL_VIOLATIONS = {
    "ssh_glob": "def done(cache, d):\n    return cache._ssh_script(f'ls -1 {d}/*_out.zip', check=False)\n",
    "endswith": "def done(names):\n    return {n[:-8] for n in names if n.endswith('_out.zip')}\n",
    "removesuffix": "def done(stem):\n    return stem.removesuffix('_out')\n",
    "path_glob": "from pathlib import Path\ndef done(d):\n    return list(Path(d).glob('*_out.zip'))\n",
    "regex": "import re\nPAT = re.compile(r'^(\\w+)_out\\.zip$')\n",
    "suffix_tuple": "def done(n):\n    return n.endswith(('_out.zip', '.csv'))\n",
}


@pytest.mark.parametrize("shape", sorted(FINISHED_WELL_VIOLATIONS))
def test_finished_well_guard_catches_a_second_definition(tmp_path, monkeypatch, shape):
    bad = _write(tmp_path, "bad_finished.py", FINISHED_WELL_VIOLATIONS[shape])
    exc = _run_scan(monkeypatch, "tests.test_one_definition_of_a_finished_well",
                    "test_nothing_outside_the_definition_lists_out_zip_to_decide_completion", [bad])
    assert exc is not None and "bad_finished.py" in str(exc), f"the {shape} listing went uncaught"


def test_finished_well_guard_clears_one_well_s_own_file_and_prose(tmp_path, monkeypatch):
    """Naming one well's archive is not listing them, and a docstring that mentions the glob lists nothing."""
    good = _write(tmp_path, "good_finished.py",
                  'def where(out, well):\n    """Reads ``*_out.zip`` nowhere; see the definition."""\n'
                  '    return f"{out}/{well}_out.zip"\n')
    assert _run_scan(monkeypatch, "tests.test_one_definition_of_a_finished_well",
                     "test_nothing_outside_the_definition_lists_out_zip_to_decide_completion", [good]) is None


@pytest.mark.parametrize("reach", ["verifier._list_completed_wells_in(d)", "self._output_verifier()._list_remote_completed_wells()"])
def test_finished_well_guard_catches_a_reach_into_verification_s_listing(tmp_path, monkeypatch, reach):
    bad = _write(tmp_path, "bad_reach.py", f"def done(verifier, self, d):\n    return {reach}\n")
    exc = _run_scan(monkeypatch, "tests.test_one_definition_of_a_finished_well",
                    "test_only_verification_reads_its_own_backstop_listing", [bad])
    assert exc is not None and "bad_reach.py" in str(exc)


# ── every per-well marker the pipeline prints has a plate row ───────────────

#: The shapes a per-well line takes in the source: a %-format log call, an
#: f-string put straight on the stream, and a SKIP line a remote client prints.
WELL_MARKER_VIOLATIONS = {
    "log_format": ('import logging\nlog = logging.getLogger()\n'
                   'def f(w):\n    log.warning("Well %s — HALF DONE: %d lost", w, 3)\n'),
    "f_string": 'def f(q, w):\n    q.put(f"Well {w} — HALF DONE.\\n")\n',
    "skip_line": 'def f(q, w):\n    q.put(f"SKIP well {w} — HALF DONE, left for later.\\n")\n',
}


def _every_roster_template() -> str:
    from tests.test_every_well_marker_reaches_the_plate import ROSTER

    return "".join(f"M{i} = {t!r}\n" for i, t in enumerate(ROSTER))


@pytest.mark.parametrize("shape", sorted(WELL_MARKER_VIOLATIONS))
def test_well_marker_guard_catches_an_unclassified_marker(tmp_path, monkeypatch, shape):
    bad = _write(tmp_path, "bad_marker.py", _every_roster_template() + WELL_MARKER_VIOLATIONS[shape])
    exc = _run_scan(monkeypatch, "tests.test_every_well_marker_reaches_the_plate",
                    "test_every_per_well_marker_the_pipeline_prints_has_a_row", [bad])
    assert exc is not None, f"the {shape} marker went unclassified"
    assert "HALF DONE" in str(exc) and "bad_marker.py" in str(exc)


def test_well_marker_guard_clears_a_tree_of_known_markers(tmp_path, monkeypatch):
    good = _write(tmp_path, "good_marker.py", _every_roster_template())
    assert _run_scan(monkeypatch, "tests.test_every_well_marker_reaches_the_plate",
                     "test_every_per_well_marker_the_pipeline_prints_has_a_row", [good]) is None


# ── remote commands are checked and bounded (review P2, P3) ──────────────────

_RC = "tests.test_remote_commands_are_checked_and_bounded"


@pytest.mark.parametrize("shape", [
    'def f(cache):\n    cache._ssh_run(["rm", "-rf", "/r/x"], check=False)\n',
    'def f(proc):\n    ssh = proc._runner._cache._ssh_run\n    ssh(["touch", "/r/ready"], check=False)\n',
    'def f(cache):\n    if True:\n        cache._ssh_script("ls /r", check=False)\n',
])
def test_discard_guard_catches_a_thrown_away_remote_result(tmp_path, monkeypatch, shape):
    path = _write(tmp_path, "services/mod.py", shape)
    assert _run_scan(monkeypatch, _RC, "test_no_remote_command_result_is_thrown_away", [path]) is not None


@pytest.mark.parametrize("shape", [
    'def f(cache):\n    r = cache._ssh_run(["rm", "-rf", "/r/x"], check=False)\n    return r.returncode == 0\n',
    'def f(cache):\n    if cache._ssh_run(["test", "-f", "/r"], check=False).returncode:\n        pass\n',
    'def f(cache):\n    cache._ssh_run(["rm", "-rf", "/r/x"], check=True)\n',
])
def test_discard_guard_clears_a_read_result(tmp_path, monkeypatch, shape):
    path = _write(tmp_path, "services/mod.py", shape)
    assert _run_scan(monkeypatch, _RC, "test_no_remote_command_result_is_thrown_away", [path]) is None


def test_unbounded_guard_catches_a_subprocess_without_a_timeout(tmp_path, monkeypatch):
    path = _write(tmp_path, "services/mod.py", 'import subprocess\ndef f(a):\n    subprocess.run(a, check=True)\n')
    assert _run_scan(monkeypatch, _RC, "test_every_services_subprocess_is_bounded", [path]) is not None


def test_unbounded_guard_clears_a_bounded_subprocess(tmp_path, monkeypatch):
    path = _write(tmp_path, "services/mod.py",
                  'import subprocess\ndef f(a):\n    subprocess.run(a, check=True, timeout=30)\n')
    assert _run_scan(monkeypatch, _RC, "test_every_services_subprocess_is_bounded", [path]) is None


# ── job cancels and job questions (tracker H5) ──────────────────────────────

_CANCEL_GUARD = "tests.test_every_job_cancel_names_how_it_handles_a_step"
_CANCEL_TEST = "test_every_scancel_and_job_question_has_a_reason_for_how_it_treats_a_step"


@pytest.mark.parametrize("shape", [
    # A bare scancel of whatever a sidecar names: releases a granted node when the sidecar names its job.
    'def teardown():\n    return \'_jid=$(cat x); scancel -u "$USER" "$_jid"\'\n',
    # The same in an f-string, where the command is a literal part of a JoinedStr.
    'def teardown(sidecar):\n    return f\'_jid=$(cat {sidecar}); scancel "$_jid"\'\n',
    # A job question that reads a step id as finished (`squeue -j 4001.3` is "Invalid job id").
    'def alive():\n    return \'squeue -h -j "$_jid" -o %T\'\n',
    # In a module constant, which has no enclosing function.
    '_CLEAN = \'_o=$(squeue -h -j "$_jid" -o %i)\'\n',
])
def test_cancel_guard_catches_an_unrostered_site(tmp_path, monkeypatch, shape):
    bad = _write(tmp_path, "services/bad_cancel.py", shape)
    exc = _run_scan(monkeypatch, _CANCEL_GUARD, _CANCEL_TEST, [bad])
    assert exc is not None, "a scancel / squeue -j site went uncaught"
    assert "bad_cancel.py" in str(exc)


@pytest.mark.parametrize("shape", [
    # Docstrings are prose, not commands.
    'def f():\n    """Cancels the job with scancel; asks squeue -j about it."""\n    return 1\n',
    '"""scancel and squeue -j are mentioned in this module\'s docstring."""\n',
    # The sanctioned question: no literal `squeue -j` at the site.
    'from services.slurm_ids import squeue_listing\n\n\ndef q():\n    return squeue_listing("_jid")\n',
    # Other commands.
    'def f():\n    return "squeue -u me"\n',
])
def test_cancel_guard_clears_prose_and_the_sanctioned_helper(tmp_path, monkeypatch, shape):
    good = _write(tmp_path, "services/good_cancel.py", shape)
    assert _run_scan(monkeypatch, _CANCEL_GUARD, _CANCEL_TEST, [good]) is None


# ── the launcher seam (tracker H3) ──────────────────────────────────────────

_LAUNCHER_SEAM_GUARD = "tests.test_every_launch_goes_through_the_launcher_seam"
_LAUNCHER_SEAM_TEST = "test_every_read_of_the_hosts_launch_command_says_why_it_may_bypass_the_seam"


@pytest.mark.parametrize("shape", [
    'def launch(host):\n    return host.launch_command\n',
    'class Runner:\n    def go(self):\n        return _compose(self.host.launch_command, 1)\n',
    # Through a local, still a read.
    'def launch(host):\n    cmd = host.launch_command\n    return cmd.split()\n',
])
def test_seam_guard_catches_a_direct_read_of_the_hosts_command(tmp_path, monkeypatch, shape):
    bad = _write(tmp_path, "services/bad_launch.py", shape)
    exc = _run_scan(monkeypatch, _LAUNCHER_SEAM_GUARD, _LAUNCHER_SEAM_TEST, [bad])
    assert exc is not None, "a direct read of launch_command went uncaught"
    assert "bad_launch.py" in str(exc)


def test_seam_guard_clears_the_seam_and_the_definition(tmp_path, monkeypatch):
    good = _write(tmp_path, "services/good_launch.py",
                  "class Runner:\n    def go(self):\n        return self.launcher()\n\n\n"
                  "class Host:\n    @property\n    def launch_command(self):\n        return self.compute_launcher\n")
    assert _run_scan(monkeypatch, _LAUNCHER_SEAM_GUARD, _LAUNCHER_SEAM_TEST, [good]) is None


# ── text inside an entry field ──────────────────────────────────────────────

ENTRY_TEXT_VIOLATIONS = {
    # The two that shipped: the rim focus boxes on the Nanowells band and in Cell Gating.
    "suffix": 'def build(spin):\n    spin.setSuffix(" % of sharp")\n',
    # Batch Export's moving-average boxes carried a prefix and an "off" word as well.
    "prefix": 'def build(spin):\n    spin.setPrefix("Moving average: ")\n',
    "special_value": 'def build(spin):\n    spin.setSpecialValueText("Off")\n',
    # An affix held in a name rather than a literal is the same act.
    "named_suffix": 'UNIT = " GB"\ndef build(spin):\n    spin.setSuffix(UNIT)\n',
    "stepper_keyword": 'def build(p):\n    return Stepper(p, value=1.0, suffix=" px")\n',
}


@pytest.mark.parametrize("shape", sorted(ENTRY_TEXT_VIOLATIONS))
def test_entry_text_guard_catches_text_inside_a_field(tmp_path, monkeypatch, shape):
    bad = _write(tmp_path, "bad_entry.py", ENTRY_TEXT_VIOLATIONS[shape])
    exc = _run_scan(monkeypatch, "tests.test_entry_fields_hold_only_the_value",
                    "test_no_entry_field_carries_a_unit_or_placeholder_word", [bad])
    assert exc is not None, f"the {shape} entry-text violation went uncaught"
    assert "bad_entry.py" in str(exc)


def test_entry_text_guard_clears_a_bare_field_and_a_cleared_affix(tmp_path, monkeypatch):
    good = _write(tmp_path, "good_entry.py",
                  'def build(form, spin, stepper):\n'
                  '    form.addRow("Cache budget (GB)", spin)\n'
                  '    stepper.setSuffix("")\n')
    assert _run_scan(monkeypatch, "tests.test_entry_fields_hold_only_the_value",
                     "test_no_entry_field_carries_a_unit_or_placeholder_word", [good]) is None


# ── a spin box the app builds is the subclass a layout cannot squeeze ───────────────

@pytest.mark.parametrize("shape", [
    "spin = QSpinBox()\n",
    "from PySide6 import QtWidgets\nspin = QtWidgets.QDoubleSpinBox(parent)\n",
])
def test_spin_box_guard_catches_a_bare_qt_spin_box(tmp_path, monkeypatch, shape):
    bad = _write(tmp_path, "bad_spin.py", shape)
    exc = _run_scan(monkeypatch, "tests.test_spin_boxes_keep_their_number",
                    "test_the_application_builds_no_bare_qt_spin_box", [bad])
    assert exc is not None and "bad_spin.py" in str(exc)


def test_spin_box_guard_clears_the_subclass_and_a_type_check(tmp_path, monkeypatch):
    good = _write(tmp_path, "good_spin.py",
                  "spin = SpinBox()\nok = isinstance(spin, QSpinBox)\nnote: QSpinBox = None\n")
    assert _run_scan(monkeypatch, "tests.test_spin_boxes_keep_their_number",
                     "test_the_application_builds_no_bare_qt_spin_box", [good]) is None


def test_a_replayed_walk_of_a_shared_tree_is_the_walk_it_replaces(tmp_path):
    """``tests/_repo_scan`` records the first walk of each shared tree and replays it, in place of walking again.
    The replay must be that walk node for node, in order — every guard reads it — and a tree the test built itself
    must walk as it always did. A replay that kept the first tree's list for a second file with the same text, or
    that served a subtree from its root's list, fails here."""
    import ast

    from tests import _repo_scan

    source = "def f(a):\n    return [b for b in a if b]\n\nclass C:\n    x = f(1)\n"
    first = tmp_path / "one.py"
    first.write_text(source, encoding="utf-8")
    tree = parse_source(first)
    expected = [type(n).__name__ for n in _repo_scan._ast_walk(tree)]
    assert [type(n).__name__ for n in ast.walk(tree)] == expected
    assert [type(n).__name__ for n in ast.walk(tree)] == expected          # replayed this time
    assert [n for n in ast.walk(tree)] == list(_repo_scan._ast_walk(tree))  # the same nodes, not copies
    sub = tree.body[0]
    assert [type(n).__name__ for n in ast.walk(sub)] == [type(n).__name__ for n in _repo_scan._ast_walk(sub)]
    built = ast.parse(source)
    assert [type(n).__name__ for n in ast.walk(built)] == expected
    other = tmp_path / "two.py"
    other.write_text(source.replace("x = f(1)", "x = f(1)\n    y = 2"), encoding="utf-8")
    second = parse_source(other)
    assert len(list(ast.walk(second))) == len(list(_repo_scan._ast_walk(second))) > len(expected)



# ── phone layout stays in its layers ────────────────────────────────────────

def _phone_scan(monkeypatch, tmp_path):
    """The phone-mode guard module, with ``rel`` made relative to *tmp_path* so
    its layer rules (which read the path) see a synthetic repository."""
    module = importlib.import_module("tests.test_phone_mode_stays_in_views")
    monkeypatch.setattr(module, "rel", lambda p: Path(p).relative_to(tmp_path).as_posix())
    return module


PHONE_MODE_IN_DATA_OR_DRAWING = {
    # The shape the rule exists for: a renderer deciding its own size.
    "renderer_function_local": ("review/features/x/renderer.py",
                                "def draw(ax):\n    from core import phone_layout\n"
                                "    return 2 if phone_layout.is_on() else 1\n"),
    "collect_module_level": ("review/features/x/collect.py",
                             "from core import phone_layout\n"),
    "compute_dotted": ("review/features/x/stats_compute.py", "import core.phone_layout\n"),
    "domain": ("domain/model.py", "from core.phone_layout import is_on\n"),
    "services_shell": ("services/runner.py", "from ui.phone_shell import PhoneShell\n"),
    "util_ui_module": ("util/paths.py", "from ui import phone_window\n"),
    "form_registry": ("pipeline/steps.py", "from widgets import form_registry\n"),
}


@pytest.mark.parametrize("shape", sorted(PHONE_MODE_IN_DATA_OR_DRAWING))
def test_phone_guard_catches_the_mode_in_data_or_drawing(tmp_path, monkeypatch, shape):
    name, body = PHONE_MODE_IN_DATA_OR_DRAWING[shape]
    path = _write(tmp_path, name, body)
    module = _phone_scan(monkeypatch, tmp_path)
    offenders = module.data_and_drawing_reads_of_the_mode([path])
    assert offenders, f"the {shape} import of the mode went uncaught"
    assert Path(name).name in offenders[0]


def test_phone_guard_clears_a_renderer_that_takes_its_size_as_an_argument(tmp_path, monkeypatch):
    module = _phone_scan(monkeypatch, tmp_path)
    clean = _write(tmp_path, "review/features/x/renderer.py",
                   "def draw(ax, dpi):\n    return dpi / 100\n")
    view = _write(tmp_path, "review/features/x/tab_view.py",
                  "from core import phone_layout\n")
    assert module.data_and_drawing_reads_of_the_mode([clean, view]) == []


PHONE_MODE_READS = {
    "controller": ("review/features/x/controller.py",
                   "from core import phone_layout\n\n\ndef refresh():\n"
                   "    return phone_layout.is_on()\n"),
    "listener": ("review/core/helper.py",
                 "from core import phone_layout\n\n\ndef follow():\n"
                 "    phone_layout.add_listener(print)\n"),
    "is_switching": ("review/features/x/tab_view.py",
                     "from core import phone_layout\n\n\ndef build():\n"
                     "    return phone_layout.is_switching()\n"),
    # `from core.phone_layout import is_on` leaves no `phone_layout.` to match.
    "bare_name": ("review/features/x/controller.py",
                  "from core.phone_layout import is_on\n\n\ndef refresh():\n    return is_on()\n"),
}


@pytest.mark.parametrize("shape", sorted(PHONE_MODE_READS))
def test_phone_guard_catches_an_unrostered_read_of_the_mode(tmp_path, monkeypatch, shape):
    name, body = PHONE_MODE_READS[shape]
    path = _write(tmp_path, name, body)
    module = _phone_scan(monkeypatch, tmp_path)
    offenders = module.unrostered_reads([path], roster={})
    assert len(offenders) == 1, f"the {shape} read of the mode was not found exactly once"
    assert name in offenders[0]


@pytest.mark.parametrize("name", [
    "ui/phone_shell.py", "core/anything.py", "analyze/phone_view.py",
    "review/features/home/_phone.py"])
def test_phone_guard_clears_a_read_in_a_sanctioned_layer(tmp_path, monkeypatch, name):
    path = _write(tmp_path, name,
                  "from core import phone_layout\n\n\ndef f():\n    return phone_layout.is_on()\n")
    module = _phone_scan(monkeypatch, tmp_path)
    assert module.unrostered_reads([path], roster={}) == []


def test_phone_guard_clears_a_rostered_read_and_flags_a_stale_entry(tmp_path, monkeypatch):
    name, body = PHONE_MODE_READS["controller"]
    path = _write(tmp_path, name, body)
    module = _phone_scan(monkeypatch, tmp_path)
    roster = {(name, "refresh"): "synthetic"}
    assert module.unrostered_reads([path], roster=roster) == []
    assert module.stale_roster_entries([path], roster=roster) == []
    # The read is gone but its roster row is not: the roster must shrink with it.
    clean = _write(tmp_path, name, "def refresh():\n    return False\n")
    assert module.stale_roster_entries([clean], roster=roster) == [f"{name} refresh()"]


def test_phone_guard_counts_every_way_the_shell_recognises_a_widget_by_name():
    import ast

    module = importlib.import_module("tests.test_phone_mode_stays_in_views")
    source = (
        '_KIND_BY_CLASS = {"Stepper": "stepper", "ControlBand": "controls"}\n'
        # An annotated assignment is the spelling that once made a roster invisible.
        '_KIND_BY_OBJECT_NAME: dict[str, str] = {"AnalyzeFormRow": "form_row"}\n'
        "def f(w):\n"
        '    if w.objectName() == "InfoHint":\n'
        "        return 1\n"
        '    if type(w).__name__ == "ControlBand":\n'
        "        return 2\n"
        '    return getattr(type(w), "draw_idle", None) is not None\n')
    sites = module.recognised_by_name(ast.parse(source))
    assert [what for _line, what in sites] == [
        "_KIND_BY_CLASS entry 'ControlBand'", "_KIND_BY_CLASS entry 'Stepper'",
        "_KIND_BY_OBJECT_NAME entry 'AnalyzeFormRow'",
        'compares an object name to "InfoHint"', "compares a class name to a string",
        "duck-types a canvas by draw_idle"]
    assert module.recognised_by_name(ast.parse("def f():\n    return 1\n")) == []


def test_phone_guard_counts_hasattr_and_isinstance_against_an_app_widget():
    import ast

    module = importlib.import_module("tests.test_phone_mode_stays_in_views")
    source = (
        "from PySide6.QtWidgets import QLabel\n"
        "from widgets.control_band import ControlBand\n"
        "from widgets import canvas\n\n"
        "def f(w):\n"
        "    if hasattr(w, 'form'):\n"
        "        return 1\n"
        "    if isinstance(w, (QLabel, ControlBand)):\n"
        "        return 2\n"
        "    if isinstance(w, canvas.PlotCanvas):\n"
        "        return 3\n"
        "    return isinstance(w, QLabel)\n")
    assert [what for _line, what in module.widget_probes(ast.parse(source))] == [
        "duck-types with hasattr", "isinstance against ControlBand", "isinstance against canvas.PlotCanvas"]


@pytest.mark.parametrize("compare", [
    'type(w).__name__ in _DRAG_OWNERS',                  # the shape that shipped: a roster named elsewhere
    'type(w).__name__ not in ("WellPlateSelector", "_PlateGrid")',
    'type(w).__name__ in {"WellPlateSelector"}',
    'w.__class__.__name__ == OWNER',
], ids=["in-a-named-roster", "not-in-a-tuple", "in-a-set", "equal-to-a-name"])
def test_phone_guard_counts_a_class_name_compared_with_a_roster(compare):
    """``type(w).__name__ in _DRAG_OWNERS`` recognised the plate by class name in ``ui/phone_shell.py`` while the
    guard read zero: it counted a comparison only when a string literal stood on the other side."""
    import ast

    module = importlib.import_module("tests.test_phone_mode_stays_in_views")
    source = f'_DRAG_OWNERS = ("WellPlateSelector",)\nOWNER = "X"\n\ndef f(w):\n    return {compare}\n'
    assert [what for _line, what in module.recognised_by_name(ast.parse(source))] == [
        "compares a class name"], compare


FORM_REGISTRY_VIOLATIONS = {
    "imports_core": "from core import phone_layout\n",
    "imports_ui": "import ui.theme\n",
    "imports_review_in_function": "def f():\n    from review.core import x\n",
    "a_phone_identifier": "def on_phone_layout(w):\n    return w\n",
    "a_phone_string": 'KIND = "phone_form"\n',
    "a_phone_attribute": "def f(shell):\n    return shell.phone_unit\n",
}


@pytest.mark.parametrize("shape", sorted(FORM_REGISTRY_VIOLATIONS))
def test_phone_guard_catches_the_app_or_a_phone_in_the_form_registry(tmp_path, shape):
    module = importlib.import_module("tests.test_phone_mode_stays_in_views")
    path = _write(tmp_path, "form_registry.py", FORM_REGISTRY_VIOLATIONS[shape])
    assert module.form_registry_violations(path), f"the {shape} violation went uncaught"


def test_phone_guard_clears_a_registry_that_knows_only_kinds(tmp_path):
    module = importlib.import_module("tests.test_phone_mode_stays_in_views")
    path = _write(tmp_path, "form_registry.py",
                  "import weakref\nfrom PySide6.QtWidgets import QWidget\nfrom util import aw_safe\n\n\n"
                  "def declare(widget: QWidget, kind: str) -> None:\n    widget.setProperty('formKind', kind)\n")
    assert module.form_registry_violations(path) == []


CANVAS_CONSTRUCTIONS = {
    "qt_agg_by_name": ("review/features/x/tab_view.py",
                       "from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg\n\n\n"
                       "def build(fig):\n    return FigureCanvasQTAgg(fig)\n"),
    # `import ... as FigureCanvas`, six tabs spelled it so.
    "aliased_as_figure_canvas": ("review/features/x/tab_view.py",
                                 "def build(fig):\n"
                                 "    from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg as FigureCanvas\n"
                                 "    return FigureCanvas(fig)\n"),
    # An alias no pattern on the name would match: stats/tab_view.py had `_StatsFCA`.
    "aliased_to_something_else": ("review/features/x/tab_view.py",
                                  "def build(fig):\n"
                                  "    from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg as _StatsFCA\n"
                                  "    return _StatsFCA(fig)\n"),
    # smFISH stored the class on its runtime state and called it from there.
    "attribute_call": ("review/features/x/tab_view.py",
                       "def build(ctx, fig):\n    return ctx.runtime.x.FigureCanvas(fig)\n"),
}


@pytest.mark.parametrize("shape", sorted(CANVAS_CONSTRUCTIONS))
def test_phone_guard_catches_a_canvas_built_outside_make_canvas(tmp_path, monkeypatch, shape):
    name, body = CANVAS_CONSTRUCTIONS[shape]
    path = _write(tmp_path, name, body)
    module = _phone_scan(monkeypatch, tmp_path)
    assert len(module.direct_canvas_constructions([path])) == 1, f"the {shape} canvas went uncaught"


def test_phone_guard_clears_make_canvas_and_a_non_qt_export_canvas(tmp_path, monkeypatch):
    module = _phone_scan(monkeypatch, tmp_path)
    good = _write(tmp_path, "review/features/x/tab_view.py",
                  "from widgets.canvas import make_canvas\n\n\ndef build(fig):\n    return make_canvas(fig)\n")
    export = _write(tmp_path, "review/features/x/export.py",
                    "from matplotlib.backends.backend_agg import FigureCanvasAgg\n\n\n"
                    "def save(fig):\n    FigureCanvasAgg(fig)\n")
    builder = _write(tmp_path, "widgets/canvas.py",
                     "def make_canvas(fig):\n    from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg\n"
                     "    return FigureCanvasQTAgg(fig)\n")
    assert module.direct_canvas_constructions([good, export, builder]) == []


def test_phone_guard_catches_a_page_with_no_phone_decision_and_clears_a_decided_one():
    from review.core.feature_registry import FeatureDescriptor, FeatureRegistry

    module = importlib.import_module("tests.test_phone_mode_stays_in_views")
    forgotten = FeatureRegistry([FeatureDescriptor(name="New Tab", group="Analysis", icon="x"),
                                 FeatureDescriptor(name="Old Tab", group="Analysis", icon="x", on_phone=False)])
    assert module.pages_without_a_phone_decision(forgotten) == ["New Tab"]
    decided = FeatureRegistry([FeatureDescriptor(name="New Tab", group="Analysis", icon="x", on_phone=True)])
    assert module.pages_without_a_phone_decision(decided) == []
    # A sub-leaf has no rail entry of its own and is not asked.
    leaf = FeatureRegistry([FeatureDescriptor(name="Leaf", parent="Plotting")])
    assert module.pages_without_a_phone_decision(leaf) == []


# ── recursive deletes outside the delete layer ───────────────────────────────
#
# A user's remote home folder was emptied by an `rm -rf` the app built. Each
# shape here is a way to spell a recursive delete the layer cannot see.

RECURSIVE_DELETE_SEEN = {
    "shell-string": 'SCRIPT = "cd x && rm -rf \\"$d\\""\n',
    "shell-fr-flags": 'def f(d):\n    return f"rm -fr -- {d}"\n',
    "shell-split-flags": 'def f(d):\n    return "rm -f -r " + d\n',
    "find-exec-rm": 'def f(d):\n    return f"find {d} -mindepth 1 -exec rm -rf {{}} +"\n',
    "find-delete-argv": 'def f(d):\n    return ["find", d, "-delete"]\n',
    "rm-argv-not-routed": 'import subprocess\ndef f(d):\n    subprocess.run(["rm", "-rf", d])\n',
    "rm-argv-to-bootstrap-ssh": 'def f(alias, d):\n    _ssh_run(alias, ["rm", "-r", d])\n',
    "rmtree-attr": 'import shutil\ndef f(d):\n    shutil.rmtree(d)\n',
    "rmtree-aliased": 'def f(d):\n    from shutil import rmtree as gone\n    gone(d)\n',
}

RECURSIVE_DELETE_CLEAR = {
    "routed-through-the-cache": 'def f(cache, d):\n    cache._ssh_run(["rm", "-rf", d], check=False)\n',
    "routed-through-checked": 'def f(proc, d):\n    checked(proc, ["rm", "-rf", d], "clear", then="stop")\n',
    "plain-rm-file": 'def f(cache, d):\n    return ["rm", "-f", "--", d]\n',
    "docstring": 'def f():\n    """It used to `rm -rf` the run directory."""\n',
    "a-word-like-it": 'MSG = "confirm what auto-delete would remove, then rm-free"\n',
    "safe-rmtree": 'from util.safe_delete import safe_rmtree\ndef f(d, root):\n    safe_rmtree(d, inside=root)\n',
}


@pytest.mark.parametrize("shape", sorted(RECURSIVE_DELETE_SEEN))
def test_recursive_delete_guard_catches(shape):
    import ast
    from tests.test_every_recursive_delete_goes_through_the_layer import violations
    assert violations(ast.parse(RECURSIVE_DELETE_SEEN[shape]), "probe.py"), f"the {shape} spelling walked past the guard"


@pytest.mark.parametrize("shape", sorted(RECURSIVE_DELETE_CLEAR))
def test_recursive_delete_guard_clears(shape):
    import ast
    from tests.test_every_recursive_delete_goes_through_the_layer import violations
    found = violations(ast.parse(RECURSIVE_DELETE_CLEAR[shape]), "probe.py")
    assert not found, f"the guard fired on a legitimate {shape}: {found}"


# ── button kinds ────────────────────────────────────────────────────────────

BUTTON_KIND_VIOLATIONS = {
    "set_property": 'def build(b):\n    b.setProperty("variant", "secondary")\n',
    # A conditional hands either value to the setter: Subset's Run button picks its kind at run time.
    "conditional": 'def build(b, in_place):\n    set_variant(b, "danger" if in_place else "primary")\n',
    # Job Queue's recipe actions are built from a table of rows, the variant in one column.
    "table": ('def build(p):\n    for key, text, variant in (("a", "Apply", "primary"), ("d", "Delete", "danger")):\n'
              '        b = QPushButton(text, p)\n        b.setProperty("variant", variant)\n'),
    "funnel": 'def build(p):\n    return _btn(p, "Clear", None, "muted")\n',
    # A helper's default: every button it builds gets the kind without any call naming it.
    "default_kind": ('def _button(text, *, variant="secondary"):\n    b = QPushButton(text)\n'
                     '    b.setProperty("variant", variant)\n    return b\n'),
}


@pytest.mark.parametrize("shape", sorted(BUTTON_KIND_VIOLATIONS))
def test_button_kind_guard_catches_a_fifth_kind(tmp_path, monkeypatch, shape):
    bad = _write(tmp_path, f"bad_kind_{shape}.py", BUTTON_KIND_VIOLATIONS[shape])
    exc = _run_scan(monkeypatch, "tests.test_buttons_have_one_of_four_kinds",
                    "test_every_button_is_given_one_of_the_four_kinds", [bad])
    assert exc is not None and f"bad_kind_{shape}.py" in str(exc)


def test_button_kind_guard_clears_the_four(tmp_path, monkeypatch):
    good = _write(tmp_path, "good_kind.py",
                  'def build(b, x):\n    b.setProperty("variant", "primary")\n'
                  '    set_variant(b, "destructive" if x else "quiet")\n    set_kind(b, "default")\n')
    assert _run_scan(monkeypatch, "tests.test_buttons_have_one_of_four_kinds",
                     "test_every_button_is_given_one_of_the_four_kinds", [good]) is None


# ── the design-language guards (``_Docs/Markdowns/ARCHITECTURE.md`` §8, *The design language*) ────────────

DESIGN_GUARD_CASES = {
    # (module, test, a violating file, a clean file)
    "text_role_name": ("tests.test_text_has_a_role", "test_text_takes_a_role_not_a_name_or_font_of_its_own",
                       'def build(lbl, bad):\n    lbl.setObjectName("Notice" if bad else "Muted")\n',
                       'def build(p):\n    return text_roles.help_text("Hint", p)\n'),
    "text_role_font": ("tests.test_text_has_a_role", "test_text_takes_a_role_not_a_name_or_font_of_its_own",
                       'def build(lbl):\n    lbl.setStyleSheet("font-weight: 600;")\n',
                       'def build(lbl):\n    lbl.setStyleSheet("color: red;")\n'),
    "text_role_variable": ("tests.test_text_has_a_role", "test_text_takes_a_role_not_a_name_or_font_of_its_own",
                           'def show(lbl, bad):\n    tone = "Muted"\n    if bad:\n        tone = "Danger"\n'
                           '    lbl.setObjectName(tone)\n',
                           'def show(lbl, name):\n    lbl.setObjectName(name)\n'),
    "text_role_default": ("tests.test_text_has_a_role", "test_text_takes_a_role_not_a_name_or_font_of_its_own",
                          'def status(lbl, text, *, quiet="Muted"):\n    lbl.setObjectName(quiet)\n',
                          'def status(lbl, text, *, quiet=True):\n    lbl.setProperty("textRole", "help")\n'),
    "text_role_helper": ("tests.test_text_has_a_role", "test_text_takes_a_role_not_a_name_or_font_of_its_own",
                         'class F:\n    def note(self):\n        self._style("Muted")\n'
                         '    def _style(self, name):\n        if name:\n            self._hint.setObjectName(name)\n',
                         'class F:\n    def note(self):\n        self._style("help")\n'
                         '    def _style(self, role):\n        self._hint.setProperty("textRole", role)\n'),
    "text_role_property": ("tests.test_text_has_a_role", "test_text_takes_a_role_not_a_name_or_font_of_its_own",
                           'def build(lbl):\n    lbl.setProperty("muted", True)\n',
                           'def build(lbl):\n    lbl.setProperty("textRole", "label")\n'),
    "style_sheet": ("tests.test_no_style_sheet_outside_the_theme", "test_no_style_sheet_is_set_outside_the_theme",
                    'def build(w):\n    w.setStyleSheet(QSS)\n',
                    'def build(app, w):\n    app.setStyleSheet(theme.qss())\n    w.setStyleSheet("")\n'),
    # The exemption is for the theme's own builder, called bare: a module's own qss() with arguments is a rule
    # of its own, written past the application sheet.
    "style_sheet_own_qss": ("tests.test_no_style_sheet_outside_the_theme",
                            "test_no_style_sheet_is_set_outside_the_theme",
                            'def build(w, c):\n    w.setStyleSheet(qss(c))\n',
                            'def build(w):\n    w.setObjectName("Card")\n'),
    # The theme's builder by name is exempt; a widget's own builder, called bare, is a sheet of its own.
    "style_sheet_bare_own_qss": ("tests.test_no_style_sheet_outside_the_theme",
                                 "test_no_style_sheet_is_set_outside_the_theme",
                                 'class W:\n    def __init__(self):\n        self.setStyleSheet(qss())\n',
                                 'def main(app):\n    app.setStyleSheet(theme.qss())\n'),
    # A number held in a constant is still a number (#1385 review row D3).
    "spacing_in_a_constant": ("tests.test_spacing_comes_from_tokens", "test_spacing_comes_from_the_scale",
                              '_GAP = 7\n\ndef build(lay):\n    lay.setSpacing(_GAP)\n',
                              '_GAP = theme.Spacing.sm\n\ndef build(lay):\n    lay.setSpacing(_GAP)\n'),
    # A literal wrapped in arithmetic on a token is still a literal.
    "spacing": ("tests.test_spacing_comes_from_tokens", "test_spacing_comes_from_the_scale",
                'def build(lay):\n    lay.setSpacing(theme.Spacing.sm + 2)\n',
                'def build(lay):\n    lay.setContentsMargins(0, theme.Spacing.sm, 0, 0)\n'),
    "sentence_case": ("tests.test_labels_are_sentence_case",
                      "test_labels_are_written_in_sentence_case_without_colons_or_glyphs",
                      'def build(p, x):\n    return QPushButton("Run Pipeline" if x else "Stop", p)\n',
                      'def build(p):\n    return QPushButton("Run pipeline", p)\n'),
    "sentence_case_colon": ("tests.test_labels_are_sentence_case",
                            "test_labels_are_written_in_sentence_case_without_colons_or_glyphs",
                            'def build(band, w):\n    band.add_scope("Channel:", w)\n',
                            'def build(band, w):\n    band.add_scope("Channel", w)\n'),
    # A band button's caption and value built into one string, rather than given to it as two fields (P12).
    "caption_and_value_in_one_label": ("tests.test_a_summary_keeps_its_caption_apart",
                                       "test_no_module_builds_a_caption_and_value_into_one_label",
                                       'def build(b, name, value):\n    b.setText(f"{name}: {value} {CHEVRON}")\n',
                                       'def build(b, name, value):\n    set_summary(b, name, value)\n'),
    "caption_and_value_literal_chevron": ("tests.test_a_summary_keeps_its_caption_apart",
                                          "test_no_module_builds_a_caption_and_value_into_one_label",
                                          'def build(b, v):\n    b.setText(f"Statistics: {v} ›")\n',
                                          'def build(b, v):\n    b.setText(f"{v} ›")\n'),
    "state_label": ("tests.test_no_state_in_a_button_label", "test_no_button_carries_its_state",
                    'def build(b):\n    b.setText("Pooled: Off")\n', 'def build(b):\n    b.setText("Pool replicates")\n'),
    "checkable_push": ("tests.test_no_state_in_a_button_label", "test_no_button_carries_its_state",
                       'def build(p):\n    self._sem = QPushButton("SEM", p)\n    self._sem.setCheckable(True)\n',
                       'def build(p):\n    box = QCheckBox("Show SEM", p)\n    box.setCheckable(True)\n'),
    "unset": ("tests.test_unset_reads_not_set", "test_an_unset_value_reads_not_set_through_one_constant",
              'def build(edit):\n    edit.setPlaceholderText("(not set)")\n',
              'def build(lbl):\n    text_roles.show_value(lbl, None)\n'),
    # A dash handed to a table cell is that cell's unset value; a dash in a figure's text is not a control's.
    "unset_dash_in_a_cell": ("tests.test_unset_reads_not_set", "test_an_unset_value_reads_not_set_through_one_constant",
                             'def build(t):\n    t.setItem(0, 1, QTableWidgetItem("—"))\n',
                             'def draw(ax):\n    ax.text(0, 0, "—")\n'),
    # A spec's choice entry glossing a dash ("— (no metric)") is an unset value; an entry named "None" is a setting.
    "unset_glossed_dash_in_an_option": ("tests.test_unset_reads_not_set",
                                        "test_an_unset_value_reads_not_set_through_one_constant",
                                        'def options(s):\n    return [Option("", "— (no metric)")]\n',
                                        'def options(s):\n    return [Option("none", "None"), Option("sd", "SD")]\n'),
    # An f-string's words are unknown until it runs, but its marks are not.
    "sentence_case_fstring_glyph": ("tests.test_labels_are_sentence_case",
                                    "test_labels_are_written_in_sentence_case_without_colons_or_glyphs",
                                    'def build(lbl, n):\n    lbl.setText(f"✓ {n} saved")\n',
                                    'def build(lbl, n):\n    lbl.setText(f"{n} saved")\n'),
    # A label handed through the module's own helper is still a label.
    "sentence_case_through_a_helper": ("tests.test_labels_are_sentence_case",
                                       "test_labels_are_written_in_sentence_case_without_colons_or_glyphs",
                                       'def _add_label(row, text):\n    row.addWidget(QLabel(text))\n\n'
                                       'def build(row):\n    _add_label(row, "Folder:")\n',
                                       'def _add_label(row, text):\n    row.addWidget(QLabel(text))\n\n'
                                       'def build(row):\n    _add_label(row, "Folder")\n'),
    "hand_built_fold": ("tests.test_one_collapse_implementation", "test_a_section_folds_through_collapsible_section",
                        'def toggle(caret, body):\n    caret.setText("▾" if body.isVisible() else "▸")\n',
                        'def build(btn):\n    btn.setText("Display ▾")\n'),
    # A label handed over by name, or as a parameter's default, is still a label.
    "sentence_case_constant": ("tests.test_labels_are_sentence_case",
                               "test_labels_are_written_in_sentence_case_without_colons_or_glyphs",
                               '_RUN_LABEL = "▶  Subset"\n\ndef build(p):\n    return buttons.primary(_RUN_LABEL, p)\n',
                               '_RUN_LABEL = "Subset"\n\ndef build(p):\n    return buttons.primary(_RUN_LABEL, p)\n'),
    # A figure's title and axis labels, and the string a ``*_title`` helper returns, are read beside the page's words.
    "sentence_case_figure_text": ("tests.test_labels_are_sentence_case",
                                  "test_labels_are_written_in_sentence_case_without_colons_or_glyphs",
                                  'def draw(ax):\n    ax.set_ylabel("Cumulative Probability")\n',
                                  'def draw(ax):\n    ax.set_ylabel("Cumulative probability")\n'),
    "sentence_case_title_helper": ("tests.test_labels_are_sentence_case",
                                   "test_labels_are_written_in_sentence_case_without_colons_or_glyphs",
                                   'def fraction_title(key):\n    return "Fraction of Cells Above Threshold"\n',
                                   'def fraction_title(key):\n    return "Fraction of cells above threshold"\n'),
    # A label holding nothing but a glyph standing in for an icon: the lone-sign exemption for a "×" between two
    # fields once let a drag grip's braille ⣿ through (tracker row P4). The clean side is that "×", which is text.
    "sentence_case_lone_glyph_label": ("tests.test_labels_are_sentence_case",
                                       "test_labels_are_written_in_sentence_case_without_colons_or_glyphs",
                                       'def grip():\n    return QLabel("⣿")\n',
                                       'def times():\n    return QLabel("×")\n'),
    "sentence_case_default": ("tests.test_labels_are_sentence_case",
                              "test_labels_are_written_in_sentence_case_without_colons_or_glyphs",
                              'def build(p, text="Start The Run"):\n    return buttons.primary(text, p)\n',
                              'def build(p, text="Run batch export"):\n    return buttons.primary(text, p)\n'),
    "color_spelling": ("tests.test_color_is_the_one_spelling", "test_the_interface_spells_it_color",
                       'def build(b):\n    b.setToolTip("Pick the colour of the outline")\n',
                       'def build(b, s):\n    b.setToolTip("Pick the color of the outline")\n    s["colour_by"] = 1\n'),
    # The evasions that held 101 sites past the first version of the guard: a spec's label, a section name, a
    # figure's note. The clean side holds a saved key and a style sheet's comment, which are not words.
    "color_spelling_spec_label": ("tests.test_color_is_the_one_spelling", "test_the_interface_spells_it_color",
                                  'SPEC = ControlSpec(id="by", label="Colour by", place=k.band("x"))\n',
                                  'SPEC = ControlSpec(id="by", label="Color by", place=k.band("x"))\n'),
    "color_spelling_section": ("tests.test_color_is_the_one_spelling", "test_the_interface_spells_it_color",
                               'SPEC = ControlSpec(id="cmap", label="Map", place=k.appearance("Colours"))\n',
                               'SPEC = ControlSpec(id="cmap", label="Map", place=k.appearance("Colors"))\n'
                               'CONFIG = {"colour": 1, "key": "segmentation/colour/a"}\n'),
    "color_spelling_figure_note": ("tests.test_color_is_the_one_spelling", "test_the_interface_spells_it_color",
                                   'def draw(ax, n):\n    ax.text(0, 0, f"Dots coloured by {n}")\n',
                                   'def draw(ax, n):\n    ax.text(0, 0, f"Dots colored by {n}")\n'
                                   '    return "QLabel { color: red; } /* the canvas colour */"\n'),
    # A page named in prose keeps its name's capitals; any other capital mid-sentence is Title Case.
    "sentence_case_page_name": ("tests.test_labels_are_sentence_case",
                                "test_labels_are_written_in_sentence_case_without_colons_or_glyphs",
                                'def build(lbl):\n    lbl.setText("Draw one on the Scatter Plot Panel")\n',
                                'def build(lbl):\n    lbl.setText("Draw one on the Scatter Plot tab")\n'),
    # A timepoint written by hand, in the two shapes the sweep found most (U10); the clean side writes it through
    # util.timepoint and leaves a duration alone.
    "timepoint_by_hand": ("tests.test_a_timepoint_is_written_one_way", "test_a_timepoint_is_written_by_util_timepoint",
                          'def caption(well, tp):\n    return f"{well}  T:{tp}"\n',
                          'from util.timepoint import label\n\ndef caption(well, tp):\n    return f"{well}  {label(tp)}"\n'),
    "timepoint_hours_suffix": ("tests.test_a_timepoint_is_written_one_way",
                               "test_a_timepoint_is_written_by_util_timepoint",
                               'def legend(t):\n    return f"t={t:g}h"\n',
                               'def legend(t, n):\n    return f"{n} hits"\n'),
    "button_by_hand": ("tests.test_buttons_have_one_of_four_kinds",
                       "test_a_pane_builds_its_buttons_through_ui_buttons",
                       'def build(p):\n    return QPushButton("Run", p)\n',
                       'def build(p):\n    return buttons.primary("Run", p)\n'),
}


@pytest.mark.parametrize("case", sorted(DESIGN_GUARD_CASES))
def test_design_guard_catches_its_violation(tmp_path, monkeypatch, case):
    module, test, bad_src, _good = DESIGN_GUARD_CASES[case]
    # Under a pane's path, so the button guard (which reads panes only) reads it too.
    bad = _write(tmp_path, f"review/bad_{case}.py", bad_src)
    exc = _run_scan(monkeypatch, module, test, [bad])
    assert exc is not None and f"bad_{case}.py" in str(exc)


@pytest.mark.parametrize("case", sorted(DESIGN_GUARD_CASES))
def test_design_guard_clears_the_right_way(tmp_path, monkeypatch, case):
    module, test, _bad, good_src = DESIGN_GUARD_CASES[case]
    good = _write(tmp_path, f"review/good_{case}.py", good_src)
    assert _run_scan(monkeypatch, module, test, [good]) is None

# ── the surface guards (tests/_surface_guards.py) ─────────────────────────────
#
# Each scan is handed a synthetic tree. The violations are the shapes the
# application held when the guards were written, plus the spellings that would
# walk past a narrower scan: an aliased import, the class reached through its
# module, the chained ``addAction(...).setCheckable(True)``, the keyword form,
# and matplotlib's double click read with ``getattr``.

def _surface_tree(body: str, rel: str = "review/features/x/view.py"):
    import ast
    import textwrap
    return [(rel, ast.parse(textwrap.dedent(body)))]


SURFACE_VIOLATIONS = {
    "a widget action": ("widget_actions", """
        from PySide6.QtWidgets import QMenu, QWidgetAction
        def build(menu):
            wa = QWidgetAction(menu)
            menu.addAction(wa)
        """),
    "a widget action under an alias": ("widget_actions", """
        from PySide6.QtWidgets import QWidgetAction as WA
        def build(menu):
            menu.addAction(WA(menu))
        """),
    "a popover": ("popovers", """
        from widgets.popover import Popover
        def pick(anchor):
            Popover(anchor).show()
        """),
    "a popover under an alias": ("popovers", """
        from widgets.popover import Popover as Bubble
        def pick(anchor):
            Bubble(anchor)
        """),
    "a popover through its module": ("popovers", """
        from widgets import popover
        def pick(anchor):
            popover.Popover(anchor)
        """),
    "a checkable action": ("checkable_menu_actions", """
        def fill(menu):
            act = menu.addAction("Outline")
            act.setCheckable(True)
        """),
    "a checkable action, chained": ("checkable_menu_actions", """
        def fill(menu):
            menu.addAction("Outline").setCheckable(True)
        """),
    "a checkable action by keyword": ("checkable_menu_actions", """
        from PySide6.QtGui import QAction
        def fill(menu):
            menu.addAction(QAction("Outline", menu, checkable=True))
        """),
    "a submenu": ("submenus", """
        def fill(menu):
            sub = menu.addMenu("Quality")
            sub.addAction("High")
        """),
    "the old picker imported": ("old_picker_importers", """
        from widgets.checkable_dropdown import CheckableDropdown
        """),
    "the old picker imported as a module": ("old_picker_importers", """
        from widgets import checkable_dropdown
        """),
    "a check-list of boxes in a menu": ("check_list_builds", """
        from PySide6.QtWidgets import QCheckBox, QMenu, QWidgetAction
        def open_timepoints(button, tps):
            menu = QMenu(button)
            for tp in tps:
                box = QCheckBox(tp)
        """),
    "a check-list of ticked actions": ("check_list_builds", """
        from PySide6.QtWidgets import QMenu
        def layers(button, names):
            menu = QMenu(button)
            for name in names:
                act = menu.addAction(name)
                act.setCheckable(True)
        """),
    "a custom context menu": ("gesture_sites", """
        def wire(table, handler):
            table.customContextMenuRequested.connect(handler)
        """),
    "a double click handler": ("gesture_sites", """
        class Table:
            def mouseDoubleClickEvent(self, ev):
                self.edit()
        """),
    "a matplotlib double click": ("gesture_sites", """
        def on_press(event):
            if event.dblclick:
                edit()
        """),
    "a matplotlib double click read by name": ("gesture_sites", """
        def on_press(event):
            if getattr(event, "dblclick", False):
                edit()
        """),
    "a control shown on hover": ("gesture_sites", """
        class Row:
            def enterEvent(self, ev):
                self.remove_button.show()
        """),
    "a control shown on a hover event": ("gesture_sites", """
        from PySide6.QtCore import QEvent
        class Card:
            def eventFilter(self, obj, event):
                if event.type() == QEvent.Enter:
                    self.tools.setVisible(True)
                return False
        """),
}

SURFACE_CLEAN = {
    "widget_actions": """
        def build(menu, on_save):
            menu.addAction("Save figure…").triggered.connect(on_save)
        """,
    "popovers": """
        from review.core import inspector_service
        def pick(ctx, page):
            inspector_service.push(ctx, "colour", "Colour", page)
        """,
    "checkable_menu_actions": """
        def build(button):
            button.setCheckable(True)        # a toggle button, not a menu entry
        """,
    "submenus": """
        def fill(menu, on_high):
            menu.addAction("High").triggered.connect(on_high)
        """,
    "old_picker_importers": """
        from widgets.multi_select import MultiSelect
        """,
    "check_list_builds": """
        from PySide6.QtWidgets import QCheckBox
        def options(layout, names):
            for name in names:               # boxes on a page, in no menu
                layout.addWidget(QCheckBox(name))
        """,
    "gesture_sites": """
        class Row:
            def enterEvent(self, ev):
                self._hovered = True         # a highlight, nothing revealed
                self.update()
        """,
}


@pytest.mark.parametrize("shape", sorted(SURFACE_VIOLATIONS))
def test_surface_guard_catches(shape):
    from tests import _surface_guards as scan
    fn, body = SURFACE_VIOLATIONS[shape]
    sites = getattr(scan, fn)(_surface_tree(body))
    assert sites, f"{fn} walked past {shape}"
    assert scan.unrostered(sites, {}), "an unrostered site was not reported"


@pytest.mark.parametrize("fn", sorted(SURFACE_CLEAN))
def test_surface_guard_clears(fn):
    from tests import _surface_guards as scan
    assert getattr(scan, fn)(_surface_tree(SURFACE_CLEAN[fn])) == []


def test_surface_guard_leaves_the_homes_of_the_components_alone():
    from tests import _surface_guards as scan
    _fn, body = SURFACE_VIOLATIONS["a popover"]
    assert scan.popovers(_surface_tree("class Popover: pass\n" + "", rel=scan.POPOVER_HOME)) == []
    _fn, body = SURFACE_VIOLATIONS["a check-list of boxes in a menu"]
    assert scan.check_list_builds(_surface_tree(body, rel=scan.MULTI_SELECT_HOME)) == []


def test_a_surface_roster_entry_with_no_site_is_stale_and_a_rostered_site_is_cleared():
    from tests import _surface_guards as scan
    _fn, body = SURFACE_VIOLATIONS["a submenu"]
    sites = scan.submenus(_surface_tree(body))
    key = (sites[0][0], sites[0][1])
    assert scan.unrostered(sites, {key: "kept: one level"}) == []
    assert scan.stale(sites, {key: "kept", ("gone.py", "f"): "kept"}) == ["gone.py f()"]


@pytest.mark.parametrize("body", [
    'def open_(button):\n    button.setText("Done ✕")\n',
    'def dock(button, docked):\n    button.setText("Hide controls" if docked else "Controls")\n',
    'CLOSE = "Close ✕"\n',
])
def test_close_spelling_guard_catches(body):
    import ast

    from tests import test_one_way_to_close_a_panel as guard
    assert guard.spellings([("review/x.py", ast.parse(body))])


def test_close_spelling_guard_clears_a_docstring_and_the_one_close():
    import ast

    from tests import test_one_way_to_close_a_panel as guard
    body = 'def build(panel):\n    """It used to read Done ✕."""\n    panel.close_button.setText("Close")\n'
    assert guard.spellings([("review/x.py", ast.parse(body))]) == []


def test_the_checkable_action_guard_sees_an_owned_action(tmp_path):
    """``owned_action`` is how nearly every action in the application is built,
    and the guard once could not see one made checkable — two job-row entries
    stayed ticks past the row that converted their siblings."""
    import ast

    from tests import _surface_guards as scan

    source = (
        "from widgets.owned_action import owned_action\n"
        "def fill(menu):\n"
        "    act = owned_action(menu, 'Nothing')\n"
        "    act.setCheckable(True)\n")
    sites = scan.checkable_menu_actions([("fake.py", ast.parse(source))])
    assert [s[1] for s in sites] == ["fill"]


# ── the control specs' measured checks (``tests/_layout_checks.py``, ``SPEC_CHECKS``) ──
# Each is handed a few spec-rendered widgets in the state it exists to catch, then in the state it must pass. They
# read rendered widgets, so the violation is made by breaking a widget after the binder painted it — the way a
# hand-written sync or a lent-and-returned widget broke one.

def _spec_window(qtbot, specs, values, *, dialog=False):
    from PySide6.QtWidgets import QApplication, QDialog, QVBoxLayout, QWidget

    from ui.controls.binding import Binder, MappingStore
    from ui.controls.build import render_band
    from widgets.control_band import ControlBand

    win = QDialog() if dialog else QWidget()
    qtbot.addWidget(win)
    lay = QVBoxLayout(win)
    band = ControlBand(win)
    lay.addWidget(band)
    binder = Binder(MappingStore(values))
    built = render_band(band, specs, binder)
    binder.refresh()
    win.resize(900, 300)
    win.show()
    for _ in range(3):
        QApplication.processEvents()
    return win, binder, built


def _metric_spec(**kw):
    from ui.controls import spec as k
    from ui.controls.spec import ControlSpec, Option

    base = dict(id="metric", kind=k.CHOICE, label="Metric", place=k.band(), bind="p.metric",
                options=(Option("n", "Cell count"), Option("c", "Confluence")))
    base.update(kw)
    return ControlSpec(**base)


def test_spec_value_check_catches_a_control_showing_other_than_its_state(qtbot):
    from tests import _layout_checks as lc

    win, binder, built = _spec_window(qtbot, [_metric_spec()], {"p.metric": "c"})
    assert lc.spec_values_wrong(win) == []
    combo = built["metric"].widget
    combo.blockSignals(True)
    combo.setCurrentIndex(0)                # a hand-written sync that forgot one control
    combo.blockSignals(False)
    assert [f.check for f in lc.spec_values_wrong(win)] == ["spec value"]


def test_spec_value_check_reads_a_switch_s_knob_not_its_checked_flag(qtbot):
    """The review's F1: a switch synced with its signals blocked showed the opposite of its state."""
    from PySide6.QtWidgets import QApplication, QVBoxLayout, QWidget

    from tests import _layout_checks as lc
    from ui.controls import spec as k
    from ui.controls.binding import Binder, MappingStore
    from ui.controls.build import render_rows
    from ui.controls.spec import ControlSpec

    class Rows(QWidget):
        def __init__(self):
            super().__init__()
            self.lay = QVBoxLayout(self)

        def add_row(self, caption, *widgets):
            for w in widgets:
                self.lay.addWidget(w)
            return widgets[0]

    host = Rows()
    qtbot.addWidget(host)
    spec = ControlSpec(id="sig", kind=k.SWITCH, label="Show significance", place=k.appearance("Plot"), bind="p.sig")
    store = MappingStore({"p.sig": True})
    binder = Binder(store)
    built = render_rows(host, [spec], binder)
    binder.refresh()
    host.show()
    QApplication.processEvents()
    assert lc.spec_values_wrong(host) == []
    built["sig"].widget._set_knob_position(0.0)       # the knob left where the blocked toggle would have moved it
    assert [f.check for f in lc.spec_values_wrong(host)] == ["spec value"]


def test_spec_reason_check_catches_a_control_greyed_without_a_reason(qtbot):
    from tests import _layout_checks as lc

    win, _binder, built = _spec_window(
        qtbot, [_metric_spec(disabled=lambda s: "No layer draws a value.")], {"p.metric": "n"})
    assert lc.spec_disabled_without_reason(win) == []
    built["metric"].widget.setToolTip("What each dot is.")     # the reason dropped by a later setToolTip
    assert [f.check for f in lc.spec_disabled_without_reason(win)] == ["spec reason"]


def test_spec_label_check_catches_a_hidden_or_cut_label(qtbot):
    from tests import _layout_checks as lc

    win, _binder, built = _spec_window(qtbot, [_metric_spec()], {"p.metric": "n"})
    assert lc.spec_labels_clipped(win) == []
    caption = lc._caption_of(built["metric"].widget, built["metric"])
    caption.setFixedWidth(4)                                   # a label squeezed to nothing
    assert [f.check for f in lc.spec_labels_clipped(win)] == ["spec label"]
    caption.hide()                                             # a caption the phone form lost
    assert [f.check for f in lc.spec_labels_clipped(win)] == ["spec label"]


def test_wrapped_buttons_check_catches_a_row_of_buttons_on_two_lines(qtbot):
    """A row of action buttons on two lines fires; the same buttons in an OverflowRow, or a segmented control's
    segments and a list of check boxes, do not."""
    from PySide6.QtWidgets import QApplication, QCheckBox, QPushButton, QVBoxLayout, QWidget

    from tests import _layout_checks as lc
    from widgets.button_row import ButtonRow
    from widgets.overflow_row import OverflowRow

    win = QWidget()
    qtbot.addWidget(win)
    lay = QVBoxLayout(win)
    wrapping = ButtonRow(win, *[QPushButton(t) for t in ("Edit…", "Test", "Bootstrap…", "Storage…", "Delete")])
    lay.addWidget(wrapping)
    win.resize(220, 300)
    win.show()
    for _ in range(3):
        QApplication.processEvents()
    assert [f.check for f in lc.wrapped_buttons(win)] == ["wrapped buttons"]
    wrapping.hide()
    row = OverflowRow(win)
    for t in ("Edit…", "Test", "Bootstrap…", "Storage…", "Delete"):
        row.add(QPushButton(t))
    lay.addWidget(row)
    boxes = QWidget(win)
    QVBoxLayout(boxes)
    for t in ("Cells", "Metrics"):
        boxes.layout().addWidget(QCheckBox(t))
    lay.addWidget(boxes)
    for _ in range(3):
        QApplication.processEvents()
    row.fit()
    assert lc.wrapped_buttons(win) == []


def test_wrapped_buttons_check_lets_a_gallery_of_picture_cards_wrap_and_nothing_else(qtbot):
    """The Tracking viewer's relatives are picture cards in a gallery, which wraps as a contact sheet does: marked
    ``GALLERY_CARD`` they are not a row of commands; the same buttons unmarked are (a card cannot opt out by being
    built the same way as a command)."""
    from PySide6.QtWidgets import QApplication, QPushButton, QVBoxLayout, QWidget

    from tests import _layout_checks as lc
    from widgets.button_row import ButtonRow

    win = QWidget()
    qtbot.addWidget(win)
    lay = QVBoxLayout(win)
    cards = [QPushButton(t) for t in ("Parent #2", "Daughter #8", "Daughter #9", "Daughter #10")]
    lay.addWidget(ButtonRow(win, *cards))
    win.resize(220, 300)
    win.show()
    for _ in range(3):
        QApplication.processEvents()
    assert [f.check for f in lc.wrapped_buttons(win)] == ["wrapped buttons"]
    for card in cards:
        card.setProperty(lc.GALLERY_CARD, True)
    assert lc.wrapped_buttons(win) == []


def test_clipped_text_flags_a_wrapped_label_whose_widest_word_is_wider_than_the_label(qtbot):
    """A word-wrapped label breaks at spaces, after a hyphen or a slash and at a zero-width space (measured in Qt: not
    after an underscore or a dot), so a folder name made of underscores is cut off at the label's edge however many lines
    the rest takes (K4's "A01.zip is not in <folder>" was drawn 765 px wide in a 334 px frame). The same sentence with a
    zero-width space after each underscore breaks there and is clean, and a label of short words is clean."""
    from PySide6.QtWidgets import QApplication, QLabel, QVBoxLayout, QWidget

    from tests import _layout_checks as lc

    path = "/Users/someone/an_experiment_folder_named_with_underscores_and_no_spaces_at_all/day_three"
    win = QWidget()
    qtbot.addWidget(win)
    label = QLabel(f"The images for A01 were not found: A01.zip is not in {path}.", win)
    label.setWordWrap(True)
    label.setFixedWidth(200)             # a layout that cannot give the label its longest word's width (a sheet, a column)
    QVBoxLayout(win).addWidget(label)
    win.resize(200, 400)
    win.show()
    for _ in range(3):
        QApplication.processEvents()
    found = lc.clipped_text(win)
    assert [f.check for f in found] == ["text"] and "breaks only at spaces" in found[0].detail, [str(f) for f in found]
    label.setText(label.text().replace("_", "_\u200b"))
    for _ in range(3):
        QApplication.processEvents()
    assert lc.clipped_text(win) == []
    label.setText("A short sentence of short words that wraps on two lines or three.")
    for _ in range(3):
        QApplication.processEvents()
    assert lc.clipped_text(win) == []


def test_clipped_text_reads_a_rich_text_label_s_entities_as_the_characters_it_draws(qtbot):
    """A notice writes its sentence through ``html.escape``, so each apostrophe reaches the label as ``&#x27;``. The
    check read those as six characters each and flagged the Statistics notice's 84 px of text as needing 105 on every
    phone upright, where Qt's own measure, and the label's height, were 84. A rich-text label exactly as tall as Qt
    lays its text out is clean; the same label two lines short is still flagged."""
    import html as _html

    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication, QLabel, QVBoxLayout, QWidget

    from tests import _layout_checks as lc

    sentence = ("Group 'Ctrl' has 1 value and group 'Treated' has 1 value; a test needs at least 2 in 'every' group, "
                "so pick 'more' wells or a 'metric' measured in more of them.")
    win = QWidget()
    qtbot.addWidget(win)
    label = QLabel(f"<b>The test did not run.</b> {_html.escape(sentence)}", win)
    label.setTextFormat(Qt.RichText)
    label.setWordWrap(True)
    QVBoxLayout(win).addWidget(label)
    label.setFixedSize(220, label.heightForWidth(220))
    win.show()
    for _ in range(3):
        QApplication.processEvents()
    assert lc.clipped_text(win) == []
    label.setFixedHeight(label.height() - 2 * label.fontMetrics().lineSpacing())
    for _ in range(3):
        QApplication.processEvents()
    assert [f.check for f in lc.clipped_text(win)] == ["text"]


def test_wide_tables_check_flags_a_table_that_scrolls_sideways_unless_it_does_so_on_purpose(qtbot):
    """A table with more columns than its window is wide needs sideways scroll to show them and is a finding; the
    same table marked ``SCROLLS_SIDEWAYS`` (the Tracking table, fourteen columns by design) is not. The mark is the
    owner's, set where the table is built, never a list of names here."""
    from PySide6.QtWidgets import QApplication, QTableWidget, QVBoxLayout, QWidget

    from tests import _layout_checks as lc

    win = QWidget()
    qtbot.addWidget(win)
    table = QTableWidget(3, 10, win)
    table.setHorizontalScrollMode(QTableWidget.ScrollPerPixel)      # as the Tracking table is: the bar counts pixels
    for col in range(10):
        table.setColumnWidth(col, 120)
    QVBoxLayout(win).addWidget(table)
    win.resize(300, 200)
    win.show()
    for _ in range(3):
        QApplication.processEvents()
    bar = table.horizontalScrollBar()
    assert bar.isVisibleTo(win) and bar.maximum() > lc.TABLE_SLACK_PX, (bar.isVisibleTo(win), bar.maximum())
    assert [f.check for f in lc.wide_tables(win)] == ["table"]
    table.setProperty(lc.SCROLLS_SIDEWAYS, True)
    assert lc.wide_tables(win) == []


def test_spec_label_check_reads_a_captioned_command_row_across_its_caption_and_button(qtbot):
    """A command on a captioned inspector row (Bar Plots' *Order* ▸ *Reset*) names itself across the row: clean while
    the caption is shown, a finding once the caption is lost — and a plain command still needs its whole label."""
    from PySide6.QtWidgets import QApplication, QVBoxLayout, QWidget

    from tests import _layout_checks as lc
    from ui.controls import spec as k
    from ui.controls.binding import Binder, MappingStore
    from ui.controls.build import ColumnRows, render_rows
    from ui.controls.spec import ControlSpec

    spec = ControlSpec(id="reset_order", kind=k.ACTION, label="Reset order", place=k.appearance("Display"),
                       button=k.QUIET, on_press=lambda s: None, extra={"row_caption": "Order", "row_button": "Reset"})
    win = QWidget()
    qtbot.addWidget(win)
    binder = Binder(MappingStore({}))
    built = render_rows(ColumnRows(win, QVBoxLayout(win)), [spec], binder)
    binder.refresh()
    win.resize(400, 120)
    win.show()
    QApplication.processEvents()
    assert built["reset_order"].widget.text() == "Reset"
    assert lc.spec_labels_clipped(win) == []
    lc._caption_of(built["reset_order"].widget, built["reset_order"]).hide()     # the caption lost
    assert [f.check for f in lc.spec_labels_clipped(win)] == ["spec label"]


def test_spec_label_check_reads_a_form_s_buddy_label_and_only_one_naming_the_control(qtbot):
    """A control placed in a ``FormGrid`` by a host that records no caption is named by the label whose Qt buddy is
    its field — counted when its text is the spec's label, and only then."""
    from PySide6.QtWidgets import QApplication, QWidget

    from tests import _layout_checks as lc
    from ui.controls.binding import Binder, MappingStore
    from ui.controls.build import build_control
    from widgets.form_grid import FormGrid

    win = QWidget()
    qtbot.addWidget(win)
    form = FormGrid(win)
    spec = _metric_spec()
    binder = Binder(MappingStore({"p.metric": "n"}))
    widget, adapter = build_control(spec, None, store=binder.store)
    binder.attach(spec, widget, adapter, home="card")                 # no label recorded
    from PySide6.QtWidgets import QLabel

    caption = form.add_row(spec.label, widget, QLabel("units"))    # two controls: the form holds them in a field
    binder.refresh()
    win.resize(500, 200)
    win.show()
    QApplication.processEvents()
    assert lc.spec_labels_clipped(win) == []
    caption.setText("Something else")                                 # a buddy that names another thing
    assert [f.check for f in lc.spec_labels_clipped(win)] == ["spec label"]


def test_dialog_default_check_catches_enter_going_elsewhere(qtbot):
    from tests import _layout_checks as lc
    from ui.controls import spec as k
    from ui.controls.spec import ControlSpec, Placement

    specs = [ControlSpec(id="save", kind=k.ACTION, label="Save", place=Placement(k.DIALOG_FOOT), button=k.PRIMARY,
                         on_press=lambda s: None)]
    win, _binder, built = _spec_window(qtbot, specs, {}, dialog=True)
    built["save"].widget.setDefault(True)
    assert lc.dialog_primary_is_default(win) == []
    built["save"].widget.setDefault(False)
    assert [f.check for f in lc.dialog_primary_is_default(win)] == ["default"]


def test_spec_value_check_skips_a_separator_and_still_catches_a_wrong_entry(qtbot):
    """A choice with a rule between its entries: the check must neither read the rule as a value nor miss a control
    showing the wrong entry across it."""
    from tests import _layout_checks as lc
    from ui.controls.spec import Option, separator

    spec = _metric_spec(options=(Option("n", "Cell count"), separator(), Option("c", "Confluence")))
    win, binder, built = _spec_window(qtbot, [spec], {"p.metric": "c"})
    assert lc.spec_values_wrong(win) == []
    combo = built["metric"].widget
    combo.blockSignals(True)
    combo.setCurrentIndex(0)
    combo.blockSignals(False)
    assert [f.check for f in lc.spec_values_wrong(win)] == ["spec value"]


def test_spec_value_check_skips_a_heading_and_still_catches_a_wrong_entry(qtbot):
    """A choice with a caption row among its entries: the check must neither read the caption as a value nor miss a
    control showing the wrong entry beneath it."""
    from tests import _layout_checks as lc
    from ui.controls.spec import Option, heading

    spec = _metric_spec(options=(heading("Counts"), Option("n", "Cell count"), heading("Areas"),
                                 Option("c", "Confluence")))
    win, binder, built = _spec_window(qtbot, [spec], {"p.metric": "c"})
    assert lc.spec_values_wrong(win) == []
    combo = built["metric"].widget
    combo.blockSignals(True)
    combo.setCurrentIndex(1)
    combo.blockSignals(False)
    assert [f.check for f in lc.spec_values_wrong(win)] == ["spec value"]


# ── ``cut off``: a control past its scroll area's right edge with no sideways scroll bar (``tests/_layout_checks.py``) ──

def _segmented_in_area(qtbot, width: int):
    """A four-segment control (the *Show* row's Bars, Beeswarm, Violin, Histogram) in a row of a scroll area about
    *width* px wide. The row's holder does not report its width to the area (an ``Ignored`` horizontal policy), so the
    content widget takes the viewport's width and a row wider than that spills past the edge instead of scrolling —
    the content fits, and ``scroll`` is satisfied."""
    from PySide6.QtWidgets import (
        QApplication, QHBoxLayout, QLabel, QScrollArea, QSizePolicy, QVBoxLayout, QWidget,
    )

    from widgets.segmented_control import SegmentedControl

    win = QWidget()
    qtbot.addWidget(win)
    outer = QVBoxLayout(win)
    area = QScrollArea()
    area.setWidgetResizable(True)
    body = QWidget()
    rows = QVBoxLayout(body)
    holder = QWidget()
    holder.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
    row = QHBoxLayout(holder)
    row.addWidget(QLabel("Show"))
    seg = SegmentedControl()
    for text in ("Bars", "Beeswarm", "Violin", "Histogram"):
        seg.addSegment(text)
    seg.setMinimumWidth(seg.sizeHint().width())
    row.addWidget(seg)
    rows.addWidget(holder)
    area.setWidget(body)
    outer.addWidget(area)
    win.resize(width, 200)
    win.show()
    for _ in range(3):
        QApplication.processEvents()
    return win, seg


def test_cut_off_check_catches_a_segmented_control_past_the_area_s_edge(qtbot):
    from tests import _layout_checks as lc

    seg_width = 200
    win, seg = _segmented_in_area(qtbot, seg_width)
    found = lc.cut_off_controls(win)
    assert [f.check for f in found] == ["cut off"], f"at {seg_width} px: {found}"
    assert found[0].widget.startswith("SegmentedControl"), "the segmented control is named, not each segment"
    # The generic check is satisfied — the content widget is exactly the viewport's width — which is the gap.
    assert lc.clipped_scroll_content(win) == []


def test_cut_off_check_passes_a_row_that_fits(qtbot):
    from tests import _layout_checks as lc

    seg_width = 4 * 200
    win, seg = _segmented_in_area(qtbot, seg_width)
    assert lc.cut_off_controls(win) == [], f"at {seg_width} px"


def test_cut_off_check_leaves_a_scrolling_area_to_its_scroll_bar(qtbot):
    """With the horizontal scroll bar showing, the end of the row can be reached: not cut off."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication, QScrollArea

    from tests import _layout_checks as lc

    win, _seg = _segmented_in_area(qtbot, 200)
    area = win.findChild(QScrollArea)
    area.setWidgetResizable(False)
    area.widget().resize(area.widget().layout().minimumSize().width() + 400, 80)
    area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOn)
    QApplication.processEvents()
    assert area.horizontalScrollBar().isVisibleTo(win)
    assert lc.cut_off_controls(win) == []


def test_squeezed_chrome_check_catches_a_mode_bar_given_less_than_its_labels_need(qtbot):
    """A mode bar in a bar too narrow for it fires (the sideways phone: 243 px of 252); the same bar with room, and a
    narrow button outside the window's chrome, do not."""
    from PySide6.QtWidgets import QApplication, QHBoxLayout, QPushButton, QVBoxLayout, QWidget

    from tests import _layout_checks as lc
    from widgets.mode_bar import ModeBar

    win = QWidget()
    qtbot.addWidget(win)
    col = QVBoxLayout(win)
    bar_host = QWidget(win)
    bar_lay = QHBoxLayout(bar_host)
    bar = ModeBar(bar_host)
    for name in ("Review", "Analyze", "Datasets"):
        bar.addSegment(name)
    bar_lay.addWidget(bar)
    col.addWidget(bar_host)
    other = QPushButton("A long label outside the chrome", win)
    other.setFixedWidth(40)
    col.addWidget(other)
    bar_lay.setContentsMargins(0, 0, 0, 0)
    bar_lay.setSizeConstraint(QHBoxLayout.SetNoConstraint)
    col.setSizeConstraint(QVBoxLayout.SetNoConstraint)
    win.show()
    least = bar.minimumSizeHint().width()
    bar_host.setFixedWidth(least - 9)               # the layout gives the bar less than its labels need
    for _ in range(3):
        QApplication.processEvents()
    assert bar.width() < least
    assert [f.check for f in lc.squeezed_chrome(win)] == ["squeezed"]
    bar_host.setFixedWidth(least)
    for _ in range(3):
        QApplication.processEvents()
    assert lc.squeezed_chrome(win) == []


def test_squeezed_chrome_check_leaves_a_control_fixed_narrower_on_purpose(qtbot):
    """Sideways the phone's ☰ and ⋯ are fixed 44 pt squares, a point under their icon's hint, by design: no finding."""
    from PySide6.QtWidgets import QApplication, QHBoxLayout, QToolButton, QWidget

    from tests import _layout_checks as lc
    from widgets.mode_bar import ModeBar

    win = QWidget()
    qtbot.addWidget(win)
    lay = QHBoxLayout(win)
    menu = QToolButton(win)
    menu.setText("Menu")
    menu.setFixedWidth(max(1, menu.minimumSizeHint().width() - 1))
    bar = ModeBar(win)
    bar.addSegment("Review")
    lay.addWidget(menu)
    lay.addWidget(bar)
    win.show()
    for _ in range(3):
        QApplication.processEvents()
    assert lc.squeezed_chrome(win) == []


def _column_of_buttons(qtbot, n: int):
    """A window holding a host whose height the test fixes, and in it a column (no floor of its own) of *n* buttons
    40 px tall at least."""
    from PySide6.QtWidgets import QPushButton, QVBoxLayout, QWidget

    win = QWidget()
    qtbot.addWidget(win)
    QVBoxLayout(win)
    host = QWidget(win)
    host.setObjectName("Host")
    QVBoxLayout(host).setContentsMargins(0, 0, 0, 0)
    column = QWidget(host)
    column.setObjectName("Column")
    col = QVBoxLayout(column)
    col.setContentsMargins(0, 0, 0, 0)
    buttons_ = [QPushButton(f"Button {i}", column) for i in range(n)]
    for b in buttons_:
        b.setMinimumHeight(40)
        col.addWidget(b)
    host.layout().addWidget(column)
    win.layout().addWidget(host)
    win.show()
    return win, host, column, buttons_


def _settle():
    from PySide6.QtWidgets import QApplication

    for _ in range(3):
        QApplication.processEvents()


def test_under_least_check_catches_a_column_given_less_than_its_buttons_need(qtbot):
    """The Progress shape: a column of five 40 px buttons in a host held to 100 px. The column is laid out 100 px
    tall against the 200 its buttons need, so they are cut off at its foot (or, in a layout that shares the
    shortfall out, drawn over one another): one finding, at the column. With room for them, none."""
    from tests import _layout_checks as lc

    win, host, column, buttons_ = _column_of_buttons(qtbot, 5)
    host.setFixedHeight(100)
    _settle()
    assert column.height() == 100 < column.minimumSizeHint().height()
    found = lc.laid_out_under_least(win)
    assert [(f.check, f.widget) for f in found] == [("under least", "QWidget#Column")]
    assert f"×100 px of the {column.minimumSizeHint().width()}×{column.minimumSizeHint().height()}" in found[0].detail
    host.setFixedHeight(column.minimumSizeHint().height())
    _settle()
    assert lc.laid_out_under_least(win) == []


def test_under_least_check_leaves_a_widget_capped_on_purpose_and_one_that_ignores_its_hint(qtbot):
    """A widget whose maximum is under its hint was capped on purpose (Progress caps its plate at the size that
    fits), and one whose policy is Ignored asks for nothing: neither is a finding however short."""
    from PySide6.QtWidgets import QSizePolicy

    from tests import _layout_checks as lc

    win, host, column, buttons_ = _column_of_buttons(qtbot, 2)
    capped, ignoring = buttons_
    capped.setMinimumHeight(0)
    capped.setMaximumHeight(8)
    ignoring.setMinimumHeight(0)
    ignoring.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Ignored)
    column.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Ignored)
    host.setFixedHeight(16)
    _settle()
    assert ignoring.height() < ignoring.minimumSizeHint().height()
    assert lc.laid_out_under_least(win) == []


# ── a row of buttons is one shared row ─────────────────────────────────────

ROW_OF_BUTTONS_VIOLATIONS = {
    # The shape #1391 converted twelve times: factory buttons laid into a box layout.
    "factories": ("def build(p):\n    lay = QHBoxLayout(p)\n    lay.addWidget(buttons.default('A', p))\n"
                  "    lay.addWidget(buttons.quiet('B', p))\n"),
    # Bound to names first, then laid out — the commonest spelling in the tree.
    "named": ("def build(p):\n    row = QHBoxLayout(p)\n    a = buttons.default('A', p)\n    b = buttons.primary('B', p)\n"
              "    row.addWidget(a)\n    row.addWidget(b)\n"),
    # Spec buttons from render_actions, laid out in a loop: the A3 sites.
    "spec_loop": ("def build(p, binder):\n    row = QHBoxLayout()\n"
                  "    for b in render_actions(SPECS, binder):\n        row.addWidget(b)\n"),
    # Unpacked, onto attributes.
    "spec_unpacked": ("def build(self, binder):\n    lay = QHBoxLayout(self)\n"
                      "    self._a, self._b = render_actions([A, B], binder)\n"
                      "    lay.addWidget(self._a)\n    lay.addWidget(self._b)\n"),
    # Raw Qt buttons given text (the compose popover's Cancel / OK).
    "qt_text": ("def build(p):\n    br = QHBoxLayout()\n    br.addWidget(QPushButton('Cancel'))\n"
                "    br.addWidget(QPushButton('OK'))\n"),
    # The shapes the PR's review fed the first scan, each of which it missed.
    "annotated": ("def build(p):\n    lay: QHBoxLayout = QHBoxLayout(p)\n    lay.addWidget(buttons.default('A', p))\n"
                  "    lay.addWidget(buttons.quiet('B', p))\n"),
    "insert_and_text_kw": ("def build(p):\n    lay = QHBoxLayout(p)\n    lay.addWidget(QPushButton(text='Open'))\n"
                           "    lay.insertWidget(0, QPushButton(text='Close'))\n"),
    "qboxlayout": ("def build(p):\n    lay = QBoxLayout(QBoxLayout.LeftToRight, p)\n"
                   "    lay.addWidget(buttons.default('A', p))\n    lay.addWidget(buttons.default('B', p))\n"),
    "menu_buttons": ("def build(p):\n    lay = QHBoxLayout(p)\n    lay.addWidget(make_action_menu_button('Edit', p))\n"
                     "    lay.addWidget(make_popover_button('Share', p))\n"),
    # A button marked one glyph wide for a phone is still a button (``widgets.touch_glyph.mark`` returns it).
    "touch_marked": ("def build(p):\n    lay = QHBoxLayout(p)\n    a = touch_glyph.mark(QPushButton('All', p))\n"
                     "    lay.addWidget(a)\n    lay.addWidget(QPushButton('None', p))\n"),
}


@pytest.mark.parametrize("shape", sorted(ROW_OF_BUTTONS_VIOLATIONS))
def test_row_of_buttons_guard_catches_a_hand_laid_row(tmp_path, monkeypatch, shape):
    path = _write(tmp_path, "pane/view.py", ROW_OF_BUTTONS_VIOLATIONS[shape])
    exc = _run_scan(monkeypatch, "tests.test_a_row_of_buttons_is_one_shared_row",
                    "test_no_row_of_buttons_is_laid_out_by_hand", [path])
    assert exc is not None and "buttons laid into" in str(exc)


ROW_OF_BUTTONS_CLEAN = {
    "shared_row": ("def build(p, binder):\n    row, _ = render_action_row(SPECS, binder, parent=p)\n"),
    "overflow_row": ("def build(p):\n    row = OverflowRow(p)\n    row.add(buttons.default('A', p))\n"
                     "    row.add(buttons.quiet('B', p))\n"),
    # A compound control's glyphs (a stepper's − and +) and a list row's icon buttons are no row of commands.
    "glyphs": ("def build(self):\n    lay = QHBoxLayout(self)\n    self._minus = QToolButton(self)\n"
               "    self._plus = QToolButton(self)\n    lay.addWidget(self._minus)\n    lay.addWidget(self._plus)\n"
               "    lay.addWidget(buttons.icon_button('x', 'Delete'))\n"),
    # One button beside a field.
    "one": "def build(p):\n    row = QHBoxLayout(p)\n    row.addWidget(QLineEdit(p))\n    row.addWidget(buttons.default('Browse…', p))\n",
}


@pytest.mark.parametrize("shape", sorted(ROW_OF_BUTTONS_CLEAN))
def test_row_of_buttons_guard_clears_a_shared_row(tmp_path, monkeypatch, shape):
    path = _write(tmp_path, "pane/view.py", ROW_OF_BUTTONS_CLEAN[shape])
    assert _run_scan(monkeypatch, "tests.test_a_row_of_buttons_is_one_shared_row",
                     "test_no_row_of_buttons_is_laid_out_by_hand", [path]) is None


# ── plot text sizes are roles ───────────────────────────────────────────────

PLOT_SIZE_VIOLATIONS = {
    "text": "def draw(ax):\n    ax.text(0, 0, 'n = 3', fontsize=7)\n",
    "float": "def draw(ax):\n    ax.set_title('A', fontsize=8.5)\n",
    "ticks": "def draw(ax):\n    ax.tick_params(labelsize=6)\n",
    "legend_title": "def draw(ax):\n    ax.legend(title='Wells', title_fontsize=9)\n",
    # The three the PR's review found live after the first version of the guard passed.
    "setter": "def draw(leg):\n    leg.get_title().set_fontsize(7)\n",
    "own_keyword": "def draw(panel):\n    panel.export(group=1, legend_fontsize=7)\n",
    "default": "def annotate(items, axes, fontsize=8, xs=None):\n    return None\n",
}


@pytest.mark.parametrize("shape", sorted(PLOT_SIZE_VIOLATIONS))
def test_plot_size_guard_catches_a_literal(tmp_path, monkeypatch, shape):
    path = _write(tmp_path, "pane/renderer.py", PLOT_SIZE_VIOLATIONS[shape])
    exc = _run_scan(monkeypatch, "tests.test_hardcoded_tokens", "test_no_literal_plot_text_sizes", [path])
    assert exc is not None and "Plot text size" in str(exc)


def test_plot_size_guard_clears_a_role(tmp_path, monkeypatch):
    path = _write(tmp_path, "pane/renderer.py",
                  "def draw(ax):\n    ax.text(0, 0, 'n', fontsize=theme.PlotType.caption)\n"
                  "    ax.set_title('A', fontsize=theme.PlotType.small * 0.8)\n")
    assert _run_scan(monkeypatch, "tests.test_hardcoded_tokens", "test_no_literal_plot_text_sizes", [path]) is None


@pytest.mark.parametrize("call", ["setMaximumWidth", "setFixedWidth"])
def test_spec_ceiling_guard_catches_a_ceiling_set_by_hand(tmp_path, monkeypatch, call):
    """The Cell Gating optimizer's shape: a spec's ``max_width`` put on its widget again after building it."""
    bad = _write(tmp_path, "bad.py", f"def f(w, spec):\n    w.{call}(spec.max_width)\n")
    exc = _run_scan(monkeypatch, "tests.test_touch_targets_on_a_phone",
                    "test_no_code_puts_a_spec_s_ceiling_on_its_widget_by_hand", [bad])
    assert exc is not None and "bad.py:2" in str(exc), exc


def test_spec_ceiling_guard_clears_the_builder_s_own_call(tmp_path, monkeypatch):
    ok = _write(tmp_path, "ok.py", "def f(w, spec, theme):\n    theme.hold_desk_ceiling(w, spec.max_width)\n")
    assert _run_scan(monkeypatch, "tests.test_touch_targets_on_a_phone",
                     "test_no_code_puts_a_spec_s_ceiling_on_its_widget_by_hand", [ok]) is None



# ── every ssh command is packed ─────────────────────────────────────────────

SSH_SENDS = {
    "unpacked": "def go(host, cmd):\n    return host.ssh_argv() + [cmd]\n",
    "a_function_named_like_a_packer_only_in_part": "def go(host, cmd):\n    return host.ssh_argv() + [launch_commands(cmd)]\n",
}


@pytest.mark.parametrize("shape", sorted(SSH_SENDS))
def test_the_packed_command_guard_catches_an_unpacked_send(tmp_path, monkeypatch, shape):
    bad = _write(tmp_path, "bad_send.py", SSH_SENDS[shape])
    exc = _run_scan(monkeypatch, "tests.test_every_ssh_command_is_packed",
                    "test_every_command_sent_after_ssh_argv_is_packed_or_a_grouped_script", [bad])
    assert exc is not None, f"the {shape} send went uncaught"
    assert "bad_send.py" in str(exc)


def test_the_packed_command_guard_clears_the_launch_command_and_the_packer(tmp_path, monkeypatch):
    good = _write(tmp_path, "good_send.py",
                  "def a(host, p):\n    return host.ssh_argv() + [launch_command(p)]\n\n\n"
                  "def b(host, c):\n    return host.ssh_argv() + [pack_for_login_shell(c)]\n")
    assert _run_scan(monkeypatch, "tests.test_every_ssh_command_is_packed",
                     "test_every_command_sent_after_ssh_argv_is_packed_or_a_grouped_script", [good]) is None


# ── nothing that stays reaches into the Tracking feature (row J14) ──────────

#: file, text: each a reach the scan in ``tests/test_track_feature_removable.py`` once missed or could miss. A relative
#: import is resolved against the file's own package; a name built at run time by an f-string, a join or a variable is
#: not decided by any scan, and the removal tests that run the app are what catch one.
TRACKING_REACHES = {
    "relative_import_of_a_name": ("review/data/data_loading.py",
                                  "def f():\n    from .track_join import TRACK_COLUMNS\n"),
    "relative_import_of_the_module": ("review/data/narrow_rows.py", "from . import track_store\n"),
    "relative_import_from_the_parent": ("review/core/x.py", "def f():\n    from ..data import track_store\n"),
    "relative_import_of_the_pages_package": ("review/features/scatter/y.py", "from .. import tracking\n"),
    "attribute_chain": ("services/a.py",
                        "import review.data\n\n\ndef f():\n    return review.data.track_store.load_well_tracks\n"),
    "module_colon_attribute_string": ("ui/b.py", "SPEC = 'review.data.track_join:apply_tracks_to_cache'\n"),
    "import_module_with_a_package_argument": ("services/c.py", "import importlib\n\n\ndef f():\n"
                                              "    return importlib.import_module('.track_join', 'review.data')\n"),
    "path_without_its_suffix": ("util/d.py", "P = 'review/data/track_store'\n"),
    "path_with_backslashes": ("util/e.py", "P = 'review\\\\data\\\\track_store.py'\n"),
    "two_constants_added": ("util/f.py", "M = 'review.data.' + 'track_store'\n"),
}


@pytest.mark.parametrize("shape", sorted(TRACKING_REACHES))
def test_the_tracking_removal_scan_catches_each_reach(shape):
    from tests._repo_scan import parse_text
    from tests.test_track_feature_removable import offenders

    name, text = TRACKING_REACHES[shape]
    assert offenders([(name, parse_text(text, name))]), f"the {shape} reach went uncaught"


#: An allowed file, and the same import placed where it runs when the module is imported.
TRACKING_IMPORTS_AT_MODULE_LEVEL = {
    "inside_a_try": "try:\n    from analyze.tracking_section import X\nexcept ModuleNotFoundError:\n    X = None\n",
    "inside_an_if": "if True:\n    from analyze.tracking_section import X\n",
    "in_a_class_body": "class Holder:\n    from analyze.tracking_section import X\n",
    "in_a_class_body_beside_the_function": ("def tracking_section_mixin():\n    pass\n\n\nclass Holder:\n"
                                            "    from analyze.tracking_section import X\n"),
}


@pytest.mark.parametrize("shape", sorted(TRACKING_IMPORTS_AT_MODULE_LEVEL))
def test_the_tracking_removal_scan_catches_an_allowed_import_that_runs_at_import(shape):
    from tests._repo_scan import parse_text
    from tests.test_track_feature_removable import offenders

    name, text = "analyze/tracking_hook.py", TRACKING_IMPORTS_AT_MODULE_LEVEL[shape]
    assert offenders([(name, parse_text(text, name))]), f"the {shape} import went uncaught"


def test_the_tracking_removal_scan_clears_the_allowed_lazy_import_and_an_unrelated_relative_one():
    from tests._repo_scan import parse_text
    from tests.test_track_feature_removable import offenders

    lazy = ("def tracking_section_mixin():\n    try:\n        from analyze.tracking_section import X\n"
            "    except ModuleNotFoundError:\n        return None\n")
    assert offenders([("analyze/tracking_hook.py", parse_text(lazy, "h"))]) == []
    near = "from . import track_tables\nfrom .data_loading import get_rows\n"
    assert offenders([("review/data/narrow_rows.py", parse_text(near, "n"))]) == []


def test_the_tracking_strand_scan_names_a_module_only_the_feature_imports_and_clears_a_shared_one():
    """A module the feature alone imports, left out of its profile ``paths``, is named; one something else also imports
    is not; and a test importing it does not count as a user that stays."""
    from tests._repo_scan import parse_text
    from tests.test_track_feature_removable import stranded_by_the_removal

    sources = [
        ("review/data/track_join.py", parse_text("from review.domain import lonely, shared\n", "c")),
        ("review/domain/lonely.py", parse_text("X = 1\n", "l")),
        ("review/domain/shared.py", parse_text("Y = 2\n", "s")),
        ("review/data/data_loading.py", parse_text("from review.domain import shared\n", "d")),
        ("tests/test_lonely.py", parse_text("import review.domain.lonely\n", "t")),
    ]
    assert stranded_by_the_removal(sources) == ["review/domain/lonely.py"]


# ── the Z view stays out of saved files and out of the plot-redraw path (tests/test_zstack_view_state.py) ──

Z_VIEW_SAVED = {
    "a read of .z_view": "def snapshot(ctx):\n    return {'z': ctx.state.image_view.z_view.kind}\n",
    "an import of ZView": "from review.domain.z_view import ZView\n",
    "a computed attribute name": 'def snapshot(ctx):\n    return getattr(ctx.state.image_view, "z" + "_view")\n',
    "the whole slice dumped": "def snapshot(ctx):\n    return dataclasses.asdict(ctx.state.image_view)\n",
}


@pytest.mark.parametrize("shape", sorted(Z_VIEW_SAVED))
def test_the_z_view_saving_guard_catches(shape):
    import ast
    from tests.test_zstack_view_state import names_the_view

    assert names_the_view(ast.parse(Z_VIEW_SAVED[shape])), f"{shape} went uncaught"


def test_the_z_view_saving_guard_clears_a_block_that_reads_other_state():
    import ast
    from tests.test_zstack_view_state import names_the_view

    assert names_the_view(ast.parse("def snapshot(ctx):\n    return {'lut': ctx.state.plot.use_sem}\n")) == []


Z_STEP_ANNOUNCES = {
    "set_z_view emitting the bus signal": (
        "class S:\n    def set_z_view(self, v):\n        self.z_view = v\n"
        "        getattr(self, 'bus', None).plot_options_changed.emit(None)\n", "set_z_view"),
    "a caller redrawing the scopes": (
        "def on_key(ctx):\n    ctx.state.image_view.set_z_view(1)\n    redraw_scopes_or_defer(ctx)\n", "on_key"),
    "a caller redrawing every scope": (
        "def on_z_key(ctx, v):\n    ctx.state.image_view.set_z_view(v)\n    redraw_every_scope(ctx)\n", "on_z_key"),
    "a caller through redraw_app": (
        "def on_z_key(ctx, v):\n    ctx.state.image_view.set_z_view(v)\n    redraw_app(ctx)\n", "on_z_key"),
    "a caller through plot_orchestrator.redraw": (
        "def on_z_key(ctx, v):\n    ctx.state.image_view.set_z_view(v)\n    plot_orchestrator.redraw(ctx)\n",
        "on_z_key"),
    "a caller through redraw_scopes_after_load": (
        "def on_z_key(ctx, v):\n    ctx.state.image_view.set_z_view(v)\n    redraw_scopes_after_load(ctx)\n",
        "on_z_key"),
    "a lambda listener emitting the bus signal": (
        "ctx.state.image_view.add_z_view_listener(lambda _v: ctx.bus.plot_options_changed.emit(None))\n",
        "add_z_view_listener"),
    "a listener function redrawing every scope": (
        "def _on_z(v):\n    redraw_every_scope(ctx)\n\n"
        "def build(ctx):\n    ctx.state.image_view.add_z_view_listener(_on_z)\n", "add_z_view_listener"),
    "a listener method redrawing the scopes": (
        "class V:\n    def _on_z(self, v):\n        redraw_scopes_or_defer(self.ctx)\n"
        "    def build(self):\n        self.ctx.state.image_view.add_z_view_listener(self._on_z)\n",
        "add_z_view_listener"),
}


@pytest.mark.parametrize("shape", sorted(Z_STEP_ANNOUNCES))
def test_the_z_step_guard_catches(shape):
    import ast
    from tests.test_zstack_view_state import step_sites

    source, where = Z_STEP_ANNOUNCES[shape]
    assert [name for name, _ in step_sites(ast.parse(source))] == [where], f"{shape} went uncaught"


def test_the_z_step_guard_clears_a_step_that_only_refreshes_its_own_viewer():
    import ast
    from tests.test_zstack_view_state import step_sites

    clean = ("def on_key(ctx):\n    ctx.state.image_view.set_z_view(1)\n    refresh()\n\n"
             "def build(ctx, viewer):\n    ctx.state.image_view.add_z_view_listener(viewer.refresh)\n"
             "    ctx.state.image_view.add_z_view_listener(lambda v: viewer.refresh())\n")
    assert step_sites(ast.parse(clean)) == []


# ── the one image reader (H7) ───────────────────────────────────────────────

#: Each way a function reads an image member without ``pipeline.zstack`` that the first draft of the scan missed or
#: could miss: a bare ``tifffile.imread``, an alias of the name, an alias of the module, a module carried on an
#: object (``libs.tifffile``), a parameter named for the module, ``skimage.io.imread``, and a hand-written
#: ``TiffFile(...).asarray()``.
IMAGE_READER_VIOLATIONS = {
    "attribute": "import tifffile\n\n\ndef read(x):\n    return tifffile.imread(x)\n",
    "aliased_name": "from tifffile import imread as r\n\n\ndef read(x):\n    return r(x)\n",
    "aliased_module": "import tifffile as tf\n\n\ndef read(x):\n    return tf.imread(x)\n",
    "module_on_an_object": "def read(libs, x):\n    return libs.tifffile.imread(x)\n",
    "module_parameter": "def read(tifffile_module, x):\n    return tifffile_module.imread(x)\n",
    "skimage": "from skimage import io as sio\n\n\ndef read(x):\n    return sio.imread(x)\n",
    "imageio": "import imageio.v3 as iio\n\n\ndef read(x):\n    return iio.imread(x)\n",
    "written_out": ("import tifffile\n\n\ndef read(x):\n    with tifffile.TiffFile(x) as tif:\n"
                    "        return tif.series[0].asarray()\n"),
    "in_a_method": "from tifffile import imread\n\n\nclass A:\n    def read(self, x):\n        return imread(x)\n",
    # `TiffFile` imported under another name, then opened and decoded in one function.
    "aliased_tifffile_class": ("from tifffile import TiffFile as TF\n\n\ndef read(x):\n    with TF(x) as t:\n"
                               "        return t.asarray()\n"),
    # A module-level lambda is a scope of its own, not part of the module's statements.
    "module_level_lambda": "import tifffile\n\nREAD = lambda x: tifffile.imread(x)\n",
    "nested": ("from tifffile import imread\n\n\ndef outer():\n    def inner(x):\n        return imread(x)\n"
               "    return inner\n"),
}


@pytest.mark.parametrize("shape", sorted(IMAGE_READER_VIOLATIONS))
def test_the_one_image_reader_guard_catches_a_direct_read(shape):
    from tests._repo_scan import parse_text
    from tests.test_one_image_reader import reader_functions

    found = reader_functions(parse_text(IMAGE_READER_VIOLATIONS[shape], f"bad_{shape}.py"))
    assert found, f"the {shape} read went uncaught"


IMAGE_READER_CLEAN = {
    "the_shared_reader": ("from pipeline.zstack import read_plane\n\n\ndef read(x):\n    return read_plane(x, 0)\n"),
    "a_header_only": ("import tifffile\n\n\ndef size(x):\n    with tifffile.TiffFile(x) as tif:\n"
                      "        return tif.pages[0].imagelength\n"),
    "numpy_asarray": "import numpy as np\n\n\ndef conv(x):\n    return np.asarray(x)\n",
    "stdlib_io_and_matplotlib": ("import io\nimport matplotlib.image as mpimg\n\n\ndef read(x):\n"
                                 "    return mpimg.imread(x), io.BytesIO(x)\n"),
    "a_writer": "import tifffile\n\n\ndef write(p, a):\n    tifffile.imwrite(p, a)\n",
}


@pytest.mark.parametrize("shape", sorted(IMAGE_READER_CLEAN))
def test_the_one_image_reader_guard_clears_what_is_not_a_direct_read(shape):
    from tests._repo_scan import parse_text
    from tests.test_one_image_reader import reader_functions

    assert reader_functions(parse_text(IMAGE_READER_CLEAN[shape], f"good_{shape}.py")) == []


def test_the_one_image_reader_guard_names_the_function_and_not_the_file(monkeypatch, tmp_path):
    """An allowed function does not exempt a second reader written beside it in the same file."""
    from tests import test_one_image_reader as guard
    from tests._repo_scan import parse_text

    text = ("from tifffile import imread\n\n\ndef allowed(x):\n    return imread(x)\n\n\n"
            "def sneaked_in(x):\n    return imread(x)\n")
    monkeypatch.setattr(guard, "ALLOWED", {"pkg/m.py::allowed": "a reason of the right length for this test"})
    monkeypatch.setattr(guard, "python_sources", lambda **kw: [tmp_path / "m.py"])
    monkeypatch.setattr(guard, "rel", lambda p: "pkg/m.py")
    monkeypatch.setattr(guard, "parse_source", lambda p: parse_text(text, "m.py"))
    with pytest.raises(AssertionError, match=r"pkg/m\.py::sneaked_in"):
        guard.test_every_image_read_goes_through_zstack()


def test_the_one_image_reader_roster_liveness_catches_a_stale_entry(monkeypatch, tmp_path):
    from tests import test_one_image_reader as guard
    from tests._repo_scan import parse_text

    monkeypatch.setattr(guard, "ALLOWED", {"pipeline/zstack.py::gone": "a reason of the right length for this test"})
    monkeypatch.setattr(guard, "python_sources", lambda **kw: [tmp_path / "m.py"])
    monkeypatch.setattr(guard, "rel", lambda p: "pipeline/zstack.py")
    monkeypatch.setattr(guard, "parse_source", lambda p: parse_text("def other(x):\n    return x\n", "m.py"))
    with pytest.raises(AssertionError, match=r"pipeline/zstack\.py::gone"):
        guard.test_the_allowed_roster_is_live()


def test_kept_planes_guard_names_the_function_that_holds_the_read():
    from tests.test_zstack_shared_helpers import offenders_in
    source = ("def outer(record):\n"
              "    z = dataset_z(record)\n"
              "    def inner():\n"
              "        return z['z_plane_indices_kept']\n"
              "    return inner\n")
    found = offenders_in(source, "probe.py")
    assert len(found) == 1 and found[0].startswith("probe.py:4 ") and " in inner;" in found[0], found


# -- the header guard (tests/test_zstack_shared_helpers.py): a TIFF page's or series' shape read by hand --

HEADER_READ_VIOLATIONS = {
    "series_zero_shape": "def f(tif):\n    return tif.series[0].shape\n",
    "iterated_page_shape": "def f(tif):\n    for page in tif.pages:\n        return page.shape\n",
    "indexed_page_shape": "def f(tif):\n    return tif.pages[2].shape\n",
    "series_name_then_shape": "def f(tif):\n    s = tif.series[0]\n    return s.shape\n",
    "listed_series_item_shape": "def f(tif):\n    series = list(tif.series)\n    return series[0].shape\n",
    "page_zero_size": "def f(tif):\n    return tif.pages[0].imagelength\n",
}


@pytest.mark.parametrize("shape", sorted(HEADER_READ_VIOLATIONS))
def test_the_header_guard_catches_a_hand_read_shape(shape):
    import ast

    from tests.test_zstack_shared_helpers import _header_reads

    assert _header_reads(ast.parse(HEADER_READ_VIOLATIONS[shape])), f"the {shape} read went uncaught"


HEADER_READ_CLEAN = {
    "the_shared_header": "from pipeline.zstack import stack_header\n\n\ndef f(b):\n    return stack_header(b)[:2]\n",
    "an_array_shape": "def f(a):\n    return a.shape\n",
    "an_unrelated_loop_variable": "def f(items):\n    for item in items:\n        return item.shape\n",
    "a_name_bound_in_another_function": ("def a(tif):\n    s = tif.series[0]\n    return s.axes\n\n\n"
                                         "def b(s):\n    return s.shape\n"),
}


@pytest.mark.parametrize("shape", sorted(HEADER_READ_CLEAN))
def test_the_header_guard_clears_what_is_not_a_hand_read_shape(shape):
    import ast

    from tests.test_zstack_shared_helpers import _header_reads

    assert _header_reads(ast.parse(HEADER_READ_CLEAN[shape])) == []


# -- the Z-words guard (tests/test_zstack_shared_helpers.py): an ordinal, a Z-plane count or a handling's label
#    written by hand instead of through util.z_words / pipeline.zstack_record ---------------------------------------------

Z_WORD_VIOLATIONS = {
    "an_ordinal_suffix_table": "def f(n):\n    return f\"{n}{ {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th') }\"\n",
    "a_literal_plural_in_parentheses": "def f(n):\n    return f'{n} Z-plane(s) kept'\n",
    "a_count_built_by_hand": "def f(n):\n    return f'{n} Z-planes kept'\n",
    "a_count_with_its_own_plural": "def f(n):\n    return f'{n} Z-plane' + ('' if n == 1 else 's')\n",
    "a_noun_chosen_by_a_condition": "def f(n):\n    return 'Z-plane' if n == 1 else 'Z-planes'\n",
    "a_handling_label": "def f():\n    return 'Best-focus plane'\n",
    "the_volume_label": "LABEL = 'Whole volume (3-D)'\n",
    "a_lower_case_best_focus": "def f():\n    return 'measured on the best focus of each field'\n",
    "a_lower_case_max_projection": "def f(n):\n    return f'max projection of {n} planes'\n",
    "a_lower_case_mean_projection": "NOTE = 'the mean projection is shown'\n",
    "a_count_added_to_the_noun": "def f(n):\n    return str(n) + ' Z-planes'\n",
    "a_count_formatted_by_percent": "def f(n):\n    return '%d Z-planes' % n\n",
    "a_plane_list_joined_from_indices": "def f(held):\n    return ', '.join(str(i + 1) for i in held)\n",
    "a_plane_list_joined_from_plane_number": "def f(held):\n    return ', '.join(str(plane_number(i)) for i in held)\n",
    "a_count_formatted_by_format": "def f(n):\n    return '{} Z-planes'.format(n)\n",
}


@pytest.mark.parametrize("shape", sorted(Z_WORD_VIOLATIONS))
def test_the_z_words_guard_catches_a_hand_written_word(shape):
    import ast

    from tests.test_zstack_shared_helpers import _word_violations

    assert _word_violations(ast.parse(Z_WORD_VIOLATIONS[shape])), f"the {shape} went uncaught"


Z_WORD_CLEAN = {
    "the_shared_count": "from util.z_words import planes_phrase\n\n\ndef f(n):\n    return planes_phrase(n)\n",
    "the_shared_ordinal": "from util.z_words import ordinal\n\n\ndef f(n):\n    return ordinal(n)\n",
    "a_dict_of_other_keys": "D = {1: 'one', 2: 'two', 3: 'three'}\n",
    "a_label_inside_a_longer_sentence": "S = 'Z stacks are kept whole unless you choose Max projection only'\n",
    "a_plane_count_with_no_z": "def f(n):\n    return f'{n} planes'\n",
    "a_label_of_a_row": "L = 'Keep every nth Z-plane'\n",
    "a_docstring_that_names_the_words": "def f():\n    \"\"\"Says max projection or best focus.\"\"\"\n    return 1\n",
    "a_join_of_other_things": "def f(names):\n    return ', '.join(str(n) for n in names)\n",
    "a_plane_list_label_with_no_count": "def f(ps):\n    return 'Z-planes ' + ', '.join(ps)\n",
}


@pytest.mark.parametrize("shape", sorted(Z_WORD_CLEAN))
def test_the_z_words_guard_clears_what_is_not_a_hand_written_word(shape):
    import ast

    from tests.test_zstack_shared_helpers import _word_violations

    assert _word_violations(ast.parse(Z_WORD_CLEAN[shape])) == []


# -- the shared-singles guard (tests/test_zstack_shared_helpers.py): a max loop, a ZSpec from a block, a range split --

SINGLES_VIOLATIONS = {
    "a_max_loop_over_planes": ("import numpy as np\n\n\ndef f(planes):\n    acc = planes[0].copy()\n"
                               "    for p in planes[1:]:\n        np.maximum(acc, p, out=acc)\n    return acc\n"),
    "a_max_loop_spelled_numpy": ("import numpy\n\n\ndef f(planes, acc):\n    for p in planes:\n"
                                 "        numpy.maximum(acc, p, out=acc)\n"),
    "a_max_loop_rebinding_without_out": ("import numpy as np\n\n\ndef f(planes):\n    acc = planes[0]\n"
                                         "    for p in planes[1:]:\n        acc = np.maximum(acc, p)\n    return acc\n"),
    "a_hand_mean_loop": ("def f(planes):\n    total = planes[0].astype('float64')\n    for p in planes[1:]:\n"
                         "        total += p\n    return total / len(planes)\n"),
    "a_hand_mean_from_zeros": ("import numpy as np\n\n\ndef f(planes):\n    total = np.zeros(planes[0].shape)\n"
                               "    for p in planes:\n        total += p\n    return total / len(planes)\n"),
    "a_hand_mean_rebinding_the_sum": ("def f(planes):\n    total = planes[0].astype('float64')\n    for p in planes[1:]:\n"
                                      "        total = total + p\n    return total / len(planes)\n"),
    "a_zspec_from_get": ("def f(z):\n    return ZSpec(handling=z.get('handling'), range_index=tuple(z['range_index']))\n"),
    "a_zspec_from_a_subscript": "def f(z):\n    return ZSpec(z['handling'], None, None)\n",
    "a_range_split_by_hand": "def f(opts):\n    return [int(p) for p in str(opts['z_range_index']).split(':')]\n",
    "a_range_split_of_a_span": "def f(span):\n    return span.split(':')\n",
}


@pytest.mark.parametrize("shape", sorted(SINGLES_VIOLATIONS))
def test_the_singles_guard_catches_a_copy(shape):
    import ast

    from tests.test_zstack_shared_helpers import _singles_reads

    assert _singles_reads(ast.parse(SINGLES_VIOLATIONS[shape])), f"the {shape} copy went uncaught"


SINGLES_CLEAN = {
    "a_clip_with_out": "import numpy as np\n\n\ndef f(a):\n    np.maximum(a, 0, out=a)\n",
    "a_sum_never_divided": "def f(rows):\n    n = 0\n    for r in rows:\n        n += len(r)\n    return n\n",
    "a_zeros_sum_divided_by_a_constant": ("import numpy as np\n\n\ndef f(rows):\n    total = np.zeros(3)\n"
                                          "    for r in rows:\n        total += r\n    return total / 2.0\n"),
    "a_maximum_of_other_names": "import numpy as np\n\n\ndef f(a, b):\n    for i in range(3):\n        c = np.maximum(a, b)\n    return c\n",
    "a_zspec_of_values": "def f(kind, i):\n    return ZSpec(kind, i)\n",
    "from_block": "def f(z):\n    return ZSpec.from_block(z)\n",
    "a_split_of_a_schema": "def f(schema):\n    return schema.split(':')\n",
    "parse_range": "def f(opts):\n    return parse_range(opts['z_range_index'])\n",
}


@pytest.mark.parametrize("shape", sorted(SINGLES_CLEAN))
def test_the_singles_guard_clears_what_is_not_a_copy(shape):
    import ast

    from tests.test_zstack_shared_helpers import _singles_reads

    assert _singles_reads(ast.parse(SINGLES_CLEAN[shape])) == []


def test_the_singles_guard_exempts_only_the_home_of_the_helpers():
    import ast

    from tests.test_zstack_shared_helpers import _singles_reads

    home = SINGLES_VIOLATIONS["a_zspec_from_get"] + SINGLES_VIOLATIONS["a_max_loop_over_planes"]
    assert _singles_reads(ast.parse(home), home=True) == []
    assert len(_singles_reads(ast.parse(home), home=False)) >= 2


# -- the Z-view guard (tests/test_zstack_frame_reads_name_a_view.py): a frame decoded with no view named --

Z_VIEW_VIOLATIONS = {
    "frame_door_bare": "def f(ctx, cache):\n    return load_frame_array(ctx, cache, 'A1', 'C1', '1', '1')\n",
    "frame_door_module": "def f(ctx, cache):\n    return frame_load.load_frame_array(ctx, cache, 'A1', 'C1', '1', '1')\n",
    "frame_door_aliased": ("from review.data.frame_load import load_frame_array as _load\n\n\n"
                           "def f(ctx, cache):\n    return _load(ctx, cache, 'A1', 'C1', '1', '1')\n"),
    "cell_door": "def f(ctx):\n    return load_cell(ctx, well='A1', fov='1', tp='1', nucleus_id=3, channels=['c1'])\n",
    "repository_class": "def f(ref):\n    return ImageRepository.array(ref, greyscale=True)\n",
    "repository_instance": "def f(ctx, ref):\n    return ctx.state.images.array(ref, greyscale=True)\n",
    "decode_door": "def f(ref):\n    return open_imgref_as_array(ref, True)\n",
    # one branch of a conditional names the view and the other does not: the call without it is still a call
    "one_branch_only": ("def f(ctx, ref, z):\n    return (ctx.state.images.array(ref) if z is None "
                        "else ctx.state.images.array(ref, z=z))\n"),
    "the_keyword_of_another_door": "def f(ref):\n    return ImageRepository.array(ref, z_view=None)\n",
    # the receiver renamed, held on self, or reached through a longer path
    "repository_in_a_local": "def f(ctx, ref):\n    repo = ctx.state.images\n    return repo.array(ref)\n",
    "repository_on_self": "class V:\n    def f(self, ref):\n        return self._repo.array(ref)\n",
    "repository_long_path": "def f(ctx, ref):\n    return ctx.images.repo.array(ref)\n",
    "keyword_through_kwargs": "def f(ref, **kw):\n    return ImageRepository.array(ref, **kw)\n",
    # the door named where no call shows its keyword
    "door_through_getattr": "def f(repo, ref):\n    return getattr(repo, 'array')(ref)\n",
    "door_through_partial": ("import functools\n\n\ndef f(ctx):\n"
                            "    return functools.partial(load_frame_array, ctx)\n"),
    "door_bound_to_a_variable": "def f():\n    reader = ImageRepository.array\n    return reader\n",
    "door_passed_as_a_callback": "def f(items):\n    return list(map(load_cell, items))\n",
    "aliased_door_passed_on": ("from review.data.frame_load import load_frame_array as _load\n\n\n"
                               "def f(items):\n    return list(map(_load, items))\n"),
    # scopes H7's walk does not enter
    "in_a_class_body": "class V:\n    frame = ImageRepository.array(REF)\n",
    "in_a_function_under_async_with": ("async def outer(lock):\n    async with lock:\n"
                                       "        def inner(ref):\n            return ImageRepository.array(ref)\n"),
    "in_a_function_under_match": ("def outer(x):\n    match x:\n        case 1:\n"
                                  "            def inner(ref):\n                return ImageRepository.array(ref)\n"),
    "a_feature_reads_a_plane_itself": "def f(raw):\n    return read_plane(raw, 0)\n",
    "a_feature_reads_a_stack_itself": "def f(raw):\n    return zstack.read_stack(raw)\n",
}


@pytest.mark.parametrize("shape", sorted(Z_VIEW_VIOLATIONS))
def test_the_z_view_guard_catches_a_frame_read_with_no_view(shape):
    from tests._repo_scan import parse_text
    from tests.test_zstack_frame_reads_name_a_view import unnamed_calls

    found = unnamed_calls(parse_text(Z_VIEW_VIOLATIONS[shape], f"bad_{shape}.py"))
    assert found, f"the {shape} read went uncaught"


Z_VIEW_CLEAN = {
    "frame_door": ("def f(ctx, cache):\n    return load_frame_array(ctx, cache, 'A1', 'C1', '1', '1', "
                   "z_view=ZView.MEASURED)\n"),
    "cell_door": "def f(ctx):\n    return load_cell(ctx, well='A1', fov='1', tp='1', nucleus_id=3, channels=[], z_view=v)\n",
    "repository_class": "def f(ref, z):\n    return ImageRepository.array(ref, greyscale=True, z=z)\n",
    "repository_instance": "def f(ctx, ref, z):\n    return ctx.state.images.array(ref, z=z)\n",
    "decode_door": "def f(ref):\n    return open_imgref_as_array(ref, True, z=None)\n",
    "numpy_array_is_no_door": "import numpy as np\n\n\ndef f(x):\n    return np.array(x), _np.array(x), pd.array(x)\n",
    "pandas_array": "import pandas as pd\n\n\ndef f(x):\n    return pd.array(x)\n",
    "a_door_name_in_a_string_or_comment": "def f():\n    return 'load_frame_array'  # load_cell\n",
    "a_door_imported_and_called_with_its_view": ("from review.data.frame_load import load_frame_array\n\n\n"
                                                 "def f(ctx, cache):\n    return load_frame_array(ctx, cache, 'A1', 'C1', '1', '1', z_view=v)\n"),
    "a_function_that_only_shares_a_name": "def f(x):\n    return read_plane_count(x)\n",
}


@pytest.mark.parametrize("shape", sorted(Z_VIEW_CLEAN))
def test_the_z_view_guard_clears_a_read_that_names_its_view(shape):
    from tests._repo_scan import parse_text
    from tests.test_zstack_frame_reads_name_a_view import unnamed_calls

    assert unnamed_calls(parse_text(Z_VIEW_CLEAN[shape], f"good_{shape}.py")) == []


SHARED_VIEW_KEYS = {"pkg/m.py::viewer": "a reason of the right length for this test case alone"}

SHARED_VIEW_BAD = {
    "measured_forever": "def viewer(ctx, cache):\n    return load_frame_array(ctx, cache, 'A1', 'C1', '1', '1', z_view=ZView.MEASURED)\n",
    "a_parameter_of_unknown_origin": ("def viewer(ctx, cache, view):\n"
                                      "    return load_frame_array(ctx, cache, 'A1', 'C1', '1', '1', z_view=view)\n"),
    "a_local_bound_to_something_else": ("def viewer(ctx, cache):\n    view = ZView('plane', 3)\n"
                                        "    return load_frame_array(ctx, cache, 'A1', 'C1', '1', '1', z_view=view)\n"),
    "the_keyword_missing": "def viewer(ctx, cache):\n    return load_frame_array(ctx, cache, 'A1', 'C1', '1', '1')\n",
}
SHARED_VIEW_GOOD = {
    "straight_from_the_state": ("def viewer(ctx, cache):\n    return load_frame_array(ctx, cache, 'A1', 'C1', '1', '1', "
                                "z_view=ctx.state.image_view.z_view)\n"),
    "a_local_bound_from_it": ("def viewer(ctx, cache):\n    view = ctx.state.image_view.z_view\n"
                              "    return load_frame_array(ctx, cache, 'A1', 'C1', '1', '1', z_view=view)\n"),
    "a_local_bound_from_the_reader": ("def viewer(ctx, cache):\n    z = dataset_z(ctx, cache, 'A1', 'C1', '1', '1')\n"
                                      "    return load_frame_array(ctx, cache, 'A1', 'C1', '1', '1', z_view=z.view)\n"),
}


@pytest.mark.parametrize("shape", sorted(SHARED_VIEW_BAD))
def test_the_z_view_guard_catches_a_viewer_that_does_not_pass_the_shared_view(shape):
    from tests._repo_scan import parse_text
    from tests.test_zstack_frame_reads_name_a_view import not_the_shared_view

    bad = not_the_shared_view(parse_text(SHARED_VIEW_BAD[shape], f"bad_{shape}.py"), "pkg/m.py", SHARED_VIEW_KEYS)
    assert len(bad) == 1 and "pkg/m.py::viewer" in bad[0], bad


@pytest.mark.parametrize("shape", sorted(SHARED_VIEW_GOOD))
def test_the_z_view_guard_clears_a_viewer_that_reads_the_shared_view(shape):
    from tests._repo_scan import parse_text
    from tests.test_zstack_frame_reads_name_a_view import not_the_shared_view

    assert not_the_shared_view(parse_text(SHARED_VIEW_GOOD[shape], f"good_{shape}.py"), "pkg/m.py",
                               SHARED_VIEW_KEYS) == []


def test_the_z_view_guard_reports_the_function_that_holds_a_reference_and_not_a_neighbour():
    from tests._repo_scan import parse_text
    from tests.test_zstack_frame_reads_name_a_view import unnamed_calls

    text = "def clean(ref):\n    return ImageRepository.array(ref, z=None)\n\n\ndef bad(items):\n    return map(load_cell, items)\n"
    found = unnamed_calls(parse_text(text, "m.py"))
    assert [q for q, _line, _what in found] == ["bad"], found


SOURCE_KEYS = {"pkg/m.py::z_of": "a reason of the right length for this test case alone"}


def test_the_z_view_source_check_bites_on_a_function_that_stops_reading_the_shared_view():
    from tests._repo_scan import parse_text
    from tests.test_zstack_frame_reads_name_a_view import sources_not_reading_shared_view

    good = "def z_of(ctx):\n    return ctx.state.image_view.z_view\n"
    via_reader = "def z_of(ctx):\n    return shared_view(ctx)\n"
    stale = "def z_of(ctx):\n    return ZView.MEASURED\n"
    gone = "def renamed(ctx):\n    return ctx.state.image_view.z_view\n"
    for text in (good, via_reader):
        assert sources_not_reading_shared_view(parse_text(text, "m.py"), "pkg/m.py", SOURCE_KEYS) == []
    for text in (stale, gone):
        assert sources_not_reading_shared_view(parse_text(text, "m.py"), "pkg/m.py", SOURCE_KEYS) == ["pkg/m.py::z_of"]


def test_the_z_view_rosters_fail_on_an_entry_whose_file_is_gone(monkeypatch):
    """A deleted or renamed file used to be skipped, so its entry stayed 'live' for ever (CLAUDE.md §7.5 #10)."""
    from tests import test_zstack_frame_reads_name_a_view as guard

    monkeypatch.setattr(guard, "scanned_files", lambda: [])
    missing = {"review/features/x/gone.py::f": "a reason of the right length for this test case alone"}
    for roster, test in (("ALLOWED", "test_the_allowed_roster_is_live"),
                         ("SHARED_VIEW_SITES", "test_the_shared_view_roster_is_live")):
        monkeypatch.setattr(guard, roster, missing)
        with pytest.raises(AssertionError, match=r"gone\.py::f"):
            getattr(guard, test)()
    monkeypatch.setattr(guard, "SHARED_VIEW_SOURCES", missing)
    with pytest.raises(AssertionError, match=r"gone\.py::f"):
        guard.test_the_viewers_read_the_shared_view_at_its_source()


def test_the_z_view_guard_scans_the_packages_the_registry_names_and_not_a_glob(monkeypatch, tmp_path):
    """A package on disk that the registry does not name fails, and so does one it names that is not there."""
    from tests import test_zstack_frame_reads_name_a_view as guard

    monkeypatch.setattr(guard, "registry_packages", lambda: {"present", "ghost"})
    features = tmp_path / "features"
    for name in ("present", "stranger"):
        _write(features, f"{name}/__init__.py", "")
    monkeypatch.setattr(guard, "_FEATURES", features)
    with pytest.raises(AssertionError, match="stranger"):
        guard.test_every_feature_package_is_named_by_the_registry()
    monkeypatch.setattr(guard, "registry_packages", lambda: {"present", "stranger", "ghost"})
    with pytest.raises(AssertionError, match="ghost"):
        guard.test_every_feature_package_is_named_by_the_registry()


def test_the_z_view_guard_names_the_function_and_the_roster_liveness_catches_a_stale_entry(monkeypatch, tmp_path):
    from tests import test_zstack_frame_reads_name_a_view as guard
    from tests._repo_scan import parse_text

    text = ("def allowed(ctx, ref):\n    return ImageRepository.array(ref)\n\n\n"
            "def sneaked_in(ctx, ref):\n    return ImageRepository.array(ref)\n")
    monkeypatch.setattr(guard, "scanned_files", lambda: [tmp_path / "m.py"])
    monkeypatch.setattr(guard, "rel", lambda p: "review/features/x/m.py")
    monkeypatch.setattr(guard, "parse_source", lambda p: parse_text(text, "m.py"))
    monkeypatch.setattr(guard, "ALLOWED", {"review/features/x/m.py::allowed": "a reason of the right length for this test"})
    with pytest.raises(AssertionError, match=r"m\.py::sneaked_in"):
        guard.test_every_door_call_names_its_view()
    # the stale entry must name a file that exists for the liveness check to look at it
    monkeypatch.setattr(guard, "ALLOWED", {"review/features/registry.py::gone": "x"})
    with pytest.raises(AssertionError, match=r"registry\.py::gone"):
        guard.test_the_allowed_roster_is_live()


def test_the_repeated_doc_heading_guard_fires_on_a_document_appended_to_itself_and_clears_a_clean_one():
    from tests.test_docs_repeat_no_section_heading import repeated_level2_headings

    doc = "# T\n\n## Layout\ntext\n\n```\nan unclosed fence\n\n## Change history\nrows\n"
    assert repeated_level2_headings(doc) == {}
    assert repeated_level2_headings(doc + doc) == {"## Layout": 2, "## Change history": 2}


# ── the Z-stack work's test files sit in the lane their imports put them in ──
# (tests/test_zstack_tests_are_placed.py: each rule decides from what a file imports or calls, never from a list.)

def _zstack_placement():
    return importlib.import_module("tests.test_zstack_tests_are_placed")


def test_the_placement_guard_fires_on_a_zstack_test_that_imports_a_remote_host_and_clears_one_in_a_roster(tmp_path):
    guard = _zstack_placement()
    for index, body in enumerate(("from tests._fake_remote import FakeRemote\n",
                                  "import tests._standin_remote\n",
                                  "from tests import _hold_cluster\n")):
        bad = _write(tmp_path, f"test_zstack_remote_{index}.py", body)
        assert guard.misplaced_remote([bad], {}, {}, {}) == [bad.name], body
    bad = _write(tmp_path, "test_zstack_remote_x.py", "from tests._fake_remote import FakeRemote\n")
    assert guard.misplaced_remote([bad], {bad.name: "r"}, {}, {}) == []
    assert guard.misplaced_remote([bad], {}, {bad.name: "r"}, {}) == []
    assert guard.misplaced_remote([bad], {}, {}, {bad.name: "r"}) == []
    clean = _write(tmp_path, "test_zstack_plain.py", "from tests._fake_remote_notes import x\nimport os\n")
    assert guard.misplaced_remote([clean], {}, {}, {}) == [], "a module whose name merely starts like a host's is not it"
    family = _write(tmp_path, "test_zstack_family.py", "from pipeline.nanowell_tiles import read_native\n")
    assert guard.misplaced_nanowell([family], {}, {}) == [family.name], "a trailing-underscore prefix is a family"
    clean = _write(tmp_path, "test_zstack_plain2.py", "import os\nfrom pipeline import zstack\n")
    assert guard.misplaced_remote([clean], {}, {}, {}) == []


def test_the_placement_guard_fires_on_a_nanowell_test_named_zstack_in_no_roster_and_clears_the_rest(tmp_path):
    guard = _zstack_placement()
    for index, body in enumerate(("from tests._nanowell_synth import paint\n",
                                  "from pipeline.nanowell_tiles import read_native\n",
                                  "def test_x():\n    from review.features.nanowell import image_compute\n")):
        bad = _write(tmp_path, f"test_zstack_n_{index}.py", body)
        assert guard.misplaced_nanowell([bad], {}, {}) == [bad.name], body
    bad = _write(tmp_path, "test_zstack_n.py", "from pipeline.nanowell_tiles import read_native\n")
    assert guard.misplaced_nanowell([bad], {bad.name: "r"}, {}) == []
    assert guard.misplaced_nanowell([bad], {}, {bad.name: "r"}) == []
    app = _write(tmp_path, "test_zstack_app.py",
                 "from pipeline.nanowell_tiles import read_native\ndef test_x(loaded_app):\n    pass\n")
    assert guard.misplaced_nanowell([app], {}, {}) == [], "a full-app file is slow, in no fast lane"
    other = _write(tmp_path, "test_zstack_other.py", "from pipeline import zstack\nimport nanowell_notes\n")
    assert guard.misplaced_nanowell([other], {}, {}) == []


def test_the_placement_guard_fires_on_a_public_data_test_outside_its_roster_and_on_a_roster_file_that_never_asks(tmp_path):
    guard = _zstack_placement()
    asks = _write(tmp_path, "test_zstack_asks.py",
                  "from tests._public_data import require\ndef test_x():\n    require('cho')\n")
    aliased = _write(tmp_path, "test_zstack_aliased.py",
                     "from tests import _public_data\ndef test_x():\n    _public_data.require('cho')\n")
    renamed = _write(tmp_path, "test_zstack_renamed.py",
                     "from tests._public_data import require as fetch\ndef test_x():\n    fetch('cho')\n")
    module_alias = _write(tmp_path, "test_zstack_module_alias.py",
                          "import tests._public_data as pd\ndef test_x():\n    pd.require('cho')\n")
    never = _write(tmp_path, "test_zstack_never.py",
                   "from tests._public_data import REQUIRED_VAR\ndef test_x():\n    assert REQUIRED_VAR\n")
    named_only = _write(tmp_path, "test_zstack_named.py", "def require(name):\n    return name\nrequire('cho')\n")
    files = [asks, aliased, renamed, module_alias, never, named_only]
    problems = guard.public_data_mismatches(files, {})
    assert [p.split(" ")[0] for p in problems] == [
        "test_zstack_asks.py", "test_zstack_aliased.py", "test_zstack_renamed.py", "test_zstack_module_alias.py"]
    called = {asks.name: "r", aliased.name: "r", renamed.name: "r", module_alias.name: "r"}
    assert guard.public_data_mismatches(files, called) == []
    problems = guard.public_data_mismatches(files, {**called, never.name: "r"})
    assert len(problems) == 1 and problems[0].startswith("test_zstack_never.py is in PUBLIC_DATA_FILES")


def test_the_placement_guard_fires_on_a_whole_tree_guard_with_no_bite_case_and_clears_one_that_has_it(tmp_path):
    guard = _zstack_placement()
    walks = _write(tmp_path, "test_zstack_walks.py",
                   "from tests._repo_scan import parsed_sources\ndef test_x():\n    parsed_sources()\n")
    one_file = _write(tmp_path, "test_zstack_one_file.py",
                      "from tests._repo_scan import parse_source\ndef test_x():\n    parse_source('pipeline/zstack.py')\n")
    assert guard.guards_without_a_bite_case([walks, one_file], "tests.test_zstack_other") == [walks.name]
    assert guard.guards_without_a_bite_case([walks, one_file], "x tests.test_zstack_walks y") == []
    # a name that merely starts the same does not count as the guard's own
    assert guard.guards_without_a_bite_case([walks], "tests.test_zstack_walks_more") == [walks.name]


def test_the_placement_guard_names_the_set_it_reads_by_glob_and_includes_itself(tmp_path):
    guard = _zstack_placement()
    for name in ("test_zstack_a.py", "test_one_image_reader.py", "test_other.py"):
        _write(tmp_path, name, "")
    assert [p.name for p in guard.zstack_test_files(tmp_path)] == ["test_one_image_reader.py", "test_zstack_a.py"]
    assert Path(guard.__file__).name in [p.name for p in guard.zstack_test_files()]


def test_the_removed_tracked_run_sentence_guard_fires_on_a_file_saying_it_and_clears_one_that_does_not(tmp_path):
    """``tests.test_zstack_tracking_film`` (K8): no source file says that tracked runs measure a projection."""
    from tests.test_zstack_tracking_film import THE_REMOVED_SENTENCE, files_saying

    says = _write(tmp_path, "says.py", f'NOTE = "{THE_REMOVED_SENTENCE}"\n')
    quotes = _write(tmp_path, "quotes.py", f'"""\n{THE_REMOVED_SENTENCE}\n"""\n')
    silent = _write(tmp_path, "silent.py", 'NOTE = "Tracked runs measure the plane the Z bar names."\n')
    assert files_saying(THE_REMOVED_SENTENCE, [says, quotes, silent]) == ["says.py", "quotes.py"]


@pytest.mark.parametrize("body", [
    "from PySide6.QtTest import QTest\n\ndef t(w):\n    QTest.mouseDClick(w, 1)\n",
    "from PySide6.QtTest import QTest as T\n\ndef t(w):\n    T.mouseDClick(w, 1)\n",
    "def t(qtbot, w):\n    qtbot.mouseDClick(w, 1)\n",
    "from PySide6.QtTest import QTest\n\ndef t(w):\n    getattr(QTest, \"mouseDClick\")(w, 1)\n",
], ids=["attribute", "alias", "qtbot", "getattr-string"])
def test_raw_double_click_guard_catches_each_spelling(body):
    import ast

    from tests.test_a_double_click_leaves_no_button_down import raw_double_clicks

    assert raw_double_clicks(ast.parse(body)) != []


def test_raw_double_click_guard_clears_the_helper_and_a_single_click():
    import ast

    from tests.test_a_double_click_leaves_no_button_down import raw_double_clicks

    body = ("from PySide6.QtTest import QTest\nfrom tests._qt_input import double_click\n\n"
            "def t(w):\n    double_click(w, 1, 0, None)\n    QTest.mouseClick(w, 1)\n")
    assert raw_double_clicks(ast.parse(body)) == []


@pytest.mark.parametrize("body", [
    "from PySide6.QtTest import QTest\n\ndef t(w):\n    QTest.mousePress(w, 1)\n    assert w.armed\n",
    "def t(qtbot, w):\n    qtbot.mousePress(w, 1)\n",
    "from PySide6.QtTest import QTest as T\n\ndef t(w):\n    T.mousePress(w, 1)\n    T.mousePress(w, 2)\n    T.mouseRelease(w, 1)\n",
    "def outer(qtbot, w):\n    def inner():\n        qtbot.mouseRelease(w, 1)\n    qtbot.mousePress(w, 1)\n",
], ids=["no-release", "qtbot", "two-presses-one-release", "release-only-in-a-nested-function"])
def test_unreleased_press_guard_catches_each_shape(body):
    import ast

    from tests.test_a_double_click_leaves_no_button_down import unreleased_presses

    assert len(unreleased_presses(ast.parse(body))) == 1


def test_unreleased_press_guard_clears_a_pair_a_click_and_hand_built_events():
    import ast

    from tests.test_a_double_click_leaves_no_button_down import unreleased_presses

    body = ("from PySide6.QtTest import QTest\n\n"
            "def paired(w):\n    QTest.mousePress(w, 1)\n    QTest.mouseRelease(w, 1)\n"
            "def clicked(w):\n    QTest.mouseClick(w, 1)\n"
            "def by_hand(w, ev):\n    w.mousePressEvent(ev)\n")
    assert unreleased_presses(ast.parse(body)) == []


# ---- the real-linker marker guard (tests/_real_linker_marker.py) ------------------------------------------------------

_UNMARKED_SHAPES = {
    "a named import of a function": "from tests._track_real import require_real_linker\ndef test_x():\n    require_real_linker('ctc')\n",
    "an aliased import of a function": "from tests._track_real import require_weights as _rw\ndef test_x():\n    _rw('ctc')\n",
    "the module imported from tests": "from tests import _track_real\ndef test_x():\n    _track_real.require_weights('ctc')\n",
    "the module under an alias": "from tests import _track_real as rl\ndef test_x():\n    rl.require_weights('ctc')\n",
    "the module imported whole": "import tests._track_real\ndef test_x():\n    tests._track_real.require_weights('ctc')\n",
    "a test in a class": "from tests import _track_real\nclass TestX:\n    def test_x(self):\n        _track_real.require_weights('ctc')\n",
    "a helper function of the file": "from tests import _track_real\ndef _go():\n    _track_real.require_weights('ctc')\ndef test_x():\n    _go()\n",
    "a method reached through self": "from tests import _track_real\nclass TestX:\n    def _go(self):\n        _track_real.unavailable('x')\n    def test_x(self):\n        self._go()\n",
}


@pytest.mark.parametrize("shape", sorted(_UNMARKED_SHAPES))
def test_the_real_linker_marker_guard_fires_on_each_way_to_reach_the_helper(shape):
    from tests._real_linker_marker import unmarked_tests
    assert unmarked_tests(ast.parse(_UNMARKED_SHAPES[shape])) == ["test_x"]


@pytest.mark.parametrize("body", [
    "import pytest\nfrom tests import _track_real\n@pytest.mark.real_linker\ndef test_x():\n    _track_real.require_weights('ctc')\n",
    "import pytest\nfrom tests import _track_real\npytestmark = pytest.mark.real_linker\ndef test_x():\n    _track_real.require_weights('ctc')\n",
    "import pytest\nfrom tests import _track_real\n@pytest.mark.real_linker\nclass TestX:\n    def test_x(self):\n        _track_real.require_weights('ctc')\n",
    "from tests import _track_real\ndef _helper():\n    _track_real.require_weights('ctc')\ndef test_unrelated():\n    assert True\n",
    "def test_x():\n    assert True\n",
])
def test_the_real_linker_marker_guard_clears_a_marked_a_helper_only_and_an_unrelated_file(body):
    from tests._real_linker_marker import unmarked_tests
    assert unmarked_tests(ast.parse(body)) == []


# ---- vispy in one module (tests/test_vispy_is_imported_in_one_place.py) ------------------------------------------------

_VISPY_SHAPES = {
    "a module-level import in the window": ("review/features/view_3d/window_view.py", "import vispy\n"),
    "a from-import of a submodule": ("review/features/view_3d/window_view.py", "from vispy import scene\n"),
    "PyOpenGL inside a function elsewhere": ("review/features/view_3d/controller.py",
                                             "def f():\n    from OpenGL import GL\n    return GL\n"),
}


@pytest.mark.parametrize("shape", sorted(_VISPY_SHAPES))
def test_the_vispy_guard_catches_an_import_outside_the_canvas(tmp_path, monkeypatch, shape):
    name, body = _VISPY_SHAPES[shape]
    exc = _run_scan(monkeypatch, "tests.test_vispy_is_imported_in_one_place",
                    "test_vispy_and_pyopengl_are_imported_only_by_the_canvas_and_the_check", [_write(tmp_path, name, body)])
    assert exc is not None and name in str(exc)


def test_the_vispy_guard_catches_the_canvas_imported_at_module_scope(tmp_path, monkeypatch):
    path = _write(tmp_path, "review/features/view_3d/window_view.py",
                  "from review.features.view_3d.canvas_view import VolumeCanvas\n")
    exc = _run_scan(monkeypatch, "tests.test_vispy_is_imported_in_one_place",
                    "test_the_canvas_is_imported_only_inside_a_function", [path])
    assert exc is not None and "window_view.py:1" in str(exc)


def test_the_vispy_guard_clears_the_canvas_itself_and_a_deferred_import(tmp_path, monkeypatch):
    canvas = _write(tmp_path, "review/features/view_3d/canvas_view.py", "import vispy\nfrom vispy import scene\n")
    window = _write(tmp_path, "review/features/view_3d/window_view.py",
                    "def build():\n    from review.features.view_3d.canvas_view import VolumeCanvas\n    return VolumeCanvas\n")
    for test in ("test_vispy_and_pyopengl_are_imported_only_by_the_canvas_and_the_check",
                 "test_the_canvas_is_imported_only_inside_a_function"):
        assert _run_scan(monkeypatch, "tests.test_vispy_is_imported_in_one_place", test, [canvas, window]) is None


# ── feature services: the ``service`` lookup is a call site too ──────────────

@pytest.mark.parametrize("body", [
    'def build(ctx):\n    opener = ctx.features.service("view_3d.opne")\n    opener(ctx)\n',
    'def build(ctx):\n    if ctx.features.service("view_3d.opne") is not None:\n        pass\n',
])
def test_the_service_key_guard_catches_a_typo_in_a_service_lookup(tmp_path, monkeypatch, body):
    """A key misspelt in ``ctx.features.service(...)`` returns ``None`` and the control is silently never built: the same
    dead call ``call`` / ``query`` with a typo make."""
    pytest.importorskip("PySide6")
    bad = _write(tmp_path, "bad_service.py", body)
    exc = _run_scan(monkeypatch, "tests.test_feature_services_partition", "test_every_called_service_key_is_declared", [bad])
    assert exc is not None and "view_3d.opne" in str(exc)


def test_the_service_key_guard_clears_a_declared_key_looked_up(tmp_path, monkeypatch):
    pytest.importorskip("PySide6")
    good = _write(tmp_path, "good_service.py", 'def build(ctx):\n    return ctx.features.service("view_3d.open")\n')
    assert _run_scan(monkeypatch, "tests.test_feature_services_partition", "test_every_called_service_key_is_declared",
                     [good]) is None


def test_a_cached_parse_of_a_file_under_tests_is_seen_as_resident(monkeypatch):
    """The residency check in ``test_the_fast_lane_stays_fast`` must be able to fail: with ``parse_source`` caching a
    file under ``tests/`` as it did before (the predicate made false), the tree is still alive after its caller drops it,
    and with the real predicate it is freed."""
    import gc
    import weakref
    from pathlib import Path

    from tests import _repo_scan

    target = Path(__file__)

    def survives() -> bool:
        tree = _repo_scan.parse_source(target)
        alive = weakref.ref(tree)
        del tree
        gc.collect()
        return alive() is not None

    assert survives() is False
    monkeypatch.setattr(_repo_scan, "_is_a_test_file", lambda path: False)
    try:
        assert survives() is True
    finally:
        # Both maps hold the tree strongly: _TREES by its text, _SHARED (the walk replay) by its id.
        held = _repo_scan._TREES.pop(target.read_text(encoding="utf-8"), None)
        if held is not None:
            _repo_scan._SHARED.pop(id(held), None)
            alive = weakref.ref(held)
            del held
            gc.collect()
            assert alive() is None, "this test left its tree resident"


# ── no test writes under the repository root ───────────────────────────────

REPO_WRITE_VIOLATIONS = {
    # The shape that shipped (df11addbd^, tests/test_remote_dialog.py): move the real script aside, write a shim there.
    "rename_then_write": (
        "from pathlib import Path\n"
        "def test_x(tmp_path):\n"
        "    target = Path(__file__).resolve().parent.parent / 'services' / 'remote_bootstrap.py'\n"
        "    backup = target.with_suffix('.py.bak')\n"
        "    target.rename(backup)\n"
        "    target.write_text('x')\n"
    ),
    "repo_root_constant": "from tests._repo_scan import REPO_ROOT\ndef test_x():\n    (REPO_ROOT / 'a.txt').write_text('x')\n",
    "repo_root_call": "def test_x():\n    repo_root().joinpath('a').unlink()\n",
    "open_for_writing": "def test_x():\n    with open(Path(__file__).parent / 'a', 'w') as f:\n        f.write('x')\n",
    "a_variable_of_the_root": "def test_x():\n    here = Path(__file__).parents[1]\n    d = here / 'out'\n    d.mkdir()\n",
    "shutil_rmtree": "import shutil\ndef test_x():\n    shutil.rmtree(Path(__file__).parent / 'cache')\n",
    "copy_into_the_repo": "import shutil\ndef test_x(tmp_path):\n    shutil.copy(tmp_path / 'a', REPO_ROOT / 'a')\n",
    "move_a_scratch_file_in": "def test_x(tmp_path):\n    (tmp_path / 'a').replace(REPO_ROOT / 'a')\n",
    "os_remove": "import os\ndef test_x():\n    os.remove(os.path.join(str(REPO_ROOT), 'a'))\n",
}


@pytest.mark.parametrize("shape", sorted(REPO_WRITE_VIOLATIONS))
def test_repo_write_guard_catches_a_write_under_the_repo(shape):
    from tests._repo_writes import repo_writes
    assert repo_writes(ast.parse(REPO_WRITE_VIOLATIONS[shape])), shape


def test_repo_write_guard_names_every_step_of_the_shape_that_shipped():
    from tests._repo_writes import repo_writes
    found = repo_writes(ast.parse(REPO_WRITE_VIOLATIONS["rename_then_write"]))
    assert [(what) for _l, _w, what in found] == [".rename", ".write_text"]
    assert {where for _l, where, _w in found} == {"test_x"}


def test_repo_write_guard_catches_the_real_parent_of_the_fix(tmp_path):
    """The guard run on ``tests/test_remote_dialog.py`` as it was before df11addbd, from git, not from a copy of the shape."""
    import subprocess
    from tests._repo_writes import repo_writes
    old = subprocess.run(["git", "show", "df11addbd^:tests/test_remote_dialog.py"], cwd=_REPO_ROOT,
                         capture_output=True, text=True)
    if old.returncode != 0:
        pytest.skip("df11addbd is not in this clone's history")
    found = repo_writes(ast.parse(old.stdout))
    assert {w for _l, _f, w in found} >= {".rename", ".write_text", ".unlink"}, found
    assert repo_writes(parse_source(_REPO_ROOT / "tests" / "test_remote_dialog.py")) == []


@pytest.mark.parametrize("body", [
    "def test_x(tmp_path):\n    (tmp_path / 'a').write_text('x')\n    (tmp_path / 'a').rename(tmp_path / 'b')\n",
    # Reading the repository, and copying it into a scratch tree, are not writes.
    "import shutil\ndef test_x(tmp_path):\n    t = (REPO_ROOT / 'a').read_text()\n    shutil.copytree(REPO_ROOT / 'pkg', tmp_path / 'pkg')\n",
    "def test_x():\n    with open(REPO_ROOT / 'a') as f:\n        f.read()\n",
    # A name reassigned from the scratch dir stops being the root.
    "def test_x(tmp_path):\n    root = REPO_ROOT\n    root = tmp_path / 'r'\n    (root / 'a').write_text('x')\n",
    # A parameter is whatever the caller passes, even when it is called ``root``.
    "def _helper(root):\n    (root / 'a').write_text('x')\n",
    # str.replace on text read from the repository.
    "def test_x():\n    t = (REPO_ROOT / 'a').read_text().replace('a', 'b')\n",
])
def test_repo_write_guard_clears_scratch_and_read_only_use(body):
    from tests._repo_writes import repo_writes
    assert repo_writes(ast.parse(body)) == []


def test_the_one_copy_of_an_archive_guard_fires_on_each_way_of_writing_one_again(tmp_path):
    from tests import test_public_archives_are_written_once as guard
    from util.public_archives import ARCHIVES

    record = ARCHIVES["cho"]
    for index, body in enumerate((f"URL = {record.url!r}\n", f"SHA = {record.sha256!r}\n",
                                  f"SIZE = {record.size}\n", f"SIZE = {record.size:_}\n")):
        bad = _write(tmp_path, f"copy_{index}.py", body)
        assert len(guard.copies([bad], ARCHIVES)) == 1, body
    clean = _write(tmp_path, "clean.py", "from util.public_archives import ARCHIVES\nSIZE = ARCHIVES['cho'].size\n")
    assert guard.copies([clean], ARCHIVES) == []


# ── agent/ imports a pane only where declared ──────────────────────────────

def _agent_imports(tmp_path, monkeypatch, body, roster):
    _write(tmp_path, "agent/synthetic.py", body)
    return _run_rooted_scan(monkeypatch, "tests.test_architecture_contracts",
                            "test_agent_imports_a_pane_only_where_declared", tmp_path, {"AGENT_PANE_IMPORTS": roster})


@pytest.mark.parametrize("line", ["from review.something import thing", "import review.something",
                                  "from review import something", "import PySide6.QtCore"])
def test_agent_pane_guard_catches_an_undeclared_import_inside_a_function(tmp_path, monkeypatch, line):
    exc = _agent_imports(tmp_path, monkeypatch, f"def go():\n    {line}\n", {})
    module = line.split()[1]
    assert exc is not None and f"agent/synthetic.py:2 imports {module}, which is not in" in str(exc), str(exc)


def test_agent_pane_guard_clears_a_clean_module_and_a_declared_import(tmp_path, monkeypatch):
    clean = "def go():\n    from agent.protocol import Refused\n    from util.aw_safe import swallow\n"
    assert _agent_imports(tmp_path, monkeypatch, clean, {}) is None
    declared = {("agent/synthetic.py", "review.something"): "why"}
    assert _agent_imports(tmp_path, monkeypatch, "def go():\n    import review.something\n", declared) is None


def test_agent_pane_guard_does_not_let_a_listed_package_bring_in_its_submodules(tmp_path, monkeypatch):
    _write(tmp_path, "ui/controls/__init__.py", "")
    _write(tmp_path, "ui/controls/spec.py", "")
    _write(tmp_path, "ui/controls/build.py", "")
    listed = {("agent/synthetic.py", "ui.controls"): "why", ("agent/synthetic.py", "ui.controls.spec"): "why"}
    body = "from ui.controls import spec, ControlSpec\nfrom ui.controls import build\n"
    exc = _agent_imports(tmp_path, monkeypatch, body, listed)
    assert exc is not None and "agent/synthetic.py:2 imports ui.controls.build, which is not in" in str(exc), str(exc)
    assert "imports ui.controls," not in str(exc) and "imports ui.controls.spec" not in str(exc), str(exc)


def test_agent_pane_guard_reports_only_the_pane_of_a_mixed_import(tmp_path, monkeypatch):
    exc = _agent_imports(tmp_path, monkeypatch, "import os, analyze.tab\n", {})
    assert exc is not None and "agent/synthetic.py:1 imports analyze.tab, which is not in" in str(exc), str(exc)
    assert "imports os" not in str(exc), str(exc)


def test_agent_pane_guard_names_a_roster_entry_with_no_import(tmp_path, monkeypatch):
    stale = {("agent/synthetic.py", "review.gone"): "why"}
    exc = _agent_imports(tmp_path, monkeypatch, "x = 1\n", stale)
    assert exc is not None and "agent/synthetic.py -> review.gone, which that file no longer imports" in str(exc), str(exc)


# ── trackers state their cost ───────────────────────────────────────────────

_TRACKER = """# X

## Scope

- Smallest: rows A1 and A2 only, 2 h
- Full: every row, 5 h
- Choice: full

Estimate: 5 h
**Critical path:** A1 → A2 → A3

| Row | Item | Depends | State |
|---|---|---|---|
| A1 | a | — | todo |
| A2 | b | A1 | todo |
| A3 | c | A1, A2 | todo |
| A4 | d | A1 | todo |
"""


@pytest.mark.parametrize(("old", "new", "said"), [
    ("## Scope", "## Range", "no '## Scope' section"),
    ("- Smallest: rows A1 and A2 only, 2 h\n", "", "no 'Smallest:' line"),
    ("every row, 5 h", "every row", "'Full:' line has no wall-time estimate"),
    ("- Choice: full\n", "", "no 'Choice:' line"),
    ("Estimate: 5 h\n", "", "no 'Estimate:' line"),
    ("Estimate: 5 h", "Estimate: soon", "'Estimate:' line has no wall time"),
    ("**Critical path:** A1 → A2 → A3\n", "", "no 'Critical path:' line"),
    ("A1 → A2 → A3", "A1 → A4", "longest chain the Depends column gives is A1 -> A2 -> A3"),
    ("A1 → A2 → A3", "A1 → A4 → A3", "longest chain the Depends column gives is A1 -> A2 -> A3"),
    ("| Item | Depends |", "| Item | Needs |", "no rows table with a 'Depends' column"),
    ("| b | A1 |", "| b | Z9 |", "A2 depends on Z9, which is no row"),
    ("| b | A1 |", "| b | A3 |", "has a cycle"),
    ("| c | A1, A2 |", "| c | A1 to A2 |", "has a range"),
    ("| d | A1 | todo |", "| the worm Dataset | A1 | in progress |", "A4 is about data and has left 'open' with no"),
    ("| d | A1 | todo |", "| two fixtures | A1 | done |", "A4 is about data and has left 'open' with no"),
    ("| d | A1 | todo |", "| a sample. Data checked: 12 nuclei | A1 | done |", "must say what was measured and the date"),
    ("| d | A1 | todo |", "| a sample. Data checked: 2026-12-23 | A1 | done |", "must say what was measured and the"),
], ids=["scope", "smallest", "full-time", "choice", "estimate", "estimate-time", "critical-path", "short-chain",
        "not-a-chain", "depends-column", "unknown-row", "cycle", "range", "data-unchecked", "data-done-unchecked",
        "data-check-undated", "data-check-empty"])
def test_tracker_guard_names_what_is_missing(monkeypatch, tmp_path, old, new, said):
    assert _TRACKER.count(old) == 1
    bad = _write(tmp_path, "NEW_TRACKER.md", _TRACKER.replace(old, new))
    module = importlib.import_module("tests.test_trackers_state_their_cost")
    monkeypatch.setattr(module, "tracker_files", lambda: [bad])
    with pytest.raises(AssertionError) as caught:
        module.test_every_tracker_states_its_cost()
    assert "NEW_TRACKER.md: " in str(caught.value) and said in str(caught.value), str(caught.value)


@pytest.mark.parametrize("row", [
    "| the worm dataset | A1 | open |",                                     # nobody has started it
    "| the worm dataset | A1 | declined: too large |",
    "| resample the axis | A1 | done |",                                    # not about data
    "| the worm dataset. **Data checked:** 12 nuclei in frame 0, 2026-12-23 | A1 | in progress |",
])
def test_tracker_guard_passes_a_data_row_that_is_unstarted_or_checked(row):
    module = importlib.import_module("tests.test_trackers_state_their_cost")
    text = _TRACKER.replace("| d | A1 | todo |", row)
    assert row in text and module.problems_of(text) == []


def test_tracker_guard_reads_the_what_column_too():
    module = importlib.import_module("tests.test_trackers_state_their_cost")
    text = _TRACKER.replace("| Row | Item | Depends |", "| Row | What it changes | Depends |")
    text = text.replace("| d | A1 | todo |", "| unpack the archive | A1 | done |")
    assert module.problems_of(text) == ["row A4 is about data and has left 'open' with no 'Data checked:' note"]


def test_tracker_guard_passes_a_complete_tracker_and_notices_a_stale_exemption(monkeypatch, tmp_path):
    module = importlib.import_module("tests.test_trackers_state_their_cost")
    good = _write(tmp_path, "NEW_TRACKER.md", _TRACKER)
    monkeypatch.setattr(module, "tracker_files", lambda: [good])
    module.test_every_tracker_states_its_cost()
    monkeypatch.setattr(module, "EXEMPT", {"GONE_TRACKER.md": "predates the rule"})
    with pytest.raises(AssertionError, match="GONE_TRACKER.md"):
        module.test_every_exempt_tracker_still_exists()


def test_the_mcp_table_guard_names_a_module_left_out_and_a_name_with_no_module(monkeypatch, tmp_path):
    table = '"""A package.\n\n=====  =====\n``a``    one\n``tools``  more\n=====  =====\n\n``prose`` after it names nothing.\n"""\n'
    _write(tmp_path, "pkg/__init__.py", table)
    _write(tmp_path, "pkg/a.py", "")
    _write(tmp_path, "pkg/tools/__init__.py", "")
    module = importlib.import_module("tests.test_agent_server_config")
    monkeypatch.setattr(module, "SERVER", tmp_path / "pkg")
    module.test_the_package_names_every_module()

    _write(tmp_path, "pkg/b.py", "")
    with pytest.raises(AssertionError, match=r"add a line for \['b'\]; \[\] is in it"):
        module.test_the_package_names_every_module()
    (tmp_path / "pkg" / "b.py").unlink()
    (tmp_path / "pkg" / "a.py").unlink()
    with pytest.raises(AssertionError, match=r"add a line for \[\]; \['a'\] is in it"):
        module.test_the_package_names_every_module()


# ── the roster of what the conftest's autouse fixtures touch ─────────────────
# tests/test_autouse_seams_are_declared.py holds tests/_lanes.py::AUTOUSE_SEAMS against tests/conftest.py. A row
# that is wrong in the generous direction lets scripts/lane_needed.py skip lanes a change can reach, so each
# evasion here is one that would do that: a call the roster does not list, a call listed as a replacement, a module
# handed on whole, and a call made through a helper the fixture uses.

_SEAM_CONFTEST = """
import sys
import pytest

def _restore():
    theme = sys.modules.get("ui.theme")
    if theme is not None:
        theme.set_touch_unit(None)
        {extra}

@pytest.fixture(autouse=True)
def _desk(monkeypatch):
    from core import app_settings
    monkeypatch.setattr(app_settings, "app_settings", lambda: None)
    yield
    _restore()
"""
_SEAM_ROSTER = {"ui/theme.py": {"set_touch_unit": "called"}, "core/app_settings.py": {"app_settings": "replaced"}}

SEAM_VIOLATIONS = {
    "an_undeclared_call": ("theme.qss()", _SEAM_ROSTER),
    "a_module_handed_on_whole": ("vars(theme)", _SEAM_ROSTER),
    "a_computed_name": ("getattr(theme, 'q' + 'ss')()", _SEAM_ROSTER),
    "a_call_declared_as_a_replacement": ("pass", {**_SEAM_ROSTER, "ui/theme.py": {"set_touch_unit": "replaced"}}),
}


def _seam_guard(monkeypatch, extra: str, roster: dict, test_name: str):
    from tests import _autouse_seams
    module = importlib.import_module("tests.test_autouse_seams_are_declared")
    source = _SEAM_CONFTEST.format(extra=extra)
    monkeypatch.setattr(module, "_taken", lambda: _autouse_seams.seams_taken(source, module._resolve))
    monkeypatch.setattr(module, "_declared", lambda: roster)
    try:
        getattr(module, test_name)()
    except AssertionError as exc:
        return exc
    return None


@pytest.mark.parametrize("shape", sorted(SEAM_VIOLATIONS))
def test_autouse_seam_guard_catches_a_use_the_roster_does_not_describe(monkeypatch, shape):
    extra, roster = SEAM_VIOLATIONS[shape]
    error = _seam_guard(monkeypatch, extra, roster, "test_every_name_the_autouse_fixtures_touch_is_declared_as_it_is_used")
    assert error is not None, f"the guard passed a conftest with {shape}"
    assert "ui/theme.py" in str(error)


def test_autouse_seam_guard_catches_a_row_nothing_uses(monkeypatch):
    roster = {**_SEAM_ROSTER, "ui/theme.py": {"set_touch_unit": "called", "touch_unit": "called"}}
    error = _seam_guard(monkeypatch, "pass", roster, "test_no_row_outlives_the_fixture_it_describes")
    assert error is not None and "touch_unit" in str(error)


_OWNER_CONFTEST = """
import pytest

_OWNERS = {{"Owner": (lambda o: o._stop.is_set(), {stop}){more}}}

@pytest.fixture(autouse=True)
def _reap():
    yield _OWNERS
"""
_OWNER_ROSTER = {"app/owners.py": {"Owner._stop": "found by name", "Owner.cancel": "found by name"}}

OWNER_VIOLATIONS = {
    "a_new_row": (dict(more=', "Other": lambda o: o.stop()'), ["app/owners.py"], "Other.stop"),
    "a_new_attribute": (dict(stop="lambda o: o.flush() or o.cancel()"), ["app/owners.py"], "Owner.flush"),
    "a_name_two_modules_define": (dict(), ["app/owners.py", "app/other.py"], "cannot tell"),
    "an_owner_handed_on": (dict(stop="lambda o: (o.cancel(), stop(o))"), ["app/owners.py"], "cannot tell"),
}


def _owner_guard(monkeypatch, shape: dict, files: list) -> AssertionError | None:
    from tests import _autouse_seams
    module = importlib.import_module("tests.test_autouse_seams_are_declared")
    source = _OWNER_CONFTEST.format(**{"stop": "lambda o: o.cancel()", "more": "", **shape})
    classes = lambda name: files if name == "Owner" else ["app/owners.py"]
    monkeypatch.setattr(module, "_taken", lambda: _autouse_seams.seams_taken(source, module._resolve, classes))
    monkeypatch.setattr(module, "_declared", lambda: _OWNER_ROSTER)
    try:
        module.test_every_name_the_autouse_fixtures_touch_is_declared_as_it_is_used()
    except AssertionError as exc:
        return exc
    return None


@pytest.mark.parametrize("shape", sorted(OWNER_VIOLATIONS))
def test_autouse_seam_guard_catches_a_thread_owner_the_roster_does_not_describe(monkeypatch, shape):
    edit, files, named = OWNER_VIOLATIONS[shape]
    error = _owner_guard(monkeypatch, edit, files)
    assert error is not None, f"the guard passed a conftest with {shape}"
    assert named in str(error)


def test_autouse_seam_guard_clears_a_declared_thread_owner(monkeypatch):
    assert _owner_guard(monkeypatch, {}, ["app/owners.py"]) is None


def test_autouse_seam_guard_clears_a_roster_that_describes_the_conftest(monkeypatch):
    for test_name in ("test_every_name_the_autouse_fixtures_touch_is_declared_as_it_is_used",
                      "test_no_row_outlives_the_fixture_it_describes"):
        assert _seam_guard(monkeypatch, "pass", _SEAM_ROSTER, test_name) is None


# ── text sent to a remote host has its paths quoted ─────────────────────────

#: What the scripts below are sent with, written as ``services/`` writes it.
_REMOTE_SENDERS = """
class Cache:
    def _ssh_script(self, script, *, check=True):
        return run(['ssh', pack_for_login_shell(script)])
    def _ssh_run(self, argv, *, check=True):
        return self._ssh_script(_remote_join(argv))
class Node:
    def _script(self, script):
        return self._cache._ssh_script(script)
def glob_script(path_glob):
    return f'for f in {path_glob}; do echo "$f"; done'
def list_remote_glob(host, src_glob):
    alias, path_glob = src_glob.split(':', 1)
    return run(['ssh', guard_script(glob_script(path_glob))])
class Fetcher:
    def _list_remote_glob(self, src_glob):
        return list_remote_glob(self.host, src_glob)
    def _rsync_glob(self, src_glob, dest):
        return self._list_remote_glob(src_glob)
def every_one_is_called(cache, node, fetcher):
    cache._ssh_run(['true'])
    node._script('true')
    fetcher._rsync_glob('box:/x/*.zip', None)
"""

UNQUOTED_REMOTE_TEXT = {
    "bare_folder": "def f(fetcher, run, d):\n    fetcher._rsync_glob(f'box:{run.remote_output_dir}/a.zip', d)\n",
    "through_a_local": ("def f(fetcher, run, d, well):\n    remote = f'box:{run.remote_output_dir}'\n"
                        "    fetcher._rsync_glob(f'{remote}/{well}_out.zip', d)\n"),
    "a_parameter_built_into_text": "def f(cache, run):\n    cache._ssh_script(glob_script(f'{run.folder}/*.zip'))\n",
    "a_builder_off_the_roster": "def f(fetcher, run):\n    fetcher._list_remote_glob(make_glob(run))\n",
    "the_second_argument": "def f(host, run):\n    list_remote_glob(host, f'box:{run.out}/*.csv')\n",
    "by_keyword": "def f(host, run):\n    list_remote_glob(host, src_glob=f'box:{run.out}/*.csv')\n",
    "a_script": "def f(cache, run):\n    cache._ssh_script(f'cd {run.remote_output_dir}', check=False)\n",
    "percent": "def f(cache, run):\n    cache._ssh_script('cd %s' % run.out)\n",
    "format": "def f(cache, run):\n    cache._ssh_script('cd {}'.format(run.out))\n",
    "concatenated": "def f(cache, run):\n    cache._ssh_script('cd ' + run.out)\n",
    "added_to": "def f(cache, run):\n    s = 'cd '\n    s += run.out\n    cache._ssh_script(s)\n",
    "one_branch": ("def f(cache, run, x):\n    if x:\n        s = f'cd {run.out}'\n    else:\n        s = 'cd /'\n"
                   "    cache._ssh_script(s)\n"),
    "a_list_of_lines": ("def f(cache, here):\n    q_here = here\n    lines = ['true']\n    lines.append(f'rm -f {q_here}/x')\n"
                        "    cache._ssh_script('\\n'.join(lines) + '\\n')\n"),
    "a_label_that_is_a_path": "def f(cache, run):\n    well = run.out\n    cache._ssh_script(f'cd {well}')\n",
    "one_call_away": ("def script_of(folder):\n    return f'cd {folder}'\n"
                      "def f(cache, run):\n    cache._ssh_script(script_of(run.out))\n"),
    "a_builder_that_only_mentions_quoting": (
        "def remote_csv_globs(folder, well):\n    _remote_quote(folder)\n    return f'{folder}/*.csv'\n"
        "def f(host, run, well):\n    list_remote_glob(host, f'box:{remote_csv_globs(run.out, well)}')\n"),
    "a_loop_over_folders_called_well": "def f(cache, run):\n    for well in [run.out]:\n        cache._ssh_script(f'cd {well}')\n",
    "a_line_replaced": ("def f(cache, run):\n    lines = ['true', 'exit 0']\n    lines[0] = f'cd {run.out}'\n"
                        "    cache._ssh_script('\\n'.join(lines))\n"),
    "a_helper_that_returns_it_bare": ("def same(folder):\n    return folder\n"
                                      "def f(cache, run):\n    cache._ssh_script(f'cd {same(run.out)}')\n"),
    "a_helper_that_trims_it": ("def trimmed(folder):\n    return folder.rstrip('/')\n"
                               "def f(cache, run):\n    cache._ssh_script(f'cd {trimmed(run.out)}')\n"),
    "a_dictionary_asked": "def f(cache, run):\n    cache._ssh_script('cd ' + {'out': run.out}.get('out'))\n",
    "an_upper_case_local": "def f(cache, run):\n    OUT = run.out\n    cache._ssh_script(f'cd {OUT}')\n",
    "an_upper_case_attribute": "def f(cache, run):\n    cache._ssh_script(f'cd {run.OUT}')\n",
    "quoted_inside_quotes": "def f(cache, run):\n    cache._ssh_script(f'cd \"{_remote_quote(run.out)}\"')\n",
    "quoted_inside_single_quotes": "def f(cache, run):\n    cache._ssh_script(\"cd '%s'\" % _remote_quote(run.out))\n",
    "through_a_new_wrapper": ("def send(cache, text):\n    return cache._ssh_script(text)\n"
                              "def f(cache, run):\n    send(cache, f'cd {run.out}')\n"),
    "through_a_handle_on_an_object": "class G:\n    def f(self, run):\n        self.node._script(f'cd {run.out}')\n",
    "a_script_among_the_words": "def f(cache, run):\n    cache._ssh_run(['sh', '-c', f'cd {run.out}'])\n",
    "a_script_inside_a_quoted_script": (
        "def f(cache, run):\n    inner = f'cd {run.out}'\n    cache._ssh_script(f'bash -lc {_remote_quote(inner)}')\n"),
    "a_script_run_unquoted": (
        "def f(cache, run):\n    inner = f'cd {_remote_quote(run.out)}'\n    cache._ssh_script(f'bash -lc {inner}')\n"),
    "a_sender_handed_over": ("def g(send, run):\n    send(f'cd {run.out}')\n"
                             "def f(cache, run):\n    g(cache._ssh_script, run)\n"),
    "a_sender_under_a_local_name": "def f(cache, run):\n    send = cache._ssh_script\n    send(f'cd {run.out}')\n",
    "arguments_it_cannot_match": ("def g(cache, folder):\n    cache._ssh_script(f'cd {folder}')\n"
                                  "def f(cache, run):\n    g(*run.both)\n"),
    "a_call_it_does_not_know": "def f(cache, run):\n    cache._ssh_script(render(run))\n",
    "a_function_nothing_calls": "def f(cache, script):\n    cache._ssh_script(script)\n",
    "the_tail_of_a_pair": ("def f(cache, run):\n    for q, bare in [(_remote_quote(run.a), run.a)]:\n"
                           "        cache._ssh_script(f'cd {q} {bare}')\n"),
}


@pytest.mark.parametrize("shape", sorted(UNQUOTED_REMOTE_TEXT))
def test_remote_text_quote_guard_catches_an_unquoted_path(tmp_path, monkeypatch, shape):
    bad = _write(tmp_path, "bad_listing.py", _REMOTE_SENDERS + UNQUOTED_REMOTE_TEXT[shape])
    exc = _run_scan(monkeypatch, "tests.test_remote_listings_are_quoted",
                    "test_every_remote_script_quotes_its_paths", [bad])
    assert exc is not None and "bad_listing.py" in str(exc), f"the {shape} text went uncaught"


def test_remote_text_quote_guard_finds_nothing_in_the_senders_alone(tmp_path, monkeypatch):
    """So what it reports for a shape above is about the shape."""
    alone = _write(tmp_path, "senders.py", _REMOTE_SENDERS)
    assert _run_scan(monkeypatch, "tests.test_remote_listings_are_quoted",
                     "test_every_remote_script_quotes_its_paths", [alone]) is None


def test_remote_text_quote_guard_clears_quoted_paths(tmp_path, monkeypatch):
    good = _write(tmp_path, "good_listing.py", _REMOTE_SENDERS +
                  "def remote_csv_globs(folder, well):\n    q = _remote_quote(folder)\n"
                  "    return f'{q}/*_{_remote_quote(well)}.csv'\n"
                  "def f(host, fetcher, cache, run, d, well):\n"
                  "    remote = f'{host.ssh_alias}:{_remote_quote(run.remote_output_dir)}'\n"
                  "    fetcher._rsync_glob(f'{remote}/{_remote_quote(well)}_out.zip', d)\n"
                  "    list_remote_glob(host, f'{host.ssh_alias}:{remote_csv_globs(run.out, well)}')\n"
                  "    lines = [f'cd {_remote_quote(run.out)}']\n"
                  "    lines.append('ls ' + ' '.join(map(_remote_quote, run.files)))\n"
                  "    cache._ssh_script('\\n'.join(lines), check=False)\n"
                  "    for q, bare in [(_remote_quote(run.a), run.a)]:\n        g(cache, f'cd {q} && echo \"$({q})\"')\n"
                  "        cache._ssh_run(['sh', '-c', f'cd {q}', bare])\n"
                  "        cache._ssh_script(f'bash -lc {_remote_quote(f\"ls {q}\")}')\n"
                  "def g(cache, script):\n    return cache._ssh_script(script)\n")
    assert _run_scan(monkeypatch, "tests.test_remote_listings_are_quoted",
                     "test_every_remote_script_quotes_its_paths", [good]) is None


# ── every rsync command names its remote side through rsync_remote ──────────

_RSYNC_HEAD = "def f(host, run, d, files):\n"
_RSYNC = "resolve_rsync_binary(), *_rsync_ssh_transport(host), '-a'"

UNESCAPED_RSYNC_PATHS = {
    "an_f_string": f"    go([{_RSYNC}, f'{{host.ssh_alias}}:{{run.out}}/', to_rsync_path(d)])\n",
    "a_name": f"    src = f'{{host.ssh_alias}}:{{run.out}}'\n    go([{_RSYNC}, src, to_rsync_path(d)])\n",
    "a_parameter": f"    go([{_RSYNC}, d, to_rsync_path(run.local)])\n",
    "several_sources": f"    go([{_RSYNC}, *[f'{{host}}:{{p}}' for p in files], to_rsync_path(d)])\n",
    "added_later": f"    cmd = [{_RSYNC}]\n    cmd += [*files, f'{{host.ssh_alias}}:{{run.out}}/']\n",
    "appended": f"    cmd = [{_RSYNC}]\n    cmd.append(f'{{host.ssh_alias}}:{{run.out}}/')\n",
    "spread_into_another": f"    cmd = [{_RSYNC}]\n    go([*cmd, f'{{host.ssh_alias}}:{{run.out}}/'])\n",
    "concatenated": f"    cmd = [{_RSYNC}]\n    go(cmd + [f'{{host.ssh_alias}}:{{run.out}}/'])\n",
    "after_the_upload_command": ("    cmd = _upload_rsync_cmd(host)\n"
                                 "    cmd += [f'{host.ssh_alias}:{run.out}/']\n"),
    "the_program_under_a_name": "    rsync = resolve_rsync_binary()\n    go([rsync, f'box:{run.out}', d])\n",
    "the_bare_name": "    go(['rsync', '-a', f'box:{run.out}', d])\n",
}


def _rsync_scan(tmp_path, monkeypatch, body):
    from tests import test_rsync_remote_paths as guard

    path = _write(tmp_path, "bad_rsync.py", _RSYNC_HEAD + body)
    monkeypatch.setattr(guard, "rel", str)
    return guard._rsync_findings(path)


@pytest.mark.parametrize("shape", sorted(UNESCAPED_RSYNC_PATHS))
def test_rsync_path_guard_catches_a_path_that_is_not_escaped(tmp_path, monkeypatch, shape):
    findings, _sites = _rsync_scan(tmp_path, monkeypatch, UNESCAPED_RSYNC_PATHS[shape])
    assert findings and "bad_rsync.py" in findings[0], f"the {shape} command went uncaught"


def test_rsync_path_guard_clears_and_counts_the_builder(tmp_path, monkeypatch):
    body = (f"    go([{_RSYNC}, *rsync_remote(host.ssh_alias, run.out), to_rsync_path(d).rstrip('/') + '/'])\n"
            "    sources = [to_rsync_path(p) for p in files]\n"
            "    cmd = _upload_rsync_cmd(host)\n"
            "    cmd += [*sources, *rsync_remote(host.ssh_alias, run.out)]\n")
    assert _rsync_scan(tmp_path, monkeypatch, body) == ([], 2)


# ── remote shell text: mapping-style templates and posixpath.join ───────────

UNFOLLOWABLE_REMOTE_TEXT = {
    "percent_by_name": "def f(cache, run):\n    cache._ssh_script('ls %(d)s' % {'d': run.out})\n",
    "percent_by_name_from_a_local": ("def f(cache, run):\n    v = {'d': run.out}\n"
                                     "    cache._ssh_script('ls %(d)s' % v)\n"),
    "percent_a_named_template": ("T = 'ls %s'\n"
                                 "def f(cache, run):\n    cache._ssh_script(T % {'d': run.out})\n"),
    "format_a_splat": "def f(cache, run):\n    v = {'d': run.out}\n    cache._ssh_script('ls {d}'.format(**v))\n",
    "format_an_attribute_field": "def f(cache, host):\n    cache._ssh_script('ls {h.field}'.format(h=host))\n",
    "format_an_item_field": "def f(cache, v):\n    cache._ssh_script('ls {h[d]}'.format(h=v.paths))\n",
    "dict_by_keyword": ("def f(cache, run):\n    v = dict(d=run.out)\n"
                        "    cache._ssh_script(f\"ls {v['d']}\")\n"),
    "posixpath_join_past_its_first_part": (
        "import posixpath\ndef f(cache, run):\n    q = _remote_quote(run.a)\n"
        "    cache._ssh_script('cd ' + posixpath.join(q, run.out))\n"),
}


@pytest.mark.parametrize("shape", sorted(UNFOLLOWABLE_REMOTE_TEXT))
def test_remote_text_quote_guard_fails_on_a_shape_it_cannot_follow(tmp_path, monkeypatch, shape):
    bad = _write(tmp_path, "bad_listing.py", _REMOTE_SENDERS + UNFOLLOWABLE_REMOTE_TEXT[shape])
    exc = _run_scan(monkeypatch, "tests.test_remote_listings_are_quoted",
                    "test_every_remote_script_quotes_its_paths", [bad])
    assert exc is not None and "bad_listing.py" in str(exc), f"the {shape} text went uncaught"


def test_remote_text_quote_guard_follows_every_part_of_a_quoted_posixpath_join(tmp_path, monkeypatch):
    good = _write(tmp_path, "good_listing.py", _REMOTE_SENDERS +
                  "import posixpath\ndef f(cache, run):\n"
                  "    cache._ssh_script('cd ' + posixpath.join(_remote_quote(run.a), _remote_quote(run.b)))\n")
    assert _run_scan(monkeypatch, "tests.test_remote_listings_are_quoted",
                     "test_every_remote_script_quotes_its_paths", [good]) is None


def test_remote_text_quote_guard_says_where_a_value_enters_the_script(tmp_path, monkeypatch):
    bad = _write(tmp_path, "bad_listing.py", _REMOTE_SENDERS +
                 "def script_of(folder):\n    return f'cd {folder}'\n"
                 "def f(cache, run):\n    cache._ssh_script(script_of(run.out))\n")
    exc = _run_scan(monkeypatch, "tests.test_remote_listings_are_quoted",
                    "test_every_remote_script_quotes_its_paths", [bad])
    line = (_REMOTE_SENDERS + "def script_of(folder):\n").count("\n") + 1
    assert f"(enters the script at {bad}:{line})" in str(exc)


# ── docstrings below a statement ─────────────────────────────────────────────

DISPLACED_DOCSTRINGS = {
    "function": 'def f(ctx):\n    app = ctx.window\n    """Docs."""\n    return app\n',
    "class": 'class C:\n    changed = Signal(str)\n\n    """Docs."""\n',
    "async": 'async def f():\n    x = 1\n    """Docs."""\n',
    "method": 'class C:\n    """Docs."""\n\n    def f(self):\n        app = self.window\n        """Docs."""\n',
}


@pytest.mark.parametrize("shape", sorted(DISPLACED_DOCSTRINGS))
def test_docstring_guard_catches_a_string_below_a_statement(tmp_path, monkeypatch, shape):
    bad = _write(tmp_path, "bad_docstring.py", DISPLACED_DOCSTRINGS[shape])
    exc = _run_scan(monkeypatch, "tests.test_a_docstring_comes_first",
                    "test_no_docstring_sits_below_a_statement", [bad])
    assert exc is not None, f"the displaced {shape} docstring went uncaught"
    assert "bad_docstring.py" in str(exc)


def test_docstring_guard_clears_a_docstring_that_comes_first(tmp_path, monkeypatch):
    good = _write(tmp_path, "good_docstring_first.py",
                  'def f(ctx):\n    """Docs."""\n    app = ctx.window\n    return app\n\n\n'
                  'class C:\n    """Docs."""\n\n    x = 1\n    """About x."""\n\n\n'
                  'def g():\n    """Docs."""\n    """A second string."""\n')
    assert _run_scan(monkeypatch, "tests.test_a_docstring_comes_first",
                     "test_no_docstring_sits_below_a_statement", [good]) is None


# ── a renderer.py draws: no Qt, no controller ───────────────────────────────

RENDERER_IMPORT_VIOLATIONS = {
    "lazy controller": 'from review.core.lazy import lazy\nredraw = lazy("review.features.qc.controller", "redraw")\n',
    "import_module of a controller": 'import importlib\nqc = importlib.import_module("review.features.qc.controller")\n',
    "matplotlib's Qt bridge": "from matplotlib.backends.qt_compat import QtGui\n",
    "qt": "from PySide6.QtCore import Qt\n",
    "qt_function_local": "def draw(ax):\n    import PySide6.QtWidgets\n",
    "qt_backend": "from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg\n",
    "controller": "from review.features.x.controller import redraw\n",
    "controller_function_local": "def draw(ax):\n    from review.features.x import controller\n",
    "core_controller": "from review.core.channel_state_controller import on_cutoff_for_column\n",
    "relative_controller": "from .controller import redraw\n",
}


def _renderer_guard(monkeypatch, tmp_path):
    import tests.test_architecture_contracts as contracts
    monkeypatch.setattr(contracts, "REVIEW", tmp_path / "review")
    try:
        contracts.test_a_renderer_imports_no_qt_and_no_controller()
    except AssertionError as exc:
        return exc
    return None


@pytest.mark.parametrize("shape", sorted(RENDERER_IMPORT_VIOLATIONS))
def test_renderer_import_guard_catches(tmp_path, monkeypatch, shape):
    _write(tmp_path, "review/features/x/renderer.py", RENDERER_IMPORT_VIOLATIONS[shape])
    assert _renderer_guard(monkeypatch, tmp_path) is not None, f"the {shape} import walked past the guard"


def test_renderer_import_guard_clears_drawing_code(tmp_path, monkeypatch):
    _write(tmp_path, "review/features/x/renderer.py",
           "from matplotlib.ticker import MaxNLocator\nfrom review.features.x import collect\n")
    exc = _renderer_guard(monkeypatch, tmp_path)
    assert exc is None, f"the guard fired on a drawing module's own imports: {exc}"


def _agent_gate(monkeypatch, edit) -> AssertionError | None:
    module = importlib.import_module("tests.test_the_agent_job_runs_for_agent_code")
    ci = edit(module._ci_text())
    monkeypatch.setattr(module, "_ci_text", lambda: ci)
    try:
        module.test_every_path_of_the_agent_server_runs_the_agent_job()
    except AssertionError as exc:
        return exc
    return None


def test_agent_job_gate_guard_catches_a_pattern_without_the_mcp_window(monkeypatch):
    def drop(ci):
        assert "ui/mcp_window/|" in ci
        return ci.replace("ui/mcp_window/|", "")
    error = _agent_gate(monkeypatch, drop)
    assert error is not None, "the guard passed a gate that misses the MCP window"
    assert "ui/mcp_window/controller.py" in str(error)


def test_agent_job_gate_guard_clears_the_workflow_as_it_is(monkeypatch):
    assert _agent_gate(monkeypatch, lambda ci: ci) is None


@pytest.mark.parametrize("exclusion", [
    'changed=$(echo "$changed" | grep -v "^ui/")',
    'changed=$(git diff --name-only HEAD -- . ":(exclude)ui/")',
    'changed=$(grep "^agent" <<< "$changed")',
])
def test_agent_job_gate_guard_catches_an_exclusion_beside_the_pattern(monkeypatch, exclusion):
    def add(ci):
        marker = "            if grep -qE '^(agent/|"
        assert ci.count(marker) == 1
        return ci.replace(marker, f"            {exclusion}\n{marker}")
    error = _agent_gate(monkeypatch, add)
    assert error is not None, f"the guard passed a gate step with {exclusion}"
    assert "Does this change touch the agent server?" in str(error)


@pytest.mark.parametrize("entry, named", [
    ((("image_grd",), "offered by the images"), "Image Table: 'image_grd' is no request"),
    ((("image_grid",), "offered by image_grid and image_movie"), "Image Table: the sentence names image_movie"),
    (((), "offered by image_grid, which draws it"), "Image Table: the sentence names image_grid"),
    (((), "  "), "Image Table: no sentence"),
    ((("read_cells", "shutdown"), "read_cells gives rows"), "Image Table: its requests hold shutdown"),
    (((), "offered by image-grid"), "Image Table: the sentence names image_grid"),
    (((), "offered by Image_Grid"), "Image Table: the sentence names image_grid"),
])
def test_roster_request_guard_catches_a_name_that_parts_from_its_sentence(entry, named):
    from tests import _agent_settings_scan as scan

    wrong = scan.misnamed_requests({"Image Table": entry}, {"image_grid", "image_movie", "read_cells", "shutdown"})
    assert len(wrong) == 1 and wrong[0].startswith(named), wrong


def test_roster_request_guard_clears_requests_that_back_their_sentence():
    from tests import _agent_settings_scan as scan

    # A name inside a longer word, such as a test file's, is no naming of the request.
    assert scan.misnamed_requests({"a": (("image_grid",), "Image-grid; test_agent_image_movie holds it"), "b": ((), "a table")},
                                  {"image_grid", "image_movie"}) == []


_NEW_BUTTON = 'B = ControlSpec(id="rebuild", kind=k.ACTION)\nH = _row("by_helper")\n' \
    'def _row(spec_id):\n    return ControlSpec(id=spec_id, kind=k.PAGE_ROW)'


def _command_faults(listed):
    from tests import _agent_settings_scan as scan

    ids = {i for i, valued in scan.specs_made(ast.parse(_NEW_BUTTON)).items() if not valued}
    return scan.command_faults({"a.controls": ids}, listed)


def test_command_button_guard_catches_a_new_button_and_an_entry_that_is_gone():
    assert _command_faults({"a.controls": {"by_helper": 1}}) == (["a.controls: rebuild"], [])
    assert _command_faults({}) == (["a.controls: by_helper", "a.controls: rebuild"], [])
    assert _command_faults({"a.controls": {"by_helper": 1, "rebuild": 1, "old": 1}, "b.controls": {"*": 1}}) == (
        [], ["a.controls: old", "b.controls: *"])


def test_command_button_guard_clears_listed_buttons():
    assert _command_faults({"a.controls": {"by_helper": 1, "rebuild": 1}}) == ([], [])


def test_command_button_guard_takes_a_star_for_one_computed_id_and_never_for_every_button():
    from tests import _agent_settings_scan as scan

    assert scan.command_faults({"ui.dataset_tools": {"reset_view", "copy"}}, {"ui.dataset_tools": {"*": 1}}) == (
        ["ui.dataset_tools: copy", "ui.dataset_tools: reset_view"], ["ui.dataset_tools: *"])
    assert scan.command_faults({"a": {"*", "go"}}, {"a": {"*": 1}}) == (["a: go"], [])
    assert scan.command_faults({"a": {"*", "go"}}, {"a": {"*": 1, "go": 1}}) == ([], [])


def test_owed_sentence_guard_catches_a_request_that_is_none_and_clears_one_that_is():
    from tests import _agent_settings_scan as scan

    assert scan.unknown_requests({"a: x": "no request does it; save_group only adds."}, {"save_groups"}) == [
        "a: x: 'save_group' is no request"]
    assert scan.unknown_requests({"a: x": "no request does it; save_groups only adds a group."}, {"save_groups"}) == []
    methods = {"save_groups", "plan_run", "read_cells"}
    for word in ("save-group", "Save_Group", "plan_run2"):
        assert scan.unknown_requests({"a: x": f"{word} does it."}, methods) == [f"a: x: {word!r} is no request"]
    # The same request spelled another way, and English that joins words with a hyphen.
    assert scan.unknown_requests({"a: x": "Save-Groups and PLAN_RUN keep All-Well's read-only, by-hand set-up."}, methods) == []


# ── inputs with no spec, and what an agent has of them ─────────────────────
def test_the_input_scan_catches_a_slider_built_in_a_function_and_clears_a_type_check():
    import ast

    from tests import _agent_settings_scan as scan

    built = "from PySide6.QtWidgets import QSlider\n\n\ndef strip(parent):\n    return QSlider(parent)\n"
    checked = "from PySide6.QtWidgets import QSlider\n\n\ndef strip(w: QSlider):\n    return isinstance(w, QSlider)\n"
    classes = scan.input_classes()
    assert scan.inputs_built(ast.parse(built), classes) == {("strip", "QSlider")}
    assert scan.inputs_built(ast.parse(checked), classes) == set()


def test_the_answer_of_an_input_is_held_to_what_it_names():
    from agent.protocol import METHODS
    from tests._agent_inputs_roster import answer, unbacked

    specs = {"review.features.barplot.controls": {"smooth"}, "review.features.heatmap.controls": {"cmap", "aggregation"},
             "review.features.tracking.controls": {"lineage"}, "review.features.agent._quality_page": {"nanowell_focus"},
             "analyze.controls": {"analyze_flatfield"},
             "review.features.image_browser.image_table._output_controls": {"image_table_movie_fmt"}}

    def said(module="review.features.barplot.tab_view", **kw):
        return unbacked({f"{module} w": answer(**kw)}, METHODS, specs)

    assert said(adopted=("smooth",)) == [] and said(why="the log") == [] and said(owed="nothing does it") == []
    # A field of the request, one nested in it (CellRules under draw_plot), and a setting it takes.
    assert said(offered=("channel", "on_cutoffs", "smooth"), by=("draw_plot",)) == []
    assert said(offered=("analyze_flatfield",), by=("plan_run",)) == []
    assert said(adopted=("gone",)) == ["review.features.barplot.tab_view w: 'gone' is no control spec's id"]
    # A spec of another page: neither in the widget's package nor imported by it, and no exception names it.
    assert said(adopted=("cmap",)) == ["review.features.barplot.tab_view w: 'cmap' is a spec of review.features.heatmap.controls, "
                                       "which is not this widget's"]
    # One the widget's module imports, from another package, and one an exception names.
    assert unbacked({"ui.phone_shell w": answer(adopted=("shell_present",))}, METHODS, {"ui.shell_controls": {"shell_present"}}) == []
    assert unbacked({"allwell w": answer(adopted=("shell_present",))}, METHODS, {"ui.shell_controls": {"shell_present"}}) == []
    # A field of another request than the one named, and a plot's setting offered to a run.
    wrong = "review.features.barplot.tab_view w: {!r} is no field or setting of those requests"
    assert said(offered=("destination",), by=("draw_plot",)) == [wrong.format("destination")]
    assert said(offered=("cmap",), by=("plan_run",)) == [wrong.format("cmap")]
    # A request that takes no setting by name.
    assert said(offered=("cmap",), by=("save_groups",)) == [wrong.format("cmap")]
    assert said(offered=("channel",)) == ["review.features.barplot.tab_view w: offers a name by no request"]
    # The Image Table's output row is read for a movie alone.
    movie = "image_table_movie_fmt"
    assert said(offered=(movie,), by=("image_movie",)) == []
    assert said(offered=(movie,), by=("image_grid",)) == [wrong.format(movie)]
    # cells as a list of addresses, settings of a dataclass of their own, cells as rules (the quality filters alone), and a
    # dict of settings that is another page's: none takes a heat map's or a tracking page's setting.
    assert said(offered=("aggregation",), by=("cell_images",)) == [wrong.format("aggregation")]
    assert said(offered=("aggregation",), by=("plan_conversion",)) == [wrong.format("aggregation")]
    assert said(offered=("aggregation",), by=("save_cell_rules",)) == [wrong.format("aggregation")]
    assert said(offered=("nanowell_focus",), by=("save_cell_rules",)) == []
    assert said(offered=("lineage",), by=("image_grid",)) == [wrong.format("lineage")]
    assert said(offered=("lineage",), by=("draw_plot",)) == [wrong.format("lineage")]
    assert said(offered=("aggregation",), by=("draw_plot",)) == []
    assert answer(offered=("fov",), by=("field_image",), owed="the rest").why == "offered as fov by field_image; owed to AC1: the rest"


def test_an_exception_for_a_spec_elsewhere_that_nothing_needs_is_named():
    from tests._agent_inputs_roster import answer, unused_exceptions

    needed = {"allwell w": answer(adopted=("shell_present",))}
    specs = {"ui.shell_controls": {"shell_present"}}
    assert "allwell: ui.shell_controls" not in unused_exceptions(needed, specs)
    assert "allwell: ui.shell_controls" in unused_exceptions({}, specs)
    # One of two modules that both hold the only id adopted is not needed while the other is listed.
    from tests import _agent_inputs_roster as roster

    two = {"review.core.inspector_pages w": answer(adopted=("series",))}
    held = {"review.features.response.controls": {"series"}, "review.features.scatter.controls": {"series"}}
    assert [u for u in roster.unused_exceptions(two, held) if u.startswith("review.core")] == ["review.core.inspector_pages: review.features.response.controls",
                                                   "review.core.inspector_pages: review.features.scatter.controls"]


def test_a_page_named_besides_is_one_its_reader_names_by_the_package():
    from tests._agent_inputs_roster import names_package

    assert names_package({"review.features.batch_export.tab_view"}, "review.features.batch_export")
    assert names_package({"review.features.batch_export"}, "review.features.batch_export")
    # A sentence that mentions it, and another package whose name starts the same way.
    assert not names_package({"see review.features.batch_export for it", "review.features.batch_export_old.x"},
                             "review.features.batch_export")


def test_a_reader_that_only_mentions_a_package_does_not_name_it(monkeypatch):
    from tests import _agent_inputs_roster as roster

    monkeypatch.setattr(roster, "SETTINGS_READ", {"draw_plot": (("no.reader",), ("a.page.controls",), "")})
    specs, said = {"a.page.controls": {"x"}}, "draw_plot: no reader names a.page.controls or its package"
    monkeypatch.setattr(roster, "names_in", lambda _module: frozenset({"see a.page for it"}))
    assert said in roster.stale_settings_rows({}, specs)
    monkeypatch.setattr(roster, "names_in", lambda _module: frozenset({"a.page"}))
    assert said not in roster.stale_settings_rows({}, specs)


def test_a_reader_that_is_gone_is_named_unless_it_went_with_the_tracking_feature(monkeypatch):
    from tests import _agent_inputs_roster as roster, _track_build

    gone, left_out = "review.features.nanowell_gone._agent_page", f"{_track_build.PACKAGE}.gone"
    monkeypatch.setattr(roster, "SETTINGS_READ", {"a": ((gone,), (), ""), "b": ((left_out,), (), "")})

    def said(present: bool) -> list[str]:
        monkeypatch.setattr(_track_build, "in_this_build", lambda: present)
        return [w for w in roster.stale_settings_rows({}, {}) if "reader" in w]

    of_a = [f"a: its reader {gone} is gone", "a: its readers name no spec module"]
    assert said(True) == [*of_a, f"b: its reader {left_out} is gone", "b: its readers name no spec module"]
    assert said(False) == of_a


def test_a_request_that_takes_settings_has_a_row_saying_whose():
    import dataclasses

    from tests._agent_inputs_roster import stale_settings_rows

    @dataclasses.dataclass(frozen=True)
    class Dicted:
        settings: dict = dataclasses.field(default_factory=dict)

    @dataclasses.dataclass(frozen=True)
    class Typed:
        settings: int = 0

    wrong = stale_settings_rows({"draw_plot": Dicted, "a_new_one": Dicted}, {"review.features.barplot.controls": {"smooth"}})
    assert "a_new_one: takes settings, and SETTINGS_READ has no row for it" in wrong
    assert not [w for w in wrong if w.startswith("draw_plot")], wrong
    assert "draw_plot: has a row in SETTINGS_READ and takes no dict of settings" in stale_settings_rows({"draw_plot": Typed}, {})
    # A reader that reads no page, given nothing besides.
    assert "draw_plot: its readers name no spec module" in stale_settings_rows({"draw_plot": Dicted}, {"x.y": {"z"}})


# ── review's lower layers import nothing above them ─────────────────────────

LOWER_LAYER_VIOLATIONS = {
    "persistence_controller_function_local": (
        "persistence", "def load(ctx):\n    from review.core.selection_controller import set_selected_wells\n"),
    "persistence_view_by_package": ("persistence", "def load(ctx):\n    from review.core import status_view\n"),
    "persistence_review_dot_core": ("persistence", "from review import core\n"),
    "persistence_relative_feature": ("persistence", "from ..features.qc import controller\n"),
    "persistence_lazy_string": (
        "persistence", 'f = lazy("review.features.heatmap.controller", "redraw_heatmap")\n'),
    "persistence_lazy_names_string": (
        "persistence", 'a, b = lazy_names("review.core.reset_scopes", "a", "b")\n'),
    "domain_core": ("domain", "def f(ctx):\n    from review.core.plot_failure import show_redraw_failed\n"),
    "domain_import_module": ("domain", 'import importlib\nm = importlib.import_module("review.core.plot_style")\n'),
    "persistence_window": ("persistence", "def f():\n    from review.runtime_app import ReviewApp\n"),
    "persistence_message_box": ("persistence", "from PySide6.QtWidgets import QMessageBox\n"),
    "persistence_theme": ("persistence", "from ui import theme\n"),
    "domain_widget_package": ("domain", "from widgets import canvas\n"),
    "data_widgets": ("data", "from PySide6.QtWidgets import QLabel\n"),
    "data_widget_package": ("data", "def f():\n    from widgets import canvas\n"),
}


def _lower_layer_offenders(tmp_path, layer: str, body: str) -> list[str]:
    import tests.test_layering as layering
    _write(tmp_path, f"review/{layer}/x.py", body)
    return layering._upward_imports(tmp_path / "review")


@pytest.mark.parametrize("shape", sorted(LOWER_LAYER_VIOLATIONS))
def test_lower_layer_guard_catches(tmp_path, shape):
    layer, body = LOWER_LAYER_VIOLATIONS[shape]
    assert len(_lower_layer_offenders(tmp_path, layer, body)) == 1, f"the {shape} import walked past the guard"


@pytest.mark.parametrize("layer, body", [
    ("persistence", "from review.domain import cutoffs\nfrom review.persistence import _doc\nfrom . import _io\n"),
    ("persistence", 'MESSAGE = "review.core.reset_scopes"\n'),
    ("domain", "from review.domain.numeric import nearest_index\nfrom util.timepoint import hours_label\n"),
    ("data", "from PySide6.QtCore import QObject\nfrom review.domain import cutoffs\n"),
])
def test_lower_layer_guard_clears_a_downward_import(tmp_path, layer, body):
    assert _lower_layer_offenders(tmp_path, layer, body) == []


# ── function-local imports ───────────────────────────────────────────────────

def _unexplained(body: str) -> list[int]:
    from tests.test_local_imports_say_why import unexplained_imports
    return unexplained_imports(ast.parse(body), body, frozenset({"review", "util"}))


@pytest.mark.parametrize("body", [
    "def f():\n    from review.domain import cutoffs\n",
    "def f():\n    import util.well_token as wt\n",
    "def f():\n    from .sibling import name\n",
    "def f():\n    # lazy import\n    from review.domain import cutoffs\n",
    "def f():\n    # cycle: a -> b -> a\n    x = 1\n    from review.domain import cutoffs\n",
    "class C:\n    def m(self):\n        if self.x:\n            from review import ReviewApp\n",
])
def test_local_import_guard_catches(body):
    assert len(_unexplained(body)) == 1


@pytest.mark.parametrize("body", [
    "from review.domain import cutoffs\n",
    "def f():\n    import math\n    from PySide6.QtWidgets import QLabel\n",
    "def f():\n    # cycle: a -> b -> a\n    from review.domain import cutoffs\n    from util import well_token\n",
    "def f():\n    from util import well_token  # heavy: loads numpy\n",
    "# local imports: every one here is deferred so that a feature can be removed\n"
    "def f():\n    from review.domain import cutoffs\n",
])
def test_local_import_guard_clears_an_explained_or_third_party_import(body):
    assert _unexplained(body) == []


@pytest.mark.parametrize("comment", ["# heavy", "# heavy:", "# name of the thing", "# the feature can be removed"])
def test_local_import_guard_wants_words_after_the_tag(comment):
    assert len(_unexplained(f"def f():\n    {comment}\n    from review.domain import cutoffs\n")) == 1
