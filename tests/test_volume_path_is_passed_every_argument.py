"""``process_image_group`` hands a volume group to ``process_volume_group`` argument by argument.

Forwarding ``**locals()`` into a signature ending ``**_not_used`` let a parameter renamed on either side fall silently to
its default. Every parameter is now named at the call, and each must arrive with the value the group was given.
"""

from __future__ import annotations

import inspect
from types import SimpleNamespace

import process_microscopy as pm
from pipeline.zstack_volume import process_volume_group

_VOLUME = inspect.signature(process_volume_group).parameters


def test_the_volume_path_accepts_no_unnamed_arguments():
    assert [p.name for p in _VOLUME.values() if p.kind is inspect.Parameter.VAR_KEYWORD] == []


def test_every_volume_parameter_is_a_parameter_of_the_group_function():
    group = inspect.signature(pm.process_image_group).parameters
    assert [n for n in _VOLUME if n != "steps" and n not in group] == []


def test_every_argument_reaches_the_volume_path_unchanged(monkeypatch):
    names = list(inspect.signature(pm.process_image_group).parameters)
    given = {name: object() for name in names}
    given["z_spec"] = SimpleNamespace(handling="volume")
    got: dict = {}

    def capture(steps, **kwargs):
        got.update(kwargs)
        return [], {}

    monkeypatch.setattr(pm, "process_volume_group", capture)
    pm.process_image_group(**given)
    expected = [n for n in _VOLUME if n != "steps"]
    assert sorted(got) == sorted(expected)
    assert [n for n in expected if got[n] is not given[n]] == []
