"""Save / load Cell Gating parameters inside ``pipeline_info.json``.

The pipeline writes pipeline_info.json as part of every analysis run. This
module overlays user-curated cell gating thresholds onto that file without
disturbing the pipeline-owned keys: it reads the existing JSON, sets /
replaces the ``cell_gating`` block (or removes it when every value is back
at its default), and writes the file back.

Schema written under the ``cell_gating`` key:

    {
        "fluor_gates":      {"gfp": 50.0, "mcherry": 0.0},
        "thresh_frac_on":   {"gfp": 60.0, "mcherry": 50.0},
        "thresh_count_on":  {"w3cy5": 4.0},
        "thresh_spots3d_on": {"w3cy5": 2.0},
        "use_scatter_gates": true,
        "fov_selection":    ["1", "2", "3"],
        "scatter_gates":    [{"x0": .., "y0": .., "x1": .., "y1": ..,
                              "x_col": "gfp_mean_intensity",
                              "y_col": "mcherry_mean_intensity"}],
    }

``thresh_frac_on`` is the ON cutoff for the fluorescence-intensity metrics;
``thresh_count_on`` is the separate one for the integer count metrics (smFISH
spot tallies). They are different rows because they are answers to questions on
different scales — "how bright before a cell is ON" against "how many spots
before a cell is ON" — and a single value cannot serve both.

``thresh_spots3d_on`` is a third, for the connected-spot count a whole-volume run writes beside the voxel count. Both are
tallies, but of different things (voxels in a cell against the spots they form), so neither is judged against the other's
cutoff; a sidecar written before that column existed has no such row, and the default applies.

``fov_selection`` restricts every calculation to the listed fields of view
(``review.data.fov_selection``); it is written only while a selection is set,
so its absence means every field counts.

Only non-default values are persisted, with one exception: an ON cutoff a person
set to the very value the channel starts at (50, or 0 for the nuclear channel) is
written, and a ``thresh_frac_on`` row that is in the file is the person's whatever
its number. A channel with none is absent. A version of All-Well that knows
nothing of this reads the same number either way.

``scatter_gates`` holds every drawn gate, used or not. ``use_scatter_gates`` and
``use_scatter_thresh`` say which layers use them, and each is written only while it
is on: a file with gates and neither flag has gates that decide nothing.
When every parameter is at default, the block is removed entirely so the
sidecar stays tidy.
"""

from __future__ import annotations

import json
import logging
import math
from collections.abc import Callable, Collection
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from util.json_write import JSON_READ_ERRORS
from review.persistence._io import update_json_atomic
from review.domain.viewer_state import resolve_pipeline_info_path
from util.fov import sort_key as fov_sort_key
from pipeline.zstack_record import (
    AUTO_THRESHOLD_KEY, has_user_gating, is_auto_value, z_setting, Z_SETTING_STAMP_KEY,
)


_logger = logging.getLogger("review.domain.gating_state")

PIPELINE_INFO_FILENAME = "pipeline_info.json"
CELL_GATING_KEY = "cell_gating"
#: The block's list of the channels whose ON cutoff was set to the very value the channel starts at. The value itself is in
#: ``thresh_frac_on``, where an older All-Well reads it. The list is needed because a run writes the nuclear channel's 0 there too.
SET_AT_START_KEY = "thresh_frac_on_set"


def pipeline_info_available(out_dir: Path) -> bool:
    """``True`` when *out_dir* has a writable pipeline_info.json sidecar."""
    return _resolve_pipeline_info_path(out_dir).exists()

DEFAULT_FLUOR_GATE = 0.0
DEFAULT_THRESH_FRAC_ON = 50.0
DEFAULT_THRESH_FRAC_ON_NUCLEAR = 0.0
DEFAULT_THRESH_COUNT_ON = -1.0

_EPS = 1e-9


