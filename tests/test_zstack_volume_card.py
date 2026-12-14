"""The Analyze form's *Whole volume (3-D)* choice and its rows (row V10), driven through the real ``AnalyzeTab``.

The card is built by the form's own builder and fed by the real input scan, as ``tests/test_zstack_card.py`` does. Controls
are driven through their widgets (the *Measure on* pop-up, the segmentation method pop-up, the Z step box) and what is
asserted is what reached the run's arguments, the run problems, the folded summary and the cost sentences. It builds an
``AnalyzeTab``, not a ``ReviewApp``.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from tests._analyze_tab import tab  # noqa: F401
from tests.test_zstack_card import DEPTH, _argv, _choose, _land, _plate, _problems, _row_of, _z_args
from tests.test_zstack_input_probe import _z_record

pytest.importorskip("PySide6")

from analyze.z_cost import volume_cost_report  # noqa: E402
from util.acquisition_record import write_record  # noqa: E402


def _method(tab, value: str) -> None:
    combo = tab._seg_method_cb
    index = combo.findData(value)
    assert index >= 0, f"Segmentation offers no {value!r}"
    combo.setCurrentIndex(index)


def _smfish(tab, name: str = "GFP") -> None:
    row = tab._form_state.channels[0]
    tab._form_binder.write(f"analyze.channel.{row.uid}.name", name)
    tab._form_binder.write(f"analyze.channel.{row.uid}.smfish", True)


def _option(combo, value):
    index = combo.findData(value)
    assert index >= 0
    return index, combo.model().item(index)


def _recorded(tab, qtbot, tmp_path, step: float | None = 0.5, pixel: float | None = None, **more) -> Path:
    """Land on a plate whose acquisition record states *step* and *pixel* (``None``: not stated)."""
    depth = more.pop("depth", DEPTH)
    root = _plate(tmp_path / "rec", {"A01": depth, "A02": depth})
    write_record(root, _z_record(z_planes=more.pop("z_planes", DEPTH), z_step_um=step,
                                 pixel_size_um={"x": pixel, "y": pixel}, **more))
    tab._input_edit.setText(str(root))
    qtbot.waitUntil(lambda: tab._z_probe is not None and tab._form_state.z_stacks == depth, timeout=10000)
    return root


def test_whole_volume_is_offered_under_every_plane(tab, qtbot, tmp_path):
    _land(tab, qtbot, tmp_path)
    combo = tab._z_handling_combo
    texts = [combo.itemText(i) for i in range(combo.count())]
    assert texts == ["One image per stack", "Max projection", "Mean projection", "Best-focus plane", "One plane",
                     "Every plane", "Whole volume (3-D)"]
    assert "Each plane separately" not in texts
    index, _item = _option(combo, "volume")
    assert combo.itemData(index, 3) == (
        "Segments and measures each cell as one 3-D object. The classical segmenter, the seeded watershed and Cellpose can "
        "do it in 3-D; StarDist segments each plane and joins the pieces that overlap.")


def test_the_z_step_row_shows_only_under_whole_volume(tab, qtbot, tmp_path):
    _land(tab, qtbot, tmp_path)
    row = _row_of(tab._z_step_um_edit)
    assert row.isHidden()
    for other in ("mean", "best_focus", "plane"):
        _choose(tab, other)
        assert row.isHidden(), other
    _choose(tab, "volume")
    assert not row.isHidden()
    # the Planes range and the stride apply to a whole volume as to every handling but One plane
    assert not _row_of(tab._z_range_control).isHidden() and not _row_of(tab._z_step_edit).isHidden()


def test_volume_method_shows_for_classical_seeded_and_cellpose(tab, qtbot, tmp_path):
    _land(tab, qtbot, tmp_path)
    row = _row_of(tab._z_volume_method_combo)
    _choose(tab, "volume")
    shown = {}
    for method in ("stardist_nuclei", "stardist_seeded_watershed_cell", "classical_threshold", "cellpose",
                  "cellpose_labelfree"):
        _method(tab, method)
        shown[method] = not row.isHidden()
    assert shown == {"stardist_nuclei": False, "stardist_seeded_watershed_cell": True, "classical_threshold": True,
                     "cellpose": True, "cellpose_labelfree": True}
    _method(tab, "classical_threshold")
    _choose(tab, "mean")
    assert row.isHidden()


def test_the_smfish_filter_shows_only_with_an_smfish_channel(tab, qtbot, tmp_path):
    _land(tab, qtbot, tmp_path)
    row = _row_of(tab._z_smfish_filter_combo)
    _choose(tab, "volume")
    assert row.isHidden()
    _smfish(tab)
    assert not row.isHidden()
    _choose(tab, "max")
    assert row.isHidden()


def test_without_a_step_3d_is_disabled_with_its_reason_and_linked_is_emitted(tab, qtbot, tmp_path):
    _land(tab, qtbot, tmp_path)
    _method(tab, "classical_threshold")
    _smfish(tab)
    _choose(tab, "volume")
    combo, filt = tab._z_volume_method_combo, tab._z_smfish_filter_combo
    for box, three_d, other in ((combo, "3d", "linked"), (filt, "3d", "per_plane")):
        index, item = _option(box, three_d)
        assert not item.isEnabled()
        assert box.itemData(index, 3) == "Needs the Z step and pixel size."
        assert box.currentData() == other, "the row must show what will run"
    assert tab._form_state.z_volume_method == "3d"             # the ask is kept; the row and the argv say what runs
    argv = _argv(tab)
    assert _z_args(argv) == ["--z_handling", "volume", "--z_volume_method", "linked"]
    assert argv[argv.index("--smfish_filter_z") + 1] == "per_plane"
    assert "--z_step_um" not in argv


def test_a_record_less_plate_with_only_a_z_step_typed_shows_and_emits_linked(tab, qtbot, tmp_path):
    """The run falls back to plane linking for want of a pixel size, so the card shows and sends that, with the reason."""
    _land(tab, qtbot, tmp_path)
    _method(tab, "classical_threshold")
    _smfish(tab)
    _choose(tab, "volume")
    tab._z_step_um_edit.setText("0.5")
    combo, filt = tab._z_volume_method_combo, tab._z_smfish_filter_combo
    for box, three_d, other in ((combo, "3d", "linked"), (filt, "3d", "per_plane")):
        index, item = _option(box, three_d)
        assert not item.isEnabled()
        assert box.itemData(index, 3) == "Needs the pixel size."
        assert box.currentData() == other
    argv = _argv(tab)
    assert _z_args(argv) == ["--z_handling", "volume", "--z_volume_method", "linked", "--z_step_um", "0.5"]
    assert argv[argv.index("--smfish_filter_z") + 1] == "per_plane"
    assert "--pixel_size_um" not in argv


def test_typing_the_step_and_the_pixel_size_enables_3d_and_emits_both(tab, qtbot, tmp_path):
    _land(tab, qtbot, tmp_path)
    _method(tab, "classical_threshold")
    _choose(tab, "volume")
    assert tab._z_volume_method_combo.currentData() == "linked"
    tab._z_step_um_edit.setText("0.5")
    tab._z_pixel_size_um_edit.setText("0.325")
    combo = tab._z_volume_method_combo
    assert _option(combo, "3d")[1].isEnabled()
    assert combo.currentData() == "3d"
    argv = _argv(tab)
    assert _z_args(argv) == ["--z_handling", "volume", "--z_volume_method", "3d", "--z_step_um", "0.5"]
    assert argv[argv.index("--pixel_size_um") + 1] == "0.325"
    # choosing the plane-linked one by hand sticks, even with the scale to hand
    combo.setCurrentIndex(combo.findData("linked"))
    assert _z_args(_argv(tab))[:4] == ["--z_handling", "volume", "--z_volume_method", "linked"]


def test_a_record_with_a_step_and_no_pixel_size_is_linked_until_a_pixel_size_is_typed(tab, qtbot, tmp_path):
    _recorded(tab, qtbot, tmp_path, step=0.5, pixel=None)
    _method(tab, "classical_threshold")
    _choose(tab, "volume")
    assert tab._z_step_um_edit.placeholderText() == "0.5"
    assert tab._z_pixel_size_um_edit.placeholderText() == "from the acquisition record"
    assert tab._z_volume_method_combo.currentData() == "linked"
    assert _option(tab._z_volume_method_combo, "3d")[0] >= 0
    assert tab._z_volume_method_combo.itemData(_option(tab._z_volume_method_combo, "3d")[0], 3) == "Needs the pixel size."
    assert _z_args(_argv(tab)) == ["--z_handling", "volume", "--z_volume_method", "linked"]
    tab._z_pixel_size_um_edit.setText("0.325")
    assert tab._z_volume_method_combo.currentData() == "3d"
    assert _z_args(_argv(tab)) == ["--z_handling", "volume", "--z_volume_method", "3d"]    # the step is the record's to read


def test_a_record_with_both_scales_enables_3d_and_shows_them_as_placeholders_and_sends_neither(tab, qtbot, tmp_path):
    _recorded(tab, qtbot, tmp_path, step=0.5, pixel=0.325)
    _method(tab, "classical_threshold")
    _choose(tab, "volume")
    assert (tab._z_step_um_edit.placeholderText(), tab._z_pixel_size_um_edit.placeholderText()) == ("0.5", "0.325")
    assert tab._z_volume_method_combo.currentData() == "3d"
    argv = _argv(tab)
    assert _z_args(argv) == ["--z_handling", "volume", "--z_volume_method", "3d"]
    assert "--pixel_size_um" not in argv


def test_a_cut_dataset_with_uneven_kept_planes_is_linked_whatever_is_typed(tab, qtbot, tmp_path):
    """Planes 1, 2 and 5 of 11 have no one spacing, so no step and pixel size make a 3-D watershed possible."""
    _recorded(tab, qtbot, tmp_path, step=0.5, pixel=0.325, depth=3, z_planes=11, z_import="kept",
              z_plane_indices_kept=[0, 1, 4])
    assert tab._form_state.z_kept == (1, 2, 5)
    _method(tab, "classical_threshold")
    _choose(tab, "volume")
    tab._z_step_um_edit.setText("0.5")
    tab._z_pixel_size_um_edit.setText("0.325")
    combo = tab._z_volume_method_combo
    assert not _option(combo, "3d")[1].isEnabled()
    assert combo.itemData(_option(combo, "3d")[0], 3) == "The kept planes are not evenly spaced."
    assert combo.currentData() == "linked"
    assert _z_args(_argv(tab))[:4] == ["--z_handling", "volume", "--z_volume_method", "linked"]


def _labels(combo) -> list[tuple[object, str]]:
    return [(combo.itemData(i), combo.itemText(i)) for i in range(combo.count())]


def test_cellpose_offers_native_3d_first_and_stitched_planes_and_runs_with_no_problem(tab, qtbot, tmp_path):
    """Whole volume with Cellpose is no longer refused; the row reads Cellpose's own words, native 3-D being the default."""
    _recorded(tab, qtbot, tmp_path, step=0.5, pixel=0.325)
    _method(tab, "cellpose")
    _choose(tab, "volume")
    assert _problems(tab) == []
    combo = tab._z_volume_method_combo
    assert _labels(combo) == [("3d", "Native 3-D"), ("linked", "Each plane, stitched")]
    assert combo.currentData() == "3d"
    assert _z_args(_argv(tab)) == ["--z_handling", "volume", "--z_volume_method", "3d"]
    combo.setCurrentIndex(combo.findData("linked"))              # the alternative, chosen by hand
    assert _z_args(_argv(tab)) == ["--z_handling", "volume", "--z_volume_method", "linked"]
    _method(tab, "classical_threshold")                          # another engine keeps its own words
    assert _labels(tab._z_volume_method_combo) == [("3d", "3-D watershed"), ("linked", "Each plane, linked")]


