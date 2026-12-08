"""The fresh interpreter ``tests/test_track_feature_removable.py`` runs over a copy of the tree with the Tracking
feature's files deleted (tracker row J14).

Run as ``python tests/_track_removal_child.py <scratch dir> <owned path>...`` from inside the copy. It checks that every
owned path is really gone, then does in one process everything a person does to a build without the feature: starts
the app, opens a tracked dataset and drives every page (``tests/_track_removal_scenario.py``), opens the Analyze form
and builds a run's argument list, and runs the Datasets tools and the remote file lists that stay in every build over
the same dataset. Its last line is ``FACTS <json>``; the parent decides what they must be.

Nothing here is imported by the app or by a test of the app: it is a program, in ``tests/`` so that it is copied with
the fixtures it builds from.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def _owned_prefixes(paths: list[str]) -> tuple[str, ...]:
    """The module names a list of repository paths holds, as prefixes: ``review/features/tracking`` and
    ``review/data/track_store.py`` become ``review.features.tracking`` and ``review.data.track_store``."""
    return tuple(p[:-3].replace("/", ".") if p.endswith(".py") else p.replace("/", ".") for p in paths)


def _isolate(scratch: Path) -> None:
    """The settings, state and scratch folders the app writes, under *scratch*, as ``tests/conftest.py`` does for a test."""
    for name in ("ALLWELL_STATE_DIR", "ALLWELL_SCRATCH_DIR", "ALLWELL_SCAN_CACHE", "HOME", "XDG_CONFIG_HOME"):
        folder = scratch / name.lower()
        folder.mkdir(parents=True, exist_ok=True)
        os.environ[name] = str(folder)
    os.environ["ALLWELL_DESKTOP"] = "1"
    os.environ["ALLWELL_MEMORY_FLOOR_MB"] = "0"
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    os.environ["MPLBACKEND"] = "Agg"


def _form_facts() -> dict:
    """The Analyze form, built and asked for a remote run's spec and argument list."""
    import analyze.run_footer
    from analyze.tab import AnalyzeTab
    from analyze.tracking_hook import NoTrackingSection
    from services.pipeline_service import build_pipeline_args

    analyze.run_footer.load_remotes = lambda: {}
    tab = AnalyzeTab(parent=None)
    tab._form_state.remote_name = "cluster"
    spec = tab._collect_run_spec()
    argv = build_pipeline_args(Path("pm.py"), Path("in"), Path("out"), spec.opts)
    tab._apply_pipeline_info({"execution_options": {"track": "greedy", "segmentation_method": "cellpose"}})
    return {
        "form_has_the_stand_in": isinstance(tab, NoTrackingSection),
        "track_options": sorted(k for k in spec.opts if k.startswith("track")),
        "track_flags": [a for a in argv if a.startswith("--track")],
    }


def _kept_facts(ds, scratch: Path) -> dict:
    """What stays in every build, run on the dataset: the Datasets tools carry and check the track files, the remote
    fetch and delete lists name them, and the pipeline's own file list agrees with both."""
    from datasets.core import track_files
    from datasets.validate.validate_compute import build_report
    from pipeline import tracking_launch
    from services import remote_fetch_tracks

    dest = scratch / "carried" / "out"
    dest.mkdir(parents=True)
    carried = track_files.carry_track_files(ds.out_dir, dest, {"A01": "A01"})
    same = all((dest / "tracks" / name).read_bytes() == (ds.out_dir / "tracks" / name).read_bytes()
               for name in sorted(p.name for p in (dest / "tracks").glob("A01_*")))
    report = build_report(ds.root)
    names = remote_fetch_tracks.track_file_names("A01")
    return {
        "carried_wells": carried,
        "carried_bytes_equal": same,
        "carried_files": sorted(p.name for p in (dest / "tracks").glob("*")),
        "validate_tracks_findings": sorted((f.code, f.message) for f in report.findings
                                           if f.code.startswith("tracks_")),
        "remote_names_are_the_pipelines": names == tracking_launch.track_file_names("A01"),
    }


def main() -> int:
    scratch, owned = Path(sys.argv[1]), sys.argv[2:]
    _isolate(scratch)
    still_there = [p for p in owned if (ROOT / p).exists()]
    if still_there:
        raise SystemExit(f"not deleted: {still_there}")

    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication

    qt = QApplication([])
    from core import app_settings

    store = scratch / "AllWellApp.ini"
    app_settings.app_settings = lambda: QSettings(str(store), QSettings.IniFormat)

    from tests import _track_removal_scenario as scenario

    ds = scenario.build_dataset(scratch / "dataset")
    from review.runtime_app import ReviewApp

    app = ReviewApp()
    facts = scenario.observe(app, ds, _owned_prefixes(owned))
    facts.update(_form_facts())
    facts.update(_kept_facts(ds, scratch))
    app.close()
    print("FACTS " + json.dumps(facts), flush=True)
    del qt
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
