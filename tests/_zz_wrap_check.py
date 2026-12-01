"""Run the page tour with only the wrapped-buttons check: python run_wrap.py <kind> <screen> <out.json>."""
import sys
sys.path.insert(0, "/home/user/allwell")
from PySide6.QtWidgets import QAbstractButton, QCheckBox, QRadioButton
import tests._layout_checks as lc


def wrapped_buttons(window):
    """Sibling buttons (push and tool buttons, not check boxes, list rows or segments) spread over more than one line."""
    groups = {}
    for w in lc.visible_widgets(window):
        if not isinstance(w, QAbstractButton) or isinstance(w, (QCheckBox, QRadioButton)):
            continue
        if w.property("listRow") or w.objectName().startswith("Segment") or not w.text().strip():
            continue
        groups.setdefault(id(w.parentWidget()), []).append(w)
    out = []
    for buttons in groups.values():
        if len(buttons) < 2:
            continue
        tops = sorted({b.mapTo(window, b.rect().topLeft()).y() for b in buttons})
        lines = []
        for t in tops:
            if not lines or t - lines[-1] > buttons[0].height() // 2:
                lines.append(t)
        if len(lines) > 1:
            texts = sorted((b.mapTo(window, b.rect().topLeft()).y(), b.mapTo(window, b.rect().topLeft()).x(), b.text())
                           for b in buttons)
            out.append(lc.Finding("wrapped buttons", lc._name(buttons[0].parentWidget()),
                                  f"{len(buttons)} buttons on {len(lines)} lines: {[t for _y, _x, t in texts]}"))
    return out


