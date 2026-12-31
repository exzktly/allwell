"""The pydantic argument models and argument type aliases of the server's tools.

Their descriptions are what a model reads, and ``tests/test_agent_mcp_server.py`` holds their names and defaults to the
protocol's dataclasses. Imports ``pydantic`` and not ``mcp``.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from agent.protocol import GridAxis, NanowellAt


class Group(BaseModel):
    """Wells drawn or tested together under one name."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(description="Shown on the figure and in the answer. Must be unique.")
    wells: list[str] = Field(description='Well ids as open_dataset lists them, such as "A01".')


class FigureGroups(BaseModel):
    """One figure of several groups."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(description="The figure's title, and part of its file name. Must be unique.")
    groups: list[str] = Field(description="Names of groups, in drawing order.")


#: A setting's value; a mapping gives one for each panel of the figure, by its number.
SettingValue = bool | int | float | str | list[str | float] | dict[str, bool | int | float | str]


class Gate(BaseModel):
    """A box on two measured values of a cell."""

    model_config = ConfigDict(extra="forbid")

    name: str
    x: str = Field(description="Channel on the x axis.")
    y: str = Field(description="Channel on the y axis.")
    x_min: float
    x_max: float
    y_min: float
    y_max: float
    x_property: str = Field("Mean Intensity", description="Measure of the channel, as All-Well names it.")
    y_property: str = "Mean Intensity"


class CellRules(BaseModel):
    """Which cells count and which are ON. What is left out stays as the dataset has it."""

    model_config = ConfigDict(extra="forbid")

    on_cutoffs: dict[str, float | None] = Field({}, description="{channel or ratio: number}: a cell is ON above it. null: "
                                                                "All-Well's starting one.")
    spot_cutoffs: dict[str, float | None] = Field({}, description="The same for a channel's spot count.")
    spot_cutoffs_3d: dict[str, float | None] = Field({}, description="The same for its 3-D spot count.")
    inclusion_floors: dict[str, float | None] = Field({}, description="{channel: number}: only cells above it count at all.")
    gates_to_count: list[str] | None = Field(None, description="Drawn gates a cell has to be in to count. []: none.")
    gates_to_be_on: list[str] | None = Field(None, description="Drawn gates a cell has to be in to be ON. []: none.")
    fields: list[str] | None = Field(None, description="The fields of view that count. []: all.")
    gates_to_draw: list[Gate] = Field([], description="Gates for this request alone. Name each in gates_to_count or "
                                                      "gates_to_be_on too.")
    quality: dict[str, bool | float | str | None] = Field({}, description='Quality filters by the names '
                                                                          'list_settings("Quality filters") gives.')


def rules(cells: CellRules | None) -> dict | None:
    """As the worker reads them."""
    return cells.model_dump() if cells else None


class GateChange(BaseModel):
    """What is left out stays."""

    model_config = ConfigDict(extra="forbid")

    name: str
    new_name: str | None = None
    x_min: float | None = None
    x_max: float | None = None
    y_min: float | None = None
    y_max: float | None = None


class SavedCellRules(BaseModel):
    """The "before" of an earlier save_cell_rules answer, unchanged."""

    model_config = ConfigDict(extra="forbid")

    dataset: str
    gating: dict[str, Any] | None
    quality: dict[str, Any] | None


class SavedTriage(BaseModel):
    """The "before" of an earlier save_triage answer, unchanged."""

    model_config = ConfigDict(extra="forbid")

    dataset: str
    excluded_fields: list[dict[str, Any]] | None
    accepted: dict[str, dict[str, Any]] | None


class Ratio(BaseModel):
    """numerator / max(denominator, epsilon), for each cell."""

    model_config = ConfigDict(extra="forbid")

    name: str
    numerator: str = Field(description="A channel.")
    denominator: str = Field(description="A channel.")
    numerator_metric: str = Field("mean_intensity", description="mean_intensity, total_intensity, max_intensity or smfish_count.")
    denominator_metric: str = "mean_intensity"
    epsilon: float = Field(0.0, description="The least the denominator is taken to be. At 0, a cell with denominator 0 "
                                            "has no value.")


class RatioChange(BaseModel):
    """What is left out stays."""

    model_config = ConfigDict(extra="forbid")

    name: str
    new_name: str | None = None
    numerator: str | None = None
    denominator: str | None = None
    numerator_metric: str | None = None
    denominator_metric: str | None = None
    epsilon: float | None = None


class SavedRatios(BaseModel):
    """The "before" of an earlier save_ratios answer, unchanged."""

    model_config = ConfigDict(extra="forbid")

    dataset: str
    ratios: list[dict[str, Any]] | None


class RenameGroup(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(description="The name it has now.")
    new_name: str = Field(description="The name it gets.")


class PlateMapValue(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: str
    number: float | None
    wells: list[str]


class PlateMapVariable(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    kind: Literal["text", "number"]
    unit: str
    values: list[PlateMapValue]


class ValueOfWells(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: str | None = Field(description='The value, such as "10" or "DMSO". Null: these wells get no value.')
    wells: list[str] = []


class SetVariable(BaseModel):
    """A sample variable to make, or a saved one to change on the wells named; its other wells keep their values."""

    model_config = ConfigDict(extra="forbid")

    name: str
    values: list[ValueOfWells] = Field(default=[], description="In listing and drawing order.")
    kind: Literal["number", "text"] | None = Field(default=None, description="Needed for a new variable. A number can be a plot's axis.")
    unit: str | None = Field(default=None, description="Of a number: \"uM\".")
    remove_values: list[str] = Field(default=[], description="Values the variable no longer has; wells that had one get none.")
    value_order: list[str] | None = Field(default=None, description="Every value the variable then has, first to last: the "
                                                                    "order of legends, axes and fills.")


class PlateMapProposal(BaseModel):
    """The "proposal" of read_plate_map's answer, unchanged."""

    model_config = ConfigDict(extra="forbid")

    variables: list[PlateMapVariable]
    groups: list[Group]


