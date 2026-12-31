"""A copy is kept of a curation file that could not be read, before anything is saved over it.

A file of the user's work that a load could not read, in whole or in part, leaves that part of the screen empty, and the
next save of it writes that over the file. So the load notes it (:func:`note_layer`, :func:`note_section`), and the
first save that would replace it keeps the file beside it first, as ``<name>.unreadable-<n>.json``
(:func:`may_replace`). The kept copy is never written again. When no copy can be made, nothing is saved over the file.

``cell_overrides.json`` and ``cell_sets.json`` are noted by file. ``persistence.json`` is noted by section, with the
value it held: a write that carries a section on as it was replaces nothing and needs no copy.
"""

from __future__ import annotations

import copy
import logging
import os
from collections.abc import Iterator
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


class Noted(NamedTuple):
    why: str                #: :data:`UNREAD` or :data:`NOT_LOADED`
    name: str               #: what the message calls it
    held: object = None     #: a section's value as the load found it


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
        fh = open(alt, "xb")
        try:
            with fh:
                fh.write(data)
                fh.flush()
                with swallow("fsync unsupported on this filesystem", level=logging.DEBUG):
                    os.fsync(fh.fileno())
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


def note_unread_by_a_failed_load(state) -> None:
    """Note every curation layer a load that stopped had not read: what it holds is not on screen either."""
    for domain in [*OWN_FILES, *CURATION_SECTIONS]:
        if domain not in state.dataset.layers_read:
            note_layer(state, domain, NOT_LOADED)


def may_replace(ctx, path: Path) -> bool:
    """Whether *path*, a file of its own, may be written: it was read, or a copy of it has been kept just now."""
    noted = getattr(ctx.state.dataset, "damaged_files", {}).get(path.name)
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


def may_replace_sections(ctx, path: Path, doc: dict) -> bool:
    """:func:`may_replace` for ``persistence.json`` about to be written as *doc*. One copy of the file holds every
    section that was not read, so it settles them all."""
    damaged = getattr(ctx.state.dataset, "damaged_sections", {})
    changed = [noted for key, noted in damaged.items() if doc.get(key) != noted.held]
    if not changed or is_suspended(path):
        return True
    if not path.exists():
        damaged.clear()
        return True
    what = f"{path.name} ({', '.join(noted.name for noted in changed)})"
    try:
        alt = keep_copy(path)
    except OSError as exc:
        say_refused(ctx, what, changed[0].why, str(exc))
        return False
    damaged.clear()
    say_kept(ctx, what, changed[0].why, alt.name)
    return True


def _dataset_words(ds) -> str:
    """The open dataset as a message names it: by name once another is on its way in."""
    return dataset_display_name(ds.data_dir) if ds.persistence_doc_leaving else "this dataset"


def say_kept(ctx, what: str, why: str, kept_as: str) -> None:
    msg = f"{what} {why.format(dataset=_dataset_words(ctx.state.dataset))}. It was kept as {kept_as} before saving over it."
    _logger.warning("%s", msg)
    _show(ctx, msg)


def say_refused(ctx, what: str, why: str, error: str) -> None:
    """The refused-save warning, for a file left as it is because no copy of it could be made."""
    from review.persistence.registry import say_not_saved

    ds = ctx.state.dataset
    dataset = _dataset_words(ds)
    detail = f"it {why.format(dataset=dataset)}, and no copy of it could be made: {error}"
    then = (f"The file is left as it is, and the changes made to it in {dataset} were not saved." if ds.persistence_doc_leaving
            else "The file is left as it is. The edit is lost when you open a dataset or quit.")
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
