"""A copy is kept of a curation file that could not be read, before anything is saved over it.

A file of the user's work that a load could not read, in whole or in part, leaves that part of the screen empty, and the
next save of it writes that over the file. So the load notes it (:func:`note_layer`, :func:`note_section`), and the
first save that would replace it keeps the file beside it first, as ``<name>.unreadable-<n>.json``
(:func:`may_replace`). The kept copy is never written again. When no copy can be made, nothing is saved over the file.

``cell_overrides.json`` and ``cell_sets.json`` are noted by file. ``persistence.json`` is noted by section, with the
value it held: a write that carries a section on as it was replaces nothing and needs no copy. A section stays noted
until it is replaced, so a repair made to it in the file is carried on whatever else has been copied and saved.
"""

from __future__ import annotations

import copy
import errno
import logging
import os
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import NamedTuple

from core.safe import swallow
from review.domain.dataset_name import dataset_display_name
from review.persistence._io import is_suspended

_logger = logging.getLogger("review")

#: The layers saved in a file of their own, by persistence domain.
OWN_FILES = {"cell_overrides": "cell_overrides.json", "cell_sets": "cell_sets.json"}
#: The curation layers saved as a section of ``persistence.json``, by the name the load's report gives them.
CURATION_SECTIONS = {"field_exclusions": "field exclusions", "triage_decisions": "triage decisions",
                     "qc_params": "QC thresholds", "crop_region": "crop region"}

#: Why a file is noted: the load read it and could not use all of it, or the load stopped before reading it.
UNREAD = "could not be read in full when {dataset} was opened"
NOT_LOADED = "was not read, because {dataset} did not finish loading"

#: What ``fsync`` answers on a filesystem that has no such call. Anything else means the bytes may not be on disk.
_NO_FSYNC = {errno.EINVAL, errno.ENOTSUP, errno.EOPNOTSUPP, errno.ENOSYS}
#: A section read from the file each time it is used, so a load that stopped has not left it unread.
_READ_WHEN_USED = "saved_plots"


class Noted(NamedTuple):
    why: str                #: :data:`UNREAD` or :data:`NOT_LOADED`
    name: str               #: what the message calls it
    held: object = None     #: a section's value as the load, or the last look at the file, found it
    copied: bool = False    #: a kept copy holds the section as *held* has it


def kept_names(p: Path) -> Iterator[Path]:
    """The names a kept copy of *p* may take: numbered ones, then one that cannot already be taken, so running out of
    tidy names never turns into abandoning every save from here on."""
    for n in range(1, 100):
        yield p.with_name(f"{p.stem}.unreadable-{n}{p.suffix}")
    yield p.with_name(f"{p.stem}.unreadable-{os.getpid()}-{os.urandom(4).hex()}{p.suffix}")


def keep_copy(p: Path) -> Path:
    """Copy *p* beside itself and return the copy, or the copy already there that holds the same bytes. Raises
    ``OSError`` when no copy can be made; no file that exists is written."""
    data = p.read_bytes()
    for alt in kept_names(p):
        if alt.exists():
            with swallow(f"reading the kept copy {alt}"):
                if alt.read_bytes() == data:
                    return alt
            continue
        try:
            fh = open(alt, "xb")
        except FileExistsError:             # a link that leads nowhere, or another program took the name just now
            continue
        try:
            with fh:
                fh.write(data)
                fh.flush()
                try:
                    os.fsync(fh.fileno())
                except OSError as exc:
                    if exc.errno not in _NO_FSYNC:
                        raise
                    _logger.debug("fsync unsupported for %s: %s", alt, exc)
        except OSError:
            # A copy cut short must not pass for one.
            with swallow(f"removing the part-written {alt}"):
                alt.unlink()
            raise
        return alt
    raise OSError(f"no free name to keep a copy of {p.name} under")


def note_layer(state, domain: str, why: str = UNREAD) -> None:
    """Note that *domain*'s saved work is there and was not all read."""
    if domain in OWN_FILES:
        state.dataset.damaged_files.setdefault(OWN_FILES[domain], Noted(why, OWN_FILES[domain]))
    elif domain in CURATION_SECTIONS:
        note_section(state, domain, CURATION_SECTIONS[domain], why)


def note_section(state, key: str, name: str, why: str = UNREAD) -> None:
    """Note that section *key* of ``persistence.json`` was not all read; nothing is noted when it holds nothing."""
    from review.persistence import _doc

    value = _doc.read(state).get(key)
    if value is not None:
        state.dataset.damaged_sections.setdefault(key, Noted(why, name, copy.deepcopy(value)))


def note_read(state, domain: str) -> None:
    """Note that *domain*'s loader has run: what is saved for it is on screen, however late after a failed load."""
    state.dataset.layers_read.add(domain)
    noted = state.dataset.damaged_sections.get(domain)
    if noted is not None and noted.why == NOT_LOADED:
        del state.dataset.damaged_sections[domain]


def note_unread_by_a_failed_load(state) -> None:
    """Note everything a load that stopped had not read: it is not on screen, so a save would write over it."""
    from review.persistence import _doc

    _doc.unread_sections(state)             # notes the sections of the wrong type, read or not
    names = {key: name for key, (_type, name) in _doc.SECTION_TYPES.items() if key != _READ_WHEN_USED}
    for domain in OWN_FILES:
        if domain not in state.dataset.layers_read:
            note_layer(state, domain, NOT_LOADED)
    for key, name in {**names, **CURATION_SECTIONS}.items():
        if key not in state.dataset.layers_read:
            note_section(state, key, name, NOT_LOADED)


