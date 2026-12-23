import sys, pytest
from datasets.demo_data.catalogue import entry
from pipeline.cli_args import build_parser
from tests._demo_argv import app_argv, handed_off_form
from tests import test_demo_presets as P


def _argv_no_handoff(qtbot, monkeypatch, dataset, before):
    import analyze.run_footer
    from analyze.tab import AnalyzeTab
    monkeypatch.setattr(analyze.run_footer, "load_remotes", lambda: {})
    form = AnalyzeTab(); qtbot.addWidget(form)
    before(form)
    form._input_edit.setText(str(dataset))
    qtbot.waitUntil(lambda: form._z_probe is not None, timeout=10000)
    return P._parsed(app_argv(form, monkeypatch))


def _safe(a,b):
    try:
        return P._same(a,b)
    except ValueError:
        return False


@pytest.mark.parametrize("sid", ["synthetic", "cho", "tubhiswt"])
def test_blind_keys(qtbot, monkeypatch, tmp_path, sid):
    ds = P._dataset(sid, tmp_path / sid)
    want = entry(sid).preset["execution_options"]
    got = _argv_no_handoff(qtbot, monkeypatch, ds, lambda f: (P._dirty(f), P._pick(f._seg_method_cb, 'classical_threshold'), f._set_fluor_rows(['x','y'], smfish=['x'], phase='y')))
    print('\nZZ GOT', sid, {k: got.get(k) for k in want})
    blind = sorted(k for k, v in want.items() if k in got and _safe(got[k], v))
    print("\nZZ BLIND", sid, blind)


@pytest.mark.parametrize("sid", ["synthetic", "cho", "tubhiswt"])
@pytest.mark.parametrize("box", ["_auto_detect_cb", "_add_detected_channels_cb"])
def test_auto_detect(qtbot, monkeypatch, tmp_path, sid, box):
    ds = P._dataset(sid, tmp_path / sid)
    want = entry(sid).preset["execution_options"]
    form = handed_off_form(qtbot, monkeypatch, ds, entry(sid).preset,
                           before=lambda f: getattr(f, box).setChecked(True))
    print("\nZZ BOX after handoff", sid, box, getattr(form, box).isChecked())
    got = P._parsed(app_argv(form, monkeypatch))
    diff = {k: (got[k], v) for k, v in want.items() if not P._same(got[k], v)}
    print("ZZ DIFF", sid, box, diff)
