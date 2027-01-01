"""Plate-wide numbers from narrow reads (tracker F2).

A plate-wide aggregate needs a handful of a well's columns — the value it
plots, the timepoint and field labels, and the inclusion verdicts — but
:func:`data_loading.get_rows` reads the whole frame and puts it in the row
cache. On a plate larger than the cache that is a full Parquet read per well
per aggregate (0.19 s warm, and seconds once the plate no longer fits the page
cache either, for a 1.1M-row well), and every read evicts a well some view was
using. :func:`narrow_rows` reads only the columns the aggregate and the verdicts
need — seven of thirty measured 0.04 s and 36 MiB against 210 MiB — runs the
same verdict projectors on that frame, and hands it back **without** putting it
in the row cache.

**Why this is safe where a narrow frame in the row cache was not (tracker
D2).** The verdicts fail open: a verdict whose input column is absent passes
every cell. So a narrow frame missing one input would be counted as fully
included, and nothing would say so. Here the columns are not a guess: every
registered projector *declares* what its verdict reads under the current
settings (``cache_projectors.register_cache_projector(columns=...)``), the read
takes the union of those declarations with the caller's own, and a projector
that does not declare — or answers ``None`` — sends the read back to the whole
frame. ``tests/test_narrow_rows.py`` holds the declarations to the verdicts:
with every layer active at once, on a fixture where each layer excludes cells
the others keep, the narrow frame's inclusion mask and the aggregate computed
from it equal the full frame's cell for cell.

Every narrow read also carries the identity columns — the text columns, every
spelling of a well, field, timepoint or nucleus id the identity resolver
accepts (matched case-insensitively), ``timepoint_hours`` and ``Included`` — because the curation
keys, the crop scope and the field verdicts all read them, and as categories
they cost almost nothing.

A well already in the row cache is returned as held: it is projected already,
and reading it again would be the work this exists to avoid. With no current
Parquet cache (the first open, or no pyarrow) the read falls back to
:func:`get_rows`, which parses the CSV and fills that cache.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from pathlib import Path

import pandas as pd

from domain.image_identity import IDENTITY_COLUMN_NAMES
from domain.text_columns import TEXT_COLUMNS
from review.data import data_loading, parquet_cache
from review.data.cache_projectors import iter_projector_declarations
from review.domain import thread_scoped
from review.data.data_loading import _announce_read, run_projectors, VERDICT_LAYERS
from review.data.parquet_cache import cached_column_names
from review.data.well_repository import WellRepository
from review.domain.ratio_models import is_ratio_key

_logger = logging.getLogger("review")

#: Lower-cased names every narrow read carries when the file has them: the text
#: columns, every spelling ``domain.image_identity.resolve_identity_column`` is
#: asked for (``IDENTITY_COLUMN_NAMES``, the one list its callers use), the
#: numeric timepoint, and the ``Included`` layer the projectors write.
IDENTITY_COLUMNS = frozenset({
    *TEXT_COLUMNS, "timepoint_hours", "included",
    *(name.lower() for name in IDENTITY_COLUMN_NAMES),
})

#: What :func:`data_loading.aggregate_with_threshold_df` reads besides the value
#: column, the timepoint column and the verdict columns: the area columns its
#: debris floor reads.
AGGREGATE_COLUMNS = frozenset({"area_px", "shape_area"})


def value_inputs(key: str, ratios: dict | None) -> set[str] | None:
    """The columns ``resolve_value_series(df, key, ratios)`` reads, or ``None``.

    A ratio key reads its numerator and denominator columns; an unknown ratio
    answers ``None`` so the caller reads the whole frame rather than a frame on
    which the ratio resolves to NaN for a different reason than the full one.
    """
    if not key:
        return set()
    if is_ratio_key(key):
        ratio = (ratios or {}).get(key)
        if ratio is None:
            return None
        return {ratio.numerator_col(), ratio.denominator_col()}
    return {key}


def verdict_columns(ctx, label: str) -> set[str] | None:
    """The union of every projector's declared inputs for *label*, or ``None``.

    Declared under the settings the projectors judge by, which are the window's whichever thread reads
    (``data_loading.run_projectors``): a column left out on an export's held settings would be one a verdict lacks.
    """
    with thread_scoped.live_state():
        return _declared_columns(ctx, label)


def _declared_columns(ctx, label: str) -> set[str] | None:
    wanted: set[str] = set()
    for project, declare in iter_projector_declarations():
        if declare is None:
            _logger.debug("narrow read of %s: %s declares no columns; reading the whole frame",
                          label, getattr(project, "__name__", project))
            return None
        try:
            cols = declare(ctx, label)
        except Exception:
            # A declaration that cannot be answered is one that cannot vouch for
            # the narrow frame: the whole frame is read, where the projector
            # itself runs under ``run_projectors``' guard.
            _logger.exception("narrow read of %s: the column declaration of %s failed; "
                              "reading the whole frame", label, getattr(project, "__name__", project))
            return None
        if cols is None:
            return None
        wanted.update(cols)
    return wanted


def _select(names: list[str], wanted: set[str]) -> list[str]:
    """The file's columns a narrow read takes: *wanted* and the identity columns,
    matched case-insensitively as ``resolve_value_series`` and the identity resolver match."""
    folded = {str(w).strip().lower() for w in wanted} | IDENTITY_COLUMNS
    return [n for n in names if str(n).strip().lower() in folded]


def verdict_copy(frame: pd.DataFrame, want: Iterable[str]) -> pd.DataFrame:
    """A private copy of *frame*'s columns *want*, the identity columns and every verdict.

    For a reader that must not hold a frame someone else rewrites in place: the
    copy carries what :func:`data_loading.df_included_mask` reads (``Included``
    and every ``VERDICT_LAYERS`` column the frame has — a verdict left out would
    fail open and count the row as included) and the identity columns the
    curation keys and frame tokens are read from, so the inclusion map and the
    per-cell lookups built from it equal the held frame's.
    """
    return frame[_select(list(frame.columns), set(want) | set(VERDICT_LAYERS))].copy()


class _Overlay:
    """*base* with some attributes replaced — the scratch context's building block."""

    def __init__(self, base, **replaced):
        self.__dict__["_base"] = base
        self.__dict__.update(replaced)

    def __getattr__(self, name):
        return getattr(self.__dict__["_base"], name)