def test_cellpose_without_a_step_greys_native_3d_with_the_reason_and_runs_stitched(tab, qtbot, tmp_path):
    """No Z step: native 3-D is greyed, the row shows and sends the stitched planes (which need no scale), nothing is refused."""
    _land(tab, qtbot, tmp_path)
    _method(tab, "cellpose")
    _choose(tab, "volume")
    combo = tab._z_volume_method_combo
    index, item = _option(combo, "3d")
    assert not item.isEnabled()
    assert combo.itemData(index, 3) == "Needs the Z step and pixel size."
    assert combo.currentData() == "linked"
    assert _problems(tab) == []
    assert _z_args(_argv(tab)) == ["--z_handling", "volume", "--z_volume_method", "linked"]
    tab._z_step_um_edit.setText("0.5")
    tab._z_pixel_size_um_edit.setText("0.325")
    assert combo.currentData() == "3d"
    assert _z_args(_argv(tab))[:4] == ["--z_handling", "volume", "--z_volume_method", "3d"]


def test_the_card_says_what_a_cellpose_volume_costs_and_follows_the_choice(tab, qtbot, tmp_path):
    """The cost line under the card is the preflight's: Cellpose's time and memory from the measurement, per the row's choice."""
    _recorded(tab, qtbot, tmp_path, step=0.5, pixel=0.325)
    _method(tab, "cellpose")
    _choose(tab, "volume")
    assert "Cellpose in 3-D takes about" in tab._z_cost_lbl.text()
    combo = tab._z_volume_method_combo
    combo.setCurrentIndex(combo.findData("linked"))
    text = tab._z_cost_lbl.text()
    assert "Cellpose on each plane, stitched, takes about" in text and "Cellpose in 3-D" not in text


