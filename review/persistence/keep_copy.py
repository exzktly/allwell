"""Saved work that was not read when its dataset was opened is never replaced before a copy of it is kept.

Work is not read when its file is damaged, when the load stops before it, or when the file is not there and turns up
later. What was not read is noted (``DatasetState.unread``) and stays noted until the dataset is closed. While a note
stands, a save first looks at what is on the disk. What this session wrote itself, or what a copy kept in this session
holds, may be replaced; anything else is copied beside the file first, as ``<name>.unreadable-<n>.json``, and when no copy
can be made nothing is saved. The comparison is of contents, so nothing has to be settled when a write fails, a file comes
and goes, or a person repairs it meanwhile. With nothing noted, nothing is compared.

The blocks of ``pipeline_info.json`` that hold saved work (gates and ON cutoffs, sample definitions, sample variables)
are noted one by one, each judged on its own; a writer replaces only its own block and leaves the others as they are.

``cell_overrides.json`` and ``cell_sets.json`` are noted by file, ``persistence.json`` by section. A noted section this
session has not saved is written back as the file has it. A ``persistence.json`` that could not be read, or was not
there, is noted whole. Once it can be read (it was repaired, its folder was out of reach for a moment, or another window
has written it) it is taken section by section in the same way.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple

from core.safe import swallow
from review.domain.dataset_name import dataset_display_name
from review.domain.viewer_state import (
    PIPELINE_INFO_FILENAME, SAVED_BLOCKS, pipeline_info_is_unreadable, resolve_pipeline_info_path,
)
from review.persistence._io import content_mark, is_suspended
from domain.kept_copy import keep_copy

_logger = logging.getLogger("review")

#: The layers saved in a file of their own, by persistence domain.
OWN_FILES = {"cell_overrides": "cell_overrides.json", "cell_sets": "cell_sets.json"}
#: The curation layers saved as a section of ``persistence.json``, by the name the load's report gives them.
CURATION_SECTIONS = {"field_exclusions": "field exclusions", "triage_decisions": "triage decisions",
                     "qc_params": "QC thresholds", "crop_region": "crop region"}

#: What the note of a block of ``pipeline_info.json`` is filed under, before the block's key.
_BLOCK = f"{PIPELINE_INFO_FILENAME}:"

#: Why something is noted: the load could not use all of it, stopped before reading it, or did not find it.
UNREAD = "could not be read in full when {dataset} was opened"
NOT_LOADED = "was not read, because {dataset} did not finish loading"
ABSENT = "was not there when {dataset} was opened"

#: A section read from the file each time it is used, so a load that stopped has not left it unread.
_READ_WHEN_USED = "saved_plots"


class Noted(NamedTuple):
    why: str                #: :data:`UNREAD`, :data:`NOT_LOADED` or :data:`ABSENT`
    name: str               #: what the message calls it


def note_layer(state, domain: str, why: str = UNREAD) -> None:
    """Note that *domain*'s saved work was not all read."""
    if domain in OWN_FILES:
        state.dataset.unread.setdefault(OWN_FILES[domain], Noted(why, OWN_FILES[domain]))
    elif domain in CURATION_SECTIONS:
        note_section(state, domain, CURATION_SECTIONS[domain], why)


def note_section(state, key: str, name: str, why: str = UNREAD) -> None:
    """Note that section *key* of ``persistence.json`` was not all read, also one that holds nothing yet."""
    state.dataset.unread.setdefault(key, Noted(why, name))


def note_document(state, why: str) -> None:
    """Note that nothing of ``persistence.json`` was read."""
    # cycle: keep_copy -> _doc -> keep_copy
    from review.persistence import _doc

    state.dataset.unread[_doc.PERSISTENCE_FILENAME] = Noted(why, _doc.PERSISTENCE_FILENAME)


