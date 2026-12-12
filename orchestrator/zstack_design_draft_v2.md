# Z stacks: second design draft, for UX / UI / visual design review

This draft covers only what the first review did not see. The first review's guidance is §6 of
`/home/user/allwell/_Docs/Markdowns/Z_STACK_TRACKER.md` (read it first: placement in §6.2, strings in §6.3,
displayed-against-measured rules in §6.4, the Z bar in §6.5, phone in §6.7). The user's decisions are §8 and §8a
of the same file and are fixed; do not reopen them. Where a decision below is marked OPEN, recommend an answer.

## 0. What changed since the first review

The first review was told that volumetric and per-plane analysis were cut. The user has since decided:

- `Measure on` offers six values: Max projection (default), Mean projection, Best-focus plane, One plane,
  **Whole volume (3-D)**, **Each plane separately**. No sum. One setting for every channel.
- Whole volume: Cellpose natively in 3-D; StarDist / classical / seeded watershed segment each plane in 2-D and
  the plane masks are linked into 3-D objects by overlap.
- Each plane separately: every plane is segmented and measured as its own 2-D image. One CSV row per cell per
  plane; label ids are independent per plane (cell 7 on plane 3 is not cell 7 on plane 4).
- Tracking, nanowell mode and tile registration must all work in both all-planes modes (not refused).
- A phase / brightfield channel always uses its best-focus plane under Max or Mean; best focus is chosen per
  field and timepoint.
- A run is bounded by a plane range, an every-Nth-plane stride and a planes limit (refuse above N planes; the
  limit is raised in Advanced). The stride applies to every handling.
- Wells that an earlier version silently measured at page 0 keep their numbers until Force is ticked, and read
  `measured on plane 1 (earlier version)` wherever the handling is shown.
- In Each plane separately, **plane is a plot variable exactly as timepoint is** (x axis, grouping, fixed
  filter, per tab), **with a switch to the mean of the metric over planes**.
- In the Datasets tools, every option that exists for channels and timepoints is extended to Z-planes.
- Converters keep all planes by default.

## 1. Analyze: the Z stack card with six modes

Rows, in order (card sits between Channels and Segmentation, visible only when the input has stacks):

1. **Measure on** — choice of the six values.
2. **Plane** — only for One plane.
3. **Planes** — range `first to last`; hidden for One plane.
4. **Every nth plane** — NUMBER, default 1 (new).
5. **Z step (µm)** — only for Whole volume (anisotropy); placeholder from the acquisition record.
6. A read-only note when a phase channel is present and Max/Mean is chosen:
   `The phase channel uses its best-focus plane.`
7. In the existing *Advanced* card: **Planes limit** (default to be decided, e.g. 64).

Disabled reasons from §6.3 that no longer apply: `Nanowell runs measure a projection.`, `Tracked runs measure a
projection.`, `Whole volume needs a Cellpose method.` (all three combinations are now supported).

Preflight states the cost before Run: `Each plane separately measures 11 planes per image: about 11× the time.
Workers reduced from 8 to 3.` / `Whole volume holds 11 planes per image in memory. Workers reduced from 8 to 3.`
/ `This stack has 120 planes; the limit is 64. Narrow Planes, raise Every nth plane, or raise the limit in
Advanced.`

OPEN A1. Is six options in one choice right, or should the two all-planes modes be visually separated (a
separator in the list, a second control "Analyse: a 2-D image / all planes")?
OPEN A2. Where does "Every nth plane" sit and what is it called, given the converters also get "Keep every nth
Z-plane" (§5)? A stride at import and a stride at run compound.
OPEN A3. The folded-card summary for the new modes (`Whole volume · 11 planes · 0.5 µm`,
`Each plane · planes 3 to 9, every 2nd (4 planes)`?).

## 2. Review images in Whole volume runs

Facts: the processed image and the label image are stacks (page k = plane k); one cell is one 3-D object with
one CSV row; the overlay PNG is a projection.

