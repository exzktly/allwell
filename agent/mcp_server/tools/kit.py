"""What the tools are built with: the annotations they carry, how they ask the worker and answer, and :class:`Kit`.

``server.build_tools`` makes one :class:`Kit` and every tool is registered on it. This module never imports ``server``
(``server`` imports it), so what both use is here.

**Read what changes at run time through the module, never as a copy.** ``WINDOWS`` is set by ``server.build_server``
and ``server.build_install_server`` (``kit.WINDOWS = windows``), and ``SENT`` is filled as pictures are sent. A
``from agent.mcp_server.tools.kit import WINDOWS`` binds the ``None`` held at import: every approval that should open a
window on the person's screen would then be refused, and nothing a client is sent would show it. So another module
writes ``kit.WINDOWS``, ``kit.SENT`` and ``kit.MOST_SENT``, and the same for ``kit.LOOK_EVERY_S``, ``kit.OPEN_WAIT_S``
and ``kit.OPENED_KEPT_S``, which the tests set to shorten a wait. ``WINDOWS`` is here and not on :class:`Kit` because
the install server, which has no ``Kit``, asks in a window too.
"""

from __future__ import annotations

import asyncio
import functools
import inspect
import json
import re
from collections.abc import Callable

from mcp.server.mcpserver import Context
from mcp.server.mcpserver.exceptions import ToolError, UnexpectedToolError
from mcp.server.mcpserver.resolve import AcceptedElicitation, DeclinedElicitation, Elicit, ElicitationResult
from mcp.server.mcpserver.tools import Tool
from mcp.types import CallToolResult, ImageContent, TextContent, ToolAnnotations
from pydantic import ConfigDict

from agent.mcp_server import picture_view
from agent.mcp_server.approval_windows import ApprovalWindows
from agent.mcp_server.paths import Allowed
from agent.mcp_server.questions import FormTooLong, explain
from agent.mcp_server.supervisor import Supervisor
from agent.protocol import ABOUT_THE_OPEN_DATASET, Refused


STARTS_WRITING = ToolAnnotations(read_only_hint=False, destructive_hint=True, idempotent_hint=False,
                                 open_world_hint=False)
STOPS_WORK = ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=True, open_world_hint=False)
#: Changes what the person saved, which can be put back.
CHANGES_SAVED = ToolAnnotations(read_only_hint=False, destructive_hint=True, idempotent_hint=False, open_world_hint=False)
ADDS_TO_SAVED = ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=False, open_world_hint=False)
#: Fetches a file from a public host and writes a new folder.
DOWNLOADS = ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=False, open_world_hint=True)
STARTS_ON_A_HOST = DOWNLOADS
DELETES_ON_A_HOST = ToolAnnotations(read_only_hint=False, destructive_hint=True, idempotent_hint=False, open_world_hint=True)
READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False)


#: How often a waiting call looks at the job. Each look is a short request of its own, so other calls go in between.
LOOK_EVERY_S = 2.0
#: How long a call waits for a dataset to load before it answers that it is still loading, which goes on. A full plate has taken
#: four minutes. A client that gives the call up first is never told to go on waiting, and takes the server for hung.
OPEN_WAIT_S = 45.0
#: How long a dataset that loaded after its caller had been answered stays the answer to the next open_dataset of it.
OPENED_KEPT_S = 600.0


def can_ask(ctx: Context) -> bool:
    """Whether the client can put a question to the person. One that says only "elicitation" means a form."""
    asks = ctx.client_capabilities.elicitation if ctx.client_capabilities else None
    return asks is not None and (asks.form is not None or asks.url is None)


#: What asks the person where their client cannot, once a server with a command to do it with was built.
WINDOWS: ApprovalWindows | None = None


def why_not_approved(approval: ElicitationResult, answer: str) -> str:
    """Why *approval* is no yes, ``""`` when it is one. Only what the client's answer tells: it can decline or cancel by
    itself, without the person having seen anything, and says nothing of that."""
    if isinstance(approval, AcceptedElicitation):
        return "" if getattr(approval.data, answer) else "the answer came without the tick that approves it."
    if isinstance(approval, DeclinedElicitation):
        return ("the request for the person's approval was declined. Either they said no, or their client declined it without "
                "showing it to them.")
    return ("the request for the person's approval was not answered. They closed it, it waited too long, or their client did not "
            "show it to them.")


def must_be_able_to_ask(ctx: Context, by_hand: str) -> None:
    if not (can_ask(ctx) or WINDOWS and not WINDOWS.cannot):
        raise ToolError(
            "Nothing was started. This needs the person's approval, and this client has no way to ask them (it does "
            f"not support MCP elicitation). Use a client that does, or ask the person to {by_hand}. Telling this tool "
            "that they agreed does not help.")