def default_thresh_frac_on(channel: str, seg_channel_token: str = "") -> float:
    """The ON/OFF intensity cutoff *channel* starts at when nothing is saved.

    A readout channel starts at :data:`DEFAULT_THRESH_FRAC_ON`: "how bright must
    a cell be before it counts as ON" is a question about a fluorescence
    measurement, and a non-zero starting cut is the useful answer.

    The nuclear channel — the segmentation channel recorded as ``nuclear_token``
    in ``pipeline_info.json``, the one nuclei are *found* with — starts at
    :data:`DEFAULT_THRESH_FRAC_ON_NUCLEAR` (0.0, i.e. no cut). An ON/OFF
    brightness cut carries no meaning there: every segmented cell is by
    construction a detection in that channel, so the readout default only served
    to hide most nuclei from the Image Table's threshold / binary view.

    A value the user has actually set is unaffected — this is consulted only
    when a channel has no stored cutoff. Matching is case-insensitive on the
    normalised channel token; ratio keys (``ratio:<name>``) never match.
    """
    seg = str(seg_channel_token or "").strip().lower()
    chan = str(channel or "").strip().lower()
    if seg and chan == seg:
        return DEFAULT_THRESH_FRAC_ON_NUCLEAR
    return DEFAULT_THRESH_FRAC_ON


def default_thresh_count_on(channel: str = "") -> float:
    """The ON cutoff a *count* metric (an smFISH spot tally) starts at.

    :data:`DEFAULT_THRESH_COUNT_ON` sits below the minimum a tally can take. A
    cell is "on" when ``count > cutoff``, so -1.0 admits every cell including the
    zero-spot ones. Zero spots is a measurement — the cell was imaged, segmented,
    and found to carry no transcripts — and dropping those cells raises every
    reported mean and shrinks every N.

    This is the same convention the shape/morphology features use, and for the
    same reason: neither is a fluorescence intensity, so
    :data:`DEFAULT_THRESH_FRAC_ON` is not merely the wrong number for them, it is
    above the entire range the data can occupy and empties the plot.

    Unlike :func:`default_thresh_frac_on` the answer does not depend on which
    channel is asking — no channel's spot tally wants an intensity-scaled floor,
    and the segmentation channel carries no count column at all. The parameter is
    kept so the two defaults are interchangeable in the diff-against-default
    loops that decide what reaches the sidecar.

    A value the user has actually set is unaffected: this is consulted only when
    a channel has no stored count cutoff, and "the fraction of cells carrying more
    than N spots" stays a real question the Cell Gating tab can be asked.
    """
    return DEFAULT_THRESH_COUNT_ON


def default_thresh_spots3d_on(channel: str = "") -> float:
    """The ON cutoff the 3-D spot count (``<channel>_smfish_spots3d``) starts at: below the minimum a tally can take, as
    :func:`default_thresh_count_on` is and for the same reason (a cell with no spot was measured and is in the ON population).
    A separate function because it is a separate cutoff, kept in its own row, that happens to start at the same number."""
    return DEFAULT_THRESH_COUNT_ON


