"""R9: the smFISH page's two sources, through the real page builder in the minimal shell (CLAUDE.md §7.8 rule 3).

Under *As measured* the page draws the run's LoG output and counts spots on it. Under a plane or a projection it draws the
smFISH channel's raw input at that view, with the outlines dashed and the spot tools off, because the run's LoG image of
another plane does not exist. Qt, the minimal shell, no ``ReviewApp``.

The five-plane input holds ``10 * (k + 1)`` in the nucleus (and ``k`` outside) on plane *k*; the LoG output holds 777 in
the nucleus and 4 outside, a number no plane, projection or page 0 can give, so each answer names its source.
"""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

import numpy as np
import pytest
import tifffile

pytest.importorskip("PySide6")

from review.core.ui_helpers import refresh_empty_state_pages  # noqa: E402
from review.domain.z_view import ZView  # noqa: E402

H, W = 24, 32
NUCLEUS = (slice(8, 16), slice(10, 22))
LOG_VALUE, LOG_OUTSIDE = 777.0, 4.0
MEMBER = "exp_mcherry_A01_1_24h"
MASK_MEMBER = "exp_mcherry_A01_1_24h_labels.tif"


def _tif(arr: np.ndarray) -> bytes:
    buf = io.BytesIO()
    tifffile.imwrite(buf, arr, photometric="minisblack")
    return buf.getvalue()


def _zip(path: Path, members: dict[str, bytes]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_STORED) as zf:
        for name, data in members.items():
            zf.writestr(name, data)


def _input_stack() -> np.ndarray:
    stack = np.zeros((5, H, W), np.uint16)
    for k in range(5):
        stack[k] += k
        stack[k][NUCLEUS] = 10 * (k + 1)
    return stack


def _log_image() -> np.ndarray:
    log = np.full((H, W), LOG_OUTSIDE, np.float32)
    log[NUCLEUS] = LOG_VALUE
    return log


def _dataset(root: Path, z_block: dict | None, *, stack: bool = True) -> Path:
    """``root/in/A01.zip`` (the smFISH channel's raw input), ``root/out/A01_out.zip`` (LoG output and labels) and the sidecar."""
    from tests.fixtures.mini_dataset import build_mini_dataset

    out = build_mini_dataset(root / "out", with_smfish=True)
    info = json.loads((out / "pipeline_info.json").read_text())
    info.update({"schema": "experiment:channel:well:fov:timepoint", "fov_index": 3, "tp_index": 4,
                 "available_timepoints": ["24h"], "smfish_tokens": ["mcherry"]})
    if z_block is not None:
        info["z"] = z_block
    (out / "pipeline_info.json").write_text(json.dumps(info))
    labels = np.zeros((H, W), np.uint16)
    labels[NUCLEUS] = 1
    _zip(root / "in" / "A01.zip", {f"{MEMBER}.tif": _tif(_input_stack() if stack else _input_stack()[2])})
    _zip(out / "A01_out.zip", {f"{MEMBER}_smfish.tif": _tif(_log_image()), MASK_MEMBER: _tif(labels)})
    return out


MAX_BLOCK = {"handling": "max", "planes_total": 5, "plane_indices": [0, 1, 2, 3, 4]}


def _page(qtbot, tmp_path, z_block=MAX_BLOCK, *, stack=True, extra=None):
    from review.features.smfish import tab_view
    from tests._minimal_shell import build_page

    out = _dataset(tmp_path, z_block, stack=stack)
    ctx, window, _frame, _bands = build_page(qtbot, "smFISH", out)
    ctx.state.dataset.in_dir = tmp_path / "in"
    ctx.state.dataset.pipeline_info.update(extra or {})      # blocks the sidecar reader does not carry (``field_quality``)
    ctx.state.selection.selected_wells = {"A01"}
    tab_view.smfish_sync_from_app(ctx)
    refresh_empty_state_pages(ctx.window)         # the page body is on screen once a well is selected, as in the app
    return ctx


@pytest.fixture
def page(qtbot, tmp_path):
    return _page(qtbot, tmp_path)


def _shown(ctx) -> np.ndarray:
    return ctx.runtime.smfish.current_log_img