class SavedDefinitions(BaseModel):
    """The "before" of an earlier save_groups answer, unchanged."""

    model_config = ConfigDict(extra="forbid")

    dataset: str
    groups: list[dict[str, Any]] | None
    current_group_id: str | None
    variables: dict[str, Any] | None
    well_labels: dict[str, str] | None = None


class SavedAnchor(BaseModel):
    """The "before" of a set_nanowell_anchor answer. Pass it back unchanged; do not write one."""

    model_config = ConfigDict(extra="forbid")

    dataset: str
    well: str
    timepoint: str
    x_um: float | None
    y_um: float | None
    set_by: Literal["person", "agent"] | None


class SavedNanowellSettings(BaseModel):
    """The "before" of an earlier save_nanowell_settings answer, unchanged."""

    model_config = ConfigDict(extra="forbid")

    dataset: str
    settings: dict[str, Any] | None


class ArrayPlace(BaseModel):
    """A nanowell's place in its well's array: "nanowell 2,-4" has q 2 and r -4."""

    model_config = ConfigDict(extra="forbid")

    q: int
    r: int


class NanowellCondition(BaseModel):
    """One thing a nanowell must be."""

    model_config = ConfigDict(extra="forbid")

    field: str = Field(description='What is tested, such as "ring", "n0" (starting cells), "n" (cell count) or "gate"; '
                                   "an unknown one is refused with the list.")
    op: str = Field(description='"ge", "le", "eq", "between" or "outside" for a number, "yes" or "no" for a yes/no field, '
                                '"in" or "not_in" for a list such as gates.')
    a: float | None = Field(default=None, description="The number, or the lower of two.")
    b: float | None = Field(default=None, description='The upper number, for "between" and "outside".')
    values: list[str] = Field(default=[], description='The names, for "in" and "not_in".')
    at: NanowellAt | None = Field(default=None, description="For a field measured over time, the timepoint read. Left "
                                                            "out: the first.")
    at_timepoint_h: float | None = Field(default=None, description='A timepoint in hours, instead of "at".')


class TrackAddress(BaseModel):
    """One track: a cell followed over time."""

    model_config = ConfigDict(extra="forbid")

    well: str
    track_id: int = Field(description="Its number within the well.")


