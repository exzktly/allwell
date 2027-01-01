"""Cell-gating threshold values — typed state (A8 teardown, R6).

The per-channel **FluorGating** inclusion thresholds and **ThreshFracOn**
fraction-on cutoffs used to live *on Qt widgets*: the Cell Gating tab stashed
``{channel_key → QLineEdit}`` maps on the god-object and every consumer — the
core channel layer (``get_all_fluor_gates`` / ``get_thresh_frac_on``), the CDF
plot, persistence, saved-plots capture — read values via ``edit.text()``.

This slice makes the *values* typed state and demotes the widgets to an
input/view:

- every path that changes an edit's text funnels through the two
  ``editingFinished`` handlers or the persistence loader, and each of those now
  writes this slice (see ``cell_gating.controller._cell_gating_sync_gate_state``);
- the accessors read this slice, so gate values exist independent of whether
  the (lazily-built) Cell Gating tab exists;
- persistence serialises this slice, not widget text.

Keys are the Cell Gating row keys: bare fluor-channel names (``"gfp"``) and
full ratio keys (``"ratio:<name>"``). An absent key means the default
(FluorGating 0.0 = gate off; ThreshFracOn 50.0 for a readout channel and 0.0 for
the nuclear one; ThreshCountOn -1.0) — encoded in the accessors, not here.
``own_cutoffs`` keeps "never set" distinguishable from "set to the default value".

This is a **core** slice (a field on ``AppState``), like ``QcState``: the gate
values feed the core channel/threshold layer consumed by every plot, stat, and
export, regardless of which UI features are enabled.

Qt-free: stdlib only.
"""

from __future__ import annotations

from dataclasses import dataclass, field, fields

from review.domain.thread_scoped import ThreadScoped


