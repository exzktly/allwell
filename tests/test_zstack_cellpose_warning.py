"""Cellpose's "3D stack used" warning is muted only inside the deliberate 2-D batch (row H5).

``_CellposeChatter`` used to drop that warning for the whole worker, so a real 3-D array handed to a 2-D model by
mistake was silent too. These drive a stub model that logs the warning from ``eval``, as Cellpose does, through the
real entry points, and read what reaches the log.
"""

from __future__ import annotations

import logging
import threading

import numpy as np
import pytest

from pipeline import cellpose as cp

THREE_D = "3D stack used, but stitch_threshold=0 and do_3D=False"
NO_SEEDS = "no seeds found in get_masks_torch"
MODELS_LOGGER = "cellpose.models"


class _Model:
    """Logs ``message`` on Cellpose's models logger each time it is evaluated."""

    message = THREE_D

    def eval(self, x, **kw):
        logging.getLogger(MODELS_LOGGER).warning(self.message)
        x = np.asarray(x)
        return np.ones(x.shape[:-1] if x.ndim == 4 else x.shape[:2], dtype=np.int32), None, None


@pytest.fixture
def stub(monkeypatch):
    names = ("cellpose.dynamics", MODELS_LOGGER, "cellpose.core")
    saved = {n: (logging.getLogger(n).level, list(logging.getLogger(n).filters)) for n in names}
    cp._install_chatter()
    model = _Model()
    monkeypatch.setattr(cp, "_cellpose_model", lambda key=None: model)
    monkeypatch.setattr(cp, "cellpose_major", lambda version=None: 4)
    monkeypatch.setattr("pipeline.cellpose_masks.installed_version", lambda: None)
    monkeypatch.setattr(cp, "_NETWORK_BATCHES", {})
    yield model
    for n, (level, filters) in saved.items():
        logging.getLogger(n).setLevel(level)
        logging.getLogger(n).filters[:] = filters


def _records(caplog, text):
    return [r for r in caplog.records if r.getMessage() == text]


def test_the_warning_is_muted_inside_a_batch(stub, caplog):
    crops = [np.ones((8, 8), np.uint16), np.ones((6, 9), np.uint16)]
    with caplog.at_level(logging.WARNING):
        out = cp._segment_cellpose_many(crops, lowhigh=(0.0, 2.0))
    assert len(out) == 2                                  # the batch ran, so a silent log is not a skipped call
    assert len(_records(caplog, THREE_D)) == 0


def test_the_warning_passes_outside_a_batch(stub, caplog):
    volume = np.ones((5, 8, 8), np.uint16)                # a real 3-D array handed to the 2-D model
    with caplog.at_level(logging.WARNING):
        cp._segment_cellpose(volume)
    assert len(_records(caplog, THREE_D)) == 1


def test_the_warning_passes_on_another_thread_during_a_batch(stub, caplog):
    inside, release = threading.Event(), threading.Event()

    def hold():
        with cp._deliberate_batch():
            inside.set()
            release.wait(10)

    holder = threading.Thread(target=hold)
    holder.start()
    try:
        assert inside.wait(10)
        with caplog.at_level(logging.WARNING):
            cp._segment_cellpose(np.ones((5, 8, 8), np.uint16))   # this thread is not batching
    finally:
        release.set()
        holder.join(10)
    assert len(_records(caplog, THREE_D)) == 1


def test_the_flag_is_reset_after_a_batch_even_when_it_raises(stub):
    with pytest.raises(RuntimeError):
        with cp._deliberate_batch():
            assert cp._BATCHING.active is True
            raise RuntimeError("boom")
    assert cp._BATCHING.active is False


def test_no_seeds_is_always_muted(stub, caplog):
    stub.message = NO_SEEDS
    with caplog.at_level(logging.WARNING):
        cp._segment_cellpose(np.ones((8, 8), np.uint16))
        cp._segment_cellpose_many([np.ones((8, 8), np.uint16), np.ones((8, 8), np.uint16)], lowhigh=(0.0, 2.0))
    assert len(_records(caplog, NO_SEEDS)) == 0


def test_installing_the_chatter_twice_adds_one_filter(stub):
    cp._install_chatter()
    cp._install_chatter()
    for name in ("cellpose.dynamics", MODELS_LOGGER, "cellpose.core"):
        assert sum(isinstance(f, cp._CellposeChatter) for f in logging.getLogger(name).filters) == 1
