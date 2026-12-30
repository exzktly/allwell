"""An agent can set what a person can, and goes on being able to as the app grows.

What ``draw_plot`` takes in its ``settings`` is read off the pages' own control specs, so a control added to one of the six
plots needs nothing here. What this file holds is the rest: every spec of the app that holds a value is offered, exempt
with its reason, or owed to a row of the tracker; every command button is done by a named request, says why none should,
or is owed; every page of the feature registry has an answer; and an input widget
built on a plot's page without a spec is known, with its reason. A new one of any of them fails until somebody decides.

What it cannot see, because the source does not say it is a setting: a gesture on the figure (a right-click that hides a
legend, a dragged bar), a value kept by a widget painted in this app that is no input class (the heat map's grid of wells),
and one a menu's plain action writes. ``review/features/agent/_settings_extra.py`` describes those that were found by
reading the pages.
"""

from __future__ import annotations

import ast
from fnmatch import fnmatchcase
from importlib.util import find_spec

import pytest

from agent.protocol import METHODS
from tests import _agent_settings_scan as scan
from tests._agent_settings_roster import COMMANDS, NO_REQUEST, OWED, OWED_COMMANDS
from tests._repo_scan import parse_source, python_sources

pytest.importorskip("PySide6")

#: Every page of the feature registry: ``(requests, why)``. ``requests`` are the methods of ``agent.protocol.METHODS``
#: that give an agent its settings, or ``()`` where none does, and ``why`` says how, or why none is needed.
PAGES: dict[str, tuple[tuple[str, ...], str]] = {
    **dict.fromkeys(("Bar Plots", "Line Graphs", "Distribution", "Scatter Plot", "Heat Map", "Response Curves"),
                    (("draw_plot",), "offered by draw_plot")),
    "Nanowells": (("draw_nanowells", "test_nanowells", "nanowell_view", "nanowell_image", "save_nanowell_settings",
                   "nanowell_problems", "nanowell_anchor_view", "set_nanowell_anchor", "nanowell_fiducials",
                   "nanowell_test_design"),
                  "draw_nanowells, test_nanowells and nanowell_view take its settings, save_nanowell_settings keeps them and "
                  "nanowell_image takes its arguments; nanowell_problems, nanowell_anchor_view and set_nanowell_anchor work "
                  "its QC view and anchors, nanowell_fiducials says where the run found each square, and nanowell_test_design "
                  "what its Rare responders test could detect"),
    "Statistics": (("compare_groups", "list_settings"), "compare_groups takes its settings, and list_settings lists them"),
    "Cell Gating": (("save_cell_rules", "suggest_cutoff", "list_settings"),
                    "cells of a request, save_cell_rules for good, suggest_cutoff for its optimizer; "
                    "list_settings lists its gates and cutoffs"),
    "Home": ((), "its settings are its sub-pages'"),
    "Plotting": ((), "its settings are the six plots'"),
    "Image Browser": ((), "its settings are its sub-pages'"),
    "Segmentation": (("field_image", "image_grid"), "field_image and image_grid take what it offers as arguments"),
    "Image Table": (("image_grid", "image_movie"), "offered by image_grid and image_movie"),
    "Cell Browser": (("cell_images",), "cell_images takes what it offers as arguments"),
    "Playground": (("try_segmentation", "list_settings"), "try_segmentation takes its settings, and list_settings lists them"),
    "Sample Map": (("save_groups",), "save_groups gives the groups and the sample variables"),
    "Ratios": (("save_ratios",), "save_ratios makes, changes and removes them"),
    "Pipeline Info": (("run_record",), "shows what a run was given and sets nothing; run_record reads it"),
    "QC Triage": (("qc_triage", "save_triage"), "qc_triage lists its findings and save_triage decides them"),
    "Multivariate": (("draw_multivariate",), "draw_multivariate draws it, with its settings"),
    "Spatial": (("draw_spatial",), "draw_spatial draws it, with its settings"),
    "Tracking": (("draw_tracks", "list_tracks", "track_images"),
                 "draw_tracks and list_tracks take its settings; track_images takes its viewer's as arguments"),
    "smFISH": (("smfish_image", "save_spot_counts"),
               "smfish_image takes what it offers as arguments, and save_spot_counts applies a global threshold"),
    "Review CSV": (("read_cells",), "a table to read: read_cells gives its rows"),
    "Saved Cells": (("cell_lists", "save_cell_list"), "cell_lists and save_cell_list work on it"),
    "Saved Plots": (("save_plot", "remove_saved_plot"), "save_plot and remove_saved_plot work on it"),
    "Batch Export": (("batch_export",), "offered by batch_export"),
}