Draft:
- The Z bar's `Show` keeps four values. **As measured** means the volume, which cannot be drawn on a 2-D canvas,
  so As measured shows a plane (the bar's slider is live in As measured) with that plane's slice of the 3-D
  mask, solid outlines, edit tools enabled and addressed to that plane. Max / Mean projection views show the
  projected footprint of each 3-D mask, dashed, look-only.
- Chip: `Plane 6 of 11 · measured as a whole volume` / `Max of 11 planes · measured as a whole volume`.
- Cell tiles (Cell Browser, Scatter popup, Saved Cells): the cell's own centre plane, labelled `Z:6/11`.
- Corrected / flat-field Stage options exist per plane, so Stage is not forced to Raw in plane view.
- New measured columns (volume, Z centroid, Z extent) appear in the property pickers; Spatial gets a
  `2-D / 3-D` choice.

OPEN B1. Is "As measured" still the right word when the slider is live under it, or should Show read
`Plane / Max projection / Mean projection` in a volume run (three values, no As measured)?
OPEN B2. Where does a mask edit on one plane of a 3-D object say what it does to the object (edit this plane
only; delete removes the whole object)?

## 3. Review images in Each plane separately runs

Facts: every plane has its own mask and its own rows. There is no single measured image.

Draft:
- `Show`: `Plane` (default, with that plane's own mask, solid, editable) / `Max projection` / `Mean projection`
  (look-only, no outlines at all, because no mask belongs to a projection).
- The image viewers' plane follows the **shared focus plane** (§4) and writes it, the way the image tabs and
  plots share a timepoint today; so stepping the Z bar also moves the plots' fixed plane. (This reverses the
  first review's "display plane is session-only and never shared with data" for this one mode, because here
  the plane *is* data.)
- Chip: `Plane 6 of 11 · measured per plane`.
- Cell tiles show the plane the row belongs to, labelled `Z:6/11`.
- A focused / saved / overridden cell is identified by (well, FOV, timepoint, plane, id); the inspector shows
  `Plane 6`.

OPEN C1. Should the image viewers and the plots share one focus plane in this mode (draft: yes), and does the
plane reset to the middle plane or plane 1 on opening a dataset?
OPEN C2. What a default-opened per-plane dataset shows before the user has touched anything: the draft says the
focus plane as a filter on every tab, never planes pooled. Which plane, and how is it announced?

## 4. Plane as a plot variable (Each plane separately only)

How timepoint appears today, per tab (surveyed; this is the pattern plane must follow):

| Tab | Timepoint today | Plane, as drafted |
|---|---|---|
| Heat Map | one timepoint, a CHOICE in the control band; follows the shared focus timepoint | one plane, a CHOICE beside it; follows the shared focus plane |
| Bar Plots | MULTI picker; `Group by: well / timepoint` | MULTI picker beside it; `Group by` gains `plane` |
| Line Graphs | always the x axis; no control | `X axis: timepoint / plane` (plane as x needs a fixed timepoint); otherwise a fixed plane CHOICE |
| Response Curves | MULTI picker; one curve per timepoint | MULTI picker; one curve per (timepoint, plane) |
| Scatter (per cell) | MULTI picker; `Color by timepoint` | MULTI picker; `Color by plane` |
| Scatter (aggregate) | MULTI picker | MULTI picker |
| Distribution | one timepoint, follows the focus | one plane, follows the focus plane |
| Statistics | one timepoint | one plane |
| Multivariate | list (empty = all); `Color by` and facet row/column include timepoint | list; `plane` joins Color by and facets |
| Spatial | one timepoint | one plane |
| Batch Export | shared multi-select; bar `multi_tp`; scatter `split_tp` / `color_tp` | the same three for plane |
| Review CSV, Cell Gating optimizer | one timepoint filter | one plane filter |

Shared pieces: `PlotState.focus_plane` beside `focus_timepoint`; the multi-pickers made dimension-generic; plane
numbers 1-based on screen. Controls are **hidden** on datasets that are not per-plane.

The switch: **Planes: each / mean over planes**. Under "mean over planes" a value is the unweighted mean, over
planes, of each plane's own aggregate (cells cannot be followed between planes, so there is no per-cell mean);
counts are the mean per plane, never a sum. Per-cell views (Scatter per cell, Distribution, Multivariate,
Spatial points, beeswarm / violin layers) cannot honour it and show it disabled with the reason.
Details / saved-figure note: `Mean over planes 3 to 9 of each plane's mean` and, when on, `Error bars: SEM
across replicates` or `… across planes`.

OPEN D1. Most control bands are one row and "already full" (first review). Where do eleven new plane controls
go: beside each timepoint control, in a combined `Timepoint · Plane` popover, or in one shared plane control in
the plot band common to all Plotting leaves?
OPEN D2. Is the mean-over-planes switch one shared control for all plots (like the shared Screen / Publication
toggle) or per tab? Where does it live, what is it called, and what do the disabled per-cell tabs say?
OPEN D3. Under the mean switch, which spread is the default error bar: across replicates (today's meaning) or
across planes? How is the non-default offered without a second meaning of the existing SD / SEM control?
OPEN D4. Gates, ON thresholds, size classes and the debris gate are per channel with no timepoint dimension
today. Parity means one threshold for all planes, although out-of-focus planes are dimmer. Recommend: global
(parity) with a visible note, or per plane?
OPEN D5. Field exclusions and QC Triage verdicts are per (well, field, timepoint). Per plane too, or a field is
excluded across all its planes?
OPEN D6. Naming: `Plane`, `Z-plane` or `Z` as the control label next to `Timepoint`; and the CSV column's
display name.
OPEN D7. Fold-change baseline timepoint and the time-axis rescale have no plane counterpart in the draft. Is a
written "does not apply" acceptable (CLAUDE.md §7.11 says an exclusion of a user-visible control is the user's
decision), and how should it be put to the user?

## 5. Datasets tools: Z-plane options beside channel / timepoint options

Inventory result (what exists today → drafted Z counterpart):

- **Converters (ND2, CZI, OME-TIFF)**: `Keep every nth timepoint` → `Keep every nth Z-plane`; the timepoint
  picker (tick list; all ticked = no selection; a restored token the source lacks is kept and marked) → a
  Z-plane picker with the same rules. Beside the first review's `Z stacks: Keep all planes / Max projection
  only`. Readout: `11 Z-planes, every 2nd kept (6) · about 6× the size`. Keeping every nth plane multiplies the
  Z step, and the record stores original plane indices.
- **Subset**: tick lists for wells, timepoints, FOVs, channels → a Z-planes tick list. Subset copies members
  byte for byte today; cutting planes rewrites every TIF, and Subset on an analysed dataset would refuse a
  plane cut unless the results are per-plane (the numbers were measured on planes being removed).
- **Concatenate**: preview states channels / timepoints per source and refuses on `COMPAT_KEYS` → preview adds
  plane count, Z step, Z handling; differing handling refuses, differing Z step warns in the existing scale
  warning, differing plane count warns. Nothing is joined along Z.
- **Merge Plates**: has no pre-run preview today; calibration conflicts refuse → Z step joins that conflict.
- **Validate**: findings per well → `short_stack` finding (`A03 FOV 2, 4 h: 9 of 11 planes`); no auto-repair.
- **Zip Loose Folder**: schema field `Z plane` (first review).
- No counterpart, with a written reason: Watch Folder, channel roles, FOVs per well, OME frame order,
  Concatenate's time gap.

OPEN E1. Three Z controls in one converter card (`Z stacks`, `Keep every nth Z-plane`, the plane picker): order,
grouping, and what hides when `Max projection only` is chosen. Does max-project-only still honour the stride
and the picker (project over the kept planes)?
OPEN E2. Wording that keeps "plane written" (progress counts of image planes) apart from "Z-plane".
OPEN E3. The Subset refusal wording, and whether a plane cut on an analysed 2-D-projection dataset should be
refused, or allowed with the results dropped.

## 6. Nanowell mode on stacks

Design from the survey: split **geometry** (tile plan, registration, montage, lattice, addresses, identity over
time — computed once, on one 2-D "geometry image" per tile: the phase channel's best-focus plane) from
**measurement** (segmentation, counts, fluorescence, rim focus — per the Z handling).

- Each plane separately: every nanowell (site) has one row per plane; cell rows gain the plane.
- Whole volume: one site row; cells counted once by XY centroid.
- Nanowells page: a `Plane` control wherever it has a timepoint control, plus the mean-over-planes switch for
  its statistics; the montage shows the geometry image by default and says so
  (`Located on the phase best-focus plane`).

OPEN F1. What "cells in this nanowell" means per plane to a user (the same cell is seen on several planes), and
how the page prevents summing counts over planes.
OPEN F2. Where the page states which image the wells were located on vs. which was measured.

## 7. Tracking on stacks

- 2-D handlings: tracks are made on the reduced nuclear image; films show it. (No new UI.)
- Whole volume: tracks through 3-D objects (3-D centroids; XY drift from projected masks); the film and editor
  show a projection with footprints, look-only for geometry edits; the inspector shows `Z` position in µm.
- Each plane separately: OPEN G1 — (a) each plane tracked independently (a `Plane` control on the Tracking page
  picks which plane's tracks are shown; a cell's track exists only within one plane), or (d) link the plane
  masks into 3-D objects first and track as a volume (per-plane rows then carry a track through the linked
  object). Recommend from the user's point of view.

## 8. Old page-0 wells

`Measured on: plane 1 (earlier version)` in Pipeline info; the on-image chip `As measured · plane 1 of 11
(earlier version)`; plots' Details say the same. OPEN H1: should a dataset that mixes such wells with re-run
wells show a banner, and where?

## What to return

1. A decision for each OPEN item (A1–H1), each with one sentence of reason grounded in how the app already
   behaves (cite file and symbol where you read it).
2. Placement: an updated version of the §6.2 table for every new control above.
3. Strings: an updated §6.3 table for every new label, option, tooltip, disabled reason, chip, Details line and
   refusal — following the house vocabulary in §6.3.
4. Rules: what §6.4 (displayed against measured) becomes in a Whole volume run and in an Each plane run.
5. Phone layout for each new surface (§6.7's rules; CLAUDE.md §7.10).
6. Risks the draft has missed (the first review found ten; §6.9).
7. Acceptance checks observable on screen for each new surface (§6.10's form).
8. Which §6 statements are now wrong and must be rewritten, by subsection number.
9. What you did not read.
