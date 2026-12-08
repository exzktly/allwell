"""The guard of the one write path of track corrections catches each way of writing or locating the edits file (row L10).

Lives apart from ``tests/test_guards_bite.py`` because the guard it drives is ``tests/test_tracking_edit_path.py``'s, which
a build without the Tracking feature does not have: this file leaves with the feature (``tests/test_tracking_*.py``,
row J14) and that one stays.
"""

from __future__ import annotations

import pytest

from tests.test_guards_bite import _run_scan, _write

EDIT_PATH_VIOLATIONS = {
    "bare_append": "from review.persistence.track_edits import append_ops\n\n\ndef apply(d, w, ops):\n    append_ops(d, w, ops)\n",
    "attribute_remove": "from review.persistence import track_edits\n\n\ndef undo(d, w, ids):\n    track_edits.remove_ops(d, w, ids)\n",
    "locating_the_file": "from review.persistence.track_edits import edits_path\n\n\ndef where(d, w):\n    return edits_path(d, w)\n",
    # an alias hides the name from a scan for the call
    "aliased_import": ("from review.persistence.track_edits import append_ops as _save\n\n\n"
                       "def apply(d, w, ops):\n    _save(d, w, ops)\n"),
    # a reference stored now and called later has no call at the place it is named
    "stored_reference": ("from review.persistence import track_edits\n\nWRITERS = (track_edits.append_ops, "
                         "track_edits.remove_ops)\n\n\ndef apply(d, w, ops):\n    WRITERS[0](d, w, ops)\n"),
    # the file's name built by hand locates it without any of the three names
    "hand_built_name": 'import json\n\n\ndef put(d, w, doc):\n    (d / "tracks" / f"{w}_edits.json").write_text(json.dumps(doc))\n',
}


@pytest.mark.parametrize("shape", sorted(EDIT_PATH_VIOLATIONS))
def test_edit_path_guard_catches_a_second_writer(tmp_path, monkeypatch, shape):
    bad = _write(tmp_path, "bad_edit_writer.py", EDIT_PATH_VIOLATIONS[shape])
    exc = _run_scan(monkeypatch, "tests.test_tracking_edit_path",
                    "test_no_module_writes_or_locates_the_edits_file_except_the_one_write_path", [bad])
    assert exc is not None, f"the {shape} writer of the edits file went uncaught"
    assert "bad_edit_writer.py" in str(exc)


def test_edit_path_guard_clears_a_module_that_only_reads_the_corrections(tmp_path, monkeypatch):
    good = _write(tmp_path, "good_edit_reader.py",
                  "from review.persistence.track_edits import read_edits\n\n\ndef ops(d, w):\n    return read_edits(d, w)\n")
    assert _run_scan(monkeypatch, "tests.test_tracking_edit_path",
                     "test_no_module_writes_or_locates_the_edits_file_except_the_one_write_path", [good]) is None