def note_read(state, domain: str) -> None:
    """Note that *domain*'s loader has run: what is saved for it is on screen, however late after a failed load. A file
    of its own that was not there is noted, in case it turns up."""
    ds = state.dataset
    ds.layers_read.add(domain)
    key = OWN_FILES.get(domain, domain)
    if key in ds.unread and ds.unread[key].why == NOT_LOADED:
        del ds.unread[key]
    if domain in OWN_FILES and ds.data_dir and not (Path(ds.data_dir) / key).exists():
        note_layer(state, domain, ABSENT)


def note_block(state, block: str, why: str = UNREAD) -> None:
    """Note that saved block *block* of ``pipeline_info.json`` was not all read."""
    state.dataset.unread.setdefault(_BLOCK + block, Noted(why, SAVED_BLOCKS[block]))


def note_block_read(state, block: str, *, got: bool = False) -> None:
    """:func:`note_read` for a block of ``pipeline_info.json``."""
    ds = state.dataset
    # *got* is a loader saying it holds the file's contents; any other is checked, at the price of a read.
    if not got:
        if pipeline_info_is_unreadable(Path(ds.data_dir)):
            note_block(state, block)        # its loader got nothing of what may be there
            return
        if not resolve_pipeline_info_path(Path(ds.data_dir)).exists():
            return
    ds.layers_read.add(_BLOCK + block)
    if _BLOCK + block in ds.unread and ds.unread[_BLOCK + block].why == NOT_LOADED:
        del ds.unread[_BLOCK + block]


def note_load_failed(state, domain: str) -> None:
    """Note what *domain*'s loader raised over: it did not get what is saved."""
    # cycle: keep_copy -> _doc -> keep_copy
    from review.persistence import _doc

    block = {"sample_variables": "variables", "sample_definitions": "sample_definitions"}.get(domain)
    if block is not None:
        note_block(state, block)
    elif domain in _doc.SECTION_TYPES:
        note_section(state, domain, _doc.SECTION_TYPES[domain][1])
    else:
        note_layer(state, domain)


def note_unread_by_a_failed_load(state) -> None:
    """Note everything a load that stopped had not read: it is not on screen, so a save would write over it."""
    # cycle: keep_copy -> _doc -> keep_copy
    from review.persistence import _doc

    _doc.unread_sections(state)             # notes the sections of the wrong type, read or not
    names = {key: name for key, (_type, name) in _doc.SECTION_TYPES.items() if key != _READ_WHEN_USED}
    for domain in OWN_FILES:
        if domain not in state.dataset.layers_read:
            note_layer(state, domain, NOT_LOADED)
    for key, name in {**names, **CURATION_SECTIONS}.items():
        if key not in state.dataset.layers_read:
            note_section(state, key, name, NOT_LOADED)
    for block in SAVED_BLOCKS:
        if _BLOCK + block not in state.dataset.layers_read:
            note_block(state, block, NOT_LOADED)


def section_mark(key: str, value: object) -> str:
    """What section *key* holding *value* is known by, the same before it is written and after it is read back."""
    plain = json.loads(json.dumps(value))           # keys become text, as in the file
    return f"{key} {content_mark(json.dumps(plain, sort_keys=True).encode())}"


def _known(ds, mark: str) -> bool:
    """Whether what *mark* stands for was written by this session or is in a copy it kept."""
    return mark in ds.wrote or (mark in ds.kept and ds.kept[mark].exists())


def _keep(ds, path: Path) -> Path:
    """:func:`keep_copy`, and what the copy holds from here on counts as kept."""
    # cycle: keep_copy -> _doc -> keep_copy
    from review.persistence import _doc

    alt = keep_copy(path)
    data = alt.read_bytes()
    ds.kept[content_mark(data)] = alt
    if path.name == _doc.PERSISTENCE_FILENAME:
        held = _doc.parsed(data, alt) or {}
        ds.kept.update({section_mark(key, value): alt for key, value in held.items() if value is not None})
    elif path.name == PIPELINE_INFO_FILENAME:
        held = _doc.parsed(data, alt) or {}
        ds.kept.update({section_mark(_BLOCK + key, held[key]): alt for key in SAVED_BLOCKS if held.get(key) is not None})
        ds.kept[content_mark(data)] = alt
    return alt


