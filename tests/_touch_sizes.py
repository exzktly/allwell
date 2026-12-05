"""Phone layout's touch sizing, applied to a test's own widgets the way ``ui.phone_shell.PhoneShell._restyle`` applies it.

A page measured "on a phone" in a minimal shell was measured at the desk's sizes in a phone-sized frame: no type scale,
no touch unit, so every control was the height and width a mouse gets, and a page that fits at those sizes can run off
the sheet once its controls are the size a thumb gets. Entering phone layout does four things
to the sizes, in this order, and :func:`touch_sizes` does the same four:

1. ``theme.apply_ui_scale(factor)`` — the type tokens at the phone's text scale (``phone_layout.type_scale`` of the
   screen's unit at the default text size, as ``PhoneShell.text_scale`` computes it);
2. ``theme.set_touch_unit(unit)`` — the touch floors (``theme._touch_qss``) at the screen's px per phone point;
3. the application style sheet re-applied with ``theme.qss()``, which carries both;
4. ``ui.phone_shell.rescale_widgets`` over the widgets that already exist — what a widget froze at construction (a
   fixed width, a font it set on itself, its own style sheet's sizes) is brought from the desk's scale to the phone's,
   with the fonts and code-set minimum heights read before the restyle and put back after, as ``_restyle`` does.

Everything is put back when the block ends: the tokens, the touch unit and the application style sheet. The widgets
rescaled are the test's own and are deleted with it, so they are not rescaled back.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager


def touch_factor(width: int, height: int) -> tuple[float, float]:
    """``(unit, text factor)`` phone layout uses on a *width* x *height* screen at the default text size."""
    from core import phone_layout
    from ui import theme

    unit = phone_layout.phone_unit(width, height)
    return unit, phone_layout.type_scale(unit, phone_layout.DEFAULT_TEXT_SIZE, theme.desk_body_size())


@contextmanager
def touch_sizes(qapp, screen, widgets) -> Iterator[float]:
    """Phone layout's touch sizing for the *screen* (a ``QRect``) on *widgets* (the widgets the test built, each
    rescaled once), for the length of the block. Yields the touch unit."""
    from ui import phone_shell, theme

    unit, factor = touch_factor(screen.width(), screen.height())
    prev_scale, prev_unit, prev_sheet = theme.ui_scale(), theme.touch_unit(), qapp.styleSheet()
    own = list(widgets)
    ids = {id(w) for w in own}
    try:
        # Only the test's own fonts are rescaled: any other live widget keeps the font it has.
        fonts = {w: f for w, f in phone_shell.explicit_fonts().items() if id(w) in ids}
        phone_shell.remember_code_minimums()
        theme.apply_ui_scale(factor)
        theme.set_touch_unit(unit)
        qapp.setStyleSheet(theme.qss())
        phone_shell.rescale_widgets(prev_scale, factor, own, fonts)
        phone_shell.restore_code_minimums()
        yield unit
    finally:
        # Back to the desk the way ``_restyle`` goes back: the minimum heights a widget's code set survive the touch
        # floors' leaving.
        phone_shell.remember_code_minimums()
        theme.apply_ui_scale(prev_scale)
        theme.set_touch_unit(prev_unit)
        qapp.setStyleSheet(prev_sheet)
        phone_shell.rescale_widgets(factor, prev_scale, [w for w in own if _alive(w)])
        phone_shell.restore_code_minimums()


def _alive(w) -> bool:
    """Whether *w*'s C++ object still exists: a test may delete a widget it handed in before the block ends."""
    from shiboken6 import isValid

    return isValid(w)