#: An input a plot's page or the shell around it builds itself, and why it is no setting an agent lacks:
#: ``{module: {(function, class): why}}``. "adopted" means that a spec holds it, "owed to" that a row has it to offer.
WITHOUT_A_SPEC = {
    "review.core.centre_view": {("_build_plotting", "unlabelled"): "Group by, offered as group_by"},
    "review.core.fold_change_pairing_view": {("_fill_row", "QComboBox"): "a control for each sample, offered as fc_control_of"},
    "review.core.fold_change_variable_pairing_view": {
        ("build_variable_pairing_row", "QComboBox"): "fills in the controls of every sample at once; fc_control_of gives them",
        ("_fill_within", "QCheckBox"): "the same"},
    "review.core.inspector_pages": {("_picker_for", "MultiSelect"): "adopted: a page's timepoints"},
    "review.core.observation_band": {("build_observation_controls", "unlabelled"): "a nanowell's Metric, for a plot that counts nanowells: draw_nanowells takes it"},
    "review.core.population_band": {("build_population_controls", "unlabelled"):
                                    "which size class counts, offered as population among the quality filters"},
    "review.core.z_bar_view": {("add_phone_show", "unlabelled"): "which plane an image page shows"},
    "review.core.plotting_band": {("build", "Stepper"): "adopted: plotting_on_cutoff"},
    "review.core.saved_selections": {("build_plot_groups_drawer", "QLineEdit"): "a group's name, which save_groups gives"},
    "review.core.split_view": {("install_split_view", "QComboBox"): "which page is shown beside another"},
    "review.core.status_view": {("build_bottom", "QTextEdit"): "the log"},
    "review.features.barplot.ratio_baseline_view": {("bindingSetOptions", "QCheckBox"): "adopted: bar_rel_within"},
    "review.features.barplot.tab_view": {("build_bar_plots_tab", "QComboBox"): "never shown: kept for older readers",
                                         ("build_bar_plots_tab", "StyledSlider"): "adopted: smooth"},
    "review.features.distribution.tab_view": {("build_distribution_tab", "QComboBox"): "never shown: kept for older readers"},
    "review.features.export._order_lists_view": {("setPairs", "QLineEdit"): "adopted: gate_names"},
    "review.features.export.properties_view": {
        ("_build_limits_section", "_LogBaseCombo"): "adopted: x_log_base and y_log_base",
        ("_build_profile_section", "_ProfileCombo"): "a saved set of the settings above it, each of which is offered",
        ("_stepper", "Stepper"): "adopted: a number of the Appearance panel"},
    "review.features.heatmap.tab_view": {("build_heatmap_tab", "LutSelector"): "adopted: cmap",
                                         ("build_heatmap_tab", "QComboBox"): "never shown: kept for older readers"},
    "review.features.lineplot.tab_view": {("build_line_graphs_tab", "QComboBox"): "never shown: kept for older readers"},
    "review.features.scatter.cell_viewer_view": {("_build_ui", name): "the window that shows one clicked cell"
                                                 for name in ("QComboBox", "QLineEdit", "RangeSlider")},
    "review.features.scatter.cells_tab_view": {("build_scatter_cells_tab", "QComboBox"): "never shown: kept for older readers"},
}
_PLOT_PAGES = ("review.core.", *(f"review.features.{name}." for name in
                                 ("barplot", "lineplot", "distribution", "scatter", "heatmap", "response", "export")))


_NANOWELLS, _BATCH, _TRACKING = "review.features.nanowell.", "review.features.batch_export.", "review.features.tracking."
_IMAGE_TABLE = "review.features.image_browser.image_table."


