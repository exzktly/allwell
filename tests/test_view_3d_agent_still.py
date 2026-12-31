"""``agent.volume_image`` (``review/features/view_3d/_agent_still.py``) without OpenGL: what it hands to the drawing, says and refuses.

The process that draws is a stand-in here, which answers with a picture made of what it was given. The real canvas, through the real
worker, is ``tests/test_view_3d_gl.py`` (GL lane). The stacks are ``tests/fixtures/smfish_dataset.py``'s: seven raw planes, plane *k*
from ``100 k`` plus the frame's own number, and labels on the unevenly spaced planes 1, 2, 4 and 7 that the run measured.
"""

from __future__ import annotations

import base64
import io
import json
import sys

import numpy as np
import pytest
from PIL import Image

pytest.importorskip("PySide6")

from agent.protocol import METHODS, Refused, encode_result, read_params  # noqa: E402
from review.features.image_browser.review_image import display_view  # noqa: E402, F401 (it gives the stack's services their functions)
from review.features.view_3d import _agent_still, controller  # noqa: E402
from review.features.view_3d import probe_compute as pc  # noqa: E402
from tests.fixtures import smfish_dataset as plate  # noqa: E402
from tests.fixtures.smfish_dataset import build_smfish_dataset, extra_of  # noqa: E402
from tests.test_agent_smfish_image import opened  # noqa: E402

FRAME = {"well": "B02", "fov": "2", "timepoint_h": 48, "channel": "cy3"}
OK = pc.GlVerdict(True, "ok", "", version="4.5", renderer="a card", max_3d=2048)
#: Keeps what it was given beside this test, and draws a picture of one color.
STAND_IN = """
import pathlib, shutil, sys
import numpy as np
folder = pathlib.Path(sys.argv[-1])
shutil.copy(folder / "field.npz", {given!r})
np.save(folder / "picture.npy", np.full((30, 40, 4), (10, 200, 30, 255), np.uint8))
"""


@pytest.fixture
def drawing(monkeypatch, tmp_path):
    """The graphics check passes and the stand-in draws; ``drawing()`` is what it was given."""
    given = tmp_path / "given.npz"
    script = tmp_path / "stand_in.py"
    script.write_text(STAND_IN.format(given=str(given)))
    monkeypatch.setattr(controller, "run_probe", lambda **_kw: OK)
    monkeypatch.setattr(_agent_still, "still_argv", lambda folder: [sys.executable, str(script), str(folder)])

    def held():
        with np.load(given) as f:
            return {name: f[name] for name in f.files}
    held.script = script
    return held


def ask(ctx, **asked):
    got = json.loads(encode_result(1, ctx.features.query(
        "agent.volume_image", ctx, read_params(METHODS["volume_image"], {**FRAME, **asked}))))["result"]
    return np.asarray(Image.open(io.BytesIO(base64.b64decode(got["png"])))), got["drawn"]


def refused(ctx, **asked) -> str:
    with pytest.raises(Refused) as caught:
        ask(ctx, **asked)
    return str(caught.value)


@pytest.fixture
def ctx(qtbot, tmp_path):
    return opened(qtbot, build_smfish_dataset(tmp_path / "plate", volume=True))


def test_the_field_asked_for_is_drawn_as_the_window_would_draw_it(ctx, drawing):
    from review.data.dataset_dims import dataset_scale
    from review.features.view_3d import volume_compute as vc
    from ui import theme

    picture, drawn = ask(ctx, show="masks", stretch=4, azimuth=-75, elevation=12.5)
    given, own = drawing(), extra_of("B02", "2", 48, "cy3")
    assert picture.shape == (30, 40, 3) and (picture == (10, 200, 30)).all() and drawn["size_px"] == [40, 30]
    assert np.array_equal(given["image"], plate.input_of("B02", "2", 48, "cy3"))
    assert given["clim"].tolist() == [100 + own, 700 + 59 + own] == list(drawn["window"].values())
    # The surfaces are on the planes the run measured: 1 to 7, and none beyond the first or last.
    assert sorted(set(given["face_label"].tolist())) == [1, 2, 3] and drawn["cells_drawn"] == 3 and drawn["planes"] == 7
    assert given["scale"].tolist() == pytest.approx(vc.voxel_scale(*dataset_scale(ctx), 1, 4))
    assert given["scale"].tolist() != pytest.approx(vc.voxel_scale(*dataset_scale(ctx), 1, 1))
    assert (given["angle"].tolist(), str(given["show"]), str(given["cell_colour"])) == (
        [-75, 12.5], "masks", theme.Colors.cell_outline)
    assert drawn["angle"] == {"azimuth": -75, "elevation": 12.5} and drawn["drawn_by"] == "a card"
    assert vc.HONEST in drawn["notes"] and vc.scale_line(*dataset_scale(ctx), 4) in drawn["notes"]


