"""The tracking models' names, which of them link a whole volume, and how to say where to set them up: stdlib only.

Here and not in ``pipeline.tracking``, which imports pandas, because three callers that must not import it need these
names: the pipeline's own ``pipeline_info.json`` block (``pipeline.tracking_launch``), the Analyze form and the step.
"""

from __future__ import annotations

import os
from collections.abc import Mapping

#: The pretrained models the bootstrap fetches; ``general_2d`` is the one the self-test's 2-D modes and a 2-D run use.
MODELS: tuple[str, ...] = ("general_2d", "ctc")
#: Each model's name as the Analyze form and the run log say it (the form's *Model* choice reads this, so the two cannot differ).
MODEL_LABELS: dict[str, str] = {"general_2d": "General 2D", "ctc": "Cell Tracking Challenge"}
#: The models that link ``(T, Z, Y, X)`` stacks. Trackastra 0.5.3 ships ``pretrained.json`` with ``"dimensionality": [2, 3]``
#: for ``ctc`` and ``[2]`` for ``general_2d``, and ``general_2d`` raises ``ValueError: Expected 2D data, got 3D data`` on a
#: volume (``trackastra/data/data.py`` and ``wrfeat.py``); the same refusal was measured on ``Fluo-N3DH-CHO`` (the M6 measurement,
#: ``_Docs/Markdowns/Z_STACK_TRACKER.md`` §4), where ``ctc`` linked the volumes (111 nodes, 100 links). The linking modes (``greedy``, ``greedy_nodiv``,
#: ``ilp``) work on the graph of candidate edges the model scored, whatever the dimension, so each takes a volume.
VOLUME_MODELS: tuple[str, ...] = ("ctc",)
#: The model a whole-volume run links with: the first of :data:`VOLUME_MODELS`.
VOLUME_MODEL: str = VOLUME_MODELS[0]


def volume_model_note(model: str) -> str:
    """The sentence a whole-volume tracked run says about its model (the run log and the Analyze form show it).

    A model that takes volumes is named; one that does not (``general_2d``, 2-D only) is named with the reason it
    is not the one used. The run links with :data:`VOLUME_MODEL` either way (:func:`model_for_volume`).
    """
    used = MODEL_LABELS[VOLUME_MODEL]
    if model in VOLUME_MODELS:
        return f"A whole volume is linked in 3-D with the {used} model."
    return (f"The {MODEL_LABELS.get(model, model)} model links 2-D images only, so a whole volume is linked in 3-D "
            f"with the {used} model.")


def model_for_volume(model: str) -> str:
    """The model that links a whole-volume run: *model* when it takes volumes, else :data:`VOLUME_MODEL`."""
    return model if model in VOLUME_MODELS else VOLUME_MODEL


#: Set for a run the app starts on this computer (``pipeline.suspend.PARENT_ENV``, spelled out because this module
#: imports nothing of the pipeline's).
_APP_RUN_ENV = "ALLWELL_PARENT_PID"


def setup_hint(environ: Mapping[str, str] = os.environ) -> str:
    """What to do about a tracking environment that is not ready: the Analyze form in an app run, else Bootstrap."""
    return "set it up under Track cells on the Analyze form" if _APP_RUN_ENV in environ else "run Bootstrap"


def place_name(environ: Mapping[str, str] = os.environ) -> str:
    """The machine a message is about: this computer in an app run, else this host."""
    return "this computer" if _APP_RUN_ENV in environ else "this host"
