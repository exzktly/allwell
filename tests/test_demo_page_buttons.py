"""The Sample Data page's cards: each state, and what each button does, driven by pressing the buttons a person
presses. Nothing here reaches the network: ``util.public_data.fetch`` and the prepare steps are faked, the synthetic
plate is drawn for real (about a second, offline).

``tests/test_demo_handoff.py`` drives the same page through the real ``DatasetsTab`` into a real Analyze form.
"""
from __future__ import annotations

import dataclasses
import errno
import re
import socket
import threading
import urllib.error

import pytest

from datasets.demo_data import card_compute, catalogue, check_compute, demo_data_compute
from datasets.demo_data import worker as worker_mod
from datasets.demo_data.card_compute import card_state
from datasets.demo_data.check_compute import CheckReport, write_answer_key
from util import public_data
from util.public_archives import ARCHIVES

TRACKED = {"execution_options": {"segmentation_method": "classical_threshold", "track": "greedy"}}


def _entry(sample_id: str, **change):
    return dataclasses.replace(catalogue.entry(sample_id), **change)


# ── card_compute: the state of a card, Qt-free ──────────────────────────────

@pytest.fixture
def dirs(tmp_path):
    root, downloads = tmp_path / "samples", tmp_path / "samples" / "downloads"
    downloads.mkdir(parents=True)
    return root, downloads


def _ready(root, sample_id: str) -> None:
    (root / sample_id).mkdir(parents=True, exist_ok=True)
    write_answer_key(root / sample_id, sample=sample_id, expected=None)


def test_a_sample_at_rest_reads_by_what_it_needs(dirs):
    root, downloads = dirs
    synthetic, cho = catalogue.entry("synthetic"), catalogue.entry("cho")
    made = card_state(synthetic, samples_root=root, downloads=downloads)
    assert (made.state, made.chip, made.action, made.action_enabled, made.can_delete) == (
        "absent", "Not made yet", "Make and analyze", True, False)
    fetched = card_state(cho, samples_root=root, downloads=downloads, converters={"cho": object()})
    assert (fetched.chip, fetched.action) == ("Not downloaded", "Download and analyze")
    (downloads / ARCHIVES["cho"].filename).write_bytes(b"x")
    held = card_state(cho, samples_root=root, downloads=downloads, converters={"cho": object()})
    assert (held.state, held.chip, held.action, held.can_delete) == (
        "downloaded", "Downloaded", "Prepare and analyze", True)


def test_a_partial_download_is_not_called_downloaded_but_can_be_deleted(dirs):
    root, downloads = dirs
    (downloads / (ARCHIVES["cho"].filename + ".part")).write_bytes(b"x")
    state = card_state(catalogue.entry("cho"), samples_root=root, downloads=downloads, converters={"cho": 1})
    assert (state.chip, state.action, state.can_delete) == ("Not downloaded", "Download and analyze", True)


def test_ready_offers_the_suggested_settings_only_when_there_are_some(dirs):
    root, downloads = dirs
    _ready(root, "cho")
    bare = card_state(_entry("cho", preset=None), samples_root=root, downloads=downloads)
    assert (bare.state, bare.chip, bare.chip_tone, bare.action) == ("ready", "Ready", "success", "Open in Analyze")
    preset = card_state(_entry("cho", preset=TRACKED), samples_root=root, downloads=downloads)
    assert preset.action == "Analyze with suggested settings"


def test_a_folder_without_its_answer_key_is_not_ready(dirs):
    """``demo.json`` is written last; a folder holding only ``in/`` is a half-made sample, offered for deletion."""
    root, downloads = dirs
    (root / "synthetic" / "in").mkdir(parents=True)
    state = card_state(catalogue.entry("synthetic"), samples_root=root, downloads=downloads)
    assert (state.state, state.can_delete) == ("absent", True)


