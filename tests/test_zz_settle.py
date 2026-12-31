import os, pytest
from PySide6.QtWidgets import QWidget, QVBoxLayout
from tests.test_tracking_viewer import _focus, _open, phone, clean_memo
@pytest.mark.parametrize("i", range(60))
def test_loop(i, qtbot, tmp_path, phone):
    ctx, st, _ = _open(qtbot, tmp_path); v = _focus(qtbot, ctx, "A01", 1, frames=12)
    h = QWidget(); qtbot.addWidget(h); l = QVBoxLayout(h); l.setContentsMargins(0,0,0,0); h.resize(432, 818); l.addWidget(v); h.show(); v.show()
    phone.set_on(True); r = []
    for ms in (0, 50, 100, 300, 700):
        qtbot.wait(ms)
        b = v._pop_btn
        r.append((ms, b.isVisibleTo(v), b.width(), b.minimumSizeHint().width(), v._actions.width()))
    with open(os.environ["PROBE_OUT"], "a") as f: print(r, file=f)
