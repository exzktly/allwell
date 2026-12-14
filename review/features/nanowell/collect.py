"""Read a nanowell-mode run's outputs into one table per dataset (tracker D1).

A nanowell run writes, beside the usual per-cell CSVs:

* ``nanowells/<well>.csv`` — one row per (timepoint, roster site): address, state, fractions, counts,
  confluence and per-channel site intensities (``pipeline/nanowell_task.SITE_COLUMNS``);
* ``nanowells/<well>_grid.json`` — per timepoint, how the well was located, with its status and reason;
* a ``nanowell`` block in ``pipeline_info.json`` carrying the scheme version.

The tables sit in a subdirectory because Review's loader reads every *top-level* ``*.csv`` as a well's cell
table (``review.core.load_controller.load_directory``); nothing here changes that.

**A scheme this version does not understand is refused, by name.** The scheme version states what the
columns and conventions mean; reading a later scheme as this one would draw numbers under the wrong meaning
with nothing to say so. A well whose grid record states another version is left out and named in
:attr:`NanowellData.problems`; a dataset whose sidecar does is refused whole.

**Time is each timepoint's one recorded start** (``in/acquisition.json``, tracker §3.0.1), in hours since the
earliest of them, so a rate over unevenly spaced acquisitions is per real hour. Only when the record cannot
give every timepoint a comparable start does the timepoint label stand in (``util.timepoint.parse_hours``),
and :attr:`NanowellData.time_source` says which was used — never a mixture of the two.

Qt-free.
"""

from __future__ import annotations

import functools
import json
import logging
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

from domain.nanowell_roster import roster_rule
from review.domain.acquisition_time import (
    label_hours, read_acquisition_record, record_candidates, recorded_hours,
)
from review.features.nanowell.background_compute import well_mode
from review.domain.qc_params import SIZE_COLS, SIZE_UNITS
from review.domain.z_view import is_volume_block
from util.acquisition_record import dataset_z
# A measurable timepoint at which the nanowell's own rim was out of focus: named by the rule's module, because the
# app-wide inclusion layer reaches the same verdict and may not import this feature.
from review.domain.nanowell_rim_focus import OUT_OF_FOCUS  # noqa: F401 — re-exported for the page's modules
# Where a dataset's nanowell tables are: one answer, shared with the app-wide focus layer that reads them too.
from review.data.nanowell_focus_gate import NANOWELL_DIR, nanowell_dir  # noqa: F401

log = logging.getLogger("review")

#: Scheme versions this reader understands (the pipeline's ``nanowell_task.SCHEME_VERSION`` when it was written).
SUPPORTED_SCHEMES = frozenset({1})

#: The states a site can be recorded in (pipeline ``nanowell_measure``), and the two Review adds for a timepoint
#: at which a nanowell has no row: the timepoint was not addressed, or it was not located at all.
MEASURED, EMPTY, OCCLUDED, CLIPPED = "measured", "empty", "occluded", "clipped"
UNADDRESSED, NOT_LOCATED = "unaddressed", "not_located"
#: A timepoint whose addresses the identity check found naming other nanowells than the well's reference timepoint
#: does (``pipeline.nanowell_identity``): its rows are kept out of every join over time, with the check's reason.
IDENTITY_CONTRADICTED = "identity_contradicted"
#: A timepoint of a tile the analysis leaves out as a whole field — the run's field-quality flag, a field excluded
#: by hand in QC triage, or a field not among the FOVs chosen on Cell Gating (``cell_gate_compute.FIELD_LAYERS``):
#: every nanowell that tile owns there is left out, an empty one as much as a loaded one, with no value at all.
FIELD_EXCLUDED = "field_excluded"
#: States whose contents metrics are defined (tracker §3.5).
MEASURABLE = frozenset({MEASURED, EMPTY})

#: A whole-volume run's per-cell volume (µm³; ``pipeline.zstack_quantify``), and the per-nanowell mean of it the page's
#: Cell volume metric is made from.
VOLUME_COLUMN = "volume_um3"
#: The volume columns a cell table can carry, the one read first: µm³ when the voxel's size is known, else the
#: voxels (``qc_params.SIZE_UNITS`` names the unit of each). One run's tables are read on one of them
#: (:attr:`NanowellData.volume_column`).
VOLUME_COLUMNS = tuple(SIZE_UNITS)
CELL_VOLUME = "cell_volume"
#: The metrics-frame column (``series_compute.site_metrics``) and the page's metric key made from :data:`CELL_VOLUME`.
VOLUME_METRIC = "volume"

_BOOL_COLUMNS = ("detected", "fused", "partially_visible", "count_disagreement")
_NUMERIC_COLUMNS = ("nw_q", "nw_r", "nw_ring", "well_x_um", "well_y_um", "radius_um", "imaged_fraction",
                    "visible_fraction", "focus", "n_cells", "confluence", "area_est_cells",
                    "level_offset", "level_gain", "segmenter_floor", "segmenter_contrast")


