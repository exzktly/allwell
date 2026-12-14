"""Run ``process_microscopy.main`` over a small plate, serially, in this process.

Lifted out of ``test_a_part_way_well_is_not_sealed.py`` so the tracking tests drive the same harness instead of a
copy of it: a small plate, the per-group function patched to return one record per group, and the well pool replaced
by a serial loop over ``process_well_zip_task``. The segmenter is the stub of
``test_a_resumed_run_keeps_its_field_quality.stubbed_segmenter``; a file that uses this harness applies that fixture.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pipeline.suspend as _suspend
import process_microscopy as pm
from pipeline import well_skip
from tests.test_a_resumed_run_keeps_its_field_quality import (  # noqa: F401 — re-exported for the files that use this harness
    SCHEMA, _REAL_GROUP, _plate, stubbed_segmenter,
)


_REAL_POOL = pm.process_well_zips        # captured at import, before any test replaces it


def serial_well_pool(*, well_zips, output_dir, shared_kwargs_template, nuclear_token, fluor_tokens, csv_prefix,
                     schema, sep, incremental, incremental_prior_dir, settings_key, force, force_wells=None,
                     **_ignored):
    """Stands in for ``pm.process_well_zips``: each well runs in this process, one after the other.

    A well that raised is a failed well, as in the real pool, and the run goes on; the labels of the failed wells are
    returned. ``tests/_zstack_oracle.run_plate`` uses it too, with the real per-group function. A well named in
    *force_wells* runs as the real pool runs it (``process_well_zips._submit``): not incremental, and forced.
    """
    failed_wells: list[str] = []
    forced = well_skip._canonical_force_wells(force_wells)
    for label, zip_path in well_zips:
        try:
            pm.process_well_zip_task(label, zip_path, output_dir, shared_kwargs_template, nuclear_token,
                                     fluor_tokens, csv_prefix, schema, sep,
                                     well_skip.incremental_for_well(incremental, label, forced),
                                     incremental_prior_dir, settings_key, force or label in forced)
        except Exception:           # as the real pool: a well that raised is a failed well, and the run goes on
            pm.log.exception("Well %s raised in the serial pool", label)
            failed_wells.append(label)
    return failed_wells


def run_main(monkeypatch, plate, *, suspend_after: int | None = None, remote: bool = True,
          extra: tuple[str, ...] = (), suspended_when=None, serial_pool: bool = True,
          groups_run: list | None = None, stand_in_overlay: bool = True, real_checks: bool = False) -> int:
    """Run the pipeline over *plate*; with *suspend_after*, a suspend lands once that many groups have run.

    *suspended_when*, a callable, replaces that rule: the suspend lands whenever it returns true, which is how a test
    asks for one at a moment the group count cannot name (while a well's tracking step is running).

    *remote* publishes a suspend request file as ``--suspend_file`` does (``pipeline.suspend.watch_request_file``),
    which only the remote launch paths pass; the request itself is the stubbed ``is_suspended``.

    *serial_pool* false leaves the real well pool (``process_well_zips``) in place, which is where a finished well is
    skipped before any task is submitted; use it only when every well is skipped, or the run starts worker processes.

    *groups_run*, a list, is filled with the name of each group the stub segmenter ran (a group resumed from its
    checkpoint is not run), so a test can say which wells were segmented in this call.

    *stand_in_overlay* false runs the real ``process_image_group`` untouched, with no overlay image added to the well: a run
    whose real output has no archive then has none, which the stand-in would hide. *real_checks* leaves ``--no_auto_threshold``
    and ``--no_run_check`` off the command line, so the run does what a user's does after its wells.

    Returns the exit code ``main`` ended with (0 when it returned).
    """
    if remote:
        monkeypatch.setenv(_suspend.REQUEST_FILE_ENV, str(plate / "never-written-request"))
    else:
        monkeypatch.delenv(_suspend.REQUEST_FILE_ENV, raising=False)
    ran: list[str] = [] if groups_run is None else groups_run

    def _group(nuclear_path, fluor_paths, **kwargs):
        out = _REAL_GROUP(nuclear_path, fluor_paths, **kwargs)
        # The stub segmenter writes no images; one per group stands in for its overlay, so the well has an out.zip.
        (Path(kwargs["output_dir"]) / f"{Path(nuclear_path).stem}_overlay.png").write_bytes(b"\0" * 16)
        ran.append(Path(nuclear_path).name)
        return out

    if stand_in_overlay:
        monkeypatch.setattr(pm, "process_image_group", _group)
    # Set either way, so that a second call on one `monkeypatch` is not left with the first call's choice.
    monkeypatch.setattr(pm, "process_well_zips", serial_well_pool if serial_pool else _REAL_POOL)
    monkeypatch.setattr(_suspend, "install_handlers", lambda **k: None)
    monkeypatch.setattr(_suspend, "watch_parent", lambda *a, **k: None)
    monkeypatch.setattr(_suspend, "is_suspended", suspended_when or (
        lambda: suspend_after is not None and len(ran) >= suspend_after))
    monkeypatch.setattr(sys, "argv", [
        "process_microscopy.py", "--input_dir", str(plate / "in"), "--output_dir", str(plate / "out"),
        "--scratch_dir", str(plate / "scratch"), "--nuclear_token", "DAPI", "--fluor_tokens", "GFP",
        "--filename_schema", ":".join(SCHEMA), "--workers", "1", "--background", "none",
        "--flatfield", "none", *(() if real_checks else ("--no_auto_threshold", "--no_run_check")), *extra])
    try:
        pm.main()
    except SystemExit as exc:    # a suspended run may exit non-zero; what it left on disk is the subject
        return exc.code if isinstance(exc.code, int) else 1
    return 0
