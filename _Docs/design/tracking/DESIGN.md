# The Tracking page: visual design

> **Names.** Where a file, column or value name here differs from
> the code and `_Docs/Markdowns/ARCHITECTURE.md` §6.2m, those are correct: the names were
> revised after a code review (`_links` and `_exchange` files, `n_cells`,
> `span_frames`, `corrected_row_px` / `corrected_col_px`, the `start` and `fate`
> values). The layouts and interactions described here are unchanged.

This is the visual design for the **Tracking** page of Review and for the **track viewer** that opens beside it.
It is the companion of `_Docs/Markdowns/ARCHITECTURE.md` §6.2m (the Tracking page and the track viewer): that
document says what the page computes, this one says what it looks like, what every control is called, and what
every sentence on it says. The pictures are in `renders/`; `render_mockups.py` draws all of them again from
`fixture.npz`:

```bash
QT_QPA_PLATFORM=offscreen python _Docs/design/tracking/render_mockups.py
```

Nothing here is application code. The script is not imported by the app and imports nothing from `tests/`.

## 1. How to read the renders: what is real and what is mocked

The renders are not drawings of the application; they are the application, with one page grafted in. The script
starts the real `allwell.AllWellApp`, adds one `FeatureDescriptor` to `review.features.registry` (group
*Assays*, after Nanowells, icon `waypoints` in the renders (Spatial's; the page ships with `move`), `on_phone=True`), loads a small dataset written for the purpose and
grabs the window. So the following are the **real widgets under the real theme** (`ui/theme.py`, the default
`grey` theme, the `screen` plot theme), and an implementer who uses the same calls gets the same picture:

- the title bar, the rail and its plate, the page's tab row (`register_page_tabs`), the status bar;
- the control band (`widgets/control_band.py`), its Data / Appearance / Detail / Share group
  (`review/core/band_fixed_actions.py::finish_band`), the Display popover (`make_popover_button`), the Share menu
  (`build_plot_save_menu`);
- the plot card and its toolbar (`widgets/plot_card.py`), the empty-state placeholder (`wrap_with_empty_state`
  with an `EmptyReason`), the notices (`widgets/notice.py`);
- the inspector and its Detail tab (`review/core/inspector_service.py::show_detail`);
- the whole phone layout: the top bar, the bottom bar, the Controls sheet (`ui/phone_shell.py`).

The following are **mocked**:

- **The figures.** They are matplotlib figures drawn by the script with the theme's own tokens
  (`plot_tokens("screen")`, `apply_axes_style`), on the real `PlotCard`. The arithmetic is the prototype's
  (tracker §3), not `track_compute.py`, which does not exist yet.
- **The controls.** They are the real widget classes with the names, options and defaults proposed here, wired
  to nothing.
- **The track viewer.** It is a new widget built by the script out of real parts (`QComboBox`, the theme's
  buttons, `widgets/flow_layout.py`, a `QSlider`), shown in the real inspector Detail tab. The play button's
  triangle is painted by the script, because `widgets/icons.py` has no play or pause glyph.
- **The wells and the sample groups.** See the next section.
- **The notices' content** (the failed well, the corrections that came back) and the stale date are invented.

Renders 07 and 08 are sheets of the viewer on its own, three states side by side at the desk dock's default
width (360 px); they are not screenshots of a window.

### The data in the renders

The source is one field of the Cell Tracking Challenge's public `Fluo-N2DL-HeLa` sequence 02 (92 frames at 30
minutes, 0.645 µm per pixel), tracked by the plan's prototype: 25,378 cells, 725 tracks, 259 lineages, at most
four generations. Fates: 363 present at the end, 233 divided, 60 left the field, 69 lost. 119 complete cell
cycles, median 17 h. 34 tracks are one frame long. `build_fixture.py` records how the fixture was cut from it.

**The wells and groups are fabricated.** The source has no plate. The fixture deals whole lineages out to nine
made-up wells (A01 to C03), and the script calls the columns *Vehicle*, *10 nM* and *100 nM* and scales the
second and third groups' speed, cycle length, intensity and number of divisions so that the groups differ. No
number in a render is a result. The shapes are honest, though, and they matter to the design: the hairball of
several hundred lines, the handful of complete cycles per well, the one-to-three-frame "cycles" the tracker
makes when it links one division as two, the intensity spike at mitosis. A tenth well, A04, exists in the
dataset with cells and no tracks, to draw the partly tracked state.

## 2. Page anatomy

Top to bottom, as in `renders/01_traces_desk.png`:

1. **Tab row**: Traces, Lineage, Divisions, Motility, Table. A `QTabBar` named `PlottingSubTabs` registered with
   `register_page_tabs`, exactly as the Nanowells page does (`review/features/nanowell/tab_view.py`). The order
   runs from the single cell to the plate summary and ends with the listing, the order Nanowells uses.
2. **Control band**: one `ControlBand`; each control is shown for its own view through its `ControlSpec`'s
   `visible` predicate, as every Nanowells control is. The data controls of the view on the left; on the right the band's actions: **Correct
   tracks…**, then the fixed Data / Appearance / Detail / Share group. Display options live in the Appearance
   tab through a Display popover, which is the existing convention: the band holds what changes the numbers, the
   Appearance tab holds what changes only the drawing.
3. **Notice strip** (only when there is something to say): a `Notice` between the band and the figure. Two uses:
   wells of the selection that have no tracks (`attention`), and corrections that came back from Motile Tracker
   (`information`), which carry **Apply** and **Discard** (tracker decision 17).
4. **Status line**: one muted line (`textRole="help"`) that says what the figure is drawn from and what a click
   does, following `review/features/nanowell/status_view.py`. It always starts with the well and group count,
   because the well is the unit and the reader should never have to work out n.
5. **Figure**: one `PlotCard` with its toolbar, or, for Table, a `QTableWidget`. Both sit in one
   `wrap_with_empty_state`, so the three empty states replace the body and never draw on a canvas.
6. **In-figure caption**: the last lines inside the figure. Counts, what was left out and how the summary was
   formed are drawn *in the figure*, not in the status line, so that a saved PNG carries them. This is the
   tracker's rule that degraded output must not look like good output (CLAUDE.md §7), applied to export: a
   figure copied into a slide still says "300 of 660 tracks drawn" and "84 of 466 cells born". Warning lines
   come first and are drawn in the theme's warning colour **and** begin with the count ("2 of 10 selected wells
   are not drawn"), so they do not rely on colour.
7. **Track viewer**: in the inspector's Detail tab, opened with `inspector_service.show_detail`, as Scatter's
   cell viewer (`review/features/scatter/cell_viewer_view.py`) and the Nanowells site detail are. It opens when
   a track is focused and stays while the view changes, so the focused cell can be followed from Traces to
   Lineage to Motility.

The page has no editing tools anywhere. Track correction is a round trip to Motile Tracker (tracker §5.8) and
the page offers exactly one way out (**Correct tracks…**) and one way back (the notice's **Apply**, with
**Discard** beside it; there is no dialog).

### The focused track

One track at a time is *focused*, page-wide. It is the same idea as Scatter's focused cell and uses the same
token, `theme.Colors.focused_cell` (`#FFE640`), which the theme already reserves for "the one thing you
clicked". In every figure the focused track is drawn last, thicker, in that yellow, with a dark casing under it
so it separates from a yellow-green viridis cell, and it is **labelled with its name** (`A01 · #224`), so the
highlight is never colour alone. Its start is a filled circle and its end a diamond; the legend says so. The
viewer's current frame is a white dashed vertical line with the hour written at its top (Traces only) and
an open ring on the focused line.

The name of a track is `well · field n · #id` in headings and `well · #id` in figure labels. Field is omitted
in a label because a label is short, never in a heading, because ids repeat between fields.

### Colour

- **Sample groups** take their colour from Sample Definitions, read with the same accessor every plot uses
  (`_sel_color`), so a group is the colour it is on Plotting and on the rail plate. The page defines no palette.
- **Wells within a group** are the group's colour, thinner. Wells are not given their own hues: with three to
  six wells a group, distinct hues per well would compete with the group colours.
- **A measurement along a branch** (Lineage) uses viridis, the map Nanowells uses for its array
  (`MAP_CMAP`), with the range stated in the caption.
- **The focused track** is `focused_cell`; **the cell's outline in the viewer** is `theme.Colors.cell_outline`
  (`#FF4040`), the outline colour of the Scatter viewer and Segmentation.
- **Summary marks** (the bar across a group's wells, its whisker) are the foreground colour, not the group's, so
  the summary reads against its own points.

## 3. The five views

In all of them: the thick mark is a group, taken **across its wells** (mean of the wells' values, ± SD across
wells, n = wells); the medium mark is a well; the thin or small mark is a single track. The caption of every
figure ends by saying this in words. A group with one well draws its bar and **no whisker**, and the caption
says "one well: no spread", so a missing whisker is never read as zero spread.

### 3.1 Traces (`01`, `02`, `13`)

A measurement of each cell against time.

- **Layout.** By default one panel per group, side by side, sharing the y axis; the y label is written once.
  Each panel is headed by the group's name in bold and, under it, `3 wells · 177 tracks`. *Together* (Appearance
  tab) overlays the groups in one panel with a legend that names each group and its well count
  (`Vehicle (3 wells)`); render 02 shows it. On a phone the panels stack.
- **Marks.** Single tracks: 0.6 pt lines in the group colour at low opacity. Well means: 1 pt lines. Group mean:
  2.6 pt line with a band of ± SD across wells at 30% opacity. Focused track: 2.2 pt yellow over a dark casing.
- **Legend**, above the panels: `Single track`, `Well mean`, `Group mean ± SD of wells`,
  `Focused track (● start, ◆ end)`.
- **Axes.** x: `Time (h)` or `Time since birth (h)`. y: channel, measurement and unit, for example
  `GFP mean intensity (a.u.)`.
- **Time axis: Acquisition time / Since birth.** *Since birth* starts each track at the division that made it,
  so it can only draw tracks that were born in the movie; the caption counts the rest ("214 with no birth in
  the movie"). A mean **stops** where fewer than 5 tracks of a well remain rather than trailing off into the
  noise of two cells, and the caption says so.
- **Line cap.** At most 300 single tracks are drawn (Appearance tab), a random sample that is the same on every
  redraw; means always use every track. The caption states both numbers.
- **Caption**, verbatim from render 01:
  - `300 of 660 tracks drawn: a random sample that stays the same on a redraw. The means use all 660.`
  - `65 tracks left out: 34 one frame long, 31 shorter than 2.0 h.`
  - `Thick line: the mean of the group's well means (n = 3 wells). Band: ± SD across wells. Thin lines: single
    tracks.`
  - Since birth adds: `Time since birth starts each track at the division that made it. A mean stops where
    fewer than 5 tracks of a well remain.` and the second line becomes
    `279 tracks left out: 34 one frame long, 31 shorter than 2.0 h, 214 with no birth in the movie.`
- **Status line.** `9 wells in 3 groups · 92 timepoints, 0 to 45.5 h · 725 tracks in 259 lineages · Click a line
  to follow that cell`.

### 3.2 Lineage (`03`, `12`)

One lineage as a tree against time.

- **Layout.** Time runs left to right on the same axis as Traces. Each track is a horizontal branch; a division
  is a vertical connector from the parent's end to its two daughters. Leaves are ordered so branches never
  cross. Title inside the figure: `Lineage 44 · A01 · field 1`.
- **Marks.** A branch is a 5 pt strip coloured by the chosen measurement, frame by frame (viridis, with a
  colour bar headed by the measurement). Each branch carries its id (`#467`) above its start. The end of a
  branch is a **shape**, not a colour: ▷ present at end, □ left the field, ✕ lost; a branch that divides ends in
  its connector and needs no mark. The focused branch has a closed yellow outline close round
  its strip, over a dark casing, so the measurement colour stays readable, and a bold yellow id above it.
- **Legend.** `Present at end`, `Left the field`, `Lost`, `Focused track`.
- **Caption**, verbatim:
  - `Lineage 44 in A01 · field 1: 11 tracks over 4 generations, 5 divisions. Ends: 4 present at end, 2 lost, 0
    left the field.`
  - `A branch is one track; it forks where the cell divided. Lost means the link ends: a missed link, a missed
    segmentation, or death, which tracking cannot tell apart.`
  - `Colour runs over the 2nd to 98th percentile of this lineage's values.`
- **Status line.** `The lineage of the focused track · Click a branch to open that track`.
- Lineage has no well-level summary and does not pretend to: it is one lineage. This is the only view where
  the group colour does not appear.

### 3.3 Divisions (`04`, `11`)

Three panels, each one question.

- **Cell-cycle length.** One column per group. Small points: single complete cycles. Large points: each well's
  median. Bar and whisker: mean ± SD of the wells' medians. y: `Cell-cycle length (h)`. Under each group, the
  count that makes the estimate honest: `34 complete of 130 born`. A cycle is complete only when it was seen
  from one division to the next.
- **Divisions over time.** Cumulative divisions per starting cell against `Time (h)`: thin step lines per well,
  a thick line per group, labelled at the line's end in the group colour and by name (no legend to match
  against). Inside the panel: `Thick: group mean of wells · thin: wells`.
- **Fraction divided.** The fraction of cells present at the first timepoint that divided at least once: large
  points per well, bar and whisker across wells, y from 0 to 1. Under each group: `26 of 34 starting cells`.
- **Caption**, verbatim:
  - `Cell-cycle length counts only cycles seen from one division to the next: 84 of 466 cells born. Most cycles
    were cut off by the end of the movie, so this estimate is biased short.`
  - `7 cycles shorter than 4 h left out (most often one division linked as two).`
  - `Bar: the mean of the wells' values, ± SD across wells. Large points: wells (cycle length: each well's
    median). Small points: single cycles.`
- **Status line.** `9 wells in 3 groups · 233 divisions · The well is the unit: each group's value is taken
  across its wells`.
- When a group is drawn from fewer wells than it has, its x label gains a line, `2 of 3 wells`, in addition to
  the notice and the caption's warning line (render 11).

### 3.4 Motility (`05`)

Two rows.

- **Top row.** *Speed* (`Speed (µm/h)`) and *Straightness* (`Straightness (net ÷ path)`, 0 to 1): the same
  column plot as cell-cycle length, with `n = 177` tracks under each group. *Displacement*: mean squared
  displacement against `Lag (h)`, thin lines per well, thick per group, labelled at the line's end.
- **Bottom row.** One *Paths* panel per group (`Paths · Vehicle`): every path moved to start at the cross,
  equal axes in µm (`x from start (µm)`, `y from start (µm)`), y running down as in the image. At most 60 paths
  a group; the panel says `61 of 161 paths` in its corner (the sixty plus the focused one). The focused path is
  yellow with its name beside it.
- **Caption**, verbatim:
  - `Speed and straightness: 660 of 725 tracks; 65 shorter than 2.0 h left out. Displacement: 583 tracks; 142
    shorter than 5.0 h left out.`
  - `Paths: 60 per group, each drawn from its own start at the cross: a random sample that stays the same on a
    redraw. y runs down, as in the image. Positions are drift-corrected.`
  - `Bar: the mean of the wells' medians, ± SD across wells (n = 3). Large points: wells. Small points: single
    tracks; n is the number of tracks.`
- **Status line.** `9 wells in 3 groups · positions are drift-corrected · Click a path to follow that cell`.
  If drift correction was not possible for a field, this line and the caption say "positions are not
  drift-corrected" instead; the two wordings must never be the same sentence with a different verb tense.

### 3.5 Table (`06`)

One row per track in a sortable `QTableWidget` with alternating rows, as Review CSV shows a table.

- **Columns.** Well, Field, Track, Parent, Lineage, Gen., First (h), Last (h), Frames, Start, Fate, Cycle (h),
  Speed (µm/h), Net (µm), Path (µm), Straightness. Numbers are right-aligned with a fixed number of decimals.
  A value that was not computed is an **empty cell**, never 0 (a track that was not born in the movie has no
  parent and no cycle length).
- **Start** is one of `first frame`, `born`, `after gap`, `appeared`; **Fate** one of `divided`,
  `present at end`, `before gap`, `left the field`, `lost`. These are words in the cell, so a filter or a sort
  by them needs no colour.
- **Status line.** `725 tracks in 9 wells · 34 are one frame long · Click a row to follow that cell`. With a
  filter on: `118 of 725 tracks shown`.
- The focused track is the selected row, scrolled into view when the focus changes elsewhere.
- Share ▸ **Save track table…** writes what is shown.

## 4. The track viewer (`07`, `08`, right side of `01`, `03`, `05`, `06`, and `15`)

The viewer answers one question: *is this track really one cell?* It shows the cell's own crops, one after
another, with the mask's outline, and lets the reader step through them.

Top to bottom:

1. **Heading**: `Track · A01 · field 1 · #224`.
2. **Facts**, one muted wrapped line: `Born 6.0 h from #44 · divided 19.5 h · 27 frames (13.5 h) · generation 1`.
   The first two phrases are the track's start and fate in words (`First frame`, `Appeared 6.0 h`,
   `After a gap at 9.5 h`; `present at end`, `lost after 19.0 h`, `left the field 19.0 h`).
