"""Row J2: every roster a page with a figure, a state slice and a spec module joins carries the Tracking page.

Most of these rosters are lists somebody wrote when there were fewer pages, and a page missing from one fails quietly:
the control is built, it is wired, and the roster that should have reached it does not name it. So this file takes
what is true of the page from the places that define it, never from a second list written here: its **name** and its
**state slice** from the feature registry's descriptor (the one descriptor whose state is the tracking slice), and its
**widget keys** from the page's own builder, ``review/features/tracking/tab_view.py``, which registers each. It then
imports each production roster and asserts the exact entry is in it, and a failure names the roster by its qualified
name.

The rosters that live in tests are held here too, because deleting Tracking from each of them leaves the guard that owns
it green: the fixed-actions page list, the two Save-menu lists, the rail-sections row and the sentence-case names.
``tests/_spec_pages.py::SPEC_PAGES`` is not among them until the first row that makes a ``ControlSpec`` in the page's
``controls.py`` (row J4); an entry for a module with none fails ``test_every_spec_module_is_walked``.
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
        "review/domain/mask_edits.py", "review/persistence/mask_edits.py", "review/data/effective_mask.py",
        "review/data/effective_mask_source.py", "analyze/tracking_section.py", "analyze/tracking_controls.py",
        "analyze/tracking_local.py", "analyze/tracking_env_dialog.py", "analyze/tracking_env_controls.py"]
    assert entries[0]["tests"] == ["tests/test_tracking_*.py"]
    for path in entries[0]["paths"]:
        assert (REPO_ROOT / path).exists(), path


def test_the_tests_own_rosters_carry_the_tracking_page():
    from tests import (test_a_page_has_the_three_fixed_actions as fixed, test_export_menu_acts_on_its_own_card as export,
                       test_labels_are_sentence_case as labels, test_plot_save_menu as save,
                       test_rail_sections_are_declared as rails)

    d = _descriptor()
    rail_rows = next(m.args[1] for m in rails.test_the_tab_switch_shows_exactly_the_page_s_frames.pytestmark
                     if m.name == "parametrize")
    checks = [
        ("tests.test_a_page_has_the_three_fixed_actions.PAGES", fixed.PAGES.get(d.name), ((False, True, False), True)),
        ("tests.test_plot_save_menu.PLOT_TAB_VIEWS", "tracking/tab_view.py" in save.PLOT_TAB_VIEWS, True),
        ("tests.test_export_menu_acts_on_its_own_card._TAB_VIEWS",
         "review/features/tracking/tab_view.py" in export._TAB_VIEWS, True),
        ("tests.test_rail_sections_are_declared's rows", (d.name, {"_sidebar_main_frame"}, 1) in rail_rows, True),
        ("tests.test_labels_are_sentence_case.PROPER", d.name in labels.PROPER, True),
    ]
    wrong = [(roster, held, wanted) for roster, held, wanted in checks if held != wanted]
    assert not wrong, "\n".join(f"{roster} holds {held!r}, not {wanted!r}" for roster, held, wanted in wrong)


def test_the_readme_has_the_one_heading_the_help_topic_names_in_its_place():
    from ui import help_topics

    readme = (REPO_ROOT / "_Docs" / "Markdowns" / "README_WellViewer.md").read_text(encoding="utf-8")
    heading = help_topics.SECTION_BY_PAGE[_descriptor().name]
    assert readme.count(f"\n### {heading}\n") == 1
    # the section sits inside "Review mode", after Nanowells and before Image Browser
    review_mode = readme.index("\n## Review mode")
    next_h2 = readme.index("\n## ", review_mode + 1)
    at = readme.index(f"\n### {heading}\n")
    assert review_mode < readme.index("\n### Nanowells\n") < at < readme.index("\n### Image Browser\n") < next_h2
    # and the Contents line is the one directly above Image Browser's
    assert f"   - [{heading}](#cell-tracking)\n   - [Image Browser](#image-browser)" in readme
