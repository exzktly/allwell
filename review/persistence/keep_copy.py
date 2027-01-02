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

Healthy files are held to the same rule against another window or program (``persistence/as_read.py``): each section of
``persistence.json`` and each of the two cell files counts as read at the value it had when it was read or last saved.
One this session has not changed since is carried on from the disk; one that both have changed is copied first, as
``<name>.replaced-<n>.json``. A noted block of ``pipeline_info.json`` is looked at once more just before it is replaced
(:func:`record_of`).
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import NamedTuple

from core.safe import swallow
from review.domain.dataset_name import dataset_display_name
from review.domain.viewer_state import (
    PIPELINE_INFO_FILENAME, SAVED_BLOCKS, pipeline_info_is_unreadable, resolve_pipeline_info_path,
)
from review.persistence import as_read
from review.persistence._io import BlockRecord, content_mark, is_suspended, on_gui_thread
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
#: Why a file is copied that was read: somebody else has written over what this session is about to replace.
CHANGED = "was changed by another window or program after {dataset} was opened"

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
    return parsed_mark(key, json.loads(json.dumps(value)))      # keys become text, as in the file


def parsed_mark(key: str, value: object) -> str:
    """:func:`section_mark` of a value that was parsed from a file, whose keys are text already."""
    return f"{key} {content_mark(json.dumps(value, sort_keys=True).encode())}"


def _mark_known(wrote: set, kept: dict, mark: str) -> bool:
    return mark in wrote or (mark in kept and kept[mark].exists())


def _known(ds, mark: str) -> bool:
    """Whether what *mark* stands for was written by this session or is in a copy it kept."""
    return _mark_known(ds.wrote, ds.kept, mark)


def _keep(kept: dict, path: Path, tag: str | None = None) -> Path:
    """:func:`keep_copy`, and what the copy holds from here on counts as *kept*."""
    # cycle: keep_copy -> _doc -> keep_copy
    from review.persistence import _doc

    alt = keep_copy(path, tag) if tag else keep_copy(path)
    data = alt.read_bytes()
    kept[content_mark(data)] = alt
    if path.name == _doc.PERSISTENCE_FILENAME:
        held = _doc.parsed(data, alt) or {}
        kept.update({section_mark(key, value): alt for key, value in held.items() if value is not None})
    elif path.name == PIPELINE_INFO_FILENAME:
        held = _doc.parsed(data, alt) or {}
        kept.update({section_mark(_BLOCK + key, held[key]): alt for key in SAVED_BLOCKS if held.get(key) is not None})
    return alt


def may_replace(ctx, path: Path, mine: str) -> bool:
    """Whether *path*, a file of its own, may be written with what *mine* marks (``as_read.state_mark``). It may not
    when no copy can be made of what would be replaced, nor, with nothing said, when this session has changed nothing and
    somebody else has: theirs stays."""
    ds = ctx.state.dataset
    noted = ds.unread.get(path.name)
    if is_suspended(path):
        return True
    name, why, tag = (noted.name, noted.why, None) if noted else (path.name, CHANGED, "replaced")
    try:
        if not path.exists():
            return True
        data = path.read_bytes()
        mark = content_mark(data)
        theirs = not as_read.seen(ds, path.name, mark)
        if noted is None and not theirs:
            return True
        # A file of its own that was noted holds rows nobody has seen, so its being read does not make it known.
        if noted is not None and _known(ds, mark):
            return True
        # Left alone only when all of theirs was read or there was nothing to read: a damaged file is saved over, once kept.
        if theirs and ds.read_as.get(path.name) == mine and (noted is None or noted.why == ABSENT):
            return False
        if noted is None and mark in ds.kept and ds.kept[mark].exists():
            return True
        alt = _keep(ds.kept, path, tag)
    except OSError as exc:
        say_refused(ctx, name, why, str(exc))
        return False
    say_kept(ctx, name, why, alt.name)
    return True


def _noted_blocks(ds) -> list[str]:
    return [block for block in SAVED_BLOCKS if _BLOCK + block in ds.unread]


def _block_known(wrote: set, kept: dict, block: str, doc: dict) -> bool:
    return doc.get(block) is None or _mark_known(wrote, kept, section_mark(_BLOCK + block, doc[block]))


