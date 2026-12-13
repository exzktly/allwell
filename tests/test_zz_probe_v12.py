from tests.test_remote_volume_runs import *  # noqa
from tests.test_remote_volume_runs import _finished_on_the_server, _resume, _text, remote, plate, host  # noqa
import tests.test_remote_volume_runs as T
spawn = T.spawn

import pytest
@pytest.mark.parametrize("handling,archive", [("volume", False), ("max", True)])
def test_probe(plate, host, remote, stop_fetchers, handling, archive):
    remote_out = _finished_on_the_server(plate, host, remote, stop_fetchers, handling, archive=archive)
    (remote.path(remote_out) / ".aw_complete" / "B02.json").unlink()
    launches, up = len(remote.launched), list(remote.uploads)
    r, events = _resume(plate, host, stop_fetchers, handling)
    print("=====", handling)
    print(_text(events))
    print("EVENTS kinds", [e[0] for e in events][-5:], [e for e in events if e[0] not in ("line",)][:10])
    print("UPLOADS before", up, "after", remote.uploads)
    print("LAUNCHES", launches, len(remote.launched))
    print("LOCAL", sorted(p.name for p in plate[1].rglob("*")))
    print("TREE", sorted(str(p.relative_to(plate[1])) for p in plate[1].rglob("*")))
    assert 0
