"""The Nanowells page's state: what the user chose (persisted) and the data computed from the dataset (not).

Qt-free. The persisted subset is :meth:`NanowellState.to_config`; :meth:`apply_config` accepts
only values it recognises, so a block written by another version, or edited by hand, cannot put the page in
a state its controls cannot show.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace

from review.features.nanowell.crop_grid_compute import POPOUT_GRIDS, POPOUT_MAX_COLS, POPOUT_ROWS_DEFAULT, clamp_rows
from review.features.nanowell.moving_compute import clamp_window
from review.features.nanowell.distribution_style_compute import (AUTO, BINS_DEFAULT, SMOOTH_DEFAULT, clamp_bins,
                                                                 clamp_smooth, style_or_default)
from review.domain.nanowell_rim_focus import RimFocusRule
from review.domain.z_view import ZView
from review.features.nanowell.series_compute import is_baseline
from review.features.nanowell.statistics_compute import TEST_KEYS as STATS_TESTS

#: The Rare responders test's directions (``NanowellState.rare_direction``).
RARE_DIRECTIONS = ("higher", "lower")


def _rare_from(config: dict, fresh) -> str:
    """The Rare responders test's saved direction. A page saved with ``rare_qc_excluded`` (the test's own QC flags
    choice, which a Subset's flag conditions replace) is read without it: the test keeps every nanowell the other
    views draw."""
    return _one_of(config.get("rare_direction"), RARE_DIRECTIONS, fresh.rare_direction)


def _strata_from(config: dict, fresh) -> str:
    """The Rare responders test's saved *Stratify by* choice: any text (a variable id or ``OFF``), since the plate's
    variables are read after the page's settings; one this plate does not have reads as none
    (``rare_strata_compute.resolve``). A page saved while the choice was the *Donor* combo has ``rare_donor`` instead,
    read as it was saved — its ``""`` is ``rare_strata_compute.LEGACY_AUTO``, the variable named Donor — so a saved
    analysis is the same analysis when it is opened again."""
    value = config.get("rare_strata", config.get("rare_donor"))
    return value if isinstance(value, str) else fresh.rare_strata


def _one_of(value, allowed, default):
    """*value* when it is one of *allowed*, else *default*: how a saved choice is read back."""
    return value if value in allowed else default
from review.features.nanowell.statistics_compute import UNITS as STATS_UNITS
from review.features.nanowell.crop_cache_compute import CropCache, TimepointCropCache
from review.features.nanowell.subset_compute import DEFAULT, Subset
from review.features.nanowell.subset_compute import restore as restore_subset
from review.features.nanowell.subset_compute import saved_from_config, saved_to_config
from review.features.nanowell.window_compute import DistributionWindow

AXES = ("time", "wells")
#: The QC view's *Wells*: a row for each well with a timepoint needing a look, or for every well with a grid record.
QC_WELLS = ("needing", "all")            # what the Distribution view's x-axis carries
VIEWS = ("distribution", "qc", "trajectories", "array", "position", "extremes", "identity", "statistics")
#: The Identity view's modes (``identity_compute``): the distance map, the two montages blinked in one frame, the two
#: side by side with a linked cursor, and the registration's correlation surface.
IDENTITY_MODES = ("distance", "blink", "sides", "diagnostics")
#: What the Identity view's Distance map colours each nanowell by: ``status`` (kept, imprecise, wrong name, in a
#: misregistered tile, not compared), ``distance`` (how far its address lands from itself), or ``auto`` — the
#: status when the timepoint is not confirmed, so the nanowells left out are seen at once, else the distance.
IDENTITY_COLOURS = ("auto", "status", "distance")
#: Views of earlier versions, and the view each is now. A page saved on Array map or Array QC opens on the Array
#: view with the layers that view drew (:meth:`ArrayLayers.preset`).
_RENAMED_VIEWS = {"array_map": "array", "array_qc": "array"}
#: The page's metrics (``distribution_compute.METRICS`` holds their labels; a test holds the two equal).
METRIC_KEYS = ("n", "c", "brightness", "signal", "count_fc", "log2_count_fc", "confluence_fc", "brightness_fc",
               "signal_fc", "growth_rate", "occupancy_class",
               # Cell Gating's size classes (``size_class_compute.COLUMNS``).
               "size_1", "size_2", "size_unclassified", "size_ratio", "size_1_share",
               # and their fold changes over the Baseline (``size_class_compute.FC_COLUMNS``).
               "size_1_fc", "size_2_fc", "size_ratio_fc",
               # and a whole-volume run's mean cell volume and its fold change over the Baseline
               # (``distribution_compute.available_metrics`` offers them there only).
               "volume", "volume_fc")

#: How many nanowells each of the Extremes view's blocks shows by default, and the most it can show: a figure of two
#: dozen rows of crops is already small on a laptop screen.
EXTREMES_DEFAULT_N, EXTREMES_MAX_N = 5, 12

#: What the pop-out shows: the selected nanowell, the nanowells inside the Distribution window, or the nanowells the
#: Statistics view's rare-responder tests flagged (``_rare_controller``).
POPOUT_SOURCES = ("selected", "window", "responders")
#: How the pop-out lays out the window's nanowells: rows of crops over time, or the hex composite.
POPOUT_LAYOUTS = ("rows", "hex")


#: What the Array view draws under the nanowells: nothing, the run's downsampled montage, or the raw tiles at
#: whatever resolution the view asks for.
IMAGES = ("off", "montage", "tiles")
#: Where a nanowell is drawn: where the run measured it (the well frame, where the image and tiles are), or at
#: its address on an ideal lattice, where it keeps its place from one timepoint to the next (decision U4).
POSITIONS = ("measured", "lattice")
#: What a nanowell's fill says: the page's metric, or the state the run recorded for it.
COLOURINGS = ("metric", "state")
#: The layers that are on or off, as :class:`ArrayLayers` names them.
LAYER_SWITCHES = ("nanowells", "addresses", "values", "cells", "tiles", "anchor", "record", "notes")
#: The layers drawn in colour over the image, which the page's one *Overlays* button takes off and puts back
#: together (:meth:`ArrayLayers.without_overlays`). The labels are text, not colour, and keep their own switches.
OVERLAY_SWITCHES = ("nanowells", "cells", "tiles", "anchor")


@dataclass
class ArrayLayers:
    """What the Array view draws. One view, every element switchable: what used to be the Array map, Array QC and
    the Full montage window are three settings of this (:meth:`preset`)."""
    image: str = "montage"
    positions: str = "measured"
    colour: str = "metric"
    nanowells: bool = True                  # the nanowells, coloured by :attr:`colour`
    addresses: bool = True                  # each nanowell's ``q,r``, where it is drawn large enough to hold it
    values: bool = True                     # each nanowell's value of the page's metric, written the same way
    cells: bool = False                     # a dot at each counted cell's centre, from the run's cell table
    tiles: bool = False                     # each tile's placement, coloured by how the run placed it
    anchor: bool = True                     # the anchor set by hand, and the grid status that says whether to set one
    record: bool = False                    # the grid record of every timepoint, beside the figure
    notes: bool = False                     # the footer's full notes; off, only its counts and what went wrong

    PRESETS = ("map", "qc", "full")

    @classmethod
    def preset(cls, name: str) -> ArrayLayers:
        """The layers of one of the views this one replaced: ``map`` (lattice places coloured by the metric),
        ``qc`` (the montage, the tiles by how they were placed, the nanowells by state, the grid record) or
        ``full`` (the raw tiles at full resolution, the nanowells by state with their addresses, the anchor)."""
        if name == "map":
            return cls(image="off", positions="lattice", colour="metric", addresses=False, values=False,
                       tiles=False, anchor=False, record=False)
        if name == "qc":
            return cls(image="montage", positions="measured", colour="state", addresses=False, values=False,
                       tiles=True, anchor=False, record=True)
        if name == "full":
            return cls(image="tiles", positions="measured", colour="state", addresses=True, tiles=False,
                       anchor=True, record=False)
        return cls()

    def lattice(self) -> bool:
        return self.positions == "lattice"

    def without_overlays(self) -> ArrayLayers:
        """These layers with every coloured overlay off (``OVERLAY_SWITCHES``): what the view draws while the
        *Overlays* button hides them. The switches themselves are untouched, so showing them again restores
        exactly what was on."""
        return replace(self, **{name: False for name in OVERLAY_SWITCHES})

    def to_config(self) -> dict:
        return {"image": self.image, "positions": self.positions, "colour": self.colour,
                **{name: getattr(self, name) for name in LAYER_SWITCHES}}

    @classmethod
    def from_config(cls, config) -> ArrayLayers:
        """Each recognised value of *config*; anything else keeps its default."""
        out = cls()
        config = config if isinstance(config, dict) else {}
        for name, allowed in (("image", IMAGES), ("positions", POSITIONS), ("colour", COLOURINGS)):
            if config.get(name) in allowed:
                setattr(out, name, config[name])
        for name in LAYER_SWITCHES:
            if isinstance(config.get(name), bool):
                setattr(out, name, config[name])
        return out


@dataclass
class NanowellState:
    # ── user configuration (persisted) ──────────────────────────────────────
    view: str = "distribution"              # the page's default is the Distribution beeswarm (§3.10.3)
    metric: str = "n"
    baseline: str = "earliest"
    axis: str = "time"
    well: str = ""                          # the well the Array view shows
    timepoint: str = ""                     # the Array view's timepoint; "" = the earliest
    selected_sites: list = field(default_factory=list)  # [[well, q, r]] or [] — one nanowell; not a plate selection
    #: The nanowell Scatter's link asked for, while its well's table is read (``controller.settle_ask``): the inspector opens
    #: on that one. Not saved: a selection a dataset was left with opens nothing when the page is shown.
    site_asked: tuple | None = None
    control: str = ""                       # the group compared against on *Along x: Wells* ("" = none)
    #: The control the page chose by its name (``_rare_controller.guess_control``), "" once the user chooses one. Not
    #: saved: a guess is said on the figure each time it is made, never carried into a later session as a choice.
    control_guessed: str = ""
    cohort: bool = False                    # only nanowells with a value at every timepoint (tracker I8)
    #: The moving average's window in timepoints on Distribution and Trajectories; 0 is off (``moving_compute``).
    moving: int = 0
    #: The moving average's window centred on each timepoint (an odd window: the timepoint, the ones before it and
    #: as many after) rather than ending at it (``moving_compute``'s *Trailing or centred*).
    moving_centred: bool = False
    #: The baseline's own window in timepoints for a fold change, used only while :attr:`moving` is on and never
    #: with the Earliest baseline (``moving_compute.baseline_window_for``); 0 keeps the baseline one measured value.
    baseline_moving: int = 0
    layers: ArrayLayers = field(default_factory=ArrayLayers)   # what the Array view draws
    #: The Distribution view's **Show**: each well's nanowells as dots, as a violin, or Auto — dots up to four wells
    #: a column, violins past that (``distribution_style_compute``).
    dist_style: str = AUTO
    #: The violins' **Smoothing**, as a percentage of the automatic (Scott's rule) bandwidth.
    violin_smooth: int = SMOOTH_DEFAULT
    #: The histograms' **Bins** (``column_histogram.BINS_MIN``–``BINS_MAX``), read under Show: Histogram.
    hist_bins: int = BINS_DEFAULT
    #: The user's "responding above" cut per metric column (``brightness_fc_GFP``, ``n``; tracker I9). A metric
    #: with none has no fraction responding: there is no default cut.
    thresholds: dict = field(default_factory=dict)
    #: How many nanowells each of the Extremes view's two blocks shows (the largest and the smallest fold changes).
    extremes_n: int = EXTREMES_DEFAULT_N
    #: The timepoints the Extremes montage shows as columns; empty shows every timepoint of the well. The ranking
    #: timepoint is always shown, chosen or not, since the rows are ordered by it.
    extremes_tps: list = field(default_factory=list)
    #: The counted cells drawn as dots on every crop the page shows — the site detail's strip, the pop-out and the
    #: Extremes montage — as the Array view's Cells layer draws them on the array.
    crop_cells: bool = False
    #: The fluorescence channel Cell fluorescence and Nanowell fluorescence are drawn for, as the page's *Channel* control names it;
    #: ``""`` follows the app's shared channel selector, as the page did before it had a control of its own.
    channel: str = ""
    #: The channel every picture on the page is of — the crop strip, the pop-out, the Extremes montage and the Array
    #: view's full-resolution montage: ``""`` for the phase image, or a fluorescence channel the run read.
    image_channel: str = ""
    #: The numbers written on each crop of the Extremes montage (its fold change and its metrics line); off leaves the
    #: crops bare, the row labels and the caption still giving the ranking.
    crop_metrics: bool = True
    #: Whether the pop-out writes each crop's timepoint over it and its caption under the figure.
    popout_labels: bool = True
    #: The timepoints the pop-out shows; empty shows every timepoint of the nanowell
    #: (``crop_grid_compute.shown_timepoints``).
    popout_tps: list = field(default_factory=list)
    #: **Timepoints: None** — no timepoint is shown, and the pop-out says so (``popout_tps`` is then empty).
    popout_tps_none: bool = False
    #: The channels the pop-out draws beside the page's image channel, each a row of its own (``""`` is phase);
    #: empty draws the image channel alone (``crop_grid_compute.shown_channels``).
    popout_channels: list = field(default_factory=list)
    #: The pop-out grid's shape (``crop_grid_compute.POPOUT_GRIDS``), and the timepoints per line of a
    #: ``"columns"`` grid.
    popout_grid: str = "auto"
    popout_cols: int = 0
    #: How many nanowells a page of the pop-out's rows holds while it shows many — the Distribution window's (Rows
    #: layout) or the flagged ones (``crop_grid_compute.POPOUT_ROW_CHOICES``); set from the **Grid** control.
    popout_rows: int = POPOUT_ROWS_DEFAULT
    #: The Distribution windows, ``window_compute.window_key(column, axis) -> DistributionWindow`` (one per metric
    #: and axis; the strip and the pop-out read the one for what is drawn).
    windows: dict = field(default_factory=dict)
    #: The box each window condition of the Subset was made from, ``condition name -> DistributionWindow``, so
    #: **Remove from subset** draws it again as it was (``gate_compute``). Only names still in the Subset are kept.
    gate_windows: dict = field(default_factory=dict)
    #: What the pop-out shows: the selected nanowell, or the nanowells inside the window.
    popout_source: str = "selected"
    #: How the pop-out lays out the window's nanowells: rows of crops over time, or the hex composite.
    popout_layout: str = "rows"
    #: What the hex composite's stripes are coloured by: ``""`` each tile's source well, a sample variable's id its
    #: well's value of that variable, ``"none"`` no stripe (``_window_controller.composite_colouring``).
    composite_colour: str = ""
    #: What the hex composite's tiles are placed by, filling each patch from its top left: ``""`` the window's rank,
    #: else a page metric (``distribution_compute.METRICS``) at the first timepoint shown, largest first when
    #: ``composite_desc`` (``_window_controller.composite_order``).
    composite_sort: str = ""
    composite_desc: bool = True
    #: The page metric written in each hex tile's corner at its panel's timepoint; ``""`` none
    #: (``_window_controller.composite_labels``).
    composite_label: str = ""
    #: The **Display range** of each image channel, ``channel key -> (low, high)`` in the raw image's units
    #: (``controller.display_key``): the window every picture of that channel on the page is drawn with — the crop
    #: strip, the pop-out, the Extremes montage and the Array view's full resolution. The page's own and kept with
    #: its settings, so a range set here stays for every render until it is changed here again; nothing outside the
    #: page writes it. A channel without one is drawn on each picture's own percentile scale (Auto).
    display_ranges: dict = field(default_factory=dict)
    #: The *Subset*: the conditions a nanowell must meet to be used — its starting cells, a metric at a timepoint,
    #: its ring or distance from the centre, its address, its imaging field. No conditions: every nanowell. A dataset
    #: with no saved settings opens with ``subset_compute.DEFAULT``. See ``subset_compute``.
    subset: Subset = DEFAULT
    #: The subsets saved by name in this dataset (``name -> Subset``, in the order saved): kept with the page's
    #: settings in the dataset's ``persistence.json``, so each dataset has its own (``subset_compute.with_saved``).
    saved_subsets: dict = field(default_factory=dict)
    #: What the Identity view shows of the chosen timepoint against the well's reference (:data:`IDENTITY_MODES`).
    identity_mode: str = "distance"
    #: What the Distance map colours by (:data:`IDENTITY_COLOURS`).
    identity_colour: str = "auto"
    #: The nanowell the Identity view goes to, as the band's *Nanowell* box last named it (``q,r``, or the text as
    #: typed when it names no nanowell, so the view can say why: ``identity_focus_compute``); ``""``: none. Not kept
    #: with the page's settings: an address belongs to the dataset being looked at.
    identity_focus: str = ""
    #: The wells left out of every figure on the page by hand (the band's *Exclude*), sorted; the rest of Review is
    #: untouched. Kept with the page's settings.
    excluded_wells: list = field(default_factory=list)
    #: ``group name -> wells`` named outright, for a page state made for one request (``_agent_page``): the page then
    #: draws these groups whatever is selected on the plate, and loads nothing itself. ``None`` on a person's page.
    given_groups: dict | None = None
    #: The Statistics view's unit (``statistics_compute.UNITS``): ``nanowells`` compares wells with their nanowells as
    #: the values; ``wells`` compares groups with one median per well as the values.
    stats_unit: str = "nanowells"
    #: The Statistics view's test (``statistics_compute.TEST_KEYS``).
    stats_test: str = "welch"
    #: The Rare responders test's direction: "higher" looks for responders in the top tail of the Metric, "lower"
    #: in the bottom tail (cell death, a loss of signal). Saved with the page.
    rare_direction: str = "higher"
    #: The sample variable that stratifies the Rare responders test (``rare_strata_compute``) — a donor, a patient,
    #: a batch: its id, or ``OFF`` (``"none"``, the default: one control and one correction for every group).
    #: ``LEGACY_AUTO`` (``""``) only from a page saved with ``rare_donor``. Saved with the page.
    rare_strata: str = "none"
    #: The value label of the Rare responders result drawn (the Metric it ran on), for the flagged-crops pop-out.
    rare_value_label: str = ""
    #: The QC view's *Wells* (:data:`QC_WELLS`).
    qc_wells: str = "needing"
    # ── computed from the dataset (never persisted) ─────────────────────────
    data: object = None                     # collect.NanowellData, or None for a dataset with no nanowells
    metrics: object = None                  # series_compute.site_metrics(data, baseline, focus=rim_focus_rule())
    #: The rim focus rule in force (``review.domain.nanowell_rim_focus.RimFocusRule``), copied from the dataset's QC
    #: parameters (``QCParams.nanowell_focus_rule``) by ``controller.sync_focus_rule``: the switch is app-wide —
    #: the same rule leaves the same cells out of every tab — so it is the QC layer's, never this page's, and is
    #: not kept with the page's settings. ``None`` until synced reads as the default rule.
    focus_rule: object = None
    load_error: str = ""
    loaded_for: object = None               # (data_dir, baseline) the data and metrics were computed for
    #: The rim focus rule's key (``RimFocusRule.key``) the metrics were computed with: a change of the rule moves it
    #: and the page recomputes (``controller.ensure_loaded``), as ``gated_for`` does for Cell Gating.
    focus_for: object = None
    #: The cells Home's Cell Gating leaves out of the metrics (``cell_gate_compute.GateTally``), and the
    #: ``stats_cache.population_version`` they were tallied at: a gating edit moves the version and the page
    #: recomputes (``controller.ensure_loaded``).
    gate: object = None
    gated_for: object = None
    #: The wells the data was read for (the page's wells when it asked, a well without a table included), and
    #: each well's parts as read (``collect.WellPart``) for the data dir in ``parts_for``, so a well selected again
    #: is not read again. Only the wells the page draws are read (``controller.ensure_loaded``).
    loaded_wells: frozenset = frozenset()
    well_parts: dict = field(default_factory=dict)
    parts_for: object = None
    #: Counts the times the tables were let go (:meth:`reset_data`). A load lands its reads into ``well_parts``
    #: only while this is what it was when the load started: the same folder loaded again (a re-run) has new
    #: files, so ``parts_for`` alone cannot tell a read made before the reload from one made after it.
    parts_epoch: int = 0
    #: ``observation_compute.nanowell_observations``'s memo: (folder, wells, baseline, focus, gating) -> ObservationTable.
    observation_memo: dict = field(default_factory=dict)
    computing: bool = False                 # a load or recompute is running on a worker
    request: int = 0                        # the latest load request; an older result is discarded
    hits: object = None                     # renderer.HitMap of the figure on screen
    model: object = None                    # distribution_compute.DistributionModel on screen
    pending_for: object = None              # the (data_dir, baseline) of the request running
    #: How far the running load has got, as ``(stage, done, total)`` — stage ``"tables"`` while the wells' tables
    #: are read, ``"gating"`` while Cell Gating is tallied over them — or ``None`` before it has counted anything.
    #: The page's placeholder draws it as a progress bar (``controller.nanowell_empty_reason``).
    load_progress: object = None
    bridge: object = None                   # core.worker_bridge.WorkerBridge of the running request
    config_for: object = None               # the data dir whose saved choices are on the state
    crops: dict = field(default_factory=CropCache)       # (well, q, r) -> {timepoint: image_compute.Crop}, bounded
    #: The Distribution window's crops, cut a timepoint at a time (``crop_cache_compute.TimepointCropCache``).
    window_crops: dict = field(default_factory=TimepointCropCache)
    #: The pop-out's crops of its extra channels, ``((well, q, r), channel) -> {timepoint: Crop}``: the page's own
    #: image channel stays in :attr:`crops`, which the strip shares.
    popout_crops: dict = field(default_factory=dict)
    montages: dict = field(default_factory=dict)         # (well, timepoint) -> (image_compute.Montage | None, why)
    fetching: set = field(default_factory=set)           # ("crops" | "montages", key) being read on a worker
    fetch_bridges: list = field(default_factory=list)    # each worker bridge, kept alive until it delivers
    #: The Extremes view's crop panels on screen, ``{axes: (well, q, r)}``: a click on a row selects its nanowell.
    extreme_axes: dict = field(default_factory=dict)
    window_page: int = 0                    # the pop-out's page of the window's nanowells; 0 when the window changes
    #: The rare-responder results computed on a worker, ``_rare_controller.result_key -> RareResult`` (or the
    #: sentence a failed run left), and the flagged nanowells of the one drawn last, as the pop-out pages them.
    rare_results: dict = field(default_factory=dict)
    rare_flagged: list = field(default_factory=list)
    rare_footer: object = None              # the drawn rare result's Details (``_rare_controller.footer_of``)
    window_press: object = None             # (axes, x px, y px) of a press on the Distribution figure
    window_model: object = None             # the DistributionModel last drawn, which windows are read against
    popout_hits: dict = field(default_factory=dict)   # the pop-out's crop axes -> (well, q, r), for a click
    popout_tiles: list = field(default_factory=list)  # the hex composite's (x, y, site, rank) per tile, for a pointer
    composite_view: tuple | None = None     # the hex composite's (xlim, ylim) as the wheel or a drag left it
    popout_press: tuple | None = None       # a held press on the pop-out: (axes, x, y, xlim, ylim, moved)
    # The Array view's interaction, never persisted: where it is zoomed to (``(left, top, right, bottom)`` in the
    # frame it draws, for the ``(well, positions)`` in ``region_for``), the press a drag or click started with,
    # whether a click sets the anchor, and what the last draw put on screen (``renderer.ArrayDrawn``).
    region: object = None
    region_for: object = None
    press: object = None
    #: ``(well, q, r)`` the *Nanowell* box asked the Array view to centre on, once it is drawn in that well
    #: (``controller.go_to_nanowell``); ``None`` once centred.
    array_goto: object = None
    anchor_mode: bool = False
    #: ``(well, timepoint)`` another page asked to set an anchor on (``controller.open_for_anchor``): *Set anchor* is
    #: turned on there once the well's tables are loaded, since it can only be turned on with the grid status read.
    anchor_pending: object = None
    #: The zoom :func:`controller.open_for_anchor` was asked to open at (``full_montage_compute.CentreZoom``: times
    #: *Fit*, on the montage's centre or on a hint), set with *anchor_pending* and applied with it once the well is
    #: drawn. Never persisted.
    anchor_zoom: object = None
    #: Whether :func:`controller.open_for_anchor` turns *Set anchor* on once the well is drawn (``False``: the anchor
    #: queue opened a timepoint to be looked at, where a click must not set an anchor). Never persisted.
    anchor_arm: bool = True
    #: The *Resolve* walk being stepped through (``anchor_queue_compute.AnchorQueue``), or ``None``. Never persisted.
    anchor_queue: object = None
    #: *One per well*: the queue walks each well's first waiting timepoint only. For the session, never persisted.
    anchor_queue_per_well: bool = False
    #: *Problem*: the class of problem *Resolve* walks (``resolve_compute.PICKABLE``), as a one-state tuple once
    #: chosen; several states (the default) means the worst of them with anything on the plate
    #: (``resolve_compute.chosen``). For the session, never persisted.
    anchor_queue_states: tuple = ("not_addressed", "contradicted", "sources_disagree", "inconclusive", "partial")
    #: Where the *Resolve* walk's current timepoint is fixed (``resolve_compute.Hint``), ringed on the Array view while
    #: that timepoint is shown, and the Identity view's *Nanowell* box text the walk wrote for a partial timepoint
    #: (cleared with the walk, never a box the reader typed). Never persisted.
    resolve_hint: object = None
    resolve_focus: str = ""
    #: The *Overlays* button: the coloured layers hidden for a look at the image beneath, without touching which
    #: layers are on. Not persisted — a page reopened with its overlays silently missing would look broken.
    overlays_hidden: bool = False
    drawn: object = None
    array_message: str = ""                 # what the last anchor action could not do, said on the figure
    # Full resolution: the raw tiles of one (well, timepoint), read on a worker as the view asks for them.
    tile_key: object = None                 # the (well, timepoint) the store holds
    tile_store: object = None               # full_montage_compute.TileStore, or None with ``tile_why`` saying why
    tile_why: str = ""
    #: Which plane of each raw tile the full-resolution layer draws (the page's Z bar). The page's own, as it holds its own
    #: timepoint, never the Z view the three single-frame viewers share. For the session: ``to_config`` and
    #: ``view_state_io`` do not write it, and a new dataset puts it back to *As measured* (:meth:`reset_data`).
    z_view: ZView = ZView.MEASURED
    #: How many pages the raw tiles of a run with no recorded Z handling held, kept when :meth:`release_tiles` lets the tile
    #: store go, so the chip of the figures cut at a plane (``z_bar_compute.chip_of_view``) still knows the dataset is a stack
    #: after the page has gone back to the run's montage. ``0`` until a tile store has been built for the dataset.
    tile_depth_held: int = 0
    tile_pending: set = field(default_factory=set)       # (tile, level) reads on their way
    tile_bridges: list = field(default_factory=list)
    # The Identity view: each well's identity sidecar as read (``None``: none current), the Blink frames resampled for
    # a (well, timepoint, reference), and what the last draw put on screen (``_identity_render.IdentityDrawn``).
    identity_sidecars: dict = field(default_factory=dict)
    identity_frames: dict = field(default_factory=dict)
    identity_drawn: object = None
    # *Run identity check* (``_identity_check``): the worker running it (kept so it delivers); the run in flight as
    # ``(data_dir, token)``, so a dataset opened meanwhile is not shown as checking; and the wells the last run on a
    # dataset could not check (no sites table) as ``(data_dir, frozenset)``, so the button is not offered for them
    # for ever.
    identity_check_bridge: object = None
    identity_checking: tuple | None = None
    identity_uncheckable: tuple = ()
    # The Identity view's zoom, never persisted: each zoomed axes' ``(xlim, ylim)`` by its name on the drawn view,
    # for the ``(well, timepoint, mode)`` in ``identity_zoom_for`` (another one starts at its full view), and the
    # press a pan started with (``_identity_zoom``).
    identity_zoom: dict = field(default_factory=dict)
    identity_zoom_for: object = None
    identity_press: object = None
    #: The Statistics view's last result and what it was computed from (``controller.statistics_result``), so a redraw
    #: that changes nothing it depends on — a theme flip, a resize — does not re-run the tests and the bootstrap.
    stats_cache: object = None
    # The QC view (``_qc_controller``), never persisted: the plate's records as last read (``qc_compute.PlateRecords``)
    # and the signature of the files they were read from, the signature a read on its way is for and its bridge, the
    # matrix built from them, what the last draw put on screen, and the last anchor walk's result with the cells it
    # anchored, ringed until the next click.
    qc_records: object = None
    qc_signature: object = None
    qc_reading: object = None
    qc_recheck: bool = False                # a check was asked for while one was on a worker: run it when that lands
    qc_bridge: object = None
    qc_matrix: object = None
    qc_matrix_for: object = None
    qc_drawn: object = None
    qc_message: str = ""
    qc_highlight: frozenset = frozenset()
    qc_error: str = ""                       # why the last read of the plate's records failed, said on the figure

    def release_tiles(self) -> None:
        """Stop the reads of the tiles held so far and let their pixels go: another well, timepoint or dataset. The
        dataset's page count is kept (:attr:`tile_depth_held`): it is the dataset's, not the tile store's."""
        if self.tile_store is not None:
            self.tile_store.cancelled = True
            self.tile_depth_held = int(getattr(getattr(self.tile_store, "source", None), "depth", 0) or 0) or self.tile_depth_held
        self.tile_key, self.tile_store, self.tile_why = None, None, ""
        self.tile_pending, self.tile_bridges = set(), []

    def reset_data(self) -> None:
        self.data, self.metrics, self.load_error, self.loaded_for = None, None, "", None
        self.gate, self.gated_for, self.focus_for = None, None, None
        self.loaded_wells, self.well_parts, self.parts_for = frozenset(), {}, None
        self.parts_epoch += 1
        self.observation_memo = {}
        self.crops, self.montages, self.fetching, self.fetch_bridges = CropCache(), {}, set(), []
        self.window_crops = TimepointCropCache()
        self.popout_crops = {}
        self.rare_results, self.rare_flagged, self.rare_footer = {}, [], None
        self.region = self.region_for = self.press = self.drawn = self.array_goto = None
        self.anchor_mode, self.array_message = False, ""
        self.extreme_axes = {}
        self.window_page, self.window_press, self.window_model, self.popout_hits = 0, None, None, {}
        self.popout_tiles, self.composite_view, self.popout_press = [], None, None
        self.identity_sidecars, self.identity_frames, self.identity_drawn = {}, {}, None
        self.identity_zoom, self.identity_zoom_for, self.identity_press = {}, None, None
        self.stats_cache = None
        self.z_view = ZView.MEASURED                     # a plane index means nothing on another plate
        self.release_tiles()                             # first: it writes the old store's depth back
        self.tile_depth_held = 0                         # a new dataset's depth is its own

    def rim_focus_rule(self) -> RimFocusRule:
        """The rim focus rule the metrics are computed with (:attr:`focus_rule`, or the default before a sync)."""
        return self.focus_rule if isinstance(self.focus_rule, RimFocusRule) else RimFocusRule()

    def to_config(self) -> dict:
        return {"view": self.view, "metric": self.metric, "baseline": self.baseline, "axis": self.axis,
                "well": self.well, "timepoint": self.timepoint, "control": self.control, "cohort": self.cohort,
                "moving": self.moving, "baseline_moving": self.baseline_moving,
                "moving_centred": self.moving_centred,
                "dist_style": self.dist_style, "violin_smooth": self.violin_smooth, "hist_bins": self.hist_bins,
                "extremes_n": self.extremes_n, "extremes_tps": list(self.extremes_tps), "crop_cells": self.crop_cells,
                "channel": self.channel, "image_channel": self.image_channel,
                "crop_metrics": self.crop_metrics, "popout_labels": self.popout_labels,
                "popout_tps": list(self.popout_tps), "popout_tps_none": self.popout_tps_none,
                "popout_channels": list(self.popout_channels),
                "popout_grid": self.popout_grid, "popout_cols": self.popout_cols, "popout_rows": self.popout_rows,
                "windows": {k: w.to_config() for k, w in self.windows.items()},
                "gate_windows": {k: w.to_config() for k, w in self.gate_windows.items()},
                "popout_source": self.popout_source, "popout_layout": self.popout_layout,
                "composite_colour": self.composite_colour, "composite_sort": self.composite_sort,
                "composite_desc": self.composite_desc, "composite_label": self.composite_label,
                "display_ranges": {k: [lo, hi] for k, (lo, hi) in self.display_ranges.items()},
                "subset": self.subset.to_config(), "saved_subsets": saved_to_config(self.saved_subsets),
                "layers": self.layers.to_config(),
                "identity_mode": self.identity_mode, "identity_colour": self.identity_colour,
                "excluded_wells": list(self.excluded_wells),
                "stats_unit": self.stats_unit, "stats_test": self.stats_test, "rare_direction": self.rare_direction,
                "rare_strata": self.rare_strata,
                "qc_wells": self.qc_wells,
                "selected_sites": [list(s) for s in self.selected_sites], "thresholds": dict(self.thresholds)}

    def apply_config(self, config: dict, lost: list | None = None) -> None:
        """Take each recognised value from *config*; anything else keeps its default, and a key whose saved value, or
        part of it, is left behind is given to *lost*. An older form that is converted loses nothing."""
        fresh = NanowellState()
        lost = [] if lost is None else lost
        lost.extend(_refused(config))
        view = config.get("view")
        view = _RENAMED_VIEWS.get(view, view) if isinstance(view, str) else fresh.view
        self.view = view if view in VIEWS else fresh.view
        # A rule, or a named timepoint (``series_compute.baseline_at``) — kept even when this dataset has no such
        # timepoint, so the choice survives a restore made before the data is read; the figure then says why.
        self.baseline = config.get("baseline") if is_baseline(config.get("baseline")) else fresh.baseline
        self.axis = config.get("axis") if config.get("axis") in AXES else fresh.axis
        self.metric = config.get("metric") if config.get("metric") in METRIC_KEYS else fresh.metric
        for name in ("well", "timepoint", "control", "channel", "image_channel"):
            value = config.get(name)
            setattr(self, name, value if isinstance(value, str) else getattr(fresh, name))
        self.cohort = config.get("cohort") is True
        self.moving_centred = config.get("moving_centred") is True
        self.moving = clamp_window(config.get("moving"), self.moving_centred)
        self.baseline_moving = clamp_window(config.get("baseline_moving"))
        self.dist_style = style_or_default(config.get("dist_style"))
        self.violin_smooth = clamp_smooth(config.get("violin_smooth"))
        self.hist_bins = clamp_bins(config.get("hist_bins"))
        mode = config.get("identity_mode")
        self.identity_mode = mode if mode in IDENTITY_MODES else fresh.identity_mode
        colour = config.get("identity_colour")
        self.identity_colour = colour if colour in IDENTITY_COLOURS else fresh.identity_colour
        unit, test = config.get("stats_unit"), config.get("stats_test")
        self.stats_unit = unit if unit in STATS_UNITS else fresh.stats_unit
        self.stats_test = test if test in STATS_TESTS else fresh.stats_test
        self.rare_direction = _rare_from(config, fresh)
        self.rare_strata = _strata_from(config, fresh)
        self.qc_wells = config.get("qc_wells") if config.get("qc_wells") in QC_WELLS else fresh.qc_wells
        self.subset = _subset_from(config)
        self.saved_subsets = saved_from_config(config.get("saved_subsets"))
        wells = config.get("excluded_wells")
        self.excluded_wells = sorted({w for w in wells if isinstance(w, str) and w}) if isinstance(wells, list) else []
        count = config.get("extremes_n")
        self.extremes_n = (count if isinstance(count, int) and not isinstance(count, bool)
                           and 1 <= count <= EXTREMES_MAX_N else fresh.extremes_n)
        self.crop_cells = config.get("crop_cells") is True
        self.crop_metrics = config.get("crop_metrics") is not False
        self.popout_labels = config.get("popout_labels") is not False
        self.popout_tps_none = config.get("popout_tps_none") is True
        for name in ("popout_tps", "popout_channels"):
            items = config.get(name)
            setattr(self, name, [str(v) for v in items if isinstance(v, str)] if isinstance(items, list) else [])
        grid, cols = config.get("popout_grid"), config.get("popout_cols")
        self.popout_grid = grid if grid in POPOUT_GRIDS else fresh.popout_grid
        self.popout_cols = (cols if isinstance(cols, int) and not isinstance(cols, bool)
                            and 1 <= cols <= POPOUT_MAX_COLS else fresh.popout_cols)
        self.popout_rows = clamp_rows(config.get("popout_rows"))
        self.windows = _windows_from(config.get("windows"))
        self.gate_windows = _windows_from(config.get("gate_windows"))
        self.popout_source = _choice(config.get("popout_source"), POPOUT_SOURCES, fresh.popout_source)
        self.popout_layout = _choice(config.get("popout_layout"), POPOUT_LAYOUTS, fresh.popout_layout)
        self.composite_colour = _text(config.get("composite_colour"), fresh.composite_colour)
        self.composite_sort = _text(config.get("composite_sort"), fresh.composite_sort)
        self.composite_desc = config.get("composite_desc") is not False
        self.composite_label = _text(config.get("composite_label"), fresh.composite_label)
        self.display_ranges = _display_ranges_from(config.get("display_ranges"))
        tps = config.get("extremes_tps")
        self.extremes_tps = [str(tp) for tp in tps if isinstance(tp, str)] if isinstance(tps, list) else []
        self.layers = _layers_from(config)
        self.selected_sites = _sites_from(config)
        thresholds = config.get("thresholds")
        self.thresholds = {k: float(v) for k, v in (thresholds.items() if isinstance(thresholds, dict) else ())
                           if isinstance(k, str) and isinstance(v, (int, float)) and not isinstance(v, bool)
                           and math.isfinite(v)}


