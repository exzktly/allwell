"""Quick Replicates as specs (``ui.controls``): *Group along*, *Replicates per group*, *Order* and the button that
applies them.

The three settings are the Groups tab's session scratch (``ctx.runtime.groups.pair_dir`` / ``.iter_order`` /
``.rep_size``), which :func:`controller.rep_quick_pairs` reads; the controls write it as they change, so Apply reads the
state and never a widget. The button is the page's one primary command, built as a spec so it carries its kind.
"""

from __future__ import annotations

from review.domain.plate_layout import PLATE_COLS
from ui.controls import spec as k
from ui.controls.spec import ControlSpec, Option

SIZE_TIP = ("How many consecutive wells form one replicate group (2 = pairs, 3 = triplicates, …). A partial "
            "trailing run becomes a smaller group.")
_SECTION = k.card("Quick replicates")


class GroupsStore:
    """The Quick Replicates settings, on the Groups tab's runtime scratch (a field never set reads as its default)."""

    def __init__(self, ctx) -> None:
        self.ctx = ctx

    def read(self, path: str):
        grp = self.ctx.runtime.groups
        if path == "groups.pair_dir":
            return grp.pair_dir or "row"
        if path == "groups.iter_order":
            return grp.iter_order or "row"
        if path == "groups.rep_size":
            return int(grp.rep_size or 2)
        raise KeyError(path)

    def write(self, path: str, value) -> None:
        grp = self.ctx.runtime.groups
        if path == "groups.pair_dir":
            grp.pair_dir = value
        elif path == "groups.iter_order":
            grp.iter_order = value
        elif path == "groups.rep_size":
            grp.rep_size = int(value)
        else:
            raise KeyError(path)


def _apply(store: GroupsStore) -> None:
    from review.features.home.groups.controller import rep_quick_pairs

    rep_quick_pairs(store.ctx)


SPECS: tuple[ControlSpec, ...] = (
    ControlSpec(id="pair_dir", kind=k.CHOICE, label="Group along", place=_SECTION, bind="groups.pair_dir",
                options=(Option("row", "Rows (A01+A02)"), Option("col", "Columns (A01+B01)")),
                registry="_rep_quick_pair_dir_var"),
    ControlSpec(id="rep_size", kind=k.NUMBER, label="Replicates per group", place=_SECTION, bind="groups.rep_size",
                minimum=1, maximum=len(PLATE_COLS), tooltip=SIZE_TIP, registry="_rep_quick_size_var"),
    ControlSpec(id="iter_order", kind=k.CHOICE, label="Order", place=_SECTION, bind="groups.iter_order",
                options=(Option("row", "Across rows"), Option("col", "Down columns")),
                registry="_rep_quick_iter_order_var"),
    ControlSpec(id="apply", kind=k.ACTION, label="Apply quick replicates", place=_SECTION, button=k.PRIMARY,
                on_press=_apply, registry="_rep_quick_apply"),
)
