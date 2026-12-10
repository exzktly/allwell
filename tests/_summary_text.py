"""What a summary button reads as one line, for tests written against the one-string form.

A button that summarises a setting keeps its caption and its value apart (``widgets.summary_button``): its own text is
the value, and its host draws the caption. A test that names the whole setting — ``"Fold change: vs DMSO ›"`` — reads
it back through :func:`as_read`, which joins the two fields the producer recorded; for any other button it is the
button's text. It reads the fields, not the text, so a producer that put the caption into the button's text would
fail ``tests/test_a_summary_keeps_its_caption_apart.py`` while passing here.
"""

from __future__ import annotations

from widgets.summary_button import CHEVRON, has_summary, plain_text, summary_of, summary_text


def as_read(widget) -> str:
    """``Caption: value ›`` for a summary button (or a picker round one), else the widget's text."""
    face = widget.faceButton() if callable(getattr(widget, "faceButton", None)) else widget
    if has_summary(face):
        caption, value = summary_of(face)
        return summary_text(caption, value, chevron=plain_text(face.text()).rstrip().endswith(CHEVRON))
    return widget.text()
