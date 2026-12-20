"""Cell Browser left-sidebar: the filter builder (criteria + timepoint/FOV).

Criteria rows are ``(property, min, max)`` over any measured property; the
timepoint/FOV pickers are multi-select menus (mirroring the scatter tab). The
**Apply** button runs ``controller.apply_filters``.
"""

from __future__ import annotations

from util.fov import sort_key as fov_sort_key
from review.data.data_loading import get_rows

from PySide6.QtWidgets import (
    QComboBox, QHBoxLayout, QLabel, QLineEdit, QScrollArea, QVBoxLayout, QWidget,
)

from core.safe import swallowed
from review.features.image_browser.cell_browser import controller as ctl
from review.domain.ratio_models import is_ratio_key
from review.features.image_browser.cell_browser.collect import (
    cell_browser_source_wells,
    dataset_columns,
    field_columns,
    page_properties,
    sort_field_options,
)
from review.features.image_browser.cell_browser.sort_view import (
    build_cell_browser_sort_section,
    cell_browser_sort_refresh,
)
from ui import metrics, theme
from ui import buttons

# Pixel geometry for this module's controls. Named rather than written
# inline so the number is stated once and a reader can see what it sizes
# (ARCHITECTURE §8: never hardcode a pixel size at a call site).
#: The min / max bound fields hold this many digits' width (their placeholders, "min" and "max", are narrower).
_BOUND_CHARS = 4
_RM_W = 24


class _SourceCombo(QComboBox):
    """The Source menu, rebuilt by ``core/cell_sets`` whenever a set changes.

    Registered under one of ``cell_sets.REFRESH_KEYS``, so a set saved, renamed
    or deleted elsewhere reaches the menu at once: a renamed set stays chosen
    under its new name, and a deleted one falls back to Criteria; when a gallery
    was generated it re-collects, rather than going on showing a set that is gone,
    and with nothing generated the fallback is not an unasked Generate.
    """

    def __init__(self, ctx, parent: QWidget) -> None:
        super().__init__(parent)
        self._ctx = ctx

    def refresh(self) -> None:
        _refresh_source_items(self._ctx)


