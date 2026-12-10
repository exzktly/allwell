"""Image Table's builder shelf draws no box inside the page's card (design tracker P5).

Design rule 5: a card has a hairline, nothing else draws a box. The shelf nested boxes four deep — the page's card,
a boxed Rows panel, a boxed channel row, and the row's buttons — so its sections are now stretches of the card under
a hairline, and a channel nested under a root is a row of a list.

Measured in pixels, the way the menu-arrow check measures (CLAUDE.md §7.12): each frame between a visible control
and the shelf is drawn, its edges switched off with a local sheet, and drawn again. A frame whose left *and* right
edges both change drew a box; a hairline along one side does not count. The tokens a user drags are controls, and a
control has an edge, so those are named below with the reason.
"""

from __future__ import annotations

import pytest

# A frame here is a control the user presses or drags, not a container, so its edge is a control's edge.
CONTROL_FRAMES = {
    "ITBChip": "a channel or Fixed token in the tray, which the user drags onto an axis",
    "ITBRoot": "an axis root (Well, Timepoint, FOV), which the user drags between Rows, Columns and Fixed",
    "Stepper": "the up and down halves of a number field's stepper, part of the field itself",
}


@pytest.fixture
def shelf(qtbot, monkeypatch):
    from PySide6.QtWidgets import QApplication, QWidget

    from review.features.image_browser.image_table import builder_view as B
    from review.features.image_browser.image_table import tab_view
    from review.features.image_browser.image_table.state import ChannelSpec
    from tests._minimal_shell import minimal_shell
    from ui import theme

    # Channels in the tray, so its chips are controls the walk starts from.
    monkeypatch.setattr(B, "_base_channels", lambda ctx: ["DAPI", "GFP"])
    ctx, window = minimal_shell(qtbot)
    host = QWidget()
    window.setCentralWidget(host)
    tab_view.build_image_table_tab(ctx, host)
    spec = B.builder_spec(ctx)
    spec.rows.root = "well"
    spec.rows.channels = [ChannelSpec(channel=c) for c in ("DAPI", "GFP")]
    spec.cols.root = "timepoint"
    B.builder_refresh(ctx)
    QApplication.instance().setStyleSheet(theme.qss())
    window.resize(1000, 900)
    window.show()
    QApplication.processEvents()
    root = ctx.widgets.get("_image_table_rows_zone").parentWidget()
    while root.objectName() != "ITBShelf":
        root = root.parentWidget()
    return root


def _draws_a_box(frame) -> bool:
    from PySide6.QtWidgets import QApplication

    w, h = frame.width(), frame.height()
    if w < 8 or h < 8:
        return False
    before = frame.grab().toImage()
    own = frame.styleSheet()
    # Only the colour: the edge keeps its width, so nothing inside the frame moves and a frame with no edge
    # draws identically both times.
    frame.setStyleSheet(f"#{frame.objectName()} {{ border-color: transparent; }}")
    QApplication.processEvents()
    after = frame.grab().toImage()
    frame.setStyleSheet(own)
    rows = range(h // 4, 3 * h // 4)

    def changed(x: int) -> bool:
        # A quarter, not a half: a dashed edge is drawn on about half its length.
        return sum(before.pixel(x, y) != after.pixel(x, y) for y in rows) > len(rows) // 4

    return changed(0) and changed(w - 1)


def test_no_frame_between_a_control_and_the_page_card_draws_a_box(shelf):
    from PySide6.QtWidgets import QAbstractButton, QAbstractSpinBox, QComboBox, QFrame, QLineEdit

    controls = [w for kind in (QAbstractButton, QComboBox, QLineEdit, QAbstractSpinBox)
                for w in shelf.findChildren(kind) if w.isVisible()]
    assert len(controls) > 10, "the shelf was not populated"
    boxed: dict[str, str] = {}
    measured: set[int] = set()
    for control in controls:
        anc = control.parentWidget()
        while anc is not None and anc is not shelf:
            if (isinstance(anc, QFrame) and id(anc) not in measured
                    and anc.objectName() not in CONTROL_FRAMES):
                measured.add(id(anc))
                if _draws_a_box(anc):
                    boxed[anc.objectName() or type(anc).__name__] = control.text() if hasattr(
                        control, "text") else type(control).__name__
            anc = anc.parentWidget()
    assert not boxed, f"frames inside the shelf that draw a box (frame: a control inside it): {boxed}"


def test_the_control_frames_roster_names_frames_the_shelf_builds():
    """Each exemption names a frame the shelf really builds, so a renamed token is not exempted by a stale row."""
    from pathlib import Path

    src = Path("review/features/image_browser/image_table/builder_view.py").read_text(encoding="utf-8")
    src += Path("widgets/stepper.py").read_text(encoding="utf-8")
    for name in CONTROL_FRAMES:
        assert f'setObjectName("{name}")' in src, name