class NanowellSchemeError(ValueError):
    """The dataset states a nanowell scheme this version does not understand."""


@dataclass
class NanowellData:
    """Every well's nanowell rows, the grid records, and the time axis they are drawn against."""

    #: One row per (well, timepoint, roster site) with a ``well`` column; ``nw_q`` / ``nw_r`` are NaN on an
    #: unaddressed timepoint. ``time_h`` is the timepoint's time (see ``time_source``).
    sites: pd.DataFrame
    #: ``well -> {timepoint -> grid block}``, as the pipeline wrote it.
    grids: dict = field(default_factory=dict)
    #: ``timepoint -> hours``; a timepoint with no time is absent.
    times_h: dict = field(default_factory=dict)
    #: ``"recorded"`` (the acquisition record's starts), ``"label"`` (parsed timepoint labels), or ``None``.
    time_source: str | None = None
    #: Why the record's times were not used, when they were not.
    time_note: str = ""
    #: Fluorescence channels with site intensities (``<token>_integrated`` columns).
    channels: list = field(default_factory=list)
    #: The fluorescence channels the run read images of (the sidecar's ``fluor_tokens`` less the phase channel, and
    #: every channel with site intensities), spelled as the tables spell them where they have one: what the crops
    #: and the full-resolution montage can be drawn from besides the phase image.
    image_channels: list = field(default_factory=list)
    #: ``channel -> why`` for each of :attr:`image_channels` with no site intensities, so the page can say why a
    #: channel the run read offers no Cell fluorescence or Nanowell fluorescence rather than leaving it out without a word.
    unmeasured_channels: dict = field(default_factory=dict)
    #: Wells left out and why, as sentences.
    problems: list = field(default_factory=list)
    #: ``well -> what its fluorescence was measured above`` (``background_compute``: ``floor``, ``empty_well``, or
    #: ``none`` for a run whose site table has no ``<channel>_background`` column).
    fluor_backgrounds: dict = field(default_factory=dict)
    #: The empty reference well the run named, for a sentence that names it ("" when none was).
    empty_well: str = ""
    #: ``well -> the rule its roster was decided by`` (``domain.nanowell_roster``): a dataset can mix them.
    roster_rules: dict = field(default_factory=dict)
    #: ``well -> why`` for a well an incremental run analysed again over every timepoint (tracker X35a-R8).
    reanalysed: dict = field(default_factory=dict)
    #: ``well -> {timepoint -> (verdict, reason)}``: whether each timepoint's addresses name the same nanowells as
    #: the well's reference timepoint (``pipeline.nanowell_identity``; ``not_checked`` without a current sidecar).
    identity: dict = field(default_factory=dict)
    #: ``well -> {timepoint -> addresses}`` that a ``partial`` timepoint leaves out of every comparison over time.
    identity_excluded: dict = field(default_factory=dict)
    #: Where the run's files are, for the readers of images (crops, montages): the output folder holding
    #: ``nanowells/``, and the input folder holding ``<well>.zip`` (``None`` when it is not beside the data).
    out_dir: Path | None = None
    in_dir: Path | None = None
    #: ``timepoint -> {"pixel_size_um": {...}, "tile_size_px": {...}}`` from the sidecar's acquisition block.
    acquisition: dict = field(default_factory=dict)
    #: ``well -> the per-cell CSV holding its cells``, found while reading their brightness: where the Array view's
    #: Cells layer reads a well's cell positions (:func:`cell_positions`), one well at a time.
    cell_tables: dict = field(default_factory=dict)
    #: The filename schema, separator and phase token the run read its images with (for the crop reader).
    schema: str = ""
    separator: str = ""
    phase_token: str = ""
    #: The dataset's ``pipeline_info.json`` ``z`` block (``{}`` for a run from before Z handling): what the readers of
    #: the raw tiles need to tell which plane each image is.
    z_block: dict = field(default_factory=dict)
    #: The column the cells' volume was read from (``volume_um3``, or ``volume_vox`` where the voxel's size is unknown),
    #: which the Cell volume metric's label names the unit of (``qc_params.SIZE_UNITS``).
    volume_column: str = VOLUME_COLUMN
    #: The dataset's acquisition record (``None`` when absent): what the sentence naming the Z handling counts planes
    #: against, and where :attr:`z_kept` comes from.
    z_record: dict | None = None
    #: The acquisition's 0-based index of each page of a file a converter cut (``z_plane_indices_kept``), or ``None`` for
    #: a dataset whose files hold every plane. The ``z`` block's indices are the acquisition's, and a read of a tile
    #: carries this so the decode door finds the page that holds each.
    z_kept: tuple | None = None
    #: Every well with a nanowell table in the folder, read or not: the tables are read only for the wells asked
    #: for (:func:`load_nanowell_data`), and this is what tells a well that was not read from one with no table.
    available: list = field(default_factory=list)

    @property
    def is_volume(self) -> bool:
        """Whether the run measured whole volumes (the ``z`` block's ``handling == "volume"``,
        ``review.domain.z_view.is_volume_block``): it then has a per-cell volume, and its measures say which plane or
        volume each comes from (``distribution_compute.VOLUME_LABELS``)."""
        return is_volume_block(self.z_block)

    @property
    def wells(self) -> list[str]:
        """The wells with rows in :attr:`sites`, sorted. Read many times per redraw (``controller.page_groups``,
        ``tableless_wells``, …), and ``unique`` over every row of a sixteen-well plate is milliseconds each time, so
        the answer is kept for the frame it was computed from: a table replaced, or one whose length changed, is
        computed again. A copy is returned, so a caller's edit never reaches the kept list."""
        sites = self.sites
        key = (id(sites), len(sites))
        kept = self.__dict__.get("_wells_for")
        if kept is None or kept[0] != key:
            kept = (key, sorted(sites["well"].unique()) if len(sites) else [])
            self.__dict__["_wells_for"] = kept
        return list(kept[1])

    def timepoints(self, well: str | None = None) -> list[str]:
        """Timepoints in time order (by ``time_h``, unknown times last, then by label)."""
        rows = self.sites if well is None else self.sites[self.sites["well"] == well]
        found = set(rows["timepoint"]) if len(rows) else set()
        if well is not None:
            found |= set(self.grids.get(well, {}))
        return self.order(found)

    def order(self, timepoints) -> list[str]:
        """*timepoints* in time order: by ``time_h``, timepoints without a time last, ties by label."""
        return sorted(timepoints, key=lambda tp: (tp not in self.times_h, self.times_h.get(tp, 0.0), tp))


