"""A test's stand-in for one typed state slice: the real class with its defaults, plus the fields the test sets.

A bare ``SimpleNamespace`` holds only what a test remembered to give it, so code that reads a declared field by
attribute fails on it. The real object declares every field the application declares.
"""

from __future__ import annotations


def real(cls, **fields):
    """*cls* built as the app builds it, then *fields* set on it."""
    made = cls()
    for name, value in fields.items():
        setattr(made, name, value)
    return made
