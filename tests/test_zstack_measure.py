"""The Z-stack GPU measurements: the script that runs on the host, the launch that puts it there, and the window in
Manage remote servers that drives both (``pipeline/zstack_measure.py``, ``services/zstack_measure.py``,
``analyze/zstack_measure_dialog.py``).

No test here reaches ``ssh``: the launch is read as the argv it would run, and run against a recorded stand-in.
"""

from __future__ import annotations

import base64
import gzip
import io
import json
import re
import shutil
import subprocess
import sys
import types

import numpy as np
import pytest

from pipeline import zstack_measure as script
from services import zstack_measure as zm
from services.remote_config import RemoteHost

HOST = RemoteHost(name="hpc", ssh_alias="me@hpc", compute_launcher="srun --gres=gpu:1 --cpus-per-task=8")


def _unpacked(argv: list[str]) -> str:
    """The shell script inside a launch argv's last word (``pack_for_login_shell``)."""
    blob = re.search(r"printf %s (\S+) \|", argv[-1]).group(1)
    return gzip.decompress(base64.b64decode(blob)).decode("utf-8")


# ── the script ───────────────────────────────────────────────────────────────────────────────────────────────────

def test_the_measurements_named_run_in_the_documented_order_and_an_unknown_one_is_refused():
    assert script.parse_which("m10, M2") == ["m2", "m10"]
    with pytest.raises(ValueError, match="unknown measurement.*m3"):
        script.parse_which("m2,m3")


def test_f1_counts_a_truth_object_as_matched_only_above_half_overlap():
    truth = np.zeros((1, 8, 20), int)
    truth[0, :, 0:8] = 1                    # 64 pixels
    truth[0, :, 10:18] = 2
    found = np.zeros_like(truth)
    found[0, :, 0:8] = 5                    # object 1 exactly
    found[0, :, 14:20] = 9                  # object 2 by half: 32 of a union of 80, IoU 0.4
    assert script.match_f1(found, truth) == {"objects": 2, "truth_objects": 2, "matched": 1, "f1": 0.5}
    with pytest.raises(ValueError, match="shapes differ"):
        script.match_f1(found[:, :4], truth)


def test_rendered_volumes_carry_the_cells_they_were_drawn_from():
    images, labels = script.render_cells(3, 5, 96, 6)
    assert images.shape == labels.shape == (3, 5, 96, 96)
    assert sorted(np.unique(labels)) == [0, 1, 2, 3, 4, 5, 6]
    assert images[labels > 0].mean() > images[labels == 0].mean() + 100


def test_a_rendered_cell_s_visible_edge_is_where_its_label_ends():
    """The scorer's truth must be the boundary a segmenter can see: the voxels brighter than half a cell's peak above the
    field (100 + 300) are the labelled voxels, near enough that a mask outlining them overlaps its label well above 0.5.
    A cell drawn as a Gaussian whose label runs out to an eighth of its peak gives an overlap near 0.2 here."""
    images, labels = script.render_cells(1, 11, 256, 20, seed=3)
    bright, inside = images > 400.0, labels > 0
    overlap = np.count_nonzero(bright & inside) / np.count_nonzero(bright | inside)
    assert overlap > 0.8, f"the visible cells and their labels overlap at {overlap:.2f}"


def test_a_case_that_raises_is_recorded_with_its_exception_and_the_next_case_still_runs(monkeypatch, capsys):
    monkeypatch.setattr(script, "RECORDS", [])

    def refuses():
        raise ValueError("expected 3 dimensions, got 4")

    bad = script.measured("m6", "volumes", refuses, model="ctc")
    good = script.measured("m6", "projection", lambda: {"nodes": 7})
    assert (bad["ok"], bad["error"], bad["model"]) == (False, "ValueError: expected 3 dimensions, got 4", "ctc")
    assert (good["ok"], good["nodes"]) == (True, 7)
    printed = [json.loads(line[len(script.PREFIX):]) for line in capsys.readouterr().out.splitlines()]
    assert [(p["kind"], p["case"], p["ok"]) for p in printed] == [("case", "volumes", False), ("case", "projection", True)]


