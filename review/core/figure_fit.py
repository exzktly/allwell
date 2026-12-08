"""Passes that keep a drawn figure's words on it, run after every draw of a plot card's canvas.

A figure's room is only certain once it is drawn — the card around it resizes, the inspector opens beside the page, a
phone turns, the style pass sets the type size — so these run on the canvas's ``draw_event`` and ask for one more draw
only when they changed something, which settles. They were written for the Nanowells page and run on every plot card through
``ui_helpers.apply_plot_card_decorators`` (the surfaces work's every-page tour, which they made pass): tick labels that run into
each other are thinned, and a y label that starts left of the figure widens the left margin.

Qt-free: matplotlib only.
"""

from __future__ import annotations
from review.core.tick_fit import neighbours_apart, run_together
from ui import theme

def thin_crowded_ticks(fig, renderer) -> bool:
    """Hide every other tick label — every third, and so on — on any axis whose drawn labels run into each other, as
    "10 11 12" drawn "101112" on a phone's narrow figure. Measured with *renderer*, at the size the figure is drawn,
    since the room depends on it. Returns whether any label's visibility changed, so the caller can draw again."""
    changed = False
    for ax in fig.axes:
        for axis, lims in ((ax.xaxis, ax.get_xlim()), (ax.yaxis, ax.get_ylim())):
            lo, hi = sorted(lims)
            # A label hidden on purpose (``tick_params(labelleft=False)`` on a panel that shares its neighbour's
            # scale) is left alone: only the ones shown, or hidden here before, are judged.
            # Each tick's own labels, shown or not, one side at a time — label1 (left, bottom) and label2 (right, top,
            # where a colour bar writes its numbers): ``get_majorticklabels`` lists only the shown ones, so a label
            # thinned on a narrow figure would never come back when the figure widened.
            for side in ("label1", "label2"):
                changed = _thin_side(axis, side, lo, hi, renderer) or changed
    return changed


def _thin_side(axis, side: str, lo: float, hi: float, renderer) -> bool:
    """:func:`thin_crowded_ticks` for one side's labels of one axis; whether any label's visibility changed."""
    pairs = [(tick.get_loc(), getattr(tick, side)) for tick in axis.get_major_ticks()
             if getattr(tick, side).get_text().strip() and lo <= tick.get_loc() <= hi
             and (getattr(tick, side).get_visible() or getattr(getattr(tick, side), "_aw_thinned", False))]
    pairs.sort(key=lambda item: item[0])
    labels = [label for _loc, label in pairs]
    if len(labels) < 2:
        return False
    was = [label.get_visible() for label in labels]
    boxes = []
    for label in labels:
        label.set_visible(True)
        boxes.append(label.get_window_extent(renderer))
    # Side by side, the clearance the tick fit and the page tour hold labels to: a word space, since two labels
    # nearer than that read as one ("10 11 12" 4 px apart). Stacked, only not overlapping.
    apart = neighbours_apart(axis, pairs, renderer) if axis.axis_name == "x" else -1.0
    step = 1
    while step < len(labels):
        kept = boxes[::step]
        if not any(run_together(a, b, along=axis.axis_name, apart=apart) for a, b in zip(kept, kept[1:])):
            break
        step += 1
    for k, label in enumerate(labels):
        label.set_visible(k % step == 0)
        label._aw_thinned = k % step != 0
    return was != [label.get_visible() for label in labels]


#: The most redraws in a row :func:`keep_ticks_apart` asks for before it lets a figure be.
_MAX_ROUNDS = 5