def _refused(config: dict) -> list[str]:
    """The keys of *config* that :meth:`NanowellState.apply_config` does not take whole."""
    def one_of(allowed):
        return lambda value: isinstance(value, str) and value in allowed

    def whole(value):
        return isinstance(value, int) and not isinstance(value, bool)

    def number(value):
        return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)

    def all_of(kind, test):
        return lambda value: isinstance(value, kind) and all(test(item) for item in value)

    def table(build):
        return lambda value: isinstance(value, dict) and len(build(value)) == len(value)

    def switch(value):
        return isinstance(value, bool)

    def text(value):
        return isinstance(value, str)

    def site(item):
        return (isinstance(item, (list, tuple)) and len(item) == 3 and isinstance(item[0], str)
                and all(whole(v) for v in item[1:]))

    takes = {
        "view": lambda value: one_of(VIEWS)(_RENAMED_VIEWS.get(value, value) if text(value) else value),
        "baseline": is_baseline, "axis": one_of(AXES), "metric": one_of(METRIC_KEYS),
        **dict.fromkeys(("well", "timepoint", "control", "channel", "image_channel", "composite_colour",
                         "composite_sort", "composite_label", "rare_strata", "rare_donor"), text),
        **dict.fromkeys(("cohort", "moving_centred", "composite_desc", "crop_cells", "crop_metrics", "popout_labels",
                         "popout_tps_none", "qc_montage", "qc_overlay"), switch),
        **dict.fromkeys(("moving", "baseline_moving", "popout_rows"), whole),
        **dict.fromkeys(("violin_smooth", "hist_bins", "start_min", "start_max"), number),
        "dist_style": lambda value: style_or_default(value) == value,
        "identity_mode": one_of(IDENTITY_MODES), "identity_colour": one_of(IDENTITY_COLOURS),
        "stats_unit": one_of(STATS_UNITS), "stats_test": one_of(STATS_TESTS),
        "rare_direction": one_of(RARE_DIRECTIONS), "qc_wells": one_of(QC_WELLS),
        "subset": lambda value: value == {} or restore_subset(value) != Subset() or not value.get("conditions"),
        "saved_subsets": table(saved_from_config),
        "excluded_wells": all_of(list, lambda w: isinstance(w, str) and bool(w)),
        "extremes_n": lambda value: whole(value) and 1 <= value <= EXTREMES_MAX_N,
        "popout_cols": lambda value: whole(value) and (1 <= value <= POPOUT_MAX_COLS or value == NanowellState.popout_cols),
        **dict.fromkeys(("popout_tps", "popout_channels", "extremes_tps"), all_of(list, text)),
        "popout_grid": one_of(POPOUT_GRIDS), "popout_source": one_of(POPOUT_SOURCES),
        "popout_layout": one_of(POPOUT_LAYOUTS),
        **dict.fromkeys(("windows", "gate_windows"), table(_windows_from)),
        "display_ranges": table(_display_ranges_from),
        "layers": lambda value: isinstance(value, dict) and all(
            ArrayLayers.from_config(value).to_config().get(k, v) == v for k, v in value.items() if v is not None),
        "selected_sites": all_of(list, site),
        "thresholds": lambda value: isinstance(value, dict) and all(number(v) for v in value.values()),
    }
    refused = []
    for key, value in config.items():
        if key not in takes or value is None:
            continue
        try:
            if takes[key](value):
                continue
        except (TypeError, ValueError, AttributeError, OverflowError, KeyError):
            pass
        refused.append(key)
    return refused