def may_replace(ctx, path: Path) -> bool:
    """Whether *path*, a file of its own, may be written: what it holds is known, or has been copied just now."""
    ds = ctx.state.dataset
    noted = ds.unread.get(path.name)
    if noted is None or is_suspended(path):
        return True
    try:
        if not path.exists() or _known(ds, content_mark(path.read_bytes())):
            return True
        alt = _keep(ds, path)
    except OSError as exc:
        say_refused(ctx, noted.name, noted.why, str(exc))
        return False
    say_kept(ctx, noted.name, noted.why, alt.name)
    return True


def _noted_blocks(ds) -> list[str]:
    return [block for block in SAVED_BLOCKS if _BLOCK + block in ds.unread]


def _block_known(ds, block: str, doc: dict) -> bool:
    return doc.get(block) is None or _known(ds, section_mark(_BLOCK + block, doc[block]))


def record_of(ds, *written: str) -> Callable[[dict], set | None] | None:
    """What ``update_json_atomic`` records the writing of the blocks *written* with; ``None`` when nothing is noted.

    It is asked about each document about to land. Each noted block of *written* is this session's from there on, whatever
    another writer does to the rest of the file. The whole file is this session's only if every other noted block in it is
    known too: one that another writer put there since the file was looked at is still owed a copy."""
    noted = _noted_blocks(ds)
    if not noted:
        return None

    def record(doc: dict) -> set | None:
        ds.wrote.update(section_mark(_BLOCK + block, doc[block])
                        for block in written if block in noted and doc.get(block) is not None)
        return ds.wrote if all(_block_known(ds, block, doc) for block in noted) else None

    return record


def _blocks_to_keep(ds, path: Path, blocks) -> dict:
    """The noted blocks among *blocks* that hold, in *path*, something neither written by this session nor kept. A file
    this session wrote, or has a copy of, is not parsed again."""
    # cycle: keep_copy -> _doc -> keep_copy
    from review.persistence import _doc

    noted = {block: ds.unread[_BLOCK + block] for block in blocks if _BLOCK + block in ds.unread}
    if not noted or not path.exists():
        return {}
    data = path.read_bytes()
    # One that cannot be read is refused by every writer, so there is nothing to replace.
    if _known(ds, content_mark(data)) or pipeline_info_is_unreadable(path.parent):
        return {}
    held = _doc.parsed(data, path) or {}
    return {block: note for block, note in noted.items() if not _block_known(ds, block, held)}


def may_replace_block(ctx, data_dir, block: str) -> bool:
    """Whether saved block *block* of the dataset's ``pipeline_info.json`` may be written: what it holds is known, or the
    file has been copied just now."""
    ds = ctx.state.dataset
    if _BLOCK + block not in ds.unread:
        return True
    path = resolve_pipeline_info_path(Path(data_dir))
    if is_suspended(path):
        return True
    noted = ds.unread[_BLOCK + block]
    what = _what(path, [noted.name])
    try:
        if not _blocks_to_keep(ds, path, [block]):
            return True
        alt = _keep(ds, path)
    except OSError as exc:
        say_refused(ctx, what, noted.why, str(exc))
        return False
    say_kept(ctx, what, noted.why, alt.name)
    return True


def _section_name(key: str) -> str:
    """What a message calls section *key* of ``persistence.json``; ``""`` for one with no name on screen."""
    # cycle: keep_copy -> _doc -> keep_copy
    from review.persistence import _doc

    return _doc.SECTION_TYPES[key][1] if key in _doc.SECTION_TYPES else CURATION_SECTIONS.get(key, "")


def _each_section(keys, why: str) -> dict[str, Noted]:
    """What a note of the whole ``persistence.json`` stands for once the file can be read: one for each section in *keys*."""
    return {key: Noted(why, _section_name(key) or key) for key in keys if key != "schema_version"}


