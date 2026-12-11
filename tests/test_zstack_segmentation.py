"""Displayed against measured on the Segmentation page: the chip's words, the identity label's Z token, and the look-only
rules (dashed outlines, the hover's ``measured:``, no binary render, no cell tools, Stage forced to Raw). Qt-free text,
the renderer on a hand-built ctx, and the stage / binary controls built through the real spec builder (CLAUDE.md §7.6)."""

from __future__ import annotations

import re
from types import SimpleNamespace

import numpy as np
import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QPointF
from PySide6.QtWidgets import QAbstractButton, QApplication, QLabel, QPushButton, QToolTip, QWidget

from review.core.image_view_state import ImageViewState
from review.domain.z_view import (
    BINARY_LOOK_ONLY, EDIT_LOOK_ONLY, STAGE_LOOK_ONLY_TIP, THRESHOLD_LOOK_ONLY, ZView, chip_text, is_look_only,
    label_token,
)

_app = QApplication.instance() or QApplication([])

PLANE_6 = ZView("plane", 5)
PLANE_2 = ZView("plane", 1)

# A run measured on a max projection of 11 planes; best focus sat at index 3 (plane 4) while the user looks at index 5
# (plane 6), so an off-by-one in either direction reads a different number.
MAX_BLOCK = {"handling": "max", "planes_total": 11, "plane_indices": list(range(11)), "page0_wells": []}
MEAN_BLOCK = {**MAX_BLOCK, "handling": "mean"}
SUBSET_BLOCK = {**MAX_BLOCK, "plane_indices": list(range(2, 9))}
FOCUS_BLOCK = {"handling": "best_focus", "planes_total": 11, "plane_indices": list(range(11)), "page0_wells": []}
FOCUS_RECORD = {"best_focus_plane_index": 3}
PLANE_BLOCK = {"handling": "plane", "planes_total": 11, "plane_index": 5, "page0_wells": []}
LEGACY = {"handling": None}


# ── the chip's words ─────────────────────────────────────────────────────────────────────────────────────────────

CHIP_CASES = [
    ("max run, measured", ZView.MEASURED, MAX_BLOCK, None, None, "As measured · max of 11 planes"),
    ("mean run, measured", ZView.MEASURED, MEAN_BLOCK, None, None, "As measured · mean of 11 planes"),
    ("best focus, measured", ZView.MEASURED, FOCUS_BLOCK, FOCUS_RECORD, None, "As measured · best-focus plane 4 of 11"),
    ("plane run, measured", ZView.MEASURED, PLANE_BLOCK, None, None, "As measured · plane 6 of 11"),
    ("a subset of planes", ZView.MEASURED, SUBSET_BLOCK, None, None, "As measured · max of planes 3–9 of 11"),
    ("plane on a max run", PLANE_6, MAX_BLOCK, None, None, "Plane 6 of 11 · measured on max projection"),
    ("mean view on a max run", ZView("mean"), MAX_BLOCK, None, None,
     "Mean of 11 planes · measured on max projection"),
    ("max view on a mean run", ZView("max"), MEAN_BLOCK, None, None,
     "Max of 11 planes · measured on mean projection"),
    ("plane on a best-focus run", PLANE_6, FOCUS_BLOCK, FOCUS_RECORD, None,
     "Plane 6 of 11 · measured on best-focus plane 4"),
    ("raw stage under a plane", PLANE_6, MAX_BLOCK, None, "Raw",
     "Raw · plane 6 of 11 · measured on max projection"),
    ("legacy dataset", ZView.MEASURED, LEGACY, None, None, ""),
    ("legacy dataset, a plane", PLANE_6, LEGACY, None, None, ""),
    ("no z block at all", ZView.MEASURED, None, None, None, ""),
]


@pytest.mark.parametrize("name,view,block,record,stage,expected", CHIP_CASES, ids=[c[0] for c in CHIP_CASES])
def test_chip_text_matches_the_design(name, view, block, record, stage, expected):
    assert chip_text(view, z_block=block, field_record=record, stage=stage) == expected


