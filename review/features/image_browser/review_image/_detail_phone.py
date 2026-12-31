"""What phone layout changes about the clicked cell's Detail tab: no right-click to speak of, and no Review CSV page."""

from __future__ import annotations

from core import phone_layout


def on_phone() -> bool:
    """Whether phone layout is on."""
    return phone_layout.is_on()


def follow(owner, fn) -> None:
    """Call ``fn(on)`` whenever phone layout turns on or off, for as long as *owner* lives."""
    phone_layout.follow(owner, fn)
