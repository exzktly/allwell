"""Which cells count, and which are ON, for the length of one request (``agent.protocol.CellRules``).

:func:`for_this_request` writes the rules onto the state Cell Gating keeps, re-applies its layers to the rows as an edit on
the page does, and puts both back however the request ends. Inside it the app is a dataset with those rules, so a figure
or a test needs to know nothing of them. No file is written: every save meets a suspension.

The answer has to tell the two apart, so what was asked is kept beside what the dataset has saved (:class:`Asked`), and
:meth:`Asked.said` words each difference.
"""

from __future__ import annotations

import copy
import math
from collections.abc import Iterator
from contextlib import contextmanager, nullcontext
from dataclasses import asdict, dataclass, field, fields

from agent.protocol import CellRules, Refused, need
from review.core.lazy import lazy, lazy_names
from review.data.fov_selection import available_fovs, fov_match_key, normalise_selection
from review.domain.gating_state import (
    COUNT_BANK, CUT_SYMBOL, DEFAULT_FLUOR_GATE, FRAC_BANK, SPOTS3D_BANK, fluor_gate_for, resolve_gate_key,
)
from review.domain.viewer_state import resolve_pipeline_info_path

from ._cutoffs import own_cutoff, ratio_keys, starting_cutoff
from ._drawn_gates import in_words, made, name_of
from ._quality_page import put as put_quality
from ._quality_page import spoken

_recompute = lazy("review.features.home.cell_gating.controller", "cell_gating_recompute_now")
_reproject, _finish, _params_of = lazy_names(
    "review.features.qc.controller", "reproject_verdicts", "finish_qc_recompute", "get_qc_params")

#: What a pass over the rows reads, as against the cutoffs, which are applied as the numbers are made.
_GATES = ("fluor_gates", "use_scatter_gates", "use_scatter_thresh", "gating_choices", "thresh_choices", "scatter_gates")


@dataclass
class Asked:
    """What one request changed."""

    #: ``[{"rule", "channel", "value", "saved", "in_words"}]``.
    changes: list[dict] = field(default_factory=list)
    #: Whether the dataset has gates or cutoffs of its own.
    saved: bool = False
    #: Whether this is a change of the dataset, not of one request.
    to_keep: bool = False

    def add(self, rule: str, value, saved, applied: str, kept: str, channel: str | None = None) -> None:
        beside = "" if self.to_keep else " That is what the dataset has saved too." if value == saved else (
            f" This is for this request alone. {kept}")
        self.changes.append({
            "rule": rule, **({"channel": channel} if channel else {}), "value": value, "saved": saved,
            "in_words": f"{applied}{beside}"})


def asked(ctx) -> Asked | None:
    """What the request being answered changed, or ``None``."""
    state = ctx.state.feature_slice("agent")
    return state.asked if state is not None else None


def said(ctx) -> list[dict]:
    """The rules this request gave, for its answer; empty when it kept the dataset's."""
    now = asked(ctx)
    return list(now.changes) if now is not None else []


@contextmanager
def for_this_request(ctx, rules: CellRules | None, channels: list[str]) -> Iterator[None]:
    """*rules* in force until the block ends. *channels* are those the request is of: an ON cutoff of another changes
    nothing in its answer, and is refused."""
    if rules is None or rules == CellRules():
        yield
        return
    gating, state = ctx.state.cell_gating, ctx.state.feature_slice("agent")
    kept = {f.name: copy.deepcopy(getattr(gating, f.name)) for f in fields(gating)}
    kept_quality = quality_of(ctx)
    with _nothing_written(ctx):
        try:
            state.asked = put(ctx, rules, channels)
            reapply(ctx, kept, kept_quality)
            yield
        finally:
            state.asked = None
            now = {name: copy.deepcopy(getattr(gating, name)) for name in kept}
            for name, value in kept.items():
                # What a pass last applied is the pass's to say.
                if name != "applied_gating":
                    setattr(gating, name, value)
            now_quality, ctx.state.qc.params = ctx.state.qc.params, kept_quality
            reapply(ctx, now, now_quality)


def quality_of(ctx):
    """The quality filters in force, a dataset nobody has set any on having its run's."""
    return _params_of(ctx)


def _nothing_written(ctx):
    data_dir = ctx.state.dataset.data_dir
    if ctx.persistence is None or not data_dir:
        return nullcontext()
    ctx.persistence.flush_all()         # what was owed before is written, and nothing after it is
    return ctx.persistence.writes_suspended(data_dir, resolve_pipeline_info_path(data_dir))


def reapply(ctx, before: dict, quality) -> None:
    """Bring the rows in line with the state, where it differs from *before* in what they carry."""
    gating = ctx.state.cell_gating
    if gating.fov_selection != before["fov_selection"] or ctx.state.qc.params != quality:
        _finish(ctx, _reproject(ctx))
    if any(getattr(gating, name) != before[name] for name in _GATES) and not _recompute(ctx):
        raise RuntimeError("the gating pass failed, so which cells count is not known")


