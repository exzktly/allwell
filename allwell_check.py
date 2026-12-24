#!/usr/bin/env python
"""Check All-Well on this computer and on a person's own files, and write what was found to files they can send.

    python allwell_check.py [--dataset FOLDER] [--czi FOLDER [--try-run]] [--plate-map FILE] [--remote NAME] [--pictures]

It changes none of the files it is given and sends nothing. The work is ``agent/check/run.py``.
"""

from __future__ import annotations

import sys


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):     # a Windows terminal may not have every letter that is printed
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    from agent.check.run import main as run

    return run(argv)


if __name__ == "__main__":
    raise SystemExit(main())
