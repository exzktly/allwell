"""Which domains the persistence registry holds, and what follows from a load.

``review.persistence.registry.PersistenceRegistry`` is the dispatch and the debounce. This names each domain's save
and load: the reading and writing is in ``review.persistence``, and where loading one also changes what is on screen,
that is done here.
"""

from __future__ import annotations

from review.persistence.registry import PersistenceRegistry


def _load_heatmap_layouts(ctx) -> None:
    # the feature can be removed: a profile strips some of these modules, so they load when the registry is built
    from review.persistence import heatmap_layouts

    if heatmap_layouts.load_from_data_dir(ctx):
        ctx.features.call("heatmap.show_loaded", ctx)


def build_persistence_registry(ctx) -> PersistenceRegistry:
    """Create the registry and register every data-dir persistence domain."""
    # the feature can be removed: a profile strips some of these modules, so they load when the registry is built
    from review.persistence import (
        cell_overrides,
        cell_sets,
        crop_region,
        field_exclusions,
        heatmap_layouts,
        line_order,
        qc_params,
        plot_groups,
        ratios,
        sample_variables,
        triage_decisions,
    )
    # the feature can be removed: a profile strips some of these modules, so they load when the registry is built
    from review.core import sample_definitions_controller as sample_definitions
    # the feature can be removed: a profile strips some of these modules, so they load when the registry is built
    from review.core import view_state_controller as view_state

    registry = PersistenceRegistry(ctx)
    registry.register("ratios",
                      save=ratios.save_to_data_dir,
                      load=ratios.load_from_data_dir)
    registry.register("heatmap_layouts",
                      save=heatmap_layouts.save_to_data_dir,
                      load=_load_heatmap_layouts)
    registry.register("cell_overrides",
                      save=cell_overrides.save_to_data_dir,
                      load=cell_overrides.load_from_data_dir)
    registry.register("cell_sets",
                      save=cell_sets.save_to_data_dir,
                      load=cell_sets.load_from_data_dir)
    registry.register("line_order",
                      save=line_order.save_to_data_dir,
                      load=line_order.load_from_data_dir)
    registry.register("view_state",
                      save=view_state.save_to_data_dir,
                      load=view_state.load_from_data_dir)
    registry.register("plot_groups",
                      save=plot_groups.save_to_data_dir,
                      load=plot_groups.load_from_data_dir)
    registry.register("notes", save=sample_definitions.save_notes)
    registry.register("sample_definitions",
                      save=sample_definitions.autosave_to_pipeline_info)
    registry.register("sample_variables",
                      save=sample_variables.save_to_data_dir,
                      load=sample_variables.load_from_data_dir)
    registry.register("qc_params",
                      save=qc_params.save_to_data_dir,
                      load=qc_params.load_from_data_dir)
    registry.register("crop_region",
                      save=crop_region.save_to_data_dir,
                      load=crop_region.load_from_data_dir)
    registry.register("field_exclusions",
                      save=field_exclusions.save_to_data_dir,
                      load=field_exclusions.load_from_data_dir)
    registry.register("triage_decisions",
                      save=triage_decisions.save_to_data_dir,
                      load=triage_decisions.load_from_data_dir)

    # Feature-owned removable domains. Their modules (persistence/export_groups.py
    # → Batch Export, persistence/multivariate.py → Multivariate) are physically
    # stripped from a subset bundle, so importing them unconditionally crashes a
    # frozen thin build at startup. Gate on the active profile — the same
    # removability contract every other startup site follows. (This registration
    # ultimately belongs on each feature's descriptor via the PersistenceSpec
    # machinery scaffolded in core/feature_registry.py, which this function is
    # meant to "fold in"; until that lands, gate here.)
    # the feature can be removed: a profile strips some of these modules, so they load when the registry is built
    from core.profile import active_profile
    prof = active_profile()

    def _admits(feature: str) -> bool:
        return prof.features is None or feature in prof.features

    if _admits("Batch Export"):
        # the feature can be removed: a profile strips some of these modules, so they load when the registry is built
        from review.persistence import export_groups
        registry.register("export_groups",
                          save=export_groups.save_to_data_dir,
                          load=export_groups.load_from_data_dir)
    if _admits("Multivariate"):
        # the feature can be removed: a profile strips some of these modules, so they load when the registry is built
        from review.persistence import multivariate
        registry.register("multivariate",
                          save=multivariate.save_to_data_dir,
                          load=multivariate.load_from_data_dir)
    if _admits("Nanowells"):
        # the feature can be removed: a profile strips some of these modules, so they load when the registry is built
        from review.persistence import nanowell
        registry.register("nanowell",
                          save=nanowell.save_to_data_dir,
                          load=nanowell.load_from_data_dir)
    return registry
