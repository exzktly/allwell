"""The contract between the MCP server and the All-Well worker.

One JSON object per line, UTF-8, over the worker's standard input and output. The worker first writes one :func:`hello`
line, then exactly one reply per request, in order::

    {"id": 7, "method": "draw_plot", "params": {...}}
    {"id": 7, "ok": true, "result": {...}}
    {"id": 7, "ok": false, "error": {"kind": "refused", "message": "...", "available": ["gfp"]}}

Both sides import this module and they run in different environments, so it uses the standard library only and Python
3.10 syntax. Params are checked here, strictly: an unknown key, a missing one or a wrong type is refused by name rather
than ignored, because a setting that was silently dropped comes back as a plausible picture of something else.

Names that only a dataset can settle (a well, a channel, a timepoint) are checked by the worker with :func:`need`, which
lists what is available so the agent can correct itself.
"""

from __future__ import annotations

import dataclasses
import json
import math
import types
import typing
from dataclasses import dataclass, field
from typing import Any, Literal

#: Raised when a param becomes required, goes, or changes its meaning. One that is added needs nothing: the hello carries
#: every name (:func:`param_names`), and a server that sends one the app does not know says so instead of starting.
PROTOCOL_VERSION = 1

#: The caller can fix it: a name that does not exist, too few replicates, a folder that is no dataset.
REFUSED = "refused"
#: All-Well raised. The message names the exception; the traceback is in the worker's log.
FAILED = "failed"

#: The plot tabs an agent can draw, by the names the app shows.
PlotKind = Literal["Bar Plots", "Line Graphs", "Distribution", "Scatter Plot", "Heat Map", "Response Curves"]
#: The tests of the Nanowells page's Statistics view (``statistics_compute.TESTS``).
NanowellTestName = Literal["rare", "welch", "student", "mannwhitney", "ks", "dunnett"]
#: What of the Nanowells page has settings to list: one entry for each picture or test an agent can ask it for.
NanowellKind = Literal["Nanowells", "Nanowell test", "Nanowell array", "Nanowell extremes", "Nanowell gallery"]
#: The views of the Multivariate page, and of the Spatial page, each a level with what it shows there.
MultivariateView = Literal["Dimension reduction", "Correlation", "Clustering", "Faceting"]
SpatialView = Literal["Cell map", "Nearest neighbour", "Ripley", "Colony map", "Colony size", "Colony distribution",
                      "Intra-colony map", "Radial profile", "Boundary vs interior", "Summary"]
#: The pages those two are of, as ``list_settings`` names them.
AnalysisPage = Literal["Multivariate", "Spatial"]
#: The views of the Tracking page, each with settings of its own.
TrackingKind = Literal["Tracking traces", "Tracking lineage", "Tracking divisions", "Tracking motility", "Tracking table"]
#: The views of it that are figures (``tracking.state.VIEWS`` without the table).
TrackingView = Literal["traces", "lineage", "divisions", "motility"]
#: What of the image pages has settings to list.
ImageKind = Literal["Image Table", "Image Table movie"]
#: The figures Batch Export makes, by the names its page gives its modes (``batch_export/_modes.py``).
BatchKind = Literal["Bar Plots", "Line Graphs", "Response Curves", "Scatter Plot (cells)", "Scatter Plot (aggregate)",
                    "Nanowells", "Segmentation (side views)"]
#: The same as pages to list the settings of: a figure of Batch Export has other settings than the plot of that name.
BatchPage = Literal["Batch Export: Bar Plots", "Batch Export: Line Graphs", "Batch Export: Response Curves",
                    "Batch Export: Scatter Plot (cells)", "Batch Export: Scatter Plot (aggregate)", "Batch Export: Nanowells",
                    "Batch Export: Segmentation (side views)"]
#: What settings can be listed of: a plot, the tests of ``compare_groups``, what ``CellRules`` holds, the Nanowells or
#: Tracking page, an image page, the Multivariate or Spatial page, or one of Batch Export's figures.
SettingsPage = Literal[PlotKind, "Statistics", "Cell Gating", "Quality filters", "Playground", NanowellKind, TrackingKind,
                       ImageKind, AnalysisPage, BatchPage]
ReplicateUnit = Literal["well", "field"]
Statistic = Literal["mean", "median", "fraction_on", "mean_all"]
#: Which timepoint a condition on a nanowell reads; ``first`` is the request's first timepoint.
NanowellAt = Literal["first", "earliest", "latest", "any", "every"]


class Refused(Exception):
    """A request that cannot be answered as asked, for a reason the caller can act on."""

    def __init__(self, message: str, available: list | None = None) -> None:
        super().__init__(message)
        self.available = available


def need(value, allowed, what: str) -> Any:
    """*value*, or a refusal that says what is allowed unless it is one of *allowed*."""
    allowed = list(allowed)
    if value not in allowed:
        raise Refused(f"Unknown {what} {value!r}. Available: {', '.join(map(str, allowed)) or 'none'}.", allowed)
    return value


def in_any_case(name: str, allowed) -> str | None:
    """The one of *allowed* that *name* is, whatever the case of either, or ``None``: the app writes GFP where its files
    are looked up by gfp."""
    wanted = name.strip().casefold()
    return next((a for a in allowed if a.casefold() == wanted), None)


@dataclass(frozen=True)
class Group:
    """Wells drawn or tested together under one name."""

    name: str
    wells: list[str]


@dataclass(frozen=True)
class OpenDataset:
    path: str


@dataclass(frozen=True)
class DescribeDataset:
    pass


@dataclass(frozen=True)
class ValidateDataset:
    path: str


@dataclass(frozen=True)
class RunErrors:
    path: str
    limit: int = 20


@dataclass(frozen=True)
class InspectInput:
    path: str


@dataclass(frozen=True)
class Gate:
    """A gate drawn on two measured values of a cell: a box, its edges inside."""

    name: str
    x: str
    y: str
    x_min: float
    x_max: float
    y_min: float
    y_max: float
    x_property: str = "Mean Intensity"
    y_property: str = "Mean Intensity"


@dataclass(frozen=True)
class CellRules:
    """Which cells count and which of them are ON, for one request. What is left out stays as the dataset has it.

    ``on_cutoffs``, ``spot_cutoffs``, ``spot_cutoffs_3d`` and ``inclusion_floors`` are ``{channel: number}``, a cell being ON
    (or counting at all) strictly above it; ``None`` for a number takes the channel's off, and an intensity or a ratio is then
    cut where All-Well starts it. ``on_cutoffs`` takes ratios too. ``gates_to_count`` and ``gates_to_be_on`` name saved scatter
    gates a cell has to lie in, and ``[]`` uses none. ``fields`` are the fields of view that count, ``[]`` all of them.
    ``gates_to_draw`` are gates for this request alone, each of which one of the two lists above has to name. ``quality`` is
    ``{name: value}`` for the quality filters, by the names ``list_settings`` gives for them.
    """

    on_cutoffs: dict = field(default_factory=dict)
    spot_cutoffs: dict = field(default_factory=dict)
    spot_cutoffs_3d: dict = field(default_factory=dict)
    inclusion_floors: dict = field(default_factory=dict)
    gates_to_count: list[str] | None = None
    gates_to_be_on: list[str] | None = None
    fields: list[str] | None = None
    gates_to_draw: list[Gate] = field(default_factory=list)
    quality: dict = field(default_factory=dict)


@dataclass(frozen=True)
class GateChange:
    """Another name or other edges for the saved gate ``name``. What is left out stays."""

    name: str
    new_name: str | None = None
    x_min: float | None = None
    x_max: float | None = None
    y_min: float | None = None
    y_max: float | None = None


@dataclass(frozen=True)
class SavedCellRules:
    """What a dataset has saved on Cell Gating, as its files hold it: ``save_cell_rules``' ``before`` and ``after``."""

    dataset: str
    gating: dict | None = None
    quality: dict | None = None


@dataclass(frozen=True)
class SaveCellRules:
    """Changes to the gates, cutoffs and quality filters saved with the dataset, all of them made or none.

    ``cells`` holds rules as a request gives them to one figure, saved here instead. ``restore`` is the ``before`` of an
    earlier answer, alone.
    """

    cells: CellRules | None = None
    add_gates: list[Gate] = field(default_factory=list)
    change_gates: list[GateChange] = field(default_factory=list)
    remove_gates: list[str] = field(default_factory=list)
    restore: SavedCellRules | None = None


@dataclass(frozen=True)
class Ratio:
    """A row of the Ratios page: *numerator / max(denominator, epsilon)* of two measures of two channels, cell by cell."""

    name: str
    numerator: str
    denominator: str
    numerator_metric: str = "mean_intensity"
    denominator_metric: str = "mean_intensity"
    epsilon: float = 0.0


