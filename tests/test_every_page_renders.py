"""Every page of the full app, with data, at a desktop, a phone's two shapes and the iPhone Duo's three.

The slow lane's other phone tests run on Qt's default offscreen screen, an 800×800 square. This one
puts the app on a real screen — a 1640×980 desktop, a phone held upright (432×936), a phone held
sideways (936×432), the iPhone Duo unfolded upright (939×1335) and sideways (1335×939), where the page's
Controls are docked beside it, and folded (699×1017) — loads a dataset that carries data for the pages it covers, visits every page
(``tests/_page_tour.py``) and measures each for the defects a person finds by looking
(``tests/_layout_checks.py``). Three datasets, six screens: eighteen app constructions, each in a
process of its own (a full app's widgets are never reclaimed in-process, and nine in one process
slowed from seconds per page to minutes per page), three at a time, about nineteen minutes in all, so
it is a slow-lane file run on its own::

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
from tests._page_tour import OVER, SHEET_PAGES_SCREEN, SHEET_SUFFIX, SHEETS_WITH_NOTHING_BEHIND
from tests._page_datasets import DATASETS
from tests._repo_scan import REPO_ROOT
from tests._screens import SCREENS, is_phone


#: ``(dataset, screen, page, check)`` -> why that finding is allowed. A reason says what is true of the
#: page, not that someone will get to it; an entry whose finding is gone fails
#: ``test_the_known_findings_are_all_still_found``, so this only shrinks.
KNOWN: dict[tuple[str, str, str, str], str] = {
}

_PHONES = ("phone-upright", "phone-sideways", "phone-duo-upright", "phone-duo-sideways", "phone-duo-folded")
_DUOS = ("phone-duo-upright", "phone-duo-sideways", "phone-duo-folded")
_DESK = ("desk",)
_T = "Tracking/"

#: What the first every-page run with a tracked dataset (row J12) found on the Tracking page, each as ``(check, pages,
#: screens, reason)``: the reason says what was measured, and the row that owns the fix is in it. The pages are the
#: Tracking pages and the stops over them (``▸ Controls``, ``▸ Appearance``, ``▸ Detail``, ``▸ Display``); the screens are
#: the ones the finding was seen on, and an entry that no longer fires fails ``test_the_known_findings_are_all_still_found``.
#: J12 recorded these and fixed none of them: each is in a renderer or a widget another row owns.
TRACKED_FINDINGS: tuple[tuple[str, tuple[str, ...], tuple[str, ...], str], ...] = (
    ("page inset", tuple(_T + v for v in ("Traces", "Traces ▸ Display", "Lineage", "Divisions", "Motility", "Table")),
     _DESK, "the status line under the figure starts at the page's edge (0 px), not 12 px in; the Tracking page adds the "
            "label to its layout without the page margin"),
    ("field", (_T + "Table",), _DESK + _PHONES,
     "the Table's Search placeholder ('Well, track or lineage…', 140 px in 119 px on the desk) and every column header "
     "(for 'Well', 70 px in 48 px) are wider than the widget that holds them: the headers are sized to the figure's "
     "units, not to their text"),
    ("field", (_T + "Table ▸ Controls",), _PHONES, "the same Table headers and Search placeholder, seen behind the sheet"),
    ("field", (_T + "Table ▸ Appearance",), ("phone-upright",), "the same Table headers, seen behind the Appearance tab"),
    ("table", (_T + "Table", _T + "Table ▸ Controls"), _PHONES,
     "the Table scrolls sideways inside itself by design (row J8: fourteen columns, 664 px of scroll on a sideways phone, "
     "1,168 px on an upright one); the check reports a table that cannot show its columns"),
    ("table", (_T + "Table ▸ Appearance",), ("phone-upright",), "the same Table, seen behind the Appearance tab"),
    ("figure", (_T + "Lineage", _T + "Lineage ▸ Controls"), _PHONES,
     "the Lineage colour bar's title ('DAPI Mean Intensity') runs past the figure's right edge (829..922 of 910 px "
     "sideways, 335..428 of 406 px upright): the figure is laid out for a wider canvas than a phone's"),
    ("figure", (_T + "Lineage ▸ Appearance", _T + "Lineage ▸ Detail"), ("phone-upright",),
     "the same Lineage colour bar title, seen behind the Appearance and Detail tabs"),
    ("figure", (_T + "Divisions",), ("phone-upright", "phone-duo-upright", "phone-duo-folded"),
     "the Divisions figure draws its three panels side by side on a canvas under two inches wide, and the text of the "
     "right panel ('Fraction divided', 402..479 of 406 px) runs past the edge: the renderer stacks only its Traces and "
     "Motility panels"),
    ("figure", (_T + "Divisions ▸ Controls",), ("phone-upright", "phone-sideways", "phone-duo-upright", "phone-duo-folded"),
     "the same Divisions figure, seen behind the sheet"),
    ("figure", (_T + "Divisions ▸ Appearance", _T + "Divisions ▸ Detail"), ("phone-upright",),
     "the same Divisions figure, seen behind the Appearance and Detail tabs"),
    ("layout collapsed", (_T + "Divisions",), ("phone-upright", "phone-duo-upright", "phone-duo-folded"),
     "matplotlib's constrained layout gives up on the Divisions figure ('constrained layout gave up on a 406x760 canvas')"),
    ("layout collapsed", (_T + "Divisions ▸ Controls",), ("phone-upright", "phone-sideways", "phone-duo-upright", "phone-duo-folded"),
     "the same Divisions figure, seen behind the sheet"),
    ("layout collapsed", (_T + "Divisions ▸ Appearance", _T + "Divisions ▸ Detail"), ("phone-upright",),
     "the same Divisions figure, seen behind the Appearance and Detail tabs"),
    ("overlap", (_T + "Divisions",), _DESK + _PHONES,
     "on the Divisions figure the well names 'A01' and 'A02' overlap each other on the cumulative panel, and on a phone "
     "the notes and axis labels overlap too"),
    ("overlap", (_T + "Divisions ▸ Controls",), _PHONES, "the same Divisions overlaps, seen behind the sheet"),
    ("overlap", (_T + "Divisions ▸ Appearance", _T + "Divisions ▸ Detail"), ("phone-upright",),
     "the same Divisions overlaps, seen behind the Appearance and Detail tabs"),
    ("squeezed plot", (_T + "Divisions",), _PHONES,
     "the Divisions cumulative panel is drawn 0 px wide on an upright phone and 113 x 88 px on a sideways one"),
    ("squeezed plot", (_T + "Divisions ▸ Controls",), ("phone-sideways", "phone-duo-upright", "phone-duo-sideways", "phone-duo-folded"),
     "the same squeezed Divisions panel, seen behind the sheet"),
    ("overlap", (_T + "Motility", _T + "Motility ▸ Controls"), ("phone-sideways", "phone-duo-upright", "phone-duo-sideways"),
     "Motility's axis labels and its notes overlap each other ('Speed (px/h)' over 'y from start (px)', 'Straightness' "
     "over '9 of 9 paths') on a figure under five inches wide"),
    ("overlap", (_T + "Traces", _T + "Traces ▸ Controls", _T + "Traces ▸ Display"), ("phone-sideways",),
     "the Traces caption's lines overlap one another ('24 tracks left out: 6 one fram…' over 'Thick line: the mean of the "
     "gr…'). Cause not established: the same figure at the same width in the minimal shell "
     "(tests/test_tracking_fits_a_phone.py, sideways, with and without short tracks left out) is clean; the picture of "
     "this run shows the figure squeezed into the card's height with the track viewer docked beside it"),
    ("scroll", (_T + "Traces", _T + "Traces ▸ Controls"), ("phone-duo-upright", "phone-duo-sideways"),
     "on the unfolded Duo the Tracking page's Controls sheet holds content 514 px wide in a 398 px viewport with no sideways "
     "scroll bar"),
    ("sheet", (_T + "Traces", _T + "Traces ▸ Controls"), ("phone-duo-upright", "phone-duo-sideways"),
     "the same sheet 'needs 514px of its 398px: it scrolls sideways'"),
    ("touch target", (_T + "Traces", _T + "Traces ▸ Controls"), _DUOS,
     "the viewer's frame thumbnails are 56 px wide on the Duo, whose floor is 66 px (the 44 px floor "
     "tests/test_tracking_fits_a_phone.py holds is the single-screen phone's)"),
)

for _check, _pages, _screens, _reason in TRACKED_FINDINGS:
    for _page in _pages:
        for _screen in _screens:
            KNOWN[("tracked", _screen, _page, _check)] = _reason

#: The same page over a dataset with no tracks (its empty state, with its band): the controls are the same, so the same
#: fields are clipped, on the screens where the run found them. ``(pages, screens, reason)``.
NO_TRACKS_FINDINGS: tuple[tuple[tuple[str, ...], tuple[str, ...], str], ...] = (
    ((_T + "Table",), _DESK + ("phone-duo-upright", "phone-duo-sideways"),
     "the Table's Search placeholder 'Well, track or lineage…' is wider than its field (140 px in 119 px on the desk, 237 px "
     "in 168 px on the Duo), as with a tracked dataset"),
    ((_T + "Table ▸ Controls",), ("phone-duo-upright", "phone-duo-sideways"), "the same Search placeholder, in the sheet"),
    ((_T + "Traces", _T + "Traces ▸ Controls"), ("phone-duo-upright",),
     "the Traces band's first combo ('Acquisition time', 166 px in 142 px) is clipped on an upright Duo"),
)

for _kind in ("mini", "nanowell", "images"):
    for _pages, _screens, _reason in NO_TRACKS_FINDINGS:
        for _page in _pages:
            for _screen in _screens:
                KNOWN[(_kind, _screen, _page, "field")] = _reason

#: ``(page, check)`` -> why the page does not follow the check yet, for the design language's measured checks
#: (``tests._layout_checks.DESIGN_CHECKS``). Held across every dataset and screen, because a page that breaks a rule
#: of the language breaks it wherever it is drawn. Only shrinks: ``test_the_design_pending_findings_still_fire``
#: fails on an entry no case finds any more.
DESIGN_PENDING: dict[tuple[str, str], str] = {
    (_T + "Traces", "band rows"): "on the desk the Traces band's controls need two rows (120 px) at 916 px wide and the band "
                                  "reserves one (64 px); the Tracking band is row K5's",
    (_T + "Traces ▸ Display", "band rows"): "the same Traces band, behind the Display page",
}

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