def may_replace_document(ctx, path: Path, doc: dict, saving: str) -> bool:
    """:func:`may_replace` for ``persistence.json`` about to be written as *doc*, for the save of section *saving*. The
    noted sections this session has not saved are first put into *doc* as the file has them."""
    # cycle: keep_copy -> _doc -> keep_copy
    from review.persistence import _doc

    ds = ctx.state.dataset
    notes = {key: noted for key, noted in ds.unread.items()
             if key not in OWN_FILES.values() and not key.startswith(_BLOCK)}
    if not notes or is_suspended(path):
        return True
    ds.wrote.add(section_mark(saving, doc.get(saving)))
    owed = notes
    try:
        if not path.exists():
            return True
        data = path.read_bytes()
        on_disk = _doc.parsed(data, path)
        if path.name in notes:
            if on_disk is not None and on_disk.get("schema_version", _doc.SCHEMA_VERSION) != _doc.SCHEMA_VERSION:
                on_disk = None                      # another build's: its sections are not this one's to take over
            notes = _each_section({**(on_disk or {}), **doc}, notes[path.name].why)
        if on_disk is not None:
            owed = _sections_to_keep(ds, notes, doc, on_disk)
            if not owed:
                return True
        elif _known(ds, content_mark(data)):
            return True
        alt = _keep(ds, path)
    except OSError as exc:
        names = [noted.name for noted in owed.values()]
        if saving not in owed and path.name not in owed and (name := _section_name(saving)):
            names.append(name)              # what this save was for is not saved either
        say_refused(ctx, _what(path, names), next(iter(owed.values())).why, str(exc),
                    edited=saving != "view_state" or set(owed) != {"view_state"})
        return False
    say_kept(ctx, _what(path, [noted.name for noted in owed.values()]), next(iter(owed.values())).why, alt.name)
    return True


def _sections_to_keep(ds, notes: dict, doc: dict, on_disk: dict) -> dict:
    """The noted sections whose value *on_disk* would be replaced by *doc* and is not known. One this session has not
    saved is put into *doc* as the file has it."""
    owed = {}
    for key, noted in notes.items():
        theirs = on_disk.get(key)
        if section_mark(key, doc.get(key)) not in ds.wrote:
            if theirs is None:
                doc.pop(key, None)
            else:
                doc[key] = theirs
        elif theirs is not None and not _known(ds, section_mark(key, theirs)):
            owed[key] = noted
    return owed


def _what(path: Path, names: list[str]) -> str:
    return path.name if names == [path.name] else f"{path.name} ({', '.join(names)})"


def before_replacing(ctx, path: Path, new: dict, absent: object) -> None:
    """For a writer that changes named blocks of a file as it stands (``checked_update``): keep the copy the file is owed
    before *new* replaces a section, or any of a file, that was not read. Raises ``OSError`` when none can be made."""
    # cycle: keep_copy -> _doc -> keep_copy
    from review.persistence import _doc

    ds = ctx.state.dataset
    own = path.name in OWN_FILES.values()
    if path.name == PIPELINE_INFO_FILENAME:
        _before_replacing_blocks(ctx, path, new)
        return
    if not own and path.name != _doc.PERSISTENCE_FILENAME:
        return
    owed = {key: noted for key, noted in ds.unread.items() if key in ([path.name] if own else new)}
    if not own and path.name in ds.unread:
        owed = _each_section(new, ds.unread[path.name].why)
    if not owed:
        return
    to_be = {} if own else {key: None if new[key] is absent else new[key] for key in owed}
    ds.wrote.update(section_mark(key, value) for key, value in to_be.items())
    try:
        if not path.exists():
            return
        data = path.read_bytes()
        if not own:
            owed = _sections_to_keep(ds, owed, to_be, _doc.parsed(data, path) or {})
        elif _known(ds, content_mark(data)):
            return
        if not owed:
            return
        alt = _keep(ds, path)
    except OSError as exc:
        first = next(iter(owed.values()))
        raise OSError(f"{_what(path, [noted.name for noted in owed.values()])} {first.why.format(dataset='this dataset')}, "
                      f"and no copy of it could be made: {exc}") from exc
    say_kept(ctx, _what(path, [noted.name for noted in owed.values()]), next(iter(owed.values())).why, alt.name)


