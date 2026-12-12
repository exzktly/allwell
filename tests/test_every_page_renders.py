"""Every page of the full app, with data, at a desktop, a phone's two shapes, the iPhone Duo's three and a tablet's.

The slow lane's other phone tests run on Qt's default offscreen screen, an 800×800 square. This one
puts the app on a real screen — a 1640×980 desktop, a phone held upright (432×936), a phone held
sideways (936×432), the iPhone Duo unfolded upright (939×1335) and sideways (1335×939), where the page's
Controls are docked beside it, and folded (699×1017), and a 16:9 tablet held sideways in phone layout (1280×720) — loads a dataset that carries data for the pages it covers, visits every page
(``tests/_page_tour.py``) and measures each for the defects a person finds by looking
(``tests/_layout_checks.py``). Five datasets, seven screens: thirty-five app constructions, each in a
process of its own (a full app's widgets are never reclaimed in-process, and nine in one process
slowed from seconds per page to minutes per page), a few at a time: about 7,500 s of work in all (141 tests),
which is forty-two minutes three at a time and about sixty-two with two workers, so it is a slow-lane file run on its own::

    scripts/test.sh tests/test_every_page_renders.py -m ""

On the phone held upright the tour also opens each page's Controls sheet on every one of its tabs and presses every
row on a tab's first page that opens a page of its own (``"<page> ▸ <tab>"``, ``"<page> ▸ <tab> ▸ <row>"``;
``tests/_page_tour._sheet_pages`` says why upright only).

Set ``ALLWELL_PAGE_SHOTS`` to a directory and each page is also saved there as a PNG
(``<dataset>_<screen>_<page>.png``), which is how the contact sheets a person reviews are made; a stop with a sheet
open also saves the inspector page on show at its full length (``…__FULL.png``), since the sheet shows a few rows of it.

Three things are asserted for each (dataset, screen):

1. the tour reached every page the screen offers, and on the phone held upright opened a tab or a page of every
   Controls sheet that has one;
2. no page shows a layout defect, except the cases in :data:`KNOWN`, each with a reason;
3. the pages that should show data do — a page left on its empty state (:data:`EMPTY`) proves
   nothing about how its content fits.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from tests._layout_checks import Finding
from tests._page_tour import OVER, PLANE_STOP, SHEET_PAGES_SCREEN, SHEET_SUFFIX, SHEETS_WITH_NOTHING_BEHIND
from tests._page_datasets import DATASETS
from tests._repo_scan import REPO_ROOT
from tests._screens import SCREENS, is_phone


_ZBAR_PAGES = ("smFISH", "Image Browser/Segmentation", "Image Browser/Playground")
_ZBAR_SHOW_UNLABELLED = (
    "the Z bar's Show choice is a spec-rendered combo (``review.core.z_bar_view.SHOW``, label 'Show') that the bar draws bare, "
    "its current entry its own caption (the tracker's §6.5 draws ``[Show ▾]``); the check asks for the label 'Show' to be "
    "shown beside it, and none is, at the desk, on all three pages that host the bar (measured: 'no label 'Show' is shown "
    "with it')")
_SMFISH_STATUS_LINE = (
    "smFISH's status line under the image ('Loaded A01, field F001, 0 h. As measured · max of 11 planes', and 'Plane 2 of 11 · "
    "measured on max projection' after a step) is a one-line label, wider than the phone's page (measured 422 and 502 px in "
    "408 on the upright phone), so its text is clipped and the page's content asks for more room than the screen has "
    "(446 to 527 px of the 432 upright; 506 px of height against the 432 of the sideways phone); it does not wrap")
_SEGMENTATION_BAR_HEIGHT = (
    "on a sideways phone (432 px high) Segmentation's page, with the Z bar's two rows (chevrons, then the slider on a row of its "
    "own) under the image, needs 479 px of height and the StepScrubber is 109 of its 114 px (measured 'under least')")
_CELL_BROWSER_Z_NOTE = (
    "the Cell Browser's note 'Showing 2 / 2 cells' over 'Tiles show the measured image (…)' (the Z note "
    "``review.domain.z_view`` words) is a wrapping label that is 26 px high where its text needs 78 on the Duo's unfolded screens "
    "(measured 'wrapped text needs 78px, has 26px')")

#: ``(dataset, screen, page, check)`` -> why that finding is allowed. A reason says what is true of the
#: page, not that someone will get to it; an entry whose finding is gone fails
#: ``test_the_known_findings_are_all_still_found``, so this only shrinks.
KNOWN: dict[tuple[str, str, str, str], str] = {
    # The ``stacks`` dataset (R14) is the first to put a Z bar, a Z chip and the Z notes on the pages that host them, and the
    # tour's first measurement of them found what follows. Each is a defect of the surface, not of the tour: they are held
    # here, with what was measured, until the surface is fixed, and an entry whose finding is gone fails the test below.
    **{("stacks", "desk", page, "spec label"): _ZBAR_SHOW_UNLABELLED
       for page in (*_ZBAR_PAGES, *(page + PLANE_STOP for page in _ZBAR_PAGES))},
    **{("stacks", "phone-upright", page, check): _SMFISH_STATUS_LINE
       for page in ("smFISH", "smFISH" + SHEET_SUFFIX, "smFISH ▸ Appearance", "smFISH" + PLANE_STOP,
                    "smFISH" + PLANE_STOP + SHEET_SUFFIX)
       for check in ("text", "under least")},
    **{("stacks", "phone-duo-upright", page, check): _SMFISH_STATUS_LINE
       for page, checks in (("smFISH", ("text", "under least")), ("smFISH" + SHEET_SUFFIX, ("text", "under least")),
                            ("smFISH" + PLANE_STOP + SHEET_SUFFIX, ("text", "under least")))
       for check in checks},
    **{("stacks", "phone-duo-folded", page, check): _SMFISH_STATUS_LINE
       for page in ("smFISH" + PLANE_STOP, "smFISH" + PLANE_STOP + SHEET_SUFFIX)
       for check in ("text", "under least")},
    **{("stacks", "phone-sideways", page, "under least"): _SMFISH_STATUS_LINE
       for page in ("smFISH", "smFISH" + SHEET_SUFFIX, "smFISH" + PLANE_STOP, "smFISH" + PLANE_STOP + SHEET_SUFFIX)},
    **{("stacks", "phone-sideways", page, "under least"): _SEGMENTATION_BAR_HEIGHT
       for page in ("Image Browser/Segmentation", "Image Browser/Segmentation" + SHEET_SUFFIX,
                    "Image Browser/Segmentation" + PLANE_STOP, "Image Browser/Segmentation" + PLANE_STOP + SHEET_SUFFIX)},
    **{("stacks", screen, page, "text"): _CELL_BROWSER_Z_NOTE
       for screen in ("phone-duo-upright", "phone-duo-sideways")
       for page in ("Image Browser/Cell Browser", "Image Browser/Cell Browser" + SHEET_SUFFIX)},
}

_T = "Tracking/"

# Nothing is recorded as known for the Tracking page: an every-page run with a tracked dataset (row J12) found a status
# line without the page's inset, a Table whose headers and Search placeholder were wider than their widgets, a Lineage
# colour-bar title past the figure's edge, Divisions, Motility and Traces figures laid out for a width a phone does not
# have, and on the unfolded Duo a Controls sheet that scrolled sideways, thumbnails under the touch floor and a Time axis
# choice clipped. Each was fixed in the Tracking page, with a test in ``tests/test_tracking_fits_a_phone.py`` that fails
# without the fix. The Traces band, two rows at the 916 px the desk's window gives it, is one row now: its Time axis choice
# reads *Real time* and *Since birth*, the full wording in its tooltip (the user's decision: a narrower control, nothing
# collapsed). What the run still finds is the Image Browser's empty states in ``EMPTY``, which belong to other pages.

#: ``(page, check)`` -> why the page does not follow the check yet, for the design language's measured checks
#: (``tests._layout_checks.DESIGN_CHECKS``). Held across every dataset and screen, because a page that breaks a rule
#: of the language breaks it wherever it is drawn. Only shrinks: ``test_the_design_pending_findings_still_fire``
#: fails on an entry no case finds any more.
DESIGN_PENDING: dict[tuple[str, str], str] = {}

def _design_key(page: str, check: str) -> tuple[str, str]:
    return page.removesuffix(SHEET_SUFFIX), check


_NO_NANOWELLS = "the dataset has no nanowell record, so the Nanowells pages show their empty state"
_NANOWELL_PAGES = ("Distribution", "Array", "Trajectories", "Position", "Extremes", "Identity", "Statistics")
_NO_SMFISH = "the dataset carries no smFISH spot counts ('No smFISH data was generated during the processing pipeline.')"
_NO_IMAGES = "the dataset folder holds no images, so there is nothing for the Image Browser to generate from"
_NO_TRACKED_IMAGES = ("the tracked dataset writes only the frames the Tracking viewer reads, and the Image Browser finds nothing "
                      "there to generate its table or cells from, so it shows its empty state (measured, not traced)")
_NO_TRACKS = "the dataset has no tracks, so the page shows its empty state"
_TRACKING_PAGES = tuple(f"Tracking/{view}" for view in ("Traces", "Lineage", "Divisions", "Motility", "Table"))

#: ``(dataset, screen family)`` -> the pages that are still on an empty state with that dataset, and why
#: they cannot be filled. ``screen family`` is ``"desk"`` or ``"phone"``.
EMPTY: dict[tuple[str, str], dict[str, str]] = {
    (kind, family): pages
    for family in ("desk", "phone")
    for kind, pages in (
        ("mini", {**{f"Nanowells/{name}": _NO_NANOWELLS for name in _NANOWELL_PAGES},
                  "Image Browser/Image Table": _NO_IMAGES, "Image Browser/Cell Browser": _NO_IMAGES,
                  **{page: _NO_TRACKS for page in _TRACKING_PAGES}}),
        ("nanowell", {"smFISH": _NO_SMFISH,
                      "Image Browser/Image Table": _NO_IMAGES, "Image Browser/Cell Browser": _NO_IMAGES,
                      **{page: _NO_TRACKS for page in _TRACKING_PAGES}}),
        ("images", {**{f"Nanowells/{name}": _NO_NANOWELLS for name in _NANOWELL_PAGES}, "smFISH": _NO_SMFISH,
                    **{page: _NO_TRACKS for page in _TRACKING_PAGES}}),
        ("stacks", {**{f"Nanowells/{name}": _NO_NANOWELLS for name in _NANOWELL_PAGES},
                    **{page: _NO_TRACKS for page in _TRACKING_PAGES}}),
        ("tracked", {**{f"Nanowells/{name}": _NO_NANOWELLS for name in _NANOWELL_PAGES}, "smFISH": _NO_SMFISH,
                     "Image Browser/Image Table": _NO_TRACKED_IMAGES, "Image Browser/Cell Browser": _NO_TRACKED_IMAGES}),
    )
}

CASES = [(dataset, screen) for dataset in DATASETS for screen in SCREENS]
#: Each case is a full app in a process of its own; three at a time fits a 4-CPU container.
PARALLEL_CASES = 3
CASE_TIMEOUT_S = 1500

#: The nine cases run inside the first test's fixture setup, which the suite's 90 s per-test timeout counts: that
#: killed the run before any case had finished. The bound is every wave of cases at its own limit.
pytestmark = [pytest.mark.slow,
              pytest.mark.timeout(-(-len(CASES) // PARALLEL_CASES) * CASE_TIMEOUT_S + 300)]


def _run_case(kind: str, screen: str, root: Path) -> list[dict]:
    """The case in a fresh interpreter, with the environment the suite's conftest sets. Raises with the
    child's stderr if it fails."""
    out = root / f"{kind}-{screen}.json"
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", ALLWELL_DESKTOP="1",
               ALLWELL_STATE_DIR=str(root / f"{kind}-{screen}-state"),
               ALLWELL_SCRATCH_DIR=str(root / f"{kind}-{screen}-scratch"),
               PYTHONPATH=str(REPO_ROOT))
    try:
        done = subprocess.run([sys.executable, "-m", "tests._page_render_case", kind, screen, str(out)],
                              cwd=REPO_ROOT, env=env, capture_output=True, text=True, timeout=CASE_TIMEOUT_S)
    except subprocess.TimeoutExpired as stuck:
        # The case writes every thread's stack to stderr before this limit (``_page_render_case.STUCK_AFTER_S``).
        stderr = stuck.stderr.decode("utf-8", "replace") if isinstance(stuck.stderr, bytes) else (stuck.stderr or "")
        raise RuntimeError(f"{kind} on {screen} was still running after {CASE_TIMEOUT_S} s:\n{stderr[-6000:]}"
                           f"{_boot_log_tail(root, kind, screen)}") from stuck
    if done.returncode != 0 or not out.exists():
        raise RuntimeError(f"{kind} on {screen} exited {done.returncode}:\n{done.stderr[-3000:]}"
                           f"{_boot_log_tail(root, kind, screen)}")
    return json.loads(out.read_text(encoding="utf-8"))


