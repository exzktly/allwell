"""What each sample's card on the Sample Data page says and offers, decided from the disk and the page's own state.
Qt-free, and cheap: it reads whether a handful of files exist, so it runs on the UI thread on every refresh.

A card is in exactly one state at a time (:data:`STATES`):

* **working** — this sample's download or preparation is running (the worker says which stage);
* **ready** — the sample's folder holds its ``demo.json``, which the prepare step writes last, so a folder that has
  one is whole (``demo_data_compute._finish``, ``synthetic_compute.render_synthetic_plate``);
* **failed** / **offline** — the last attempt in this session ended so, with its reason;
* **not downloaded** (made-on-this-computer samples: **not made yet**), or **downloaded** when the archive is in
  the download folder but has not been turned into a dataset.

The chip's tone follows the design language's text tones (``ui.text_roles``): attention while working, success for
ready, failure for failed. No colour is named here.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from datasets.demo_data.catalogue import SampleEntry
from datasets.demo_data.check_compute import ANSWER_KEY_NAME, NOT_RUN, PASSED, CheckReport
from util.public_archives import ARCHIVES

WORKING, READY, FAILED, OFFLINE, ABSENT, DOWNLOADED = (
    "working", "ready", "failed", "offline", "absent", "downloaded")
STATES = (WORKING, READY, FAILED, OFFLINE, ABSENT, DOWNLOADED)

#: The worker's stages, as the chip and the progress line name them.
DOWNLOADING, CHECKING, CONVERTING, MAKING = "downloading", "checking", "converting", "making"
STAGE_CHIP = {DOWNLOADING: "Downloading", CHECKING: "Checking", CONVERTING: "Converting", MAKING: "Making"}

CHIP = {READY: "Ready", FAILED: "Failed", OFFLINE: "Offline", DOWNLOADED: "Downloaded"}
CHIP_NOT_DOWNLOADED = "Not downloaded"
CHIP_NOT_MADE = "Not made yet"

DOWNLOAD_AND_ANALYZE = "Download and analyze"
PREPARE_AND_ANALYZE = "Prepare and analyze"
MAKE_AND_ANALYZE = "Make and analyze"
ANALYZE_SUGGESTED = "Analyze with suggested settings"
#: A ready sample whose suggested settings are not written yet (``preset`` is ``None``): the folder alone is handed
#: over, and the button does not claim settings it will not send.
OPEN_IN_ANALYZE = "Open in Analyze"
TRY_AGAIN = "Try again"

BUSY_ELSEWHERE = "Another sample is being prepared; wait for it to finish or cancel it."
#: A sample whose converter this build does not have (Zip Loose Folder or Convert OME-TIFF removed).
NO_CONVERTER = "This build has no {tool}, which turns this sample into a dataset."
CONVERTER_TOOL = {"cho": "Zip Loose Folder", "tubhiswt": "Convert OME-TIFF"}

#: Said on a card whose suggested settings track cells (ruling S3), before anything runs.
TRACKING_NOTE = "Its suggested settings track cells, which needs Trackastra on this computer. {problem}"
TRACKING_UNKNOWN = ("Set up local tracking under Analyze ▸ Track cells, or choose a remote host under Run on, "
                    "before you run it.")

#: How a check's outcome reads on the card, by its state; a run not made yet says nothing.
CHECK_TONE = {PASSED: "success", "failed": "failure", "partial": "attention", "not_checked": None}


@dataclass(frozen=True)
class CardState:
    """Everything a card shows that is not its fixed text (title, description, size, terms)."""

    state: str
    chip: str
    #: ``ui.text_roles`` tone of the chip: ``"attention"``, ``"success"``, ``"failure"`` or ``None``.
    chip_tone: str | None
    #: The main button's text, and whether it can be pressed now (with the reason when it cannot).
    action: str
    action_enabled: bool = True
    action_reason: str = ""
    #: Cancel stands in the main button's place while the sample's work runs.
    cancellable: bool = False
    #: The last attempt's reason, in the failure tone (``offline`` is drawn without one: nothing is broken), or a
    #: notice of how it ended that is no failure (a cancel), in no tone.
    reason: str = ""
    can_delete: bool = False
    can_review: bool = False
    #: The diagnostic of the sample's run, and its tone.
    diagnostic: str = ""
    diagnostic_tone: str | None = None
    #: S3's note: the suggested settings need something this computer may not have.
    note: str = ""


def sample_dir(samples_root: Path, sample: SampleEntry) -> Path:
    """Where *sample*'s dataset is kept."""
    return Path(samples_root) / sample.id


