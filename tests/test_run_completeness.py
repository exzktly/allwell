"""A run that loses FOV-groups must not look like a run that didn't.

The failure this closes: a well whose FOV-groups partly failed still writes its
per-well CSV and ``<well>_out.zip`` from the groups that survived. On disk that
output is shaped exactly like a clean well's, and nothing recorded how many
FOV-groups the well's *input* held — so no consumer, least of all the viewer,
could tell a six-field well from the same well with three fields lost to write
errors. Every per-field statistic then quietly described whatever fields made it
through, and the first visible symptom was an error bar that wasn't there.

Three defences, one per layer:

* the scratch volume is checked *before* the run, because it is usually not the
  volume holding the dataset — a dataset disk with terabytes free says nothing
  about the disk the run actually stages its working set on;
* a well stops attempting FOV-groups once the storage has failed repeatedly,
  instead of discovering it once per group for thousands of groups;
* every well records how much of its input its output covers, the run folds that
  into ``pipeline_info.json``, and the viewer says so at load.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from pipeline.capacity import estimate_group_scratch_bytes, preflight_scratch_space
from pipeline.run_report import (
    clear_run_report,
    collect_run_report,
    summarize,
    write_well_report,
)
from services import remote_staging
from services import remote_scratch


# ── The completeness record ─────────────────────────────────────────────────


def test_a_partial_well_is_recorded_as_partial(tmp_path):
    write_well_report(tmp_path, "C02", groups_total=138, groups_covered=46,
                      failed=["a.tif", "b.tif"])
    write_well_report(tmp_path, "E06", groups_total=138, groups_covered=138)

    report = collect_run_report(tmp_path)
    assert report["incomplete_wells"] == ["C02"]
    assert report["groups_total"] == 276
    assert report["groups_covered"] == 184
    assert report["wells"]["C02"]["failed"] == ["a.tif", "b.tif"]


def test_a_complete_run_says_nothing(tmp_path):
    write_well_report(tmp_path, "E06", groups_total=6, groups_covered=6)
    report = collect_run_report(tmp_path)
    assert report["incomplete_wells"] == []
    assert summarize(report) == ""


def test_the_summary_names_the_wells_and_counts_the_gap(tmp_path):
    write_well_report(tmp_path, "C02", groups_total=138, groups_covered=46)
    write_well_report(tmp_path, "D08", groups_total=138, groups_covered=92)
    msg = summarize(collect_run_report(tmp_path))
    assert "2 well(s)" in msg
    assert "138" not in msg or "138 group(s) missing" in msg
    assert "C02" in msg and "D08" in msg
    assert "--incremental" in msg, "the recovery route belongs in the message"


def test_reports_survive_being_written_by_separate_processes(tmp_path):
    """One file per well, never appended to — so a worker pool cannot interleave
    two wells' records into a corrupt file."""
    for i in range(12):
        write_well_report(tmp_path, f"A{i:02d}", groups_total=6,
                          groups_covered=6 if i % 2 else 3)
    report = collect_run_report(tmp_path)
    assert len(report["wells"]) == 12
    assert len(report["incomplete_wells"]) == 6


def test_collect_is_empty_before_any_run_and_clear_removes_it(tmp_path):
    assert collect_run_report(tmp_path)["wells"] == {}
    write_well_report(tmp_path, "C02", groups_total=6, groups_covered=6)
    clear_run_report(tmp_path)
    assert collect_run_report(tmp_path)["wells"] == {}


def test_recording_never_fails_the_run(tmp_path):
    """Bookkeeping that cannot be written must not cost the data it describes."""
    blocked = tmp_path / "nope"
    blocked.write_text("i am a file, not a directory")
    assert write_well_report(blocked, "C02", groups_total=6, groups_covered=1) is None


# ── The scratch preflight ───────────────────────────────────────────────────


def test_group_estimate_counts_inputs_and_intermediates():
    # 5 MB per image, 2 channels: both inputs staged, plus the float32
    # intermediates that are the bulk of it.
    est = estimate_group_scratch_bytes(5_000_000, 2)
    assert est > 5_000_000 * 2, "intermediates dominate and must be counted"


def test_preflight_refuses_a_volume_too_small_for_one_well(tmp_path, monkeypatch):
    import pipeline.capacity as cap

    monkeypatch.setattr(cap, "free_bytes", lambda p: 100 * (1 << 20))   # 100 MiB
    ok, msg = cap.preflight_scratch_space(
        tmp_path, sample_image_bytes=5_000_000, n_channels=2,
        groups_per_well=138, concurrent_wells=4,
    )
    assert ok is False
    assert "one well" in msg
    assert "ALLWELL_SCRATCH_DIR" in msg, "the message must say how to move scratch"


