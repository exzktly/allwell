"""A run's own *Request a node*: ask for the node that is kept between runs before the run looks for one.

Without this a run gets a node that ends with it, and one that fails queues again when it is run again. ``PipelineRunner``
calls :func:`keep_a_node` just before it claims the host's node (``services.remote_hold.claim_node``), for the runs the
window starts on a connection whose ``RemoteHost.keep_node`` is on. The node is the window's own, exactly as the one *Request a
node* in Manage Remotes asks for: shown there and in the title bar, released there, when idle, at its time limit and when
the app quits. An AI agent's runs do the same through a job of their own (``analyze.agent_node.keep_for_a_run``), since the process
a run is in ends with it.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from typing import TYPE_CHECKING

from services.remote_config import RemoteHost
from services.remote_hold import HoldError, can_request, node_for

if TYPE_CHECKING:
    from services.remote_upload import DatasetCache

#: How long a run waits for the scheduler to have the request; the wait for the node itself is the claim's.
ASKED_WITHIN_S = 180
_LOOK_EVERY_S = 0.1


def keep_a_node(host: RemoteHost, cache: DatasetCache, *, log_fn: Callable[[str], None], stop_event: threading.Event,
                clock: Callable[[], float] = time.monotonic) -> None:
    """See that *host* has a kept node for the run about to look for one, asking for it where there is none.

    Returns once the scheduler has the request, so the run claims the queued node and prepares its plate meanwhile; the request
    goes on in a thread of its own, which a stopped or failed run does not end. Where none can be had the log says why and
    the run asks for a node that is its own."""
    if not can_request(host)[0]:
        return
    node = node_for(host, cache, log_fn=log_fn)
    try:
        state = node.state()
    except HoldError as exc:
        _without(log_fn, exc)
        return
    if state.live:
        return                      # the claim that follows says which node it is
    # Forgotten here, not only in the request's thread: the wait below reads it, and an ended node's number is not an answer.
    node.job_id = ""
    ended: list[HoldError | None] = []

    def ask() -> None:
        try:
            node.request()
            ended.append(None)
        except HoldError as exc:
            ended.append(exc)

    threading.Thread(target=ask, daemon=True, name="aw-granted-node-request").start()
    until = clock() + ASKED_WITHIN_S
    while not (node.job_id or ended or stop_event.wait(_LOOK_EVERY_S)) and clock() < until:
        pass
    if node.job_id:
        log_fn(f"[remote] granted node: requested for this run and kept when it ends or fails (job {node.job_id}). Release it in "
               "Manage Remotes.\n")
    elif not stop_event.is_set():
        _without(log_fn, ended[0] if ended else "the scheduler has not answered the request yet")


def _without(log_fn: Callable[[str], None], why: object) -> None:
    log_fn(f"[remote] WARN granted node: none could be kept ({why}); this run asks for a node of its own, which ends with it.\n")
