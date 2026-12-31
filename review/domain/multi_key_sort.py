"""The order of items under several sort keys: what the Cell Browser's sort rows and an agent's ``sort_by`` share."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class KeyColumn:
    """One key's value for every item, in the items' own order.

    ``rank`` turns a value into what is compared (a well id into row and column); ``None`` compares the value itself.
    """

    values: Sequence
    ascending: bool = True
    rank: Callable | None = None


def _is_missing(v) -> bool:
    """True for sort values we treat as "unmeasurable" → always sorted last."""
    if v is None:
        return True
    try:
        return bool(np.isnan(v))
    except (TypeError, ValueError):
        return False


def sorted_positions(count: int, keys: Sequence[KeyColumn]) -> list[int]:
    """The positions ``0 … count - 1`` in the order of *keys*, the first key the primary one.

    Successive stable passes from the least to the most significant key, so a later key breaks the ties of an earlier
    one and items that tie on all of them keep their order. An item with no value for a key comes after those with one,
    in either direction.
    """
    order = list(range(count))
    for key in reversed(keys):
        values, rank = key.values, key.rank
        present = [i for i in order if not _is_missing(values[i])]
        missing = [i for i in order if _is_missing(values[i])]
        if rank is None:
            present.sort(key=lambda i: values[i], reverse=not key.ascending)
        else:
            present.sort(key=lambda i: rank(values[i]), reverse=not key.ascending)
        order = present + missing
    return order
