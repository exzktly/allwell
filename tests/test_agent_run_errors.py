"""Why wells failed, told to an agent (``agent/run_errors.py``): causes, the run each belongs to, and what is short.

The first test is the whole path: the real worker, a real run in which one well fails, and the question after it. The rest
write records with the pipeline's own writers and age them, so that the right run and the wrong one give different answers.
"""

from __future__ import annotations

import json
import os
import time
import zipfile
from pathlib import Path

import pytest

from agent import jobs
from agent import protocol as P
from agent import run_errors as E
from pipeline import error_records as records
from pipeline.completeness import utc_iso
from services import run_journal
from tests._agent_worker import AgentProcess
from tests._standin_remote import _blobs_tif, field_plate

HOUR = 3600.0
SETTINGS = {"plate": "ordinary", "segmentation_method": "classical_threshold"}


@pytest.fixture(autouse=True)
def own_state(tmp_path, monkeypatch):
    monkeypatch.setenv("ALLWELL_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("ALLWELL_REMOTES", str(tmp_path / "remotes.toml"))


def _ask(folder, limit=20) -> dict:
    return E.run_errors(P.RunErrors(path=str(folder), limit=limit))


# ── the whole path ──────────────────────────────────────────────────────────

def test_a_run_in_which_one_well_fails_is_explained_by_the_real_worker(tmp_path):
    inp, _out = field_plate(tmp_path, ("A01", "A02", "A03"))
    with zipfile.ZipFile(inp / "A02.zip", "w") as zf:
        for fov, good in {"1": True, "2": False, "3": False}.items():
            for channel in ("NIR", "GFP"):
                zf.writestr(f"exp_{channel}_A02_{fov}_T01.tif", _blobs_tif(1) if good else b"II*\0 not an image")
    before = {p.name: p.read_bytes() for p in inp.iterdir()}
    ask = {"path": str(inp.parent), "settings": SETTINGS}
    with AgentProcess(tmp_path) as worker:
        planned = worker.ask("plan_run", **ask)["result"]
        begun = worker.ask("start_run", **ask, plan_id=planned["plan_id"], approved=True)["result"]
        deadline = time.monotonic() + 80
        while (ended := worker.ask("job_status", job_id=begun["job_id"])["result"])["state"] in jobs.LIVE:
            assert time.monotonic() < deadline, ended
            time.sleep(0.2)
        assert ended["state"] == "partial" and ended["result"]["partial_wells"] == ["A02"], ended
        files = sorted(p for p in inp.parent.rglob("*") if p.is_file())
        stamps = [p.stat().st_mtime_ns for p in files]
        got = worker.ask("run_errors", path=str(inp.parent))["result"]
        checked = worker.ask("validate_dataset", path=str(inp.parent))["result"]
        assert sorted(p for p in inp.parent.rglob("*") if p.is_file()) == files
        assert [p.stat().st_mtime_ns for p in files] == stamps, "a question changed the dataset"
    assert {p.name: p.read_bytes() for p in inp.iterdir()} == before

    (cause,) = got["errors"]
    assert (cause["belongs_to"], cause["wells"], cause["records"]) == ("the latest run", {"count": 1, "names": ["A02"]}, 2)
    assert cause["fields"] == {"count": 2, "examples": [{"well": "A02", "field": "2", "timepoint": "T01"},
                                                        {"well": "A02", "field": "3", "timepoint": "T01"}]}
    assert cause["exception_type"] in cause["traceback_end"] and cause["message"] and cause["raised_in"]
    assert str(tmp_path) not in json.dumps(cause) and got["records"]["the latest run"] == 2
    assert got["latest_run"]["ended"] == "to its end" and got["latest_run"]["going_on_now"] is None
    (short,) = got["wells_not_whole"]["wells"]
    assert (short["well"], short["state"], short["has_an_error_record"]) == ("A02", "partial", True)
    assert short["missing_examples"] == [["2", "T01"], ["3", "T01"]] and got["wells_not_whole"]["of"] == 3

    assert (checked["verdict"], checked["expected"], checked["measured"]) == ("incomplete", 5, 3)
    kinds = {f["kind"]: f for f in checked["findings"]}
    assert kinds["missing_fov_tp"]["wells"]["names"] == kinds["recorded_failures"]["wells"]["names"] == ["A02"]


# ── a dataset with records ──────────────────────────────────────────────────

class _Plate:
    """A dataset's ``out`` whose records are written by the pipeline's own functions, at the time a test says."""

    def __init__(self, folder: Path):
        self.root, self.out = folder, folder / "out"
        self.out.mkdir(parents=True)
        self.now = time.time()

    def check(self, *, started=-1.0, finished=-0.5, wells=None, **more):
        """The completeness record of a run that went from *started* to *finished* hours from now."""
        block = {"source": "run", "started_at": None if started is None else utc_iso(self.now + started * HOUR),
                 "finished_at": utc_iso(self.now + finished * HOUR), "wells": wells or {}, **more}
        (self.out / "pipeline_info.json").write_text(json.dumps(
            {"schema": "experiment:channel:well:fov:timepoint", "separator": "_", "run_check": block}))

    def fails(self, well, exc, *, at, run="now", image=None, chained=None, where=None):
        """A record *at* hours from now, of the whole *well* or of one *image* of it."""
        os.environ[records.RUN_ID_ENV] = run
        try:
            try:
                if where:
                    where(exc)
                raise exc from chained
            except Exception as caught:
                path = (records.write_fov_failure(self.out, well, image, caught) if image
                        else records.write_well_failure(self.out, well, caught))
        finally:
            del os.environ[records.RUN_ID_ENV]
        text = path.read_text()
        when = self.now + at * HOUR
        old = next(line for line in text.splitlines() if line.startswith("Written:"))
        path.write_text(text.replace(old, f"Written:         {utc_iso(when)}"))
        kept = path.with_name(f"{path.stem}_{run}_{len(list(path.parent.iterdir()))}.txt")
        path.rename(kept)
        # What a copy between disks does to the file's own time: the record's own header is what counts.
        os.utime(kept, (when, when))
        return kept


@pytest.fixture
def plate(tmp_path):
    return _Plate(tmp_path / "plate")


def _by(got, run="the latest run"):
    return [e for e in got["errors"] if e["belongs_to"] == run]


def test_one_cause_in_many_wells_is_one_entry_and_two_causes_are_two(plate):
    plate.check()
    wells = [f"{row}{col:02d}" for row in "ABCDE" for col in range(1, 13)]
    for n, well in enumerate(wells):
        image = f"exp_NIR_{well}_{n}_T{n:02d}"
        plate.fails(well, OSError(f"cannot read '{plate.root}/in/{well}.zip/{image}.tif' at byte {n * 512}"), at=-0.8, image=image)
    for well in ("A01", "H12"):
        plate.fails(well, OSError("No space left on device"), at=-0.8)
    got = _ask(plate.root)
    reads, space = got["errors"]
    assert reads["wells"] == {"count": 60, "names": wells} and reads["records"] == 60
    assert space["wells"]["names"] == space["whole_wells"]["names"] == ["A01", "H12"] and space["fields"]["count"] == 0
    assert reads["whole_wells"]["count"] == 0
    assert reads["fields"]["count"] == 60 and len(reads["fields"]["examples"]) == E.MOST_FIELDS
    assert reads["fields"]["examples"][1] == {"well": "A02", "field": "1", "timepoint": "T01"}
    assert reads["message"] == "cannot read '<dataset>/in/A01.zip/exp_NIR_A01_0_T00.tif' at byte 0"
    assert reads["other_wordings"]["count"] == 59 and "A02.zip" in reads["other_wordings"]["examples"][0]
    assert got["left_out"] == {"causes": 0, "records": 0}


@pytest.mark.parametrize("words", [
    "cannot open store/{colour}.tif: gone", "'{colour}.zip' is not an archive", "well {well} has no image", "nothing in {image}"])
def test_what_names_the_well_or_its_file_does_not_make_another_cause(plate, words):
    plate.check()
    for well, colour in (("A01", "blue"), ("B02", "green")):
        image = f"{colour}_NIR_{well}_1_T01"
        plate.fails(well, OSError(words.format(well=well, colour=colour, image=image)), at=-0.8, image=image)
    (entry,) = _ask(plate.root)["errors"]
    assert entry["wells"]["names"] == ["A01", "B02"] and entry["other_wordings"]["count"] == 1


def test_the_same_words_from_another_place_or_type_are_another_cause(plate):
    plate.check()

    def elsewhere(exc):
        raise exc

    plate.fails("A01", ValueError("empty"), at=-0.8)
    plate.fails("A02", ValueError("empty"), at=-0.8, where=elsewhere)
    plate.fails("A03", KeyError("empty"), at=-0.8)
    assert sorted(e["wells"]["names"] for e in _ask(plate.root)["errors"]) == [["A01"], ["A02"], ["A03"]]


def test_an_earlier_runs_records_do_not_read_as_this_runs(plate):
    """The same cause, before and in the last run, and one well whose old failure a whole result has answered since."""
    whole = {"health": "complete", "failed": []}
    plate.check(wells={"A01": {"health": "partial", "intent": 4, "missing_count": 1, "missing": [["2", "T01"]]},
                       "A02": {"health": "no_output", "intent": 4, "missing_count": 4}, "A03": whole})
    plate.fails("A01", OSError("disk full"), at=-0.8, run="now")
    for well in ("A02", "A03"):
        plate.fails(well, OSError("disk full"), at=-50, run="old")
    (plate.out / "measurements_A02.csv").write_text("well\n")
    got = _ask(plate.root)
    assert [(e["belongs_to"], e["wells"]["names"]) for e in got["errors"]] == [
        ("the latest run", ["A01"]), ("an earlier run", ["A02"]), ("resolved", ["A03"])]
    assert got["records"] == {"the latest run": 1, "a download": 0, "not known": 0, "an earlier run": 1, "resolved": 1}
    assert _by(got, "an earlier run")[0]["results_written_since"]["names"] == ["A02"]
    assert "results_written_since" not in _by(got)[0] and "not a failure of the last run" in got["belongs_to_means"]["an earlier run"]
    assert set(got["belongs_to_means"]) == {"the latest run", "an earlier run", "resolved"}
    short = got["wells_not_whole"]["wells"]
    assert [(w["well"], w["has_an_error_record"]) for w in short] == [("A01", True), ("A02", True)]


def test_results_older_than_the_record_are_not_called_written_since(plate):
    plate.check()
    plate.fails("A02", OSError("disk full"), at=-50, run="old")
    table = plate.out / "measurements_A02.csv"
    table.write_text("well\n")
    os.utime(table, (plate.now - 60 * HOUR,) * 2)
    assert _ask(plate.root)["errors"][0]["results_written_since"] == {"count": 0, "names": []}


def test_a_record_put_away_when_its_well_was_measured_is_resolved(plate):
    plate.check(wells={"A01": {"health": "partial"}})
    path = plate.fails("A01", OSError("disk full"), at=-0.8)
    away = path.parent / records.SUPERSEDED_DIRNAME
    away.mkdir()
    path.rename(away / path.name)
    got = _ask(plate.root)
    assert [e["belongs_to"] for e in got["errors"]] == ["resolved"] and "superseded" in got["errors"][0]["file"]
    assert got["errors_folder"]["state"] == "holds records"
    # What it says is over, so it is no explanation of the well being short now.
    assert got["wells_not_whole"]["wells"][0]["has_an_error_record"] is False


def test_a_host_whose_clock_is_behind_does_not_split_a_run(plate):
    """Records of one run share its name, so the one dated before the start goes with the one after it."""
    plate.check(started=-1.0)
    plate.fails("A01", OSError("disk full"), at=-1.05, run="now")
    plate.fails("A02", OSError("disk full"), at=-0.9, run="now")
    plate.fails("A03", OSError("disk full"), at=-1.05, run="old")
    got = _ask(plate.root)
    assert [(e["belongs_to"], e["wells"]["names"]) for e in got["errors"]] == [
        ("the latest run", ["A01", "A02"]), ("an earlier run", ["A03"])]


def test_the_records_own_time_counts_and_not_the_files(plate):
    """A dataset copied to another disk has files of today."""
    plate.check()
    os.utime(plate.fails("A01", OSError("disk full"), at=-50, run="old"), (plate.now, plate.now))
    assert _ask(plate.root)["errors"][0]["belongs_to"] == "an earlier run"


def test_a_record_without_a_time_of_its_own_goes_by_the_file(plate):
    plate.check()
    path = plate.fails("A01", OSError("disk full"), at=-50, run="old")
    path.write_text("".join(line for line in path.read_text().splitlines(True) if not line.startswith("Written:")))
    os.utime(path, (plate.now - 50 * HOUR,) * 2)
    got = _ask(plate.root)["errors"][0]
    assert got["belongs_to"] == "an earlier run" and got["written"]["first"] == utc_iso(plate.now - 50 * HOUR)


def test_a_record_that_names_no_run_goes_by_its_time(plate):
    plate.check()
    for well, at in (("A01", -0.8), ("A02", -50)):
        path = plate.fails(well, OSError("disk full"), at=at)
        path.write_text("".join(line for line in path.read_text().splitlines(True) if not line.startswith("Run:")))
    assert [(e["belongs_to"], e["wells"]["names"]) for e in _ask(plate.root)["errors"]] == [
        ("the latest run", ["A01"]), ("an earlier run", ["A02"])]


def test_what_a_download_lost_is_not_a_runs_failure(plate):
    plate.check()
    records.write_note(plate.out, "A04", "A04_local_zip_unreadable.txt", "A04_out.zip was cut short on the way here.",
                       exception_type="BadZipFile")
    (entry,) = _ask(plate.root)["errors"]
    assert (entry["belongs_to"], entry["message"]) == ("a download", "A04_out.zip was cut short on the way here.")
    assert entry["raised_in"] is None and entry["wells"]["names"] == ["A04"]


# ── which run was the last ──────────────────────────────────────────────────

def _journal(plate, *, opened, closed=None, outcome="error", wells=()):
    """The app's journal of a run, moved to when a test says it was."""
    token = run_journal.open_run(plate.out, spec=None, mode="remote", input_dir=plate.root / "in")
    for well, state, reason in wells:
        run_journal.record_well(plate.out, well, state, reason=reason)
    if closed is not None:
        run_journal.close_run(plate.out, outcome=outcome, run_token=token)
    path = plate.out / run_journal.JOURNAL_DIRNAME / "run.json"
    kept = json.loads(path.read_text())
    kept["opened_at"], kept["closed_at"] = plate.now + opened * HOUR, None if closed is None else plate.now + closed * HOUR
    path.write_text(json.dumps(kept))


def test_a_run_that_never_got_going_is_the_last_one_all_the_same(plate):
    """It took the completeness record away as it started, or came after it; the journal is what knows of it."""
    plate.check(started=-9, finished=-8)
    _journal(plate, opened=-2, closed=-1.5)
    plate.fails("A01", OSError("first run"), at=-8.5, run="old")
    plate.fails("A02", OSError("second run"), at=-1.8)
    got = _ask(plate.root)
    assert got["latest_run"] == {"started_at": utc_iso(plate.now - 2 * HOUR), "finished_at": utc_iso(plate.now - 1.5 * HOUR),
                                 "ended": "with an error", "known_from": "the run journal", "going_on_now": None}
    assert [(e["belongs_to"], e["message"]) for e in got["errors"]] == [
        ("the latest run", "second run"), ("an earlier run", "first run")]


def test_a_run_that_failed_before_any_well_says_what_it_was_told(plate):
    _journal(plate, opened=-2, closed=-1.5)
    assert "stopped_with" not in _ask(plate.root)["latest_run"], "there is nothing to quote"
    path = plate.out / run_journal.JOURNAL_DIRNAME / "run.json"
    kept = json.loads(path.read_text())
    path.write_text(json.dumps({**kept, "message": f"No space left in {plate.root}/out"}))
    assert _ask(plate.root)["latest_run"]["stopped_with"] == "No space left in <dataset>/out"
    path.write_text(json.dumps({**kept, "message": "x", "outcome": "stopped"}))
    assert "stopped_with" not in _ask(plate.root)["latest_run"], "the person stopped it: nothing went wrong"


def test_a_run_that_was_killed_is_said_to_have_left_its_journal_open(plate):
    _journal(plate, opened=-2)
    got = _ask(plate.root)
    assert "never closed" in got["latest_run"]["ended"] and got["latest_run"]["finished_at"] is None
    assert "no pipeline_info.json" in got["latest_run"]["note"] and got["wells_not_whole"]["count"] is None


def test_a_remote_runs_check_takes_its_start_from_the_journal(plate):
    """The check made after a fetch did not see the run start."""
    plate.check(started=None, finished=-0.5)
    _journal(plate, opened=-3, closed=-0.4, wells=[("A05", "not-fetched", "connection lost"), ("A06", "failed", "no reply"),
                                                  ("A07", "not-fetched", "connection lost"), ("A08", "fetched", "")])
    plate.fails("A01", OSError("before"), at=-4, run="old")
    plate.fails("A02", OSError("in it"), at=-2)
    got = _ask(plate.root)
    assert got["latest_run"]["started_at"] == utc_iso(plate.now - 3 * HOUR)
    assert got["latest_run"]["known_from"] == "the completeness record"
    assert [(e["belongs_to"], e["message"]) for e in got["errors"]] == [
        ("the latest run", "in it"), ("an earlier run", "before")]
    assert got["wells_the_app_recorded"] == [
        {"state": "measured on the remote host and not brought back", "reason": "connection lost",
         "wells": {"count": 2, "names": ["A05", "A07"]}},
        {"state": "failed", "reason": "no reply", "wells": {"count": 1, "names": ["A06"]}}]


def test_the_journal_of_an_older_run_is_not_told_as_the_last_ones(plate):
    plate.check(started=-1)
    _journal(plate, opened=-9, closed=-8, wells=[("A05", "failed", "long ago")])
    got = _ask(plate.root)
    assert got["wells_the_app_recorded"] == [] and got["latest_run"]["started_at"] == utc_iso(plate.now - HOUR)


def test_where_no_run_left_a_start_the_records_are_not_placed(plate):
    """Validate's record describes the folder and no run. Its wells still say which failures are over."""
    plate.check(source="validate", started=None, finished=-0.5, wells={"A02": {"health": "complete"}})
    plate.fails("A01", OSError("some day"), at=-4)
    plate.fails("A02", OSError("some day"), at=-4)
    got = _ask(plate.root)
    assert [(e["belongs_to"], e["wells"]["names"]) for e in got["errors"]] == [("not known", ["A01"]), ("resolved", ["A02"])]
    assert got["latest_run"]["started_at"] is None and got["wells_not_whole"]["checked_by"] == "Validate"
    assert got["latest_run"]["known_from"].startswith("nothing")


@pytest.mark.parametrize("more, says", [({"ended_early": True}, "before it reached its end"),
                                        ({"ended_early": True, "suspended": True}, "suspended by the person")])
def test_a_run_that_ended_early_says_so(plate, more, says):
    plate.check(**more)
    assert _ask(plate.root)["latest_run"]["ended"] == says


def test_a_check_that_was_turned_off_is_no_finding_of_whole_wells(plate):
    plate.check(skipped=True)
    got = _ask(plate.root)
    assert got["wells_not_whole"]["count"] is None and got["latest_run"]["started_at"] is None


def test_a_job_that_writes_there_now_is_named(plate, monkeypatch):
    plate.check()
    monkeypatch.setattr(jobs, "every", lambda: ["job-1"])
    monkeypatch.setattr(jobs, "read", lambda _path: {"writes": str(plate.out)})
    monkeypatch.setattr(jobs, "state", lambda _job: "running")
    assert _ask(plate.root)["latest_run"]["going_on_now"] == "job-1"
    monkeypatch.setattr(jobs, "state", lambda _job: "waiting")
    assert _ask(plate.root)["latest_run"]["going_on_now"] is None, "one that waits for its turn writes nothing yet"
    assert jobs.writing_in(plate.root) == "job-1"


# ── the folder ──────────────────────────────────────────────────────────────

def test_no_errors_folder_an_empty_one_and_one_that_cannot_be_read_are_three_answers(plate):
    plate.check()
    none = _ask(plate.root)["errors_folder"]
    (plate.out / "errors").mkdir()
    (plate.out / "errors" / ".DS_Store").write_bytes(b"\0")
    (plate.out / "errors" / "._A01_pid4.txt").write_bytes(b"\0\5\26\7")
    empty = _ask(plate.root)["errors_folder"]
    (plate.out / "errors" / "notes.txt").write_text("a shopping list")
    odd = _ask(plate.root)["errors_folder"]
    assert (none["state"], empty["state"], odd["state"]) == ("none", "empty", "holds records")
    assert "does not show that every well was measured" in none["says"] and "not known" in empty["says"]
    assert empty["unreadable_files"]["count"] == 0 and odd["unreadable_files"] == {"count": 1, "names": ["notes.txt"]}


def test_an_errors_folder_that_is_a_file_or_closed_is_unreadable(plate, monkeypatch):
    plate.check()
    (plate.out / "errors").write_text("")
    assert _ask(plate.root)["errors_folder"]["state"] == "unreadable"
    (plate.out / "errors").unlink()
    (plate.out / "errors").mkdir()
    listed = Path.iterdir

    def closed(self):
        if self.name == "errors":
            raise PermissionError(13, "Permission denied")
        return listed(self)

    monkeypatch.setattr(Path, "iterdir", closed)
    got = _ask(plate.root)["errors_folder"]
    assert got["state"] == "unreadable" and "Permission denied" in got["says"]


def test_a_record_that_cannot_be_opened_is_counted_and_not_dropped(plate, monkeypatch):
    plate.check()
    path = plate.fails("A01", OSError("x"), at=-0.8)
    monkeypatch.setattr(E, "record_text", lambda record: (_ for _ in ()).throw(PermissionError()))
    got = _ask(plate.root)
    assert got["errors"] == [] and got["errors_folder"]["unreadable_files"]["names"] == [path.name]


def test_the_results_folder_itself_may_be_given(plate):
    plate.check()
    plate.fails("A01", OSError(f"cannot open {plate.root}/in/A01.zip"), at=-0.8)
    got = _ask(plate.out)
    assert got["dataset"] == str(plate.root) and got["errors"][0]["message"] == "cannot open <dataset>/in/A01.zip"


def test_a_folder_of_another_name_with_results_in_it_is_read(tmp_path):
    (tmp_path / "results").mkdir()
    (tmp_path / "results" / "pipeline_info.json").write_text("{}")
    assert _ask(tmp_path / "results")["dataset"] == str(tmp_path / "results")


def test_a_sidecar_that_cannot_be_read_is_said(plate):
    for text, says in (("{", "could not be read"), ("[]", "not a record")):
        (plate.out / "pipeline_info.json").write_text(text)
        assert says in _ask(plate.root)["latest_run"]["note"]


def test_what_cannot_be_asked_is_refused(plate, tmp_path):
    (tmp_path / "raw").mkdir()
    for path, limit, says in ((tmp_path / "raw", 20, "holds no results"), (tmp_path / "gone", 20, "There is no folder"),
                              ("plate", 20, "not an absolute path"), (plate.root, 0, "limit must be 1")):
        with pytest.raises(P.Refused, match=says):
            _ask(path, limit)


# ── what is quoted, and how much ────────────────────────────────────────────

def test_names_of_the_person_are_shortened_and_that_is_said(plate):
    plate.check()
    path = plate.fails("A01", OSError("x"), at=-0.8)
    head = path.read_text().split("\n\n")[0]
    path.write_text(head + '\n\nTraceback (most recent call last):\n'
                    '  File "/home/maria/allwell/pipeline/io.py", line 9, in read\n    go()\n    ^^^^\n'
                    'OSError: no /Users/maria/x, /root/y, C:\\Users\\Maria Lopez\\z or \'C:\\\\Users\\\\Maria\\\\q\'\n'
                    '\tsecond\x1b[31m line\n')
    got = _ask(plate.root)
    (entry,) = got["errors"]
    assert entry["message"] == "no ~/x, ~/y, ~\\z or '~\\\\q'\n second?[31m line"
    assert entry["raised_in"] == ".../pipeline/io.py, line 9, in read"
    assert "aria" not in json.dumps(got) and "home folders are written ~" in got["quoted"]
    assert "named by their last folder" in got["quoted"] and "<dataset>" not in got["quoted"]


def test_the_hosts_folders_are_shortened_too(plate):
    plate.check()
    _journal(plate, opened=-1, closed=-0.4)
    run_journal.record_remote(plate.out, run_id="r", cache_key="k", host_alias="hpc", remote_input_dir="/gpfs/lab/maria/in",
                              remote_output_dir="/gpfs/lab/maria/out")
    plate.fails("A01", OSError("cannot write /gpfs/lab/maria/out/A01.csv"), at=-0.8)
    got = _ask(plate.root)
    assert got["errors"][0]["message"] == "cannot write <host folder>/A01.csv" and "maria" not in json.dumps(got)


def test_what_an_exception_came_from_is_told_though_the_end_leaves_it_out(plate):
    plate.check()
    plate.fails("A01", RuntimeError("the well could not be written"), at=-0.8, chained=OSError("No space left on device"))
    (entry,) = _ask(plate.root)["errors"]
    assert entry["message"] == "the well could not be written"
    assert entry["came_from"] == ["OSError: No space left on device"]


def test_a_long_text_is_cut_and_the_rest_counted(plate):
    plate.check()
    plate.fails("A01", ValueError("m" * 5000 + "\n" + "\n".join(f"line {n}" for n in range(30))), at=-0.8)
    (entry,) = _ask(plate.root)["errors"]
    assert entry["message"].startswith("m" * E.MESSAGE_CHARS + " [... ") and entry["traceback_end"].endswith("line 29")
    assert entry["traceback_end"].count("\n") == E.TRACEBACK_LINES - 1 and entry["traceback_left_out"]["lines"] > 20
    plate.fails("A02", ValueError("n" * 5000), at=-0.8)
    entry = _ask(plate.root)["errors"][1]
    assert len(entry["traceback_end"]) == E.TRACEBACK_CHARS and entry["traceback_left_out"]["characters"] > 3000


def test_an_answer_stays_small_and_says_what_it_left_out(plate):
    """Sixty causes of long words in the wells of a whole plate."""
    wells = [f"{row}{col:02d}" for row in "ABCDEFGH" for col in range(1, 13)]
    plate.check(wells={w: {"health": "no_output", "intent": 9, "missing_count": 9} for w in wells})
    kinds = [type(f"Kind{n:02d}Error", (Exception,), {}) for n in range(60)]
    for n, kind in enumerate(kinds):
        for well in wells[:60 - n]:
            plate.fails(well, kind("w" * 3000), at=-0.8, image=f"exp_NIR_{well}_1_T01")
    got = _ask(plate.root, limit=3)
    assert [e["exception_type"] for e in got["errors"]] == ["Kind00Error", "Kind01Error", "Kind02Error"]
    assert got["left_out"] == {"causes": 57, "records": sum(range(1, 58))}
    got = _ask(plate.root, limit=10_000)
    assert len(got["errors"]) == E.MOST_ENTRIES and got["left_out"]["causes"] == 60 - E.MOST_ENTRIES
    assert len(json.dumps(got)) < 250_000
    short = got["wells_not_whole"]
    assert (short["count"], len(short["wells"]), short["left_out"]) == (96, E.MOST_SHORT_WELLS, 96 - E.MOST_SHORT_WELLS)
    # The ones nothing here explains come first.
    assert short["wells"][0]["well"] == wells[60] and short["wells"][0]["has_an_error_record"] is False


def test_why_a_well_was_given_up_is_quoted_from_the_runs_report(plate):
    plate.check(wells={"A01": {"health": "partial", "intent": 4, "missing_count": 2}, "A02": {"health": "complete"},
                       "A03": {"health": "complete", "failed": ["x"]}})
    path = plate.out / "pipeline_info.json"
    info = json.loads(path.read_text())
    info["run_report"] = {"wells": {"A01": {"aborted_reason": f"the disk of {plate.root} is full"}}}
    path.write_text(json.dumps(info))
    a01, a03 = _ask(plate.root)["wells_not_whole"]["wells"]
    assert a01["stopped_because"] == "the disk of <dataset> is full" and "stopped_because" not in a03
    assert (a03["well"], a03["fields_failed"]) == ("A03", 1)


def test_an_image_whose_name_does_not_fit_the_layout_is_named(plate):
    plate.check()
    plate.fails("A01", OSError("x"), at=-0.8, image="exp_NIR_A01_2")
    assert _ask(plate.root)["errors"][0]["fields"]["examples"] == [
        {"well": "A01", "field": None, "timepoint": None, "image": "exp_NIR_A01_2"}]
