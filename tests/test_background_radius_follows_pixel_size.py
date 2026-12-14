"""The default background radius of ``robust_mesh`` is 60 µm in pixels when the pixel size is known (ruling Q129).

A fixed 100 px is 65 µm at 0.65 µm per pixel and 20 µm at 0.202, where its 6.7 µm mesh tile is smaller than a CHO cell and
cost two of ten matched cells on the public CHO stack. The radius a person types is never touched; the radius used, and whether
it was scaled, is in the sidecar; and the settings key follows the radius used, so an incremental run that would scale to
another radius is refused naming it.
"""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from analyze import qc_controls
from pipeline.background import DEFAULT_BACKGROUND_RADIUS_PX, default_background_radius
from pipeline.zstack_volume import resolve_background_radius
from tests._pipeline_plate import run_main
from tests.test_classical_seeding_follows_pixel_size import _RUN as _CLASSICAL, _plate
from tests.test_zstack_volume import _record
from util.acquisition_record import write_record

_RUN = (*_CLASSICAL, "--background", "robust_mesh")      # the harness's own default is --background none


@pytest.mark.parametrize("method, pixel, want", [
    ("robust_mesh", 0.202, (297, 60.0)),
    ("robust_mesh", 0.325, (185, 60.0)),
    ("robust_mesh", 0.65, (92, 60.0)),
    ("robust_mesh", None, (100, None)),
    ("robust_mesh", 0, (100, None)),
    ("robust_mesh", float("nan"), (100, None)),
    ("sliding_disk", 0.202, (100, None)),
    ("top_hat", 0.202, (100, None)),
    ("fft_bandpass", 0.202, (100, None)),
])
def test_the_default_radius_is_scaled_only_for_robust_mesh_and_only_with_a_pixel_size(method, pixel, want):
    assert DEFAULT_BACKGROUND_RADIUS_PX == 100
    assert default_background_radius(method, pixel) == want


def _args(**over):
    base = dict(background="robust_mesh", tophat_radius_nir=None, tophat_radius_fluor=None, pixel_size_um=0.202, z_step_um=None)
    return SimpleNamespace(**{**base, **over})


def test_a_radius_nobody_typed_is_filled_in_and_a_typed_one_is_kept(tmp_path):
    args = _args(tophat_radius_fluor=40)
    block = resolve_background_radius(args, tmp_path)
    assert (args.tophat_radius_nir, args.tophat_radius_fluor) == (297, 40)
    assert block["nir"] == {"radius_px": 297, "source": "scaled", "radius_um": 60.0}
    assert block["fluor"] == {"radius_px": 40, "source": "typed", "radius_um": None}
    assert args.background_radius is block and block["pixel_size_um"] == 0.202


def test_with_no_pixel_size_the_default_is_a_hundred_pixels(tmp_path):
    args = _args(pixel_size_um=None)
    block = resolve_background_radius(args, tmp_path)
    assert (args.tophat_radius_nir, args.tophat_radius_fluor) == (100, 100)
    assert block["nir"] == {"radius_px": 100, "source": "default", "radius_um": None}


def test_the_form_says_what_a_blank_box_runs_with():
    assert qc_controls.radius_hint("robust_mesh", 0.202) == "60 µm (297 px)"
    assert qc_controls.radius_hint("robust_mesh", None) == "100 px"
    assert qc_controls.radius_hint("sliding_disk", 0.202) == "100 px"


def _info(plate):
    return json.loads((plate / "out" / "pipeline_info.json").read_text())


def test_a_run_scales_the_radius_with_the_records_pixel_size_and_records_it(tmp_path, monkeypatch):
    plate = _plate(tmp_path, _record(step=1.0, pixel=0.202, planes=1))
    assert run_main(monkeypatch, plate, extra=_RUN, stand_in_overlay=False) == 0
    info = _info(plate)
    assert info["background_radius"]["nir"] == {"radius_px": 297, "source": "scaled", "radius_um": 60.0}
    assert info["execution_options"]["tophat_radius_nir"] == info["execution_options"]["tophat_radius_fluor"] == 297
    assert info["qc_options"]["background"] == "robust_mesh"