def test_preflight_warns_but_proceeds_when_merely_tight(tmp_path, monkeypatch):
    """The estimate is rough, so a tight volume warns — refusing to start on a
    heuristic would be worse than the risk it guards against."""
    import pipeline.capacity as cap

    per_group = estimate_group_scratch_bytes(1_000_000, 2)
    monkeypatch.setattr(cap, "free_bytes", lambda p: per_group * 12)
    ok, msg = cap.preflight_scratch_space(
        tmp_path, sample_image_bytes=1_000_000, n_channels=2,
        groups_per_well=10, concurrent_wells=4,
    )
    assert ok is True and msg, "tight means warn, not stop"


def test_preflight_is_silent_when_there_is_room(tmp_path, monkeypatch):
    import pipeline.capacity as cap

    monkeypatch.setattr(cap, "free_bytes", lambda p: 500 * (1 << 30))
    ok, msg = cap.preflight_scratch_space(
        tmp_path, sample_image_bytes=5_000_000, n_channels=2,
        groups_per_well=138, concurrent_wells=4,
    )
    assert ok is True and msg == ""


def test_preflight_says_nothing_when_free_space_is_unknowable(tmp_path, monkeypatch):
    import pipeline.capacity as cap

    monkeypatch.setattr(cap, "free_bytes", lambda p: None)
    assert preflight_scratch_space(
        tmp_path, sample_image_bytes=5_000_000, n_channels=2,
        groups_per_well=138, concurrent_wells=4,
    ) == (True, "")


# ── Stopping a well once the storage is gone ────────────────────────────────


def test_a_well_stops_attempting_groups_after_repeated_io_failures(monkeypatch):
    """Without this a full volume is rediscovered once per FOV-group: every
    remaining group fails identically, each writing a traceback, while the run
    spends hours producing complete-looking output for a gutted well."""
    import process_microscopy as pm

    attempted: list[str] = []

    def _boom(nuclear_path, fluor_paths, **kwargs):
        attempted.append(Path(nuclear_path).name)
        raise OSError("No space left on device")

    monkeypatch.setattr(pm, "process_image_group", _boom)
    groups = [(Path(f"exp_RFP_C02_f{i}_t0.tif"), []) for i in range(20)]
    records, failed, reason, skipped = pm._process_groups_in_worker(
        groups, {"output_dir": Path("/nonexistent")}, "C02", errors_dir=None,
    )
    assert records == []
    assert len(attempted) == pm._MAX_CONSECUTIVE_IO_FAILURES, (
        f"stopped after {len(attempted)} attempts; expected to give up at "
        f"{pm._MAX_CONSECUTIVE_IO_FAILURES}"
    )

    # This assertion used to read `len(failed) == 20` — "every group is
    # reported missing, attempted or not" — which was the defect rather than
    # the contract. Only the attempted groups have a traceback in `errors/`;
    # the rest were never tried, and naming them as failures sent a user
    # following the §7 diagnosis flow looking for twenty tracebacks when three
    # had been written.
    assert len(failed) == pm._MAX_CONSECUTIVE_IO_FAILURES, (
        f"{len(failed)} group(s) reported as failed but only "
        f"{len(attempted)} were attempted, so the rest have no traceback")
    assert len(skipped) == 20 - pm._MAX_CONSECUTIVE_IO_FAILURES
    assert set(failed).isdisjoint(skipped), "a group is both failed and skipped"
    assert len(failed) + len(skipped) == 20, (
        "the two buckets must still account for every group — splitting them "
        "must not make one disappear")
    assert "consecutive I/O failures" in reason, reason


def test_a_lone_failure_does_not_stop_the_well(monkeypatch):
    """One bad frame is not a failing disk — the rest of the well must run."""
    import process_microscopy as pm

    seen: list[str] = []

    def _one_bad(nuclear_path, fluor_paths, **kwargs):
        seen.append(Path(nuclear_path).name)
        if "f3" in Path(nuclear_path).name:
            raise OSError("transient")
        # (records, quality) — the group reports its own field quality.
        return [{"nucleus_id": 1}], {"fov": Path(nuclear_path).stem}

    monkeypatch.setattr(pm, "process_image_group", _one_bad)
    groups = [(Path(f"exp_RFP_C02_f{i}_t0.tif"), []) for i in range(8)]
    records, failed, _reason, _skipped = pm._process_groups_in_worker(
        groups, {"output_dir": Path("/nonexistent")}, "C02", errors_dir=None,
    )
    assert len(seen) == 8, "every group is still attempted"
    assert len(failed) == 1 and len(records) == 7