def test_as_measured_reads_the_log_output(page):
    shown = _shown(page)
    assert shown.shape == (H, W)
    assert float(shown[NUCLEUS][0, 0]) == LOG_VALUE and float(shown[0, 0]) == LOG_OUTSIDE   # not an input plane (10..50, 0..4)
    assert page.state.smfish.looking_at_input is False


def test_a_plane_view_reads_the_input_plane(page):
    page.state.image_view.set_z_view(ZView("plane", 2))
    shown = _shown(page)
    assert float(shown[NUCLEUS][0, 0]) == 30.0 and float(shown[0, 0]) == 2.0     # not the LoG output's 777 and 4, nor page 0
    assert np.array_equal(shown, _input_stack()[2].astype(np.float32))
    assert page.state.smfish.looking_at_input is True
    assert "Plane 3 of 5 · measured on max projection" in page.widgets.get("_smfish_status_label").text()


def test_a_projection_view_reads_the_input_projection(page):
    page.state.image_view.set_z_view(ZView("max"))
    assert float(_shown(page)[NUCLEUS][0, 0]) == 50.0 and float(_shown(page)[0, 0]) == 4.0
    page.state.image_view.set_z_view(ZView("mean"))
    assert float(_shown(page)[NUCLEUS][0, 0]) == 30.0


def test_the_status_line_says_what_the_run_measured_under_as_measured(page):
    assert page.widgets.get("_smfish_status_label").text().endswith("As measured · max of 5 planes")


def _spot_tools(ctx):
    return {"threshold": ctx.widgets.get_or_none("_smfish_threshold_edit"),
            "overlays": ctx.widgets.get_or_none("_smfish_overlay_btn"),
            "cdf": ctx.widgets.get_or_none("_smfish_cdf_btn"),
            "apply": ctx.widgets.get_or_none("_smfish_apply_btn")}


def test_spot_tools_are_disabled_off_measured(page):
    from review.features.smfish.controls import SPOTS_OFF

    assert SPOTS_OFF == "Switch Show to As measured to count spots."
    tools = _spot_tools(page)
    assert all(w.isEnabled() for w in tools.values())
    page.state.image_view.set_z_view(ZView("plane", 3))
    for name, widget in tools.items():
        assert not widget.isEnabled(), name
        assert widget.toolTip().endswith(SPOTS_OFF), name
    page.state.image_view.set_z_view(ZView.MEASURED)
    for name, widget in tools.items():
        assert widget.isEnabled(), name


def _most_points(ax) -> int:
    """The most points any collection on *ax* holds: the spot scatter's, or a contour's single anchor point."""
    return max((len(c.get_offsets()) for c in ax.collections), default=0)


def test_no_spot_is_drawn_or_counted_on_an_input_plane(page):
    from review.features.smfish import tab_view

    page.state.smfish.threshold = "0"                   # every labelled pixel of the LoG image is above it
    tab_view._smfish_redraw(page)
    ax = page.runtime.smfish.ax_img
    assert ax.get_title() == "Spots above threshold: 96" and _most_points(ax) == 96
    page.state.image_view.set_z_view(ZView("plane", 3))
    assert ax.get_title() == "Switch Show to As measured to count spots."
    assert _most_points(ax) < 96            # no spot circle: only the outline is left


def test_the_outlines_of_an_input_plane_are_dashed(page):
    ax = page.runtime.smfish.ax_img
    page.state.image_view.set_z_view(ZView("plane", 3))
    dashed = [c for c in ax.collections if c.get_linestyle()[0][1] is not None]
    assert dashed, "the mask's outline should be drawn on the input plane"
    assert all(c.get_linestyle()[0][1] for c in dashed)
    page.state.image_view.set_z_view(ZView.MEASURED)
    outlines = [c for c in ax.collections if c.get_edgecolor().size and tuple(c.get_edgecolor()[0][:3]) == (1.0, 0.0, 0.0)]
    assert outlines and all(c.get_linestyle()[0][1] is None for c in outlines)


