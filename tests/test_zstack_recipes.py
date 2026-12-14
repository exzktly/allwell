"""What a saved recipe keeps of a converter's Z settings, and what a queued job keeps (Z-stack row I10d).

A recipe drops the Z-planes ticked (planes are named by one acquisition, and the next file may be shallower) and
keeps the every-nth-plane stride and the Z stacks choice (protocol settings), as it drops the timepoint pick and
keeps the timepoint stride. The recipe cases go through the real ``recipe_from_chain``; the page case restores a
recipe-made spec through the real ND2 controller's ``show_job``. No ``collect_spec`` / queue round trip happens here:
the queued-job round trip for the stride and the pick belongs to row I10a, which adds those controls.
"""

from __future__ import annotations

import pytest

from services.job_queue import JobQueue, JobSpec
from services.job_recipes import recipe_from_chain


def _convert_chain(params: dict) -> list[JobSpec]:
    q = JobQueue()
    q.add(JobSpec(id="c", kind="nd2_import", label="c", spec={
        "source": "/scope/run7.nd2", "destination": "/scope/run7_dataset", "params": params}))
    return q.jobs


_PARAMS = {"experiment": "run7", "z_import": "max_projection", "z_plane_stride": 2, "z_plane_indices": [0, 2]}


def test_a_recipe_drops_the_plane_pick_and_says_so():
    recipe = recipe_from_chain("r", _convert_chain(dict(_PARAMS)), "c")
    assert recipe.steps[0].spec["params"]["z_plane_indices"] == []
    assert "Convert ND2: left out the Z-planes picked, which each file holds for itself." in recipe.notes


def test_a_recipe_keeps_the_stride_and_the_z_choice():
    params = recipe_from_chain("r", _convert_chain(dict(_PARAMS)), "c").steps[0].spec["params"]
    # Writing "" here (the reset for a non-list) would reach ConversionParams(z_plane_stride="").
    assert params["z_plane_stride"] == 2
    assert params["z_import"] == "max_projection"


def test_a_recipe_with_no_pick_says_nothing_about_planes():
    params = dict(_PARAMS, z_plane_indices=[])
    recipe = recipe_from_chain("r", _convert_chain(params), "c")
    assert not any("Z-planes" in note for note in recipe.notes)


@pytest.fixture
def nd2_controller(qapp):
    from datasets.nd2_import.controller import Nd2ImportController

    ctrl = Nd2ImportController(on_open_in_analyze=lambda *_a: None, on_add_to_queue=lambda *_a: None)
    try:
        yield ctrl
    finally:
        ctrl.shutdown()
        ctrl.page.deleteLater()


def test_a_recipe_made_job_restores_the_z_choice_on_the_page(nd2_controller, monkeypatch):
    recipe = recipe_from_chain("r", _convert_chain(dict(_PARAMS)), "c")
    received = []
    real = nd2_controller.page.set_params
    monkeypatch.setattr(nd2_controller.page, "set_params", lambda p: (received.append(p), real(p))[1])
    nd2_controller.show_job(recipe.steps[0].spec)
    assert len(received) == 1
    # The reset pick reaches the page as the default, every plane; an un-dropped [0, 2] would arrive as (0, 2).
    assert received[0].z_plane_indices == ()
    assert received[0].z_plane_stride == 2
    assert received[0].z_import == "max_projection"
    assert nd2_controller.page.params().z_import == "max_projection"