def _sidecar(data_dir: Path) -> dict:
    from review.domain.viewer_state import resolve_pipeline_info_path

    path = resolve_pipeline_info_path(data_dir)
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        log.warning("Could not read %s: %s", path, exc)
        return {}
    return payload if isinstance(payload, dict) else {}


def _bool(series: pd.Series) -> pd.Series:
    text = series.astype("string").str.strip().str.lower()
    return text.map({"true": True, "false": False, "1": True, "0": False}).astype("object")


def _read_well_table(path: Path, well: str) -> pd.DataFrame:
    frame = pd.read_csv(path, dtype={"timepoint": str, "state": str, "geometry": str, "owner": str},
                        keep_default_na=True)
    for column in _NUMERIC_COLUMNS:
        if column in frame:
            frame[column] = pd.to_numeric(frame[column], errors="coerce")
    for column in _BOOL_COLUMNS:
        if column in frame:
            frame[column] = _bool(frame[column])
    for column in frame.columns:
        if column.endswith(("_integrated", "_mean_bg", "_background")):
            frame[column] = pd.to_numeric(frame[column], errors="coerce")
    frame.insert(0, "well", well)
    return frame


def _with_pattern_calibration(acquisition: dict, sidecar: dict, timepoints) -> dict:
    """A run placed from a scan pattern (no acquisition record, tracker P15) states its pixel size in its settings
    and has no acquisition block: give each timepoint that pixel size, and no tile size, which the run read from
    each image and did not record — Array QC then marks each tile's corner rather than guessing its outline."""
    settings = (sidecar.get("nanowell") or {}).get("settings") or {}
    pattern = settings.get("pattern") if isinstance(settings, dict) else None
    pixel = pattern.get("pixel_size_um") if isinstance(pattern, dict) else None
    if not isinstance(pixel, (int, float)) or isinstance(pixel, bool) or pixel <= 0:
        return acquisition
    for tp in timepoints:
        acquisition.setdefault(tp, {"pixel_size_um": {"x": float(pixel), "y": float(pixel)}, "tile_size_px": {}})
    return acquisition


_record_candidates = record_candidates


def in_dir_for(data_dir: Path) -> Path | None:
    """The acquisition's ``in/`` folder beside the dataset (where the anchors file lives), or ``None``."""
    return next((p.parent for p in _record_candidates(Path(data_dir)) if p.parent.is_dir()), None)


def _times(data_dir: Path, timepoints) -> tuple[dict, str | None, str]:
    record, why = read_acquisition_record(data_dir)
    hours, reason = recorded_hours(record, timepoints) if record is not None else ({}, why)
    if hours:
        return hours, "recorded", ""
    labels = label_hours(timepoints)
    if labels and len(labels) == len(set(timepoints)):
        return labels, "label", f"Times are read from the timepoint labels because {reason}."
    # Never a partial axis: a growth rate over the timepoints whose labels happen to parse is a rate over a
    # different series from the one shown.
    return {}, None, (f"Times are unknown because {reason} and not every timepoint label is a time; "
                      "nothing measured against time is defined.")


def timepoint_hours(data_dir, timepoints) -> dict:
    """``timepoint -> hours`` for *timepoints*, as the page's tables get them (the acquisition record, else the
    labels), without reading any table: the QC view orders a plate's timepoints with it before any well is read."""
    return _times(Path(data_dir), list(timepoints))[0]


