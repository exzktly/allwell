"""``allwell-remote`` hands every option build_pipeline_args reads on to it, or says in a roster why it does not.

Its ``_args_to_opts`` once listed a dozen options by hand and silently dropped the rest, so ``--background robust_mesh`` was sent
as the builder's own older default and ``--flatfield``, ``--mesh_ratio``, ``--fft_small_*`` never left the client. The guard is the
partition: every ``build_parser()`` destination is carried, inverted into the positive statement the builder reads, or in
``NOT_CARRIED`` with its reason.
"""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

from pipeline.cli_args import build_parser
from scripts import allwell_remote as remote
from services.pipeline_service import build_pipeline_args

_DESTS = {a.dest for a in build_parser()._actions}
_ARGV = ["--remote", "bench", "--input_dir", "in", "--output_dir", "out"]


def _argv(*flags):
    args = remote._build_argv_parser().parse_args([*_ARGV, *flags])
    return build_pipeline_args(Path("p.py"), Path("in"), Path("out"), remote._args_to_opts(args))


def _value(argv, flag):
    return argv[argv.index(flag) + 1]


def test_every_parser_destination_is_carried_inverted_or_rostered_with_a_reason():
    carried = set(remote.CARRIED_OPTS)
    named = [carried, set(remote.INVERTED_OPTS.values()), set(remote.NOT_CARRIED)]
    unclassified = sorted(_DESTS - set().union(*named))
    assert not unclassified, f"{unclassified} reach neither the opts dict nor NOT_CARRIED (with a reason)"
    overlaps = sorted(d for i, a in enumerate(named) for b in named[i + 1:] for d in a & b)
    assert not overlaps, f"{overlaps} are both carried and rostered"
    assert not sorted((carried | set(remote.NOT_CARRIED) | set(remote.INVERTED_OPTS.values())) - _DESTS), "a name that is no option"
    assert all(reason.strip() for reason in remote.NOT_CARRIED.values())


def test_no_option_the_builder_names_is_left_out_of_the_opts():
    """A destination whose name is a string in ``build_pipeline_args``'s module is an opts key it reads: it must be carried."""
    source = Path(remote.__file__).resolve().parents[1] / "services" / "pipeline_service.py"
    literals = {n.value for n in ast.walk(ast.parse(source.read_text())) if isinstance(n, ast.Constant) and isinstance(n.value, str)}
    read = sorted(d for d in _DESTS & literals if d not in remote.CARRIED_OPTS)
    assert not read, f"build_pipeline_args reads {read} but allwell-remote does not carry them"


def test_the_options_that_used_to_be_dropped_reach_the_argv():
    argv = _argv("--flatfield", "gaussian", "--mesh_ratio", "4", "--mesh_sigma", "2.5", "--fft_small_nir", "7",
                 "--fft_small_fluor", "9", "--background", "fft_bandpass", "--tophat_radius_nir", "80")
    assert _value(argv, "--flatfield") == "gaussian"
    assert (_value(argv, "--mesh_ratio"), _value(argv, "--mesh_sigma")) == ("4.0", "2.5")
    assert (_value(argv, "--fft_small_nir"), _value(argv, "--fft_small_fluor")) == ("7", "9")
    assert _value(argv, "--background") == "fft_bandpass" and _value(argv, "--tophat_radius_nir") == "80"


def test_the_negative_flags_and_the_control_wells_survive_the_round_trip():
    argv = _argv("--no_auto_threshold", "--no_run_check", "--no_focus_metric")
    assert {"--no_auto_threshold", "--no_run_check", "--no_focus_metric"} <= set(argv)
    argv = _argv("--pos_control_well", "A01", "--neg_control_well", "B01", "--qc_remove_debris", "--qc_min_area", "30")
    assert (_value(argv, "--pos_control_well"), _value(argv, "--neg_control_well")) == ("A01", "B01")
    assert _value(argv, "--qc_min_area") == "30.0" and "--qc_remove_debris" in argv
    plain = _argv()
    assert not {"--no_auto_threshold", "--no_run_check", "--no_focus_metric", "--pos_control_well"} & set(plain)


@pytest.mark.parametrize("flags", [
    ["--nanowell_format", "custom", "--nanowell_diameter_um", "40", "--nanowell_pitch_um", "60", "--nanowell_margin_um", "5"],
    ["--only_wells", "A01", "B02", "--force_wells", "C03", "--z_handling", "plane", "--z_plane_index", "1"],
])
def test_gated_options_reach_the_argv(flags):
    argv = _argv(*flags)
    for flag in flags:
        if flag.startswith("--"):
            assert flag in argv, f"{flag} was dropped"