def test_the_card_never_runs_nvidia_smi_on_the_interface_thread(tab, qtbot, tmp_path, monkeypatch):
    """Cellpose with Whole volume fills the cost lines from what the input scan read (the GPU count and free memory ride on the
    probe), so nothing on the interface thread asks the driver: ``run_bounded`` (``nvidia-smi``) is never called."""
    _recorded(tab, qtbot, tmp_path, step=0.5, pixel=0.325)
    asked: list = []

    def refuse(argv, *a, **k):
        asked.append(list(argv))
        raise AssertionError(f"{argv[0]} ran on the interface thread")

    monkeypatch.setattr("pipeline.parallelism.run_bounded", refuse)
    _method(tab, "cellpose")
    _choose(tab, "volume")
    combo = tab._z_volume_method_combo
    combo.setCurrentIndex(combo.findData("linked"))
    combo.setCurrentIndex(combo.findData("3d"))
    assert asked == []
    assert "Cellpose in 3-D takes about" in tab._z_cost_lbl.text()


def test_cellpose_on_uneven_kept_planes_is_stitched_with_the_planes_reason(tab, qtbot, tmp_path):
    _recorded(tab, qtbot, tmp_path, step=0.5, pixel=0.325, depth=3, z_planes=11, z_import="kept",
              z_plane_indices_kept=[0, 1, 4])
    _method(tab, "cellpose")
    _choose(tab, "volume")
    combo = tab._z_volume_method_combo
    assert combo.itemData(_option(combo, "3d")[0], 3) == "The kept planes are not evenly spaced."
    assert combo.currentData() == "linked"
    assert _problems(tab) == []


def test_uneven_kept_planes_with_no_step_say_so_and_do_not_ask_for_a_step(tab, qtbot, tmp_path):
    """Typing a Z step would not help planes 1, 2 and 5, so the reason is the planes', not 'Needs the Z step'."""
    _recorded(tab, qtbot, tmp_path, step=None, pixel=None, depth=3, z_planes=11, z_import="kept",
              z_plane_indices_kept=[0, 1, 4])
    _method(tab, "classical_threshold")
    _choose(tab, "volume")
    combo = tab._z_volume_method_combo
    assert combo.itemData(_option(combo, "3d")[0], 3) == "The kept planes are not evenly spaced."
    assert tab._form_state.z_3d_blocked == "The kept planes are not evenly spaced."


def test_the_typed_state_and_the_tracking_interval_read_a_length_the_same_way():
    from analyze.domain.fields import positive_number

    assert [positive_number(t) for t in ("0.5", " 2 ", "", "abc", "0", "-1", "inf", "nan")] == [0.5, 2.0] + [None] * 6


@pytest.mark.parametrize("text", ["abc", "0", "-1", "inf", "nan"])
@pytest.mark.parametrize("box, flag, problem", [
    ("_z_step_um_edit", "--z_step_um", "Z step must be a number of micrometres greater than zero, or blank."),
    ("_z_pixel_size_um_edit", "--pixel_size_um", "Pixel size must be a number of micrometres greater than zero, or blank.")])
def test_a_scale_that_is_not_a_length_is_a_run_problem_and_is_not_sent(tab, qtbot, tmp_path, text, box, flag, problem):
    _land(tab, qtbot, tmp_path)
    _method(tab, "classical_threshold")
    _choose(tab, "volume")
    getattr(tab, box).setText(text)
    assert _problems(tab) == [problem]
    assert flag not in _argv(tab)


def test_whole_volume_with_nanowell_is_a_run_problem_and_with_tracking_is_not(tab, qtbot, tmp_path):
    _land(tab, qtbot, tmp_path)
    _method(tab, "classical_threshold")
    _choose(tab, "volume")
    tab._form_binder.write("analyze.track_on", True)
    assert _problems(tab) == []                       # tracking links a volume with the model that takes one
    tab._form_binder.write("analyze.track_on", False)
    tab._form_binder.write("analyze.nanowell_on", True)
    assert _problems(tab)[0].splitlines()[-1] == "Whole volume is not yet available in nanowell mode."
    tab._form_binder.write("analyze.nanowell_on", False)
    _choose(tab, "mean")                                                       # a projection is not refused
    assert _problems(tab) == []