@dataclass(frozen=True)
class RatioChange:
    """Another name or definition for the ratio ``name``. What is left out stays."""

    name: str
    new_name: str | None = None
    numerator: str | None = None
    denominator: str | None = None
    numerator_metric: str | None = None
    denominator_metric: str | None = None
    epsilon: float | None = None


@dataclass(frozen=True)
class SavedRatios:
    """A dataset's ratios as its file holds them, ``None`` for a file that has no such part: ``save_ratios``' ``before`` and ``after``."""

    dataset: str
    ratios: list[dict] | None


@dataclass(frozen=True)
class SaveRatios:
    """Changes to the ratios saved with the dataset, all of them made or none. ``restore`` is the ``before`` of an earlier answer, alone."""

    add: list[Ratio] = field(default_factory=list)
    change: list[RatioChange] = field(default_factory=list)
    remove: list[str] = field(default_factory=list)
    restore: SavedRatios | None = None


@dataclass(frozen=True)
class DrawPlot:
    """One figure. ``channel_y`` is Scatter Plot's second axis; ``variable`` is Response Curves' x axis.

    What is not given is what the plot's page shows when a person opens the dataset, and the answer states it. ``settings``
    is ``{name: value}`` for any of the plot's other settings, by the names ``list_settings`` gives. ``timepoint_h`` is one
    timepoint, under the name the other methods have for it, and goes into ``timepoints_h``. ``cells`` says which cells
    count, for this figure alone."""

    kind: PlotKind
    channel: str | None = None
    groups: list[Group] = field(default_factory=list)
    timepoints_h: list[float] = field(default_factory=list)
    replicate_unit: ReplicateUnit | None = None
    channel_y: str | None = None
    variable: str | None = None
    dpi: int = 80
    settings: dict = field(default_factory=dict)
    timepoint_h: float | None = None
    cells: CellRules | None = None

    def __post_init__(self) -> None:
        if self.timepoint_h is not None:
            if self.timepoints_h:
                raise Refused("Give either timepoint_h, for one timepoint, or timepoints_h, for several.")
            object.__setattr__(self, "timepoints_h", [self.timepoint_h])
            object.__setattr__(self, "timepoint_h", None)


@dataclass(frozen=True)
class DrawMultivariate:
    """One view of the Multivariate page, over the counted cells of the groups.

    ``features`` are measurements by their column or the name the page shows, or a whole family ("Intensity", "Shape",
    "Ratios"); Faceting takes one. ``all_timepoints`` pools the cells of every timepoint. Whatever is left out is as the page has it for
    the dataset: its saved view, features, timepoint and settings.
    ``settings`` is ``{name: value}`` for the page's other controls, by the names ``list_settings`` gives.
    """

    features: list[str] = field(default_factory=list)
    groups: list[Group] = field(default_factory=list)
    view: MultivariateView | None = None
    timepoint_h: float | None = None
    all_timepoints: bool = False
    settings: dict = field(default_factory=dict)
    cells: CellRules | None = None
    dpi: int = 80


@dataclass(frozen=True)
class DrawSpatial:
    """One view of the Spatial page, a panel a well. ``metric`` is the measurement coloured or compared, where the view has
    one. Every view but Summary, which draws them all, is of one timepoint. Whatever is left out is as the page has it."""

    groups: list[Group] = field(default_factory=list)
    view: SpatialView | None = None
    timepoint_h: float | None = None
    metric: str | None = None
    settings: dict = field(default_factory=dict)
    cells: CellRules | None = None
    dpi: int = 80


@dataclass(frozen=True)
class ListSettings:
    """The settings of one plot, of the tests or of the quality filters: their names by group, or with ``group`` everything about those of one group.

    They are read off the plot drawn on ``channel`` (``None``: the page's own) with ``settings`` in force, because
    what a plot offers can depend on both.
    """

    kind: SettingsPage
    group: str | None = None
    channel: str | None = None
    settings: dict = field(default_factory=dict)


@dataclass(frozen=True)
class CompareGroups:
    """``replicate_unit`` has no default: fields of one well are not independent samples, so the caller must choose.

    ``settings`` is ``{name: value}`` for the Statistics page's other controls, by the names ``list_settings`` gives.
    ``statistic`` ``mean`` is of the ON cells where there is a cutoff, ``mean_all`` of every counted cell.
    """

    groups: list[Group]
    channel: str
    timepoint_h: float
    test: str
    replicate_unit: ReplicateUnit
    statistic: Statistic = "mean"
    cells: CellRules | None = None
    settings: dict = field(default_factory=dict)


@dataclass(frozen=True)
class SuggestCutoff:
    """The ON cutoff that best separates two wells of known answer, by Cell Gating's optimizer. Nothing is saved.

    ``value_min`` and ``value_max`` left out span both wells' values. ``control`` and one of ``baseline_h`` and
    ``baseline_first`` (each well's own first timepoint) normalize the two wells' shares ON before they are compared.
    """

    channel: str
    positive_well: str
    negative_well: str
    timepoint_h: float | None = None
    value_min: float | None = None
    value_max: float | None = None
    specificity_weight: float = 1.0
    max_points: int = 20001
    control: str | None = None
    control_operator: Literal["ratio", "subtract"] = "ratio"
    baseline_h: float | None = None
    baseline_first: bool = False
    baseline_operator: Literal["ratio", "subtract"] = "ratio"
    order: Literal["ctrl_first", "t0_first"] = "ctrl_first"


@dataclass(frozen=True)
class NanowellCondition:
    """One test of a nanowell, by the names the Nanowells page's Subset editor uses.

    A numeric field takes ``ge``, ``le``, ``eq``, ``between`` or ``outside`` with ``a`` (and ``b``); a yes/no field takes
    ``yes`` or ``no``; ``owner``, ``identity`` and ``gate`` take ``in`` or ``not_in`` with ``values``. A field measured at
    every timepoint is read at the first timepoint unless ``at`` or ``at_timepoint_h`` says otherwise.
    """

    field: str
    op: str
    a: float | None = None
    b: float | None = None
    values: list[str] = field(default_factory=list)
    at: NanowellAt | None = None
    at_timepoint_h: float | None = None


@dataclass(frozen=True)
class NanowellRules:
    """Conditions added to the base rules (ring at most 21, more than 5 starting cells). They can only leave more
    nanowells out. ``lift_base_rules`` is the one way to get past the base rules, and the answer then says so."""

    conditions: list[NanowellCondition] = field(default_factory=list)
    match: Literal["all", "any"] = "all"
    lift_base_rules: bool = False
    #: Names of subsets saved on the Nanowells page, each added as a rule of its own.
    saved: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class DrawNanowells:
    """Each group's nanowells, well by well, in one metric. What is not given is what the Nanowells page shows when a person
    opens the dataset, and the answer states it. ``first_timepoint_h`` is the page's Baseline: where the starting cells are
    counted and what a fold change is measured from. ``settings`` is ``{name: value}`` for the page's other settings, by the
    names ``list_settings`` gives for the kind "Nanowells"."""

    groups: list[Group] = field(default_factory=list)
    metric: str | None = None
    channel: str | None = None
    timepoint_h: float | None = None
    first_timepoint_h: float | None = None
    axis: Literal["wells", "time"] | None = None
    style: Literal["auto", "beeswarm", "violin", "histogram"] | None = None
    responding_above: float | None = None
    rules: NanowellRules = field(default_factory=NanowellRules)
    dpi: int = 100
    settings: dict = field(default_factory=dict)


@dataclass(frozen=True)
class NanowellTest:
    """A test of the Nanowells page's Statistics view.

    What is not given is what the view shows when a person opens the dataset, and the answer states it. ``test`` ``"rare"``
    is Rare responders, the test chosen by a ``direction`` or a ``stratify_by``: ``control`` is a group (left out, the page's, else
    the one group whose name says it is a control), ``direction`` whether a responding nanowell is higher or lower than it,
    and ``stratify_by`` the sample variable whose values are each their own experiment (a donor, a patient, a batch:
    each value's groups against its own control, corrected on their own), or ``"none"``. The other tests need
    ``compare``: the groups, by one value a well, or single wells, by their nanowells. Their ``control`` is one of what is
    compared, or ``""`` for every pair."""

    groups: list[Group] = field(default_factory=list)
    metric: str | None = None
    test: NanowellTestName | None = None
    control: str | None = None
    direction: Literal["higher", "lower"] | None = None
    compare: Literal["groups", "wells"] | None = None
    channel: str | None = None
    timepoint_h: float | None = None
    first_timepoint_h: float | None = None
    stratify_by: str | None = None
    rules: NanowellRules = field(default_factory=NanowellRules)
    dpi: int = 110
    settings: dict = field(default_factory=dict)


@dataclass(frozen=True)
class NanowellAddress:
    """One nanowell: its well, and its place in the array as the Nanowells page writes it, ``q,r``."""

    well: str
    q: int
    r: int