def _offered_or_said() -> set[str]:
    """Every id a page of ``draw_plot`` or the Analyze form takes its settings from; what is not offered of them has its
    reason there."""
    from importlib import import_module

    from analyze import agent_form, form_controls
    from review.core import fold_change_specs, statistics_specs
    from review.features.agent import _quality_page
    from review.features.agent import _settings_pages as pages
    from review.features.barplot import ratio_baseline_view
    from review.features.export import _pref_controls, controls
    from review.features.heatmap.labels_view import label_specs
    from review.features.image_browser.playground import _agent_page as playground
    from review.features.qc import controls as qc_controls
    from review.features.stats import controls as stats_controls

    specs = [*controls.SPECS, *_pref_controls.SPECS, *statistics_specs.specs(), *ratio_baseline_view.specs().values(),
             *label_specs("row", 1), *label_specs("col", 1), *stats_controls.SPECS, *qc_controls.specs(), *_quality_page._specs(),
             *playground._specs(),
             # A channel's row: its role is a setting, and its name says which channels a run measures (``channels``).
             *agent_form._specs(), *form_controls.channel_specs(0)]
    for kind in pages.KINDS_WITH_SETTINGS:
        specs += pages._band_specs(kind)
        if kind in pages._OWN:
            specs += import_module(pages._OWN[kind][0]).SPECS
        if kind in pages.SCOPES:
            specs += fold_change_specs.specs_for(pages.SCOPES[kind]).values()
    return {spec.id for spec in specs if spec.valued}


def _offered_on_nanowells() -> set[str]:
    """Every id a nanowell request takes as a setting or by a field, and those it says a reason for withholding."""
    from review.features.nanowell import _agent_page as asked
    from review.features.nanowell import controls, display_range_view
    from review.features.nanowell._layers_controls import colour_spec, layer_spec

    specs = [*controls.SPECS, *(layer_spec(*layer) for layer in asked.tab_layers()), colour_spec(), display_range_view.DISPLAY_RANGE]
    return {s.id for s in specs if s.valued and any(not asked.absent_from(view, s) for view in asked.KINDS.values())} | {
        *asked.WITHHELD, asked.EXCLUDED.id}


def _offered_on(page: str) -> set[str]:
    """Every id in the table the page builds its form from, all of which its request takes. *page* is "multivariate" or "spatial"."""
    from importlib import import_module

    return {spec.id for spec in import_module(f"review.features.{page}.controls").SPECS if spec.valued}


def _offered_on_image_grids() -> set[str]:
    """Every id ``image_grid`` and ``image_movie`` take as a setting, and those it says a reason for withholding."""
    from review.features.image_browser.image_table import _output_controls, controls

    return {spec.id for spec in (*controls.SPECS, *_output_controls.output_specs(True)) if spec.valued}


def _offered_in_a_batch() -> set[str]:
    """Every id in the tables Batch Export builds its forms from. ``batch_export`` reads its settings off the built page, and
    that each control on it is offered, set by a field or withheld is held there (``test_agent_batch_export_app``)."""
    from review.features.batch_export import controls as c

    specs = [*c.SPECS, *c.FOLD_CHANGE_SPECS, c.TIMEPOINTS_SPEC, *c.RESPONSE_SPECS, *c.NANOWELL_SPECS, c.threshold_spec("n"),
             c.SCATTER_SPLIT_SPEC, *c.SCATTER_CELLS_DISPLAY_SPECS, *c.SCATTER_AGG_DISPLAY_SPECS, *c.BAR_SPECS,
             *c.axes_row_specs("mean", label="Mean", ticked=True, scale_labels=("Linear", "Log"), limit_width=60)]
    return {spec.id for spec in specs if spec.valued}


def _offered_on_tracking() -> set[str]:
    """Every id a tracking request takes as a setting or by a field, and those it says a reason for withholding."""
    if not find_spec("review.features.tracking"):
        return set()
    from types import SimpleNamespace

    from review.features.tracking import _agent_page as asked
    from review.features.tracking import controls

    return {s.id for s in controls.SPECS if s.valued and any(s.visible(SimpleNamespace(view=v)) for v in asked.KINDS.values())
            } - {"editor"} | {*asked.WITHHELD}


def _covered(modules: dict[str, set[str]]) -> dict[str, set[str]]:
    """The modules that no roster names: those the six plots, the nanowell pictures, the image grids and a run take their settings from."""
    listed = {m for row in OWED.values() for m in row} | set(NO_REQUEST)
    return {m: ids for m, ids in modules.items() if m not in listed}


