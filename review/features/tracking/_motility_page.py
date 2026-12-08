"""What the Motility view draws, worked out from the page's state and its last collection, before any matplotlib.

:func:`plan_motility` collects the numbers (:func:`motility_compute.collect_motility`) and words the axes, caption, notes
under the columns and status line. It returns everything :func:`renderer.draw_motility` needs and everything the
controller says about the drawing; it reads, and writes nothing.
"""

from __future__ import annotations

from dataclasses import dataclass

from review.features.tracking import caption_compute, motility_compute, renderer, units_compute


@dataclass(frozen=True)
class MotilityPlan:
    """One Motility drawing: the numbers, the words, and the figure height in inches."""

    data: motility_compute.MotilityData
    groups: list
    labels: renderer.MotilityLabels
    status: str
    height_in: float


def plan_motility(fig, st, store, page_groups, cover, *, hours_known: bool, narrow: bool | None = None) -> MotilityPlan:
    """The plan for the Motility view of *page_groups* (``collect.Group``) from ``st.data``.

    *store* is a ``TrackingReads`` (the boxes' values in steps and the movie's interval), *cover* the page's coverage of
    its wells and *hours_known* whether every drawn well has hours, which decides whether the figure is in hours or frames.
    """
    groups = [(g.name, list(g.wells)) for g in page_groups]
    data = motility_compute.collect_motility(
        st.data, groups, min_steps=store.min_steps, msd_min_steps=store.msd_min_steps,
        max_lag_steps=store.max_lag_steps, in_hours=hours_known, focus=st.focus)
    interval = store.interval_hours if hours_known else None
    units = next(iter(data.units.values()))
    lag = caption_compute.lag_note(*data.lag_reach, data.lag_steps[1], interval) if data.lag_capped() else None
    caption = caption_compute.motility_caption(
        cover=cover, counts=data.counts, short_text=caption_compute.length_text(store.min_steps, interval),
        msd_short_text=caption_compute.length_text(store.msd_min_steps, interval), lag=lag, sampled=data.sampled(),
        max_paths=motility_compute.MAX_PATHS, drift_corrected=data.drift_corrected,
        bar_ns=data.bar_ns(), one_well=data.one_well())
    labels = renderer.MotilityLabels(
        y_speed=data.speed_label, x_lag=units_compute.lag_label(units), y_msd=units_compute.msd_label(units),
        x_path=f"x from start ({units.length})", y_path=f"y from start ({units.length})", caption=tuple(caption),
        warns=bool(cover.left_out),
        speed_notes={n: caption_compute.n_note(k) for n, k in data.n_speed.items()},
        straightness_notes={n: caption_compute.n_note(k) for n, k in data.n_straightness.items()},
        group_lines={g.name: caption_compute.group_label_line(g) for g in cover.groups})
    return MotilityPlan(data, groups, labels, caption_compute.motility_status(cover, drift_corrected=data.drift_corrected),
                        renderer.motility_height(fig, labels.caption, len(data.group_wells), labels.warns, narrow=narrow))
