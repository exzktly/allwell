from __future__ import annotations
import pytest
from tests._analyze_tab import tab  # noqa: F401
from tests.test_zstack_card import DEPTH, _argv, _choose, _land, _plate, _problems, _z_args
from tests.test_zstack_input_probe import _z_record
from tests.test_zstack_volume_card import _method, _recorded
from util.acquisition_record import write_record


def _rec(tmp_path, name="rec"):
    root = _plate(tmp_path / name, {"A01": DEPTH, "A02": DEPTH})
    write_record(root, _z_record(z_planes=DEPTH, z_step_um=0.5, pixel_size_um={"x": 0.325, "y": 0.325}))
    return root


def test_p1_method_changed_between_restore_and_scan(tab, qtbot, tmp_path):
    root = _rec(tmp_path)
    _method(tab, "classical_threshold")
    tab._apply_pipeline_info({"execution_options": {"input_dir": str(root), "z_handling": "volume",
                                                    "z_volume_method": "3d", "z_step_um": 0.5, "pixel_size_um": 0.325}})
    print("pending", tab._z_restored is not None, tab._z_probe)
    tab._form_binder.write("analyze.z_volume_method", "linked")
    qtbot.waitUntil(lambda: tab._z_probe is not None and tab._form_state.z_stacks is not None, timeout=10000)
    print("P1 method after scan:", tab._form_state.z_volume_method, tab._z_volume_method_combo.currentData())


def test_p2_restore_with_missing_input_lingers(tab, qtbot, tmp_path):
    _land(tab, qtbot, tmp_path, name="previous")
    _method(tab, "classical_threshold")
    tab._apply_pipeline_info({"execution_options": {"input_dir": str(tmp_path / "gone"), "z_handling": "volume",
                                                    "z_volume_method": "3d"}})
    print("P2 pending after missing input:", tab._z_restored is not None, "probe", tab._z_probe)
    tab._form_binder.write("analyze.z_volume_method", "linked")
    tab._form_binder.write("analyze.z_handling", "max")
    root = _rec(tmp_path, "later")
    tab._input_edit.setText(str(root))
    qtbot.waitUntil(lambda: tab._z_probe is not None and tab._form_state.z_stacks is not None, timeout=10000)
    print("P2 after a later folder:", tab._form_state.z_handling, tab._form_state.z_volume_method,
          repr(tab._z_restore_lbl.text()))


def test_p3_restore_without_input_path_pinfo_open_sibling(tab, qtbot, tmp_path):
    # input_dir same as the one already scanned
    root = _rec(tmp_path)
    tab._input_edit.setText(str(root))
    qtbot.waitUntil(lambda: tab._z_probe is not None and tab._form_state.z_stacks is not None, timeout=10000)
    _method(tab, "classical_threshold")
    tab._apply_pipeline_info({"execution_options": {"input_dir": str(root), "z_handling": "volume",
                                                    "z_volume_method": "3d", "z_step_um": 0.5, "pixel_size_um": 0.325}})
    print("P3 same input:", tab._z_restored, repr(tab._z_step_um_edit.text()), repr(tab._z_restore_lbl.text()),
          tab._form_state.z_volume_method_shown)


def test_p4_review_handoff_order(tab, qtbot, tmp_path):
    # allwell.py:2121: apply pinfo (recorded input_dir names another machine's path), then setText(dataset_path)
    root = _rec(tmp_path)
    _land(tab, qtbot, tmp_path, name="previous")
    _method(tab, "classical_threshold")
    tab._apply_pipeline_info({"execution_options": {"input_dir": "/nonexistent/elsewhere", "z_handling": "volume",
                                                    "z_volume_method": "3d", "z_step_um": 0.5, "pixel_size_um": 0.325}})
    tab._input_edit.setText(str(root))
    qtbot.waitUntil(lambda: tab._form_state.z_record is not None, timeout=10000)
    print("P4:", repr(tab._z_step_um_edit.text()), repr(tab._z_pixel_size_um_edit.text()), repr(tab._z_restore_lbl.text()),
          tab._form_state.z_volume_method_shown)


def test_p5_one_kept_plane(tab, qtbot, tmp_path):
    try:
        _recorded(tab, qtbot, tmp_path, step=0.5, pixel=0.325, depth=1, z_planes=11, z_import="kept",
                  z_plane_indices_kept=[4])
        print("P5 landed; stacks", tab._form_state.z_stacks)
    except Exception as e:
        import traceback; traceback.print_exc()
        print("P5 raised", type(e), e)
