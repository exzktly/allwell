# Z stacks, second design review: the two all-planes modes, plane as a plot variable, Datasets Z options

Read-only review of `/tmp/claude-0/s/965629431244/scratchpad/zstack_design_draft_v2.md` against `_Docs/Markdowns/Z_STACK_TRACKER.md` §2, §3.5, §6, §8, §8a and the code. Nothing was edited or run. Each code claim is tagged **read** (file:line, approximate to a few lines) or **inferred**. §8 and §8a are treated as fixed.

Five things the draft gets wrong about the app, which change several answers:

1. **The image tabs and the plots do not share a timepoint today.** `set_focus_tp` is called only from Heat Map, Distribution and their persistence (read: `review/features/heatmap/controller.py:239-249`, `review/features/distribution/controller.py:354-363`, `review/persistence/heatmap_layouts.py:274-295`, `review/features/distribution/view_state_io.py:36-48`; a grep of `review/` found no other caller). The draft's premise for C1 ("the way the image tabs and plots share a timepoint today") is false.
2. **The shared focus timepoint is shared by two tabs, not by all of them.** `timepoint_sync.py:1-14` names "the Heat Map slider and the Distribution combo"; `PlotState.focus_timepoint` is "the default the multi-select tabs seed from" (read: `review/core/plot_state.py:255-263`). Statistics, Spatial, Multivariate and Nanowells each bind their own (`stats.timepoint`, `spatial.timepoint`, `multivariate.timepoint`, `nanowell.timepoint`; read: `stats/controls.py:104`, `spatial/controls.py:287`, `multivariate/controls.py:181`, `nanowell/controls.py:445`).
3. **The control band is not one fixed row.** Its scope zone is a `FlowLayout` that wraps to a second line (read: `widgets/control_band.py:1-22`). "Already full" means "will wrap", not "will break". §6.2 repeats this error.
4. **Multivariate's Timepoint is a CHOICE whose first entry is `All timepoints`**, not "a list (empty = all)" (read: `multivariate/controls.py:128, 181-182`).
5. **Nothing on screen is called "Force".** Run scope's choice reads `Skip it` / `Fill in what's missing` / `Redo it`, plus a "Force these wells" field (read: `analyze/advanced_controls.py:109-113, 127-128`). Every new string that tells the user how to re-measure must say `Redo it`.

---

## 1. Decisions for each OPEN item

| ID | Decision | Reason, grounded |
|---|---|---|
| **A1** | **One choice, six values, two captions inside the list**: caption `One image per stack` over Max projection, Mean projection, Best-focus plane, One plane; caption `Every plane` over Whole volume (3-D), Each plane separately. No second control. | The spec system already has a caption row for a choice: `ui.controls.spec.heading()` ("a disabled row of the combo") and `separator()` (read: `ui/controls/spec.py:138-156`); Multivariate's Features list uses `heading(family)` (read: `multivariate/controls.py:120`). One control matches one CLI option and §8 Q4c ("one setting"); two controls would create combinations to explain. Inferred: `analyze.form_controls.options()` builds plain `Option`s from pairs (read: `form_controls.py:104-106`), so the card passes `Option` objects directly for the two captions. |
| **A2** | Row **`Use every nth plane`**, directly under **Planes**, in the Z stack card (not Advanced), visible for every value except *One plane*. Converter keeps **`Keep every nth Z-plane`**. A read-only line under the two rows states the result in original plane numbers. | It changes which pixels are measured, so it belongs with the measurement, as *Pool replicates* was moved to Data "because it changes what each number is" (read: `barplot/controls.py:164-167`). "Keep" (import discards) against "Use" (run reads) is the wording that keeps the two strides apart; the converter label mirrors `Keep every nth timepoint` (read: `datasets/core/packed_form.py:86-87`). The compounding is answered by the readout, not by a label: see strings. |
| **A3** | `Whole volume (3-D) · 11 planes · 0.5 µm apart` · `Each plane · 4 of 11 planes (3 to 9, every 2nd)` · when the step is unknown `Whole volume (3-D) · 11 planes · Z step not set`. | The folded header is a short muted line that names the one or two decisions (read: `analyze/section_summaries.py:1-17`, examples "None · Rolling disk"); a missing Z step under Whole volume is a decision still owed, so it is in the line. |
| **B1** | **Overrule the draft. In a Whole volume run *Show* has three values: `Plane` (default), `Max projection`, `Mean projection`. No `As measured`.** The chip carries "measured as a whole volume" in every view. | "As measured" with a live slider under it is two meanings of one word; §6.5 says choosing As measured greys the slider. What must survive from §6.4 is the look-only rule, not the label: a plane view shows true slices of the measured object (solid, editable), a projection shows footprints (dashed, look-only). |
| **B2** | Three places, all text: (a) a one-line notice in the tool row while an edit tool is armed: `Editing plane 6 of 11. A cell here is one object through its planes.`; (b) the delete tool's tooltip and status line: `Delete removes the cell from every plane (4 to 8).`; (c) after an edit, the status line: `Cell 41 reshaped on plane 6. Volume and Z extent re-measured.` An edit that would cut an object in two is refused with `This would split cell 41 into two objects. Erase it on every plane, or delete it.` | The app says what a tool will do at the tool, and refuses rather than guesses: the edit-tools-disabled reason in §6.3 lives on the tool; Tracking already has a mask notice module beside its editor (read, name only: `review/features/tracking/_mask_notice.py`). A confirm dialog is not the house pattern for per-stroke edits (inferred). |
| **C1** | **Overrule the draft. No.** The image viewers keep their own plane (session-only, on `ImageViewState`, as §6.1 decided). The plots share a focus plane among themselves exactly as they share the focus timepoint. The two meet only through **cell focus**: opening a cell from a plot takes the viewer to that row's plane, and `Show in plots` is not added. | Parity with timepoint is the user's decision (Q12), and timepoint is not shared between viewers and plots (finding 1). Sharing would also make every `,` / `.` key press re-aggregate every visible plot: `set_focus_tp` emits `plot_options_changed` so "visible scopes redraw" (read: `review/core/timepoint_sync.py:66-85`), against a scrub that §6.5 throttles to 100 ms for one image decode. |
| **C2** | The plots' focus plane, when unset, is **the middle plane of the planes the run measured** (for an even count, the lower middle: 6 of 12). The viewer opens on the same plane. Announced by the visible `Plane` control on every tab, by the on-image chip, and by one line in each figure's Details: `Plane 6 of 11 (one plane of 7 measured)`. Never pooled. **Needs the user** (below). | For timepoint, "None means not yet chosen: each tab falls back to its own default (earliest / first available)" (read: `plot_state.py:255-263`; `heatmap/controller.py:227-236`). Plane 1 is the worst-focused plane of most stacks, so the timepoint rule ("first") is the wrong mirror; this is a default that decides what every plot shows on first open, so it is the user's (CLAUDE.md §7.11). |
| **D1** | **Beside each timepoint control, same kind, same home.** Where Timepoint is a band `CHOICE` (Heat Map, Distribution, Statistics, Spatial, Multivariate, Nanowells), `Plane` is a band `CHOICE` in the same band *group* as Timepoint so the pair wraps together. Where Timepoints is a `MULTI` on the Data page (Bar, Response, both Scatters), `Planes` is a `MULTI` at `k.data("Planes")` with a `plain_picker` button beside the Timepoints button. Not a combined popover, not one shared band control. | The band wraps (finding 3), and a group keeps two controls in one flow item: Nanowells puts Well and Timepoint in `k.band("where")` (read: `nanowell/controls.py:440-448`; `spec.py:97-100`). The pickers are already one helper, `multi_pickers.plain_picker` (read: `review/core/multi_pickers.py:21-31`). A single shared control cannot serve both arities, which is why timepoint has none. |
| **D2** | **One shared control**, built exactly as *Observations* is: a Data row `Combine planes: Each plane ›` whose page holds one `SEGMENTED` (`Each plane` / `Mean over planes`), state on `PlotState`, on the Plotting band's binder; each Plotting leaf **declares in its registry descriptor** whether it can average over planes, and a leaf that cannot shows static text instead of the row. Statistics, Nanowells and Batch Export panels render the same spec. | This is the existing pattern for "a mode every plot shares and some plots cannot honour": `plotting_band.OBSERVATIONS` + `make_mode_row` (read: `review/core/plotting_band.py:126-166`), the leaf declaration `FeatureDescriptor.observations` held by a test (read: `review/core/feature_registry.py:178-181`), and the static sentence `Observations: cells — no nanowell view for this plot` (read: `review/core/observation_band.py:1-28`). Per-tab switches would leave Heat Map on a mean and Bar on plane 6 with nothing on either saying so. |
| **D3** | Default spread under the mean is **across replicates (today's meaning)**. Across planes is a second switch, **`Spread across planes`**, beside `Spread across FOVs` in the shared Statistics panel, visible only when *Combine planes* is *Mean over planes*, off by default, and disabled with a reason while `Spread across FOVs` is on (and the reverse). The `Error band` SEM / SD control keeps its one meaning (which statistic); the two switches say *over what*. | `statistics_specs.specs()` already separates the statistic (`Error band`, SEM / SD) from the unit (`Spread across FOVs`) (read: `review/core/statistics_specs.py:50-62`). A figure's `±` is labelled from `spread_kind_label` (read: `plot_state.py:53-68`), which gains the unit. **Needs the user** on one point: planes are not independent samples, so SEM and the 95 % CI option (`bar_err_kind`, read: `plot_state.py:22-50`) across planes overstate certainty. |
| **D4** | **Global (parity), with a visible note.** One gate, one ON threshold, one size class and one debris gate per channel for every plane. Note in the *ON threshold* row's tooltip, in Cell Gating, and in Details of any "fraction above" figure. **Needs the user.** | The ON cutoff is one number per channel with no timepoint dimension (read: `plotting_band.py:138-146`, `ON_CUTOFF`), and a figure already carries a sentence when a cutoff misleads (`ON_CUT_NOT_SET_NOTE`, read: `review/core/threshold_note.py:1-14`). Per-plane thresholds would multiply every gate file by the plane count and have no timepoint precedent. |
| **D5** | **A field is excluded across all its planes.** QC Triage keeps one row per (well, FOV, timepoint); per-plane findings go in **Problem** as text (`Out of focus on planes 1, 2 and 11 of 11`). Leaving planes out is done with the plane pickers or the run's *Planes* row, not with exclusion. **Needs the user.** | §6.2 already rules "QC Triage: no new column, the text goes in Problem"; a field is a place on the plate, and the reasons a field is thrown out (debris, bubble, edge) hold through depth. Triage code was not read. |
| **D6** | Control label **`Plane`** (single) and **`Planes`** (multi), next to `Timepoint` / `Timepoints`. Options in grouping, colour and facet lists: **`Plane`**. Figure axis title: **`Z-plane`**. Counts: `Z-plane(s)` (§6.3). Options in a list are bare original plane numbers (`3`, `5`, `7`), never renumbered. CSV column: **`z_plane`, 1-based**. **Needs the user** on the CSV base. | §6.3 already uses `Plane` for the Analyze row and the chip; band captions sit above compact combos (`compact=True`, read: `heatmap/controls.py:215-217`), so the short word fits. An axis title is read outside the app, so it carries the `Z-`. The tracker's L2 says the column is 0-based: Review CSV shows file values, so a person would read 0-based numbers beside 1-based controls, against §6.3's own rule. |
| **D7** | **A written "does not apply" is not acceptable for the baseline, and is acceptable for nothing until the user has chosen.** The existing fold-change controls must be *honoured* per plane (each plane's value against its own value at the baseline timepoint); the order under *Mean over planes* is a choice; a "baseline plane" and a µm axis are new offers. **Needs the user**, as one multiple-choice question (below). | CLAUDE.md §7.11 #3: if the specific mathematical reason a control cannot apply cannot be written, it applies. It can be written for neither: `Baseline` normalises "each bar / curve against its own value at the reference timepoint" (read: `review/core/fold_change_specs.py:45-46, 146-149`), which is well defined per plane; the time rescale changes only what a *time* axis prints (read: `plot_state.py:155-175`), so it is untouched when x is plane, but its plane counterpart (print depth in µm from the Z step) exists. |
| **E1** | Order in *Conversion options*, after the timepoint rows: **`Z stacks`** → **`Keep every nth Z-plane`** → **`Z-planes`** picker. **Nothing hides under `Max projection only`**: the stride and the picker stay and decide which planes are projected; the readout says so. | The page already pairs a stride with a tick picker for timepoints (read: `packed_form.py:86-87`; `datasets/core/timepoint_picker.py:1-17`), and a restored job's selection that the form hid would be ignored without a word, which that module's docstring exists to prevent ("kept and listed … rather than silently dropped"). How the timepoint stride and picker compose was not read; Z uses the same rule. |
| **E2** | On screen, a unit of conversion progress is an **`image`** (`1,240 of 5,280 images`); **`Z-plane`** is used only for depth. No user-visible string says "planes written". | The workers "report planes" as their progress unit (read, comments only: `datasets/nd2_import/view.py:496`, `datasets/czi_import/view.py:611`, `pipeline/explode_common.py:45`). Whether that word reaches the screen today was **not** established: a grep of `datasets/` found it only in comments and docstrings. R4's collision check covers it. |
| **E3** | **Refuse, do not drop.** The `Z-planes` list is shown for an unanalysed source and for an *Each plane separately* dataset (rows filtered to match); for any other analysed dataset the heading stays, with the reason in the help role and no ticks. Kept planes keep their original numbers. **Needs the user** only if dropping results is wanted. | Subset already withholds a cut the tables cannot follow: "Only an in-only source can be cut by channel: an analysed one's tables are per channel" (read: `datasets/subset/view.py:208-218, 697-703`), and "nothing is relabelled" is its stated promise (read: `view.py:160-162`). Dropping results under **Edit in place** (read: `subset/controls.py:100-101`) would destroy an analysis from a tick list. The Channels row is hidden silently; for planes show the reason, because here the user can see the planes exist. |
| **F1** | On the Nanowells page a per-plane count is always worded with its plane: metric label `Cells on plane 6`; under the mean `Cells per plane (mean of 7)`. The page shows **one plane or the mean, never a sum**: `Plane` joins Well and Timepoint in the band's `where` group; no "All planes" entry. A one-line note in Details: `The same cell can appear on several planes. For one count per nanowell, run Whole volume (3-D).` | Well and Timepoint are the page's "where" (read: `nanowell/controls.py:440-448`); a third coordinate belongs with them. Summing is prevented by not offering it, as the Observations toggle "is not offered and its absence is explained" (read: `observation_band.py:9-10`). The page's statistics (moving average, cohort, baseline; read: `nanowell/controls.py:453-474`) are all honoured per plane (CLAUDE.md §7.11). |
| **F2** | Two places: a neutral chip on the montage, `Located on phase, best-focus plane · showing GFP, plane 6 of 11`, and a row in Home ▸ Pipeline info, `Nanowells located on`. Details of every Nanowells view repeats the first half. | §6.4 rule 2 (a neutral `StatusChip` states the view; tones read at `widgets/status_chip.py:31`) and rule 9 (the absence of a control is not the message). |
| **G1** | **(a) Each plane tracked independently**, with a `Plane` control first in the Tracking band, a `Plane` column in the table, and no summary that pools planes. **Needs the user.** | It is the only reading consistent with §8 Q4b ("cell 7 on plane 3 is not cell 7 on plane 4") and with L4c ("cells cannot be followed between planes"); (d) would create a cross-plane identity on one page that every other page denies, and is Whole volume with the linking engine under another name. The cost to the user must be said: a cell that drifts out of a plane ends its track there. |
| **H1** | **Yes.** An `attention`-tone notice on Home, a row in Pipeline info, the same sentence in Details of every figure that includes such a well, and a `Show wells` action that selects them on the plate. | A dataset mixing page-0 wells with projected wells is the within-dataset form of what §6.4 rule 8 refuses between datasets. Home is where the dataset's completeness is reported (inferred from `advanced_controls.py:52-57`; Home's code was not read). `attention` is an existing tone (read: `status_chip.py:31`). |

### Questions that need the user

- **C2.** *On first opening an Each plane separately dataset, which plane do the plots and the image show?* (a) the middle measured plane (recommended); (b) plane 1, as timepoints open on the earliest; (c) the mean over planes on the tabs that can, the middle plane on the rest.
- **D2 (sub-question).** *Which planes does "Mean over planes" average?* (a) every plane the run measured (recommended: one meaning, no extra control); (b) a shared tick list of planes on the same page as the switch; (c) each tab's own `Planes` ticks.
- **D3.** *When the error bar is taken across planes, which statistics are offered?* (a) SD, SEM and 95 % CI, each labelled "across N planes" (recommended, with the manual saying planes are not independent samples); (b) SD only, the other two disabled with that reason; (c) no across-planes error bar.
- **D4.** *Gates, ON thresholds, size classes and the debris gate in a per-plane dataset:* (a) one per channel for every plane, with a note that planes away from focus are dimmer (recommended); (b) one per channel per plane; (c) one per channel now, per-plane auto-threshold as later work.
- **D5.** *Excluding a field in a per-plane dataset:* (a) removes all its planes; plane-level problems are listed in the Problem text (recommended); (b) exclusion is per plane; (c) both: a field-level exclude plus a per-plane one.
- **D6.** *The plane column in the CSV:* (a) `z_plane`, counted from 1, matching the screen (recommended); (b) `z_plane_index`, counted from 0, matching `pipeline_info.json`, with Review CSV showing the file's value unchanged.
- **D7.** *Fold change and axis units with planes.* Tick any: (a) the existing Control and Baseline apply within each plane, and under Mean over planes the mean is taken first and the fold change second (recommended); (b) as (a) but fold change first, mean second; (c) add a **Baseline plane** (each value divided by its own value at a chosen plane); (d) when x is plane, offer the axis in µm from the Z step (recommended as later work); (e) neither (c) nor (d), stated in the manual as not offered.
- **E3.** *Cutting planes from a dataset analysed on a projection or as a volume:* (a) refused, with the reason (recommended); (b) allowed in a copy with the results left out and the copy marked unanalysed; never in place.
- **G1.** *Tracking in Each plane separately:* (a) each plane tracked on its own; a track lives in one plane (recommended); (d) planes linked into 3-D objects first, one track per object; (c) track one chosen plane only.

---

## 2. Placement (extends §6.2)

| Surface | Control | Where, and what it mirrors |
|---|---|---|
| Analyze ▸ Z stack card | `Measure on` | first row; one `CHOICE` with two `heading()` captions (`spec.py:154`) |
| | `Plane` | only for *One plane* (unchanged) |
| | `Planes` | hidden for *One plane* (unchanged) |
| | `Use every nth plane` | new row under `Planes`; hidden for *One plane*; a per-row `visible=` predicate as in `analyze/qc_controls.py:60-100` |
| | planes readout | a help-role label under the two rows, shown by the section as `qc_section`'s hints are (read: `qc_controls.py:15-18`) |
| | `Z step (µm)` | only for *Whole volume* (unchanged) |
| | phase note, per-plane note | help-role labels at the foot of the card, same mechanism |
| Analyze ▸ Advanced | `Planes limit` | after `Wells in parallel` / `Max tile size` (read: `advanced_controls.py:87-96`), built with the same `row_text` helper; visible only when the input has stacks. It is counted by the card's "N changed" summary (read: `section_summaries.py:55-88`) |
| Analyze ▸ preflight | cost and refusal lines | the existing preflight list (`analyze/preflight.py`, not read) |
| Convert ND2 / CZI ▸ Conversion options | `Z stacks`, `Keep every nth Z-plane`, `Z-planes` picker | in that order after `Keep every nth timepoint` and the timepoint picker (read: `packed_form.py:84-90`). The picker is a sibling of `TimepointPicker` (read: `timepoint_picker.py:30-45`), hand-built by the page as that one is (`packed_form.py:10-11`). All three visible only when the scan found more than one plane; locked while converting (`_locked`, `packed_form.py:48-49`) |
| Convert OME-TIFF | the same three, same strings | its own form (`datasets/ome_import/controls.py`, not read) |
| Subset | `Z-planes` heading, hint, flow of ticks | after `FOVs`, before `Channels` (read: `subset/view.py:190-218`); shown or replaced by the reason per E3 |
| Concatenate | plane count, Z step, handling per source; warnings | the existing preview and its one warning sentence (`scale_warning`, read: `concatenate_compute.py:511`, joined at `:715-721`); handling joins `COMPAT_KEYS` (read: `datasets/core/dataset_paths.py:562`) |
| Merge Plates | Z step conflict | the existing calibration refusal (not read) |
| Validate | `short_stack` finding | the findings list (not read) |
| Segmentation / Playground / smFISH | Z bar | under the image (unchanged). In an all-planes run *Show* has three values |
| Segmentation | edit notice | the tool row, beside the edit tools |
| Image Table | Fixed chip | unchanged in placement; **rename the chip `Plane`** so the app has one word (§6.2 says `Z`) |
| Heat Map, Distribution, Statistics, Spatial, Multivariate | `Plane` `CHOICE`, `compact=True` | the band, in one band group with `Timepoint` (`k.band("where")` pattern, `nanowell/controls.py:440-448`). Heat Map and Distribution read and write the shared focus plane as they do the focus timepoint; the other three hold their own, as they do for timepoint |
| Bar Plots, Response Curves, Scatter (both) | `Planes` `MULTI` | `k.data("Planes")`, a `plain_picker` button beside the Timepoints button (read: `barplot/controls.py:157-159`, `response/controls.py:181-183`, `scatter/controls.py:269-273`) |
| Bar Plots | `Group by` gains `Plane` | the existing `SEGMENTED` on Appearance ▸ Display (read: `barplot/controls.py:161-163`); three segments is within `SEGMENTED_MAX = 5` (`spec.py:92`) |
| Line Graphs | `X axis` (`Timepoint` / `Plane`) and a fixed `Plane` or `Timepoint` `CHOICE` | the band. Line Graphs has no spec module today (read: `statistics_specs.py:11-12`), so this is its first; the fixed control shown is the dimension not on the axis |
| Scatter (per cell) | `Color by` | replaces the `Color by time` switch (read: `scatter/controls.py:282-284`) with a `SEGMENTED` `Sample` / `Time` / `Plane` **on per-plane datasets only**; one selector rather than two switches that cannot both be on (the rule stated at `barplot/controls.py:168`) |
| Multivariate | `Plane` in `Color by` and in Rows / Cols | `COLOR_BY`, `FACET_FACTORS` (read: `multivariate/controls.py:30-31`) |
| Spatial | `Distances` (`2-D` / `3-D`) | band, after `Level`; Whole volume datasets only |
| Every Plotting leaf, Statistics, Batch Export panels | `Combine planes` | a Data row built with `plotting_band.make_mode_row` (`plotting_band.py:152-166`); static text on leaves that cannot |
| Shared Statistics panel | `Spread across planes` | `statistics_specs.specs()`, same row group as `Spread across FOVs` (`statistics_specs.py:50-62`) |
| Batch Export | plane multi-select; bar `Multiple planes`; scatter split / colour by plane | beside `multi_tp`, `sc_split_tp`, `sc_color_tp` (read: `batch_export/bar_panel.py:156`, `batch_export/controls.py:411-418`) |
| Review CSV, Cell Gating optimizer | `Plane` filter | beside their timepoint filter (not read) |
| Nanowells | `Plane` | `k.band("where")` with Well and Timepoint; pop-out gains a `Planes` `MULTI` beside `popout_tps` (read: `nanowell/controls.py:544-547`) |
| Nanowells montage | located-on chip | on the montage, neutral tone |
| Tracking | `Plane` | first in the band (it changes what every other control lists, the reason Observations is first: `observation_band.py:3`); table column `Plane`; inspector row `Z position` (Whole volume) or `Plane` (per plane) |
| Home | mixed-wells notice | top of Home; Pipeline info row `Measured on` |

All of the Review rows above are **hidden** on a dataset that is not per-plane (or not a volume, for the volume-only ones). §6.6's "never has a stack: nothing new" must stay true.

---

## 3. Strings (extends §6.3)

| Where | String |
|---|---|
| Analyze `Measure on` captions | `One image per stack` · `Every plane` |
| Analyze options | `Max projection`, `Mean projection`, `Best-focus plane`, `One plane`, `Whole volume (3-D)`, `Each plane separately` |
| Whole volume tooltip | `Segments and measures each cell as one 3-D object. Cellpose works in 3-D. Other methods segment each plane and join the pieces that overlap.` |
| Each plane tooltip | `Segments and measures every plane as its own image. A cell that spans several planes gets one row per plane, and its number differs from plane to plane.` |
| Best-focus tooltip (rewritten for Q9, Q10) | `For each field and timepoint, the sharpest plane of the segmentation channel. Fields and frames may sit at different depths.` |
| Analyze row | `Use every nth plane`; placeholder `all`; tooltip `Measure every 2nd, 3rd… plane of the range. Applies to every choice of Measure on.` |
| Planes readout | `6 of 11 planes: 1, 3, 5, 7, 9, 11` · after an import stride `6 planes in this dataset (every 2nd of 11 acquired); using 3: 1, 5, 9` |
| Phase note | `The phase channel uses its own best-focus plane.` (shown for Max, Mean and Best-focus when a phase channel is present) |
| Per-plane note | `Every plane is segmented, including planes away from focus.` |
| Advanced row | `Planes limit`; tooltip `Whole volume and Each plane separately refuse to start above this many planes per image.` |
| Folded summary | `Whole volume (3-D) · 11 planes · 0.5 µm apart` · `Whole volume (3-D) · 11 planes · Z step not set` · `Each plane · 4 of 11 planes (3 to 9, every 2nd)` |
| Disabled reasons removed | `Nanowell runs measure a projection.` · `Tracked runs measure a projection.` · `Whole volume needs a Cellpose method. Choose one in Segmentation.` |
| Disabled reasons kept | `This input has no Z stacks.` · `This dataset was projected when it was converted.` |
| New refusal (run) | `Whole volume needs the Z step. Enter it in Z step (µm).` |
| Preflight | `Each plane separately measures 11 planes per image: about 11 times the run time and the output size.` · `Whole volume holds 11 planes per image in memory.` · `Wells in parallel reduced from 8 to 3 to fit memory.` (the form's own label, `advanced_controls.py:91`) · `This run would use 120 planes per image. The limit is 64. Narrow Planes, use every nth plane, or raise Planes limit in Advanced.` |
| Converter rows | `Z stacks` (`Keep all planes` / `Max projection only`); `Keep every nth Z-plane` (placeholder `all`); `Z-planes` |
| Z-plane picker | noun `Z-planes`; empty `No Z-planes ticked`; reading `Reading the Z-planes… they are listed here once the source has been read`; missing `7 (not in this source)`; ragged `9 (not in every channel)` (the first four mirror `timepoint_picker.py:25-34`) |
| Converter readout tail | `11 Z-planes, kept · about 11× the size` · `11 Z-planes, every 2nd kept (6) · about 6× the size · planes 1 µm apart` · `11 Z-planes, max projection of 6 (every 2nd)` |
| Converter progress | `1,240 of 5,280 images` |
| Subset | heading `Z-planes`; hint before a source `Pick a source dataset to preview Z-planes.` (mirrors `_FOV_PICK_SOURCE`, `subset/view.py:60`); refusal `These results were measured on a max projection of planes 1 to 11. Planes cannot be removed from under them. Subset the unanalysed dataset, or re-run after cutting.`; whole volume: `… measured as a whole volume …` |
| Subset page blurb | `… chosen wells, timepoints, FOVs and/or Z-planes … Timepoints keep their original hours and planes their original numbers; nothing is relabelled.` |
| Concatenate preview, per source | `11 Z-planes, 0.5 µm apart, measured on max projection` |
| Concatenate warnings | `Z step differs: 0.5 µm in dataset 1, 1 µm in dataset 2.` · `Dataset 1 has 11 Z-planes and dataset 2 has 9.` |
| Concatenate / Merge refusal | unchanged from §6.3, extended: `… A as a whole volume, B on each plane separately …` |
| Validate | `A03 FOV 2, 4 h: 9 of 11 Z-planes` |
| Z bar `Show`, all-planes run | `Plane`, `Max projection`, `Mean projection` |
| Chip, Whole volume | `Plane 6 of 11 · measured as a whole volume` · `Max of 11 planes · measured as a whole volume` |
| Chip, Each plane | `Plane 6 of 11 · measured on this plane` · `Max of 11 planes · each plane measured separately` |
| Chip, plane the run skipped | `Plane 2 of 11 · not measured (run used planes 3 to 9)` |
| Chip, old wells | `Plane 1 of 11 · measured by an earlier version` |
| Edit notice / delete / refusal | as B2 |
| Edit tools disabled (projection view) | `Switch Show to Plane to edit.` |
| Burned-in token | `Z:6/11` (plane view, both modes); `Z:max`, `Z:mean`; cell tiles in a volume run `Z:center 6/11` (US spelling: the app's labels read `Color by`, `Color map`; read: `multivariate/controls.py:149`, `heatmap/controls.py:231`) |
| Plot controls | `Plane`; `Planes`; picker face `Planes: 2 of 7` (the form `multi_pickers.py:3-4` gives for timepoints); no plane loaded `No plane is loaded.` (mirrors `NO_TIMEPOINT`, `heatmap/controls.py:50`) |
| Group / colour / facet option | `Plane` |
| Line Graphs | `X axis` with `Timepoint` / `Plane` |
| Axis title | `Z-plane` |
| Multivariate | `All planes`, tip `A cell appears once for every plane it was found on.` |
| Combine planes | row `Combine planes`; options `Each plane` / `Mean over planes`; row summary `Each plane` or `Mean of 7 planes`; tooltip `Mean over planes: each plane's value is worked out first, then the planes are averaged with equal weight. Counts are the mean per plane, never a total.` |
| Leaf that cannot | `Combine planes: each plane — cells cannot be followed between planes` |
| Plane control while the mean is on | disabled, `Mean over planes is on. Averaging planes 3 to 9.` |
| Bar `Show` Beeswarm / Violin under the mean | option disabled, tip `Each dot is a cell, and a cell cannot be averaged over planes.` (the `Option(enabled=False, tip=…)` pattern of `heatmap/controls.py:202-212`) |
| Spread across planes | label `Spread across planes`; tooltip `The error band is taken across the planes' values, not across replicates.`; disabled `Turn off Spread across FOVs first.` |
| Details / saved-figure note | `Plane 6 of 11` · `Planes 3, 5, 7` · `Mean over planes 3 to 9 (7 planes), of each plane's mean` · `± SEM across 3 replicates` / `± SD across 7 planes` · `5 of 7 planes had cells in B03` · `One ON threshold for every plane` |
| Count metric labels | `Cells on plane 6` · `Cells per plane (mean of 7)` |
| Threshold note | `One threshold for every plane. Planes away from focus are dimmer, so fewer cells pass there.` |
| Triage Problem | `Out of focus on planes 1, 2 and 11 of 11` |
| Spatial | `Distances` with `2-D` / `3-D`; disabled `3-D distances need the Z step, which is not recorded.` |
| Nanowells | chip `Located on phase, best-focus plane · showing GFP, plane 6 of 11`; Details note as F1 |
| Tracking | band `Plane`; table header `Plane`; inspector `Z position` → `12.5 µm (plane 6 of 11)` or `plane 6 of 11 · Z step not recorded`; mask tools disabled in a volume film `Edit masks on a plane, in Image Browser ▸ Segmentation.`; per-plane note in Details `Tracks follow cells within plane 6. A cell that leaves the plane ends its track.` |
| Pipeline info | `Measured on` → `Whole volume (3-D)` / `Each plane separately` / `Plane 1 (earlier version)`; `Planes used` → `3, 5, 7, 9 of 11`; new row `Nanowells located on` |
| Home notice | `12 of 96 wells were measured on plane 1 by an earlier version; the rest on max projection. To re-measure them, run again with Redo it.` action `Show wells` |
| Restored plane missing | `Plane 14 is not in this dataset (planes 3 to 9). Using 9.` |