def keep_ticks_apart(canvas) -> None:
    """Thin *canvas*'s crowded tick labels after each draw (:func:`thin_crowded_ticks`), and draw once more when that
    changed anything. A draw that changes nothing asks for none, so it settles."""
    # A pass may change the layout it measured — hidden labels give a layout engine room, a wider margin narrows the
    # axes — and the next draw then judges again. Most settle in one more draw; one that does not would ask for draws
    # for ever (an Image Browser figure did, and its page never finished drawing), so a run of redraws asked for here
    # is cut at _MAX_ROUNDS, and counted afresh after a draw that changed nothing.
    rounds = {"n": 0}

    def on_draw(event) -> None:
        thinned = thin_crowded_ticks(event.canvas.figure, event.renderer)
        moved = keep_labels_on_figure(event.canvas.figure, event.renderer)
        fitted = fit_words(event.canvas.figure, event.renderer)
        if not (thinned or moved or fitted):
            rounds["n"] = 0
            return
        if rounds["n"] < _MAX_ROUNDS:
            rounds["n"] += 1
            event.canvas.draw_idle()

    canvas.mpl_connect("draw_event", on_draw)


def _left_alone(fig) -> bool:
    """Whether :func:`keep_labels_on_figure` must not move *fig*'s margins."""
    engine = fig.get_layout_engine()
    if engine is not None and not getattr(engine, "adjust_compatible", True):
        return True
    # It moves only axes the subplot parameters place (one placed by hand would not move, and asking again on every
    # draw would never settle), and not a figure that also has axes placed by hand (a key): moving the subplots would
    # move them into it — a Heat Map's cell labels ran into its colour bar's numbers. An axes placed by a locator beside a subplot (a colour bar
    # appended with ``make_axes_locatable``) moves with it, and counts as placed.
    if any(ax.get_subplotspec() is None and ax.get_axes_locator() is None for ax in fig.axes):
        return True
    # Nor a figure ``margin_fit`` insets (a divider-placed Heat Map): it moves the same axes from every side text
    # hangs off, and two fitters moving one axes fought — ``margin_fit`` restored a home saved before this moved the
    # subplot, and each refit started narrower, until a 406 px phone figure drew its 8 x 12 grid 71 px wide. It gives
    # back any margin this pass set before it took the figure over (``give_back_margins``).
    return bool(getattr(fig, "_aw_margin_fitted", False))


def keep_labels_on_figure(fig, renderer) -> bool:
    """Widen the figure's left margin by what its y labels need when one starts left of the figure — the margin is a
    share of the figure's width, and with the inspector open beside the page the figure is narrower and its type the
    same size, so "Cell count" started 8 px left of it. Only where the figure is laid out by its subplot parameters
    (a layout engine places the axes itself, and keeps the labels on). Returns whether it moved anything."""
    if _left_alone(fig):
        return False
    placed = [ax for ax in fig.axes if ax.get_subplotspec() is not None]
    every = list(fig.axes)
    # Not while the figure is being saved: a ``bbox_inches="tight"`` save measures the figure at the size of what it
    # draws, and giving the margins back for that size changed the figure in the middle of the export.
    saving = getattr(getattr(fig, "canvas", None), "is_saving", lambda: False)()
    if not saving and _restore_for_new_size(fig):
        return True
    lefts = [ax.yaxis.label.get_window_extent(renderer).x0 for ax in placed
             if ax.yaxis.label.get_visible() and ax.yaxis.label.get_text().strip()]
    lefts += [t.get_window_extent(renderer).x0 for ax in placed for t in ax.get_yticklabels()
              if t.get_visible() and t.get_text().strip()]
    moved = False
    short = -min(lefts, default=0.0)
    if short > 0.5 and fig.bbox.width > 0:
        left = fig.subplotpars.left + (short + 4.0) / fig.bbox.width
        if left < fig.subplotpars.right - 0.2:
            _adjust(fig, left=left)
            moved = True
    # The same at the foot: an x label (or its tick labels) under the figure's lower edge — a desk card's figure
    # short beside the open inspector cut "GFP mean intensity" off under the plot.
    bottoms = [ax.xaxis.label.get_window_extent(renderer).y0 for ax in placed
               if ax.xaxis.label.get_visible() and ax.xaxis.label.get_text().strip()]
    bottoms += [t.get_window_extent(renderer).y0 for ax in placed for t in ax.get_xticklabels()
                if t.get_visible() and t.get_text().strip()]
    low = -min(bottoms, default=0.0)
    # A note written along the figure's foot (the Observations line) is ground the labels may not take either.
    feet = [t.get_window_extent(renderer) for t in fig.texts
            if t.get_visible() and t.get_text().strip() and t.get_window_extent(renderer).y1 < fig.bbox.height * 0.2]
    if feet and bottoms:
        low = max(low, max(f.y1 for f in feet) - min(bottoms))
    if low > 0.5 and fig.bbox.height > 0:
        bottom = fig.subplotpars.bottom + (low + 4.0) / fig.bbox.height
        if bottom < fig.subplotpars.top - 0.2:
            _adjust(fig, bottom=bottom)
            moved = True
    # And at the right: a colour bar's numbers and label past the figure's right edge — the margin a style pass sets
    # left a Heat Map's two-line label 4 px over at a desk with the inspector open.
    rights = [lab.get_window_extent(renderer).x1 for ax in every for lab in (ax.yaxis.label, ax.xaxis.label)
              if lab.get_visible() and lab.get_text().strip()]
    rights += [t.get_window_extent(renderer).x1 for ax in every for t in ax.get_yticklabels(which="both")
               if t.get_visible() and t.get_text().strip()]
    over = max(rights, default=0.0) - fig.bbox.width
    if over > 0.5 and fig.bbox.width > 0:
        right = fig.subplotpars.right - (over + 4.0) / fig.bbox.width
        if right > fig.subplotpars.left + 0.2:
            _adjust(fig, right=right)
            moved = True
    return moved


