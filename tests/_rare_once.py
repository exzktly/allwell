"""The Rare responders analysis run once per distinct input, for tests of the page around it.

One analysis is about 3 s, and the page tests load the same small plate over and over, so most of their time was the
same analysis repeated. Importing :func:`rare_analysed_once` into a test module gives each of its tests the page with
``analyse`` remembered: the same table, parameters and label give a fresh copy of the result first computed for them.
The key is the whole input, pickled, and never the page's own ``result_key``, so a page that keys its results on too
little still shows the wrong one here. Tests of the analysis itself call ``rare_report_compute.analyse`` and are
untouched.
"""

from __future__ import annotations

import copy
import pickle

import pytest

_RESULTS: dict[bytes, object] = {}


def remembered(analyse):
    """*analyse*, computing each distinct ``(table, params, value_label)`` once; an exception is never remembered."""
    def call(table, params, *, value_label):
        # The dtypes are part of the input: ``to_dict`` gives a categorical column and an object column of the same
        # values the same lists. An input that cannot be pickled has no key and is computed, never refused.
        try:
            key = pickle.dumps((list(table.columns), list(table.index), table.dtypes.astype(str).tolist(),
                                table.to_dict("list"), table.attrs, params, value_label))
        except Exception:  # noqa: BLE001 — whatever pickle raises, the input has no key
            return analyse(table, params, value_label=value_label)
        if key not in _RESULTS:
            _RESULTS[key] = analyse(table, params, value_label=value_label)
        return copy.deepcopy(_RESULTS[key])
    return call


@pytest.fixture(autouse=True)
def rare_analysed_once(monkeypatch):
    from review.features.nanowell import _rare_controller

    monkeypatch.setattr(_rare_controller, "analyse", remembered(_rare_controller.analyse))
