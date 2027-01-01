#!/usr/bin/env python3
"""``allwell-remote`` — run process_microscopy.py on a remote machine.

Wraps the same argparse surface as ``process_microscopy.py`` and adds
the v5.0.0 remote-execution flags:

    --remote NAME           name of a host in remotes.toml (in the app folder)
    --bring-back {full,csv-only}
                            output filter for what to materialize locally
                            (default: full — local output_dir is byte-
                            equivalent to a local run)
    --cleanup-remote {run,all,none}
                            what to delete on the remote after a verified
                            successful run (default: run — drop the per-
                            run output dir but keep the dataset cache)

Equivalence guarantee: with ``--bring-back full --cleanup-remote run``,
the local ``output_dir`` after a remote run is indistinguishable from
the result of invoking ``python process_microscopy.py …`` locally.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from pipeline.cli_args import build_parser
from services.pipeline_service import find_pipeline_script
from services.remote_config import get_remote, left_out_refusal, left_out_remotes, load_remotes
from services.remote_runner import (
    OutputFilter,
    RemoteRunner,
    stage_local_zips,
)


def _build_argv_parser() -> argparse.ArgumentParser:
    """Augment process_microscopy's parser with the remote-execution flags."""
    parser = build_parser()
    parser.description = (
        "Run process_microscopy on a remote machine via SSH. "
        "Stages per-well zips, runs the pipeline remotely, fetches "
        "outputs back so the local output_dir is indistinguishable from "
        "a local run."
    )
    g = parser.add_argument_group("remote execution")
    g.add_argument(
        "--remote",
        metavar="NAME",
        help="Remote host name (a key under [remote.<NAME>] in remotes.toml). "
             "If omitted, allwell-remote prints the configured hosts and exits.",
    )
    g.add_argument(
        "--bring-back",
        choices=[f.value for f in OutputFilter],
        default=OutputFilter.FULL.value,
        help="What to bring back from the remote. 'full' (default) gives "
             "a local output_dir byte-equivalent to a local run; "
             "'csv-only' skips QC TIFs and adds --no_save_tophat on the remote.",
    )
    g.add_argument(
        "--cleanup-remote",
        choices=["run", "all", "none"],
        default="none",
        # v5.2.11: default changed from 'run' to 'none' so a
        # shared-machine remote never has files removed without the
        # user explicitly asking. Pass --cleanup-remote=run to restore
        # pre-v5.2.11 behaviour.
        help="After a verified successful run: 'none' (default) leaves "
             "everything in place — safe for shared remotes. 'run' removes "
             "the per-run output dir but keeps the dataset cache so re-"
             "runs are fast; 'all' also removes the dataset cache; 'none' "
             "leaves everything (for debugging).",
    )
    g.add_argument(
        "--selective-channels",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Restrict each well zip to the requested fluor/nuclear "
             "channels before upload, cutting upload by the unused-channel "
             "fraction (Phase-3 lever). On by default; pass "
             "--no-selective-channels to upload every channel image.",
    )
    g.add_argument(
        "--dry-run-cleanup",
        action="store_true",
        default=False,
        help="v5.2.23: with --cleanup-remote=run|all, log what WOULD be "
             "deleted at end-of-run (path, file count, total bytes) without "
             "actually deleting anything. Use to confirm what auto-delete "
             "would do on a shared remote before turning it on for real. "
             "Ignored when --cleanup-remote=none.",
    )
    return parser