@pytest.mark.parametrize("report, text, tone, review", [
    (None, "", None, False),
    (CheckReport("not_run", "Not run yet."), "", None, False),
    (CheckReport("passed", "Diagnostic passed: 64 of 64 nuclei found."),
     "Diagnostic passed: 64 of 64 nuclei found.", "success", True),
    (CheckReport("failed", "Diagnostic failed: 60 of 64 nuclei found."),
     "Diagnostic failed: 60 of 64 nuclei found.", "failure", True),
    (CheckReport("partial", "Diagnostic not passed: the run is incomplete."),
     "Diagnostic not passed: the run is incomplete.", "attention", True),
    (CheckReport("not_checked", "Ran, but not checked: this sample has no answer key."),
     "Ran, but not checked: this sample has no answer key.", None, True),
])
def test_a_ready_card_shows_its_runs_diagnostic_in_its_tone(dirs, report, text, tone, review):
    root, downloads = dirs
    _ready(root, "synthetic")
    state = card_state(catalogue.entry("synthetic"), samples_root=root, downloads=downloads, check=report)
    assert (state.diagnostic, state.diagnostic_tone, state.can_review) == (text, tone, review)


def test_a_failure_offers_try_again_with_its_reason_and_offline_is_not_drawn_as_a_failure(dirs):
    root, downloads = dirs
    cho = catalogue.entry("cho")
    failed = card_state(cho, samples_root=root, downloads=downloads, failure=("failed", "Damaged."),
                        converters={"cho": 1})
    assert (failed.chip, failed.chip_tone, failed.action, failed.reason, failed.action_enabled) == (
        "Failed", "failure", "Try again", "Damaged.", True)
    offline = card_state(cho, samples_root=root, downloads=downloads, failure=("offline", "No connection."),
                         converters={"cho": 1})
    assert (offline.chip, offline.chip_tone, offline.reason) == ("Offline", None, "No connection.")


def test_one_sample_at_a_time_and_a_missing_converter_each_say_why(dirs):
    root, downloads = dirs
    busy = card_state(catalogue.entry("synthetic"), samples_root=root, downloads=downloads, busy_elsewhere=True)
    assert (busy.action_enabled, busy.action_reason) == (False, card_compute.BUSY_ELSEWHERE)
    missing = card_state(catalogue.entry("tubhiswt"), samples_root=root, downloads=downloads,
                         converters={"tubhiswt": None})
    assert (missing.action_enabled, missing.action_reason) == (
        False, "This build has no Convert OME-TIFF, which turns this sample into a dataset.")
    working = card_state(catalogue.entry("cho"), samples_root=root, downloads=downloads, working="converting")
    assert (working.chip, working.chip_tone, working.cancellable) == ("Converting", "attention", True)


def test_the_tracking_note_is_said_only_for_a_preset_that_tracks(dirs):
    root, downloads = dirs
    problem = "Local tracking is not set up."
    tracked = _entry("cho", preset=TRACKED)
    assert card_state(tracked, samples_root=root, downloads=downloads, tracking_problem=problem).note == (
        "Its suggested settings track cells, which needs Trackastra on this computer. Local tracking is not set up.")
    assert card_state(tracked, samples_root=root, downloads=downloads, tracking_problem=None).note == ""
    unknown = card_state(tracked, samples_root=root, downloads=downloads, tracking_known=False).note
    assert unknown == card_compute.TRACKING_NOTE.format(problem=card_compute.TRACKING_UNKNOWN)
    untracked = _entry("cho", preset={"execution_options": {"track": ""}})
    assert card_state(untracked, samples_root=root, downloads=downloads, tracking_problem=problem).note == ""


# ── the page, through its controller ────────────────────────────────────────

class _Fetch:
    """Stands in for ``util.public_data.fetch``: writes a small archive, reports progress, or raises *error*. With
    *hold* it waits, looking at the cancel, until the test lets it go."""

    def __init__(self, error: BaseException | None = None, hold: bool = False) -> None:
        self.error, self.calls = error, []
        self.release = threading.Event()
        self.started = threading.Event()
        self.hold = hold

    def __call__(self, name, *, dest_dir, progress=None, cancelled=None, **_kw):
        self.calls.append(name)
        self.started.set()
        if self.hold:
            while not self.release.wait(0.01):
                if cancelled is not None and cancelled():
                    raise public_data.DownloadCancelled("the download was cancelled")
        if self.error is not None:
            raise self.error
        path = dest_dir / ARCHIVES[name].filename
        dest_dir.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"archive")
        if progress is not None:
            progress(3_000_000, 10_000_000)
            progress(10_000_000, 10_000_000)
        return path


class _Prepare:
    """Stands in for ``prepare_cho`` / ``prepare_tubhiswt``: records its call and writes a whole (tiny) sample."""

    def __init__(self) -> None:
        self.calls = []

    def __call__(self, archive, dest, *converters, log=None, cancelled=None):
        self.calls.append((archive, dest, converters))
        (dest / "in").mkdir(parents=True)
        write_answer_key(dest, sample=dest.name, expected=None)
        return dest