def record_of(ctx, *written: str) -> BlockRecord | None:
    """What ``update_json_atomic`` records the writing of the blocks *written* with; ``None`` when nothing is noted.

    Just before a document lands, a noted block of *written* that it replaces is looked at once more, and copied when
    this session has neither written nor kept what it holds: another writer may have put it there since
    :func:`may_replace_block` was asked. Each block of *written* is this session's from there on, whatever another writer
    does to the rest of the file. The whole file is this session's only if every other noted block in it is known too.

    Both run where the write runs, which may be the background writer after another dataset has been opened, so what
    they rest on is taken here."""
    ds = ctx.state.dataset
    noted = _noted_blocks(ds)
    if not noted:
        return None
    notes = {block: ds.unread[_BLOCK + block] for block in noted}
    wrote, kept, generation, name = ds.wrote, ds.kept, ds.load_generation, dataset_display_name(ds.data_dir)

    def known(block: str, doc: dict) -> bool:
        return _block_known(wrote, kept, block, doc)

    def record(doc: dict) -> set | None:
        wrote.update(section_mark(_BLOCK + block, doc[block]) for block in written if doc.get(block) is not None)
        return wrote if all(known(block, doc) for block in noted) else None

    def replacing(path: Path, raw: bytes) -> None:
        owed = _blocks_to_keep(wrote, kept, notes, path, raw, written)
        if not owed:
            return
        what, why = _what(path, [note.name for note in owed.values()]), next(iter(owed.values())).why
        try:
            alt = _keep(kept, path)
        except OSError as exc:
            raise OSError(f"{what} {why.format(dataset='this dataset')}, and no copy of it could be made: {exc}") from exc
        on_gui_thread(lambda: say_kept(ctx, what, why, alt.name, None if generation == ds.load_generation else name))

    return BlockRecord(record, replacing)


def _blocks_to_keep(wrote: set, kept: dict, notes: dict, path: Path, data: bytes, blocks) -> dict:
    """The noted blocks among *blocks* that hold, in *data*, the contents of *path*, something neither written by this
    session nor kept. A file this session wrote, or has a copy of, is not parsed again."""
    # cycle: keep_copy -> _doc -> keep_copy
    from review.persistence import _doc

    noted = {block: notes[block] for block in blocks if block in notes}
    # One that cannot be read is refused by every writer, so there is nothing to replace.
    if not noted or _mark_known(wrote, kept, content_mark(data)) or pipeline_info_is_unreadable(path.parent):
        return {}
    held = _doc.parsed(data, path) or {}
    return {block: note for block, note in noted.items() if not _block_known(wrote, kept, block, held)}


def _owed_blocks(ds, path: Path, blocks) -> dict:
    """:func:`_blocks_to_keep` of the file as it is now, by this session's notes."""
    notes = {block: ds.unread[_BLOCK + block] for block in _noted_blocks(ds)}
    if not any(block in notes for block in blocks) or not path.exists():
        return {}
    return _blocks_to_keep(ds.wrote, ds.kept, notes, path, path.read_bytes(), blocks)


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
        if not _owed_blocks(ds, path, [block]):
            return True
        alt = _keep(ds.kept, path)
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


def may_replace_document(ctx, path: Path, doc: dict, saving: str, was: object) -> str | None:
    """:func:`may_replace` for ``persistence.json`` about to be written as *doc*, for the save of section *saving*, which
    *doc* held as *was* until now. What somebody else has written into the file since this session read or wrote it is
    first put into *doc*: every other section as the file has it, and *saving* too when this session has not changed it.
    When both have changed *saving* the file is copied first, as it is for a noted section that is not known.

    Returns the mark of this session's copy of *saving*, or ``None`` when no copy could be made and nothing may be
    written."""
    ds = ctx.state.dataset
    mine = section_mark(saving, doc.get(saving))
    if is_suspended(path):
        return mine
    notes = {key: noted for key, noted in ds.unread.items()
             if key not in OWN_FILES.values() and not key.startswith(_BLOCK)}
    ds.wrote.add(mine)
    why, tag, owed = CHANGED, "replaced", {}
    whole = notes                   # what is owed of a file that is noted whole and cannot be read
    try:
        if not path.exists():
            _leave_unchanged(ds, doc, saving, mine, was)
            return mine
        data = path.read_bytes()
        mark = content_mark(data)
        ours = as_read.seen(ds, path.name, mark)
        on_disk, theirs = None, was
        if not ours or notes:
            on_disk = _on_disk(data, path)
            if path.name in notes:
                notes = _each_section({**(on_disk or {}), **doc}, notes[path.name].why)
            if on_disk is None:
                # Nothing can be taken over from it, so all of it is copied, unless this session made it.
                if not _known(ds, mark):
                    owed = whole or {saving: Noted(CHANGED, _section_name(saving) or saving)}
            else:
                theirs = on_disk.get(saving)
                if not ours:
                    _take_over(ds, doc, on_disk, saving)
        # With nothing noted, nothing from another writer in the file and nothing of theirs carried on in *saving*,
        # there is no second change to look for.
        compare = saving in notes or saving in ds.carried or not ours
        unchanged = _leave_unchanged(ds, doc, saving, mine, theirs)
        if not unchanged and compare and (ours or on_disk is not None):
            if saving in notes:
                if theirs is not None and not _known(ds, section_mark(saving, theirs)):
                    owed = {saving: notes[saving]}
            elif _both_changed(ds, saving, mine, theirs):
                owed = {saving: Noted(CHANGED, _section_name(saving) or saving)}
        if on_disk is not None:
            owed = {**_sections_to_keep(ds, {k: v for k, v in notes.items() if k != saving}, doc, on_disk), **owed}
        if owed:
            why = next(iter(owed.values())).why
            tag = "replaced" if why == CHANGED else None
            alt = _keep(ds.kept, path, tag)
            say_kept(ctx, _what(path, [noted.name for noted in owed.values()]), why, alt.name)
        if not ours:
            as_read.put(ds, path.name, mark)
        if not unchanged:
            ds.carried.discard(saving)      # it is this session's value that is written
    except OSError as exc:
        why = next(iter(owed.values())).why if owed else CHANGED
        names = [noted.name for noted in owed.values()]
        if saving not in owed and path.name not in owed and (name := _section_name(saving)):
            names.append(name)              # what this save was for is not saved either
        say_refused(ctx, _what(path, names), why, str(exc),
                    edited=saving != "view_state" or set(owed) != {"view_state"})
        return None
    return mine