def _undecided(modules: dict[str, set[str]]) -> list[str]:
    """Each control that is neither offered, nor exempt, nor owed."""
    said: dict[str, set[str]] = {m: set(ids.split()) for m, (_why, ids, _requests) in NO_REQUEST.items()}
    for row in OWED.values():
        for module, ids in row.items():
            said.setdefault(module, set()).update(ids.split())
    offered = _offered_or_said()
    of_a_page = {_NANOWELLS: _offered_on_nanowells(), _BATCH: _offered_in_a_batch(), _TRACKING: _offered_on_tracking(),
                 _IMAGE_TABLE: _offered_on_image_grids(), "review.features.multivariate.": _offered_on("multivariate"),
                 "review.features.spatial.": _offered_on("spatial")}

    def by_its_page(module: str) -> set[str] | None:
        return next((ids for prefix, ids in of_a_page.items() if module.startswith(prefix)), None)

    out = [f"{m}: {i}" for m, ids in modules.items() if m in said for i in ids - said[m]
           if i not in (by_its_page(m) or ())]
    for module, ids in _covered(modules).items():
        if module != "review.features.agent._settings_extra":      # an agent's own, offered by being there
            page = by_its_page(module)
            by = offered if page is None else page
            out += [f"{module}: {i}" for i in ids if not any(fnmatchcase(o, i) for o in by)]
    return sorted(out)


def test_every_control_that_holds_a_value_is_offered_exempt_or_owed():
    modules = scan.every_valued_spec()
    assert sum(map(len, modules.values())) > 400, "the scan is not reading what it should"
    assert _undecided(modules) == [], (
        "new controls: add each to the page's SPECS, or to tests/_agent_settings_roster.py under the row that owes it or "
        "with the reason no request needs it")
    listed = [(m, i) for row in (*OWED.values(), {m: ids for m, (_why, ids, _requests) in NO_REQUEST.items()})
              for m, ids in row.items() for i in ids.split()]
    assert [f"{m}: {i}" for m, i in listed if i not in modules.get(m, ())] == [], "listed and gone from the app"


def test_the_requests_a_roster_names_are_requests_and_are_those_its_sentences_name():
    no_request = {module: (requests, why) for module, (why, _ids, requests) in NO_REQUEST.items()}
    assert scan.misnamed_requests(PAGES, METHODS) == []
    assert scan.misnamed_requests(no_request, METHODS) == []


def _listed_commands() -> dict[str, dict]:
    """``COMMANDS`` and ``OWED_COMMANDS`` as one ``{module: {id: ...}}``."""
    listed: dict[str, dict] = {}
    for table in (COMMANDS, *OWED_COMMANDS.values()):
        for module, entries in table.items():
            listed.setdefault(module, {}).update(entries)
    return listed


def test_every_command_button_is_done_by_a_request_or_says_why_none_does():
    found = scan.every_command_spec()
    assert sum(map(len, found.values())) > 150, "the scan is not reading what it should"
    unlisted, gone = scan.command_faults(found, _listed_commands())
    assert unlisted == [], (
        "new command buttons: list each in tests/_agent_settings_roster.py::COMMANDS with the requests that do what it "
        "does or why none should, or under OWED_COMMANDS with what an agent lacks")
    assert gone == [], "listed and gone from the app"


def test_each_command_entry_says_why_in_words_its_requests_back():
    said = {f"{module}: {i}": entry for module, entries in COMMANDS.items() for i, entry in entries.items()}
    assert scan.misnamed_requests(said, METHODS) == []
    owed = [(module, i, why) for row in OWED_COMMANDS.values() for module, entries in row.items() for i, why in entries.items()]
    assert [f"{m}: {i}" for m, i, why in owed if not why.strip()] == [], "owed, and does not say what is missing"
    assert scan.unknown_requests({f"{m}: {i}": why for m, i, why in owed}, METHODS) == []
    assert [f"{m}: {i}" for m, i, _why in owed if i in COMMANDS.get(m, {})] == [], "both listed and owed"


def test_a_new_control_is_noticed_on_a_covered_page_an_owed_one_and_a_page_nobody_listed():
    made = ast.parse('def _pick(new_id, label):\n    return ControlSpec(id=new_id, kind=k.CHOICE, label=label)\n'
                     'A = (ControlSpec(id="brand_new", kind=k.SWITCH), _pick("by_a_helper", "x"), '
                     'ControlSpec(id=f"of_{n}", kind=k.TEXT), ControlSpec(id="a_button", kind=k.ACTION))')
    ids = {i for i, valued in scan.specs_made(made).items() if valued}
    assert ids == {"brand_new", "by_a_helper", "of_*"}
    helper = ast.parse('def row_text(spec_id, label):\n    return ControlSpec(id=spec_id, kind=k.TEXT, label=label)')
    taken = ast.parse('from ui.rows import row_text as text\nA = text("by_an_imported_helper", "x")')
    assert scan.specs_made(taken, {"ui.rows": helper}) == {"by_an_imported_helper": True} and scan.specs_made(taken) == {}
    for module in ("analyze.advanced_controls", "review.features.distribution.controls", "review.features.nanowell.controls",
                   "review.features.batch_export.controls", "review.features.tracking.controls", "review.features.new.controls"):
        assert _undecided({module: ids}) == sorted(f"{module}: {i}" for i in ids)


