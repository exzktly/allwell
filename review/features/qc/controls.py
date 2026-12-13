"""The QC debris gate's controls as specs (``ui.controls``), kept on :class:`QcGateStore` by one binder
(``_qc_gate_binder``).

What is a spec here: the four gates' checkboxes (*QC debris gate*, *Exclude fields the run flagged*, *Exclude out-of-focus
cells*, *Exclude cells touching the image border*), the six debris bounds and the focus cut (text fields), and the
*Distribution…* command beside the cut. Each is placed in the panel's own layout by ``tab_view.build_qc_gate_controls``
— the min/max grid, the focus row's flow — and bound there; what the control is (its label, tooltip, width, when it is
greyed and why) is written here once.

How a change reaches the app is unchanged, and it is not a spec's business. A tick applies at once. A typed bound
applies when the user is done with it — Enter, leaving the box, or a pause in typing — never per keystroke
(``tab_view._TYPING_PAUSE_MS``), so a box's text is written to the store as it is typed (``commit="set"``) and *kept
there* (:attr:`QcGateStore.typed`) until the panel applies it; the box keeps showing what was typed while it is being
edited, and what is in force afterwards. The two gate checkboxes that depend on the dataset (*flagged fields*, *out of
focus*) are greyed when ticking them would exclude nothing — unless already ticked, which must stay untickable — and the
store caches that fact (:attr:`can_apply`), because it is measured from the dataset by ``tab_view``'s status refresh and
not by each keystroke's refresh.

What stays hand-built, and why:

* the *Exclude out-of-focus nanowells* switch and its percentage — one pair whose box is also enabled by the row's own
  refresh (``nanowell_focus_view.refresh``, which also owns the row's visibility and sentence), and whose spin box
  refuses an out-of-range percentage out loud on a signal of its own;
* the size classes — rows of a class list the user adds to and removes from (``size_class_view``), a variable number of
  label and bound fields;
* the status sentences under each gate — labels that say what the dataset holds, not controls.
"""

from __future__ import annotations

from collections.abc import Callable

from review.domain.qc_params import _pos, dataset_size_unit, size_unit_reason
from review.features.qc.controller import get_qc_params
from ui import text_roles, theme
from ui.controls import spec as k
from ui.controls.spec import ControlSpec

BINDER = "_qc_gate_binder"

FQ_TOOLTIP = (
    "Drop every cell from a field this dataset's own run flagged on image "
    "quality — focus, saturation, contrast, or measurements that do not look "
    "like the rest of the well.\n"
    "Off by default: the flags are reported either way, and turning this on "
    "changes every number in the app.")
FQ_NOTHING = (
    "Nothing to exclude on this dataset — the line below "
    "says why. Untick it if you do not want it to start excluding "
    "again when the dataset or the gate changes.")

FOCUS_TOOLTIP = (
    "Drop the individual cells whose own outline read as soft, rather than "
    "whole fields.\n"
    "This is what removes a focus gradient across one field or a coverslip "
    "tilt — a field whose overall focus is fine can still have a soft third, "
    "and no whole-field verdict can say so.\n"
    "The cut is absolute, not relative to the field: a score relative to its "
    "own frame cannot see a frame that is uniformly soft, because every cell "
    "in it deviates from its neighbours by nothing.\n"
    "Off by default — turning it on changes every number in the app.")
FOCUS_NOTHING = (
    "Nothing to exclude at this threshold — the line below "
    "says why. Untick it if you do not want it to start "
    "excluding again when the cut moves.")

BORDER_TOOLTIP = (
    "Drop every cell whose outline reaches the edge of the image — the same "
    "rule as MATLAB's imclearborder.\n"
    "A cell the field of view cuts is partial: its area, intensity totals and "
    "shape describe the visible fragment rather than the cell.\n"
    "Independent of the debris gate above. On by default, except for a "
    "nanowell run, where a tile's edge is not a well's edge and the nanowell "
    "measurement assigns cells to wells itself.")

ENABLE_TOOLTIP = (
    "Flag cells outside the size / solidity / circularity bounds as debris "
    "(non-destructive). Applies to the whole dataset; excluded cells show "
    "here and drop out of every plot/stat. Composes with manual deletes.")

CIRC_TIP = (
    "Circularity = 4π·area/perimeter² (1.0 = perfect circle). Min rejects "
    "jagged / non-round debris. Needs circularity in the data — collected "
    "automatically by the current pipeline; datasets processed before that "
    "must be reprocessed (or have shape perimeter present so it can be "
    "derived on load).")
AREA_TIP = "Cell area in pixels; the primary size gate."
#: What the size bound's box says in a whole-volume dataset, where the gate judges each cell's volume
#: (``qc_params.SIZE_COLS``): its unit, and why it is not the footprint.
VOLUME_TIP = (
    "Cell volume in {unit}; the primary size gate in a whole-volume dataset. Debris is judged on how much of a cell "
    "there is, which in 3-D is its volume rather than the footprint it casts on the plane (the footprint stays "
    "available as Area in every plot's property list).")