---

## 4. Displayed against measured (§6.4) in the two all-planes modes

**Whole volume run.**

1. There is no single measured image and no *As measured* entry. The default view is `Plane`, on the middle measured plane, never restored from disk.
2. The chip always ends `measured as a whole volume`.
3. A **plane view is the measured data**: outlines solid (the object's slice), hover intensity unprefixed, `> threshold` and binary renders enabled, edit tools enabled and addressed to that plane.
4. A **projection view is look-only**: footprints dashed, hover prefixed `measured:`, renders and edit tools disabled with `Switch Show to Plane to edit.`
5. A plane the run did not use (outside *Planes*, or skipped by the stride) is look-only with **no** outlines and the `not measured` chip. The draft has no such state.
6. Stage is free in every view: corrected images exist per plane (V4). §6.4 rule 4 applies only where the corrected image does not exist.
7. Cell tiles show the cell's own centre plane, token `Z:center 6/11`.
8. Exports carry the token as before; a projection export also carries the chip's second half in the figure note.

**Each plane separately run.**

1. The measured image of a row is its plane. Default view `Plane`, on the middle measured plane.
2. Chip `Plane 6 of 11 · measured on this plane`.
3. A plane view is measured data: that plane's own mask, solid, editable; edits touch that plane only and say nothing about other planes.
4. A projection view is look-only and draws **no outlines** (no mask belongs to it); the draft is right. Hover has no `measured:` value to show; it reads the displayed pixel, prefixed `shown:`.
5. Unmeasured planes: as rule 5 above.
6. Cell tiles show the plane of their row. A focused, saved or overridden cell names its plane wherever it names its FOV.
7. **Plots never pool planes without saying so.** Every figure's Details names the plane, the planes, or the mean and its planes; a count is always worded per plane.
8. A value that is undefined on a plane (no cells there) is left out of a mean and counted in Details; a count of zero is a measurement and stays in (CLAUDE.md §7).

Rules 5, 7, 8 and 9 of §6.4 stand in both modes. Rule 8 gains: a dataset that mixes handlings inside itself (H1) says so on Home and in Details.

---

## 5. Phone layout for each new surface

| Surface | Rule |
|---|---|
| Analyze rows (`Use every nth plane`, readout, notes, `Planes limit`) | ordinary card rows. `row_text` pins a width when given one (read: `form_controls.py:114-120`, `extra={"fixed_width": …}`); give the new rows none, or a ceiling, per CLAUDE.md §7.10 #3. Each row hidden until a value is chosen gets a phone-size test through the real builder (§7.10 #1): the stride row, the readout at its longest (`6 planes in this dataset (every 2nd of 11 acquired)…`), both notes together |
| `Measure on` with captions | the list is Qt's own popup: measure it on a real offscreen screen (§7.10 #5); the longest entry is `Each plane separately` |
| Converter rows and Z-plane picker | the picker is a `MultiSelectButton` like the timepoint one; its menu at 120 planes must scroll, not grow. Test with a 120-plane source |
| Subset `Z-planes` | a `FlowLayout` of ticks as Timepoints and FOVs are (read: `subset/view.py:196-205`); wraps. The refusal sentence wraps (`setWordWrap(True)`, as `_wells_hint`, `view.py:176`) |
| Band `Plane` | on a phone the band is the ⚙ Controls sheet (the band declares form kind `controls`, read: `widgets/control_band.py:346`); `Plane` is one more form row. The tour's `"<page> ▸ Controls"` stop sees it only on a per-plane dataset, so R14 / E5 need one |
| `Planes` picker page, `Combine planes` page | inspector pages; rows at the 44 pt floor (`core/phone_layout.py:115`). The static "cannot" sentence must wrap to two lines at 432 px, not elide |
| `Spread across planes` | in the Statistics panel's row group with the FOV switch; measure the row with both switches and the SEM / SD control, since that group is one row at the desk (`statistics_specs.py:50-56`) |
| Bar `Group by` with three segments | measure at 432 px; a segmented control cannot give way |
| Scatter `Color by` segmented | same |
| Z bar | unchanged from §6.7. The edit notice sits on its own line under the tool row, never beside the slider |
| Chips | the longest (`Located on phase, best-focus plane · showing GFP, plane 6 of 11`) must wrap or elide with the full text in the tooltip; never widen the image column |
| Home notice | wraps; `Show wells` is a 44 pt button under the sentence |
| Tracking `Plane` | in the page's Controls sheet; the inspector row is text |

No surface gets a fixed width. No new swipe gesture.

---

## 6. Risks the draft has missed

1. **Planes the run did not measure are still in the file.** *Planes* and the stride leave unmeasured planes that the Z bar can show. They need a state (rule 5 above), and the plot `Plane` lists must offer only measured planes, by original number.
2. **Plane numbers after a cut.** Import stride, run stride and Subset each remove planes. If any of them renumbers, "plane 3" means three things. One rule everywhere: original acquisition numbers, on screen and in the CSV.
3. **0-based CSV beside 1-based screen** (D6).
4. **"Force" is not a word on the form** (finding 5). §8 Q5's phrase must not become a string.
5. **Order of operations under the mean.** Mean of ratios is not the ratio of means: fold change, fraction-above-threshold, and Home ▸ Ratios all need the order stated once (D7) and written in Details.
6. **Counts multiply.** Any total over rows now counts a cell once per plane: Heat Map's "Cell count metric is a total rather than an average" (read: tooltip at `heatmap/controls.py:262-264`), plate dials, gating "events", Home receipts, Saved Cells counts. L4a's "nothing pools planes silently" needs a guard stated against the registry, and each count label needs its plane.
7. **Planes are not replicates.** The Statistics tab must never take planes as n. Its Timepoint "is a test parameter like any other: it invalidates what had been run" (read: `stats/controls.py:103`); `Plane` and `Combine planes` must invalidate the same way.
8. **Three varying dimensions on one figure.** Bar clusters by well or timepoint with the other inside (two dimensions; `plot_state.py:182-188`); Response gives colour to the series and dashes to the timepoint (read: tooltip at `response/controls.py:178-180`), leaving no channel for plane. Rule to adopt: a figure varies at most two of wells, timepoints, planes; the picker that would make a third vary refuses in its own page with `Tick one timepoint to compare planes.`
9. **`All planes` in Multivariate** puts the same cell into a PCA or a clustering once per plane. Offer it only with its tip and the Details line; default to one plane.
10. **Saved views, saved plots, heat-map layouts and Batch Export recipes store a timepoint** (read: `heatmap_layouts.py:274-295`); they must store the plane and the combine mode, and restoring onto a dataset without that plane uses the named "not in this dataset" message, never a silent nearest.
11. **Ragged depth and short stacks.** A plane that exists in some wells only: a bar for a well without it draws the named placeholder, not a gap; a mean over planes whose plane sets differ by well says `planes vary by well` in Details.
12. **Unweighted mean.** A plane with three dim, out-of-focus cells weighs as much as the focal plane. The tooltip says "equal weight"; the manual shows the consequence.
13. **Global thresholds on dimmer planes** (D4) make "fraction above" fall with distance from focus, which reads as biology on a plane axis.
14. **Phase segmentation channel.** Q9 exempts the all-planes modes, so a label-free run in *Each plane separately* segments out-of-focus phase planes. Under Max / Mean with a phase segmentation channel, masks come from one plane and intensities from a projection of all. Both need a sentence in the card.
15. **§6.3's best-focus tooltip says "used for every channel"**, which Q9 makes false when a phase channel is present.
16. **Whole volume without a Z step.** The placeholder "from the acquisition record" may be empty; anisotropy then has no value. Refuse with the named reason, and put it in the folded summary.
17. **An edit that splits or merges a 3-D object** by erasing one plane's slice (B2).
18. **Tracking per plane multiplies everything**: run time, divisions, lineage counts. The Tracking page must show one plane at a time and say what a track is.
19. **Nanowell statistics on per-plane counts** (starting count, cohort, rare responders): every page control is a requirement there (CLAUDE.md §7.11); a starting count "per plane" is not a starting count. The page should recommend Whole volume for counts.
20. **Disk.** *Each plane separately* writes processed images, labels and overlays as stacks: output grows about N times, not only run time. Preflight says both.
21. **Word collisions.** `Planes` now names a range row, a picker and (if not renamed) a mode: hence `Combine planes`. `Z` (Image Table chip) against `Plane` (everywhere else): rename the chip.
22. **Split View.** The focus timepoint emits only in Split View and is otherwise picked up on next show (read: `heatmap/controller.py:245-249`); the focus plane must copy that exactly or the two panes disagree.
23. **Picker scale.** 120 planes as tick boxes (Subset, converter, `Planes` page) is a long page; the timepoint pickers have the same shape, so it is parity, but it needs a test at that size.

---

## 7. Acceptance checks, observable on screen

**Analyze.** `Measure on` lists six values under two captions; a caption cannot be chosen. *One plane* hides `Planes` and `Use every nth plane`. Planes `3 to 9`, every 2nd: the readout reads `4 of 11 planes: 3, 5, 7, 9` and the folded header `Each plane · 4 of 11 planes (3 to 9, every 2nd)`. *Whole volume* with no Z step: the header ends `Z step not set` and Run is refused with the named reason. With a phase channel and *Max projection* the phase note is visible; with *One plane* it is not. A 120-plane input under *Each plane separately* is refused naming 120, 64 and the three remedies; raising `Planes limit` to 128 lets it start and Advanced reads `1 changed`. Nanowell and Track cells can both be on with either all-planes value, with no disabled reason.

**Converters.** A single-plane file shows none of the three Z rows. An 11-plane file shows all three; stride 2 makes the readout `11 Z-planes, every 2nd kept (6) · about 6× the size`. `Max projection only` leaves the stride and picker visible and the readout reads `max projection of 6 (every 2nd)`. A queued job restored with plane 14 on an 11-plane source lists `14 (not in this source)` ticked, and Convert is refused naming it. Progress reads `images`.

**Subset.** A raw stack dataset lists its planes, all ticked. A dataset analysed on max projection shows the `Z-planes` heading, the refusal sentence and no ticks. Cutting a per-plane dataset to planes 5 and 7: the copy's `Plane` control offers `5` and `7`, not `1` and `2`.

**Concatenate / Validate.** The preview shows plane count, step and handling per source; differing handling is refused naming both; differing step appears in the warning line. A 9-of-11 stack is reported as `A03 FOV 2, 4 h: 9 of 11 Z-planes`.

**Segmentation, Whole volume.** `Show` has three values and opens on `Plane`, the slider live, the chip `Plane 6 of 11 · measured as a whole volume`. Outlines are solid on a plane and dashed on a projection. Arming an edit tool shows the plane notice; deleting says the cell left every plane. Stage offers all its options on a plane. A plane outside the run's range shows no outlines and the `not measured` chip.

**Segmentation, Each plane.** Stepping from plane 6 to 7 changes the outlines (a different mask). A projection shows no outlines. Stepping the Z bar does **not** change the Heat Map's `Plane`.

**Plots, per-plane dataset.** Every tab that shows `Timepoint` or `Timepoints` shows `Plane` or `Planes` beside it; on a dataset that is not per-plane none of them is present. First open: `Plane` reads the middle measured plane on every tab and Details names it. Choosing plane 3 on Heat Map and switching to Distribution shows plane 3. Bar `Group by` offers `Plane`. Line Graphs `X axis: Plane` draws planes on x with the axis titled `Z-plane` and shows a `Timepoint` control. Scatter `Color by` offers `Plane`. `Combine planes` set to the mean on Bar is the mean on Heat Map; `Plane` is disabled with its reason; Distribution shows the static sentence; Bar's Beeswarm entry is disabled with its tip; Details reads `Mean over planes 3 to 9 (7 planes), of each plane's mean`. `Spread across planes` appears only under the mean, and the `±` note names planes or replicates. Cell count reads `Cells on plane 6`, then `Cells per plane (mean of 7)`. Running a test, then changing `Plane`, clears the result.

**Cell tiles.** A per-plane Cell Browser tile carries `Z:6/11` and matches the row's plane; a volume tile carries `Z:center 6/11`.

**Nanowells.** `Plane` sits with Well and Timepoint. The montage chip names the image the wells were located on and the one shown. No entry sums planes.

**Tracking.** Per plane: `Plane` is first in the band, the table has a `Plane` column, and changing the plane changes the tracks listed. Whole volume: the inspector shows `Z position` with µm and plane; mask tools are disabled with the reason; link edits still work.

**Old wells.** A dataset with 12 page-0 wells shows the Home notice with the count and `Redo it`; `Show wells` selects exactly those 12; a figure including one says so in Details; a figure of re-run wells only does not.

**Phone (432 × 936).** No new row scrolls sideways; the Controls sheet of every plot page on a per-plane dataset fits; `Group by` with three segments fits; the longest chip does not widen the page.

---

## 8. §6 statements that are now wrong

| Subsection | Statement | What it becomes |
|---|---|---|
| 6.1 row 1 | "Every dataset opens on *As measured*" | true for the four 2-D handlings only; all-planes runs open on `Plane` |
| 6.1 row 3 | Whole volume "offered disabled, with one named reason at a time, until its prerequisites hold" | no engine prerequisite (Q6); the only reason left is a missing Z step |
| 6.1 row 5 | "Cell tiles … always show the measured image" | volume: the cell's centre plane; per plane: the row's plane |
| 6.1 row 9 | `sum` "cut, pending §8 Q4" | cut (Q4a) |
| 6.2 | Analyze rows; converter row; "the control band … is one row and already full"; Image Table `Z` chip; no rows for plots, Nanowells, Tracking, Subset, Concatenate, Validate, Home | replaced by §2 above; the band wraps (`control_band.py:1-22`) |
| 6.3 | options "later `Whole volume (3-D)`"; best-focus tooltip; three disabled reasons; Z bar options; chips; `Stage options disabled`; `Edit tools disabled`; converter readout; `Keep all planes` "(default, pending §8 Q3)" | replaced by §3 above; Q3 is decided |
| 6.4 | rule 1 (As measured first), rule 3 (anything else look-only), rule 4 (corrected images exist only as measured), rule 6 (tiles as measured), rule 7 (handling only in Details, "not on the canvas") | hold for 2-D handlings; §4 above for the two all-planes modes. Rule 7 gains the plane and the combine mode in Details, and plane on an axis is on the canvas |
| 6.5 | "stepping … while *Show* is not *One plane* switches it to *One plane*. Choosing *As measured* greys the slider"; latency (a per-plane run also loads a mask per plane) | in all-planes runs stepping switches to `Plane` and nothing greys the slider; prefetch covers masks |
| 6.6 | "Hidden until asked for: *Plane*, *Z step*"; "First run on stacks … one row at its default" | adds `Use every nth plane` (visible, at `all`), the two notes, `Planes limit` |
| 6.7 | lists three surfaces hidden until used | adds every row of §5 above |
| 6.8 | "*Show* is a choice … four long nouns" | three in all-planes runs; still a choice |
| 6.9 | #3 and #4 are posed as open questions | decided (Q9, Q10); #4's tooltip text changes |
| 6.10 | Analyze checks; "Cell Browser tiles show the measured image and no Z control"; the Segmentation paragraph | valid for 2-D handlings; §7 above adds the rest |

§2 of the tracker has the same faults (D0 already owns it): "everything downstream of `_load_image_group` … is untouched" and "Z never enters … a key" are false for *Each plane separately*.

---

## 9. What I did not read

- `ui/phone_shell.py`, `ui/phone_fit.py`, `ui/theme.py`: not opened. Phone guidance rests on `core/phone_layout.py:115` (the 44 pt floor), `widgets/control_band.py` (form kind `controls`) and §6.7.
- `analyze/form.py` beyond the section order (lines 86-100); `analyze/preflight.py`, `analyze/form_chrome.py`, `analyze/well_scope.py`, `analyze/nanowell_*`, `analyze/tracking_*`. Where preflight lines are drawn is inferred.
- `datasets/core/timepoint_picker.py` past line 60 (how a missing token is drawn was taken from its docstring); how the timepoint stride and picker compose; `datasets/ome_import/`, `datasets/import_loose/`, `datasets/merge_plates/`, `datasets/validate/` views and compute; `datasets/concatenate/view.py`. Whether any visible progress string says "planes" is not established.
- `review/features/lineplot/` (only the fact that it has no `controls.py`); `review/features/batch_export/` beyond three grep hits; Review CSV; Cell Gating; Home (Triage, Pipeline info, the notices area); Saved Plots; Saved Cells; Cell Browser; Image Table; Segmentation / `preview/panel_view.py`; Playground; smFISH.
- `review/features/nanowell/` beyond the spec list of `controls.py`; the montage, Details and statistics views.
- `review/features/tracking/` beyond the frame bar's docstring, the first 40 lines of `_inspector_reads.py` and the spec ids of `controls.py`; the inspector view and mask tools.
- `review/core/inspector_pages.py`, `inspector_panels.py`, `statistics_panel.py`, `plot_toggles.py`, `observation_band.py` past line 40, `review/features/registry.py` descriptors (only that `observations` is a declared field).
- `widgets/status_chip.py` beyond its tones; `widgets/multi_select.py`; `widgets/styled_slider.py`.
- The mockups under `_Docs/design/`, ARCHITECTURE.md and the manual.
- No code was run; every "read" is a reading, and line numbers are as printed today, within a few lines.