def _scroll(ctx, *, shift: bool):
    from matplotlib.backend_bases import MouseEvent

    from review.features.smfish import tab_view

    ax, canvas = ctx.runtime.smfish.ax_img, ctx.runtime.smfish.canvas_img
    x, y = ax.transData.transform((W / 2, H / 2))
    event = MouseEvent("scroll_event", canvas, x, y, button="up", key="shift" if shift else None, step=1)
    assert event.inaxes is ax
    tab_view._smfish_on_img_scroll(ctx, event)


def test_shift_scroll_scrubs_and_plain_scroll_zooms(page):
    bar = page.widgets.get("_smfish_z_bar")
    before = page.runtime.smfish.ax_img.get_xlim()
    _scroll(page, shift=False)
    assert page.runtime.smfish.ax_img.get_xlim() != before                 # the plain wheel zoomed
    assert page.state.image_view.z_view == ZView.MEASURED                  # and stepped nothing
    zoomed = page.runtime.smfish.ax_img.get_xlim()
    _scroll(page, shift=True)
    bar.flush()
    assert page.state.image_view.z_view == ZView("plane", 1)               # one plane on from the slider's opening plane 1
    assert page.runtime.smfish.ax_img.get_xlim() == zoomed                 # and did not zoom
    _scroll(page, shift=True)
    bar.flush()
    assert page.state.image_view.z_view == ZView("plane", 2)
    assert np.array_equal(_shown(page), _input_stack()[2].astype(np.float32))


def test_a_dataset_swap_with_a_plane_chosen_reads_as_measured(page):
    from review.features.smfish import tab_view

    page.state.image_view.set_z_view(ZView("plane", 3))
    bar = page.widgets.get("_smfish_z_bar")
    assert bar.view() == ZView("plane", 3) and page.state.smfish.looking_at_input
    page.state.image_view.reset_for_new_dataset()          # mid-swap: announces nothing
    tab_view.smfish_sync_from_app(page)                    # the refresh that follows a load
    assert bar.view() == ZView.MEASURED
    assert float(_shown(page)[NUCLEUS][0, 0]) == LOG_VALUE
    assert page.state.smfish.looking_at_input is False
    assert all(w.isEnabled() for w in _spot_tools(page).values())


def test_a_second_dataset_is_not_read_through_the_first_ones_input_members(page, tmp_path):
    """The page's input-member cache is emptied by ``smfish_sync_from_app``: dataset b holds the same well, field and
    timepoint as a with different values (1000 + k per plane), so a cache kept across the swap reads a's plane 2 (30)."""
    from review.features.smfish import tab_view

    page.state.image_view.set_z_view(ZView("plane", 2))
    assert float(_shown(page)[NUCLEUS][0, 0]) == 30.0                    # a, read and cached
    assert page.runtime.smfish.frame_cache
    root_b = tmp_path / "b"
    out_b = _dataset(root_b, MAX_BLOCK)
    stack_b = np.stack([np.full((H, W), 1000 + k, np.uint16) for k in range(5)])
    _zip(root_b / "in" / "A01.zip", {f"{MEMBER}.tif": _tif(stack_b)})
    page.state.dataset.data_dir = out_b
    page.state.dataset.in_dir = root_b / "in"
    page.state.dataset.pipeline_info.update(json.loads((out_b / "pipeline_info.json").read_text()))
    page.state.image_view.reset_for_new_dataset()
    tab_view.smfish_sync_from_app(page)
    page.state.image_view.set_z_view(ZView("plane", 2))
    assert float(_shown(page)[NUCLEUS][0, 0]) == 1002.0


def test_an_open_cdf_popup_follows_a_plane_view_to_no_spots(page):
    """With the CDF popup open, choosing a plane replaces its curve with the spots-off sentence; As measured brings it back."""
    from review.features.smfish import controls, tab_view

    tab_view._smfish_open_cdf_popup(page)                        # non-modal show
    ax = page.runtime.smfish.cdf_ax
    assert ax is not None and len(ax.lines) == 1                 # the CDF of the LoG output
    page.state.image_view.set_z_view(ZView("plane", 3))
    ax = page.runtime.smfish.cdf_ax
    assert [t.get_text() for t in ax.texts] == [controls.SPOTS_OFF] and len(ax.lines) == 0
    page.state.image_view.set_z_view(ZView.MEASURED)
    ax = page.runtime.smfish.cdf_ax
    assert len(ax.lines) == 1 and [t.get_text() for t in ax.texts] == []
    page.runtime.smfish.cdf_popup.close()