class Mark(BaseModel):
    """Something to draw over an image."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["circle", "box", "cross", "arrow", "line", "text"] = Field("circle", description="A cross is an x. An arrow points at x2, y2.")
    x: float | None = Field(None, description="Where, from the image's left, in the panel's unit: the middle of a "
                                              "circle, cross or box, or the start of a line, arrow, or box given with "
                                              "x2 and y2.")
    y: float | None = Field(None, description="The same, from the top.")
    x2: float | None = Field(None, description="The other end or corner.")
    y2: float | None = Field(None, description="The same, from the top.")
    radius: float | None = Field(None, description="Half the size of a circle, cross or box, in the panel's unit.")
    at: str | None = Field(None, description="In a montage, instead of x and y: a nanowell's name in "
                                             'nanowell_anchor_view\'s picture, such as "n41"; "the_runs_square", the '
                                             'run\'s central square; or "anchor", the one set. Ask for the_runs_square '
                                             "only after you have chosen a square yourself.")
    label: str | None = Field(None, description="Words beside it, or the text itself.")
    color: str = Field("yellow", description="A color name or #RRGGBB.")


class Panel(BaseModel):
    """One image: a file, or, of the open dataset, a field (well, timepoint_h, fov, channel) or a montage (well,
    timepoint_h)."""

    model_config = ConfigDict(extra="forbid")

    file: str | None = Field(None, description="Absolute path of a TIFF, PNG or JPEG image, or of a .zip holding one, "
                                               "with member.")
    member: str | None = Field(None, description="The image's name inside the .zip, as list_files gives it.")
    page: int = Field(1, description="Of a file with several pages, which, from 1.")
    well: str | None = Field(None, description="A well of the open dataset.")
    timepoint_h: float | None = Field(None, description="Its timepoint in hours.")
    fov: str | None = Field(None, description="Its field of view.")
    channel: str | None = Field(None, description="Its channel.")
    stage: Literal["corrected", "raw"] = Field("raw", description='"raw": the camera\'s own image. "corrected": the run\'s.')
    plane: int | None = Field(None, description="Of a Z stack, which plane, from 1.")
    montage: bool = Field(False, description="The well's stitched image, in place of fov and channel. Nanowell datasets only.")
    unit: Literal["px", "um"] = Field("px", description='The unit of region and marks. "px": pixels of the image '
                                                        'itself, not of a picture made of it. "um": micrometers; in a '
                                                        "montage, those nanowell_anchor_view gives.")
    region: list[float] | None = Field(None, description="Show only [left, top, right, bottom]. Left out: all of it.")
    window_low: float | None = Field(None, description="The value drawn black.")
    window_high: float | None = Field(None, description="The value drawn white.")
    gamma: float = Field(1.0, description="Below 1 brightens the dark parts.")
    smooth_px: float | None = Field(None, description="Blur by this many pixels of the image, against noise.")
    invert: bool = Field(False, description="Dark for bright.")
    color: str | None = Field(None, description="Tint the image, as for a fluorescence channel.")
    title: str | None = Field(None, description="Written above it.")
    marks: list[Mark] = Field([], description="What to draw on it, in order.")


class NanowellAddress(BaseModel):
    """One nanowell."""

    model_config = ConfigDict(extra="forbid")

    well: str = Field(description="Its well.")
    q: int = Field(description='The first number of its address: "A01 · nanowell 2,-4" has q 2.')
    r: int = Field(description='The second number: "A01 · nanowell 2,-4" has r -4.')


class NanowellRules(BaseModel):
    """Which nanowells are used, beyond the Subset of the dataset's Nanowells page. Conditions here can only leave more out."""

    model_config = ConfigDict(extra="forbid")

    conditions: list[NanowellCondition] = Field(default=[], description="Extra conditions. Empty adds none.")
    match: Literal["all", "any"] = Field(default="all", description="Whether a nanowell must meet all of them, or any.")
    lift_base_rules: bool = Field(default=False, description="Where the dataset has no Subset of its own, also use "
                                                             "nanowells beyond ring 21 or with 5 or fewer starting cells. "
                                                             "Only when the person asked for exactly that.")
    saved: list[str] = Field(default=[], description="Names of subsets saved on the Nanowells page, each added as a rule.")


