"""The rows of the batch line export's CSV, assembled from the collected series (Qt-free).

:func:`line_csv_rows` turns one export group's line series (raw values, and the fold-change pass when fold change is on)
into the dicts the CSV writer takes, and :func:`line_csv_fieldnames` gives their columns. :func:`attach_fc_row` adds
the fold-change columns. The shared column helpers live in
the removable ``export`` feature, whose module imports Qt, so the caller passes it in as *columns*.
"""

from __future__ import annotations

from review.domain.baseline_reliability import unreliable_cell, weak_at
from review.domain.numeric import is_number


def line_csv_rows(group_name: str, series_raw: list, series_fc: list | None, *, well_labels, columns,
                  ch: str, metric: str, threshold: float, band_lbl: str, per_fov: bool, cut_set: bool,
                  fc_vs_ctrl: bool, fc_vs_t0: bool) -> list[dict]:
    """One row per member and timepoint.

    *series_fc* is ``None`` when fold change is off. Otherwise only the members it holds get rows: the raw pass runs
    with fold change off and so cannot know which members the control render mode hides, and the fold-change pass is
    the one that does (the same guard as ``export.service.export_plot_data``).
    """
    fc_active = fc_vs_ctrl or fc_vs_t0
    if series_fc is not None:
        fc_series_by_key = {s.key: s for s in series_fc}
        series_raw = [s for s in series_raw if s.key in fc_series_by_key]
    else:
        fc_series_by_key = {}
    rows_out: list[dict] = []
    for series in series_raw:
        if series.kind == "repset":
            wells_str = ";".join(series.wells)
            well_names_str = columns.well_names_joined(wells_str, well_labels)
            member_type = "replicate_set"
            n_wells = len(series.wells)
        else:
            wells_str = series.wells[0] if series.wells else series.key
            well_names_str = columns.well_name_for(wells_str, well_labels)
            member_type = "solo_well"
            n_wells = 1
        fc_series = fc_series_by_key.get(series.key)
        fc_pts = fc_series.points if fc_series is not None else []
        for i, pt in enumerate(series.points):
            row = {
                "group": group_name,
                "member": series.key,
                "member_type": member_type,
                "wells": wells_str,
                "well_names": well_names_str,
                "n_wells": n_wells,
            }
            row.update(columns.line_metric_row(
                pt.as_aggpoint(), ch=ch, metric=metric, threshold=threshold, band_lbl=band_lbl,
                per_fov=per_fov, cut_set=cut_set,
            ))
            if fc_active and i < len(fc_pts):
                attach_fc_row(
                    row, fc_pts[i].as_aggpoint(), band_lbl, fc_vs_ctrl, fc_vs_t0,
                    columns._control_cell(getattr(fc_series, "fc_control", None)),
                    getattr(fc_series, "fc_outcome", ""), weak_at(fc_series, pt.t),
                )
            rows_out.append(row)
    return rows_out


def line_csv_fieldnames(ch: str, metric: str, band_lbl: str, fc_active: bool, *, columns) -> list[str]:
    """The line CSV's columns, the fold-change ones last and only when fold change is on."""
    fieldnames = (["group", "member", "member_type", "wells", "well_names", "n_wells"]
                  + columns.line_metric_fieldnames(ch, metric, band_lbl))
    if fc_active:
        fieldnames += [
            "fold_change_mean",
            f"fold_change_{band_lbl.lower()}",
            "fold_change_mode",
            "fold_change_control",
            "fold_change_outcome",
            "fold_change_unreliable",
        ]
    return fieldnames


def attach_fc_row(row: dict, npt: tuple, band_lbl: str,
                  vs_control: bool, vs_t0: bool, control_label: str,
                  outcome: str = "", weak: bool = False) -> None:
    """Add the fold-change columns to a per-timepoint CSV row.

    The shape is the on-tab CSV's, which is what lets someone compare an
    exported plate against a tab export at all.

    ``control_label`` is **this row's** control. Under per-sample controls the
    rows differ, and one value repeated down the column would misstate every
    denominator but one. ``outcome`` says why an empty ``fold_change_mean`` is
    empty; without it a normalization that failed reads the same as one that
    was never asked for.
    """
    fmean = npt[1] if len(npt) > 1 else float("nan")
    fspread = npt[2] if len(npt) > 2 else 0.0
    has_mean = is_number(fmean)
    # Only a point that HAS a normalized value reports a spread for it.
    # ``fold_change.blank_point`` blanks the mean and leaves the spread at 0.0,
    # so guarding the two independently put ``0.000000`` beside an empty mean
    # on exactly the rows whose outcome says the control never resolved.
    row["fold_change_mean"] = f"{fmean:.6f}" if has_mean else ""
    row[f"fold_change_{band_lbl.lower()}"] = (
        f"{fspread:.6f}" if has_mean and is_number(fspread) else "")
    parts: list = []
    if vs_control:
        parts.append("control")
    if vs_t0:
        parts.append("t0")
    row["fold_change_mode"] = "+".join(parts) or "off"
    row["fold_change_control"] = control_label if vs_control else ""
    row["fold_change_outcome"] = str(outcome or "") if vs_control else ""
    row["fold_change_unreliable"] = unreliable_cell(weak and has_mean)
