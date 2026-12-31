"""Every remote shell script quotes the paths it is given.

A staging folder or a Remote python path comes from the user's own configuration file. Interpolated bare, a space
splits it into two words and ``;`` or ``$(…)`` runs on the remote host. Each builder is called here with such a path,
and the path may appear in its script only in quoted form. Nothing starts ssh: every seam that would is replaced.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import subprocess
import types

import pytest

from services import (remote_batch_resume, remote_cache_gc, remote_conda, remote_csv, remote_fetch,
                      remote_fetch_nanowells, remote_fetch_tracks, remote_hold, remote_listing, remote_runner,
                      remote_upload)
from services.acquisition_transport import ZippedInput
from services.remote_commands import _remote_scratch_export
from services.remote_config import RemoteHost, _parse_entry
from services.remote_run_state import LocalInputMode
from services.remote_transport import _remote_join, _remote_quote, guard_script

#: A folder name with a space, a command separator and a command substitution.
BAD = "/srv/lab data;touch pwned$(id)"


def _only_quoted(script: str, *paths: str) -> None:
    """*script* holds each of *paths* quoted, and the dangerous part nowhere else."""
    rest = script
    for path in paths:
        quoted = _remote_quote(path)
        assert quoted in rest, f"{path!r} is not quoted in the script:\n{script}"
        rest = rest.replace(quoted, "")
    assert "lab data" not in rest, f"a path is interpolated unquoted:\n{rest}"


class _Ssh:
    """``_ssh_script`` that keeps every script and answers with *stdout*."""

    def __init__(self, stdout: str = ""):
        self.scripts: list[str] = []
        self.stdout = stdout

    def __call__(self, script, **_kwargs):
        self.scripts.append(script)
        return types.SimpleNamespace(returncode=0, stdout=self.stdout, stderr="")


_HOST = types.SimpleNamespace(ssh_alias="box", ssh_argv=lambda allocate_tty=False: ["ssh", "box"])


@pytest.fixture
def piped(monkeypatch):
    """The scripts the fetcher's and the lister's ``bash -s`` calls would have piped to the host."""
    scripts: list[str] = []

    def run(_argv, *, input, **_kwargs):
        scripts.append(input.decode("utf-8"))
        return types.SimpleNamespace(returncode=0, stdout=b"", stderr=b"")

    for module in (remote_fetch, remote_listing):
        monkeypatch.setattr(module, "run_bounded", run)
    return scripts


def test_the_dry_run_probe_quotes_the_path():
    ssh = _Ssh()
    runner = types.SimpleNamespace(_cache=types.SimpleNamespace(_ssh_script=ssh))
    remote_runner.RemoteRunner._log_would_delete(runner, BAD, label="run", log=lambda _m: None)
    script = ssh.scripts[0]
    _only_quoted(script, BAD)
    assert script.count(shlex.quote(BAD)) == 3, "the existence test, du and find each take the path"


def test_the_upload_verification_quotes_the_dataset_folder(monkeypatch, tmp_path):
    ssh = _Ssh(stdout="1\n")
    host = types.SimpleNamespace(ssh_alias="box", remote_staging_dir=BAD, ssh_key_path="")
    cache = remote_upload.DatasetCache(host)
    monkeypatch.setattr(cache, "_ssh_script", ssh)
    monkeypatch.setattr(cache, "_ssh_run", lambda argv, **_k: types.SimpleNamespace(returncode=0, stdout=""))
    monkeypatch.setattr(remote_upload, "acquisition_cache_key", lambda _z: "abc123")
    monkeypatch.setattr(remote_upload, "_upload_rsync_cmd", lambda _h: ["rsync"])
    monkeypatch.setattr(remote_upload, "_stream_rsync_with_retry", lambda *a, **k: (0, 0.0, 0, 1))
    zip_path = tmp_path / "A01.zip"
    zip_path.write_bytes(b"z")
    cache.ensure_uploaded(ZippedInput(tmp_path, LocalInputMode.ZIP, (zip_path,)))
    _only_quoted(ssh.scripts[-1], f"{BAD}/datasets/abc123")
    assert "/*.zip" in ssh.scripts[-1], "the pattern stays outside the quotes"


def test_the_download_size_probe_quotes_the_file(piped):
    fetcher = types.SimpleNamespace(host=_HOST)
    remote_fetch.Fetcher._remote_file_size(fetcher, f"{BAD}/A01_out.zip")
    _only_quoted(piped[0], f"{BAD}/A01_out.zip")


def test_the_cache_listing_quotes_the_staging_folder():
    _only_quoted(remote_cache_gc.listing_script(BAD), BAD)


def test_the_cache_listing_still_expands_the_default_staging_folder():
    assert remote_cache_gc.listing_script("~/.allwell-staging").startswith('cd "$HOME"/.allwell-staging/datasets ')


def test_the_csv_listing_quotes_the_output_folder(piped):
    remote_csv.list_remote_csvs(_HOST, BAD, "A01", lambda _m: None, compress=False)
    _only_quoted(piped[0], BAD)
    assert f"{shlex.quote(BAD)}/*_A01.csv {shlex.quote(BAD)}/*_A01.csv.gz" in piped[0]


def test_the_finished_wells_listing_quotes_the_output_folder():
    ssh = _Ssh()
    remote_listing.list_completed_wells(ssh, BAD)
    _only_quoted(ssh.scripts[0], BAD)
    assert f"{shlex.quote(BAD)}/*_out.zip" in ssh.scripts[0]


def test_the_track_listings_quote_each_file(monkeypatch):
    run = types.SimpleNamespace(remote_output_dir=BAD)
    _alias, paths = remote_fetch_tracks._glob_of(run, "box", "A01").split(":", 1)
    _only_quoted(paths, *remote_fetch_tracks.track_paths_to_delete(run, "A01"))
    asked: list[str] = []
    monkeypatch.setattr(remote_listing, "list_remote_glob",
                        lambda _h, src, **_k: asked.append(src) or ("box", [], None))
    remote_fetch_tracks.wells_with_tracks_not_here(_HOST, BAD, "/nowhere")
    _only_quoted(asked[0], f"{BAD}/{remote_fetch_tracks.TRACKS_DIR}")
    assert asked[0].endswith("/*_record.json")


def test_the_nanowell_listings_quote_each_file(tmp_path):
    asked: list[str] = []
    run = types.SimpleNamespace(remote_output_dir=BAD, nanowell=True, local_output_dir=str(tmp_path))
    fetcher = types.SimpleNamespace(host=_HOST, run=run,
                                    _list_remote_glob=lambda src: asked.append(src) or ("box", [], None))
    remote_fetch_nanowells.fetch_nanowell_tables(fetcher, "A01")
    assert len(asked) == 8, "five tables and three segmentation files"
    for src in asked:
        glob = src.split(":", 1)[1]
        assert glob.startswith("'") and glob.endswith("'"), f"a path is interpolated unquoted: {glob}"
        assert glob == shlex.quote(shlex.split(glob)[0]), f"a path is interpolated unquoted: {glob}"


@pytest.mark.parametrize("folder, quoted", [
    ("~/lab data", "\"$HOME\"'/lab data'"),
    ("/srv/x;touch pwned$(id)", "'/srv/x;touch pwned$(id)'"),
])
def test_a_re_anchored_well_is_listed_in_a_quoted_folder(piped, monkeypatch, tmp_path, folder, quoted):
    """``release_batch`` pulls a re-anchored well's archive and CSV again before it frees them."""
    grids = tmp_path / remote_fetch_nanowells.NANOWELL_DIR
    grids.mkdir()
    (grids / "A01_grid.json").write_text(
        json.dumps({"well": "A01", "timepoints": {"0h": {"status": "ok", "origin_method": "plate_rigid"}}}))
    run = types.SimpleNamespace(nanowell=True, csv_prefix="measurements", local_output_dir=str(tmp_path),
                                remote_output_dir=folder, nanowell_released=set(), fetched_wells={"A01"})
    fetcher = types.SimpleNamespace(
        host=_HOST, run=run, _list_remote_glob=lambda _src: ("box", [], None),
        _rsync_glob=lambda src, _dest: (len(remote_listing.list_remote_glob(_HOST, src)[1]), 0))
    monkeypatch.setattr(remote_fetch_nanowells, "_this_runs", lambda _run, _well: True)

    assert remote_fetch_nanowells.release_batch(fetcher, ["A01"], log=lambda _m: None) == []

    def asked_for(path: str) -> str:
        return guard_script(f"for f in {path}; do\n"
                            f"  if [ -e \"$f\" ]; then printf '%s\\n' \"$f\"; fi\n"
                            f"done\n"
                            f"echo '---allwell-bytes---'\n"
                            f"ls -ln {path} 2>/dev/null | awk '{{s+=$5}} END {{print s+0}}'\n"
                            f"exit 0\n")

    assert piped == [asked_for(f"{quoted}/A01_out.zip"), asked_for(f"{quoted}/measurements_A01.csv.gz")]