def test_a_best_focus_field_with_no_record_says_so_and_never_names_a_plane():
    text = chip_text(ZView.MEASURED, z_block=FOCUS_BLOCK, field_record=None)
    assert text == "As measured · best-focus plane not recorded"


def test_a_well_kept_from_an_earlier_version_reads_plane_1():
    block = {**MAX_BLOCK, "page0_wells": ["B02"]}
    assert chip_text(ZView.MEASURED, z_block=block, field_record=None, well="B02") == "As measured · plane 1 of 11"
    assert chip_text(ZView.MEASURED, z_block=block, field_record=None, well="A01") == "As measured · max of 11 planes"


def test_a_whole_volume_run_has_no_chip_yet():
    with pytest.raises(NotImplementedError):
        chip_text(ZView.MEASURED, z_block={"handling": "volume", "planes_total": 11}, field_record=None)


LABEL_CASES = [
    ("max run", ZView.MEASURED, MAX_BLOCK, None, "Z:max"),
    ("mean run", ZView.MEASURED, MEAN_BLOCK, None, "Z:mean"),
    ("best focus", ZView.MEASURED, FOCUS_BLOCK, FOCUS_RECORD, "Z:focus 4/11"),
    ("plane run", ZView.MEASURED, PLANE_BLOCK, None, "Z:6/11"),
    ("a plane the user chose", PLANE_6, MAX_BLOCK, None, "Z:6/11"),
    ("a max view of a mean run", ZView("max"), MEAN_BLOCK, None, "Z:max"),
    ("legacy", ZView.MEASURED, LEGACY, None, ""),
    ("2-D", PLANE_6, None, None, ""),
]


@pytest.mark.parametrize("name,view,block,record,expected", LABEL_CASES, ids=[c[0] for c in LABEL_CASES])
def test_label_token(name, view, block, record, expected):
    assert label_token(view, z_block=block, field_record=record) == expected


def test_only_the_measured_view_is_not_look_only():
    assert [is_look_only(v) for v in (ZView.MEASURED, PLANE_6, ZView("max"), ZView("mean"))] == [False, True, True, True]


def test_no_bare_projection_label():
    """Multivariate and Saved Cells already say "projection" for PCA; a Z string never says it bare."""
    strings = [chip_text(v, z_block=b, field_record=r, stage=s) for _n, v, b, r, s, _e in CHIP_CASES]
    strings += [BINARY_LOOK_ONLY, THRESHOLD_LOOK_ONLY, EDIT_LOOK_ONLY, STAGE_LOOK_ONLY_TIP]
    strings += [label for label, _kind in __import__("review.core.z_bar_view", fromlist=["SHOW_OPTIONS"]).SHOW_OPTIONS]
    for text in strings:
        for hit in re.finditer(r"projection", text, flags=re.IGNORECASE):
            assert re.search(r"\b(max|mean|Max|Mean) $", text[:hit.start()]), f"a bare 'projection' in {text!r}"


# ── the chip widget ──────────────────────────────────────────────────────────────────────────────────────────────

def _chip_ctx(block, view=ZView.MEASURED):
    image_view = ImageViewState()
    image_view.set_z_view(view)
    return SimpleNamespace(state=SimpleNamespace(image_view=image_view,
                                                 dataset=SimpleNamespace(pipeline_info={"z": block} if block else {})))


def test_update_chip_sets_the_words_and_hides_the_chip_for_a_2d_dataset():
    from review.core.z_bar_view import update_chip
    from widgets.status_chip import StatusChip

    host = QWidget()
    host.show()
    chip = StatusChip("stale", host)
    update_chip(chip, _chip_ctx(MAX_BLOCK, PLANE_6), None, stage="Raw")
    assert chip.text() == "Raw · plane 6 of 11 · measured on max projection"
    assert chip.isVisible()
    update_chip(chip, _chip_ctx(None), None)
    assert chip.text() == ""
    assert not chip.isVisible()
    host.close()


