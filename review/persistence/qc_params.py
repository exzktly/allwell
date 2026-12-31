"""QC-layer threshold persistence — ``qc_params`` section of ``persistence.json``.

Stores the live debris-gating thresholds edited in the QC sidebar view so the
curation survives between sessions. When no persisted edits exist, this loader
clears ``ctx.state.qc.params`` and the QC controller's accessor lazily seeds it from
the dataset's ``pipeline_info.json`` (the thresholds used at run time) — so a
freshly-processed dataset opens with the run's QC settings already in place,
without this data-only module importing feature code.

Lives in the consolidated ``persistence.json`` document (like ``ratios`` /
``heatmap_layouts`` / ``line_order`` / ``view_state``), not a standalone sidecar.
A legacy standalone ``qc_params.json`` is absorbed into the section on first load
and then deleted.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

from review.domain.qc_params import (
    QCParams, default_exclude_border_cells, default_exclude_soft_nanowells, recorded_cut_is_stale, recorded_cut_setting,
)
from pipeline.zstack_record import FOCUS_CUT_STAMP_KEY, setting_differs, setting_words, z_setting
from review.persistence import _doc

_logger = logging.getLogger("review")

_SECTION = "qc_params"
_LEGACY_FILENAME = "qc_params.json"


def run_recorded_cut(ctx) -> float | None:
    """The focus cut this dataset's own run wrote into its sidecar.

    Read through :meth:`QCParams.from_pipeline_info` rather than by reaching
    into the block, so the sidecar is parsed in exactly one place and a
    recorded ``0.0`` — which is how the pipeline spells "the run stated no
    cut" — means the same thing here as it does at seeding time.
    """
    return QCParams.from_pipeline_info(ctx.state.dataset.pipeline_info).focus_min


def save_to_data_dir(ctx) -> None:
    if not ctx.state.dataset.data_dir:
        return
    if ctx.state.qc.params is None:
        return
    _doc.set_section(ctx, _SECTION, payload(ctx))


def payload(ctx) -> dict:
    """The section as a save writes it, from the parameters in force."""
    out = ctx.state.qc.params.to_dict()
    # **The focus cut is stored only when the user's number differs from the
    # run's.** Every other threshold on this panel is the user's own from the
    # moment they touch anything; the focus cut is the one that also has an
    # authoritative source, because the run records it and re-recording it is
    # deliberately cheap (``focus_min`` is outside the reuse key, so a re-run
    # that changes only the cut skips every well and still rewrites the
    # sidecar).
    #
    # Storing it unconditionally made that cheap path silently wrong. This
    # section is written whenever ANY control on the panel moves -- the debris
    # checkbox, a bound, the field-quality box -- so merely opening the panel
    # once froze whatever cut was seeded. A later re-run recording 0.12 then
    # left Analyze showing 0.12 and Review showing 0.08, one dataset with two
    # numbers and nothing anywhere saying so.
    #
    # Omitting the key when it agrees with the run means "I have not overridden
    # this", and the loader re-seeds from the sidecar. A user who types the
    # run's own number loses nothing by it: the value is identical until the
    # run's number changes, and at that point adopting the new one is what
    # they would have wanted anyway.
    if out.get("focus_min") == run_recorded_cut(ctx):
        out.pop("focus_min", None)
    if out.get("focus_min") is not None:
        # The Z setting the cut was set against: the loader drops it once the output is measured on another.
        out[FOCUS_CUT_STAMP_KEY] = z_setting(block=(ctx.state.dataset.pipeline_info or {}).get("z") or {})
    return out


def _drop_a_stale_focus_cut(ctx, data: dict) -> None:
    """Forget the focus cut the user set when the output has since been measured on another Z setting.

    The cut is on the focus measure of the earlier pixels, so the run's own recorded cut applies instead. The
    setting it was set on is the stamp saved beside it, or for a cut saved before stamps existed the sidecar's
    ``z_previous`` (the setting before the last run that changed it). The cut and its stamp are removed from the cached
    document and written back at once (Review is the document's one writer); ``ctx.state.qc.focus_cut_reset_from`` carries the earlier setting's words for Home's notice, for
    this session. Only Review writes this document, so a run in Analyze can never put the old cut back through a stale
    cache.
    """
    if data.get("focus_min") is None:
        return
    info = ctx.state.dataset.pipeline_info or {}
    stamp = data.get(FOCUS_CUT_STAMP_KEY)
    earlier = stamp if isinstance(stamp, dict) else info.get("z_previous")
    if not setting_differs(earlier, info.get("z")):
        return
    del data["focus_min"]
    data.pop(FOCUS_CUT_STAMP_KEY, None)
    ctx.state.qc.focus_cut_reset_from = setting_words(z_setting(block=earlier))
    _doc.set_section(ctx, _SECTION, data)          # Review is the document's one writer: the cut leaves the file now
    _logger.info("Z setting changed from %s to %s: the focus cut you set was removed, so the default applies.",
                 ctx.state.qc.focus_cut_reset_from, setting_words(z_setting(block=info.get("z"))))


def _note_a_recorded_cut_not_seeded(ctx) -> None:
    """A cut the run recorded for another Z setting than the one it measured on is not seeded (``QCParams.from_pipeline_info``);
    Home's notice says so with the setting it was set on, as for a cut the user set."""
    info = ctx.state.dataset.pipeline_info or {}
    if recorded_cut_is_stale(info):
        ctx.state.qc.focus_cut_reset_from = setting_words(recorded_cut_setting(info))


def load_from_data_dir(ctx) -> bool:
    """Hydrate the QC thresholds. ``False`` when saved ones are there and cannot be read."""
    if not ctx.state.dataset.data_dir:
        return True
    ctx.state.qc.focus_cut_reset_from = None
    _note_a_recorded_cut_not_seeded(ctx)
    data = _doc.get_section(ctx, _SECTION)
    if data is None:
        data = _absorb_legacy_sidecar(ctx)
    if data is None:
        # No persisted edits — clear any stale params from a previously open
        # dataset. The QC controller's accessor (``get_qc_params``) lazily
        # re-seeds from this dataset's ``pipeline_info`` thresholds on first
        # read (the very next step in the load sequence is ``apply_qc_to_cache``,
        # which reads through that accessor). Keeping the seed there — rather
        # than calling a *feature* function from this persistence module —
        # is what lets ``persistence`` stay data-only (see test_layering).
        ctx.state.qc.params = None
        legacy = _legacy_path(ctx)
        return not (legacy is not None and legacy.exists())
    if not isinstance(data, dict):
        _logger.warning("qc_params: section is not an object; ignored")
        ctx.state.qc.params = None
        return False
    _drop_a_stale_focus_cut(ctx, data)
    params = QCParams.from_dict(data)
    if "focus_min" not in data:
        # Not overridden (see ``save_to_data_dir``) -- so the run's own
        # recorded cut is the answer, including when a later run changed it.
        params = params.with_updates(focus_min=run_recorded_cut(ctx))
    if "exclude_border_cells" not in data:
        # A section saved before the border switch existed. ``from_dict`` reads
        # the absent key as off, which would silently keep this dataset out of
        # the default every freshly-opened dataset gets (on, except nanowell).
        params = params.with_updates(exclude_border_cells=default_exclude_border_cells(
            ctx.state.dataset.pipeline_info))
    if "exclude_soft_nanowells" not in data:
        # A section saved before the nanowell focus switch existed: the same reasoning as the border switch above.
        params = params.with_updates(exclude_soft_nanowells=default_exclude_soft_nanowells(
            ctx.state.dataset.pipeline_info))
    ctx.state.qc.params = params
    return True


def _legacy_path(ctx) -> Path | None:
    d = ctx.state.dataset.data_dir
    return Path(d) / _LEGACY_FILENAME if d else None


def _absorb_legacy_sidecar(ctx) -> dict | None:
    """Migrate a legacy standalone ``qc_params.json`` into the persistence doc.

    The old sidecar wrapped the params as ``{"schema_version": …, "qc_params":
    {…}}``, so (unlike the raw-format sidecars handled by ``_doc``'s generic
    migrator) it must be unwrapped. Write the inner dict into the ``qc_params``
    section, then delete the legacy file — but only after the section is written,
    so a crash mid-migration leaves it for a retry. Returns the inner dict, or
    None when the legacy file is absent / unreadable.
    """
    legacy = _legacy_path(ctx)
    if legacy is None or not legacy.exists():
        return None
    try:
        inner = (json.loads(legacy.read_text()) or {}).get("qc_params")
    except (OSError, json.JSONDecodeError) as exc:
        _logger.warning("Legacy %s unreadable during migration: %s", legacy, exc)
        return None
    if not isinstance(inner, dict):
        return None
    if not _doc.set_section(ctx, _SECTION, inner):   # absorb into persistence.json
        # The section did not land (a refused or failed write), so the legacy
        # file is still the only copy and stays for the next attempt.
        _logger.warning("Kept legacy %s: its contents could not be written into "
                        "persistence.json", legacy.name)
        return inner
    try:
        legacy.unlink()
    except OSError as exc:
        _logger.warning("Could not remove legacy %s: %s", legacy, exc)
    else:
        _logger.info("Migrated legacy %s into persistence.json", legacy.name)
    return inner
