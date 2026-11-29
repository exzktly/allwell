"""The Nanowells page's section controls as specs: the Display page's Plot section (**Show**, **Smoothing**, **Bins**).

Written in the same shape as ``controls.py`` — whose :data:`SPECS` this module's :data:`SECTION_SPECS` joins, and whose
:class:`NanowellStore` reads and writes them through :func:`read` and :func:`write` — and kept apart only to keep each
file inside its line budget. Every control writes ``NanowellState`` through the controller's setter, which saves,
refreshes the page's controls and redraws.
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QLabel, QWidget

from review.features.nanowell import controller as nwc
from review.features.nanowell import distribution_style_compute as dsc
from ui import theme
from ui.controls import spec as k
from ui.controls.build import adopt
from ui.controls.spec import ControlSpec, Option
from widgets.styled_slider import StyledSlider

# ── Plot: how the Distribution view draws its nanowells ──────────────────────

SHOW_TIP = (
    "How each well's nanowells are drawn.\n\n"
    "Auto: dots (a beeswarm) while a column holds four wells or fewer, violins past that, where a slot is too "
    "narrow for readable dots.\n"
    "Beeswarm: always dots, one per nanowell; a crowded slot draws what fits and writes +N under it for the rest.\n"
    "Violin: always a violin per well with a tick at its median (or mean, for a metric averaged per well). No dots "
    "are drawn, so single nanowells cannot be clicked.\n"
    "Histogram: always a histogram per well, mirrored about its slot, with the same tick. Every well's bars sum to 1 "
    "and all wells share one set of bins and one width scale, so widths compare across wells. No dots are drawn.")
BINS_TIP = (
    "How many bins the histograms split the figure's range into. An integer metric (a cell count) bins on whole "
    "numbers, one bin per value when the range fits.")
SMOOTH_TIP = (
    "How smooth the violins are: their kernel bandwidth as a multiple of the automatic one (Scott's rule). 1.00× is "
    "the automatic bandwidth; lower follows the data more closely, higher smooths more. Saved figures state any "
    "setting other than 1.00×.")


def _distribution(s) -> bool:
    return s.st is not None and s.view == "distribution"


def _style_name(s) -> str:
    return dict(dsc.STYLES)[dsc.style_or_default(s.st.dist_style)]


def _smooth_disabled(s) -> str | None:
    return None if dsc.smooths(s.st.dist_style) else f"Show is {_style_name(s)}, which draws no violins."


def _bins_disabled(s) -> str | None:
    return None if dsc.style_or_default(s.st.dist_style) == dsc.HISTOGRAM else (
        f"Show is {_style_name(s)}, which draws no histograms.")


SECTION_SPECS: tuple[ControlSpec, ...] = (
    ControlSpec(id="dist_show", kind=k.SEGMENTED, label="Show", place=k.appearance("Plot"), bind="nanowell.dist_style",
                options=tuple(Option(key, label) for key, label in dsc.STYLES), visible=_distribution,
                tooltip=SHOW_TIP, registry="_nw_dist_style_seg"),
    # A slider, which the specs have no kind for: the page builds it (with its live readout) and ``adopt`` binds it.
    ControlSpec(id="dist_smooth", kind=k.NUMBER, label="Smoothing", place=k.appearance("Plot"),
                bind="nanowell.violin_smooth", minimum=dsc.SMOOTH_MIN, maximum=dsc.SMOOTH_MAX,
                visible=_distribution, disabled=_smooth_disabled, tooltip=SMOOTH_TIP,
                registry="_nw_violin_smooth_slider"),
    ControlSpec(id="dist_bins", kind=k.NUMBER, label="Bins", place=k.appearance("Plot"), bind="nanowell.hist_bins",
                minimum=dsc.BINS_MIN, maximum=dsc.BINS_MAX, visible=_distribution, disabled=_bins_disabled,
                tooltip=BINS_TIP, registry="_nw_hist_bins_spin"),
)


def build_smoothing_row(ctx, section, binder) -> None:
    """The Smoothing slider and its readout as one scope of *section*, the slider bound to its spec."""
    spec = next(s for s in SECTION_SPECS if s.id == "dist_smooth")
    holder = QWidget()
    row = QHBoxLayout(holder)
    row.setContentsMargins(0, 0, 0, 0)
    slider = StyledSlider(Qt.Horizontal, holder)
    slider.setRange(dsc.SMOOTH_MIN, dsc.SMOOTH_MAX)
    slider.setFixedWidth(theme.Metrics.num_field_w_lg)
    slider.setTracking(False)                     # one write on release, not one per pixel of the drag
    readout = QLabel(dsc.smooth_text(dsc.SMOOTH_DEFAULT), holder)
    slider.sliderMoved.connect(lambda value: readout.setText(dsc.smooth_text(value)))     # live while dragging
    row.addWidget(slider)
    row.addWidget(readout)
    group = section.add_scope(spec.label, holder)
    adopt(spec, slider, binder, item=group, registry=ctx.widgets)
    ctx.widgets.register("_nw_violin_smooth_label", readout)

    def follow() -> None:
        readout.setText(dsc.smooth_text(slider.value()))
        readout.setEnabled(slider.isEnabled())
        readout.setToolTip(slider.toolTip())

    binder.after_refresh(follow)


# ── the store's half ─────────────────────────────────────────────────────────

def read(store, path: str) -> Any:
    st = store.st
    if path == "nanowell.dist_style":
        return dsc.style_or_default(st.dist_style)
    if path == "nanowell.violin_smooth":
        return dsc.clamp_smooth(st.violin_smooth)
    if path == "nanowell.hist_bins":
        return dsc.clamp_bins(st.hist_bins)
    raise KeyError(path)


def write(store, path: str, value) -> None:
    ctx = store.ctx
    {
        "nanowell.dist_style": lambda v: nwc.set_dist_style(ctx, v),
        "nanowell.violin_smooth": lambda v: nwc.set_violin_smooth(ctx, v),
        "nanowell.hist_bins": lambda v: nwc.set_hist_bins(ctx, v),
    }[path](value)
