"""Every input the app builds by hand, with no control spec, and what an agent has of the setting it holds, for
``tests/test_agent_settings_cover_the_app.py``.

An entry is ``{module: {(function, class): Answer}}``, one for each function of a module that builds an input of that
class. :func:`answer` composes the sentence from the parts that can be checked: ``adopted`` (the ids of the control specs
that hold the value), ``offered`` (the request fields or setting ids that take it, by the requests ``by``), ``owed`` (what
an agent lacks: ``AC1``, as in ``_agent_settings_roster``) and ``why`` (anything else, and the whole answer where the input is
no setting an agent needs). :func:`unbacked` checks the parts against the protocol and the specs of the tree.
"""

from __future__ import annotations

import ast
import dataclasses
from functools import lru_cache
from typing import NamedTuple, get_args, get_type_hints

from tests import _agent_settings_scan as scan
from tests._repo_scan import parse_source, python_sources
from tests._spec_pages import _drop_the_entries_of_a_feature_that_is_not_in_the_build as _drop_absent

#: ``{widget's module: (spec modules, why)}``: the specs that hold what a widget shows, where their module is neither in
#: the widget's package nor one it imports.
ADOPTED_ELSEWHERE: dict[str, tuple[tuple[str, ...], str]] = {
    "review.core.inspector_pages": (
        ("review.features.response.controls", "review.features.scatter.controls"),
        "one picker serves every page's list of ticks, and each page's specs are its own feature's, which core never imports; "
        "these two hold every id it adopts (Bar Plots and Batch Export make some of the same ids again)"),
    "allwell": (("ui.shell_controls",), "the title bar is built here and bound by the Review shell view, which imports the specs"),
}


@lru_cache(maxsize=None)
def imports_of(module: str) -> frozenset[str]:
    """Every module *module* imports, wherever in it, with each ``from m import n`` also read as ``m.n``."""
    path = next((p for p in python_sources() if scan.module_name(p) == module), None)
    found: set[str] = set()
    for node in ast.walk(parse_source(path)) if path else ():
        if isinstance(node, ast.Import):
            found |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            up = module.split(".")[:-node.level] if node.level else []
            base = ".".join([*up, node.module] if node.module else up)
            found |= {base} | {f"{base}.{a.name}" for a in node.names}
    return frozenset(found)


def near(module: str, spec_module: str) -> bool:
    """Whether *spec_module* is in the package of *module* or one that it imports."""
    return spec_module.rpartition(".")[0] == module.rpartition(".")[0] or spec_module in imports_of(module)


class Answer(NamedTuple):
    why: str
    requests: tuple[str, ...]
    adopted: tuple[str, ...]
    offered: tuple[str, ...]
    owed: str


def answer(why: str = "", *, adopted: tuple[str, ...] = (), offered: tuple[str, ...] = (), by: tuple[str, ...] = (),
           owed: str = "") -> Answer:
    taken = f"offered as {', '.join(offered)}" + (f" by {' and '.join(by)}" if by else "")
    parts = (f"adopted: {', '.join(adopted)}" if adopted else "", taken if offered else "",
             f"owed to AC1: {owed}" if owed else "", why)
    return Answer("; ".join(filter(None, parts)), by, adopted, offered, owed)


def fields_of(cls) -> set[str]:
    """The fields of the dataclass *cls* and of every dataclass its fields hold, however deeply."""
    found: set[str] = set()
    todo, seen = [cls], set()
    while todo:
        kind = todo.pop()
        if kind in seen:
            continue
        seen.add(kind)
        todo += get_args(kind)
        if dataclasses.is_dataclass(kind):
            found |= {f.name for f in dataclasses.fields(kind)}
            todo += get_type_hints(kind).values()
    return found