@dataclass(frozen=True)
class NanowellImage:
    """Nanowells by their addresses, each cut out of one channel's images. ``timepoints_h`` empty is every timepoint.
    ``rules`` and ``first_timepoint_h`` decide nothing about the picture: the answer says whether each nanowell passes."""

    nanowells: list[NanowellAddress]
    channel: str
    timepoints_h: list[float] = field(default_factory=list)
    marks: bool = True
    panel_px: int = 240
    #: The brightness window of every panel, in the image's own units. ``None`` is the page's: the Display range saved for the
    #: channel, else the 1st and 99th percentile.
    window_low: float | None = None
    window_high: float | None = None
    saved_window: bool = False
    first_timepoint_h: float | None = None
    rules: NanowellRules = field(default_factory=NanowellRules)
    #: More channels of the same nanowells, a row each; and the plane, or projection, of a Z stack.
    more_channels: list[str] = field(default_factory=list)
    plane: int | None = None
    projection: Literal["max", "mean"] | None = None
    #: Write each nanowell's measurements under its panel; draw its cells in the colors of the dataset's size classes.
    values: bool = False
    size_classes: bool = False
    #: Panels in a row; ``None`` as many as fit.
    columns: int | None = None


@dataclass(frozen=True)
class ArrayPlace:
    """A nanowell's place in its well's array, ``q,r``."""

    q: int
    r: int


@dataclass(frozen=True)
class NanowellView:
    """A picture the Nanowells page makes of many nanowells: ``well``'s array at one timepoint, its largest and smallest fold
    changes, or the nanowells of ``groups`` whose ``metric`` lies from ``value_low`` to ``value_high``.

    ``timepoints_h`` are the columns of crops. The brightness is ``window_low`` to ``window_high``, else the
    Display range saved on the page, which ``saved_window`` insists on, else taken from the picture itself. What else is not
    given is as the page opens on the dataset.
    """

    view: Literal["array", "extremes", "gallery"]
    metric: str | None = None
    well: str | None = None
    groups: list[Group] = field(default_factory=list)
    channel: str | None = None
    timepoint_h: float | None = None
    first_timepoint_h: float | None = None
    image_channel: str | None = None
    timepoints_h: list[float] = field(default_factory=list)
    value_low: float | None = None
    value_high: float | None = None
    page: int = 1
    center_on: ArrayPlace | None = None
    plane: int | None = None
    projection: Literal["max", "mean"] | None = None
    window_low: float | None = None
    window_high: float | None = None
    saved_window: bool = False
    rules: NanowellRules = field(default_factory=NanowellRules)
    dpi: int = 110
    settings: dict = field(default_factory=dict)


#: The classes of the Nanowells page's *QC* view that need a look, by its own names (``qc_compute``).
NanowellProblem = Literal["not_addressed", "contradicted", "sources_disagree", "inconclusive", "partial", "not_located",
                          "anchor_waiting"]


@dataclass(frozen=True)
class RunRecord:
    """What Home's *Pipeline Info* page says of the run that measured the dataset. ``parameters``: these alone, in full."""

    parameters: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class NanowellFiducials:
    """Where the run found the central square at each timepoint, and what it counted addresses from. No wells: all."""

    wells: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class NanowellProblems:
    """The timepoints the Nanowells page's *QC* view says need a look, and the anchors that are set. Empty lists: all."""

    wells: list[str] = field(default_factory=list)
    problems: list[NanowellProblem] = field(default_factory=list)


@dataclass(frozen=True)
class ListFiles:
    """What a folder or a .zip archive holds, or what an image file is."""

    path: str
    pattern: str | None = None


@dataclass(frozen=True)
class ImageMark:
    """Something drawn over an image, at ``x``, ``y`` in the panel's ``unit``, or on the nanowell named ``at``."""

    kind: Literal["circle", "box", "cross", "arrow", "line", "text"] = "circle"
    x: float | None = None
    y: float | None = None
    x2: float | None = None
    y2: float | None = None
    radius: float | None = None
    at: str | None = None
    label: str | None = None
    color: str = "yellow"


@dataclass(frozen=True)
class ImagePanel:
    """One image: a ``file`` (or ``member`` of one that is an archive), a field of the open dataset, or a well's ``montage``."""

    file: str | None = None
    member: str | None = None
    page: int = 1
    well: str | None = None
    timepoint_h: float | None = None
    fov: str | None = None
    channel: str | None = None
    stage: Literal["corrected", "raw"] = "raw"
    plane: int | None = None
    montage: bool = False
    unit: Literal["px", "um"] = "px"
    region: list[float] | None = None
    window_low: float | None = None
    window_high: float | None = None
    gamma: float = 1.0
    smooth_px: float | None = None
    invert: bool = False
    color: str | None = None
    title: str | None = None
    marks: list[ImageMark] = field(default_factory=list)


@dataclass(frozen=True)
class EditImage:
    """Images side by side with changes and marks, shown. Nothing is written."""

    panels: list[ImagePanel]
    columns: int | None = None
    max_px: int = 1200


@dataclass(frozen=True)
class SaveImage:
    """What ``EditImage`` shows for the same ``panels``, written to the new file ``destination``. No original is changed."""

    panels: list[ImagePanel]
    destination: str
    columns: int | None = None


@dataclass(frozen=True)
class NanowellAnchorView:
    """One well's stitched image at one timepoint with nothing drawn on it, for finding the central square by its shape.

    It shows the middle of the stitched image, ``across`` nanowells wide, or as much round ``center_x_um``, ``center_y_um`` or
    the nanowell called ``center_on``. ``names`` writes a neutral name beside every place a nanowell can be."""

    well: str
    timepoint_h: float
    across: float | None = None
    center_on: str | None = None
    center_x_um: float | None = None
    center_y_um: float | None = None
    names: bool = False
    picture_from: Literal["montage", "tiles"] = "montage"


@dataclass(frozen=True)
class SavedAnchor:
    """The anchor of one well at one timepoint: ``set_nanowell_anchor``'s ``before`` and ``after``. No position: none is set."""

    dataset: str
    well: str
    timepoint: str
    x_um: float | None
    y_um: float | None
    set_by: Literal["person", "agent"] | None


@dataclass(frozen=True)
class SetNanowellAnchor:
    """Say where a well's central square is at one timepoint: at the nanowell ``name`` of ``nanowell_anchor_view``'s
    picture, or at a point. ``clear`` takes the anchor away, and ``restore`` puts an earlier answer's ``before`` back."""

    well: str | None = None
    timepoint_h: float | None = None
    name: str | None = None
    x_um: float | None = None
    y_um: float | None = None
    clear: bool = False
    replace_the_persons: bool = False
    restore: SavedAnchor | None = None


@dataclass(frozen=True)
class QcTriage:
    """Home's *QC Triage* table. No ``wells``: every row."""

    wells: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class NanowellTestDesign:
    """Whether :class:`NanowellTest` could detect anything, from the well counts alone."""

    control_wells: int
    treatment_wells: list[int]


@dataclass(frozen=True)
class FieldImage:
    well: str
    fov: str
    timepoint_h: float
    channel: str
    outlines: bool = True
    max_px: int = 800
    #: Which image: the run's saved one, background and flat-field corrected, or the camera's own.
    stage: Literal["corrected", "raw"] = "corrected"
    #: The brightness window, in the image's own units. ``None`` is the image's own lowest or highest value.
    window_low: float | None = None
    window_high: float | None = None
    #: One plane of a Z stack, by the number the app shows (from 1), or a projection. Neither is the image as measured.
    plane: int | None = None
    projection: Literal["max", "mean"] | None = None


@dataclass(frozen=True)
class SmfishImage:
    """One field on the smFISH page, with its spots counted. ``None`` is what the page has when it is opened."""

    well: str
    fov: str | None = None
    timepoint_h: float | None = None
    channel: str | None = None
    threshold: float | None = None
    #: The page's picture, or its *This frame CDF*.
    show: Literal["image", "cdf"] = "image"
    overlays: bool = True
    window_low: float | None = None
    window_high: float | None = None
    #: A plane, by the number the app shows, or a projection of the channel's raw input: the page counts no spots there.
    plane: int | None = None
    projection: Literal["max", "mean"] | None = None
    #: ``[left, top, right, bottom]`` in image pixels, as the page's zoom. The counts are the whole field's.
    crop: list[int] | None = None
    dpi: int = 120


@dataclass(frozen=True)
class VolumeImage:
    """A still of the 3-D view: one field's Z stack from one side. The angles left out are those the window opens at."""

    well: str
    fov: str
    timepoint_h: float
    channel: str
    show: Literal["image", "masks", "both"] = "both"
    stretch: Literal[1, 2, 4, 8] = 1
    azimuth: float = 30.0
    elevation: float = 30.0
    #: Both or neither. ``None``: the channel's saved display range, else the stack's own.
    window_low: float | None = None
    window_high: float | None = None


