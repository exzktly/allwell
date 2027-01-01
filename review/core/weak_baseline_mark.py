"""How a figure marks a fold change whose baseline is smaller than its own SEM (``domain/baseline_reliability``).

One marker everywhere, ``†``: after the name under a bar or a column, after a curve's name in the key and beside its
last point. The sentence that explains it is the figure's footer, in the same line of text the observations footer
uses, so the panels are moved clear of it and a saved or exported figure carries it.
"""

from __future__ import annotations

from review.domain.baseline_reliability import MARK, NOTE
from review.domain.numeric import is_number
from ui import theme


def marked(name: str, weak: bool) -> str:
    """*name*, with the marker after its first line when *weak* (the second line of a bar's name is its control)."""
    if not weak:
        return name
    first, *rest = str(name).split("\n")
    return "\n".join([f"{first} {MARK}".strip(), *rest])


def marked_names(ax, names, weak) -> list[str]:
    """The tick names of one panel, those of its *weak* columns marked (and the panel remembered for the footer)."""
    weak = list(weak) or [False] * len(names)
    ax._aw_weak_baseline = any(weak)
    return [marked(name, flag) for name, flag in zip(names, weak)]


def marked_bar_names(ax, names, items, panel: int) -> list[str]:
    """:func:`marked_names` for the ``BarItem``s of one panel (mean, fraction, events): a bar with no value is not marked."""
    return marked_names(ax, names, [bool(it.weak[panel]) and is_number((it.mean, it.frac, it.n_above)[panel])
                                    for it in items])


def mark_point(ax, x: float, y: float, color) -> None:
    """The marker beside a drawn point, in the ink of what it belongs to."""
    ax._aw_weak_baseline = True

    text = ax.annotate(MARK, (x, y), xytext=(4, 2), textcoords="offset points", ha="left", va="bottom",
                       fontsize=theme.PlotType.body, color=color, zorder=6, annotation_clip=False)
    text.set_in_layout(False)


def note_weak_baselines(fig) -> None:
    """Put the sentence under whatever footer *fig* already has, when a panel drew a mark since the last call.

    Called once per draw, after the observations footer is written. Each panel's own record of having drawn a mark is
    spent here, so the sentence and the marks cannot disagree, and a redraw without one does not inherit it."""
    # heavy: would load PySide6, matplotlib, matplotlib.backends
    from review.core.observation_band import FOOTER_GID, write_footer
    from review.core.plot_style import tokens_for

    weak = [ax for ax in getattr(fig, "axes", ()) if getattr(ax, "_aw_weak_baseline", False)]
    for ax in weak:
        ax._aw_weak_baseline = False
    if not weak:
        return
    footers = [t for t in fig.texts if t.get_gid() == FOOTER_GID]
    lines = [t.get_text() for t in footers if t.get_text()]
    for text in footers:
        text.remove()
    write_footer(fig, "\n".join([*lines, NOTE]), tokens_for(fig.axes[0])[2] if fig.axes else None)
