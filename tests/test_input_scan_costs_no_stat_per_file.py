"""Picking an input folder must not cost a metadata call per file in it.

The Analyze pane answers three questions the moment a folder is chosen — is
this a packed OME-TIFF, what layout is it, and what filename schema do its
names follow — and each of them reads the directory. Written the obvious way,
``[p for p in folder.iterdir() if p.is_file()]``, each read is also one
``os.stat`` per entry, and the three of them ran twice per click.

On macOS and Linux that is invisible: ``stat()`` is one syscall out of the
kernel's name cache. On Windows CPython implements ``os.stat`` by opening a
handle to the file, so on a network share, a VPN-ed mount or a cloud-sync root
every one of those is a round trip on the wire. A plate of 5,800 loose images
cost about 17,000 of them, and picking the folder sat for twenty minutes at
under one percent CPU — no error, no progress, nothing computing anything.

So the property this file pins is not a duration, which would measure the
machine it runs on. It is that **the cost does not grow with the number of
files**: the same folder holding four times as many images must cost the same
number of metadata calls, because every one of them is answered out of the
directory listing that had to happen anyway (:mod:`util.dir_scan`).

The counter is proved live in each test that uses it — a test that counts
nothing because it patched the wrong function passes just as happily as one
whose code is fast, and that is the failure this file would be reporting.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest


pytest.importorskip("PySide6")

from PySide6.QtWidgets import QFileDialog  # noqa: E402

#: Deliberately **not** the schema a fresh ``AnalyzeTab`` starts on. A plate
#: written in the default layout would let the "computed with the schema the
#: scan inferred" assertion below pass against a ``_browse_input`` that never
#: applies the scan's answer at all, because the inferred schema and the
#: untouched default are the same string. ``test_the_fixture_is_not_the_forms_
#: default`` is what keeps that true if the default ever changes.
SCHEMA = "channel:well:fov"
SEP = "-"
WELLS = [f"{row}{col:02d}" for row in "ABCDEFGH" for col in range(1, 13)]


def _plate(root: Path, count: int) -> Path:
    """A dataset folder holding *count* loose images, in ``<root>/in``."""
    in_dir = root / "in"
    in_dir.mkdir(parents=True)
    written = 0
    for well in WELLS:
        for fov in range(1, 9):
            for channel in ("DAPI", "GFP"):
                if written >= count:
                    return root
                (in_dir / f"{channel}{SEP}{well}{SEP}f{fov}.tif").write_bytes(b"II*\0")
                written += 1
    raise AssertionError(f"the name generator cannot reach {count} files")


def test_the_fixture_is_not_the_forms_default(qapp):
    """Everything below is only a measurement if the scan changes something.

    Both the schema and the separator: a plate written in the layout the form
    already shows makes "the readout was computed with the inferred schema"
    true of a tab that inferred nothing, and makes the schema assertions in the
    other tests vacuous. Asserted rather than assumed because the form's
    default is somebody else's to change.
    """
    from analyze.tab import AnalyzeTab

    fresh = AnalyzeTab()
    assert fresh._schema_picker.schema() != SCHEMA
    assert fresh._schema_picker.separator() != SEP
    assert fresh._nuclear_token_edit.text() != "DAPI"


class _StatCounter:
    """Counts every ``os.stat`` made while it is installed.

    Installed over ``os.stat`` itself rather than over ``pathlib``: that is the
    call whose cost this is about, and it is the one both ``Path.is_file`` and
    ``DirEntry.is_file`` reach when they need it. ``os.scandir`` is deliberately
    *not* counted — one enumeration of a directory is the irreducible cost of
    reading it, and it is what the fix spends instead.
    """

    def __init__(self, monkeypatch) -> None:
        self._real = os.stat
        self.count = 0
        monkeypatch.setattr(os, "stat", self._counting)

    def _counting(self, *args, **kwargs):
        self.count += 1
        return self._real(*args, **kwargs)

    def prove_live(self, files: list[Path]) -> None:
        """Fail unless stat-ing *files* one by one is actually seen.

        Without this the whole file fails open: if the patch stopped reaching
        the code under test, every assertion below would be comparing zero
        against zero and would pass with nothing measured.
        """
        before = self.count
        for path in files:
            path.is_file()
        seen = self.count - before
        assert seen >= len(files), (
            f"the stat counter is not measuring anything: {len(files)} explicit "
            f"is_file() calls registered {seen} os.stat calls"
        )
        self.count = before


def _browse(tab, folder: Path, monkeypatch) -> None:
    """Drive the real Browse… handler, with only the file dialog stubbed."""
    monkeypatch.setattr(
        QFileDialog, "getExistingDirectory",
        staticmethod(lambda *a, **k: str(folder)),
    )
    tab._browse_input()


def test_picking_a_folder_does_not_stat_every_file_in_it(qapp, tmp_path, monkeypatch):
    """The same folder with four times the images costs the same metadata calls.

    Two sizes rather than one absolute number: the constant is whatever the
    layout decision genuinely needs (is the selected path a directory, is there
    an ``in/`` beside it) and pinning it exactly would be pinning an
    implementation. The *slope* is the defect — one stat per file — and it is
    what a per-file listing cannot hide.
    """
    from analyze.tab import AnalyzeTab

    small = _plate(tmp_path / "small", 120)
    large = _plate(tmp_path / "large", 480)

    counter = _StatCounter(monkeypatch)
    counter.prove_live(sorted((small / "in").iterdir()))

    tab_small = AnalyzeTab()
    counter.count = 0
    _browse(tab_small, small, monkeypatch)
    small_stats = counter.count

    tab_large = AnalyzeTab()
    counter.count = 0
    _browse(tab_large, large, monkeypatch)
    large_stats = counter.count

    assert large_stats - small_stats <= 4, (
        f"picking a folder costs one metadata call per file: 120 images took "
        f"{small_stats} os.stat calls, 480 took {large_stats}"
    )
    # And the work it was doing is still done — a readout that got cheap by
    # not looking at the folder would satisfy the assertion above.
    assert "480" in tab_large._layout_lbl.text()
    assert tab_large._schema_picker.schema() == SCHEMA
    assert tab_large._schema_picker.separator() == SEP
    assert tab_large._nuclear_token_edit.text() == "DAPI"


def test_the_readout_is_computed_once_per_pick(qapp, tmp_path, monkeypatch):
    """One layout plan per click.

    The old flow computed it twice: ``textChanged`` fired as soon as the path
    was set, and the folder scan then walked it again once it had applied the
    inferred schema. The count is what says so.
    """
    # The readout lives in AnalyzeInputMixin, beside the folder scan.
    import analyze.domain.input as tab_mod
    from analyze.tab import AnalyzeTab

    folder = _plate(tmp_path / "ds", 24)
    calls: list[Path] = []
    real = tab_mod.plan_input_layout

    def spy(raw, **kwargs):
        calls.append(Path(raw))
        return real(raw, **kwargs)

    monkeypatch.setattr(tab_mod, "plan_input_layout", spy)

    tab = AnalyzeTab()
    _browse(tab, folder, monkeypatch)

    assert calls == [folder], (
        f"the layout plan should be computed exactly once per pick; got {calls}"
    )


def test_a_folder_the_scan_cannot_read_still_updates_the_readout(
        qapp, tmp_path, monkeypatch):
    """The held refresh is released even when the scan bails out early.

    ``_autofill_from_input_scan`` returns without applying anything when the
    filenames do not parse, so the one recomputation at the end of
    ``_browse_input`` is the only one there is. Losing it would leave the
    readout describing the folder picked before this one — which is worse than
    the cost it was introduced to save.
    """
    from analyze.tab import AnalyzeTab

    first = _plate(tmp_path / "first", 24)
    unparseable = tmp_path / "second" / "in"
    unparseable.mkdir(parents=True)
    for i in range(7):
        (unparseable / f"{i}.tif").write_bytes(b"II*\0")

    tab = AnalyzeTab()
    _browse(tab, first, monkeypatch)
    assert "24" in tab._layout_lbl.text()

    _browse(tab, tmp_path / "second", monkeypatch)
    assert "7" in tab._layout_lbl.text(), (
        "the readout still describes the previously picked folder: "
        f"{tab._layout_lbl.text()!r}"
    )
    # Loose images are refused, so there is no output folder to name.
    assert tab._output_lbl.text() == ""


def test_a_scan_that_raises_still_leaves_the_readout_describing_this_folder(
        qapp, tmp_path, monkeypatch):
    """The held refresh is released on the *raise* path too, not only the return.

    ``_autofill_from_input_scan`` guards ``infer_from_dir`` and nothing else:
    ``_apply_pipeline_info`` drives a dozen widgets unwrapped. If one of them
    throws, the readout must still be recomputed — otherwise the path field
    shows the folder just picked while every label beside it describes the one
    before, which is worse than the wasted walk the hold exists to save.

    Its sibling above cannot see this: a folder whose names do not parse makes
    ``_autofill_from_input_scan`` *return* early, so a version that cleared the
    flag and refreshed on the line after the call — no ``try``/``finally`` at
    all — passes that one. This is the case that separates them.
    """
    from analyze.tab import AnalyzeTab

    first = _plate(tmp_path / "first", 24)
    second = _plate(tmp_path / "second", 8)

    tab = AnalyzeTab()
    _browse(tab, first, monkeypatch)
    assert "24" in tab._layout_lbl.text()

    def explode(_info):
        raise RuntimeError("a widget setter threw")

    monkeypatch.setattr(tab, "_apply_pipeline_info", explode)
    with pytest.raises(RuntimeError):
        _browse(tab, second, monkeypatch)

    assert tab._suspend_output_refresh is False
    assert "8" in tab._layout_lbl.text(), (
        "the readout still describes the previously picked folder: "
        f"{tab._layout_lbl.text()!r}")


# ── per-plane files: the readout and the Run adapter (tracker row S3) ───────────────────────────────

PLANE_SCHEMA = "experiment:well:fov:channel:ignore"
PLANE_SENTENCE = ("Well C01 holds one file per Z-plane (11 files for DAPI, field F001). "
                  "The pipeline reads one multi-page image per channel and field. "
                  "Stack them with Datasets → Zip loose folder, then run on its output.")


def _plane_plate(root: Path) -> Path:
    import zipfile

    (root / "in").mkdir(parents=True)
    with zipfile.ZipFile(root / "in" / "C01.zip", "w") as zf:
        for c in ("GFP", "DAPI"):
            for i in range(11):
                zf.writestr(f"exp_C01_F001_{c}_z{i:02d}.tif", b"II*\0")
    return root


def _plane_tab(tmp_path, monkeypatch, *, detect: bool):
    from analyze.tab import AnalyzeTab

    plate = _plane_plate(tmp_path / "ds")
    tab = AnalyzeTab()
    tab._schema_picker.setSchema(PLANE_SCHEMA)
    tab._form_state.auto_detect = detect
    tab._form_state.filename_schema = PLANE_SCHEMA
    _browse(tab, plate, monkeypatch)
    return tab, plate


def test_the_readout_shows_the_per_plane_refusal_as_an_error(qapp, tmp_path, monkeypatch):
    tab, _plate_dir = _plane_tab(tmp_path, monkeypatch, detect=False)
    assert tab._layout_lbl.text() == PLANE_SENTENCE
    assert tab._layout_plan.action == "planes_as_files" and not tab._layout_plan.runnable


def test_run_refuses_a_per_plane_plate_with_detection_off_and_on(qapp, tmp_path, monkeypatch):
    """Under detection the opts hold the schema it found, so the adapter judges by opts, not by the form's box."""
    import queue

    for detect in (False, True):
        tab, plate = _plane_tab(tmp_path / str(detect), monkeypatch, detect=detect)
        q: queue.Queue = queue.Queue()
        got = tab._resolve_run_dirs_for_runner(
            {"raw": plate, "filename_schema": PLANE_SCHEMA, "filename_sep": "_"}, q)
        assert got is None, detect
        events = []
        while not q.empty():
            events.append(q.get())
        assert ("error", f"Input error: {PLANE_SENTENCE}\n\nFolder selected: {plate}\n") in events, (detect, events)