class GridChannel(BaseModel):
    """One channel of a grid of images. What is left out is as saved in the Image Table, or as a new page has it."""

    model_config = ConfigDict(extra="forbid")
    channel: str = Field(description="A channel, calculated channel or nanowell map, as open_dataset lists it.")
    show: Literal["corrected", "raw", "mask", "threshold"] | None = Field(
        None, description='"corrected": the image the run measured, which a new page starts with. "raw": the camera\'s own. '
                          '"mask": every cell as a white shape. "threshold": only the cells above the ON cutoff, which the answer gives.')
    window_low: float | None = Field(None, description="The value drawn black. With one end given, each image keeps its"
                                                       " own other end.")
    window_high: float | None = Field(None, description="The value drawn brightest. Without a window a page uses the "
                                                        "highest of all images, which a few bright pixels can set far "
                                                        "too high for the rest to show.")
    window_per_cell: bool | None = Field(None, description="true: stretch each image on its own, so brightness cannot be"
                                                           " compared. false: remove a saved window, so all images share"
                                                           " one.")
    colors: str | None = Field(None, description='A color map: "Greys", "Greens", "Magenta" and others.')
    log: bool | None = Field(None, description="A logarithmic brightness scale, to show dim beside bright.")
    outlines: bool | None = Field(None, description="Draw the outline of each measured cell.")
    color_each_cell: bool | None = Field(None, description="With mask or threshold: each cell in a color of its own.")
    centre_on_no_change: bool | None = Field(None, description="For a nanowell fold change's map: the middle color is no change.")


class CellChannel(BaseModel):
    """One channel of a picture of single cells."""

    model_config = ConfigDict(extra="forbid")
    channel: str = Field(description="A channel, as open_dataset lists it.")
    show: Literal["corrected", "raw"] = Field("raw", description='"raw": the camera\'s own image, as the page starts. "corrected": the '
                                                                 'image the run measured.')
    window_low: float | None = Field(None, description="The value drawn black in every cell. Give both ends or neither;"
                                                       " without them each cell is stretched on its own.")
    window_high: float | None = Field(None, description="The value drawn brightest in every cell.")
    colors: str | None = Field(None, description='A color: "Greys", "Greens", "Magenta" and others. Left out: the '
                                                 "page's for the channel.")


class CellAddress(BaseModel):
    """One cell at one timepoint, as cell_images and cell_lists give it."""

    model_config = ConfigDict(extra="forbid")
    well: str
    fov: str
    timepoint_h: float
    cell: int = Field(description="The cell's number in its image.")


class CellRange(BaseModel):
    """Cells with a value from low to high. One of the two can be left out."""

    model_config = ConfigDict(extra="forbid")
    property: str = Field(description='A measured property, for example "GFP Mean Intensity". An unknown one is refused with the list.')
    low: float | None = None
    high: float | None = None


class ChangedCellList(BaseModel):
    """The "before" of an earlier save_cell_list answer, unchanged."""

    model_config = ConfigDict(extra="forbid")
    dataset: str
    name: str
    place: int
    saved: dict[str, Any] | None
    cells_left: int
    put_back: list[list[str]]
    take_out: list[list[str]]


