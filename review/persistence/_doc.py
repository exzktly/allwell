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
from review.persistence import as_read, keep_copy
from review.persistence._io import atomic_write_json, content_mark, is_suspended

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
        doc, mark = _parsed(p)
        if mark is not None:
            as_read.put(state.dataset, p.name, mark)
        if doc is None:
            doc = {}
            state.dataset.persistence_doc_degraded = True
            keep_copy.note_document(state, keep_copy.UNREAD)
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
            # Not ``persistence_doc_degraded``: a save then keeps a copy and
            # writes a new file, and this file is perfectly legible — it was written by a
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
            doc = _migrate_from_legacy(p, doc, state.dataset)
        # A section the document does have wins over its legacy sidecar.
        _warn_about_orphan_legacy(p.parent)
    else:
        # There is none, or the folder is out of reach for a moment: one that turns up was not read.
        keep_copy.note_document(state, keep_copy.ABSENT)
        doc = _migrate_from_legacy(p, {}, state.dataset)
    if not state.dataset.doc_was_read:
        # Once for each load: a later reading, after another writer, is not what the session's state came from.
        state.dataset.doc_was_read = True
        state.dataset.read_as.update({key: keep_copy.parsed_mark(key, value) for key, value in doc.items()
                                      if key != "schema_version"})
    doc.setdefault("schema_version", SCHEMA_VERSION)
    state.dataset.persistence_doc = doc
    return doc


def _load_json(p: Path) -> Any:
    # ``utf-8-sig``: an editor that saves a byte-order mark has not damaged the file.
    with open(p, "r", encoding="utf-8-sig") as fh:
        return json.load(fh)


def parsed(data: bytes, p: Path) -> dict | None:
    """The document in *data*, the bytes of *p*, or ``None``, logged, when it cannot be read."""
    try:
        doc = json.loads(data.decode("utf-8-sig"))
    except JSON_READ_ERRORS as exc:
        _logger.warning("Failed to read %s: %s", p, exc)
        return None
    if not isinstance(doc, dict):
        _logger.warning("%s is not a JSON object; ignoring.", p)
        return None
    return doc


def _parsed(p: Path) -> tuple[dict | None, str | None]:
    """:func:`parsed` of the file *p*, and the mark of its contents."""
    try:
        with open(p, "rb") as fh:
            data = fh.read()
    except OSError as exc:
        _logger.warning("Failed to read %s: %s", p, exc)
        return None, None
    return parsed(data, p), content_mark(data)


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
            keep_copy.note_section(state, key, name)
    return [name for key, (_kind, name) in SECTION_TYPES.items() if key in lost]


def write(state, doc: dict, *, saving: str | None = None) -> bool:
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
        _logger.info("Not writing %s: writes are suspended under it.", p)
        return False
    doc.setdefault("schema_version", SCHEMA_VERSION)
    try:
        # ``deferrable``: inside a debounced autosave the file operations go to
        # the background writer, because this is nine persistence domains'
        # write path and every one of them was paying it on the GUI thread.
        # The JSON is serialised before this returns, which is what makes it
        # safe to hand over a dict that *is* the live cache assigned below.
        # Outside an autosave — an explicit save, a test — nothing is deferred
        # and this raises as it always did.
        atomic_write_json(p, doc, deferrable=True, record=as_read.Recorder(state.dataset, p.name, saving))
    except OSError as exc:
        _logger.warning("Failed to write %s: %s", p, exc)
        return False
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


def take_section(ctx, key: str) -> Any:
    """:func:`get_section` for a loader that puts what it gets into the session's state, which is from there on a copy of
    this value (``persistence/as_read.py``)."""
    value = get_section(ctx, key)
    if ctx.state.dataset.data_dir:
        ctx.state.dataset.read_as[key] = keep_copy.section_mark(key, value)
        ctx.state.dataset.carried.discard(key)
    return value


def set_section(ctx, key: str, value: Any) -> bool:
    """Mutate one section and flush the whole doc to disk. ``True`` when the
    write was made (or accepted by the background writer); see :func:`write`."""
    doc = read(ctx.state)
    was = doc.get(key)
    if value is None:
        doc.pop(key, None)
    else:
        doc[key] = value
    ds = ctx.state.dataset
    path = path_for(ctx.state)
    # What was not read when the dataset was opened is replaced only once it has been kept.
    mine = None
    if path is not None and not ds.persistence_doc_foreign:
        mine = keep_copy.may_replace_document(ctx, path, doc, key, was)
        if mine is None:
            return False
    if mine is not None:
        ds.read_as[key] = mine      # this session's copy of the section is what is being saved
    written = write(ctx.state, doc, saving=key)
    if not written:
        ds.read_as.pop(key, None)
    return written


def _migrate_from_legacy(persistence_path: Path, doc: dict[str, Any], ds) -> dict:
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
        atomic_write_json(persistence_path, doc, record=as_read.Recorder(ds, persistence_path.name))
    except OSError as exc:
        _logger.warning(
            "Failed to write %s during migration: %s (legacy files left in place)",
            persistence_path, exc,
        )
        return doc
    ds.wrote.update(keep_copy.section_mark(LEGACY_SIDECARS[old.name], doc[LEGACY_SIDECARS[old.name]]) for old in migrated)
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
