"""The remote client's settings key is the key the host records, for a classical run whose pixel size is in the acquisition record
(tracker row P21, round 3).

The pipeline adds the classical segmenter's seeding, read from the input folder's acquisition record, to its settings key
(``pipeline.zstack_volume.derive_run_settings``). The client never runs the pipeline: it derives the key from argv
(``pipeline.cli_args.run_options_from_argv``), and until it applied the same derivation from the local input folder it called a
finished well's settings different from the run's own, whenever the record carried a pixel size. Each test runs the real
pipeline once to leave real recorded output (a classical run on a plate whose record states 0.202 um), then asks the client's
functions about the identical argv.
"""
from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from tests._pipeline_plate import SCHEMA
from tests.test_classical_seeding_follows_pixel_size import PIXEL, _RUN, _plate
from tests._pipeline_plate import run_main
from tests.test_zstack_volume import _record
from util.acquisition_record import write_record

pytest.importorskip("PySide6")

_SENTENCE = "What differs: the pixel size (the classical segmenter's seed spacing follows it)."


def _client_flags(plate: Path, *extra: str) -> list[str]:
    """The local argv's flags a remote run is given: the flags ``run_main`` runs the pipeline with, so that the key the host
    records and the key the client derives are over the same run."""
    return ["--input_dir", str(plate / "in"), "--output_dir", str(plate / "out"), "--scratch_dir", str(plate / "scratch"),
            "--nuclear_token", "DAPI", "--fluor_tokens", "GFP", "--filename_schema", ":".join(SCHEMA), "--workers", "1",
            "--background", "none", "--flatfield", "none", "--no_auto_threshold", "--no_run_check", *_RUN, *extra]


def _measured(tmp_path, monkeypatch, record) -> Path:
    plate = _plate(tmp_path, record)
    assert run_main(monkeypatch, plate, extra=_RUN, stand_in_overlay=False) == 0
    return plate


def _refusal(plate: Path, *, recovered: bool = False, incremental: bool = True) -> str | None:
    from services.remote_run_state import refuse_remote_mixed_incremental

    flags = _client_flags(plate, *(("--incremental",) if incremental else ()))
    try:
        refuse_remote_mixed_incremental(flags, plate / "in", plate / "out", recovered=recovered)
    except ValueError as exc:
        return " ".join(str(exc).split())
    return None


def test_an_incremental_remote_run_over_wells_measured_with_the_record_is_not_refused(tmp_path, monkeypatch):
    plate = _measured(tmp_path, monkeypatch, _record(step=1.0, pixel=PIXEL, planes=1))
    assert _refusal(plate) is None


def test_the_recovery_of_a_stopped_remote_run_is_not_refused_when_nothing_differs(tmp_path, monkeypatch):
    plate = _measured(tmp_path, monkeypatch, _record(step=1.0, pixel=PIXEL, planes=1))
    assert _refusal(plate, recovered=True, incremental=False) is None


def test_a_well_finished_under_the_record_is_finished_for_the_client(tmp_path, monkeypatch):
    from services.remote_finished_wells import finished_here

    plate = _measured(tmp_path, monkeypatch, _record(step=1.0, pixel=PIXEL, planes=1))
    assert finished_here(plate / "out", _client_flags(plate), ["C01"], require_archive=False) == ["C01"]


def test_the_checkpoint_stamp_the_client_derives_is_the_one_the_host_staged_under(tmp_path, monkeypatch):
    from pipeline.settings_record import recorded_well_settings
    from services.remote_batch_resume import _settings_stamps
    from util.settings_digest import primary_settings_key

    plate = _measured(tmp_path, monkeypatch, _record(step=1.0, pixel=PIXEL, planes=1))
    recorded = primary_settings_key(recorded_well_settings(plate / "out", "C01"))
    stamp = hashlib.blake2b(recorded.encode(), digest_size=4).hexdigest()
    assert stamp in _settings_stamps(["python", "process_microscopy.py", *_client_flags(plate)])


def test_a_well_measured_at_five_pixels_is_not_finished_or_added_to_once_the_record_appears(tmp_path, monkeypatch):
    """The silent mix: no record (5 px, 6 rows), then a record, and the same argv. The client's key must now differ."""
    from services.remote_finished_wells import finished_here

    plate = _measured(tmp_path, monkeypatch, None)
    assert finished_here(plate / "out", _client_flags(plate), ["C01"], require_archive=False) == ["C01"]
    write_record(plate, _record(step=1.0, pixel=PIXEL, planes=1))
    assert finished_here(plate / "out", _client_flags(plate), ["C01"], require_archive=False) == []
    assert _refusal(plate) == (
        "Fill in what's missing cannot add to C01: it was measured with other settings, and the rows this run adds would sit "
        "beside rows measured the earlier way. " + _SENTENCE + " Name it under Force these wells (--force_wells) to measure it "
        "again in full, or choose Redo it under If a well already has output (--force).")
    assert "the pixel size" in (_refusal(plate, recovered=True, incremental=False) or "")


