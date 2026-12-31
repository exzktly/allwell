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
from review.core.cell_gating_state import CellGatingState  # noqa: E402
from review.core.channel_state import ChannelState  # noqa: E402
from review.core.dataset_state import DatasetState  # noqa: E402
from review.features.image_browser.image_table.state import ImageTableState  # noqa: E402
from tests._real_state import real  # noqa: E402
from tests._real_state import app_state, viewer_ctx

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
    ("a subset of planes", ZView.MEASURED, SUBSET_BLOCK, None, None, "As measured · max of planes 3 to 9 of 11"),
    ("plane on a max run", PLANE_6, MAX_BLOCK, None, None, "Plane 6 of 11 · measured on max projection"),
    ("mean view on a max run", ZView("mean"), MAX_BLOCK, None, None,
     "Mean of 11 planes · measured on max projection"),
    ("max view on a mean run", ZView("max"), MEAN_BLOCK, None, None,
     "Max of 11 planes · measured on mean projection"),
    ("plane on a best-focus run", PLANE_6, FOCUS_BLOCK, FOCUS_RECORD, None,
     "Plane 6 of 11 · not measured (measured on best-focus plane 4)"),          # the field was measured on plane 4, not 6
    ("plane on a plane run", PLANE_2, PLANE_BLOCK, None, None, "Plane 2 of 11 · not measured (measured on plane 6)"),
    ("plane on a plane run, its own plane", PLANE_6, PLANE_BLOCK, None, None, "Plane 6 of 11 · measured on plane 6"),
    ("raw stage under a plane", PLANE_6, MAX_BLOCK, None, "Raw",
     "Raw · plane 6 of 11 · measured on max projection"),
    # A dataset that is not known to be a stack (no depth given) has no chip while it shows what it measured.
    ("legacy dataset, depth unknown", ZView.MEASURED, LEGACY, None, None, ""),
    ("legacy dataset, a plane, depth unknown", PLANE_6, LEGACY, None, None, "Plane 6 · not measured"),
    ("no z block at all", ZView.MEASURED, None, None, None, ""),
]

# A stacked dataset from before the Z handling was recorded: measured on its first plane, and the chip is always
# shown, the bar's depth being the total. Each case has the depth the bar read.
LEGACY_STACK_CASES = [
    ("measured", ZView.MEASURED, LEGACY, 11, None, "As measured · plane 1 of 11"),
    ("measured, no z block at all", ZView.MEASURED, None, 11, None, "As measured · plane 1 of 11"),
    ("its first plane", ZView("plane", 0), LEGACY, 11, None, "Plane 1 of 11 · measured on plane 1"),
    ("another plane", PLANE_6, LEGACY, 11, None, "Plane 6 of 11 · not measured"),
    ("another plane, no z block at all", PLANE_6, None, 11, None, "Plane 6 of 11 · not measured"),
    ("a projection", ZView("max"), LEGACY, 11, None, "Max of 11 planes · measured on plane 1"),
    ("raw stage under another plane", PLANE_6, LEGACY, 11, "Raw", "Raw · plane 6 of 11 · not measured"),
    ("a one-plane channel", ZView.MEASURED, LEGACY, 1, None, ""),
    ("a 2-D dataset", ZView.MEASURED, None, None, None, ""),
]


@pytest.mark.parametrize("name,view,block,depth,stage,expected", LEGACY_STACK_CASES, ids=[c[0] for c in LEGACY_STACK_CASES])
def test_a_stacked_legacy_dataset_always_has_a_chip(name, view, block, depth, stage, expected):
    assert chip_text(view, z_block=block, field_record=None, stage=stage, depth=depth) == expected


@pytest.mark.parametrize("name,view,block,record,stage,expected", CHIP_CASES, ids=[c[0] for c in CHIP_CASES])
def test_chip_text_matches_the_design(name, view, block, record, stage, expected):
    assert chip_text(view, z_block=block, field_record=record, stage=stage) == expected


def test_a_best_focus_field_with_no_record_says_so_and_never_names_a_plane():
    text = chip_text(ZView.MEASURED, z_block=FOCUS_BLOCK, field_record=None)
    assert text == "As measured · best-focus plane not recorded"