# ── writing the rules ──────────────────────────────────────────────────────

def put(ctx, rules: CellRules, channels: list[str], *, to_keep: bool = False) -> Asked:
    """Write *rules* on the app's state. *to_keep*: as a change of the dataset, which the caller saves."""
    gating = ctx.state.cell_gating
    out = Asked(saved=_has_any(ctx), to_keep=to_keep)
    if rules.gates_to_draw:
        _draw_gates(ctx, out, rules)
    gates = [str(g.get("name") or "") for g in gating.scatter_gates]
    _put_gates(gating, out, rules.gates_to_count, gates, "gates_to_count", "use_scatter_gates", "gating_choices", "counts")
    _put_gates(gating, out, rules.gates_to_be_on, gates, "gates_to_be_on", "use_scatter_thresh", "thresh_choices", "is ON")
    if rules.fields is not None:
        _put_fields(ctx, out, rules.fields)
    if rules.quality:
        _put_quality(ctx, out, rules.quality)
    if rules.inclusion_floors:
        if gating.use_scatter_gates:
            raise Refused("inclusion_floors change nothing while scatter gates say which cells count "
                          f"({_names(gating, gating.gating_choices)}). Give gates_to_count as [] to use floors.")
        every = list(ctx.state.channel.fluor_channels)
        for channel, value in rules.inclusion_floors.items():
            _put_floor(ctx, out, need(channel, every, "channel in inclusion_floors"), _number("inclusion_floors", channel, value))
    for name, bank, given in (("on_cutoffs", FRAC_BANK, rules.on_cutoffs), ("spot_cutoffs", COUNT_BANK, rules.spot_cutoffs),
                              ("spot_cutoffs_3d", SPOTS3D_BANK, rules.spot_cutoffs_3d)):
        if given and gating.use_scatter_thresh:
            raise Refused(f"{name} change nothing while a cell is ON inside scatter gates "
                          f"({_names(gating, gating.thresh_choices)}). Give gates_to_be_on as [] to use a cutoff.")
        for channel, value in given.items():
            _need_of_the_request(ctx, name, channel, channels)
            _put_cutoff(ctx, out, name, bank, channel, _number(name, channel, value))
    return out


def _draw_gates(ctx, out: Asked, rules: CellRules) -> None:
    """Draw the gates of this request beside the dataset's, where they are gone again when it ends."""
    if out.to_keep:
        raise Refused("gates_to_draw holds gates for one figure or test. Give a gate to save in add_gates.")
    gating, used = ctx.state.cell_gating, {*(rules.gates_to_count or ()), *(rules.gates_to_be_on or ())}
    there = [name_of(g) for g in gating.scatter_gates]
    for choices in ("gating_choices", "thresh_choices"):
        # None is every gate there is, which one drawn for this request is not to join unnamed.
        if getattr(gating, choices) is None:
            setattr(gating, choices, set(there))
    for new, gate in zip(rules.gates_to_draw, made(ctx, rules.gates_to_draw), strict=True):
        name = gate["name"]
        if name in there:
            raise Refused(f"This dataset has a gate called {name!r} already, drawn and saved. Give the gate of this request another name.")
        if name not in used:
            raise Refused(f"Gate {name!r} would change nothing: name it in gates_to_count, or in gates_to_be_on.")
        gating.scatter_gates.append(gate)
        out.changes.append({
            "rule": "gates_to_draw", "value": {**asdict(new), "name": name}, "saved": None,
            "in_words": f"Gate {name!r} was drawn for this request alone and is not saved: a cell is inside it when {in_words(gate)}."})


def _has_any(ctx) -> bool:
    gating = ctx.state.cell_gating
    return bool(any(v != DEFAULT_FLUOR_GATE for v in gating.fluor_gates.values()) or gating.scatter_gates
                or gating.fov_selection is not None
                or any(own_cutoff(ctx, ch) is not None for ch in gating.thresh_frac_on)
                or any(v != bank.default("") for bank in (COUNT_BANK, SPOTS3D_BANK)
                       for v in getattr(gating, bank.values_attr).values()))


def _names(gating, choices) -> str:
    """The scatter gates a layer uses, *choices* being the names it was given and ``None`` all of them."""
    return ", ".join(str(g.get("name") or "unnamed") for g in gating.scatter_gates
                     if choices is None or g.get("name") in choices) or "none"


def _number(rule: str, channel: str, value) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise Refused(f"{rule} takes a number for {channel}, or null for none, not {value!r}.")
    return float(value)


def _need_of_the_request(ctx, rule: str, channel: str, channels: list[str]) -> None:
    # A ratio has a cutoff of its own on Cell Gating, and no count of spots.
    ratios = ratio_keys(ctx) if rule == "on_cutoffs" else []
    need(channel, [*ctx.state.channel.fluor_channels, *ratios], f"channel in {rule}")
    if channel not in channels:
        raise Refused(f"{rule} names {channel}, and this request is of {' and '.join(channels)}: whether a cell is ON for "
                      f"{channel} changes nothing in it. To leave cells out by their {channel}, use inclusion_floors.",
                      list(channels))


