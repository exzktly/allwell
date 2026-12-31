"""What an action the user asked for did, as a value rather than as a sentence to be read back."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Outcome:
    """Whether the action succeeded, and the sentence to show.

    A caller decides by :attr:`ok` and never by the wording of :attr:`message`: the sentence may name a plot, a file or
    a reason the user wrote, which can begin like anything.
    """

    ok: bool
    message: str
