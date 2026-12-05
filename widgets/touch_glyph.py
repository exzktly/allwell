"""Mark a button whose face is one glyph — an icon, a ‹, an ×, a swatch, a short word — so phone layout widens it.

Phone layout holds every control to a thumb's size (``ui.theme._touch_qss``). Its height floor applies to every
button, but its width floor cannot: Qt's style sheet turns ``min-width`` into an explicit minimum width on the widget,
which replaces the button's own minimum size hint. A button with a long label could then be squeezed below its text
instead of keeping it, and ``ui.phone_fit``, which decides whether to stack a row from its widgets' minimum widths,
would stop seeing the row overflow. So the width floor applies only to buttons marked here, whose face is narrower
than the floor and stays so: for them the floor is the minimum anyway.

Qt only: no knowledge of the application.
"""

from __future__ import annotations

from typing import TypeVar

from PySide6.QtWidgets import QWidget

#: The dynamic property the touch style sheet selects on (``QToolButton[touchGlyph="true"]``).
GLYPH = "touchGlyph"

_B = TypeVar("_B", bound=QWidget)


def mark(button: _B) -> _B:
    """Mark *button* (or a field one character wide) as one glyph wide, and return it."""
    button.setProperty(GLYPH, True)
    return button