@dataclass(frozen=True)
class CutoffBank:
    """One column of ON cutoffs on the Cell Gating tab: the per-channel values the typed slice holds, the line-edits that
    type them, and the feature services that apply and reload them.

    The three banks (:data:`FRAC_BANK` for intensities, :data:`COUNT_BANK` for the voxel count, :data:`SPOTS3D_BANK` for the
    3-D spot count) are the same machinery over different columns, so every site that walks "each cutoff" walks
    :data:`CUTOFF_BANKS` instead of naming them. A further cutoff is still a row here *plus* the places that name a bank's
    field by hand: its ``CellGatingState`` field, its ``build_gating_block`` keyword (and its entry in that function's
    bank/values pairing), its tooltip words (``_COUNT_CELL_TEXT`` in the Cell Gating controller, the header tooltip in
    ``gating_compute._COUNT_HEADER_TIPS``, the Plotting band's quick-edit tooltip in
    ``channel_state_controller._QUICK_EDIT_COUNT_TIPS``), its key in ``pipeline.zstack_record.has_user_gating`` (written by
    hand because the pipeline may not import this module), the feature-service functions and runtime-edits registration the
    row names, and the metric it judges existing at all (``MetricDef``, ``COLUMN_METRIC_CHANNELS``, the ``ChannelState``
    field, the detection in ``data_loading``, ``VOLUME_ONLY_METRICS`` / ``NO_COLUMN_TIPS`` as it needs). The header's column,
    the box's grid column and whether the column exists in a dataset are derived from this table and the metric registry.
    """

    kind: str            # the key the edit handlers and the table walks go by
    values_attr: str     # ``CellGatingState`` field: channel key -> cutoff
    edits_attr: str      # the runtime's channel key -> QLineEdit map
    label: str           # the sidecar-facing name, as the user reads it ("ThreshCountOn")
    metric_key: str      # the count metric it judges (``""`` for the intensity bank)
    default: Callable[[str, str], float]  # (channel, segmentation token) -> the value an unset channel starts at
    changed_service: str  # the feature service that applies an edit of the bank
    load_service: str     # the feature service that pushes the slice's values onto the bank's edits
    quantity: str         # what the cutoff cuts, as a message names it ("intensity", "spot count", "3-D spot count")
    volume_quantity: str = ""  # what it cuts in a whole-volume dataset when that differs from ``quantity`` (``""``: the same)


FRAC_BANK = CutoffBank(
    "frac", "thresh_frac_on", "thresh_frac_edits", "ThreshFracOn", "",
    lambda channel, seg="": default_thresh_frac_on(channel, seg),
    "cell_gating.threshold_frac_on_changed", "cell_gating.load_threshold_frac_on", "intensity")
COUNT_BANK = CutoffBank(
    "count", "thresh_count_on", "thresh_count_edits", "ThreshCountOn", "smfish_count",
    lambda channel, seg="": default_thresh_count_on(channel),
    "cell_gating.threshold_count_on_changed", "cell_gating.load_threshold_count_on", "spot count", "voxel count")
SPOTS3D_BANK = CutoffBank(
    "spots3d", "thresh_spots3d_on", "thresh_spots3d_edits", "ThreshSpots3DOn", "smfish_spots3d",
    lambda channel, seg="": default_thresh_spots3d_on(channel),
    "cell_gating.threshold_spots3d_on_changed", "cell_gating.load_threshold_spots3d_on", "3-D spot count")

#: Every ON-cutoff bank, in the order the sidecar block lists them.
CUTOFF_BANKS: tuple[CutoffBank, ...] = (FRAC_BANK, COUNT_BANK, SPOTS3D_BANK)
#: The banks that cut a count metric (everything but the intensity one).
COUNT_CUTOFF_BANKS: tuple[CutoffBank, ...] = tuple(b for b in CUTOFF_BANKS if b.metric_key)


def bank_quantity(bank: CutoffBank, volume: bool) -> str:
    """What *bank*'s cutoff cuts, as a header or a message names it, in a dataset that is a whole-volume run when *volume*:
    ThreshCountOn cuts a cell's **voxels** there ("voxel count") and its spots in any other ("spot count"). The one rule the
    Cell Gating header, the Plotting band's quick-edit, the Cell Gating box's tooltip and the scatter's cut-cells notice ask."""
    return bank.volume_quantity if volume and bank.volume_quantity else bank.quantity


def bank_counts_voxels(bank: CutoffBank, volume: bool) -> bool:
    """Whether *bank*'s cutoff counts voxels (:func:`bank_quantity` is its :attr:`CutoffBank.volume_quantity`) here."""
    return bool(volume and bank.volume_quantity)


def cutoff_bank(kind: str) -> CutoffBank:
    """The bank whose :attr:`CutoffBank.kind` is *kind*."""
    return next(b for b in CUTOFF_BANKS if b.kind == kind)