@dataclass(frozen=True)
class SaveSpotCounts:
    """The smFISH page's *Apply global threshold*: every well's cells counted again at *threshold*, in its own table.
    ``approved`` and ``plan_id`` are as in :class:`RequestNode`."""

    channel: str
    threshold: float
    plan_id: str | None = None
    approved: bool = False


@dataclass(frozen=True)
class GridChannel:
    """One channel of a grid of images, and how it is shown. ``None`` is what the saved Image Table has for it, or the page's own start."""

    channel: str
    #: The run's corrected image, the camera's own, every cell as a white shape, or only the cells that are ON.
    show: Literal["corrected", "raw", "mask", "threshold"] | None = None
    #: The brightness window of every image of this channel. With one side given, each image has its own value for the other.
    window_low: float | None = None
    window_high: float | None = None
    #: ``True`` gives each image its own lowest and highest value. ``False`` takes a saved window off, for one over all images.
    window_per_cell: bool | None = None
    #: The color map, by the page's name.
    colors: str | None = None
    log: bool | None = None
    outlines: bool | None = None
    #: With ``mask`` or ``threshold``: every measured cell in a color of its own.
    color_each_cell: bool | None = None
    #: A nanowell fold change's map only: the middle color is "no change".
    centre_on_no_change: bool | None = None


GridAxis = Literal["well", "timepoint", "field", "channel"]


@dataclass(frozen=True)
class ImageGrid:
    """Many images as one picture, laid out as the Image Table lays them out.

    What is left out is as the page was last saved in this dataset. Without a saved page the wells and channels have to be
    named, a timepoint left out is the last one and a field the first one, as on a page that is new. ``rows`` and
    ``columns`` each take one of well, timepoint and field, and the channels inside it; what is on neither has one value.
    """

    wells: list[str] = field(default_factory=list)
    channels: list[GridChannel] = field(default_factory=list)
    timepoints_h: list[float] = field(default_factory=list)
    fovs: list[str] = field(default_factory=list)
    rows: list[GridAxis] = field(default_factory=list)
    columns: list[GridAxis] = field(default_factory=list)
    #: Fold the columns into bands of this many.
    columns_per_band: int | None = None
    #: The channels blended into one image.
    overlay: bool | None = None
    #: Each well at its place on the plate: its letter down and its number across, or turned.
    plate: Literal["upright", "turned"] | None = None
    #: ``[left, top, right, bottom]`` in image pixels: the same part of every image. ``[]`` takes a saved crop off.
    crop: list[int] | None = None
    plane: int | None = None
    #: ``measured`` takes a saved plane off.
    projection: Literal["measured", "max", "mean"] | None = None
    max_px: int = 1600
    settings: dict = field(default_factory=dict)


@dataclass(frozen=True)
class ImageMovie(ImageGrid):
    """A grid of images played over its timepoints into a new file. ``max_px`` is of a picture alone."""

    destination: str = field(kw_only=True)


@dataclass(frozen=True)
class CellAddress:
    """One measured cell at one timepoint."""

    well: str
    fov: str
    timepoint_h: float
    cell: int


@dataclass(frozen=True)
class CellChannel:
    """One channel of ``CellImages``. The Cell Browser starts on the raw image, each cell stretched on its own."""

    channel: str
    show: Literal["corrected", "raw"] = "raw"
    #: One window for every cell, both ends or neither.
    window_low: float | None = None
    window_high: float | None = None
    colors: str | None = None


@dataclass(frozen=True)
class CellRange:
    """Cells whose *property* is between two values, either of which can be left out."""

    property: str
    low: float | None = None
    high: float | None = None


@dataclass(frozen=True)
class CellSort:
    """One key of an order of cells: a property and which end comes first."""

    property: str
    highest_first: bool = True


@dataclass(frozen=True)
class ReadCells:
    """Rows of the measurement tables, as the *Review CSV* page lists them. Empty lists: all. ``columns`` empty: the usual few."""

    wells: list[str] = field(default_factory=list)
    timepoints_h: list[float] = field(default_factory=list)
    fovs: list[str] = field(default_factory=list)
    where: list[CellRange] = field(default_factory=list)
    columns: list[str] = field(default_factory=list)
    #: One column, or keys in order: a later key orders the rows that the earlier ones tie. See ``sort_keys``.
    sort_by: str | list[CellSort] | None = None
    #: Of ``sort_by`` as one column. A list says it for each key.
    highest_first: bool = True
    counted_only: bool = False
    count: int = 50
    skip: int = 0


@dataclass(frozen=True)
class CellImages:
    """Single cells cut out of their images, in one picture, with their values.

    The cells are one of: those of ``wells`` that fit ``where``, in the order of ``sort_by``; the ones named in ``cells``;
    those of a saved list; or one cell at every timepoint of its track (``follow``).
    """

    #: Left out: every channel, as on the page.
    channels: list[CellChannel] = field(default_factory=list)
    wells: list[str] = field(default_factory=list)
    timepoints_h: list[float] = field(default_factory=list)
    fovs: list[str] = field(default_factory=list)
    where: list[CellRange] = field(default_factory=list)
    #: One property, or keys in order, as for ``ReadCells``.
    sort_by: str | list[CellSort] | None = None
    highest_first: bool = True
    #: Only the cells that count in the dataset's results. The page shows the others too.
    counted_only: bool = False
    cells: list[CellAddress] = field(default_factory=list)
    saved_list: str | None = None
    follow: CellAddress | None = None
    #: Properties to give of each cell, beside those it was found by.
    values: list[str] = field(default_factory=list)
    #: Left out: the 50 that the page shows at once, or as many of them as fit.
    count: int | None = None
    #: How many of the cells to pass over, to see the next ones.
    skip: int = 0
    outlines: bool = True
    #: ``planes`` and ``side view`` are of a dataset whose cells were measured through their whole depth.
    tile_shows: Literal["centre plane", "planes", "side view"] = "centre plane"
    max_px: int = 1200


def sort_keys(sort_by: str | list[CellSort] | None, highest_first: bool) -> list[CellSort]:
    """What ``sort_by`` and ``highest_first`` of ``ReadCells`` and ``CellImages`` ask for, as keys in order."""
    if isinstance(sort_by, list):
        if not highest_first:
            raise Refused("highest_first says how one sort_by column orders the cells. In a list each key has its own.")
        return list(sort_by)
    return [] if sort_by is None else [CellSort(sort_by, highest_first)]


@dataclass(frozen=True)
class ReadCellLists:
    """The dataset's saved lists of cells, or the cells of the one that is named."""

    name: str | None = None
    count: int = 200
    skip: int = 0


@dataclass(frozen=True)
class ChangedCellList:
    """What undoes one ``save_cell_list``: the list as it stood without its cells, and the cells to put back and take out.

    ``saved`` is the list's own row of the file, ``None`` for a list that the change made. Meant to be passed back unchanged.
    """

    dataset: str
    name: str
    place: int
    saved: dict | None
    #: How many cells the list had after the change: another number says that it was changed again.
    cells_left: int
    put_back: list[list[str]]
    take_out: list[list[str]]


@dataclass(frozen=True)
class SaveCellList:
    """Cells to put on a saved list and to take off it. A name that is not there makes a new list."""

    name: str | None = None
    add: list[CellAddress] = field(default_factory=list)
    remove: list[CellAddress] = field(default_factory=list)
    #: What a new list says of itself.
    note: str = ""
    restore: ChangedCellList | None = None


@dataclass(frozen=True)
class TrySegmentation:
    """The Playground page's *Segment*, on one frame. Whatever is ``None`` is as the page has it when it is opened."""

    well: str | None = None
    fov: str | None = None
    timepoint_h: float | None = None
    channel: str | None = None
    #: One image file in place of a frame of the dataset; no dataset need be open. The page's *Open image…*.
    image: str | None = None
    #: How cells are found, by a run's own name. The page has one method; a run's others are refused by name.
    method: str = "stardist_nuclei"
    #: ``{name: value}`` for the page's other controls, by the names ``list_settings`` gives.
    settings: dict = field(default_factory=dict)
    max_px: int = 800
    #: The job an earlier answer to this same request named.
    job_id: str | None = None


