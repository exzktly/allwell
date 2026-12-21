"""Every ``matplotlib.rc_context`` a save enters is entered under one lock (``widgets/rc_lock.py``).

rcParams belong to the whole process, and ``rc_context`` writes back **every** parameter it copied on entry. Batch
Export saves on a worker thread while the window can save a figure or copy one to the clipboard, so two contexts can
overlap, and the one that leaves last puts back the other's overrides. The first test opens two saves' contexts in the
order that leaked; the second holds that no application module enters ``rc_context`` except through the lock.
"""
from __future__ import annotations

import ast
import threading

from tests._repo_scan import parse_source, python_sources, rel


def test_two_threads_saving_at_once_never_leave_one_another_s_rcparams_behind():
    """Two saves' contexts, opened in the order that leaked without the lock: A enters, B enters (copying A's
    override), A leaves, B leaves and writes back A's. Under the lock B waits for A, and nothing survives either."""
    import matplotlib

    from widgets.rc_lock import rc_overrides

    before = matplotlib.rcParams["svg.fonttype"]
    a_inside, b_tried, release_a = threading.Event(), threading.Event(), threading.Event()
    order: list[str] = []

    def a():
        with rc_overrides({"svg.fonttype": "none"}):
            order.append("a in")
            a_inside.set()
            assert release_a.wait(10)
            order.append("a out")

    def b():
        assert a_inside.wait(10)
        b_tried.set()
        with rc_overrides({"ps.fonttype": 42}):
            order.append("b in")

    ta, tb = threading.Thread(target=a), threading.Thread(target=b)
    ta.start()
    tb.start()
    assert b_tried.wait(10)
    tb.join(0.3)
    assert tb.is_alive(), "the second save entered its context while the first was still in its own"
    release_a.set()
    ta.join(10)
    tb.join(10)
    assert order == ["a in", "a out", "b in"]
    assert matplotlib.rcParams["svg.fonttype"] == before, "the first save's override outlived both"


def test_no_save_enters_rc_context_except_through_the_lock():
    offenders = []
    for path in python_sources():
        if rel(path) == "widgets/rc_lock.py":
            continue
        for node in ast.walk(parse_source(path)):
            if isinstance(node, ast.Attribute) and node.attr == "rc_context":
                offenders.append(f"{rel(path)}:{node.lineno}")
    assert offenders == [], f"rc_context entered without widgets.rc_lock: {offenders}"