# ── the identity label ───────────────────────────────────────────────────────────────────────────────────────────

def _label_ctx(block=None):
    return SimpleNamespace(
        state=SimpleNamespace(dataset=SimpleNamespace(pipeline_info={"z": block} if block else {}, well_labels={}),
                              image_table=SimpleNamespace(), image_view=ImageViewState()),
    )


def _identity(ctx, cell):
    from review.features.image_browser.image_table import image_compose as IC

    return IC.cell_identity_label(ctx, cell)


def test_the_identity_label_carries_the_token():
    cell = {"well": "A01", "chan": "gfp", "tp": "0", "fov": "1"}
    plain = _identity(_label_ctx(), cell)
    assert plain and "Z:" not in plain
    assert _identity(_label_ctx(), {**cell, "z_token": ""}) == plain
    assert _identity(_label_ctx(), {**cell, "z_token": "Z:6/11"}) == plain + "  Z:6/11"
    # With no token on the cell, the label is the run's own handling: a max run reads Z:max, a legacy dataset reads as today.
    assert _identity(_label_ctx(MAX_BLOCK), cell) == plain + "  Z:max"
    assert _identity(_label_ctx(LEGACY), cell) == plain
    assert _identity(_label_ctx(PLANE_BLOCK), cell) == plain + "  Z:6/11"


def test_the_identity_label_names_a_best_focus_field_s_own_plane(monkeypatch):
    from review.data import frame_load

    records = {"1": {"best_focus_plane_index": 3}, "2": {"best_focus_plane_index": 7}}
    monkeypatch.setattr(frame_load, "field_record", lambda _ctx, _well, fov, _tp: records[str(fov)])
    ctx = _label_ctx(FOCUS_BLOCK)
    one = _identity(ctx, {"well": "A01", "chan": "gfp", "tp": "0", "fov": "1"})
    two = _identity(ctx, {"well": "A01", "chan": "gfp", "tp": "0", "fov": "2"})
    assert one.endswith("FOV:1  Z:focus 4/11") and two.endswith("FOV:2  Z:focus 8/11")


# ── the renderer's look-only rules ───────────────────────────────────────────────────────────────────────────────

class _Status:
    def __init__(self):
        self.texts = []

    def setText(self, text):
        self.texts.append(str(text))


class _Widgets:
    def __init__(self, **named):
        self.named = named

    def get_or_none(self, name):
        return self.named.get(name)


def _render_ctx(*, binary=False, widgets=None):
    state = SimpleNamespace(
        preview=SimpleNamespace(selected_well="A01", fluor={}, tophat_fluor={}, overlay={}, mask={}),
        review_image=SimpleNamespace(
            binary_mask=binary, tint_color=(255, 255, 255), show_outline=True, boundary_color=(250, 10, 10),
            selected_color=(255, 230, 64), zoom=1.0, pan_x=0.0, pan_y=0.0, base_pil=None, last_fluor_arr=None,
            include_edit_mode=False, crop_edit_mode=False, preserve_view_on_refresh=False,
            image_source="corrected", stage_before_look=None, mfi_by_nid={}),
        image_view=ImageViewState(),
        channel=SimpleNamespace(active_image_channel="gfp", active_val_col="gfp_mean_intensity", active_channel="gfp",
                                fluor_channels=["gfp"], active_metric="mean_intensity", ratio_index={}, threshold=-1.0),
        dataset=SimpleNamespace(cache={}, well_paths={}, pipeline_info={}, crop_region=None),
        cell_gating=SimpleNamespace(fluor_gates={}, thresh_frac_on={}),
    )
    runtime = SimpleNamespace(review_image=SimpleNamespace(
        label=None, canvas=None, base_rgb=None, scale=None, color_swatches={}))
    status = _Status()
    named = {"_review_image_status": status, **(widgets or {})}
    return SimpleNamespace(state=state, runtime=runtime, widgets=_Widgets(**named), window=SimpleNamespace(),
                           notify=SimpleNamespace(set_status=lambda *_a, **_k: None))