def test_the_hold_log_header_quotes_the_path_it_echoes():
    paths = remote_hold.HoldPaths(**{name: f"{BAD}/{name}" for name in remote_hold.HoldPaths.__dataclass_fields__})
    header = remote_hold.remote_log_script(paths).splitlines()[0].split("; tail", 1)[0]
    assert header == f"echo {shlex.quote(f'=== hold job output ({BAD}/log) ===')}", \
        "the path is echoed inside double quotes, where $(…) runs"


@pytest.mark.parametrize("configured, word", [
    ("/scratch/$USER", '"/scratch/$USER"'),
    ("/scratch/lab data", '"/scratch/lab data"'),
    ("~/scratch", '"$HOME/scratch"'),
    ("$TMPDIR/lab data", '"$TMPDIR/lab data"'),
])
def test_the_checkpoint_probe_reads_a_scratch_folder_as_the_pipeline_does(configured, word):
    ssh = _Ssh(stdout="/resolved\n")
    runner = types.SimpleNamespace(_cache=types.SimpleNamespace(_ssh_script=ssh),
                                   host=RemoteHost(name="b", ssh_alias="box", remote_scratch_dir=configured))
    run = types.SimpleNamespace(remote_output_dir=BAD)
    remote_batch_resume.report_resumable_checkpoints(runner, run, ["A01"], scratch="", log=lambda _m: None)
    _only_quoted(ssh.scripts[0], BAD)
    stamp = hashlib.blake2b(b"/resolved", digest_size=6).hexdigest()
    assert ssh.scripts[1] == (f"cd -- {word} 2>/dev/null || exit 0\n"
                              f"for d in _tmp_images_{stamp}_*; do\n"
                              f"  [ -d \"$d\" ] || continue\n"
                              f"  echo \"$d $(ls -A \"$d\" | grep -c '^\\.fov_.*\\.done$')\"\n"
                              f"done\n")
    assert _remote_scratch_export(configured) == f"export ALLWELL_SCRATCH_DIR={word}; "