@dataclass(frozen=True)
class ConversionSettings:
    """How files become a dataset, by the names the converters' own ``ConversionParams`` use.

    One set for every format (``datasets/agent_conversion.py``): a setting its format has no use for is refused by name.
    ``None`` is "nobody has said". Where the app's form starts from a value a person can see and correct, here it is a
    question back (``needs_an_answer``), because an agent would otherwise carry the starting value through unseen.
    """

    #: Where each image's well comes from: the files' own scene names, or the order they were taken in over a grid.
    well_source: Literal["file", "grid"] = "file"
    grid_rows: int | None = None
    grid_cols: int | None = None
    origin: str | None = None
    direction: Literal["row", "col"] | None = None
    serpentine: bool | None = None
    fovs_per_well: int | None = None
    timepoint_stride: int = 1
    timepoint_subset: list[str] = field(default_factory=list)
    z_import: Literal["kept", "max_projection"] | None = None
    z_plane_stride: int = 1
    z_plane_indices: list[int] = field(default_factory=list)
    experiment: str = ""
    well_subset: list[str] = field(default_factory=list)
    workers: int = 0
    use_folder: bool | None = None
    #: What the source is, where its files alone do not say.
    format: Literal["czi", "nd2", "ome_tiff", "loose_images"] | None = None
    #: OME-TIFF only: how a file that is one long sequence of frames divides into fields and timepoints.
    frame_order: Literal["single", "pos_in_time", "time_in_pos"] | None = None
    #: OME-TIFF only: the wells in the order they were imaged, in place of a grid.
    well_order: list[str] = field(default_factory=list)
    #: OME-TIFF only: mirror the stage coordinates from which a layout is suggested. They change the suggestion alone.
    flip_x: bool = False
    flip_y: bool = False
    #: Loose images only: what each part of a file's name is, and what parts them.
    filename_schema: str | None = None
    filename_separator: str | None = None
    #: Loose images only: go on without the images whose names give no well.
    leave_out_unmatched: bool | None = None


@dataclass(frozen=True)
class PlanConversion:
    """What converting *source*, a file or a folder, into *destination* would do. Writes neither."""

    source: str
    destination: str
    settings: ConversionSettings = field(default_factory=ConversionSettings)


@dataclass(frozen=True)
class ListConversionSettings:
    """What can be set of a conversion of *source*, with *settings* in force: no destination is needed for it."""

    source: str
    settings: ConversionSettings = field(default_factory=ConversionSettings)


@dataclass(frozen=True)
class StartConversion:
    """The plan's own inputs and the ``plan_id`` it answered with.

    ``approved`` is the MCP server's word that the person was shown this plan and said yes. Without it the worker makes
    every check, answers with the plan and starts nothing, which is how the server learns what to show. No tool offers
    it, so an agent cannot set it.
    """

    source: str
    destination: str
    plan_id: str
    settings: ConversionSettings = field(default_factory=ConversionSettings)
    approved: bool = False


@dataclass(frozen=True)
class PlanConcatenate:
    """What joining *dataset2* after *dataset1* in time, in a new dataset at *destination*, would do. Writes neither.

    *gap* is the time from the last timepoint of the first to the first of the second, as a person writes it ("24h",
    "1d 6h"). With *in_place* and no destination, dataset 2's images are added to dataset 1's own raw archives instead.
    """

    dataset1: str
    dataset2: str
    destination: str | None = None
    gap: str | None = None
    in_place: bool = False
    #: Jobs still making one of the datasets named above. This waits for them.
    after_jobs: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class PlanSubset:
    """What copying part of the dataset at *source* into *destination* would do. ``None`` keeps all of that kind.

    With *in_place* and no destination, what is not kept is deleted from the source's own raw archives instead. With nothing
    chosen as well, it goes on with such an edit that was interrupted.
    """

    source: str
    destination: str | None = None
    wells: list[str] | None = None
    timepoints: list[str] | None = None
    fovs: list[str] | None = None
    #: These two only for a dataset that is not analysed.
    channels: list[str] | None = None
    z_plane_indices: list[int] | None = None
    #: How the images of a dataset that is not analysed are named, where nothing in it says so.
    filename_schema: str | None = None
    filename_separator: str | None = None
    in_place: bool = False
    #: Jobs still making one of the datasets named above. This waits for them.
    after_jobs: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class PlanMergePlates:
    """What putting the wells of two analysed datasets on one plate at *destination* would do.

    *dataset2_first_well* is where the top left corner of dataset 2's wells goes. ``None`` leaves them where they are.
    """

    dataset1: str
    dataset2: str
    destination: str
    dataset2_first_well: str | None = None
    #: Jobs still making one of the datasets named above. This waits for them.
    after_jobs: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class PlanRepair:
    """What Validate finds in the dataset at *path*, and which of it All-Well can put right."""

    path: str


@dataclass(frozen=True)
class PlanUndoAddition:
    """What undoing an addition in place that did not finish would do to the dataset at *path*."""

    path: str


@dataclass(frozen=True)
class StartDatasetChange:
    """The ``plan_id`` one of the five requests above answered with, which stands for the whole request.

    ``approved`` is what it is in :class:`StartConversion`.
    """

    plan_id: str
    approved: bool = False


@dataclass(frozen=True)
class RunSettings:
    """What the person said about how a plate is to be analysed. ``None`` is "nobody has said".

    What is left out is read from the dataset where it is written there, is a question back (``needs_an_answer``) where
    only the person knows it, and is All-Well's own default otherwise. The answer says which of the three each setting is.
    """

    #: The settings the Sample Data page suggests for the dataset, which is one it made. They are whole: only *wells* goes
    #: with them.
    sample_settings: bool = False
    #: ``nanowell``: every well holds an array of nanowells, whose cells are counted on the phase image.
    plate: Literal["ordinary", "nanowell"] | None = None
    nanowell_format: Literal["100um", "50um", "custom"] | None = None
    #: The channel cells are found in: a nuclear or cell stain, or the phase image where cells are found label-free.
    segmentation_channel: str | None = None
    #: The channels measured. ``None`` is every channel besides the segmentation channel.
    channels: list[str] | None = None
    segmentation_method: Literal["stardist_nuclei", "stardist_seeded_watershed_cell", "cellpose", "cellpose_labelfree",
                                 "classical_threshold"] | None = None
    cytoplasm_channel: str | None = None
    min_nucleus_area_px: int | None = None
    nucleus_diameter_um: float | None = None
    cell_diameter_px: float | None = None
    #: The nanowell count's own size of a cell.
    cell_diameter_um: float | None = None
    #: The wells to analyse. ``None`` is all of them.
    wells: list[str] | None = None
    #: Wells the person confirmed hold no cells. An empty list: they said there is none.
    blank_wells: list[str] | None = None
    z_handling: Literal["max", "mean", "best_focus", "plane", "volume"] | None = None
    #: The four that place a nanowell plate's tiles where its acquisition record does not.
    tile_grid: str | None = None
    scan_order: str | None = None
    tile_overlap_percent: float | None = None
    pixel_size_um: float | None = None
    #: How the file names are read, where All-Well reads them wrongly by itself. Not with ``after_job``.
    filename_schema: str | None = None
    filename_separator: str | None = None
    #: ``{name: value}`` for every other setting of the Analyze form, by the names ``list_run_settings`` gives.
    other: dict = field(default_factory=dict)


@dataclass(frozen=True)
class ListRunSettings:
    """The settings ``RunSettings.other`` takes, as :class:`ListSettings` lists a plot's: their names by group, or with
    *group* everything about those of one group. They are read with the rest of the request in force, as in :class:`PlanRun`.
    """

    path: str | None = None
    after_job: str | None = None
    settings: RunSettings = field(default_factory=RunSettings)
    run_on: str | None = None
    replace: bool = False
    group: str | None = None


@dataclass(frozen=True)
class PlanRun:
    """What analysing a dataset would do. Writes nothing in it.

    The dataset is *path*, or what the job *after_job* makes. *run_on* is a saved connection's name or
    ``this computer``. *replace* analyses wells again whose results are there and finished. *rerun_for_anchors* is the
    Nanowells page's *Re-run anchored wells…*: the last run's settings, over the wells whose anchors no run has used yet.
    *keep_node*: a run on a Slurm connection asks for a node that is kept when the run ends, or fails (:class:`RequestNode`), and
    goes to it. ``None`` is as the connection is set, which is yes until the person turns it off.
    """

    path: str | None = None
    after_job: str | None = None
    settings: RunSettings = field(default_factory=RunSettings)
    run_on: str | None = None
    replace: bool = False
    rerun_for_anchors: bool = False
    keep_node: bool | None = None


@dataclass(frozen=True)
class StartRun:
    """The plan's own inputs and the ``plan_id`` it answered with. ``approved`` is as in :class:`StartConversion`."""

    plan_id: str
    path: str | None = None
    after_job: str | None = None
    settings: RunSettings = field(default_factory=RunSettings)
    run_on: str | None = None
    replace: bool = False
    rerun_for_anchors: bool = False
    keep_node: bool | None = None
    approved: bool = False


@dataclass(frozen=True)
class ListRunTargets:
    """Where a run can go: this computer, and the connections the person has saved."""


@dataclass(frozen=True)
class JobStatus:
    """A job is any long piece of work a start method began. It runs in a process of its own (``agent/jobs.py``).

    Without a *job_id* the answer lists the jobs there are. Waiting for one to end is the MCP server's, which asks this
    again and again, so that no request holds the worker meanwhile. *show_window* opens a run's window for the person
    (``agent/run_windows.py``).
    """

    job_id: str | None = None
    show_window: bool = False