def build_cell_browser_sidebar(ctx, parent: QWidget) -> None:
    lay = parent.layout()
    if lay is None:
        lay = QVBoxLayout(parent)
        parent.setLayout(lay)
    lay.setContentsMargins(theme.Spacing.sm, theme.Spacing.sm, theme.Spacing.sm, theme.Spacing.sm)
    lay.setSpacing(theme.Spacing.xs)

    from review.core.ui_helpers import build_section_header
    lay.addWidget(build_section_header(parent, "Cell filters"))

    # ── source: criteria, the scatter gates, or a set of saved cells ─────────
    # A menu rather than the "From scatter gate" checkbox it replaces: a ticked
    # box greyed the criteria out and stayed ticked across tabs and datasets,
    # so the editor below it looked broken. A chosen source reads as one.
    src_row = QWidget(parent)
    srl = QHBoxLayout(src_row)
    srl.setContentsMargins(0, 0, 0, 0)
    src_lbl = QLabel("Source", src_row)
    src_lbl.setProperty("textRole", "help")
    srl.addWidget(src_lbl)
    source_cb = _SourceCombo(ctx, src_row)
    source_cb.setToolTip(
        "Criteria: the cells matching the filters below.\n"
        "Scatter gates: exactly the cells inside the gate(s) drawn on the Scatter "
        "Plot — best with Scatter + Cell Browser in Split View, where resizing a gate "
        "updates this gallery live.\n"
        "Saved cells: the cells of a set saved with a lasso on Spatial or Multivariate.")
    srl.addWidget(source_cb, 1)
    lay.addWidget(src_row)
    ctx.runtime.cell_browser.source_cb = source_cb
    ctx.widgets.register("_cell_browser_source_cb", source_cb)
    _refresh_source_items(ctx)
    source_cb.currentIndexChanged.connect(lambda _i: _on_source_changed(ctx))

    # Which gate(s) to source from — several may be drawn. ``None`` ⇒ all.
    ctx.runtime.cell_browser.gate_choices = None
    gate_pick_row = QWidget(parent)
    gpl = QHBoxLayout(gate_pick_row)
    gpl.setContentsMargins(theme.Spacing.lg, 0, 0, 0)
    gate_pick_btn = buttons.default("Gate", gate_pick_row)
    gate_pick_btn.setToolTip("Choose which scatter gate(s) define the cells.")
    gate_pick_btn.clicked.connect(lambda _=False: _open_gate_select(ctx))
    gpl.addWidget(gate_pick_btn)
    gate_pick_lbl = QLabel("(all)", gate_pick_row)
    gate_pick_lbl.setProperty("textRole", "help")
    gpl.addWidget(gate_pick_lbl)
    gpl.addStretch(1)
    lay.addWidget(gate_pick_row)
    ctx.runtime.cell_browser.gate_pick_row = gate_pick_row
    ctx.runtime.cell_browser.gate_pick_btn = gate_pick_btn
    ctx.runtime.cell_browser.gate_pick_label = gate_pick_lbl

    # Clarify how the gate composes with the other filters while it's active.
    gate_hint = QLabel(
        "Cells inside the selected gate, from the wells the gate was drawn on. "
        "Timepoints / FOVs below narrow further (optional).", parent)
    gate_hint.setProperty("textRole", "help")
    gate_hint.setWordWrap(True)
    lay.addWidget(gate_hint)
    ctx.runtime.cell_browser.gate_hint = gate_hint

    gate_pick_row.setVisible(False)
    gate_hint.setVisible(False)

    # ── criteria rows (scrollable, capped so it never balloons) ──────────────
    rows_scroll = QScrollArea(parent)
    rows_scroll.setWidgetResizable(True)
    rows_scroll.setFrameShape(QScrollArea.NoFrame)
    rows_scroll.setMaximumHeight(theme.Metrics.scroll_max_h)
    rows_host = QWidget()
    rows_lay = QVBoxLayout(rows_host)
    rows_lay.setContentsMargins(0, 0, 0, 0)
    rows_lay.setSpacing(theme.Spacing.xs)
    rows_lay.addStretch(1)
    rows_scroll.setWidget(rows_host)
    lay.addWidget(rows_scroll)
    ctx.runtime.cell_browser.criteria_host = rows_lay
    ctx.runtime.cell_browser.criteria_rows_host = rows_host
    ctx.runtime.cell_browser.criteria_rows = []

    add_btn = buttons.default("Add criterion", parent)
    add_btn.clicked.connect(lambda _=False: _add_row(ctx))
    lay.addWidget(add_btn)
    ctx.runtime.cell_browser.add_criterion_btn = add_btn

    # Why the criteria editor above is greyed out. "From scatter gate" is a
    # sticky choice — it survives tab switches and dataset loads — so without
    # this line a user who ticked it earlier meets a permanently dead
    # "Add criterion" button with nothing on screen explaining it.
    criteria_off_hint = QLabel(
        "Criteria apply only when the source is “Criteria”.", parent)
    criteria_off_hint.setProperty("textRole", "help")
    criteria_off_hint.setWordWrap(True)
    criteria_off_hint.setVisible(False)
    lay.addWidget(criteria_off_hint)
    ctx.runtime.cell_browser.criteria_off_hint = criteria_off_hint

    # ── timepoint / FOV multi-select ─────────────────────────────────────────
    ctx.runtime.cell_browser.tp_selections = {}
    ctx.runtime.cell_browser.fov_selections = {}

    tp_row = QWidget(parent)
    trl = QHBoxLayout(tp_row)
    trl.setContentsMargins(0, 0, 0, 0)
    tp_btn = buttons.default("Timepoints", tp_row)
    tp_btn.clicked.connect(lambda _=False: _open_multiselect(
        ctx, tp_btn, ctx.runtime.cell_browser.tp_selections, ctx.runtime.cell_browser.tp_label))
    trl.addWidget(tp_btn)
    tp_lbl = QLabel("(all)", tp_row)
    tp_lbl.setProperty("textRole", "help")
    trl.addWidget(tp_lbl)
    trl.addStretch(1)
    lay.addWidget(tp_row)
    ctx.runtime.cell_browser.tp_button = tp_btn
    ctx.runtime.cell_browser.tp_label = tp_lbl

    fov_row = QWidget(parent)
    frl = QHBoxLayout(fov_row)
    frl.setContentsMargins(0, 0, 0, 0)
    fov_btn = buttons.default("FOVs", fov_row)
    fov_btn.clicked.connect(lambda _=False: _open_multiselect(
        ctx, fov_btn, ctx.runtime.cell_browser.fov_selections, ctx.runtime.cell_browser.fov_label))
    frl.addWidget(fov_btn)
    fov_lbl = QLabel("(all)", fov_row)
    fov_lbl.setProperty("textRole", "help")
    frl.addWidget(fov_lbl)
    frl.addStretch(1)
    lay.addWidget(fov_row)
    ctx.runtime.cell_browser.fov_button = fov_btn
    ctx.runtime.cell_browser.fov_label = fov_lbl

    # ── sort builder (well / timepoint / metric, asc/desc) ───────────────────
    build_cell_browser_sort_section(ctx, lay)

    # No "Apply filters" button here: every Cell Browser control (filters +
    # display) now defers to the single top-bar **Generate** button
    # (tab_view.build_cell_browser_tab), so a second trigger is redundant.

    # N1: let the scatter gating module drive a live re-collect when a gate is
    # drawn / edited / cleared (only acts in gate mode + when this tab is
    # visible — see controller.cell_browser_sync_scatter_gates).
    # Generate's empty-gallery hint names a criterion's absent column (Q195); the controller cannot import this module.
    ctx.runtime.cell_browser.absent_column_sentences = absent_column_sentences

    ctx.runtime.cell_browser.gates_changed_cb = (
        lambda _app=ctx: (_refresh_gate_choices(_app),
                          ctl.cell_browser_sync_scatter_gates(_app)))

    # Pin all content to the top; the capped criteria/sort scrolls absorb their
    # own overflow, and this trailing stretch takes any remaining slack so nothing
    # balloons (the frame itself is stretch 0 — the main plate owns the rail slack).
    lay.addStretch(1)

    cell_browser_sidebar_refresh(ctx)