@dataclass
class CellGatingState(ThreadScoped):
    """Per-channel gating values + scatter-gate config keyed by Cell Gating row.

    ``fluor_gates`` — FluorGating inclusion thresholds (0.0 = gate off).
    ``thresh_frac_on`` — ThreshFracOn fraction-on cutoffs (default 50.0).
    ``thresh_count_on`` — ThreshCountOn cutoffs for the integer *count* metrics
      (smFISH spot tallies), default -1.0 so every cell including the zero-count
      ones is in the ON population. Separate from ``thresh_frac_on`` because the
      two answer questions on different scales: "how bright before a cell is ON"
      (an intensity in the hundreds) against "how many spots before a cell is ON"
      (an integer, a handful per cell). One value cannot serve both, and the
      intensity cutoff sits above the whole range a tally can occupy.

    ``thresh_spots3d_on`` — the same for the 3-D spot count a whole-volume run writes beside the voxel count, default -1.0.
      Its own row because a cell's voxels and the spots they form are tallies of different things: neither is judged against
      the other's cutoff.

    Scatter-gate configuration (Epic-cellgating — persisted config that used to
    live as loose ``app._scatter_gates`` / ``app._cell_gating_*`` god-object
    attributes, read via ``ctx.runtime`` stamps):

    ``scatter_gates`` — the rectangular gates drawn on the Scatter Plot, each a
      ``{x0,y0,x1,y1,x_col,y_col,name,...}`` dict. Geometry only; persisted.
    ``use_scatter_gates`` — inclusion mode: the selected gate(s) define the
      Included population instead of the per-channel FluorGating floors.
    ``use_scatter_thresh`` — thresholding mode: gate membership defines the
      fraction-on ("on") population instead of the ThreshFracOn cutoff.
    ``gating_choices`` / ``thresh_choices`` — each layer's own gate selection, a
      set of gate names, or ``None`` ⇒ "all gates" (auto-includes gates drawn
      later). An explicit (possibly empty) set selects exactly those names.
    """

    fluor_gates: dict[str, float] = field(default_factory=dict)
    thresh_frac_on: dict[str, float] = field(default_factory=dict)
    #: The channels of ``thresh_frac_on`` whose cutoff was set in this window, or that the file names as set to the value they start
    #: at. The Cell Gating page writes every channel's starting value into ``thresh_frac_on`` when it is built, so this is what tells a
    #: cutoff set to that value from none.
    own_cutoffs: set[str] = field(default_factory=set)
    thresh_count_on: dict[str, float] = field(default_factory=dict)
    thresh_spots3d_on: dict[str, float] = field(default_factory=dict)
    scatter_gates: list[dict] = field(default_factory=list)
    use_scatter_gates: bool = False
    use_scatter_thresh: bool = False
    gating_choices: set[str] | None = None
    thresh_choices: set[str] | None = None
    #: The fields of view every calculation is restricted to — FOV labels as
    #: the dataset spells them — or ``None`` for every field. Projected onto
    #: the row cache as ``FOV_Pass`` by ``review.data.fov_selection``, so it
    #: composes with the gates above rather than replacing them; persisted in
    #: the ``cell_gating`` block as ``fov_selection``.
    fov_selection: set[str] | None = None
    #: The configuration the last gating pass applied (``GatingWorker``), as the
    #: keyword arguments of ``gating_compute.apply_fluor_gating``; ``None`` until a
    #: pass has run on this dataset. The row cache is bounded, so a well can be
    #: evicted after the pass wrote its inclusion columns and read again from
    #: disk — the gating projector re-applies exactly this to it, which is what
    #: keeps a reloaded well from silently counting every cell. A snapshot rather
    #: than the live settings, so a reloaded well agrees with the wells the pass
    #: wrote even while an edit's own pass is still pending.
    applied_gating: dict | None = None
    #: The ``cell_gating`` block of the dataset's ``pipeline_info.json`` as Review last read or wrote it (``{}`` when
    #: the sidecar had none); ``None`` until a load has read it. A save compares the file with it, because an
    #: Analyze run that finished without handing the dataset to Review (an error, a Suspend, a run on another pane)
    #: rewrites that block under Review, and the slice then holds values the run has replaced.
    sidecar_seen: dict | None = None
    #: The dataset has had a ``pipeline_info.json`` since it was opened, so one that is not there now is missing.
    sidecar_present: bool = False
    #: A save did not land, so the slice holds changes the file does not
    #: (``core/cell_gating_controller.save_to_pipeline_info``); the next save that lands clears it.
    unsaved: bool = False
    #: The drawn gates of the dataset's file that a restored saved plot took out of the window. The next save keeps them
    #: (``core/cell_gating_controller.set_own_gates_aside``).
    own_gates_aside: list[dict] = field(default_factory=list)
    #: A status message to show after every gating pass that ends, because the pass's own status lines
    #: ("Applying cell gating", "Cell gating applied.") would otherwise replace it within a second. Set when a save is
    #: refused because the sidecar changed under Review; re-posted by the pass's finish / failure handlers until the
    #: next save that lands, or a dataset reset, clears it.
    notice_after_pass: str | None = None
    #: What the load that started the running pass had to report (the line it left on the status bar), for the pass to
    #: say when it ends: its own status lines replace the load's. Posted once, by that pass or by the one that cancelled
    #: it; cleared by a dataset reset.
    load_notice: str | None = None
    #: What a restored saved plot said of gates it left out, for the running pass to say after the load's line. A later
    #: restore replaces it; posted once, and cleared by a dataset reset.
    restore_notice: str | None = None
    #: A pass has been started and has not ended, so a line on the status bar now is one it will replace.
    pass_pending: bool = False
    #: Whether an intensity channel with no stored ON cutoff is cut at its starting value
    #: (``gating_state.default_thresh_frac_on``). ``False`` cuts it nowhere: every included cell counts toward its mean and
    #: its fraction and events are undefined. Never in the sidecar. Set for the replay of a
    #: saved plot whose record says so (``core/cell_gating_controller.restore_gating_block``), which is an agent's of the time
    #: when it drew without the starting value.
    starting_cutoffs: bool = True


#: Every field: an export run draws with the values it was started with.
CellGatingState.THREAD_SCOPED = frozenset(f.name for f in fields(CellGatingState))
