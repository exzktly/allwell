"""Whether the Tracking figure is laid out as a phone's: the one place the Tracking page reads phone layout.

The renderer takes the answer as an argument and reads no global state, and the controller asks here rather than
reading the mode itself, so the read sits in a ``*_phone.py`` sibling as ``tests/test_phone_mode_stays_in_views.py``
requires of every feature module.
"""
from __future__ import annotations

from core import phone_layout
from review.features.tracking import renderer


def narrow_figure(fig) -> bool:
    """Whether *fig* is drawn as one column of stacked panels. That is a figure narrower than ``renderer.NARROW_IN``
    and every figure in phone layout, which is drawn in the same type as a desk's however wide it is."""
    return phone_layout.is_on() or renderer.is_narrow(fig)
