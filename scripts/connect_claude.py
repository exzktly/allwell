#!/usr/bin/env python
"""Connect this copy of All-Well's source to Claude: ``python scripts/connect_claude.py --allow <folder> [...]``.

Run it with the Python that runs ``allwell.py``. The app's MCP window does the same for Claude Desktop; the work is in
``agent/connecting.py``, which says what is written where. ``--help`` lists the rest, ``--check`` says why Claude has no All-Well tool.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agent.connecting import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
