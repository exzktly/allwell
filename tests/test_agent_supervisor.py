"""The MCP server's hold on its one worker process: what becomes of a request when the worker misbehaves.

Against ``tests/_fake_agent_worker.py``, a real process speaking ``agent.protocol``, so the pipes, limits and kills are
real. No ``mcp`` is needed. Each test names how the case ends and then checks that the *next* request is answered
correctly, since a supervisor that survives one failure by handing out the wrong answer afterwards is the worse one.
"""

from __future__ import annotations

import asyncio
import json
import sys
import time
from pathlib import Path

import pytest

from agent.mcp_server import supervisor
from agent.mcp_server.supervisor import DEFAULT_LIMIT_S, LIMITS_S, Supervisor, WorkerError
from agent.protocol import METHODS, Refused
from tests._agent_processes import alive, gone

FAKE = Path(__file__).with_name("_fake_agent_worker.py")


class Rig:
    """A supervisor over the fake, and what the fake saw."""

    def __init__(self, tmp_path: Path, hello: str = "all", **kwargs) -> None:
        self.journal = tmp_path / "journal"
        kwargs.setdefault("limits", dict.fromkeys(METHODS, 20.0))
        self.worker = Supervisor([sys.executable, str(FAKE), str(self.journal), hello], tmp_path / "worker.log", **kwargs)

    async def draw(self, channel: str):
        return await self.worker.call("draw_plot", {"kind": "Bar Plots", "channel": channel})

    async def open(self, path: str):
        return await self.worker.call("open_dataset", {"path": path})

    async def worker_exit(self) -> None:
        while self.worker._proc.returncode is None:
            await asyncio.sleep(0.02)

    @property
    def pids(self) -> list[int]:
        return [int(line.split()[1]) for line in self.lines if line.startswith("start ")]

    @property
    def lines(self) -> list[str]:
        return self.journal.read_text(encoding="utf-8").splitlines()

    @property
    def asked(self) -> list[tuple[str, str]]:
        """(method, channel or path) of every request that reached a worker, in order."""
        got = [json.loads(line) for line in self.lines if line.startswith("{")]
        return [(r["method"], r["params"].get("channel") or r["params"].get("path") or "") for r in got]


def run(tmp_path: Path, scenario, hello: str = "all", **kwargs) -> Rig:
    """Run *scenario(rig)* and close, then require that every worker that ever started is gone."""
    rig = Rig(tmp_path, hello, **kwargs)

    async def body() -> None:
        try:
            await scenario(rig)
        finally:
            await rig.worker.close()

    asyncio.run(asyncio.wait_for(body(), 60))
    for pid in rig.pids if rig.journal.exists() else []:
        assert not alive(pid), f"worker {pid} outlived the server"
    return rig


# ── hello ───────────────────────────────────────────────────────────────────

def test_the_hello_says_what_the_worker_answers(tmp_path):
    async def scenario(rig):
        hello = await rig.worker.start()
        assert (hello.app_version, hello.methods) == ("9.8.7", ("describe_dataset", "open_dataset", "shutdown"))

    run(tmp_path, scenario, hello="few")


@pytest.mark.parametrize("how, said", [
    ("silent", "it was stopped for taking longer than 2 s"),
    ("exit", "it stopped (exit code 4)"),
    ("garbage", "it wrote something that is not a reply: 'Traceback (most recent call last):'"),
    ("other-protocol", "it is All-Well 0, which is newer than this server: it speaks protocol 7 and this server speaks 1. "
                       "Install the server, or the extension, that came with 0"),
    ("older-protocol", "it is All-Well 0, which is older than this server: it speaks protocol 0 and this server speaks 1. "
                       "Install the newest All-Well"),
    ("knows-less", "it is All-Well 1.0.0, which is older than this server: it does not know draw_plot.groups.wells, "
                   "start_run. Install the newest All-Well, or use the server that came with 1.0.0."),
    ("says-no-params", "it is All-Well 0.9.0, which is older than this server: it does not know compare_groups, "
                       "compare_groups.cells, compare_groups.cells.fields, compare_groups.cells.gates_to_be_on, "
                       "compare_groups.cells.gates_to_count and more. Install"),
    ("no-hello", "it did not say hello first"),
])
def test_a_worker_that_does_not_greet_is_ended_and_reported(tmp_path, how, said):
    async def scenario(rig):
        with pytest.raises(WorkerError) as caught:
            await rig.worker.start()
        assert said in str(caught.value)
        assert str(tmp_path / "worker.log") in str(caught.value)
        assert gone(rig.pids[0])

    run(tmp_path, scenario, hello=how, hello_limit_s=2 if how == "silent" else 20)


def test_an_app_that_knows_more_than_the_server_is_used(tmp_path):
    async def scenario(rig):
        assert (await rig.worker.start()).app_version == "20.0.0"

    run(tmp_path, scenario, hello="knows-more")