class _Cellpose:
    """A stand-in ``cellpose.models.CellposeModel`` that records how it was called."""

    calls: list[dict] = []

    def __init__(self, gpu=False):
        self.gpu = gpu

    def eval(self, x, **kwargs):
        type(self).calls.append({"ndim": np.asarray(x).ndim if not isinstance(x, list) else "list", **kwargs})
        if kwargs.get("do_3D") is None and kwargs.get("stitch_threshold") is None and np.asarray(x).ndim == 3:
            raise ValueError("a stack needs do_3D or stitch_threshold")
        return np.ones(np.asarray(x).shape, int), None, None


def test_m2_gives_cellpose_the_stack_three_ways_and_writes_every_record(monkeypatch, tmp_path, capsys):
    """The outbound call is the measurement: 3-D with the Z axis and the anisotropy, stitched, and bare."""
    models = types.ModuleType("cellpose.models")
    models.CellposeModel = _Cellpose
    package = types.ModuleType("cellpose")
    package.models = models
    monkeypatch.setitem(sys.modules, "cellpose", package)
    monkeypatch.setitem(sys.modules, "cellpose.models", models)
    monkeypatch.setattr(script, "RECORDS", [])
    monkeypatch.setattr(script, "_MODEL", [])
    monkeypatch.setattr(_Cellpose, "calls", [])

    assert script.main(["--which", "m2", "--quick", "--synthetic", "--out", str(tmp_path)]) == 0

    assert _Cellpose.calls == [
        {"ndim": 3, "z_axis": 0, "do_3D": True, "anisotropy": 3.0},
        {"ndim": 3, "z_axis": 0, "stitch_threshold": 0.5},
        {"ndim": 3},
    ]
    saved = json.loads((tmp_path / "results.json").read_text())
    assert [(r["case"], r["ok"]) for r in saved["records"]] == [
        ("load the model", True), ("3-D (do_3D)", True), ("each plane, stitched (stitch_threshold=0.5)", True),
        ("the stack with no 3-D flag", False)]
    assert saved["records"][-1]["error"] == "ValueError: a stack needs do_3D or stitch_threshold"
    assert all(r["data"] == "rendered" for r in saved["records"][1:])
    last = json.loads(capsys.readouterr().out.splitlines()[-1][len(script.PREFIX):])
    assert (last["kind"], last["cases"], last["failed"]) == ("done", 4, 1)


def test_the_script_imports_nothing_from_this_repository_but_the_files_sent_with_it():
    """It is sent to the host with its companions only, so any other first-party import would fail there."""
    from tests._repo_scan import PACKAGE_ROOTS, parse_source, REPO_ROOT
    import ast

    first_party = {str(root).split("/")[0] for root in PACKAGE_ROOTS} | {"process_microscopy", "version"}
    tree = parse_source(REPO_ROOT / zm.SCRIPT_FILE)
    roots, imported = set(), set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0:
            roots.add((node.module or "").split(".")[0])
            if node.module in first_party:
                imported.update(f"{node.module}/{alias.name}.py" for alias in node.names)
    assert roots & first_party == {"util"}
    assert imported <= set(zm.SCRIPT_COMPANIONS)
    assert "cellpose" in roots and "trackastra" in roots        # the scan does see the imports inside functions


@pytest.mark.skipif(shutil.which("sh") is None, reason="needs sh")
def test_the_copy_leaves_a_folder_the_script_can_fetch_from(tmp_path):
    """The copy is run as the host would run it, then the script is imported from that folder alone."""
    folder = tmp_path / "host folder"
    folder.mkdir()
    subprocess.run(["sh"], input=zm.copy_payload(str(folder)), text=True, check=True, timeout=60)
    assert sorted(p.name for p in folder.iterdir()) == ["public_archives.py", "public_data.py", "zstack_measure.py"]
    from tests._repo_scan import REPO_ROOT
    for rel in (*zm.SCRIPT_COMPANIONS, zm.SCRIPT_FILE):
        assert (folder / rel.split("/")[1]).read_bytes() == (REPO_ROOT / rel).read_bytes()
    # A util package of another version importable on the host (an All-Well checkout on PYTHONPATH) must not win.
    shadow = tmp_path / "shadow" / "util"
    shadow.mkdir(parents=True)
    (shadow / "__init__.py").write_text("")
    for module in ("public_data", "public_archives"):
        (shadow / f"{module}.py").write_text(f"raise RuntimeError('the host copy of {module} was imported')\n")
    probe = (
        "import sys, urllib.request; sys.path[:0] = [sys.argv[1], sys.argv[2]]\n"
        "def refuse(*a, **k):\n"
        "    raise OSError('refused by the probe')\n"
        "urllib.request.urlopen = refuse\n"
        "import zstack_measure\n"
        "try:\n"
        "    zstack_measure.load_cho(sys.argv[1] + '/data', 1)\n"
        "except Exception as exc:\n"
        "    print(type(exc).__module__, type(exc).__name__, exc)\n"
    )
    done = subprocess.run([sys.executable, "-E", "-c", probe, str(folder), str(shadow.parent)], cwd=folder, capture_output=True,
                          text=True, check=True, timeout=120)
    assert "public_data PublicDataUnavailable" in done.stdout and "refused by the probe" in done.stdout, done.stdout