def _boot_log_tail(root: Path, kind: str, screen: str) -> str:
    """The end of the case's boot log, where a native crash leaves its stack (``startup.boot_diag``).

    The case's stderr ends at the last line the app logged; ``faulthandler`` writes the C stack of a segmentation
    fault to the boot log in the case's own state folder, which is gone with the runner. A case that exited -11
    reported nothing but its start-up lines, so there was no stack to read.
    """
    log = root / f"{kind}-{screen}-state" / "allwell-boot.log"
    try:
        return f"\n--- {log.name} (tail) ---\n{log.read_text(encoding='utf-8', errors='replace')[-6000:]}"
    except OSError as exc:
        return f"\n--- no boot log could be read: {exc} ---"


@pytest.fixture(scope="module")
def all_cases(tmp_path_factory) -> dict:
    """Every case, three processes at a time. ``(dataset, screen) -> pages``."""
    root = tmp_path_factory.mktemp("page_render")
    with ThreadPoolExecutor(max_workers=PARALLEL_CASES) as pool:
        futures = {case: pool.submit(_run_case, *case, root) for case in CASES}
        return {case: future.result() for case, future in futures.items()}


@pytest.fixture(params=CASES, ids=[f"{d}-{s}" for d, s in CASES])
def rendered(request, all_cases):
    """``((dataset, screen), {page: (findings, showing_empty_state)})`` for one case."""
    pages = all_cases[request.param]
    return request.param, {p["page"]: ([Finding(*f) for f in p["findings"]], p["empty"]) for p in pages}