#: On a figure: ``{"size": (w, h), "sides": {side: (base, set)}}`` — each margin this pass moved, the value it had
#: before, the value set, and the figure's size in pixels when it was set.
_MARGINS = "_aw_fitted_margins"


def _adjust(fig, **sides) -> None:
    """Set margins for :func:`keep_labels_on_figure`, recording what each was before and the size it was fitted at."""
    rec = getattr(fig, _MARGINS, None) or {"sides": {}}
    for side, value in sides.items():
        held = rec["sides"].get(side)
        base = held[0] if held is not None and abs(getattr(fig.subplotpars, side) - held[1]) < 1e-9 \
            else getattr(fig.subplotpars, side)
        rec["sides"][side] = (base, value)
    rec["size"] = _size_key(fig)
    setattr(fig, _MARGINS, rec)
    fig.subplots_adjust(**sides)


def _size_key(fig) -> tuple[float, float]:
    """The figure's size as a margin fitted to it depends on it: in inches, not pixels. Its type is in points, so a
    figure drawn at another dpi needs the same margin — and an export draws it at 300 dpi, which keyed on pixels gave
    the margins back in the middle of the save and wrote a different image each time it was exported."""
    w, h = fig.get_size_inches()
    return (round(float(w), 2), round(float(h), 2))


def give_back_margins(fig) -> bool:
    """Give back every margin :func:`keep_labels_on_figure` set and the figure still holds, whatever its size — for
    a fitter that takes the figure's margins over (``margin_fit``) and must start from the ones its renderer gave."""
    return _restore_for_new_size(fig, force=True)


def _restore_for_new_size(fig, force: bool = False) -> bool:
    """A margin widened for one size is wrong at another: give back every margin this pass set, and still holds, when
    the figure is drawn at a size other than the one it was fitted at, so the next draw measures from the margin the
    figure was given. The pass only ever widened, so a figure drawn once at a size it never had on screen — a hidden
    page's canvas at Qt's unlaid 74 x 244 px — kept a left margin of 0.48 when shown 406 px wide, and the Heat Map's
    plate was drawn as a 70 px strip on every phone. Returns whether it gave anything back (the caller draws again)."""
    rec = getattr(fig, _MARGINS, None)
    if rec is None or (not force and rec.get("size") == _size_key(fig)):
        return False
    setattr(fig, _MARGINS, None)
    back = {side: base for side, (base, held) in rec["sides"].items()
            if abs(getattr(fig.subplotpars, side) - held) < 1e-9}
    if not back:
        return False
    fig.subplots_adjust(**back)
    return True


