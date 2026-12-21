"""The inspector card's two settings as specs (``ui.controls``): *Channel*, the channel its triplet shows, and *Show
neighbours*, the wireframes of the cells round it on the surface.

Both take effect at once, so the store's ``write`` hands each to the card, which reads the cell again or redraws it
(``CellInspectorCard.channel_chosen`` / ``neighbours_chosen``). The channel's entries are the open dataset's channels
as the card last listed them (``cell_crop.popup_channels``, refreshed each time a cell is shown).

Not specs: the turn buttons, *Back*, the track steps and *Save to Saved Plots* / *Show in Scatter Plot*, which are commands
of the card rather than settings."""

from __future__ import annotations

from typing import Any

from ui.controls import spec as k
from ui.controls.spec import ControlSpec, Option, Placement

CHANNEL = "Channel"
SHOW_NEIGHBOURS = "Show neighbours"
CHANNEL_TIP = "The channel the three plane views show."
NEIGHBOURS_TIP = "Draw the cells next to this one as wireframes round its surface."


class InspectorStore:
    """The card's settings as paths, over ``ctx.state.cell_inspector``; a write goes to the card."""

    def __init__(self, card) -> None:
        self.card = card
        #: The channels the Channel pop-up offers now (the card fills it before each cell is shown).
        self.channels: list[str] = []

    @property
    def st(self):
        return self.card.st

    def read(self, path: str) -> Any:
        if path == "cell_inspector.channel":
            return self.st.channel
        if path == "cell_inspector.show_neighbours":
            return bool(self.st.show_neighbours)
        raise KeyError(path)

    def write(self, path: str, value: Any) -> None:
        if path == "cell_inspector.channel":
            self.card.channel_chosen(str(value or ""))
        elif path == "cell_inspector.show_neighbours":
            self.card.neighbours_chosen(bool(value))
        else:
            raise KeyError(path)


#: The card is the inspector's Detail tab, so its settings are rows of that page.
_ON_THE_CARD = Placement(k.DETAIL, "Inspector")


def _channels(store: InspectorStore) -> list[Option]:
    return [Option(c, c) for c in store.channels]


SPECS: tuple[ControlSpec, ...] = (
    ControlSpec(id="channel", kind=k.CHOICE, label=CHANNEL, place=_ON_THE_CARD, bind="cell_inspector.channel",
                options=_channels, tooltip=CHANNEL_TIP),
    ControlSpec(id="show_neighbours", kind=k.SWITCH, label=SHOW_NEIGHBOURS, place=_ON_THE_CARD,
                bind="cell_inspector.show_neighbours", tooltip=NEIGHBOURS_TIP),
)