def must_be_approved(approval: ElicitationResult, answer: str, what: str) -> None:
    if why := why_not_approved(approval, answer):
        raise ToolError(f"Nothing was started: {why} Ask them what they want before you ask again for this {what}.")


def _is_within(allowed: Allowed, folder: str | None) -> bool:
    """Whether a job about *folder* is one this server may speak of. One that keeps a node is about no folder."""
    if folder is None:
        return True
    try:
        allowed.check_new(folder)
    except Refused:
        return False
    return True


def said(result: dict, *pictures: ImageContent) -> CallToolResult:
    # The pictures first: a client that shows an answer as one long scroll has them at its top, and not under pages of text.
    # As text too: not every client shows its model the structured half.
    text = TextContent(type="text", text=json.dumps(result, ensure_ascii=False))
    return CallToolResult(content=[*pictures, text], structured_content=result)


def _kind_of(picture: str) -> str:
    """The worker sends a PNG, or a JPEG where a PNG would be more than the client takes (``agent.picture_size``)."""
    return "image/jpeg" if picture.startswith("/9j/") else "image/png"


#: The last pictures sent, by their file's name, for a page in the chat whose client did not pass it the picture.
SENT: dict[str, str] = {}
MOST_SENT = 40


def with_its_pictures(method: str, answer: dict) -> CallToolResult:
    result = dict(answer)
    png = result.pop("png", None)
    if not isinstance(png, str) or not isinstance(result.get("drawn"), dict):
        raise ToolError(f"All-Well's answer to {method} is missing its picture or what the picture shows, so neither "
                        "is given. This is a defect in All-Well, not in the request.")
    pictures = [png, *result.pop("more_png", [])]
    for file, data in zip(result.get("picture_files") or [], pictures, strict=False):
        SENT[re.split(r"[\\/]", file)[-1]] = data
    while len(SENT) > MOST_SENT:
        del SENT[next(iter(SENT))]
    return said(result, *(ImageContent(type="image", data=data, mime_type=_kind_of(data)) for data in pictures))


class _Opening:
    """A dataset being loaded, which goes on when the call that asked for it has been answered."""

    def __init__(self, path: str, load, *, again: bool = False) -> None:
        self.path = path
        #: Loaded because the worker that had it is gone, and not because anyone asked.
        self.again = again
        self._clock = asyncio.get_running_loop().time
        self._began, self._ended = self._clock(), None
        self.task = asyncio.ensure_future(load)
        self.task.add_done_callback(self._note_the_end)

    def _note_the_end(self, task: asyncio.Task) -> None:
        self._ended = self._clock()
        if not task.cancelled():
            task.exception()            # read here, or Python logs one that nobody came back for

    @property
    def old(self) -> bool:
        return self._ended is not None and self._clock() - self._ended > OPENED_KEPT_S

    @property
    def seconds(self) -> int:
        return round((self._ended or self._clock()) - self._began)

    async def wait(self, tell=None) -> bool:
        """Whether it is over, after waiting up to ``OPEN_WAIT_S`` for it. A caller who leaves does not stop it."""
        until = self._clock() + OPEN_WAIT_S
        while not self.task.done() and (left := until - self._clock()) > 0:
            if tell is not None:
                await tell(self.seconds)
            await asyncio.wait({self.task}, timeout=min(left, LOOK_EVERY_S))
        return self.task.done()


class _Loads:
    """The one dataset that is being loaded, waited for by whichever calls come."""

    def __init__(self, worker: Supervisor, load: Callable) -> None:
        self._worker, self._load = worker, load
        self._now: _Opening | None = None

    def _take(self, mine: _Opening) -> dict:
        """What *mine* answered, given once. Raises what kept it from opening."""
        if self._now is mine:
            self._now = None
        return mine.task.result()

    async def before(self, method: str) -> None:
        """Wait for a dataset that is loading, or that a worker now gone had open, before a request about it."""
        if self._now is None and (lost := self._worker.to_reopen):
            self._now = _Opening(lost, self._load(lost), again=True)
        mine = self._now
        if mine is None:
            return
        await self._over(mine, method)
        if self._now is mine:
            notices = self._take(mine).get("server_notices", [])
            self._worker.tell_next([*notices, *([f"{mine.path} was reopened after that restart."] if mine.again else [])])

    async def out_of_the_way(self, method: str) -> None:
        """Wait for a dataset that is loading before a request that is not about it: the one worker is busy until then."""
        if self._now is not None and not self._now.task.done():
            await self._over(self._now, method)

    @staticmethod
    async def _over(mine: _Opening, method: str) -> None:
        if not await mine.wait():
            raise ToolError(f"{mine.path} is still loading, {mine.seconds} s so far, so {method} was not asked. That is usual for a "
                            f"full plate, and it goes on by itself. Call {method} again now, in this same turn, as often as it takes.")

    async def open(self, path: str, tell) -> dict:
        """The answer about *path* once it has loaded, or that it is still loading."""
        now = self._now
        if now is not None and now.path != path and not now.task.done():
            raise ToolError(f"All-Well is still loading {now.path}, {now.seconds} s so far, and has one dataset open at a time. "
                            "Call open_dataset with this path again when that one has loaded.")
        if now is None or now.path != path or now.old:
            now = self._now = _Opening(path, self._load(path))
        if await now.wait(tell):
            return self._take(now)
        return {"loading": {"path": path, "seconds_so_far": now.seconds},
                "what_next": "Nothing is wrong: a full plate takes many minutes, and the loading goes on by itself. Call open_dataset again "
                             "now with the same path. It waits, and answers when the dataset is ready. Go on so, in this same turn, as "
                             "often as it takes. Do not end your turn, ask the person whether to wait, or try anything else meanwhile; "
                             "then do all that they asked for."}