def test_a_typed_radius_is_used_as_typed_whatever_the_pixel_size(tmp_path, monkeypatch):
    plate = _plate(tmp_path, _record(step=1.0, pixel=0.202, planes=1))
    assert run_main(monkeypatch, plate, extra=(*_RUN, "--tophat_radius_nir", "100", "--tophat_radius_fluor", "100"),
                    stand_in_overlay=False) == 0
    block = _info(plate)["background_radius"]
    assert block["nir"] == {"radius_px": 100, "source": "typed", "radius_um": None}
    assert block["fluor"]["radius_px"] == 100


def test_an_incremental_run_whose_scaled_radius_differs_is_refused_naming_the_radius_not_a_flag(tmp_path, monkeypatch, capsys):
    plate = _plate(tmp_path, _record(step=1.0, pixel=0.202, planes=1))
    assert run_main(monkeypatch, plate, extra=_RUN, stand_in_overlay=False) == 0
    write_record(plate, _record(step=1.0, pixel=0.65, planes=1))
    capsys.readouterr()
    assert run_main(monkeypatch, plate, extra=(*_RUN, "--incremental"), stand_in_overlay=False) == 2
    err = " ".join(capsys.readouterr().err.split())
    differs = err[err.index("What differs:"):]            # the usage line above it lists every flag
    assert differs.count("the background radius (it follows the pixel size)") == 1, "both radii are one item"
    assert "--tophat_radius" not in differs, "a flag nobody typed is not named"
    assert _info(plate)["background_radius"]["nir"]["radius_px"] == 297, "the refused run wrote nothing"


def test_the_form_leaves_the_radius_blank_and_shows_what_blank_runs_with(qtbot, tmp_path):
    from analyze.tab import AnalyzeTab

    tab = AnalyzeTab()
    qtbot.addWidget(tab)
    assert tab._background_cb.value() == "robust_mesh"
    opts = tab.collect_spec()["opts"]
    assert (opts["tophat_radius_nir"], opts["tophat_radius_fluor"]) == ("", "")
    assert tab._tophat_radius_nir_edit.placeholderText() == "100 px"
    plate = _plate(tmp_path, _record(step=1.0, pixel=0.202, planes=1))
    tab._input_edit.setText(str(plate / "in"))
    tab.settle_folder_banners()                 # what the field's settle timer runs: the record is read there
    assert tab._tophat_radius_nir_edit.placeholderText() == tab._tophat_radius_fluor_edit.placeholderText() == "60 µm (297 px)"
    tab._background_cb.setValue("sliding_disk")
    assert tab._tophat_radius_nir_edit.placeholderText() == "100 px"
    tab._background_cb.setValue("robust_mesh")
    tab._tophat_radius_nir_edit.setText("150")
    assert tab.collect_spec()["opts"]["tophat_radius_nir"] == "150"      # a typed radius is what the run is sent


def _radius_a_run_resolves(tab, plate) -> int:
    """The pixel radius ``resolve_background_radius`` settles for the options the form would send now (a blank box is absent)."""
    opts = tab.collect_spec()["opts"]
    args = SimpleNamespace(
        background=opts["background"], z_handling=opts["z_handling"],
        pixel_size_um=opts.get("pixel_size_um") or None, z_step_um=opts.get("z_step_um") or None,
        tophat_radius_nir=opts["tophat_radius_nir"] or None, tophat_radius_fluor=opts["tophat_radius_fluor"] or None)
    resolve_background_radius(args, plate / "in")
    assert args.tophat_radius_nir == args.tophat_radius_fluor
    return args.tophat_radius_nir