@dataclass(frozen=True)
class StopJob:
    """``force`` ends a job that was asked to stop and did not."""

    job_id: str
    force: bool = False


@dataclass(frozen=True)
class SuspendJob:
    """End an analysis with its work in order, to go on another time. No other kind of job can be."""

    job_id: str


@dataclass(frozen=True)
class PlanResume:
    """What going on with the unfinished run of the dataset in *path* would do, whoever began it: the one the Analyze page
    offers to resume. The answer is :class:`PlanRun`'s, with the arguments of the :class:`StartRun` that does it."""

    path: str


@dataclass(frozen=True)
class TestConnection:
    """One of Manage Remotes' tests of a saved connection. ``ssh`` answers; the other two begin a job."""

    __test__ = False            # no test of pytest's

    run_on: str
    test: Literal["ssh", "scheduler", "node"] = "ssh"


@dataclass(frozen=True)
class HostStorage:
    """What All-Well keeps on a saved connection's host."""

    run_on: str


@dataclass(frozen=True)
class DeleteStorage:
    """Delete these folders of it, by the names :class:`HostStorage` gives. ``approved`` and ``plan_id`` are as in
    :class:`RequestNode`."""

    run_on: str
    folders: list[str]
    plan_id: str | None = None
    approved: bool = False


@dataclass(frozen=True)
class NodeStatus:
    """The node a saved connection's host keeps between runs, whoever asked for it."""

    run_on: str


@dataclass(frozen=True)
class RequestNode:
    """Ask a connection's scheduler for a node and keep it. ``approved`` is as in :class:`StartConversion`, and ``plan_id`` the
    one the answer without it had."""

    run_on: str
    plan_id: str | None = None
    approved: bool = False


@dataclass(frozen=True)
class ReleaseNode:
    """Give back the node the job of :class:`RequestNode` keeps."""

    job_id: str


@dataclass(frozen=True)
class ListJobs:
    """The agent's own jobs, in the order they stand, and the person's Job Queue, which is only read."""


@dataclass(frozen=True)
class MoveJob:
    """Put a job that waits ahead of *before*, or last."""

    job_id: str
    before: str | None = None


@dataclass(frozen=True)
class ListRecipes:
    """The recipes the person saved in All-Well, and those the agent saved."""


@dataclass(frozen=True)
class ReadRecipe:
    name: str


@dataclass(frozen=True)
class SaveRecipe:
    """Keep the chain *job_id* belongs to as a recipe of the agent's own."""

    name: str
    job_id: str


@dataclass(frozen=True)
class PlanRecipe:
    """What the recipe would do with *source*, the file or folder it is applied to."""

    name: str
    source: str


@dataclass(frozen=True)
class StartRecipe:
    """Begin every step, as :class:`PlanRecipe` planned them, or those before the first one in place. Without *approved* it
    answers with the checked plan."""

    plan_id: str
    approved: bool = False


@dataclass(frozen=True)
class ContinueRecipe:
    """The step in place that the recipe *run_id* has stopped before, planned from the files there are. With *approved*, and
    the *plan_id* of the plan the person was shown, begin it and the steps after it, up to the next one in place."""

    run_id: str
    plan_id: str | None = None
    approved: bool = False


@dataclass(frozen=True)
class PlanWatch:
    """Wait until *folder* stops changing, and then do what is said here to it, once.

    That is *recipe*, or a conversion into *destination* and, with *analyse*, a run on what it makes. How to watch is what
    the recipe says, or else the Watch folder page's own, where it is left out."""

    folder: str
    recipe: str | None = None
    destination: str | None = None
    convert: ConversionSettings = field(default_factory=ConversionSettings)
    analyse: RunSettings | None = None
    run_on: str | None = None
    #: No file may have changed for this long.
    quiet_minutes: float | None = None
    #: What is in the folder now is not taken for the acquisition that is waited for.
    require_change: bool | None = None
    #: ``None`` waits for as long as it takes.
    give_up_hours: float | None = None


@dataclass(frozen=True)
class StartWatch:
    """Begin the watch, as :class:`PlanWatch` planned it. *approved* covers what it will start. Without it, the checked plan."""

    plan_id: str
    approved: bool = False


@dataclass(frozen=True)
class ListSamples:
    """The Sample Data page's catalogue, and which of it is on this computer."""


@dataclass(frozen=True)
class PlanSample:
    """What making the dataset of *sample* (its id in the catalogue) in *destination* would download and write. Does neither."""

    sample: str
    destination: str


@dataclass(frozen=True)
class StartSample:
    """Download and make it, as :class:`PlanSample` planned it. ``approved`` is as in :class:`StartConversion`."""

    plan_id: str
    approved: bool = False


@dataclass(frozen=True)
class RenameGroup:
    """Also for a sample variable."""

    name: str
    new_name: str


@dataclass(frozen=True)
class ReadPlateMap:
    """A plate map file to understand, with a dataset open or without.

    The last three answer a question an earlier reading came back with: ``leave_out`` names variables that only label the
    wells, ``decimal_mark`` says what the comma in ``1,000`` is, and ``rename`` gives a variable the name the person said.
    """

    path: str
    sheet: str | None = None
    leave_out: list[str] = field(default_factory=list)
    decimal_mark: Literal[".", ","] | None = None
    rename: list[RenameGroup] = field(default_factory=list)
    #: Whether wells that seem to hold no cells are put in the groups too.
    blanks_in_groups: bool = False


@dataclass(frozen=True)
class ExportReport:
    """Saved plots written to one PDF at *destination*. ``plots`` holds ids ``describe_dataset`` lists; empty means all.

    ``approved`` is the MCP server's word that the person said yes to writing over the earlier report that is there.
    A request to ``replace`` without it writes nothing, and answers with what would be replaced. No tool offers it.
    """

    destination: str
    plots: list[str] = field(default_factory=list)
    title: str = ""
    replace: bool = False
    approved: bool = False


@dataclass(frozen=True)
class FigureGroups:
    """One figure of a batch, drawn of several groups together."""

    name: str
    groups: list[str]


@dataclass(frozen=True)
class BatchExport:
    """Many figures of the open dataset in one go, by Batch Export's own runs: for each of ``kinds`` and ``channels``, one
    figure per group (and per timepoint, metric or field, where the kind makes one for each), with a table of its numbers.

    Written into new folders inside ``destination``, one for each kind and channel. ``channels`` empty means the
    one the page is on; ``channel_y`` is the y axis of the scatter kinds, ``variable`` the x axis of Response Curves and
    ``rules`` the nanowells of Nanowells. ``figures`` says which groups share a figure. With neither, they are the page's saved export groups,
    or else a figure for each group and one curve of them all. What is left out is as the page has it: the saved view, the
    starting ON cutoff of a channel with none, the Nanowells page's Subset, to which ``rules`` add.
    ``settings`` is for every one of ``kinds``, by the names ``list_settings`` gives.
    """

    kinds: list[BatchKind]
    channels: list[str] = field(default_factory=list)
    channel_y: str | None = None
    groups: list[Group] = field(default_factory=list)
    figures: list[FigureGroups] = field(default_factory=list)
    timepoints_h: list[float] = field(default_factory=list)
    replicate_unit: ReplicateUnit | None = None
    settings: dict = field(default_factory=dict)
    cells: CellRules | None = None
    variable: str | None = None
    rules: NanowellRules | None = None
    destination: str | None = None
    deck: bool = False
    saved_plots: bool = False


@dataclass(frozen=True)
class PlateMapValue:
    """One value and its wells. *label* is without the variable's unit; *number* is null for a name, such as DMSO."""

    label: str
    number: float | None
    wells: list[str]


@dataclass(frozen=True)
class PlateMapVariable:
    name: str
    kind: Literal["number", "text"]
    unit: str
    values: list[PlateMapValue]


@dataclass(frozen=True)
class PlateMapProposal:
    """The variables and groups a plate map would make: ``read_plate_map``'s ``proposal``, readable by :func:`read_params`."""

    variables: list[PlateMapVariable]
    groups: list[Group]


@dataclass(frozen=True)
class SavedDefinitions:
    """A dataset's saved groups and sample variables as its file holds them: ``save_groups``' ``before`` and ``after``.
    ``None`` is a part the file does not have, or for the current group one it does not name. Meant to be passed back
    unchanged, so a group is not typed further: a key this build does not know has to survive the round trip."""

    dataset: str
    groups: list[dict] | None
    current_group_id: str | None
    variables: dict | None
    #: ``None`` is a ``before`` from a version that did not say them: they are left as they are.
    well_labels: dict | None = None


@dataclass(frozen=True)
class ValueOfWells:
    """``label`` ``None``: the wells get no value."""

    label: str | None
    wells: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class SetVariable:
    """A sample variable to make, or a saved one to change on the wells named. ``kind`` is needed to make one."""

    name: str
    values: list[ValueOfWells] = field(default_factory=list)
    kind: Literal["number", "text"] | None = None
    unit: str | None = None


