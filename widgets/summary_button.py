"""A button that summarises a setting: its caption and its current value, kept as two fields.

A band button that opens a page of options, or a picker's face, shows what a setting is now: *Statistics* is
*SEM · per well*, *Timepoints* is *all 1*. The design language draws that as a caption above the control and the value
inside it, on the desk band, and as a list row (caption left, value right) on an inspector page or the phone's Controls
sheet. Every one of those hosts needs the caption and the value apart.

:func:`set_summary` records them on the button as two Qt properties, and every host reads them back with
:func:`summary_of` rather than splitting the button's text at ``": "``. The text was the only place the two were kept
before, so each host parsed it, and a caption or value holding ``": "`` itself (a gate named ``Ratio: A/B``) split in
the wrong place.

The button's own text is its value alone (its caption when it has no one value), and its accessible name the whole
``Caption: value``. ``summary_of`` falls back to splitting the text for a button no producer has given a summary.

No All-Well coupling — a plain reusable widget helper (belongs in ``widgets/``).
"""

from __future__ import annotations

from PySide6.QtWidgets import QAbstractButton

#: What ends the text of a button that opens a page.
CHEVRON = "›"
#: The Qt properties the two fields are kept in.
CAPTION_PROPERTY = "summaryCaption"
VALUE_PROPERTY = "summaryValue"


def literal_ampersands(text: str) -> str:
    """*text* as a button's text that draws every ``&`` in it. A button reads a lone ``&`` as the mark of its shortcut
    letter — drops it, underlines the next letter and binds Alt+that letter — so a name the user typed (a gate
    ``A&B``, a tool ``Validate & Repair``) is doubled before it goes into one."""
    return (text or "").replace("&", "&&")


def plain_text(text: str) -> str:
    """A button's *text* as it reads: a doubled ``&`` single again, a lone one (a shortcut mark) dropped."""
    return (text or "").replace("&&", "\0").replace("&", "").replace("\0", "&")


def summary_text(caption: str, value: str, *, chevron: bool = True) -> str:
    """The one-line form of a summary, ``Caption: value ›`` (``Caption ›`` with no value), without the chevron when
    *chevron* is false (a picker, whose face draws its own arrow)."""
    head = f"{caption}: {value}" if value else caption
    return f"{head} {CHEVRON}" if chevron else head


def button_text(caption: str, value: str, *, chevron: bool = True) -> str:
    """What a summary button itself reads: its value (``SEM · per well ›``), or its caption when it has no one value
    (``Fit ›``). The caption is drawn apart by its host: above the button on the band, in a label column on a page."""
    head = value or caption
    return f"{head} {CHEVRON}" if chevron else head


def set_summary(button: QAbstractButton, caption: str, value: str, *, chevron: bool = True) -> None:
    """Give *button* its *caption* and current *value* (``""`` when it has no one value): the two as properties, which
    hosts read back with :func:`summary_of`, the value as the button's text (:func:`button_text`), and the whole
    ``Caption: value`` as its accessible name, so a screen reader still hears what the setting is."""
    caption, value = str(caption or "").strip(), str(value or "").strip()
    button.setProperty(CAPTION_PROPERTY, caption)
    button.setProperty(VALUE_PROPERTY, value)
    button.setAccessibleName(summary_text(caption, value, chevron=False))
    text = literal_ampersands(button_text(caption, value, chevron=chevron))
    if button.text() != text:
        button.setText(text)
    else:
        button.update()


def has_summary(button: QAbstractButton) -> bool:
    """Whether a producer gave *button* its caption and value (:func:`set_summary`)."""
    return button.property(CAPTION_PROPERTY) is not None


def split_summary_text(text: str) -> tuple[str, str]:
    """``("Fold change", "vs DMSO")`` for ``"Fold change: vs DMSO ›"``, ``("Fit", "")`` for ``"Fit ›"``: the reading of
    a button no producer gave a summary. A literal ampersand, which a button's text doubles, is single again."""
    plain = plain_text(text).strip()
    if plain.endswith(CHEVRON):
        plain = plain[: -len(CHEVRON)].rstrip()
    caption, sep, value = plain.partition(": ")
    return (caption.strip(), value.strip()) if sep else (plain, "")


def summary_of(button: QAbstractButton) -> tuple[str, str]:
    """``(caption, value)`` *button* summarises: the two fields :func:`set_summary` recorded, else its text split."""
    if has_summary(button):
        return str(button.property(CAPTION_PROPERTY)), str(button.property(VALUE_PROPERTY) or "")
    return split_summary_text(button.text())