def _put_floor(ctx, out: Asked, channel: str, value: float | None) -> None:
    gating = ctx.state.cell_gating
    saved = fluor_gate_for(gating, channel) or None
    # All-Well reads a floor of 0 as none, so that is what it is said to be.
    value = value or None
    gating.fluor_gates[resolve_gate_key(gating, channel)] = value or DEFAULT_FLUOR_GATE
    out.add("inclusion_floors", value, saved,
            f"A cell counts only when its {channel} is {CUT_SYMBOL} {value:g}." if value else f"No cell is left out by its {channel}.",
            f"The dataset's saved floor for {channel} is {saved:g}, and it is unchanged." if saved else
            f"The dataset has no floor saved for {channel}, and none was saved now.", channel)


def _put_cutoff(ctx, out: Asked, rule: str, bank, channel: str, value: float | None) -> None:
    gating = ctx.state.cell_gating
    held, key = getattr(gating, bank.values_attr), resolve_gate_key(gating, channel)
    of, what = channel, "ON cutoff"
    if bank is FRAC_BANK:
        saved = own_cutoff(ctx, channel)
    else:
        have = ctx.state.channel.smfish_channels if bank is COUNT_BANK else ctx.state.channel.smfish_spots3d_channels
        if channel not in have:
            raise Refused(f"{channel} has no {bank.quantity} in this dataset, so {rule} cannot be set for it.", sorted(have))
        if value is not None and (value < -1 or value != int(value)):
            raise Refused(f"{rule} takes a whole number from -1 up, not {value:g}: a cell is ON above it.")
        saved = held.get(key)
        # -1 is where a count starts: every cell is above it.
        saved, value = (None if v == bank.default(channel) else v for v in (saved, value))
        of, what = f"{channel} {bank.quantity}", f"{bank.quantity} cutoff"
    if value is None:
        held.pop(key, None)
        gating.own_cutoffs -= {key} if bank is FRAC_BANK else set()
    else:
        held[key] = value
        if bank is FRAC_BANK:
            gating.own_cutoffs.add(key)
    none = f"No {what} was applied for {channel}."
    if bank is FRAC_BANK:
        off = f"The ON cutoff saved for {channel} was taken off" if saved is not None else f"No ON cutoff was given for {channel}"
        none = f"{off}, so the one All-Well starts it at, {starting_cutoff(ctx, channel):g}, is in force."
    out.add(rule, value, saved,
            f"A cell is ON when its {of} is {CUT_SYMBOL} {value:g}." if value is not None else none,
            f"The dataset's saved {what} for {channel} is {saved:g}, and it is unchanged." if saved is not None else
            f"The dataset has no {what} saved for {channel}, and none was saved now.", channel)


def _put_gates(gating, out: Asked, given, gates: list[str], rule: str, switch: str, choices: str, does: str) -> None:
    if given is None:
        return
    for name in given:
        need(name, gates, f"scatter gate in {rule}")
    in_use = [n for n in gates if getattr(gating, choices) is None or n in getattr(gating, choices)]
    saved = in_use if getattr(gating, switch) else []
    value = [n for n in gates if n in given]
    setattr(gating, switch, bool(value))
    setattr(gating, choices, set(value) if value else None)
    decides = "says which cells count" if does == "counts" else "makes a cell ON"
    out.add(rule, value, saved, f"A cell {does} only inside {' or '.join(value)}." if value else f"No scatter gate {decides}.",
            f"In the dataset as saved, {' or '.join(saved)} {decides}, and that is unchanged." if saved else
            f"In the dataset as saved no scatter gate {decides}, and that is unchanged.")


def _put_quality(ctx, out: Asked, given: dict) -> None:
    for moved in put_quality(ctx, given, to_keep=out.to_keep):
        saved = f"In the dataset as saved it is {spoken(moved['saved'])}, and that is unchanged."
        out.add(moved["rule"], moved["value"], moved["saved"], f"{moved['label']} is {spoken(moved['value'])}.", saved)


def _put_fields(ctx, out: Asked, given: list[str]) -> None:
    gating, every = ctx.state.cell_gating, available_fovs(ctx)
    by_key = {fov_match_key(f): f for f in every}
    for name in given:
        if fov_match_key(name) not in by_key:
            need(name, every, "field of view in fields")
    saved = None if gating.fov_selection is None else sorted(gating.fov_selection)
    gating.fov_selection = normalise_selection([by_key[fov_match_key(f)] for f in given], every) if given else None
    value = None if gating.fov_selection is None else sorted(gating.fov_selection)
    out.add("fields", value or [], saved or [],
            f"Only these fields count: {', '.join(value)}." if value else "Every field counts.",
            f"The dataset as saved counts only these: {', '.join(saved)}. That is unchanged." if saved else
            "The dataset as saved counts every field, and that is unchanged.")