@dataclass(frozen=True)
class SaveGroups:
    """Changes to the open dataset's saved groups and sample variables, all made or none.

    Every name is a group as it stands before the request, so two groups can swap names. ``plate_map`` is
    ``read_plate_map``'s ``proposal``. ``groups_from_variables`` names the variables, as they are after the request, whose
    combinations of values each become a group. ``restore`` is an earlier answer's ``before`` and goes with nothing else.
    """

    add: list[Group] = field(default_factory=list)
    replace: list[Group] = field(default_factory=list)
    remove: list[str] = field(default_factory=list)
    rename: list[RenameGroup] = field(default_factory=list)
    remove_variables: list[str] = field(default_factory=list)
    set_variables: list[SetVariable] = field(default_factory=list)
    groups_from_variables: list[str] = field(default_factory=list)
    #: ``{well: what figures call it}``. An empty text takes the label away.
    set_labels: dict = field(default_factory=dict)
    plate_map: PlateMapProposal | None = None
    restore: SavedDefinitions | None = None


@dataclass(frozen=True)
class SavedTriage:
    """A dataset's *QC Triage* decisions as its file holds them: ``save_triage``' ``before`` and ``after``."""

    dataset: str
    excluded_fields: list[dict] | None
    accepted: dict | None


@dataclass(frozen=True)
class SaveTriage:
    """Decide findings, each by the ``finding`` of its ``qc_triage`` row. ``restore`` is an earlier ``before``, alone."""

    accept: list[str] = field(default_factory=list)
    leave_out: list[str] = field(default_factory=list)
    reopen: list[str] = field(default_factory=list)
    reason: str = ""
    restore: SavedTriage | None = None


@dataclass(frozen=True)
class SavedNanowellSettings:
    """What a dataset has saved of its Nanowells page: ``save_nanowell_settings``' ``before`` and ``after``. ``settings`` is
    the block as the file holds it, ``None`` for none, and meant to be passed back unchanged."""

    dataset: str
    settings: dict | None


@dataclass(frozen=True)
class SaveNanowellSettings:
    """Set the Nanowells page of the open dataset, as a person finds it when they open it. ``kind`` is the view the settings
    are of, since what can be set depends on it. ``restore`` is an earlier answer's ``before`` and goes with nothing else."""

    kind: NanowellKind = "Nanowells"
    settings: dict = field(default_factory=dict)
    restore: SavedNanowellSettings | None = None


@dataclass(frozen=True)
class TrackAddress:
    """One track: a cell followed over time. Track ids are numbered within a well."""

    well: str
    track_id: int


@dataclass(frozen=True)
class DrawTracks:
    """A figure of the Tracking page. No ``view``: the one the page was left on. No ``groups``: the page's own, as the app draws
    them. ``channel`` and ``metric`` are what the Traces lines and the Lineage colors follow. ``track`` is one to follow in the
    figure; the Lineage view then draws its family.
    ``settings`` is ``{name: value}`` for the view's other settings, by the names ``list_settings`` gives."""

    view: TrackingView | None = None
    groups: list[Group] = field(default_factory=list)
    channel: str | None = None
    metric: str | None = None
    track: TrackAddress | None = None
    dpi: int = 100
    settings: dict = field(default_factory=dict)
    cells: CellRules | None = None


@dataclass(frozen=True)
class TrackImages:
    """The frames of one track as the Tracking page's viewer shows them. No ``timepoints_h``: up to 12, evenly spaced. No window:
    the viewer's own, one for the whole track. ``plane`` and ``projection`` are for a run that measured whole volumes."""

    track: TrackAddress
    channel: str | None = None
    timepoints_h: list[float] = field(default_factory=list)
    stage: Literal["corrected", "raw"] = "raw"
    window_low: float | None = None
    window_high: float | None = None
    plane: int | None = None
    projection: Literal["max", "mean"] | None = None
    panel_px: int = 240


@dataclass(frozen=True)
class ListTracks:
    """The Tracking page's table of tracks, a page of rows at a time, or with ``track`` that one timepoint by timepoint, a row
    each, ``channel`` and ``metric`` being what is measured in it. ``settings`` is ``{name: value}`` for the table's filters, by the names
    ``list_settings`` gives. ``sort_by`` is a column's name; tracks with nothing in it come last either way."""

    groups: list[Group] = field(default_factory=list)
    track: TrackAddress | None = None
    channel: str | None = None
    metric: str | None = None
    sort_by: str | None = None
    descending: bool = False
    first_row: int = 1
    rows: int = 50
    settings: dict = field(default_factory=dict)
    cells: CellRules | None = None


@dataclass(frozen=True)
class SavePlot:
    """File a figure drawn earlier in Saved Plots. ``figure_id`` is the one the answer that drew it carried."""

    figure_id: str
    title: str


@dataclass(frozen=True)
class RemoveSavedPlot:
    """``plot_id`` is one :class:`SavePlot` answered with. A plot the person saved is refused."""

    plot_id: str


@dataclass(frozen=True)
class Shutdown:
    pass


@dataclass(frozen=True)
class PlateBriefing:
    """What to know about a plate. ``path``: a dataset briefed before, answered without opening it. ``None``: the open one."""

    path: str | None = None


@dataclass(frozen=True)
class ExplainValue:
    """Why ``well`` has the value it has. The value is chosen as in :class:`CompareGroups`. ``compare_with`` empty: the other wells
    of its saved group, or of the plate."""

    well: str
    channel: str
    timepoint_h: float
    statistic: Statistic = "mean_all"
    compare_with: list[str] = field(default_factory=list)
    cells: CellRules | None = None
    settings: dict = field(default_factory=dict)
    picture: bool = True


NoteTopic = Literal["plate layout", "channels", "nanowells", "analysis settings", "where runs go", "exclusions", "figures", "other"]


@dataclass(frozen=True)
class ShowPictures:
    """Pictures of earlier answers (``picture_files``) to open for the person; none named: the newest answer's."""

    files: list[str] = field(default_factory=list)
    captions: list[str] = field(default_factory=list)
    title: str = ""


@dataclass(frozen=True)
class LabNotes:
    """What was noted of how the person works, of one topic or all."""

    topic: NoteTopic | None = None


@dataclass(frozen=True)
class SaveLabNote:
    """Add ``note`` under ``topic``, put it in the place of the note ``replaces``, or ``remove`` one."""

    note: str | None = None
    topic: NoteTopic | None = None
    replaces: str | None = None
    remove: str | None = None


#: The methods that start, save, change or stop something: all that a person who set *look only* does without (``agent/preferences.py``).
#: They are the tools the MCP server does not mark as read-only, which ``tests/test_agent_preferences.py`` holds.
CHANGES_SOMETHING = frozenset({
    "save_lab_note", "start_conversion", "start_run", "start_dataset_change", "stop_job", "suspend_job", "test_connection",
    "delete_host_storage", "request_node", "release_node", "move_job", "save_recipe", "start_recipe", "start_watch", "continue_recipe",
    "start_sample", "export_report", "batch_export", "save_groups", "save_plot", "image_movie", "save_image", "save_cell_list",
    "save_cell_rules", "save_ratios", "save_spot_counts", "save_triage", "save_nanowell_settings", "set_nanowell_anchor",
    "remove_saved_plot"})