def _detached(ctx, label: str, frame: pd.DataFrame):
    """A context whose row cache holds *frame* alone, for running the projectors.

    The projectors find a well's frame through ``ctx.state.dataset.cache`` (and
    the gating one through ``ctx.state.repo``), so they are pointed at a cache
    of one; everything else — the settings each verdict reads, the dataset's
    FOV-label verdicts — is the real context's.
    """
    return scratch_context(ctx, {label: frame})


def scratch_context(ctx, cache: dict, *, populations=None):
    """*ctx* with its row cache replaced by *cache* (and its population store by
    *populations*, when given).

    Everything else — the settings each verdict reads, the dataset's paths and
    FOV-label verdicts — is the real context's. A read through the result that
    misses *cache* lands in *cache* (``load_and_project`` puts the frame where
    the context's row cache is), so the real row cache is neither read nor
    written. Used by the projector runs above and by the Image Table's hover
    lookup, which reads off the GUI thread and so must not touch the held
    frames the gating pass and curation rewrite in place.
    """
    dataset = _Overlay(ctx.state.dataset, cache=cache)
    replaced = {}
    stats = ctx.state.stats_cache
    if populations is not None and stats is not None:
        replaced["stats_cache"] = _Overlay(stats, populations=populations)
    scratch_state = _Overlay(ctx.state, dataset=dataset, **replaced)
    scratch = _Overlay(ctx, state=scratch_state)
    scratch_state.__dict__["repo"] = WellRepository(scratch)
    return scratch


def narrow_rows(ctx, label: str, want: Iterable[str] | None) -> pd.DataFrame:
    """Well *label*'s rows with only the columns *want* and the verdicts need, projected.

    *want* is the caller's own columns (``None``: it cannot say, so the whole
    frame). The result is not put in the row cache, so it is the caller's to
    keep or drop; a held well is returned as held. See the module docstring.
    """
    dataset = ctx.state.dataset
    cache = dataset.cache
    held = cache.get(label) if cache is not None else None
    if held is not None:
        return held
    path = (dataset.well_paths or {}).get(label)
    if want is None or path is None:
        return data_loading.get_rows(ctx, label)
    verdicts = verdict_columns(ctx, label)
    if verdicts is None:
        return data_loading.get_rows(ctx, label)
    names = cached_column_names(Path(path))
    if names is None:
        return data_loading.get_rows(ctx, label)
    _announce_read(dataset, label)
    frame = parquet_cache.read_cached(Path(path), columns=_select(names, set(want) | verdicts))
    if frame is None:
        return data_loading.get_rows(ctx, label)
    run_projectors(_detached(ctx, label, frame), label)
    return frame


def well_column_names(ctx, label: str) -> set[str]:
    """The column names of well *label*'s frame, read as cheaply as the well allows.

    The held frame's columns when the row cache has the well; else the names in its current Parquet cache's schema
    (no rows read, nothing put in or evicted from the row cache); else (no current cache, or no pyarrow) the whole
    frame through :func:`get_rows`, which also writes that cache. A question about which columns exist never needs
    the rows, so a caller asking it of every well of a large plate pays a schema read per well rather than a frame.
    The names are the measurement table's: the verdict columns the projectors add to a loaded frame appear only when
    the frame is held or read whole.
    """
    dataset = ctx.state.dataset
    cache = dataset.cache
    held = cache.get(label) if cache is not None else None
    if held is not None:
        return {str(c) for c in held.columns}
    path = (dataset.well_paths or {}).get(label)
    if path is not None:
        names = cached_column_names(Path(path))
        if names is not None:
            return set(names)
    df = data_loading.get_rows(ctx, label)
    return set() if df is None else {str(c) for c in df.columns}