def test_load_cho_fetches_through_the_shared_records(tmp_path, monkeypatch):
    """The archive it opens is the one the shared fetcher returns, asked for by name into the host's data folder."""
    import zipfile

    import tifffile

    from util import public_data

    archive = tmp_path / "a.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        for t in range(2):
            buffer = io.BytesIO()
            tifffile.imwrite(buffer, np.full((3, 8, 8), t, np.uint16), photometric="minisblack")
            zf.writestr(f"x/01/t{t:03d}.tif", buffer.getvalue())
    asked = []
    monkeypatch.setattr(public_data, "check", lambda name, **kw: (archive, "not cached"))
    monkeypatch.setattr(public_data, "fetch", lambda name, **kw: asked.append((name, kw["dest_dir"])) or archive)
    images, labels = script.load_cho(str(tmp_path / "data"), 2)
    assert asked == [("cho", str(tmp_path / "data"))]
    assert images.shape == (2, 3, 8, 8) and images[1].max() == 1 and labels is None


# ── the launch ───────────────────────────────────────────────────────────────────────────────────────────────────

def test_the_script_is_sent_to_a_folder_of_its_own_and_launched_as_a_cellpose_run():
    run = zm.MeasureRun(HOST, ["m6", "m2"], quick=True)
    assert run.which == ["m2", "m6"]
    assert _unpacked(run.copy_argv) == 'mkdir -p "$HOME"/.allwell-staging/zstack_measure && sh'
    assert 'cat > "$HOME"/.allwell-staging/zstack_measure/public_data.py <<' in run.copy_input
    assert 'cat > "$HOME"/.allwell-staging/zstack_measure/zstack_measure.py <<' in run.copy_input
    assert "-tt" not in run.copy_argv and "-tt" in run.argv          # the copy reads stdin; the launch owns a terminal
    launch = _unpacked(run.argv)
    assert "srun --gres=gpu:1 --cpus-per-task=8" in launch           # through the scheduler, as a run goes
    assert "allwell-cellpose" in launch                               # in the environment a Cellpose run uses
    assert ('python "$HOME"/.allwell-staging/zstack_measure/zstack_measure.py --which m2,m6 '
            '--out "$HOME"/.allwell-staging/zstack_measure '
            '--data "$HOME"/.allwell-staging/zstack_measure/data --quick') in launch.replace("\\''", "").replace("'", "")


def test_no_measurement_ticked_is_refused_before_anything_is_sent():
    with pytest.raises(ValueError, match="Tick at least one measurement"):
        zm.MeasureRun(HOST, [])


class _Popen:
    def __init__(self, argv, lines):
        self.argv, self.stdout, self.returncode = argv, iter(lines), 0

    def wait(self):
        return self.returncode


def _line(kind: str, **fields) -> str:
    return "[remote] noise " + script.PREFIX + json.dumps({"kind": kind, **fields}) + "\n"


