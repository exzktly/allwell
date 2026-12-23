"""Application state container.

``AppState`` is a plain aggregate of the typed domain-state objects — not a
mega-dataclass with behaviour (that would be the god-object with a decorator).
Each domain object owns its own invariants; ``AppState`` only holds them so
``ReviewApp`` can construct and pass them as a unit.

It holds the **core** state slices as fields (``channel``, ``selection``,
``dataset``, ``plot``, ``image_view``). **Feature-owned** slices (``bar``,
``stats``, ``review_image``, ``preview``, ``image_table``, ``playground``) are
*not* fields here — that would force ``core`` to import every feature's state
class and break startup when a feature is removed. They are attached at app
construction by ``features.registry.attach_feature_state`` (the import-inversion
seam), so a feature dropped from the ``FEATURES`` list simply contributes no
slice. ``__getattr__`` turns access to an absent feature slice into a clear
"feature disabled" error instead of a bare ``AttributeError``.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from review.core.channel_state import ChannelState
from review.core.dataset_state import DatasetState
from review.core.cell_sets_state import CellSetsState
from review.core.focus_state import FocusState
from review.core.image_view_state import ImageViewState
from review.core.cell_gating_state import CellGatingState
from review.core.export_prefs_state import ExportPrefsState
from review.core.plot_state import PlotState
from review.core.qc_state import QcState
from review.core.selection_state import SelectionState
from review.core.stats_cache_state import StatsCacheState

# Feature-owned slices and the feature that contributes each — used only to
# produce a helpful error when a disabled feature's slice is accessed.
# Every name in this map must be a slice some feature registers, and every
# registered slice must be in it — otherwise a disabled feature's slice raises a
# bare AttributeError naming a private attribute instead of the message this map
# exists to produce. ``tests/test_feature_slice_names.py`` holds both directions.
_FEATURE_STATE_OWNERS = {
    "agent": "Agent",
    "bar": "Bar Plots",
    "cell_inspector": "Cell Inspector",
    "distribution": "Distribution",
    "heatmap": "Heat Map",
    "home": "Home",
    "image_table": "Image Browser",
    "multivariate": "Multivariate",
    "nanowell": "Nanowells",
    "playground": "Image Browser",
    "preview": "Image Browser",
    "response": "Response Curves",
    "review_image": "Image Browser",
    "scatter": "Scatter",
    "smfish": "smFISH",
    "spatial": "Spatial",
    "stats": "Statistics",
    "tracking": "Tracking",
}


@dataclass
class AppState:
    """Aggregate of the viewer's typed domain-state objects.

    Core slices are fields; feature slices are attached post-construction by
    ``features.registry.attach_feature_state``.
    """

    channel: ChannelState = field(default_factory=ChannelState)
    selection: SelectionState = field(default_factory=SelectionState)
    dataset: DatasetState = field(default_factory=DatasetState)
    plot: PlotState = field(default_factory=PlotState)
    image_view: ImageViewState = field(default_factory=ImageViewState)
    # The focused cell — the one cell every surface marks (cell_focus.py).
    focus: FocusState = field(default_factory=FocusState)
    # Saved cells (lasso on Spatial / Multivariate) and the one set excluded
    # from analysis (core/cell_sets.py).
    cell_sets: CellSetsState = field(default_factory=CellSetsState)
    # Group-statistics memoization cache — core, not the Statistics feature's
    # slice (it backs every plot's aggregation; see StatsCacheState).
    stats_cache: StatsCacheState = field(default_factory=StatsCacheState)
    # Live QC (debris-gating) thresholds — core, not a feature slice: the
    # inclusion chokepoint composes QC_Pass on every read (see QcState).
    qc: QcState = field(default_factory=QcState)
    # Export/figure-style prefs (global publication style + per-figure axis view).
    export_prefs: ExportPrefsState = field(default_factory=ExportPrefsState)
    # Cell-gating threshold values (FluorGating / ThreshFracOn per channel) —
    # core, like qc: they feed the channel layer every plot reads (R6).
    cell_gating: CellGatingState = field(default_factory=CellGatingState)
    # Row-access facade over the dataset (WellRepository), attached at app
    # construction (needs the ViewerContext). Qt-free; typed as ``object`` to
    # keep core/app_state free of a data-layer import at runtime. None until the
    # app wires it (pure-logic tests that never open a dataset leave it None).
    repo: object = None
    # Image-access facade (ImageRepository) — discovery, resolution and decode
    # for pixels, the counterpart to ``repo`` for rows. Attached the same way, at
    # app construction, and typed as ``object`` for the same reason.
    images: object = None

    def feature_slice(self, name: str):
        """Return the feature-owned slice *name*, or ``None`` when its feature is
        disabled (descriptor not in ``features.registry.FEATURES``).

        Core code that may run without a feature reads its slice through this
        instead of attribute access, which raises (see ``__getattr__``). Feature
        slices are attached via ``setattr`` so they live in ``__dict__``; a
        disabled feature's slice is simply absent → ``None``.
        """
        return self.__dict__.get(name)

    def __getattr__(self, name: str):
        # Only reached when normal lookup fails — i.e. a feature slice that was
        # never attached because its feature is disabled.
        owner = _FEATURE_STATE_OWNERS.get(name)
        if owner is not None:
            raise AttributeError(
                f"AppState.{name} is unavailable because the {owner!r} feature "
                f"is disabled (its descriptor is not in features.registry.FEATURES). "
                f"Code reaching this slice should be gated on that feature."
            )
        raise AttributeError(name)