def _sites_from(config: dict) -> list:
    sites = []
    for item in config.get("selected_sites") or []:
        if (isinstance(item, (list, tuple)) and len(item) == 3 and isinstance(item[0], str)
                and all(isinstance(v, int) and not isinstance(v, bool) for v in item[1:])):
            sites.append([item[0], int(item[1]), int(item[2])])
    # One nanowell at a time (``controller._select``): a page saved while several could be selected opens on
    # the last of them.
    return sites[-1:]


def _windows_from(block) -> dict:
    """The saved Distribution windows, ``key -> DistributionWindow``; a block that is not a window is dropped, so a
    damaged one restores as no window rather than as half of one."""
    return {k: w for k, b in (block.items() if isinstance(block, dict) else ())
            if isinstance(k, str) and (w := DistributionWindow.from_config(b)) is not None}


def _text(value, fallback: str) -> str:
    """*value* when it is a string, else *fallback*: a stored choice whose meaning is checked where it is used."""
    return value if isinstance(value, str) else fallback


def _choice(value, allowed, default):
    """*value* when it is one of *allowed*, else *default*."""
    return value if value in allowed else default


def _display_ranges_from(block) -> dict:
    """The saved display ranges, each ``channel -> (low, high)`` of two finite numbers, the high above the low; any
    other entry is dropped, so a damaged block restores as Auto for that channel rather than as a range nobody set."""
    out = {}
    for key, pair in (block.items() if isinstance(block, dict) else ()):
        if not (isinstance(key, str) and isinstance(pair, (list, tuple)) and len(pair) == 2):
            continue
        if not all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in pair):
            continue
        if pair[1] > pair[0]:
            out[key] = (float(pair[0]), float(pair[1]))
    return out


