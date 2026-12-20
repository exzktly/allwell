"""The one place that decides whether a test of the *real* tracking linker runs, skips or fails.

Trackastra, Torch, Motile and the model weights are not in the test stack (``tests/requirements-dev.txt``), so every
test that links with the real thing asks here first. Where they are missing the test **skips with the reason**, which is
right on a developer's machine and wrong in the one CI job that exists to run them: there a skip reads as run and is not.
``ALLWELL_TRACK_REQUIRED=1`` (the slow lane's ``real-linker`` job sets it) turns every such skip into a failure that
carries the same reason, the way ``ALLWELL_PUBLIC_DATA_REQUIRED=1`` does for the public datasets
(``tests/_public_data.py``); the decision itself is ``tests/_skip_or_fail.py``'s, shared by both.
Every test that asks here carries ``@pytest.mark.real_linker``, which the job selects by.
"""
from __future__ import annotations

import importlib.util

from pipeline import tracking as trk
from tests._skip_or_fail import skip_or_fail

REQUIRED_VAR = "ALLWELL_TRACK_REQUIRED"


def unavailable(reason: str) -> None:
    """End the test: a skip naming *reason*, or a failure naming it when ``ALLWELL_TRACK_REQUIRED=1``."""
    skip_or_fail(reason, REQUIRED_VAR, failure_prefix=f"{REQUIRED_VAR}=1 and the real tracking linker is not usable: ")


def require_packages(*names: str) -> None:
    """Skip (or fail when required) unless each of *names* can be imported in this interpreter."""
    for name in names:
        if importlib.util.find_spec(name) is None:
            unavailable(f"{name} is not installed here; this test has not been run")


def require_weights(model: str) -> None:
    """Skip (or fail when required) unless *model*'s weights folder is complete on this host."""
    try:
        trk.weights_path(model)
    except trk.TrackingUnavailable as err:
        unavailable(f"the {model} weights are not on this host ({err}); this test has not been run")


def require_real_linker(model: str, *, motile: bool = False) -> None:
    """Torch and Trackastra (and Motile for ``ilp``) importable here, and *model*'s weights on this host."""
    require_packages("torch", "trackastra", *(("motile",) if motile else ()))
    require_weights(model)
