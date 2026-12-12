# Z stacks in All-Well — draft design for UX / UI / design review

## What exists today
- Converters (Datasets pane: Convert ND2 / CZI / OME-TIFF) max-project every Z stack when they
  write the dataset. Nothing records that it happened except a log line and help text.
- Loose multi-page TIFs: the pipeline silently measures page 0. Review's decoder silently
  mean-projects a 3- or 4-plane stack (it thinks it is RGB) and garbles any other depth.
- Every image is identified by (experiment, channel, well, fov, timepoint). No Z anywhere.

## Planned data model
- A dataset keeps one multi-page TIF (axes ZYX) per (channel, well, fov, timepoint). Z is an axis
  *inside* an image, never part of its name, so every existing key stays as it is.
- Loose per-plane files with a z token get a new `z` filename-schema field and are assembled into
  stacks by Zip Loose Folder.
- `in/acquisition.json` gains Z step (µm) and plane count; `pipeline_info.json` gains
  `z_planes`, `z_handling`, `z_range`, `z_step_um`.

## Planned modes (run-time, Analyze pane) — replaces the mandatory import-time projection
`Z handling`:
1. Max projection (default; what every converted dataset got until now)
2. Mean projection
3. Sum projection
4. Best-focus plane (sharpest plane per field, picked on the nuclear channel, used for all channels)
5. Single plane (user picks index)
6. Volumetric (3-D): segment and measure in 3-D (Cellpose only; StarDist/classical are 2-D)
Optional `Z range` (first–last plane) applies to all modes.
Modes 1–5 produce today's 2-D outputs (2-D masks, overlays, same CSV columns) plus a record of
what was done. Mode 6 produces 3-D label stacks, new columns (volume, centroid Z, Z extent) and
2-D shape columns measured on the max-projected footprint.

## Planned UI, surface by surface

### Datasets ▸ Convert ND2 / CZI / OME-TIFF ("Conversion options" card)
- New choice `Z stacks`: "Keep every plane" (new default) / "Max-project now".
- Shown only when the scanned file has more than one plane. Readout line gains
  "11 Z-planes · kept (dataset ≈ 11× larger)" or "· max-projected".
- Existing help text that promises max projection is rewritten.

### Datasets ▸ Zip Loose Folder
- Schema picker gets a "Z plane" field. Readout: "… 11 Z-planes per image, will be stacked".
- Multi-page TIFs are detected (page count probe) and reported: "multi-page: 11 planes".

### Datasets ▸ Validate / Subset / Concatenate / Merge Plates
- Validate reports ragged Z depth and a dataset whose Z handling differs from another's.
- Concatenate / Merge refuse to combine results measured with different Z handling.

### Analyze form
- Detection: when the input scan finds stacks, the layout readout says
  "Z stacks: 11 planes (0.5 µm step)".
- New control group "Z stack" (proposed: in "Image correction", first row, because it changes
  pixels before any correction). Hidden — or disabled with a reason? — when the input has no stacks.
  - `Z handling` combo (six modes above).
  - `Plane` stepper, only for Single plane.
  - `Z range` two steppers / range slider, behind an "Advanced" disclosure.
  - Volumetric reveals: `Z step (µm)` (prefilled from acquisition record, editable), and forces
    Segmentation engine to Cellpose with an inline explanation; conflicts with Nanowell mode,
    tracking, smFISH and tile registration are stated at the control, not discovered at run time.
- Folded section summary shows "Z: max projection (11 planes)".
- Presets save Z handling; "load these settings" restores it.
- Preflight headline warns on scale: "Volumetric: ≈ 11× memory per worker; workers reduced to N".

### Review — shared "Z bar"
One reusable control, same in every image viewer:
  [ Plane ◂ 6 / 11 ▸ ━━━●━━━ ]  [ Projection ▾: Plane · Max · Mean ]
- Lives beside each viewer's timepoint control. Remembered app-wide (one current plane and one
  display projection shared by all viewers, like the shared LUT), saved with the dataset's view state.
- Keyboard: `[` and `]` step planes; wheel with a modifier scrubs.
- Hidden when the dataset has no stacks (one plane, or projected at import).
- A caption chip on every image and every exported image says what is shown:
  "max of 11 planes" / "plane 6 of 11" / "best-focus plane (4)".
- "What was measured" vs "what is displayed": processed images and masks from a projected run are
  2-D; raw channel views can still scrub the stack. When the display differs from what the run
  measured (e.g. viewing plane 3 while the run measured the max projection) the mask outline is
  drawn with a "measured on: max projection" note.

Per tab:
- Image Browser ▸ Segmentation: Z bar next to FOV / timepoint menus. Volumetric: mask outline is
  the plane's slice of the 3-D label; mask editing edits the current plane only (v1) with a
  "this plane only" note.
- Image Browser ▸ Image Table: "Z" becomes a layout dimension (rows / columns / fixed filter), and
  movie mode can play through Z as well as time.
- Image Browser ▸ Cell Browser: each tile shows the cell at its own centre plane (volumetric) or
  the run's projection; a tile-level toggle for projection.
- Image Browser ▸ Playground: Z bar; preview segments exactly what the run would (same Z handling
  control as Analyze, synced by "Send to Analyze").
- smFISH: Z bar; spot counts in volumetric runs are 3-D counts; display is a projection by default.
- Tracking viewer/editor: film uses the run's projection (2-D); volumetric tracking is out of scope
  for v1 and the page says so.
- Nanowells: projection modes only; the page states the Z handling in its Details.
- Scatter cell popup / Saved Cells thumbnails: same rule as Cell Browser tiles.
- Home ▸ Pipeline Info: rows "Z planes", "Z handling", "Z range", "Z step".
- Home ▸ QC Triage: best-focus mode adds "chosen plane" per field; a field whose best plane is the
  first or last plane is flagged (the stack probably missed focus).
- Plotting tabs / Statistics / Multivariate / Response / Batch Export: no new controls. Volumetric
  adds metrics "Volume", "Centroid Z", "Z extent" to the property pickers. Figures' Details text
  names the Z handling.
- Spatial: 2-D / 3-D toggle when volumetric columns exist (3-D uses µm with the Z step).
- Review CSV: new columns appear; no new control.
- Saved Plots: unchanged. Batch Export image panels: carry the caption chip.

### Phone layout
- Z bar joins each page's ⚙ Controls sheet; plane stepping by swipe-up/down on the image is proposed.

## Questions for the reviewer
1. Is one shared app-wide "current plane" right, or should each viewer own its plane?
2. Hidden vs disabled-with-reason for Z controls on a dataset without stacks.
3. Where exactly should `Z handling` sit in the Analyze form, and how should Volumetric's
   restrictions be communicated?
4. Naming: "Z handling", "Z stack", "Volumetric (3-D)", "Best-focus plane", "Keep every plane".
5. How to keep "displayed" vs "measured" from misleading (the app's rule: degraded or substituted
   output must never be indistinguishable from good output).
6. Default at import: keep every plane (≈ N× disk) or keep projecting?
7. Anything in the Image Table "Z as a dimension" idea that will collapse on a phone or overload
   the builder.