def _before_replacing_blocks(ctx, path: Path, blocks) -> None:
    ds = ctx.state.dataset
    try:
        owed = _blocks_to_keep(ds, path, blocks)
        if not owed:
            return
        alt = _keep(ds, path)
    except OSError as exc:
        noted = [ds.unread[_BLOCK + block] for block in blocks if _BLOCK + block in ds.unread]
        raise OSError(f"{_what(path, [note.name for note in noted])} {noted[0].why.format(dataset='this dataset')}, "
                      f"and no copy of it could be made: {exc}") from exc
    say_kept(ctx, _what(path, [note.name for note in owed.values()]), next(iter(owed.values())).why, alt.name)


def _dataset_words(ds) -> str:
    """The open dataset as a message names it: by name once another is on its way in."""
    return dataset_display_name(ds.data_dir) if ds.persistence_doc_leaving else "this dataset"


def say_kept(ctx, what: str, why: str, kept_as: str) -> None:
    msg = f"{what} {why.format(dataset=_dataset_words(ctx.state.dataset))}. It was kept as {kept_as} before saving over it."
    ctx.state.dataset.kept_said.append(msg)
    _logger.warning("%s", msg)
    _show(ctx, msg)


def say_refused(ctx, what: str, why: str, error: str, edited: bool = True) -> None:
    """The refused-save warning, for a file left as it is because no copy of it could be made. *edited* is false when
    all that was to be saved is the view, which a load left unread."""
    # heavy: would load PySide6
    from review.persistence.registry import say_not_saved

    ds = ctx.state.dataset
    dataset = _dataset_words(ds)
    detail = f"it {why.format(dataset=dataset)}, and no copy of it could be made: {error}"
    if not ds.persistence_doc_leaving:
        then = "The file is left as it is. A later save tries again; the edit is lost if none succeeds before you open a " \
               "dataset or quit."
    elif edited:
        then = f"The file is left as it is, and the changes made to it in {dataset} were not saved."
    else:
        then = f"The file is left as it is, and the saved view of {dataset} was not updated."
    _logger.warning("Not writing over %s: %s", what, detail)
    if ds.persistence_doc_leaving or ds.opening is not None:
        ds.kept_notices.append(f"WARNING — {what} could not be saved to disk ({detail}). {then} See the log.")
        return
    _owe_after_gating(ctx, say_not_saved(ctx, what, detail, then=then))


def _show(ctx, msg: str) -> None:
    """Put *msg* on screen and see that it stays there."""
    ds = ctx.state.dataset
    if ds.persistence_doc_leaving or ds.opening is not None:
        # The load's own lines are still to come; it says this after them.
        ds.kept_notices.append(msg)
        return
    notify = getattr(ctx, "notify", None)
    if notify is None:
        return
    with swallow("reporting a kept copy"):
        notify.toast(msg, kind="warn", msec=12000)
        _status(notify, msg)
        from PySide6.QtCore import QTimer

        # The control that made the edit writes its own line once the save returns. Not said over another load's lines.
        generation = ds.load_generation
        QTimer.singleShot(0, lambda: _status(notify, msg) if ds.load_generation == generation else None)
    _owe_after_gating(ctx, msg)


def _status(notify, msg: str) -> None:
    with swallow("reporting a kept copy"):
        notify.set_status(msg)
        # About the dataset, not the tab on screen: a tab change must not clear it.
        notify.status_owner = None


def _owe_after_gating(ctx, msg: str) -> None:
    """A gating pass that is running ends with its own line; have it say *msg* again."""
    worker = getattr(getattr(getattr(ctx, "runtime", None), "cell_gating", None), "worker", None)
    if worker is not None and worker.isRunning():
        cg = ctx.state.cell_gating
        cg.load_notice = " — ".join(part for part in (cg.load_notice, msg) if part)