class ConversionSettings(BaseModel):
    """How the files become a dataset. Leave out what the person has not said: what matters is then asked."""

    model_config = ConfigDict(extra="forbid")

    well_source: Literal["file", "grid"] = Field(
        default="file", description='Where wells come from: "file", the names in the files, or "grid", the order the '
                                    "images were taken in, laid over a grid of wells.")
    grid_rows: int | None = Field(default=None, description="Grid only: rows of wells that were imaged.")
    grid_cols: int | None = Field(default=None, description="Grid only: columns of wells that were imaged.")
    origin: str | None = Field(default=None, description='Grid only: the well imaged first, for example "A01".')
    direction: Literal["row", "col"] | None = Field(
        default=None, description="Grid only: whether the scan went along rows or down columns.")
    serpentine: bool | None = Field(default=None, description="Grid only: whether every second line ran backwards.")
    fovs_per_well: int | None = Field(default=None, description="Fields of view per well, when the files do not say.")
    timepoint_stride: int = Field(default=1, description="Keep every n-th timepoint.")
    timepoint_subset: list[str] = Field(
        default=[], description="Timepoints to keep, as plan_conversion lists them. Empty means all.")
    z_import: Literal["kept", "max_projection"] | None = Field(
        default=None, description="For Z stacks: keep every plane, or one image of the brightest value at each pixel.")
    z_plane_stride: int = Field(default=1, description="With kept stacks: keep every n-th plane.")
    z_plane_indices: list[int] = Field(
        default=[], description="With kept stacks: the planes to keep, counted from 0. Empty means all.")
    experiment: str = Field(default="", description="The experiment's name, used in file names. Empty takes the source's.")
    well_subset: list[str] = Field(default=[], description="Wells to convert. Empty means all.")
    workers: int = Field(default=0, description="Processes to use. 0 lets All-Well choose.")
    use_folder: bool | None = Field(
        default=None, description="CZI only, when the source is one file: convert every CZI file beside it too, as one plate.")
    format: Literal["czi", "nd2", "ome_tiff", "loose_images"] | None = Field(
        default=None, description='What the source is. Leave out unless plan_conversion asks. "ome_tiff" is one TIFF file that '
                                  'holds a whole scan, "loose_images" a folder of TIFF files that are one image each.')
    frame_order: Literal["single", "pos_in_time", "time_in_pos"] | None = Field(
        default=None, description='OME-TIFF only, when the file is one long sequence of frames: "single", each frame '
                                  'another place; "pos_in_time", all places at one timepoint, then the next; '
                                  '"time_in_pos", all timepoints of one place, then the next.')
    well_order: list[str] = Field(
        default=[], description="OME-TIFF only: every well in the order it was imaged, in place of the grid settings, for a "
                                "scan that is no full rectangle.")
    flip_x: bool = Field(default=False, description="OME-TIFF only: suggest the layout with left and right exchanged. "
                                                    "Changes the suggestion alone.")
    flip_y: bool = Field(default=False, description="Like flip_x, with top and bottom exchanged.")
    filename_schema: str | None = Field(
        default=None, description="Loose images only: what each part of a file's name is, with colons between, for example "
                                  '"experiment:channel:well:fov:timepoint". Other parts are "z" and "ignore".')
    filename_separator: str | None = Field(
        default=None, description='Loose images only: what stands between the parts of a name, for example "_".')
    leave_out_unmatched: bool | None = Field(
        default=None, description="Loose images only: go on without the images whose names give no well. Only when the person "
                                  "has seen which they are.")