def count_cutoff_values(cell_gating) -> dict[str, dict[str, float]]:
    """Every count bank's per-channel values as the keywords :func:`build_gating_block` takes them by
    (``thresh_count_on=``, ``thresh_spots3d_on=``, ...), copied. The one place a sidecar writer and a saved plot's
    snapshot turn the slice's count cutoffs into that block, so a further count bank reaches both by being a row."""
    return {bank.values_attr: dict(getattr(cell_gating, bank.values_attr)) for bank in COUNT_CUTOFF_BANKS}


def count_bank_for_metric(metric_key: str) -> CutoffBank:
    """The bank the count metric *metric_key* is judged against: its own when it has one (``smfish_spots3d``), else the
    voxel count's (any other count metric reads ThreshCountOn)."""
    return next((b for b in COUNT_CUTOFF_BANKS if b.metric_key == metric_key), COUNT_BANK)


# The sidecar lives at the dataset root even when the data dir is its
# ``out/`` child, so save and load have to agree on the fallback.
_resolve_pipeline_info_path = resolve_pipeline_info_path


def _is_default(value: float, default: float) -> bool:
    try:
        return math.isclose(float(value), float(default), abs_tol=_EPS)
    except (TypeError, ValueError):
        return True


def build_gating_block(
    fluor_gates: dict[str, float],
    thresh_frac_on: dict[str, float],
    scatter_gates: list | None = None,
    use_scatter_gates: bool = False,
    scatter_gate_choices_gating: list | None = None,
    scatter_gate_choices_thresh: list | None = None,
    use_scatter_thresh: bool = False,
    seg_channel_token: str = "",
    thresh_count_on: dict[str, float] | None = None,
    fov_selection: list | None = None,
    thresh_spots3d_on: dict[str, float] | None = None,
    own_cutoffs: Collection[str] = (),
) -> dict[str, Any]:
    """Snapshot non-default gating values as a JSON-friendly dict.

    Returns an empty dict when every value is at its default; callers can
    use that to decide whether to remove the block from the sidecar.

    ``scatter_gates`` (the rectangular gates drawn on the Scatter Plot, each a
    ``{x0,y0,x1,y1,x_col,y_col}`` dict) are persisted whenever there are any, with
    each layer's choice of them; ``use_scatter_gates`` and ``use_scatter_thresh``
    only while the layer is on. A reader asks the flags whether gates decide anything.

    ``own_cutoffs`` names the channels whose ON cutoff a person set
    (``CellGatingState.own_cutoffs``): theirs is written even at the starting value, and is then named in
    :data:`SET_AT_START_KEY`.

    ``seg_channel_token`` is the dataset's nuclear/segmentation channel, whose
    ThreshFracOn default differs (see :func:`default_thresh_frac_on`). It has to
    be known here or the diff-against-default would strip the wrong values:
    a nuclear cutoff the user deliberately raised to the readout default would
    be dropped, and the zero it starts at would be written out as if it were a
    deliberate choice.

    ``thresh_count_on`` carries the same shape for the *count* metrics, and needs
    no such channel knowledge: :func:`default_thresh_count_on` answers the same
    for every channel.

    ``thresh_spots3d_on`` is the same again for the 3-D spot count, in its own row (see the module docstring).

    ``fov_selection`` is the FOV labels every calculation is restricted to, or
    ``None`` for every field. ``None`` writes nothing; any list — an empty one
    included, which keeps no field at all — is written as given, sorted.
    """
    block: dict[str, Any] = {}
    fg_out: dict[str, float] = {}
    for ch, val in (fluor_gates or {}).items():
        if not _is_default(val, DEFAULT_FLUOR_GATE):
            fg_out[str(ch)] = float(val)
    if fg_out:
        block["fluor_gates"] = fg_out

    for bank, values in ((FRAC_BANK, thresh_frac_on), (COUNT_BANK, thresh_count_on), (SPOTS3D_BANK, thresh_spots3d_on)):
        off_default = {
            str(ch): float(val) for ch, val in (values or {}).items()
            if not _is_default(val, bank.default(ch, seg_channel_token)) or (bank is FRAC_BANK and ch in own_cutoffs)
        }
        if off_default:
            block[bank.values_attr] = off_default
        if (at_start := sorted(
                ch for ch, val in off_default.items() if _is_default(val, bank.default(ch, seg_channel_token)))):
            block[SET_AT_START_KEY] = at_start

    if fov_selection is not None:
        block["fov_selection"] = sorted({str(f) for f in fov_selection}, key=fov_sort_key)

    if scatter_gates:
        block["scatter_gates"] = [dict(g) for g in scatter_gates]
        # Per-layer selected gates (by name); omitted ⇒ all gates (union). An
        # explicit (possibly empty) list selects exactly those names.
        if scatter_gate_choices_gating is not None:
            block["scatter_gate_choices_gating"] = [str(n) for n in scatter_gate_choices_gating]
        if scatter_gate_choices_thresh is not None:
            block["scatter_gate_choices_thresh"] = [str(n) for n in scatter_gate_choices_thresh]
        if use_scatter_gates:
            block["use_scatter_gates"] = True
        if use_scatter_thresh:
            block["use_scatter_thresh"] = True

    return block