SCRIPTED = [
    "[remote] scheduler: allocation granted — job 77 on gpu-3\n",
    _line("host", node="gpu-3", cuda=True, gpu="A10G", gpu_total_mb=22731, cellpose="4.1.1", trackastra="0.5.3",
          torch="2.4.0"),
    _line("note", text="m2: Cellpose on a stack in 3-D"),
    _line("case", measurement="m2", case="3-D (do_3D)", data="Fluo-N3DH-CHO", ok=True, seconds=41.5,
          gpu_peak_mb=6120, rss_peak_mb=3300.4, f1=0.81, matched=17, truth_objects=20, objects=22,
          mask_shape=[5, 443, 512]),
    _line("case", measurement="m6", case="ctc on the volumes (T, Z, Y, X)", data="Fluo-N3DH-CHO", ok=False,
          seconds=0.3, gpu_peak_mb=0, rss_peak_mb=3300.4, error="ValueError: expected 3 dimensions"),
    _line("done", out="/home/me/.allwell-staging/zstack_measure/results.json", cases=2, failed=1),
]
SENTENCES = [
    "Ran on gpu-3: A10G (22,731 MB); Cellpose 4.1.1, Trackastra 0.5.3, Torch 2.4.0.",
    "✓ M2 · 3-D (do_3D) [Fluo-N3DH-CHO]: 41.5 s, GPU 6,120 MB, host up to 3,300 MB; F1 0.81 against the reference "
    "(17 of 20 matched); labels (5, 443, 512)",
    "✗ M6 · ctc on the volumes (T, Z, Y, X) [Fluo-N3DH-CHO]: ValueError: expected 3 dimensions",
    "Finished: 2 case(s), 1 of them refused or failed. The full record is "
    "/home/me/.allwell-staging/zstack_measure/results.json on the host.",
]


def test_a_run_sends_the_script_first_then_launches_and_reads_the_records_back(monkeypatch):
    events = []

    def fake_run(argv, *, input, **_kw):
        events.append(("copy", argv, input))
        return types.SimpleNamespace(returncode=0, stdout="", stderr="")

    def fake_popen(argv, **_kw):
        events.append(("launch", argv))
        return _Popen(argv, SCRIPTED)

    monkeypatch.setattr(zm.subprocess, "run", fake_run)
    monkeypatch.setattr(zm.subprocess, "Popen", fake_popen)
    run = zm.MeasureRun(HOST, ["m2", "m6"])
    seen: list[str] = []
    result = run.run(seen.append)

    assert [e[0] for e in events] == ["copy", "launch"]
    assert events[0][1] == run.copy_argv and events[0][2] == run.copy_input
    assert zm.script_source() in events[0][2]
    assert events[1][1] == run.argv
    assert seen[1:] == SCRIPTED
    assert zm.summarize(result) == (True, SENTENCES)
    report = json.loads(zm.report_json(result, "hpc", run.which))
    assert (report["remote"], report["which"], report["completed"], len(report["records"])) == (
        "hpc", ["m2", "m6"], True, 2)


def test_a_script_that_cannot_be_sent_is_said_and_nothing_is_launched(monkeypatch):
    monkeypatch.setattr(zm.subprocess, "run", lambda *_a, **_kw: types.SimpleNamespace(
        returncode=255, stdout="", stderr="ssh: connect to host hpc port 22: Connection refused"))
    monkeypatch.setattr(zm.subprocess, "Popen", lambda *_a, **_kw: pytest.fail("launched without the script"))
    result = zm.MeasureRun(HOST, ["m2"]).run(lambda _line: None)
    assert zm.summarize(result) == (False, [
        "✗ The measurement script could not be written to the host (exit 255): "
        "ssh: connect to host hpc port 22: Connection refused"])


def test_a_run_cut_short_keeps_the_cases_it_reported_and_says_it_did_not_finish():
    result = zm.parse_lines([*SCRIPTED[:4], "srun: error: node failure\n"], 143)
    finished, sentences = zm.summarize(result)
    assert not finished
    assert sentences[:2] == SENTENCES[:2]
    assert sentences[2] == ("✗ The measurements did not finish (exit code 143); 1 case(s) reported before that. "
                            "The last lines printed:")
    assert sentences[-1] == "srun: error: node failure"


def test_times_from_a_host_with_no_gpu_are_marked_as_cpu_times():
    result = zm.parse_lines([_line("host", node="login1", cuda=False, cellpose="4.1.1", trackastra="not installed",
                                   torch="2.4.0"), _line("done", cases=0, failed=0, out="r.json")], 0)
    assert zm.summarize(result)[1][:2] == [
        "Ran on login1: no GPU usable by Torch; Cellpose 4.1.1, Trackastra not installed, Torch 2.4.0.",
        "⚠ No GPU was usable, so every time below is a CPU time and says nothing about a GPU run."]