def _unavailable(reason) -> public_data.PublicDataUnavailable:
    try:
        raise urllib.error.URLError(reason)
    except urllib.error.URLError as cause:
        try:
            raise public_data.PublicDataUnavailable(
                f"data.celltrackingchallenge.net: URLError: {cause}") from cause
        except public_data.PublicDataUnavailable as exc:
            return exc


@pytest.fixture
def page(qtbot, monkeypatch, tmp_path):
    """``make(**kw)`` builds the controller over a samples folder in *tmp_path* with the fakes in place; returns
    ``(controller, fetch, prepare, handed)`` — *handed* records each call to Analyze."""
    monkeypatch.delenv("ALLWELL_PUBLIC_DATA_DIR", raising=False)
    made = []

    def make(fetch=None, presets=None, converters=None, tracking_problem=None, review=None):
        from datasets.demo_data.controller import DemoDataController
        fetch = fetch or _Fetch()
        prepare = _Prepare()
        monkeypatch.setattr(public_data, "fetch", fetch)
        monkeypatch.setattr(demo_data_compute, "prepare_cho", prepare)
        monkeypatch.setattr(demo_data_compute, "prepare_tubhiswt", prepare)
        if presets:
            monkeypatch.setattr(catalogue, "CATALOGUE", tuple(
                dataclasses.replace(s, preset=presets.get(s.id, s.preset)) for s in catalogue.CATALOGUE))
        handed = []
        ctrl = DemoDataController(
            on_open_in_analyze=lambda *a, **k: handed.append((a, k)), on_open_in_review=review,
            converters=converters if converters is not None else {"loose": object(), "ome": object(),
                                                                 "ome_params": object()},
            tracking_problem=tracking_problem, samples_root=tmp_path / "samples")
        qtbot.addWidget(ctrl.page)
        made.append(ctrl)
        return ctrl, fetch, prepare, handed

    yield make
    for ctrl in made:
        ctrl.shutdown()


def _finish(qtbot, ctrl) -> None:
    assert ctrl._worker is not None, "no job started"
    qtbot.waitUntil(lambda: ctrl._worker is None, timeout=30_000)


def test_download_and_analyze_fetches_prepares_then_hands_over_with_the_preset(qtbot, page):
    preset = {"execution_options": {"nuclear_token": "nuc", "z_handling": "volume"}}
    ctrl, fetch, prepare, handed = page(presets={"cho": preset})
    card = ctrl.page.cards["cho"]
    assert card.main.text() == "Download and analyze"
    card.main.click()
    assert not card.main.isVisibleTo(card) and card.cancel.isVisibleTo(card)       # Cancel in its place
    _finish(qtbot, ctrl)
    assert fetch.calls == ["cho"]
    archive, dest, converters = prepare.calls[0]
    assert archive == ctrl.downloads() / ARCHIVES["cho"].filename
    assert dest == ctrl.samples_root() / "cho"
    assert converters == (ctrl._converters["loose"],)
    (args, kwargs), = handed
    assert args == (str(ctrl.samples_root() / "cho"), preset)
    assert kwargs == {"settings_source": "the sample “CHO nuclei (3-D, over time)”"}
    assert args[1] is not preset                                  # a copy: Analyze may not change the catalogue
    assert (card.chip.text(), card.main.text()) == ("Ready", "Analyze with suggested settings")


def test_tubhiswt_is_prepared_with_the_ome_converter_and_its_params(qtbot, page):
    ctrl, _fetch, prepare, _handed = page()
    ctrl.page.cards["tubhiswt"].main.click()
    _finish(qtbot, ctrl)
    assert prepare.calls[0][2] == (ctrl._converters["ome"], ctrl._converters["ome_params"])


def test_a_ready_sample_is_handed_over_at_once_and_without_settings_when_it_has_none(qtbot, page):
    ctrl, fetch, _prepare, handed = page(presets={"tubhiswt": None})
    ctrl.page.cards["tubhiswt"].main.click()
    _finish(qtbot, ctrl)
    assert handed == [((str(ctrl.samples_root() / "tubhiswt"),), {})]
    card = ctrl.page.cards["tubhiswt"]
    assert card.main.text() == "Open in Analyze"
    card.main.click()
    assert ctrl._worker is None and fetch.calls == ["tubhiswt"]      # nothing fetched again
    assert len(handed) == 2