3. **Channel** and **Source** (`Raw`, `Corrected`) combos, as in Scatter's cell viewer.
4. **The frame**: a square crop centred on the cell, 300 px at the default dock width and never less than
   240 px. The window is one size for the whole track (the cell's largest extent plus a margin), so the cell
   does not appear to grow and shrink with the crop. Overlaid: top left `T24 · 12.0 h`; bottom right a scale
   bar with its length (`10 µm`); the outline in `cell_outline`, 2 px.
5. **Scrubber row**: ‹ step back, ▶ play / pause, › step forward, a slider, and the position
   `12.0 h · 13 of 27` (shortened to `13 / 27` when the dock is narrower than 320 px).
6. **Filmstrip**: every frame of the track as a 38 px thumbnail, laid out as a contact sheet that wraps to the
   panel's width, with the hour of each row's first frame at its left (`6 h`, `9.5 h`, …). The current frame has
   a 2 px accent border. **The slider and the filmstrip are two views of one position**: dragging the slider
   moves the border, clicking a thumbnail moves the slider, and the white line in Traces moves with
   both. The filmstrip is the overview (where does the cell change shape, where is the gap); the slider is for
   stepping. A track longer than six rows scrolls inside a strip of that height and keeps the current frame in
   view.
7. **Relatives**: small cards, each a thumbnail and a label: `Parent #44` (the parent's last frame),
   `Daughter #467`, `Daughter #468` (each daughter's first frame). They are **always present** when the track
   has them and are **lit** (accent border) when they are the next thing to look at: the parent at the track's
   first frame, the daughters at its last. Clicking one focuses that track. Under them, at those two frames, one
   sentence: `The track starts here, at the division of #44.` or
   `The cell divides after this frame. Open a daughter to follow it.` A track with no parent and no daughters
   has no relatives row.
8. **Actions**: **Open in Segmentation** (opens this well, field and timepoint there) and **Pop out** (the viewer
   in its own window). **Correct tracks…** is in the page's band only; the renders that draw it here are superseded. The heading row has **Clear focus**,
   which is how the focus is dropped; the inspector's own Close only hides the tab.
9. **Brightness**: one muted sentence, `Brightness: one range for the whole track (282 to 2,537), so a brighter
   frame is a brighter cell.`, then `min`, `max` and **Auto**. One range for the whole track is the point: a
   per-frame auto-range would hide the very change the reader is looking for.

### States

- **A timepoint with no image** (render 07 C). The frame is a placeholder panel with a dashed border that says
  `No image at T19 (9.5 h).` and `This field has no frame at this timepoint. The track continues after it.`
  Its thumbnail is hatched, and a line under the filmstrip says `Hatched: T19 has no image for this field.`
  The placeholder is never a black square (which reads as a dark image) and never the previous frame (which
  reads as a cell that did not move).
- **Loading** (render 08 E). Thumbnails not yet read are plain tiles; the frame on show loads first, then its
  neighbours. Under the filmstrip: `Loading frames: 7 of 27. The frame on show loads first, then its
  neighbours.` Stepping is never blocked by loading.
- **Images missing** (render 08 F). The frame says
  `The images for A01 were not found: A01.zip is not in .../HeLa_H2B-GFP_46h/in.` and
  `The figures still work; they need only the tables.` Every thumbnail is a plain tile, **Open in
  Segmentation** and **Pop out** are disabled. The band's **Correct tracks…** is disabled in this state too, with its
  own sentence (tracker rows L5 and L6): the round trip needs the images.
- **First and last frames** (renders 08 D, 07 B): as above, the lit relatives and the sentence.

### Why the Detail tab, and what it costs

The Detail tab is where the app already shows "the thing you clicked" (Scatter, Nanowells). It costs width: the
centre page will not go below 801 px, so on a 1440 px window the inspector gets about 286 px, and 360 px only
from about 1,520 px up. The viewer is therefore designed to work at **280 px**: the frame takes the width, the
filmstrip wraps to five thumbnails a row, the position label shortens, the action buttons wrap
(`widgets/flow_layout.py`). At 286 px the relatives row is below the fold of a 900 px window and is reached by
scrolling, which is the weakest point of this arrangement and the reason for **Pop out**.

## 5. Empty, stale and partly tracked states

All three empty states use the app's placeholder (`wrap_with_empty_state`) with the page's own glyph, a heading
and one explanation that says what to do. The band stays visible with **Correct tracks…** disabled, so the page
is recognisably the same page. Exact text:

| State | Heading | Explanation |
|---|---|---|
| No tracks (`09`) | `This dataset has no tracks` | `Tracks are made by a remote run with Track cells ticked on the Analyze form. Nanowell runs are not tracked.` |
| Stale (`10`) | `The tracks are out of date` | `These tracks were made from earlier segmentation masks, so they no longer describe the plate's cells. Run the plate again with Track cells ticked to draw this page.` |
| Selection has none | `None of the selected wells has tracks` | `Tracked wells in this dataset: A01, A02, … . A04: not tracked in this run.` |

Stale tracks draw **nothing**. A figure with a warning above it would still be exported and still be believed;
tracks that describe other masks are not degraded data, they are wrong data.

**Partly tracked** (`11`) is not an empty state: the figures draw from the wells that have tracks, and say so in
four places, each of which survives a different way of looking at the page:

1. a notice above the figure: **`2 of 10 selected wells have no tracks.`** `C03: tracking failed (out of
   memory). A04: not tracked in this run. The figures are drawn from the other 8, and say so.` It has no action:
   Review does not know which run log belongs to a loaded dataset;
2. the status line: `8 of 10 selected wells in 3 groups · …`;
3. the first caption line, in the warning colour: `2 of 10 selected wells are not drawn: C03 (tracking failed)
   and A04 (not tracked). 100 nM is drawn from 2 of its 3 wells.`;
4. the group's own label: `2 of 3 wells`.

The notice distinguishes *failed* from *not asked for*, because they need different actions.

**Corrections came back** (`12`): an `information` notice,
**`Corrections came back from Motile Tracker.`** with, for the field, the counts of tracker decision 17 (links
removed, links added, cells deleted, cells added and not imported, tracks deleted because a mask was changed)
and the actions **Apply** and **Discard**. Nothing is applied until **Apply** is pressed; until then the
figures are the tracks as they were, and the notice stays.

## 6. Controls

Labels are sentence case. *Band* controls change what is computed; *Appearance* controls change only the
drawing. Hours boxes step by one frame interval.

| View | Control | Widget | Default | Options |
|---|---|---|---|---|
| Traces | Channel | combo | first fluorescence channel | the run's channels, then its shape features under a header (Area, Eccentricity, …), as every plot page lists them |
| Traces | Property | combo | Mean intensity | what is measured in the channel (Mean intensity, Integrated intensity, …); greyed, saying why, for a shape feature, which has one value |
| Traces | Time axis | segmented control | Acquisition time | Acquisition time, Since birth |
| Traces | Tracks | combo | All tracks | All tracks, Whole movie only, Born in the movie |
| Traces | Shortest track | hours box | 2.0 h | 0 upward |
| Traces (Appearance) | Panels | segmented control | One per group | One per group, Together |
| Traces (Appearance) | Lines drawn at most | spin box | 300 | 0 to 5000 |
| Traces (Appearance) | Single tracks | toggle | on | |
| Traces (Appearance) | Well means | toggle | on | |
| Traces (Appearance) | Band: ± SD across wells | toggle | on | |
| Lineage | Lineage | combo | Of the focused track | the focused track's lineage, then the selected wells' lineages, largest first, as `44 in A01 (11 tracks)` |
| Lineage | Colour by | segmented control | Property | Property (the Channel and Property chosen beside it), None |
| Lineage | Channel | combo | first fluorescence channel | the run's channels |
| Divisions | Shortest cycle counted | hours box | 4.0 h | 0 upward |
| Motility | Shortest track | hours box | 2.0 h | 0 upward |
| Motility | Shortest track for displacement | hours box | 5.0 h | 0 upward |
| Motility | Longest lag | hours box | 10.0 h | one frame to half the movie |
| Table | Start | combo | Any start | Any start, First frame, Born, After gap, Appeared |
| Table | Fate | combo | Any fate | Any fate, Divided, Present at end, Before gap, Left the field, Lost |
| Table | Search | search field | empty | placeholder `Well, track or lineage…` |
| every view | Correct tracks… | button | | disabled when there are no tracks |
| every view | Share | menu | | the standard plot menu, plus Save track table… |
| Viewer | Channel | combo | the page's channel | the run's channels |
| Viewer | Source | combo | Raw | Raw, Corrected |
| Viewer | Brightness min, max, Auto | fields, button | 1st to 99.9th percentile of the track | |

Every threshold that removes data has its number repeated in the caption of the figure it affects.

## 7. Phone layout (432 px upright; `13`, `14`, `15`)

The page uses the phone shell as it is (`ui/phone_shell.py`); it adds no phone code of its own beyond declaring
its forms.

- **Page** (`13`). The band moves to the Controls sheet; the bottom bar's page button reads `Traces ▾` and
  lists the five views. The status line wraps to two lines. Traces stacks its panels, one group above the
  other, sharing the x axis, with a two-row legend. Divisions and Motility stack their panels in one column and
  the card scrolls; Lineage keeps its shape and scrolls sideways only inside the card's own pan, never the page.
  The caption wraps to the figure's width.
- **Controls sheet** (`14`). The shell lists the view's controls first, as a form, one a row, read downward with no
  sideways scroll (CLAUDE.md §7.10 #4), then the band's actions under *Actions* (**Correct tracks…**).
- **Viewer** (`15`). The Detail tab of the same sheet. Order changes for a thumb: heading, **frame, then
  scrubber**, then the filmstrip as **one horizontally scrolling row** of 56 px thumbnails (a contact sheet
  would push everything else off the sheet), then relatives, the facts line, the Channel and Source combos, actions and
  brightness. The sheet covers the lower part of the figure, so the white line
  cannot be watched while scrubbing on a phone; the position label carries the hour instead.
- Touch targets: the step and play buttons and the thumbnails are at least 44 px after the shell's touch
  scaling; the 38 px desk thumbnail is not used on a phone.

## 8. Interaction

- **Click** a line (Traces), a branch (Lineage), a small point (Divisions, Motility), a path (Motility) or a row
  (Table): focus that track and open the viewer at the frame under the pointer (the track's first frame from a
  point or a row). Picking takes the nearest track within 6 px and prefers the focused one, so a hairball stays
  clickable. A click on empty figure area does nothing; the focus is cleared by the viewer's **Clear focus**.
- **Hover** does nothing: tooltips over lines and points, and thickening the hovered line, are not part of this work.
- **Viewer keyboard**, when the viewer has focus: ← and → step one frame; Home and End go to the first and last
  frame; Space plays and pauses; Page Up and Page Down step one filmstrip row; at the last frame of a divided
  track, ↓ then Enter opens the first daughter (the relatives are ordinary focusable buttons, in tab order after
  the filmstrip). Play runs at four frames a second and stops at the last frame.
- **Plate selection** on the rail decides the wells, as on every Review page. Focusing a track does not change
  the selection.
- **Changing view** keeps the focus. Changing the selection so that the focused track's well is no longer
  selected clears it and closes the viewer.

## 9. Accessibility

- **Not colour alone.** Groups are named at the end of their lines or under their columns, never only in a
  legend swatch. Fates in Lineage are shapes. The focused track is labelled with its name and is thicker.
  Warnings begin with a count. The gap thumbnail is hatched. Start and Fate are words.
- **Themes.** The app has two themes, `blue` and `grey`, both dark, and each plot card has a `screen` and a
  white `publication` plot theme. Contrast against the `grey` theme's plot ground (`#0A0C10`): foreground text
  16.5, muted text 8.1, the three group colours 5.7, 5.9 and 6.5, focus yellow 15.5, warning 10.9, cell
  outline 5.6. All pass 3:1 for graphics and the text passes 4.5:1.
- **Two failures on the publication theme**, both to be handled by the implementer and not by the user:
  the focus yellow has a contrast of 1.3 on white and the warning amber 1.8. On the publication theme the
  focused track should be drawn in the foreground colour with the yellow as a fill inside a dark casing, and the
  warning line in the foreground colour with a leading "Warning:"; the three group colours fall to 3.0 to 3.4
  there, which passes for lines and not for text, so group names at line ends take the foreground colour on
  that theme.
- **Group colours are the user's.** Sample Definitions gives a group the rank colour of its first well, and the
  96-colour palette goes as low as 3.3 on the dark ground and below 3 for 18 of the 96 on white. The page
  cannot fix a palette it does not own; it can and does avoid relying on it (names at marks).
- **Keyboard.** Every control in the band and the viewer is reachable by Tab; the scrubber's keys are above.
  The figures themselves are not keyboard-navigable, as elsewhere in the app; the Table is the keyboard route
  to any track.

## 10. Open questions for the user

Each has a recommendation; the renders show the recommended answer.

1. **Traces: one panel per group, or all groups together, by default?** Recommended: one per group. Together is
   unreadable past about 200 lines (render 02 shows it at 300) and hides the single tracks, which are the point
   of a tracking page. Together stays one click away.
2. **Should cycles shorter than 4 h be left out of cell-cycle length by default?** Recommended: yes, with the
   threshold in the band and the count in the caption. The tracker links some divisions as two, which makes
   one-to-three-frame "cycles"; counting them drags every median down. The alternative is 0 by default and the
   artefact left visible.
3. **Where does "Correct tracks…" live?** Settled: in the band only (always findable); the viewer has no such
   button.
4. **Viewer in the inspector's Detail tab, or its own wider panel under the figure?** Recommended: the Detail
   tab, with Pop out. It is the app's existing place and keeps the figure large; its cost is the 286 px width
   on a 1440 px window (§4).
5. **Relatives always shown, or only at the first and last frame?** Recommended: always shown, lit at the ends.
   A reader who already suspects the division should not have to scrub to the end to reach the daughters.
6. **Does a click on a Table row open the viewer, or only select the row?** Recommended: open it; double
   handling (select, then a button) is slower and the viewer is cheap to dismiss.
7. **Since birth: stop a mean where fewer than 5 tracks of a well remain?** Recommended: yes, and say so. The
   alternative is a mean that ends as one cell's trace.
8. **Defaults for the shortest track (2.0 h) and for displacement (5.0 h), and the 300-line cap.** These are
   judgement calls made on one HeLa movie at 30 minutes a frame. Recommended as shown, expressed in hours rather
   than frames so they survive a different frame interval.
9. **Stale tracks draw nothing.** Recommended (§5). The alternative is to draw them under a warning; say so if
   being able to look at old tracks matters more than never exporting them.

## 11. Risks in the specification

1. **Short artefact cycles.** Seven complete cycles in the renders are under 4 h, the shape a division linked as
   two produces; the source has tracks of one to three frames that are born and divide. Cell-cycle length is the page's headline number and its most fragile one.
2. **Few complete cycles per well.** With a 46 h movie and a 17 h cycle, a well's median rests on 3 to 15
   cycles, and the estimate is biased short because long cycles are the ones cut off by the end of the movie.
   The caption says so; a right-censored estimate would be the correct statistic and is not in the plan.
3. **An interior gap cannot occur in the first version.** Tracks are split at a missing timepoint (tracker
   decision 8), so a track's frames are contiguous and §5.10's gap placeholder is reachable only after
   corrections join two tracks across a gap. The placeholder is designed and rendered; the implementer should
   not expect to meet it in a fresh run, and a test of it needs a made-up track.
4. **"Lost" is three things.** A missed link, a missed segmentation and a death look the same. The page says so
   wherever the word appears; it should never be relabelled "died".
5. **The inspector is 286 px wide on a 1440 px window**, and Scatter's viewer already assumes 300. The track
   viewer is designed down to 280, but the relatives fall below the fold there.
6. **The hairball.** 660 lines in three panels is at the edge of legible; a plate of 60 wells will be far past
   it. The cap and the per-group panels hold for a dozen groups at most; beyond that Traces needs a
   small-multiples grid that this design does not draw.
7. **Large lineages.** The largest lineage here has 11 tracks. A lineage with 30 or more leaves needs a taller
   figure or a scroll; the design fixes branch pitch and lets the card grow, which is untested.
8. **Long tracks in the filmstrip.** A 92-frame track is 19 rows of five thumbnails at 286 px; the strip scrolls
   inside six rows (§4), which is specified here and not rendered.
9. **Displacement is pooled over tracks within a well**, then averaged across wells. Long tracks dominate large
   lags, and the number of tracks behind each lag falls; the figure does not yet show that count per lag.
10. **"One range for the whole track" and the shared channel LUT disagree.** Segmentation and the Image Browser
    use a per-channel range for the plate; the viewer uses the track's own. A cell will look brighter or dimmer
    in the viewer than in Segmentation. The brightness sentence states the range for that reason.
11. **The band wraps to two rows on Traces** at 1440 px (five controls and the action group). It is the band's
    normal behaviour and costs 56 px of figure height; a sixth control should go to the Appearance tab.
12. **Long group names** under the column plots collide past about 14 characters at three groups a panel; they
    need the elision the Plotting page uses, with the full name in the tooltip.
13. **No play or pause glyph** exists in `widgets/icons.py`; one has to be added for the scrubber.
14. **On a phone the sheet covers the figure** while the viewer is open, so the linked cursor cannot be watched
    there.
