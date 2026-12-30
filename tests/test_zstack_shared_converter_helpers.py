"""The CZI and ND2 converters build their pages, params and plans through one shared set of helpers.

The two converters were separate copies of one design, and each Z-stack row edited both copies of the same twenty-odd
methods. Their copies now live once: the view half in ``datasets/core/packed_page.PackedConverterPage`` (and ``datasets/core/z_rows_page.ZRowsMixin``, which
the OME-TIFF page shares too),
the compute half in ``datasets/core/packed_form`` (``packed_problems``, ``parse_count``, ``timepoint_phrase``,
``params_for_depth``, ``per_well_progress``).

Each case here spies on the shared helper and drives the real page, plan or converter for *both* formats, so a page
that quietly grows its own copy again (or a helper broken for one format) fails here by name. Behaviour itself is held
by the converters' own page, compute and Z-stack tests, which are unchanged.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from datasets.core import packed_form
from datasets.core.packed_page import PackedConverterPage
from datasets.core.z_rows_page import ZRowsMixin
from tests._packed_import_page import _set_source

FORMATS = ["czi", "nd2"]


def _czi_source(tmp_path):
    from tests._czi_fixture import plate_metadata_xml, plate_tiles, write_czi

    return write_czi(tmp_path / "Plate.czi", plate_tiles(wells=2, fovs=1, timepoints=1, channels=1, z=3),
                     xml=plate_metadata_xml(scene_wells={0: "A01", 1: "A02"}, channels=["GFP"]))


def _nd2_source(tmp_path):
    pytest.importorskip("nd2")
    from tests._nd2_fixture import write_nd2

    return write_nd2(tmp_path / "Stack.nd2", n_pos=2, n_t=1, n_c=1, n_z=3, well_names=["A01", "A02"],
                     channel_names=["GFP"], loop_order="PTZ")


def _format(name: str) -> SimpleNamespace:
    """What differs between the two converters, as data."""
    if name == "czi":
        from datasets.czi_import import apply, czi_import_compute as compute
        from datasets.czi_import.controller import CziImportController
        from datasets.czi_import.view import CziImportPage

        return SimpleNamespace(name="CZI", controller=CziImportController, page_cls=CziImportPage, compute=compute,
                               apply=apply, source=_czi_source,
                               source_with_depth=lambda n: SimpleNamespace(layout=SimpleNamespace(size_z=n)))
    pytest.importorskip("nd2")
    from datasets.nd2_import import apply, nd2_import_compute as compute
    from datasets.nd2_import.controller import Nd2ImportController
    from datasets.nd2_import.view import Nd2ImportPage

    return SimpleNamespace(name="ND2", controller=Nd2ImportController, page_cls=Nd2ImportPage, compute=compute,
                           apply=apply, source=_nd2_source, source_with_depth=lambda n: SimpleNamespace(size_z=n))


@pytest.fixture(params=FORMATS)
def fmt(request):
    return _format(request.param)


@pytest.fixture
def spied(monkeypatch):
    """Every shared page method (the mixin's and the packed page's), replaced by a wrapper that records ``(name, instance, args)`` and calls through."""
    calls: list[tuple] = []
    for owner, name, original in [(c, n, v) for c in (ZRowsMixin, PackedConverterPage) for n, v in vars(c).items()]:
        if not callable(original) or name.startswith("__"):
            continue

        def wrapper(self, *args, __name=name, __original=original, **kwargs):
            result = __original(self, *args, **kwargs)
            calls.append((__name, self, args, result))
            return result

        monkeypatch.setattr(owner, name, wrapper)
    return calls


def _built(fmt, qapp):
    ctrl = fmt.controller(on_open_in_analyze=lambda *_a: None, on_add_to_queue=lambda *_a: None)
    return ctrl, ctrl.page


def test_each_page_is_built_through_the_shared_builders(fmt, qapp, spied):
    ctrl, page = _built(fmt, qapp)
    try:
        assert isinstance(page, fmt.page_cls) and isinstance(page, PackedConverterPage)
        built = {name for name, who, _a, _r in spied if who is page}
        assert {"_build_params", "_build_channels", "_build_actions", "_build_status_section"} <= built
        # The format's name reaches the shared text through the page's own attribute, not a second copy of it.
        assert fmt.name in page._channels_caption.text()
        assert isinstance(page._dashboard, fmt.page_cls._DASHBOARD)
    finally:
        ctrl.shutdown()
        ctrl.page.deleteLater()


def test_a_scanned_stack_is_offered_and_read_through_the_shared_methods(fmt, qapp, spied, tmp_path):
    ctrl, page = _built(fmt, qapp)
    try:
        _set_source(page, fmt.source(tmp_path), tmp_path)
        mine = [(name, args, result) for name, who, args, result in spied if who is page]
        # The pickers are told the source is being read, through the one switch.
        reading = [args for name, args, _r in mine if name == "_set_reading"]
        assert (True,) in reading
        # The scan found a three-plane stack, so the Z rows were offered through the one switch.
        assert (("_set_z_offered", (True,)) in [(name, args) for name, args, _r in mine])
        assert page._state.z_offered is True
        # And the params carry the plane fields the shared helper builds, not a copy of them.
        spied.clear()
        params = page.params()
        fields = [result for name, who, _a, result in spied if name == "_plane_fields" and who is page]
        assert len(fields) == 1
        assert fields[0].keys() == {"z_plane_stride", "z_plane_indices", "z_planes_ticked"}
        assert fields[0]["z_plane_stride"] == page._state.z_stride
        assert params.z_import == "kept"
    finally:
        ctrl.shutdown()
        ctrl.page.deleteLater()


def test_the_raw_fields_ask_the_shared_problems_with_their_own_well_sources(fmt, monkeypatch):
    seen = []
    real = packed_form.packed_problems
    monkeypatch.setattr(fmt.compute, "packed_problems", lambda raw, sources: (seen.append((raw, sources)),
                                                                              real(raw, sources))[1])
    raw = fmt.compute.RawFields(well_source="grid", rows="x", fovs="0")
    problems = raw.problems()
    assert seen == [(raw, fmt.compute.WELL_SOURCES)]
    assert problems == ["Grid rows and columns must be positive whole numbers.",
                        "FOVs per well must be a positive whole number, or blank to take it from the file."]


def test_the_fields_are_counted_by_the_shared_parse_count(fmt, monkeypatch):
    # The name the compute module's ``to_params`` reads is the shared function itself, not a copy of it.
    assert fmt.compute.parse_count is packed_form.parse_count
    seen = []
    real = packed_form.parse_count
    monkeypatch.setattr(packed_form, "parse_count", lambda text: (seen.append(text), real(text))[1])
    fmt.compute.RawFields(rows="4", cols="6", fovs="2", workers="3", timepoint_stride="2").problems()
    assert seen == ["2", "3", "2"]
    assert real("0") == (None, False) and real("") == (None, True) and real(" 7 ") == (7, True)


def test_the_plan_words_its_timepoints_through_the_shared_phrase(fmt, monkeypatch):
    seen = []
    monkeypatch.setattr(fmt.compute, "timepoint_phrase",
                        lambda n, source, tokens: (seen.append((n, source, tokens)), "shared")[1])
    plan = SimpleNamespace(n_timepoints=2, n_source_timepoints=6, timepoint_tokens=["t0", "t3"])
    assert fmt.compute.ConversionPlan.timepoint_phrase.fget(plan) == "shared"
    assert seen == [(2, 6, ["t0", "t3"])]
    assert packed_form.timepoint_phrase(2, 6, ["t0", "t3"]) == "2 of 6 timepoint(s) (t0, t3)"


def test_the_resolved_params_come_from_the_shared_depth_rule(fmt, monkeypatch):
    seen = []
    real = packed_form.params_for_depth
    monkeypatch.setattr(fmt.compute, "params_for_depth", lambda p, depth: (seen.append(depth), real(p, depth))[1])
    flat = fmt.compute.resolved_params(fmt.compute.ConversionParams(z_plane_stride=3), fmt.source_with_depth(1))
    deep = fmt.compute.resolved_params(fmt.compute.ConversionParams(z_plane_stride=3), fmt.source_with_depth(4))
    assert seen == [1, 4]
    assert (flat.z_import, flat.z_plane_stride) == (None, 1)           # a flat source drops the stride
    assert (deep.z_import, deep.z_plane_stride) == ("kept", 3)         # a stack keeps it and is "kept"


def test_a_conversion_reports_wells_through_the_shared_progress_adapter(fmt, monkeypatch, tmp_path):
    seen = []
    real = packed_form.per_well_progress

    def spy(callback):
        seen.append(callback)
        return real(callback)

    monkeypatch.setattr(fmt.apply, "per_well_progress", spy)
    got = []
    fmt.apply.convert(fmt.source(tmp_path), tmp_path / "dest", fmt.compute.ConversionParams(experiment="E"),
                      well_progress=lambda well, done, total: got.append(well))
    assert len(seen) == 1 and seen[0] is not None
    assert {"A01", "A02"} <= set(got)


def _page_for(name: str, qapp):
    """The real page of each of the three Convert tools, built the way the app builds it."""
    if name == "czi":
        from datasets.czi_import.controller import CziImportController as controller
    elif name == "nd2":
        pytest.importorskip("nd2")
        from datasets.nd2_import.controller import Nd2ImportController as controller
    else:
        pytest.importorskip("tifffile")
        from datasets.ome_import.controller import OmeImportController as controller
    ctrl = controller(on_open_in_analyze=lambda *_a: None, on_add_to_queue=lambda *_a: None) \
        if name != "ome" else controller(on_open_in_analyze=lambda *_a: None)
    # No source is read here, so the readout would reset the Z state to "flat" after every change; it is the
    # field readers and restorers that these cases measure, not the readout.
    ctrl.page.refresh_readout = lambda: None
    return ctrl, ctrl.page


@pytest.mark.parametrize("name", ["czi", "nd2", "ome"])
def test_the_plane_pick_reaches_the_raw_fields_through_the_shared_reader(name, qapp, spied):
    ctrl, page = _page_for(name, qapp)
    try:
        page._state.z_offered = True
        page._plane_pick.set_source_keys([0, 1, 2])
        page._plane_pick._set_checked(1, False)                       # untick plane 2 of three
        spied.clear()
        raw = page.raw_fields()
        assert raw.z_plane_indices == (0, 2)
        assert raw.z_planes_ticked is True
        assert [who for n, who, _a, _r in spied if n == "_plane_fields"] == [page]
        assert page.params().z_plane_indices == (0, 2)

        page._plane_pick._set_all(False)                              # None: nothing ticked
        raw = page.raw_fields()
        assert raw.z_plane_indices == ()
        assert raw.z_planes_ticked is False
        assert "Tick at least one Z-plane to convert." in raw.problems()

        page._state.z_offered = False                                 # a flat source carries no plane fields
        assert page._plane_fields() == {}
        assert page.raw_fields().z_planes_ticked is True
    finally:
        ctrl.shutdown()
        page.deleteLater()


@pytest.mark.parametrize("name", ["czi", "nd2", "ome"])
def test_a_queued_jobs_z_choice_is_restored_through_the_shared_reader(name, qapp, spied):
    ctrl, page = _page_for(name, qapp)
    try:
        params = page.params()
        from dataclasses import replace
        params = replace(params, z_import="max", z_plane_stride=2, z_plane_indices=(0, 2), timepoint_stride=3)
        spied.clear()
        page.set_params(params)
        assert {n for n, who, _a, _r in spied if who is page} >= {"_restore_z_rows", "_restore_timepoints"}
        assert page._state.z_offered is True
        assert (page._state.z_import, page._state.z_stride, page._plane_pick.subset()) == ("max", "2", (0, 2))
        assert page._state.stride == "3"
    finally:
        ctrl.shutdown()
        page.deleteLater()


@pytest.mark.parametrize("name", FORMATS)
def test_a_run_locks_what_the_page_built_and_releases_it(qapp, name):
    fmt = _format(name)
    page = fmt.page_cls()
    try:
        built = [page._timepoint_pick, page._plane_pick]
        if name == "czi":
            built += [page._folder_cb, page._pick_folder_btn]
        page.set_running(True)
        assert [w.isEnabled() for w in built] == [False] * len(built)
        page.set_running(False)
        assert [w.isEnabled() for w in built] == [True] * len(built)
    finally:
        page.deleteLater()


@pytest.mark.parametrize("name", FORMATS)
def test_a_newer_scan_makes_the_older_one_stale(qapp, name):
    page = _format(name).page_cls()
    try:
        older = page._open_scan()
        newer = page._open_scan()
        assert newer == older + 1 == page._scan_generation
        page._readout.setText("kept")
        stale = (older, "peek") if name == "czi" else (older,)
        page._on_scan_failed(*stale, "boom")
        assert page._readout.text() == "kept" and page.is_scanning()
    finally:
        page.deleteLater()
