"""The four Z flags: parsed, validated, keyed in the settings digest, and quiet when absent (tracker row P1).

Pure parsing: ``build_parser`` and ``z_options_from_args`` / ``settings_key_from_argv`` over argv lists, no run.
"""
from __future__ import annotations

import pytest

from pipeline.cli_args import (
    Z_VOLUME_WITH_TRACKING, build_parser, settings_key_from_argv, z_options_from_args)

#: ``--background sliding_disk`` is named because the keys below were recorded when that was the flag-less default; a run
#: with no flag is robust_mesh now, which is another configuration (``tests/test_background_default_is_one_value.py``).
BASE = ["--input_dir", "a", "--output_dir", "b", "--background", "sliding_disk"]

#: The keys of these argvs, computed once on the tree before the four flags existed (commit 4e083edab, the base of
#: row P1) by ``settings_key_from_argv``. A digest that moved here would make every plate measured so far look as if
#: it had been measured with other settings.
DEFAULT_KEY = ("1a95cdd6bbe71db6~c2b4ff09a5e65c33~79a4cab00448e386~f67850adb7141d5c~615f7bb03a079d23"
               "~138fba69dd8aacbb")
AREA_120_KEY = ("b8d6a48fce1103ce~d4d68313dd302624~3f522c264231f856~f95e9eeccea71257~b0acbcd3d89e938e"
                "~ca2e63f218142291")


class Refused(Exception):
    pass


def _refuse(message):
    raise Refused(message)


def _parsed(*flags):
    args = build_parser().parse_args([*BASE, *flags])
    z_options_from_args(args, _refuse)
    return args


def test_each_flag_parses_and_defaults_to_none():
    args = build_parser().parse_args(BASE)
    assert (args.z_handling, args.z_plane_index, args.z_range_index, args.z_step_every) == (None,) * 4
    args = _parsed("--z_handling", "plane", "--z_plane_index", "4", "--z_range_index", "2:8", "--z_step_every", "2")
    assert (args.z_handling, args.z_plane_index, args.z_range_index, args.z_step_every) == ("plane", 4, "2:8", 2)


def test_plane_needs_an_index_and_an_index_needs_plane():
    with pytest.raises(Refused, match="--z_handling plane needs --z_plane_index"):
        _parsed("--z_handling", "plane")
    with pytest.raises(Refused, match="--z_plane_index is only for --z_handling plane"):
        _parsed("--z_handling", "max", "--z_plane_index", "1")
    with pytest.raises(Refused, match="--z_plane_index needs --z_handling plane"):
        _parsed("--z_plane_index", "1")
    with pytest.raises(Refused, match="cannot be negative"):
        _parsed("--z_handling", "plane", "--z_plane_index", "-1")


def test_range_and_step_need_a_handling():
    for flags in (("--z_range_index", "1:3"), ("--z_step_every", "2")):
        with pytest.raises(Refused, match="need --z_handling"):
            _parsed(*flags)


def test_range_is_parsed_inclusive_and_canonical():
    assert _parsed("--z_handling", "max", "--z_range_index", "2:8").z_range_index == "2:8"
    assert _parsed("--z_handling", "max", "--z_range_index", " 2 : 8").z_range_index == "2:8"
    assert _parsed("--z_handling", "max", "--z_range_index", "3:3").z_range_index == "3:3"
    for bad in ("8:2", "-1:3", "a:b", "2", "1:2:3"):
        with pytest.raises(Refused):
            _parsed("--z_handling", "max", f"--z_range_index={bad}")


def test_step_one_is_the_same_digest_as_no_step():
    flags = ["--z_handling", "max"]
    assert _parsed(*flags, "--z_step_every", "1").z_step_every is None
    assert (settings_key_from_argv([*BASE, *flags, "--z_step_every", "1"])
            == settings_key_from_argv([*BASE, *flags]))
    assert (settings_key_from_argv([*BASE, *flags, "--z_step_every", "2"])
            != settings_key_from_argv([*BASE, *flags]))
    with pytest.raises(Refused, match="1 or more"):
        _parsed(*flags, "--z_step_every", "0")


def test_planes_and_volume_are_refused_with_their_sentences():
    with pytest.raises(Refused) as planes:
        _parsed("--z_handling", "planes")
    assert str(planes.value) == "Each plane separately is not available yet."
    # Cellpose measures a volume: its native 3-D and its stitched planes are both accepted, and neither is refused for a want
    # of a scale here (the run falls back to the stitched planes and records it when the scale is missing).
    for method in ("cellpose", "cellpose_labelfree"):
        for choice in (None, "3d", "linked"):
            flags = ["--segmentation_method", method] + ([] if choice is None else ["--z_volume_method", choice])
            assert _parsed("--z_handling", "volume", *flags).z_volume_method == choice
    with pytest.raises(Refused) as tracked:
        _parsed("--z_handling", "volume", "--track", "greedy")
    assert str(tracked.value) == Z_VOLUME_WITH_TRACKING == "Whole volume is not yet available with tracking."
    # StarDist and the classical segmenter measure a volume by plane linking, which needs no refusal.
    assert _parsed("--z_handling", "volume").z_handling == "volume"
    assert _parsed("--z_handling", "volume", "--segmentation_method", "classical_threshold").z_handling == "volume"


