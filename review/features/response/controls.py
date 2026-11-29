"""The Response Curves page's controls as specs (``ui.controls``): X on its Curves page, and the Fit page's Model,
Top, Bottom and Compare EC50 to.

What each control is is written here once; ``tab_view.build_response_tab`` renders the specs into their homes and one
:class:`ui.controls.binding.Binder` keeps them on the state. :class:`ResponseStore` is the only place that knows how a
path maps onto ``ResponseState`` and the controller's setters (which redraw), and the controller, the saved view and
the exports read the same state through it — never a widget.

Still built by hand, because each is filled by shared code outside this feature or is a multi-select the control
specs' ``multi`` kind does not yet express:

* **Channel** and **Property** — this tab's own pair, whose lists are filled by ``channel_state_controller``'s
  ``update_channel_selector`` (its roster names ``_response_ch_cb``) and ``populate_metric_combo``, both shared with
  the other plot tabs and the aggregate Scatter's pickers;
* **Series** and **Timepoints** — checkbox pages (``inspector_pages.open_multi_select``) with an All / None pair, a
  button that reads what it holds, and (Series) the order the user picked in; the ``multi`` kind is a menu reading
  ``n of m`` over an unordered set.
"""

from __future__ import annotations

from typing import Any

from ui.controls import spec as k
from ui.controls.binding import Binder
from ui.controls.spec import ControlSpec, Option

from review.features.response.response_compute import FIT_NONE

#: What the Compare EC50 to list says when nothing is compared.
NO_COMPARE_LABEL = "None"
NO_FIT_REASON = "Choose a fit model first: an EC50 shift compares two fitted curves."
ONE_SERIES_REASON = "Needs at least two series: an EC50 shift compares two curves."
#: The line above the plateau fields (a muted hint label, built by hand beside them).
PLATEAU_HINT = "Leave a plateau blank to fit it."


def _fit_text(value: float | None) -> str:
    """A pinned plateau as its field shows it; ``None`` (free) is an empty field."""
    return "" if value is None else f"{value:g}"


class ResponseStore:
    """The Response Curves page's state as paths."""

    def __init__(self, ctx) -> None:
        self.ctx = ctx

    @property
    def st(self):
        return self.ctx.state.feature_slice("response")

    def x_options(self) -> list[Option]:
        from review.features.response import controller as rc

        variables = rc.numeric_variables(self.ctx)
        if not variables:
            return [Option("", rc.NO_VARIABLE_HINT)]
        return [Option(v.id, rc.x_variable_label(v)) for v in variables]

    def compare_options(self) -> list[Option]:
        offered = list(getattr(self.st, "compare_offered", ()) or ())
        return [Option("", NO_COMPARE_LABEL)] + [Option(sid, label) for label, sid in offered]

    def read(self, path: str) -> Any | None:
        from review.features.response import controller as rc

        st = self.st
        if st is None:
            return None
        if path == "response.x":
            return st.x_variable_id
        if path == "response.fit_model":
            return rc.fit_settings(self.ctx)[0]
        if path in ("response.fit_top", "response.fit_bottom"):
            return _fit_text(getattr(st, path.split(".", 1)[1]))
        if path == "response.compare":
            # A saved reference the figure no longer draws compares nothing, and the list then says None
            # (``controller.response_shifts``): the control and the figure agree.
            chosen = str(st.compare_series_id or "")
            return chosen if chosen in {o.value for o in self.compare_options()} else ""
        raise KeyError(path)

    def write(self, path: str, value) -> None:
        from review.features.response import controller as rc

        ctx = self.ctx
        if path == "response.x":
            st = self.st
            if st is not None:
                st.x_variable_id = str(value or "")
            rc.on_x_variable_changed(ctx)
        elif path == "response.fit_model":
            rc.set_fit_model(ctx, str(value or ""))
        elif path in ("response.fit_top", "response.fit_bottom"):
            rc.set_fit_bound(ctx, "top" if path.endswith("top") else "bottom", str(value or ""))
        elif path == "response.compare":
            rc.set_compare_series(ctx, str(value or ""))
        else:
            raise KeyError(path)


def _x_disabled(s: ResponseStore) -> str | None:
    from review.features.response import controller as rc

    return None if rc.numeric_variables(s.ctx) else rc.NO_VARIABLE_HINT


def _compare_disabled(s: ResponseStore) -> str | None:
    from review.features.response import controller as rc

    if rc.fit_settings(s.ctx)[0] == FIT_NONE:
        return NO_FIT_REASON
    return None if len(s.compare_options()) > 2 else ONE_SERIES_REASON


def fit_model_options() -> tuple[Option, ...]:
    from review.features.response.controller import fit_model_labels

    return tuple(Option(model_id, label) for label, model_id in fit_model_labels())


SPECS: tuple[ControlSpec, ...] = (
    # What the curves run along: the Number variables only (a Text variable has nowhere to sit on a numeric axis).
    ControlSpec(id="x", kind=k.CHOICE, label="X", place=k.data("Curves"), bind="response.x",
                options=lambda s: s.x_options(), disabled=_x_disabled, compact=True, registry="_response_x_cb"),
    ControlSpec(id="fit_model", kind=k.CHOICE, label="Model", place=k.data("Fit"), bind="response.fit_model",
                options=fit_model_options(), compact=True, registry="_response_fit_cb"),
    # A plateau the experiment already knows, shared across every curve on the figure; blank leaves it free. The
    # field's placeholder names it, so no caption sits beside it. ``extra["sample"]`` is the value the spec walk types.
    ControlSpec(id="fit_top", kind=k.TEXT, label="Top", place=k.data("Fit"), bind="response.fit_top",
                placeholder="Top — free", registry="_response_fit_top",
                label_hidden="its placeholder names it: Top — free", extra={"sample": "100"}),
    ControlSpec(id="fit_bottom", kind=k.TEXT, label="Bottom", place=k.data("Fit"), bind="response.fit_bottom",
                placeholder="Bottom — free", registry="_response_fit_bottom",
                label_hidden="its placeholder names it: Bottom — free", extra={"sample": "0"}),
    # Which series every other curve's EC50 is compared with; filled from the curves actually drawn.
    ControlSpec(id="compare", kind=k.CHOICE, label="Compare EC50 to", place=k.data("Fit"), bind="response.compare",
                options=lambda s: s.compare_options(), disabled=_compare_disabled, compact=True,
                tooltip="Report each curve's EC50 as a ratio of this series' EC50 at the same timepoint, with a 95% "
                        "interval",
                registry="_response_compare_cb"),
)


def binder_for(ctx) -> Binder:
    """The page's one binder (``_response_binder``), made on first ask: the tab builder and the Fit popover's builder
    both reach it, and neither is built first by contract."""
    binder = ctx.widgets.get_or_none("_response_binder")
    if binder is None:
        binder = ctx.widgets.register("_response_binder", Binder(ResponseStore(ctx)))
    return binder


def placed(home: str, section: str = "") -> list[ControlSpec]:
    return [s for s in SPECS if s.place.home == home and (not section or s.place.section == section)]