# ── the window, through Manage remote servers ────────────────────────────────────────────────────────────────────

pytest.importorskip("PySide6")
from tests.test_remote_dialog import isolated_config  # noqa: E402,F401


class _Run:
    """What the window launches, recorded: the stand-in for ``MeasureRun``."""

    made: list["_Run"] = []

    on_granted_node = False

    def __init__(self, host, which, *, quick=False, granted_node=False):
        self.host, self.which, self.quick, self.cancelled = host, list(which), quick, False
        self.granted_node = granted_node
        type(self).made.append(self)

    def run(self, on_line):
        for line in SCRIPTED:
            on_line(line)
        return zm.parse_lines(SCRIPTED, 0)

    def cancel(self):
        self.cancelled = True


def _open_from_manage(qtbot, monkeypatch):
    import analyze.remote_dialog as ard
    import analyze.zstack_measure_dialog as zd
    from services.remote_config import write_remote

    monkeypatch.setattr(_Run, "made", [])
    monkeypatch.setattr(zd, "MeasureRun", _Run)
    # No scheduler command: selecting a server that has one makes the granted-node panel ask the host for its node.
    write_remote(RemoteHost(name="hpc", ssh_alias="me@hpc"))
    manage = ard.ManageRemotesDialog()
    qtbot.addWidget(manage)
    assert not manage._zstack_btn.isEnabled()                # no server selected yet
    manage._list.setCurrentRow(0)
    manage._zstack_btn.click()
    return manage, manage._zstack_dialog


def _box(dlg, spec_id: str):
    from PySide6.QtWidgets import QAbstractButton

    (box,) = [b for b in dlg.findChildren(QAbstractButton) if b.property("specId") == spec_id]
    return box


def test_the_button_in_manage_remotes_runs_the_ticked_measurements_on_the_selected_server(
        qtbot, isolated_config, monkeypatch):  # noqa: F811
    from PySide6.QtWidgets import QApplication

    _manage, dlg = _open_from_manage(qtbot, monkeypatch)
    assert dlg.windowTitle() == "Z-stack measurements — hpc"
    assert dlg._run_btn.isEnabled() and dlg._run_btn.text() == "Run"
    _box(dlg, "zmeasure_m8").click()
    _box(dlg, "zmeasure_m10").click()
    _box(dlg, "zmeasure_quick").click()
    dlg._run_btn.click()
    qtbot.waitUntil(lambda: dlg._state.has_result, timeout=5000)

    (made,) = _Run.made
    assert (made.host.ssh_alias, made.which, made.quick) == ("me@hpc", ["m2", "m6"], True)
    assert dlg._status_lbl.text() == "Measurements finished"
    assert dlg._summary_lbl.text() == "\n".join(SENTENCES)
    assert dlg._log.toPlainText().splitlines()[0] == SCRIPTED[0].rstrip("\n")
    assert not dlg._state.running and dlg._run_btn.text() == "Run"
    dlg._on_copy()
    copied = json.loads(QApplication.clipboard().text())
    assert (copied["remote"], copied["which"], copied["records"][0]["f1"]) == ("hpc", ["m2", "m6"], 0.81)


def test_run_is_refused_with_its_reason_when_nothing_is_ticked(qtbot, isolated_config, monkeypatch):  # noqa: F811
    _manage, dlg = _open_from_manage(qtbot, monkeypatch)
    for name in zm.MEASUREMENTS:
        _box(dlg, f"zmeasure_{name}").click()
    assert not dlg._run_btn.isEnabled()
    assert "Tick at least one measurement." in dlg._run_btn.toolTip()
    assert _Run.made == []


def test_closing_the_window_while_a_run_is_going_cancels_it(qtbot, isolated_config, monkeypatch):  # noqa: F811
    import threading

    _manage, dlg = _open_from_manage(qtbot, monkeypatch)
    release = threading.Event()

    def waits(self, on_line):
        release.wait(5)
        return zm.parse_lines([], None)

    monkeypatch.setattr(_Run, "run", waits)
    dlg._run_btn.click()
    assert dlg._state.running and not dlg._run_btn.isEnabled()
    assert "The measurements are running." in dlg._run_btn.toolTip()
    dlg.reject()
    (made,) = _Run.made
    assert made.cancelled
    release.set()
    qtbot.waitUntil(lambda: dlg._state.has_result, timeout=5000)


