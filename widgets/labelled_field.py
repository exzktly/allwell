"""A control with its label set outside it: above (the default) or beside.

The design language puts a field's label outside the control, never inside it — not painted into a combo box
("Channel: GFP") and not a bold "Folder:" with a colon. :class:`LabelledField` is the one way to put a label with a
control: a ``QLabel`` in the label role (12 px, the secondary ink, no colon) and the control, as one widget, so a
layout that moves one moves both.

The label is a plain ``QLabel`` carrying ``textRole="label"``, which the application stylesheet styles
(``ui/text_roles.py``); this widget knows no more of the app than that one property. A phone form that wants the
label in a column of its own finds it as the first widget of this widget's box layout, the same place it finds the
caption ``ControlBand.add_scope`` bundles (``widgets/control_band_form.py``).
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from ui import theme


class LabelledField(QWidget):
    """*label* set above *control* (or beside it, with ``above=False``)."""

    def __init__(self, label: str, control: QWidget, parent: QWidget | None = None, *,
                 above: bool = True) -> None:
        super().__init__(parent)
        self._label = QLabel(label, self)
        self._label.setProperty("textRole", "label")
        self._label.setBuddy(control)
        self._control = control
        if above:
            lay = QVBoxLayout(self)
            lay.setSpacing(theme.Spacing.xs)
        else:
            lay = QHBoxLayout(self)
            lay.setSpacing(theme.Spacing.sm)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self._label, 0, Qt.AlignLeft | (Qt.AlignBottom if above else Qt.AlignVCenter))
        lay.addWidget(control, 1)
        self._above = above
        self._beside: tuple | None = None

    def setLabelBeside(self, width: int | None, gap: int = 0) -> None:  # noqa: N802 — Qt naming
        """Set the label beside the control in a column *width* wide, *gap* from it — the Controls sheet's label
        column, so a field of a group reads like every single field of the sheet — or, with ``None``, put it back
        where it was built."""
        lay, lbl = self.layout(), self._label
        if width is None:
            if self._beside is None:
                return
            lo, hi, spacing = self._beside
            self._beside = None
            lay.setDirection(QVBoxLayout.TopToBottom if self._above else QHBoxLayout.LeftToRight)
            lay.setSpacing(spacing)
            lay.setAlignment(lbl, Qt.AlignLeft | (Qt.AlignBottom if self._above else Qt.AlignVCenter))
            lbl.setMinimumWidth(lo)
            lbl.setMaximumWidth(hi)
            return
        if self._beside is None:
            self._beside = (lbl.minimumWidth(), lbl.maximumWidth(), lay.spacing())
        lay.setDirection(QHBoxLayout.LeftToRight)
        lay.setSpacing(gap)
        lay.setAlignment(lbl, Qt.AlignLeft | Qt.AlignVCenter)
        lbl.setFixedWidth(width)

    def labelIsBeside(self) -> bool:  # noqa: N802 — Qt naming
        """Whether the label is beside the control (built so, or set so by :meth:`setLabelBeside`)."""
        return self._beside is not None or not self._above

    def label(self) -> QLabel:
        return self._label

    def control(self) -> QWidget:
        return self._control

    def setLabelText(self, text: str) -> None:  # noqa: N802 — Qt naming
        self._label.setText(text)