def _refresh_source_items(ctx) -> None:
    """Rebuild the Source menu: Criteria, Scatter gates, then each saved set.

    Keeps the current choice. A chosen set renamed since keeps being chosen
    under its new name (``cell_sets`` renames the set the gallery shows along
    with it); one that no longer exists falls back to Criteria, which
    re-collects only when a gallery was generated (the gallery would otherwise go on showing the set that is gone).
    """
    from review.core.cell_sets import find, sets

    cb = getattr(ctx.runtime.cell_browser, "source_cb", None)
    if cb is None:
        return
    current = cb.currentData() or "criteria"
    browsing = getattr(getattr(ctx.state, "cell_sets", None), "browsing", None)
    if current.startswith("set:") and find(ctx, current[len("set:"):]) is None and browsing:
        current = f"set:{browsing}"
        st = getattr(ctx.runtime.cell_browser, "state", None)
        if st is not None:
            st.saved_cells = browsing
    blocked = cb.blockSignals(True)
    try:
        cb.clear()
        cb.addItem("Criteria", "criteria")
        cb.addItem("Scatter gates", "gates")
        for s in sets(ctx):
            cb.addItem(f"Saved cells: {s.name}", f"set:{s.name}")
        idx = cb.findData(current)
        cb.setCurrentIndex(idx if idx >= 0 else 0)
    finally:
        cb.blockSignals(blocked)
    if cb.findData(current) < 0:
        # The chosen set is gone. Re-collect only when a gallery is showing (it would otherwise go on showing the set
        # that is gone); with nothing generated, a fallback must not be an unasked Generate.
        st = getattr(ctx.runtime.cell_browser, "state", None)
        if st is not None and st.generated:
            _on_source_changed(ctx)
        else:
            _set_criteria_enabled(ctx, True)


def reset_for_dataset(ctx) -> None:
    """The Cell Browser's ``on_dataset_loaded`` hook: the gallery's reset (``controller.reset_for_dataset``), then the
    sidebar's (:func:`reset_sidebar_for_dataset`). Here rather than in the controller because this module imports the
    controller, so the controller could reach this one only through a function-local import."""
    ctl.reset_for_dataset(ctx)
    if getattr(ctx.runtime.cell_browser, "state", None) is not None:
        reset_sidebar_for_dataset(ctx)


