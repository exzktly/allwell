"""A test's stand-ins built from the real classes: a typed state slice, and the runtime namespaces.

A bare ``SimpleNamespace`` holds only what a test remembered to give it, so code that reads a declared field by
attribute fails on it. The real object declares every field the application declares.
"""

from __future__ import annotations

import dataclasses
from types import SimpleNamespace

from pipeline.cli_args import build_parser
from review.core.app_runtime import AppRuntime
from review.core.app_state import _FEATURE_STATE_OWNERS, AppState
from review.viewer_context import ViewerContext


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


def pipeline_args(**flags):
    """The pipeline's parsed arguments as its own parser makes them (no ``--input_dir``), then *flags* set on them.

    A run sets some values on the namespace itself (``classical_seeding``); a name that is neither a flag nor one of
    those is refused.
    """
    args = build_parser().parse_args(["--input_dir", "unused"])
    args.input_dir = None
    for name, value in flags.items():
        if not hasattr(args, name):
            raise AttributeError(f"the pipeline's parser declares no {name!r}")
        setattr(args, name, value)
    return args


def app_state(**slices) -> AppState:
    """The app's ``AppState`` as it is constructed, with the given slices in place of its own. A core field or a
    feature's slice may be named; anything else is refused."""
    made = AppState()
    for name, value in slices.items():
        if name not in AppState.__dataclass_fields__ and name not in _FEATURE_STATE_OWNERS and name != "feature_slice":
            raise AttributeError(f"AppState declares no {name!r}")
        setattr(made, name, value)
    return made


def viewer_ctx(**parts) -> SimpleNamespace:
    """A stand-in context holding every collaborator ``ViewerContext`` declares (each ``None`` unless given), so a
    test names only the ones it uses."""
    declared = {f.name for f in dataclasses.fields(ViewerContext) if not f.name.startswith("_")} | {"window"}
    return SimpleNamespace(**{**dict.fromkeys(declared), **parts})
