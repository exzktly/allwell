"""The shape checks of saved values whose readers live in feature packages. The reader and the load's report both go through
here, so what is reported as unreadable is what the reader leaves out. Qt-free."""

from __future__ import annotations

import math


def saved_plot_mappings(record) -> tuple[dict, dict]:
    """A saved plot's ``params`` and ``thresholds``; ``TypeError`` or ``ValueError`` for one that is not a table."""
    return dict(record.get("params") or {}), dict(record.get("thresholds") or {})


def export_group_lists(group: dict, lost: list | None = None) -> tuple[list, list]:
    """A Batch Export group's members and single wells; anything that is not a list is read as none and given to *lost*,
    as is a member that is not a name."""
    lost = [] if lost is None else lost
    out = []
    for key in ("members", "solo_wells"):
        value = group.get(key) or []
        if not isinstance(value, list):
            lost.append(key)
            value = []
        elif any(not isinstance(item, str) for item in value):
            lost.append(key)
            value = [item for item in value if isinstance(item, str)]
        out.append(value)
    return out[0], out[1]


def _text(value) -> bool:
    return isinstance(value, str)


def _switch(value) -> bool:
    return isinstance(value, (bool, int))


def _number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


#: What each of the heat map's saved settings is read as. One this build does not know is left as it is.
_HEAT_MAP = {
    **dict.fromkeys(("cmap", "scale_mode"), _text),
    **dict.fromkeys(("repset_avg", "log_scale", "show_error", "label_from_sample_map"), _switch),
    **dict.fromkeys(("vmin", "vmax", "tp_index", "tp_value"), _number),
}


def usable_heat_map_settings(settings: dict, lost: list | None = None) -> dict:
    """*settings* without the values that cannot be read, each of which is given to *lost*. ``null`` is not there."""
    lost = [] if lost is None else lost
    out = {}
    for key, value in settings.items():
        if key in _HEAT_MAP and value is not None and not _HEAT_MAP[key](value):
            lost.append(key)
        elif value is not None:
            out[key] = value
    return out