#: ``{request: (reader modules, spec modules besides, why)}``: for each request whose ``settings`` is a dict of setting ids,
#: the agent code that applies them. The spec modules a reader imports or names in a string, and a reader that makes specs
#: itself, are the pages whose ids the request takes (:func:`settings_read`); ``besides`` lists a page a reader reaches only
#: by a name it puts together, which :func:`stale_settings_rows` still holds to the reader's package. ``list_settings``
#: takes every page's, being the request that lists them.
SETTINGS_READ: dict[str, tuple[tuple[str, ...], tuple[str, ...], str]] = {
    "draw_plot": (("review.features.agent._settings_pages",), (), "page_for puts a plot's page together from those modules"),
    **dict.fromkeys(("compare_groups", "explain_value"), (
        ("review.features.agent._stats_page",), (), "both choose their test and value through the Statistics page")),
    "draw_multivariate": (("review.features.agent.draw_multivariate",), (), "it builds the Multivariate form from its table"),
    "draw_spatial": (("review.features.agent.draw_spatial",), (), "it builds the Spatial form from its table"),
    **dict.fromkeys(("draw_tracks", "list_tracks"), (
        ("review.features.tracking._agent_page",), (), "the Tracking page's agent half applies them")),
    **dict.fromkeys(("draw_nanowells", "test_nanowells", "nanowell_view", "save_nanowell_settings"), (
        ("review.features.nanowell._agent_page",), (), "the Nanowells page's agent half applies them")),
    "image_grid": (("review.features.agent._image_page",), ("review.features.image_browser.image_table.controls",),
                   "the image page names its modules from the Image Table's package, which it holds as a constant"),
    "image_movie": (("review.features.agent._image_page",),
                    ("review.features.image_browser.image_table.controls",
                     "review.features.image_browser.image_table._output_controls"),
                    "as image_grid, and the output row, which the image page reads for a movie alone"),
    "batch_export": (("review.features.agent._batch_page",), ("review.features.batch_export.controls",),
                     "it builds Batch Export's own panel, by the names of that package, and reads the settings off it"),
    "try_segmentation": (("review.features.image_browser.playground._agent_page",), (),
                         "the Playground's agent half applies them"),
    "list_settings": ((), (), "it lists the settings of whichever page it names, with those given in force"),
}
#: The reader of what a ``CellRules`` takes by name: its ``quality`` mapping, the quality filters.
CELL_RULES_READ = "review.features.agent._quality_page"


def _source_of(module: str):
    return next((p for p in python_sources() if scan.module_name(p) == module), None)


@lru_cache(maxsize=None)
def names_in(module: str) -> frozenset[str]:
    """What *module* imports, and every string it holds: the modules it can reach."""
    path = _source_of(module)
    held = {n.value for n in ast.walk(parse_source(path)) if isinstance(n, ast.Constant) and isinstance(n.value, str)} if path else set()
    return imports_of(module) | frozenset(held)


def _read_by(readers: tuple[str, ...], specs: dict[str, set[str]]) -> set[str]:
    return {m for m in specs if any(m == r or m in names_in(r) for r in readers)}


def holders(cls) -> dict[str, set]:
    """``{field name: the types it is given}`` over *cls* and every dataclass its fields hold, however deeply."""
    found: dict[str, set] = {}
    todo, seen = [cls], set()
    while todo:
        kind = todo.pop()
        if kind in seen or not dataclasses.is_dataclass(kind):
            continue
        seen.add(kind)
        for name, hint in get_type_hints(kind).items():
            kinds = {hint, *get_args(hint)}
            found.setdefault(name, set()).update(kinds)
            todo += [k for k in kinds if dataclasses.is_dataclass(k)]
    return found


def settings_read(name: str, cls, specs: dict[str, set[str]]) -> set[str]:
    """The spec modules of *specs* whose ids the request *name* (dataclass *cls*) takes by name: through a dict
    ``settings``, the pages :data:`SETTINGS_READ` says; through ``cells`` as a ``CellRules``, the quality filters; through
    ``other`` (``RunSettings.other``), the Analyze form's. A ``settings`` of a dataclass of its own takes none."""
    from agent.protocol import CellRules

    held, out = holders(cls), set()
    if dict in held.get("settings", ()):
        if name == "list_settings":
            return set().union(*(settings_read(r, cls, specs) for r in SETTINGS_READ if r != name), _read_by((CELL_RULES_READ,), specs))
        readers, besides, _why = SETTINGS_READ.get(name, ((), (), ""))
        out |= _read_by(readers, specs) | {m for m in besides if m in specs}
    if CellRules in held.get("cells", ()):
        out |= _read_by((CELL_RULES_READ,), specs)
    if dict in held.get("other", ()):
        out |= {m for m in specs if m.startswith("analyze.")}
    return out


def names_package(names, package: str) -> bool:
    """Whether one of *names* is *package* or a module in it. A string that only mentions it names nothing."""
    return any(name == package or name.startswith(package + ".") for name in names)


