"""A frame scope's controls as specs: three multi-selects (wells, FOVs, timepoints) and two commands.

One set serves every scope (:class:`~review.core.frame_scope.ScopeSpec`): the Segmentation page's Delete scope and Crop
scope, which the Image Table's own strip shares. The three pickers are the application's ``MultiSelectButton``, bound with
``adopt``; each reads the field's armed set, or, while the field is un-armed, what that field means (the displayed frame's
value for a "this frame" scope, every option for an "all frames" one) without arming anything, and a tick arms that one
field and leaves the other two alone. The two commands, *Use plate selection* and the scope's reset, are action specs.

:class:`ScopeStore` is the only place that knows how a path maps onto the scope's typed state and what a write sets off:
the button's readout at once, the scope's re-derivation (the crop's re-projection) after a burst of ticks has settled,
so ticking eleven wells runs it once.
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QTimer

from core.safe import swallowed
from review.core.frame_scope import (
    ScopeSpec, apply_scope_change, current_frame, read_scope, refresh_scope_button, reset_scope, scope_options,
    write_scope_field,
)
from ui.controls import spec as k
from ui.controls.spec import ControlSpec, Option

#: How long a burst of ticks is allowed to run together before the spec's ``on_change`` fires. A ``MultiSelectButton``
#: emits ``changed`` once per tick, and the crop's on_change re-projects ``Crop_Pass`` over every cached well, redraws the
#: active plot and re-renders the canvas — so ticking eleven wells one at a time ran eleven full recomputes on the UI
#: thread. The state and the button still update on every tick; only the expensive half waits.
COMMIT_DEBOUNCE_MS = 400

#: What each picker is called, as it reads on its face ("2 of 3 timepoints") and on its page.
FIELDS = (("Wells", "wells", "No wells"), ("FOVs", "FOVs", "No FOVs"), ("Timepoints", "timepoints", "No timepoints"))

PLATE_TIP = ("Arm the wells currently selected on the plate. The plate selection "
             "itself is not changed.")


class ScopeStore:
    """*spec*'s three fields as ``scope.0`` .. ``scope.2``, and the two commands the scope's popover raises."""

    def __init__(self, ctx, spec: ScopeSpec, timer_parent) -> None:
        self.ctx, self.spec = ctx, spec
        self.binder = None                      # the binder over this store, set by the view that makes it
        #: Whether a change is waiting for the settle timer; tracked here, not asked of the timer, because the one
        #: moment this has to be right — the panel being destroyed — is the moment the timer is being destroyed too.
        self.pending = False
        self.settle = QTimer(timer_parent)
        self.settle.setSingleShot(True)
        self.settle.setInterval(COMMIT_DEBOUNCE_MS)
        self.settle.timeout.connect(self.apply_now)

    # ── what a field offers and shows ────────────────────────────────────
    def options(self, index: int) -> list[str]:
        """The field's pickable values, read fresh each time (the tab outlives datasets). The displayed frame's own
        value is offered even when the caches have not been rebuilt for it yet."""
        offered = scope_options(self.ctx)[index]
        current = current_frame(self.ctx)[index]
        return [str(o) for o in (offered or ([current] if current else []))]

    def read(self, path: str) -> Any | None:
        index = int(path.rpartition(".")[2])
        armed = read_scope(self.ctx, self.spec)[index]
        offered = self.options(index)
        if armed is None:
            ticked = {str(current_frame(self.ctx)[index])} if self.spec.seed_current_frame else set(offered)
        else:
            ticked = {str(v) for v in armed}
        return [o for o in offered if o in ticked]

    def write(self, path: str, value) -> None:
        index = int(path.rpartition(".")[2])
        write_scope_field(self.ctx, self.spec, index, value, apply=False)
        refresh_scope_button(self.ctx, self.spec)
        if self.spec.on_change is not None:
            self.pending = True
            self.settle.start()

    # ── the expensive half of a commit ───────────────────────────────────
    def apply_now(self) -> None:
        self.pending = False
        apply_scope_change(self.ctx, self.spec)

    def flush(self) -> None:
        """Apply a pending change immediately (the popover is closing)."""
        if self.pending:
            self.settle.stop()
            self.apply_now()

    def flush_on_teardown(self) -> None:
        """Do not let a pending change die with the widget that scheduled it: the state is already written and the button
        already relabelled, so dropping it would leave the row cache projected against a scope the user can see armed.
        The widgets it would refresh may be gone, and the scope's own handling covers that."""
        if not self.pending:
            return
        self.pending = False
        try:
            apply_scope_change(self.ctx, self.spec)
        except Exception:
            swallowed()

    # ── the commands ─────────────────────────────────────────────────────
    def use_plate_selection(self) -> None:
        # Read-only on the app-wide selection: writing it here would leak this tab's scope into every other tab (see the
        # plate-selection note in ARCHITECTURE §15).
        ctx = self.ctx
        chosen = [w for w in ctx.state.selection.selected_wells if w in ctx.state.dataset.well_paths]
        if not chosen:
            ctx.notify.set_status(self.spec.plate_status_empty)
            return
        write_scope_field(ctx, self.spec, 0, chosen, apply=False)
        self.repopulate()
        # This message first, then the re-derivation, so the line the user is left with is the one carrying the numbers
        # ("now excluding N of M"). The button already reads back how many wells were armed.
        ctx.notify.set_status(self.spec.plate_status_ok.format(n=len(chosen)))
        self.settle.stop()
        self.apply_now()

    def reset(self) -> None:
        self.settle.stop()
        self.pending = False
        reset_scope(self.ctx, self.spec)
        self.repopulate()
        self.ctx.notify.set_status(self.spec.reset_status)

    def repopulate(self) -> None:
        """Every picker shows the state as it is now, and the button its readout."""
        if self.binder is not None:
            self.binder.refresh()
        refresh_scope_button(self.ctx, self.spec)

    def press(self, name: str) -> None:
        {"plate": self.use_plate_selection, "reset": self.reset}[name]()


def scope_specs(spec: ScopeSpec) -> tuple[tuple[ControlSpec, ...], ControlSpec, ControlSpec]:
    """``(the three pickers, Use plate selection, the reset)`` of *spec*, ids prefixed by the scope's button key."""
    place = k.data(spec.title)
    pickers = tuple(
        ControlSpec(id=f"{spec.button_key}_{noun}", kind=k.MULTI, label=title, place=place, bind=f"scope.{i}",
                    options=lambda store, i=i: [Option(v, v) for v in store.options(i)],
                    label_hidden="each picker names its own field on its face")
        for i, (title, noun, _empty) in enumerate(FIELDS))
    plate = ControlSpec(id=f"{spec.button_key}_plate", kind=k.ACTION, label="Use plate selection", button=k.DEFAULT,
                        place=place, tooltip=PLATE_TIP, on_press=lambda store: store.press("plate"))
    reset = ControlSpec(id=f"{spec.button_key}_reset", kind=k.ACTION, label=spec.reset_label, button=k.DEFAULT,
                        place=place, tooltip=spec.reset_tooltip, on_press=lambda store: store.press("reset"))
    return pickers, plate, reset