def test_the_synthetic_plate_is_drawn_for_real_and_nothing_is_downloaded(qtbot, page):
    ctrl, fetch, _prepare, handed = page()
    card = ctrl.page.cards["synthetic"]
    card.main.click()
    _finish(qtbot, ctrl)
    folder = ctrl.samples_root() / "synthetic"
    assert fetch.calls == [] and (folder / "demo.json").is_file() and len(list((folder / "in").glob("*.zip"))) == 4
    assert card.chip.text() == "Ready" and handed


def test_progress_reads_in_megabytes_while_the_download_runs(qtbot, page):
    fetch = _Fetch(hold=True)
    ctrl, *_ = page(fetch=fetch)
    card = ctrl.page.cards["cho"]
    card.main.click()
    assert fetch.started.wait(10)
    qtbot.wait(100)                                    # the worker's stage, emitted before fetch began, arrives
    assert card.chip.text() == "Downloading"
    ctrl._on_progress(42_000_000, 108_592_002)
    assert card.progress_text.text() == "42.0 of 108.6 MB"
    assert (card.bar.maximum(), card.bar.value()) == (1000, 386)
    fetch.release.set()
    _finish(qtbot, ctrl)


def test_an_archive_already_held_is_checked_rather_than_downloaded(qtbot, page):
    fetch = _Fetch(hold=True)
    ctrl, *_ = page(fetch=fetch)
    (ctrl.downloads() / ARCHIVES["cho"].filename).parent.mkdir(parents=True, exist_ok=True)
    (ctrl.downloads() / ARCHIVES["cho"].filename).write_bytes(b"held")
    ctrl.page.hide()
    ctrl.page.show()                                   # read again as the page is shown
    card = ctrl.page.cards["cho"]
    assert card.main.text() == "Prepare and analyze"
    card.main.click()
    assert fetch.started.wait(10)
    qtbot.waitUntil(lambda: card.chip.text() == "Checking")
    ctrl._on_progress(50_000_000, 108_592_002)
    assert card.progress_text.text() == "Checking the download…"
    fetch.release.set()
    _finish(qtbot, ctrl)


def test_while_one_sample_works_the_others_wait_and_cancel_stops_it(qtbot, page):
    fetch = _Fetch(hold=True)
    ctrl, _fetch, prepare, handed = page(fetch=fetch)
    cho, synthetic = ctrl.page.cards["cho"], ctrl.page.cards["synthetic"]
    cho.main.click()
    assert fetch.started.wait(10)
    assert not synthetic.main.isEnabled()
    assert synthetic.reason.text() == card_compute.BUSY_ELSEWHERE and synthetic.reason.isVisibleTo(synthetic)
    synthetic.main.click()                                         # pressed anyway: nothing starts
    assert ctrl._worker.sample.id == "cho"
    cho.cancel.click()
    _finish(qtbot, ctrl)
    assert prepare.calls == [] and handed == []
    assert (cho.chip.text(), cho.main.text(), cho.reason.isVisibleTo(cho)) == (
        "Not downloaded", "Download and analyze", False)
    assert synthetic.main.isEnabled()


@pytest.mark.parametrize("error, chip, reason", [
    (_unavailable(socket.gaierror(-2, "Name or service not known")), "Offline",
     "No connection to data.celltrackingchallenge.net."),
    (_unavailable(OSError(errno.ENETUNREACH, "Network is unreachable")), "Offline",
     "No connection to data.celltrackingchallenge.net."),
    (_unavailable(TimeoutError("timed out")), "Failed",
     "data.celltrackingchallenge.net did not answer (URLError: <urlopen error timed out>)."),
    (public_data.PublicDataCorrupt("size 3, expected 108592002"), "Failed", worker_mod.DAMAGED),
    (public_data.PublicDataNoSpace("Not enough free space to download Fluo-N3DH-CHO.zip into /x: 10 bytes free, "
                                   "5,000,001 needed"), "Failed", "Not enough space: needs 6 MB in {downloads}."),
    (public_data.PublicDataLocalError("/x/Fluo-N3DH-CHO.zip.part: read-only"), "Failed",
     "/x/Fluo-N3DH-CHO.zip.part: read-only"),
])
def test_each_way_a_download_fails_is_named_on_the_card(qtbot, page, error, chip, reason):
    ctrl, _fetch, prepare, handed = page(fetch=_Fetch(error=error))
    card = ctrl.page.cards["cho"]
    card.main.click()
    _finish(qtbot, ctrl)
    assert prepare.calls == [] and handed == []
    assert (card.chip.text(), card.reason.text(), card.main.text()) == (
        chip, reason.format(downloads=ctrl.downloads()), "Try again")
    assert card.reason.isVisibleTo(card)


