"""The Nanowells page's *Group by* combo and *Decorate* popover: the sample-variable controls every plot has.

The Nanowells page is an Analysis page, not a Plotting leaf, so it never shows the plotting band — and the band is
where *Group by* and *Decorate* live. The page already pooled through the band's setting
(``controller.page_groups`` reads ``plot_members.plot_replicate_sets``), so a *Group by* chosen on Bar Plots
regrouped this page with nothing here saying so or offering to change it, and *Colour by* / *Split by* had no
route to its figures at all.

**The same settings, not a second copy.** Each control writes the ``PlotState`` field the band's twin writes,
through the same ``group_by_controller`` setters, and is filled by the same ``fill_*`` functions — so the two
surfaces list the same variables, fall back the same way when one is deleted, and can never hold different
answers. *Group by* is cross-tab by design (every plot pools through one seam); a page with a grouping of its own
would be a figure that disagreed with the Bar tab's about what a group is.

Both are hidden until the plate has a variable, as on the band: a control whose only option is the status quo is
not a control. *Decorate* shows only on the views that draw it (``controller.DECORATED_VIEWS``).
"""

from __future__ import annotations

from types import SimpleNamespace

from core.safe import swallow
from review.features.nanowell import controller as nwc
from widgets.labeled_combo import unlabelled

_GROUP_BY_TIP = ("Pool the page's wells by a sample variable (Home → Sample Map → Variables) instead of by your "
                 "replicate sets: one group per value.\nThe same setting as Group by on the Plotting tabs — changing "
                 "it here changes every plot.")
_DECORATE_TIP = "Color and split the Distribution view by a sample variable"

#: What the page's *Colour by* calls "do not colour by a variable": its dots go back to the occupancy colours, not to
#: the plate colours the band's combo names.
NO_COLOUR_LABEL = "Occupancy"


def build_variable_controls(ctx, band) -> SimpleNamespace:
    """Add *Group by* to *band*'s scope zone and *Decorate ▾* to its actions; return the refresh hook.

    ``refresh(view)`` refills every combo from the state and shows each control where it does something; the
    page's ``refresh_controls`` calls it, so a change made on the plotting band is on these combos the next time
    the page draws.
    """
    from review.core import decoration_specs, inspector_panels
    from ui.controls.binding import Binder

    reg = ctx.widgets
    group_cb = reg.register("_nw_groupby_cb", unlabelled("Group by"))
    group_cb.setToolTip(_GROUP_BY_TIP)
    group_cb.currentIndexChanged.connect(lambda _i: on_group_by(ctx, group_cb.currentData() or ""))
    group_grp = reg.register("_nw_groupby_grp", band.add_scope("Group by", group_cb))
    group_grp.setVisible(False)

    from review.core.group_by_controller import decoration_summary

    # *Colour by*, *Split by* and *Then by* are specs on a binder of their own (``review/core/decoration_specs.py``),
    # whose choice goes through ``on_decoration``; the page is built for the inspector each time the row opens.
    binder = reg.register("_nw_decoration_binder", Binder(decoration_specs.DecorationStore(
        ctx, lambda field, variable_id: on_decoration(ctx, field, variable_id))))
    button = decoration_specs.make_row(
        ctx, band, binder, title="Colour & split", note_name="_nw_decorate_note", colour_label=NO_COLOUR_LABEL,
        summary=lambda: decoration_summary(ctx), tooltip=_DECORATE_TIP)
    reg.register("_nw_decorate_btn", button)
    band.add_action(button)
    button.setVisible(False)

    def refresh(view: str) -> None:
        from review.core.group_by_controller import fill_group_by_combo

        has_variables = fill_group_by_combo(ctx, group_cb)
        decoration_specs.settle(ctx)
        binder.refresh()
        group_grp.setVisible(has_variables and view != "qc")     # QC reads every well of the plate, ungrouped
        # Listed on every view that draws through the decoration seam, with or
        # without variables: with none, its page says so and where to define them.
        button.setVisible(view in nwc.DECORATED_VIEWS)
        inspector_panels.refresh(button)

    return SimpleNamespace(group_by=group_cb, group=group_grp, decorate=button, refresh=refresh,
                           signalling=(group_cb,))


def on_group_by(ctx, variable_id: str) -> None:
    """Apply *Group by* from the page: the shared setting, then the page — which may now draw other wells.

    The band's combo is refilled too, so the Plotting tabs show the grouping in force rather than the one chosen
    there last. ``nw_on_selection_changed`` rather than a bare redraw: a grouping can bring wells onto the page
    whose tables have not been read, and that handler reads them.
    """
    from review.core.group_by_controller import refresh_group_by_combo, set_group_by_variable

    with swallow("apply Group by from the Nanowells page"):
        set_group_by_variable(ctx, variable_id)
        refresh_group_by_combo(ctx)
        nwc.nw_on_selection_changed(ctx)


def on_decoration(ctx, field: str, variable_id: str) -> None:
    """Apply *Colour by*, *Split by* or *Then by* from the page: the shared setting, the band's combos, the page."""
    from review.core.group_by_controller import refresh_decoration_combos, set_decoration_variable

    with swallow("apply a decoration from the Nanowells page"):
        set_decoration_variable(ctx, field, variable_id)
        refresh_decoration_combos(ctx)
        nwc.redraw(ctx)                  # refreshes the page's controls first: *Then by* follows *Split by*