def test_non_io_failures_do_not_trip_the_storage_abort(monkeypatch):
    """A segmentation bug that throws on every frame is not a storage problem;
    aborting the well would hide how widespread it is."""
    import process_microscopy as pm

    attempted: list[str] = []

    def _value_error(nuclear_path, fluor_paths, **kwargs):
        attempted.append(Path(nuclear_path).name)
        raise ValueError("bad model output")

    monkeypatch.setattr(pm, "process_image_group", _value_error)
    groups = [(Path(f"exp_RFP_C02_f{i}_t0.tif"), []) for i in range(6)]
    _records, failed, _reason, _skipped = pm._process_groups_in_worker(
        groups, {"output_dir": Path("/nonexistent")}, "C02", errors_dir=None,
    )
    assert len(attempted) == 6 and len(failed) == 6


# ── A remote run says what it is doing while it stages ──────────────────────


def _make_well_zip(path, well, fovs, tps, channels=("RFP", "GFP")):
    import zipfile

    with zipfile.ZipFile(path, "w") as z:
        for fov in fovs:
            for tp in tps:
                for chan in channels:
                    z.writestr(f"Exp_{chan}_{well}_{fov}_{tp}.tif", b"x" * 4096)


def test_staging_writes_only_the_members_that_will_be_uploaded(tmp_path, monkeypatch):
    """The point of the plan-then-materialise split.

    An incremental remote run uploads only the FOV-groups that are new. The
    previous shape copied every archive into scratch *in full* and only then
    rewrote it down to those members — so a run sending a few hundred megabytes
    still dragged the whole plate across the network first. That is precisely
    backwards when the dataset lives on a NAS, which is the normal case.
    """
    import csv

    import services.remote_runner as rr

    src = tmp_path / "in"
    src.mkdir()
    prior = tmp_path / "out"
    prior.mkdir()
    for well in ("C02", "C03"):
        _make_well_zip(src / f"{well}.zip", well,
                       fovs=("f0", "f1", "f2"), tps=("t0", "t1"))
        # C02 already has f0 and f1 done locally; C03 has nothing done.
        if well == "C02":
            with (prior / f"measurements_{well}.csv").open("w", newline="") as fh:
                w = csv.DictWriter(fh, fieldnames=["well", "fov", "timepoint"])
                w.writeheader()
                for fov in ("f0", "f1"):
                    for tp in ("t0", "t1"):
                        w.writerow({"well": well, "fov": fov, "timepoint": tp})

    monkeypatch.setattr(remote_staging, "sweep_stale_scratch", lambda **kw: 0)

    lines: list[str] = []
    out = rr.stage_local_zips(
        src, filename_schema="experiment:channel:well:fov:timepoint",
        filename_sep="_", log_fn=lines.append,
        incremental=True, prior_output_dir=prior,
    )

    import zipfile
    staged = {p.stem: p for p in out.well_zips}
    assert set(staged) == {"C02", "C03"}
    with zipfile.ZipFile(staged["C02"]) as z:
        c02 = z.namelist()
    with zipfile.ZipFile(staged["C03"]) as z:
        c03 = z.namelist()

    # C02: only its two NEW FOV-groups (f2 × 2 timepoints × 2 channels).
    assert len(c02) == 4, c02
    assert all("_f2_" in m for m in c02), c02
    assert staged["C02"].stat().st_size < (src / "C02.zip").stat().st_size
    # C03: nothing done, so the whole archive is taken — and because nothing
    # about it changes, it is never copied: the upload list names the source.
    assert len(c03) == 12
    assert staged["C03"] == src / "C03.zip"

    # Read the staging directory off the archive that was actually written,
    # rather than monkeypatching the helper that creates it: the seam moved once
    # already (staging lives beside the input volume now, not on the home
    # scratch), and a patched seam goes quietly wrong the next time it moves.
    staging = staged["C02"].parent
    assert sorted(p.name for p in staging.iterdir()) == ["C02.zip"]
    # Beside the input, and nowhere near the home volume — a remote run has no
    # reason to touch it.
    assert src in staging.parents, staging
    assert remote_scratch._scratch_dir() not in staging.parents, staging

    text = "".join(lines)
    assert "scanning input" in text, "the first slow step must announce itself"
    assert "planning 2 well archive(s)" in text
    # One rewrite (C02), one pass-through (C03).
    assert "staged (1/2)" in text and "staged (2/2)" not in text
    assert "1 archive(s) need no rewrite" in text, text
    assert "4/12 member(s)" in text, f"per-well kept/total tick missing: {text}"