# ── words off the figure, a key over a label, a label into the next panel ────
#: The smallest share of its own size a text is made to stay on the figure before it is broken onto lines.
_SMALLEST = 0.6
#: The least share of the figure's width a broken line of a sentence is given (:func:`fit_text_inside`): under it a column of words is a
#: word to a line, and a sentence that would have less on the side it grows into grows the other way.
MIN_ROOM_SHARE = 0.25
#: No text is made smaller than this, whatever share it is fitted to: below it a word is drawn that nobody reads, and
#: the passes have better answers there — a sentence is broken onto lines, a crowded value or tick is left out, a
#: key is moved. A text its renderer drew smaller than this to begin with is never made smaller still.
LEGIBLE_PT = theme.PlotType.caption


def _shrunk(size: float, share: float) -> float:
    """*size* made *share* of itself, never below :data:`LEGIBLE_PT` (nor below *size*, when that is smaller)."""
    return max(size * share, min(size, LEGIBLE_PT))
#: Where a key may go, tried in order when the one it has covers a label.
_LEGEND_PLACES = ("upper right", "upper left", "lower right", "lower left", "center right", "center left",
                  "upper center", "lower center")


def figure_texts(fig) -> list:
    """The words a reader reads off *fig*: the figure's own texts, each axes' titles, axis labels and texts. Tick
    labels and a key's entries are left out (the tick pass and the key pass judge those)."""
    out = list(fig.texts)
    for ax in fig.axes:
        out += [ax.title, ax._left_title, ax._right_title, ax.xaxis.label, ax.yaxis.label, *ax.texts]
    return [t for t in out if t.get_visible() and t.get_text().strip()]


def _off(box, fig) -> bool:
    return box.x0 < -1.0 or box.y0 < -1.0 or box.x1 > fig.bbox.width + 1.0 or box.y1 > fig.bbox.height + 1.0


def _greedy(text: str, width, room: float) -> str:
    lines, line = [], ""
    for word in text.replace("\n", " ").split(" "):
        trial = f"{line} {word}" if line else word
        if not line or width(trial) <= room:
            line = trial
        else:
            lines.append(line)
            line = word
    lines.append(line)
    return "\n".join(lines)


def fit_text_inside(t, fig, renderer) -> bool:
    """Keep *t* on *fig*: made smaller, down to :data:`_SMALLEST` of the size its renderer gave it, and if that is
    not enough broken at spaces to the figure's width (its height, for a label written upright). Measured from the
    text as its renderer last wrote it, never from an earlier fit. Returns whether it changed."""
    now = (t.get_text(), t.get_fontsize())
    if getattr(t, "_aw_fit_out", None) != now or getattr(t, "_aw_fit_ha_out", None) != t.get_horizontalalignment():
        t._aw_fit_src = now                               # written afresh since the last fit
        t._aw_fit_ha = t.get_horizontalalignment()
    text, size = t._aw_fit_src
    t.set_text(text)
    t.set_fontsize(size)
    t.set_horizontalalignment(t._aw_fit_ha)               # a fit that flipped it starts again from the renderer's
    if _off(t.get_window_extent(renderer), fig):
        upright = abs((t.get_rotation() or 0) % 180 - 90) < 1
        room = (fig.bbox.height if upright else fig.bbox.width) * 0.92
        fitted = False
        for share in (0.9, 0.8, 0.7, _SMALLEST):
            t.set_fontsize(_shrunk(size, share))
            if not _off(t.get_window_extent(renderer), fig):
                fitted = True
                break
        if not fitted:
            if not upright:
                # The room a line has is what is left between where it starts and the figure's edge, not the figure's
                # width: a note that starts at a panel's left edge, a third of the way across, is off the figure at
                # every width under the figure's own.
                box = t.get_window_extent(renderer)
                ha = t.get_horizontalalignment()
                if ha == "left" and box.x0 >= 0:
                    room = min(room, fig.bbox.width - box.x0 - 2.0)
                    if room < MIN_ROOM_SHARE * fig.bbox.width:
                        # A column of words needs more than is left on the side the text grows into (it starts past
                        # three quarters of the way across), and a column held to the minimum would run off the figure:
                        # it grows the other way instead, ending where it would have started.
                        t.set_horizontalalignment("right")
                        room = box.x0 - 2.0
                elif ha == "right" and box.x1 <= fig.bbox.width:
                    room = min(room, box.x1 - 2.0)
                    if room < MIN_ROOM_SHARE * fig.bbox.width:
                        t.set_horizontalalignment("left")
                        room = fig.bbox.width - box.x1 - 2.0
                room = max(room, MIN_ROOM_SHARE * fig.bbox.width)
            prop = t.get_fontproperties()
            t.set_text(_greedy(text, lambda s: renderer.get_text_width_height_descent(s, prop, ismath=False)[0],
                               room))
    t._aw_fit_out = (t.get_text(), t.get_fontsize())
    t._aw_fit_ha_out = t.get_horizontalalignment()
    return t._aw_fit_out != now