def is_volume(data) -> bool:
    """Whether *data* (a :class:`NanowellData`, or ``None`` before a dataset is loaded) is a whole-volume run's: the one
    predicate every caller asks (:attr:`NanowellData.is_volume`)."""
    return bool(getattr(data, "is_volume", False))


def volume_of(data) -> str:
    """The column *data*'s cells' volume is read from (:attr:`NanowellData.volume_column`) when it is a whole-volume
    run's, else ``""``: the *volume* argument of the label functions, falsy for a dataset with no volume and naming the
    unit of one that has it."""
    return str(data.volume_column) if is_volume(data) else ""


def volume_column_of(columns) -> str:
    """The volume column of a cell table with *columns* (:data:`VOLUME_COLUMNS`, first present), or ``""`` for one with
    none (a 2-D run's, or a volume run whose cells have none)."""
    present = set(columns)
    return next((c for c in VOLUME_COLUMNS if c in present), "")


def _cell_brightness(paths, well: str | None = None, tables: dict | None = None) -> pd.DataFrame | None:
    """Mean per-cell intensity per (well, timepoint, nanowell), one ``brightness_<token>`` column per
    ``<token>_mean_intensity`` column, from the per-cell CSVs at *paths*; only *well*'s rows when one is named. A
    whole-volume run's cell table also has each cell's volume (``volume_um3``, or ``volume_vox`` when the voxel's size is
    unknown: :data:`VOLUME_COLUMNS`), whose mean per nanowell is the ``cell_volume`` column (read in the same pass, by the
    same grouping); the result's ``attrs["volume_column"]`` names the column read.
    Which of the columns are fluorescence channels is decided when the wells are put together
    (:func:`_assemble`), from the site tables. *tables*, when given, is filled with ``well -> the CSV holding its
    cells`` (the first that does), for the Cells layer (:func:`cell_positions`).
    """
    frames = []
    for path in paths:
        try:
            header = pd.read_csv(path, nrows=0).columns
        except (OSError, ValueError, pd.errors.EmptyDataError):
            continue
        wanted = [c for c in ("well", "timepoint", "nw_q", "nw_r") if c in header]
        if len(wanted) < 4:
            continue                                       # not a nanowell-mode cell table
        intensity = [c for c in header if c.endswith("_mean_intensity")]
        volume = [c for c in VOLUME_COLUMNS if c in header][:1]
        frame = pd.read_csv(path, usecols=wanted + intensity + volume, dtype={"timepoint": str, "well": str})
        if well is not None:
            frame = frame[frame["well"] == well]
        frames.append(frame)
        if tables is not None:
            for named in frame["well"].dropna().unique():
                tables.setdefault(str(named), path)
            if well is not None and Path(path).name.split(".csv")[0].endswith(f"_{well}"):
                # The well's own table with no rows is a run that measured it and counted no cell
                # (pipeline/nanowell_task.write_empty_cells_csv), not a well without a cell table.
                tables.setdefault(well, path)
    if not frames:
        return None
    cells = pd.concat(frames, ignore_index=True)
    cells = cells.dropna(subset=["nw_q", "nw_r"])
    if cells.empty:
        return None
    grouped = cells.groupby(["well", "timepoint", "nw_q", "nw_r"], sort=False)
    columns = [c for c in cells.columns if c.endswith("_mean_intensity")]
    volume_column = volume_column_of(cells.columns)            # µm³ first: a voxel-only file's cells then add no volume
    wanted_means = columns + ([volume_column] if volume_column else [])
    out = grouped[wanted_means].mean() if wanted_means else grouped.size().to_frame("_n").drop(columns="_n")
    out.columns = [CELL_VOLUME if c == volume_column else f"brightness_{c[: -len('_mean_intensity')]}"
                   for c in wanted_means]
    out = out.reset_index()
    out.attrs["volume_column"] = volume_column
    return out


def _cell_files_of(well: str, cell_files, wells) -> list[Path]:
    """The per-cell CSVs that can hold *well*'s cells: its own (``<prefix>_<well>.csv``, as the pipeline names
    them) and any that name no well of the dataset (a table made by hand or by merging, which may hold
    several). A file named for another well is not opened."""
    def named_well(path: Path) -> str | None:
        stem = path.name.split(".csv")[0]
        return next((w for w in wells if stem.endswith(f"_{w}")), None)

    return [p for p in cell_files if named_well(p) in (well, None)]