def _top_level(page: str) -> str:
    """The top-level page a stop belongs to: ``"Plotting"`` for ``"Plotting/Bar Plots ▸ Appearance ▸ Labels"``."""
    return page.split(OVER)[0].split("/")[0]


def test_the_tour_reaches_every_page_the_screen_offers(rendered):
    (kind, screen), result = rendered
    from review.features import registry

    offered = [d.name for d in registry.build_feature_registry().top_level()
               if not is_phone(screen) or d.on_phone]
    visited = {page.split("/")[0] for page in result}
    # The Datasets tools and Analyze's views are toured once, with the mini dataset.
    missing = [name for name in offered if name not in visited]
    assert not missing, f"{kind} on {screen}: the tour never reached {missing}"
    if kind == "mini":
        assert any(p.startswith("datasets/") for p in result) and any(p.startswith("analyze/") for p in result)
    if screen == SHEET_PAGES_SCREEN:
        # Every top-level page whose Controls sheet opened had its other tabs or the pages behind its rows opened too,
        # unless its sheet has none (each with its reason in ``_page_tour.SHEETS_WITH_NOTHING_BEHIND``).
        sheets = {_top_level(p) for p in result if p.endswith(SHEET_SUFFIX)}
        deeper = {_top_level(p) for p in result if OVER in p and not p.endswith(SHEET_SUFFIX)}
        unwalked = sorted(sheets - deeper - set(SHEETS_WITH_NOTHING_BEHIND))
        assert not unwalked, f"{kind} on {screen}: no tab or page of the Controls sheet was opened on {unwalked}"
        stale = sorted(set(SHEETS_WITH_NOTHING_BEHIND) & deeper)
        assert not stale, f"{kind} on {screen}: {stale} now open a tab or page — delete them from SHEETS_WITH_NOTHING_BEHIND"
        assert any(p.count(OVER) == 2 for p in result), f"{kind} on {screen}: no row of any sheet opened its page"