#: Every method and the params it takes. A worker answers a subset and says which in :func:`hello`.
METHODS: dict[str, type] = {
    "open_dataset": OpenDataset,
    "describe_dataset": DescribeDataset,
    "plate_briefing": PlateBriefing,
    "explain_value": ExplainValue,
    "show_pictures": ShowPictures,
    "lab_notes": LabNotes,
    "save_lab_note": SaveLabNote,
    "validate_dataset": ValidateDataset,
    "run_errors": RunErrors,
    "inspect_input": InspectInput,
    "draw_plot": DrawPlot,
    "draw_multivariate": DrawMultivariate,
    "draw_spatial": DrawSpatial,
    "list_settings": ListSettings,
    "compare_groups": CompareGroups,
    "suggest_cutoff": SuggestCutoff,
    "field_image": FieldImage,
    "smfish_image": SmfishImage,
    "volume_image": VolumeImage,
    "image_grid": ImageGrid,
    "image_movie": ImageMovie,
    "cell_images": CellImages,
    "read_cells": ReadCells,
    "cell_lists": ReadCellLists,
    "save_cell_list": SaveCellList,
    "try_segmentation": TrySegmentation,
    "draw_nanowells": DrawNanowells,
    "draw_tracks": DrawTracks,
    "list_tracks": ListTracks,
    "track_images": TrackImages,
    "test_nanowells": NanowellTest,
    "nanowell_image": NanowellImage,
    "nanowell_view": NanowellView,
    "nanowell_test_design": NanowellTestDesign,
    "list_files": ListFiles,
    "edit_image": EditImage,
    "save_image": SaveImage,
    "qc_triage": QcTriage,
    "run_record": RunRecord,
    "nanowell_fiducials": NanowellFiducials,
    "nanowell_problems": NanowellProblems,
    "nanowell_anchor_view": NanowellAnchorView,
    "list_conversion_settings": ListConversionSettings,
    "plan_conversion": PlanConversion,
    "start_conversion": StartConversion,
    "plan_concatenate": PlanConcatenate,
    "plan_subset": PlanSubset,
    "plan_merge_plates": PlanMergePlates,
    "plan_repair": PlanRepair,
    "plan_undo_addition": PlanUndoAddition,
    "start_dataset_change": StartDatasetChange,
    "list_run_targets": ListRunTargets,
    "list_run_settings": ListRunSettings,
    "plan_run": PlanRun,
    "start_run": StartRun,
    "job_status": JobStatus,
    "stop_job": StopJob,
    "suspend_job": SuspendJob,
    "plan_resume": PlanResume,
    "test_connection": TestConnection,
    "list_host_storage": HostStorage,
    "delete_host_storage": DeleteStorage,
    "node_status": NodeStatus,
    "request_node": RequestNode,
    "release_node": ReleaseNode,
    "list_jobs": ListJobs,
    "move_job": MoveJob,
    "list_recipes": ListRecipes,
    "read_recipe": ReadRecipe,
    "save_recipe": SaveRecipe,
    "plan_recipe": PlanRecipe,
    "start_recipe": StartRecipe,
    "continue_recipe": ContinueRecipe,
    "plan_watch": PlanWatch,
    "start_watch": StartWatch,
    "list_samples": ListSamples,
    "plan_sample": PlanSample,
    "start_sample": StartSample,
    "read_plate_map": ReadPlateMap,
    "export_report": ExportReport,
    "batch_export": BatchExport,
    "save_groups": SaveGroups,
    "save_cell_rules": SaveCellRules,
    "save_ratios": SaveRatios,
    "save_spot_counts": SaveSpotCounts,
    "save_triage": SaveTriage,
    "save_nanowell_settings": SaveNanowellSettings,
    "set_nanowell_anchor": SetNanowellAnchor,
    "save_plot": SavePlot,
    "remove_saved_plot": RemoveSavedPlot,
    "shutdown": Shutdown,
}

#: The methods that ask about the open dataset. After a restart the MCP server reopens the last one for these and for no
#: other. Stated rather than read off a method's params: ``job_status`` names no folder and needs no dataset.
#: ``tests/test_agent_worker.py`` holds it to the worker's own table, where these are the methods a service answers.
ABOUT_THE_OPEN_DATASET = frozenset({"read_cells", "plate_briefing", "explain_value", "list_files", "edit_image", "save_image", "run_record", "nanowell_fiducials", "nanowell_problems", "nanowell_anchor_view", "set_nanowell_anchor", "qc_triage", "track_images", "draw_tracks", "list_tracks", "save_cell_rules", "save_ratios", "save_spot_counts", "save_nanowell_settings", "nanowell_view", "suggest_cutoff",
                                    "describe_dataset", "draw_plot", "draw_multivariate", "draw_spatial", "list_settings",
                                    "compare_groups", "field_image", "smfish_image", "volume_image", "try_segmentation",
                                    "image_grid", "image_movie", "cell_images", "cell_lists", "save_cell_list", "draw_nanowells",
                                    "test_nanowells", "nanowell_image", "read_plate_map", "export_report", "batch_export", "save_groups", "save_triage",
                                    "save_plot", "remove_saved_plot"})


@dataclass(frozen=True)
class Request:
    id: int
    method: str
    params: Any


def _name(hint) -> str:
    return getattr(hint, "__name__", None) or str(hint).replace("typing.", "")


def _read(value, hint, where: str) -> Any:
    """*value* as *hint*, or :class:`Refused` naming *where* it went wrong."""
    origin, args = typing.get_origin(hint), typing.get_args(hint)
    if origin is Literal:
        need(value, args, where)
        return value
    if origin in (typing.Union, types.UnionType):
        if value is None and type(None) in args:
            return None
        options = [a for a in args if a is not type(None)]
        # ``str | list[…]``: a list is read as the list, anything else as the other.
        if len(options) > 1:
            options = [a for a in options if (typing.get_origin(a) is list) == isinstance(value, list)]
        (inner,) = options
        return _read(value, inner, where)
    if origin is list:
        if not isinstance(value, list):
            raise Refused(f"{where} must be a list.")
        return [_read(v, args[0], f"{where}[{i}]") for i, v in enumerate(value)]
    if dataclasses.is_dataclass(hint):
        return read_params(hint, value, where)
    if hint is float and isinstance(value, int) and not isinstance(value, bool):
        value = float(value)
    # bool is an int to isinstance, so True would otherwise pass as a count.
    if not isinstance(value, hint) or (isinstance(value, bool) and hint is not bool):
        raise Refused(f"{where} must be {_name(hint)}, not {type(value).__name__}.")
    if isinstance(value, float) and not math.isfinite(value):
        raise Refused(f"{where} must be a finite number.")
    return value


def read_params(cls: type, data, where: str = "params"):
    """Build *cls* from *data*, refusing unknown keys, missing keys and wrong types by name."""
    if not isinstance(data, dict):
        raise Refused(f"{where} must be an object.")
    hints = typing.get_type_hints(cls)
    fields = {f.name: f for f in dataclasses.fields(cls)}
    for key in data:
        need(key, fields, f"key in {where}")
    missing = [n for n, f in fields.items() if n not in data
               and f.default is dataclasses.MISSING and f.default_factory is dataclasses.MISSING]
    if missing:
        raise Refused(f"{where} needs {', '.join(missing)}.")
    return cls(**{k: _read(v, hints[k], f"{where}.{k}") for k, v in data.items()})


def encode_request(id: int, method: str, params) -> str:
    """One request line. *params* is the method's dataclass, or a dict of its keys."""
    body = dataclasses.asdict(params) if dataclasses.is_dataclass(params) else dict(params)
    return json.dumps({"id": id, "method": method, "params": body}) + "\n"


def request_id(line: str) -> int:
    """The id in *line*, or -1: a refusal of an unreadable request still needs one."""
    try:
        got = json.loads(line).get("id")
    except (ValueError, AttributeError):
        return -1
    return got if isinstance(got, int) and not isinstance(got, bool) else -1


def decode_request(line: str) -> Request:
    try:
        data = json.loads(line)
    except ValueError as exc:
        raise Refused(f"The request is not JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise Refused("The request must be an object.")
    need(data.get("method"), METHODS, "method")
    return Request(request_id(line), data["method"], read_params(METHODS[data["method"]], data.get("params") or {}))


def jsonable(value) -> Any:
    """*value* in JSON's own types. A number that is not finite becomes ``None``: undefined, never zero."""
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        value = dataclasses.asdict(value)
    if isinstance(value, dict):
        return {str(k): jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [jsonable(v) for v in value]
    if isinstance(value, (set, frozenset)):
        return sorted(jsonable(v) for v in value)
    if hasattr(value, "tolist"):          # a numpy scalar or array, without importing numpy
        return jsonable(value.tolist())
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    raise TypeError(f"{type(value).__name__} has no JSON form here")


def _line(body: dict) -> str:
    return json.dumps(body, allow_nan=False) + "\n"


def encode_result(id: int, result) -> str:
    return _line({"id": id, "ok": True, "result": jsonable(result)})


def encode_error(id: int, kind: str, message: str, available: list | None = None) -> str:
    error: dict = {"kind": kind, "message": message}
    if available is not None:
        error["available"] = jsonable(available)
    return _line({"id": id, "ok": False, "error": error})


def _names_in(hint, where: str) -> list[str]:
    if dataclasses.is_dataclass(hint):
        out = []
        for name, inner in typing.get_type_hints(hint).items():
            out += [f"{where}.{name}", *_names_in(inner, f"{where}.{name}")]
        return out
    return [name for inner in typing.get_args(hint) if not isinstance(inner, str) for name in _names_in(inner, where)]


def param_names() -> list[str]:
    """Every method and every name its params have, nested ones too: ``draw_plot``, ``draw_plot.groups.wells``."""
    return sorted(name for method, cls in METHODS.items() for name in (method, *_names_in(cls, method)))


def not_known_to(theirs) -> list[str]:
    """What this side could send that a worker whose hello said *theirs* would refuse."""
    return sorted(set(param_names()) - set(theirs if isinstance(theirs, list) else ()))


def hello(app_version: str, methods) -> str:
    """The worker's first line: what it speaks, which methods this build answers, and every name this version knows.

    The last two differ on purpose. A build without the Nanowells page knows ``draw_nanowells`` and does not answer it;
    an older app does not know it."""
    return _line({"hello": {"protocol": PROTOCOL_VERSION, "app_version": app_version, "methods": sorted(methods),
                            "params": param_names()}})