def test_a_python_that_is_not_there_is_reported(tmp_path):
    async def scenario(rig):
        rig.worker._command = ["/no/such/python", "allwell_agent.py"]
        with pytest.raises(WorkerError, match="could not be started.*/no/such/python"):
            await rig.worker.start()

    run(tmp_path, scenario)


def test_the_workers_own_messages_go_to_its_log(tmp_path):
    async def scenario(rig):
        await rig.worker.start()

    run(tmp_path, scenario)
    assert "the fake worker's log line" in (tmp_path / "worker.log").read_text()


# ── a request that goes wrong ───────────────────────────────────────────────

@pytest.mark.parametrize("fate, said, why", [
    ("die", "All-Well stopped (exit code 3).", "it stopped (exit code 3) during draw_plot"),
    ("die-leaving-a-child", "All-Well stopped (exit code 3).", "it stopped (exit code 3) during draw_plot"),
    ("half-a-line", "All-Well stopped (exit code 5).", "it stopped (exit code 5) during draw_plot"),
    ("garbage", "wrote something that is not a reply: 'QPainter::begin", "is not a reply"),
    ("wrong-id", "answered request 42 when asked 2", "answered request 42 when asked 2 during draw_plot"),
    ("neither", "a reply that is neither a result nor an error", "neither a result nor an error"),
])
def test_a_broken_answer_is_reported_and_the_next_request_starts_over(tmp_path, fate, said, why):
    """Reported at once, then a new worker, the last dataset put back, and both said on the next answer."""
    async def scenario(rig):
        await rig.open("/data/plate-b")
        began = time.monotonic()
        broken = await rig.draw(fate)
        assert time.monotonic() - began < 6, "waited on a worker that had gone"
        assert isinstance(broken.error, WorkerError)
        assert said in str(broken.error)
        assert str(tmp_path / "worker.log") in str(broken.error)
        after = await rig.draw("gfp")
        assert after.error is None
        assert after.result["drawn"] == {"open": "/data/plate-b", "answered": 2, "undefined": None}
        assert why in after.notices[0] and after.notices[0].startswith("All-Well was started again, because it ")
        assert after.notices[1:] == ["/data/plate-b was reopened after that restart."]
        assert (await rig.draw("gfp")).notices == [], "said twice"

    rig = run(tmp_path, scenario)
    assert rig.asked[:4] == [("open_dataset", "/data/plate-b"), ("draw_plot", fate), ("open_dataset", "/data/plate-b"),
                             ("draw_plot", "gfp")]


@pytest.mark.parametrize("fate, again, answered", [
    ("die-once", True, True), ("die-once", False, False), ("die-once-late", True, False), ("die", True, False),
    ("garbage", True, False)])
def test_a_request_that_reached_a_stopping_worker_is_sent_once_more(tmp_path, fate, again, answered):
    """Only when it may be, only when the worker went by itself and at once, and only once."""
    async def scenario(rig):
        got = await rig.worker.call("draw_plot", {"kind": "Bar Plots", "channel": fate}, again=again)
        assert (got.error is None) is answered
        if answered:
            assert got.notices == ["All-Well was started again, because it stopped (exit code 3) during draw_plot."]
        else:
            assert "draw_plot was not answered: All-Well " in str(got.error)

    rig = run(tmp_path, scenario)
    assert [m for m, _ in rig.asked if m == "draw_plot"] == ["draw_plot"] * (2 if again and fate in ("die-once", "die") else 1)


@pytest.mark.parametrize("fate", ["die-leaving-a-child", "die-leaving-a-quiet-child"])
def test_what_a_dead_worker_started_is_ended_with_it(tmp_path, fate):
    async def scenario(rig):
        await rig.draw(fate)

    rig = run(tmp_path, scenario)
    (child,) = [int(line.split()[1]) for line in rig.lines if line.startswith("child ")]
    assert gone(child)


def test_a_request_past_its_limit_ends_the_worker(tmp_path):
    async def scenario(rig):
        await rig.open("/data/plate-b")
        late = await rig.draw("hang")
        assert "draw_plot was not answered: All-Well was stopped for taking longer than 1 s." in str(late.error)
        assert gone(rig.pids[0])
        after = await rig.draw("gfp")
        assert after.result["drawn"]["open"] == "/data/plate-b"
        assert "stopped for taking longer than 1 s during draw_plot" in after.notices[0]

    run(tmp_path, scenario, limits={**dict.fromkeys(METHODS, 20.0), "draw_plot": 1.0})