def apply_for_selection(ctx) -> None:
    """The Split View re-collect on a well-selection change (``registry._sel_cell_browser``).

    The rows are checked first (``criteria_view.refresh_rows``, user ruling Q191): a criterion or sort key on a column
    no loaded well has, or a ratio no longer defined, is removed and said, rather than applied to values that are all
    missing, which empties the gallery with nothing to say why.
    """
    said = refresh_rows(ctx, say=False)
    ctl.apply_filters(ctx, live_sync=True)
    if said:                                # after the re-collect, whose empty-gallery hint would replace it
        ctl._set_status(ctx, " ".join(said))


def reset_sidebar_for_dataset(ctx) -> None:
    """A dataset was loaded: the filters described the previous one, so start them afresh.

    Source goes back to Criteria (signals blocked, so nothing is generated), the criteria rows and the sort rows are
    removed, silently (user rulings Q185, Q189: a row's column and bounds named the old dataset's properties, and
    re-targeting it to the new dataset's first property would keep its bounds on a different measurement), and the gate
    picker is hidden. A sidebar not built has nothing to reset.
    """
    cb = ctx.runtime.cell_browser
    if getattr(cb, "source_cb", None) is not None:
        blocked = cb.source_cb.blockSignals(True)
        try:
            cb.source_cb.setCurrentIndex(max(0, cb.source_cb.findData("criteria")))
        finally:
            cb.source_cb.blockSignals(blocked)
    for entry in list(cb.criteria_rows or []):
        _remove_row(ctx, entry)
    for entry in list(cb.sort_rows or []):
        _remove_row(ctx, entry, "sort_rows")
    cb.kept_fields = {}
    _set_criteria_enabled(ctx, True)
    for w in (getattr(cb, "gate_pick_row", None), getattr(cb, "gate_hint", None)):
        if w is not None:
            w.setVisible(False)


def _remove_row(ctx, entry, rows_name: str = "criteria_rows") -> None:
    """Take one criteria row (``(combo, lo, hi)``) or sort row (``(combo, direction)``, *rows_name* ``"sort_rows"``)
    out of its list and the layout."""
    rows = getattr(ctx.runtime.cell_browser, rows_name)
    if rows is not None and entry in rows:
        rows.remove(entry)
    row = entry[0].parentWidget()
    if row is not None:
        row.setParent(None)
        row.deleteLater()


def _on_source_changed(ctx) -> None:
    """Switch the gallery's source. Criteria keeps the editor; the scatter gates
    reveal the gate picker; a saved set needs neither. Re-collects immediately."""
    cb = ctx.runtime.cell_browser
    data = str(cb.source_cb.currentData() or "criteria") if cb.source_cb is not None else "criteria"
    gates = data == "gates"
    _set_criteria_enabled(ctx, data == "criteria")
    for w in (cb.gate_pick_row, cb.gate_hint):
        if w is not None:
            w.setVisible(gates)
    if gates:
        _refresh_gate_choices(ctx)
    ctl.apply_filters(ctx)


def _on_gate_mode_toggled(ctx, on: bool) -> None:
    """Choose the scatter gates (``on``) or Criteria as the source."""
    cb = getattr(ctx.runtime.cell_browser, "source_cb", None)
    if cb is not None:
        cb.setCurrentIndex(max(0, cb.findData("gates" if on else "criteria")))


def _set_criteria_enabled(ctx, on: bool) -> None:
    """Enable/disable the criteria editor (rows + add button), and show the
    reason while it is off."""
    host = getattr(ctx.runtime.cell_browser, "criteria_rows_host", None)
    if host is not None:
        host.setEnabled(on)
    btn = getattr(ctx.runtime.cell_browser, "add_criterion_btn", None)
    if btn is not None:
        btn.setEnabled(on)
    hint = getattr(ctx.runtime.cell_browser, "criteria_off_hint", None)
    if hint is not None:
        hint.setVisible(not on)


