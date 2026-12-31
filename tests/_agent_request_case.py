"""One agent request, driven through the worker's own dispatch (``allwell_agent.answer``) on a small dataset.

What a test of a request copies::

    @pytest.fixture
    def case(qtbot, tmp_path):
        with field_image_case(qtbot, tmp_path / "plate") as case:
            yield case

    said = case.ask("save_cell_list", name="Bright", add=[{...}])      # the answer's "result"
    message = case.refused("save_cell_list", name="Bright")            # a refusal's sentence

``ask`` goes the whole way a client's line does: the protocol reads it, the look-only switch is asked, ``METHODS_HERE``
names the service, the registry answers about the open dataset, deferred saves are flushed and the answer is encoded.
Only the window is missing: the app is a production ``ViewerContext`` over ``tests/_minimal_shell``. A test whose dataset
is another one opens its own context and wraps it in :func:`agent_case`.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import allwell_agent
from agent.protocol import REFUSED, Refused, encode_request
from review.persistence import _io
from review.persistence.registry import PersistenceRegistry
from tests.fixtures.field_image_dataset import build_field_image_dataset
from tests.test_agent_field_image import opened


class AgentCase:
    """A worker whose app is *ctx*, with *ctx*'s dataset open."""

    def __init__(self, ctx) -> None:
        self.ctx = ctx
        self.worker = allwell_agent.Worker(build=lambda: SimpleNamespace(_ctx=ctx))
        self.worker.is_open = True
        self.methods = allwell_agent.available_methods()
        self._id = 0

    def reply(self, method: str, /, **params) -> dict:
        """The whole reply to one request line."""
        self._id += 1
        return json.loads(allwell_agent.answer(self.worker, self.methods, encode_request(self._id, method, params)))

    def ask(self, method: str, /, **params) -> dict:
        """The result of one request. A refusal is raised as :class:`Refused`; a failure fails the test."""
        reply = self.reply(method, **params)
        if "error" not in reply:
            return reply["result"]
        error = reply["error"]
        assert error["kind"] == REFUSED, f"{method} failed: {error['message']}"
        raise Refused(error["message"], error.get("available"))

    def refused(self, method: str, /, **params) -> str:
        """The sentence *method* is refused with; a request that is answered fails the test."""
        reply = self.reply(method, **params)
        assert reply.get("error", {}).get("kind") == REFUSED, f"{method} was not refused: {reply}"
        return reply["error"]["message"]


@contextmanager
def agent_case(ctx, folder: Path) -> Iterator[AgentCase]:
    """*ctx* as the worker holds an open dataset: saves are the app's registry, and nothing under *folder* is written
    except what a request writes itself."""
    if getattr(ctx, "persistence", None) is None:
        object.__setattr__(ctx, "persistence", PersistenceRegistry(ctx))
    with _io.writes_suspended(folder):
        yield AgentCase(ctx)


@contextmanager
def field_image_case(qtbot, root: Path) -> Iterator[AgentCase]:
    """The small dataset of ``tests/fixtures/field_image_dataset.py`` (two wells, two fields, two timepoints), made at
    *root* and open."""
    build_field_image_dataset(root)
    with agent_case(opened(qtbot, root), root / "out") as case:
        yield case
