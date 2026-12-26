"""The figures this process drew for an agent, so one it names can be saved (``save_plot``).

Dataclass only. Nothing here is written to the dataset, and a figure is forgotten when another dataset is loaded.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

#: How many figures are kept. An agent saves what it just drew; each is two pictures of a few hundred kB.
MAX_FIGURES = 12


@dataclass(frozen=True)
class DrawnFigure:
    """One figure, with what saving it takes.

    ``params`` and ``thresholds`` are the saved-plot record it was drawn from. Without them, or without
    ``draws_the_same``, the figure is saved as its picture.
    """

    #: The tab the plot belongs to: ``Bar Plots``, ``Nanowells``.
    tab: str
    #: For the gallery and the report: 300 dpi, and the same figure as a vector.
    png: bytes
    svg: bytes
    #: What the figure shows, in words that hold without the picture.
    caption: str
    params: dict = field(default_factory=dict)
    thresholds: dict = field(default_factory=dict)
    #: ``(ctx, record) -> ""`` when a replay of *record* is this figure, else the reason it is not.
    draws_the_same: Callable[[object, object], str] | None = None


@dataclass
class AgentState:
    #: ``(data_dir, load_generation)`` the figures were drawn from.
    drawn_from: tuple | None = None
    #: By id, oldest first.
    figures: dict[str, DrawnFigure] = field(default_factory=dict)
    #: What the request being answered changed about which cells count (``_cell_rules.Asked``); ``None`` between requests.
    asked: object = None