def _gate_names(ctx) -> list:
    """Names of the gates currently drawn on the scatter (in draw order)."""
    out = []
    for g in ctx.state.cell_gating.scatter_gates or []:
        nm = str(g.get("name") or "").strip()
        if nm:
            out.append(nm)
    return out


def _refresh_gate_choices(ctx) -> None:
    """Drop any chosen gate names that no longer exist; update the picker label."""
    names = set(_gate_names(ctx))
    chosen = getattr(ctx.runtime.cell_browser, "gate_choices", None)
    if isinstance(chosen, set):
        pruned = chosen & names
        # Collapse "everything selected" back to None (= all, auto-includes new).
        ctx.runtime.cell_browser.gate_choices = None if pruned == names else pruned
    _refresh_gate_pick_label(ctx)


def _refresh_gate_pick_label(ctx) -> None:
    lbl = getattr(ctx.runtime.cell_browser, "gate_pick_label", None)
    if lbl is None:
        return
    chosen = getattr(ctx.runtime.cell_browser, "gate_choices", None)
    total = len(_gate_names(ctx))
    if chosen is None:
        lbl.setText(f"(all {total})" if total else "(none drawn)")
    else:
        lbl.setText(f"({len(chosen)}/{total})")


def _open_gate_select(ctx) -> None:
    """The drawn gates as a multi-select page of the inspector; a ``None``
    selection means all. Applied as a box is ticked."""
    from review.core.inspector_pages import open_multi_select

    btn = getattr(ctx.runtime.cell_browser, "gate_pick_btn", None)
    if btn is None:
        return
    names = _gate_names(ctx)
    if not names:
        return
    chosen = getattr(ctx.runtime.cell_browser, "gate_choices", None)

    def _apply(picked_list: list) -> None:
        picked = set(picked_list)
        # All picked (or none) ⇒ None (= all gates, auto-includes new ones).
        ctx.runtime.cell_browser.gate_choices = None if picked == set(names) or not picked else picked
        _refresh_gate_pick_label(ctx)
        ctl.apply_filters(ctx)

    open_multi_select(ctx, btn, key="cell_browser/gates", title="Gates", items=list(names),
                      checked=list(names) if chosen is None else [n for n in names if n in chosen],
                      on_change=_apply, empty_text="No gates are drawn.")


def _add_row(ctx, column: str = "") -> None:
    rows_lay = getattr(ctx.runtime.cell_browser, "criteria_host", None)
    if rows_lay is None:
        return
    row = QWidget()
    rl = QHBoxLayout(row)
    rl.setContentsMargins(0, 0, 0, 0)
    rl.setSpacing(theme.Spacing.xs)
    combo = QComboBox(row)
    for col, label in page_properties(ctx):
        combo.addItem(label, userData=col)
    if column:
        idx = combo.findData(column)
        if idx >= 0:
            combo.setCurrentIndex(idx)
    combo.setMinimumWidth(theme.Metrics.combo_min_w_sm)
    lo = QLineEdit(row); lo.setPlaceholderText("min"); metrics.hold_chars_width(lo, _BOUND_CHARS)
    hi = QLineEdit(row); hi.setPlaceholderText("max"); metrics.hold_chars_width(hi, _BOUND_CHARS)
    rm = buttons.icon_button("x", "Remove this criterion", row)
    rm.setFixedWidth(_RM_W)
    rl.addWidget(combo, 1)
    rl.addWidget(lo)
    rl.addWidget(hi)
    rl.addWidget(rm)
    # insert before the trailing stretch
    rows_lay.insertWidget(rows_lay.count() - 1, row)
    entry = (combo, lo, hi)
    ctx.runtime.cell_browser.criteria_rows.append(entry)

    def _remove(_=False) -> None:
        try:
            ctx.runtime.cell_browser.criteria_rows.remove(entry)
        except ValueError:
            swallowed()
        row.deleteLater()
    rm.clicked.connect(_remove)