def _list_remotes() -> int:
    remotes, left_out = load_remotes(), list(left_out_remotes())
    for name in left_out:
        print(left_out_refusal(name), file=sys.stderr)
    if not remotes:
        if not left_out:
            print(
                "No remote hosts configured. Run scripts/bootstrap_remote.sh "
                "<ssh-alias> to set one up.",
                file=sys.stderr,
            )
        return 2
    for name, host in remotes.items():
        bw = host.measured_bandwidth_mbps or 0
        bw_str = f"{bw:.1f} Mbps" if bw > 0 else "bandwidth unknown"
        print(
            f"  {name:<20} ssh:{host.ssh_alias:<24} "
            f"python:{host.remote_python}  ({bw_str})"
        )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = _build_argv_parser()
    args = parser.parse_args(argv)

    if not args.remote:
        return _list_remotes()
    _refuse_like_the_local_cli(args, parser.error)

    try:
        host = get_remote(args.remote)
    except (OSError, ValueError) as exc:       # an entry left out for its ssh_alias, or a file that cannot be read
        print(exc, file=sys.stderr)
        return 2
    if host is None:
        print(
            f"Remote '{args.remote}' not in remotes.toml. Available:",
            file=sys.stderr,
        )
        _list_remotes()
        return 2

    pipeline_script = find_pipeline_script()
    if pipeline_script is None:
        print("process_microscopy.py not found alongside allwell-remote.", file=sys.stderr)
        return 2

    input_dir = args.input_dir.resolve()
    output_dir = args.output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    if not input_dir.is_dir():
        print(f"--input_dir not a directory: {input_dir}", file=sys.stderr)
        return 2

    output_filter = OutputFilter(args.bring_back)

    def _log(msg: str) -> None:
        sys.stdout.write(msg)
        sys.stdout.flush()

    _log(f"[remote] target: {args.remote} ({host.ssh_alias})\n")

    selective = args.selective_channels
    zipped = stage_local_zips(
        input_dir,
        filename_schema=args.filename_schema,
        filename_sep=args.filename_sep,
        fluor_tokens=args.fluor_tokens if selective else None,
        nuclear_token=args.nuclear_token if selective else None,
        log_fn=_log,
    )
    _log(
        f"[remote] zipped input: {len(zipped.well_zips)} well-zips ({zipped.mode.value} mode)\n"
    )

    try:
        runner = RemoteRunner(host)
        est = runner.estimate(zipped)
        _log(f"[remote] estimate: {est.format()}\n")

        # Reconstruct the pipeline argv the way pipeline_service would
        # (already on argparse's defaults) — we feed it as-is and let
        # RemoteRunner rewrite the path args.
        from services.pipeline_service import build_pipeline_args
        opts = _args_to_opts(args)
        pipeline_argv = build_pipeline_args(pipeline_script, input_dir, output_dir, opts)

        proc = runner.spawn(
            zipped,
            output_dir,
            pipeline_argv,
            output_filter=output_filter,
            log_fn=_log,
        )
        try:
            for line in proc.stdout:
                _log(line)
            rc = proc.wait()
        except KeyboardInterrupt:
            _log("\n[remote] interrupted — cancelling.\n")
            runner.cancel(proc._ssh)  # explicit teardown
            proc.terminate()
            rc = 130

        runner.verify_and_cleanup(
            ok=(rc == 0),
            cleanup_mode=args.cleanup_remote,
            dry_run=args.dry_run_cleanup,
            log_fn=_log,
        )
        return rc
    finally:
        if zipped.cleanup is not None:
            zipped.cleanup()


#: The parser destinations ``services.pipeline_service.build_pipeline_args`` reads from its opts mapping under the same name, so
#: they are carried as parsed (an unset one is ``None``, which the builder reads as "use the pipeline's default").
CARRIED_OPTS = (
    "allow_low_disk", "background", "background_well", "background_well_map", "cellpose_cellprob_threshold",
    "cellpose_diameter", "cellpose_flow_threshold", "cellpose_model", "cellpose_nuclei_channel", "cpu_only", "csv_prefix",
    "cytoplasm_token", "fft_small_fluor", "fft_small_nir", "filename_schema", "filename_sep", "flatfield", "fluor_tokens",
    "focus_min", "focus_min_z_setting", "force", "force_wells", "incremental", "mesh_ratio", "mesh_sigma",
    "min_nucleus_area_px", "nanowell_cell_diameter_um", "nanowell_cellpose_model", "nanowell_cellprob_threshold",
    "nanowell_clipped_below", "nanowell_diameter_um", "nanowell_empty_well", "nanowell_flow_threshold",
    "nanowell_fluor_background", "nanowell_format", "nanowell_geometry", "nanowell_grid", "nanowell_margin_um",
    "nanowell_occluded_below", "nanowell_overlap_percent", "nanowell_pitch_um", "nanowell_pixel_size_um",
    "nanowell_registration_from", "nanowell_resize", "nanowell_scan", "nanowell_segment_on", "nanowell_segment_scale",
    "nanowell_segment_scope", "classical_foreground", "classical_seeds", "expected_nucleus_um",
    "nanowell_square_edge_deg", "neg_control_well", "no_save_tophat", "no_tophat_fluor", "no_tophat_nir", "nuclear_token", "only_wells",
    "phase_output", "phase_token", "pixel_size_um", "pos_control_well", "qc_max_area", "qc_min_area", "qc_min_solidity",
    "qc_remove_debris", "segmentation_method", "shape_features", "smfish_filter_z", "smfish_tokens", "stardist_nms_thresh",
    "stardist_prob_thresh", "stardist_tile_px", "tf_threads", "tophat_dtype", "tophat_radius_fluor", "tophat_radius_nir",
    "track", "track_interval_min", "track_model", "track_no_division_filter", "track_no_drift", "workers", "z_handling", "z_plane_index",
    "z_range_index", "z_step_every", "z_step_um", "z_volume_method",
)