# One square cell, 31 px on a side: its outline is 4 * 30 = 120 pixels.
def _square_frame():
    mask = np.zeros((64, 64), np.int32)
    mask[10:41, 10:41] = 1
    arr = np.full((64, 64), 100.0, np.float32)
    arr[0, 0] = 0.0                                   # a range to stretch, so the grey is not the boundary's red
    return arr, mask


def _boundary_pixels(mask):
    padded = np.pad(mask, 1)
    return (mask > 0) & ((mask != padded[:-2, 1:-1]) | (mask != padded[2:, 1:-1])
                         | (mask != padded[1:-1, :-2]) | (mask != padded[1:-1, 2:]))


def _painted_outline(ctx, mask):
    from review.features.image_browser.review_image import renderer as R

    arr, _ = _square_frame()
    R.draw_review_image(ctx, arr, mask, {1: True})
    rgb = ctx.runtime.review_image.base_rgb
    boundary = _boundary_pixels(mask)
    painted = (rgb == np.array([250, 10, 10], np.uint8)).all(axis=2)
    return boundary, painted & boundary, rgb


def test_look_only_outlines_are_dashed():
    _arr, mask = _square_frame()
    boundary, solid, _ = _painted_outline(_render_ctx(), mask)
    assert int(boundary.sum()) == 120
    assert int(solid.sum()) == 120, f"{int(solid.sum())} of 120 boundary pixels painted as measured"

    ctx = _render_ctx()
    ctx.state.image_view.set_z_view(PLANE_2)
    _b, dashed, _ = _painted_outline(ctx, mask)
    n = int(dashed.sum())
    assert 30 <= n <= 84, f"{n} of 120 boundary pixels painted under a plane view"
    # Which pixels: every other 4-pixel diagonal band (a 64 px frame's dash, derived as the crop rectangle's is).
    yy, xx = np.indices((64, 64))
    assert (dashed == (boundary & (((yy + xx) // 4) % 2 == 0))).all()
    top = dashed[10, 10:41]
    assert top.any() and not top.all(), "the top edge is one unbroken run"
    assert len(np.flatnonzero(np.diff(top.astype(int)))) >= 2, "the outline is not interrupted"


@pytest.mark.parametrize("view", [ZView("plane", 3), ZView("max"), ZView("mean")], ids=["plane", "max", "mean"])
def test_every_look_only_view_dashes_the_outline(view):
    _arr, mask = _square_frame()
    ctx = _render_ctx()
    ctx.state.image_view.set_z_view(view)
    _b, dashed, _ = _painted_outline(ctx, mask)
    assert int(dashed.sum()) < 120


def test_binary_is_not_drawn_while_look_only():
    _arr, mask = _square_frame()
    from review.features.image_browser.review_image import renderer as R

    arr, _ = _square_frame()

    def render(view, binary):
        ctx = _render_ctx(binary=binary)
        ctx.state.image_view.set_z_view(view)
        R.draw_review_image(ctx, arr, mask, {1: True}, above_by_nid={1: True})
        return ctx.runtime.review_image.base_rgb.copy()

    # The fixture can tell the two renders apart: as measured, the switch changes the picture.
    assert not np.array_equal(render(ZView.MEASURED, True), render(ZView.MEASURED, False))
    # Under a plane a stale True changes nothing at all.
    assert np.array_equal(render(PLANE_2, True), render(PLANE_2, False))
    assert render(PLANE_2, True).tobytes() == render(PLANE_2, False).tobytes()


def _hover_ctx(view):
    image_view = ImageViewState()
    image_view.set_z_view(view)
    return SimpleNamespace(state=SimpleNamespace(
        image_view=image_view, review_image=SimpleNamespace(last_fluor_arr=None, mfi_by_nid={}, exclusion_reasons_by_nid=None)))


class _Evt:
    def __init__(self, x, y):
        self._p = QPointF(x, y)

    def position(self):
        return self._p


def _hover_text(monkeypatch, view):
    from review.features.image_browser.review_image.controller import _show_image_pixel_tooltip

    calls = []
    monkeypatch.setattr(QToolTip, "showText", staticmethod(lambda *a, **k: calls.append(a)))
    monkeypatch.setattr(QToolTip, "hideText", staticmethod(lambda *a, **k: None))
    lbl = QLabel()
    lbl.resize(40, 40)
    lbl._sz_w = lbl._sz_h = 40
    lbl._raw_arr = np.arange(100, dtype=np.float32).reshape(10, 10)        # the value at (5, 5) is 55
    mask = np.zeros((10, 10), np.int32)
    mask[5, 5] = 3
    lbl._mask_arr = mask
    _show_image_pixel_tooltip(_hover_ctx(view), _Evt(20, 20), "GFP", lbl)
    return calls[-1][1]


def test_the_hover_says_measured_for_cell_values(monkeypatch):
    look_only = _hover_text(monkeypatch, PLANE_2)
    assert look_only.endswith("GFP:55.0  measured: cell:3"), look_only
    assert "measured: GFP" not in look_only
    measured = _hover_text(monkeypatch, ZView.MEASURED)
    assert measured.endswith("GFP:55.0  cell:3") and "measured:" not in measured, measured


def _tool_buttons():
    names = ("_review_image_delete_btn", "_review_image_crop_btn", "_review_image_edit_btn", "_review_thresh_frac_stepper")
    buttons = {}
    for name in names:
        btn = QPushButton(name)
        btn.setToolTip(f"{name} as usual")
        buttons[name] = btn
    return buttons


def test_edit_tools_say_switch_show():
    from review.features.image_browser.review_image import renderer as R

    buttons = _tool_buttons()
    ctx = _render_ctx(widgets=buttons)
    tools = [buttons[n] for n in ("_review_image_delete_btn", "_review_image_crop_btn", "_review_image_edit_btn")]
    stepper = buttons["_review_thresh_frac_stepper"]

    ctx.state.image_view.set_z_view(PLANE_2)
    R.apply_look_only(ctx)
    for btn in tools:
        assert not btn.isEnabled() and btn.toolTip() == "Switch Show to As measured to edit."
    assert not stepper.isEnabled() and stepper.toolTip() == "Switch Show to As measured to set the threshold."

    # The frame has no label map as well: that is the reason switching Show would not fix, so it wins.
    R.apply_look_only(ctx, has_label_map=False)
    for btn in tools:
        assert not btn.isEnabled() and btn.toolTip() == R.NO_LABEL_MAP_REASON

    ctx.state.image_view.set_z_view(ZView.MEASURED)
    R.apply_look_only(ctx)
    for btn in tools:
        assert btn.isEnabled() and btn.toolTip() == f"{btn.text()} as usual"
    from review.core.channel_state_controller import ON_INTENSITY_TIP

    assert stepper.isEnabled() and stepper.toolTip() == ON_INTENSITY_TIP


# ── Stage coupled to Show ────────────────────────────────────────────────────────────────────────────────────────

def test_stage_follows_show_and_comes_back():
    from review.features.image_browser.review_image import renderer as R

    ctx = _render_ctx()
    ctx.state.review_image.image_source = "flatfield"
    R.couple_stage_to_z_view(ctx, PLANE_6)
    assert ctx.state.review_image.image_source == "raw", "the control would say Flat-field while the raw plane is read"
    R.couple_stage_to_z_view(ctx, ZView("max"))              # a second look-only view must not overwrite the user's stage
    assert ctx.state.review_image.image_source == "raw"
    R.couple_stage_to_z_view(ctx, ZView.MEASURED)
    assert ctx.state.review_image.image_source == "flatfield"
    assert ctx.state.review_image.stage_before_look is None
    # A user who was on Raw already is left on Raw, with nothing to restore.
    ctx.state.review_image.image_source = "raw"
    R.couple_stage_to_z_view(ctx, PLANE_6)
    R.couple_stage_to_z_view(ctx, ZView.MEASURED)
    assert ctx.state.review_image.image_source == "raw"


def test_the_stage_to_restore_is_session_only():
    from review.features.image_browser.review_image.state import ReviewImageState

    st = ReviewImageState()
    st.stage_before_look = "corrected"
    st.clear_caches()
    assert st.stage_before_look is None


def _build(spec, ctx):
    from ui.controls.binding import Binder
    from ui.controls.build import build_control
    from review.features.preview.controls import ReviewImageStore

    store = ReviewImageStore(ctx)
    binder = Binder(store)
    parent = QWidget()
    widget, adapter = build_control(spec, parent, store=store)
    binder.attach(spec, widget, adapter)
    binder.refresh()
    return parent, widget, binder


def test_stage_options_disable_under_a_plane():
    from review.features.preview import controls

    spec = next(s for s in controls.SPECS if s.id == "stage")
    ctx = _render_ctx()
    parent, widget, binder = _build(spec, ctx)

    def segments():
        return {b.text(): (b.isEnabled(), b.toolTip()) for b in widget.findChildren(QAbstractButton)}

    assert segments() == {"Raw": (True, ""), "Flat-field": (True, ""), "Corrected": (True, "")}

    ctx.state.image_view.set_z_view(PLANE_6)
    binder.refresh()
    tip = "Corrected images exist only as measured."
    assert segments() == {"Raw": (True, ""), "Flat-field": (False, tip), "Corrected": (False, tip)}

    ctx.state.image_view.set_z_view(ZView.MEASURED)
    binder.refresh()
    assert all(enabled for enabled, _tip in segments().values())
    parent.deleteLater()


def test_the_binary_switch_is_disabled_under_a_plane_with_the_reason():
    from review.features.preview import controls

    spec = next(s for s in controls.SPECS if s.id == "binary")
    ctx = _render_ctx()
    parent, widget, binder = _build(spec, ctx)
    assert widget.isEnabled() and "Switch Show" not in widget.toolTip()
    ctx.state.image_view.set_z_view(ZView("mean"))
    binder.refresh()
    assert not widget.isEnabled()
    assert "Switch Show to As measured to use the binary mask." in widget.toolTip()
    ctx.state.image_view.set_z_view(ZView.MEASURED)
    binder.refresh()
    assert widget.isEnabled()
    parent.deleteLater()


# ── review round 1 ───────────────────────────────────────────────────────────────────────────────────────────────

def test_every_look_only_outline_is_dashed_each_in_its_own_ink(monkeypatch):
    """Kept, excluded (the layer's ink) and focused outlines: the painted set of each ink, under a plane view."""
    from review.features.image_browser.review_image import renderer as R

    mask = np.zeros((96, 96), np.int32)
    mask[8:39, 8:39] = 1                              # kept
    mask[8:39, 50:81] = 2                             # excluded: out of focus
    mask[52:83, 30:61] = 3                            # kept and focused
    arr = np.full((96, 96), 100.0, np.float32)
    arr[0, 0] = 0.0
    monkeypatch.setattr(R, "_focused_nucleus_here", lambda _ctx: 3)
    boundary = _boundary_pixels(mask)
    yy, xx = np.indices((96, 96))
    dash = ((yy + xx) // max(2 * 2, round(96 / 25))) % 2 == 0              # t = 2; dash = max(4, 4) = 4
    layer_ink = np.array(R._rgb_of(R._layer_inks()["out of focus"]), np.uint8)
    inks = {"kept": np.array([250, 10, 10], np.uint8), "excluded": layer_ink, "focused": np.array([255, 230, 64], np.uint8)}
    focus = R.focused_outline(boundary, mask, 3)
    expected = {"kept": boundary & (mask == 1) & dash, "excluded": boundary & (mask == 2) & dash, "focused": focus & dash}

    def painted(view):
        ctx = _render_ctx()
        ctx.state.review_image.show_exclusion_layers = True
        ctx.state.image_view.set_z_view(view)
        R.draw_review_image(ctx, arr, mask, {1: True, 2: False, 3: True}, exclusion_reasons={2: ("out of focus",)})
        rgb = ctx.runtime.review_image.base_rgb
        return {name: (rgb == ink).all(axis=2) for name, ink in inks.items()}

    look_only = painted(PLANE_2)
    for name in inks:
        assert (look_only[name] == expected[name]).all(), f"{name}: {int(look_only[name].sum())} pixels, expected {int(expected[name].sum())}"
    measured = painted(ZView.MEASURED)
    assert (measured["excluded"] == (boundary & (mask == 2))).all(), "as measured the excluded outline is solid"
    assert int(measured["excluded"].sum()) == 120 and int(look_only["excluded"].sum()) < 90


def test_an_ordinary_refresh_leaves_the_threshold_tip_the_quick_edit_wrote():
    from review.core.channel_state_controller import ON_COUNT_TIP
    from review.features.image_browser.review_image import renderer as R
    from widgets.stepper import Stepper

    stepper = Stepper(None)
    stepper.setToolTip("build-time tip")
    ctx = _render_ctx(widgets={"_review_thresh_frac_stepper": stepper})
    R.apply_look_only(ctx)
    stepper.setToolTip(ON_COUNT_TIP)                  # what refresh_thresh_frac_quick_edit writes for a spot-count Property
    R.apply_look_only(ctx)
    assert stepper.toolTip() == ON_COUNT_TIP and stepper.isEnabled()
    ctx.state.image_view.set_z_view(PLANE_2)
    R.apply_look_only(ctx)
    assert not stepper.isEnabled() and stepper.toolTip() == THRESHOLD_LOOK_ONLY
    ctx.state.image_view.set_z_view(ZView.MEASURED)
    R.apply_look_only(ctx)
    from review.core.channel_state_controller import ON_INTENSITY_TIP

    assert stepper.isEnabled() and stepper.toolTip() == ON_INTENSITY_TIP


def test_a_refresh_that_returns_early_greys_the_stepper_and_leaves_the_tools_as_they_were():
    """No well is selected, so the refresh returns before it draws anything: the stepper follows the view; the tools,
    which depend on the frame's label map that was never read, keep the state they had (here: disabled stays disabled,
    enabled stays enabled)."""
    from review.features.image_browser.review_image import renderer as R

    buttons = _tool_buttons()
    ctx = _render_ctx(widgets=buttons)
    ctx.state.preview.selected_well = None
    ctx.runtime.review_image.label = QLabel()
    ctx.runtime.review_image.refresh_in_progress = False
    tools = ("_review_image_delete_btn", "_review_image_crop_btn", "_review_image_edit_btn")
    buttons["_review_image_crop_btn"].setEnabled(False)
    buttons["_review_image_crop_btn"].setToolTip("no label map")       # a state an earlier frame left
    ctx.state.image_view.set_z_view(PLANE_2)
    R.refresh_review_image_ctx(ctx)
    stepper = buttons["_review_thresh_frac_stepper"]
    assert not stepper.isEnabled() and stepper.toolTip() == THRESHOLD_LOOK_ONLY
    assert [buttons[n].isEnabled() for n in tools] == [True, False, True]
    assert buttons["_review_image_crop_btn"].toolTip() == "no label map"


def test_a_phase_tile_names_the_plane_it_drew():
    record = {"phase_plane_index": 6, "best_focus_plane_index": 3}
    for block in (MAX_BLOCK, MEAN_BLOCK, FOCUS_BLOCK):
        assert label_token(ZView.MEASURED, z_block=block, field_record=record, phase=True) == "Z:7/11"
        assert chip_text(ZView.MEASURED, z_block=block, field_record=record, phase=True) == \
            "Plane 7 of 11 · phase channel's best-focus plane"
    # The segmentation channel of the same field is unchanged, and so is a plane the user chose on the phase channel.
    assert label_token(ZView.MEASURED, z_block=FOCUS_BLOCK, field_record=record) == "Z:focus 4/11"
    assert label_token(PLANE_6, z_block=MAX_BLOCK, field_record=record, phase=True) == "Z:6/11"
    assert label_token(ZView.MEASURED, z_block=MAX_BLOCK, field_record={}, phase=True) == "Z:focus"
    assert chip_text(ZView.MEASURED, z_block=MAX_BLOCK, field_record={}, phase=True) == "Phase channel's plane not recorded"


def test_a_plane_block_with_no_plane_agrees_with_resolve():
    from review.domain.z_view import resolve

    bad = {"handling": "plane", "planes_total": 11, "page0_wells": []}
    with pytest.raises(ValueError, match="records no plane_index"):
        resolve(ZView.MEASURED, z_block=bad, field_record=None, phase=False, well="A01")
    for fn in (chip_text, label_token):
        with pytest.raises(ValueError, match="records no plane_index"):
            fn(ZView.MEASURED, z_block=bad, field_record=None)
    from review.core.z_bar_view import update_chip
    from widgets.status_chip import StatusChip

    chip = StatusChip("stale")
    update_chip(chip, _chip_ctx(bad), None)
    assert chip.text() == ""
    assert _identity(_label_ctx(bad), {"well": "A01", "chan": "gfp", "tp": "0", "fov": "1"}).endswith("FOV:1")


def _built_panel(qtbot, view):
    from PySide6.QtWidgets import QVBoxLayout

    from review.features.preview.panel_view import build_review_image_panel
    from tests._minimal_shell import minimal_shell

    ctx, window = minimal_shell(qtbot)
    window._ctx, window._app_state, window._features = ctx, ctx.state, ctx.features
    ctx.state.image_view.set_z_view(view)
    frame = QWidget()
    QVBoxLayout(frame)
    window.setCentralWidget(frame)
    build_review_image_panel(ctx, frame)
    return ctx


def test_the_panel_built_under_a_plane_view_starts_greyed_and_follows_changes(qtbot):

    ctx = _built_panel(qtbot, PLANE_2)
    stepper = ctx.widgets.get("_review_thresh_frac_stepper")
    edit = ctx.widgets.get("_review_image_edit_btn")
    assert not stepper.isEnabled() and stepper.toolTip() == THRESHOLD_LOOK_ONLY
    assert not edit.isEnabled() and edit.toolTip() == EDIT_LOOK_ONLY
    from review.core.channel_state_controller import ON_INTENSITY_TIP

    ctx.state.image_view.set_z_view(ZView.MEASURED)           # the listener, with no redraw in between
    assert stepper.isEnabled() and stepper.toolTip() == ON_INTENSITY_TIP
    ctx.state.image_view.set_z_view(ZView("max"))
    assert not stepper.isEnabled() and stepper.toolTip() == THRESHOLD_LOOK_ONLY


def test_the_identity_label_of_a_phase_cell_names_the_plane_drawn(monkeypatch):
    from review.data import frame_load

    monkeypatch.setattr(frame_load, "field_record", lambda *_a: {"phase_plane_index": 6})
    ctx = _label_ctx(MAX_BLOCK)
    ctx.state.dataset.pipeline_info["execution_options"] = {"phase_token": "Phase"}
    phase = _identity(ctx, {"well": "A01", "chan": "phase", "tp": "0", "fov": "1"})
    gfp = _identity(ctx, {"well": "A01", "chan": "gfp", "tp": "0", "fov": "1"})
    assert phase.endswith("FOV:1  Z:7/11"), phase
    assert gfp.endswith("FOV:1  Z:max"), gfp
    # An overlay tile that includes the phase channel is a composite of measured images: it keeps the run's handling.
    from review.features.image_browser.image_table.state import OVERLAY_CHAN

    overlay = _identity(ctx, {"well": "A01", "chan": OVERLAY_CHAN, "tp": "0", "fov": "1"})
    assert overlay.endswith("FOV:1  Z:max"), overlay
    monkeypatch.setattr(frame_load, "field_record", lambda *_a: {})
    assert _identity(ctx, {"well": "A01", "chan": "phase", "tp": "0", "fov": "1"}).endswith("FOV:1  Z:focus")