def test_what_a_page_withholds_or_sets_by_a_field_is_a_control_it_has():
    from review.features.agent import _settings_pages as pages

    has = _offered_or_said()
    named = {*pages.WITHHELD, *(name for said in pages.FIELDS.values() for name in said)}
    assert named - has == set()


def test_what_the_nanowell_requests_withhold_or_set_by_a_field_is_a_control_of_the_page():
    from review.features.nanowell import _agent_page as asked
    from review.features.nanowell import controls

    has = {s.id for s in controls.SPECS} | {"display_range_value"}
    assert {*asked.WITHHELD, *(name for said in asked.FIELDS.values() for name in said)} - has == set()
    assert {s.place.section for s in controls.SPECS} >= set().union(*asked.SECTIONS.values()) - {"Layers", "Wells", "Color & split"}


def test_what_the_tracking_requests_withhold_or_set_by_a_field_is_a_control_of_the_page():
    if not find_spec("review.features.tracking"):
        pytest.skip("the Tracking feature is not in this tree")
    from review.features.tracking import _agent_page as asked
    from review.features.tracking import controls

    assert {*asked.WITHHELD, *asked.FIELDS} - {s.id for s in controls.SPECS} == {"axis_target"}, "that one is the Appearance panel's"


def test_every_page_of_the_app_has_an_answer():
    from review.features.agent._settings_pages import KINDS_WITH_SETTINGS
    from review.features.registry import build_feature_registry

    registry = build_feature_registry()
    pages = {d.name for d in registry._ordered if d.group or d.parent}
    assert pages == set(PAGES), "a page is new or gone: say in PAGES which row gives an agent its settings, or why none"
    assert set(registry.sub_leaves("Plotting")) == {p for p, said in PAGES.items() if "draw_plot" in said[0]} == set(KINDS_WITH_SETTINGS)


def _inputs() -> dict[str, set[tuple[str, str]]]:
    classes = scan.input_classes()
    assert {"QComboBox", "LabeledComboBox", "StyledSlider", "unlabelled"} <= classes, "the scan lost the inputs it knew"
    found = {}
    for path in python_sources():
        name = scan.module_name(path)
        if name.startswith(_PLOT_PAGES) and (built := scan.inputs_built(parse_source(path), classes)):
            found[name] = built
    return found


def test_an_input_a_plot_page_builds_without_a_spec_is_known():
    found = {(m, *site) for m, sites in _inputs().items() for site in sites}
    listed = {(m, *site) for m, sites in WITHOUT_A_SPEC.items() for site in sites}
    assert found - listed == set(), "an input without a spec: make it a ControlSpec, or say here what holds its value"
    assert listed - found == set(), "listed and gone from the app"


@pytest.mark.parametrize("source", [
    "def page():\n    box = QtWidgets.QComboBox()",
    "from widgets.labeled_combo import unlabelled as _Q\ndef page():\n    _Q('Group by')",
    "class Mine:\n    def page(self):\n        _S = Stepper\n        self.w = _S()",
    "def page():\n    button.setCheckable(True)",
])
def test_the_scan_sees_an_input_however_it_is_named(source):
    assert [where for where, _name in scan.inputs_built(ast.parse(source), scan.input_classes())] == ["page"]
    assert scan.inputs_built(ast.parse("def page():\n    QPushButton('Go')\n    b.setCheckable(False)"), scan.input_classes()) == set()


def test_every_plot_has_a_file_that_tries_each_of_its_settings():
    """One a plot, so that the slow lane can deal them out: a plot added to the cases without its file would be tried by none."""
    from pathlib import Path

    from tests._agent_settings_cases import REQUESTS

    kinds = [node.value.value for path in Path(__file__).parent.glob("test_agent_settings_of_*_app.py")
             for node in parse_source(path).body if isinstance(node, ast.Assign) and node.targets[0].id == "KIND"]
    assert sorted(kinds) == sorted(REQUESTS) == sorted(page for page, how in PAGES.items() if "draw_plot" in how[0])