def test_the_checkpoint_probe_quotes_the_output_folder_it_resolved():
    ssh = _Ssh(stdout="/srv/$HOME;x\n")
    runner = types.SimpleNamespace(_cache=types.SimpleNamespace(_ssh_script=ssh),
                                   host=RemoteHost(name="b", ssh_alias="box", remote_scratch_dir=""))
    remote_batch_resume.report_resumable_checkpoints(
        runner, types.SimpleNamespace(remote_output_dir="/o"), ["A01"], scratch="", log=lambda _m: None)
    assert ssh.scripts[1].startswith("cd -- '/srv/$HOME;x' 2>/dev/null"), "a resolved path is literal"


@pytest.mark.parametrize("configured", ["", "/elsewhere/$USER"])
@pytest.mark.parametrize("recorded, word", [
    ("/lab/R&D/staging/runs/1/out", "'/lab/R&D/staging/runs/1/out'"),
    ("/lab;x/out", "'/lab;x/out'"),
    ("/lab/$x/out", "'/lab/$x/out'"),
])
def test_the_checkpoint_probe_quotes_a_recorded_scratch_folder_as_it_stands(recorded, word, configured):
    """The journal holds the folder the pipeline printed, already expanded; it wins over the host's setting."""
    ssh, said = _Ssh(stdout="/resolved\n"), []
    runner = types.SimpleNamespace(_cache=types.SimpleNamespace(_ssh_script=ssh),
                                   host=RemoteHost(name="b", ssh_alias="box", remote_scratch_dir=configured))
    remote_batch_resume.report_resumable_checkpoints(
        runner, types.SimpleNamespace(remote_output_dir="/o"), ["A01"], scratch=recorded, log=said.append)
    assert ssh.scripts[1].splitlines()[0] == f"cd -- {word} 2>/dev/null || exit 0"
    assert said == [f"[remote] no part-way checkpoints for this plate in {recorded} — wells left part-way start again.\n"]


@pytest.mark.parametrize("recorded, configured, unseen", [("", "", True), ("", "/c", False), ("/r", "", False)])
def test_only_a_run_with_no_known_scratch_folder_may_have_used_the_node_s_disk(recorded, configured, unseen):
    said = []
    runner = types.SimpleNamespace(
        _cache=types.SimpleNamespace(_ssh_script=_Ssh(stdout="/resolved\n")),
        host=RemoteHost(name="b", ssh_alias="box", remote_scratch_dir=configured, compute_launcher="srun"))
    remote_batch_resume.report_resumable_checkpoints(
        runner, types.SimpleNamespace(remote_output_dir="/o"), ["A01"], scratch=recorded, log=said.append)
    assert ("a Slurm job that used its node's own disk" in said[0]) is unseen


def test_a_scratch_value_the_launch_refuses_is_never_sent_by_the_probe():
    ssh = _Ssh(stdout="/resolved\n")
    runner = types.SimpleNamespace(_cache=types.SimpleNamespace(_ssh_script=ssh),
                                   host=RemoteHost(name="b", ssh_alias="box", remote_scratch_dir="$X;touch pwned"))
    remote_batch_resume.report_resumable_checkpoints(
        runner, types.SimpleNamespace(remote_output_dir="/o"), ["A01"], scratch="", log=lambda _m: None)
    assert len(ssh.scripts) == 1, "only the probe that resolves the output folder"


