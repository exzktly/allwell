"""The classical segmenter's foreground is a registered, run-time-selectable method.

``pipeline.classical_segment.FOREGROUND_METHODS`` is the one place a threshold is chosen. This file holds that, and that each
method is reachable from the command line, recorded, keyed and driven by the Analyze form:

* the registry is the only chooser (an AST guard, with a case showing it bites);
* each method is selected from argv, reaches the segmenter and is recorded in ``classical_seeding.threshold``;
* the default (``li_otsu_switch``) is Li's cut except on a field Li would flood, where it is Otsu's, in 2-D and in 3-D;
* the method is part of the settings key, and changing it refuses an incremental run in words;
* the form's picker lists the registry, in the registry's names.

The sparse fields are the ones the P22 contrast measurement used: one 5 um nucleus (contrast 40 over a background of 100 with
noise of 5) in a frame of 512 x 512 pixels of 0.325 um, where Li's threshold lies in the noise (89 objects, Li's foreground
covers 0.50 of the frame) and Otsu's finds the one nucleus; and the same in 3-D (one 8 um nucleus, planes 1 um, pixels 0.65
um: Li 187 objects, Otsu 1).
"""
from __future__ import annotations

import ast
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from scipy import ndimage as ndi

from pipeline import classical_segment
from pipeline.classical_segment import (
    DEFAULT_FOREGROUND, DEFAULT_SEEDS, FOREGROUND_METHODS, SEED_METHODS, FOREGROUND_SWITCH_FRACTION, segment_classical, segment_classical_3d)
from pipeline.zstack_volume import VolumeScale
from tests._pipeline_plate import run_main
from tests._repo_scan import parse_source, parse_text

METHODS = ("otsu", "li", "li_otsu_switch")
SEED_RULES = ("spacing", "h_maxima")
SOURCE = Path(classical_segment.__file__)


def _sparse_field() -> np.ndarray:
    """One nucleus (5 um across) in a mostly empty frame: the case the switch exists for."""
    rng = np.random.default_rng(0)
    px, size = 0.325, 512
    radius = 5 / 2 / px
    yy, xx = np.indices((size, size))
    img = 100 + rng.normal(0, 5, (size, size))
    cy, cx = rng.uniform(radius, size - radius, 2)
    img[(yy - cy) ** 2 + (xx - cx) ** 2 <= radius ** 2] += 40
    return ndi.gaussian_filter(img, 1).astype(np.float32)


