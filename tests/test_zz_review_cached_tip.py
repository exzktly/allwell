from tests.test_thresh_spots3d_edit_is_applied_and_saved import CHANNEL, VOLUME, plane_gating  # noqa: F401


def test_cached_voxel_box_takes_volume_tip(plane_gating):  # noqa: F811
    from review.core.channel_state_controller import ON_VOXELS_TIP
    from review.features.home.cell_gating.controller import _cell_gating_build_channel_controls
    ctx, _ = plane_gating
    box = ctx.runtime.cell_gating.thresh_count_edits[CHANNEL]
    assert box.toolTip() != ON_VOXELS_TIP
    ctx.state.dataset.pipeline_info = dict(ctx.state.dataset.pipeline_info or {}, z=dict(VOLUME))
    _cell_gating_build_channel_controls(ctx)
    assert ctx.runtime.cell_gating.thresh_count_edits[CHANNEL] is box, "the cached box is reused"
    assert box.toolTip() == ON_VOXELS_TIP
