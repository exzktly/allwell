"""``PhoneShell._give_band_back`` returns the inspector's lent pages even when the band died while the sheet was open."""
from __future__ import annotations

from types import SimpleNamespace

from ui.phone_shell import PhoneShell
from widgets.control_band import ControlBand


class _DeadBand:
    """A band whose C++ object is gone: every call into it raises, as PySide6 does."""

    def __getattr__(self, name):
        def dead(*args):
            raise RuntimeError("Internal C++ object (Band) already deleted.")

        return dead


def _stub(band, inspector):
    return SimpleNamespace(
        _sheet_band=band,
        _sheet=None,
        _chrome=SimpleNamespace(note=lambda **fields: None),
        _wired_inspector=inspector,
    )


def test_the_inspector_gets_its_pages_back_when_the_band_is_gone():
    """When the band died while the sheet was open, ``band.setForm(False)`` raised and one shared ``try`` skipped
    ``giveBackAll``, stranding every lent page in the sheet's form (tracker row V10). Each step is guarded alone now. The
    edit that breaks it: put ``giveBackAll`` back inside the one ``try`` after ``setForm``."""
    gave: list[str] = []
    inspector = SimpleNamespace(giveBackAll=lambda: gave.append("all"))
    shell = _stub(_DeadBand(), inspector)

    PhoneShell._give_band_back(shell)

    assert gave == ["all"]
    assert shell._sheet_band is None


def test_a_live_band_still_goes_through_every_step(qapp, monkeypatch):
    """The same sequence with a living band: the form is undone and its flow spacing restored, the pages go home, the
    band is shown or hidden."""
    steps: list[str] = []
    band = ControlBand()
    monkeypatch.setattr(band, "setForm", lambda on: steps.append(f"form {on}"))
    monkeypatch.setattr(band, "set_flow_spacing", lambda px: steps.append(f"spacing {px}"))
    monkeypatch.setattr(band, "hide", lambda: steps.append("hide"))
    monkeypatch.setattr(band, "show", lambda: steps.append("show"))
    inspector = SimpleNamespace(giveBackAll=lambda: steps.append("home"))

    PhoneShell._give_band_back(_stub(band, inspector))

    assert steps[:3] == ["form False", "spacing -1", "home"] and steps[3] in ("hide", "show")