def test_opening_has_the_longest_limit_but_for_reading_a_plate_of_czi_files():
    """Those, and a recipe that has one as a step, read every source file's directory, and keep nothing of it when they are stopped short."""
    reads_every_file = {"plan_conversion", "start_conversion", "plan_recipe", "start_recipe", "continue_recipe"}
    rest = {m: s for m, s in LIMITS_S.items() if m not in reads_every_file}
    assert LIMITS_S["open_dataset"] == max([DEFAULT_LIMIT_S, *rest.values()])
    assert all(LIMITS_S[m] >= 3600 for m in reads_every_file)
    assert set(LIMITS_S) <= set(METHODS)


@pytest.mark.parametrize("fate, words", [("then-exit", "it had stopped between requests (exit code 6)"),
                                         ("then-garbage", None)])
def test_a_worker_that_misbehaves_between_requests(tmp_path, fate, words):
    """An exit is noticed before the next request is sent, so that request is answered. A stray line is found only by
    reading it where a reply should be, so that request is reported, never answered with the line."""
    async def scenario(rig):
        await rig.open("/data/plate-b")
        assert (await rig.draw(fate)).error is None
        if words:
            await rig.worker_exit()
            after = await rig.draw("gfp")
            assert words in after.notices[0]
        else:
            broken = await rig.draw("gfp")
            assert "not a reply: 'a stray line'" in str(broken.error)
            after = await rig.draw("gfp")
        assert after.result["drawn"]["open"] == "/data/plate-b"

    run(tmp_path, scenario)


def test_a_refusal_and_a_crash_leave_the_worker_running(tmp_path):
    async def scenario(rig):
        refused = await rig.draw("refuse")
        assert isinstance(refused.error, Refused) and refused.error.available == ["gfp", "rfp"]
        crashed = await rig.draw("crash")
        assert str(crashed.error).startswith("All-Well failed: KeyError: 'gfp'")
        assert str(tmp_path / "worker.log") in str(crashed.error)
        assert (await rig.draw("gfp")).notices == []

    assert len(run(tmp_path, scenario).pids) == 1


def test_a_picture_far_past_asyncios_line_limit_arrives_whole(tmp_path):
    async def scenario(rig):
        assert len((await rig.draw("big")).result["png"]) == 320_000

    run(tmp_path, scenario)


# ── callers ─────────────────────────────────────────────────────────────────

def test_two_calls_at_once_take_turns_and_get_their_own_answers(tmp_path):
    async def scenario(rig):
        await rig.worker.start()
        slow, quick = await asyncio.gather(rig.draw("slow"), rig.worker.call("open_dataset", {"path": "/data/b"}))
        assert slow.result["drawn"]["answered"] == 1
        assert quick.result == {"open": "/data/b", "answered": 2, "undefined": None}

    assert len(run(tmp_path, scenario).pids) == 1


def test_a_cancelled_calls_late_reply_is_not_the_next_callers(tmp_path):
    async def scenario(rig):
        await rig.worker.start()
        given_up = asyncio.create_task(rig.draw("slow"))
        await asyncio.sleep(0.3)
        given_up.cancel()
        with pytest.raises(asyncio.CancelledError):
            await given_up
        answer = await rig.worker.call("describe_dataset", {})
        assert answer.result == {"open": None, "answered": 2, "undefined": None}
        assert answer.notices == []

    rig = run(tmp_path, scenario)
    assert len(rig.pids) == 1, "a cancelled call cost a restart"


def test_a_call_cancelled_while_it_waits_is_never_sent(tmp_path):
    async def scenario(rig):
        first = asyncio.create_task(rig.draw("slow"))
        await asyncio.sleep(0.05)
        waiting = asyncio.create_task(rig.draw("hang"))
        await asyncio.sleep(0.05)
        waiting.cancel()
        assert (await first).error is None
        assert (await rig.draw("gfp")).error is None

    assert run(tmp_path, scenario).asked == [("draw_plot", "slow"), ("draw_plot", "gfp"), ("shutdown", "")]


def test_a_notice_whose_caller_gave_up_goes_to_the_next(tmp_path):
    async def scenario(rig):
        await rig.draw("die")
        given_up = asyncio.create_task(rig.draw("slow"))
        while rig.asked[-1] != ("draw_plot", "slow"):       # the restart has happened, and its notice is waiting
            await asyncio.sleep(0.02)
        given_up.cancel()
        with pytest.raises(asyncio.CancelledError):
            await given_up
        told = (await rig.draw("gfp")).notices
        assert told == ["All-Well was started again, because it stopped (exit code 3) during draw_plot."]

    run(tmp_path, scenario)