def test_no_page_has_a_layout_defect_beyond_the_known_ones(rendered):
    (kind, screen), result = rendered
    unexpected = [f"{page}: {finding}" for page, (findings, _empty) in result.items() for finding in findings
                  if (kind, screen, page, finding.check) not in KNOWN
                  and _design_key(page, finding.check) not in DESIGN_PENDING]
    assert not unexpected, f"{kind} on {screen}: {len(unexpected)} layout defect(s):\n  " + "\n  ".join(unexpected)


def test_the_known_findings_are_all_still_found(rendered):
    (kind, screen), result = rendered
    found = {(kind, screen, page, finding.check) for page, (findings, _e) in result.items() for finding in findings}
    stale = [key for key in KNOWN if key[:2] == (kind, screen) and key not in found]
    assert not stale, f"these KNOWN cases no longer fire — delete them: {stale}"


def test_the_design_pending_findings_still_fire(all_cases):
    found = {_design_key(p["page"], f[0]) for pages in all_cases.values() for p in pages for f in p["findings"]}
    stale = sorted(key for key in DESIGN_PENDING if key not in found)
    assert not stale, f"these DESIGN_PENDING entries no longer fire on any page — delete them: {stale}"


def test_the_pages_that_should_show_data_do(rendered):
    (kind, screen), result = rendered
    family = "phone" if is_phone(screen) else "desk"
    # A page's Controls sheet, its tabs and the pages behind its rows are measured over whatever the page shows, empty
    # state included: EMPTY is about pages.
    empty = {page for page, (_f, showing_empty) in result.items() if showing_empty and OVER not in page}
    expected = set(EMPTY.get((kind, family), {}))
    assert empty == expected, (
        f"{kind} on {screen}: pages on an empty state that are not in EMPTY: {sorted(empty - expected)}; "
        f"in EMPTY but now showing data: {sorted(expected - empty)}")