def _open_multiselect(ctx, btn, selections: dict, label) -> None:
    """Show *selections* (str → bool) as a multi-select page of the inspector;
    update *label* as boxes are ticked."""
    from review.core.inspector_pages import open_multi_select

    order = sorted(selections.keys(), key=_sort_key)

    def _apply(picked_list: list) -> None:
        picked = set(picked_list)
        for key in list(selections):
            selections[key] = key in picked
        _refresh_multiselect_label(selections, label)

    title = (btn.text() or "Choose").split(":")[0].replace("▾", "").strip() or "Choose"
    open_multi_select(ctx, btn, key=f"cell_browser/{title.lower()}", title=title, items=order,
                      checked=[k for k in order if selections[k]], on_change=_apply)


def _refresh_multiselect_label(selections: dict, label) -> None:
    n = sum(1 for v in selections.values() if v)
    total = len(selections)
    label.setText("(all)" if n == total else f"({n}/{total})")


def _sort_key(s: str):
    # Both call sites feed numeric-ish tokens (timepoint keys "24"/"1.5", FOV
    # tokens); the shared FOV key orders bare numbers identically and also reads
    # a prefixed FOV ("f10") numerically instead of lexicographically.
    return fov_sort_key(s)


def refresh_rows(ctx, *, say: bool = True) -> list[str]:
    """Remove the criteria and sort rows whose column is gone, rebuild every row's menu, and say what was removed.

    Called by the sidebar refresh (page shown) and before a Split View re-collect (``controller.apply_filters`` with
    ``live_sync``), so a selection change there never applies a criterion on a column that no longer exists.

    A row's field is **gone** (user rulings Q187, Q189, Q190) when it is a ratio no longer defined (a ratio is a
    definition, not a column of any well, so judging one reads nothing), or when no loaded well of the dataset has its
    column (``collect.dataset_columns``). Hiding groups or narrowing the selection never removes a row. A row on a
    column the picker's one probed well lacks but another loaded well has is kept, and its field is recorded in
    ``kept_fields`` so ``collect.page_properties`` offers it in every criteria row, a new criteria row and the sort
    picker. A kept criterion with a bound whose column no well the gallery draws from has (Source Criteria) is said,
    "No cells match: the selected wells have no <column label> column." (user ruling Q195), and kept. Every row is
    decided before any menu is rebuilt. One status line carries every sentence, criteria first, since a second call
    would replace the first. A row is never re-targeted to another field: keeping it on the first
    entry would keep its bounds (or its order) on a different measurement.
    """
    rt = ctx.runtime.cell_browser
    rt.kept_fields = {}
    offered = {col for col, _label in sort_field_options(ctx)}
    ratios = getattr(ctx.state.channel, "ratio_index", None) or {}
    in_dataset: set[str] | None = None              # read lazily, and never for a ratio
    kept: dict[str, str] = {}
    removed: dict[str, list[str]] = {"criteria_rows": [], "sort_rows": []}
    for rows_name, noun in (("criteria_rows", "Criterion"), ("sort_rows", "Sort")):
        for entry in list(getattr(rt, rows_name, None) or []):
            combo = entry[0]
            cur = combo.currentData()
            if not cur or cur in offered:
                continue
            if cur in kept:
                continue
            if is_ratio_key(cur):
                exists = cur in ratios
            else:
                cols = field_columns(cur)
                if cols is None:
                    continue
                if in_dataset is None:
                    in_dataset = dataset_columns(ctx)
                exists = any(c in in_dataset for c in cols)
            if exists:                              # another loaded well has it: keep the row on its column
                kept[cur] = combo.currentText() or str(cur)
                continue
            removed[rows_name].append(
                f"{noun} on {combo.currentText() or str(cur)} removed: that column no longer exists.")
            _remove_row(ctx, entry, rows_name)
    rt.kept_fields = kept
    props = page_properties(ctx)
    for combo, _lo, _hi in (rt.criteria_rows or []):
        _refill_combo(combo, props)
    cell_browser_sort_refresh(ctx)
    said = removed["criteria_rows"] + absent_column_sentences(ctx, offered) + removed["sort_rows"]
    if said and say:
        ctl._set_status(ctx, " ".join(said))
    return said