#: Opts keys the builder reads as the positive statement of a parser's negative flag, and the flag they invert.
INVERTED_OPTS = {"auto_threshold": "no_auto_threshold", "run_check": "no_run_check", "measure_focus": "no_focus_metric"}

#: The parser destinations that are NOT carried, each with why. ``tests/test_remote_cli_carries_every_option.py`` holds the
#: partition: a destination in neither this roster, :data:`CARRIED_OPTS` nor :data:`INVERTED_OPTS` fails the suite, so a new
#: flag cannot be dropped without somebody writing the reason here.
NOT_CARRIED = {
    "help": "argparse's own",
    "input_dir": "passed to build_pipeline_args as a path, not an option",
    "output_dir": "passed to build_pipeline_args as a path, not an option",
    "incremental_prior_dir": "build_pipeline_args derives it from the output folder when --incremental is set, and the remote "
                             "runner rewrites it to the uploaded sidecar",
    "scratch_dir": "a path on the machine the run is launched from; the remote host chooses its own working folder",
    "scratch_fallback_dir": "the same: a working folder on the machine that runs the pipeline",
    "suspend_file": "the remote launch supplies the host's own suspend request file",
    "track_python": "the remote launch supplies the host's own tracking interpreter",
    "background_dir": "refused on the command line (see _refuse_like_the_local_cli): the remote runner stages the blank well "
                      "from --background_well itself and cannot stage a typed folder",
    "background_dir_alias": "set by the remote runner from the staged blank, never typed",
    "background_dir_carried": "set by the remote runner (suppressed from help), never typed",
    "only_wells_absent_ok": "the remote runner's own flag for the batches it splits a plate into",
    "nanowell_hold_dir": "one batch of a batched run, set by the remote runner",
    "nanowell_reanchor_only": "the remote runner's own final pass over a batched run",
    "nanowell_registration_carried": "set by the remote runner (suppressed from help), never typed",
    "nanowell_registration_identity": "set by the remote runner (suppressed from help), never typed",
}


def _refuse_like_the_local_cli(args: argparse.Namespace, error) -> None:
    """Call *error* (the parser's, so the run exits 2) for what ``process_microscopy.main`` refuses, before anything is staged.

    The local command line checks the nanowell and Z options (``pipeline.cli_args``) and the nucleus area; this one only parsed
    them, and ``build_pipeline_args`` then dropped what it gates (a lone nanowell pixel size, a Z flag without its handling), so a
    run the local command line refuses was accepted and ran as something else. The checks run on a copy: they normalise the
    namespace they are given. The nucleus area and the control-well pair are the shared validator's (``refuse_incomplete_options``).
    ``--background_dir`` is this command's own refusal: the runner stages the blank well from ``--background_well`` itself."""
    import copy

    from pipeline.cli_args import (
        nanowell_options_from_args, refuse_incomplete_options, tracking_options_from_args, z_options_from_args)

    refuse_incomplete_options(args, error)
    if args.background_dir:
        error("--background_dir is not available with allwell-remote: it stages the blank well from --background_well itself.")
    probe = copy.deepcopy(args)
    nanowell_options_from_args(probe, error)
    z_options_from_args(probe, error)
    tracking_options_from_args(probe, error)


def _args_to_opts(args: argparse.Namespace) -> dict:
    """Reshape argparse Namespace into the opts dict that
    ``build_pipeline_args`` expects (mirrors AnalyzeTab._collect_run_options).

    Every parsed option the builder reads is carried (:data:`CARRIED_OPTS`, the negative flags as their positive statements
    :data:`INVERTED_OPTS`); the rest are in :data:`NOT_CARRIED` with the reason. The method is the one parsed, never the
    builder's own fallback (the older sliding_disk), so a run given no ``--background`` is sent the default."""
    opts = {key: getattr(args, key) for key in CARRIED_OPTS}
    opts.update({key: not getattr(args, flag) for key, flag in INVERTED_OPTS.items()})
    # A control well pair is the controls method; naming neither is Otsu (the builder emits the wells only for "controls").
    opts["auto_threshold_method"] = "controls" if (args.pos_control_well and args.neg_control_well) else "otsu"
    # The builder reads these as text (the form's boxes), and tracking's absent mode as "".
    opts.update(tf_threads=str(args.tf_threads), workers=str(args.workers), track=args.track or "",
                track_interval_min="" if args.track_interval_min is None else str(args.track_interval_min))
    return opts


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