def test_nanowell_with_a_z_handling_is_accepted():
    args = _parsed("--z_handling", "max", "--nanowell_format", "100um", "--phase_token", "BF")
    assert (args.z_handling, args.nanowell_format) == ("max", "100um")
    plane = _parsed("--z_handling", "plane", "--z_plane_index", "2", "--nanowell_format", "100um", "--phase_token", "BF")
    assert (plane.z_handling, plane.z_plane_index) == ("plane", 2)


def test_nanowell_with_whole_volume_is_accepted():
    """Whole volume has a nanowell path (row N5): the combination is not refused, and every nanowell segmenter control is
    accepted beside it, ``rim`` included (N5's answer: the stack is used as imaged and the run log says so)."""
    args = _parsed("--z_handling", "volume", "--nanowell_format", "100um", "--phase_token", "BF")
    assert (args.z_handling, args.nanowell_format, args.nanowell_segment_on) == ("volume", "100um", "rim")
    tile = _parsed("--z_handling", "volume", "--nanowell_format", "100um", "--phase_token", "BF",
                   "--nanowell_segment_scope", "tile", "--nanowell_segment_scale", "levelled", "--nanowell_resize", "cell")
    assert (tile.z_handling, tile.nanowell_segment_scope, tile.nanowell_resize) == ("volume", "tile", "cell")
    # Tracking still has no volume path, and says so.
    with pytest.raises(Refused) as tracked:
        _parsed("--z_handling", "volume", "--nanowell_format", "100um", "--phase_token", "BF", "--track", "greedy")
    assert str(tracked.value) == Z_VOLUME_WITH_TRACKING


def test_z_with_track_is_accepted():
    args = _parsed("--z_handling", "plane", "--z_plane_index", "2", "--z_range_index", "1:3", "--track", "greedy")
    assert (args.z_handling, args.z_plane_index, args.z_range_index, args.track) == ("plane", 2, "1:3", "greedy")
    assert _parsed("--track", "greedy").z_handling is None


def test_a_default_run_keeps_its_digest():
    assert settings_key_from_argv(BASE) == DEFAULT_KEY
    assert settings_key_from_argv([*BASE, "--min_nucleus_area_px", "120"]) == AREA_120_KEY


def test_each_z_flag_changes_the_digest_alone():
    base = ["--z_handling", "max"]
    keys = {
        "none": DEFAULT_KEY,
        "max": settings_key_from_argv([*BASE, *base]),
        "mean": settings_key_from_argv([*BASE, "--z_handling", "mean"]),
        "best_focus": settings_key_from_argv([*BASE, "--z_handling", "best_focus"]),
        "plane2": settings_key_from_argv([*BASE, "--z_handling", "plane", "--z_plane_index", "2"]),
        "plane3": settings_key_from_argv([*BASE, "--z_handling", "plane", "--z_plane_index", "3"]),
        "range": settings_key_from_argv([*BASE, *base, "--z_range_index", "2:8"]),
        "step": settings_key_from_argv([*BASE, *base, "--z_step_every", "2"]),
    }
    assert all(keys.values())
    assert len(set(keys.values())) == len(keys)


def test_settings_key_from_argv_applies_the_z_validation(tmp_path):
    assert settings_key_from_argv([*BASE, "--z_handling", "plane"]) is None
    here = ["--input_dir", str(tmp_path), "--output_dir", str(tmp_path / "out"), "--background", "sliding_disk",
            "--z_handling", "volume"]
    assert settings_key_from_argv([*here, "--segmentation_method", "cellpose"])           # Cellpose measures a volume now
    assert settings_key_from_argv([*here, "--segmentation_method", "stardist_nuclei", "--z_volume_method", "3d"]) is None
    assert settings_key_from_argv([*BASE, "--z_handling", "max", "--nanowell_format", "100um",
                                   "--phase_token", "BF"])
    assert settings_key_from_argv([*BASE, "--z_handling", "max", "--track", "greedy"])
    assert settings_key_from_argv([*BASE, "--z_handling", "max", "--z_range_index", "8:2"]) is None


def test_the_nanowell_settings_key_changes_with_the_handling(tmp_path):
    """A nanowell well measured under one Z handling is not reused by a run under another (rows P1, V1b, N7): ``z_handling`` and
    the Z step are keyed in nanowell mode as everywhere, so *Whole volume* never answers a well measured on its sharpest
    plane, nor one measured at another Z step. Values are compared as keys, not as a property of them."""
    nano = ["--input_dir", str(tmp_path), *BASE[2:], "--nanowell_format", "100um", "--phase_token", "BF"]
    keys = {name: settings_key_from_argv([*nano, *flags]) for name, flags in {
        "none": [], "max": ["--z_handling", "max"], "volume": ["--z_handling", "volume"],
        "volume_step": ["--z_handling", "volume", "--z_step_um", "2.0"],
        "volume_other_step": ["--z_handling", "volume", "--z_step_um", "3.0"]}.items()}
    assert len(set(keys.values())) == len(keys)