def test_a_fully_processed_well_is_never_staged_at_all(tmp_path, monkeypatch):
    """Nothing to upload means nothing to copy — not a full copy then a delete."""
    import csv

    import services.remote_runner as rr

    src = tmp_path / "in"
    src.mkdir()
    prior = tmp_path / "out"
    prior.mkdir()
    _make_well_zip(src / "C02.zip", "C02", fovs=("f0",), tps=("t0",))
    with (prior / "measurements_C02.csv").open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["well", "fov", "timepoint"])
        w.writeheader()
        w.writerow({"well": "C02", "fov": "f0", "timepoint": "t0"})

    staging = tmp_path / "stage"
    staging.mkdir()
    monkeypatch.setattr(remote_staging, "_new_scratch_dir", lambda prefix: staging)
    monkeypatch.setattr(remote_staging, "sweep_stale_scratch", lambda **kw: 0)

    lines: list[str] = []
    out = rr.stage_local_zips(
        src, filename_schema="experiment:channel:well:fov:timepoint",
        filename_sep="_", log_fn=lines.append,
        incremental=True, prior_output_dir=prior,
    )
    assert out.well_zips == ()
    assert out.up_to_date_wells == ("C02",)
    assert list(staging.iterdir()) == [], "an up-to-date well must not be copied"
    assert "up to date" in "".join(lines)


def test_a_typo_d_channel_filter_names_every_offending_well(tmp_path, monkeypatch):
    """A filter matching nothing is nearly always a mistyped channel; finding
    that out one well at a time is useless, so every offender is named at once
    — and no bytes move before the check."""
    import services.remote_runner as rr

    src = tmp_path / "in"
    src.mkdir()
    for well in ("C02", "C03"):
        _make_well_zip(src / f"{well}.zip", well, fovs=("f0",), tps=("t0",))

    staging = tmp_path / "stage"
    staging.mkdir()
    monkeypatch.setattr(remote_staging, "_new_scratch_dir", lambda prefix: staging)
    monkeypatch.setattr(remote_staging, "sweep_stale_scratch", lambda **kw: 0)

    with pytest.raises(RuntimeError) as exc:
        rr.stage_local_zips(
            src, filename_schema="experiment:channel:well:fov:timepoint",
            filename_sep="_", fluor_tokens=["GP"], nuclear_token="RFPX",
            log_fn=lambda m: None,
        )
    assert "C02" in str(exc.value) and "C03" in str(exc.value)


# ── The viewer says so at load ──────────────────────────────────────────────


def test_the_viewer_reports_incomplete_wells(monkeypatch):
    pytest.importorskip("PySide6")
    from types import SimpleNamespace

    from review.core import load_controller as lc

    said: list[str] = []
    ctx = SimpleNamespace(
        state=SimpleNamespace(dataset=SimpleNamespace(
            well_paths={"C02": Path("c02.csv"), "E06": Path("e06.csv")},
            pipeline_info={"run_report": {
                "incomplete_wells": ["C02"],
                "wells": {
                    "C02": {"groups_total": 138, "groups_covered": 46},
                    "E06": {"groups_total": 138, "groups_covered": 138},
                },
            }},
        )),
        notify=SimpleNamespace(set_status=lambda m: said.append(m),
                               toast=lambda m, **k: said.append(m)),
    )
    lc._report_incomplete_wells(ctx)
    assert said and "C02" in said[0]
    assert "92" in said[0], "the number of missing groups belongs in the message"


def test_the_viewer_is_silent_for_a_complete_dataset():
    pytest.importorskip("PySide6")
    from types import SimpleNamespace

    from review.core import load_controller as lc

    said: list[str] = []
    ctx = SimpleNamespace(
        state=SimpleNamespace(dataset=SimpleNamespace(
            well_paths={"E06": Path("e06.csv")},
            pipeline_info={"run_report": {"incomplete_wells": [], "wells": {}}},
        )),
        notify=SimpleNamespace(set_status=lambda m: said.append(m),
                               toast=lambda m, **k: said.append(m)),
    )
    lc._report_incomplete_wells(ctx)
    assert said == []