def test_a_well_kept_from_an_earlier_version_reads_plane_1():
    block = {**MAX_BLOCK, "page0_wells": ["B02"]}
    assert chip_text(ZView.MEASURED, z_block=block, field_record=None, well="B02") == "Plane 1 of 11 · measured by an earlier version"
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
    return viewer_ctx(state=app_state(image_view=image_view,
                                                 dataset=real(DatasetState, pipeline_info={"z": block} if block else {})))


#: A viewer's resolved frame with nothing recorded for the field: a 2-D member's depth, no record, no cut numbering.
_FRAME = SimpleNamespace(record=None, phase=False, numbers=None, total=None, depth=0)


def test_update_chip_sets_the_words_and_hides_the_chip_for_a_2d_dataset():
    from review.core.z_bar_view import update_chip
    from widgets.status_chip import StatusChip

    host = QWidget()
    host.show()
    chip = StatusChip("stale", host)
    update_chip(chip, _chip_ctx(MAX_BLOCK, PLANE_6), _FRAME, stage="Raw")
    assert chip.text() == "Raw · plane 6 of 11 · measured on max projection"
    assert chip.isVisible()
    update_chip(chip, _chip_ctx(None), _FRAME)
    assert chip.text() == ""
    assert not chip.isVisible()
    host.close()


# ── the identity label ───────────────────────────────────────────────────────────────────────────────────────────