@pytest.mark.parametrize("selector", [("prefix", BAD + "/env"), ("name", "lab data$(id)")])
def test_the_env_guard_never_expands_the_env_it_names(selector):
    guard = remote_conda._conda_env_guard(selector)
    echoed = re.findall(r'echo "\[remote\] ERROR: [^\n]*?" >&2', guard)
    assert len(echoed) == 2
    for line in echoed:
        assert "$(id)" not in line.replace("\\$(id)", "").replace("$(hostname)", ""), \
            f"the env is echoed inside double quotes, where $(…) runs: {line}"


def test_an_ssh_alias_that_reads_as_an_option_is_refused():
    with pytest.raises(ValueError, match="must not start with '-'"):
        _parse_entry("box", {"ssh_alias": " -oProxyCommand=touch pwned"})
    assert _parse_entry("box", {"ssh_alias": "user@big-box"}).ssh_alias == "user@big-box"


@pytest.mark.parametrize("folder", ["lab data", "plate;touch pwned$(touch stray)"])
def test_the_listing_scripts_run_in_bash_and_find_the_files(monkeypatch, tmp_path, folder):
    """The built scripts run by a local bash, with ``~`` as a scratch home: the files are found and nothing is made."""
    home = tmp_path / "home"
    out = home / folder
    (out / "tracks").mkdir(parents=True)
    for name in ("A01_out.zip", "measurements_A01.csv.gz", "tracks/A01_record.json"):
        (out / name).write_text("x")
    before = sorted(tmp_path.rglob("*"))

    def local_bash(script: str) -> subprocess.CompletedProcess:
        return subprocess.run(["bash", "-s"], input=script.encode("utf-8"), cwd=home, capture_output=True,
                              env={"HOME": str(home), "PATH": os.environ["PATH"]}, timeout=60)

    monkeypatch.setattr(remote_listing, "run_bounded", lambda _argv, *, input, **_k: local_bash(input.decode("utf-8")))
    remote_dir = f"~/{folder}"

    assert remote_listing.list_completed_wells(
        lambda script, **_k: types.SimpleNamespace(returncode=0, stderr="", stdout=local_bash(script).stdout.decode()),
        remote_dir) == {"A01"}
    _alias, files, total = remote_listing.list_remote_glob(
        _HOST, f"box:{remote_csv.remote_csv_globs(remote_dir, 'A01')}")
    assert files == [f"{out}/measurements_A01.csv.gz"] and total == 1
    assert remote_fetch_tracks.wells_with_tracks_not_here(_HOST, remote_dir, tmp_path / "here") == ["A01"]
    assert sorted(tmp_path.rglob("*")) == before, "the folder's name was run by the shell"


def test_a_joined_command_quotes_each_word():
    assert _remote_join(["python", "~/a b/run.py", "$(x)"]) == """python "$HOME"'/a b/run.py' '$(x)'"""


def test_a_finished_wells_files_are_all_brought_over_by_a_script_run_in_bash(tmp_path):
    """The table, the seal, the nanowell files and the empty-well reference that was measured in this well."""
    src, mine = tmp_path / "it's $(x) old", tmp_path / "it's $(x) new"
    for name in ("A1_out.zip", "run_A1.csv", "complete/A1.json", "nanowells/A1.csv", "nanowells/A1_masks.npz",
                 "nanowells/B1.csv"):
        (src / name).parent.mkdir(parents=True, exist_ok=True)
        (src / name).write_text(name, encoding="utf-8")
    (src / "complete").rename(src / remote_batch_resume.COMPLETE_DIRNAME)
    reference = src / "nanowells" / remote_batch_resume._REFERENCE_DIR
    reference.mkdir()
    (reference / "reference.json").write_text('{"well": "A1"}', encoding="utf-8")

    def ssh_script(script, **_kwargs):
        return subprocess.run(["bash"], input=script, capture_output=True, text=True, cwd=tmp_path)

    found = remote_batch_resume.Leftovers(finished={"A1": str(src)})
    adopted = remote_batch_resume.adopt_finished(types.SimpleNamespace(_ssh_script=ssh_script), ["A1"], found,
                                                 own_output_dir=str(mine), nanowell=True, log=lambda _m: None)
    assert adopted == ["A1"]
    assert {str(p.relative_to(mine)) for p in mine.rglob("*") if p.is_file()} == {
        "A1_out.zip", "run_A1.csv", f"{remote_batch_resume.COMPLETE_DIRNAME}/A1.json", "nanowells/A1.csv",
        "nanowells/A1_masks.npz", f"nanowells/{remote_batch_resume._REFERENCE_DIR}/reference.json"}
