"""The default background method is one value, named once, that every place which states it imports.

The user ruled the default to be ``robust_mesh`` (it found the right cell count in 16 of 18 fields of a synthetic field with
a brightness ramp across it, against 6 of 18 after ``sliding_disk``, the earlier default, and 2 of 18 on the raw field). The
default used to be written out five times — the command line, the Analyze form's state, the form's own constant, the
pipeline's function signature and the Z-stack volume path's — and a sixth in ``subtract_background``. They are one constant now
(``pipeline.background.DEFAULT_BACKGROUND_METHOD``); this file says they agree, that a run recorded under the old default
still carries its old digest, and that a saved job which names no method keeps meaning the old one.
"""
from __future__ import annotations

import inspect

import process_microscopy as pm
from analyze import qc_controls
from analyze.form_state import AnalyzeFormState
from pipeline import zstack_volume
from pipeline.background import DEFAULT_BACKGROUND_METHOD, LEGACY_BACKGROUND_METHOD, subtract_background
from pipeline.cli_args import build_parser, settings_key_from_argv


def _signature_default(fn, name):
    return inspect.signature(fn).parameters[name].default


def test_every_place_that_states_the_default_background_states_the_same_one():
    assert DEFAULT_BACKGROUND_METHOD == "robust_mesh"
    assert build_parser().get_default("background") == "robust_mesh"
    assert AnalyzeFormState().background == "robust_mesh"
    assert qc_controls.DEFAULT_BACKGROUND == "robust_mesh"
    assert _signature_default(pm.process_image_group, "background_method") == "robust_mesh"
    assert _signature_default(zstack_volume.process_volume_group, "background_method") == "robust_mesh"
    assert _signature_default(subtract_background, "method") == "robust_mesh"
    # the remote command line's reshaping of its parsed flags: it states the method it parsed, so a run given none is sent the default
    from scripts import allwell_remote
    parsed = allwell_remote._build_argv_parser().parse_args(["--remote", "bench", "--input_dir", "in", "--output_dir", "out"])
    assert allwell_remote._args_to_opts(parsed)["background"] == "robust_mesh"


def test_the_help_text_calls_only_the_default_the_default():
    help_text = " ".join(next(a for a in build_parser()._actions if a.dest == "background").help.split())
    assert "'robust_mesh' (default)" in help_text
    assert help_text.count("(default") == 1
    # the rule, not a worked example: the tile is the radius over --mesh_ratio, and a blank radius is scaled from the pixel size
    assert "the grid tile is the radius divided by --mesh_ratio (3 by default)" in help_text
    assert "the radius, when none is given, is 60 um converted with the pixel size when one is known" in help_text
    assert "else 100 px" in help_text and "about 33 px" not in help_text


#: ``settings_key_from_argv``'s answer, before the default moved, for a run given neither ``--background`` nor anything else
#: that is keyed: what a plate run under the old default has recorded beside each of its wells.
_OLD_DEFAULT_RUN_KEY = ("1a95cdd6bbe71db6~c2b4ff09a5e65c33~79a4cab00448e386~f67850adb7141d5c~615f7bb03a079d23~"
                        "138fba69dd8aacbb")
_ARGV = ["--input_dir", "/in", "--output_dir", "/out"]


def test_a_run_recorded_under_the_old_default_has_its_old_key_when_asked_for_that_method():
    assert settings_key_from_argv(_ARGV + ["--background", LEGACY_BACKGROUND_METHOD]) == _OLD_DEFAULT_RUN_KEY
    # and the new default is a different configuration, so a well recorded then is not taken for one measured now
    assert settings_key_from_argv(_ARGV) != _OLD_DEFAULT_RUN_KEY
    assert settings_key_from_argv(_ARGV) == settings_key_from_argv(_ARGV + ["--background", "robust_mesh"])


def _remote_argv(*flags):
    from pathlib import Path

    from scripts import allwell_remote
    from services.pipeline_service import build_pipeline_args

    args = allwell_remote._build_argv_parser().parse_args(["--remote", "bench", "--input_dir", "in", "--output_dir", "out", *flags])
    return build_pipeline_args(Path("p.py"), Path("in"), Path("out"), allwell_remote._args_to_opts(args))


def test_the_remote_command_line_sends_the_background_it_was_given_and_the_default_otherwise():
    argv = _remote_argv()
    assert argv[argv.index("--background") + 1] == "robust_mesh"
    assert "--tophat_radius_nir" not in argv         # absent: the host scales the default radius itself
    argv = _remote_argv("--background", "sliding_disk", "--tophat_radius_nir", "80")
    assert argv[argv.index("--background") + 1] == "sliding_disk"
    assert argv[argv.index("--tophat_radius_nir") + 1] == "80"


def test_the_background_tooltip_and_help_name_the_default_once_and_recommend_nothing_against_it():
    lines = qc_controls.BACKGROUND.tooltip.splitlines()
    assert [ln for ln in lines if "(the default)" in ln] == [
        "• Robust local mesh — a sigma-clipped background on a coarse grid; best on uneven background with bright or "
        "confluent objects (the default)."]
    assert "• Rolling disk — a smooth disk baseline." in lines
    help_text = " ".join(next(a for a in build_parser()._actions if a.dest == "background").help.split())
    assert "recommended" not in help_text
    assert "'sliding_disk' = smooth isotropic disk baseline (no square halos);" in help_text