def _label_ctx(block=None):
    return viewer_ctx(
        state=app_state(dataset=real(DatasetState, pipeline_info={"z": block} if block else {}, well_labels={}, well_paths={}),
                              image_table=real(ImageTableState), image_view=ImageViewState()),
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
    state = app_state(
        preview=SimpleNamespace(selected_well="A01", fluor={}, tophat_fluor={}, overlay={}, mask={}),
        review_image=SimpleNamespace(
            show_exclusion_layers=False,
            binary_mask=binary, tint_color=(255, 255, 255), show_outline=True, boundary_color=(250, 10, 10),
            selected_color=(255, 230, 64), zoom=1.0, pan_x=0.0, pan_y=0.0, base_pil=None, last_fluor_arr=None,
            include_edit_mode=False, crop_edit_mode=False, preserve_view_on_refresh=False,
            image_source="corrected", stage_before_look=None, mfi_by_nid={}, side_views=False, side_included=None,
            side_base_text=""),
        image_view=ImageViewState(),
        channel=real(ChannelState, active_image_channel="gfp", active_val_col="gfp_mean_intensity", active_channel="gfp",
                                fluor_channels=["gfp"], active_metric="mean_intensity", ratio_index={}),
        dataset=real(DatasetState, cache={}, well_paths={}, pipeline_info={}, crop_region=None),
        cell_gating=real(CellGatingState, fluor_gates={}, thresh_frac_on={}),
    )
    runtime = SimpleNamespace(review_image=SimpleNamespace(
        label=None, canvas=None, base_rgb=None, scale=None, color_swatches={}))
    status = _Status()
    named = {"_review_image_status": status, **(widgets or {})}
    return viewer_ctx(state=state, runtime=runtime, widgets=_Widgets(**named), window=SimpleNamespace(),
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
    from review.features.image_browser.review_image import display_view as R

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
    from review.features.image_browser.review_image import display_view as R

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
    return viewer_ctx(state=app_state(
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
    from review.features.image_browser.review_image import display_view as R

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
    from review.features.image_browser.review_image import display_view as R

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
    from review.features.image_browser.review_image import display_view as R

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
    from review.features.image_browser.review_image import display_view as R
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


def test_a_refresh_that_returns_early_greys_the_stepper_and_the_tools_under_a_look_only_view():
    """No well is selected, so the refresh returns before it draws anything. Under a plane view the stepper and the cell tools
    are greyed with their reasons whatever the last frame left them; under the measured view a tool that a look-only view
    greyed is put back saying nothing of it, and one disabled for another reason (no label map) is left as it was."""
    from review.features.image_browser.review_image import display_view as R

    buttons = _tool_buttons()
    ctx = _render_ctx(widgets=buttons)
    ctx.state.preview.selected_well = None
    ctx.runtime.review_image.label = QLabel()
    ctx.runtime.review_image.refresh_in_progress = False
    tools = ("_review_image_delete_btn", "_review_image_crop_btn", "_review_image_edit_btn")
    ctx.state.image_view.set_z_view(PLANE_2)
    R.refresh_review_image_ctx(ctx)
    stepper = buttons["_review_thresh_frac_stepper"]
    assert not stepper.isEnabled() and stepper.toolTip() == THRESHOLD_LOOK_ONLY
    assert [buttons[n].isEnabled() for n in tools] == [False, False, False]
    assert [buttons[n].toolTip() for n in tools] == [EDIT_LOOK_ONLY] * 3
    ctx.state.image_view.set_z_view(ZView.MEASURED)
    R.refresh_review_image_ctx(ctx)
    assert [buttons[n].isEnabled() for n in tools] == [True, True, True]
    assert [buttons[n].toolTip() for n in tools] == [f"{n} as usual" for n in tools]
    # Measured throughout: an early return touches no tool, so a no-label-map frame's disabled crop button stays disabled.
    buttons["_review_image_crop_btn"].setEnabled(False)
    buttons["_review_image_crop_btn"].setToolTip("no label map")
    R.refresh_review_image_ctx(ctx)
    assert [buttons[n].isEnabled() for n in tools] == [True, False, True]
    assert buttons["_review_image_crop_btn"].toolTip() == "no label map"


@pytest.mark.parametrize("early", ["no_well", "no_fov", "no_image"])
def test_every_early_return_greys_the_tools_under_a_look_only_view(early):
    """The refresh's three other early returns, each reached for real: with no FOV on the picker, and with no image for
    the frame."""
    from review.core.ui_helpers import set_combo_values
    from review.features.image_browser.review_image import display_view as R
    from PySide6.QtWidgets import QComboBox

    buttons = _tool_buttons()
    fov, tp = QComboBox(), QComboBox()
    ctx = _render_ctx(widgets={**buttons, "_review_image_fov_menu": fov, "_review_image_tp_menu": tp})
    ctx.runtime.review_image.label = QLabel()
    ctx.runtime.review_image.refresh_in_progress = False
    ctx.state.preview.selected_well = None if early == "no_well" else "A01"
    if early == "no_image":
        set_combo_values(fov, ["F001"])
        set_combo_values(tp, ["0"])
    ctx.state.image_view.set_z_view(PLANE_2)
    R.refresh_review_image_ctx(ctx)
    tools = ("_review_image_delete_btn", "_review_image_crop_btn", "_review_image_edit_btn")
    assert [buttons[n].isEnabled() for n in tools] == [False, False, False]
    assert [buttons[n].toolTip() for n in tools] == [EDIT_LOOK_ONLY] * 3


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
    update_chip(chip, _chip_ctx(bad), _FRAME)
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


# ── the Z bar under the image, through the real panel builder ───────────────────────────────────────────────────

H5, W5 = 40, 50
DISC5 = (slice(15, 25), slice(20, 32))             # the centre pixel (20, 25) is inside it
CENTRE = (20, 25)


def _write_stack(path, depth=5):
    """Plane *k* holds ``10 * (k + 1)`` in the disc and *k* outside it: every plane's centre pixel differs."""
    import tifffile

    arr = np.zeros((depth, H5, W5), np.uint16)
    for k in range(depth):
        arr[k] = k
        arr[k][DISC5] = 10 * (k + 1)
    tifffile.imwrite(path, arr, photometric="minisblack", metadata={"axes": "ZYX"})
    return path


def _write_2d(path, disc_value):
    import tifffile

    arr = np.ones((H5, W5), np.uint16)
    arr[DISC5] = disc_value
    tifffile.imwrite(path, arr)
    return path


def _write_mask(path):
    import tifffile

    arr = np.zeros((H5, W5), np.uint16)
    arr[DISC5] = 1
    tifffile.imwrite(path, arr)
    return path


# A plane run measured on index 1 (plane 2, whose disc reads 20): the saved corrected image is that plane.
PLANE_RUN = {"handling": "plane", "planes_total": 5, "plane_index": 1, "plane_indices": [1], "page0_wells": []}
LUT_0_100 = (0.0, 100.0)


def _grey(value):
    """The grey the fixed 0-100 brightness range gives *value* (the renderer's own arithmetic, written out)."""
    return int(value / 100.0 * 255)


class _World:
    """A built Segmentation panel on a one-field stack dataset, shown in a window."""

    def __init__(self, qtbot, tmp_path, *, block=PLANE_RUN, depth=5, with_raw=True, with_tophat=True):
        from PySide6.QtWidgets import QVBoxLayout

        from review.core.ui_helpers import set_combo_values
        from review.features.image_browser.review_image import display_view as R
        from review.features.preview.panel_view import build_review_image_panel
        from tests._minimal_shell import minimal_shell

        self.R = R
        self.qtbot = qtbot
        self.ctx, self.window = minimal_shell(qtbot)
        ctx = self.ctx
        self.window._ctx, self.window._app_state, self.window._features = ctx, ctx.state, ctx.features
        frame = QWidget()
        QVBoxLayout(frame)
        self.window.setCentralWidget(frame)
        build_review_image_panel(ctx, frame)
        self.window.resize(1100, 800)
        self.window.show()
        qtbot.waitExposed(self.window)
        from review.data import image_discovery as D

        D.invalidate_decode_cache()
        self.raw_path = _write_stack(tmp_path / "A01_GFP_F001_0.tif", depth)
        self.tophat_path = _write_2d(tmp_path / "A01_GFP_F001_0_tophat.tif", 20)
        self.mask_path = _write_mask(tmp_path / "A01_mask_F001_0.tif")
        key = ("F001", "0")
        ctx.state.dataset.data_dir = tmp_path
        csv = tmp_path / "A01.csv"
        csv.write_text("well,fov,timepoint,timepoint_hours,channel,nucleus_id,area_px,gfp_mean_intensity\n"
                       "A01,F001,0,0.0,gfp,1,120,25.0\n")
        ctx.state.repo.load_well("A01", csv)                       # the cell the mask outlines, as the run's CSV holds it
        pv = ctx.state.preview
        pv.selected_well = "A01"
        pv.fluor = {key: D.ImgRef(disk_path=self.raw_path)} if with_raw else {}
        pv.tophat_fluor = {key: D.ImgRef(disk_path=self.tophat_path)} if with_tophat else {}
        pv.mask = {key: D.ImgRef(disk_path=self.mask_path)}
        ctx.state.dataset.pipeline_info = {"available_timepoints": ["0"], **({"z": block} if block else {})}
        ctx.state.channel.active_image_channel = "gfp"
        ctx.state.image_view.lut_by_channel["gfp"] = LUT_0_100
        R._offer(ctx.widgets.get("_review_image_fov_menu"), ["F001"], set_combo_values)
        self.refresh()

    def refresh(self):
        self.R.refresh_review_image_ctx(self.ctx)

    @property
    def bar(self):
        return self.ctx.widgets.get("_review_image_z_bar")

    @property
    def chip(self):
        return self.ctx.widgets.get("_review_image_z_chip")

    @property
    def label(self):
        return self.ctx.runtime.review_image.label

    @property
    def status(self):
        return self.ctx.widgets.get("_review_image_status").text()

    def centre_pixel(self):
        """The grey of the displayed pixmap's pixel over the image's centre: what is on the screen, at the fixed 0-100
        brightness range (a change of Stage drops the channel's range, so it is put back and the frame drawn again)."""
        self.ctx.state.image_view.lut_by_channel["gfp"] = LUT_0_100
        self.refresh()
        pm = self.label.pixmap()
        image = pm.toImage()
        x = int((CENTRE[1] + 0.5) / W5 * pm.width())
        y = int((CENTRE[0] + 0.5) / H5 * pm.height())
        return image.pixelColor(x, y).red()

    def press(self, key):
        from PySide6.QtTest import QTest

        self.label.setFocus()
        QTest.keyClick(self.label, key)
        self.bar.flush()

    def wait_for_frame(self):
        """Until the step's decode has landed and the page was redrawn from it."""
        self.qtbot.waitUntil(lambda: not self.ctx.state.review_image.z_bridges and not self.bar._loading, timeout=10000)


@pytest.fixture
def world(qtbot, tmp_path):
    from review.data import image_discovery as D

    w = _World(qtbot, tmp_path)
    yield w
    D.invalidate_decode_cache()


def test_the_bar_sits_under_the_image(world):
    lay = world.bar.parentWidget().layout()
    canvas = world.ctx.runtime.review_image.canvas
    tools = world.ctx.widgets.get("_review_image_tools_row")
    at = lay.indexOf(canvas)
    assert at >= 0
    assert (lay.indexOf(world.bar), lay.indexOf(tools)) == (at + 1, at + 2)
    assert world.bar.isVisible()


def test_the_dataset_as_measured_shows_the_measured_image_and_says_so(world):
    # The saved corrected image of a plane run: plane 2 (the disc reads 20).
    assert world.centre_pixel() == _grey(20)
    assert world.chip.isVisible() and world.chip.text() == "As measured · plane 2 of 5"
    assert world.bar.scrubber.readout.text() == "2 / 5"                 # the slider opens on the measured plane


def test_pressing_period_shows_the_next_plane(world):
    from PySide6.QtCore import Qt

    world.press(Qt.Key_Period)
    world.wait_for_frame()
    assert world.ctx.state.image_view.z_view == ZView("plane", 2)
    assert world.centre_pixel() == _grey(30), "plane 3's disc, not the measured plane's 20 or page 0's 10"
    assert world.chip.text() == "Raw · plane 3 of 5 · not measured (measured on plane 2)"
    assert world.ctx.state.review_image.image_source == "raw"           # the corrected image exists only as measured
    assert world.chip.isVisible()


def test_stage_follows_a_step_and_comes_back(world):
    from PySide6.QtCore import Qt

    ri = world.ctx.state.review_image
    ri.image_source = "flatfield"
    world.press(Qt.Key_Period)
    world.wait_for_frame()
    assert ri.image_source == "raw" and ri.stage_before_look == "flatfield"
    assert world.chip.text() == "Raw · plane 3 of 5 · not measured (measured on plane 2)"
    world.bar.show_combo.setCurrentIndex(0)                              # Show: As measured
    world.bar.flush()
    world.wait_for_frame()
    assert ri.image_source == "flatfield" and ri.stage_before_look is None
    assert world.chip.text() == "Flat-field · as measured · plane 2 of 5"


def test_a_step_refreshes_the_bands_controls(world, monkeypatch):
    """The band's Stage control must say Raw and grey its other options: the listener refreshes the page's binder, before the
    decode has landed (nothing else redraws it in between)."""
    from PySide6.QtCore import Qt
    from ui.controls.binding import Binder

    page_binder = world.ctx.widgets.get("_review_image_binder")
    calls = []
    real = Binder.refresh
    monkeypatch.setattr(Binder, "refresh", lambda self, *a, **k: (calls.append(self is page_binder), real(self, *a, **k))[1])
    world.press(Qt.Key_Period)
    assert any(calls), "the Z view changed and the band's binder was not refreshed"
    world.wait_for_frame()


def test_a_look_only_frame_greys_the_cell_tools_and_the_threshold_with_their_reasons(world):
    from PySide6.QtCore import Qt

    world.press(Qt.Key_Period)
    world.wait_for_frame()
    for name in ("_review_image_delete_btn", "_review_image_crop_btn", "_review_image_edit_btn"):
        btn = world.ctx.widgets.get(name)
        assert not btn.isEnabled() and btn.toolTip() == EDIT_LOOK_ONLY
    stepper = world.ctx.widgets.get("_review_thresh_frac_stepper")
    assert not stepper.isEnabled() and stepper.toolTip() == THRESHOLD_LOOK_ONLY


def test_planes_do_not_share_a_cached_frame(world, monkeypatch):
    from review.data import image_discovery as D

    decodes = []
    real = D._preview_open_imgref_as_array
    monkeypatch.setattr(D, "_preview_open_imgref_as_array", lambda **kw: (decodes.append(kw.get("z")), real(**kw))[1])

    def show(index):
        world.ctx.state.image_view.set_z_view(ZView("plane", index))
        world.wait_for_frame()
        grey = world.centre_pixel()                      # pins the range and draws the frame again
        return world.label.pixmap().toImage().copy(), grey

    one, one_grey = show(0)
    three, three_grey = show(2)
    assert (one_grey, three_grey) == (_grey(10), _grey(30)), "plane 3's pixmap equals plane 1's"
    assert one != three
    world.qtbot.waitUntil(lambda: not world.ctx.state.review_image.z_bridges, timeout=10000)
    before = len(decodes)
    again, again_grey = show(0)
    assert again_grey == _grey(10) and again == one
    assert len(decodes) == before, f"plane 1 was decoded again: {decodes[before:]}"


def test_a_step_decodes_off_the_ui_thread_and_prefetches_its_neighbours(world, monkeypatch):
    from PySide6.QtCore import QThread
    from PySide6.QtWidgets import QApplication

    from review.data import image_discovery as D
    from review.domain.z_view import ZRead

    seen = []
    real = D._preview_open_imgref_as_array

    def spy(**kw):
        seen.append((kw.get("z"), QThread.currentThread() is QApplication.instance().thread()))
        return real(**kw)

    monkeypatch.setattr(D, "_preview_open_imgref_as_array", spy)
    world.ctx.state.image_view.set_z_view(ZView("plane", 2))
    world.qtbot.waitUntil(lambda: not world.ctx.state.review_image.z_bridges, timeout=10000)
    assert world.centre_pixel() == _grey(30)
    by_read = {read: on_ui for read, on_ui in seen if read is not None}
    assert by_read[ZRead("plane", 2)] is False, "the step's plane was decoded on the UI thread"
    # The planes two either side were decoded behind it (indexes 0, 1, 3, 4), none of them on the UI thread.
    assert {ZRead("plane", i) for i in (0, 1, 3, 4)} <= set(by_read)
    assert not any(by_read[ZRead("plane", i)] for i in (0, 1, 3, 4))


def test_the_first_decode_of_a_field_says_loading_once(world, monkeypatch):
    marks = []
    real = type(world.bar).set_loading
    monkeypatch.setattr(type(world.bar), "set_loading", lambda self, on: (marks.append(bool(on)), real(self, on))[1])
    world.ctx.state.image_view.set_z_view(ZView("plane", 3))
    world.wait_for_frame()
    world.ctx.state.image_view.set_z_view(ZView("plane", 4))
    world.wait_for_frame()
    assert marks == [True, False, False], marks                          # loading once; the second step in the field says none


def test_a_single_page_field_disables_the_bar_and_says_why(qtbot, tmp_path):
    w = _World(qtbot, tmp_path, depth=1)
    assert w.bar.isVisible() and not w.bar.isEnabled()
    assert w.bar.unavailable_reason() == "This field has one plane."
    assert w.bar.scrubber.back_button.toolTip() == "This field has one plane."
    assert w.ctx.state.image_view.z_view == ZView.MEASURED


def test_no_stacks_hides_the_bar_and_the_chip_and_changes_no_pixel(qtbot, tmp_path):
    w = _World(qtbot, tmp_path, block=None, depth=1)
    assert not w.bar.isVisible() and not w.chip.isVisible()
    assert w.centre_pixel() == _grey(20)                                  # the saved corrected image, drawn as it always was
    assert w.ctx.state.review_image.has_stacks is False


def test_a_missing_in_folder_says_planes_need_it(qtbot, tmp_path):
    w = _World(qtbot, tmp_path, with_raw=False)                           # an output-only copy: no raw member for the field
    assert w.bar.isVisible() and not w.bar.isEnabled()
    assert w.bar.unavailable_reason() == "Planes need the dataset's in/ folder."
    assert w.centre_pixel() == _grey(20)                                  # the measured image still draws


def test_a_plane_with_no_raw_member_is_not_replaced_by_the_measured_image(qtbot, tmp_path):
    w = _World(qtbot, tmp_path, with_raw=False)
    w.ctx.state.image_view.set_z_view(ZView("plane", 2))
    w.R.refresh_review_image_ctx(w.ctx)
    assert w.label.text() == "Planes need the dataset's in/ folder."
    assert w.label.pixmap().isNull()


def test_a_ragged_channel_shows_the_placeholder(qtbot, tmp_path):
    w = _World(qtbot, tmp_path, depth=3)                                  # GFP holds 3 planes; the run's other channel 5
    w.ctx.state.image_view.set_z_view(ZView("plane", 4))
    w.qtbot.waitUntil(lambda: not w.ctx.state.review_image.z_bridges, timeout=10000)
    w.R.refresh_review_image_ctx(w.ctx)
    assert w.label.text() == "(no plane 5 · GFP has 3)"
    assert w.label.pixmap().isNull()
    assert w.status == "(no plane 5 · GFP has 3)"
    assert w.bar.scrubber.readout.text() == "3 / 3"                       # the readout clamps to what this channel has
    # A channel with the plane draws it again.
    w.ctx.state.image_view.set_z_view(ZView("plane", 2))
    w.qtbot.waitUntil(lambda: not w.ctx.state.review_image.z_bridges, timeout=10000)
    assert w.label.text() == "" and w.centre_pixel() == _grey(30)


def test_shift_wheel_scrubs_and_the_plain_wheel_zooms(world):
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QWheelEvent
    from PySide6.QtWidgets import QApplication

    def wheel(x, y, modifiers):
        ev = QWheelEvent(QPointF(5, 5), QPointF(5, 5), QPoint(0, 0), QPoint(x, y), Qt.NoButton, modifiers,
                         Qt.NoScrollPhase, False)
        QApplication.sendEvent(world.label, ev)

    ri = world.ctx.state.review_image
    zoom0 = float(ri.zoom)
    wheel(0, 120, Qt.NoModifier)
    assert float(ri.zoom) > zoom0 and world.ctx.state.image_view.z_view == ZView.MEASURED, "the plain wheel zooms"
    zoom1 = float(ri.zoom)
    wheel(0, 120, Qt.ShiftModifier)                                       # a Shift wheel on the vertical axis
    world.bar.flush()
    assert world.ctx.state.image_view.z_view == ZView("plane", 2) and float(ri.zoom) == zoom1
    wheel(-120, 0, Qt.ShiftModifier)                                      # and Qt's Shift-swapped horizontal axis, the other way
    world.bar.flush()
    assert world.ctx.state.image_view.z_view == ZView("plane", 1)
    world.wait_for_frame()


def test_a_dataset_swap_reads_as_measured_in_the_bar_and_the_image(world):
    from PySide6.QtCore import Qt

    world.press(Qt.Key_Period)
    world.wait_for_frame()
    assert world.bar.show_combo.currentText() == "One plane" and world.centre_pixel() == _grey(30)
    ri = world.ctx.state.review_image
    ri.image_source = "raw"
    ri.stage_before_look = "flatfield"
    world.ctx.state.image_view.reset_for_new_dataset()                    # announces nothing: it runs mid-swap
    ri.clear_caches()                                                     # what the load's on_dataset_loaded does next
    world.refresh()
    assert world.ctx.state.image_view.z_view == ZView.MEASURED
    assert world.bar.show_combo.currentText() == "As measured"
    assert world.bar.scrubber.readout.text() == "2 / 5"                   # back on the measured plane
    assert not world.bar.scrubber.slider.isEnabled()
    assert world.chip.text() == "Flat-field · as measured · plane 2 of 5"
    assert ri.image_source == "flatfield", "the stage the user chose before the look comes back with the view"


def test_a_corrupt_member_is_named_on_the_frame(qtbot, tmp_path):
    w = _World(qtbot, tmp_path)
    w.tophat_path.write_bytes(b"this is not a tiff")
    from review.data import image_discovery as D

    D.invalidate_decode_cache()
    w.ctx.state.review_image.clear_caches()
    w.refresh()
    assert w.status == f"Could not render review image ({w.tophat_path.name} could not be decoded: the file may be corrupt or truncated)."


def test_a_missing_codec_is_named_on_the_frame(qtbot, tmp_path, monkeypatch):
    import sys

    import tifffile

    w = _World(qtbot, tmp_path)

    def no_codec(self, *a, **k):
        raise ValueError("<COMPRESSION.LZW: 5> requires the 'imagecodecs' package")

    monkeypatch.setattr(tifffile.TiffPage, "asarray", no_codec)
    monkeypatch.setattr(tifffile.TiffPageSeries, "asarray", no_codec)
    from review.data import image_discovery as D

    D.invalidate_decode_cache()
    w.ctx.state.review_image.clear_caches()
    w.refresh()
    sentence = (f"{w.tophat_path.name} is stored with LZW compression, which needs the imagecodecs package, and it is not "
                f"installed in this Python ({sys.executable}). Install the version requirements-remote.txt pins.")
    assert w.status == f"Could not render review image ({sentence})."


def test_a_missing_plane_of_a_stack_is_named_on_the_frame(qtbot, tmp_path, monkeypatch):
    """A Z read the door raises for (not a ``None``): the page must not let it escape the refresh."""
    from review.data import image_discovery as D
    from review.data.zip_members import ZReadError

    w = _World(qtbot, tmp_path)
    real = D._preview_open_imgref_as_array

    def fail_on_a_read(**kw):
        if kw.get("z") is not None and kw["z"].kind == "plane" and kw["z"].plane_index == 3:
            raise ZReadError("plane 4 is not in this member (read: plane 3)")
        return real(**kw)

    monkeypatch.setattr(D, "_preview_open_imgref_as_array", fail_on_a_read)
    w.ctx.state.image_view.set_z_view(ZView("plane", 3))
    w.qtbot.waitUntil(lambda: not w.ctx.state.review_image.z_bridges, timeout=10000)
    assert w.status == "Could not render review image (plane 4 is not in this member)."


def test_the_phone_offers_show_in_the_controls_sheet(world):
    """Show has no room on the phone's bar; the page's band carries it for the phone form, and it drives the bar."""
    from widgets import form_registry
    from widgets.labeled_combo import LabeledComboBox

    group = next(g for g in form_registry.declared(form_registry.CUSTOM)
                 if g.objectName() == "ControlBandGroup" and g.findChild(LabeledComboBox) is not None
                 and g.findChild(LabeledComboBox).label() == "Show")
    assert group.isHidden()
    form_registry.custom_apply(group)(True)
    assert not group.isHidden()
    box = group.findChild(LabeledComboBox)
    assert [box.itemText(i) for i in range(box.count())] == ["As measured", "One plane", "Max projection", "Mean projection"]
    box.setCurrentIndex(2)                                                # Max projection
    world.bar.flush()
    assert world.ctx.state.image_view.z_view == ZView("max")
    world.wait_for_frame()
    world.ctx.state.image_view.set_z_view(ZView.MEASURED)                 # changed elsewhere: the control follows
    assert box.currentIndex() == 0
    form_registry.custom_apply(group)(False)
    assert group.isHidden()


def _phone_show_group():
    from widgets import form_registry
    from widgets.labeled_combo import LabeledComboBox

    return next(g for g in form_registry.declared(form_registry.CUSTOM)
                if g.objectName() == "ControlBandGroup" and g.findChild(LabeledComboBox) is not None
                and g.findChild(LabeledComboBox).label() == "Show")


def test_a_two_d_dataset_does_not_offer_show_on_a_phone(qtbot, tmp_path):
    """No stacks, no Show: on a phone the item stays hidden, so it cannot force Stage to Raw or grey the cell tools."""
    from widgets import form_registry

    w = _World(qtbot, tmp_path, block=None, depth=1)
    group = _phone_show_group()
    form_registry.custom_apply(group)(True)
    assert group.isHidden()
    assert w.ctx.widgets.get_or_none("_review_image_z_bar").isHidden()


def test_phone_show_goes_when_a_dataset_swap_leaves_no_stacks(world):
    """On a phone, swapping to a dataset of 2-D images hides Show through the page's own refresh, not by a direct call."""
    from widgets import form_registry

    group = _phone_show_group()
    form_registry.custom_apply(group)(True)
    assert not group.isHidden() and group.isEnabled()
    ctx = world.ctx
    ctx.state.dataset.pipeline_info = {"available_timepoints": ["0"]}
    ctx.state.preview.fluor = dict(ctx.state.preview.tophat_fluor)
    ctx.state.image_view.reset_for_new_dataset()
    ctx.state.review_image.clear_caches()
    world.refresh()
    assert group.isHidden()
    form_registry.custom_apply(group)(False)


def test_phone_show_is_greyed_with_the_bars_reason_on_a_one_plane_field(world):
    """A refresh onto a field of one plane disables the phone's Show with the bar's own reason."""
    from review.core.z_bar_view import ONE_PLANE
    from review.data import image_discovery as D
    from widgets import form_registry

    group = _phone_show_group()
    form_registry.custom_apply(group)(True)
    assert group.isEnabled()
    _write_2d(world.raw_path, 20)                                         # the field's raw member is now a single page
    D.invalidate_decode_cache()
    world.ctx.state.review_image.clear_caches()
    world.refresh()
    assert not group.isHidden()
    assert world.bar.unavailable_reason() == ONE_PLANE
    assert not group.isEnabled() and group.toolTip() == ONE_PLANE
    form_registry.custom_apply(group)(False)