class RunSettings(BaseModel):
    """What the person said about the analysis. What is left out is read from the dataset, asked, or All-Well's default;
    the plan says which."""

    model_config = ConfigDict(extra="forbid")

    sample_settings: bool = Field(
        default=False, description="Only for a dataset start_sample made or list_samples names: use All-Well's "
                                   "suggested settings for it, which are complete, so give nothing else but wells.")

    plate: Literal["ordinary", "nanowell"] | None = Field(
        default=None, description='"nanowell" when every well holds an array of nanowells whose cells are to be counted.')
    nanowell_format: Literal["100um", "50um", "custom"] | None = Field(
        default=None, description="Nanowell plates only: the nanowell size. custom needs analyze_nanowell_diameter_um "
                                  "and analyze_nanowell_pitch_um in other.")
    segmentation_channel: str | None = Field(
        default=None, description="The channel cells are found in: usually a nuclear stain, or the phase image on a "
                                  "nanowell plate.")
    channels: list[str] | None = Field(
        default=None, description="The channels to measure. Left out: every channel but the segmentation channel.")
    segmentation_method: Literal["stardist_nuclei", "stardist_seeded_watershed_cell", "cellpose", "cellpose_labelfree",
                                 "classical_threshold"] | None = Field(
        default=None, description="How cells are found. A nanowell plate always uses its own.")
    cytoplasm_channel: str | None = Field(
        default=None, description="stardist_seeded_watershed_cell only: the channel that shows the whole cell.")
    min_nucleus_area_px: int | None = Field(
        default=None, description="stardist_seeded_watershed_cell only: smaller nuclei are ignored, in pixels.")
    nucleus_diameter_um: float | None = Field(
        default=None, description="classical_threshold only: the usual nucleus diameter in micrometres.")
    cell_diameter_px: float | None = Field(
        default=None, description="The Cellpose methods on an ordinary plate: the cell diameter in pixels.")
    cell_diameter_um: float | None = Field(
        default=None, description="Nanowell plates only: the cell diameter in micrometres.")
    wells: list[str] | None = Field(default=None, description="The wells to analyse. Left out: all of them.")
    blank_wells: list[str] | None = Field(
        default=None, description="Wells the person confirmed have no cells and were imaged like the rest. A nanowell "
                                  "run takes one, to read confluence against; an ordinary run subtracts their "
                                  "background. []: there are none.")
    z_handling: Literal["max", "mean", "best_focus", "plane", "volume"] | None = Field(
        default=None, description="Z stacks only: measure the brightest value, the mean, the sharpest plane, one plane "
                                  "(analyze_z_plane in other), or the whole volume.")
    tile_grid: str | None = Field(
        default=None, description="Asked for when a nanowell plate's acquisition record does not place its images: rows by "
                                  'columns of images in a well, for example "5x5".')
    scan_order: str | None = Field(
        default=None, description='With tile_grid: the order they were taken in, for example "top-left-row-serpentine".')
    tile_overlap_percent: float | None = Field(
        default=None, description="With tile_grid: how much neighbouring images overlap.")
    pixel_size_um: float | None = Field(
        default=None, description="With tile_grid: the width of a pixel in micrometres.")
    filename_schema: str | None = Field(
        default=None, description="Only where All-Well reads the file names wrongly: what each part of a name is, like "
                                  "experiment:channel:well:fov:timepoint.")
    filename_separator: str | None = Field(default=None, description="With filename_schema: what stands between the parts.")
    other: dict[str, SettingValue] = Field(
        default={}, description="Other Analyze-form settings, as {name: value}, named as list_run_settings gives them.")


# The box is not required, as Claude's documentation asks: a client may leave an unticked one out. Left out is no.
class Approval(BaseModel):
    """What the person fills in when asked."""

    convert: bool = Field(default=False, description="Yes, convert these files. Without this tick nothing is started.")


class ReplaceReport(BaseModel):
    """What the person fills in when asked."""

    replace: bool = Field(default=False, description="Yes, write over this report. Without this tick nothing is written.")


class RunApproval(BaseModel):
    """What the person fills in when asked about a run."""

    run: bool = Field(default=False, description="Yes, run this analysis. Without this tick nothing is started.")


class ChangeApproval(BaseModel):
    """What the person fills in when asked about work on datasets."""

    agree: bool = Field(default=False, description="Yes, do this. Without this tick nothing is started.")


class NodeApproval(BaseModel):
    """What the person fills in when asked about a node to keep."""

    agree: bool = Field(default=False, description="Yes, ask for this node and keep it. Without this tick none is asked for.")


class StorageApproval(BaseModel):
    """What the person fills in when asked about folders to delete on a host."""

    agree: bool = Field(default=False, description="Yes, delete these folders for good. Without this tick nothing is deleted.")


class CountsApproval(BaseModel):
    """What the person fills in when asked about spot counts to write."""

    agree: bool = Field(default=False, description="Yes, write these counts into the tables. Without this tick nothing is written.")


class WatchApproval(BaseModel):
    """What the person fills in when asked about work that starts later by itself."""

    agree: bool = Field(description="Yes, watch the folder, and do all of this when it has settled, without asking me again.")


class Answer(BaseModel):
    """The worker's answer, whatever it holds, and what this server has to add."""

    model_config = ConfigDict(extra="allow")

    server_notices: list[str] = Field(
        default=[], description="Present when something changed since the last call, such as All-Well being restarted.")