def _overlaps(a, b) -> bool:
    return min(a.x1, b.x1) - max(a.x0, b.x0) > 2 and min(a.y1, b.y1) - max(a.y0, b.y0) > 2


def keep_keys_off_labels(fig, renderer) -> bool:
    """Move a key that covers a label to the place in :data:`_LEGEND_PLACES` covering fewest, staying on the figure;
    a key anchored outside its axes (``bbox_to_anchor``) keeps its anchor and is placed around it."""
    changed = False
    texts = figure_texts(fig)
    for ax in fig.axes:
        legend = ax.get_legend()
        if legend is None or not legend.get_visible():
            continue
        own = {id(x) for x in legend.get_texts()} | {id(legend.get_title())}
        others = [t.get_window_extent(renderer) for t in texts if id(t) not in own]

        def cost() -> int:
            box = legend.get_window_extent(renderer)
            return sum(_overlaps(box, o) for o in others) + (10 if _off(box, fig) else 0)

        entries = [*legend.get_texts(), legend.get_title()]
        for t in entries:                                   # sized from what its renderer gave it, every draw
            if getattr(t, "_aw_key_out", None) != t.get_fontsize():
                t._aw_key_src = t.get_fontsize()
            t.set_fontsize(t._aw_key_src)
        original = legend._loc
        best_loc, best = original, cost()
        if best == 0:
            for t in entries:
                t._aw_key_out = t.get_fontsize()
            continue
        # A key anchored outside its axes (beside or under the plot) keeps its anchor and is tried at each place
        # around it: on a phone the key under the plot sat on the x label.
        # The place covering fewest labels, and the one it had when none is better: a key moved to the last place
        # tried, clear or not, covered more on Line Graphs than where its renderer put it.
        for place in _LEGEND_PLACES:
            legend.set_loc(place)
            now = cost()
            if now < best:
                best_loc, best = legend._loc, now
            if now == 0:
                break
        legend._loc = best_loc
        # Nowhere clear at its size: a key as large as the panel it is in (a phone's) covers a label wherever it
        # goes. It is made smaller, down to :data:`_SMALLEST`, and placed again at each size.
        for share in (0.85, 0.7, _SMALLEST):
            if best == 0:
                break
            for t in entries:
                t.set_fontsize(_shrunk(t._aw_key_src, share))
            for place in _LEGEND_PLACES:
                legend.set_loc(place)
                now = cost()
                if now < best:
                    best_loc, best = legend._loc, now
                if now == 0:
                    break
            legend._loc = best_loc
        for t in entries:
            changed = changed or getattr(t, "_aw_key_out", t._aw_key_src) != t.get_fontsize()
            t._aw_key_out = t.get_fontsize()
        changed = changed or best_loc != original
    return changed