@dataclass
class WellPart:
    """One well's share of :class:`NanowellData`, read once and kept, so a well selected again is not read
    again: its site table (``None`` with :attr:`problem` saying why it was left out), its grid record's
    timepoints, roster rule and re-analysis note, and its cells' brightness."""
    well: str
    table: pd.DataFrame | None = None
    grid: dict = field(default_factory=dict)
    roster_rule: object = None
    reanalysed: str = ""
    problem: str = ""
    #: What its fluorescence was measured above (``background_compute.well_mode``).
    background: str = "floor"
    brightness: pd.DataFrame | None = None
    #: The volume column :attr:`brightness`' ``cell_volume`` was read from (:data:`VOLUME_COLUMNS`), ``""`` for none.
    volume_column: str = ""
    cell_table: Path | None = None          # the CSV holding its cells, for the Cells layer
    #: ``timepoint -> (verdict, reason)`` from the identity check's sidecar (``pipeline.nanowell_identity.verdicts``):
    #: ``not_checked`` for every timepoint when there is no current sidecar.
    identity: dict = field(default_factory=dict)
    #: ``timepoint -> addresses`` a ``partial`` timepoint leaves out (``pipeline.nanowell_identity.exclusions``).
    identity_excluded: dict = field(default_factory=dict)


def read_well_part(folder: Path, well: str, cell_files, wells) -> WellPart:
    """*well*'s table, grid record and cells' brightness, or a part whose :attr:`WellPart.problem` says why it
    cannot be used."""
    path = folder / f"{well}.csv"
    grid_path = folder / f"{well}_grid.json"
    try:
        grid = json.loads(grid_path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return WellPart(well, problem=f"{well}: its grid record ({grid_path.name}) is missing, so its timepoints' "
                                      "status is unknown; the well is left out.")
    except (OSError, ValueError) as exc:
        return WellPart(well, problem=f"{well}: its grid record cannot be read ({exc}); the well is left out.")
    if grid.get("scheme_version") not in SUPPORTED_SCHEMES:
        return WellPart(well, problem=f"{well}: scheme version {grid.get('scheme_version')!r} is not one this "
                                      f"version reads ({sorted(SUPPORTED_SCHEMES)}); the well is left out.")
    try:
        table = _read_well_table(path, well)
    except (OSError, ValueError, pd.errors.ParserError) as exc:
        return WellPart(well, problem=f"{well}: its nanowell table cannot be read ({exc}); the well is left out.")
    repeated = table[table["nw_q"].notna()].duplicated(["timepoint", "nw_q", "nw_r"], keep=False)
    if repeated.any():
        first = table[table["nw_q"].notna()][repeated].iloc[0]
        return WellPart(well, problem=f"{well}: {int(repeated.sum())} rows repeat an address at one timepoint "
                                      f"(e.g. ({int(first['nw_q'])}, {int(first['nw_r'])}) at "
                                      f"{first['timepoint']}), so its nanowells cannot be followed over time; "
                                      "the well is left out.")
    timepoints = grid.get("timepoints") or {}
    # A well the run placed no array in writes a header-only table: read as zero rows it adds no well to the data
    # and would be dropped without a word, the reason sitting unread in its grid record. Say it (CLAUDE.md §7).
    empty = _no_sites_problem(well, timepoints) if table.empty else ""
    tables: dict = {}
    brightness = _cell_brightness(_cell_files_of(well, cell_files, wells), well, tables)
    from pipeline.nanowell_identity import exclusions, verdicts

    return WellPart(well, table=table, grid=timepoints, problem=empty,
                    background=well_mode(table.columns, grid.get("settings")),
                    roster_rule=roster_rule(grid.get("array_radius")),
                    reanalysed=(grid.get("array_radius") or {}).get("reanalysed_because") or "",
                    brightness=brightness,
                    volume_column=str(brightness.attrs.get("volume_column", "")) if brightness is not None else "",
                    cell_table=tables.get(well),
                    identity=verdicts(folder.parent, well, list(grid.get("timepoints") or {})),
                    identity_excluded=exclusions(folder.parent, well))


def _no_sites_problem(well: str, timepoints: dict) -> str:
    """Why *well*'s table has no rows, from its grid record: each timepoint's status and reason, timepoints that
    share both named together, in the record's order."""
    by_cause: dict = {}
    for tp, block in timepoints.items():
        block = block if isinstance(block, dict) else {}
        status, reason = str(block.get("status") or "no status"), str(block.get("reason") or "").strip()
        by_cause.setdefault(f"{status} ({reason})" if reason else status, []).append(str(tp))
    causes = "; ".join(f"{', '.join(tps)}: {cause}" for cause, tps in by_cause.items())
    return (f"{well}: the run found no nanowell to measure at any timepoint, so its nanowell table has no rows"
            + (f" — {causes}." if causes else ", and its grid record names no timepoint."))


def _phase_token(sidecar: dict) -> str:
    """The run's phase channel token, lower-cased ("" when not stated).

    The pipeline writes site intensities for every channel it loads, the phase channel included; a phase
    image's "brightness" is not fluorescence, so it is not offered as a fluorescence channel.
    """
    from review.domain.channel_roles import phase_channel

    return phase_channel(sidecar)


def _image_channels(sidecar: dict, phase: str, channels: list, *, read_any: bool) -> tuple[list, dict]:
    """``(image channels, {channel: why it has no site intensities})``: every fluorescence channel the run read, in
    the sidecar's order, then any the tables carry that the sidecar does not name. A channel is spelled as the tables
    spell it when they carry it (the image reader matches names case-insensitively either way). The phase channel is
    never one: its images are what the crops show by default."""
    listed = sidecar.get("fluor_tokens")
    listed = [str(t).strip() for t in listed if str(t).strip()] if isinstance(listed, list) else []
    by_lower = {c.lower(): c for c in channels}
    out: list = []
    for token in [*listed, *channels]:
        spelled = by_lower.get(token.lower(), token)
        if token.lower() != phase and spelled.lower() not in {c.lower() for c in out}:
            out.append(spelled)
    unmeasured = {}
    if read_any:
        for token in out:
            if token.lower() not in by_lower:
                unmeasured[token] = (f"The run read {token} images, but the nanowell tables of the wells shown carry "
                                     f"no {token}_integrated column, so there is no {token} cell or nanowell fluorescence "
                                     f"to draw. Re-run the wells with {token} among the fluorescence channels to "
                                     f"measure it.")
    return out, unmeasured


def nanowell_wells(folder: Path) -> list[str]:
    """Every well with a nanowell table in *folder* (``nanowells/<well>.csv``), in name order; nothing is read."""
    return [path.stem for path in sorted(folder.glob("*.csv"))]


def site_channels(data_dir, wells) -> list[str] | None:
    """The fluorescence channels :func:`load_nanowell_data` would report for *wells* (``NanowellData.channels``),
    read from the site tables' header rows alone; ``None`` for a dataset with no nanowell tables or a scheme this
    version does not read (where :func:`load_nanowell_data` returns nothing or raises).

    For a caller that needs only the metric *names* — the per-cell Scatter's "Nanowell ▸" picker entries — and must
    not read and compute whole tables to get them: building those pickers on the GUI thread while a plate opened
    cost seconds. The one difference: a well whose table :func:`read_well_part` would refuse (no grid record,
    repeated addresses) still contributes its columns here, so a channel only such a well carries is offered and
    then draws no rows, which its plot's footer explains."""
    found = _site_headers(data_dir, wells)
    if found is None:
        return None
    sidecar, headers = found
    columns = {c for header in headers.values() for c in header}
    phase = _phase_token(sidecar)
    return sorted({c[: -len("_integrated")] for c in columns if c.endswith("_integrated")}
                  - {c for c in (c[: -len("_integrated")] for c in columns) if c.lower() == phase})


def site_is_volume(data_dir) -> bool:
    """Whether the dataset at *data_dir* is a whole-volume run (:attr:`NanowellData.is_volume`), from its sidecar alone, for a
    caller that lists the metrics without reading any table."""
    return is_volume_block(_sidecar(Path(data_dir)).get("z"))


def site_volume_column(data_dir) -> str:
    """The volume column :func:`load_nanowell_data` would read the dataset's cells' volume from
    (:attr:`NanowellData.volume_column`), read from the cell tables' header rows alone; ``""`` for a dataset that is not a
    whole-volume run. A volume run whose tables name no volume column reads as ``volume_um3``, the default."""
    from util.csv_gz import glob_csvs

    if not site_is_volume(data_dir):
        return ""
    folder = nanowell_dir(Path(data_dir))
    if folder is None:
        return VOLUME_COLUMN
    found = set()
    for path in glob_csvs(folder.parent):
        try:
            found.add(volume_column_of(pd.read_csv(path, nrows=0).columns))
        except (OSError, ValueError, pd.errors.EmptyDataError):
            continue
    return next((c for c in VOLUME_COLUMNS if c in found), VOLUME_COLUMN)


def site_backgrounds(data_dir, wells) -> dict:
    """``well -> what its fluorescence was measured above`` (``background_compute.well_mode``) for *wells*, from the
    site tables' header rows and the run's settings, as :func:`site_channels` reads them; ``{}`` where it would
    return ``None``. :func:`load_nanowell_data` reads each well's own grid record instead, which a merged plate
    can make differ from the dataset's settings."""
    found = _site_headers(data_dir, wells)
    if found is None:
        return {}
    sidecar, headers = found
    settings = (sidecar.get("nanowell") or {}).get("settings") if isinstance(sidecar.get("nanowell"), dict) else None
    return {well: well_mode(header, settings) for well, header in headers.items()}


def _site_headers(data_dir, wells) -> tuple[dict, dict] | None:
    """``(sidecar, {well: its site table's columns})`` for the readable tables of *wells*, or ``None`` for a dataset
    with no nanowell tables or a scheme this version does not read."""
    data_dir = Path(data_dir)
    folder = nanowell_dir(data_dir)
    if folder is None:
        return None
    sidecar = _sidecar(data_dir)
    block = sidecar.get("nanowell")
    if isinstance(block, dict) and block.get("scheme_version") not in SUPPORTED_SCHEMES:
        return None
    wanted = set(wells)
    headers: dict = {}
    for well in nanowell_wells(folder):
        if well not in wanted:
            continue
        try:
            headers[well] = list(pd.read_csv(folder / f"{well}.csv", nrows=0).columns)
        except (OSError, ValueError, pd.errors.ParserError):
            continue                                  # unreadable: load_nanowell_data leaves the well out too
    return sidecar, headers


def load_nanowell_data(data_dir, wells=None, parts: dict | None = None, on_well=None) -> NanowellData | None:
    """The dataset's nanowell tables, or ``None`` for a dataset that was not run in nanowell mode.

    Only the tables of *wells* are read (every well's when ``None``): a plate of a hundred wells is not read
    whole to draw the three selected. *parts* (``well -> WellPart``) holds wells already read, which are used
    as they are, and receives each well read now, so the caller can keep it and a well selected again is not
    read again. :attr:`NanowellData.available` lists every well with a table, read or not.

    *on_well(done, total)*, when given, is called before the first table is read and after each one, counting
    only the wells read now (those already in *parts* cost nothing), so a page can show how far a long read has
    got. It is called on whatever thread runs the load.

    Raises :class:`NanowellSchemeError` when the sidecar states a scheme this version does not understand.
    """
    from util.csv_gz import glob_csvs

    data_dir = Path(data_dir)
    folder = nanowell_dir(data_dir)
    if folder is None:
        return None
    sidecar = _sidecar(data_dir)
    block = sidecar.get("nanowell")
    if isinstance(block, dict) and block.get("scheme_version") not in SUPPORTED_SCHEMES:
        raise NanowellSchemeError(
            f"This dataset's nanowell tables use scheme version {block.get('scheme_version')!r}; this version of "
            f"All-Well reads {sorted(SUPPORTED_SCHEMES)}. Open it with the version that analysed it, or re-run "
            "the analysis.")
    available = nanowell_wells(folder)
    asked = available if wells is None else [w for w in available if w in set(wells)]
    parts = {} if parts is None else parts
    missing = [w for w in asked if w not in parts]
    if missing:
        # Listed once (a name glob, nothing opened) and shared by every well read now.
        cell_files = glob_csvs(folder.parent)
        if on_well is not None:
            on_well(0, len(missing))
        for k, well in enumerate(missing, start=1):
            parts[well] = read_well_part(folder, well, cell_files, available)
            if on_well is not None:
                on_well(k, len(missing))
    return _assemble(data_dir, folder, sidecar, [parts[w] for w in asked], available)


def _z_record_and_kept(data_dir) -> tuple[dict | None, tuple | None]:
    """The acquisition record and the plane indices the dataset kept.

    The kept list is what maps a recorded (acquisition) plane index to the
    page that holds it in a stack a cut shortened; None when the record names
    none.
    """
    record, _why = read_acquisition_record(data_dir)
    return record, (dataset_z(record)["kept"] if record else None)


def _brightness_in_one_unit(parts: list) -> tuple[str, list]:
    """``(the volume column the dataset is read from, the wells' brightness frames)``: the first of
    :data:`VOLUME_COLUMNS` any well was read from (:data:`VOLUME_COLUMN` when none was), and a well measured in another
    unit has no volume in its frame rather than a number of a different unit."""
    in_use = {p.volume_column for p in parts if p.table is not None and p.volume_column}
    column = next((c for c in VOLUME_COLUMNS if c in in_use), VOLUME_COLUMN)
    return column, [p.brightness if p.volume_column in ("", column) else p.brightness.assign(**{CELL_VOLUME: np.nan})
                    for p in parts if p.table is not None and p.brightness is not None]


def _assemble(data_dir: Path, folder: Path, sidecar: dict, parts: list, available: list) -> NanowellData:
    """The wells of *parts* (in name order) put together as one :class:`NanowellData`."""
    frames = [p.table for p in parts if p.table is not None]
    grids = {p.well: p.grid for p in parts if p.table is not None}
    roster_rules = {p.well: p.roster_rule for p in parts if p.table is not None}
    backgrounds = {p.well: p.background for p in parts if p.table is not None}
    reanalysed = {p.well: p.reanalysed for p in parts if p.table is not None and p.reanalysed}
    identity = {p.well: dict(p.identity) for p in parts if p.table is not None}
    identity_excluded = {p.well: dict(p.identity_excluded) for p in parts
                         if p.table is not None and p.identity_excluded}
    problems = [p.problem for p in parts if p.problem]
    sites = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=["well", "timepoint"])
    phase = _phase_token(sidecar)
    channels = sorted({c[: -len("_integrated")] for c in sites.columns if c.endswith("_integrated")}
                      - {c for c in (c[: -len("_integrated")] for c in sites.columns) if c.lower() == phase})
    image_channels, unmeasured = _image_channels(sidecar, phase, channels, read_any=bool(frames))
    timepoints = sorted(set(sites["timepoint"].dropna()) | {tp for g in grids.values() for tp in g})
    times_h, source, note = _times(data_dir, timepoints)
    keep = ["well", "timepoint", "nw_q", "nw_r", CELL_VOLUME] + [f"brightness_{ch}" for ch in channels]
    volume_column, found = _brightness_in_one_unit(parts)
    brightness = pd.concat(found, ignore_index=True) if found else None
    cell_tables = {p.well: p.cell_table for p in parts if p.table is not None and p.cell_table is not None}
    if brightness is not None and len(sites):
        sites = sites.merge(brightness[[c for c in keep if c in brightness]],
                            on=["well", "timepoint", "nw_q", "nw_r"], how="left")
    for channel in channels:
        if f"brightness_{channel}" not in sites:
            sites[f"brightness_{channel}"] = np.nan
    sites["time_h"] = sites["timepoint"].map(times_h).astype(float)
    acquisition = dict(sidecar.get("acquisition")) if isinstance(sidecar.get("acquisition"), dict) else {}
    acquisition = _with_pattern_calibration(acquisition, sidecar, timepoints)
    in_dir = in_dir_for(data_dir)
    z_record, z_kept = _z_record_and_kept(data_dir)
    options = sidecar.get("execution_options") if isinstance(sidecar.get("execution_options"), dict) else {}
    return NanowellData(sites=sites, grids=grids, times_h=times_h, time_source=source, time_note=note,
                        out_dir=folder.parent, in_dir=in_dir, acquisition=acquisition,
                        schema=str(options.get("filename_schema") or sidecar.get("schema") or ""),
                        separator=str(options.get("filename_sep") or sidecar.get("separator") or ""),
                        phase_token=str(options.get("phase_token") or sidecar.get("phase_token") or ""),
                        z_block=dict(sidecar["z"]) if isinstance(sidecar.get("z"), dict) else {},
                        volume_column=volume_column, z_record=z_record, z_kept=z_kept,
                        channels=channels, image_channels=image_channels, unmeasured_channels=unmeasured,
                        problems=problems, roster_rules=roster_rules, fluor_backgrounds=backgrounds,
                        empty_well=str(((sidecar.get("nanowell") or {}).get("settings") or {}).get("empty_well")
                                       or ""),
                        reanalysed=reanalysed, available=available, cell_tables=cell_tables, identity=identity,
                        identity_excluded=identity_excluded)


