"""An agent's job that is killed, or asked to stop, at one named point of the page's in-place code.

``python tests/_in_place_job.py <point> <kill|stop> <the job's folder>`` is ``agent.job_process`` for that job, with one
function of the page's code replaced by itself and the end of the process, or the request to stop, right before or after it.
One archive at a time, so the first well is the one that is done.
"""

from __future__ import annotations

import os
import signal
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from datasets.concatenate import in_place  # noqa: E402
from datasets.subset import apply_raw  # noqa: E402
from datasets.subset.subset_compute import IN_PLACE_MARKER  # noqa: E402
from util import zip_append  # noqa: E402


def _before(owner, name, here, when=lambda *_a: True):
    real = getattr(owner, name)

    def replaced(*args, **kwargs):
        if when(*args):
            here()
        return real(*args, **kwargs)
    setattr(owner, name, replaced)


def _after(owner, name, here, when=lambda *_a: True):
    real = getattr(owner, name)

    def replaced(*args, **kwargs):
        done = real(*args, **kwargs)
        if when(*args):
            here(*args)
        return done
    setattr(owner, name, replaced)


def _flushed(here):
    def after(_src, _info, archive, _dest):
        archive.fp.flush()      # what a kill leaves is what has reached the file
        here()
    return after


def _half_a_copy(here):
    real = apply_raw.copy_container_members

    def replaced(*args, progress, **kwargs):
        def on(done, total):
            here()
            progress(done, total)
        return real(*args, progress=on, **kwargs)
    apply_raw.copy_container_members = replaced


def _shortened(staged, *_args):
    staged.write_bytes(staged.read_bytes()[:-30])


def _is(name):
    return lambda path, *_a, **_k: path.name == name


POINTS = {
    # Subset in place, in the order it works
    "written down": lambda here: _before(apply_raw, "_sweep_staging", here),
    "half a copy": _half_a_copy,
    "copy whole": lambda here: _before(os, "replace", here, lambda src, *_a: str(src).endswith(apply_raw.STAGING_SUFFIX)),
    "copy cut short": lambda _here: _after(apply_raw, "copy_container_members", _shortened),
    "one well cut": lambda here: _after(os, "replace", lambda *_a: here(), lambda src, *_a: str(src).endswith(apply_raw.STAGING_SUFFIX)),
    "all wells cut": lambda here: _before(apply_raw, "_carry_sidecars", here),
    "record cut": lambda here: _after(apply_raw, "write_record", lambda *_a: here()),
    "before struck out": lambda here: _before(Path, "unlink", here, _is(IN_PLACE_MARKER)),
    # Concatenate in place
    "run noted": lambda here: _after(zip_append.AppendRun, "__enter__", lambda *_a: here()),
    "half an archive": lambda here: _after(in_place, "copy_member_raw", _flushed(here)),
    "one archive added to": lambda here: _before(in_place, "verify_well", here),
    "new archive made": lambda here: _before(in_place, "verify_well", here, lambda item: item.well == "D04"),
    "record merged": lambda here: _after(in_place, "_merge_acquisition_records", lambda *_a: here()),
    "committed": lambda here: _after(Path, "unlink", lambda *_a: here(), _is(zip_append.RUN_JOURNAL_NAME)),
    "before the tracks": lambda here: _before(in_place, "_finish", here),
    # the undo
    "one put back": lambda here: _after(zip_append, "_restore", lambda *_a: here()),
    "all put back": lambda here: _before(Path, "unlink", here, _is(zip_append.RUN_JOURNAL_NAME)),
}


def main(point: str, how: str, folder: Path) -> int:
    def here():
        if how == "kill":
            os.kill(os.getpid(), signal.SIGKILL)
        (folder / "stop").touch()
        time.sleep(0.6)         # a job looks for that file twice a second

    apply_raw.pick_workers = in_place.pick_workers = lambda *_a: 1
    POINTS[point](here)
    from agent import job_process

    return job_process.main(folder)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2], Path(sys.argv[3])))