SOLIDITY_TIP = (
    "Solidity = area / convex-hull area. Low values are ragged or "
    "fragmented objects. There is no upper bound: a perfectly convex cell "
    "is not a defect.")
REGION_TIP = (
    "Reject cells sitting in an over-large bright region (px²) — catches "
    "debris StarDist shattered into many small cells that per-cell size "
    "can't, since each fragment is individually small. There is no lower "
    "bound: a small bright region is just a cell.")
CUT_TIP = (
    "The per-cell focus value below which a cell counts as out of focus. "
    "Seeded from this dataset's own run when it recorded one.\n"
    "Blank means no cut, and nothing here can supply a default: the "
    "number depends mostly on the microscope — the point-spread function, "
    "the pixel size, the nuclear contrast — rather than on the plate. It "
    "is a transition width in pixels, so brightness, cell size and "
    "crowding each move it under 5 %; clipping is the exception, and a "
    "saturated plate reads sharper than it is.\n"
    "Distribution… beside this box draws the selected well's own curve "
    "with a live count of what a cut would keep and drop.")
CURVE_TIP = (
    "Plot the selected well's per-cell focus as a cumulative curve, with "
    "your cut marked and a live count of what it keeps and drops.\n"
    "\n"
    "Pools every field and timepoint in the well, which is the scope the "
    "cut actually applies at — the Image Playground's version measures a "
    "single field of whichever channel is on screen there.")
GATE_OFF = "Turn on the QC debris gate to edit its bounds."

#: The focus cut's box. Narrower than the debris bounds' 80 px because it holds a value under 2 with two or three
#: decimals -- "0.083" -- where an area bound holds five digits. Sized to its content rather than to its neighbours,
#: since it sits on a checkbox's row and a box wider than its text reads as an empty field somebody forgot.
FOCUS_EDIT_W = 64

FLAGS = ("enabled", "exclude_flagged_fields", "exclude_soft_cells", "exclude_border_cells")
BOUNDS = ("min_area", "max_area", "min_solidity", "max_region_area", "min_circularity", "max_circularity")
CUT = "focus_min"


def fmt(v: float | None) -> str:
    return "" if v is None else f"{v:g}"


class QcGateStore:
    """The QC gate's controls as paths (``qc.<field of QCParams>``) over the app's QC parameters."""

    def __init__(self, ctx) -> None:
        self.ctx = ctx
        #: What the panel does with a change: the tab sets these (its closures hold the size-class and nanowell
        #: widgets this store knows nothing about).
        self.apply: Callable[[], None] = lambda: None
        self.show_curve: Callable[[], None] = lambda: None
        #: The text of a bound as it was typed, kept until the box is read back from the state: a box mid-word must not be
        #: rewritten by the refresh another control's change starts, and "0120" typed stays as typed once applied.
        self.typed: dict[str, str] = {}
        #: The bounds typed since the last apply; those the box must go on showing even though the state has not caught up.
        self.editing: set[str] = set()
        #: A tick being applied: the panel reads the new value from here, as the state has not been written yet.
        self._pending: dict[str, bool] = {}
        #: Whether ticking *flagged fields* ("fq") or *out of focus* ("foc") would exclude anything on this dataset.
        self.can_apply = {"fq": True, "foc": True}

    # ── what the panel reads when it applies ───────────────────────────────

    def flag(self, name: str) -> bool:
        return self._pending[name] if name in self._pending else bool(getattr(get_qc_params(self.ctx), name))

    def text(self, name: str) -> str:
        """The text a bound field holds now: as typed, else what is in force."""
        return self.typed[name] if name in self.typed else fmt(getattr(get_qc_params(self.ctx), name))

    def reset(self) -> None:
        """Forget what was typed: the state moved under the panel (a load, a reset) and the boxes show it."""
        self.typed.clear()
        self.editing.clear()

    # ── paths ──────────────────────────────────────────────────────────────

    def read(self, path: str):
        name = path.split(".", 1)[1]
        if name in FLAGS:
            return bool(getattr(get_qc_params(self.ctx), name))
        in_force = getattr(get_qc_params(self.ctx), name)
        typed = self.typed.get(name)
        if typed is not None and (name in self.editing or _pos(typed) == in_force):
            return typed
        return fmt(in_force)

    def write(self, path: str, value) -> None:
        name = path.split(".", 1)[1]
        if name in FLAGS:
            self._pending[name] = bool(value)
            try:
                self.apply()
            finally:
                self._pending.pop(name, None)
            return
        self.typed[name] = str(value or "")
        self.editing.add(name)

    # ── what greys a control ───────────────────────────────────────────────

    def size_unit(self) -> str:
        """The unit the size bound is judged in on this dataset (``px``, ``µm³`` or ``voxels``)."""
        return dataset_size_unit(self.ctx)

    def size_tip(self) -> str:
        """The size bound's tooltip: what it judges here, and — when the bounds in force were set in another unit — why
        they judge nothing yet (:meth:`size_stale_reason`)."""
        unit = self.size_unit()
        tip = AREA_TIP if unit == "px" else VOLUME_TIP.format(unit=unit)
        reason = self.size_stale_reason()
        return f"{reason}\n{tip}" if reason else tip

    def size_stale_reason(self) -> str | None:
        """Why the size bounds in force judge nothing on this dataset, or ``None``: they were typed in another unit than
        its size column. The boxes stay editable — typing a value or clearing one stamps the table's unit
        (``QCParams.restamp_size_unit``) — so this is a sentence for the tooltip and the status line, not a reason to grey."""
        params = get_qc_params(self.ctx)
        if params.min_area is None and params.max_area is None:
            return None
        if params.size_bounds_apply_in(self.size_unit()):
            return None
        return size_unit_reason(params.size_unit or "px")

    def bound_reason(self) -> str | None:
        return None if self.flag("enabled") else GATE_OFF

    def arm_tip(self, which: str, name: str, ok: str, nothing: str) -> str:
        """The tooltip: the ordinary one while ticking excludes something; once it cannot, the sentence that says so —
        here only for a box already ticked, as an unticked one is greyed and carries it as its reason."""
        if self.can_apply[which]:
            return ok
        return nothing if self.flag(name) else ""

    def arm_reason(self, which: str, name: str, nothing: str) -> str | None:
        """Disabled to stop someone **arming** a control that would do nothing — never one already armed, which must stay
        untickable (a ticked, greyed box is a gate on that nobody can turn off)."""
        return nothing if (not self.can_apply[which] and not self.flag(name)) else None