def test_a_best_focus_run_names_the_recorded_plane_and_reads_the_input_plane_asked_for(qtbot, tmp_path):
    record = {"field_quality": {"wells": {"A01": {"fields": [{"fov": "1", "timepoint": "24h", "best_focus_plane_index": 3}]}}}}
    ctx = _page(qtbot, tmp_path, {"handling": "best_focus", "planes_total": 5}, extra=record)
    status = ctx.widgets.get("_smfish_status_label")
    assert status.text().endswith("As measured \u00b7 best-focus plane 4 of 5")
    assert ctx.widgets.get("_smfish_z_bar").scrubber.slider.value() == 3          # the bar opens at the measured plane
    ctx.state.image_view.set_z_view(ZView("plane", 1))
    assert float(_shown(ctx)[NUCLEUS][0, 0]) == 20.0                                # the view's plane, not the recorded one
    assert status.text().endswith("Plane 2 of 5 \u00b7 not measured (measured on best-focus plane 4)")


def test_a_plane_the_input_does_not_have_is_named(page):
    page.state.image_view.set_z_view(ZView("plane", 8))
    assert _shown(page) is None
    texts = [t.get_text() for t in page.runtime.smfish.ax_img.texts]
    assert texts == ["(no plane 9 · MCHERRY has 5)"]


def test_a_dataset_of_2d_images_has_no_bar_and_keeps_every_tool(qtbot, tmp_path):
    ctx = _page(qtbot, tmp_path, None, stack=False)
    assert ctx.widgets.get("_smfish_z_bar").isHidden()
    ctx.state.image_view.set_z_view(ZView("plane", 2))     # another viewer's choice means nothing here
    assert float(_shown(ctx)[NUCLEUS][0, 0]) == LOG_VALUE
    assert ctx.state.smfish.looking_at_input is False
    assert all(w.isEnabled() for w in _spot_tools(ctx).values())
    assert ctx.widgets.get("_smfish_status_label").text() == "Loaded A01, field 1, 24 h."


def test_the_phone_show_item_drives_the_bar(page):
    from PySide6.QtWidgets import QComboBox

    item = page.widgets.get("_smfish_phone_show")
    box = item.findChild(QComboBox)
    box.setCurrentIndex(2)                                  # Max projection
    assert page.state.image_view.z_view == ZView("max")


def test_the_phone_show_item_is_offered_only_on_a_phone_and_only_for_stacks(page):
    from review.features.smfish import zbar_view
    from widgets import form_registry

    item = page.widgets.get("_smfish_phone_show")
    assert item.isHidden()                                   # the desk: the bar holds Show
    form_registry.custom_apply(item)(True)
    assert not item.isHidden() and item.isEnabled()
    zbar_view.sync_z_bar(page, stacks=False, depth=0, measured_index=None, no_input_reason="")
    assert item.isHidden()                                   # a dataset of 2-D images offers no Show
    zbar_view.sync_z_bar(page, stacks=True, depth=1, measured_index=None, no_input_reason="")
    assert not item.isHidden() and not item.isEnabled()      # one plane: greyed with the bar's reason
    form_registry.custom_apply(item)(False)


def test_a_press_of_apply_off_measured_counts_nothing(page, monkeypatch):
    """The bound handler (what the band's button calls) refuses and says why; under As measured it applies."""
    from review.features.smfish import tab_view

    calls = []
    monkeypatch.setattr(tab_view, "_smfish_apply_to_all", lambda ctx: calls.append(ctx))
    binder = page.widgets.get("_smfish_binder")
    apply_spec = next(b.spec for b in binder.controls() if b.spec.id == "apply")
    page.state.image_view.set_z_view(ZView("plane", 3))
    apply_spec.on_press(binder.store)
    assert calls == [] and page.widgets.get("_smfish_status_label").text() == "Switch Show to As measured to count spots."
    page.state.image_view.set_z_view(ZView.MEASURED)
    apply_spec.on_press(binder.store)
    assert calls == [page]