def _hold_to(allowed: Allowed, params: dict) -> None:
    """Put every path in *params* as it resolves, or raise :class:`Refused` for one outside the allowed folders."""
    for name in {"path", "source", "image"} & params.keys():
        if params[name] is not None:
            # What a job is still making need not be there yet.
            params[name] = (allowed.check_new if params.get("after_jobs") else allowed.check)(params[name])
    if "panels" in params:
        params["panels"] = [p if p["file"] is None else {**p, "file": allowed.check(p["file"])} for p in params["panels"]]
    if params.get("destination") is not None:
        params["destination"] = allowed.check_new(params["destination"])
        # The images go into this folder of it, which may be there already and be a link.
        allowed.check_new(f"{params['destination']}/in")


class Kit:
    """What every tool module is given: the worker, the folders allowed, the tools built so far and what they ask with."""

    def __init__(self, worker: Supervisor, allowed: Allowed) -> None:
        self.worker, self.allowed = worker, allowed
        #: Every tool registered, by the method it calls.
        self.tools: dict[str, Tool] = {}
        self.loads = _Loads(worker, lambda path: self.ask("open_dataset", path=path))
        #: Reads a job's status, if it writes in a folder this server may use. Set by what registers ``job_status``,
        #: for the tools about a job's place in the queue.
        self.job: Callable | None = None

    async def ask(self, method: str, /, **params) -> dict:
        if method in ABOUT_THE_OPEN_DATASET:
            await self.loads.before(method)
        elif method != "open_dataset":
            await self.loads.out_of_the_way(method)
        try:
            _hold_to(self.allowed, params)
        except Refused as exc:
            raise ToolError(explain(exc)) from exc
        # What only reads can be asked again of a new worker when the one it was sent to was just gone.
        answer = await self.worker.call(method, params, again=self.tools[method].annotations.read_only_hint)
        if answer.error is not None:
            raise ToolError(" ".join([*answer.notices, explain(answer.error)])) from answer.error
        return {**answer.result, "server_notices": answer.notices} if answer.notices else answer.result

    def within(self, folder: str | None) -> bool:
        return _is_within(self.allowed, folder)

    def within_the_allowed(self, answer: dict) -> dict:
        """*answer*, unless the images or the results it is about lie outside: either folder can be a link, or a sibling."""
        try:
            self.allowed.check_new(answer["dataset"]["input"])
            self.allowed.check_new(answer["dataset"]["output"])
            for folder in (answer.get("folders") or {}).values():
                self.allowed.check_new(folder)
        except Refused as exc:
            raise ToolError(explain(exc)) from exc
        return answer

    async def picture(self, method: str, **params) -> CallToolResult:
        return with_its_pictures(method, await self.ask(method, **params))

    def tool(self, fn: Callable, annotations: ToolAnnotations = READ_ONLY) -> Callable:
        """Register *fn* as the tool of its name. A decorator, or called with other annotations."""
        made = _Tool.from_function(fn, description=inspect.getdoc(fn), annotations=annotations, meta=picture_view.meta_of(fn))

        # The SDK drops an argument it does not know, and the call then succeeds with the default: a plausible picture
        # of something that was not asked for.
        class Strict(made.fn_metadata.arg_model):
            model_config = ConfigDict(extra="forbid")

        made.fn_metadata.arg_model = Strict
        made.parameters["additionalProperties"] = False
        self.tools[made.name] = made
        return fn