def test_the_brightness_window_is_the_one_asked_for_else_the_channel_s_saved_one(ctx, drawing):
    ctx.state.image_view.set_lut("cy3", 150, 400)
    ask(ctx)
    assert drawing()["clim"].tolist() == [150, 400]
    _picture, drawn = ask(ctx, window_low=200, window_high=300)
    assert drawing()["clim"].tolist() == [200, 300] == list(drawn["window"].values())
    assert ctx.state.image_view.get_lut("cy3") == (150, 400)
    for asked in ({"window_low": 5}, {"window_high": 5}, {"window_low": 5, "window_high": 5}):
        assert "together" in refused(ctx, **asked)


def test_the_view_s_own_settings_are_left_alone_and_the_check_runs_once(ctx, drawing, monkeypatch):
    runs = []
    monkeypatch.setattr(controller, "run_probe", lambda **kw: runs.append(kw) or OK)
    ask(ctx, show="image", stretch=8)
    _picture, drawn = ask(ctx)
    held = ctx.state.view_3d
    assert (held.show, held.stretch, held.window) == ("both", 1, None) and len(runs) == 1
    assert (drawn["show"], drawn["stretch"], drawn["angle"]) == ("both", 1, {"azimuth": 30, "elevation": 30})


def test_the_cells_left_out_by_the_dataset_s_rules_are_not_drawn(ctx, drawing, monkeypatch):
    from review.features.image_browser.review_image import _side_views_page

    monkeypatch.setattr(_side_views_page, "review_build_include_map", lambda *_a: {1: True, 2: False, 3: True})
    _picture, drawn = ask(ctx)
    assert sorted(set(drawing()["face_label"].tolist())) == [1, 3] and drawn["cells_drawn"] == 2


def test_a_stack_run_without_whole_volume_masks_is_drawn_and_says_so(qtbot, tmp_path, drawing):
    from review.features.view_3d import volume_compute as vc

    ctx = opened(qtbot, build_smfish_dataset(tmp_path / "plate", stacks=True))
    _picture, drawn = ask(ctx)
    assert "faces" not in drawing() and drawn["cells_drawn"] is None
    assert vc.masks_missing_line(vc.WHY_NONE) in drawn["notes"]


def test_a_dataset_without_stacks_is_refused(qtbot, tmp_path, monkeypatch):
    monkeypatch.setattr(controller, "run_probe", lambda **_kw: pytest.fail("the check ran"))
    ctx = opened(qtbot, build_smfish_dataset(tmp_path / "plate"))
    assert "cy3 has no Z stack for B02, field 2, 48 h" in refused(ctx)
    assert "B02" in refused(ctx, well="Z9")


def test_planes_kept_unevenly_are_refused_in_the_window_s_words(ctx, drawing, monkeypatch):
    monkeypatch.setattr(_agent_still, "source_planes", lambda _ctx: ((0, 1, 3, 6), 7))
    assert "its planes were kept unevenly" in refused(ctx)


def test_a_computer_without_opengl_is_refused_with_the_check_s_reason(ctx, monkeypatch):
    """The real check, as it runs in this container: Qt's offscreen platform, no display."""
    monkeypatch.setattr(_agent_still, "screen_env", lambda: {**_real_env(), "QT_QPA_PLATFORM": "offscreen"})
    said = refused(ctx)
    assert "3-D view is not available on this computer: " in said and "field_image" in said
    assert not ctx.state.view_3d.verdict.ok


def _real_env() -> dict:
    import os

    return {k: v for k, v in os.environ.items() if k not in ("DISPLAY", "WAYLAND_DISPLAY")}