def archive_files(downloads: Path, sample: SampleEntry) -> tuple[Path, ...]:
    """The download folder's files for *sample*: the archive and its partial download (none for a made sample)."""
    if not sample.archive:
        return ()
    path = Path(downloads) / ARCHIVES[sample.archive].filename
    return path, path.with_name(path.name + ".part")


def is_ready(samples_root: Path, sample: SampleEntry) -> bool:
    return (sample_dir(samples_root, sample) / ANSWER_KEY_NAME).is_file()


def tracks_cells(sample: SampleEntry) -> bool:
    """Whether *sample*'s suggested settings tick *Track cells*."""
    options = (sample.preset or {}).get("execution_options") or {}
    return bool(str(options.get("track") or "").strip())


def held_bytes(samples_root: Path, downloads: Path, sample: SampleEntry) -> int:
    """What deleting *sample* frees: its dataset folder, results included, and its downloaded files."""
    total = 0
    folder = sample_dir(samples_root, sample)
    if folder.is_dir():
        total += sum(p.stat().st_size for p in folder.rglob("*") if p.is_file() and not p.is_symlink())
    total += sum(p.stat().st_size for p in archive_files(downloads, sample) if p.is_file())
    return total


def card_state(sample: SampleEntry, *, samples_root: Path, downloads: Path, working: str | None = None,
               busy_elsewhere: bool = False, failure: tuple[str, str] | None = None,
               check: CheckReport | None = None, converters: Mapping[str, object] | None = None,
               tracking_problem: str | None = None, tracking_known: bool = True, notice: str = "") -> CardState:
    """The state of *sample*'s card.

    *working* is the stage of this sample's running job, or ``None``; *busy_elsewhere* says another sample's job is
    running (one at a time). *failure* is ``(FAILED or OFFLINE, reason)`` from the last attempt. *check* is the
    diagnostic of the sample's run. *converters* holds the converters the build has, by sample id's need.
    *tracking_problem* is what stops tracking on this computer (``None`` when it can track, or the check has not
    answered); *tracking_known* is ``False`` when the page cannot ask (Analyze absent), and the note then says what
    to set up. *notice* is how the last attempt ended when that was no failure (a cancel), shown on a card at rest.
    """
    folder_files = [p for p in archive_files(downloads, sample) if p.is_file()]
    ready = is_ready(samples_root, sample)
    held = ready or bool(folder_files) or sample_dir(samples_root, sample).exists()
    note = ""
    if tracks_cells(sample):
        if not tracking_known:
            note = TRACKING_NOTE.format(problem=TRACKING_UNKNOWN)
        elif tracking_problem:
            note = TRACKING_NOTE.format(problem=tracking_problem)
    if working is not None:
        return CardState(WORKING, STAGE_CHIP.get(working, working.capitalize()), "attention", action="",
                         cancellable=True, note=note)
    if ready:
        action = ANALYZE_SUGGESTED if sample.preset else OPEN_IN_ANALYZE
        diagnostic, tone = "", None
        if check is not None and check.state != NOT_RUN:
            diagnostic, tone = check.message, CHECK_TONE.get(check.state)
        return CardState(READY, CHIP[READY], "success", action=action, can_delete=True,
                         can_review=check is not None and check.state != NOT_RUN,
                         diagnostic=diagnostic, diagnostic_tone=tone, note=note)
    missing = _missing_converter(sample, converters)
    if failure is not None:
        state, reason = failure
        action, enabled, why = TRY_AGAIN, not busy_elsewhere and not missing, BUSY_ELSEWHERE if busy_elsewhere else ""
        return CardState(state, CHIP[state], "failure" if state == FAILED else None, action=action,
                         action_enabled=enabled, action_reason=missing or why, reason=reason,
                         can_delete=held, note=note)
    if not sample.archive:
        state, chip, action = ABSENT, CHIP_NOT_MADE, MAKE_AND_ANALYZE
    elif any(p.name == ARCHIVES[sample.archive].filename for p in folder_files):
        state, chip, action = DOWNLOADED, CHIP[DOWNLOADED], PREPARE_AND_ANALYZE
    else:
        state, chip, action = ABSENT, CHIP_NOT_DOWNLOADED, DOWNLOAD_AND_ANALYZE
    why = missing or (BUSY_ELSEWHERE if busy_elsewhere else "")
    return CardState(state, chip, None, action=action, action_enabled=not why, action_reason=why, reason=notice,
                     can_delete=held, note=note)


def _missing_converter(sample: SampleEntry, converters: Mapping[str, object] | None) -> str:
    """Why *sample* cannot be prepared in this build, or ``""``."""
    if not sample.archive:
        return ""
    tool = CONVERTER_TOOL.get(sample.id)
    if tool is None or (converters is not None and converters.get(sample.id) is not None):
        return ""
    return NO_CONVERTER.format(tool=tool)