def stale_settings_rows(methods: dict[str, type], specs: dict[str, set[str]]) -> list[str]:
    """What is wrong between :data:`SETTINGS_READ` and the protocol and tree: a request with a dict ``settings`` it has no
    row for, a row for one without, a reader that is gone, a reader that reads no page, and a page besides that its reader
    does not name by its package."""
    wanted = {n for n, c in methods.items() if dict in holders(c).get("settings", ())}
    out = [f"{n}: takes settings, and SETTINGS_READ has no row for it" for n in sorted(wanted - set(SETTINGS_READ))]
    out += [f"{n}: has a row in SETTINGS_READ and takes no dict of settings" for n in sorted(set(SETTINGS_READ) - wanted)]
    for name, (readers, besides, _why) in SETTINGS_READ.items():
        # A reader of a feature this build left out goes with its package, which is no fault of the row.
        out += [f"{name}: its reader {r} is gone" for r in readers if _source_of(r) is None
                and any(scan.module_name(p).startswith(r.rpartition(".")[0] + ".") for p in python_sources())]
        if readers and not _read_by(readers, specs) and not besides:
            out.append(f"{name}: its readers name no spec module")
        for m in besides:
            package = m.rpartition(".")[0]
            if m not in specs:
                out.append(f"{name}: {m} makes no spec")
            elif not any(names_package(names_in(r), package) for r in readers):
                out.append(f"{name}: no reader names {m} or its package")
    return out


def unbacked(entries: dict[str, Answer], methods: dict[str, type], specs: dict[str, set[str]]) -> list[str]:
    """What the parts of *entries* (``{"module site": answer}``) claim that the tree does not bear out. An adopted id has to
    be a spec of *specs* from a module near the widget's, or one ``ADOPTED_ELSEWHERE`` names for it. An offered name has to
    be a field of a request named (*methods* maps a name to its dataclass) or a setting that one of them takes."""
    out = []
    for name, said in entries.items():
        module = name.split(" ")[0]
        elsewhere = ADOPTED_ELSEWHERE.get(module, ((), ""))[0]
        for i in said.adopted:
            owners = [m for m, ids in specs.items() if i in ids]
            if not owners:
                out.append(f"{name}: {i!r} is no control spec's id")
            elif not any(near(module, m) or m in elsewhere for m in owners):
                out.append(f"{name}: {i!r} is a spec of {', '.join(sorted(owners))}, which is not this widget's")
        if said.offered and not said.requests:
            out.append(f"{name}: offers a name by no request")
        taken = set().union(*(fields_of(methods[r]) | {i for m in settings_read(r, methods[r], specs) for i in specs[m]}
                               for r in said.requests if r in methods))
        out += [f"{name}: {o!r} is no field or setting of those requests" for o in said.offered
                if said.requests and o not in taken]
    return out


def unused_exceptions(entries: dict[str, Answer], specs: dict[str, set[str]]) -> list[str]:
    """The spec modules of ``ADOPTED_ELSEWHERE`` that no adopted id of its widget needs: without the module, every id the
    widget adopts still has a spec it may take, near it or by the rest of the exception."""
    out = []
    for module, (listed, _why) in ADOPTED_ELSEWHERE.items():
        adopted = {i for name, said in entries.items() if name.split(" ")[0] == module for i in said.adopted}

        def backed(i: str, rest: set[str]) -> bool:
            return any(i in ids and (near(module, m) or m in rest) for m, ids in specs.items())

        out += [f"{module}: {m}" for m in listed if all(backed(i, set(listed) - {m}) for i in adopted)]
    return out


