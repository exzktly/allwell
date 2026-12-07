"""Row J2: every roster a page with a figure, a state slice and a spec module joins carries the Tracking page.

Most of these rosters are lists somebody wrote when there were fewer pages, and a page missing from one fails quietly:
the control is built, it is wired, and the roster that should have reached it does not name it. So this file takes
what is true of the page from the places that define it, never from a second list written here: its **name** and its
**state slice** from the feature registry's descriptor (the one descriptor whose state is the tracking slice), and its
**widget keys** from the page's own builder, ``review/features/tracking/tab_view.py``, which registers each. It then
imports each production roster and asserts the exact entry is in it, and a failure names the roster by its qualified
name.

The rosters that live in tests (``tests/_spec_pages.py``, the fixed-actions and Save-menu lists and the rest) are held
by the guards that own them, which this commit makes pass with Tracking present; they are not repeated here.
"""

from __future__ import annotations

import ast
import re
import tomllib

from tests._repo_scan import REPO_ROOT, parse_source

TAB_VIEW = REPO_ROOT / "review" / "features" / "tracking" / "tab_view.py"


def _descriptor():
    from review.features.registry import build_feature_registry

    owners = [d for d in build_feature_registry().all() if any(s.attr == "tracking" for s in d.states)]
    assert len(owners) == 1, [d.name for d in owners]
    return owners[0]


def _widget_keys() -> dict[str, str]:
    """The page's figure, canvas and card keys, read from the registrations in ``tab_view.py``."""
    registered = set(re.findall(r'\.register\("(_tr_[a-z_]+)"', TAB_VIEW.read_text(encoding="utf-8")))
    keys = {suffix: key for suffix in ("fig", "canvas", "card") for key in registered if key.endswith("_" + suffix)}
    assert set(keys) == {"fig", "canvas", "card"}, registered
    return keys


def _style_mapping() -> dict:
    """The scope mapping local to ``features/export/style.py::open_export_style_panel``, read from its source."""
    tree = parse_source(REPO_ROOT / "review" / "features" / "export" / "style.py")
    fn = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "open_export_style_panel")
    assign = next(n for n in ast.walk(fn) if isinstance(n, ast.Assign)
                  and any(isinstance(t, ast.Name) and t.id == "mapping" for t in n.targets))
    return ast.literal_eval(assign.value)


def test_every_roster_carries_the_tracking_page_with_the_exact_entry():
    from review.core import app_state, plot_card_actions, plot_style, selection_controller
    from review.features.export import properties_view
    from scripts import profile_build
    from ui import help_topics

    d = _descriptor()
    name, slice_name, keys = d.name, "tracking", _widget_keys()
    fig, canvas, card = keys["fig"], keys["canvas"], keys["card"]

    # (qualified roster name, what the roster holds for the page, what it must hold)
    checks = [
        ("review.core.app_state._FEATURE_STATE_OWNERS", app_state._FEATURE_STATE_OWNERS.get(slice_name), name),
        ("review.core.plot_style._FIG_PREF_KEY_MAP", (fig, slice_name) in plot_style._FIG_PREF_KEY_MAP, True),
        ("review.core.selection_controller._EXTRA_REP_MIRROR_TABS",
         name in selection_controller._EXTRA_REP_MIRROR_TABS, True),
        ("review.core.selection_controller._GROUP_EDIT_FOLLOWERS",
         name in selection_controller._GROUP_EDIT_FOLLOWERS, True),
        ("review.core.plot_card_actions._CARDS", (card, f"{slice_name}.png") in plot_card_actions._CARDS, True),
        ("review.features.export.properties_view._FIGURE_OWNING_FEATURES",
         (fig, name) in properties_view._FIGURE_OWNING_FEATURES, True),
        ("review.features.export.style.open_export_style_panel's mapping",
         _style_mapping().get(slice_name), (fig, canvas, f"{slice_name}_figure")),
        ("ui.help_topics.SECTION_BY_PAGE", help_topics.SECTION_BY_PAGE.get(name), "Cell tracking"),
        ("scripts.profile_build.README_SECTION_FEATURES",
         profile_build.README_SECTION_FEATURES.get("Cell tracking"), name),
    ]
    wrong = [(roster, held, wanted) for roster, held, wanted in checks if held != wanted]
    assert not wrong, "\n".join(f"{roster} holds {held!r}, not {wanted!r}" for roster, held, wanted in wrong)


def test_the_full_profile_has_a_tracking_entry_that_names_the_page_s_files_and_tests():
    data = tomllib.loads((REPO_ROOT / "profiles" / "full.toml").read_text(encoding="utf-8"))
    entries = [f for f in data["feature"] if f["name"] == _descriptor().name]
    assert len(entries) == 1
    assert entries[0]["paths"] == [
        "review/features/tracking", "review/data/track_store.py", "review/data/track_join.py",
        "review/domain/track_edits.py", "review/domain/track_time.py", "review/persistence/track_edits.py",
        "analyze/tracking_section.py", "analyze/tracking_controls.py"]
    assert entries[0]["tests"] == ["tests/test_tracking_*.py"]
    for path in entries[0]["paths"]:
        assert (REPO_ROOT / path).exists(), path


def test_the_readme_has_the_one_heading_the_help_topic_names():
    from ui import help_topics

    readme = (REPO_ROOT / "_Docs" / "Markdowns" / "README_WellViewer.md").read_text(encoding="utf-8")
    heading = help_topics.SECTION_BY_PAGE[_descriptor().name]
    assert readme.count(f"\n### {heading}\n") == 1
    assert "   - [Cell tracking](#cell-tracking)\n" in readme
