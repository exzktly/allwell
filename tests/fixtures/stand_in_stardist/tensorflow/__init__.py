"""Stands in for TensorFlow, which is not installed where the tests run: only what a pipeline worker asks of it."""

from types import SimpleNamespace

config = SimpleNamespace(
    set_visible_devices=lambda *_a, **_k: None,
    threading=SimpleNamespace(set_intra_op_parallelism_threads=lambda _n: None, set_inter_op_parallelism_threads=lambda _n: None))