def may_replace(ctx, path: Path) -> bool:
    """Whether *path*, a file of its own, may be written: it was read, or a copy of it has been kept just now."""
    noted = ctx.state.dataset.damaged_files.get(path.name)
    if noted is None or is_suspended(path):
        return True
    if not path.exists():
        del ctx.state.dataset.damaged_files[path.name]
        return True
    try:
        alt = keep_copy(path)
    except OSError as exc:
        say_refused(ctx, path.name, noted.why, str(exc))
        return False
    del ctx.state.dataset.damaged_files[path.name]
    say_kept(ctx, path.name, noted.why, alt.name)
    return True


def _owed(noted: Noted, key: str, on_disk: dict | None) -> bool:
    """Whether replacing section *key* needs a copy of the file first: no kept copy holds it as the file has it now."""
    return not noted.copied or on_disk is None or on_disk.get(key) != noted.held


def _settle(damaged: dict, replaced: Iterable[str], copied: bool) -> None:
    """Drop the sections being *replaced* from *damaged*. The rest stay noted, as held by the copy when one was made."""
    for key in replaced:
        del damaged[key]
    if copied:
        for key, noted in damaged.items():
            damaged[key] = noted._replace(copied=True)


def _section_name(key: str) -> str:
    """What a message calls section *key* of ``persistence.json``; ``""`` for one with no name on screen."""
    from review.persistence import _doc

    return _doc.SECTION_TYPES[key][1] if key in _doc.SECTION_TYPES else CURATION_SECTIONS.get(key, "")


def may_replace_sections(ctx, path: Path, doc: dict, saving: str) -> bool:
    """:func:`may_replace` for ``persistence.json`` about to be written as *doc*, for the save of section *saving*. One
    copy of the file holds every section that was not read, so the others need none of their own while they stay as they
    are in it.

    A noted section is compared with the file as it stands: one repaired there since is carried on as repaired, and a
    change to it keeps a copy of the repaired file.
    """
    damaged = ctx.state.dataset.damaged_sections
    if not damaged or is_suspended(path):
        return True
    if not path.exists():
        damaged.clear()
        return True
    on_disk = _on_disk(path)
    changed = {}
    for key, noted in damaged.items():
        if doc.get(key) != noted.held:
            changed[key] = noted
        elif on_disk is not None and on_disk.get(key) != noted.held:
            _carry(doc, key, on_disk.get(key))
            damaged[key] = noted._replace(held=copy.deepcopy(on_disk.get(key)), copied=False)
    replaced = list(changed)
    if on_disk is None:
        changed = dict(damaged)             # the file has stopped parsing: whatever is written replaces all of it
    owed = {key: noted for key, noted in changed.items() if _owed(noted, key, on_disk)}
    if not owed:
        _settle(damaged, replaced, copied=False)
        return True
    names = [noted.name for noted in owed.values()]
    why = next(iter(owed.values())).why
    try:
        alt = keep_copy(path)
    except OSError as exc:
        if saving not in owed and (name := _section_name(saving)):
            names.append(name)              # what this save was for is not saved either
        say_refused(ctx, f"{path.name} ({', '.join(names)})", why, str(exc),
                    edited=saving != "view_state" or set(owed) != {"view_state"})
        return False
    _settle(damaged, replaced, copied=on_disk is not None)
    say_kept(ctx, f"{path.name} ({', '.join(names)})", why, alt.name)
    return True


def before_replacing(ctx, path: Path, new: dict, absent: object) -> None:
    """For a writer that changes named blocks of a file as it stands (``checked_update``): keep the copy the file is owed
    before *new* replaces a section, or the whole file, that was not read. Raises ``OSError`` when none can be made."""
    from review.persistence import _doc

    ds = ctx.state.dataset
    own = path.name in OWN_FILES.values()
    if not (own or path.name == _doc.PERSISTENCE_FILENAME):
        return
    noted_here = ds.damaged_files if own else ds.damaged_sections
    if not noted_here or not path.exists():
        return
    on_disk = None if own else _on_disk(path)
    if own:
        replaced = [path.name] if path.name in ds.damaged_files else []
        owed = [ds.damaged_files[key] for key in replaced]
    else:
        replaced = [key for key, noted in ds.damaged_sections.items()
                    if key in new and (new[key] is absent or new[key] != noted.held)]
        owed = [ds.damaged_sections[key] for key in replaced if _owed(ds.damaged_sections[key], key, on_disk)]
    if not owed:
        _settle(noted_here, replaced, copied=False)
        return
    what = path.name if own else f"{path.name} ({', '.join(noted.name for noted in owed)})"
    try:
        alt = keep_copy(path)
    except OSError as exc:
        raise OSError(f"{what} {owed[0].why.format(dataset='this dataset')}, and no copy of it could be made: {exc}") from exc
    _settle(noted_here, replaced, copied=on_disk is not None)
    say_kept(ctx, what, owed[0].why, alt.name)


def _on_disk(path: Path) -> dict | None:
    """``persistence.json`` as it stands, ``None`` when it cannot be read."""
    from review.persistence import _doc

    return _doc._parsed(path)


def _carry(doc: dict, key: str, value: object) -> None:
    if value is None:
        doc.pop(key, None)
    else:
        doc[key] = copy.deepcopy(value)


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