def absent_column_sentences(ctx, offered: set | None = None) -> list[str]:
    """User ruling Q195: one "No cells match: the selected wells have no <column label> column." per criteria row
    that empties the gallery because no well the gallery draws from has its column. Only a row that filters (a bound
    set), on a measured column (a ratio is a definition the picker always offers), with the Source on Criteria (a gate
    or a saved set ignores the criteria) and a gallery that draws from at least one well. *offered* is the picker's
    fields (``sort_field_options``), which describe the first of the gallery's wells: a column offered there is in a
    gallery well, so the gallery wells' columns are read (``well_column_names``, schemas) only for a row off the
    picker. The row is kept; this only says why the gallery is empty."""
    source = getattr(ctx.runtime.cell_browser, "source_cb", None)
    if source is not None and str(source.currentData() or "criteria") != "criteria":
        return []
    if offered is None:
        offered = {col for col, _label in sort_field_options(ctx)}
    gallery: set[str] | None = None
    out: list[str] = []
    for combo, lo, hi in list(ctx.runtime.cell_browser.criteria_rows or []):
        cur = combo.currentData()
        if not cur or cur in offered or is_ratio_key(cur):
            continue
        if ctl._num(lo.text()) is None and ctl._num(hi.text()) is None:
            continue
        if gallery is None:
            from review.data.narrow_rows import well_column_names
            wells = cell_browser_source_wells(ctx)
            if not wells:
                return []
            gallery = set().union(*(well_column_names(ctx, w) for w in wells))
        if cur not in gallery:
            out.append(f"No cells match: the selected wells have no {combo.currentText() or str(cur)} column.")
    return out


def _refill_combo(combo, options) -> None:
    """Give *combo* the entries *options*, keeping its current field (which ``refresh_rows`` has made sure is offered)."""
    cur = combo.currentData()
    combo.blockSignals(True)
    try:
        combo.clear()
        for col, label in options:
            combo.addItem(label, userData=col)
        if cur:
            idx = combo.findData(cur)
            if idx >= 0:
                combo.setCurrentIndex(idx)
    finally:
        combo.blockSignals(False)


def cell_browser_sidebar_refresh(ctx) -> None:
    """Repopulate criteria property combos + timepoint/FOV options from the
    current dataset + selection (called on tab show / dataset load)."""
    _refresh_source_items(ctx)
    # criteria and sort rows: drop the ones whose column is gone, rebuild every menu, say what went
    refresh_rows(ctx)

    # gate picker (prune removed gates, refresh the count label)
    _refresh_gate_choices(ctx)

    # timepoints (union across the dataset)
    tp_sel = ctx.runtime.cell_browser.tp_selections
    tps = list(ctx.state.dataset.all_timepoints_cache or [])
    tp_keys = [f"{t:g}" for t in tps]
    _sync_selection_dict(tp_sel, tp_keys)
    if getattr(ctx.runtime.cell_browser, "tp_label", None) is not None:
        _refresh_multiselect_label(tp_sel, ctx.runtime.cell_browser.tp_label)

    # FOVs (union across the source wells — the selection, else all loaded wells,
    # matching collect_cells so the picker isn't empty before a well is chosen).
    fov_sel = ctx.runtime.cell_browser.fov_selections
    fovs: set = set()
    for well in cell_browser_source_wells(ctx):
        if well not in ctx.state.dataset.well_paths:
            continue
        df = get_rows(ctx, well)
        if df is not None and not df.empty and "fov" in df.columns:
            fovs.update(df["fov"].astype(str).unique().tolist())
    _sync_selection_dict(fov_sel, sorted(fovs, key=_sort_key))
    if getattr(ctx.runtime.cell_browser, "fov_label", None) is not None:
        _refresh_multiselect_label(fov_sel, ctx.runtime.cell_browser.fov_label)


def _sync_selection_dict(sel: dict, keys) -> None:
    """Keep *sel* (key→bool) in step with the available *keys*; new keys default
    to **deselected**, vanished keys are dropped, existing choices preserved.

    The timepoint/FOV pickers are a strict include-list (collect_cells shows no
    cells when options exist but none are checked), and start fully deselected —
    so the gallery is empty until the user picks the timepoints / FOVs to show."""
    keyset = set(keys)
    for k in list(sel.keys()):
        if k not in keyset:
            del sel[k]
    for k in keys:
        sel.setdefault(k, False)