def keep_rows_apart(fig, renderer) -> bool:
    """Open the gap between rows of panels when a panel's x label or tick labels run into the title of the panel
    under it — only on a figure laid out by its subplot parameters, all of whose axes they place."""
    engine = fig.get_layout_engine()
    if engine is not None and not getattr(engine, "adjust_compatible", True):
        return False
    axes = list(fig.axes)
    if not axes or any(ax.get_subplotspec() is None for ax in axes):
        return False
    for upper in axes:
        below = [upper.xaxis.label.get_window_extent(renderer)] if upper.xaxis.label.get_text().strip() else []
        below += [t.get_window_extent(renderer) for t in upper.get_xticklabels() if t.get_visible() and t.get_text()]
        for lower in axes:
            # Only a panel in a row below: a neighbour beside it is a matter of wspace, which this leaves alone.
            if lower is upper or lower.get_position().y1 > upper.get_position().y0 + 1e-6:
                continue
            # Its title, or its plot itself: with the rows close enough the two pass each other, and the label is
            # then written over the panel below.
            boxes = [t.get_window_extent(renderer) for t in (lower.title, lower._left_title, lower._right_title)
                     if t.get_text().strip()] + [lower.get_window_extent(renderer)]
            if any(_overlaps(b, o) for b in below for o in boxes):
                fig.subplots_adjust(hspace=(fig.subplotpars.hspace or 0.2) + 0.2)
                return True
    return False


#: The attribute a renderer sets on a text it writes inside a cell of a grid (:func:`mark_cell_value`).
CELL_VALUE_ATTR = "_aw_cell_value"


def mark_cell_value(text):
    """Mark *text* as a value written in a grid's cell — a heat map's value, a matrix's coefficient, a QC cell's
    glyph — and return it. Only marked texts are fitted together by :func:`keep_values_apart`, and only they are
    hidden when their cells are too small; every other text on a panel (a significance star, a cluster header, a
    note) is kept on the figure by :func:`fit_text_inside` like any other word. Opt-in, because a count of texts
    cannot tell a grid of values from a bar figure's headers and stars: four or more texts on a panel used to be
    judged a grid, and a narrow Bar Plot lost its significance stars and cluster headers to a note about cells."""
    setattr(text, CELL_VALUE_ATTR, True)
    return text


def is_cell_value(text) -> bool:
    """Whether a renderer marked *text* with :func:`mark_cell_value`."""
    return bool(getattr(text, CELL_VALUE_ATTR, False))


def keep_values_apart(fig, renderer) -> bool:
    """Make the values written in one panel's cells smaller together, down to :data:`_SMALLEST` of their size, while
    they run into each other — a correlation matrix's numbers in a phone's small cells. Each keeps the size its
    renderer gave it as the size it is fitted from. Only texts marked with :func:`mark_cell_value` are judged."""
    changed = False
    for ax in fig.axes:
        texts = [t for t in ax.texts if is_cell_value(t) and (t.get_visible() or getattr(t, "_aw_crowd_hidden", False))
                 and t.get_text().strip() and not hasattr(t, "_aw_source")]
        if len(texts) < 2:
            continue
        for t in texts:
            t.set_visible(True)
        for t in texts:
            if getattr(t, "_aw_crowd_out", None) != t.get_fontsize():
                t._aw_crowd_src = t.get_fontsize()
            t.set_fontsize(t._aw_crowd_src)
        apart = False
        for share in (1.0, 0.85, 0.7, _SMALLEST):
            for t in texts:
                t.set_fontsize(_shrunk(t._aw_crowd_src, share))
            boxes = [t.get_window_extent(renderer) for t in texts]
            if not any(_overlaps(a, b) for i, a in enumerate(boxes) for b in boxes[i + 1:]):
                apart = True
                break
        # Cells too small for their values at any size that can be read: the values are hidden and the panel says
        # so, never left as a blot nor dropped without a word; they come back when the panel is large enough.
        changed = _say_hidden(ax, texts, not apart) or changed
        for t in texts:
            changed = changed or getattr(t, "_aw_crowd_out", t._aw_crowd_src) != t.get_fontsize()
            t._aw_crowd_out = t.get_fontsize()
    return changed


