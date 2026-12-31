"""The FOV label the ``seg-input`` diagnostic names is each thread's own.

``_process_groups_in_worker`` runs field groups on a thread pool when ``fov_threads > 1``. The line written just before a
segmentation exists to name the field behind a native crash, so a label shared by the threads can name the wrong one.
"""

from __future__ import annotations

import threading

from pipeline import stardist


def test_each_thread_reads_the_label_it_set():
    both_set = threading.Barrier(2, timeout=30)
    read: dict[str, str] = {}

    def run(name: str) -> None:
        stardist.set_fov_label(name)
        both_set.wait()            # both labels are written before either is read
        read[name] = stardist.fov_label()

    threads = [threading.Thread(target=run, args=(n,)) for n in ("A01_f1", "B02_f7")]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert read == {"A01_f1": "A01_f1", "B02_f7": "B02_f7"}


def test_a_thread_that_set_no_label_reads_a_question_mark():
    read: list[str] = []
    stardist.set_fov_label("A01_f1")
    t = threading.Thread(target=lambda: read.append(stardist.fov_label()))
    t.start()
    t.join(30)
    assert read == ["?"]
