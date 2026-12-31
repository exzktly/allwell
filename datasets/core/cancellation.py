"""Carry "this run was stopped on request" as a type, so no reader has to match the words of the message.

A Qt signal that hands the message on is declared ``Signal(object)``: one declared ``Signal(str)`` delivers a plain
``str`` and the type is lost.
"""

from __future__ import annotations


class CancelledText(str):
    """The message of a run that was stopped on request. It reads as any other message."""


def is_cancelled(outcome: object) -> bool:
    """Whether *outcome*, a failure message or the exception that carries one, reports a requested stop."""
    if isinstance(outcome, BaseException):
        outcome = outcome.args[0] if outcome.args else None
    return isinstance(outcome, CancelledText)


def failure_message(exc: BaseException) -> str:
    """``str(exc)``, except that a requested stop keeps its type."""
    return exc.args[0] if is_cancelled(exc) else str(exc)