class _Tool(Tool):
    """A tool whose form, if there is none because it would be too long, is answered as a tool error that says so.

    The questions are made by :mod:`agent.mcp_server.questions`, which knows no MCP, and mostly in a resolver, so the
    error is turned here, around the whole call: the SDK has by then taken it for a crash, whose text a client is not
    given."""

    async def run(self, arguments: dict, context: Context, convert_result: bool = False):
        try:
            return await super().run(arguments, context, convert_result)
        except UnexpectedToolError as exc:
            if not isinstance(exc.__cause__, FormTooLong):
                raise
            raise ToolError(f"Error executing tool {self.name}: {exc.__cause__}") from exc.__cause__


#: The longest one job_status call waits. Claude Desktop documents 180 s a call, but calls are reported to end at
#: 60 s there and in Claude Code where it is set so, whatever progress is sent (ARCHITECTURE.md 6c). So every wait is under 60 s.
LONGEST_WAIT_S = 45


def _about(form: Elicit, plan_id: str) -> Elicit:
    """*form*, with the plan it was made of. For a tool that is not given the plan's id."""
    form.plan_id = plan_id
    return form


def by_window_too(asks: Callable) -> Callable:
    """*asks*, which makes the form for the person, asking in a window of All-Well's own when their client shows no forms."""
    @functools.wraps(asks)
    async def ask(ctx: Context, **about):
        form = await asks(ctx, **about)
        if form is None or can_ask(ctx):
            return form
        field, = form.schema.model_fields
        yes = (form.schema.model_fields[field].description or "").partition(". ")[0].rstrip(".")
        plan = f"{getattr(form, 'plan_id', '')} {json.dumps(about, sort_keys=True, default=str)}"
        answer = await WINDOWS.ask(asks.__qualname__, plan, form.message, yes)
        if answer == "yes":
            return form.schema(**{field: True})
        if answer == "waiting":
            raise ToolError(
                "Not started yet: the person has not answered. All-Well has opened a window on their computer that asks them to approve "
                "this, because their client cannot show the question. Tell them in a line to look for the window \"All-Well: approve "
                "this?\", which may be behind others. Then call this again at once with the same arguments, and as often as it takes: "
                "it waits for the same window. Telling this tool that they agreed does not help.")
        if answer == "no":
            raise ToolError("Nothing was done: the person pressed Cancel, or closed the window, when All-Well asked them to approve "
                            "this. Ask them what they want before you ask again.")
        raise ToolError("Nothing was started. This needs the person's approval, and this client has no way to ask them (it does not support "
                        "MCP elicitation). All-Well tried to ask in a window of its own, and none could be shown. Ask the person to do "
                        "it in All-Well themselves. Telling this tool that they agreed does not help.")
    return ask


class _JobsTold:
    """What the agent was last told of each job, and the wait for more to tell."""

    def __init__(self) -> None:
        self._told: dict[str, tuple[str, int]] = {}

    def note(self, job_id: str, status: dict) -> None:
        self._told[job_id] = self._to_act_on(status)

    @staticmethod
    def _to_act_on(status: dict) -> tuple[str, int]:
        """``(the state, unless it is just going; how many wells have come out short so far)``."""
        state = status["state"]
        return "" if state in ("starting", "waiting", "running") else state, len((status.get("progress") or {}).get("attention", []))

    async def follow(self, ctx: Context, read, job_id: str, wait_s: float) -> dict:
        """The job's status once there is something to do about it, or when *wait_s* is over.

        The worker is asked again and again, by *read*, so other calls are answered in between. Cancelled, it ends at once."""
        clock = asyncio.get_running_loop().time
        began, status = clock(), None
        while True:
            try:
                status = await asyncio.wait_for(read(job_id), max(0.1, began + wait_s - clock()))
            except asyncio.TimeoutError:
                if status is None:
                    raise ToolError(f"All-Well was busy with another call for {wait_s:g} s, so nothing is known of this job "
                                    "yet. It goes on by itself. Ask again.") from None
            waited, (state, short) = clock() - began, self._to_act_on(status)
            before, short_before = self._told.get(job_id, ("", 0))
            # Every well of a bad run is not worth an answer of its own: the first is, and then each doubling.
            if state == "needs_approval":
                why = "The recipe waits for the person, and for no job. See what_next."
            elif state not in ("", "stopping"):
                why = "The job has ended."
            elif status.get("server_notices"):
                why = "All-Well was started again: see server_notices. The job is not affected."
            elif state != before or short >= max(1, 2 * short_before):
                why = "Something changed: see state, and attention under progress."
            elif waited >= wait_s:
                why = f"The {wait_s:g} s are over and the job is still going. Call again to go on waiting."
            else:
                progress = status.get("progress") or {}
                await ctx.report_progress(waited, wait_s, progress.get("stage"))
                await asyncio.sleep(min(LOOK_EVERY_S, max(0.0, began + wait_s - clock())))
                continue
            return {**status, "waited_s": round(waited), "answered_because": why}