def _remote_tracking(tab) -> None:
    tab._form_binder.write("analyze.remote_name", "cluster")
    tab._form_binder.write("analyze.track_on", True)


def test_the_form_says_which_model_a_whole_volume_is_linked_with(tab, qtbot, tmp_path):
    """The note under *Model* is shown only while a tracked run would measure a Whole volume, names the model that links
    it, and leaves the person's own *Model* choice alone."""
    _land(tab, qtbot, tmp_path)
    _method(tab, "classical_threshold")
    _remote_tracking(tab)
    note = tab._track_volume_note
    assert not note.isVisibleTo(tab) and note.text() == ""                    # a projection: nothing to say
    _choose(tab, "volume")
    assert note.isVisibleTo(tab)
    assert note.text() == ("The General 2D model links 2-D images only, so a whole volume is linked in 3-D with the "
                           "Cell Tracking Challenge model.")
    assert tab._track_model_combo.currentData() == "general_2d"             # never switched for the person
    tab._track_model_combo.setCurrentIndex(tab._track_model_combo.findData("ctc"))
    assert note.text() == "A whole volume is linked in 3-D with the Cell Tracking Challenge model."
    _choose(tab, "mean")
    assert not note.isVisibleTo(tab)
    _choose(tab, "volume")
    tab._form_binder.write("analyze.track_on", False)
    assert not note.isVisibleTo(tab)                                         # no tracking, nothing linked


# ── the cost ─────────────────────────────────────────────────────────────────

class _Probe:
    planes = DEPTH
    member_bytes = 1_000_000


def test_the_worker_line_uses_the_runs_own_cap(monkeypatch):
    """The sentence's numbers follow ``volume_worker_cap`` (the run's), not a figure of the form's own."""
    from pipeline import parallelism

    opts = {"segmentation_method": "classical_threshold", "z_volume_method": "linked", "channels": 2}
    seen = []

    def cap(bytes_per_group, available=None, peak_key="linked"):
        seen.append((bytes_per_group, available, peak_key))
        return 3

    monkeypatch.setattr(parallelism, "volume_worker_cap", cap)
    _problems_, lines = volume_cost_report(_Probe, opts, available=10**9, cpu_workers=8)
    assert lines[0] == "Whole volume holds 11 planes per image in memory."
    assert lines[1] == "Wells in parallel reduced from 8 to 3 to fit memory."
    assert seen == [(2_000_000, 10**9, "linked")]
    monkeypatch.setattr(parallelism, "volume_worker_cap", lambda *a, **k: 5)
    assert volume_cost_report(_Probe, opts, available=10**9, cpu_workers=8)[1][1] == (
        "Wells in parallel reduced from 8 to 5 to fit memory.")
    monkeypatch.setattr(parallelism, "volume_worker_cap", lambda *a, **k: 9)
    assert not any("Wells in parallel" in line for line in volume_cost_report(_Probe, opts, available=10**9, cpu_workers=8)[1])