def test_a_preparation_that_refuses_is_a_failure_and_try_again_runs_it_again(qtbot, page, monkeypatch):
    ctrl, fetch, _prepare, handed = page()

    def refuse(*_a, **_k):
        raise demo_data_compute.PrepareError("Fluo-N3DH-CHO.zip does not hold Fluo-N3DH-CHO/01/t000.tif")

    monkeypatch.setattr(demo_data_compute, "prepare_cho", refuse)
    card = ctrl.page.cards["cho"]
    card.main.click()
    _finish(qtbot, ctrl)
    assert (card.chip.text(), card.reason.text()) == (
        "Failed", "Fluo-N3DH-CHO.zip does not hold Fluo-N3DH-CHO/01/t000.tif")
    assert handed == []
    monkeypatch.setattr(demo_data_compute, "prepare_cho", _Prepare())
    card.main.click()
    _finish(qtbot, ctrl)
    assert card.chip.text() == "Ready" and card.reason.text() == "" and len(handed) == 1
    assert fetch.calls == ["cho", "cho"]


def test_delete_asks_inside_the_card_then_removes_the_folder_and_the_download(qtbot, page):
    ctrl, *_ = page()
    card = ctrl.page.cards["cho"]
    card.main.click()
    _finish(qtbot, ctrl)
    folder, archive = ctrl.samples_root() / "cho", ctrl.downloads() / ARCHIVES["cho"].filename
    (folder / "out").mkdir()
    (folder / "out" / "measurements_A01.csv").write_bytes(b"x" * 2_000_000)
    assert archive.is_file()
    card.delete.click()
    assert card.confirm.isVisibleTo(card) and not card.actions.isVisibleTo(card)
    assert card.ask.text() == "Delete this sample and its results (2.0 MB)?"
    card.keep.click()                                                   # Keep: nothing removed
    assert folder.is_dir() and card.actions.isVisibleTo(card) and not card.confirm.isVisibleTo(card)
    card.delete.click()
    card.confirm_delete.click()
    assert not folder.exists() and not archive.exists()
    assert (card.chip.text(), card.main.text()) == ("Not downloaded", "Download and analyze")
    assert not card.delete.isVisibleTo(card)


def test_a_delete_that_fails_says_why_on_the_card(qtbot, page, monkeypatch):
    ctrl, *_ = page()
    card = ctrl.page.cards["cho"]
    card.main.click()
    _finish(qtbot, ctrl)

    def held(*_a, **_k):
        raise public_data.PublicDataLocalError("another process is downloading Fluo-N3DH-CHO.zip")

    monkeypatch.setattr(public_data, "remove", held)
    card.delete.click()
    card.confirm_delete.click()
    assert (card.chip.text(), card.reason.text()) == (
        "Failed", "Could not delete it: another process is downloading Fluo-N3DH-CHO.zip")


def test_after_a_run_the_card_shows_the_check_of_the_folder_analyze_wrote(qtbot, page, monkeypatch):
    opened = []
    ctrl, *_ = page(review=opened.append)
    card = ctrl.page.cards["synthetic"]
    card.main.click()
    _finish(qtbot, ctrl)
    asked = []

    def check(root, out=None):
        asked.append((root, out))
        return CheckReport("failed", "Diagnostic failed: 60 of 64 nuclei found. Missed in A01 (field f0).")

    monkeypatch.setattr(check_compute, "check_result", check)
    ctrl.refresh_checks()
    qtbot.waitUntil(lambda: card.diagnostic.isVisibleTo(card))
    folder = ctrl.samples_root() / "synthetic"
    assert asked == [(folder, folder / "out")]
    assert card.diagnostic.text() == "Diagnostic failed: 60 of 64 nuclei found. Missed in A01 (field f0)."
    assert card.diagnostic.property("textTone") == "failure"
    card.review.click()
    assert opened == [str(folder)]