def test_the_radius_hint_follows_the_handling_and_the_pixel_size_and_is_what_the_run_resolves(qtbot, tmp_path):
    """The box shows the radius the run will use after every control it depends on changes, not only the method and the input."""
    import re

    from analyze.tab import AnalyzeTab

    tab = AnalyzeTab()
    qtbot.addWidget(tab)
    plate = _plate(tmp_path, _record(step=1.0, pixel=0.202, planes=1))
    tab._input_edit.setText(str(plate / "in"))
    tab.settle_folder_banners()                 # what the field's settle timer runs: the record is read there

    def shown() -> tuple[str, int]:
        text = tab._tophat_radius_nir_edit.placeholderText()
        assert text == tab._tophat_radius_fluor_edit.placeholderText()
        return text, int(re.search(r"\((\d+) px\)", text).group(1))

    assert shown() == ("60 µm (297 px)", 297) and _radius_a_run_resolves(tab, plate) == 297
    handling = tab._z_handling_combo
    handling.setCurrentIndex(handling.findData("volume"))
    tab._z_pixel_size_um_edit.setText("0.5")
    assert shown() == ("60 µm (120 px)", 120) and _radius_a_run_resolves(tab, plate) == 120
    handling.setCurrentIndex(handling.findData("plane"))
    assert shown() == ("60 µm (297 px)", 297) and _radius_a_run_resolves(tab, plate) == 297


def test_a_typed_radius_that_differs_is_still_named_by_its_flag_and_a_changed_pixel_size_flag_absorbs_a_scaled_one(tmp_path):
    from util.settings_digest import difference_phrases, settings_difference

    def opts(radius, source, pixel=None):
        block = {n: {"radius_px": radius, "source": source, "radius_um": 60.0 if source == "scaled" else None}
                 for n in ("nir", "fluor")}
        return {"background": "robust_mesh", "tophat_radius_nir": radius, "tophat_radius_fluor": radius,
                "pixel_size_um": pixel, "background_radius": block}

    typed_a, typed_b = opts(100, "typed"), opts(120, "typed")
    keys = settings_difference(typed_a, typed_b)
    assert difference_phrases(keys, typed_a, typed_b) == ["--tophat_radius_fluor", "--tophat_radius_nir"]
    scaled_a, scaled_b = opts(297, "scaled"), opts(92, "scaled")
    keys = settings_difference(scaled_a, scaled_b)
    assert difference_phrases(keys, scaled_a, scaled_b) == ["the background radius (it follows the pixel size)"]
    # the pixel size is itself a flag that differs (a whole-volume run): it is the whole story
    volume_a, volume_b = opts(297, "scaled", pixel=0.202), opts(92, "scaled", pixel=0.65)
    keys = settings_difference(volume_a, volume_b)
    assert difference_phrases(keys, volume_a, volume_b) == ["--pixel_size_um"]
    # a radius typed on one side only is a flag somebody gave
    mixed = settings_difference(typed_a, scaled_b)
    assert difference_phrases(mixed, typed_a, scaled_b) == ["--tophat_radius_fluor", "--tophat_radius_nir"]


def test_loading_a_run_whose_radius_was_scaled_leaves_the_boxes_blank_and_a_typed_one_is_filled(qtbot, tmp_path):
    from analyze.tab import AnalyzeTab

    def info(source):
        block = {c: {"radius_px": 297, "source": source, "radius_um": 60.0 if source == "scaled" else None}
                 for c in ("nir", "fluor")}
        return {"execution_options": {"background": "robust_mesh", "tophat_radius_nir": 297, "tophat_radius_fluor": 297,
                                      "background_radius": block},
                "background_radius": block}

    tab = AnalyzeTab()
    qtbot.addWidget(tab)
    tab._tophat_radius_nir_edit.setText("150")                  # something to be replaced
    tab._apply_pipeline_info(info("scaled"))
    assert tab._tophat_radius_nir_edit.text() == tab._tophat_radius_fluor_edit.text() == ""
    assert tab.collect_spec()["opts"]["tophat_radius_nir"] == "", "scaled again by the run, not pinned to 297"
    tab._apply_pipeline_info(info("typed"))
    assert tab._tophat_radius_nir_edit.text() == tab._tophat_radius_fluor_edit.text() == "297"
    assert tab.collect_spec()["opts"]["tophat_radius_nir"] == "297"