#: The columns of a nanowell run's cell table the Cells layer reads.
CELL_POSITION_COLUMNS = ("well", "timepoint", "nw_q", "nw_r", "well_x_um", "well_y_um")
#: Read too when the table has it: the tile each cell was counted in, which a field exclusion is stated in
#: (``cell_gate_compute.hidden_cells``).
CELL_FOV_COLUMN = "fov"
#: Read too when the table has it: the cell's label on that tile, which with the timepoint and ``fov`` names the cell's
#: outline (``cell_outline_compute``).
CELL_ID_COLUMN = "nucleus_id"
#: Read too when the table has them: the cell's size, which Cell Gating's size classes are judged on
#: (``review.domain.size_classes.area_column``, the debris gate's own ``qc_params.size_column``): the volume in a
#: whole-volume run, the footprint area in a 2-D one, so a crop can outline each cell in its class's colour.
CELL_SIZE_COLUMNS = SIZE_COLS


def cell_positions(data: NanowellData, well: str, timepoint: str) -> pd.DataFrame | None:
    """Every counted cell of *well* at *timepoint*: its nanowell's address, its centre in the well frame (µm) and,
    when the table has it, its tile (``fov``), from the run's cell table. ``None`` when the well has no cell table (a run that counted no cell, or one that
    could not count). The table is read whole once per file and kept while it is unchanged on disk, so stepping
    through a well's timepoints reads it once."""
    path = data.cell_tables.get(well)
    if path is None:
        return None
    try:
        stat = Path(path).stat()
    except OSError:
        return None
    frame = _read_cell_positions(str(path), stat.st_mtime_ns, stat.st_size)
    if frame is None:
        return None
    return frame[(frame["well"] == well) & (frame["timepoint"] == timepoint)]


@functools.lru_cache(maxsize=2)
def _read_cell_positions(path: str, _mtime_ns: int, _size: int) -> pd.DataFrame | None:
    """One cell table's positions; the modification time and size are the cache key, so an edited file is read
    again."""
    wanted = {*CELL_POSITION_COLUMNS, CELL_FOV_COLUMN, CELL_ID_COLUMN, *CELL_SIZE_COLUMNS}
    try:
        frame = pd.read_csv(path, usecols=lambda c: c in wanted,
                            dtype={"timepoint": str, "well": str, CELL_FOV_COLUMN: str})
    except (OSError, ValueError, pd.errors.ParserError) as exc:
        log.warning("Nanowells: the cell table %s cannot be read for the Cells layer (%s)", path, exc)
        return None
    missing = [c for c in CELL_POSITION_COLUMNS if c not in frame.columns]
    if missing:
        log.warning("Nanowells: the cell table %s cannot be read for the Cells layer (no %s column)", path,
                    ", ".join(missing))
        return None
    return frame.dropna(subset=["well_x_um", "well_y_um"])