def test_a_dataset_from_before_the_record_existed_is_silent():
    """No ``run_report`` block at all — an older run — must not warn."""
    pytest.importorskip("PySide6")
    from types import SimpleNamespace

    from review.core import load_controller as lc

    said: list[str] = []
    ctx = SimpleNamespace(
        state=SimpleNamespace(dataset=SimpleNamespace(
            well_paths={"E06": Path("e06.csv")}, pipeline_info={},
        )),
        notify=SimpleNamespace(set_status=lambda m: said.append(m),
                               toast=lambda m, **k: said.append(m)),
    )
    lc._report_incomplete_wells(ctx)
    assert said == []


def test_the_record_merges_into_pipeline_info_without_losing_it(tmp_path):
    """The sidecar is written before any image work so metadata survives a
    crash; folding the completeness record in must not rewrite it from scratch."""
    import process_microscopy as pm
    from pipeline.io import _safe_atomic_text_write
    from pipeline.run_report import merge_into_pipeline_info

    info = tmp_path / pm.PIPELINE_INFO_FILENAME
    info.write_text(json.dumps({"schema": "a:b:c", "fluor_tokens": ["GFP"]}))
    merge_into_pipeline_info(
        info, {"run_report": {"incomplete_wells": ["C02"]}},
        atomic_writer=_safe_atomic_text_write)
    out = json.loads(info.read_text())
    assert out["schema"] == "a:b:c" and out["fluor_tokens"] == ["GFP"]
    assert out["run_report"]["incomplete_wells"] == ["C02"]


def _announcements(tmp_path, wells: dict) -> list[str]:
    """What Review's load announces for a written sidecar: the real loader's dict, then the real announcement."""
    pytest.importorskip("PySide6")
    from types import SimpleNamespace

    from pipeline.run_report import block_of
    from review.core import load_controller as lc
    from review.domain.viewer_state import read_pipeline_info

    (tmp_path / "pipeline_info.json").write_text(json.dumps({
        "schema": "{well}_{channel}", "separator": "_", "tp_index": 1, "run_report": block_of(wells)}))
    said: list[str] = []
    ctx = SimpleNamespace(
        state=SimpleNamespace(dataset=SimpleNamespace(
            well_paths={w: Path(f"{w}.csv") for w in wells},
            pipeline_info=read_pipeline_info(tmp_path)[3])),
        notify=SimpleNamespace(set_status=lambda m: said.append("status: " + m),
                               toast=lambda m, **k: said.append(m)))
    lc._report_incomplete_wells(ctx)
    return said


def test_unaddressed_nanowell_timepoints_are_not_announced_as_failed_groups(tmp_path):
    """A sealed nanowell well (reached 5 of 5 timepoints, 3 with an ``ok`` verdict) says so in its own line."""
    said = _announcements(tmp_path, {
        "C02": {"groups_total": 5, "groups_covered": 3, "groups_reached": 5},
    })
    assert "2 timepoint(s) not addressed — see QC Triage" in said
    assert not any("incomplete" in m or "FOV-group" in m for m in said), said


def test_failed_groups_keep_their_warning_and_both_are_said_when_both_apply(tmp_path):
    failed = "1 well(s) are incomplete (D03) — 3 FOV-group(s) missing from their results"
    addressed = "2 timepoint(s) not addressed — see QC Triage"
    said = _announcements(tmp_path, {
        "C02": {"groups_total": 5, "groups_covered": 3, "groups_reached": 5},
        "D03": {"groups_total": 4, "groups_covered": 1},
    })
    toasts = [m for m in said if not m.startswith("status: ")]
    assert len(toasts) == 1, f"toasts are not stacked, so both lines go in one: {toasts}"
    assert failed in toasts[0] and addressed in toasts[0]
    only_failed = _announcements(tmp_path, {"D03": {"groups_total": 4, "groups_covered": 1}})
    assert failed in only_failed
    assert not any("not addressed" in m for m in only_failed)


def test_a_nanowell_well_is_split_into_groups_not_reached_and_timepoints_not_addressed(tmp_path):
    """total 5, reached 3, covered 2: two groups never reached, one reached and not addressed."""
    said = _announcements(tmp_path, {"C02": {"groups_total": 5, "groups_covered": 2, "groups_reached": 3}})
    toast = next(m for m in said if not m.startswith("status: "))
    assert "1 well(s) are incomplete (C02) — 2 FOV-group(s) missing from their results" in toast
    assert "1 timepoint(s) not addressed — see QC Triage" in toast


def test_a_well_with_nothing_missing_is_not_listed_as_incomplete(tmp_path):
    said = _announcements(tmp_path, {"C02": {"groups_total": 5, "groups_covered": 3, "groups_reached": 5}})
    assert not any("incomplete" in m for m in said), said
