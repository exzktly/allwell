"""Where the files are that the person's own All-Well keeps, for a worker that keeps its own somewhere else.

``allwell_agent.py`` gives this process a state folder of its own. The person's queue and recipes stay in the app's folder:
an agent reads them there and writes neither, because an open window holds both in memory and writes each file whole.
"""

from __future__ import annotations

import os
from pathlib import Path

from util.state_dir import APP_FOLDER_ENV, gui_state_dir


def app_folder() -> Path:
    named = os.environ.get(APP_FOLDER_ENV, "").strip()
    return Path(named) if named else gui_state_dir()
