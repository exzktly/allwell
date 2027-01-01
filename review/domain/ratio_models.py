"""Ratio metric data model.

A ``RatioMetric`` describes a virtual per-cell value computed at read time as
``numerator / denominator`` from two real CSV columns. Ratios appear as
virtual channels in the plot tabs alongside real fluorescence channels.

The encoding for a ratio "key" used in place of a CSV column name is
``"ratio:<name>"`` so it can never collide with a real column.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from collections.abc import Iterable


RATIO_PREFIX = "ratio:"

#: ``RatioMetric.made_by`` of a ratio an AI agent made.
MADE_BY_AGENT = "agent"

#: What the Ratios page offers for each half of a ratio, and the ε its field can hold.
RATIO_METRICS = ("mean_intensity", "total_intensity", "max_intensity", "smfish_count")
EPSILON_MAX = 1e9
EPSILON_PLACES = 6


@dataclass
class RatioMetric:
    """User-defined ratio of two channel/metric pairs.

    ``epsilon`` is the **floor the denominator is clamped to** before
    division, not a term added to it (``np.maximum(den, epsilon)`` in
    ``data_loading.resolve_value_series``). The distinction is not
    cosmetic: background-subtracted channels legitimately go slightly
    negative, and ``den + epsilon`` sign-flips near zero, producing
    arbitrarily large ratios for individual cells. Clamping keeps the
    divisor strictly positive whenever ``epsilon > 0``.

    When ``epsilon`` is 0 (the default) and the denominator is 0, the
    resolver returns NaN so the cell is dropped from plots.

    ``made_by`` is :data:`MADE_BY_AGENT` for a ratio an AI agent made, which is the only
    kind an agent may change or remove, and empty for a person's. It is no part
    of the value, and it is written to the file only when there is something in
    it. A build that does not know it reads the ratio without it.
    """

    name: str
    numerator_channel: str
    numerator_metric: str          # "mean_intensity" | "total_intensity" | "smfish_count" | ...
    denominator_channel: str
    denominator_metric: str
    epsilon: float = 0.0
    made_by: str = ""

    def key(self) -> str:
        return f"{RATIO_PREFIX}{self.name}"

    def display_label(self) -> str:
        return f"{self.numerator_channel.upper()}/{self.denominator_channel.upper()}"

    def numerator_col(self) -> str:
        return f"{self.numerator_channel}_{self.numerator_metric}"

    def denominator_col(self) -> str:
        return f"{self.denominator_channel}_{self.denominator_metric}"

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "numerator_channel": self.numerator_channel,
            "numerator_metric": self.numerator_metric,
            "denominator_channel": self.denominator_channel,
            "denominator_metric": self.denominator_metric,
            "epsilon": float(self.epsilon),
            **({"made_by": self.made_by} if self.made_by else {}),
        }

    @classmethod
    def from_dict(cls, data: dict) -> RatioMetric:
        return cls(
            name=str(data.get("name", "")).strip(),
            numerator_channel=str(data.get("numerator_channel", "")).strip().lower(),
            numerator_metric=str(data.get("numerator_metric", "mean_intensity")).strip().lower(),
            denominator_channel=str(data.get("denominator_channel", "")).strip().lower(),
            denominator_metric=str(data.get("denominator_metric", "mean_intensity")).strip().lower(),
            epsilon=float(data.get("epsilon", 0.0) or 0.0),
            made_by=str(data.get("made_by") or ""),
        )


def is_ratio_key(key: str) -> bool:
    return isinstance(key, str) and key.startswith(RATIO_PREFIX)


def ratio_name_from_key(key: str) -> str:
    if is_ratio_key(key):
        return key[len(RATIO_PREFIX):]
    return ""


def named_once(ratios: Iterable[RatioMetric]) -> list[RatioMetric]:
    """*ratios* as the Ratios page takes them: one without a name is dropped, and a name used twice is a ``ValueError``."""
    out: dict[str, RatioMetric] = {}
    for ratio in ratios:
        if not ratio.name:
            continue
        if ratio.name in out:
            raise ValueError(f"Duplicate ratio name: {ratio.name!r}")
        out[ratio.name] = ratio
    return list(out.values())


def marks_kept(edited: Iterable[RatioMetric], held: Iterable[RatioMetric]) -> list[RatioMetric]:
    """*edited*, a person's own table, with ``made_by`` as *held* has it for each ratio that is still the same.

    A ratio the person renamed or gave another definition is theirs from then on, so its mark is gone."""
    was = {ratio.name: ratio for ratio in held}
    return [was[r.name] if r.name in was and replace(was[r.name], made_by="") == r else r for r in edited]


def ratios_to_dict(ratios: Iterable[RatioMetric]) -> list[dict]:
    return [r.to_dict() for r in ratios]


def ratios_from_dict(data: object, lost: list | None = None) -> list[RatioMetric]:
    """The usable ratios of *data*; *lost* is given the index of each entry that is dropped."""
    lost = [] if lost is None else lost
    if not isinstance(data, list):
        return []
    out: list[RatioMetric] = []
    for i, entry in enumerate(data):
        if not isinstance(entry, dict):
            lost.append(i)
            continue
        try:
            ratio = RatioMetric.from_dict(entry)
        except (TypeError, ValueError):
            lost.append(i)
            continue
        if ratio.name and ratio.numerator_channel and ratio.denominator_channel:
            out.append(ratio)
        else:
            lost.append(i)
    return out


def build_ratio_index(ratios: Iterable[RatioMetric]) -> dict[str, RatioMetric]:
    """Return a dict keyed by the ``ratio:<name>`` form for fast lookups."""
    out: dict[str, RatioMetric] = {}
    for r in ratios:
        if r.name:
            out[r.key()] = r
    return out