def _sparse_volume() -> np.ndarray:
    rng = np.random.default_rng(0)
    px, size = 0.65, 153
    z, y, x = np.indices((11, size, size))
    radius = 4 / px
    vol = 100 + rng.normal(0, 5, (11, size, size))
    vol[((z - 5) / 4) ** 2 + ((y - size // 2) ** 2 + (x - size // 2) ** 2) / radius ** 2 <= 1] += 80
    return vol.astype(np.float32)


def _count(labels: np.ndarray) -> int:
    return len(np.unique(labels)) - 1


# ── the registry ──────────────────────────────────────────────────────────────────────────────────────────────────────


def test_the_registry_holds_the_three_methods_and_the_default_is_one_of_them():
    assert tuple(FOREGROUND_METHODS) == METHODS
    assert DEFAULT_FOREGROUND == "li_otsu_switch" and DEFAULT_FOREGROUND in FOREGROUND_METHODS
    assert FOREGROUND_SWITCH_FRACTION == 0.2


def test_an_unknown_method_is_refused_by_name():
    with pytest.raises(ValueError, match="Unknown classical foreground method 'canny'; the methods are otsu, li, li_otsu_switch"):
        segment_classical(_sparse_field(), 0.325, "canny")


def _registry_function_names(tree: ast.Module, registry: str = "FOREGROUND_METHODS") -> set[str]:
    """The functions the module's *registry* dict literal names as values."""
    for node in ast.walk(tree):
        target = node.target if isinstance(node, ast.AnnAssign) else (node.targets[0] if isinstance(node, ast.Assign) else None)
        if isinstance(target, ast.Name) and target.id == registry and isinstance(node.value, ast.Dict):
            # an entry is a function, or a call that registers one (``SeedMethod(_fn, ...)``: its first argument)
            return {(v.args[0] if isinstance(v, ast.Call) and v.args else v).id for v in node.value.values
                    if isinstance(v, ast.Name) or (isinstance(v, ast.Call) and v.args and isinstance(v.args[0], ast.Name))}
    raise AssertionError(f"{registry} is not a dict literal of names")


def _stray_threshold_uses(tree: ast.Module, registry: str = "FOREGROUND_METHODS",
                          chosen=("threshold_otsu", "threshold_li")) -> list[str]:
    """Each use of a name in *chosen* outside the body of a function the *registry* names, as ``name:line``.
    The import is not a use."""
    allowed = _registry_function_names(tree, registry)
    stray = []

    def visit(node, inside: bool):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            return
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            inside = node.name in allowed
        if isinstance(node, ast.Name) and node.id in chosen and not inside:
            stray.append(f"{node.id}:{node.lineno}")
        if isinstance(node, ast.Attribute) and node.attr in chosen and not inside:
            stray.append(f"{node.attr}:{node.lineno}")
        for child in ast.iter_child_nodes(node):
            visit(child, inside)

    visit(tree, False)
    return stray


def test_the_registry_is_the_only_place_the_segmenter_chooses_a_threshold():
    tree = parse_source(SOURCE)
    assert _registry_function_names(tree) == {"_otsu", "_li", "_li_otsu_switch"}
    assert _stray_threshold_uses(tree) == []


SEED_CHOOSERS = ("peak_local_max", "h_maxima", "_seeds")


def test_the_seed_registry_is_the_only_place_the_segmenter_chooses_where_nuclei_are_seeded():
    tree = parse_source(SOURCE)
    assert _registry_function_names(tree, "SEED_METHODS") == {"_spacing_seeds", "_h_maxima_seeds"}
    assert _stray_threshold_uses(tree, "SEED_METHODS", SEED_CHOOSERS) == []


def test_that_guard_bites_on_a_threshold_chosen_outside_the_registry_and_clears_a_clean_module():
    dirty = parse_text(
        "from skimage.filters import threshold_otsu\n"
        "def _foreground(img, method, scale):\n"
        "    return img > threshold_otsu(img)\n"
        "def _a(img, scale=None):\n    return img\n"
        "FOREGROUND_METHODS = {'a': _a}\n")
    assert _stray_threshold_uses(dirty) == ["threshold_otsu:3"]
    clean = parse_text(
        "from skimage.filters import threshold_otsu\n"
        "def _a(img, scale=None):\n    return img > threshold_otsu(img)\n"
        "def _foreground(img, method, scale):\n    return FOREGROUND_METHODS[method](img, scale)\n"
        "FOREGROUND_METHODS = {'a': _a}\n")
    assert _stray_threshold_uses(clean) == []
    seeds = parse_text(
        "def _a(d, m, s, p):\n    return peak_local_max(d)\n"
        "def segment(d):\n    return h_maxima(d, 1.0)\n"
        "SEED_METHODS = {'a': _a}\n")
    assert _stray_threshold_uses(seeds, "SEED_METHODS", SEED_CHOOSERS) == ["h_maxima:4"]


def test_the_command_line_offers_exactly_the_registered_methods_and_defaults_to_the_default():
    from pipeline.cli_args import build_parser

    action = next(a for a in build_parser()._actions if "--classical_foreground" in a.option_strings)
    assert tuple(action.choices) == tuple(FOREGROUND_METHODS) and action.default == DEFAULT_FOREGROUND


def test_the_forms_seed_picker_lists_the_seed_registry():
    from analyze.form_controls import CLASSICAL_SEEDS_OPTIONS

    shown = [v for v, _ in CLASSICAL_SEEDS_OPTIONS]
    # the default is "no flag" ("" ), because what it is depends on whether the pixel size is known; every other rule is named
    assert shown[0] == "" and sorted(shown[1:]) == sorted(set(SEED_METHODS) - {DEFAULT_SEEDS})


def test_the_forms_picker_lists_the_registry_in_its_names_with_the_default_first():
    """The form cannot import the registry (scipy and scikit-image) so it holds the names itself; this holds the two together."""
    from analyze.form_controls import CLASSICAL_FOREGROUND, CLASSICAL_FOREGROUND_OPTIONS

    assert CLASSICAL_FOREGROUND_OPTIONS[0][0] == DEFAULT_FOREGROUND
    shown = [v for v, _ in CLASSICAL_FOREGROUND_OPTIONS]
    assert sorted(shown) == sorted(FOREGROUND_METHODS) and len(shown) == len(set(shown))
    assert [o.value for o in CLASSICAL_FOREGROUND.options] == [v for v, _ in CLASSICAL_FOREGROUND_OPTIONS]


# ── each method does what it says ────────────────────────────────────────────────────────────────────────────────────


def test_the_segmenter_dispatches_through_the_registry_by_the_methods_name(monkeypatch):
    img = _sparse_field()
    for chosen in METHODS:
        calls = []
        for name, real in FOREGROUND_METHODS.items():
            monkeypatch.setitem(FOREGROUND_METHODS, name, lambda image, scale, _n=name, _r=real: (calls.append(_n), _r(image, scale))[1])
        segment_classical(img, 0.325, chosen)
        # the switch runs Li (and Otsu when it takes that branch) by calling the module's functions, not the registry's entries
        assert calls == [chosen], f"{chosen}: {calls}"
        monkeypatch.undo()


def test_a_sparse_field_is_one_object_under_the_default_and_dozens_under_li():
    img = _sparse_field()
    assert _count(segment_classical(img, 0.325)) == 1, "the default"
    assert _count(segment_classical(img, 0.325, "li", "spacing")) == 89, "Li's threshold lies in the background's noise"
    assert _count(segment_classical(img, 0.325, "otsu")) == 1
    assert np.array_equal(segment_classical(img, 0.325), segment_classical(img, 0.325, DEFAULT_FOREGROUND))


def test_a_sparse_volume_is_one_object_under_the_default_and_hundreds_under_li():
    vol, scale = _sparse_volume(), VolumeScale(1.0, 0.65, 0.65)
    assert _count(segment_classical_3d(vol, scale)) == 1
    assert _count(segment_classical_3d(vol, scale, "li", "spacing")) == 187
    assert _count(segment_classical_3d(vol, scale, "otsu")) == 1


def test_the_switch_leaves_a_field_li_would_not_flood_exactly_as_li_cuts_it():
    """Four dim and bright 8 um nuclei in a mostly empty frame: Li's foreground is a few percent, far under the switch's fifth."""
    rng = np.random.default_rng(3)
    yy, xx = np.indices((256, 256))
    img = 100 + rng.normal(0, 5, yy.shape)
    for i, (cy, cx) in enumerate(((50, 50), (50, 200), (200, 60), (190, 190))):
        img[(yy - cy) ** 2 + (xx - cx) ** 2 <= 12 ** 2] += 40 + 40 * i
    img = ndi.gaussian_filter(img, 1).astype(np.float32)
    li = segment_classical(img, 0.65, "li")
    assert 0 < (li > 0).mean() < FOREGROUND_SWITCH_FRACTION and _count(li) == 4
    assert np.array_equal(segment_classical(img, 0.65), li)


def test_the_switch_says_in_the_log_when_it_takes_otsu(caplog):
    import logging

    img = _sparse_field()
    with caplog.at_level(logging.INFO, logger="pipeline.classical_segment"):
        segment_classical(img, 0.325, "li")
        assert "so Otsu's threshold is used" not in caplog.text
        segment_classical(img, 0.325)
    assert caplog.text.count("so Otsu's threshold is used") == 1
    assert "Li's foreground covers 0.5" in caplog.text and "(over 0.20)" in caplog.text


# ── the run: argv, the record, the key ───────────────────────────────────────────────────────────────────────────────


def _flags(tmp_path: Path, *extra: str) -> list[str]:
    (tmp_path / "in").mkdir(exist_ok=True)
    return ["--input_dir", str(tmp_path / "in"), "--output_dir", str(tmp_path / "out"), "--segmentation_method",
            "classical_threshold", *extra]


@pytest.mark.parametrize("method", METHODS)
def test_each_method_is_selected_from_argv_and_recorded(tmp_path, method):
    from pipeline.cli_args import run_options_from_argv

    opts = run_options_from_argv(_flags(tmp_path, "--classical_foreground", method))
    assert opts.classical_foreground == method and opts.classical_seeding["threshold"] == method


def test_no_flag_is_the_default_method():
    from pipeline.cli_args import run_options_from_argv

    # a folder that exists but holds nothing: no record, so the pixels' basis
    import tempfile

    with tempfile.TemporaryDirectory() as folder:
        opts = run_options_from_argv(["--input_dir", folder, "--segmentation_method", "classical_threshold"])
    assert opts.classical_foreground == DEFAULT_FOREGROUND == opts.classical_seeding["threshold"]


def test_another_engine_records_no_threshold_and_is_not_keyed_on_the_flag(tmp_path):
    from pipeline.cli_args import run_options_from_argv
    from util.settings_digest import settings_digest

    (tmp_path / "in").mkdir()
    flags = ["--input_dir", str(tmp_path / "in"), "--segmentation_method", "stardist_nuclei"]
    a = run_options_from_argv(flags)
    b = run_options_from_argv([*flags, "--classical_foreground", "otsu"])
    assert not hasattr(a, "classical_seeding") or a.classical_seeding is None
    assert settings_digest(vars(a)) == settings_digest(vars(b))


def _opts(method: str) -> dict:
    from pipeline.classical_segment import classical_seeding

    return {"segmentation_method": "classical_threshold", "nuclear_token": "DAPI",
            "classical_seeding": classical_seeding(0.202, method).record()}


def test_the_method_is_part_of_the_settings_key_and_reads_as_the_threshold_method_in_words():
    from util.settings_digest import difference_phrase, settings_difference, settings_digest

    digests = {m: settings_digest(_opts(m)) for m in METHODS}
    assert len(set(digests.values())) == 3
    for a in METHODS:
        for b in METHODS:
            if a != b:
                (key,) = settings_difference(_opts(a), _opts(b))
                assert difference_phrase(key) == "the classical segmenter's threshold method"
    assert settings_difference(_opts("li"), _opts("li")) == []


def _plate(tmp_path):
    from tests.test_classical_seeding_follows_pixel_size import _plate as plate

    return plate(tmp_path, None)


_RUN = ("--segmentation_method", "classical_threshold", "--no_tophat_nir", "--no_tophat_fluor")


@pytest.mark.parametrize("method, rows", [("otsu", 27), ("li", 6), ("li_otsu_switch", 27)])
def test_a_run_uses_the_method_it_was_asked_for_and_records_it(tmp_path, monkeypatch, caplog, method, rows):
    """The two-nucleus fixture of ``test_classical_seeding_follows_pixel_size`` with no pixel size (five pixels, no smoothing):
    Li's wider mask gives 6 objects and Otsu's 27, and Li's foreground covers 0.21 of the frame, just past the switch, so the
    default cuts it as Otsu does (and says so once, for the one field)."""
    import logging

    plate = _plate(tmp_path)
    with caplog.at_level(logging.INFO):
        assert run_main(monkeypatch, plate, extra=(*_RUN, "--classical_foreground", method, "--classical_seeds", "spacing"), stand_in_overlay=False) == 0
    assert len(pd.read_csv(plate / "out" / "measurements_C01.csv.gz")) == rows
    assert json.loads((plate / "out" / "pipeline_info.json").read_text())["classical_seeding"]["threshold"] == method
    assert caplog.text.count("so Otsu's threshold is used") == (1 if method == "li_otsu_switch" else 0)


def test_changing_the_method_refuses_an_incremental_run_naming_the_threshold_method(tmp_path, monkeypatch, capsys):
    plate = _plate(tmp_path)
    assert run_main(monkeypatch, plate, extra=(*_RUN, "--classical_foreground", "li"), stand_in_overlay=False) == 0
    csv = plate / "out" / "measurements_C01.csv.gz"
    first = csv.read_bytes()
    capsys.readouterr()
    assert run_main(monkeypatch, plate, extra=(*_RUN, "--classical_foreground", "otsu", "--incremental"),
                    stand_in_overlay=False) == 2
    err = " ".join(capsys.readouterr().err.split())
    assert "Fill in what's missing cannot add to C01: it was measured with other settings" in err
    assert "What differs: the classical segmenter's threshold method." in err
    assert csv.read_bytes() == first
    assert run_main(monkeypatch, plate, extra=(*_RUN, "--classical_foreground", "li", "--incremental"),
                    stand_in_overlay=False) == 0


def test_a_volume_run_records_and_uses_the_method_for_the_whole_volume(tmp_path):
    """``run_classical_seeding`` states the flag's method (3-D scale included), and ``segment_volume`` hands it to the 3-D segmenter."""
    from tests._real_state import pipeline_args

    from pipeline.zstack_volume import VolumePlan, run_classical_seeding, segment_volume

    scale = VolumeScale(1.0, 0.65, 0.65)
    for method in METHODS:
        args = pipeline_args(segmentation_method="classical_threshold", pixel_size_um=0.65, z_step_um=None,
                         classical_foreground=method)
        _, record = run_classical_seeding(args, tmp_path, VolumePlan("3d", None, scale))
        assert record["threshold"] == method and args.classical_seeding == record
    vol = _sparse_volume()
    plan = VolumePlan("3d", None, scale)
    assert _count(segment_volume(None, plan, "classical_threshold", vol, [], classical_foreground="li", classical_seeds="spacing")) == 187
    assert _count(segment_volume(None, plan, "classical_threshold", vol, [], classical_foreground="otsu")) == 1
    assert _count(segment_volume(None, plan, "classical_threshold", vol, [])) == 1, "no method asked for is the default"


def test_the_linked_path_hands_the_plane_segmenter_the_method():
    from pipeline.zstack_volume import VolumePlan, segment_volume

    plan = VolumePlan("linked", None, VolumeScale(1.0, 0.325, 0.325))
    seen = []

    def segment(**kwargs):
        seen.append(kwargs["classical_foreground"])
        return (segment_classical(kwargs["nir_corr"], kwargs["pixel_size_um"], kwargs["classical_foreground"]),)

    stack = np.stack([_sparse_field()] * 2)
    assert _count(segment_volume(segment, plan, "classical_threshold", stack, [], classical_foreground="li", classical_seeds="spacing")) > 50
    assert seen == ["li", "li"]
    assert _count(segment_volume(segment, plan, "classical_threshold", stack, [])) == 1
    assert seen[2:] == [DEFAULT_FOREGROUND] * 2


def test_the_pipeline_builds_the_flag_for_a_classical_run_only():
    from services.pipeline_service import build_pipeline_args

    def argv(method, **more):
        opts = {"nuclear_token": "DAPI", "fluor_tokens": ["GFP"], "csv_prefix": "m", "filename_schema": "experiment:channel:well:fov:timepoint",
                "filename_sep": "_", "segmentation_method": method, **more}
        return build_pipeline_args(Path("process_microscopy.py"), Path("in"), Path("out"), opts)

    got = argv("classical_threshold", classical_foreground="li")
    assert got[got.index("--classical_foreground") + 1] == "li"
    assert "--classical_foreground" not in argv("classical_threshold"), "a blank value is the parser's default"
    assert "--classical_foreground" not in argv("stardist_nuclei", classical_foreground="li"), "no other engine reads it"


# ── the seed rule (round 4 addendum) ────────────────────────────────────────────────────────────────────────────────────


def _touching_pair(pixel_um: float) -> np.ndarray:
    """Two 6 um nuclei whose centres are one diameter apart (tangent), blurred by 1 um with noise of 2 over a background of 10 (110
    inside): the 8 um spacing rule gives them one seed and the depth-of-dip rule two."""
    radius = 3 / pixel_um
    size = int(6 * radius) + 40
    yy, xx = np.indices((size, size))
    img = np.full((size, size), 10.0)
    for cx in (size / 2 - radius, size / 2 + radius):
        img[(yy - size / 2) ** 2 + (xx - cx) ** 2 <= radius ** 2] = 110
    return (ndi.gaussian_filter(img, 1 / pixel_um) + np.random.default_rng(0).normal(0, 2, img.shape)).astype(np.float32)


def test_the_seed_registry_holds_the_two_rules_and_the_default_is_h_maxima():
    assert tuple(SEED_METHODS) == SEED_RULES and DEFAULT_SEEDS == "h_maxima"
    from pipeline.cli_args import build_parser

    action = next(a for a in build_parser()._actions if "--classical_seeds" in a.option_strings)
    assert tuple(action.choices) == SEED_RULES and action.default is None, "no flag is 'the default', which a missing pixel size changes"
    with pytest.raises(ValueError, match="Unknown classical seed method 'blob'; the methods are spacing, h_maxima"):
        segment_classical(_touching_pair(0.65), 0.65, seeds="blob")


@pytest.mark.parametrize("pixel", [0.65, 0.325])
def test_two_touching_nuclei_are_two_objects_under_the_default_and_one_under_the_spacing_rule(pixel):
    # The run is told the nuclei's size (5 um, a little under their 6 um, as the form asks for the smallest nuclei to be told
    # apart). Blurred by 1 um and thresholded, the pair's waist is shallow: at the 10 um default (h = 1 um) it is one object, and
    # was two only while both peaks being exactly equal kept two seeds whatever the dip (``_join_equal_tops``).
    img = _touching_pair(pixel)
    assert _count(segment_classical(img, pixel, "li", "spacing", 5.0)) == 1, "the 8 um spacing merges a pair closer than that"
    assert _count(segment_classical(img, pixel, "li", None, 5.0)) == 2 == _count(segment_classical(img, pixel, "li", "h_maxima", 5.0)), \
        "the default"
    assert _count(segment_classical(img, pixel, "li", None, 10.0)) == 1, "a depth for 10 um nuclei is too deep for this waist"


def _pinched_nucleus(centres_px: float) -> np.ndarray:
    """One nucleus in a 0.325 um plane: the union of two discs of 20 px (6.5 um) radius whose centres are *centres_px* apart, 110
    over a background of 10, mirror symmetric so the distance map's two peaks are exactly equal."""
    yy, xx = np.indices((120, 160))
    img = np.full(yy.shape, 10.0, np.float32)
    for cx in (80 - centres_px / 2, 80 + centres_px / 2):
        img[(yy - 60) ** 2 + (xx - cx) ** 2 <= 400] = 110
    return img


def test_a_plane_nucleus_with_a_pinch_shallower_than_h_is_one_object_and_a_deep_waist_is_two():
    # Measured on the smoothed, thresholded mask: centres 24 px apart give two peaks of exactly 22.0 px over a waist of 20.0, a dip of
    # 2 px under h = 1 um / 0.325 = 3.08 px, so one nucleus; ``h_maxima`` keeps both equal peaks whatever the dip, and they seeded two
    # cells cut by a straight line until ``_join_equal_tops``. Centres 30 px apart: a waist of 18.0, a dip of 4 px, deeper than h, is two.
    assert _count(segment_classical(_pinched_nucleus(24), 0.325, "li")) == 1
    assert _count(segment_classical(_pinched_nucleus(30), 0.325, "li")) == 2


def test_a_nucleus_cut_by_the_end_plane_is_one_object_under_both_rules():
    z, y, x = np.indices((6, 60, 60))
    vol = np.full(z.shape, 10.0)
    vol[((z / 0.65) ** 2 + (y - 30) ** 2 + (x - 30) ** 2) <= (5 / 0.65) ** 2] = 110
    for rule in SEED_RULES:
        assert _count(segment_classical_3d(vol.astype(np.float32), VolumeScale(1.0, 0.65, 0.65), "li", rule)) == 1, rule


def test_the_record_states_the_seed_rule_and_h_and_a_record_without_them_is_the_spacing_rule():
    from pipeline.classical_segment import SEED_H_PX_UNKNOWN, classical_seeding, classical_seeding_3d

    block = classical_seeding(0.65).record()
    assert (block["seeds"], block["nucleus_um"], block["h_um"], block["h_px"]) == ("h_maxima", 10.0, 1.0, pytest.approx(1.0 / 0.65))
    explicit = classical_seeding(None, seeds="h_maxima").record()        # asked for, with no pixel size: h is one pixel, and says so
    assert explicit["h_um"] is None and explicit["h_px"] == SEED_H_PX_UNKNOWN and "seeds_reason" not in explicit
    assert classical_seeding_3d(VolumeScale(1.0, 0.65, 0.65), seeds="h_maxima").record()["seeds"] == "h_maxima"
    spacing = classical_seeding(0.65, seeds="spacing").record()
    assert spacing["seeds"] == "spacing" and "h_um" not in spacing


@pytest.mark.parametrize("method", SEED_RULES)
def test_each_seed_rule_is_selected_from_argv_and_recorded(tmp_path, method):
    from pipeline.cli_args import run_options_from_argv

    opts = run_options_from_argv(_flags(tmp_path, "--classical_seeds", method))
    assert opts.classical_seeds == method and opts.classical_seeding["seeds"] == method


def test_the_seed_rule_is_part_of_the_settings_key_but_the_spacing_rule_is_the_old_record():
    from pipeline.classical_segment import classical_seeding
    from util.settings_digest import difference_phrase, settings_difference, settings_digest

    def opts(seeds=None):
        block = classical_seeding(0.202, "li", seeds or "spacing").record()
        if seeds is None:                       # a record made before the rule was a choice
            for entry in ("seeds", "h_um", "h_px"):
                block.pop(entry, None)
        return {"segmentation_method": "classical_threshold", "nuclear_token": "DAPI", "classical_seeding": block}

    assert settings_digest(opts()) == settings_digest(opts("spacing")), "an old record is the spacing rule"
    assert settings_digest(opts("h_maxima")) != settings_digest(opts())
    (key,) = settings_difference(opts(), opts("h_maxima"))
    assert difference_phrase(key) == "the classical segmenter's seed rule"


def test_changing_the_seed_rule_refuses_an_incremental_run_naming_it(tmp_path, monkeypatch, capsys):
    plate = _plate(tmp_path)
    run = (*_RUN, "--classical_foreground", "li")
    assert run_main(monkeypatch, plate, extra=(*run, "--classical_seeds", "spacing"), stand_in_overlay=False) == 0
    capsys.readouterr()
    assert run_main(monkeypatch, plate, extra=(*run, "--classical_seeds", "h_maxima", "--incremental"), stand_in_overlay=False) == 2
    assert "What differs: the classical segmenter's seed rule." in " ".join(capsys.readouterr().err.split())


def test_the_pipeline_builds_the_seeds_flag_for_a_classical_run_only():
    from services.pipeline_service import build_pipeline_args

    def argv(method, **more):
        opts = {"nuclear_token": "DAPI", "fluor_tokens": ["GFP"], "csv_prefix": "m", "filename_schema": "experiment:channel:well:fov:timepoint",
                "filename_sep": "_", "segmentation_method": method, **more}
        return build_pipeline_args(Path("process_microscopy.py"), Path("in"), Path("out"), opts)

    got = argv("classical_threshold", classical_seeds="spacing")
    assert got[got.index("--classical_seeds") + 1] == "spacing"
    assert "--classical_seeds" not in argv("classical_threshold") and "--classical_seeds" not in argv("stardist_nuclei", classical_seeds="spacing")


# ── round 5: the nucleus diameter, the pixel-size fallback, the border, what a rule declares ─────────────────────────────


def _touching_pairs(diameter_um: float, pixel_um: float, seed: int, *, size: int = 512, centres: float = 1.0):
    """``(image, pairs)``: six pairs of nuclei *diameter_um* across, *centres* diameters apart, in a field of 100 plus noise of 5 (contrast
    80, blurred by one pixel), kept clear of each other and of the border; the field the P22 review measured the seed depth on."""
    import math

    rng = np.random.default_rng(seed)
    radius = diameter_um / 2 / pixel_um
    yy, xx = np.indices((size, size))
    img = 100 + rng.normal(0, 5, (size, size))
    pairs = []
    while len(pairs) < 6:
        mid = (rng.uniform(2 * radius, size - 2 * radius), rng.uniform(2 * radius, size - 2 * radius))
        if any(math.dist(mid, other[0]) <= 5 * radius for other in pairs):
            continue
        angle, half = rng.uniform(0, math.pi), centres * diameter_um / pixel_um / 2
        pair = (mid, (mid[0] + half * math.sin(angle), mid[1] + half * math.cos(angle)),
                (mid[0] - half * math.sin(angle), mid[1] - half * math.cos(angle)))
        pairs.append(pair)
        for cy, cx in pair[1:]:
            img[(yy - cy) ** 2 + (xx - cx) ** 2 <= radius ** 2] += 80
    return ndi.gaussian_filter(img, 1).astype(np.float32), pairs, radius


def _pairs_split(labels: np.ndarray, pairs, radius: float) -> int:
    """How many pairs are two objects, and nothing else lies within three radii of the pair's middle."""
    yy, xx = np.indices(labels.shape)
    n = 0
    for mid, one, other in pairs:
        a, b = labels[int(round(one[0])), int(round(one[1]))], labels[int(round(other[0])), int(round(other[1]))]
        if a == 0 or b == 0 or a == b:
            continue
        near = (yy - mid[0]) ** 2 + (xx - mid[1]) ** 2 <= (3 * radius) ** 2
        n += not (set(np.unique(labels[near])) - {0, a, b})
    return n


def _split_over_three_fields(diameter_um: float, nucleus_um: float, centres: float = 1.0) -> int:
    total = 0
    for seed in range(3):
        img, pairs, radius = _touching_pairs(diameter_um, 0.325, seed, centres=centres)
        total += _pairs_split(segment_classical(img, 0.325, "li_otsu_switch", None, nucleus_um), pairs, radius)
    return total


def test_the_depth_of_the_dip_scales_with_the_nucleus_diameter_the_run_is_told():
    """D1: ``h = 0.2 x D / 2``. 5 um nuclei touching at their edges (18 pairs in three fields): the 10 um default (h = 1 um) separates
    none, a run told its nuclei are 5 um across (h = 0.5 um) separates 16 (8 of 18 at 0.9 diameters, none at the default). Pairs of
    12 um are separated by both: the setting does not disturb a nucleus the default suits. A depth that ignored D would give the
    default's 0 for D = 5. (The default once separated 6 at one diameter and 6 at 0.9, every one of them a pair whose two peaks were
    exactly equal, which kept two seeds whatever the dip; ``_join_equal_tops``.)"""
    assert _split_over_three_fields(5, 10.0) == 0
    assert _split_over_three_fields(5, 5.0) == 16
    assert _split_over_three_fields(5, 5.0, 0.9) == 8 and _split_over_three_fields(5, 10.0, 0.9) == 0
    assert _split_over_three_fields(12, 10.0) == 18 == _split_over_three_fields(12, 5.0)


def test_the_record_states_the_nucleus_diameter_and_the_depth_it_gives():
    from pipeline.classical_segment import DEFAULT_NUCLEUS_UM, SEED_H_FRACTION, classical_seeding, seed_h_um

    assert (DEFAULT_NUCLEUS_UM, SEED_H_FRACTION, seed_h_um(10.0)) == (10.0, 0.2, 1.0), "10 um is the 1 um every earlier measurement used"
    block = classical_seeding(0.325, nucleus_um=5.0).record()
    assert (block["nucleus_um"], block["h_um"], block["h_px"]) == (5.0, 0.5, pytest.approx(0.5 / 0.325))
    assert "nucleus_um" not in classical_seeding(0.325, seeds="spacing", nucleus_um=5.0).record(), "the spacing rule does not read it"
    for bad in (0.0, -1.0, float("nan"), float("inf")):
        with pytest.raises(ValueError, match="expected nucleus diameter must be a positive number of micrometres"):
            classical_seeding(0.325, nucleus_um=bad)


def test_the_nucleus_diameter_is_a_command_line_option_and_a_bad_one_is_refused(tmp_path, capsys):
    from pipeline.cli_args import build_parser, run_options_from_argv

    action = next(a for a in build_parser()._actions if "--expected_nucleus_um" in a.option_strings)
    assert action.default == 10.0
    from tests.test_classical_seeding_follows_pixel_size import _plate as plate_with_record
    from tests.test_zstack_volume import _record

    flags = ["--input_dir", str(plate_with_record(tmp_path, _record(step=1.0, pixel=0.325, planes=1)) / "in"),
             "--segmentation_method", "classical_threshold"]
    opts = run_options_from_argv([*flags, "--expected_nucleus_um", "5"])
    assert opts.expected_nucleus_um == 5.0 and opts.classical_seeding["h_um"] == 0.5 and opts.classical_seeding["nucleus_um"] == 5.0
    for bad in ("0", "-2", "wide", "nan"):
        assert run_options_from_argv([*flags, "--expected_nucleus_um", bad]) is None, bad
    assert "is not a length above zero" in capsys.readouterr().err


def test_a_run_without_a_pixel_size_is_seeded_by_spacing_by_default_and_says_so(caplog):
    """D2: a depth in micrometres cannot be scaled without a pixel size and over-segments, so the default falls back to ``spacing`` and the
    record says why. Asking for ``h_maxima`` anyway keeps a depth of one pixel, and the log says that."""
    import logging
    from tests._real_state import pipeline_args
    from tempfile import TemporaryDirectory

    from pipeline.classical_segment import SEED_H_PX_UNKNOWN, classical_seeding
    from pipeline.zstack_volume import run_classical_seeding

    default = classical_seeding(None).record()
    assert (default["seeds"], default.get("seeds_reason")) == ("spacing", "no pixel size") and "h_um" not in default
    assert "seeds_reason" not in classical_seeding(0.65).record() and classical_seeding(0.65).seeds == "h_maxima"
    explicit = classical_seeding(None, seeds="h_maxima").record()
    assert explicit["seeds"] == "h_maxima" and "seeds_reason" not in explicit and explicit["h_px"] == SEED_H_PX_UNKNOWN

    from tests.test_classical_seeding_follows_pixel_size import _nuclei

    img = _nuclei().astype(np.float32)              # two textured nuclei: Otsu cuts them, spacing finds 27 objects, one pixel's depth 16
    assert np.array_equal(segment_classical(img), segment_classical(img, None, DEFAULT_FOREGROUND, "spacing"))
    assert _count(segment_classical(img)) == 27 and _count(segment_classical(img, None, DEFAULT_FOREGROUND, "h_maxima")) == 16

    log = logging.getLogger("t_run_classical_seeding")
    with TemporaryDirectory() as folder, caplog.at_level(logging.INFO, logger=log.name):
        args = pipeline_args(segmentation_method="classical_threshold", pixel_size_um=None, z_step_um=None)
        run_classical_seeding(args, folder, None, log)
        assert args.classical_seeding["seeds"] == "spacing" and args.classical_seeding["seeds_reason"] == "no pixel size"
        assert "the pixel size is not stated, so touching nuclei are split by minimum spacing (5 pixels), as a depth in micrometres cannot be scaled" in caplog.text
        caplog.clear()
        run_classical_seeding(pipeline_args(segmentation_method="classical_threshold", pixel_size_um=None, z_step_um=None,
                                        classical_seeds="h_maxima"), folder, None, log)
        assert "uses a depth of 1 pixel, not one scaled to the nucleus diameter" in caplog.text
        caplog.clear()
        run_classical_seeding(pipeline_args(segmentation_method="classical_threshold", pixel_size_um=0.65, z_step_um=None), folder, None, log)
        assert caplog.text == ""


def _border_field() -> np.ndarray:
    """Four 13 um discs at 0.65 um pixels (the spacing rule's border band is 8 um = 12 pixels): one cut by the top edge, one in the middle,
    one cut by the left edge and one only touching the right; and a small one (3 um) lying wholly inside the top band."""
    yy, xx = np.indices((200, 200))
    img = np.full((200, 200), 10.0)
    for cy, cx, r in ((5, 100, 20), (100, 100, 20), (100, 8, 20), (60, 180, 20), (6, 40, 5)):
        img[(yy - cy) ** 2 + (xx - cx) ** 2 <= r ** 2] = 110
    return (ndi.gaussian_filter(img, 1) + np.random.default_rng(0).normal(0, 1, img.shape)).astype(np.float32)


@pytest.mark.parametrize("rule", SEED_RULES)
def test_the_border_is_handled_as_the_spacing_rule_always_did(rule):
    """D3, as measured (the decision assumed a border-cut nucleus is left unlabelled; it is not): ``peak_local_max`` with ``labels``
    zeroes the 12-pixel band along the edge and seeds what is left, so a nucleus cut by the border still gets an object (at the inner
    edge of the band), and only an object lying wholly in the band gets none. Both rules do this, in 2-D: the four large discs are
    four objects and the small one in the band is none. A rule that searched the whole map would find the small one (5 objects)."""
    labels = segment_classical(_border_field(), 0.65, "li", rule)
    assert [int(labels[c]) > 0 for c in ((5, 100), (100, 100), (100, 8), (60, 180))] == [True] * 4, "a nucleus cut by the border is found"
    assert labels[6, 40] == 0, "an object wholly inside the band is not"
    assert _count(labels) == 4


def test_the_border_band_is_the_spacing_bands_in_pixels_with_and_without_a_pixel_size():
    img = _border_field()
    for pixel, small in ((0.65, (6, 40)),):
        assert segment_classical(img, pixel, "li", "h_maxima")[small] == 0
    # no pixel size: the band is 5 pixels (PEAK_MIN_DISTANCE_PX), so the small disc (radius 5, centre 6) now reaches outside it
    assert segment_classical(img, None, "li", "h_maxima")[6, 40] > 0 and segment_classical(img, None, "li", "spacing")[6, 40] > 0


def test_the_default_rule_on_the_two_nucleus_field_the_switch_sends_to_otsu():
    """S2: the foreground switch is a threshold set inside a gap, and this fixture is in it. Two 26 um nuclei in a 300 x 420 frame: Li's
    foreground covers 0.21 of it (no pixel size, so unsmoothed; 0.23 smoothed at 0.202 um), just over the switch's 0.2, so the default
    cuts it with Otsu's threshold and, seeded by 5 pixels, finds 27 objects where Li's cut finds 6."""
    from pipeline.classical_segment import _li
    from tests.test_classical_seeding_follows_pixel_size import _nuclei

    img = _nuclei().astype(np.float32)
    covered = float(_li(img).mean())
    assert FOREGROUND_SWITCH_FRACTION < covered < 0.22, covered
    assert _count(segment_classical(img, None, "li", "spacing")) == 6
    assert _count(segment_classical(img, None, DEFAULT_FOREGROUND, "spacing")) == 27 == _count(segment_classical(img, None, "otsu", "spacing"))


def test_every_rule_declares_its_record_entries_and_what_of_them_keys_the_run():
    from pipeline.classical_segment import SeedMethod, classical_seeding

    for name, rule in SEED_METHODS.items():
        assert isinstance(rule, SeedMethod) and rule.volume_peak_key
        block = classical_seeding(0.325, seeds=name).record()
        declared = set(rule.record(classical_seeding(0.325, seeds=name)))
        assert declared == set(rule.record_entries) and set(rule.keyed) <= declared, name
        assert declared <= set(block) and ("seeds", name) in block.items()
    assert SEED_METHODS["h_maxima"].keyed == ("h_um",) and SEED_METHODS["spacing"].keyed == ()


def test_the_settings_key_reads_what_a_rule_keys_from_the_registry(monkeypatch):
    """S3/S4: ``util.settings_digest`` names no rule. A rule added to the registry with a keyed entry is keyed on it, and not on an entry
    it declares but does not key; and the digest of the shipped ``h_maxima`` changes with the depth (so with the nucleus diameter)."""
    from pipeline.classical_segment import SeedMethod, classical_seeding
    from util.settings_digest import settings_difference, settings_digest

    def opts(seeding):
        return {"segmentation_method": "classical_threshold", "nuclear_token": "DAPI", "classical_seeding": seeding.record()}

    five, ten = opts(classical_seeding(0.325, "li", nucleus_um=5.0)), opts(classical_seeding(0.325, "li", nucleus_um=10.0))
    assert settings_digest(five) != settings_digest(ten)
    (key,) = settings_difference(five, ten)
    assert key == "classical_seeds"

    monkeypatch.setitem(SEED_METHODS, "ridge", SeedMethod(
        SEED_METHODS["spacing"].place, volume_peak_key="classical_3d_spacing", record=lambda s: {"gain": 1, "note": "x"},
        record_entries=("gain", "note"), keyed=("gain",)))

    def ridge(gain, note):
        block = classical_seeding(0.325, "li", "spacing").record() | {"seeds": "ridge", "gain": gain, "note": note}
        return {"segmentation_method": "classical_threshold", "nuclear_token": "DAPI", "classical_seeding": block}

    assert settings_digest(ridge(1, "a")) != settings_digest(ridge(2, "a")), "a keyed entry of a registered rule keys the run"
    assert settings_digest(ridge(1, "a")) == settings_digest(ridge(1, "b")), "a declared entry that is not keyed does not"


def test_the_settings_digest_names_no_seed_rule_and_no_rule_entry():
    """The digest module states no rule or entry of one: the registry does. (A literal ``"h_um"`` there is the hand list again.)"""
    tree = parse_source(Path(classical_segment.__file__).parents[1] / "util" / "settings_digest.py")
    strings = {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)}
    assert not {"h_um", "h_px", "h_maxima", "nucleus_um"} & strings, sorted({"h_um", "h_px", "h_maxima", "nucleus_um"} & strings)


def test_otsu_shares_the_key_of_a_record_with_no_threshold_entry(tmp_path):
    """B3: Otsu is what every earlier record was made with, so asking for it states nothing new: ``--classical_foreground otsu
    --classical_seeds spacing`` has the digest of a record with neither entry (the Otsu build's), and a Li run does not."""
    from pipeline.cli_args import run_options_from_argv
    from util.settings_digest import settings_difference, settings_digest

    (tmp_path / "in").mkdir()
    flags = ["--input_dir", str(tmp_path / "in"), "--segmentation_method", "classical_threshold", "--classical_seeds", "spacing"]
    explicit = vars(run_options_from_argv([*flags, "--classical_foreground", "otsu"]))
    era = {**explicit, "classical_seeding": {k: v for k, v in explicit["classical_seeding"].items() if k not in ("threshold", "seeds")}}
    assert settings_digest(explicit) == settings_digest(era) and settings_difference(explicit, era) == []
    li = vars(run_options_from_argv([*flags, "--classical_foreground", "li"]))
    assert settings_digest(li) != settings_digest(era)


# ── round 6: the h_maxima rule only ever adds splits ─────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("pixel", [0.4, 0.65])
@pytest.mark.parametrize("rule", SEED_RULES)
def test_a_nucleus_cut_by_the_border_that_reaches_less_than_h_past_the_band_is_labelled(pixel, rule):
    """A 13 um nucleus cut by the top edge whose far side reaches only 0.5 to 2 pixels (under h = 1 um, 1.5 to 2.5 pixels) past the
    spacing rule's 8 um border band: the part left to search has no h-maximum, and the crop alone left it unlabelled while ``spacing``
    seeds it. A nucleus in the middle is there to show the field is otherwise ordinary."""
    radius, band = 6.5 / pixel, round(8 / pixel)
    yy, xx = np.indices((200, 200))
    for reach in (0.5, 1.0, 2.0):
        cy = int(round(band - radius + reach))
        img = 100 + np.random.default_rng(1).normal(0, 5, (200, 200))
        img[(yy - cy) ** 2 + (xx - 100) ** 2 <= radius ** 2] += 80
        img[(yy - 120) ** 2 + (xx - 100) ** 2 <= radius ** 2] += 80
        labels = segment_classical(ndi.gaussian_filter(img, 1).astype(np.float32), pixel, "li", rule)
        assert labels[max(cy, 0):max(cy, 0) + 3, 100].max() > 0, f"{rule} at {pixel} um, reach {reach}: the border nucleus has no object"
        assert labels[120, 100] > 0


@pytest.mark.parametrize("rule", SEED_RULES)
def test_a_lone_object_smaller_than_h_is_labelled_in_a_plane(rule):
    """A 3.2 um object at 0.4 um pixels with a nucleus told to be 30 um across (h = 3 um): it has no dip as deep as h, so it is one
    object, not none."""
    y, x = np.ogrid[:300, :300]
    img = np.full((300, 300), 10.0)
    img[(y - 150) ** 2 + (x - 150) ** 2 <= 30 ** 2] = 200
    img[(y - 60) ** 2 + (x - 60) ** 2 <= 4 ** 2] = 200
    img = img + np.random.default_rng(0).normal(0, 3, img.shape)
    labels = segment_classical(img.astype(np.float32), 0.4, "li", rule, 30.0)
    assert labels[60, 60] > 0 and labels[150, 150] > 0 and _count(labels) == 2


def test_a_lone_object_smaller_than_h_is_labelled_in_a_volume():
    """A 1.2 um ball (its distance never reaches h = 1 um) beside a 6 um one."""
    z, y, x = np.indices((20, 60, 60))
    vol = np.full(z.shape, 10.0)
    for cx, radius in ((15, 0.6), (40, 3.0)):
        vol[((z - 10) * 0.5) ** 2 + ((y - 30) * 0.4) ** 2 + ((x - cx) * 0.4) ** 2 <= radius ** 2] = 200
    labels = segment_classical_3d(vol.astype(np.float32), VolumeScale(0.5, 0.4, 0.4), "li", "h_maxima")
    assert labels[10, 30, 15] > 0 and labels[10, 30, 40] > 0 and _count(labels) == 2
