"""The Segmentation tab's frame-scope popover — one builder, two controls.

A drag in Delete mode normally acts on the one frame on screen, and a crop
normally acts on every frame in the dataset. Plate-scale artifacts — a dust
speck at a fixed stage position, a bright corner, a scratch on the plate bottom
— sit in the same image region across many wells, fields and timepoints, and
handling those one frame at a time means repeating an identical gesture hundreds
of times. Equally, a crop that should only clip the two wells whose edge was
imaged badly must not be forced onto the rest of the plate.

Both needs are the same control: three multi-selects (wells, FOVs,
timepoints), each a row that opens its list as a page over the scope's own, a shortcut that arms the current plate selection, and a reset. What
differs between them is carried by the :class:`~review.core.frame_scope.ScopeSpec`
— which typed-state fields to write, what an un-armed field means, and what to
re-derive after a change. The Qt-free half (options, readout, state writes) is
:mod:`review.core.frame_scope`; this module is the widget.
"""

from __future__ import annotations

from PySide6.QtWidgets import QLabel, QWidget

from review.core.frame_scope import ScopeSpec, scope_value
from review.core import inspector_panels
from review.core.inspector_panels import make_spec_panel
from review.core import inspector_pages
from review.features.preview._frame_scope_controls import FIELDS, ScopeStore, scope_specs
from ui.controls.binding import Binder
from ui.controls.build import adopt, render_actions
from widgets.multi_select import MultiSelectButton

# Width the three dropdowns share, so they line up as a column. This is what a
# caption label used to supply as a side effect of its own minimum width; the
# alignment was worth keeping, the caption was not — see below.
_FIELD_W = 190

def build_frame_scope_control(ctx, ctrl: QWidget, spec: ScopeSpec):
    """Build *spec*'s scope row for the Segmentation control band: a page of the inspector, built when the row is pressed and
    deleted when it leaves, holding three pickers and two commands (``_frame_scope_controls``)."""
    pickers, plate_spec, reset_spec = scope_specs(spec)
    btn = make_spec_panel(spec.title, ctrl, lambda panel, lay: build(panel, lay), ctx=ctx, tab="data",
                          summary=lambda: scope_value(ctx, spec))
    btn.setToolTip(spec.tooltip)
    ctx.widgets.register(spec.button_key, btn)
    store = ScopeStore(ctx, spec, btn)
    store.binder = binder = Binder(store)

    def build(panel: QWidget, lay) -> None:
        hint = QLabel(spec.hint, panel)
        hint.setProperty("textRole", "help")
        lay.addWidget(hint)
        # Each dropdown names its own field — "2 of 3 timepoints", "No wells" — so a caption beside it printed the same
        # word twice. That is the pattern every other Timepoint control in Review folded away, and
        # ``test_timepoint_control_folding`` fails on a stranded caption label. The hint above says what the three
        # fields are *for*; the buttons say which is which, in every state including un-armed (the store reads either
        # the displayed frame's value or every option for an un-armed field, so a button reads "1 of 3 timepoints"
        # rather than going blank).
        for picker, (title, noun, empty) in zip(pickers, FIELDS):
            dropdown = MultiSelectButton(panel, noun=noun, empty_text=empty, title=title)
            dropdown.setMinimumWidth(_FIELD_W)
            dropdown.setOpener(_open_page)
            lay.addWidget(dropdown)
            adopt(picker, dropdown, binder)
        plate_btn, reset_btn = render_actions([plate_spec, reset_spec], binder)
        lay.addWidget(plate_btn)
        lay.addWidget(reset_btn)
        store.repopulate()

    def _open_page(dropdown: MultiSelectButton) -> None:
        # The list is a page of the inspector, over this scope's own page: the one way to pick several in Review, and
        # nothing opens on top of it.
        inspector_pages.open_multi_select(
            ctx, dropdown, key=f"{spec.button_key}/{dropdown.title()}", title=dropdown.title(),
            items=dropdown.items(), checked=dropdown.checkedData(),
            on_change=dropdown.applyChecked, tab="data")

    # Leaving the page is the user saying they are done ticking, so the pending re-derivation runs then rather than
    # waiting out its timer; and it must not die with the widget that scheduled it.
    btn.destroyed.connect(lambda *_a: store.flush_on_teardown())
    inspector_panels.on_close(btn, store.flush)
    return btn
