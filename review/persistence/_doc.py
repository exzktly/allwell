"""Consolidated viewer-state document (``<data_dir>/persistence.json``).

Holds one section per viewer-owned persistence domain so the data directory
carries a single file instead of a pile of small sidecars. Houses ``ratios``,
``heatmap_layouts``, ``line_order``, ``plot_groups``, ``export_groups`` (the
Batch Export tab's per-panel groups), ``view_state`` (added by ``view_state_controller.py``
for live UI selections), and ``qc_params``.
``cell_overrides`` stays in its own file (size + write-frequency);
``pipeline_info.json`` is owned by the batch pipeline and is left alone.

There is deliberately no "delete the whole document" helper. Resets clear one
domain at a time (``core/reset_scopes.py``), writing each domain's
cleared value through its own saver. Deleting the shared file instead was how a
single wrong argument at one call site — ``delete(app)`` where the function
wanted ``app._app_state`` — could silently spare *every* section at once, and a
per-domain clear cannot fail that way for domains it does not name.

Migration: on first read, any raw-format legacy sidecars (see ``LEGACY_SIDECARS``)
present in the data directory are absorbed into ``persistence.json``, a fresh one
or one that has no such section, and then deleted. ``qc_params`` migrates its own legacy ``qc_params.json`` (which
wraps its data) separately, in ``qc_params.py``.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, NamedTuple

from util.json_write import JSON_READ_ERRORS
from core.safe import swallow
from review.domain.dataset_name import dataset_display_name
from review.persistence import keep_copy
from review.persistence._io import atomic_write_json, is_suspended

_logger = logging.getLogger("review")

PERSISTENCE_FILENAME = "persistence.json"
SCHEMA_VERSION = 1

# Legacy sidecar filename → section key.
LEGACY_SIDECARS: dict[str, str] = {
    "ratios.json": "ratios",
    "heatmap_layouts.json": "heatmap_layouts",
    "line_order.json": "line_order",
}


#: The sections whose loaders treat a value of the wrong type as nothing saved: the type each is saved as, and its name
#: on screen. The other sections' loaders say so themselves (``persistence/registry.py``).
SECTION_TYPES: dict[str, tuple[type, str]] = {
    "ratios": (list, "ratios"),
    "plot_groups": (list, "saved selections"),
    "export_groups": (dict, "Batch Export groups"),
    "line_order": (dict, "line order"),
    "heatmap_layouts": (dict, "heat map layouts"),
    "saved_plots": (list, "Saved Plots"),
    "nanowell": (dict, "Nanowells settings"),
    "multivariate": (dict, "Multivariate settings"),
    "view_state": (dict, "saved view"),
}


#: Said once per dataset opened, when a save is refused because the file that could not be read now can.
READS_AGAIN_NOTICE = (
    f"{PERSISTENCE_FILENAME} could not be read when this dataset was opened and now can, so changes made here are not being "
    "saved and will be lost. Open the dataset again to use the file, then make them again.")

#: The same, said by the load that leaves the dataset for another one, and by a reopening that comes after an edit.
LEFT_NOTICE = (
    "{name}: " + PERSISTENCE_FILENAME + " could not be read when it was opened and later could, so changes made there were "
    "not saved. Open {name} again to use the file, then make them again.")
REOPENED_NOTICE = "Changes to {name} made before it was reopened were not saved; make them again."


class Dropped(NamedTuple):
    """What a loader that read its file could not use of it: *bad* of the *total* things called *noun*."""

    bad: int
    total: int
    noun: str = "record"

    def text(self, name: str) -> str:
        return f"{name}: {self.bad} of {self.total} {self.noun}{'' if self.total == 1 else 's'} unreadable"


def path_for(state) -> Path | None:
    if state.dataset.data_dir:
        return Path(state.dataset.data_dir) / PERSISTENCE_FILENAME
    return None


def read(state) -> dict:
    """Return the cached persistence doc, populating from disk on first call.

    Legacy sidecars whose section the document lacks, or that have no document
    beside them, are migrated into it and then deleted.
    Returns an empty dict when there's no data directory at all.
    """
    cached = state.dataset.persistence_doc
    if cached is not None:
        return cached
    p = path_for(state)
    if p is None:
        return {}
    if p.exists():
        doc = _parsed(p)
        if doc is None:
            doc = {}
            state.dataset.persistence_doc_degraded = True
        sv = doc.get("schema_version")
        if sv is not None and sv != SCHEMA_VERSION:
            # "Applying defaults" is now what actually happens. It used to be
            # only what the message said: the doc was then used unchanged, so a
            # file written by a different schema was read section by section as
            # if this build understood it.
            _logger.warning(
                "%s schema_version=%r (expected %d); this build will read it "
                "as empty and will not write over it.", p, sv, SCHEMA_VERSION,
            )
            doc = {}
            # Not ``persistence_doc_degraded``: that flag renames the file
            # aside, and this file is perfectly legible — it was written by a
            # different build of the app. A user who alternates builds would
            # lose the other one's state on every launch, under a filename
            # claiming it was unreadable. Refusing to *write* is enough to keep
            # both safe, and it is what the section-by-section read should have
            # done instead of using the document anyway.
            state.dataset.persistence_doc_foreign = True
        if not (getattr(state.dataset, "persistence_doc_degraded", False)
                or getattr(state.dataset, "persistence_doc_foreign", False)):
            # One that could not be read when the document was made, and was repaired since. Never into a document this
            # build could not use: writing it would replace that file.
            doc = _migrate_from_legacy(p, doc)
        # A section the document does have wins over its legacy sidecar.
        _warn_about_orphan_legacy(p.parent)
    else:
        doc = _migrate_from_legacy(p, {})
    doc.setdefault("schema_version", SCHEMA_VERSION)
    state.dataset.persistence_doc = doc
    return doc


def _load_json(p: Path) -> Any:
    # ``utf-8-sig``: an editor that saves a byte-order mark has not damaged the file.
    with open(p, "r", encoding="utf-8-sig") as fh:
        return json.load(fh)


def _parsed(p: Path) -> dict | None:
    """The document in *p*, or ``None``, logged, when it cannot be read."""
    try:
        doc = _load_json(p)
    except JSON_READ_ERRORS as exc:
        _logger.warning("Failed to read %s: %s", p, exc)
        return None
    if not isinstance(doc, dict):
        _logger.warning("%s is not a JSON object; ignoring.", p)
        return None
    return doc


def unread_sections(state) -> list[str]:
    """The sections that are saved and did not come back, by their names on screen: one of the wrong type, or one still in
    its legacy sidecar because that file cannot be read."""
    doc = read(state)
    lost = {key for key, (kind, _name) in SECTION_TYPES.items()
            if doc.get(key) is not None and not isinstance(doc[key], kind)}
    p = path_for(state)
    for filename, key in LEGACY_SIDECARS.items():
        if p is None or doc.get(key) is not None or not (p.parent / filename).exists():
            continue
        try:
            _load_json(p.parent / filename)
        except JSON_READ_ERRORS:
            lost.add(key)
    for key, (_kind, name) in SECTION_TYPES.items():
        if key in lost:
            keep_copy.note_section(state, key, name)      # a section that is only in a legacy file holds nothing here
    return [name for key, (_kind, name) in SECTION_TYPES.items() if key in lost]


def _set_aside_unreadable(p) -> str:
    """Move an unreadable ``persistence.json`` out of the way, keeping it.

    Overwriting it would destroy the only copy of everything the user saved —
    their ratios, layouts, curation, notes and sample definitions — because one
    section failed to parse. Renaming keeps that file recoverable by hand while
    letting the app start a clean one.
    """
    for alt in keep_copy.kept_names(p):
        if alt.exists():
            continue
        try:
            p.replace(alt)
        except OSError as exc:
            _logger.warning("Could not set aside %s: %s", p, exc)
            return ""
        _logger.warning(
            "Kept the unreadable %s as %s rather than overwriting it.",
            p.name, alt.name,
        )
        return alt.name
    return ""


def write(state, doc: dict) -> bool:
    """Atomically replace the on-disk doc and refresh the cache.

    Returns whether the write was made — or, inside a debounced autosave,
    accepted for the background writer, which reports its own failures. Every
    refusal answers ``False`` and logs why, so a caller that must not report a
    change it did not make (copying analysis in, absorbing a legacy file) can
    tell.
    """
    p = path_for(state)
    if p is None:
        return False
    if getattr(state.dataset, "persistence_doc_foreign", False):
        _logger.warning(
            "Not writing %s: it was written by a different schema version and "
            "this build would overwrite state it cannot read.", p)
        return False
    if is_suspended(p):
        # Before the degraded branch below renames the file aside: under a
        # suspension that rename would be the one change that lands.
        _logger.info("Not writing %s: writes are suspended under it.", p)
        return False
    if getattr(state.dataset, "persistence_doc_degraded", False):
        # The doc in memory is empty because the read failed, not because the
        # dataset has nothing saved. Writing it back would erase every section
        # the file still holds.
        if p.exists() and _parsed(p) is not None:
            # Repaired on disk since it was read. What is in memory was never read from it, so it is left as it is,
            # and is read when the dataset is next opened. ``set_section`` says so on screen.
            state.dataset.persistence_doc_reads_again = True
            _logger.warning("Not writing %s: it could not be read when this dataset was opened and now can. Open the "
                            "dataset again to use it.", p)
            return False
        if p.exists():
            kept_as = _set_aside_unreadable(p)
            if not kept_as:
                # The copy could not be made — a read-only directory, a permission
                # problem. Writing anyway would destroy the very file the rename
                # exists to preserve, which is the outcome this whole path is here
                # to avoid, so the write is abandoned instead.
                _logger.warning("Not writing %s: its unreadable predecessor could "
                                "not be preserved.", p)
                state.dataset.persistence_doc_not_kept = True
                return False
            state.dataset.persistence_doc_kept_as = kept_as
        state.dataset.persistence_doc_degraded = False
    doc.setdefault("schema_version", SCHEMA_VERSION)
    try:
        # ``deferrable``: inside a debounced autosave the file operations go to
        # the background writer, because this is nine persistence domains'
        # write path and every one of them was paying it on the GUI thread.
        # The JSON is serialised before this returns, which is what makes it
        # safe to hand over a dict that *is* the live cache assigned below.
        # Outside an autosave — an explicit save, a test — nothing is deferred
        # and this raises as it always did.
        atomic_write_json(p, doc, deferrable=True)
    except OSError as exc:
        _logger.warning("Failed to write %s: %s", p, exc)
        return False
    # The document holds every edit of the session, the ones an earlier save was refused for included.
    state.dataset.persistence_doc_reads_again = state.dataset.persistence_doc_edit_lost = False
    # A deferred write has not landed yet, so this is the optimistic half: the
    # cache takes the doc the user's edit produced, and a write that later
    # fails is reported by the writer rather than by rolling the cache back.
    # Rolling back would be worse — ``read`` would then hand the *pre-edit* doc
    # to the next ``set_section``, so one unwritable moment would erase the
    # edit from every subsequent write too.
    state.dataset.persistence_doc = doc
    return True


def get_section(ctx, key: str) -> Any:
    return read(ctx.state).get(key)


def set_section(ctx, key: str, value: Any) -> bool:
    """Mutate one section and flush the whole doc to disk. ``True`` when the
    write was made (or accepted by the background writer); see :func:`write`."""
    doc = read(ctx.state)
    if value is None:
        doc.pop(key, None)
    else:
        doc[key] = value
    ds = ctx.state.dataset
    said = getattr(ds, "persistence_doc_reads_again", False)
    path = path_for(ctx.state)
    # A section that was not all read is replaced only once the file holding it has been kept.
    if (path is not None and not getattr(ds, "persistence_doc_foreign", False)
            and not keep_copy.may_replace_sections(ctx, path, doc)):
        return False
    written = write(ctx.state, doc)
    _say_what_became_of_the_unreadable_file(ctx)
    if getattr(ds, "persistence_doc_reads_again", False) and not written:
        # The view is saved without being asked for; anything else is an edit of the user's.
        if key != "view_state":
            ds.persistence_doc_edit_lost = True
        # A load saving what it is about to leave says it itself (:func:`notice_on_leaving`).
        if not said and not getattr(ds, "persistence_doc_leaving", False):
            _say_reads_again(ctx)
    return written


def _say_what_became_of_the_unreadable_file(ctx) -> None:
    """After a write of a document that could not be read when it was opened: where the file went, or why it stayed."""
    ds = ctx.state.dataset
    kept_as, not_kept = getattr(ds, "persistence_doc_kept_as", ""), getattr(ds, "persistence_doc_not_kept", False)
    ds.persistence_doc_kept_as, ds.persistence_doc_not_kept = "", False
    if kept_as:
        keep_copy.say_kept(ctx, PERSISTENCE_FILENAME, keep_copy.UNREAD, kept_as)
    elif not_kept:
        keep_copy.say_refused(ctx, PERSISTENCE_FILENAME, keep_copy.UNREAD, "it could not be renamed")


def notice_on_leaving(state, incoming: Path) -> str:
    """What the load of *incoming* has to say about saves refused to the dataset still open; ``""`` for nothing.

    Nothing unless an edit was lost: a refused save of the view alone lost nothing the user asked to keep."""
    ds = state.dataset
    if not (ds.persistence_doc_reads_again and ds.persistence_doc_edit_lost):
        return ""
    name = dataset_display_name(ds.data_dir)
    if Path(incoming).resolve() != Path(ds.data_dir).resolve():
        return LEFT_NOTICE.format(name=name)
    return REOPENED_NOTICE.format(name=name)


def _say_reads_again(ctx) -> None:
    notify = getattr(ctx, "notify", None)
    if notify is None:
        return
    with swallow("reporting that persistence.json reads again", level=logging.WARNING):
        notify.set_status(READS_AGAIN_NOTICE)
        # About the dataset, not the tab on screen: a tab change must not clear it.
        notify.status_owner = None
        notify.toast(READS_AGAIN_NOTICE, kind="error", msec=12000)


def _migrate_from_legacy(persistence_path: Path, doc: dict[str, Any]) -> dict:
    """Roll any legacy sidecars in *persistence_path.parent* into *doc*, for the sections it lacks.

    Successfully migrated legacy files are deleted only after the consolidated
    doc has been written, so a crash mid-migration leaves the legacy files
    intact for a retry next time.
    """
    data_dir = persistence_path.parent
    doc.setdefault("schema_version", SCHEMA_VERSION)
    migrated: list[Path] = []
    for filename, section in LEGACY_SIDECARS.items():
        legacy = data_dir / filename
        if doc.get(section) is not None or not legacy.exists():
            continue
        try:
            doc[section] = _load_json(legacy)
        except JSON_READ_ERRORS as exc:
            _logger.warning("Skipping legacy %s during migration: %s", legacy, exc)
            continue
        migrated.append(legacy)
    if not migrated:
        return doc
    try:
        atomic_write_json(persistence_path, doc)
    except OSError as exc:
        _logger.warning(
            "Failed to write %s during migration: %s (legacy files left in place)",
            persistence_path, exc,
        )
        return doc
    for legacy in migrated:
        try:
            legacy.unlink()
        except OSError as exc:
            _logger.warning("Could not remove legacy %s: %s", legacy, exc)
    _logger.info(
        "Migrated %d legacy sidecar(s) into %s",
        len(migrated), persistence_path.name,
    )
    return doc


def _warn_about_orphan_legacy(data_dir: Path) -> None:
    for filename in LEGACY_SIDECARS:
        if (data_dir / filename).exists():
            _logger.warning(
                "%s exists alongside %s; the legacy file will be ignored.",
                filename, PERSISTENCE_FILENAME,
            )
