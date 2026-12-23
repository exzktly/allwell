"""``python -m agent.mcp_server --app-python <python> --allow <folder>``: serve All-Well over standard input and output."""

from __future__ import annotations

import argparse
import asyncio
import os
import shutil
import signal
import sys
from dataclasses import dataclass
from pathlib import Path

from agent.mcp_server.paths import Allowed
from agent.mcp_server.supervisor import Supervisor, WorkerError, worker_command


@dataclass(frozen=True)
class Config:
    app_python: str
    allowed: Allowed
    log_path: Path | None


def read_config(argv: list[str] | None = None) -> Config:
    """The flags, checked. Exits with a message on standard error when they cannot be used."""
    parser = argparse.ArgumentParser(
        prog="python -m agent.mcp_server",
        description="All-Well's MCP server. An AI agent's client starts it and speaks to it over standard input and "
                    "output. It reads what is in the allowed folders, and writes there only what you approve when "
                    "your client asks you, such as converting microscope files into a new dataset. It never writes over raw "
                    "image files.")
    parser.add_argument("--app-python", required=True, metavar="PYTHON",
                        help="the Python All-Well itself runs in, which is not the one running this server")
    parser.add_argument("--allow", action="append", required=True, metavar="FOLDER",
                        help="a folder the agent may work in: it can read everything there, and can ask you to let it "
                             "write a dataset there; repeat it for more than one")
    parser.add_argument("--log-dir", metavar="FOLDER",
                        help="where to write worker.log, All-Well's own messages; without it they go to standard "
                             "error, which the client keeps")
    args = parser.parse_args(argv)
    app_python = shutil.which(args.app_python)
    if app_python is None:
        parser.error(f"--app-python: {args.app_python} is not a program that can be run.")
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
    # Made absolute because the worker starts in another folder, and not resolved: a virtual environment's python is a
    # link, and following it leaves the environment.
    return Config(os.path.abspath(app_python), allowed, log_path)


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
    from agent.mcp_server.server import build_server        # here, so that the flags are readable without ``mcp``

    worker = Supervisor(worker_command(config.app_python), config.log_path)
    end_worker_on_signals(worker)
    try:
        hello = await worker.start()
        await build_server(worker, config.allowed, hello).run_stdio_async()
    finally:
        await worker.close()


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