def _with_z_provenance(block: dict[str, Any], existing: dict[str, Any]) -> dict[str, Any]:
    """*block* plus what the sidecar *existing* holds about which Z handling its values belong to.

    Two keys the user never edits, that the block built from the live state cannot carry: the auto-threshold pass's
    record of the values it wrote (``thresh_frac_on_auto``), kept for each channel whose saved value still equals it —
    a value the user changed is theirs from this save on, and the pass may no longer replace it — and the stamp of
    the Z setting the output was measured on (``z_setting_at_save``), written when the sidecar holds a ``z`` block and the block holds a value the user set (``has_user_gating``).
    """
    out = dict(block)
    prior = existing.get(CELL_GATING_KEY) if isinstance(existing.get(CELL_GATING_KEY), dict) else {}
    records = prior.get(AUTO_THRESHOLD_KEY) if isinstance(prior.get(AUTO_THRESHOLD_KEY), dict) else {}
    saved = block.get("thresh_frac_on") or {}
    kept = {ch: dict(rec) for ch, rec in records.items() if ch in saved and is_auto_value(saved[ch], rec)}
    if kept:
        out[AUTO_THRESHOLD_KEY] = kept
    z = existing.get("z")
    if not has_user_gating(out):                     # nothing here the user set: nothing to say was set on a setting
        return out
    if isinstance(z, dict):
        out[Z_SETTING_STAMP_KEY] = z_setting(block=z)
    elif Z_SETTING_STAMP_KEY in prior:                # no ``z`` block to read: keep the stamp a run left
        out[Z_SETTING_STAMP_KEY] = prior[Z_SETTING_STAMP_KEY]
    return out


def save_gating_to_pipeline_info(
    out_dir: Path,
    gating_block: dict[str, Any], record: set[str] | None = None,
) -> Path | None:
    """Merge ``gating_block`` into the pipeline_info.json sidecar.

    When ``gating_block`` is empty, removes any existing ``cell_gating``
    key so default-valued state is not persisted.

    Returns the written path, or ``None`` when there is no pipeline_info.json
    to update or the write failed. Callers wanting to distinguish the two
    no-write cases can call :func:`pipeline_info_available` first.
    """
    info_path = _resolve_pipeline_info_path(out_dir)
    if not info_path.exists():
        _logger.warning(
            "pipeline_info.json not found at %s — gating thresholds will not "
            "be persisted across sessions for this dataset.", info_path,
        )
        return None
    def _merge_block(existing: dict[str, Any]) -> dict[str, Any]:
        if gating_block:
            existing[CELL_GATING_KEY] = _with_z_provenance(gating_block, existing)
        else:
            existing.pop(CELL_GATING_KEY, None)
        return existing

    # Read and write through the one helper that checks the file has not been
    # rewritten in between. ``pipeline_info.json`` is shared with the pipeline,
    # which rewrites it at the end of a run — in the same window Review is
    # running in — so a plain read-then-write here could put back a copy that
    # predates ``fluor_tokens`` / ``available_timepoints`` being updated, and
    # the gating write would silently revert them.
    if not update_json_atomic(info_path, _merge_block, record=record):
        return None
    return info_path