class PictureAnswer(Answer):
    """What the picture shows, read back from All-Well after it was drawn."""

    drawn: dict[str, Any] = Field(description="What is in the picture: names, settings in force, values and n.")


class TryAnswer(Answer):
    """What a try found, or, while StarDist is still at it, how far it is."""

    drawn: dict[str, Any] | None = Field(default=None, description="What is in the picture: the frame, the settings in force and the cells.")
    going: dict[str, Any] | None = Field(default=None, description="The job that is still segmenting. There is no picture yet.")


Folder = Annotated[str, Field(description="The absolute path of the folder.")]
Channel = Annotated[str, Field(description="A fluorescence channel, as open_dataset lists it.")]
Hours = Annotated[float, Field(description="A timepoint in hours, as open_dataset lists it.")]

Metric = Annotated[str | None, Field(description='What is measured in each nanowell, left out the page\'s: "n" (cell '
                                                 'count), "count_fc" (fold change of cell count from the first '
                                                 'timepoint), "growth_rate", "brightness" (needs channel) and others; '
                                                 "open_dataset lists all under nanowells, metrics. A population the "
                                                 "person names, such as T cells, is one of size_classes there; its "
                                                 'metrics carry its name ("T cells count fold change"). The name or '
                                                 "label is taken.")]
NanowellChannel = Annotated[str | None, Field(description="The channel, for a metric that has one.")]
At = Annotated[float | None, Field(description="Timepoint in hours, as open_dataset lists it. Left out: the page's, "
                                               "which is the last, or the first for the view array.")]
PageGroups = Annotated[list[Group], Field(description="Groups of wells. Empty: the dataset's own.")]
PageSettings = Annotated[dict[str, SettingValue], Field(
    description="Any other setting of the page, by the names list_settings gives. They apply to this figure alone.")]
MULTIVARIATE_VIEWS = ("What to draw; left out, the page's own view. Dimension reduction: each cell on two axes (method: dimred_method). Correlation: which "
                      "features go together. Clustering: kinds of cells, and each group's share of them. Faceting: one feature by well, "
                      "group or timepoint.")
SPATIAL_VIEWS = ("What to draw; left out, the page's own view. Of cells: Cell map, Nearest neighbour (the distance to the nearest other cell), Ripley (clustered or spread out, "
                 "by distance). Of colonies: Colony map, Colony size, Colony distribution (metric by colony). Within colonies: Intra-colony "
                 "map, Radial profile and Boundary vs interior (metric from the middle to the edge). Summary: one number a well over time.")
Cells = Annotated[CellRules | None, Field(description="For this request alone. Left out: the dataset's own gates and cutoffs.")]
First = Annotated[float | None, Field(description="Hours: where starting cells are counted and fold change is from. "
                                                  "Left out: the page's Baseline (each well's earliest unless another "
                                                  "was saved).")]
Rules = Annotated[NanowellRules, Field(description="Conditions beyond the dataset's Subset, and whether to lift the base rules.")]
NanowellSettings = Annotated[dict[str, SettingValue], Field(
    description='Other page settings, by the names list_settings gives, for example {"moving": 3, "cohort": true}.')]
Plane = Annotated[int | None, Field(description="One plane of a Z stack, from 1. Left out: what the run measured.")]
Projection = Annotated[Literal["max", "mean"] | None, Field(description="A projection of a Z stack's planes, instead of one plane.")]
GridWells = Annotated[list[str], Field(description="The wells to show, as open_dataset lists them. They stand in plate order. Left out: as saved.")]
GridChannels = Annotated[list[GridChannel], Field(description="The channels to show, each with how. One is the usual. Left out: as saved.")]
GridTimes = Annotated[list[float], Field(description="The timepoints in hours. Empty: as saved, else the last, or all on rows or columns.")]
GridFields = Annotated[list[str], Field(description="The fields of view of each well. Empty: as saved, else the first, or all on rows or columns.")]
GridRows = Annotated[list[GridAxis], Field(
    description='What the rows are: "well", "timepoint" or "field", with "channel" after it to give each channel a row of its '
                'own inside it. Left out with columns: as saved, where that fits, else wells down and time across.')]