def test_the_cost_uses_the_3d_engines_memory_factor_and_the_planes_held(monkeypatch):
    from pipeline import parallelism

    seen = []
    monkeypatch.setattr(parallelism, "volume_worker_cap", lambda b, a=None, k="linked": seen.append((b, k)) or 1)
    opts = {"segmentation_method": "classical_threshold", "z_volume_method": "3d", "channels": 1, "z_range_index": "0:4",
            "z_step_every": 2}
    _p, lines = volume_cost_report(_Probe, opts, available=10**9, cpu_workers=4)
    assert lines[0] == "Whole volume holds 3 planes per image in memory."      # planes 0, 2, 4 of the range
    assert seen == [(1_000_000 * 3 // DEPTH, "classical_3d_h_maxima")]


class _CutProbe:
    """A plate a converter cut to planes 1, 3, 5, 7 and 9 of nine: five pages deep, the record saying which were kept."""
    planes = 5
    member_bytes = 1_000_000
    record = _z_record(z_planes=9, z_import="kept", z_plane_indices_kept=[0, 2, 4, 6, 8], z_step_um=0.5)


_CUT_OPTS = {"segmentation_method": "classical_threshold", "z_volume_method": "linked", "channels": 1}


def test_a_cut_datasets_range_counts_the_planes_the_run_measures():
    """Range 2:4 is acquisition planes 2..4, of which the file holds 3 (2 pages in): the run measures 2, not the 3 a plain range gives."""
    _p, lines = volume_cost_report(_CutProbe, {**_CUT_OPTS, "z_range_index": "2:4"}, available=10**9, cpu_workers=4)
    assert lines[0] == "Whole volume holds 2 planes per image in memory."
    _p, lines = volume_cost_report(_CutProbe, _CUT_OPTS, available=10**9, cpu_workers=4)
    assert lines[0] == "Whole volume holds 5 planes per image in memory."


def test_a_range_the_run_refuses_gives_no_cost_line_and_does_not_raise():
    for rng in ("3:2", "0:20"):       # the low box above the high box, and a plane the five pages do not hold
        assert volume_cost_report(_CutProbe, {**_CUT_OPTS, "z_range_index": rng}, available=10**9, cpu_workers=4) == ([], [])


def test_typing_planes_on_a_cut_dataset_under_whole_volume_never_raises(tab, qtbot, tmp_path):
    """Two kept planes (3 and 7 of 11): the boxes run 3 to 7, and every value typed in them leaves the card answering."""
    _recorded(tab, qtbot, tmp_path, step=0.5, pixel=0.325, depth=2, z_planes=11, z_import="kept", z_plane_indices_kept=[2, 6])
    _method(tab, "classical_threshold")
    _choose(tab, "volume")
    box = tab._z_range_control
    box.low.setValue(7)                  # the one plane 7
    assert tab._z_cost_lbl.text().splitlines()[0] == "Whole volume holds 1 plane per image in memory."
    box.high.setValue(3)                 # the high box below the low box, mid-typing
    assert tab._z_cost_lbl.isHidden()
    box.high.setValue(7)
    box.low.setValue(3)
    assert tab._z_cost_lbl.text().splitlines()[0] == "Whole volume holds 2 planes per image in memory."


def test_the_card_shows_the_cost_lines_for_the_form_as_it_reads(tab, qtbot, tmp_path, monkeypatch):
    import analyze.z_stack_section as section
    from pipeline import parallelism

    monkeypatch.setattr(section, "memory_available", lambda: 10**10)
    monkeypatch.setattr(parallelism, "volume_worker_cap", lambda *a, **k: 1)
    monkeypatch.setattr(parallelism, "plan_parallelism", lambda args, log, **_: SimpleNamespace(workers=8))
    _land(tab, qtbot, tmp_path)
    _method(tab, "classical_threshold")
    assert tab._z_cost_lbl.isHidden()
    _choose(tab, "volume")
    assert tab._z_probe.member_bytes
    text = tab._z_cost_lbl.text()
    assert not tab._z_cost_lbl.isHidden()
    assert text.splitlines()[0] == "Whole volume holds 11 planes per image in memory."
    assert text.splitlines()[1] == "Wells in parallel reduced from 8 to 1 to fit memory."
    assert text.splitlines()[2].startswith("Each field group's output takes about ")
    _choose(tab, "max")
    assert tab._z_cost_lbl.isHidden()


def _cost_opts(tab, qtbot, tmp_path, monkeypatch, *, remote: bool = False) -> dict:
    """The ``opts`` the card hands ``volume_cost_report`` and whether it was told this computer's figures apply."""
    import analyze.z_stack_section as section

    seen: dict = {}

    def report(probe, opts, **kwargs):
        seen.update(opts=opts, **kwargs)
        return [], []

    monkeypatch.setattr(section, "volume_cost_report", report)
    monkeypatch.setattr(section, "memory_available", lambda: 10**10)
    _land(tab, qtbot, tmp_path)
    if remote:
        from tests._remotes import add_remote

        add_remote(tab, "bench-box")
        tab._remote_cb.setCurrentIndex(tab._remote_cb.findData("bench-box"))
    return seen


def _name_channels(tab, *names: str) -> None:
    """Make the form's channel rows hold exactly *names*, in order."""
    first, *rest = names
    tab._form_binder.write(f"analyze.channel.{tab._form_state.channels[0].uid}.name", first)
    for name in rest:
        tab._fluor_add_row(name)
    assert tab._form_state.fluor_tokens() == list(names)


def test_the_group_is_sized_by_the_channels_the_run_quantifies_a_nir_nuclear_channel_listed_once(
        tab, qtbot, tmp_path, monkeypatch):
    """Nuclear NIR in [NIR, GFP] is two images a field group holds, not three."""
    seen = _cost_opts(tab, qtbot, tmp_path, monkeypatch)
    _method(tab, "classical_threshold")
    tab._form_binder.write("analyze.nuclear_token", "NIR")
    _name_channels(tab, "NIR", "GFP")
    _choose(tab, "volume")
    assert seen["opts"]["channels"] == 2


def test_the_group_counts_the_seeded_watersheds_cytoplasm_channel(tab, qtbot, tmp_path, monkeypatch):
    """Seeded watershed with cytoplasm RFP and fluorescence channels [GFP]: nuclear, GFP and RFP are three images."""
    seen = _cost_opts(tab, qtbot, tmp_path, monkeypatch)
    _method(tab, "stardist_seeded_watershed_cell")
    tab._form_binder.write("analyze.cytoplasm_token", "RFP")
    tab._form_binder.write("analyze.nuclear_token", "NIR")
    _name_channels(tab, "GFP")
    _choose(tab, "volume")
    assert seen["opts"]["channels"] == 3


def test_a_remote_run_states_no_figures_of_this_computer(tab, qtbot, tmp_path, monkeypatch):
    seen = _cost_opts(tab, qtbot, tmp_path, monkeypatch, remote=True)
    _method(tab, "classical_threshold")
    _choose(tab, "volume")
    assert seen["this_computer"] is False
    tab._remote_cb.setCurrentIndex(tab._remote_cb.findData(None))
    assert seen["this_computer"] is True


def test_the_cost_report_leaves_out_the_worker_line_for_another_computer(monkeypatch):
    from pipeline import parallelism

    monkeypatch.setattr(parallelism, "volume_worker_cap", lambda *a, **k: 1)
    opts = {"segmentation_method": "classical_threshold", "z_volume_method": "linked", "channels": 1}
    _p, local = volume_cost_report(_Probe, opts, available=10**9, cpu_workers=8)
    _p, remote = volume_cost_report(_Probe, opts, available=10**9, cpu_workers=8, this_computer=False)
    assert [line for line in local if line.startswith("Wells in parallel")] == ["Wells in parallel reduced from 8 to 1 to fit memory."]
    assert remote == [line for line in local if not line.startswith("Wells in parallel")]
    assert remote[0] == "Whole volume holds 11 planes per image in memory."


# ── summary and restore ──────────────────────────────────────────────────────

def test_the_folded_summary_with_and_without_a_step(tab, qtbot, tmp_path):
    _land(tab, qtbot, tmp_path)
    _choose(tab, "volume")
    assert tab._z_folded_summary() == "Whole volume (3-D) · 11 planes · Z step not set"
    tab._z_step_um_edit.setText("0.5")
    assert tab._z_folded_summary() == "Whole volume (3-D) · 11 planes · 0.5 µm apart"
    tab._z_range_control.low.setValue(3)
    assert tab._z_folded_summary() == "Whole volume (3-D) · planes 3 to 11 · 0.5 µm apart"


def test_restore_of_3d_on_a_dataset_without_a_scale_shows_linked_with_the_reason(tab, qtbot, tmp_path):
    _land(tab, qtbot, tmp_path)
    _method(tab, "classical_threshold")
    tab._apply_pipeline_info({"execution_options": {"z_handling": "volume", "z_volume_method": "3d"}})
    assert tab._z_handling_combo.currentData() == "volume"
    assert tab._z_volume_method_combo.currentData() == "linked"
    assert tab._z_restore_lbl.text() == ("This run asked for the 3-D watershed. Needs the Z step and pixel size. "
                                         "The plane-by-plane options are shown.")
    assert _z_args(_argv(tab))[-2:] == ["--z_volume_method", "linked"]
    tab._apply_pipeline_info({"execution_options": {"z_handling": "volume", "z_volume_method": "3d", "z_step_um": 0.5,
                                                    "pixel_size_um": 0.325}})
    assert (tab._z_step_um_edit.text(), tab._z_pixel_size_um_edit.text()) == ("0.5", "0.325")
    assert tab._z_volume_method_combo.currentData() == "3d"
    assert tab._z_restore_lbl.text() == ""
    tab._apply_pipeline_info({"execution_options": {"z_handling": "max"}})
    assert (tab._z_step_um_edit.text(), tab._z_pixel_size_um_edit.text(), tab._form_state.z_volume_method) == ("", "", "3d")


def test_restore_does_not_put_the_records_scale_in_the_typed_boxes(tab, qtbot, tmp_path):
    """A sidecar holds the values the run resolved, the record's included; the boxes keep to what a person typed."""
    _recorded(tab, qtbot, tmp_path, step=0.5, pixel=0.325)
    _method(tab, "classical_threshold")
    tab._apply_pipeline_info({"execution_options": {"z_handling": "volume", "z_volume_method": "3d", "z_step_um": 0.5,
                                                    "pixel_size_um": 0.325}})
    assert (tab._z_step_um_edit.text(), tab._z_pixel_size_um_edit.text()) == ("", "")
    assert tab._z_volume_method_combo.currentData() == "3d"
    assert tab._z_restore_lbl.text() == ""
    assert "--z_step_um" not in _argv(tab) and "--pixel_size_um" not in _argv(tab)
    # a value the record does not hold was typed, and comes back typed
    tab._apply_pipeline_info({"execution_options": {"z_handling": "volume", "z_volume_method": "3d", "z_step_um": 0.8,
                                                    "pixel_size_um": 0.325}})
    assert (tab._z_step_um_edit.text(), tab._z_pixel_size_um_edit.text()) == ("0.8", "")


def _restore_with_input(tab, qtbot, root, **opts) -> None:
    """Restore as the app does: the Z settings first, then the input path, whose scan has not answered yet."""
    tab._apply_pipeline_info({"execution_options": {"input_dir": str(root), "z_handling": "volume", **opts}})
    assert tab._z_probe is None, "the scan answered before the test could look at the in-between state"
    qtbot.waitUntil(lambda: tab._z_probe is not None and tab._form_state.z_stacks is not None, timeout=10000)


def test_a_restore_that_sets_the_input_keeps_the_records_scale_out_of_the_boxes(tab, qtbot, tmp_path):
    """The Z settings are applied before the input path, so they meet the previous input's record, or none, first."""
    root = _plate(tmp_path / "rec", {"A01": DEPTH, "A02": DEPTH})
    write_record(root, _z_record(z_planes=DEPTH, z_step_um=0.5, pixel_size_um={"x": 0.325, "y": 0.325}))
    _method(tab, "classical_threshold")
    _restore_with_input(tab, qtbot, root, z_volume_method="3d", z_step_um=0.5, pixel_size_um=0.325)
    assert (tab._z_step_um_edit.text(), tab._z_pixel_size_um_edit.text()) == ("", "")
    assert tab._z_volume_method_combo.currentData() == "3d"
    assert tab._z_restore_lbl.text() == ""
    assert "--z_step_um" not in _argv(tab) and "--pixel_size_um" not in _argv(tab)


def test_a_restore_that_sets_the_input_says_the_reason_of_the_scan_not_of_the_nothing_before_it(tab, qtbot, tmp_path):
    root = _plate(tmp_path / "bare", {"A01": DEPTH, "A02": DEPTH})        # no record: the scale is needed
    _method(tab, "classical_threshold")
    _restore_with_input(tab, qtbot, root, z_volume_method="3d")
    assert tab._z_volume_method_combo.currentData() == "linked"
    assert tab._z_restore_lbl.text() == ("This run asked for the 3-D watershed. Needs the Z step and pixel size. "
                                         "The plane-by-plane options are shown.")


def test_a_restore_that_sets_the_input_drops_the_note_once_the_scan_finds_the_scale(tab, qtbot, tmp_path):
    """Restored against the previous plate (no scale, so noted), then the restored plate's record says it all."""
    bare = _land(tab, qtbot, tmp_path, name="previous")
    root = _plate(tmp_path / "rec", {"A01": DEPTH, "A02": DEPTH})
    write_record(root, _z_record(z_planes=DEPTH, z_step_um=0.5, pixel_size_um={"x": 0.325, "y": 0.325}))
    _method(tab, "classical_threshold")
    tab._apply_pipeline_info({"execution_options": {"input_dir": str(bare), "z_handling": "volume"}})
    tab._apply_pipeline_info({"execution_options": {
        "input_dir": str(root), "z_handling": "volume", "z_volume_method": "3d", "z_step_um": 0.5, "pixel_size_um": 0.325}})
    qtbot.waitUntil(lambda: tab._form_state.z_record is not None, timeout=10000)
    assert (tab._z_step_um_edit.text(), tab._z_pixel_size_um_edit.text()) == ("", "")
    assert tab._z_volume_method_combo.currentData() == "3d"
    assert tab._z_restore_lbl.text() == ""


def test_a_box_touched_after_the_restore_is_left_alone_when_the_scan_answers(tab, qtbot, tmp_path):
    root = _plate(tmp_path / "rec", {"A01": DEPTH, "A02": DEPTH})
    write_record(root, _z_record(z_planes=DEPTH, z_step_um=0.5, pixel_size_um={"x": 0.325, "y": 0.325}))
    _method(tab, "classical_threshold")
    tab._apply_pipeline_info({"execution_options": {
        "input_dir": str(root), "z_handling": "volume", "z_volume_method": "3d", "z_step_um": 0.5, "pixel_size_um": 0.325}})
    tab._z_step_um_edit.setText("0.8")
    qtbot.waitUntil(lambda: tab._z_probe is not None and tab._form_state.z_stacks is not None, timeout=10000)
    assert tab._z_step_um_edit.text() == "0.8"


def _bare_and_recorded(tmp_path):
    root = _plate(tmp_path / "rec", {"A01": DEPTH, "A02": DEPTH})
    write_record(root, _z_record(z_planes=DEPTH, z_step_um=0.5, pixel_size_um={"x": 0.325, "y": 0.325}))
    return root


_RESTORE_3D = {"z_handling": "volume", "z_volume_method": "3d", "smfish_filter_z": "3d"}


def test_a_method_changed_while_the_restores_scan_is_pending_is_not_put_back(tab, qtbot, tmp_path):
    """P1: restore with the input set, change the method row before the scan answers; the scan must leave it as changed."""
    root = _bare_and_recorded(tmp_path)
    _method(tab, "classical_threshold")
    tab._apply_pipeline_info({"execution_options": {"input_dir": str(root), **_RESTORE_3D}})
    assert tab._z_probe is None
    assert tab._form_state.z_volume_method == "3d"
    tab._form_binder.write("analyze.z_volume_method", "linked")
    qtbot.waitUntil(lambda: tab._z_probe is not None and tab._form_state.z_stacks is not None, timeout=10000)
    assert tab._form_state.z_volume_method == "linked"


def _browse(tab, monkeypatch, folder) -> None:
    """The person picks *folder* with Browse (the input field is read-only, so this is the one way they choose one)."""
    from PySide6.QtWidgets import QFileDialog

    monkeypatch.setattr(QFileDialog, "getExistingDirectory", staticmethod(lambda *a, **k: str(folder)))
    tab._browse_input()


def test_a_restore_that_never_scanned_does_not_reach_a_folder_chosen_instead(tab, qtbot, tmp_path, monkeypatch):
    """P2: the restored input is not on this computer, so no scan answers; the person then sets the rows and browses to
    another folder. That folder's scan is not the restore's."""
    root = _bare_and_recorded(tmp_path)
    _method(tab, "classical_threshold")
    tab._apply_pipeline_info({"execution_options": {"input_dir": str(tmp_path / "not_here"), **_RESTORE_3D}})
    assert tab._z_probe is None
    tab._form_binder.write("analyze.z_volume_method", "linked")
    tab._form_binder.write("analyze.smfish_filter_z", "per_plane")
    _browse(tab, monkeypatch, root)
    qtbot.waitUntil(lambda: tab._z_probe is not None and tab._form_state.z_stacks is not None, timeout=10000)
    assert (tab._form_state.z_volume_method, tab._form_state.smfish_filter_z) == ("linked", "per_plane")


def test_a_restore_is_dropped_when_another_folder_is_browsed_even_with_no_setting_touched(tab, qtbot, tmp_path, monkeypatch):
    """P2 with the rows left alone: the person browses to a folder instead of the restore's, and that alone ends the restore."""
    bare = _plate(tmp_path / "bare", {"A01": DEPTH, "A02": DEPTH})        # the 3-D watershed is blocked here
    _method(tab, "classical_threshold")
    tab._apply_pipeline_info({"execution_options": {"input_dir": str(tmp_path / "not_here"), **_RESTORE_3D}})
    assert tab._z_probe is None
    _browse(tab, monkeypatch, bare)
    qtbot.waitUntil(lambda: tab._z_probe is not None and tab._form_state.z_stacks is not None, timeout=10000)
    assert tab._z_restore_lbl.text() == ""


def _handoff(tab, dataset, **execution_options) -> None:
    """Review's hand-off as the app runs it: the sidecar first (its recorded ``input_dir`` may be another computer's), the
    dataset folder written into the input field after."""
    from allwell import AllWellApp
    from tests.test_only_wells_handoff import _shell_with

    AllWellApp._open_dataset_in_analyze(_shell_with(tab), dataset, {"execution_options": execution_options})


def _await_scan(tab, qtbot) -> None:
    qtbot.waitUntil(lambda: tab._z_probe is not None and tab._form_state.z_stacks is not None, timeout=10000)


def test_a_handoff_whose_recorded_folder_is_another_computers_still_keeps_the_scale_out_of_the_boxes(tab, qtbot, tmp_path):
    root = _bare_and_recorded(tmp_path)
    _method(tab, "classical_threshold")
    _handoff(tab, root, input_dir="/nowhere/else/in", z_handling="volume", z_volume_method="3d", z_step_um=0.5,
             pixel_size_um=0.325)
    _await_scan(tab, qtbot)
    assert (tab._z_step_um_edit.text(), tab._z_pixel_size_um_edit.text()) == ("", "")
    assert tab._z_volume_method_combo.currentData() == "3d"
    assert "--z_step_um" not in _argv(tab) and "--pixel_size_um" not in _argv(tab)


_NOTE_3D = ("This run asked for the 3-D watershed and the 3-D smFISH filter. "
            "Needs the Z step and pixel size. The plane-by-plane options are shown.")


def _unreachable_restore(tab, tmp_path):
    """A restore whose input folder is not here (a moved input, an unmounted drive): its scan never answers."""
    _method(tab, "classical_threshold")
    tab._apply_pipeline_info({"execution_options": {"input_dir": str(tmp_path / "moved_away"), **_RESTORE_3D}})
    assert tab._z_probe is None and tab._z_restored is not None


def test_a_no_sidecar_handoff_after_an_unreachable_restore_does_not_re_apply_it(tab, qtbot, tmp_path):
    from allwell import AllWellApp
    from tests.test_only_wells_handoff import _shell_with

    bare = _plate(tmp_path / "bare", {"A01": DEPTH, "A02": DEPTH})
    _unreachable_restore(tab, tmp_path)
    AllWellApp._open_dataset_in_analyze(_shell_with(tab), bare, None)
    _await_scan(tab, qtbot)
    assert tab._z_restore_lbl.text() == ""


def test_selecting_a_job_after_an_unreachable_restore_does_not_re_apply_it(tab, qtbot, tmp_path):
    bare = _plate(tmp_path / "bare", {"A01": DEPTH, "A02": DEPTH})
    _unreachable_restore(tab, tmp_path)
    tab.show_job({"opts": {"raw": str(bare)}})
    _await_scan(tab, qtbot)
    assert tab._z_restore_lbl.text() == ""


def test_the_queued_output_menu_after_an_unreachable_restore_does_not_re_apply_it(tab, qtbot, tmp_path):
    bare = _plate(tmp_path / "bare", {"A01": DEPTH, "A02": DEPTH})
    _unreachable_restore(tab, tmp_path)
    tab.show_input_folder(str(bare))
    _await_scan(tab, qtbot)
    assert tab._z_restore_lbl.text() == ""


def test_editing_a_job_after_an_unreachable_restore_does_not_re_apply_it(tab, qtbot, tmp_path):
    bare = _plate(tmp_path / "bare", {"A01": DEPTH, "A02": DEPTH})
    _unreachable_restore(tab, tmp_path)
    tab.hydrate_options({"raw": str(bare)})
    _await_scan(tab, qtbot)
    assert tab._z_restore_lbl.text() == ""


def test_a_handoff_to_a_dataset_without_a_scale_says_what_it_could_not_keep(tab, qtbot, tmp_path):
    bare = _plate(tmp_path / "bare", {"A01": DEPTH, "A02": DEPTH})
    _method(tab, "classical_threshold")
    _handoff(tab, bare, input_dir=str(bare / "in"), **_RESTORE_3D)
    _await_scan(tab, qtbot)
    assert tab._z_restore_lbl.text() == _NOTE_3D


def test_a_restore_names_no_missing_scale_before_the_scan_has_looked(tab, qtbot, tmp_path):
    """With no scan answered nothing is known to be missing, so the card says nothing yet; the scan's answer then says it."""
    root = _plate(tmp_path / "bare", {"A01": DEPTH, "A02": DEPTH})        # no record: the 3-D options are blocked
    _method(tab, "classical_threshold")
    tab._apply_pipeline_info({"execution_options": {"input_dir": str(root), **_RESTORE_3D}})
    assert tab._z_probe is None
    assert tab._z_notes == [] and tab._z_restore_lbl.text() == ""
    qtbot.waitUntil(lambda: tab._z_probe is not None and tab._form_state.z_stacks is not None, timeout=10000)
    assert tab._z_restore_lbl.text().startswith("This run asked for the 3-D watershed and the 3-D smFISH filter.")


def test_the_remote_argv_keeps_the_four_flags():
    from services.remote_process import _auto_threshold_args_from_argv as _auto_threshold_args

    ns = _auto_threshold_args(["--z_handling", "volume", "--z_volume_method", "linked", "--smfish_filter_z", "per_plane",
                               "--z_step_um", "0.5", "--pixel_size_um", "0.325"])
    assert (ns.z_handling, ns.z_volume_method, ns.smfish_filter_z, ns.z_step_um, ns.pixel_size_um) == (
        "volume", "linked", "per_plane", 0.5, 0.325)


def test_a_flat_plates_argv_is_unchanged(tab, qtbot, tmp_path):
    root = _plate(tmp_path / "flat", {"A01": 1})
    tab._input_edit.setText(str(root))
    qtbot.waitUntil(lambda: tab._form_state.z_stacks == 1, timeout=10000)
    assert all(not a.startswith(("--z_", "--smfish_filter_z", "--pixel_size_um")) for a in _argv(tab))


def test_the_typed_state_imports_no_control_module():
    """``AnalyzeFormState`` answers ``z_3d_blocked`` from ``analyze.z_volume_rule``, below the controls, not from them."""
    import ast

    from tests._repo_scan import parse_source

    imported = set()
    for node in ast.walk(parse_source(Path(__file__).resolve().parents[1] / "analyze" / "form_state.py")):
        if isinstance(node, ast.ImportFrom):
            imported.add(node.module)
            imported.update(f"{node.module}.{a.name}" for a in node.names)
        elif isinstance(node, ast.Import):
            imported.update(a.name for a in node.names)
    assert not {m for m in imported if m and (m.endswith("_controls") or ".form_controls" in m)}, imported


def test_a_restored_focus_cut_must_be_a_finite_number_above_zero():
    """The sidecar spells "unset" as 0.0; ``inf`` is not a cut either (it would reject every field), and a value is kept as given."""
    from analyze.pinfo import _positive_or_none

    assert [_positive_or_none(v) for v in (0.3, "0.5", 0.0, -1, "abc", None, float("inf"), "inf", float("nan"))] == [
        0.3, "0.5", None, None, None, None, None, None, None]
