"""``python -m agent.mcp_server --allow <folder>``: serve All-Well over standard input and output.

The All-Well it works through is an installed app (``--app``, or whichever is found) or this copy's own source
(``--app-python``).
"""

from __future__ import annotations

import argparse
import asyncio
import os
import shutil
import signal
import sys
from dataclasses import dataclass
from pathlib import Path

from agent.mcp_server import installed, installing
from agent.mcp_server.approval_windows import ApprovalWindows
from agent.mcp_server.paths import Allowed
from agent.mcp_server.supervisor import HELLO_LIMIT_S, WORKER_SCRIPT, Supervisor, WorkerError, worker_command

#: How a person names the app, in either of the ways this server is set up.
NAME_THE_APP = ("name it with --app (in Claude Desktop: the All-Well extension's settings, under \"All-Well app\")")


@dataclass(frozen=True)
class Config:
    command: list[str]
    allowed: Allowed
    log_path: Path | None
    hello_limit_s: float = HELLO_LIMIT_S
    #: The Python that runs All-Well's source, as it was given, and why it cannot be used, if so.
    app_python: str | None = None
    problem: str = ""


def _given(value: str | None) -> str | None:
    """*value*, or ``None`` for a setting left empty: a client passes its placeholder, ``${user_config.…}``, as it is."""
    return None if not value or value.startswith("${") else value


def installed_app(given: str | None) -> installed.Installed:
    """The app to use: the one *given*, or the best of those found. Raises ``ValueError`` with what a person can do.

    Which one it is goes to standard error, because a person with two copies has to be able to tell."""
    if given:
        app = installed.look_at(given)
        if app is None:
            raise ValueError(f"{given} is not an installed All-Well. Choose AllWell.app on a Mac, or AllWell.exe on Windows.")
    else:
        places = installed.usual_places()
        found = installed.find(places)
        if not found:
            raise ValueError(f"no installed All-Well was found in {', '.join(map(str, places))}. If it is somewhere else, "
                             f"{NAME_THE_APP}. If it is not installed, install it first.")
        app = found[0]
        others = f" Also there: {', '.join(map(str, found[1:]))}. To use another, {NAME_THE_APP}." if found[1:] else ""
        print(f"All-Well's MCP server found {app}.{others}", file=sys.stderr)
    if not app.has_worker:
        raise ValueError(f"{app} is too old to work for an AI agent. Install the newest All-Well, or {NAME_THE_APP} if you "
                         "have a newer one.")
    return app


def read_config(argv: list[str] | None = None) -> Config:
    """The flags, checked. Exits with a message on standard error when they cannot be used."""
    parser = argparse.ArgumentParser(
        prog="python -m agent.mcp_server",
        description="All-Well's MCP server. An AI agent's client starts it and speaks to it over standard input and "
                    "output. It reads what is in the allowed folders, and writes there only what you approve when "
                    "your client asks you, such as converting microscope files into a new dataset. It never writes over raw "
                    "image files.")
    parser.add_argument("--app", metavar="APP",
                        help="the installed All-Well: AllWell.app, AllWell.exe, or the folder it is in. Without it and "
                             "without --app-python, the usual places are searched")
    parser.add_argument("--app-python", metavar="PYTHON",
                        help="to run All-Well from this copy of its source instead: the Python it runs in, which is not "
                             "the one running this server")
    parser.add_argument("--allow", action="extend", nargs="+", required=True, metavar="FOLDER",
                        help="a folder the agent may work in: it can read everything there, and can ask you to let it "
                             "write a dataset there; name as many as you like")
    parser.add_argument("--log-dir", metavar="FOLDER",
                        help="where to write worker.log, All-Well's own messages; without it they go to standard "
                             "error, which the client keeps")
    args = parser.parse_args(argv)
    given_app, given_python = _given(args.app), _given(args.app_python)
    if given_app and given_python:
        parser.error("give --app or --app-python, not both.")
    try:
        allowed = Allowed(args.allow)
    except ValueError as exc:
        parser.error(f"--allow: {exc}")
    log_path = None
    if args.log_dir:
        try:
            folder = Path(args.log_dir).expanduser().resolve()
            folder.mkdir(parents=True, exist_ok=True)
            log_path = folder / "worker.log"
            log_path.touch()
        except OSError as exc:
            parser.error(f"--log-dir: {exc}")
    if given_python is None:
        try:
            return Config(installed_app(given_app).command, allowed, log_path, installed.HELLO_LIMIT_S)
        except ValueError as exc:
            if given_app:
                parser.error(str(exc))
            return Config([], allowed, log_path, problem=str(exc))
    if not WORKER_SCRIPT.is_file():
        parser.error(f"--app-python needs All-Well's source, and {WORKER_SCRIPT} is not there. Use --app.")
    app_python = shutil.which(given_python)
    if app_python is None:
        return Config([], allowed, log_path, app_python=given_python, problem=f"{given_python} is not a program that can be run.")
    # Made absolute because the worker starts in another folder, and not resolved: a virtual environment's python is a
    # link, and following it leaves the environment.
    app_python = os.path.abspath(app_python)
    return Config(worker_command(app_python), allowed, log_path, app_python=app_python)


def end_worker_on_signals(worker: Supervisor) -> None:
    """Kill the worker when this process is told to stop, then stop as the signal would have.

    Unwinding instead would wait for the thread reading standard input, which returns only when the client writes.
    """
    def stop(number, _frame) -> None:
        worker.kill()
        signal.signal(number, signal.SIG_DFL)
        os.kill(os.getpid(), number)

    for name in ("SIGTERM", "SIGINT", "SIGHUP"):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), stop)


async def serve(config: Config) -> None:
    if config.problem:
        print(f"All-Well's MCP server: {config.problem}", file=sys.stderr)
    # start-up: the extension's bundle holds agent/mcp_server and no util
    from agent.mcp_server.server import build_server        # here, so that the flags are readable without ``mcp``

    command, missing, hello = config.command, (), None
    worker = Supervisor(command, config.log_path, hello_limit_s=config.hello_limit_s)
    end_worker_on_signals(worker)
    try:
        if command:
            hello = await worker.start()
            missing = hello.missing
        if hello is None or missing:
            await worker.close()
            mended = installing.installed_python()
            if mended is None:
                await serve_the_install(config, missing)
                return
            print(f"All-Well's MCP server uses the Python it installed, {mended}.", file=sys.stderr)
            command = worker_command(mended)
            worker = Supervisor(command, config.log_path, hello_limit_s=config.hello_limit_s)
            end_worker_on_signals(worker)
            hello = await worker.start()
            if hello.missing:
                raise WorkerError(f"The Python it installed, {mended}, does not have {', '.join(hello.missing)} any more.")
    except BaseException:
        await worker.close()
        raise
    windows = ApprovalWindows(command)
    try:
        await build_server(worker, config.allowed, hello, windows).run_stdio_async()
    finally:
        await windows.close()
        await worker.close()


async def serve_the_install(config: Config, missing: tuple[str, ...]) -> None:
    """Serve what says what All-Well lacks and installs it, for a source whose Python cannot run it."""
    # start-up: the extension's bundle holds agent/mcp_server and no util
    from agent.mcp_server.server import build_install_server

    windows = ApprovalWindows([sys.executable, str(Path(__file__).with_name("plain_question.py"))])
    try:
        await build_install_server(config.app_python, config.problem, missing, windows).run_stdio_async()
    finally:
        await windows.close()


def main(argv: list[str] | None = None) -> int:
    config = read_config(argv)
    try:
        asyncio.run(serve(config))
    except WorkerError as exc:
        print(f"All-Well's MCP server did not start. {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
