"""Tracking options are not part of a well's settings key, but four of them are part of a remote run's address
(tracker rows D8 and decision 12).

A well measured under some settings is the same well whether or not its cells were linked afterwards, so none of the
five tracking options may change :func:`pipeline.cli_args.settings_key_from_argv`: keying on one would segment a plate
again to change how it is linked. The remote run's address is the other way round: a run with tracking must never
re-attach to a finished run without it, so ``--track`` and its three companions change
:func:`services.remote_run_id.pipeline_argv_digest`; ``--track_python`` is the host's own path and does not.
"""

from __future__ import annotations

import pytest

from pipeline.cli_args import settings_key_from_argv
from services.remote_run_id import pipeline_argv_digest

_BASE = ["--input_dir", "/in", "--output_dir", "/out", "--nuclear_token", "DAPI", "--fluor_tokens", "GFP",
         "--filename_schema", "experiment:channel:well:fov:timepoint", "--filename_sep", "_"]
_LAUNCHER = ["python", "process_microscopy.py"]


def _key(extra):
    key = settings_key_from_argv([*_BASE, *extra])
    assert key, "the key could not be computed, so equality below would compare nothing to nothing"
    return key


def _digest(extra):
    return pipeline_argv_digest([*_LAUNCHER, *_BASE, *extra])


@pytest.mark.parametrize("extra", [
    ["--track", "greedy"],
    ["--track_model", "ctc"],
    ["--track_no_drift"],
    ["--track_interval_min", "30"],
])
def test_a_tracking_option_changes_the_run_address_and_not_the_settings_key(extra):
    assert _key(extra) == _key([])
    assert _digest(extra) != _digest([])


def test_the_hosts_own_interpreter_changes_neither():
    assert _key(["--track_python", "/x/python"]) == _key([])
    assert _digest(["--track_python", "/x/python"]) == _digest([])
    assert _digest(["--track_python", "/x/python", "--track", "greedy"]) == _digest(["--track", "greedy"])


def test_each_option_is_its_own_address():
    runs = ([], ["--track", "greedy"], ["--track", "ilp"], ["--track", "greedy", "--track_model", "ctc"],
            ["--track", "greedy", "--track_no_drift"], ["--track", "greedy", "--track_interval_min", "30"])
    assert len({_digest(e) for e in runs}) == len(runs)
