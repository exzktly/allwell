"""The guard every request that saves puts in front of ``restore``, the ``before`` of an earlier answer sent back to undo it.

What a ``before`` holds is each request's own (a block of a file, the cells put on a list), so only the two refusals they
share are here: ``restore`` goes with nothing else, and it is of the dataset that is open. It is beside the protocol, and not
in the ``agent`` feature, because other features' requests save too and must not need that feature.
"""

from __future__ import annotations

from agent.protocol import Refused

ALONE = "restore puts back everything as it was, so it cannot be combined with another change."


def restore_asked(params, dataset: str, held: str, *, alone: str = ALONE, more: str = ""):
    """The ``before`` that *params* sends back, or :class:`Refused` unless it goes alone and is of *dataset*.

    *params* is a request's dataclass with a ``restore`` field whose value has a ``dataset``. *held* names what it holds
    ("the groups"), *alone* is the sentence for a restore that does not go alone, and *more* follows the other sentence.
    The value is not copied.
    """
    want = params.restore
    if params != type(params)(restore=want):
        raise Refused(alone)
    if want.dataset != dataset:
        raise Refused(f"restore holds {held} of {want.dataset}, and the dataset that is open is {dataset}.{more}")
    return want