#: The artist id of a panel's note that its values are hidden.
HIDDEN_GID = "fit-values-hidden"


def _say_hidden(ax, texts, hide: bool) -> bool:
    """Hide *texts* and write the panel's note, or show them and take the note away. Whether anything changed."""
    was = any(getattr(t, "_aw_crowd_hidden", False) for t in texts)
    for t in texts:
        t.set_visible(not hide)
        t._aw_crowd_hidden = hide
    notes = [t for t in ax.texts if t.get_gid() == HIDDEN_GID]
    if hide and not notes:
        ax.text(0.0, -0.02, "Values not written: the cells are too small at this size.", transform=ax.transAxes,
                ha="left", va="top", fontsize=theme.PlotType.caption, gid=HIDDEN_GID, clip_on=False, color=texts[0].get_color())
    elif not hide:
        for note in notes:
            note.remove()
    return was != hide


def fit_label_to_axis(ax, renderer) -> bool:
    """An axis label no longer than its axis: a y label taller than its panel ran past the figure's top or into the
    x label under it (Line Graphs, Scatter). Made smaller, down to :data:`_SMALLEST`, then broken at spaces to the
    axis' length; fitted from the label as its renderer wrote it. Returns whether either label changed."""
    changed = False
    box = ax.get_window_extent(renderer)
    for label, along in ((ax.xaxis.label, box.width), (ax.yaxis.label, box.height)):
        if not label.get_visible() or not label.get_text().strip() or along <= 4:
            continue
        now = (label.get_text(), label.get_fontsize())
        if getattr(label, "_aw_axis_out", None) != now:
            label._aw_axis_src = now
        text, size = label._aw_axis_src
        label.set_text(text)
        label.set_fontsize(size)

        def length() -> float:
            e = label.get_window_extent(renderer)
            return e.height if label is ax.yaxis.label else e.width

        if length() > along or _off(label.get_window_extent(renderer), ax.figure):
            for share in (0.9, 0.8, 0.7, _SMALLEST):
                label.set_fontsize(_shrunk(size, share))
                if length() <= along and not _off(label.get_window_extent(renderer), ax.figure):
                    break
            else:
                # Made smaller still, down to half its size, to stay on two lines; only a label two lines cannot hold
                # even then takes a third. A label broken onto three after the layout was worked out reached under a
                # phone's figure's foot.
                prop = label.get_fontproperties()
                for share in (_SMALLEST, 0.55, 0.5):
                    label.set_fontsize(_shrunk(size, share))
                    broken = _greedy(text, lambda t: renderer.get_text_width_height_descent(t, prop, ismath=False)[0],
                                     along)
                    if broken.count("\n") <= 1:
                        break
                label.set_text(broken)
        label._aw_axis_out = (label.get_text(), label.get_fontsize())
        changed = changed or label._aw_axis_out != now
    return changed


def fit_words(fig, renderer) -> bool:
    """Every text on the figure kept on it, keys moved off labels, rows opened apart. Returns whether anything
    changed."""
    changed = False
    # A panel's cell values (marked by their renderer, ``mark_cell_value``) are fitted together by
    # ``keep_values_apart``, not one at a time.
    values = {id(t) for ax in fig.axes for t in ax.texts if is_cell_value(t)}
    # Axis labels are fitted to their axis by ``fit_label_to_axis`` (and kept on the figure by the margins): two
    # passes each fitting the same label would each take the other's result for the renderer's.
    values |= {id(lb) for ax in fig.axes for lb in (ax.xaxis.label, ax.yaxis.label)}
    for t in figure_texts(fig):
        if hasattr(t, "_aw_source") or id(t) in values:    # fits itself as it draws (Nanowells), or a cell value
            continue
        changed = fit_text_inside(t, fig, renderer) or changed
    for ax in fig.axes:
        changed = fit_label_to_axis(ax, renderer) or changed
    changed = keep_values_apart(fig, renderer) or changed
    changed = keep_rows_apart(fig, renderer) or changed
    changed = keep_keys_off_labels(fig, renderer) or changed
    return changed