def read_nuclear_token(out_dir: Path) -> str:
    """The dataset's nuclear/segmentation channel token, or ``""``.

    :func:`build_gating_block` needs it to diff ThreshFracOn against the right
    default — the nuclear channel's differs from every other channel's — and
    the token is recorded in the same ``pipeline_info.json`` the gating block
    lives in. Callers that rebuild the block from disk have no other source for
    it, and passing nothing silently drops a nuclear cutoff that happens to
    equal the ordinary readout default.
    """
    info_path = _resolve_pipeline_info_path(out_dir)
    if not info_path.exists():
        return ""
    try:
        data = json.loads(info_path.read_text())
    except JSON_READ_ERRORS as exc:
        _logger.warning("Could not read %s: %s", info_path, exc)
        return ""
    if not isinstance(data, dict):
        return ""
    return str(data.get("nuclear_token", "") or "").strip().lower()


def read_sidecar(out_dir: Path) -> tuple[bool, dict[str, Any] | None]:
    """One reading of the sidecar: whether the file is there, and what it holds, ``None`` when that is not an object."""
    info_path = _resolve_pipeline_info_path(out_dir)
    if not info_path.exists():
        return False, None
    try:
        data = json.loads(info_path.read_text())
    except JSON_READ_ERRORS as exc:
        _logger.warning("Could not read %s: %s", info_path, exc)
        return True, None
    return True, data if isinstance(data, dict) else None


def gating_block_of(data: dict[str, Any] | None) -> dict[str, Any] | None:
    """The cell_gating block of a sidecar already read, or None when it holds none."""
    block = (data or {}).get(CELL_GATING_KEY)
    return block if isinstance(block, dict) else None


def read_gating_params(out_dir: Path) -> dict[str, Any] | None:
    """Return the saved cell_gating block, or None when absent."""
    return gating_block_of(read_sidecar(out_dir)[1])

#: The value a FluorGating floor takes when it is **off**. ``get_fluor_gate``
#: defaults an unset channel to it, and the Cell Gating tab's own docstring
#: calls it "gate off".
FLUOR_GATE_OFF = 0.0


def resolve_gate_key(cell_gating, channel: str) -> str:
    """Map a channel arg onto the key the Cell Gating rows are stored under.

    Real fluor channels (``"gfp"``, ``"mcherry"``) are stored under their bare
    name; ratios under their full key (``"ratio:<name>"``). Callers pass either
    the bare ratio name (``ctx.state.channel.active_channel`` after a ratio
    switch) or the full ``ratio:`` key, so this resolves to whichever form the
    typed slice actually holds and the user's edit is honoured either way.

    Matching is case-insensitive. The rows are keyed by the normalised channel
    token (``"gfp"``), but several callers hand the channel over as their
    dropdown *displays* it — the scatter tab derives ``ch_x_base`` from the
    upper-cased axis label, for one. A case-sensitive lookup missed, returned
    the default (0.0 = gate off), and the Cell Gating tab's fluorescence gate
    silently did nothing on those plots.

    Takes the ``CellGatingState`` slice rather than the context: this is pure
    state arithmetic, which is why it lives in ``domain/`` rather than in the
    tab that happens to edit those rows. Core reads gates through here and so
    names no feature.
    """
    # Both maps are keyed alike and are populated together, but either can be
    # the only one filled in (a gate edited before a threshold, a partial
    # persisted block), so consult the union rather than one of them. Read them
    # defensively: this resolver is reached from the review-image and plotting
    # leaves, whose unit tests stand the slice up as a minimal namespace
    # carrying only the map that leaf needs.
    known = list(getattr(cell_gating, "thresh_frac_on", None) or ())
    known += list(getattr(cell_gating, "fluor_gates", None) or ())
    for bank in COUNT_CUTOFF_BANKS:
        known += list(getattr(cell_gating, bank.values_attr, None) or ())
    if channel in known:
        return channel
    candidate = f"ratio:{channel}"
    if candidate in known:
        return candidate
    folded = str(channel).strip().lower()
    ratio_folded = f"ratio:{folded}"
    for key in known:
        if str(key).strip().lower() in (folded, ratio_folded):
            return key
    return channel


