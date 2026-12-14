"""A remote incremental run never adds to a well measured here with other settings (tracker row P12).

The host never sees ``--incremental`` (``RemoteRunner._build_remote_argv`` strips it), and the client's split takes a
well's finished groups whatever settings they were made under, so before this refusal the rows the host computed were
merged beside rows measured the earlier way. These drive the real ``PipelineRunner._run_pipeline_remote`` with the
real staging, the host stubbed (the harness of ``tests/test_a_remote_rerun_skips_finished_wells.py``).
"""
from __future__ import annotations

import types

import pytest

from tests.test_a_remote_rerun_skips_finished_wells import _opts, _plate, _record, _run

pytest.importorskip("PySide6")


def _errors(monkeypatch) -> list[str]:
    """The failures the runner queues: a refusal ends the run as an error, which ``_run`` does not collect."""
    import services.pipeline_runner as pr

    seen: list[str] = []
    real = pr.PipelineRunner._enqueue

    def spy(self, item, *a, **k):
        if item[0] == "error":
            seen.append(" ".join(str(item[1]).split()))
        return real(self, item, *a, **k)

    monkeypatch.setattr(pr.PipelineRunner, "_enqueue", spy)
    return seen


def _staged(monkeypatch) -> list:
    import services.pipeline_runner as pr

    calls: list = []
    real = pr.stage_local_zips

    def spy(*a, **k):
        calls.append(k.get("incremental"))
        return real(*a, **k)

    monkeypatch.setattr(pr, "stage_local_zips", spy)
    return calls


def test_an_incremental_remote_run_under_other_settings_is_refused_before_staging(tmp_path, monkeypatch,
                                                                                  offline_transport):
    inp, out = _plate(tmp_path)
    for well in ("A01", "B02"):
        _record(out, well, _opts())
    staged = _staged(monkeypatch)
    errors = _errors(monkeypatch)
    sent, lines = _run(inp, out, _opts(incremental=True, min_nucleus_area_px=120))
    message = " ".join(errors)
    assert sent is None
    assert "Fill in what's missing cannot add to A01, B02: they were measured with other settings" in message
    assert "Name them under Force these wells (--force_wells)" in message
    assert staged == []                                  # nothing was staged, so nothing was sent


def test_an_incremental_remote_run_under_the_same_settings_is_not_refused(tmp_path, monkeypatch, offline_transport):
    inp, out = _plate(tmp_path)
    for well in ("A01", "B02"):
        _record(out, well, _opts())
    staged = _staged(monkeypatch)
    _run(inp, out, _opts(incremental=True))
    assert staged and staged[0]


def test_a_forced_well_is_not_refused_but_a_well_that_differs_beside_it_is(tmp_path, monkeypatch, offline_transport):
    inp, out = _plate(tmp_path)
    for well in ("A01", "B02"):
        _record(out, well, _opts())
    staged = _staged(monkeypatch)
    errors = _errors(monkeypatch)
    sent, lines = _run(inp, out, _opts(incremental=True, min_nucleus_area_px=120, force_wells=["A01"]))
    assert sent is None
    assert "cannot add to B02: it was measured" in " ".join(errors)
    assert staged == []


def test_the_client_s_key_matches_the_host_s_record(tmp_path, monkeypatch, offline_transport):
    """Records made with the flags the host adds are accepted by an incremental run with the same options. A key
    computed without them would refuse every such well."""
    inp, out = _plate(tmp_path)
    extras = ["--min_nucleus_area_px", "77"]
    for well in ("A01", "B02"):
        _record(out, well, _opts(), host_extras=extras)
    staged = _staged(monkeypatch)
    _run(inp, out, _opts(incremental=True), host_extras=extras)
    assert staged and staged[0]