def test_showing_the_page_checks_again(qtbot, page, monkeypatch):
    ctrl, *_ = page()
    ctrl.page.cards["synthetic"].main.click()
    _finish(qtbot, ctrl)
    monkeypatch.setattr(check_compute, "check_result", lambda root, out=None: CheckReport("passed", "Passed."))
    ctrl.page.hide()
    ctrl.page.show()
    card = ctrl.page.cards["synthetic"]
    qtbot.waitUntil(lambda: card.diagnostic.text() == "Passed.")


def test_a_build_without_a_converter_shows_the_sample_disabled_with_its_reason(qtbot, page):
    ctrl, fetch, *_ = page(converters={"ome": object(), "ome_params": object()})
    card = ctrl.page.cards["cho"]
    assert not card.main.isEnabled()
    assert card.reason.text() == "This build has no Zip Loose Folder, which turns this sample into a dataset."
    card.main.click()
    assert ctrl._worker is None and fetch.calls == []
    assert ctrl.page.cards["tubhiswt"].main.isEnabled()


def test_the_card_says_before_a_run_that_its_settings_need_tracking(qtbot, page):
    problem = ["Local tracking is not set up. Set it up under Track cells."]
    ctrl, *_ = page(presets={"cho": TRACKED}, tracking_problem=lambda: problem[0])
    card = ctrl.page.cards["cho"]
    assert card.note.isVisibleTo(card)
    assert card.note.text() == ("Its suggested settings track cells, which needs Trackastra on this computer. "
                                "Local tracking is not set up. Set it up under Track cells.")
    assert not ctrl.page.cards["synthetic"].note.isVisibleTo(ctrl.page.cards["synthetic"])
    problem[0] = None                                                   # tracking set up since: the note goes
    ctrl.refresh()
    assert not card.note.isVisibleTo(card)


def test_the_terms_and_links_are_on_the_card_with_no_tick(qtbot, page):
    from PySide6.QtWidgets import QCheckBox
    ctrl, *_ = page()
    cho, worm = ctrl.page.cards["cho"], ctrl.page.cards["tubhiswt"]
    assert cho.terms.text() == f"{catalogue.CHO_TERMS}\n{catalogue.CHO_ATTRIBUTION}"
    assert worm.terms.text() == f"{catalogue.TUBHISWT_TERMS}\n{catalogue.TUBHISWT_ATTRIBUTION}"
    for card, links in ((cho, [("Source", catalogue.CTC_3D_PAGE), ("Terms", catalogue.CTC_DATASETS_PAGE),
                               ("Paper", catalogue.CTC_PAPER), ("Earlier paper", catalogue.CTC_EARLIER_PAPER)]),
                        (worm, [("Source", catalogue.OME_FOLDER), ("Terms", catalogue.OME_DOCS_PAGE), ("Licence", catalogue.CC_BY_4),
                                ("Terms source", catalogue.OME_DOCS_SOURCE)])):
        shown = re.findall(r'<a href="([^"]+)"[^>]*>([^<]+)</a>', card.meta.text())
        assert [(label, url) for url, label in shown] == links
    assert not ctrl.page.cards["synthetic"].terms.isVisibleTo(ctrl.page.cards["synthetic"])
    assert ctrl.page.findChildren(QCheckBox) == []


def test_a_cancel_heard_while_the_plate_is_drawn_keeps_nothing(page):
    ctrl, *_ = page()
    dest = ctrl.samples_root() / "synthetic"
    with pytest.raises(demo_data_compute.PrepareCancelled):
        ctrl._make_synthetic(None, dest, log=lambda _line: None, cancelled=lambda: True)
    assert not dest.exists()
    lines = []
    ctrl._make_synthetic(None, dest, log=lines.append, cancelled=lambda: False)
    assert (dest / "demo.json").is_file() and lines == [f"Drew the synthetic plate in {dest}"]


def test_progress_reaches_the_page_once_a_megabyte_and_always_at_the_end(qapp, tmp_path):
    w = worker_mod.SampleWorker(catalogue.entry("cho"), dest=tmp_path / "d", downloads=tmp_path, prepare=None)
    got = []
    w.progress.connect(lambda done, total: got.append((done, total)))
    for done in (0, 65_536, 999_999, 1_000_000, 1_500_000, 2_000_001, 2_000_100, 2_000_100):
        w._on_progress(done, 2_000_100)
    assert got == [(0, 2_000_100), (1_000_000, 2_000_100), (2_000_001, 2_000_100), (2_000_100, 2_000_100),
                   (2_000_100, 2_000_100)]