def _on_disk(data: bytes, path: Path) -> dict | None:
    """The sections in *data* that can be taken over: ``None`` for a file that cannot be read, and for another build's,
    whose sections are not this one's."""
    # cycle: keep_copy -> _doc -> keep_copy
    from review.persistence import _doc

    held = _doc.parsed(data, path)
    if held is None or held.get("schema_version", _doc.SCHEMA_VERSION) != _doc.SCHEMA_VERSION:
        return None
    return held


def _take_over(ds, doc: dict, on_disk: dict, saving: str) -> None:
    """Give *doc* every section but *saving* as *on_disk* has it: this save has changed none of them."""
    for key in (set(doc) | set(on_disk)) - {saving, "schema_version"}:
        if (key in doc, doc.get(key)) != (key in on_disk, on_disk.get(key)):
            ds.carried.add(key)
        if key in on_disk:
            doc[key] = on_disk[key]
        else:
            del doc[key]


def _leave_unchanged(ds, doc: dict, saving: str, mine: str, theirs: object) -> bool:
    """Whether this session's copy of *saving* is as it was read or last saved; then *doc* is given *theirs*."""
    if ds.read_as.get(saving) != mine:
        return False
    if theirs is None:
        doc.pop(saving, None)
    else:
        doc[saving] = theirs
    if section_mark(saving, theirs) != mine:
        ds.carried.add(saving)
    return True


def _both_changed(ds, saving: str, mine: str, theirs: object) -> bool:
    """Whether *theirs*, about to be replaced, is another writer's change of a section this session has changed too."""
    if theirs is None:
        return False
    mark = section_mark(saving, theirs)
    read = ds.read_as.get(saving, section_mark(saving, None))
    return mark not in (mine, read) and not _known(ds, mark)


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
        alt = _keep(ds.kept, path)
    except OSError as exc:
        first = next(iter(owed.values()))
        raise OSError(f"{_what(path, [noted.name for noted in owed.values()])} {first.why.format(dataset='this dataset')}, "
                      f"and no copy of it could be made: {exc}") from exc
    say_kept(ctx, _what(path, [noted.name for noted in owed.values()]), next(iter(owed.values())).why, alt.name)


def _before_replacing_blocks(ctx, path: Path, blocks) -> None:
    ds = ctx.state.dataset
    try:
        owed = _owed_blocks(ds, path, blocks)
        if not owed:
            return
        alt = _keep(ds.kept, path)
    except OSError as exc:
        noted = [ds.unread[_BLOCK + block] for block in blocks if _BLOCK + block in ds.unread]
        raise OSError(f"{_what(path, [note.name for note in noted])} {noted[0].why.format(dataset='this dataset')}, "
                      f"and no copy of it could be made: {exc}") from exc
    say_kept(ctx, _what(path, [note.name for note in owed.values()]), next(iter(owed.values())).why, alt.name)


def _dataset_words(ds) -> str:
    """The open dataset as a message names it: by name once another is on its way in."""
    return dataset_display_name(ds.data_dir) if ds.persistence_doc_leaving else "this dataset"


def say_kept(ctx, what: str, why: str, kept_as: str, dataset: str | None = None) -> None:
    """*dataset* names the dataset for a message that arrives after another one has been opened."""
    said_of = dataset or _dataset_words(ctx.state.dataset)
    msg = f"{what} {why.format(dataset=said_of)}. It was kept as {kept_as} before saving over it."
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