def _radius_log_line(caplog) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.getMessage().startswith("Background radius")]


@pytest.mark.parametrize("pixel, extra, want", [
    (0.202, (), "Background radius : segmentation channel 297 px (60 µm scaled with the pixel size 0.202 µm); "
                "other channels 297 px (60 µm scaled with the pixel size 0.202 µm)"),
    (0.202, ("--tophat_radius_nir", "150"), "Background radius : segmentation channel 150 px (typed); "
                                            "other channels 297 px (60 µm scaled with the pixel size 0.202 µm)"),
    (0.202, ("--background", "sliding_disk"),
     "Background radius : segmentation channel 100 px (the default; only Robust local mesh scales with the pixel size); "
     "other channels 100 px (the default; only Robust local mesh scales with the pixel size)"),
    (None, (), "Background radius : segmentation channel 100 px (default, no pixel size recorded); "
               "other channels 100 px (default, no pixel size recorded)"),
])
def test_the_run_log_states_the_settled_radius_and_where_it_came_from(tmp_path, monkeypatch, caplog, pixel, extra, want):
    import logging

    caplog.set_level(logging.INFO)
    plate = _plate(tmp_path, _record(step=1.0, pixel=pixel, planes=1) if pixel else None)
    assert run_main(monkeypatch, plate, extra=(*_RUN, *extra), stand_in_overlay=False) == 0
    assert _radius_log_line(caplog) == [want]


def _what_differs(capsys) -> str:
    err = " ".join(capsys.readouterr().err.split())
    return err[err.index("What differs:"):]


def test_a_record_that_appears_between_two_runs_is_the_pixel_size_not_a_flag_nobody_typed(tmp_path, monkeypatch, capsys):
    """Run 1 had no pixel size (the 100 px default); the record then states one, so run 2 scales the radius: refused, and the
    sentence names the pixel size and the radius that follows it, never --tophat_radius_*."""
    plate = _plate(tmp_path, None)
    assert run_main(monkeypatch, plate, extra=_RUN, stand_in_overlay=False) == 0
    assert _info(plate)["background_radius"]["nir"]["source"] == "default"
    write_record(plate, _record(step=1.0, pixel=0.202, planes=1))
    capsys.readouterr()
    assert run_main(monkeypatch, plate, extra=(*_RUN, "--incremental"), stand_in_overlay=False) == 2
    differs = _what_differs(capsys)
    assert "the background radius (it follows the pixel size)" in differs
    assert "--tophat_radius" not in differs


def test_a_typed_pixel_size_absorbs_the_radius_it_scales(tmp_path, monkeypatch, capsys):
    plate = _plate(tmp_path, None)
    assert run_main(monkeypatch, plate, extra=_RUN, stand_in_overlay=False) == 0
    capsys.readouterr()
    assert run_main(monkeypatch, plate, extra=(*_RUN, "--pixel_size_um", "0.5", "--incremental"), stand_in_overlay=False) == 2
    differs = _what_differs(capsys)
    assert "--pixel_size_um" in differs
    assert "--tophat_radius" not in differs and "background radius" not in differs


def test_a_radius_with_no_block_is_untyped_only_at_the_default(tmp_path):
    from util.settings_digest import difference_phrases, settings_difference

    def opts(radius, source=None):
        out = {"background": "robust_mesh", "tophat_radius_nir": radius, "tophat_radius_fluor": radius, "pixel_size_um": None}
        if source:
            out["background_radius"] = {c: {"radius_px": radius, "source": source, "radius_um": 60.0} for c in ("nir", "fluor")}
        return out

    before, after = opts(100), opts(297, "scaled")          # an earlier build's sidecar at the 100 px default, then a scaled run
    assert difference_phrases(settings_difference(before, after), before, after) == [
        "the background radius (it follows the pixel size)"]
    before, after = opts(150), opts(297, "scaled")          # 150 was somebody's number
    assert difference_phrases(settings_difference(before, after), before, after) == [
        "--tophat_radius_fluor", "--tophat_radius_nir"]