def fluor_gate_for(cell_gating, channel: str) -> float:
    """The FluorGating threshold for *channel*, ``0.0`` meaning the gate is off.

    An unset channel reads as off — the same value the old tab-not-built guard
    returned — so the answer does not depend on whether the lazily-built Cell
    Gating tab has been constructed.
    """
    val = cell_gating.fluor_gates.get(resolve_gate_key(cell_gating, channel))
    return 0.0 if val is None else float(val)


#: How every cut on this tab is applied, and therefore how it is labelled: a
#: cell passes a floor, and counts as ON, when its value is **strictly above**
#: the number typed. The comparison is the established behaviour — every saved
#: threshold was chosen against it — so the labels follow it rather than the
#: other way round. On an integer-valued measurement (a spot count, a quantised
#: intensity) "≥ 50" and "> 50" are different populations.
CUT_SYMBOL = ">"


def fluor_floors_in_force(cell_gating) -> bool:
    """Whether the per-channel intensity floors decide inclusion right now.

    They do not while scatter gates define inclusion (``use_scatter_gates``):
    that mode *replaces* the floors — the gating pass writes ``Included`` as
    all-pass and carries membership in ``Gate_Pass``, and the tab greys the
    floor fields out. The stored values are kept, so switching the mode back
    restores them, but nothing may filter by them meanwhile. This is the one
    place that says so; the gating pass, the Cell Gating count and every
    aggregate read their floors through :func:`fluor_gate_in_force`.

    Read defensively, like :func:`resolve_gate_key`: a slice stood up without
    the flag is in intensity mode.
    """
    return not bool(getattr(cell_gating, "use_scatter_gates", False))


def fluor_gate_in_force(cell_gating, channel: str) -> float:
    """The floor every calculation applies to *channel*: the stored one, or off.

    :func:`fluor_gate_for` is what the tab holds and what is saved;
    this is what filters cells. The two differ only while scatter gates define
    inclusion, when the answer is :data:`FLUOR_GATE_OFF` for every channel.
    """
    if not fluor_floors_in_force(cell_gating):
        return FLUOR_GATE_OFF
    return fluor_gate_for(cell_gating, channel)


def active_fluor_gates(fluor_gates) -> dict[str, float]:
    """The subset of *fluor_gates* that is actually gating anything.

    A gate of ``0.0`` means "off", but all six filter sites applied it anyway as
    ``isfinite(v) & (v > gate)`` — so a plate at its default gates still lost
    every cell whose background-subtracted mean intensity was zero or negative,
    and every cell carrying a NaN in any *unrelated* gated channel. Those cells
    are not excluded by any choice the user made, and nothing reported their
    removal; the population simply differed from the one on the CSV.

    A negative floor is left active: background-subtracted channels legitimately
    run below zero, so a user who types one means it. Only the default-off value
    is skipped.
    """
    return {
        str(channel): float(gate)
        for channel, gate in (fluor_gates or {}).items()
        if float(gate) != FLUOR_GATE_OFF
    }
