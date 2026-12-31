"""A test's stand-ins built from the real classes: a typed state slice, and the runtime namespaces.

A bare ``SimpleNamespace`` holds only what a test remembered to give it, so code that reads a declared field by
attribute fails on it. The real object declares every field the application declares.
"""

from __future__ import annotations

from review.core.app_runtime import AppRuntime


def real(cls, **fields):
    """*cls* built as the app builds it, then *fields* set on it.

    Only a name the built object already has is accepted: a field the class does not declare is a misspelling, or a
    field that exists nowhere in the application.
    """
    made = cls()
    for name, value in fields.items():
        if not hasattr(made, name):
            raise AttributeError(f"{cls.__name__} declares no {name!r}")
        setattr(made, name, value)
    return made


def runtime_with(**namespaces):
    """The app's runtime namespaces, ``runtime_with(heatmap={"layouts": []})``; a field nothing set reads ``None``."""
    made = AppRuntime(store={})
    for namespace, fields in namespaces.items():
        for name, value in fields.items():
            setattr(getattr(made, namespace), name, value)
    return made