GridColumns = Annotated[list[GridAxis], Field(description="What the columns are, likewise.")]
GridBands = Annotated[int | None, Field(description="Fold a long row into bands of this many columns.")]
GridBlend = Annotated[bool | None, Field(description="Blend the channels into one image.")]
GridPlate = Annotated[Literal["upright", "turned"] | None, Field(
    description='Put each well where it is on the plate ("turned": its letter across). For one field.')]
GridCrop = Annotated[list[int] | None, Field(
    description="[left, top, right, bottom] in image pixels, to show the same part of every image. []: whole images, without a saved crop.")]
GridProjection = Annotated[Literal["measured", "max", "mean"] | None, Field(
    description='A projection of a Z stack\'s planes, instead of one plane. "measured": what the run measured, without a saved plane.')]
SavedWindow = Annotated[bool, Field(description="Insist on the Display range saved on the Nanowells page. It is used anyway where "
                                                "there is one; this refuses where there is none.")]
Source = Annotated[str, Field(description=(
    "The absolute path of one CZI, ND2 or OME-TIFF file, or of the folder that holds such files or loose TIFF images."))]
Destination = Annotated[str, Field(description="The absolute path of the dataset folder to write. It need not exist. It "
                                               "cannot be a folder that holds the source files.")]
Settings = Annotated[ConversionSettings, Field(description="The conversion settings.")]
Analyse = Annotated[RunSettings, Field(description="The analysis settings.")]
DatasetFolder = Annotated[str | None, Field(
    description="Absolute path of the dataset folder, which holds the folder in. Leave out with after_job.")]
AfterJob = Annotated[str | None, Field(
    description="In place of path: the job_id of the job that is making the dataset. The run waits for it and starts only if it "
                "ends whole.")]
AfterJobs = Annotated[list[str], Field(description=(
    "The job_id of each job that is still making one of the datasets named here. The work waits for them and starts only if "
    "they end whole."))]
RunOn = Annotated[str | None, Field(
    description='"this computer" or a name list_run_targets gives. Left out: where the person\'s MCP window says, else '
                "the first saved connection, else this computer. Leave out unless the person says where.")]
SavedConnection = Annotated[str, Field(description="A slurm connection's name, as list_run_targets gives it.")]
Replace = Annotated[bool, Field(
    description="Measure again also the wells whose results are finished, writing over those results. Only when the person "
                "asked for that.")]
KeepNode = Annotated[bool | None, Field(
    description="Slurm only: ask for a node first and keep it after the run ends or fails, so the next run need not "
                "queue. Left out: the connection's setting, yes until the person turns it off. False only when the "
                "person wants none kept.")]
ForAnchors = Annotated[bool, Field(
    description="Run again, with the last run's own settings, exactly the wells whose nanowell anchors were set, moved or cleared "
                "since, as Re-run anchored wells on the Nanowells page does. Their results are replaced.")]
FirstDataset = Annotated[str, Field(description="The absolute path of dataset 1, the folder that holds in.")]
SecondDataset = Annotated[str, Field(description="The absolute path of dataset 2.")]
NewDataset = Annotated[str | None, Field(description=(
    "The absolute path of the new dataset's folder, outside the others. It need not exist, and must hold no dataset."))]
AddInPlace = Annotated[bool, Field(description=(
    "Add dataset 2's images to dataset 1's own raw archives, without a destination. Only when the person asked for just that."))]
CutInPlace = Annotated[bool, Field(description=(
    "DELETE what is not kept from this dataset's own raw images, for good, without a destination. Only when the person asked for "
    "just that. With nothing chosen to keep, it finishes such an edit that was interrupted."))]
Chosen = Annotated[list[str] | None, Field(description="Those to keep, as plan_subset's answer names them. Left out: all.")]
RecipeName = Annotated[str, Field(description="The recipe's name, as list_recipes gives it.")]
JobId = Annotated[str, Field(description="The job_id the tool that started the job answered with.")]