@pytest.mark.parametrize("path, notice", [
    ("/data/slow", "The cancelled open_dataset call finished: /data/slow is the open dataset."),
    ("/data/late/die", "The cancelled open_dataset call failed, so no dataset is open."),
])
def test_a_cancelled_open_says_what_it_left_open(tmp_path, path, notice):
    """The worker cannot be interrupted, so the cancelled open takes effect. The next answer has to say so."""
    async def scenario(rig):
        await rig.open("/data/first")
        given_up = asyncio.create_task(rig.open(path))
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        given_up.cancel()
        with pytest.raises(asyncio.CancelledError):
            await given_up
        answer = await rig.worker.call("describe_dataset", {})
        assert notice in answer.notices
        assert answer.result["open"] == ("/data/slow" if path == "/data/slow" else None)

    run(tmp_path, scenario)


# ── reopening ───────────────────────────────────────────────────────────────

@pytest.mark.parametrize("name", ["opens-once", "opens-once-then-kills"])
def test_a_dataset_that_cannot_be_reopened_is_said_once_and_not_tried_again(tmp_path, name):
    async def scenario(rig):
        path = f"/data/{name}"
        await rig.open(path)
        await rig.draw("die")
        answer = await rig.draw("gfp")
        assert isinstance(answer.error, WorkerError)
        assert str(answer.error).startswith(f"{path} was open before All-Well was started again, and could not be "
                                            "reopened: ")
        assert str(answer.error).endswith("No dataset is open. Call open_dataset.")
        assert "it stopped (exit code 3) during draw_plot" in answer.notices[0]
        assert (await rig.worker.call("describe_dataset", {})).result["open"] is None

    rig = run(tmp_path, scenario)
    assert [a for a in rig.asked if a[0] == "open_dataset"] == [("open_dataset", f"/data/{name}")] * 2
    assert ("draw_plot", "gfp") not in rig.asked, "drew with no dataset open"


def test_the_dataset_comes_back_only_for_a_request_about_it(tmp_path):
    """Checking a folder does not wait for a plate to load; the plate is back when something asks about it."""
    async def scenario(rig):
        await rig.open("/data/plate-b")
        await rig.draw("die")
        checked = await rig.worker.call("validate_dataset", {"path": "/data/other"})
        assert checked.result["open"] is None and len(checked.notices) == 1
        job = await rig.worker.call("job_status", {"job_id": "/data/out"})
        assert job.result["open"] is None and job.notices == [], "a job needs no dataset"
        described = await rig.worker.call("describe_dataset", {})
        assert described.result["open"] == "/data/plate-b"
        assert described.notices == ["/data/plate-b was reopened after that restart."]

    run(tmp_path, scenario)


def test_a_second_loss_before_the_dataset_is_back_does_not_forget_it(tmp_path):
    async def scenario(rig):
        await rig.open("/data/plate-b")
        await rig.draw("die")
        await rig.worker.call("validate_dataset", {"path": "/data/other"})
        rig.worker.kill()
        await rig.worker_exit()
        assert (await rig.worker.call("describe_dataset", {})).result["open"] == "/data/plate-b"

    assert len(run(tmp_path, scenario).pids) == 3


def test_opening_another_dataset_after_a_restart_does_not_reopen_the_last_one(tmp_path):
    async def scenario(rig):
        await rig.open("/data/plate-b")
        await rig.draw("die")
        await rig.open("/data/plate-c")
        assert (await rig.draw("gfp")).result["drawn"]["open"] == "/data/plate-c"

    rig = run(tmp_path, scenario)
    assert [p for m, p in rig.asked if m == "open_dataset"] == ["/data/plate-b", "/data/plate-c"]


def test_a_dataset_that_failed_to_open_leaves_none_to_go_back_to(tmp_path):
    """Asked for another plate and not given it, the caller must not be answered from the one before."""
    async def scenario(rig):
        await rig.open("/data/plate-b")
        assert (await rig.open("/data/die")).error is not None
        assert (await rig.worker.call("describe_dataset", {})).result["open"] is None

    run(tmp_path, scenario)


# ── closing ─────────────────────────────────────────────────────────────────

def test_an_idle_worker_is_asked_to_leave(tmp_path):
    async def scenario(rig):
        await rig.draw("gfp")

    assert run(tmp_path, scenario).lines[-1] == "left politely"


def test_closing_during_a_request_ends_the_worker_at_once(tmp_path, monkeypatch):
    # Longer than the test allows, so that waiting for a busy worker to leave politely shows.
    monkeypatch.setattr(supervisor, "CLOSE_GRACE_S", 15.0)

    async def scenario(rig):
        waiting = asyncio.create_task(rig.draw("hang"))
        queued = asyncio.create_task(rig.draw("gfp"))
        await asyncio.sleep(0.5)
        began = time.monotonic()
        await rig.worker.close()
        assert time.monotonic() - began < 5, "waited for a request that was never going to end"
        with pytest.raises(asyncio.CancelledError):
            await waiting
        assert str((await queued).error) == "The server is closing."

    assert len(run(tmp_path, scenario).pids) == 1, "a queued call started a worker while the server was closing"