def test_a_volume_run_takes_its_pixel_size_from_the_record_in_the_client_key_too(tmp_path, monkeypatch):
    """Before P21 a volume run's pixel size, filled in from the record by resolve_volume_plan, was already missing from the
    client's key (it read the flags as typed): the same mechanism, closed by the same function."""
    from pipeline.cli_args import run_options_from_argv, settings_key_from_argv
    from pipeline.settings_record import recorded_well_settings
    from util.settings_digest import primary_settings_key

    plate = _plate(tmp_path, _record(step=1.0, pixel=PIXEL, planes=1))
    volume = ("--z_handling", "volume", "--z_volume_method", "linked")
    assert run_main(monkeypatch, plate, extra=(*_RUN, *volume), stand_in_overlay=False) == 0
    flags = _client_flags(plate, *volume)
    assert run_options_from_argv(flags).pixel_size_um == PIXEL
    assert primary_settings_key(settings_key_from_argv(flags)) == primary_settings_key(recorded_well_settings(plate / "out", "C01"))


def test_a_volume_run_whose_input_folder_is_not_here_cannot_tell(tmp_path):
    """A volume run's key reads its input folder's first archive; with no folder to read the client cannot tell, and says so
    with None rather than raising on the run thread."""
    from pipeline.cli_args import run_options_from_argv
    missing = tmp_path / "not-here"
    argv = ["--input_dir", str(missing), "--output_dir", str(tmp_path / "out"), "--z_handling", "volume"]
    assert run_options_from_argv(argv) is None


# ── the threshold method (tracker row P22, round 2) ──────────────────────────────────────────────────────────────────────

_THRESHOLD_SENTENCE = "What differs: the classical segmenter's threshold method."


def _made_with_otsu(plate: Path) -> None:
    """Leave *plate*'s output as an earlier build that thresholded with Otsu recorded it: the sidecar's seeding block without its
    ``threshold`` entry, and each well's digest the key of those options without it, which is the digest the Otsu build wrote (a
    record with no entry adds nothing to the key; ``test_classical_threshold_is_li.py`` pins that digest to a committed string)."""
    import json

    from pipeline.settings_record import SETTINGS_DIRNAME
    from util.settings_digest import KEYED_ON, _payload

    info_path = plate / "out" / "pipeline_info.json"
    info = json.loads(info_path.read_text())
    options = info["execution_options"]
    assert options["classical_seeding"].pop("threshold") == "li", "the run being rewritten was made with Li"
    info["classical_seeding"] = options["classical_seeding"]
    info_path.write_text(json.dumps(info))
    # The digest the Otsu build wrote, built here without asking the code under test how it treats a missing entry: this build's
    # payload for the Li options, less the one entry that build never had, hashed the way that build hashed it.
    payload = _payload({**options, "classical_seeding": {**options["classical_seeding"], "threshold": "li"}}, KEYED_ON,
                       skip_nanowell_outside_mode=True, skip_cellpose_outside_method=True)
    payload.pop("classical_threshold")
    key = hashlib.blake2b("|".join(f"{k}={payload[k]}" for k in sorted(payload)).encode(), digest_size=8).hexdigest()
    record = plate / "out" / SETTINGS_DIRNAME / "C01.json"
    assert key != json.loads(record.read_text())["digest"], "the Otsu-era key is not the Li run's"
    record.write_text(json.dumps({**json.loads(record.read_text()), "digest": key}))


@pytest.mark.parametrize("pixel_record", [False, True], ids=["no record (5 px)", "record (micrometres)"])
def test_the_client_key_names_the_threshold_the_host_recorded(tmp_path, monkeypatch, pixel_record):
    from pipeline.cli_args import run_options_from_argv, settings_key_from_argv
    from pipeline.settings_record import recorded_well_settings
    from util.settings_digest import primary_settings_key

    plate = _measured(tmp_path, monkeypatch, _record(step=1.0, pixel=PIXEL, planes=1) if pixel_record else None)
    flags = _client_flags(plate)
    assert run_options_from_argv(flags).classical_seeding["threshold"] == "li"
    assert primary_settings_key(settings_key_from_argv(flags)) == primary_settings_key(recorded_well_settings(plate / "out", "C01"))


def test_a_well_an_otsu_build_measured_is_neither_finished_nor_added_to(tmp_path, monkeypatch):
    """The refusal sentence, exactly, from the client (``refuse_remote_mixed_incremental``) over output an earlier build wrote."""
    from services.remote_finished_wells import finished_here

    plate = _measured(tmp_path, monkeypatch, None)
    assert finished_here(plate / "out", _client_flags(plate), ["C01"], require_archive=False) == ["C01"]
    _made_with_otsu(plate)
    assert finished_here(plate / "out", _client_flags(plate), ["C01"], require_archive=False) == []
    assert _refusal(plate) == (
        "Fill in what's missing cannot add to C01: it was measured with other settings, and the rows this run adds would sit "
        "beside rows measured the earlier way. " + _THRESHOLD_SENTENCE + " Name it under Force these wells (--force_wells) to "
        "measure it again in full, or choose Redo it under If a well already has output (--force).")


def test_a_run_over_otsu_output_with_a_pixel_size_names_both_differences(tmp_path, monkeypatch):
    plate = _measured(tmp_path, monkeypatch, None)
    _made_with_otsu(plate)
    write_record(plate, _record(step=1.0, pixel=PIXEL, planes=1))
    refusal = _refusal(plate) or ""
    assert ("What differs: the pixel size (the classical segmenter's seed spacing follows it), the classical segmenter's "
            "threshold method. Name it") in refusal