@pytest.mark.parametrize(("platform", "kept"), [("win32", False), ("darwin", False), ("linux", True)])
def test_the_drawing_runs_on_the_computer_s_own_display(monkeypatch, platform, kept):
    monkeypatch.setattr(sys, "platform", platform)
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    assert (_agent_still.screen_env().get("QT_QPA_PLATFORM") == "offscreen") is kept
    monkeypatch.setenv("QT_QPA_PLATFORM", "xcb")
    assert _agent_still.screen_env()["QT_QPA_PLATFORM"] == "xcb"


def test_the_packaged_app_draws_through_its_own_binary(monkeypatch, tmp_path):
    from tests._repo_scan import REPO_ROOT

    assert _agent_still.still_argv(tmp_path)[1:] == [str(REPO_ROOT / "review/features/view_3d/_gl_still.py"), str(tmp_path)]
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert _agent_still.still_argv(tmp_path) == [sys.executable, "--run-gl-still", str(tmp_path)]
    source = (REPO_ROOT / "all_well_launcher.py").read_text(encoding="utf-8")
    branch = source.split('"--run-gl-still"', 1)[1].split("if len(sys.argv)", 1)[0]
    assert "review.features.view_3d._gl_still import main" in branch and "sys.argv[2:]" in branch


def test_a_drawing_that_fails_or_does_not_end_is_refused(ctx, drawing, monkeypatch):
    drawing.script.write_text("raise SystemExit('no such shader')")
    assert "drawing this stack then failed: no such shader" in refused(ctx)
    drawing.script.write_text("")
    assert "then failed: exit code 0" in refused(ctx)
    monkeypatch.setattr(_agent_still, "DRAW_S", 0.5)
    drawing.script.write_text("import time; time.sleep(30)")
    assert "took longer than 0.5 s and was stopped" in refused(ctx)


def test_a_picture_that_was_made_counts_whatever_the_driver_does_at_the_exit(ctx, drawing):
    drawing.script.write_text(drawing.script.read_text() + "\nsys.exit(3)\n")
    assert ask(ctx)[0].shape == (30, 40, 3)


def test_a_stack_that_does_not_decode_is_refused(qtbot, tmp_path, drawing):
    from review.data import image_discovery
    from tests.fixtures.field_image_dataset import edit_archive

    root = build_smfish_dataset(tmp_path / "plate", volume=True)
    name = f"{plate.name_of('B02', '2', 48, 'cy3')}.tif"
    whole = plate.tif(plate.input_of("B02", "2", 48, "cy3"))
    edit_archive(root / "in" / "B02.zip", {name: whole[:3000]})
    image_discovery.invalidate_decode_cache()
    ctx = opened(qtbot, root)
    assert "Could not read this field's stack: " in refused(ctx)


def test_what_would_take_too_long_or_cannot_be_drawn_is_refused_first(ctx, drawing, monkeypatch):
    for asked in ({"azimuth": 181}, {"elevation": -91}):
        assert "degrees" in refused(ctx, **asked)
    with monkeypatch.context() as m:
        m.setattr(_agent_still, "MAX_VOXELS", 7 * 40 * 60 - 1)
        assert "holds 16,800 voxels" in refused(ctx)
    with monkeypatch.context() as m:
        m.setattr(controller, "run_probe", lambda **_kw: pc.GlVerdict(True, "ok", "", renderer="small", max_3d=6))
        assert "7" in refused(ctx) and "planes" in refused(ctx)


def test_a_flat_field_still_being_built_is_said(ctx, drawing, monkeypatch):
    from review.features.image_browser.review_image import _side_views_page

    monkeypatch.setattr(_side_views_page, "flat_plan", lambda *_a, **_k: ((None, None, False, True), ""))
    assert "still being built" in refused(ctx)
    monkeypatch.setattr(_side_views_page, "flat_plan", lambda *_a, **_k: ((None, None, False, False), "too few fields"))
    assert any("too few fields" in note for note in ask(ctx)[1]["notes"])


def test_every_control_of_the_window_has_a_field():
    from agent.protocol import VolumeImage
    from review.features.view_3d import controls

    fields = VolumeImage.__dataclass_fields__
    assert {spec.id for spec in controls.SPECS} <= set(fields)
    for spec, name in ((controls.SHOW, "show"), (controls.STRETCH, "stretch")):
        assert fields[name].type == f"Literal[{', '.join(repr(o.value) for o in spec.options)}]", spec.id