def test_a_long_summary_scrolls_inside_the_window_instead_of_growing_it(qtbot, isolated_config, monkeypatch):  # noqa: F811
    """The user saw the results window run past the screen with no scroll: the summary was a word-wrapped QLabel,
    and every sentence added to the window's minimum height. It is a scrolling ResultText now."""
    _manage, dlg = _open_from_manage(qtbot, monkeypatch)
    dlg.resize(760, 620)
    dlg.show()
    qtbot.waitExposed(dlg)
    before = dlg.minimumSizeHint().height()
    dlg._summary_lbl.setText("\n".join(f"Measurement sentence number {i}, long enough to wrap at this width "
                                       "when the window is at its default size." for i in range(80)))
    qtbot.wait(50)
    assert dlg.minimumSizeHint().height() - before < 200, (before, dlg.minimumSizeHint().height())
    assert dlg._summary_lbl.verticalScrollBar().maximum() > 0
    assert dlg.height() <= 620


def test_the_z_separation_case_can_only_be_paired_by_depth():
    """M6's equal counts on a projection and a volume did not show whether ``ctc`` reads Z; this case does. In every
    frame the two discs cover the same pixels in XY, so only their planes tell them apart, and their labels swap each
    frame, so pairing by label gives the opposite links to the expected ones."""
    from pipeline.zstack_measure import z_separation_case

    images, labels, expected = z_separation_case()
    assert labels.shape == images.shape == (3, 12, 64, 64)
    for t in range(3):
        assert np.array_equal(labels[t].max(axis=0) > 0, (labels[t] == 1).any(axis=0))      # one XY footprint …
        assert np.array_equal((labels[t] == 1).any(axis=0), (labels[t] == 2).any(axis=0))    # … shared by both cells
    low = [int(labels[t, 2].max()) for t in range(3)]                                         # the cell on planes 1-4
    assert [(t, low[t], t + 1, low[t + 1]) for t in range(2)] == [e for e in expected if e[1] == low[e[0]]]
    assert all(a != c for _t, a, _u, c in expected[:2])                                        # by label would pair 1-1


def test_the_summary_says_whether_the_links_follow_z():
    from services.zstack_measure import _detail

    assert _detail({"z_used": True}) == "the links follow Z: two cells apart only in Z stayed two tracks"
    assert _detail({"z_used": False, "links": [[0, 1, 1, 1]]}).startswith("the links do not follow Z")


def test_m8_loads_the_model_alone_and_measures_five_planes_again_after_eleven(monkeypatch, tmp_path):
    """The first volume case pays start-up costs no later case does; m8 repeats it last on the same crops, so the GPU
    peak of 5 planes is read from a case that did not pay them, and the model load is its own row."""
    models = types.ModuleType("cellpose.models")
    models.CellposeModel = _Cellpose
    package = types.ModuleType("cellpose")
    package.models = models
    monkeypatch.setitem(sys.modules, "cellpose", package)
    monkeypatch.setitem(sys.modules, "cellpose.models", models)
    monkeypatch.setattr(script, "RECORDS", [])
    monkeypatch.setattr(script, "_MODEL", [])
    monkeypatch.setattr(_Cellpose, "calls", [])

    assert script.main(["--which", "m8", "--quick", "--synthetic", "--out", str(tmp_path)]) == 0

    saved = json.loads((tmp_path / "results.json").read_text())
    assert [(r["case"], r.get("planes")) for r in saved["records"]] == [
        ("load the model", None),
        ("5 planes, each crop a volume (do_3D)", 5),
        ("5 planes, one plane of each crop (today's 2-D path)", 5),
        ("11 planes, each crop a volume (do_3D)", 11),
        ("11 planes, one plane of each crop (today's 2-D path)", 11),
        ("5 planes, each crop a volume (do_3D), again", 5),
    ]
    volume_calls = [c for c in _Cellpose.calls if c.get("do_3D")]
    assert len(volume_calls) == 3 * 4  # three volume cases of the four --quick crops each