def test_a_run_the_app_made_incremental_by_recovery_is_refused_with_its_own_sentence(tmp_path, monkeypatch,
                                                                                    offline_transport):
    """Nothing asked for Fill in what's missing: downloading wells an earlier attempt finished made the run
    incremental. A well still holding an older configuration's output would be added to, so the run is refused, and
    the sentence says what the run is rather than naming a choice the user did not make."""
    import services.pipeline_runner as pr

    inp, out = _plate(tmp_path)
    for well in ("A01", "B02"):
        _record(out, well, _opts(min_nucleus_area_px=120))
    monkeypatch.setattr(pr, "recover_finished_outputs",
                        lambda *a, **k: types.SimpleNamespace(pulled=["A01"], ok=True, still_missing=[], remote_dir=""))
    staged = _staged(monkeypatch)
    errors = _errors(monkeypatch)
    sent, lines = _run(inp, out, _opts())
    message = " ".join(errors)
    assert sent is None
    assert ("This run is finishing one that stopped, and adds to the plate rather than replacing it; "
            "A01, B02 here were measured with other settings") in message
    assert "Fill in what's missing cannot add" not in message
    assert staged == []


def test_a_recovered_run_under_the_same_settings_is_staged_incrementally(tmp_path, monkeypatch, offline_transport):
    import services.pipeline_runner as pr

    inp, out = _plate(tmp_path)
    for well in ("A01", "B02"):
        _record(out, well, _opts())
    monkeypatch.setattr(pr, "recover_finished_outputs",
                        lambda *a, **k: types.SimpleNamespace(pulled=["A01"], ok=True, still_missing=[], remote_dir=""))
    staged = _staged(monkeypatch)
    _run(inp, out, _opts())
    assert staged and staged[0]


def test_a_nanowell_incremental_remote_run_is_refused_before_staging_by_the_mixed_refusal(tmp_path, monkeypatch):
    """Q68 for the client's refusal itself (the runner's nanowell refusal comes first in a run, so this asks it
    directly): nanowell mode is not exempt."""
    from pathlib import Path

    from services.pipeline_service import build_pipeline_args
    from services.remote_run_state import refuse_remote_mixed_incremental

    inp, out = _plate(tmp_path)
    for well in ("A01", "B02"):
        _record(out, well, _opts())
    opts = _opts(incremental=True, nanowell_format="100um", phase_token="BF",
                 segmentation_method="cellpose_labelfree")
    argv = build_pipeline_args(Path("process_microscopy.py"), inp, out, opts)
    assert "--nanowell_format" in argv and "--incremental" in argv
    with pytest.raises(ValueError, match="cannot add to A01, B02"):
        refuse_remote_mixed_incremental(argv, inp, out)


def test_a_host_override_is_named_in_what_differs(tmp_path, monkeypatch, offline_transport):
    """The key includes the flags the host adds, so the sentence must too: a sidecar that records the run's options
    (the wells were measured with no override) says what differs, rather than that the folder does not record it."""
    import json

    inp, out = _plate(tmp_path)
    from tests.test_a_remote_rerun_skips_finished_wells import _record as record
    from pipeline.cli_args import build_parser
    from pipeline.zstack_volume import resolve_background_radius

    for well in ("A01", "B02"):
        record(out, well, _opts())
    # the sidecar the host fetched: the options of the run that measured the wells
    from services.pipeline_service import build_pipeline_args
    from pathlib import Path

    argv = build_pipeline_args(Path("process_microscopy.py"), inp, out, _opts())
    parsed = build_parser().parse_known_args(argv[2:])[0]
    resolve_background_radius(parsed, inp)              # what the run's sidecar states: the radii it settled
    prior = vars(parsed)
    (out / "pipeline_info.json").write_text(json.dumps({"execution_options": prior}, default=str))
    staged = _staged(monkeypatch)
    errors = _errors(monkeypatch)
    sent, _lines = _run(inp, out, _opts(incremental=True), host_extras=["--min_nucleus_area_px", "77"])
    assert sent is None and staged == []
    assert "What differs: --min_nucleus_area_px." in " ".join(errors)
