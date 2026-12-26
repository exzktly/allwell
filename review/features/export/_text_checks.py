"""What is wrong with a text typed into the Appearance panel, for a caller that has to be told.

A figure never fails on such a text: it draws with its own limit, format or base instead (``plot_annotations``,
``plot_style.log_base_value``). A person sees that at once. An agent does not, so a text field that has a check carries it
as ``extra["problem"]`` and an agent's value is refused with the sentence (``agent/settings.py``).
"""

from __future__ import annotations

import math


def _number(text: str) -> float | None:
    try:
        value = float(text)
    except ValueError:
        return None
    return value if math.isfinite(value) else None


def limit_problem(text: str) -> str:
    return "" if not text or _number(text) is not None else "a limit is a number, or empty for the plot's own."


def log_base_problem(text: str) -> str:
    if text.lower() in ("e", "ln", "euler"):
        return ""
    base = _number(text)
    return "" if base is not None and base > 1 else "a log base is e or a number above 1."


def format_problem(text: str) -> str:
    try:
        return "" if not text or text % 1.5 else "it prints nothing."
    except (TypeError, ValueError):
        return "it is not a printf format for one number, such as %.2f."