def _subset_from(config: dict) -> Subset:
    """The saved *Subset* — or, from a block saved when the page had only *Starting cells*, that filter's bounds as a
    one-condition subset. A block that is not a subset, or a pair of bounds that is not a filter (a minimum above the
    maximum, a value that is not a whole number ≥ 0), restores as no subset: half a filter restored would be a
    different filter than the one saved.

    Only an empty block, a dataset with no saved settings, takes the default. Settings saved without a subset were
    saved while the page drew every nanowell, so they still do: the default must not change a figure already made."""
    if not config:
        return DEFAULT
    if "subset" in config:
        return restore_subset(config.get("subset"))
    lo, hi = config.get("start_min"), config.get("start_max")
    try:
        return Subset.starting(lo, hi)
    except ValueError:
        return Subset()


def _layers_from(config: dict) -> ArrayLayers:
    """The Array view's layers from a saved block — or, from a block saved on Array map or Array QC before there
    was one view, the layers that view drew, with Array QC's *Show: Montage / Overlay* boxes carried over."""
    if isinstance(config.get("layers"), dict):
        return ArrayLayers.from_config(config["layers"])
    if config.get("view") == "array_map":
        return ArrayLayers.preset("map")
    if config.get("view") == "array_qc":
        layers = ArrayLayers.preset("qc")
        if config.get("qc_montage") is False:
            layers.image = "off"
        if config.get("qc_overlay") is False:
            layers.tiles = layers.nanowells = False
        return layers
    return ArrayLayers()