def _bound(name: str, label: str, tip) -> ControlSpec:
    return ControlSpec(
        id=f"qc_{name}", kind=k.TEXT, label=label, place=k.card("QC debris gate"), bind=f"qc.{name}", tooltip=tip,
        placeholder=text_roles.NOT_SET, commit="set", disabled=lambda s: s.bound_reason(),
        label_hidden="a cell of the gate's grid, named by its row (the quantity) and its column (min / max)",
        extra={"fixed_width": theme.Metrics.num_field_w})


def specs() -> tuple[ControlSpec, ...]:
    """The gate's specs (a function: a field's width is read from the theme as the panel is built)."""
    card = k.card("QC debris gate")
    return (
        ControlSpec(id="qc_enabled", kind=k.CHECKBOX, label="QC debris gate", place=card, bind="qc.enabled",
                    tooltip=ENABLE_TOOLTIP),
        ControlSpec(id="qc_flagged_fields", kind=k.CHECKBOX, label="Exclude fields the run flagged", place=card,
                    bind="qc.exclude_flagged_fields",
                    tooltip=lambda s: s.arm_tip("fq", "exclude_flagged_fields", FQ_TOOLTIP, FQ_NOTHING),
                    disabled=lambda s: s.arm_reason("fq", "exclude_flagged_fields", FQ_NOTHING)),
        ControlSpec(id="qc_soft_cells", kind=k.CHECKBOX, label="Exclude out-of-focus cells", place=card,
                    bind="qc.exclude_soft_cells",
                    tooltip=lambda s: s.arm_tip("foc", "exclude_soft_cells", FOCUS_TOOLTIP, FOCUS_NOTHING),
                    disabled=lambda s: s.arm_reason("foc", "exclude_soft_cells", FOCUS_NOTHING)),
        ControlSpec(id="qc_border_cells", kind=k.CHECKBOX, label="Exclude cells touching the image border", place=card,
                    bind="qc.exclude_border_cells", tooltip=BORDER_TOOLTIP),
        _bound("min_area", "Minimum area", lambda s: s.size_tip()),
        _bound("max_area", "Maximum area", lambda s: s.size_tip()),
        _bound("min_solidity", "Minimum solidity", SOLIDITY_TIP),
        _bound("max_region_area", "Maximum region area", REGION_TIP),
        _bound("min_circularity", "Minimum circularity", CIRC_TIP),
        _bound("max_circularity", "Maximum circularity", CIRC_TIP),
        ControlSpec(id="qc_focus_min", kind=k.TEXT, label="Out-of-focus cut", place=card, bind="qc.focus_min",
                    tooltip=CUT_TIP, placeholder=text_roles.NOT_SET, commit="set",
                    label_hidden="the operand of the out-of-focus checkbox beside it, read with it as '… below <cut>'",
                    extra={"fixed_width": FOCUS_EDIT_W}),
        ControlSpec(id="qc_focus_curve", kind=k.ACTION, label="Distribution…", place=card, button=k.DEFAULT,
                    tooltip=CURVE_TIP, on_press=lambda s: s.show_curve()),
    )