#: An input built by hand, with no spec: ``{module: {(function, class): answer}}``.
WITHOUT_A_SPEC: dict[str, dict[tuple[str, str], Answer]] = {
    # ── the plot pages and the shell around them ──
    "review.core.centre_view": {
        ("_build_plotting", "unlabelled"): answer("Group by", offered=("group_by",), by=("draw_plot",)),
    },
    "review.core.fold_change_pairing_view": {
        ("_fill_row", "QComboBox"): answer("a control for each sample", offered=("fc_control_of:*",), by=("draw_plot",)),
    },
    "review.core.fold_change_variable_pairing_view": {
        ("build_variable_pairing_row", "QComboBox"): answer("fills in the controls of every sample at once", offered=("fc_control_of:*",), by=("draw_plot",)),
        ("_fill_within", "QCheckBox"): answer("narrows that filling in to one variable", offered=("fc_control_of:*",), by=("draw_plot",)),
    },
    "review.core.inspector_pages": {
        ("_picker_for", "MultiSelect"):
            answer("the picker behind every page's list of ticks", adopted=("timepoints", "agg_timepoints", "series"),
                   offered=("timepoints_h", "fovs", "where", "values", "gates_to_count", "gates_to_be_on", "fields"),
                   by=("image_grid", "cell_images", "draw_nanowells", "save_cell_rules")),
    },
    "review.core.observation_band": {
        ("build_observation_controls", "unlabelled"):
            answer("a nanowell's Metric, for a plot that counts nanowells", offered=("metric",), by=("draw_nanowells",)),
    },
    "review.core.population_band": {
        ("build_population_controls", "unlabelled"): answer("which size class counts, one of the quality filters", offered=("population",), by=("draw_plot",)),
    },
    "review.core.z_bar_view": {
        ("add_phone_show", "unlabelled"):
            answer("which plane an image page shows, on a phone", adopted=("z_bar_show",), offered=("plane", "projection"), by=("field_image",)),
    },
    "review.core.plotting_band": {
        ("build", "Stepper"): answer(adopted=("plotting_on_cutoff",)),
    },
    "review.core.saved_selections": {
        ("build_plot_groups_drawer", "QLineEdit"): answer("a group's name", offered=("name",), by=("save_groups",)),
    },
    "review.core.split_view": {
        ("install_split_view", "QComboBox"): answer("which page is shown beside another, a view"),
    },
    "review.core.status_view": {
        ("build_bottom", "QTextEdit"): answer("the log, read only"),
    },
    "review.features.barplot.ratio_baseline_view": {
        ("bindingSetOptions", "QCheckBox"): answer(adopted=("bar_rel_within",)),
    },
    "review.features.barplot.tab_view": {
        ("build_bar_plots_tab", "QComboBox"): answer("never shown: kept for older readers"),
        ("build_bar_plots_tab", "StyledSlider"): answer(adopted=("smooth",)),
    },
    "review.features.distribution.tab_view": {
        ("build_distribution_tab", "QComboBox"): answer("never shown: kept for older readers"),
    },
    "review.features.export._order_lists_view": {
        ("setPairs", "QLineEdit"): answer(adopted=("gate_names",)),
    },
    "review.features.export.properties_view": {
        ("_build_limits_section", "_LogBaseCombo"): answer(adopted=("x_log_base", "y_log_base")),
        ("_build_profile_section", "_ProfileCombo"): answer("a saved set of the settings above it, each of which is offered"),
        ("_stepper", "Stepper"):
            answer("a number of the Appearance panel, one for each of these",
                   adopted=("axis_label_size", "tick_label_size", "title_size", "x_tick_angle", "group_label_size", "tick_length", "legend_font_size",
                    "time_interval", "time_shift", "line_width", "marker_size", "marker_edge_width", "grid_alpha", "bar_width", "bar_spacing",
                    "swarm_spacing")),
    },
    "review.features.heatmap.tab_view": {
        ("build_heatmap_tab", "LutSelector"): answer(adopted=("cmap",)),
        ("build_heatmap_tab", "QComboBox"): answer("never shown: kept for older readers"),
    },
    "review.features.lineplot.tab_view": {
        ("build_line_graphs_tab", "QComboBox"): answer("never shown: kept for older readers"),
    },
    "review.features.scatter.cell_viewer_view": {
        ("_build_ui", "QComboBox"): answer("in the window that shows one clicked cell; cell_images pictures a named cell", by=("cell_images",)),
        ("_build_ui", "QLineEdit"): answer("in the window that shows one clicked cell; cell_images pictures a named cell", by=("cell_images",)),
        ("_build_ui", "RangeSlider"): answer("in the window that shows one clicked cell; cell_images pictures a named cell", by=("cell_images",)),
    },
    "review.features.scatter.cells_tab_view": {
        ("build_scatter_cells_tab", "QComboBox"): answer("never shown: kept for older readers"),
    },
    # ── the Image Browser ──
    "review.features.image_browser.cell_browser.criteria_view": {
        ("build_cell_browser_sidebar", "_SourceCombo"):
            answer("which cells: the criteria are where, and a saved set is saved_list", offered=("where", "saved_list"), by=("cell_images",),
                   owed="no request shows the cells inside a drawn scatter gate that the dataset does not count with; a gate it counts with can go in where"),
        ("_add_row", "QComboBox"): answer("a criterion's property", offered=("where",), by=("cell_images", "read_cells")),
        ("_add_row", "QLineEdit"): answer("a criterion's bounds", offered=("where",), by=("cell_images", "read_cells")),
    },
    "review.features.image_browser.cell_browser.sort_view": {
        ("add_sort_row", "QComboBox"): answer("a sort key: cell_images takes a list of them, read_cells one of the table's columns",
                                              offered=("sort_by",), by=("cell_images", "read_cells")),
        ("add_sort_row", "SegmentedControl"): answer("ascending or descending: cell_images and read_cells take it per key",
                                                     offered=("sort_by", "highest_first"), by=("cell_images", "read_cells")),
    },
    "review.features.image_browser.cell_browser.tab_view": {
        ("cell_browser_refresh", "QCheckBox"): answer("which channels the gallery shows", offered=("channels",), by=("cell_images",)),
        ("_build_lut_page", "ColorButton"): answer(adopted=("cb_tint_*",)),
    },
    "review.features.image_browser.image_table._lut_slider": {
        ("build_lut_slider", "RangeSlider"): answer(offered=("window_low", "window_high"), by=("image_grid",)),
    },
    "review.features.image_browser.image_table.builder_view": {
        ("build_shelf", "Stepper"): answer("Wrap cols", offered=("columns_per_band",), by=("image_grid",)),
        ("build_shelf", "setCheckable"): answer("Plate A-H x 1-12", offered=("plate",), by=("image_grid",)),
        ("_build_fixed", "QComboBox"):
            answer("the one value of a root on neither axis", offered=("wells", "timepoints_h", "fovs", "channels", "plane"), by=("image_grid",)),
        ("_lut_row", "QComboBox"): answer("a channel's color map", offered=("colors",), by=("image_grid",)),
        ("_lut_row", "QCheckBox"): answer("per cell", offered=("window_per_cell",), by=("image_grid",)),
        ("_centre_checkbox", "QCheckBox"): answer(offered=("centre_on_no_change",), by=("image_grid",)),
        ("_edit_field", "QLineEdit"): answer("a channel's window", offered=("window_low", "window_high"), by=("image_grid",)),
        ("combo", "QComboBox"):
            answer("what a channel is drawn as and its color map", offered=("show", "colors"), by=("image_grid",),
                   owed="no request says from which timepoint or rule one channel's nanowell fold change is taken, the page's Fold change relative to"),
        ("check", "QCheckBox"):
            answer("a channel's color cells, boundary outline and log scale", offered=("color_each_cell", "outlines", "log"), by=("image_grid",)),
    },
    "review.features.image_browser.image_table.tab_view": {
        ("build_image_table_tab", "Stepper"):
            answer("the ON threshold of the channel beside it", offered=("on_cutoffs", "spot_cutoffs", "spot_cutoffs_3d"), by=("save_cell_rules",)),
        ("build_image_table_tab", "QComboBox"):
            answer("the channel the ON threshold beside it is of", offered=("on_cutoffs", "spot_cutoffs", "spot_cutoffs_3d"), by=("save_cell_rules",)),
    },
    "review.features.image_browser.playground._lut_slider": {
        ("build_lut_slider", "RangeSlider"): answer(offered=("lut_min", "lut_max"), by=("try_segmentation",)),
    },
    "review.features.image_browser.playground.nanowell_view": {
        ("build_nanowell_section", "QLineEdit"):
            answer("the pixel size of a frame to search",
                   owed="no request finds the nanowell array in a well archive or a frame and says the run settings it implies, as the Playground's array "
                   "section does"),
    },
    "review.features.image_browser.playground.tab_view": {
        ("_dock_combo", "QComboBox"): answer("a factory that no page calls, only a test"),
        ("_fit_dock_combo", "elide_text"): answer("shortens the label of a combo already built, and builds no input"),
        ("build_playground_tab", "LutSelector"): answer("the colormap", offered=("colormap",), by=("try_segmentation",)),
    },
    "review.features.image_browser.review_image._side_views_page": {
        ("build", "unlabelled"):
            answer("Side views show", by=("batch_export",),
                   owed="no request draws the Segmentation page's side views cut through the crosshair; batch_export draws the maximum over the field"),
    },
    # ── the Home page ──
    "review.features.home.cell_gating.controller": {
        ("_build_threshold_grid", "QLineEdit"):
            answer("a channel's floor or its ON cutoff", offered=("inclusion_floors", "on_cutoffs"), by=("save_cell_rules",)),
        ("_add_count_cutoff_cell", "QLineEdit"): answer("a channel's spot-count cutoff", offered=("spot_cutoffs", "spot_cutoffs_3d"), by=("save_cell_rules",)),
    },
    "review.features.home.cell_gating.saved_cells_view": {
        ("__init__", "QLineEdit"):
            answer("the selected set's name", by=("save_cell_list",),
                   owed="no request renames a saved set of cells; save_cell_list changes which cells are on it"),
        ("__init__", "QComboBox"): answer("Exclude from analysis", owed="no request picks the saved set whose cells every plot leaves out"),
    },
    "review.features.home.cell_gating.tab_view": {
        ("_gate_source_row", "QRadioButton"):
            answer("channel cutoffs or scatter gates, for counting or for ON", offered=("gates_to_count", "gates_to_be_on"), by=("save_cell_rules",)),
        ("_wire_source_radios", "QButtonGroup"): answer("makes those two exclusive", offered=("gates_to_count", "gates_to_be_on"), by=("save_cell_rules",)),
    },
    "review.features.home.labels.tab_view": {
        ("__init__", "_LabelCell"): answer("what figures call a well", offered=("set_labels",), by=("save_groups",)),
    },
    "review.features.home.ratios.tab_view": {
        ("_append_row", "QLineEdit"): answer("a ratio's name", offered=("name",), by=("save_ratios",)),
        ("_append_row", "DoubleSpinBox"): answer("its epsilon", offered=("epsilon",), by=("save_ratios",)),
        ("_channel_combo", "QComboBox"): answer(offered=("numerator", "denominator"), by=("save_ratios",)),
        ("_metric_combo", "QComboBox"): answer(offered=("numerator_metric", "denominator_metric"), by=("save_ratios",)),
    },
    "review.features.home.tab_view": {
        ("_build_notes", "_HomeNotes"): answer("the plate's notes", owed="no request reads or writes the notes of a dataset's Home page"),
    },
    "review.features.home.variables.editor_view": {
        ("_build_value_list", "QLineEdit"): answer("new values of a sample variable", offered=("set_variables",), by=("save_groups",)),
    },
    "review.features.home.variables.plate_view": {
        ("_build_fill_row", "QComboBox"):
            answer("how a press on the plate spreads values over wells; save_groups takes the wells of each value", by=("save_groups",)),
        ("_build_fill_row", "SpinBox"):
            answer("how a press on the plate spreads values over wells; save_groups takes the wells of each value", by=("save_groups",)),
        ("_build_overlay_row", "QComboBox"): answer("which second variable the plate marks with a glyph, a view"),
    },
    # ── the Nanowells page ──
    "review.features.nanowell._section_controls": {
        ("build_smoothing_row", "StyledSlider"): answer(adopted=("dist_smooth",)),
    },
    "review.features.nanowell.sections_panel": {
        ("_cap_pop_ups", "QComboBox"): answer("a probe that measures a width and is thrown away, no input"),
    },
    "review.features.nanowell.subset_view": {
        ("__init__", "QComboBox"):
            answer("a subset condition's test, time, comparison and gate", offered=("conditions", "field", "op", "at", "at_timepoint_h"),
                   by=("draw_nanowells", "test_nanowells", "nanowell_view")),
        ("__init__", "DoubleSpinBox"): answer("its bounds", offered=("a", "b"), by=("draw_nanowells", "test_nanowells", "nanowell_view")),
    },
    "review.features.nanowell.variables_view": {
        ("build_variable_controls", "unlabelled"): answer("Group by, which a request states as its own groups", offered=("groups",), by=("draw_nanowells",)),
    },
    "review.features.nanowell.window_view": {
        ("build_popout_chrome", "setCheckable"): answer("shows the pop-out's controls"),
        ("build_window_strip", "QLineEdit"): answer("the range of the Distribution window", offered=("value_low", "value_high"), by=("nanowell_view",)),
        ("build_window_strip", "QComboBox"):
            answer("every or any timepoint", by=("nanowell_view",),
                   owed="no request takes the range's any-timepoint rule; nanowell_view's gallery holds every timepoint to it"),
        ("build_window_strip", "QCheckBox"):
            answer("This panel only", by=("nanowell_view",), owed="no request keeps the range to one panel; nanowell_view's gallery covers every panel"),
    },
    # ── the connection form ──
    "analyze.remote_dialog": {
        ("__init__", "QLineEdit"):
            answer("the connection form's fields, and the key wizard's command, which is read only",
                   owed="no request saves or changes a connection: its alias, SSH target, key, launcher, paths and extra arguments"),
        ("__init__", "QComboBox"):
            answer("where a connection's runs are computed, and its cluster profile", owed="no request sets a connection's compute location or profile"),
        ("__init__", "SpinBox"): answer("a connection's queue wait, kept-node limits and cache budget", owed="no request sets these limits of a connection"),
        ("__init__", "QCheckBox"):
            answer("reserve the whole node, keep a node, and StarDist on CPU only", adopted=("remote_form_keep_node",),
                   owed="no request sets a connection's whole-node or CPU-only choice"),
        ("__init__", "setCheckable"): answer("shows the form's remote paths"),
        ("__init__", "QPlainTextEdit"): answer("the output of installing on a server, read only"),
    },
    # ── the rest of the Review pane ──
    "review.features.batch_export.bar_panel": {
        ("_build_violin_smoothing_row", "StyledSlider"): answer(adopted=("violin_smooth",)),
    },
    "review.features.batch_export.base_panel": {
        ("_limit_edit_w", "QLineEdit"): answer("a probe that measures a width and is thrown away, no input"),
    },
    "review.features.batch_export.variable_select_panel": {
        ("_build_variable_select_row", "QComboBox"): answer("ticks the wells that hold one value of a variable", offered=("groups",), by=("batch_export",)),
    },
    "review.features.preview.panel_view": {
        ("build_colors", "ColorButton"): answer(adopted=("color_*",)),
        ("build_review_image_panel", "QComboBox"): answer("the channel", offered=("channel",), by=("field_image",)),
        ("build_review_image_panel", "unlabelled"): answer("the field and the timepoint", offered=("fov", "timepoint_h"), by=("field_image",)),
        ("build_review_image_panel", "Stepper"): answer("the ON threshold", offered=("on_cutoffs",), by=("save_cell_rules",)),
    },
    "review.features.qc.nanowell_focus_view": {
        ("build_row", "QCheckBox"): answer(offered=("nanowell_focus",), by=("save_cell_rules",)),
        ("build_row", "SpinBox"): answer(offered=("nanowell_focus_percent",), by=("save_cell_rules",)),
    },
    "review.features.qc.size_class_view": {
        ("build_row", "QLineEdit"): answer("a size class's name and areas", offered=("size_class_*_*",), by=("save_cell_rules",)),
    },
    "review.features.review_csv.tab_view": {
        ("build_review_csv_tab", "unlabelled"): answer("the field and the timepoint of the table", offered=("fovs", "timepoints_h"), by=("read_cells",)),
    },
    "review.features.smfish._lut_slider": {
        ("build_lut_slider", "RangeSlider"): answer(offered=("window_low", "window_high"), by=("smfish_image",)),
    },
    "review.features.stats.tab_view": {
        ("build_stats_results_panel", "QTextEdit"):
            answer("the full report of the last test, read only; compare_groups answers with it", by=("compare_groups",)),
    },
    "review.features.tracking.editor_toolbar_view": {
        ("__init__", "setCheckable"): answer("the editor's tools, and the handle that folds a panel", owed="no request corrects tracks by hand"),
    },
    "review.features.tracking.viewer_view": {
        ("_build", "QSlider"): answer("the frame the film shows", offered=("timepoints_h",), by=("track_images",)),
        ("_build", "RangeSlider"): answer("the film's brightness", offered=("window_low", "window_high"), by=("track_images",)),
    },
    # ── Analyze ──
    "analyze.bg_map": {
        ("_bg_map_build_row", "QRadioButton"):
            answer("which blank the next drag on the plate gives wells to; bg_map_pair goes in the run settings", offered=("other",), by=("plan_run",)),
        ("_bg_map_rebuild_rows", "QButtonGroup"):
            answer("which blank the next drag on the plate gives wells to; bg_map_pair goes in the run settings", offered=("other",), by=("plan_run",)),
    },
    "analyze.channel_rows": {
        ("_fluor_add_row", "ValueCombo"): answer("a channel row's role", adopted=("analyze_channel_*_role",)),
        ("_fluor_add_row", "QCheckBox"): answer("two hidden boxes that hold what the row's Role dropdown says", adopted=("analyze_channel_*_role",)),
    },
    "analyze.form": {
        ("_build_data_section", "QLineEdit"): answer("shows the input folder, read only", offered=("path",), by=("plan_run",)),
    },
    "analyze.form_chrome": {
        ("_entry", "QLineEdit"): answer("a factory of plain text boxes that no page calls"),
    },
    "analyze.granted_node_log_dialog": {
        ("_view", "QPlainTextEdit"): answer("a kept node's log, read only"),
    },
    "analyze.log_pane": {
        ("_build_log", "QTextEdit"): answer("the run's log, read only"),
        ("_build_log", "setCheckable"): answer("shows that log"),
    },
    "analyze.nanowell_preview": {
        ("__init__", "QComboBox"):
            answer("the well and timepoint to test, and the zoom of the picture",
                   owed="no request runs Test detection, which locates every nanowell of one well at one timepoint and its address "
                        "before a run, with the overlap and some segmented crops"),
        ("__init__", "QCheckBox"): answer("draws the outlines over that window's montage, a view"),
    },
    "analyze.qc_section": {
        ("_build_image_correction_section", "ValueCombo"): answer(adopted=("analyze_flatfield", "analyze_background")),
    },
    "analyze.run_footer": {
        ("_build_remote_options_section", "ValueCombo"): answer(adopted=("analyze_remote_upload_ahead",)),
    },
    "analyze.scheduler_test_dialog": {
        ("__init__", "QPlainTextEdit"): answer("the test job's log, read only"),
        ("__init__", "ResultText"): answer("the test's summary, which is only read"),
    },
    "analyze.seg_params": {
        ("_build_seg_param_stack", "TextCombo"): answer(adopted=("analyze_cytoplasm",)),
        ("_build_seg_param_stack", "ValueCombo"): answer(adopted=("analyze_cellpose_model",)),
        ("_build_segmentation_channel_field", "TextCombo"): answer(adopted=("analyze_seg_channel",)),
    },
    "analyze.tracking_env_dialog": {
        ("_build_install_card", "_CommandBox"): answer("the install commands, read only, to copy"),
        ("_build_test_card", "QPlainTextEdit"): answer("the log of the download and test, read only"),
    },
    "analyze.well_scope": {
        ("_build_run_scope_section", "ValueCombo"): answer(adopted=("analyze_existing_output",)),
    },
    # ── Datasets, the shared windows and the root ──
    "datasets.concatenate.view": {
        ("_build_mode_row", "QRadioButton"): answer("a new dataset or dataset 1 itself", offered=("in_place",), by=("plan_concatenate",)),
        ("_build_mode_row", "QButtonGroup"): answer("a new dataset or dataset 1 itself", offered=("in_place",), by=("plan_concatenate",)),
    },
    "datasets.core.channel_roles_row": {
        ("_rebuild_channels", "QComboBox"):
            answer("roles that fill in Analyze's channel fields when the converted dataset is opened; a run names them itself",
                   offered=("channels", "segmentation_channel", "cytoplasm_channel"), by=("plan_run",)),
    },
    "datasets.core.equation_row": {
        ("build_equation_row", "PathField"): answer(offered=("dataset1", "dataset2", "destination"), by=("plan_concatenate", "plan_merge_plates")),
    },
    "datasets.core.log_panel": {
        ("build_log_header", "QCheckBox"): answer("shows a tool's raw log"),
        ("build_log_tail", "QPlainTextEdit"): answer("that log, read only"),
    },
    "datasets.czi_import.view": {
        ("_build_ui", "QCheckBox"): answer("every .czi of the folder as one plate", offered=("use_folder",), by=("plan_conversion",)),
    },
    "datasets.job_queue.runs_view": {
        ("_build_ui", "QPlainTextEdit"): answer("a recipe run's log, read only"),
    },
    "datasets.subset.view": {
        ("_fill_checks", "QCheckBox"): answer("which to keep", offered=("timepoints", "fovs", "channels", "z_plane_indices"), by=("plan_subset",)),
    },
    "allwell": {
        ("_build_ui", "setCheckable"): answer("Presentation mode", adopted=("shell_present",)),
        ("_toggle_log_drawer", "QTextEdit"): answer("the app's log, read only"),
    },
    "ui.approval_window": {
        ("__init__", "QPlainTextEdit"): answer("what an agent asks to do, read only, for the person to answer"),
    },
    "ui.buttons": {
        ("mode_tool", "setCheckable"): answer("a factory for the button held in while a pointer mode is armed, which holds no value"),
    },
    "ui.mcp_window.view": {
        ("__init__", "QPlainTextEdit"): answer("what connecting and checking said, read only"),
    },
    "ui.phone_shell": {
        ("_build_controls", "setCheckable"): answer("the phone layout's menu, Controls and Wells buttons, which open sheets"),
    },
}

for _package in ("analyze.tracking_env_dialog", "review.features.tracking"):
    _drop_absent(_package, WITHOUT_A_SPEC)