def test_the_readout_follows_a_schema_edit(qapp, tmp_path, monkeypatch):
    """A schema edit re-plans the readout after a pause; a pick plans it once and the pause adds nothing."""
    import analyze.domain.input as tab_mod

    tab, _plate_dir = _plane_tab(tmp_path, monkeypatch, detect=False)
    assert tab._layout_lbl.text() == PLANE_SENTENCE
    calls: list[Path] = []
    real = tab_mod.plan_input_layout
    monkeypatch.setattr(tab_mod, "plan_input_layout", lambda raw, **k: (calls.append(raw), real(raw, **k))[1])
    from PySide6.QtTest import QTest

    from analyze.domain.input import _Z_PROBE_SETTLE_MS

    runnable = "Found the in/ subfolder — using it as input"
    QTest.qWait(_Z_PROBE_SETTLE_MS + 200)
    assert calls == [], "nothing moved, so nothing is planned again"
    assert tab._layout_lbl.text() == PLANE_SENTENCE
    # An edit that reads the Z-plane slot as the channel: no collision, so the plate is runnable.
    tab._schema_picker.setSchema("experiment:well:fov:ignore:channel")
    assert tab._form_state.filename_schema == "experiment:well:fov:ignore:channel"
    assert calls == [], "the re-plan waits for a pause"
    QTest.qWait(_Z_PROBE_SETTLE_MS + 200)
    assert len(calls) == 1
    assert tab._layout_plan.action == "grouped" and tab._layout_plan.message == runnable
    assert tab._layout_lbl.text().startswith(runnable)
    QTest.qWait(_Z_PROBE_SETTLE_MS + 200)
    assert len(calls) == 1, "a settled schema is not planned again"
