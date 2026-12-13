# All-Well

All-Well is a desktop application for fluorescence-microscopy quantification
and analysis. It bundles a StarDist-based segmentation pipeline and an
interactive multi-channel data viewer into a single window, so you can take a
plate of raw images all the way to publication-ready plots without leaving
the app.

```
   Raw images                     Per-well CSVs
       │                       (+ pipeline_info.json,
       ▼                          + per-well image zips)
  ┌──────────┐                          ▲
  │ Analyze  │ ──── process_microscopy ─┤
  │   tab    │                          │
  └──────────┘                          │
       │                                ▼
       ▼ (auto-handoff on success) ┌──────────┐
                                   │  Review  │
                                   │   tab    │
                                   └──────────┘
                                   line / bar / scatter / distribution / heatmap
                                   image table · segmentation · smFISH
                                   statistics · review CSV · batch export
```

This README is the user-facing one — installing, launching, running the
pipeline, exploring results. For internals (where things live in the code, how
to add features, how to debug, and build / environment troubleshooting), see
[`ARCHITECTURE.md`](ARCHITECTURE.md).

---

## Contents

1. [What you get](#what-you-get)
2. [Install](#install)
   - [macOS pre-built app](#macos-pre-built-app)
   - [Running from source](#running-from-source)
3. [Quick start](#quick-start)
4. [Analyze mode — running the pipeline](#analyze-mode--running-the-pipeline)
5. [Review mode — exploring results](#review-mode--exploring-results)
   - [Home](#home) (Overview · Cell Gating · Sample Map — Replicates · Variables · Well Labels — · Ratios · Pipeline Info · QC Triage)
   - [The Review window at a glance](#the-review-window-at-a-glance)
   - [Controls shared by every tab](#controls-shared-by-every-tab)
   - Plotting: [Heat Map](#heat-map) · [Bar Plots](#bar-plots) · [Line Graphs](#line-graphs) · [Response Curves](#response-curves) · [Scatter Plot](#scatter-plot) · [Distribution](#distribution)
   - [Statistics](#statistics) · [Multivariate analysis](#multivariate-analysis) · [Spatial analysis](#spatial-analysis)
   - [Cell tracking](#cell-tracking)
   - [Image Browser](#image-browser) (Segmentation · Image Table · Cell Browser · Playground) · [smFISH](#smfish) · [Review CSV](#review-csv)
   - [Saved Plots](#saved-plots) · [Batch export](#batch-export)
   - [Starting over](#starting-over)
   - [Freeing disk space](#freeing-disk-space)
   - [Copying analysis from another dataset](#copying-analysis-from-another-dataset)
6. [Datasets mode — dataset-level tools](#datasets-mode--dataset-level-tools)
   - [Convert OME-TIFF](#convert-ome-tiff) · [Convert CZI](#convert-czi) ·
     [Convert ND2](#convert-nd2) ·
     [Concatenate datasets](#concatenate-datasets) ·
     [Validate & Repair Dataset](#validate--repair-dataset) ·
     [Subset / Split Dataset](#subset--split-dataset) ·
     [Zip Loose Folder](#zip-loose-folder) ·
     [Merge Plates](#merge-plates) ·
     [Watch Folder](#watch-folder) ·
     [Automation](#automation): [Job Queue](#job-queue) · [Recipes](#recipes)
7. [Using All-Well from a phone](#using-all-well-from-a-phone)
7. [Statistics primer: Rare responders](#statistics-primer-rare-responders) — the reasoning behind the
   Nanowells Statistics view's Rare responders test
7. [Filename schema](#filename-schema)
7. [CSV output format](#csv-output-format)
8. [Performance and GPU usage](#performance-and-gpu-usage)
9. [Building the macOS bundle](#building-the-macos-bundle)
11. [Keyboard shortcuts](#keyboard-shortcuts)
12. [Where to read next](#where-to-read-next)

---

## What you get

- **Analyze tab.** A form-driven launcher for the StarDist nuclear-segmentation
  pipeline. Pick an input folder, set the filename schema and channel tokens,
  pick a segmentation method, hit Run. The pipeline streams its log into the
  window and writes per-well CSVs plus per-well processed-image ZIPs to your
  output directory.
- **Review tab.** Open the output folder and explore: an 8×12 plate-map well
  picker, line / bar / scatter / distribution / heat-map plots, an image
  table for thumbnail comparison, a per-FOV segmentation reviewer with cell
  editing, an smFISH spot-detection view, pairwise statistics, batch export
  to CSV + figures.
- **Datasets tab.** Dataset-level operations that work on whole folders rather
  than one plate at a time: **Convert OME-TIFF** de-interleaves a single packed
  OME-TIFF into a dataset folder, **Convert CZI** does the same for a Zeiss
  `.czi` plate scan — one file holding every scene, or a folder of one file per
  scene — reading the well of each scene out of the files themselves, and
  **Convert ND2** does it for a Nikon `.nd2`, reading each stage position's well
  out of the name NIS-Elements saved with it;
  **Concatenate datasets** appends one
  dataset's timepoints after another's — for when the same plate was imaged in
  two separate sessions and you want one continuous timelapse; and
  **Validate & Repair Dataset** checks whether an Analyze run actually
  finished and fixes metadata drift without re-running the pipeline; and
  **Subset / Split Dataset** copies a filtered slice of wells/timepoints/FOVs
  into a new folder, leaving the source untouched; **Zip Loose
  Folder** groups a folder of loose TIFs into per-well zips with a live
  preview before converting; and **Merge Plates** joins two different plates
  along the well axis into one dataset.
- **One window, one dataset folder.** Analyze writes a folder; Review opens
  it. The hand-off is automatic when an Analyze run completes successfully.
- **Persistence baked in.** Channel-threshold defaults, saved selections,
  ratio metrics, heat-map layouts, per-cell `Included` overrides, and figure
  styling all live next to your data in `pipeline_info.json` and a small set
  of sibling JSON files; reopening the folder restores everything.

---

## Install

### macOS pre-built app

If someone handed you `AllWell.app` (typically inside `AllWell-mac.zip`),
nothing else is required — the bundle ships its own Python + every
dependency.

1. Unzip; move `AllWell.app` to `/Applications` (optional).
2. The first time you launch it, macOS may complain it's "damaged" because
   the bundle is unsigned. Clear the quarantine attribute and re-sign with
   an ad-hoc signature:
   ```sh
   xattr -cr /Applications/AllWell.app
   codesign --force --deep --sign - /Applications/AllWell.app
   ```
3. Double-click to launch.

About **4 GB free RAM** is recommended for StarDist inference. On Apple
Silicon the bundled `tensorflow-metal` uses the GPU automatically.

### Running from source

You'll need:

- **Miniforge** (or another conda/mamba distribution). On Apple Silicon:
  ```sh
  curl -LO https://github.com/conda-forge/miniforge/releases/latest/download/Miniforge3-MacOSX-arm64.sh
  bash Miniforge3-MacOSX-arm64.sh
  ```
- **Xcode Command Line Tools** (Apple Silicon, for native wheel builds):
  ```sh
  xcode-select --install
  ```

Create the environment. The version pins here matter — most of the post-pin
ones are because TensorFlow 2.13 (the macOS-Metal build) won't accept newer
NumPy or `setuptools`:

```sh
mamba create -n allwell python=3.10.14 setuptools=69.5.1 \
    "numpy>=1.24,<1.25" scipy scikit-image matplotlib pillow imageio h5py \
    -c conda-forge -y
mamba activate allwell
```

Verify `pkg_resources` works before going further (if it doesn't, you've got
a too-new `setuptools` — see Troubleshooting in
[`ARCHITECTURE.md`](ARCHITECTURE.md)):

```sh
python -c "import pkg_resources; print('OK')"
```

Install the pip-managed packages. **Always pass `--no-build-isolation`** so
pip honours the mamba-managed pins above:

```sh
pip install --no-build-isolation -r requirements.txt
```

On Apple Silicon, confirm TensorFlow sees the Metal GPU:

```sh
python -c "import tensorflow as tf; print(tf.config.list_physical_devices('GPU'))"
# expected: [PhysicalDevice(name='/physical_device:GPU:0', device_type='GPU')]
```

Run it:

```sh
python allwell.py
python allwell.py --data_dir /path/to/results   # pre-load a dataset
python allwell.py --theme blue                  # this launch in the blue palette
```

The window opens in a neutral charcoal-grey palette. A second palette, blue, is
offered beside it: open the dataset button at the top of Review's sidebar and
choose **Palette: Grey** or **Palette: Blue**. The choice is remembered, and it
applies the next time All-Well starts — the menu says so under the two entries.
For one launch only, `--theme blue` (or `ALLWELL_THEME=blue`) overrides the
remembered choice. The two palettes differ only in color; both keep the same
layout, control sizes and spacing. Nothing about a dataset or an export changes
with it: the well colors that identify samples, and the white-background
palette figures are exported in, are the same in either.

The well colors were redrawn so that every one reads against the dark plot
background, and wells you select together — neighbours along a row or down a
column — stay distinguishable, including for color-blind readers. A selection
whose color is already saved with a dataset keeps it; selections made from now
on take the new colors, so a dataset saved before the change can show both.

The pipeline alone (no GUI) can be invoked directly — useful for CI or
batch processing on headless workers. `--input_dir` must hold one `<WELL>.zip`
per well; the pipeline refuses loose images and per-well folders, naming them,
exactly as Analyze does, and refuses two archives that name the same well
(`A1.zip` beside `A01.zip`):

```sh
python process_microscopy.py --help
```

#### Nanowell arrays (Analyze ▸ Plate type, or the command line)

The section and the Review page belong to the Nanowells feature: a build made from a profile without it
(`ALLWELL_PROFILE`, as for a feature-subset executable) shows neither. The command-line `--nanowell_format` works in every
build.

In the Analyze pane, set **Channels ▸ Plate type** to **Nanowell array** — the **Nanowell array** section appears below
Segmentation — and set the Role of the channel the tiles are imaged in to **Phase**. The section asks for the plate format (100 µm or
50 µm nanowells, or **Custom size**, which shows two more fields: the nanowell diameter and the lattice pitch,
centre to centre — the run measures the pitch on the tiles, so it is a starting value), the **Array geometry**
and, optionally, the margin around a nanowell that must lie inside one tile
for that tile to own it, the angle of the central square's edges to a lattice row, and the occlusion and
clipping thresholds below which a nanowell carries its state but no cell count. A blank field uses the default.

With **Plate type: Nanowell array**, the Segmentation section's **Method** is **Nanowell cell count (Cellpose, on the
Phase channel)**: a nanowell run does not use the segmentation methods the selector offers, so the selector is
hidden, and the cell count's own settings are shown in place of their parameters: **Cellpose model**,
**Segment on**, **Segment**, **Resize**, **Cell diameter (µm)**, **Flow threshold** and **Cell-prob threshold**. Set the Role of the channel the tiles are imaged in to
**Phase**. Set Plate type back to **Standard plate** and the selector comes back with the method you had chosen. The cell diameter sets the scale the model looks for cells at: with Resize
*To the cell diameter*, Cellpose resizes each image so that a cell of that diameter becomes its own 30 px. It is not
necessarily your cells' real size. It starts at 19.5 µm, which at 0.65 µm per pixel is exactly 30 px, so Cellpose
segments the images as imaged, without resizing — about four times faster than at the cells' real ~10 µm, which it
enlarged ×1.95 — and on a plate imaged at 0.65 µm per pixel it counted as well. At another pixel size, enter
**30 × your pixel size** (0.325 µm per pixel → 9.75 µm) for the same no-resize speed, or set **Resize** to *None*,
which does the same at any pixel size; or enter the cells' real diameter to have Cellpose enlarge them to its scale,
which is slower. Either way, check the counts on one well first. A blank field uses the pipeline's 15 µm default. The count
reads only these — not the pixel diameter label-free shows outside nanowell mode. When a pixel diameter was set there
and the µm field is empty or still holds the 19.5 µm it starts with (not typed by you), choosing **Nanowell array** converts it with the pixel size the dataset's acquisition record
gives and fills the µm field, and a note under it says so; a µm size you entered is never replaced. Without a record
that gives the pixel size, the note says the pixel diameter is not used and asks for the size in µm.

**Cellpose model** chooses what counts the cells: *cpsam* (Cellpose-SAM, the default), *cyto3* (Cellpose 3's
generalist) or *livecell_cp3* (the Cellpose 3 model trained on phase-contrast images of eight cell lines,
LIVECell). All-Well installs Cellpose 4, which has only Cellpose-SAM: *cyto3* and *livecell_cp3* run only where
Cellpose 3 is installed instead, and on Cellpose 4 the run stops on them with a message naming the model rather than
counting with a different one. A model's weights are downloaded the first time it is used (about 1.2 GB for
Cellpose-SAM), so the machine that runs the analysis needs internet access then. Cellpose-SAM is a large model: run
it on a GPU. On a remote host bootstrapped with the Cellpose environment it runs in bfloat16 on a GPU that supports
it, and in full precision (float32, with the GPU's faster TF32 maths) elsewhere; the log line
`Cellpose cpsam on cuda:0 (…), TF32, bfloat16` says which a run used. A run made before Cellpose-SAM was the default counted with *cyto3*, and its settings say so. Which counts your cells better depends on the
cells, so compare them on one well with **Test detection** before a plate-wide run: its crops show the outlines the
run itself would count, cut from the whole tile segmented as the run segments it.

**Segment on** chooses the image the model counts cells in. *Rim-removed* (the default) is each nanowell divided by a
picture of an empty nanowell, which takes the bright rim away, so the model is not drawn to it; it is a ratio image no
model was trained on. With an **Empty reference well** named, that picture is the reference well's at the same
timepoint: a loaded well's own picture is made from nanowells that all hold cells, so dividing by it fades the cells
along with the rim, most of all in crowded nanowells. Without one, or on a tile the reference does not fully cover, it
is the well's own picture, and the timepoint's `template` → `segmenter_template` entry in `<well>_grid.json` says which
was used. *Raw image* is each tile as it was imaged — what Cellpose's models, Cellpose-SAM among
them, were trained on — with the nanowell's bright rim in it. Either way a cell is counted
in a nanowell only when its centre lies inside the nanowell's interior, so a cell found on a rim is not counted, and
confluence is measured on the rim-removed image. Test detection's crops show the image the model was given (their
tooltip says which). A run made before this setting existed also counted on the rim-removed image.

**Segment** chooses how much of each tile the model is given. *Each nanowell* (the default) gives it each nanowell
separately — a crop around it, with Cellpose-SAM 32 crops at a time so the GPU works on several at once — rather
than the whole tile at once: the lattice between nanowells holds no cell that is
counted, and on a slow GPU it was most of the work. *Whole tile* gives it each tile in one piece, as runs made before
this setting existed did, and their settings say so. Compare the two on one well with **Test detection**, which
segments as the run would. (On the command line: `--nanowell_segment_scope nanowells|tile`.)

**Resize** chooses whether Cellpose resizes each image before segmenting it. *To the cell diameter* (the default, and
what every earlier run did) resizes by 30 ÷ the cell diameter in pixels, so a cell reaches the 30 pixels Cellpose's
models work at. Where cells are smaller than that in pixels it is an enlargement, and the network's work grows with
its square: at 0.65 µm per pixel a 10 µm cell is 15.4 px, enlarged ×1.95, nearly four times the pixels. *None (as
imaged)* segments each image as it is, which is that much faster, at whatever the model makes of cells at that size
— compare the counts on one well before a plate-wide run. With *None*, the cell diameter no longer sets the scale,
so the field is greyed out.
(On the command line: `--nanowell_resize none`.)

**Flow threshold** and **Cell-prob threshold** are Cellpose's two detection thresholds for the cell count. Blank
uses Cellpose's own values (flow `0.4`, cell-prob `0`), which every earlier run counted at; typing those same values
changes nothing, and a plate counted at them is not re-counted.
- **Cell-prob threshold** (`-6` to `6`) is how confident Cellpose must be that a pixel belongs to a cell. **Turn it
  down** (`-1`, then `-2`) when the count misses real cells outright: faint or low-contrast ones, such as large
  dendritic cells in brightfield beside T cells that are counted well. Too low and background starts to be counted
  as cells, so compare the counts of one well before a plate-wide run.
- **Flow threshold** (`0` or more) is how far a cell's outline may disagree with the flows Cellpose predicted before
  the cell is thrown away. **Turn it up** (`0.8`–`1.0`) to keep irregular cells that are found and then rejected;
  `0` keeps every outline.

A run at other thresholds segments every nanowell again rather than reusing the cell outlines an earlier run kept,
and its settings record the thresholds, so the wells counted before are re-run rather than treated as up to date.
(On the command line: `--nanowell_flow_threshold`, `--nanowell_cellprob_threshold`.)

Whichever you choose, the model is given the nanowells only: everything outside each nanowell's interior — its rim
and the lattice between nanowells — is set to plain grey, and the brightness range is taken from the nanowells'
interiors across the tile. On the image as imaged the rims are the darkest and brightest things on a tile, and
when the range was taken from the whole tile, cells were left a sliver of it: Cellpose-SAM then counted almost every
nanowell empty, except at the array's edge, where a tile holds fewer rims. The range is pooled over a tile's
nanowells, so an empty nanowell is not stretched to look busy. Before the range is taken, each nanowell's interior
is shifted to the tile's typical nanowell brightness: on brightfield a few nanowells are much brighter than the
rest, and without the shift they sat outside the range and were counted empty. The shift changes a nanowell's
brightness, not the contrast of its cells. Runs made before this counted with the whole tile's range, and their
settings say so; on the command line, `--nanowell_segment_scale tile` does the same, and `nanowells` uses the
nanowells' range without the shift.

A nanowell worker spreads its well over the cores the run gives it: it places and registers several timepoints at
once, measures a timepoint's tiles in parallel while Cellpose works on the GPU one batch at a time, and prepares the
next timepoint while the current one is on the GPU. The numbers it writes are exactly those of a one-thread run. It
also keeps each tile in memory from the moment it is first read until its timepoint has been measured, so the
cluster's shared filesystem is read once per tile instead of twice. How much it keeps is limited by the memory the
job may use — a Slurm job's `--mem`, not the whole node's — shared among the workers. When that is too little and the
plate is on a network filesystem, the well's archive is copied to the node's own disk (`$SLURM_TMPDIR`, else
`$TMPDIR`, else the system temporary folder, never a memory-backed one) first, one worker at a time, and the copy
disappears when the well ends, even if the run is killed. On macOS and Windows, which do not say how much memory is
free, nothing is kept and every tile is read as before. Each well's log says which it did:
`Well A01 — 510 tile(s) kept in memory between locating and measuring (…)`. It also says what the well's threads
were given and what limited them: `Well A01 — locating 3 of 17 timepoint(s) at once (memory: …)` and
`Well A01 — measuring up to 7 tile(s) at once (the worker's 7 threads); the next timepoint is prepared while this one
is on the GPU`. When Cellpose has no GPU to run on, a
worker measures one tile at a time, since Cellpose then uses every core itself. Setting the environment variable
`ALLWELL_NANOWELL_THREADS=1` on the machine that runs the pipeline makes every worker do one thing at a time again.
For a remote run, put `export ALLWELL_NANOWELL_THREADS=1` in the remote account's `~/.bash_profile` when runs are
scheduled through Slurm (the run's shell on the node is a login shell), or in `~/.bashrc` when they run on the host
directly.

While a run counts, its log says how far it is: `Well A01 — 24h: 120/400 nanowells segmented (1.5 s each, about
7 min 0 s left; per nanowell, Cellpose's network 0.20 s, its masks 1.10 s)`, about every tenth of a timepoint's
nanowells. The last part is Cellpose's own timing, so a slow count says whether the GPU's network or the step that
turns its output into cells is taking the time. On the pinned Cellpose that second step is built for a whole
batch of nanowells at once rather than one nanowell at a time, which gives each nanowell the same cells and takes a
fraction of the time; on any other Cellpose version, Cellpose builds them itself, one at a time. Before each timepoint is counted, a line gives the scale Cellpose sees
it at: `Well A01 — 24h: Cellpose cpsam at 0.65 um/px — a cell of 10 um is 15.4 px, so Cellpose resizes each image
x1.95; a nanowell's crop is 185 px, 360 px as the network sees it` (with **Resize** set to *None* it says Cellpose is
set not to resize). Cellpose's own *No cell pixels found.* — which it
prints for every image it finds no cell in, once per empty nanowell — is no longer shown. A nanowell with no cell is
recorded as measured with 0 cells (state *empty*): the Nanowells page counts it as a zero in its count, growth and
occupancy metrics, and it adds no rows to the per-cell table the other plots read.

**What the model was given.** Each well's results include `nanowells/<well>_segmenter_input.png`, fetched with the
tables on a remote run: for the well's first timepoint counted, the eight nanowells nearest the array's centre (top
row, blue frames) and the eight farthest from it (bottom row, orange frames), each exactly as the model was given it —
same image, same brightness scale, so a nanowell the model saw at low contrast is drawn at low contrast. Each crop
also shows the counting circle in yellow: a cell is counted only when its centre lies inside it (0.9 of the nanowell's
fitted radius, about its fitted centre). Cells the model found are outlined green when they were counted and red
when they were found but left out because their centre lies outside the circle. So a cell with no outline was never
found, a red one was found and not counted, and a circle off the nanowell's centre is a misplaced fit. It is the way to see what went wrong when nearly every nanowell comes out empty,
including where Test detection cannot run (it runs on this computer, so a Windows install whose Torch cannot load
cannot use it).

**Array geometry** says how the array is found. *Hexagonal lattice in a circle* (the default) looks for nanowells
on a hexagonal lattice inside a circular array. Either way the nanowells' diameter is measured on the images — one
diameter for the whole well, the median over its timepoints — and the nanowells are found, fitted and measured at
it; the plate format's diameter is only a check, and a measured diameter more than 25 % off it is written as a note
on the timepoint with both numbers. The format's diameter is used only when none could be measured, and the note
says so. *Infer from the image* assumes only
that nanowells are light and the lattice between them dark: it separates light from dark to find where the
nanowells are, and reads from their positions whether the lattice is hexagonal or square, its pitch and
orientation, and the array's outline (a circle, or whatever shape the nanowells fill), then gives every nanowell
its address on that lattice. A nanowell a bubble hides keeps its address and is reported as occluded, and the
grid record counts how many sites showed no nanowell. A nanowell the timepoints agree on keeps its address at every
timepoint, and where a bubble hides it at one it is written as occluded there; a whole edge row seen at only one
timepoint counts, but a single bright speck one timepoint alone shows beside the array does not, and that
timepoint's notes name it. The plate format's pitch and
diameter are then compared with what was measured: a pitch more than 5 % off is written as a note on the timepoint
with both numbers (the addresses always use the measured pitch), and the diameter as above. A format whose
nanowells would fill the measured pitch is a note too, not a refusal. A timepoint whose array lost a whole edge row (a bubble along
the edge) cannot say which edge, so unless the central square anchors it, it is measured without addresses and the
grid record says why; one whose lattice is a different kind from the well's other timepoints — or from the timepoints an
earlier run kept, when it is added incrementally — is refused by name. A
square lattice must sit within 40° of the image's axes: turned nearer 45° its axis cannot be told and the timepoint
is refused with the angle. On a square lattice a nanowell's ring is the number of lattice steps along the larger of
its two coordinates, and the Nanowells page's Array view lays each timepoint's nanowells out on the lattice its record names.
While the mode is on, the segmentation method is set to label-free and locked (your choice returns when the mode
is switched off). Run refuses to start, naming the fix, when a number is out of range or the Phase channel is
unmarked (unless channel auto-detection will name it), and, for a single run with auto-detection off, when
there is no acquisition record, the wells are not zips, a tile the record names is missing from an archive, or
the tiles of a well cannot be placed.

**A dataset without an acquisition record** (converted before the converters wrote one) can still be run: fill in
**Tile grid** (rows x columns, e.g. `5x5`), **Scan order** (the corner the stage started from and whether it ran
along rows or columns, back and forth or not), **Tile overlap** and **Pixel size**. Each well's fields are taken
in the order of their names, numerically (`F2` before `F10`), as the stage visited them; the run logs how it
placed them, and refuses a well with more fields than the grid holds, or fewer (a scan that stopped short).
Nothing is written into your input folder.
A record, when there is one, is always used instead. Use **Test detection** first: a wrong scan order puts tiles
in the wrong places, and the montage shows it. The record, archive and grid checks are not made when **Detect schema &
channels at run time** is on, or for a queued job whose input folder does not exist yet; the pipeline itself
still refuses such a well, naming the reason. An overlap shorter
than a nanowell needs is logged once as a warning with the expected number of nanowells on a seam, and the
run goes on. Those nanowells are still counted: each is measured from an image blended from the tiles that cover
it, and its row is flagged `fused` so you can keep or leave out the seam nanowells in Review (the **Subset**
condition *On a tile seam*). A nanowell near the scan's outer edge, inside one tile but short of the margin, is
counted on that tile and flagged the same way.

**Z stacks.** When the input holds Z stacks and **Measure on** is set, every tile is located on its own sharpest phase plane,
whichever **Measure on** you chose: one plane per tile, so tiles of one well may sit on different planes, and the planes
are kept with the well's result (the grid record's `geometry_plane_index`). **Measure on** then decides what the cells and
the fluorescence are measured on, as in any other run. A Reuse registration folder (below) located on another kind of
image, such as page 0 of the stacks, is refused with the reason.

A stack run reads each tile whole, so a well reads about as many times the data of a 2-D run as its tiles have planes. Before
the run starts, the checks that follow Run say so as a warning once the input's record states more than one plane and **Measure
on** is set: "Each tile is a stack of 11 planes: every tile is read whole to take its sharpest phase plane, so a well reads about
11× the data of a 2-D run." A well whose tiles hold many planes is also measured on fewer tiles and timepoints at once, because
each is counted as the whole stack it is read from; the run's log says when that is what limited it ("tiles of 11 planes").

**Reuse registration** (a folder and a **Browse…** button) is for analysing a plate a second time with other
segmentation or measurement settings — another cell diameter, margin, Cellpose model, or occlusion or clipping
threshold — without locating it again. Name the earlier run's output folder — the one that holds its `nanowells/`
folder, which for a dataset laid out as `in/` and `out/` is `<dataset>/out`, not the dataset folder and not
`nanowells/` itself — and the run takes that run's result for
every timepoint as it is: the tile positions, the lattice, the central square and every nanowell's address
(`nanowells/<well>_located.npz`, which every run writes). Nothing is located; the run goes straight to counting
cells. Nothing about the images or settings is compared either, so name only a folder from this plate. What the run
does check, before any well starts, is that the folder fits the plate: a result for every timepoint of every well
being analysed, covering the same tiles the acquisition record lists and found on the same kind of image (page 0, or each tile's sharpest phase plane in a Z-stack run). When it does not, the run stops and names each
well and timepoint that does not fit. A folder analysed before located results were kept has none, so it is refused
the same way — re-analyse that plate once without the field to give it one. The log says, per well, how many
timepoints were taken and from where, and each taken timepoint's grid record names the folder (`located_from`,
`registration.reused_from`). Results are kept per folder: a later run into the same output folder that names another
Reuse registration folder, or leaves the field blank, analyses every well again rather than keeping results located
from a folder it did not name. Left blank, a plate re-run into the folder it was analysed into reuses that folder's own
tile registration only where it was made from exactly the same images and settings, and locates the rest. Run
refuses to start when the folder is not a nanowell run's output folder. On a **remote host** the same happens:
before the run starts, each well's located timepoints from this folder (and its grid record and cell masks) are sent
to the host (`stored registration sent for N well(s)` in the log), which takes them as they are. A dataset
analysed remotely records the Reuse registration folder named on this computer, or none, never the host's own copy of
it, so **Re-run anchored wells…** and **Open pipeline_info.json** fill the field the way a local run's dataset
would. A dataset fetched by an older version may still name the host's copy (a path ending in `/reg`). That path is
not restored: the field is left empty, and the log says so with a `Nanowells: Reuse registration from was left
empty …` warning. The output folder's own registration is still reused where it fits.

**Test detection…** runs registration and detection on one well at one timepoint, in the background, and opens a
window with the montage: every nanowell outlined (green empty, blue holding cells, amber occluded, red
clipped, grey without an address, dashed purple on a seam), addresses written once you zoom in far enough to
read them, the origin method, the nanowell diameter measured on the plate, the measured overlap against the one a
nanowell of that diameter needs, and a few
rim-suppressed nanowells beside their segmentation. Untick **Nanowell outlines** to see the montage without
them — the outlines cover the very edges you are checking them against — and tick it again to bring them back;
neither re-runs the detection. Use it before a plate-wide run: if the addresses do not
land on the right nanowells, the run would not either. Finding the nanowells does not need Cellpose; only counting
the cells in them does. Without it Test detection still draws every nanowell with its address and state, outlines
the ones it could see in grey as *not counted*, shows no crops, and says at the top of its notes that Cellpose
could not be loaded. A run needs Cellpose, so install it before starting one. Test detection runs in a separate process, as an analysis
does, so a Cellpose or Torch that crashes outright when it loads cannot close the app: the nanowells are drawn
uncounted, and the note names the crash (on Windows, an exit code such as `0xc0000138`).

On a Z stack, **Test detection…** finds the wells where the run will: it uses the Z settings on the form, locates each tile on its
sharpest phase plane (among the planes you chose to consider) and counts cells on the plane or projection the run would measure on.
The first note under the montage says which planes it used, for example "Located on each tile's sharpest phase plane (planes 2 to 4
of 11); cells counted on plane 6". If a stack has no plane 6, it says which file and does not run.

The same run from the command line:

A plate imaged as overlapping tiles of a nanowell array can be analysed one well at one timepoint at a time,
with every tile of the well together. The input is the usual `in/<WELL>.zip` per well, one phase image per
tile per timepoint, plus `in/acquisition.json`, the record that says where each tile sits in its well (the
converters write it). A CZI record places the tiles by itself; an OME-TIFF or ND2 record carries the stage
positions and pixel size but cannot say which way the stage axes run against the image's, so such a dataset is
run with the tile grid described, as below. Add the nanowell flags:

```sh
python process_microscopy.py --input_dir plate/in --output_dir plate/out \
    --phase_token PHASE --fluor_tokens GFP --nanowell_format 100um
```

`--nanowell_format` (`100um`, `50um`, or `custom` with `--nanowell_diameter_um` and `--nanowell_pitch_um`) turns
the mode on and sets the nanowell diameter and the starting lattice pitch (the run measures the pitch on the
tiles); without `in/acquisition.json`, `--nanowell_grid 5x5`, `--nanowell_scan top-left-row` (a corner, `row` or
`column`, optionally `-serpentine`), `--nanowell_overlap_percent` and `--nanowell_pixel_size_um` describe the
tiles instead;
`--phase_token` names the channel the tiles are imaged in. `--nanowell_cell_diameter_um` (default 15) is the
cell size the label-free segmenter is given, `--nanowell_margin_um` the margin around a nanowell that must lie
inside one tile for that tile to own it (default a tenth of the diameter), and `--nanowell_square_edge_deg` the
angle of the central square's edges to a lattice row (default 0). `--nanowell_geometry infer` finds the array by
its contrast and infers the lattice kind (hexagonal or square), pitch, orientation and outline, as *Infer from
the image* does on the form; without it (`hex_circle`) the array is a hexagonal lattice in a circle.
`--nanowell_cellpose_model` chooses the counting model (`cpsam`, the default; `cyto3` or `livecell_cp3` on a
Cellpose 3 install), as **Cellpose model** does on the form. `--nanowell_registration_from <folder>` takes an earlier run's tile positions and addresses as they
are, as **Reuse registration** does on the form. Wells must be zips.

The output folder holds the same files a standard run writes, `pipeline_info.json` and, per well,
`<prefix>_<well>.csv.gz` and `<well>_out.zip`, with a `nanowells/` folder beside them for what only a nanowell run
produces. Each cell row names the nanowell it sits in, so the two can be put back together. Three things about the
familiar files differ from a standard run:

- **The per-cell CSV holds only cells counted inside a nanowell.** A cell on the lattice between nanowells, or
  outside the array, has no row.
- **Its columns are a fixed, shorter set:** `well`, `fov` (the tile that owns the cell's nanowell), `timepoint`,
  `timepoint_hours`, `nucleus_id`, `area_px`, a `<channel>_mean_intensity` per channel, the nanowell's address
  `nw_q`, `nw_r`, `nw_ring`, `nw_label`, and the cell's position in the well, `well_x_um`, `well_y_um`. There are no
  shape features. `nw_label` is written as `q_r` (for example `-1_0`), not as the ring label (`1.3`, ring 1, position 3);
  use `nw_q` and `nw_r` to match a cell to its nanowell.
- **`<well>_out.zip` holds one stitched montage per timepoint**, not per-field masks and overlays.

In `nanowells/`, per well:

- `<well>.csv`: one row per nanowell and timepoint (its address, position, state, imaged and visible fractions,
  cell count, confluence, and fluorescence over the nanowell floor's background). A nanowell no tile could see, or
  that was hidden, has a row with its state and **no number**, never a zero.
- `<well>_grid.json`: the registration, lattice and status of every timepoint.
- `<well>_identity.json`: whether each timepoint's addresses stayed on the same physical nanowells. It is
  missing when the check could not run; **Run identity check** on the Nanowells page's Identity or QC view runs it
  again.
- `<well>_template.npz`: the picture of an empty nanowell, kept so a later incremental run can reuse it.
- `<well>_outlines.npz`: the outline of every cell the run counted, which the Nanowells crops draw when **Cells** is
  on. Only Review reads it; deleting it turns the outlines back into dots. A remote run fetches it back with the
  well's tables.
- `<well>_located.npz`: what locating each timepoint found (its tile positions, lattice, central square, origin and
  every nanowell's address). A later run with this folder named as **Reuse registration** takes it as it is instead
  of locating the plate again. A remote run fetches it back with the well's tables.
- `<well>_masks.npz`: the cell masks Cellpose returned, kept so a re-run of the well — after an anchor is set, or
  with settings that do not change what Cellpose is shown — segments only what it has not seen. Each is taken back
  only for the exact pixels, scaling and model it was made from; anything else is segmented again. Deleting the file
  costs nothing but time. A remote run fetches it back with the well's tables, and a remote re-run is sent it (with
  the well's registration, from the Reuse registration folder or else the output folder), so a well re-run on a
  host is not segmented again either. The per-cell Scatter selects cells by `timepoint_hours`, so a nanowell plate
analysed before the per-cell CSV carried that column shows no points there (the line and bar plots are
unaffected); re-analyse it with **Redo it** (`--force`) to rewrite its tables.

Four columns of that table say what Cellpose was actually shown, for when a nanowell's count looks wrong next to
its neighbours'. Before counting, each nanowell is brought to a common brightness (`level_offset`, `level_gain`),
divided by the picture of an empty nanowell, and the whole tile is then rescaled for Cellpose. `segmenter_floor`
is where the nanowell's floor landed on Cellpose's 0–1 scale, and `segmenter_contrast` how much of that scale its
contents span. A zero count beside a `segmenter_contrast` of a few hundredths, where its neighbours read several
tenths, is a nanowell whose cells Cellpose could barely see — not an empty one. Test detection's crops are drawn on
the same scale, so such a nanowell looks faint there too.

**No empty nanowell is needed.** A plate seeded at twenty cells to a nanowell has none, so nothing is read from
"the empty ones": the picture of an empty nanowell every nanowell is divided by is built, pixel by pixel, from the
value most nanowells share there (cells sit in different places in different nanowells, so the bare floor is what
they agree on), and the same idea gives each nanowell's floor, the texture that counts as bare floor, and each
fluorescence channel's background. Tiles imaged at different brightness or with a different offset, and light that
is brighter toward the middle of a well, are measured alike: each nanowell's brightness comes from the contrast
between its floor and the lattice around it (taken over its neighbours on the same tile, so one nanowell covered in
cells does not set its own), and its offset from the lattice around it, likewise taken over its neighbours, so
debris or a halo on the lattice beside one nanowell cannot brighten or darken that nanowell alone. The grid record's `normalisation` block
says how much light was added across the well (`offset_range`) and what share of the nanowells' floor read as
cells (`cell_share`); over half is noted, because the texture threshold then reads low. One limit: where most
nanowells hold a cell at the **same** place (cells gathered at the lowest point of a curved floor), that cell
becomes part of the empty-nanowell picture there and is not counted. One texture threshold serves every tile of a
timepoint.

**Fluorescence background.** Every fluorescence number of a nanowell — the cells' fluorescence and the nanowell's
fluorescence alike — is measured above one background, chosen in the Nanowell section's **Fluorescence background**
(on the command line `--nanowell_fluor_background`):

- **This well's nanowell floor** (the default) — the typical level of the bare nanowell floor on the same imaging
  tile of the same well. It needs nothing else, but nanowells crowded with cells leave little bare floor to read it
  from.
- **Empty reference well** (`--nanowell_fluor_background empty_well`) — the floor level of the **Empty reference
  well**'s nanowells at the same timepoint, one level per channel for the whole well. No cell of the measured well
  can raise it, and like confluence it follows exposure or medium changing over the time course. It needs an Empty
  reference well; the form refuses to start without one. Like confluence, it believes the well you name is empty.
  Where that well has no level for a channel — no image in it, or it was not measured in this output folder — every
  fluorescence number of that channel is **blank** there, never measured above something else, and the timepoint's
  notes say why.

The level taken off is written beside each nanowell as `<channel>_background` in `nanowells/<well>.csv`, so a
number can always be traced to what it was measured above. A nanowell run applies **no Image correction**: the
flat-field and the background subtraction of the standard pipeline (rolling disk, robust mesh and the rest) are
local filters that would treat a nanowell full of cells as background, and the form hides that section while
**Nanowell array** is chosen.

**Confluence needs an empty reference well.** Confluence is read as texture against an empty nanowell, and a loaded
well has none: calibrated on its own cells, a nanowell half covered read 1-3 %. So name a plate well that holds no
cells in **Empty reference well** (on the command line `--nanowell_empty_well H12`); left blank, the field reads
*none: no confluence*. A named well that is not among the run's wells and was not measured in the output folder
before — a well this plate does not have, or a typo — is warned about in the run log before any well runs. It is
analysed before the other
wells, and at every timepoint each well's confluence is read against that well's empty nanowells imaged at the same
timepoint, which also corrects for exposure or medium changing over the time course. Without one — none named, or a
timepoint it does not have — **no well has a confluence** there (blank, never 0); the timepoint's notes in
`<well>_grid.json` and the run log say why. **The well you name is believed to be empty**, whatever the cell count
finds in it: debris and floor texture in an empty well are often counted as cells, sometimes in most of its
nanowells, and they never stop the well being used as the reference. Filter debris afterwards in QC. When more than
5 % of its nanowells hold a counted object, its own timepoint's notes and the run log say so, with the share, in case
the well was mistyped; the reference well's grid record holds what was counted (`confluence_reference`). An output
folder whose reference an earlier version refused (`"status": "loaded"` in
`nanowells/_confluence_reference/reference.json`) re-analyses the reference well at those timepoints, and every well
read against it, on the next run — locally or remotely — without Force. The reference well also measures how many
cells the model finds where there are none: its cells counted per nanowell are saved with its verdict
(`false_cells_per_nanowell`) and written on every other well's timepoint (`template` →
`reference_false_cells_per_nanowell`), the baseline that well's counts sit on. Counts on the rim-removed image use the
reference too (see **Segment on**); counts on the raw image do not depend on it, and fluorescence does only when
**Fluorescence background** says so (below). **Test detection**
divides by the well's own picture, because it has no reference to read, and says so when one is named. A remote run
that does not include the reference well — re-running a few wells, or resuming a plate whose reference finished
earlier — is sent the reference this computer already holds, so its wells keep their confluence. A well is kept as up to date only beside the reference it was read against: when the reference well is analysed for the first time after them, analysed again on other images (re-exported, forced), or given a template at a timepoint where it had none before, every well read against it before is analysed again, locally or sent again to a remote, and the run log says which and why. Running the reference again on the same images changes nothing and re-runs no other well. Results measured this way carry a measurement version: adding timepoints to a dataset
measured by an earlier version analyses the well again in full, and Merge Plates refuses to combine two datasets
measured by different versions. The nanowells of a circular array are the
ones the images support: those inside its rim, those detected at any timepoint, and those at the rim that no image
showed in full; floor just beyond the rim that every image showed empty is not a nanowell and has no row. Adding a
timepoint to an analysed well gives the same nanowells a run over every timepoint would: when the new images show a
rim nanowell the earlier ones did not (or show one empty), the well is analysed again over all its timepoints; the
run log warns, the grid record says how many nanowells were added and removed, Validate lists the well, and the
Nanowells page notes that its earlier timepoints' numbers were rewritten. Adding a timepoint that changes nothing
analyses only that timepoint. Each timepoint finds its own origin, so one that cannot read the central square and
takes the array's centre instead can land a nanowell or more off, and every address there would then name a
neighbour — joined over time, each nanowell would be paired with the one beside it. The run compares where each
timepoint's nanowells sit against the others' and moves a timepoint that is off onto the best-anchored timepoints'
addresses: an anchor set by hand counts above the central square, the square above the array's centre, and among
equals the most timepoints win, so a day-0 square is never moved to match later days that all lost it. The grid
record names the step (`origin_shift`) and the Array view prints a warning line for that timepoint. When two
timepoints anchored equally well disagree and nothing breaks the tie, both are left unaddressed with the reason, and
setting an anchor by hand on one of them settles it. Adding a timepoint to an incremental run that disagrees in this way with the
kept timepoints, and outranks them, analyses the well again over every timepoint, and a dataset whose record holds
such a disagreement from an earlier version is analysed again rather than added to. A timepoint further off than
the run can match is still flagged as a roster mismatch, with a note and a warning in the Array view, and does
not decide the rim. A dataset analysed with an earlier version keeps the set of
nanowells it was analysed with when timepoints are added to it; Validate, Merge Plates and the Nanowells page name
wells whose sets two versions decided, since they count the rim differently. Test detection shows the rim one
timepoint supports and says so. A timepoint that could not
be placed, found or addressed is named in the grid record with the reason, and the other timepoints still run.
An unaddressed timepoint is still measured on every nanowell of its array — one a bubble hides included — with the
address columns blank, until an anchor (the central square found, the rest of the plate, or one set by hand) names
them. An unaddressed timepoint's reason names every source it tried and why each was refused — for the central square,
whether no site could be scored, the most square outline read under the floor (with its score), or it did not
stand far enough above the next most square, by its lead or by how many times the next one's score it is (with
both scores) — and the grid record keeps those scores.
When a well's own evidence cannot say which nanowell is which (no visible central square, no readable array
edge), the end of the run addresses it from the plate's other wells, which move together between timepoints,
and says how many it anchored and how many remain unaddressed. It also compares each well's nanowell diameter
with the rest of its plate's and names, in the run log, any well more than 5 % off: those wells share a mold, so
such a well's measurement deserves a look.

**Setting the anchor by hand.** When the run cannot find a well's central square, you can point at it. In
Review, open the Nanowells page, choose the *Array* view, pick the well and timepoint, and set **Image** to
*Full resolution* (or choose *Layers → Show as → Full montage*). Zoom to the square, turn on **Set anchor**, and
click it. The click is saved in `in/nanowell_anchors.json`
beside the acquisition record; the run snaps it to the nearest nanowell, so it only has to land on the square.
When several wells and timepoints need an anchor — the usual state after a run — open the Nanowells page's
**QC** view, which shows every timepoint needing a look at a glance, and resolve them one class at a time
instead of picking each one. Choose the class under **Problem** in the Display page's *QC* section (one pop-up list with an entry for each,
named with its count — *not addressed*, *contradicted*, *inconclusive*, *partial*, *not located*; hover an entry
for what it means) and press **Resolve** on the
band (*Resolve: 330 timepoints*), or
simply **click any cell** that needs a look: that timepoint opens, and the walk goes on through every other
timepoint of the same class. Each one opens where it is fixed, with the **Resolve** page of the Inspector (opened
for you, and again from the **Resolve** chip under the figure) saying:

- **Problem** — what is wrong with this timepoint, with the run's or the identity check's reason;
- **Do this** — exactly what to click, and where. On the montage a dashed **ring** marks the best evidence of where
  the central square is, and the card says what the ring is: where the reference timepoint's square matches this
  montage, the square the run picked (and whether it trusted it), or the array's fitted centre. The view opens
  zoomed on the ring; without one, at 10× on the centre of the whole-well montage, where the square usually is.
  Press **Fit** (under the figure) to see the whole well;
- **Then** — what happens when you do it, how many of the class are left, and what comes after the class.

What each class asks of you:

- **not addressed**, **contradicted**, **inconclusive** open on the *Array* view with **Set anchor** already on:
  click the middle of the central square — on the ring when the ring is on it — and the anchor is saved and, after
  a moment, the next one opens. An anchor you set comes before anything the run found itself, so this also fixes a
  timepoint whose square the run picked wrongly. If you cannot find the square, press **Skip**;
- **partial** opens on the *Identity* view's Distance map, colored by status and centred on the nanowells it leaves
  out. Nothing needs fixing — those nanowells already stay out of every comparison over time — so check they are the
  ones that moved (a whole tile left out was placed a lattice step off) and press **Looks right — next**;
- **not located** opens on the montage with Set anchor off, since an anchor cannot change it: if the well holds no
  array, is empty or is out of focus, press **Exclude well** (on the card) to leave it out of this page's figures;
  otherwise press Skip;
- **anchor waiting** (clicking such a cell) shows the anchor already set: press **Re-run anchored wells…** on the
  card.

A *Queue* group in place of Well and Timepoint (they come back when the walk ends) says where you are (*3 of 17 ·
B04 at 24h*) and offers **Back** (to the previous timepoint of the class; a click there replaces its anchor),
**Skip**, **One per well** and **Stop** — or press **←** for Back, **→** for Skip and **Esc** for Stop while the
walk runs. Choosing another view while it runs stops it. When **Set anchor** cannot be turned on for a timepoint,
the figure says why; press Skip to go on. The walk holds every timepoint of the class, plate order then time order —
including any timepoint whose anchor the last run could not use; an anchor you set that no run has used yet is not
asked for again. Tick **One per well** (before pressing Resolve, or during the walk) to be shown only each well's
first such timepoint, and no well that already has an anchor waiting for a re-run: one click per well is usually
enough (see above), and any timepoint the re-run still cannot address shows up in the next walk. The choice is
remembered until you close the app. If One per well leaves nothing to walk (every well waiting already has an anchor
for a re-run), **Resolve** says so and turns One per well off, so pressing it again walks those timepoints too. When
it ends — after the last one, or when you stop it — it goes back to the QC view, says what it did (how many it
anchored and skipped, or how many it looked at) and what to do next — **Re-run anchored wells…** when anything was
anchored, otherwise the next class on the plate to resolve — rings the cells it anchored (now *anchor waiting*), and
puts your plate selection back as it was.
Then press **Re-run anchored wells…**, which opens Analyze on the dataset limited to the wells whose anchors no run
has used yet — set or moved since the well's last run, or cleared since one used it — with the
settings the dataset's run recorded (channel names in the case the files use), and run it. A second round therefore
re-runs only the wells you anchored in that round, not the earlier rounds' wells again; when every anchor has been
used the button is greyed. One click per well is enough when the rest of the plate is anchored: the well's other timepoints are
addressed from it at the end of the run, through the plate's other wells. A timepoint that still cannot be
addressed says so, and takes a click of its own. The re-run does not segment the well's cells again: a click
changes which nanowell is which, not the pixels Cellpose is shown, so each nanowell takes back the cell masks the
last run made of exactly the same pixels (the run log says how many, per well). A click that is not on a nanowell (more than a quarter of the
spacing from every one), or that is off the array (more than one and a half spacings from every nanowell
found), is not used, and the well's record says how far off it was. A run limited to a few wells — on this
computer or on a remote host — carries the click through the rest of the plate as a whole-plate run does: a
remote run is sent the other wells' grid records from your output folder before it starts, so it sees the plate
the way a run here does. You do not need Force to use an anchor, either: a plain re-run runs again every well
whose anchors changed (set, moved or cleared) since its last run, and skips the rest as usual. Subset, Merge Plates and
Concatenate carry the anchors of the wells and timepoints they keep, renamed as they rename them.

`--incremental` adds only new timepoints (onto the same set of nanowells); a changed setting or a changed tile
record recomputes the timepoint. Choosing **Fill in what's missing** (Run scope) for a nanowell run on a remote host is refused —
the remote would analyse the new timepoints without the earlier ones — and the refusal says to choose **Skip it**
instead. On a remote host **Skip it** works on whole wells: every well already completed here under the same
settings is skipped, and every other well (unfinished, or given new timepoints since) is uploaded whole and analysed
again in full. To add only the new timepoints, run **Fill in what's missing** on this computer. Resuming one is not refused: when a remote nanowell run stopped part way (or the app finds an
unfinished earlier run of the plate), pressing Run or Resume goes well by well. Every well whose results here
cover all of its timepoints under the same settings is skipped; every other well — left part way, never finished,
or given new timepoints since — is uploaded whole and analysed again in full, and its tables replace the partial
ones when it comes back. The log says so before anything is sent. Test detection is not affected: it runs on this
computer. The end-of-run re-anchoring — re-running the timepoints whose nanowells could not be numbered from
the well's own images, placed from the plate's other wells — runs once at the end of a remote nanowell run, its
wells in parallel. On a batched run, a well that needs it keeps its files on the remote after its batch (its hover
text on the plate says "held for the end-of-run re-anchoring"), and is re-run after the last batch against the
whole plate, so a well its own batch had too few anchored wells to place can still be placed. The final tables are
then brought home with the re-anchored wells. If the run is suspended before then, the held wells stay on the
remote and the resumed run re-anchors them at its own end. If it is stopped, or the resume starts over (Force, or
the earlier attempt's results are gone from the remote), the held wells keep the results their batch gave them and
say their re-anchoring did not happen. If the re-anchoring itself fails, the held wells' files stay on the remote.
While a well is being re-anchored the plate shows it processing again — its hover text names the timepoints
("re-anchoring T03, T05 from the plate's other wells") and counts their nanowells, and the Process and Download
counts leave it out. When the re-run placed at least one timepoint, the well is then blue, on the server, until
its new output has been downloaded again, and only then green. When it placed none, or failed, or the run ended
before it finished, the well goes back to green — the copy already downloaded stands — and its hover text says
which. When the second download does not all arrive, the well stays blue, its hover text says the copy here
predates the re-anchoring, and the run keeps the remote copy so it is not lost. A well that has already turned
green once can therefore go back to amber near the end of a batch; its earlier download is about to be replaced.

**Leaving out a damaged last timepoint.** When the last frame of an acquisition is corrupt or missing (in every
channel or only one), that timepoint fails in Analyze. Either way of leaving it out gives a dataset that reads as
whole: convert again with that timepoint left out of the selection and run Analyze into the same output folder with
*Fill in what's missing* — a well whose output still holds the dropped timepoint is analysed again over the ones it
has, and the log says so — or cut the analysed dataset with *Subset*, which re-runs the identity check on what it
keeps and leaves the completeness record to *Validate & Repair*.

**Datasets tools and nanowell results.** *Subset* carries the nanowell tables of the wells and timepoints it
keeps, and runs the identity check again on them; it refuses a selection of fields, because a well's nanowell
results are measured over all of its tiles together. *Merge Plates* carries both plates' tables, with dataset 2's wells renamed by the remap; it refuses two
plates analysed under different nanowell settings, and says when only one plate has nanowell results (the
other's wells then show on the Nanowells page as wells without a table). *Concatenate* supports the
successive-imaging workflow: concatenate the analysed dataset with the new timepoint's raw images, then run
Analyze with Run scope set to *Fill in what's missing* — the earlier timepoints are kept, and the new one is added onto the same nanowells.
The new images need an acquisition record of their own when the analysed dataset has one (convert them with
the CZI, ND2 or OME import); without it the merge is refused, because the merged dataset would have no record
to add the new timepoint from. *Concatenate* also joins two datasets that were each analysed in nanowell mode:
nanowells are matched by address, so dataset 2's timepoints land on dataset 1's nanowells. Where the two analyses
disagree about a well — they found different nanowells in it, a timepoint of dataset 2 may sit a lattice step off
(dataset 2's own analysis flagged it, or one side of its rim is empty as a step leaves it — a bubble or glare over
that side looks the same, and then the timepoint is simply measured again), or it was measured on dataset 2's own
fallback template — those timepoints of dataset 2 are left out, and the log
names each one and why; run Analyze with Run scope set to *Fill in what's missing* to measure them onto dataset 1's
nanowells. Each half keeps the nanowell diameter its own analysis measured. Two analyses under different nanowell
settings are refused, as is a pair where only one dataset holds nanowell results or only one has an acquisition
record. Each tool checks the tables before it writes anything,
and refuses tables it cannot carry whole (a well with a grid record and no sites table, an unreadable record, one
well under two spellings). *Validate* checks the tables against the grid record and the archives.

#### Tracking cells over time (remote runs)

Tracking runs only on a remote host, and the app bundle leaves the tracking software out on purpose (a local run's
TensorFlow cannot hold its requirements), so there is nothing to install on the computer that runs All-Well in order to
track cells or to read tracks. What a host needs is installed by **Bootstrap…** (the **Manage…** button beside **Run on**,
select the host, **Bootstrap…**), the button that installs the pipeline. After the Cellpose environment is in place, Bootstrap:

1. installs the tracking packages (`requirements-remote-tracking.txt`) into the host's `allwell-cellpose` environment, as a step
   of its own: if it fails, the log says so and names the log file on the host, the Cellpose environment stays complete and
   Cellpose runs are unaffected, and only tracking is unavailable;
2. fetches the linking model's weights into `~/.allwell-models/trackastra/` on the host (a tracked run never downloads them);
   and
3. runs a short self-test that links a small synthetic movie in each of the *Greedy* and *Optimised (ILP)* modes, and keeps its
   result for the next run to read.

A host bootstrapped without tracking picks all of this up the next time you press **Bootstrap…**. The pipeline asks the
host whether its tracking environment is ready; if it is not, the plate is still analysed and each well is marked as not
tracked. *Optimised (ILP)* uses an open-source solver, so nothing that needs a licence is installed. The size and time of the
install, and the GPU time and memory that tracking takes at your cell density, have not been measured on a real host here.

To **correct** tracks and cell outlines in All-Well's own editor you need nothing more. To correct them in Motile Tracker you also
need it on your own computer, in an environment of its own; the commands are under *Correcting tracks with Motile Tracker* in
*Cell tracking*.

### Windows (from source)

Native Windows runs CPU-only — TensorFlow dropped native Windows GPU
support after 2.10, and AllWell pins `tensorflow==2.13.0` for stack
consistency. For GPU on Windows, use WSL2 (out of scope here).

You'll need:

- **Miniforge** (gives you `mamba`). Download the Windows installer from
  <https://github.com/conda-forge/miniforge/releases/latest> and run it.
- **Git for Windows** — already required if you also want to drive a
  remote Linux host. Install
  from <https://git-scm.com/download/win> with the default options.
  All-Well runs its ssh commands with Git's `ssh.exe`. Without Git it
  takes any other `ssh.exe` on PATH ahead of Windows' built-in one
  (`C:\Windows\System32\OpenSSH\ssh.exe`), which is known to hang when
  a program runs it in the background; it uses the built-in one only
  when nothing else is there, and the run log then says so in a
  WARNING. Every remote run's log names the ssh it used
  (`[remote] ssh: …` and `[remote] ssh for transfers: …`).
- **Python 3.10 or 3.11.** TensorFlow 2.13.0 has Windows wheels for
  those two versions only; 3.12+ will fail at the pip step. The
  `mamba create` line below pins 3.10.14 so you don't have to think
  about this.

Open the **Miniforge Prompt** (start menu) and `cd` to the repo root.

If an `allwell` env already exists from a previous attempt, remove it
first — pip cannot uninstall conda-installed Qt packages to satisfy the
`PySide6==6.7.3` pin (see the shiboken6 Troubleshooting entry in
[`ARCHITECTURE.md`](ARCHITECTURE.md)):

```powershell
mamba env remove -n allwell -y
```

Create the env:

```powershell
mamba create -n allwell python=3.10.14 setuptools=69.5.1 "numpy>=1.24,<1.25" scipy scikit-image matplotlib-base pillow imageio h5py vs2015_runtime -c conda-forge -y
mamba activate allwell
```

The command is one line on purpose: PowerShell's continuation character
is `` ` ``, the Miniforge Prompt's is `^`, and bash's `\` works in
neither — keeping it single-line works in all three.

Two non-obvious package choices:

- `matplotlib-base` (not `matplotlib`). The conda-forge `matplotlib`
  meta-package pulls in `pyside6` as a transitive dep (its preferred
  Qt binding), which drags in the latest `shiboken6`. Pip then can't
  downgrade it to `shiboken6==6.7.3` because conda packages have no
  RECORD file. `matplotlib-base` is all of matplotlib without any Qt
  binding; PySide6 from pip supplies the Qt backend at runtime.
- `vs2015_runtime` brings the MSVC redistributable DLLs PySide6 needs
  without requiring admin rights to install vcredist system-wide.

Install the pip-managed packages. Use the full path to the requirements
file from repo root:

```powershell
pip install --no-build-isolation -r requirements.txt
```

Verify TensorFlow is CPU-only as expected:

```powershell
python -c "import tensorflow as tf; print(tf.config.list_physical_devices('CPU'))"
# expected: [PhysicalDevice(name='/physical_device:CPU:0', device_type='CPU')]
```

Run it:

```powershell
python allwell.py
python allwell.py --data_dir C:\path\to\results
```

#### rsync for remote runs (Windows)

Only needed to run the pipeline on a remote host. Git for Windows ships
`ssh.exe` but not `rsync.exe`, so rsync is added by hand. What matters is
that `rsync.exe` and the `ssh.exe` it launches come from the **same**
MSYS/Cygwin runtime (the same `msys-2.0.dll`). A mismatched pair fails
before ssh even starts, with `dup() in/out/err failed` / `error in IPC
code (code 14)` or exit 12 "connection unexpectedly closed". All-Well
always uses the `ssh.exe` sitting beside the `rsync.exe` it found, so
putting the two in one folder is the whole fix.

**Option A — copy rsync into Git for Windows.** From
<https://repo.msys2.org/msys/x86_64/> download the latest `.pkg.tar.zst`
of each package below, extract it (7-Zip with zstd support, or
`tar -I zstd -xf <file>` in Git Bash), and copy the listed file from its
`usr/bin/` into `C:\Program Files\Git\usr\bin\`:

| Package | File |
|---|---|
| `rsync` | `rsync.exe` |
| `libxxhash` | `msys-xxhash-0.dll` |
| `libzstd` | `msys-zstd-1.dll` |
| `liblz4` | `msys-lz4-1.dll` |
| `libopenssl` | `msys-crypto-3.dll` (only if Git lacks it) |

Skip any DLL Git already has, and never copy `msys-2.0.dll` — Git's own
copy is the runtime its `ssh.exe` uses. Then, in Git Bash, list anything
still missing (no output means done):

```bash
ldd /usr/bin/rsync.exe | grep "not found"
```

**Option B — install MSYS2** (<https://www.msys2.org/>, default
`C:\msys64`), then in an MSYS2 shell run `pacman -S rsync openssh`. Install
both: without MSYS2's `openssh`, All-Well falls back to Git's `ssh.exe`,
which is the mismatched pair above. Remove any `rsync.exe` from Git's
`usr\bin` first, because All-Well looks there before `C:\msys64`.

All-Well's search order for `rsync.exe` is Git for Windows `usr\bin`,
cwRsync, `C:\msys64`, `C:\tools\msys64`, `C:\cygwin64`, then `PATH`. To
check which pair it will use, run this from the repo root; both lines must
name the same folder:

```powershell
python -c "from services.remote_config import resolve_rsync_binary as r, resolve_ssh_for_rsync as s; print(r()); print(s())"
```

That pairing means two `ssh.exe` are in play — Git's for All-Well's own commands and the connection test, rsync's
for every transfer — and each MSYS2 / Cygwin runtime has its own home folder. All-Well tells both to use the one
host-key file in your Windows profile, `C:\Users\<you>\.ssh\known_hosts`, so a host whose key changed (it was
rebuilt or reinstalled: "REMOTE HOST IDENTIFICATION HAS CHANGED", and transfers fail with rsync's
"error in rsync protocol data stream (code 12)") is fixed in one place: remove its line from that file, or the
file, and run the remote configurator's connection test, which records the new key for both. A
`known_hosts` under the rsync runtime's own home (`C:\msys64\home\<you>\.ssh`, or cwRsync's `home` folder) is no
longer read.

To produce a distributable Windows bundle (optional — only if you want
`AllWell.exe` for users who don't have the env), run this from the same
Miniforge Prompt you have been using:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\build_executable.ps1 -Clean
```

Two things about that line, both of which bite if you shorten it. The
Miniforge Prompt is `cmd.exe`, which cannot run a `.ps1` at all, so the
build step — unlike every command above it — needs PowerShell started
explicitly. And a stock Windows install refuses to run an unsigned local
script, so without `-ExecutionPolicy Bypass` PowerShell answers *"running
scripts is disabled on this system"* and stops. The switch applies to that
one process and changes nothing machine-wide. From a PowerShell prompt
where you have already relaxed the policy yourself, `.\scripts\build_executable.ps1 -Clean`
is equivalent.

Always pass `-Clean`. PyInstaller caches `build\` and `dist\` between
runs, and a stale cache is the usual reason a rebuilt bundle still carries
the previous version's behaviour.

The output is `dist\AllWell-<version>\AllWell.exe`, where `<version>` is
the string in `version.py` (a feature-subset build built with
`$env:ALLWELL_PROFILE` appends the profile name too). The spec's macOS
`.app` `BUNDLE` step is a no-op off macOS, so no `AllWell.app` is
produced. Ship the whole `dist\AllWell-<version>\` folder, not just the
`.exe` — it is a onedir bundle and the executable does not run without the
`_internal\` tree beside it.

---

## Quick start

A common end-to-end run, from raw images to plots, takes five clicks:

1. Launch the app and switch to **Analyze** (title-bar segmented control).
2. **Open input folder** — point at a dataset folder of per-well ZIPs (if your
   images are loose TIFs, convert them first with Datasets →
   [Zip Loose Folder](#zip-loose-folder)). All-Well briefly scans the filenames and **auto-fills the
   filename schema and channel tokens** it detects (including a best-guess
   nuclear/fluorescent/phase role per channel). Because the filled-in fields
   otherwise look exactly like ones you typed, two places say what happened: the
   status line under the run controls names the channels it found and which one
   it gave the segmentation role, and a readout at the top of the Filename
   Schema section, directly under the **Detect from filenames** button, says
   what layout was detected and **how many of the sampled filenames
   actually match it**. When some do not, it names them and says why — for
   example *"1 of the 25 filenames sampled does not fit this layout:
   Exp01_GFP_ZZ9_f0_t0 — position 3 is 'ZZ9', not a well"*. A name whose **well**
   position is not a valid well is not grouped into any archive and so is not
   analysed, and the readout says so when that is the position at fault; a
   mismatch elsewhere means the token is read as-is, which is worth checking but
   does not lose the file. The count is of the sample — the scan reads a few
   hundred names, not the whole plate. Channels are listed in filename order,
   which is usually alphabetical rather than the order they were acquired in.

   **Detect from filenames**, the first row of the Filename schema section,
   re-runs that scan on demand and fills the separator, position and schema
   rows beneath it. Use it after typing
   over the guess, after fixing the separator by hand, or after pointing the
   input field at a different folder without going through the browser. If
   nothing can be detected it says so in amber and leaves the settings below
   it alone —
   it never overwrites a schema with a worse guess. The same button is on the
   Datasets pane's **Zip Loose Folder** page, which asks the same question about
   the same filenames; that page needs only the well position, so it will accept
   a layout Analyze declines (a single-channel plate, where there is no channel
   position to find).
3. Confirm the schema and channel tokens. Click **Run**.
4. When the log prints "Processing complete" the app auto-switches to
   **Review** and loads the output folder.
5. Pick wells in the plate map; the plots redraw immediately.

Reopen a previous output folder any time from the dataset control at the top of
Review's left rail — it names the folder you have loaded and drops `Open` — or
with `Ctrl+O`.

---

## Analyze mode — running the pipeline

The Analyze tab is a column on the left — the form for a **New run** — and the
**Run** card on the right. The column's title row carries **Copy from a run…**,
which fills the whole form from a previous run, and **Presets**, your own saved
settings. Under it the form is a column of cards, each asking one question, in
the order a run needs the answers: **Data**, **Filename schema**, **Channels**,
**Segmentation**, **Image correction**, **Measurements & filters**,
**Auto-threshold**, **Run scope** and **Advanced**, with **Nanowell array** after
Segmentation for a nanowell plate and **Remote options** at the foot while a
remote host is chosen. Each label sits in a column of its own beside its field;
in phone layout it sits above the field instead. A caution — a segmentation
channel that is not one of the channels you listed, say — is an amber notice
in the card it belongs to.

Data, Channels, Segmentation and Image correction are open when the form opens;
the rest are folded, and a folded section's header says what it holds —
"None · Rolling disk", "Fill in what's missing · only B02", or "2 changed" when
some of its settings differ from a new form's. Click a header to open or fold it.

The card pinned under the form holds **Run on** (where the run goes, with
**Manage…** beside it; see
[Running on a remote host](#10-running-on-a-remote-host)), then **Add to queue**
and **Run pipeline** at the right — **Suspend** and **Stop** while a run goes —
and under them **what stops the run**: every problem the form can see — no input
folder, a schema that does not parse, a method missing the channel it needs, a
correction missing its blank well, a number that is not one — the first in full
and a count of the rest, with all of them in its tooltip. While you fill the
form in the list is grey; once you press **Run** (or **Add to queue**) with problems
outstanding it turns red, the section holding the first problem opens and
scrolls into view, and clicking the line does the same. Nothing opens a dialog.
The checks that read the input folder from disk — a packed file, a blank or
control well missing from the input — are made when Run is pressed.

### 1. Data

The input folder, where the run will write (**Output to**, shown once the
input resolves), a line in red if the folder cannot be used, and
**Copy from a run…**.


When the plate's wells hold Z stacks, the same line goes on to say so once the folder has been looked at (a moment
after the rest, because opening the files takes a little time): `Z stacks: 11 planes, 0.5 µm apart`, or `Z stacks:
max projection at import (11 planes)` for a dataset whose stacks were projected when it was converted. A plate
whose wells differ in depth says so. A queued job that meets stacks when it runs measures the max projection unless
it was given another handling.

The input folder is resolved by
[`services/input_resolution_service.py`](../../services/input_resolution_service.py).
**Analyze reads one `<WELL>.zip` archive per well** (`A01.zip`, `B12.zip`, …).
**Either the dataset folder or the `in/` inside it works** — the two are read the
same way, so you never have to pick the inner one:

- A folder named `in/` → input = that folder, output = the sibling `out/`.
- A folder containing an `in/` subfolder → input = that `in/`, output =
  `<selected folder>/out`.

**Each image is one greyscale frame.** A multi-page image is read as its first
page. An image saved as RGB whose three color planes are identical — a grey
frame a program exported as color — is read as that grey frame. An image whose
color planes differ has no single intensity per pixel, so the field it belongs
to fails with `… is a color image` in the run's `errors/` folder, naming the
file: export each channel as its own greyscale image.

**Loose images and per-well folders are not analysis input.** If the selected
folder (or its `in/`) holds loose images, `A01/`-style folders of images with
no matching `A01.zip`, or any other folder with images in it (a `TimePoint_1/`
export, images a level or more down inside a well folder), the line under the
folder field says how many of each it found, in red, and Run refuses with the
same message. Convert them first with
the Datasets pane's [Zip Loose Folder](#zip-loose-folder) tool, then open the
folder it produces. A plate whose per-well zips hold a Z stack as one file per plane
(`exp_C01_F001_GFP_z00.tif` … `z10`) is refused the same way, in red under the field and at Run: the line
names the first wells (`Well C01 holds one file per Z-plane (11 files for DAPI, field F001).`; it names the first channel in sort order), and the remedy is
the same tool, which stacks the planes into one multi-page image per channel and field. The check follows the
**Filename schema** above it (a `z` position, or any position whose values are all plane numbers such as `z00`);
files that differ only in, say, a date position are not refused. The line under the field follows the schema as you edit it
(after a short pause). With *Detect schema & channels at run time* on, the line makes no such check, because the
schema that will run is not known yet; Run makes it with the schema detection found. Analyze never moves, groups or deletes anything in your
input folder. That includes adding images to a plate you have already run:
Analyze no longer folds new loose images into a plate's archives at Run. Put
the new acquisition into the plate's archives first — Datasets →
[Concatenate](#concatenate-datasets) joins two datasets of the same plate across time —
then run again with **Run scope → If a well already has output → Fill in
what's missing** to compute only the new fields.

The line under the folder field always says which of those applies, and it is
generated by the same code the Run button uses — if it shows a `✓`, Run will do
what it says. The cases without a `✓` each say why: an `in/` folder that exists
but is empty, an `in/` holding files none of which is a `<WELL>.zip`, loose
images or well folders to convert, a selected folder with nothing usable in
it, and a folder far too large to be one plate's input. That last one is what
choosing a home folder or the top of a drive by mistake looks like: Analyze
stops looking after 10,000 folders, says the folder holds more than one plate's
input could, and asks for the plate's own folder instead, rather than leaving
the window frozen while it searches the whole drive. A plate folder that
holds `in/` is never refused this way, however much else sits beside `in/`
(an `out/` folder, the original export): only `in/` is read, so only `in/` is
looked through.

A per-well folder **beside its own well's archive** never stops the run: the
archive is what gets read, and any image in the folder the archive does not
carry is reported in the log as left on disk and not analysed. Earlier versions
of All-Well left such folders behind on purpose — an OME companion XML, an
acquisition log, a stray `.DS_Store` — so a plate they produced still runs.

If your plate arrived as a **single packed OME-TIFF** (one `.ome.tif` holding
every well, channel, Z-plane and timepoint), Analyze can't process it directly —
convert it to a dataset folder first in the **Datasets tab → Convert OME-TIFF**
(see [Convert OME-TIFF](#convert-ome-tiff)), then open that folder here. A Zeiss
`.czi` and a Nikon `.nd2` are refused the same way and point at
[Convert CZI](#convert-czi) and [Convert ND2](#convert-nd2) instead — each
message names the page that converts *that* file, because the others would
refuse it. Pointing Analyze at a raw `.ome.tif` just shows a reminder to
convert it.

The output folder is always the one the input resolves to, shown as **Output to**
under the input field; the form has no separate output setting. From the
command line, `--output_dir` names any folder.

**If that output folder already holds a run, a card at the top of the form, above the Data section,
says so before you press anything.** It names when the last run against this folder
started and how it ended — completed, failed, stopped, suspended, or *never
finished*, which means All-Well was closed while it was going — followed by how
many wells it recorded as finished, failed, or produced on a remote machine and
never downloaded. A moment later a second sentence adds the real coverage: how
many wells are complete, and how many of the input's field groups the output
already accounts for, so you can see how much a re-run has left to do. If new

**Copy from a run…**, beside the form's title, does the same from a
`pipeline_info.json` you pick, and points the input at the plate
that file belongs to. It loads settings only — it does not resume the run; use
the resume card (or set **Run scope → If a well already has output** to
**Fill in what's missing** and Run) for that. A file from a
remote run is read against this computer: the input comes from where the file
is, and the scratch disk and the completeness check are left as they are,
because the recorded values describe the remote host.

**Presets**, beside it, keeps settings you use again and again under a name of
your own. **Save current settings as…** asks for a name and stores the whole
form — filename schema, channels, segmentation and its parameters, image
correction, measurements and filters, threshold controls, nanowell settings and
the compute options — so a preset saved for one kind of plate can be applied to
any other dataset. Choosing a preset's name from the menu fills the form from
it; **Delete preset** removes one. Saving under a name that already exists asks
before replacing it. A preset never changes the input folder, the scratch disk,
the *Only / Skip / Force these wells* lists, what to do when a well already has
output, the low-disk override, the nanowell registration source, or which
computer the run goes to: those belong to one run, and stay as they are when a
preset is loaded. Presets are kept on this computer, in `analyze_presets.json`
in All-Well's own folder (`%LOCALAPPDATA%\allwell` on Windows, `~/.allwell` on
macOS and Linux). If that file cannot be read, the menu says so and will not
save over it.

**Load these settings** fills the form with the settings that produced that
output — from the run's own record where there is one, otherwise from the
`pipeline_info.json` beside it, so it works on plates you ran long ago. Nothing
changes until you press it, so anything you have already typed is safe. The
reprocessing options — **force**, the per-well force list, **incremental**,
**Only these wells** and **Skip these wells** — are deliberately *not* restored: they describe what the last run was told to do,
not what you want this one to do. A plate that was forced once would otherwise
be forced again the moment you loaded its settings back. Both buttons sit on
their own row beneath the report, so the text has the full width of the sidebar.
**Dismiss** hides the card for that folder; it comes back if you point somewhere
else, or once a run has written there again.

**A compressed TIFF that cannot be decoded.** An LZW-compressed TIFF (the public Fluo-N3DH-CHO stack is one) is
decoded by the `imagecodecs` package. The app's own installs include it (it is pinned in `requirements-remote.txt`,
which `requirements.txt` includes, and the built app bundles it). If a Python without it is used, a group fails with
"*file* is stored with LZW compression, which needs the imagecodecs package, and it is not installed in this Python
(*path*). Install the version requirements-remote.txt pins." and Review logs the same sentence once per compression.
Install the pinned version into the Python named in the sentence.

### 2. Filename schema

Folded until you open it: choosing an input folder detects the schema, so most
runs never need it. Its folded header shows the schema as filenames spell it
(`experiment_channel_well_fov_timepoint`), and a schema that does not parse
unfolds the section and is listed under **Run**. The input folder is never locked
while the schema is being fixed.

A colon-separated list of field names, applied left-to-right against the
underscore-separated tokens in each filename. The `Schema string` field is
editable directly; the **Position** dropdowns above it are the same value seen
the other way round, and the two follow each other — pick a field and the
string rewrites, type a string and the dropdowns reset. When you pick an input
folder All-Well guesses this schema (and the separator) from a sample of the
filenames and fills it in — a starting point you can correct, not a lock. The
**Detect from filenames** button above the separator asks for that guess again;
the button, the separator box, the dropdowns and the schema string all start at
one left edge.

When a filename position holds Z-plane tokens (`z00`, `z01`, ... or `z1`, `z2`, ...), the guess never offers
it as the channel, labels it `z`, and the detection sentence says so: `Position 5 reads as a Z-plane
(z00 to z10), not a channel.`

The Datasets pane's [Zip Loose Folder](#zip-loose-folder) tool asks for the
schema with this same control, since the archives it builds are what Analyze
reads next.

Recognised field names: `experiment`, `channel`, `well`, `fov`, `timepoint`, `z`,
`ignore`.

- `channel` and `well` are **required** and must appear exactly once.
- `fov` is optional — single-FOV acquisitions work fine without it.
- `ignore` consumes a token without using it (e.g. an experiment-version
  prefix).
- `z` marks a position that numbers the Z-planes of one image (`z00`, `z01`, ...). It may appear at most once,
  and it is **Z plane** in the Position dropdowns. A run refuses per-plane files: stack them first with
  Datasets → Zip loose folder. The picker offers five positions; a sixth position for `z` is typed into the
  `Schema string` field. `z` never becomes a column of the results.

The well token is normalised: `A1` and `A01` mean the same well.

**Common examples:**

| Filename | Schema | Sep |
|---|---|---|
| `Exp01_NIR_B03_F001_02d04h30m.tif` | `experiment:channel:well:fov:timepoint` | `_` |
| `A1_w1_T01.tif` | `well:channel:timepoint` | `_` |
| `Scan-A01-0001-GFP.tif` | `ignore:well:fov:channel` | `-` |
| `A01_DAPI.tif` | `well:channel` | `_` |

**Timepoint formats** the pipeline parses to hours:

```
DDdHHhMMm   02d04h30m → 52.5 h
Standalone  48h, 2d, 30m, 90min
Pure number 24 or 1.5  (interpreted as hours)
Prefixed    T01, day2, tp_3  (numeric suffix → ordinal)
Any string  preserved as-is and sorted lexicographically
```

### 3. Channels

- **Plate type.** **Standard plate** or **Nanowell array**. Choosing Nanowell
  array shows the [Nanowell array](#nanowell-arrays-analyze--plate-type-or-the-command-line)
  section and sets the Segmentation section to the nanowell cell count.
- **One row per channel**, named as in the filenames, with a **Role** dropdown
  and a ✕ to remove it. **Add channel** adds a row. The roles:
  - **Quantify.** Every channel is quantified. Each token gets its own CSV column set (`<token>_mean_intensity`,
  `<token>_total_intensity`, etc.).
  - **smFISH.** Also processed for spot detection.
  Each smFISH channel appears with both a regular intensity column set and
  a `_smfish_count` column.
  - **Phase** (optional). The row holding your brightfield / DIC image. That channel skips flat-field and
  background correction entirely — those corrections have nothing to remove from
  a brightfield frame and only add artefacts. Its corrected image is therefore
  the input image unchanged, so by default the run does not save it a second
  time: Review shows the phase frame from the input archive `in/<WELL>.zip` (see
  **Reference the phase input image** under [Advanced](#9-advanced--output-performance-scratch-folder)).
  It is still quantified like any other channel. At most one channel can be
  Phase, and it cannot also be smFISH.
- **Also add channels found in the input at run time.** Tick it under the rows
  and, when the run starts, All-Well reads every filename in the input with the
  run's filename schema and adds each channel it finds that the rows do not
  list. The rows you entered are always kept — in their order, with their
  roles, even a channel the files turn out not to carry — so this only ever
  adds. An added channel is quantified only; give it an smFISH or Phase role by
  listing it in a row. The segmentation channel is not added as a fluorescent
  channel (except for Label-free, which quantifies the phase channel too), and
  a channel already listed in another letter case (`gfp` for `GFP`) is not
  added twice. With the box ticked the rows may be left blank — except that
  Label-free still needs one row marked Phase, since an added channel never
  gets that role. The Analyze log
  and the run's status line say which channels were added; a job in the Job
  Queue says "adds the input's channels when it runs" on its row. If the
  filenames cannot be read for channels — the schema has no *channel* field, or
  no filename matches it — the run fails and says why rather than running only
  the listed channels. With **Detect schema & channels at run time** also
  ticked, the detected channels are added after your rows instead of replacing
  them.

  **All-Well sets Phase itself when a channel's name reads as brightfield** — `DIC`,
  `BF`, `Phase`, `Brightfield`, `Trans` and the usual spellings around them,
  including prefixed and numbered forms like `w1BF`, `BF2` and `DIC1`. A short
  hint has to stand on its own between the letters around it, so a fluorescence
  channel that merely contains those letters — `Ca-Indicator`, `Transferrin647`,
  `BFP` — is left as an ordinary channel. The guess is only a
  starting point: check the role before you run, because a fluorescence channel
  marked Phase is quantified from uncorrected images and nothing downstream says
  so.

  **The Phase channel cannot also be the segmentation channel**, except under the
  `cellpose_labelfree` method, which exists to segment it. Because Phase skips
  correction, segmenting it with a fluorescence routine means running that
  routine over an uncorrected brightfield image; the run would finish and write a
  complete-looking set of CSVs measured on the wrong picture. Setting both to the
  same channel is refused before the run starts, with a message naming the
  channel.

### 3a. Z stack — how a stack is measured

**What a stack is.** A Z stack is the set of planes the microscope took at successive focus depths of one field, channel
and timepoint. All-Well holds it as one multi-page image per channel and field, or, for a source that wrote one file per
plane, as per-plane files that [Zip Loose Folder](#zip-loose-folder) joins into one multi-page image per channel and field.
Segmenting and quantifying work on one flat image, so a run first turns each stack into one: that choice is **Measure on**
below, and it decides the numbers, because the same cell reads differently on a maximum, a mean, one plane or the sharpest plane.
The converters ([Convert OME-TIFF](#convert-ome-tiff), [CZI](#convert-czi), [ND2](#convert-nd2)) either keep every plane
(the default) or project the stack when they write it, and a projection made there cannot be undone; the keep-or-project
choice is described under each converter.

**Choosing between max, mean, best focus and one plane.** Take a plate where the cells of some fields sit at plane 3 of 11
and the cells of others at plane 8, and where some fields hold cells at both depths:

| Measure on (card) | `--z_handling` | Image the field is measured on | On that plate |
|---|---|---|---|
| **Max projection** (default) | `max` | each pixel is its brightest value through the planes considered | Every cell is in the image whatever its depth, each near its in-focus brightness. Out-of-focus light from the planes above and below is in it too, so outlines are blurrier and a dim cell next to a bright one reads brighter than it is on any one plane. The choice when you want every cell counted and depth does not matter. |
| **Mean projection** | `mean` | each pixel is its average through the planes considered | Every cell is in the image, but a cell lit in a few planes is averaged with the many planes where it is dark, so it reads dimmer and deeper stacks read dimmer still. Keep the planes the same in the runs you set side by side. |
| **Best-focus plane** | `best_focus` | for each field and timepoint, the one plane the segmentation (nuclear) channel is sharpest on | Each field is measured on its own sharpest plane, so a field at plane 3 and a field at plane 8 are each in focus. A field holding cells at both depths is measured on one of them: the cells at the other depth are out of focus or missed. The choice when depth differs between fields and each field holds one layer. |
| **One plane** | `plane` with `--z_plane_index` (counted from 0) | the same plane in every field and timepoint | Fields whose cells sit at another depth are measured out of focus. The choice only when you know the cells all sit at that plane, or want a plane compared on purpose. |

The sharpest plane is scored on the nuclear (segmentation) channel alone, once for the field and timepoint, and every other
channel is measured on that same plane, so the mask and the readout are never on different planes of the same cell. The score
is the variance of the image's Laplacian of Gaussian (sigma 3 pixels) divided by the plane's variance
(`pipeline/zstack.py` `best_focus_index`), which does not reward a dim plane for its noise; it assumes nuclei at least about 10
pixels across, which a 10x objective on a 6.25 micrometre camera pixel gives for any nucleus of 10 micrometres or more. A phase
or label-free channel is scored the same way, but that has not been tested on real phase-contrast images (no public
phase-contrast Z stack with a known focus plane was found), so check the plane it chose on your own data. A phase channel is the exception (see the card's phase note below). **Planes** and
**Use every nth plane** (both hidden for **One plane**) limit which planes the other three choices consider, including the
search for the sharpest one.
A field whose sharpest plane is the first or last plane considered is flagged in QC Triage, because focus may lie outside
the planes considered.

**The card.** The **Z stack** card sits between Channels and Segmentation and appears only when the input scan (the line under the
input folder says `Z stacks: 11 planes`) found that the wells hold Z stacks. A plate of single images never shows it, and
its runs are exactly what they were. Each row is one decision about turning a stack into the one image a field is measured
on:

- **Measure on.** **Max projection** (the default: each pixel is its brightest value through the stack), **Mean
  projection**, **Best-focus plane** (for each field and timepoint, the sharpest plane of the segmentation channel, so
  fields and frames may sit at different depths) or **One plane**. How the sharpest plane is scored is described once, under the table above.
- **Plane.** Only for **One plane**: the plane to measure on, counted from 1 as the acquisition counted (the box says `1 to 11`, or `3 to 9 of 11` on a dataset that kept only those planes). A plane outside the
  stack is refused before the run starts.
- **Planes.** The first and last plane to consider, counted from 1, and by default the whole stack. Hidden for **One
  plane**.
- **Use every nth plane.** Blank means every plane; `2` takes every second plane of **Planes**, starting at its first.
  Hidden for **One plane**. When **Planes** or this box narrows the set, a line under the rows lists the planes that
  result (`6 of 11 planes: 1, 3, 5, 7, 9, 11`).

A **Phase** channel measured on a projection or on the best-focus plane uses its own best-focus plane whatever
**Measure on** says, and the card says so (`The phase channel uses its own best-focus plane.`), because a projection of phase
contrast is not an image anyone reads. Whole volume (`--z_handling volume`) and each plane separately (`--z_handling planes`)
are not offered: the card has no row for them and the command line refuses them (`Whole volume is not available yet.`, `Each
plane separately is not available yet.`).

When the card is folded its title carries what it holds (`Max projection · 11 planes`, `One plane · 6 of 11`,
`Best-focus plane · planes 3 to 9`). **Copy from a run**, a preset and a queued job's **Edit** restore the card from what
they recorded: a plane beyond the stack is put on its last plane and the card says so (`Plane 14 is not in this stack
(11 planes). Using 11.`; a range beyond the stack, a recorded value that cannot be read and a handling the card does not offer yet are said the same way). A dataset a converter or Subset cut to only some of the acquired planes numbers them as the acquisition did: one keeping planes 3 to 9 of 11 offers 3 to 9 (the *Plane* box reads `3 to 9 of 11`), refuses a plane it does not hold with the reason (`Plane 2 was not kept in this dataset. It holds planes 3 to 9 of 11.`), and says under the card which planes it kept. When its timepoints keep different planes no plane number means one plane, so choosing a plane, narrowing the range or setting a stride is refused and a projection over every plane still runs. If the input holds no stacks, or was projected when it was converted, a restored setting is shown
with every row greyed and the reason (`This input has no Z stacks.` / `This dataset was projected when it was converted.`),
and the run does not carry it. In a nanowell run **Measure on** applies to the cells and the fluorescence; the wells themselves are always located on each tile's sharpest phase plane (see *Nanowell arrays*). Home's *Run parameters* card has a **Measured on** row with what the run used.

**Running again on another Z setting.** Maximum, mean and a single plane give different intensities for the same
cell, so a number set on the output of one is on another scale after a re-run on another. The same is true of a different
plane under **One plane**, a different range of planes, or a different stride. When the output folder holds stacks
measured on one setting and the card now says another, the strip above the form (the one that says what the folder
already holds) adds, naming what was measured before (`Max projection`, `plane 2`, `Max projection of planes 3 to 9`,
`Mean projection, every 2nd plane`): `This output was measured on Max projection. Thresholds you set and gates were set on
those intensities; check them after this run. Automatic thresholds are estimated again and the focus cut is reset.` A
clause that does not apply is left out: the automatic thresholds clause when **Auto-threshold** is off, the focus cut
clause when no focus cut is set. The sentence follows the card. A folder written before the Z setting was recorded is taken
to have been measured on plane 1 when the input holds stacks. What happens to each setting:

- **Automatic thresholds** (the ON cut-offs the run wrote itself) are estimated again on the new intensities, and each
  records which setting it was estimated on. One you have typed or edited in Cell Gating is yours and is never changed;
  under the same setting an automatic value is kept, so it does not drift from run to run.
- **Thresholds you set and drawn gates** are kept. Home's notice (`Z setting changed.`, button **Check them**, which
  opens Cell Gating) says they were set when the output was measured on the earlier setting, until you save them again.
- **The focus cut** you set in the QC view is dropped when Review next opens the dataset (including a cut saved by an earlier version), so
  the default applies, and Home's notice says so for that session, with a button to the QC controls on Cell Gating. Review opens the dataset again when you open it or press Reload; a run that fails or is suspended
  does not reload a dataset Review already has open.
- **An edit made after a run rewrote the thresholds under an open Review** is refused. When a run that was not handed to
  Review (it failed, was suspended, or the dataset was not reloaded) has changed the saved cell gating, the next Cell
  Gating edit is not saved: Review shows the saved values instead and the status line says "This dataset's cell gating
  changed on disk after it was opened here", so make the edit again if you still want it (or press Reload).
- **Colour ranges** saved with heat-map layouts are display settings, and nothing is said about them.

**A folder that mixes wells measured by an earlier version with wells you have run again.** An earlier version of All-Well
measured a stack on its first plane only. When you run again without *Redo it*, those wells are kept as they were, so one
dataset can hold wells measured two ways. Home's notice then reads, for example, `12 of 96 wells were measured on plane 1 by an
earlier version; the rest on max projection. To re-measure them, run again with Redo it.` **Show wells** selects exactly those
wells on the plate. An image from one of them is labelled `Plane 1 of 11 · measured by an earlier version`. To measure them on the
same setting as the rest, run again with *If a well already has output* set to *Redo it*.
Pipeline info's *Measured on* row, the Plotting band's *Measured on* line, the note saved with a plot and the `#` header of a per-cell
CSV export then add the count, for example `Measured on: max projection (11 planes); 12 wells on plane 1 (earlier version)`. Pipeline
info counts the whole dataset; the other three count only the wells that plot draws, so a plot of re-run wells says nothing about it
(Heat Map and Nanowells count the whole dataset).

**Where a plot says what it was measured on.** For a dataset measured from Z-stacks, the Plotting band shows one line under its
controls on every plot page, for example `Measured on: max projection (11 planes)`, `Measured on: best-focus plane of each field (11
planes)` or `Measured on: plane 6 of 11`, the same handling Home's Pipeline info lists under *Measured on* (the plot's line counts the planes itself, so it does not repeat the range Pipeline info's row names). The note saved with a plot
(Saved Plots, and Batch Export's records) carries the same line, so a plot you restore later still says what it was measured on when you
saved it, and so does the `#` header of an exported per-cell CSV (`# Measured on: …`). A run over part of the stack names its planes, for example
`planes 3 to 5 of 11` (consecutive planes read as a run, gaps as commas: `planes 3 to 5, 7, 9`, and a list of more than six runs and planes ends `… (11 planes)`). Nothing is written on the figure itself, so an exported image is unchanged. A dataset without stacks shows no line.

These rules hold for a run on a remote computer too: when its results are fetched, your thresholds, drawn gates and the
earlier setting are kept, and only automatic values measured on another setting are replaced by the host's estimates.

**What a run records.** `pipeline_info.json` carries a `z` block with every one of these keys: `handling` (`max`, `mean`,
`best_focus`, `plane`, or empty for a run given no Z setting, which measured plane 1 of each stack), `planes_total` (the
stack's depth in pages), `plane_indices` (the planes the handling considered), `plane_index` (the one plane of **One plane**),
`range_index` and `step_every` (**Planes** and **Use every nth plane**), `z_step_um` (the spacing the acquisition stated, or
empty), `volume_method`, `smfish_filter_z` (both empty, because no whole-volume run exists), `fallbacks` (always an empty list:
nothing writes it yet) and `page0_wells` (the wells kept from a run that measured plane 1). Index values in the file count planes from 0 and are the acquisition's own
numbers, never renumbered after a range, a stride or a Subset cut; the app shows them from 1. Each field's own record, its entry in the
`field_quality` block of `pipeline_info.json` (which also carries its `z_planes`), adds
`best_focus_plane_index` for a **Best-focus plane** run and `phase_plane_index` for the plane a phase channel took. The
well CSVs carry no plane column, because every cell of a run is measured on its field's one image; every column (intensities,
area, shape, smFISH counts) is measured on that image and so depends on the handling, and `qc_edge_focus` is singled out only
because its scale shifts even for the same cell's sharpness (see *Per-cell focus*).

**Looking through a stack in Review.** A Z bar (a **Show** choice, ‹ › buttons and a slider) lets you look at other planes
without changing any measurement. It is on Image Browser's Segmentation page, the Playground, the smFISH page and the
Nanowells page (with **Full resolution**), and the Image Table has the equivalent **Plane** pin; Segmentation, the
Playground and smFISH share one choice, so stepping one moves the other two; the Nanowells bar and the Image Table's **Plane**
are each their own page's. The chip over the image says what you are looking at, such as `As measured · max of 11 planes` or
`Plane 3 of 5 · measured on max projection`, and a plane the run did not measure reads `not measured`. Tracking, the Cell Browser
and the plots show the image the run measured and have no Z control. A dataset of 2-D images shows no bar and no chip, and neither does an older plate a converter projected: it shows no Z card and reads as 2-D.

**A TIFF this installation cannot decode.** A stack stored with a compression whose decoder is missing is named as an install
problem, not as a bad file: `C03_GFP.tif is stored with LZW compression, which needs the imagecodecs package, and it is not
installed in this Python (/usr/bin/python3). Install the version requirements-remote.txt pins.` (The file, the codec and the
Python are named as they are on your computer.) Install `imagecodecs` into the Python
that runs the pipeline (on a remote host, run **Bootstrap…** again); a CZI whose tiles are compressed names the same `imagecodecs` package (`pip install imagecodecs`) and also offers
re-exporting the file from ZEN uncompressed.

### 4. Segmentation

The **Method**, with a one-line note under it saying when to use it (it turns
red, and says what is missing, while the method cannot run); the
**Segmentation channel** — the channel name the method segments, also
quantified like any other. It is a dropdown of the channels listed under Channels above that can also be typed in: pick a listed channel, or type one the list does not hold (usually a nuclear stain) — what you type is kept exactly, even when it is the start of a listed name, so `DAPI` stays `DAPI` beside a listed `DAPI_405` — and a line under the field says which of the two it is. The **Cytoplasm channel** of StarDist + watershed works the same way. The field is hidden for **Label-free**, since that
segments the channel marked Phase; then only the chosen method's own settings.

Scrolling the mouse wheel over a dropdown or number box scrolls the page, not the value (a dropdown never takes the wheel while closed; a number box takes it once you have clicked into it) — so a long form such as this one can be scrolled with the pointer anywhere on it.

- **Segmentation** — five methods (the pipeline's name in brackets):
  **StarDist — nuclei** (`stardist_nuclei`, the default), **StarDist +
  watershed** (`stardist_seeded_watershed_cell`, nuclei plus a cytoplasm
  mask), **Cellpose** (`cellpose`), **Label-free** (`cellpose_labelfree`,
  Cellpose-SAM on the Phase channel) and **Classical threshold**
  (`classical_threshold`, Otsu plus watershed, no model).
- **Cytoplasm channel** (StarDist + watershed only).
- **Min nucleus area** in pixels (StarDist + watershed only; rejects garbage
  detections).
- **Model** (Cellpose only). Each entry says which Cellpose it needs:
  `cpsam` (Cellpose-SAM) runs on the Cellpose 4 the app installs; `cyto3`,
  `cyto2`, `cyto` and `nuclei` need Cellpose 3, and a run on Cellpose 4 refuses
  them by name. **Nucleus channel (optional)** is the second channel the cyto
  models can read.
- The background radii are set under
  [Image correction](#5-image-correction--field-flatness--background).
- **Label-free** segments the channel marked **Phase**, so the *Segmentation
  channel* field is hidden while it is chosen. The channel that field named is
  not dropped: it is added to the channel rows under **Channels** (as Quantify),
  so it is still measured, and it moves back if you switch to another method.
- **Cell diameter** (px; `0` = 30) — shown for both Cellpose methods, general
  and label-free. Cellpose's models were trained on cells about 30 px across, and
  Cellpose resizes each image so that cells of the diameter you enter become
  30 px before segmenting. That makes the time per field scale with
  (30 ÷ diameter)²: **15 px is about 4× slower**, 20 px about 2.25×, 60 px about
  4× faster. At `0` nothing is resized and Cellpose segments as if your cells
  were 30 px; it does not estimate the size. Enter a measured value when your
  cells are far from 30 px and check the masks: segmentation is most reliable
  when the diameter matches the cells, so a smaller value can be worth its time.
  A value that is not a number stops the run before it starts.
- **Flow threshold** and **Cell-prob threshold** — Cellpose's two detection
  thresholds, shown for both Cellpose methods, general and label-free. In
  nanowell mode these rows give way to the cell count's own **Flow threshold**
  and **Cell-prob threshold**, which mean the same and are set the same way (see
  *Nanowell arrays* above).
  - **Cell-prob threshold** (default `0`) is how confident Cellpose must be
    that a pixel belongs to a cell. **Turn it down** (`-1`, then `-2`) when the
    run misses real cells outright — faint or low-contrast ones, such as large
    dendritic cells in brightfield beside well-detected T cells. Too low and
    background starts to come back as objects, so compare counts on one well.
  - **Flow threshold** (default `0.4`) is how far a cell's outline may disagree
    with the flows Cellpose predicted before it is thrown away. **Turn it up**
    (`0.8`–`1.0`) to keep irregular cells that are found and then rejected.
  A value that is not a number stops the run before it starts.
- **Nucleus probability** and **Overlap (NMS)** — the two StarDist detection
  thresholds, shown for both StarDist methods. A field left **blank** means the
  run uses the threshold built into the pretrained model.
  - **Nucleus probability** (0–1) is how confident StarDist must be that
    something is a nucleus. **Turn it down** when the run is missing real cells —
    dim, out-of-focus or faint nuclei come back. **Turn it up** when debris is
    being counted as cells.
    The field **starts at 0.2**, which is more sensitive than the pretrained
    model's own ~0.479 — so a run you start without touching it finds more
    nuclei, faint ones included, than the model's default would. Clear the field
    to go back to the model's own value. The Playground's matching control still
    starts blank, so an untouched preview there is *not* what an untouched run
    here would produce.
  - **Overlap (NMS)** (0–1) is how much two detected nuclei may overlap before
    they are merged into one. **Turn it up** on confluent, touching cells so
    neighbours stay separate; **turn it down** if one nucleus is being counted
    twice.
  - Both take a value between 0 and 1; anything else is ignored and the model's
    own default is used. Rather than guessing, tune them against a real image in
    **Review → Image Browser → [Playground](#playground)**, which segments with
    these same two values and can open any image straight from disk — then type
    what worked into the two fields here.
  - The Playground's **Threshold curve…** button answers the question this field
    otherwise leaves you guessing at. It segments the frame on screen at nineteen
    probability thresholds and plots how many nuclei each one finds, with a
    dashed line where your current value sits. A value on a long flat stretch
    means the detection is not sensitive to the exact number, so moving it a
    little changes nothing; a value on the steep part means small changes move
    the count a great deal, and is worth looking at the picture for. **It does
    not suggest a threshold**, deliberately: every rule for picking one off this
    curve that was tried either recommended detecting nothing or recommended the
    number the field already starts at, for reasons to do with the shape of the
    curve rather than with your plate. A flat stretch also means only that the
    *count* is insensitive to the cut — not that the outlines are right, which
    is still worth checking in the picture; the plot says so under its axis.
    The sweep takes longer than a single Segment, and **Stop** ends it early —
    whatever was measured up to that point is still plotted, on the full
    horizontal range you asked for rather than rescaled to the part it reached,
    with a hollow marker where it stopped and a sentence saying how many of the
    nineteen thresholds it got through. Both the plot's title and the read-out
    under the image name the frame the curve was measured on — the one it was
    measured on, not whatever is selected when it finishes — and if you move
    to another frame, or change the correction, the background well or the
    Overlap threshold, the read-out says the curve no longer describes what is
    on screen rather than leaving the old counts sitting under a new picture.
    Changing the Probability value does **not** stale it: that is the number
    the curve exists to help you choose.
  - **Click a point on the curve to see what that threshold finds.** The count
    alone cannot tell you whether the nuclei are the right ones, so clicking a
    point puts its threshold into the Playground's **Probability** box and
    segments the frame on screen at it, exactly as if you had typed the value
    and pressed **Segment**. The outlines on the image are then that
    threshold's, the read-out under the image says `prob=` with the value
    shown, and the point you picked is ringed on the curve. A click snaps to
    the nearest of the nineteen measured points; a click away from the line,
    or with the plot toolbar's zoom or pan switched on, does nothing. If the
    curve no longer describes the frame on screen — you moved to another frame
    or changed the correction or the Overlap threshold — the click is refused
    and the read-out says to sweep again, rather than showing one frame at a
    threshold read off another frame's curve. Clicks are also ignored while a
    segmentation or a sweep is still running.
  - **Segment** and **Threshold curve…** cannot run at the same time — they
    share one loaded detector — so each greys the other out while it works.
  - A frame with no contrast at all is not swept, and says so in those words
    rather than reporting that no nuclei were found: nothing was measured, and
    that is a different statement from measuring zero.

### 5. Image correction — field flatness & background

**Hidden for a nanowell plate.** With **Plate type: Nanowell array** the
section disappears and the run is sent no correction: a nanowell run applies
neither (its fluorescence background is the Nanowell section's own
**Fluorescence background**), and a correction set to need a blank well no
longer blocks Run. Switching back to Standard plate shows it again with the
choices as left.

Two independent corrections that run **per channel at quantification time**,
so they change the pixel values that get measured and can only be changed by
re-running the pipeline. **They start at the command line's own defaults** — no
flat-field, and a **Rolling disk** background — so a run from this form and one
from `process_microscopy.py` with no flags correct the same way, and neither
needs a blank well. Folded, the section's header names both choices. The dropdowns show a plain name for each mode; the pipeline's own name
is in the first column of the tables below, and it is what `pipeline_info.json`
records:

1. **Flat-field (illumination) correction** — *multiplicative*. Models the slow
   illumination profile (vignetting / uneven excitation) as a smooth field `F`,
   normalizes it to **mean 1.0**, and computes `corrected = image / F`. Because
   the field is mean-1, overall intensity magnitudes stay comparable to the raw
   image (so gating thresholds still make sense). The mean-1 field is **floored
   at 0.1**, which caps the amplification of any dim region at 10× — this stops a
   near-black patch from exploding to out-of-distribution values that would crash
   segmentation. Real vignetting is < ~3× so legitimate correction is untouched.

2. **Background subtraction** — *additive*. Removes a baseline offset, then clips
   the result at 0 so downstream intensity sums stay non-negative.

The normal order is **flat-field (divide) → background (subtract)**, with one
special combined case described below.

#### Flat-field correction modes

| Mode (shown as) | What it does |
|------|--------------|
| **`none`** (None) | No illumination correction. The default (the command line's too). |
| **`gaussian`** (Self (Gaussian blur)) | Self-referential, per-image: heavily Gaussian-blurs each image (σ ≈ 50 px) to estimate its own illumination field, then divides. No reference well needed; flattens slow gradients while preserving cell-scale structure. |
| **`basic`** (Whole plate (BaSiC)) | Pure-numpy BaSiC-style. Samples up to ~30 images **per channel across the whole plate**, takes the **per-pixel median** (robust to cells/debris that move between fields), Gaussian-smooths it, normalizes to mean 1, and divides. One field per channel. Approximates BaSiC without its L1/low-rank optimisation (no `jax`/`basicpy`). |
| **`empty_well`** (From blank well(s)) | Same median-based estimator, but sampled **only from a designated empty/background well** (the *Background well* field) — that well's measured intensity *is* the illumination profile. Requires a Background well. |

#### Background-subtraction methods

| Method (shown as) | Operation | Notes |
|--------|-----------|-------|
| **`none`** (None) | Image unchanged. | — |
| **`robust_mesh`** (Robust local mesh) | `img − B`, `B` a sigma-clipped background on a coarse grid of tiles, each level placed at its tile's centre and joined by a smooth (cubic) surface that is carried on at its own slope to the frame's edges, so an illumination gradient is followed right to the border. | **Recommended when background needs removing.** SExtractor/Background2D style: each tile's background is estimated with bright object pixels clipped away, so it is robust to bright or confluent objects on an uneven background, where the morphological methods struggle. The radius sets the scale; **Mesh tile ratio** (tile = radius ÷ ratio) and **Mesh sigma-clip** tune it. |
| **`top_hat`** (Top-hat) | `img − grey_opening(img, square)`, square footprint of side `2·radius+1`. | Fast (separable 1-D passes) but the square footprint leaves anisotropic, *terraced* residuals — square halos/hotspots next to bright objects. Legacy method. |
| **`sliding_disk`** (Rolling disk) | Isotropic-disk white top-hat at full resolution: `img − opening(img, disk)`. | **The default** (the command line's too). A disk of the given radius flattens regions wider than ~2·radius (treated as background) and preserves narrower ones (kept as signal), isotropically — no square terracing. Built from a decomposed disk so it stays fast (~2 s on a 1024² frame). |
| **`fov_median`** (Field median) | `img − median(img)`. | Subtracts a **single scalar**, the median intensity of the whole field of view. Most pixels in a field are background, so the median is a robust flat-background estimate (insensitive to bright cells/debris). Removes a **uniform offset only** — it does *not* flatten spatial gradients (use a morphological method or `empty_well` for that). No radius and no reference well needed; the cheapest correction. |
| **`empty_well`** (From blank well(s)) | `img − B`. | Subtracts a *measured* per-channel additive background `B` — the **per-pixel median** of the empty/background well's images, Gaussian-smoothed and kept at its measured level (not normalized). Before it is subtracted, `B` is fitted to each frame's own background (a scale and an offset), which absorbs an exposure difference or a pedestal between the blank and the plate; the fit is made on the frame's background pixels only, so it needs at least a fifth of the field to be free of cells. No-op if no field is available for the channel. Requires a Background well. |
| **`fft_bandpass`** (FFT band-pass) | 2-D FFT Butterworth high-pass. | Removes low-frequency background (illumination, gradients, large blobs) whatever the object size. The radius is the large-structure cutoff; **Segmentation small px** / **Other small px** are an optional high-frequency cutoff for a true band-pass (`0` = high-pass only). The filtered frame is re-referenced to its background level before it is floored at zero — the level of its dimmest fifth, widened to every pixel within the background's own noise — so the background sits at zero as long as at least a fifth of the field is background (up to about 80% cover); use a radius several times the cell size, because structure wider than the radius is removed from the cells too. |

The **Segmentation-channel radius** / **Other channels' radius** entries set the
background length scale (in px) for the methods that take one (`robust_mesh`,
`sliding_disk`, `top_hat`, `fft_bandpass`); these controls are hidden for `none` /
`fov_median` / `empty_well`, which take no radius.
Each channel has a **Disable** checkbox to skip background subtraction for that
channel.

#### Combined empty-well correction (the special case)

When **both** flat-field and background are set to `empty_well`, the pipeline does
**not** run them separately. Doing so would mix scales — the additive background
`B` is at raw scale but a separate flat-field would already have rescaled the
image. Instead a single physically-correct pass is applied:

```
corrected = (raw − B) / (B / mean(B))
```

i.e. subtract the measured additive background `B` first, then divide by the
mean-1 illumination field (which is just `B / mean(B)`). This assumes the additive
background **tracks the illumination** — true for media autofluorescence under
uneven excitation — and then recovers the underlying signal while mapping the
empty well itself to ~0.

#### Background well

Any `empty_well` choice (flat-field and/or background) reads its reference images
from the well(s) named here. The field, and **Pair blanks…** under it, are shown
only while one of the two corrections is **From blank well(s)**; while one is and
the field is empty, a red line under it says it is required. Enter **one** well (e.g. `H12`), **several
comma-separated** (e.g. `H12, G12`), or a **rectangular block** written with a
colon — `H01:H12` is the whole of row H, `A01:D12` the top half of the plate,
`A01:H01` the first column. Blocks and single wells mix freely (`H01:H12, A01`),
either corner may come first (`D12:A01` is the same block as `A01:D12`), and case
and zero-padding do not matter (`h1:h12` is row H). It is the same `:` the
pairing map uses, so a rectangle means one thing wherever you write a set of
wells.

Multiple blank wells are **pooled** (their frames combined before the per-pixel
median) for a cleaner, less noisy estimate. Each blank is read from its own
`<WELL>.zip`. The run
is blocked if an `empty_well` mode is selected but the Background well field is
blank or none of the named wells are present in the input folder; a block whose
corners cannot be read is left as you typed it and refused by name, rather than
quietly dropping the wells you meant.

**Blank wells that hold Z stacks.** A blank's stack is reduced the way the plate's wells are (the same planes, the same
maximum, mean or single plane), so the correction is made on the same kind of image as the wells it corrects. Under
**Best-focus plane** a blank, which has no nuclei to be sharp on, is read at the middle of the planes considered; a plane
you chose that a blank does not hold stops the run and names the blank.

**Pairing a blank with the wells it corrects.** Pooling is right when the blanks
differ only by noise, and wrong when they differ because of the *treatment*. A
compound that fluoresces, or a different medium in one block of the plate, puts
real signal into that block's own blank — and pooling then spreads it over every
well on the plate. Nothing about the result looks wrong: the numbers come out
looking exactly like corrected ones.

When that is your situation, pair each blank with the block it belongs to
instead.

**Name your blank wells before you draw the pairing** — which wells are blanks
is one record, and it decides the pairing and the run alike. You can set it
either way round. Type the wells into the **Background well** field, or open
**Pair blanks…** beside it and switch the plate to **Choose blank wells**, where
clicking a well makes it a blank and clicking it again stops it being one. The
field and the plate are the same record: whichever you use, the other follows,
and clicking rewrites the field as an explicit list of well names — so a block
typed as `H01:H12` becomes its twelve wells the moment you click one of them.
With the editor open, editing the field adds and removes blanks from the list as
you type.

The editor's other mode, **Assign wells to a blank**, is where the pairing
itself is drawn: the wells you named appear in a list, you pick one, and you
drag across the wells it corrects. Each blank's block takes its own color, and
the blank is drawn in that color but darker, and marked, so you can tell the
reference from the wells it is correcting.

A line under the plate says how many wells no blank has claimed yet: those are
the wells that would stop the run, and it says so before you start one. Below it
a second line reports what your last action did. **Undo** (or Ctrl+Z) steps back
through drags, splits and clears, which matters because dragging over a well
another blank owns takes it — that is what keeps one well to one blank, and the
status line names what moved.

**Split plate…** does the common layouts for you. Each entry says how many
blocks it makes and how many blanks you have, because a split with fewer blanks
than blocks leaves the rest of the plate unclaimed: with two blanks, "one blank
per row" makes eight blocks and covers a quarter of the plate, while **even
split** makes exactly one block per blank and covers all of it. A blank that
sits inside one of the blocks gets that block, so a blank in row H corrects row
H. Splits assign only the blanks you have named, and will not turn a sample well
into a reference.

The map is stored as text, and you can read or write it directly. It is one
entry per blank, entries separated by `;` or a newline:

```
H12=A01:D12; G12=E01:H12
```

`A01:D12` is the rectangle from A01 to D12 — rows A–D, columns 1–12. A blank's
wells can also be listed individually (`H12=A01,A02,B05`), or mixed. Case and
zero-padding do not matter: `h01`, `H1` and `H01` are the same well.

With a map in force **every well the run processes must be named by exactly one
blank**, or the run refuses to start and lists the wells nobody claimed. That is
deliberate. The alternatives are to pool the leftovers — correcting them with
other treatments' autofluorescence — or to leave them uncorrected, which puts two
differently processed populations of wells in one results file. Both produce
output that cannot be told from the correct thing, so neither is offered.

A block holds the run's own blank wells out of itself, which is what makes the
example above work: the bottom-half rectangle `E01:H12` contains both G12 and
H12, and between the two entries every one of the 96 wells is accounted for
exactly once. Naming a blank *individually* (`H12=A01,H12`) is still refused —
that is a statement about one well rather than a region, and it is almost always
a typo.

A map is also refused if it could be read two ways: a well claimed by two blanks,
a well name it cannot parse, or a blank with no wells. Each refusal names the
text it choked on.

Leave the map empty and nothing changes — the blanks pool exactly as they always
have. Changing the pairing and re-running reprocesses the plate rather than
handing back the numbers built against the previous blanks, so you can change
your mind without having to force a full re-run. The pairing is part of the
settings every well's output is recorded against, and that record is plate-wide:
editing one blank's block re-runs every well, not only the wells that moved.

The blanks themselves are processed like any other well — segmented, quantified
and written to their own results file — and each is corrected by the reference
built from itself, which is what pooling did to them.

**Per-timepoint correction.** Background drifts over the course of a timecourse,
so the field is built **separately for each timepoint**: the empty-well frames at
a given timepoint correct the sample frames at that same timepoint. Timepoint
identity is normalized the same way everywhere — `T01`, `1`, `1.0`, and `1h` all
collapse to one key — so empty-well and sample frames match regardless of label
style. If the blank wells have **no frame at some timepoint**, that timepoint
falls back to the **global pooled median** (the field built from all of the blank
wells' frames across every timepoint), which is the historical whole-timecourse
behavior. Single-well, single-timepoint datasets therefore behave exactly as
before.

### 6. Measurements & filters

Folded by default; folded, its header says how many settings differ from a new
form's. What is measured beyond intensity, and what is filtered out.

#### Shape metrics

Per-cell morphology, measured from each nucleus mask at
quantification time and written as `shape_…` columns in the measurements CSV.
One dropdown; tick the features you want.

- **Selectable features** — Area, Perimeter, Eccentricity, Solidity, Extent,
  Major Axis Length, Minor Axis Length, Orientation. **Area, Eccentricity,
  Solidity and Perimeter** are ticked when the form opens.
- **Always measured, whatever the dropdown says** — the two centroid columns
  (`shape_centroid_row` / `shape_centroid_col`), `shape_circularity`, and
  `shape_solidity`. Features elsewhere in the app depend on them, so they are
  not left to a per-run choice: centroids are what cross-timepoint cell tracking
  links on and what the [Cell Browser](#cell-browser)'s region delete and the
  crop rectangle test cells against on frames whose masks are not loaded, and
  the debris gate filters on size, **solidity** and
  **circularity** — a gate you can edit after the run precisely because those
  columns are always there. Solidity appears in the dropdown as well (it is
  ticked by default); unticking it slims nothing, since the run adds it back.
- **Choosing** — these are measured once, at run time, and cannot be added to a
  dataset afterwards without re-running the pipeline, so tick anything you might
  plot. The cost is a few extra CSV columns, not extra segmentation work. What
  you tick here is what the Review pane's [Multivariate](#multivariate-analysis)
  and [Spatial](#spatial-analysis) tabs can offer as an axis.

#### Debris removal

The **Remove debris** toggle drops segmented regions whose size / shape fall
outside the bounds below — **min / max area** (px) and **min solidity** (0–1).
Unlike the pixel corrections above, this gate is *non-destructive and editable
after the run*: cells are flagged rather than deleted, and the Segmentation tab
recomputes the verdict live as you tune the thresholds, with no re-segmentation
(the debris gate is edited from the [Cell Gating](#cell-gating) tab in Review).
A cell counts only when it is manually kept **and** it passes QC.

#### Per-cell focus

**Measure per-cell focus** is on by default and adds one column to every well's
CSV: how sharp each nucleus's own boundary is. It costs a few percent of the
run, and it is the only evidence a later reader has that part of a field was
soft — a dataset without it cannot be asked the question afterwards without
being re-run over the images. **Out of focus below** beside it is the cut for
that number, and it is **recorded with the dataset rather than applied by the
run**: nothing is dropped here, and Review's Cell Gating tab is where the
exclusion actually happens, so a threshold chosen wrongly costs a tick rather
than a re-run. Leave the box blank unless you have measured a value; see
[Cell Gating](#cell-gating) for where that number comes from.

The column is written under every **Measure on** setting, and it is measured on the frame the run segmented. When
the dataset has Z stacks, Review's Cell Gating sentence, the Track inspector's **Edge focus** line and the focus
distribution say what that frame was: `Focus (on the max projection)`, `(on the mean projection)`, `(on plane 3)`,
`(on the best-focus plane)`. **Do not compare the column between a projection run and a plane run, because they are not
on one scale**: a projection still orders cells from sharp to soft, but on another scale (an in-focus nucleus reads
roughly half to four fifths of its single-plane value under Max, and a third to three quarters under Mean, depending on
the stack), so a cut chosen on a plane run would misjudge a projection run, and the reverse. Choose the cut on a run
measured the way you will measure.

A cut belongs to the Z setting it was set on. Analyze remembers the last cut you typed together with that setting and
fills it in only while the Z stack card reads the same; under another setting the box stays empty and says `The cut you
used before was set on Max projection, so it is not filled in.` (naming the setting it was set on) The run records the setting its cut was typed for. In Review,
when the dataset is re-run on another setting the cut you set is dropped and the run's own recorded one applies (the
Home page says so). A folder with no stacks, or one measured before Z handling was recorded, is not labelled.

Both apply to the standard per-cell pipeline only. A nanowell run reads
neither: it always measures each nanowell's **rim** sharpness, and Review's
**Exclude out-of-focus nanowells** (Cell Gating, mirrored as **Rim focus** on
the Nanowells page) decides from that which nanowells were out of focus.

### 7. Auto-threshold — picking each channel's "on" cut

Collapsed by default, with its on/off switch in the section header so it can be
read and changed folded; the folded header also names the method. When a run finishes, All-Well can choose a default **on**
threshold for each channel and store it with the dataset, so the Cell Gating tab
opens with sensible values instead of a flat 50 everywhere.

- **Calculate cell-gating thresholds when the run finishes** — on by default.
  Turn it off and no thresholds are written; the Cell Gating tab starts from its
  own defaults and you set them by hand.
- **Method** — how each threshold is chosen:
  - **Otsu (whole dataset)** — the default. Splits each channel's per-cell
    signal from image background, pooled across the whole plate. Needs no
    controls, but it cannot tell which cells are *biologically* positive, so it
    works when a channel's cells are cleanly brighter than background and not
    otherwise.
  - **Positive / negative controls** — the cut that best separates a well you
    know is ON from one you know is OFF. Usually the better answer, because it
    is anchored to biology rather than to pixel statistics.
- **Positive control well** / **Negative control well** — shown for the control
  method, which needs both. Switching back to Otsu hides them but keeps what you
  typed, so you can flip between the two methods without re-entering wells.

Under the control method the run is blocked if only one well is filled in, if
either is not a valid 96-well position, if the two are the same well, or if
either is missing from the input folder. Under Otsu the fields are dormant and
never checked.

**The segmentation channel is always set to 0.** That channel exists to find
cell boundaries, not to be gated on, so a threshold for it is meaningless. Zero
means every cell counts as "on" for that channel, which is how it is
neutralised — it is not the same as leaving it unset. Like every other value
here it is only a default: a threshold you have already set on the Cell Gating
tab is never overwritten by a later run.

**The order of the two wells matters, and getting it wrong is caught.** The cut
being looked for is the one that turns the most of the positive control on while
turning the least of the negative control on, which is not a symmetric question.
A pair entered the wrong way round does not separate in the direction being
asked about, so that channel is skipped with a line saying so, rather than
thresholded backwards.

**Read the control method's log line as counts, not percentages.** It reports
the cut it chose, then each well as a count over that well's total — `B02
3,084/5,000 ON (61.7%)` — and then the separation it is confident of:
`separation ≥ 0.537 at 95% confidence`. The counts are there because the whole
point of the method is that a cut is only worth what the cells behind it are
worth, and `61.7%` does not tell you whether that is 3,084 cells or three.

A second line follows whenever several candidate cuts scored identically: how
many, and across how wide a range of intensities. That is common and not a
fault — fraction-on changes in steps, and a clean assay has a genuinely empty
valley between the two populations where every cut classifies the same cells.
The stored value is the middle of that run, not its edge. A run spanning a large
part of the channel's intensities is still worth a look before you trust the
default.

**A channel can be skipped because the two wells do not differ**, which is a
result and not an error: `no threshold separates these two populations at the
95% level`. Two wells drawn from the same population have no cut between them,
and the line names what the best cut achieved against what that many cells would
produce by chance. Check the wells are the ones you meant, in the right order,
and that the assay worked.

**If the Cell Gating tab opens with no thresholds, read the end of the run log.**
Under the control method the reason is per channel and is on the line for that
channel — most often `no threshold separates these two populations at the 95%
level`, or a `no usable values in` line naming the control well when that well's
CSV is missing the channel. Under the Otsu fallback the reasons are per well,
and the table below is that fallback's.

The Otsu pass takes its samples from the per-well output archives, pairing each
channel's corrected image with the segmentation mask of the same field and
timepoint — which means reading those coordinates out of the filenames using the
filename schema you set. It does not require the schema to name every slot: a
layout with no field token, or no timepoint token, works exactly as well. What it
cannot do is work with a schema that does not describe the filenames at all, and
in that case it says so, naming the schema and an example filename. The lines to
look for, in order of what they mean:

| line | meaning |
|---|---|
| `Auto-threshold defaults written for N channel(s): …` | worked; those values are now the Cell Gating defaults |
| `no threshold could be estimated for any of …` | nothing was computed — the lines above it say why, and the sentence after it says which of the two methods was running |
| `no threshold separates these two populations at the 95% level …` | *(control method)* that channel's two wells do not differ — check the order, and the assay |
| `none of its N image member(s) could be placed by the run's filename schema …` | the schema does not match the filenames |
| `… holds N member(s) but no '_labels' segmentation image` | that well's archive carries no segmentation mask, so no cell could be sampled from it |
| `produced no new defaults (every channel already has a stored value)` | nothing to do; the dataset already had thresholds |
| `estimated … but saved nothing — there is no pipeline_info.json in … to save them into` | the values were computed and could not be kept: the output folder has no run record. The values are in the line, to type into Cell Gating by hand |
| `[remote] WARN cell-gating thresholds not computed: this run's pipeline_info.json is not here …` | *(batched remote run)* the run's record could not be brought from the server before the pass, so there was nowhere to save thresholds; the rest of the run is unaffected |
| *(no `Auto-threshold` line at all)* | the run ended before the pass — check for an earlier failure |

The last routine case is worth knowing: thresholds already stored for a channel
are never overwritten, so re-running a plate into an output folder that already
has them changes nothing. Clear the values on the Cell Gating tab first if you
want a re-run to recompute them.

### 8. Run scope

Folded by default; folded, its header names anything that is not "every well,
skip what is done".

- **If a well already has output.** One choice of three:
  - **Skip it** (default). A well whose `<WELL>_out.zip` and CSV both exist is
    left as it is.
  - **Fill in what's missing.** Finishes a partial or crashed run instead of
      skipping past it (`--incremental`). Normally a well whose `<WELL>_out.zip` and
    CSV both exist is skipped whole, however few of its `(FOV, timepoint)` pairs
    actually made it in — so pressing Run again after a crash does nothing for
    the wells that need it. With this chosen, each well's already-recorded pairs
    are read from the output folder and only the missing ones are processed,
    then merged into the existing CSV and archive. Wells with no output at all
    process in full; complete wells are left untouched. A well measured with
    other settings than this run's is refused, never added to: the run stops before
    it writes anything, says what differs when the folder records it, and points at **Force these wells**
    (to measure that well again in full) or **Redo it**. The same holds on a remote
    host, including a run the app made incremental itself by downloading wells an
    earlier attempt finished there. Datasets → *Validate &
    Repair* → **Complete this run in Analyze** chooses this for you.
    A field that was analysed and held no cells counts as recorded — it is not
    processed again, and it does not make its well incomplete — while a field
    that failed part way is processed again even though some of its images
    were already saved. Each well keeps a small record of which fields it
    finished for this (`.aw_done/` in the output folder). A well analysed
    before that record existed is read as it always was, from its CSV and its
    saved images; choose **Redo it**, or name the well under **Force these
    wells**, to bring such a well up to date.
  - **Redo it.** Re-processes wells whose output ZIPs already exist (`--force`). It also
    discards the per-FOV checkpoints a stopped run left behind, so forcing really
    does recompute: it used to re-run the well and then resume those checkpoints,
    which meant changing a threshold and choosing Redo it gave you back numbers
    identical to the ones you were trying to replace. On a remote run it carries
    all the way to the end: the run will not decide the remote's existing outputs
    make the work unnecessary, the fetch will not skip a well because its local
    copy looks complete, and — if a well's output file comes back with the same
    size and timestamp it had before the run — the run says so by name and fails
    rather than reporting success over an artefact it never replaced.

    **You usually will not need it for a settings change.** A well records which
    configuration produced it, and a re-run whose segmentation method, thresholds,
    channel set, corrections or filename schema differ recomputes that well on its
    own rather than reporting it up to date. Wells written by a version of All-Well
    that predates that record carry no such marker and are still treated as up to
    date, so for those — a plate you last analysed some time ago — **Redo it** is still
    how you make a settings change take effect.

    **Z stacks on the command line.** `--z_handling {max,mean,best_focus,plane}` says what each
    multi-page image is measured on (its maximum or mean projection, its sharpest plane, or one plane
    named by `--z_plane_index`); `--z_range_index A:B` (first to last, inclusive) and `--z_step_every N`
    narrow which planes are considered. The flags count planes from 0; the app shows plane numbers, which
    start at 1. Each of them is part of the settings a well records, so changing one recomputes the
    wells. A well measured before these flags existed was measured on the first plane of each stack:
    it keeps its numbers until you choose **Redo it** (or name it under **Force these wells**), and
    `pipeline_info.json` lists it under `z.page0_wells`. **Fill in what's missing** refuses to add to
    such a well when the input holds stacks, and says so before anything is written; on an input with no
    stacks every handling reads the same pixels, so it goes ahead. A remote run answers the same way:
    the app checks the earlier output on this computer before anything is uploaded. `--z_handling volume` and `planes`
    are refused until they are built. A tracked run with a Z stack follows the cells in the image *Measure on* produced: the maximum or mean projection, the plane under *One plane*, or the plane *Best-focus plane* chose (a phase channel under *Label-free* takes its own best plane under a projection). Wells tracked before this was built are linked again once on the next tracked run.
- **Only these wells.** Comma-separated wells to process — and no others. Every
  other well's output, and its records in `pipeline_info.json`, are left
  exactly as they are, so you can re-run part of a plate without touching the
  rest. Empty means the whole plate. The run refuses to start if you name a
  well the input does not hold, and when it starts it says on the run panel
  which wells it is limited to. Combine it with **Fill in what's missing** to finish
  partial wells and with **Force these wells** to regenerate named ones. It
  also works for remote runs: only the named wells are prepared and uploaded
  (plus an empty-well blank the correction needs), including runs the remote splits
  into batches, where each batch runs the named wells it was sent. It is never filled in from a previous
  run's settings — a subset is a decision for one run. The pipeline flag is
  `--only_wells`. When an earlier run of the plate did not finish, a run limited
  to named wells picks up only what that run left half-done in *those* wells
  (output written but never marked complete); wells it never reached, or
  finished, are run as asked, and the log says so. A remote nanowell run that
  would have to pick up a named well is refused, naming the well; choose **Redo it**
  to redo just the named wells in full, or run on this computer.
- **Skip these wells.** Comma-separated wells to leave out of this run — a well
  with a bad acquisition, say, or one you are not ready to analyse. A skipped
  well is not processed, and its output and its records in `pipeline_info.json`
  are left exactly as they are; every other well runs. With **Only these wells**
  filled in as well, the run processes the wells named there that are not
  skipped. A well named in both **Skip these wells** and **Force these wells** is
  skipped, and the log says so. A well the input does not hold (or a typo) is
  noted in the log and otherwise ignored; skipping every well refuses the run.
  When the run starts it says which wells it skips, and the log lists the wells
  that run. It works the same way for remote runs, including batched ones. Like
  **Only these wells**, it is never filled in from a previous run's settings,
  but a queued job keeps it.
- **Force these wells.** Comma-separated wells to reprocess in full, whatever
  else the run decides. This is the only thing that recovers a well whose
  `<WELL>_out.zip` exists but whose measurements CSV is missing: its record of
  finished fields (or, for a well analysed before that record existed, its own
  processed images) counts as already-done work, so an incremental run reports
  that well "up to date" and skips it forever. Forcing it re-segments the well
  and overwrites its outputs; every other well is unaffected. Validate &
  Repair's completion handoff fills this in for you with exactly those wells.

All three fields take a **rectangle of wells** written as two corners joined by
a colon: `A01:C06` is rows A to C, columns 1 to 6 (18 wells), `H01:H12` is row
H, and `A05:H05` is column 5. Either corner can come first, and rectangles mix
with single wells (`A01:B12, H12`). An entry that is not a well or a rectangle
(a typo such as `A1:Z9`) stops the run with a message under **Run** naming the
field and the entry.

### 9. Advanced — output, performance, scratch folder

Folded by default; folded, its header says how many settings differ from a new
form's.

#### Output

- **CSV prefix.** The stem of the per-well measurements files the run writes;
  `measurements` by default, giving `measurements_<WELL>.csv`. Change it to keep
  two differently-configured runs distinguishable inside one output folder.
  A finished well's CSV is stored gzipped (`measurements_<WELL>.csv.gz`) to keep
  large plates small; for a remote run the CSV is compressed on the remote before
  it is downloaded, including for a run that was already under way.

- **Check completeness when the run finishes.** On by default. After the last
  well, the run compares what each well's input archive held against what its
  measurements CSV and output archive actually cover, and records the answer in
  `pipeline_info.json`. It costs seconds — the files were written moments
  earlier and are still in the operating system's cache — and it is what lets
  Review tell you afterwards whether the plate is whole. This matters because a
  well that lost some of its fields still writes a CSV and an archive that look
  exactly like a complete well's on disk; without the record there is nothing to
  compare them against. Turning it off leaves the dataset with no completeness
  record, and Review then says the check was turned off rather than guessing.

- **Reference the phase input image instead of resaving it.** On by default.
  The Phase channel is never background-corrected, so its "corrected" image is
  the input image itself. With this ticked the run does not copy it into
  `<WELL>_out.zip`; Review, the Cell Gating auto-threshold and the end-of-run
  threshold estimate all read the phase frame from `in/<WELL>.zip` instead. That
  removes one full-size image per field from every output archive. **Keep the
  `in/` folder with the dataset**: opened without it, Review's Image Table marks
  each phase cell `(phase input not found — needs in/)` rather than showing it.
  Untick it to resave the phase image into the output archive, as earlier
  versions did — for instance before handing someone only the `out/` folder;
  wells that are already finished keep their archive unless you also tick
  **Redo it** (Run scope). Measurements are identical either way.

- **Store corrected images at the input's bit depth.** On by default. The
  background-corrected images (`_tophat`) are computed as 32-bit decimals; with
  this ticked each is saved back in the bit depth its input was recorded at
  (8- or 16-bit), rounded to the nearest count. That halves each file before
  compression. How much it saves inside the zip depends on the correction:
  a flat-field correction leaves fractional values on nearly every pixel, which
  compress badly, so the saving is large (around 60% on a synthetic test
  plate); background subtraction alone often leaves whole numbers already,
  and the saving is smaller (around 18%). A frame whose corrected values do not fit —
  a flat-field correction can lift a pixel above the camera's maximum — or whose
  input was already floating point is kept 32-bit, and the run log says which.
  smFISH and cytoplasm intermediates always stay 32-bit. **Measurements do not
  change**: every number in the CSV is computed before the images are saved.
  What changes is what you see in Review's corrected views and what the Cell
  Gating auto-threshold samples, by at most half a count per pixel — so the
  suggested gating threshold written at the end of a run can differ from a
  32-bit run's by a fraction of a count. Untick it to keep the 32-bit decimals.

  Both choices are recorded in `pipeline_info.json` (`phase_output`,
  `tophat_dtype`) and restored when you load a dataset's settings. Neither marks
  an existing well out of date, and an incremental run keeps the images earlier
  runs archived, so a plate's existing wells shrink only when you re-run them
  with **Redo it** (Run scope). From the command line they are
  `--phase_output reference|copy` and `--tophat_dtype source|float32`.

Packaging is not configurable: inputs are always read from per-well `.zip`
archives and outputs are always written as per-well `.zip` archives. See
[What the pipeline writes](#what-the-pipeline-writes) for the full layout.

#### Performance

- **Threads per worker** (`0` = auto). TensorFlow intra-op parallelism (CPU
  only; ignored on Metal). Auto is 4 (2 on Apple Silicon), never more than the
  cores available.
- **Wells in parallel** (`0` = auto). The number of worker processes, each
  processing one well.
  - On Apple Silicon Metal the default is 2 — Metal serialises GPU calls
    across processes, so more workers don't help GPU throughput.
  - CPU-only: defaults to `floor((cpu_count − 1) / tf_threads)`.
  - **Cellpose on a GPU node:** at most 2 workers per GPU, so they do not all
    load a copy of the model onto one card; the cores this frees go to each
    worker's thread count. A value you type here still wins. Leave it at `0`
    for a nanowell run unless you are measuring: each worker sizes how many
    network tiles it runs at once to its share of the GPU's memory, so more
    workers on one GPU each run smaller batches rather than running out of
    memory. The share counts only the memory that is actually free on that GPU
    when the worker starts, so a GPU partly held by something else — another
    run, a process left behind by an earlier one, another user's job — gives
    smaller batches instead of an out-of-memory error. Whether a third worker is faster than two has not been
    measured. Compare the count's `s each` in the log with each setting on one
    well before changing it for a plate. Each worker's log says the batch it
    chose and how much of the GPU was free (`Cellpose cpsam network batch: 32
    tiles a pass (… 3 worker(s) share cuda:0's 22.0 GB, 21.1 GB of it free …)`);
    a free figure well below the total means something else holds that GPU's
    memory, which `nvidia-smi` names. If a pass still
    runs out of GPU memory, the worker halves its batch, says so in the log,
    and carries on.
    If a worker cannot even load its model because the other workers have
    filled the GPU, it waits and tries again — 10 s, then twice as long each
    time up to 5 minutes — until there is room, and never moves to the CPU.
    The other workers carry on with the rest of the plate meanwhile, and each
    gives back its spare GPU memory when it finishes a well. The log says so
    on every try (`Cellpose cpsam ran out of GPU memory loading on GPU
    cuda:0 …`); fewer workers is the fix for the next run. If after two
    hours of waiting there is still no room — one worker on a GPU another
    program holds, or a GPU too small for the model — the worker gives up
    and the well fails, with the reason in the run's `errors/` folder.
  - The remote options' **Batch size** is a different thing: how many wells
    go to the remote at a time, which bounds its disk. It has no effect on
    the GPU.
- **CPU-only.** Forces TensorFlow (StarDist) to ignore the GPU. It does not
  affect Cellpose. A Cellpose run's `Worker N ready (…)` lines therefore name no
  device: each worker's Cellpose says where it runs when its model loads
  (`Cellpose cpsam on GPU cuda:0 (…)`).
- **Cellpose and the GPU.** Cellpose runs on a GPU whenever the machine it
  runs on has one that its Torch install can use — on a cluster, the compute
  node your launcher's `--gres=gpu…` granted. The run log says so twice: a
  `Cellpose :` line near the top with what the run found (`GPU — 1 visible…` or
  `CPU — no GPU visible on this node…`), and one line per worker naming the
  device its model actually loaded on, such as
  `Cellpose cpsam on GPU cuda:0 (NVIDIA A100…)`. If that line says
  `CPU — Torch … sees no CUDA device` on a node that has a GPU, the Torch
  installed in the remote environment cannot use it (a CPU-only build, or a
  driver older than its CUDA); the line names both. On a Mac, Cellpose stays on
  the CPU.
- **Start even if the disk looks too small.** Overrides the space check that
  refuses a run it estimates will not fit. Leave it off by default. Tick it when
  a refusal looks wrong — that estimate sizes from the largest image in the
  plate and gives no credit for compression, and the free-space figure it is
  compared against is what the filesystem reports as claimable *right now*,
  which on macOS reads lower than Finder's (Finder counts purgeable caches and
  snapshots that are not claimable until something asks for the space). So the
  two numbers can meet and refuse a run that would have finished. When the
  volume really is tight, pointing **Scratch folder** at a roomier one or lowering
  **Wells in parallel** is the better fix: workers multiply the staging need directly.
  This box is the one performance setting that is *not* restored by **Open
  pipeline_info…** — it disarms a check that exists because a volume filling
  part-way costs hours of work, so it is a decision you make per run rather than
  one a folder you happened to open makes for you.
#### Scratch folder

One field plus **Browse…**.

A run does most of its file churn somewhere other than your input and output
folders: intermediate images are written and
per-FOV checkpoints are kept so a crashed run can be completed later. All of
that lands on the scratch disk. A well's input images are read straight out of
its archive, one field at a time, and are not copied to scratch first.

- **Leave it blank** and the run uses the `scratch` folder inside the app's own
  folder — `~/.allwell/scratch` on macOS and Linux,
  `%LOCALAPPDATA%\allwell\scratch` on Windows (the field's placeholder shows
  which). That is the right answer on a machine with room on its system volume.
- **Keep it on fast local storage.** Pointing it at a network drive (NAS, SMB
  share) puts the run's GB-scale temporary I/O on a volume whose dropped
  sessions invalidate every open file handle — the configuration behind wells
  failing with *Bad file descriptor*. The field deliberately does **not** follow
  the input folder for this reason.
- **It is also the fix for a run that will not start on space.** When the
  pre-run space check refuses a run, moving scratch to a roomier volume (or
  lowering **Wells in parallel**, which multiply the staging need directly) is the real
  fix; *Start even if the disk looks too small* under
  [Advanced ▸ Performance](#performance) only disarms the check.
- **It fills up.** A run that dies mid-way with a disk-full message, or that
  finishes with wells reported incomplete, usually ran out of room here rather
  than on the output volume — scratch defaults to your home drive, so a dataset
  on a roomy external disk can still exhaust a full internal one. The per-FOV
  tracebacks in `<output folder>/errors/` say so. Free space or move scratch,
  then re-run with **Fill in what's missing** (Run scope).

### 10. Running on a remote host

**Run on** is the dropdown in the footer pinned under the form, beside the run
buttons, so where the run will go is in sight when you press Run.
It lists `Local` plus every SSH host configured in `remotes.toml`, in the
app's own folder (`~/.allwell/remotes.toml` on macOS and Linux,
`%LOCALAPPDATA%\allwell\remotes.toml` on Windows; the `ALLWELL_REMOTES`
environment variable overrides it). A `remotes.toml` an earlier version kept in
`~/.config/allwell` or `%APPDATA%\allwell` is moved there the first time the
app starts, so your hosts carry over. It defaults to the first configured remote when there is one.
Picking a remote changes nothing
about the form above it — the same schema, channels, folders and options are
sent — only where the segmentation runs. Results come back into the same output
folder, so Review cannot tell the difference afterwards.

**A small server icon in the run panel's status line, at its right end, shows the run's Slurm job** on a host that
runs through a scheduler. It is green while the job is open — granted a node
and holding it — and grey while the job is still queued for a node; once the
job closes, or on a host with no scheduler, there is no icon. The job is
called closed only once the host confirms the scheduler no longer lists it.
When the run has ended and that cannot be confirmed — the host did not answer,
or the scheduler still lists the job — the icon stays, in amber, the log says
*job state unknown* and why, and the job may still be running: check `squeue`
on the host. Hover over it
for the job number and what the node is: its name and partition, the CPUs the
job was given out of the node's total, the CPU model, the memory given and the
node's total, its GPUs, and the job's time limit. A detail the node could not
report is left out.

**Whatever you pick stays picked.** Adding, editing or deleting a host — or
running a bootstrap, successful or not — rebuilds the dropdown from the file,
and the rebuild keeps the target that is on screen. A remote you have selected
that still exists stays selected; one you have just deleted drops back to
`Local`. The "first configured remote" default above decides the *opening*
state only, when the pane is built. It is never re-applied afterwards, so
opening **Manage…** to set a cluster up for later cannot move today's run onto
it.

**Manage…** opens the remote-host dialog: add, edit, delete, test, or bootstrap
a host (bootstrap installs the pipeline and its Python environment on a machine
that has never run All-Well). Running bootstrap again on a host that is already
set up checks for every package a run needs — TensorFlow, StarDist, Torch,
Cellpose and the rest — and installs whatever is missing, so a host set up
before Cellpose was part of the install picks it up on the next bootstrap. The
log names the packages it found missing. Bootstrap also installs a second
environment, `allwell-cellpose`, with a newer Torch: Cellpose and nanowell runs use
it, because only there can Cellpose-SAM run in the faster bfloat16 precision on a
GPU that supports it (an A10G or L4, not a T4). A host bootstrapped before this
keeps working — its Cellpose runs use the first environment, in full precision,
and the run log says so — until you press Bootstrap again. If the bootstrap warns
that the new environment's Torch cannot see the GPU, the host's NVIDIA driver is
too old for it (525 or later is needed). A package that is installed but no
longer imports counts as missing, and a bootstrap whose last install failed
runs it again rather than reporting the host ready.

Bootstrap removes only what it installed. A `~/miniforge3` on the host that All-Well
did not install — your own conda, with your own environments — is never removed:
if the bootstrap would need to replace it, it stops and says so, and you remove or
rename it yourself if that is what you meant. `--force` removes the `allwell` and
`allwell-cellpose` environments and All-Well's code folder (`~/allwell/code`), not
the rest of `~/allwell` and not a miniforge it did not install.

Before a remote run starts the pipeline it checks the environment can run it:
not only that it exists, but that the last Bootstrap's install into it did not
fail and is not still running, and that its Python can import what the pipeline
needs. If not, the run stops at once with `[remote] ERROR: … is not ready to run
the pipeline:` and the reason — for a module that will not import, the module
and its error. Press Bootstrap; if it then says everything is installed and the
same error comes back, remove the environment on the host (`conda env remove -n
allwell`) and Bootstrap again, since the installer leaves a package that is at
the right version alone even when it is broken. A malformed `remotes.toml` never blocks the app —
the run log carries a warning and the dropdown stays on `Local`. Inside the
dialog, a file that cannot be read or parsed is reported in a message naming the
error rather than leaving Edit…, Test and the list silently doing nothing.

**Test** in that dialog, and **Test SSH** in the add/edit form, both run in the
background: an unreachable host takes up to fifteen seconds to time out and the
rest of the app — including a running plate's log — keeps working meanwhile.
The same is true of **Verify** in the SSH-key wizard.

The SSH-key wizard's **Step 2** command is the one line you paste into your own
terminal to install the key on the remote, typing the remote password once. When
`ssh-copy-id` is installed it is a plain `ssh-copy-id` call. When it is not — the
usual case on Windows — the command is a single `ssh` call with the public key
written into it, inside double quotes, so the same line works in Command Prompt,
PowerShell, Git Bash and a macOS or Linux terminal. Running it twice does not add
the key twice.

**On a node it schedules** requires a scheduler command. Saving that choice with
the command box empty would mean *run on the SSH host itself*, which on an HPC
login node is the one thing the setting exists to avoid, so the form refuses it
and says so. Switch **Run compute** back to *On the remote machine itself* if
that is what you meant.

**Test** next to *Scheduler command* checks the command before you spend a
run on it. It sends a short job the way a run is sent — through the scheduler
command as it stands in the form, saved or not, into the host's conda
environment — and reports what the job found on its node: which node and Slurm
job, how many of the node's CPUs it was given, the GPUs it can see, whether
Torch can use them, and the Cellpose version. A job given one core of a bigger
node, a GPU node whose Torch is a CPU-only build, or a missing Torch is called
out with what to change. The test opens in the host form itself, in place of
the form's fields, and **Close** brings the form back; so does the SSH key
setup. A node that has to start can take several minutes; **Cancel** cancels
the job.

**Reserve the whole node (--exclusive)**, under the scheduler command, is
unticked by default, including for remotes you set up before. Ticked, it asks
Slurm for the node to yourself, so no other job lands on the same machine.
Without it two runs, for example from two All-Well windows at once, can be
placed on one node and compete for its memory, because many clusters only count
CPUs when packing jobs together. The cost of ticking it: a run can then never
share a node that is already up, so on a cluster that powers idle nodes down
every run boots a node of its own, and when that kind of node cannot start (a
cloud cluster out of capacity for its instance type, say) no run starts at all —
the log shows the node failing to boot on every retry until the host's Max queue
wait runs out, or for ever with it set to 0. When ticked, the app adds
`--exclusive` to the `srun` command when a run is sent, and the run log's
hand-off line shows the command as sent. The scheduler command you typed is not
changed, and one that already says `--exclusive` or `--oversubscribe` is used as
written. Whether ticked or not, it is the scheduler command's `--cpus-per-task`
that decides how many of the node's CPUs the run uses; the run log warns when
Slurm gave it only one or two of a bigger node's.

**A run is always one task on one node.** (While you keep a node granted — *Keeping a
node between runs*, below — the run is one task of that node.) The app adds `--nodes=1 --ntasks=1`
to the `srun` command it sends, because Slurm runs the whole job once per task
and the run is a single process that spreads its own workers over the CPUs it is
given. A task count can come from the cluster's environment as well as from the
command, so this is added whatever the command says. A `-n` / `--ntasks` you
wrote is read as a request for cores and becomes `--cpus-per-task` (`-n 4 -c 2`
gives the run 8 CPUs), a `--gpus-per-task` beside it is multiplied the same way
(`-n 4 --gpus-per-task=1` gives the run 4 GPUs), and `-N` / `--nodes` is dropped. If a scheduler still
starts more than one copy, the run log says how many, and only the first runs.

**Max queue wait** is how long a run waits for the scheduler to give it a node
— queued, or granted a node that is still starting up — before it gives up. The
time counts from the moment the run asks for the node, which on a scheduled host
is before the plate is even planned, so the queue wait, the preparation and the
upload run side by side, and the setting bounds all of it: on a cluster that
queues the run for longer than the setting, the run fails. If the wait runs out
while the plate is still being prepared on this computer, the log says so at
once, the status line stops counting, and the run stops as soon as preparation
is done, before anything is uploaded — it does not ask for another node and
start the wait over. If it runs out during the upload, a batched run stops its
upload and a single run finishes sending first; what reached the cluster is kept
for the next attempt. When it runs out the job is cancelled and the run stops with
`no node was granted within 30 min, this host's Max queue wait — cancelled job
…`. If the host is not answering at that moment, the cancel cannot reach it either,
and the message says so instead — `could not cancel job 4123 (the host did not
answer); it may still be queued — cancel it with `scancel 4123` on the host` —
since the job may still be waiting in the queue. Raise the setting for a busy cluster, or set it to **0**
(no limit), which never gives up. A run that has started on its node is never cut
short by it, however long it runs. It applies when the scheduler command is an
`srun` command. It also bounds *Request a node* (below), and a run that is
waiting for a granted node another run is using.

### 11. Track cells

The **Track cells** section of Analyze belongs to the Tracking feature, so a build made from a profile without it shows no such
section. Tick **Track cells** to link each cell to the same cell at the next timepoint after a well is analysed. Tracking runs
on a remote host and not for nanowell arrays, so the box is greyed, with its reason, while **Run on** is Local or **Plate type**
is **Nanowell array**; once ticked, the box stays available so that it can always be unticked, and a run with it ticked on a
form that cannot track (Local, nanowell, or **Fill in what's missing**) is stopped before it starts with a message that says
so. **Linking** chooses *Greedy* (links each cell to its best match and allows divisions; the default), *Greedy, no divisions*
(never splits a track) or *Optimised (ILP)* (solves the whole well at once, which is slower); **Model** chooses *General 2D* or
*Cell Tracking Challenge*, the pretrained model that scores how likely two cells in neighbouring timepoints are the same cell;
**Correct stage drift** estimates the shift of the whole field between timepoints from the masks and removes it before linking;
**Frame interval (min)** is the minutes between timepoints, used only when neither the acquisition record's clock nor the
hours in the timepoint labels give them (blank leaves it to those, and without any the page works in frames). The four boxes under **Track cells** are greyed until it is ticked.
Wells already analysed are not tracked; to track them, choose **Redo it** for wells that already have output (the run log says
how many wells that applies to before uploading).

The host must have been bootstrapped for tracking; a host whose tracking environment is not ready leaves each well measured
and marked skipped. See *Cell tracking* under Review mode for what is written and how to read it, and *Tracking cells over
time (remote runs)* under Install for the host.

### Keeping a node between runs

The **server** icon in the title bar (to the left of the storage button, in
every mode — Review, Analyze and Datasets) shows the granted node at a glance,
and clicking it opens *Manage Remotes*:

- **green** — a node is granted (idle, or in use by a run);
- **yellow** — a node has been requested and is not ready yet (queued or
  starting, or the scheduler did not answer);
- **grey** — no node.

Hover it to see which host each node is on. It shows what this window has heard:
a node granted from another window appears once you select its host in
*Manage Remotes*, and a node the cluster released on its own turns grey within
about half a minute.

On a cluster where the node you need is slow to get — a GPU node that has to
boot, say — a run that fails after its node was granted used to give the node
back, and running it again queued for a new one. **Request a node** in
*Manage…* keeps one for you instead.

Select a host in *Manage…* whose *Run compute* is *On a node it schedules* with
an `srun` scheduler command, and press **Request a node** in the *Granted node*
box under the list. The app asks the scheduler for a node with that host's
scheduler command (partition, GPUs, CPUs, memory, and `--exclusive` if ticked),
waits for it like any job (*Queued…*, *Node starting…*) — finding Slurm's own
commands (`sbatch`, `scontrol`, `scancel`) beside the `srun` your scheduler
command names when that is a full path, and otherwise from the `PATH` your login
shell sets, so a cluster that only adds Slurm to the path in its login profile
works too — and shows the node, its
GPUs, how long it has been granted and has left, and what will release it. From
then on **every remote run on that host goes to the node** — runs from the Analyze
form, Resume, and every job in the Datasets job queue — and none of them
queues. A run that fails or is stopped ends only itself; run it again and it lands
on the same node.

A granted node runs **one run at a time**. A second run on the same host waits
for it (bounded by *Max queue wait*) rather than asking for a node of its own,
because two runs on one GPU is how a model fails to load for want of memory.

A run started while the requested node is **still queued** does not wait for it
to start: it takes the node at once, prepares and uploads the plate while the
node queues, and waits for it only when it is ready to launch (single-shot, once
the plate is uploaded; batched, once the first batch is). The log reads *this run
has claimed it, and prepares and uploads the plate while it waits*, then *waiting
for the granted node … to be granted* if the upload finishes first. The node
counts as in use from the moment it starts, so its idle limit cannot release it
while the upload is still going. If the node's job ends before it is ever granted,
the run asks for a node of its own instead and says so; a node that fails to boot
is waited on while the request asks for another.

**A long wait in the queue is not ended by the host going quiet.** While the
node is queued, the app looks at it every 15 seconds, which on a busy cluster is
hundreds of looks. When the login node does not answer one of them (*could not
read the granted node's state … the remote did not answer within 60s*), the log
says so once and the app looks again at the next poll; the job keeps its place
in the queue, and the log says when the host answers again. Only **Release**,
*Max queue wait* or the scheduler ending the job end the request.

**You can change *Max queue wait* while a requested node is still queued.** The
limit is All-Well's own — the scheduler is never told it — and the request reads
the saved value again at every look, so raising it in the host's settings, or
setting it to 0 (no limit), lets the job keep its place in the queue instead of
being cancelled at the old limit. The log says so: *Max queue wait is now 60 min
(was 30 min); job 4001 has waited 28 min, and it keeps its place in the queue.*
The limit still counts from the moment you asked for the node, so lowering it
below the time already waited ends the request at the next look. A run that
claimed the node while it was still queued waits for the same job, and reads the
saved limit at every look as well, so raising it keeps that run waiting too
rather than failing it at the old limit. A run's own node request
(rather than a requested node) takes the limit with it to the cluster when it
starts, so an edit reaches only the next run.

A run is told which node it is on in its log (*running on the granted node … — no
queue wait*). A run that would outlast the node's time limit — its scheduler
command's `--time`, scaled by its batches — gets a fresh node, with a fresh limit,
instead of being cut off part-way; the log says so.

**Test the node** sends the scheduler Test's job to the node as a run would be
sent, to see the CPUs and GPUs a run on it gets. **Release** gives the node back
at once; if a run is using it you are asked first, because releasing stops the run.

**Show log** opens a window with the whole story of a request, which the readout
(only the latest state) cannot give. *This app's record* lists, with the time of
each, the `sbatch` that was sent, every change in the job's state and the reason
the scheduler gave (`PENDING · reason Resources`, `ReqNodeNotAvail`, a node that
failed to boot), every answer from the host that was not ok, and what ended the
node; it fills in live and starts with everything since the app began. *On the
cluster* is what the host holds about the job: the job script's own output, why it
ended, and the scheduler's full record of it (`scontrol show job`). It is read when
the window opens, on **Refresh**, and every few seconds while it is open; a host
that does not answer is said so in place of the text. **Copy all** puts both parts
on the clipboard, for a message to your cluster's administrators.

**What ends a granted node.** All of these are enforced on the node itself, so
none depends on All-Well still running:

| What happens | The node is released |
|---|---|
| You press **Release**, or quit All-Well | at once |
| All-Well is gone (crashed, asleep, offline) and no run is using the node | within 2 minutes of its last sign of life (a run whose window crashed mid-run still counts as using it for up to 10 more minutes) |
| All-Well is open and no run is using the node | after *Release when idle after* (30 minutes by default) |
| The time limit is reached (24 hours by default) | at the limit, even if a run is going |

**A run that is still running keeps the node.** Before releasing it for either
of the two middle rows, the node asks Slurm whether a run's step is still
running on it, and if one is, keeps the node until that step ends and says so
once in the node's log (*step 14428.0 is still running, so the node is kept
until it ends (at most 2 h)*). So a computer that sleeps or loses its network
for a while, or a node too busy to read All-Well's signals in time, no longer
cancels a run that is working. A batched run whose app has gone quiet suspends
itself after 10 minutes, and the node is released after that; a single-shot run
carries on to its end. Either way a step keeps the node for at most 2 hours
past the point it would otherwise have been released, so a run that has hung
cannot hold it until the time limit; the reason then names the step. If Slurm
cannot be asked, the node goes by All-Well's signals alone, as the table says.
Slurm is only asked at those moments, never while the node is in plain use.

A run on the node still ends with it at the time limit. When the node does
release itself, its log and the run's headline say what it measured, not only
what it concluded — *All-Well stopped answering (2 min without a heartbeat:
last touched 731 s ago by the file server's clock) and the run using it had not
been heard from for 10 min either (its claim last touched 655 s ago by the file
server's clock)* — and **Resume** continues from the wells that finished.

**Restarting after a crash does not wait for the crashed run's claim.** A run
claims the node with a marker naming the All-Well that made it. When All-Well
on the same computer finds a claim left by a copy of itself that is no longer
running, the next run takes the node over at once (*the claim left by an
All-Well that is no longer running (process 41022 on this computer) was taken
over*), and Manage Remotes says so instead of *In use by a run*. If the crashed
run's step is still running on the node, the new run waits for it and names
it; a run never shares the node. A claim made from another computer is waited
for, up to the 10 minutes above.

Quitting releases the nodes that window asked for. A node it only *found* — one
another window asked for — is not its to cancel: this window stops keeping it
alive and, if nobody else is, it ends two minutes later.

The two settings are per host, in *Add…* / *Edit…* under the scheduler command,
in **Granted node**: **Time limit** (hours; default 24) and **Release when idle
after** (minutes; default 30, `0` to turn that rule off). The time limit is
the granted node's own; it is separate from the `--time` in the scheduler command,
which still sizes each run and is not given to the node. A partition that allows
less than the time limit caps it, and the log says so.

A released node is powered down by the cluster on its own schedule (on AWS
ParallelCluster, after its scale-down idle time), and a node that is always kept
up is never powered down. **A granted node is billed while it is idle**, which is
what the idle release and the app-gone rule are for.

**A scheduler command that sends the run's output elsewhere is refused**, when
you save the host and when a run starts: `-o` / `--output`, `-e` / `--error`
and `--pty` would put everything the run prints — its progress, its results,
its errors — in a file on the cluster or on a terminal of its own, and
All-Well, which reads the run as it goes, would see nothing and the run would
look hung. Leave them out; the run's own log keeps all of it.

**A remote run keeps the Mac awake.** All-Well drives a remote run from your computer for its whole length — it tells the cluster it is still there, hands over each batch and downloads every well — so a Mac that goes to sleep stops the run on the cluster. While a remote run is going the Mac is kept from sleeping (it may still dim the screen), and it is let sleep again when the run ends. Closing the lid of a Mac on battery still sleeps it; keep it on power, or open, for a long run.

**A node that fails while the run is going is not asked for again.** A node
that fails to start is replaced automatically (see *A node that fails to boot is
retried* below), but once the run has started on a node, asking again would
start it from the beginning. The run stops and the log says which node failed;
**Resume** continues from where it stopped. (A granted node is the exception to
"asked for": a rerun goes to the node you are keeping, if it is still granted.)

**Fetch** next to *Compute profile* reads the cluster's JupyterHub
configuration and lists the compute options its web page offers; picking one
fills in the scheduler command. The command is built the way JupyterHub builds
its own job: from the cluster's job template, which decides what each of a
profile's settings means. A profile that names an instance type, say
`g4dn.12xlarge`, therefore becomes `--constraint=g4dn.12xlarge` when that is what
the template does with it, rather than a word on its own that `srun` would try
to run. Only the parts of the template that choose a node — partition, CPUs,
memory, time, GPUs, constraint and the like — are carried over. A template that
asks for cores as a number of tasks (`-n 16`) becomes `--cpus-per-task=16`: the
run is one program that spreads its own workers over the cores it is given, and
`-n 16` would instead start it sixteen times. A run whose job was given only one
core of a bigger node — what a scheduler command with no `--cpus-per-task` gets —
says so in its log, with the number of CPUs the node has, because it runs a
single worker and `--workers` in Extra args cannot raise that. When a setting
cannot be placed, because it is attached to no option or needs a value the
profile does not give, it is left out, and the line under the SSH controls says
which profile lost what. Check the filled-in command before saving.

**Remote scratch dir**, under *Advanced (remote paths)* in that dialog, is worth
setting on a cluster. It is where the pipeline keeps its per-well working files
*on the remote* — roughly six uncompressed intermediates per field, for as
many wells as run at once. Left empty on a host that runs jobs through Slurm, the
run uses the compute node's own disk: `/scratch` (where AWS ParallelCluster mounts
the node's NVMe drive), else `$SLURM_TMPDIR`, as long as it is a local disk with at
least 20 GB free; `/scratch` counts only when it is a disk of its own, not a plain
folder on the node's system disk. Each batch's log says which disk and how much was
free, or why none qualified. When the disk check then finds that the node's disk
cannot hold the run's own estimate but the run's folder in the staging directory can,
the run uses that folder instead and its log says so (`Scratch moves off the node's
own disk …`). When a remote run is refused for scratch space, the message names this
field — the Analyze form's own *Scratch folder* is not sent to a host. That keeps the run's heavy temporary files off the cluster's shared
home folder, which on ParallelCluster is served by the same head node your
connection and the run's heartbeat go through — a run writing its scratch there
can stall the heartbeat ("did not answer within 75s"). It never uses the node's
`/tmp`, which other people's jobs on the same node share. The trade-off: a node's
own disk is erased when the node shuts down, so a well that a stopped or suspended
run left part-way starts that well's fields again next time (finished wells are
kept, and nothing is lost between the batches of one run). A part-done well left
on a node's own disk by another run is cleared from it after a week untouched, so
it does not hold space other jobs on that node need. With no such disk, or
on a host without Slurm, it uses the run's own folder in the host's staging
directory (`~/.allwell-staging/runs/…/out`). A folder set here always comes first,
whether or not the host uses Slurm. Set it to your site's real scratch: `$TMPDIR`,
`$SLURM_TMPDIR` and `/scratch/$USER` all work as written — the value is expanded
on the remote, not here. A per-job folder (`$TMPDIR` or `$SLURM_TMPDIR` on most
clusters) is emptied when the job ends, which costs the resume of a well a
stopped run left part-way — it starts that well again; `/scratch/$USER` and the
default keep it. This is separate from **Scratch folder** (Advanced) in the form
above, which governs local runs and is not used when the pipeline runs remotely.

**Empty-well correction works with batching.** If you set background or flat-field correction to **empty_well** and name a blank well, that well is uploaded once, on its own, after the cluster job has been requested and before the batches start — every batch then corrects against the same reference. A blank that still needs processing is run once, with the last batch; one that a re-run has already completed is uploaded as a reference only and not processed again. The blank is never diffed or skipped by the incremental filters either, since it is the input the correction is built from rather than a well whose output you are waiting for. If it cannot be found at all, the run stops and says which well it looked for and where, instead of quietly producing uncorrected numbers.

**"Rewriting N well archive(s)" in the log** means the plate holds images this
run does not want — most often a transmitted-light or brightfield channel that
is in the files but not in your channel list, and on a re-run it can instead be
fields a previous run already processed. Those archives are rebuilt without them
so the upload is smaller, and the log now names which channel and how many
frames. If the saving would be trivial — a couple of small frames out of a large
well — it says so and uploads the archive untouched instead, because copying it
locally to save that would cost more than it saves. An archive with nothing to
drop is never copied and never mentioned. A rebuilt archive comes out the same
every time for the same plate and channels, so retrying a run that failed finds
it already on the remote and does not send it again; changing an image or the
channel list sends it afresh.

The rebuilt archives are **copies**, made in a hidden `.allwell-transit` folder
beside your input and deleted when the run ends; your own files keep every
channel. A remote run takes the same input a local one does — one `<WELL>.zip`
per well — and refuses loose images and per-well folders before anything is
uploaded, with the same message, so nothing in your input folder is ever
packed, moved or deleted by a remote run.

Your own machine's home volume is not used by a remote run either. Wells arrive
into a hidden `.allwell-transit` folder inside your chosen output folder and
move into place from there, so the only volumes a remote run needs room on are
the ones holding your input and your output. If that output folder cannot take
the folder — a read-only share, say — the run falls back to the app's scratch
folder (`~/.allwell/scratch`, or `%LOCALAPPDATA%\allwell\scratch` on Windows)
and says so in the log rather than doing it quietly.

Choosing a remote reveals a **Remote options** group, hidden for a local run
because none of it applies:

- **Batch size (0 = one per worker).** Any positive `N` processes `N` wells at
  a time, at the cost of reloading the segmentation model once per batch (a few
  seconds each).
- **Upload ahead.** What of the next batch is uploaded while one runs on the
  node:
  - **Whole next batch while one runs** (the default,
    `batch 2/5: uploading 7 well-zip(s) while batch 1 runs`): after the first
    batch the node waits only for whatever of an upload is still left when the
    batch before it ends; the remote holds roughly two batches of input (`2N`
    wells) plus about one well of output.
  - **One well as each finishes**: each time a finished well is downloaded and
    removed from the remote, one well of the next batch is uploaded in its
    place, so the remote holds roughly one batch (`N`); when a batch ends the
    node waits for the wells of the next one that had no room yet. A nanowell
    run keeps each batch's wells on the remote until the batch ends, so its
    next batch goes up then.
  - **Nothing ahead**: each batch is uploaded only once the one before it has
    finished.

  It is saved with the batch size in the run's `pipeline_info.json`. `0`, the default, sends one well
  for each worker the pipeline will start, so the first upload is only as big
  as the workers need and the run starts after that many wells rather than the
  whole plate. The workers are counted before the run the way the node counts
  them: from the **Workers** field when it is set, otherwise from the CPUs and
  GPUs the host's scheduler command asks for (`--cpus-per-task`, and
  `--gres=gpu:N` or `--gpus`), with one core kept back, four threads a worker
  and, for Cellpose, at most two workers a GPU — `--cpus-per-task=32` with four
  GPUs is 7 wells a batch. The run log says what it chose
  (`[remote] batch size 0 → 7 well(s) a batch, one per worker (…)`). When the
  count cannot be known before the run — a host with no scheduler command, a
  command that names no CPUs, or one that reserves the whole node — `0` uploads
  the whole plate in one batch, and the log says so and what to set. Each batch
  ends when its slowest well does, so a larger batch can finish a plate sooner
  where the remote's disk allows it. A Suspend or Stop during a batch also ends
  the next batch's upload; a resume picks up what it had sent. A nanowell run holds a whole
  batch's input and output until that batch ends, and then frees them, so for
  nanowells the peak is about `2N` wells of input under the default Upload
  ahead (the batch running and the next; `N` under the other two) plus `N`
  wells of output —
  plus every well kept for the end-of-run re-anchoring: a well with a
  timepoint whose nanowells could not be numbered keeps its input and output
  on the remote until the last batch is done, when every such well is re-run
  at once, in parallel, against the whole plate.
  The batch size a remote run used is saved in its `pipeline_info.json`, so
  **Load previous run** puts it back — `0` stays `0`, not the size one node
  resolved it to. Loading a local run's settings leaves
  the field as it is.
- **Auto-delete remote files when done.** On by default. After a run the app
  verifies succeeded, it deletes both the per-run output directory and the
  cached input on the remote, so a shared machine does not fill up — and the
  directories earlier attempts of the same run left there (a stopped run, a
  resumed one), except one whose job may still be running, or that holds
  results not yet downloaded here; the log names each one kept and why. It
  never deletes failed work. A nanowell run suspended before its end-of-run
  re-anchoring keeps its directory too, so the resumed run can re-anchor the
  wells it held. Unticking it leaves everything in place.
  Verification is strict about what it could not see. If the host does not
  answer when the app lists what it holds, if this run's `pipeline_info.json`
  or a nanowell run's `nanowells/` tables cannot be brought back, if a well's
  CSV did not arrive (or, for a well this run recomputed, is still the old
  one), or if the completeness check reports a well covering fewer fields than
  its input (`INCOMPLETE:` in the log, shown as a warning), the run ends with
  *Remote pipeline finished but local verification failed; remote files
  preserved for retry*, the log says which, and nothing is deleted — run it
  again once the host is reachable to bring the rest home. A well whose CSV did
  not arrive is not given the new settings record either, so the next run
  recomputes it rather than taking the old numbers as current.
- **Dry-run cleanup.** Only selectable while auto-delete is on (greyed, with "Turn on Auto-delete remote files when done to dry-run it", while it is off). Logs the path,
  file count and total bytes of every remote directory that *would* be removed
  at end of run, and removes nothing — worth one run on a shared host before
  trusting auto-delete on it.

Both toggles keep what you set them to. These remote-only settings are the
**Remote options** section at the foot of the form, shown only while a remote
is chosen. Switching **Run on** to `Local` hides the section, because none of it applies to a local run, and switching back shows
it exactly as you left it — a dry-run tick is not dropped, and an auto-delete
you turned off is not turned back on, by a glance at `Local`.

What a remote run does before it uploads (which archives it rebuilds, which it
sends untouched) and what it reports on the way back are covered by the run log
and by `remote_fetch_report.txt` in the output folder.

**When the connection to the host fails.** Every connection All-Well opens to a
remote host gives up on a dead link — a laptop that slept, a network change, a
login node that went away — after about two minutes of silence from the
connection itself, and never asks for a password: a key that does not work
fails at once with ssh's own message ("Permission denied (publickey)", "Host
key verification failed") in the error, rather than a bare exit code. A command
that is merely quiet — a job waiting in the queue, a well between log lines —
is never cut off by this.

- A transfer whose connection dropped part way (*Broken pipe*, *Connection
  closed by …*, a busy login node refusing new connections) is retried a few
  times and resumes where it stopped; a refused login is not retried. An upload
  that stops moving for two minutes is retried the same way.
- **Stop** ends an upload at once, even one that has gone silent, and a well
  whose upload did not finish keeps its partly filled dial instead of showing
  as uploaded.
- All-Well shares one connection per host between its short commands. If that
  connection stops answering while a fresh one works, it is closed and the
  command is run again on a new one.
- If the run cannot list what it uploaded, it says so and names the reason; it
  no longer reports that "rsync reported success but some files did not reach
  the remote" for a listing that never ran.

**The pipeline's code on the host is versioned.** Each run copies the code it
needs into `<remote project dir>/code/<version>/` and runs it from there, so a
second All-Well window of another version — or a newer build started while a
batched run is between batches — can never change the code a run is in the
middle of. Version folders nobody has used for 30 days are removed when a run
starts. Bootstrap still installs into `<remote project dir>` itself.

**Automatic cache clean-up never removes a dataset a run is using.** With
`auto_gc = true` in `remotes.toml`, the least recently *used* cached inputs are
deleted when the cache is over `cache_budget_gb`, but never one a run has used
in the last seven days — another window's, or another person's, run may be
reading it. The log names any it kept over budget for that reason.

**See and clean up what a host holds — Manage… → Storage….** Cancelled
jobs, abandoned or failed runs, and every change to a plate's images leave
folders behind in the host's staging directory (`datasets/` for uploaded
plates, `runs/` for each run's working folder). Select a host and press
**Storage…** to list them all: the project each came from (the name of the
folder that holds your `in` folder), whether it is a run or a dataset, its
size, when it was created and last used, when it expires, and the local output
folder it belongs to. Hover over a row for the full paths on the server and on
your computer. Folders made by an older version of All-Well have no label, so
their project shows as "—".

**Measure what a server's GPU does with Z stacks — Manage… → Z-stack measurements….** Select a server and press
**Z-stack measurements…**. The window lists four measurements, each ticked: Cellpose on a stack in 3-D (M2),
Trackastra on volumes over time (M6), the cost of one nanowell well as volumes (M8), and Cellpose on label-free
phase crops as volumes (M10). Press **Run**. All-Well sends one small script to the server and starts it the way
it starts a run, through the server's scheduler command and in the Cellpose environment, so it lands on the kind
of node a run gets. The log shows what the server prints, and when it ends each case has one line: whether it
ran, how long it took, the GPU and host memory it held, and its score where there is a reference. A case the
library refuses is listed with what the library said; that is a result, not a fault. **Copy results** and
**Save results…** give the whole record as JSON. The first run downloads a public test stack (104 MB) to the
server's staging folder; where the server cannot download it, rendered stacks are used and each line says so.
Tick **Quick check** first to see in a minute or two that the launch, the environment and the GPU work; its times
are not a plate's. Closing the window while it runs cancels the job and gives the node back.

**It only ever deletes All-Well's own run and dataset folders, and only yours.**
Every deletion is checked twice, once in All-Well and again on the server at the
moment it happens. All-Well acts only inside the `runs/` and `datasets/` folders
of the host's staging folder. It never acts through a symbolic link, never on a
mount point or a folder with something mounted inside it, and never on a folder
another user owns. It acts only on folders whose names have the shape All-Well
gives them, or on run folders from older versions of All-Well that still hold
the files All-Well writes while a run uploads (`.aw_beat`, `.aw_upload_complete`
or `.aw_upload_alive`). Such
folders are listed as *Not All-Well's* or *Another user's* and cannot be deleted
or given an expiry from here. If the staging folder is set to `/` or to your home
folder, or turns out to be a link to one of them, nothing is listed or deleted,
and the window says why.

**A folder something still needs is left alone, even when you select it.** A run
folder counts as in use when:

- its app is still connected;
- its Slurm job is still running, or `squeue` cannot be asked about it;
- its process is still alive (a process that merely reuses its old process
  number, started after the run, does not count);
- it holds nanowell wells waiting for re-anchoring;
- another run re-attached to it and is still going;
- or something in it was written in the last 15 minutes (a file dated in the
  future — copied from a computer whose clock is ahead — does not count).

A dataset counts as in use while a run is reading it, or if it was used in the
last 15 minutes. A run in use with no label is taken to read the dataset its
folder name points at; only a run from an older build, whose name says nothing
about its dataset, keeps every dataset in use. While a job is only waiting in the
Slurm queue, what keeps its folder in use is the app staying connected.

**Hover over a folder to see why it is in use**: the tooltip's *In use:* line
names the rule that kept it — the Slurm job and its state, the process number,
the held nanowell wells, the run that is reading a dataset, or the file written
recently. The log line for a folder the automatic clean-up kept says the same.

- **Delete** removes the selected folders after asking you. The confirmation
  says how many of the run folders hold results All-Well never confirmed as
  downloaded. Deleting a run folder does not touch results already on your
  computer, but anything it had not yet sent back is lost, and a later resume of
  that plate starts over. Deleting a dataset only means the next run of that
  plate uploads it again.
- **Keep forever** protects folders from the expiry rule, the automatic cache
  clean-up, the clean-up of a plate's earlier attempts and a run's own
  *Auto-delete* setting. **Delete** can still remove them.
- **Expire in N days** removes the selected folders automatically once that time
  has passed. Starting a new run in a folder clears that date, because the folder
  holds new work. **Use host rule** drops a folder's own setting.
- **Remove folders left untouched for N days** (then **Save**) is the host-wide
  rule; 0, the default, means never. Changing the host's address or staging folder
  in **Edit…** resets this rule to never. Nothing runs on the server by itself, so
  All-Well removes expired folders in the background each time a run on that host
  starts, at most 25 per run, and **Remove expired now** does it on request. The
  server makes the final decision for each folder.

  Automatic removal only ever takes a folder that:

  - carries the label All-Well writes for it, so folders from older versions are
    only ever removed by you, with **Delete**;
  - holds results that were downloaded and verified, with nothing written
    there since, if it is a run folder. A run downloaded as *CSV only* leaves
    its masks and images on the server, so it never counts as downloaded and
    only **Delete** removes it;
  - is not kept and is due;
  - and, if it is a dataset, has not been used in the last seven days.

  It never takes the folders of the plate being run.

### 11. Run / Suspend / Stop / Log

- Click **Run** (in the footer under the form). While the run is going,
  **Suspend** and **Stop** take its place; they are not shown while nothing is
  running. The log streams the pipeline's stdout/stderr live.
- A well whose images hold several Z-planes, run with no Z handling, is measured on plane 1 of each image. The
  log warns once per well, in the warning colour: `Well C01: 2 images hold 3 Z-planes each; this run measured
  plane 1 of each and ignored the rest.` (`hold 3 to 5 Z-planes each` when the counts differ). The plate map
  marks such a well partial (`!`), and its hover text says it was measured on plane 1 of its Z stacks and the
  other planes were ignored. Home ▸ Pipeline
  Info lists those wells under **Measured on** once the run is loaded.
- The **plate map** above the log colors each well by the stage it has reached.
  The colors are warm grey (pending), gold (uploaded, remote runs only), plum
  (processing), blue (processed, or on the server for a remote run) and forest
  green (complete or downloaded). A well with a problem is white and says which
  problem with its mark: a red `✕` (failed) or a dark `!` (partial or
  unfinished). In a run that tracks cells, a well that was measured but not
  tracked keeps its color (its numbers are whole) and carries a `∅`; hovering it
  says why (`A01: processed — not tracked: the tracking environment is not
  ready`), and the legend names it **Measured, not tracked**. The colors are chosen to stay distinguishable with red/green
  color blindness — complete and processing read as a dark khaki and a slate
  blue — including a well that has only just started, whose dial is still
  mostly a pale tint of its color.
- The **Stages** list beside the plate shows each stage's progress as a bar and
  a count (`12/40`), with the running stage in bold. It has no colored dots, so
  the only colored things on the progress view are the wells and their legend.
  A well that has started is drawn as a dial rather than a flat circle: the
  darker part of it is the work already done, the lighter part what is left,
  filling clockwise from twelve o'clock. So you can see at a glance whether a
  slow well is nearly through or has barely started. A well with a dial carries
  no cog — the dial and its color already say it is working. That holds for
  every plate map in the app, including the ones on the Datasets tools.
- The dial follows whichever step the well is actually in. While the well is
  being computed it fills with the fields measured — in a nanowell run, with
  its timepoints, each located and then measured — two steps a timepoint, so
  a well of 2 timepoints is 4 steps, and the log says both
  (`Well A01 — 4 step(s): its 2 timepoint(s), each located, then measured`) —
  and while a timepoint is located the log says it has started and, when it is
  done, how long it took (`Well A01 — 24h: reading, placing and registering 36
  tile(s)`, then `24h: tiles placed and registered in 40 s (ok)`), because that
  step can take minutes on a large well and prints nothing else meanwhile;
  while a timepoint is measured, with how many of its nanowells are
  segmented so far. Hovering the
  well says where it is (`step 5/8, 24h: 120/400 nanowells segmented`), and the
  run log prints the same count about every tenth of a timepoint's nanowells
  (`Well A01 — 24h: 120/400 nanowells segmented`, with the time per nanowell,
  how much of it was Cellpose's network and its masks, and the time left); a timepoint whose last line
  stops short of its total had nanowells that could not be segmented. While its input archive is
  being uploaded, or its results downloaded, it fills with the bytes moved. It
  never runs backwards: once a well's archive is uploaded the dial stays full
  while it waits its turn on the remote — its color is what says the well is
  waiting rather than finished — and it empties only when that well actually
  starts computing, then fills again with the fields measured. Wells still to
  be started have no dial, and neither does a failed well: a part-filled ring
  beside the ✕ would suggest it was still going.
- **The headline says what the run is doing now.** It follows the run from step
  to step rather than holding the last thing that had something to say —
  *Ready — preparing the upload…*, *Uploading 6
  / 40 wells*, *Queued on the scheduler — waiting for a node…*, *Processing 18 /
  40 wells*, and *Processed 40 well(s) — finalizing…* while the auto-threshold
  pass, the last downloads and the remote cleanup finish. Results are fetched in the background
  while later wells are still being computed, so the headline keeps counting the
  wells being processed and leaves the fetching to the Download row on the stage
  rail and to the status line.
- The line under the headline reports the plate-wide transfer while one is
  running, and says which: `Uploading… 42%` for the images going up,
  `Downloading… 42%` for the share of the run's wells fetched back. The upload
  figure clears itself as soon as the upload is over — before a batch is handed
  to the cluster and while it waits for a node — and any figure clears the
  moment the pipeline starts computing, rather than lingering on whatever
  percentage the transfer last reported.
- Hover a well for its exact numbers — the stage it is in plus its field count
  (`FOV 7/12`) or transfer percentage. On a remote run an uploaded well waiting
  its turn has its own color, distinct from one being computed — see the
  **Wells** legend beside the plate.
- **A well that finished short is marked, not painted complete.** A well whose
  FOV-groups partly failed, whose remaining groups were not attempted after a
  storage failure, that produced no records, in which no image groups were found,
  that a suspend reached part way, or — in a nanowell run — some of whose
  timepoints came out without rows, still writes its CSV and `out.zip` from what
  it had, and says `— done.`. On the plate it takes the **partial / unfinished**
  color and carries a `!`; hovering it names each shortfall in the pipeline's
  own words (`A01: partial — 9 of 12 FOV-group(s) failed; the CSV and out.zip
  cover the rest`). On a remote run the hover also says whether its output is
  fetched locally or still on the server. A well that was still being computed
  when the run ended — it crashed, was stopped, or lost its connection — is
  marked the same way as **unfinished**, with its dial left where it got to,
  instead of staying amber "processing" on a run that is over. The completion
  headline counts them (`Complete — 40 well(s) processed; 3 partial or
  unfinished (marked ! on the plate)`). Re-run with **incremental** to recover
  the missing FOV-groups.
- The **headline and progress bar** count wells, and count each well once. A
  well already finished by an earlier run is counted too — it is part of the
  plate you asked for, so a run that only has ten wells left to compute still
  reads against the whole plate rather than against the ten. If the same well
  reports finishing twice (which a batched remote run can do when a batch's
  input files outlive it), the log says so and the count does not move: the bar
  reaching the end always means every well is accounted for.
- When a run ends with wells unaccounted for, the headline says which — "Complete
  — 28 of 40 well(s) processed; 12 never reported completion" — and the bar is
  left short of full, with a warning in the log pointing at the `errors/` folder
  in the output directory. A finished-looking bar over a part-finished plate is
  the one thing the run view will not show you.
- **The full log is behind "Show log" until a run starts.** Everything the run
  says, line by line, appears there as it happens — and some of it appears
  nowhere else: why a run refused to start, which volume ran out of room, the
  path of the `errors/` folder when wells failed. Starting a run shows it; a run
  that ends cleanly puts it back, one that fails or comes up short keeps it open,
  and **Show log** / **Hide log** at the top of the **Run** card opens and closes
  it whenever you like. Once you have worked that button yourself, your choice
  stands until you change it.
- **The log is saved with the results.** Everything the log shows for a run,
  local or remote, is also written to the output folder as
  `logs/analyze-<date>-<time>.log`, one file per run, and the log's last line
  names the file. It keeps every line, including ones the on-screen log has
  scrolled away, so a plate can be checked days later after the window is
  closed. A nanowell plate writes about 2 KB per well per timepoint (about 2 MB
  for 96 wells at 10 timepoints). If the output folder cannot be written to,
  the log says so once and the run carries on.
- During a remote transfer the **status line** beside the progress bar carries
  the live figure (how much has come across, how long it has taken) and updates
  in place. The log gets the events — each well starting, each one landing, the
  final total — plus a "still transferring" note about once a minute, so a run
  left overnight still leaves a readable trail without burying it.
- **Waiting for a cluster scheduler.** If your remote host runs the pipeline
  through a scheduler (an `srun …` compute launcher — set up in the remote host
  dialog), the run joins a queue, and on a busy cluster that can be minutes or
  hours. So the run asks for its node **as soon as it knows how many wells it
  holds — before it plans, filters or rewrites a single archive** — and the
  queue wait runs alongside the preparation and the upload instead of after
  them. The log says *early: requesting allocation via: …* before *planning N
  well archive(s)…*; while the plate is still being prepared the headline keeps
  saying what this computer is doing, and the status line counts the wait,
  *Waiting for the scheduler — 4m12s (job 4812345)*. A node granted in the
  meantime waits for the run (*Allocation granted — job 4812345; the node waits
  while this machine prepares the run…*), and once the run is ready it is handed
  to that node. If the run is still queued by then, the headline says *Queued on
  the scheduler — waiting for a node…*, and the log repeats the wait every couple
  of minutes together with the exact request that was made. On a cluster that
  powers idle nodes down, Slurm first picks a node and then boots it; while it
  boots the status line reads *Node allocated, waiting for it to boot — 14m02s
  (job 4812345)*. A node that fails to boot is asked for again, and the clock
  keeps counting from the first request rather than starting over, because the
  host's Max queue wait is measured the same way. Only the job's own first line
  from the node (*allocation granted*) ends the wait. A batched run holds
  one node for every batch, so it queues once. A run that turns out to need no
  node — everything already finished on the host, nothing left to send, a
  refusal, or a Stop — gives the queued job back at once; a job that ends
  before the run is ready (the cluster cancelled it, the connection dropped) is
  reported in the log as it ends, the status line stops counting its wait, and
  the run asks for a new one once it is ready — except when what ended it was
  Max queue wait, which stops the run instead, since asking again would start
  that wait over. The time a granted node
  spends waiting for the run counts against its time limit, as the wait for an
  upload already did; a batched run asks for enough time for every batch the
  plate could hold. **Max queue wait** in the remote host dialog is how
  long a job may wait in the scheduler queue before the run gives up and
  cancels it (0 turns that off); it has nothing to do with how
  quickly a broken connection is noticed, which is fixed at about two minutes.
  - **Use the job number.** It is the one you would pass to `squeue -j 4812345`
    on the cluster to see why the job is pending. `Priority` or `Resources`
    usually means simply wait; anything naming a limit or a partition usually
    means the request cannot be satisfied as written — which is why the log
    repeats the request beside the wait.
  - All-Well does not query the scheduler itself, so it can tell you the run is
    queued and for how long, but not *why*. The number is what lets you ask.
  - **"Slurm has no node that can take this request."** When Slurm refuses the
    scheduler command outright (its own words are *Requested node configuration
    is not available*), no node the cluster can give matches what the command
    asks for — usually a JupyterHub profile picked in the Remotes dialog that
    asks for more CPUs, memory or GPUs, or a node type, than its partition has.
    The run stops and says so in its headline, and the log shows the command as
    it was sent beside the partition's nodes (how many of each, their CPUs,
    memory in MB, features and GPUs), so you can see which value does not fit.
    Change the scheduler command, or pick another profile, and run again. A run
    whose node was asked for early says the same thing when the plate is ready,
    and asks once more before giving up.
  - **On a cluster that powers idle nodes down**, the run first asks for a node
    that is already on, because those start at once — but only while one is
    sitting completely idle, and only if Slurm expects the job to start within
    two minutes. A node that is partly used (for example by your own run in
    another All-Well window) does not count. If the job is still queued after
    three minutes anyway, it is cancelled and asked for again, letting Slurm
    boot a powered-down node; the log says so (*still queued for a powered-on
    node after 180 s — cancelled it and asking again…*) and the job number
    changes.
- **Suspend** winds the run down cleanly. It finishes the fields already being
  computed, then lets every well that got any work done write its results, and
  remembers what you were running. Use it when the run is fine but you need the
  machine back — it takes a little longer to stop than **Stop** does, because it
  is waiting for those fields to land. When it has wound down, the log says
  *[Suspended]* with how many wells finished, and the results stay on the
  Analyze pane rather than opening in Review — a suspended plate is not a
  finished one. Pressing Suspend again while it winds down changes nothing;
  use Stop to give up on the fields in flight. Closing All-Well during the
  wind-down leaves it to finish. If All-Well closes or crashes while a local run is going,
  the run notices and suspends itself; starting that plate again right
  after a restart tells you to wait until it has wound down, rather than
  racing it for the same files. Closing All-Well during a remote run stops it
  the way **Stop** does, and the window waits (up to about 25 seconds) until
  the job on the cluster has been cancelled, so no Slurm allocation is left
  running behind it; a notice in the corner and the busy cursor say so while
  it waits. If All-Well crashes or is force-quit instead, a batched
  run notices within about ten minutes that the app has gone, finishes the
  fields in flight, and gives the node back; Resume then picks up the wells it
  finished. On a remote run, Suspend leaves the connection open: the host
  finishes the fields in flight and the wells it finished keep downloading, so
  the run can take a little longer to end than a local one. Pressed while the
  plate is still uploading, there is nothing running on the host yet, so it
  stops the run instead. Pressed while the job is still queued for a node,
  nothing has run either: the queued job is cancelled (rather than left to wait
  out the queue only to stop the moment it starts), the run is shown as
  suspended — *suspended before it started* — and Resume queues it again. Stop
  pressed during a queue wait cancels the queued job too. A batched remote run finishes the batch it is on and
  stops any upload of the next one. If the host cannot be reached, the log says
  so and the run keeps going — press Suspend again, or Stop; if the request did
  reach the host after all, the run still ends as suspended. Once everything
  it finished has downloaded, the run's files on the host are deleted as for a
  finished run (if auto-delete is on): Resume uploads what is still missing
  afresh and does not need them. You can close
  All-Well afterwards; next
  time you open the Analyze pane a card at the top of the sidebar offers to
  carry on. It reads top to bottom: what state the run is in (*Suspended run*),
  which plate and when (*Plate_07 · suspended 24 Aug 14:32*), what resuming will
  do, and what the run recorded. **Resume**, at the bottom right, continues it,
  computing only the field/timepoint groups still missing, and fills the
  sidebar with that run's settings so the form shows what is actually running.
  If the run cannot start — the earlier run is still going, say — the message
  says why and the form is left as you had it. **Load settings**, in the
  middle, only fills the sidebar with that run's recorded settings — nothing
  starts and the card stays up — so you can change an option and press Run, or
  just see what the run used. **Discard**, on the left,
  forgets the offer and deletes nothing — the results already written stay
  exactly as they are, and you can still finish the plate later by re-running
  that input with **incremental** ticked.
  Pressing Run on an input with an unfinished run behind it processes
  incrementally on its own, and the log says so. **Redo it** (Run scope)
  overrides that: every well is recomputed from scratch, and on a remote run
  every well is uploaded whole, even one that is already complete locally.
  Without Force, a remote run — like a run on this computer — skips every well
  already finished in the output folder under the same settings: it is not
  uploaded or recomputed, the log names it (*already finished here under these
  settings*), and the plate shows it complete. A well named in **Force wells**
  is redone, and so is a well measured under different settings, one its
  completeness record says was left part way, and one whose input now holds
  fields or timepoints its results do not. A nanowell timepoint the run reached
  but could not address does not make its well count as unfinished: sending
  that well alone could not address it, since locating it from the rest of the
  plate needs the other wells — Force re-runs the plate, which can. A plate with nothing left to do
  ends without uploading anything.
  A well counts as finished only when the run that wrote it also sealed it as
  whole. A well left part way — by Stop, Suspend, a lost connection or a crash —
  or one that lost some of its fields to errors has output too, but no seal, and
  any run, on this computer or on the remote host, runs it again rather than
  keeping it as complete; the log says *has output here, but it was left part
  way (no completion seal) — running it again*. On a remote re-run the
  pre-flight check counts only sealed wells, so a host that holds a part-way
  well never skips the pipeline. Results made by a version of All-Well from
  before the seal are still reused as they were, unless their own completeness
  record says they ended short. A finished well is reused across versions of
  All-Well too, and the log says so — *was finished by build …, not this build*
  — so you can tick Force when an update changed how wells are computed. When only part of a plate is sent, the
  cell-gating thresholds are computed on this computer afterwards, over every
  well, so they are the plate's rather than the part's.
  A remote run in batches that is restarted — after Stop, Suspend, or a lost
  node — first checks what the host still holds from the earlier attempt with
  the same settings. A well that finished there but had not been downloaded
  yet is downloaded rather than uploaded and run again. A well the earlier
  attempt left part way — a Suspend, or All-Well closing or crashing while its
  batch ran — is not taken for a finished one: the log names it as *left part
  way on the remote*, and it is run again, continuing from the fields it had
  finished. (Wells left on the host by a version of All-Well from before this
  check are run again too, since nothing there says whether they were whole.)
  The plate shows every
  well's state at once — downloaded, finished on the host, already uploaded —
  then the job is started and handed its first batch, and only then are the
  finished wells downloaded, filling the queue wait and the compute rather
  than delaying the job. Stopping while a well downloads is safe: the
  half-downloaded file is never taken for the finished one, and the next run
  fetches it again. An input archive
  that was already uploaded is reused rather than sent again (one that differs
  from your copy is still re-sent). Naming wells in **Force wells** for the
  restart — or the restart forcing a well itself, as it does for a nanowell well
  with partial results here — redoes those wells only: the earlier attempt is
  still found, and everything else it finished or uploaded is still used.
  The log lists both, and names any well the
  earlier attempt's record says was finished, uploaded or downloaded that is
  nonetheless being redone, with the reason. A well the earlier attempt left
  part-way continues from its last finished field rather than starting again —
  including on a plate corrected against an empty-well blank — provided the host's scratch folder survives between runs
  (`~/.allwell/scratch` and `/scratch/$USER` on a shared filesystem do; a node's own disk, which a Slurm host uses by
  default, and a per-job `$SLURM_TMPDIR` do not, and such a well then redoes its fields). The run log
  names the folder on each batch's `Scratch  :` line, and the host's
  **Remote scratch dir** field (*Advanced (remote paths)* in the host dialog) is empty when
  it is the default. A
  restart that picks up an earlier attempt says, before anything runs, which
  wells will continue and from how many finished fields. This holds for
  a run stopped on an earlier version too, as long as the settings and images
  are unchanged. With Force, finished wells are recomputed, but uploaded inputs
  are still reused. On an incremental remote
  run, merging a downloaded well into your local results happens alongside the
  next downloads rather than holding them, and the merged CSV is written
  straight to its `.csv.gz`.
- **Stop** signals the entire pipeline process group (sub-workers included) and
  discards whatever is in flight. Press it a second time during a Suspend if you
  do not want to wait for the in-flight fields.
  On a remote run, Stop answers at once at any stage: pressed during the
  upload it ends the upload and nothing is launched on the host; pressed later,
  the host-side kill runs in the background rather than holding up the window.
  On Windows this includes an All-Well started from a terminal: Stop ends the
  connection to the host and leaves the app open. Once the run has ended, the
  app checks with the host that it really stopped — on a cluster, that the
  scheduler no longer lists the job. If the host cannot be reached (the network
  is down, say), the headline says *stopped here, but not confirmed on the host
  (… did not answer …) — it may still be running*: check the host yourself, with
  `squeue` on a cluster, before you assume the allocation is gone.
- **A run nobody stopped says what ended it.** On a cluster the pipeline is
  sometimes ended from outside — the job reaches its time limit, it is
  preempted, its node fails, an administrator cancels it, or a batch outlives
  the time budget the batch driver gives it. The run is then reported as a
  failure that names the cause (*Remote pipeline was terminated: the scheduler
  ended job 4242 at its time limit.*), the raw log opens, and the run is
  offered back as a *Failed run*. It is never shown as your Suspend — that is
  only ever a Suspend you pressed. The wells that finished are kept; resume to
  run the rest (for a time limit, with a longer `--time` in the host's
  launcher, or a smaller batch size). A local run that is sent a termination
  signal by something other than Stop or Suspend is reported the same way.
- **A remote run that goes quiet is checked.** If a remote run prints nothing
  for twenty minutes (outside a wait in the scheduler's queue or for a granted
  node to be granted, which are quiet by nature), the status line says *No output from `<host>` for 21m00s — checking it
  is still running…*, the log shows the last line received, and the app asks the
  host whether the run is still there. The answer goes in the log: still
  running (it is only slow — nothing to do), no longer running (press **Stop**,
  then **Resume** to download the wells it finished and run the rest), or not
  known (the host did not answer). Nothing is stopped for you. A healthy run is
  never that quiet — every field, step or transfer prints something — so the
  warning means something is worth a look, not that the run has failed.
- **A dropped connection is reported as one.** If the connection to the host
  breaks during a remote run, the headline says *Connection to `<host>` lost*
  with ssh's own reason (*Timeout, server … not responding*, *Connection to …
  closed by remote host*, *Broken pipe*), the log shows that line in red, and
  the message says whether the job is still running on the host, no longer
  running, or — when the host cannot be reached to ask — may still be running.
  Resume downloads the wells it finished and runs the rest.
- **"Connection to `<host>` closed." on its own is not a failure.** ssh prints
  it whenever the job's output stream ends, including after every run that
  finished cleanly, so it appears in plain text. The downloads use connections
  of their own, which is why *draining fetcher: N well(s) still queued for
  download* can follow it: the job has ended on the host and the app is still
  fetching the wells it finished last.
- Either way the wells already finished keep their results, so nothing you have
  waited for is thrown away — Suspend just also keeps the fields in progress and
  saves you re-entering the form.
- **A run that does not finish is offered back the same way, whatever ended it.**
  You do not have to have pressed Suspend: a run that failed, one you stopped,
  and one cut short because All-Well closed or crashed all leave the wells that
  got through on disk, and all three are offered. The card's first line names
  which of them it was — *Failed run*, *Stopped run*, *Suspended run*, or
  *Interrupted run* for one cut short because All-Well closed or crashed — and
  the lines under it name the plate, say when the run started and how it ended,
  and report how many wells it recorded as finished, failed, or produced on a
  remote machine but never downloaded. **Resume** picks it up from there.
- **A remote run never re-uploads what the host already finished.** Every
  remote run that is not forced — Resume, or Run with **incremental** ticked or
  not, single-shot or batched, including after **Load previous run** — first
  asks the host for the wells any earlier run of this plate finished there and
  never downloaded, and downloads them — including a run whose record was
  overwritten by a later run you stopped during its upload. The log names every
  place it looked when it finds nothing. They are not uploaded or computed
  again; only what is still missing is sent, and if nothing is, the run ends
  with "Nothing to upload" — an empty-well blank whose own results are already
  here is not uploaded on its own just to be recomputed. A run that ends this
  way still records the two settings that change no well's numbers — the focus
  cut you stated and whether auto-threshold is on — and, when auto-threshold is
  on, computes the plate's thresholds on this computer for any channel that has
  none, exactly as a local re-run of a finished plate does. This needs the same images, the same host, and the
  same settings that change the numbers (segmentation, channels, corrections,
  QC gates and so on); worker counts, the low-disk override and the run check
  do not matter. Change one that alters the numbers and the old output is
  correctly not reused. One case it cannot find without a record: a run whose
  upload was rewritten to drop unused channels, if a later run made before this
  version overwrote where it went. If the download fails, the run stops with an error
  rather than re-uploading the wells: run it again to retry, or set Run scope to
  **Redo it** to recompute the plate from scratch.
- The offer is about **the folder in the input field**. If you have not chosen
  one yet — the state the pane opens in — it offers the most recent unfinished
  run on any plate, which is how you carry on with something from yesterday.
- The card directly beneath it reports what the folder already holds, and while
  the offer above is describing the same folder it does not repeat it: it drops
  its own account of the run and shows only what the offer cannot — how many
  wells are already complete, and what this run would do about images added
  since the last one. Dismiss the offer and that account comes back, since the
  report is then the only thing left saying what happened.
- On success the app switches to Review and loads the output folder.
- The **Job Queue** (Datasets pane) works the same way. **Pause queue** winds
  the running job down and keeps what it finished; the job stays in the list
  marked *suspended*, and **Start queue** picks it up again — including after
  you quit and reopen All-Well. **Stop job**, beside it, cancels outright. If
  All-Well is closed or crashes while a job is running, that job comes back
  marked *interrupted* and is resumed the same way; jobs chained after it wait
  rather than being written off.

### What the pipeline writes

```
<output_dir>/
├── <well>_out.zip          ← masks + tophat-corrected fluorescence + overlays
│                              (the phase channel's frame stays in in/<well>.zip
│                              unless "Reference the phase input" is unticked)
├── <prefix>_<well>.csv     ← per-well measurement CSV (one row per nucleus)
├── pipeline_info.json      ← schema + channel tokens + FOVs + timepoints +
│                              gating thresholds + saved selections +
│                              the completeness record, etc.
├── errors/                 ← one traceback per failed field, when any fail;
│   └── superseded/            once the well later finishes whole, its old
│                              tracebacks move here (kept, never deleted)
├── .aw_done/<well>.json    ← which of the well's fields were analysed to the
│                              end, and which of those held no cells
├── .aw_settings/, .aw_complete/  ← the settings each well was made under, and
│                              a seal on each well whose output is whole
├── tracks/                 ← cell tracks, when a remote run tracked the cells:
│                              <well>_links / _tracks / _exchange / _record, and your
│                              corrections in <well>_edits.json (links) and
│                              <well>_mask_corrections.json (cell outlines)
├── provenance.jsonl        ← the dataset's history (see below)
└── (transient tmp_<well>/  ← deleted on success)
```

**The dataset's history.** `provenance.jsonl`, beside `pipeline_info.json`,
grows by one line each time something meaningful is done to the dataset: an
Analyze run starts or finishes (with what it was told to do — including *Only
these wells* / *Force these wells* — and how it ended), a piece of your analysis
reaches disk with a different value (gating, sample definitions, variables,
ratios, the QC gate, the crop, cell curation, smFISH thresholds, Batch Export
groups), a reset clears something, a Datasets tool builds this dataset from
others, or Validate & Repair fixes it. Each line is plain JSON with a UTC
timestamp and the All-Well version that wrote it. Lines are only ever added,
never rewritten.

It records *that* something changed and when, not the values themselves — the
other files hold the current values. Nothing in All-Well reads it to make a
decision, so deleting it loses the history and nothing else. A run launched by
typing `python process_microscopy.py …` in a terminal, rather than from the
Analyze pane, is not recorded; neither is a folder produced by one of the
importers until its first Analyze run.

**The completeness record.** `pipeline_info.json` gains a `run_check` block at
the end of every run, holding one entry per well: how many
`(field, timepoint)` groups its input held, how many its measurements CSV
covers, how many are covered once the fields that were analysed and held no
cells are counted too (and how many those are, as `no_cells`), which are
missing, and which of five states that adds up to: **complete** (every group
accounted for, with both the measurements CSV and the output archive on disk),
**partial** (some groups missing), **measurements with no output archive** (the
numbers are whole, the archive they came from is gone), **images with no
measurements** (the mirror case), and **no output at all**. The first and the
last need nothing from you — one is finished, the other is a well the plate never
produced — and the three in between are the shortfalls Home and **Validate &
Repair** ask you to chase. It is written *after* the last well, which is why
its presence means something on its own — the rest of `pipeline_info.json` is written before
the first image is read, so a run that died in its first seconds still leaves
that file behind looking perfectly normal.

A field with no cells is a result, not a gap: it is counted as covered, the
well is complete with it, and the end of the run log names how many there were
and in which wells (`NO CELLS: …`) — worth a glance, since an out-of-focus
field looks the same. Hovering the well on Home says `… measured with no
cells`. A field that failed is the opposite case and stays missing until it is
processed again. For a well analysed before fields with no cells were
recorded, covered still means "in the CSV, or has saved images".

The same block is written by [Validate & Repair](#validate--repair-dataset) when
its check finishes, which is how a dataset produced before this record existed
gets one. It carries which of the two wrote it, so a scan from last week never
reads as a run from last week.

Three things worth knowing about it. It describes the **whole dataset**, not
just the wells this run touched, so re-running to add a timepoint still leaves a
record covering every well. It is a **snapshot of the moment the run ended** — if
you repair a dataset by hand afterwards, the record still describes it as it was,
which is why the date it was taken is shown alongside it. And a run that was
**stopped** part-way records that it was stopped, rather than reporting the wells
it never got to as though they had failed.

Every archive the app writes — the `<well>_out.zip` results and the
`in/<WELL>.zip` inputs the Analyze tab packs for you — is built alongside its
final name as `__aw_tmp_<name>.pid<N>`, checked, and only then moved into place.
A run you kill (or a network share that drops) mid-write therefore leaves a
`__aw_tmp_…` file you can delete, never a half-written `<WELL>.zip`. A well with
no images to pack gets no archive at all rather than an empty one: an empty ZIP
is the file macOS refuses to open with *"Unable to expand … it is in an
unsupported format."* If you do hit that message on a `<WELL>.zip`, the archive
was truncated or emptied outside the app — delete it and re-run that well from
the original TIFs.

**Working over a network drive.** A NAS or file-server share is not a reliable
disk while a plate is being processed: under the load of a run its session can
drop and reconnect, and on macOS every file the app had open at that moment
becomes invalid — the error reads `[Errno 9] Bad file descriptor`. All-Well
keeps the bulk of a run's file churn off your chosen folders (its scratch
defaults to the `scratch` folder inside the app's own folder; the *Scratch folder*
field (Advanced) overrides it), and
every remaining write on your input or output folder is retried a few times
before it is allowed to fail. You will see a `[retry] …` line in the log when
that happens — one or two is the app absorbing a blip, a steady stream means the
share is struggling and the run is at risk. If a write does fail for good, the
message names the folder and says that a network mount is the likely cause.
Remote runs are no different in this respect: the analysis happens on the
cluster, but your own machine still reads the whole plate off the input folder
to upload it and writes every finished well back to the output folder. The
reliable setup on a flaky share is to keep both folders on a local disk for the
run and copy the results across afterwards.

Selecting a folder on such a share is quick whatever its size. Windows answers
"is this entry a file?" by opening the file, which over a network mount or a
cloud-synced folder (OneDrive, Dropbox) is a round trip for every image in the
plate, so a folder of several thousand images used to leave the Analyze pane
unresponsive for many minutes with no CPU load and no message — the classic
symptom being a window that stops repainting the moment you press *Browse…*.
All-Well now reads each folder once and takes the answers from that listing, so
the cost of picking a folder no longer grows with the number of images in it. If
you do still see a long pause, it is the folder's own listing that is slow, and
the fix is the same as above: work from a local copy.

---

## Review mode — exploring results

Review is where you explore an already-analyzed dataset. Open a results folder
with the **Open** button (or `Ctrl+O`, or launch with
`python allwell.py --data_dir <path>`); a finished Analyze run hands off here
automatically. The viewer accepts:

- A folder of per-well CSVs (flat). Each CSV may be plain (`.csv`) or gzipped
  (`.csv.gz`), and one folder can hold both: the pipeline gzips a well's CSV when
  the well finishes, and datasets analysed with older versions keep their plain
  CSVs. Nothing needs converting.
- A folder containing an `out/` subfolder of CSVs.
- A folder with both `in/` (source ZIPs) and `out/` (results).

Per-well image ZIPs (`<well>_out.zip`) are discovered on demand the first time
an image-using tab is opened. `pipeline_info.json` is re-read on every open, so
the viewer always tracks the schema + channel tokens the dataset was built with
— if you re-run the pipeline with different tokens, just re-open the folder.

### Opening a plate larger than memory

Review keeps the measurement rows of the wells it is using in memory, up to a
budget — a quarter of the computer's memory by default. Its other two
memories, the cells each view counts and decoded images, take a tenth each, so
the three together plan on under half the computer's memory. A plate that fits opens
exactly as it always has, every well held. A plate that does not — a full plate
of 300 MB well CSVs, about a million cells a well, needs around 19 GB — still
opens: Review reads wells until the budget is full, takes a short summary of
every other well (its timepoints, fields of view, columns and cell count), and
reads the rest from disk when a view asks for them, dropping the wells used least
recently to make room. The log says so the first time it happens, naming how many
wells are held and the budget.

What this means in use:

- **Every number is the same.** A well read back from disk carries everything
  you did to it — QC, gating, crop, manual exclusions, field and focus
  exclusions — because those are re-applied whenever a well is read.
- **The first open of a dataset is the slow one.** Each CSV is parsed once
  (about 4 seconds for a 1.1M-cell well) and kept beside it in a hidden
  `.aw_parquet` folder, with each well's summary; later opens read those instead
  (that well reads back in about a fifth of a second). A new version of All-Well
  that parses differently re-parses each well once. **A dataset on a drive
  All-Well cannot write to** — a read-only network share, or a
  Windows-formatted (NTFS) USB drive on a Mac, which macOS can only read — keeps
  these copies on your computer instead, in the `row-cache` folder inside the
  app's own folder (`~/.allwell` on macOS and Linux, `%LOCALAPPDATA%\allwell`
  on Windows), so only its first open is slow. The log drawer says once when
  that happens, and where the copies went. Reading a well needs about
  twice its size in memory while it is parsed, and about one and a half times
  while it is read back.
- **An open reads each well once.** After the wells that fit have been read,
  everything the open still needs from the rest — channel ranges, timepoints,
  Cell Gating's curves, the Home plate's markers, the gating pass if the dataset
  has saved gates — comes from narrow reads of only the columns involved, and
  the plots are drawn only when you look at them. On an 8-well plate of
  1.5-million-cell wells with saved gates and sample groups, an open made 165
  whole-well reads before this and makes 3.
- **Decimal values are read exactly.** Each number in a CSV is read as the
  closest value the computer can hold to what is written. Earlier versions were
  sometimes off by a tiny amount: up to about one part in a trillion
  (1e-12) for values below 0.001, and in the last digit or so for larger ones. A
  statistic or exported value may therefore differ from an earlier version's in
  its last few significant digits.
- **Plate-wide views read every well the first time**, then remember the few
  numbers they need per well until something changes them (a QC threshold, a
  gate, a crop). On a plate that does not fit, the first draw after such a change
  reads the plate from disk again. Those reads take only the columns the view
  plots and the ones the active filters use, so each is a fraction of a well and
  does not push other wells out of memory. The first draw reads up to four wells
  at a time.
- **Changing the fraction-on threshold reads nothing.** Review remembers, per
  well, the cells each view counts (about 10 MB for a 1.5-million-cell well), so
  moving the ThreshFracOn or count cutoff, or switching SD/SEM or FOV
  replicates, redraws from memory in about a second even on a plate that does
  not fit. A change to a gate, QC, the crop or a cell deletion still re-reads
  the wells, because it changes which cells count. That memory is capped at a
  tenth of the computer's RAM; set `ALLWELL_POPULATION_CACHE_MB` to change it.
- **Image Table and Segmentation read one field at a time.** Outlines, the
  threshold view, the exclusion overlay and the hover value read only the
  columns they need, select the field before doing any work, and remember the
  answer until an edit that changes which cells count, so a field drawn again
  (another channel, a LUT or zoom change, a new fraction-on threshold) reads
  nothing.
- **A multi-page image shows its first plane.** Until Z viewing exists, the
  image viewers show a stack's first plane, the same plane the pipeline
  measures, not an average of its planes.
- **Live counts say when they cover part of the plate.** QC's "flagged" count,
  the crop's status line and Cell Gating's "Included for analysis" are
  recalculated on every edit, so they count the wells in memory; when those are
  not all of them the line ends with "counted over N of M wells in memory".
- **The Scatter plot draws a sample above 100,000 cells, and says so.** When the
  selected wells hold more cells than that, the plot draws a sample of 100,000,
  in proportion per well or group, and the figure carries a note giving how many
  it drew of how many. Clicking a point still opens that cell. Gate percentages
  always count every cell, not the sample, and an exported CSV always holds every
  cell.
- **A plot that has to read wells from disk says so instead of freezing.** On a
  plate too large to keep in memory, the Distribution plot and Cell Gating's
  curves read the wells they need back from disk, which from a network share or
  a slow USB drive can take minutes. They do that in the background: the plot
  reads *Reading N wells from disk…* and Cell Gating's status line *Reading
  cells from N wells…* until the figure is drawn, and the window stays usable
  meanwhile. Change the selection while it reads and only the newest figure is
  drawn. A plate that fits in memory draws at once, as before.
- **The Distribution plot draws its curves from a sample above 200,000 values.**
  The counts in the legend and title, the histogram's bars and bin range, and the
  violin's median line still use every value; only the KDE and CDF curves and
  the violin's outline are drawn from the sample, and the figure says so. The
  exported CSV holds every value.
- **The bar chart's beeswarm, violin and histogram draw at most 5,000 cells per
  column.** A column with more cells draws a sample of 5,000 — a histogram's bars
  are binned from it — and the figure says which columns did; the fraction, the
  mean line and the median line still use every cell.
- **Where the cells behind those samples are kept.** The Scatter, Distribution
  and bar-chart views keep a large selection's cells in a compressed file in a
  folder in the app's own folder (`tmp/allwell-cellpool-…`; see
  [Freeing disk space](#freeing-disk-space) for where that is), removed when the
  view is redrawn or the app closes. A load stops before it would leave less than
  a tenth of the disk's free space, and a disk that fills anyway stops it too;
  either way the message names the folder and its free space — free some space
  on that disk (the storage button clears the app's own files) or select fewer
  wells. Folders left by an app that crashed are removed the next time a large
  selection is loaded, or from the storage button.
- **Cell Gating's distribution curves** are drawn through 2,000 of their points
  when a curve has more cells than that; every point drawn is on the full curve,
  and the figure says so.
- **The Cell Browser names how many cells matched.** It shows at most 5,000 cells
  — the first 5,000 in sort order — and its count now reads, for example,
  "Showing 50 / 5000 cells (the first 5,000 of 81,200 matching, in sort order)".
- **Multivariate** still holds the cells of every well you select, because its
  correlations, clusters and summaries are each over every cell. It reads only the
  columns it uses and leaves the other wells in memory alone, but selecting most
  of a very large plate there still asks for that many cells (about 64 bytes a
  cell at five features).
- **If one well alone does not fit**, Review first gives back every well it is
  holding and tries again; if that fails too, the error names the well, its size
  on disk and what was held, instead of a bare out-of-memory message.
- **Review gives memory back when the computer runs short.** Those budgets are
  shares of the computer's memory, not of what is free, so whenever Review takes
  in a well, a population or an image while less than about 15% of the
  computer's memory (at least 1 GB) is free — other programs, a large figure, an
  edit in progress — it also lets go of the ones it used least recently, by as
  much as the computer is short, though never below a quarter of each memory's
  budget (so a shortage that lasts all session does not leave it re-reading the
  whole plate for every plot). No number changes: what it let go of is read back,
  with everything re-applied, when it is next needed. It is slower, and the live
  counts may then say *counted over N of M wells in memory*. The log says how
  much it gave back. On a Mac, where free memory cannot be read cheaply, the
  budgets alone apply. Set `ALLWELL_MEMORY_FLOOR_MB` to choose how much to keep
  free (`0` turns this off).
- **A size-class edit applies to every well or to none.** Changing the size
  classes on Cell Gating rewrites the class of every cell in every well in
  memory, one well at a time. If the computer runs out of memory part-way, Review
  does not leave some wells under the old ranges and some under the new: it lets
  go of the wells in memory, reads each back under the new ranges when a plot
  next needs it, and
  says so on the status line and in a notice — *Out of memory while applying the
  size classes…*. Every plot then uses the ranges the panel shows.
- **A plot that could not be drawn says so.** If drawing a plot fails — most
  often because the computer ran out of memory — the plot is covered by a
  sentence saying it could not be drawn and why, instead of going on showing the
  picture from before, which would no longer match your settings. Change a
  setting or come back to the tab to try again; the sentence goes as soon as the
  plot is drawn.

The image pages that draw the edited outlines say it too, for the wells they show and no others: Segmentation at the end of its
status line, the Image Table at the end of its status line after Generate, and the Cell Browser after the "Showing n / m cells"
count. A page showing only unedited wells says nothing.

To change the budget, set the environment variable `ALLWELL_ROW_CACHE_MB` before
starting the app, for example `ALLWELL_ROW_CACHE_MB=8192 python allwell.py` for
8 GB. `python tests/perf/bench_large_plate.py --dir <folder> --wells 24` writes a
synthetic plate of large wells and reports the time and peak memory of opening
it and of one plate-wide plot, and how many times the open read each well;
`--gate` and `--groups` add a saved gate and two sample groups first.

### Home

The page Review opens on. It answers the four things you want to know before
doing anything else: what this plate is, whether the run that produced it
actually finished, what it was run with, and what you have already done to it.

**Before you open anything** it shows the same "Load a directory." prompt every
other page in Review shows when there is no dataset — with an **Open a
dataset** button on it, since this is the page the app starts on. Everywhere
else that prompt points you at the **Open** button at the top of the left rail
(⌘O); here the button on the placeholder does the same thing, so the sentence is
left off rather than sending you across the window to press the other one. There
is one folder picker behind both. Nothing else on the page is drawn until a
dataset is open, because there would be nothing in it to read.

**While a dataset is opening**, Home and every other page say *Opening*
followed by the dataset's name in place of their contents, with the button and the recent
datasets hidden, until the dataset has finished loading; then the page fills in.
If the folder turns out to hold nothing Review can load, the pages go back to
what they showed before.

**Under that button are the datasets you opened recently**, newest first, so
getting back to yesterday's plate does not mean navigating to it again. Clicking
one opens it exactly as the folder picker would. A dataset whose folder is not
reachable right now — an external drive that is not plugged in is the usual
reason — is still listed, greyed out, with the reason if you hover it; it comes
back by itself when the drive does. The list is kept per user on this machine,
not in any dataset folder, so copying a dataset to a colleague does not hand
them your history of other plates. A folder that opened but turned out to hold
no wells is not added.

Once a dataset is open the same list appears as a **Recent datasets** card at the
bottom of Overview, minus the one you are already in. It is also under the
dataset button at the top of the left rail: that button names the plate you are
in, and its menu now offers **Open…** followed by the last few you were in, which
is the shortest way to swap plates without going near a folder picker.

**Taking something off the list.** Hover a row on Overview's card — or on the
start-up placeholder — and an **✕** appears at its right end. Clicking it forgets
that dataset: it leaves the list here and stays gone at the next launch. Nothing
happens to the folder itself, and opening it again puts it back at the top. The
✕ works on a greyed-out row too, which is the row you are most likely to want
gone: a plate on a drive you will not be plugging in again.

**It reports; it does not measure.** Working out how much of each well's input
its output covers means opening an archive and reading a whole CSV for every
well — far too slow for a page you pass through constantly, and a cached answer
that quietly ages is worse than none. So the run records the answer when it ends
(see [What the pipeline writes](#what-the-pipeline-writes)) and this page reads
it. That has one consequence worth holding on to: **the page describes the
moment the run finished.** If you have repaired or edited the dataset by hand
since, the page still shows it as it was, which is why the date the record was
taken is on the masthead. A dataset with no record, or one whose check was
turned off or did not finish, says so once, in the notice at the top of the
page, and its **Check it now** hands off to
[Validate & Repair](#validate--repair-dataset), which re-reads the dataset as it
stands and records what it finds. Once there is a record, Health's *Check this
dataset now* does the same at any time. A dataset that has never been checked
fills this page in once you have run that tool on it, and the masthead then reads
*checked \<date\>* rather than *run finished \<date\>*, because the two describe
different moments.

What is on it:

- **The plate.** One dot per well, colored by what the run actually produced:
  complete (forest green), partial (amber, drawn as a dial whose darker part
  is how much of it landed), failures recorded (white), images with no
  measurements behind them (blue — the same color the Datasets tools use to
  flag an odd well), measurements whose output archive is gone (cyan), staged
  but never processed (warm grey). If the run
  ended early — you stopped or suspended it, the remote host lost its node or
  its connection to the app, or the pipeline crashed before it had been
  through every well — the grey
  wells are called *Not reached — run ended early* instead, because the run
  never got to them rather than skipping them; **Finish this run** processes
  them. (After Datasets → Validate rescans the folder, they go back to "staged,
  never processed": Validate cannot know how the run ended.) A nanowell
  well whose timepoints ran but could not be addressed (no central square found)
  is partial, not "never processed", and the health card lists it under
  *Nanowell timepoints not addressed* — and only there, not among the partial
  wells as well — with what to do about it. Each well named in that row is a
  link: clicking it opens **Nanowells → Array** on that well's first timepoint
  without an address, with **Set anchor** already on, so the next click on the
  central square sets the anchor. The well's tooltip on the plate counts its
  timepoints not addressed. The colors are chosen to stay
  distinguishable with color blindness, like the Analyze run plate's: under
  red/green color blindness complete reads as a dark khaki, partial as a
  yellow, failed stays white and the blues stay blue, so no two states merge.
  Where this plate and the Analyze plate show the same thing they use the same
  color — forest green for complete, warm grey for not yet processed, white
  for a well with a problem — and the blue and cyan are the ones the Datasets
  tools use for the same two conditions, so a color you have learnt once
  reads the same here. Unlike on the Analyze plate a failed well carries no
  `✕`: the only mark a well here carries is the `!` that says it needs a look
  (see *Cell Gating* below). A well the record says nothing about — because no completeness check has
  been run, or because it produced nothing at all — is left plain, uncolored:
  the legend beside the plate has a hollow swatch and a count for it, and the
  well's tooltip says which of the two it is. Every color on the plate has a
  legend row, and no two rows share one.
  Clicking a well selects it, the same selection every other page uses — it does
  not navigate, so you can pick several. Hovering one says what its numbers are.
  There is no All / Invert / Clear row here, unlike the plate in the rail: those
  act on what gets plotted, and nothing on this page plots.

  The cyan state is the one worth learning, because nothing about the numbers
  looks wrong: the well's measurements are whole, but the `<well>_out.zip` they
  were derived from is no longer on disk. The masks and corrected frames went
  with it, so those rows cannot be reviewed as images, re-gated or
  re-thresholded. It gets a color of its own rather than reading as complete
  precisely because a plate of them would otherwise summarise as a finished
  plate. Re-running that well restores it.
- **Notes.** The project notes, and the only place they are edited. Type and
  click away; it saves on its own. Whatever the numbers will not tell you in six months
  belongs here — which plate had the incubator alarm, which columns were
  re-plated, which channel bled.
- **The numbers.** Wells, timepoints, fields per well, shape features, and how
  much of the input the output covers, with the actual counts underneath rather
  than a bare percentage. A figure the page could not work out shows **—** and
  says why. It never shows a zero it did not measure: "nothing was recorded" and
  "the answer is none" are different, and a page that blurred them would be the
  exact problem this one exists to solve.
- **Health.** Only what needs attention. A dataset with nothing wrong says so in
  one line instead of listing zeros.
- **Run parameters.** What the run was told to do — segmentation method and its
  thresholds, the background method named in full and the flat-field mode,
  **the settings each of those used**, debris gating, where it ran and for how
  long. A threshold that came from the model's own defaults says so, rather
  than being shown as a number somebody chose. The settings shown are the ones
  that method actually reads: a radius for the morphological methods, the mesh
  ratio and sigma for `robust_mesh`, the small-structure cutoff for
  `fft_bandpass`, and the wells for an `empty_well` background or flat-field.
  Nothing else is listed, because a number beside a method that never consults
  it reads as though it had an effect. Where the nuclear and fluorescence
  channels were given different values, both are shown. A reference-well
  correction with no well named is flagged: nothing was measured, so the frames
  went through uncorrected, and the images look no different for it.
- **Your work here.** Groups, variables, saved selections, labelled wells,
  smFISH thresholds, ratios, notes — with what you have not started yet reading
  "None yet", because that is a real answer rather than a missing one. The four
  ways of saying something about a well each carry what they *do* beside the
  count — *Pools plots*, *Pools, colors, splits*, *Display only*, *Recall
  only* — so the block says which of your declarations are changing the numbers
  and which are only changing the labels.
- **Saved plots.** Thumbnails of the figures you have captured from this
  dataset, newest first. Click one to open it full size in
  [Saved Plots](#saved-plots) — you land on that plot's own card, not at the top
  of the gallery. Only the most recent are shown; the line above the strip says
  how many there are in total. Before you have saved anything the block says so
  and points at how to save one.

Above all of it, one line saying what most needs doing next, and a button that
does it. **That line asks about the plate, not about any one tab.** It suggests
naming your wells only when nothing on the plate names them — neither a typed
well label nor a variable you have filled in — and suggests replicate sets only
when there is no variable to pool by either, so a morning spent filling a dose
grid is never answered with an invitation to go and do it again somewhere else.
The counts in *Your work here* stay per tab, because each of them is the number
that tab itself shows you.

**When something is missing, that button finishes the run.** Failed wells,
partial wells, wells with images but no measurements, wells that were staged and
never processed — all of them open **Analyze** already set up to complete this
dataset: pointed at the project folder, configured from the run's own recorded
settings, with Run scope on *Fill in what's missing* so only the missing fields are processed, and
with the wells an incremental run would otherwise skip forever listed for a full
reprocess — and limited, through **Only these wells**, to the wells that need
work, so nothing already complete is touched. You do not have to remember what the original run was told to do; the
handoff carries it, and Analyze says on its dashboard what it just set up.

**While a dataset opens, the status bar says what it is doing.** It counts the
CSV files first. On a plate too large to hold in memory that count races ahead,
because only the first wells are read then; the work after it is named phase by
phase — restoring the saved analysis, restoring channels and gates, preparing
tabs, drawing plots — together with any well being read from disk and how far
through the plate that pass is (*reading well B03 (12 of 40)*), so a slow open is
visibly moving rather than stuck. *Loaded N well(s)* appears only when it has
finished. An open reads only what the page in front of you shows: a tab's own
lists and figures — Cell Gating's curves, the Distribution and Heat Map
timepoint menus — are read when you first open that tab.

**If the dataset has saved Cell Gating gates, the plots wait for them.** Opening
it starts a gating pass over every well; until that pass ends each plot shows
*Applying cell gating…* instead of a figure, and the status bar counts the wells
as they are gated. The plot you are looking at is then drawn once, with the gates
applied, rather than once before them and again after.

**Opening a dataset always brings you here first**, whichever page you were on
when you last quit. Everything else about that session is restored as before —
it is only arriving with a new dataset that starts on Home, since that is the
moment there is most to tell you. Restoring a saved plot from **Saved Plots**
does not come here: it takes you to the tab that plot came from.

#### Telling the app what your wells mean

The rest of Home's tabs are where you *declare* things, rather than read them:
which cells count, which wells are replicates of each other, what you varied
across the plate, what to call them, and what ratios to derive. **Import…**, on
Sample Map beside its layer tabs, brings in groups from a JSON file —
one saved with a group's **Export**, a `pipeline_info.json`, or an older
group-definitions file. When the dataset already has groups it asks whether to
**Add to current groups** (a name already in use gets a suffix) or **Replace
current groups**; with no groups yet they are simply added. A well can be in
only one group, so when adding would bring in wells that are already in a group
here — the usual case when the file came from a plate with the same layout —
a second question lists those wells and the group each is in, and offers
**Skip** (they stay in their current groups and the imported groups get only
the wells in no group; an imported group left with none is not added) or
**Move** (they go to the imported groups; a current group left with no wells is
removed). Cancel on either question leaves everything as it was, and so does an
import that brings in no group at all — every one left out by Skip, or none
readable: a warning says so and the current groups are untouched. Each imported
group keeps its color, whether it was hidden, and (unless a group here already
uses it) its identity, so plots saved
with that group hidden keep it hidden. It is the app's only groups import, and it is hidden on
the Variables layer, where there are no groups to import into. Everything on these tabs autosaves to the dataset folder as you
edit, so there is no Save button to look for; to discard definitions, use
**Reset analysis** under Dataset tools ([Starting over](#starting-over)), which
lets you pick exactly which kinds to drop.

The autosave waits until you have stopped editing for half a second, then writes
in the background, so it never blocks what you are doing — this matters most on
a network share, where writing the sidecar takes about a second and used to
freeze the window for that long after every pause. Keep editing; the writes
queue up in order and the last thing you did is the last thing written. Closing
the window or opening another dataset waits for that queue to finish first, so
nothing is lost on the way out. If a write cannot be made — a read-only folder,
a share that has gone away — the status line and a warning toast say which kind
of state it was, and that it is being held in memory only for the rest of the
session.

**Which one do I use?** There are four ways to say something about a well, and
each answers a different question. Nothing else in the app is a way of defining
wells, and none of these four is a substitute for another.

| | The question it answers | What it does |
|---|---|---|
| **Group** (Home → Sample Map → Replicates) | *Which wells are replicates of one condition?* | **Pools.** Every plot, the Statistics tab and Batch Export draw one bar, trace or row per group instead of per well. A group carries a color and a place in the plot order. |
| **Variable** (Home → Sample Map → Variables) | *What did you change across the plate?* | **Pools, colors, splits and names.** A named axis with ordered values — `Dose: 0, 0.1, 1, 10` — assigned per well. Pick one as **Group by** and the plots pool by it; as **Color by** or **Split by** and they ink or band by it. A numeric one can be a Response Curve's x axis. Filling variables also *names* the wells: a well with no label of its own is drawn as the values it holds — `HeLa · 10 µM` — instead of `A01`. |
| **Well label** (Home → Sample Map → Well Labels) | *What should this well be called on a figure?* | **Display only.** The label replaces the raw well token in legends, tick labels and exported names, and wins over the name a well's variables would otherwise give it. It pools nothing and changes no number. |
| **Saved selection** (the rail drawer under the plate map) | *Can I get these wells back later?* | **Nothing but recall.** It lights the same wells again in one click. It is not a group, it is not a replicate set, and loading one never edits a group's membership. |

The one worth knowing before you start painting: **a variable is not a group,
and it saves you most of the painting.** Two cell lines at six doses is twelve
conditions. With variables you name two axes once and the plots can group,
color and split by either; without them you would paint twelve group names by
hand.

#### Cell Gating

**Saved cells.** Below *Cell inclusion*, the **Saved cells** list holds every
set saved with **Lasso cells** — on a Spatial map or a Multivariate projection,
press Lasso cells and draw round the cells you want; they are saved as
"Cells 1", "Cells 2", …. Lasso cells is greyed while the plot draws no
individual cells (before you choose features, or on a correlation matrix), and
says so when you point at it. Each entry says how many cells it holds and where it
was drawn; one drawn on a UMAP or t-SNE sample says so ("drawn on 2,500
sampled cells of 61,000"), because cells the sample did not draw cannot be in
it. Select a set to rename it in the box below the list, or **Delete** it.
Saving a set changes no number anywhere. **Exclude from analysis** picks the one
set whose cells are left out of every plot, statistic and export; it shows in
the inclusion funnel as "Excluded saved cells" and in Segmentation's *Why
removed* in khaki. If a well is segmented again after a set was saved, the
set's cells in that well may now be other cells: the entry says "stale" and how
many cells it leaves out, and neither the Cell Browser nor the exclusion uses
them. Reset → *Saved cells* deletes every set.

**What it is.** The single place that decides which cells are *included* and
which count as *on* for fraction-on statistics — the gating layer every plot,
statistic, and export consumes.

The tab is laid out as the two questions it answers, in the order they are
applied, and each question offers the same two sources as a pair of radio
buttons — you pick one or the other, because choosing the scatter option
*replaces* the per-channel numbers rather than adding to them.

**Every change you make here shows a progress window.** Ticking a switch,
committing a bound or a threshold, changing the fields of view, switching to the
scatter gates or picking which gates to use, Auto-threshold and the optimizer each
re-apply the change across every loaded well, and that work now runs in the
background behind a small progress window: the bar moves as the wells are
done, the window keeps repainting, and nothing else on screen can be changed
until the window closes — so a second edit never starts against data the first is
halfway through rewriting. The plots and the counts on the tab update the
moment it closes. Auto-threshold and the optimizer offer **Cancel**, which stops
them without changing anything; the other changes have no Cancel, because
stopping one half-way would leave some wells under the new settings and the rest
under the old while the boxes showed the new. Leaving a box without changing
its value applies nothing and opens no window. The gate pickers work like the
**Fields of view** picker: tick and untick as many gates as you like, and the
choice applies once, when the menu closes.

- **Cell inclusion** — which cells count at all. The **QC debris gate** leads and is
  marked *always applied*: it composes with everything else on the tab. It reads
  as one row per measured quantity — Area, Solidity, Region area, Circularity —
  with its lower and upper bound in the `min` and `max` columns. Solidity has no
  upper bound and Region area no lower one, so those cells show an em-dash
  rather than an empty box you might think you were meant to fill in. A bound
  you type takes effect when you press Enter, click out of the box, or stop
  typing for a second — not as you type each digit — and one typed just before
  you close the window is saved with the dataset. Then
  choose the source of the inclusion decision —
  the per-channel **intensity minimum** (the `Include >` column below), or the
  rectangular gates drawn on the [Scatter Plot](#scatter-plot). Until you have
  drawn a gate there, the scatter option is greyed out and says so. The two are
  alternatives: while the scatter gates decide inclusion the intensity minimums
  are greyed out and nothing applies them — every plot, statistic and export
  uses the cells the **Included for analysis** line counts — and the values you
  typed are kept for when you switch back. A gate drawn
  on nanowell metrics (on the nanowell scatter, or on the "Nanowell ▸" axes)
  keeps every cell whose own nanowell lies inside it at that cell's timepoint.
  The nanowell values it reads count every cell the other gates keep, *before*
  the scatter gates: a nanowell's count is made of the cells the analysis
  includes, so reading it after the gate would let the gate change the count it
  is judging. A plot of the gated data therefore shows the left-out nanowells
  with fewer cells than the gate saw.

  **Size classes** sits under the debris gate on every dataset. It sorts cells
  into two size ranges you name — for example *T cells* and *DCs*, when no
  marker you imaged tells them apart. The
  [Segmentation view](#segmentation) then outlines each kept cell in its class's
  color: green for the first class, blue for the second, and the usual
  kept-cell outline for a cell in neither. On a nanowell dataset the rows are
  titled **Size classes, counted per nanowell**. There the classes are also
  counted per nanowell, and the cells on the Nanowells crops are colored the
  same way. Each row is a **label** you type and a **min** and
  **max** cell area in pixels, the same area the debris gate's Area row uses.
  Both ends count as inside the range, and a box left blank means no limit on
  that side. Beside each range is its size as a circle's diameter in µm at the
  run's pixel size, so you can check it against what you expect your cells to
  measure. Leave a gap between the ranges for sizes that could be either: a
  cell in neither range is counted as *unclassified*, never forced into one.
  The ranges may not overlap, both labels are needed (and may not contain
  `::`, which the ratio's name joins them with), and the line under the
  rows says what is missing until the rule is complete. Only the cells this tab
  keeps are classified, so the debris gate and every other filter apply first;
  the line says when the debris gate's own Area bounds cut into a range, and
  when the run imaged its timepoints at different pixel sizes, since a pixel
  range is then a different cell size at each. The ranges are drawn as shaded,
  labelled bands on the cell-area curve below. Changing them re-runs nothing
  and shows no progress window: they include or leave out no cell — unless a
  scatter gate is drawn on one of the size metrics, which is then applied again
  against the new counts, with its progress on the status bar. The
  [Nanowells page](#nanowells) then offers each class's count, the cells in
  neither, their ratio and the first class's share, each named with your labels.
  On any other dataset the title reads **Size classes, outlined in
  Segmentation** and the line under the rows says only that, since there are no
  nanowells to count in. To draw every plot from one class alone, pick it under
  the Plotting row's **Population** (see *Population — one size class, or every
  cell*); the line under the rows then says which class every plot is drawn
  from.

  **Exclude fields the run flagged** sits under the debris gate and works on
  whole fields of view rather than on single cells. While a run processes a
  plate it measures six things about every field it looks at — how sharply
  focused it is, how much of it is clipped at the sensor's maximum (the
  camera's own: a 12-bit camera saved as 16-bit files clips at 4,095, and that
  is where it is counted), how much contrast it has, how many nuclei it found, how large they are, and how bright
  the background is — and afterwards compares each field with the rest of the
  plate. The first three are compared plate-wide, within a timepoint, because a
  well-run plate should be uniform in them. The last three are compared only
  *within a well, across its own fields*: a compound that kills cells
  legitimately drops the nucleus count, and a plate-wide comparison would flag
  the wells where the experiment worked.

  The line under the checkbox says what the run found whether or not the box is
  ticked — the flags are reported by default and applied only if you ask. Tick
  it and every cell from a flagged field drops out of every plot, statistic and
  export, exactly like a cell the debris gate removed. Three things stop it:

  - a dataset analysed before this existed, which says so rather than reporting
    that nothing was flagged;
  - a plate only **partly** measured — a resumed or incremental run measures
    only the fields it re-processed, so a comparison against the plate would be
    drawn from a biased sample. Nothing is excluded, and the line says which
    wells are short. Re-run those wells with **Redo it** (Run scope) to complete it;
  - a well whose FOV labels do not identify its fields. The app can tell when a
    well's filenames did not decompose and every row arrived labelled field 1;
    a per-field verdict cannot be attached to such a well at all, so every row
    there is kept whatever the box is set to, and the line names the wells.

  **Exclude out-of-focus cells** sits beneath it and does the other half of the
  job: it removes individual *cells* whose own outlines read soft, rather than
  whole fields. That is what a focus gradient across one field looks like, or a
  tilted coverslip — a field whose overall focus is perfectly acceptable can
  still have a soft third, and no whole-field verdict can say so. The two
  controls are independent and neither replaces the other.

  It works off a number the run records for every cell: how far the intensity
  takes to travel from inside that nucleus to outside it, measured at the
  outline itself. Defocus is what widens that transition, and a width is a
  distance in pixels — brightness changes how *tall* the step is, not how wide,
  and the width does not depend on how big the nucleus is or how many are in
  the field. So the value means the same thing everywhere, and the cut you type
  is an **absolute** one rather than a comparison with the field's own average.
  That matters: a score relative to its own frame cannot see a frame that is
  uniformly soft, because every cell in it deviates from its neighbours by
  nothing.

  Measured across an eightyfold brightness range the value moves 3 %, across a
  14–28 px range of nucleus size 1 %, and as nuclei crowd together to touching
  2 %. **Two things do move it**, and they are worth knowing before you carry a
  cut from one plate to another. Chromatin texture reaches 14 %. And a
  *clipped* image reads sharper than it is — up to 45 % — because a nucleus
  whose middle is flat-topped genuinely does have a steeper edge, so a cut
  chosen on a well-exposed plate will be too aggressive on a saturated one.

  The threshold box beside the checkbox starts blank, or holds whatever the run
  recorded. **Nothing can fill it in for you**, and that is a measured
  conclusion rather than caution: the obvious automatic rule returns a number
  for a plate with nothing wrong with it and throws away two fifths of its good
  cells, and on a plate that is uniformly out of focus it does almost nothing
  at all. Where the number comes from instead is the
  **Distribution…** button beside the box, which plots every cell of the
  selected well — every field and every timepoint it holds — marks your current
  cut, and says live how many cells it keeps and how many it drops.
  **Image Browser ▸ Playground ▸ Focus distribution…** draws the same curve for
  the single frame in front of you, which is the one to use while you are
  tuning that frame's corrections. That one measures whichever channel is
  selected on the Playground, with the Playground's own correction settings —
  so if you are looking at a channel other than the nuclear stain, the figure
  says so in amber. The cut you type into Cell Gating applies to the nuclear
  channel the run measured, and the two can differ by a good deal, so a number
  read off another channel's curve is not one to carry across without
  checking. The figure also says when the dataset carries no focus column at
  all, since the curve will draw from the pixels either way and the number
  could not be applied without re-running the plate. The correction settings go
  into the figure's title, so a saved plot can be told from one measured
  differently. Find a value once for your microscope and
  magnification and it will carry between plates taken the same way, exposure
  permitting.
  Type it into **Analyze ▸ Measurements & filters ▸ Out of focus below** so future
  runs record it and this box opens ready. That field remembers what you last
  typed between sessions — it is the one setting on the Analyze form that does,
  because it describes your microscope rather than the plate in front of you.
  Opening a dataset that recorded its own cut still shows you that dataset's
  number, not your remembered one.

  It will not accept a value no cell could reach. The measurement has a ceiling
  of about 0.83 — the sharpest edge that can be represented at all — and a
  well-focused plate measures nearer 0.42, so a number above the ceiling would
  exclude every cell in the plate. Analyze refuses it rather than running and
  leaving you to find the empty result afterwards.

  If you type a threshold and then untick **Measure per-cell focus**, the form
  says so: that number is not recorded with the dataset while the measurement
  is off, and it would otherwise disappear along with the row it sat in.

  The box tracks what the run recorded. If you re-process the plate with a
  different threshold, this box picks the new one up — it only keeps a number
  of its own once you have typed one, and when you have, the line beneath says
  what the run recorded so the two are never in disagreement without your
  knowing. The plate on **Home ▸ Overview** repaints its quality markers as
  soon as the cut changes, so the two halves of that page cannot show you
  answers from different thresholds.

  **Exclude cells touching the image border** is the last switch in the
  section, and it is the same rule as MATLAB's `imclearborder`: any cell whose
  outline reaches the outermost row or column of its image is dropped. Such a
  cell is only partly in the picture, so its area, its intensity totals and its
  shape all describe the visible fragment rather than the whole cell — on a
  dense plate that is a band of systematically small, dim cells around the edge
  of every field. It is independent of the debris gate (you do not need to
  switch that on, or set any bound, for it to work). It is **on by default**,
  except for datasets analysed in nanowell mode, where it starts off: there an
  image is a tile of a lattice of wells, a tile's edge is not a well's edge,
  and the nanowell measurement already decides which well each cell belongs
  to. A plate made with **Merge Plates** from a nanowell dataset and an
  ordinary one starts with it on, because the ordinary plate's edge cells
  really are cut; untick it if you want the nanowell wells' tile-edge cells
  kept. Unticking or ticking it is remembered with the dataset like the rest of
  the panel, and a Gating reset returns it to that default. The
  line beneath it says how many of the cells being analysed touch the border,
  across the whole plate, and whether they are currently kept or excluded.

  **Exclude out-of-focus nanowells … rim below 75 (percent) of the well's sharpest
  rims** appears in place of the per-cell focus switch on a dataset analysed in
  nanowell mode (a nanowell run measures no per-cell focus, so that switch
  would have nothing to judge; a plate merged from a nanowell and an ordinary
  dataset shows both). Every nanowell run measures each nanowell's rim
  sharpness at every timepoint, and a nanowell whose rim is less sharp than this
  percentage of the sharpest tenth of its well's rims at that timepoint is out
  of focus there: its cells at that timepoint leave every tab — Plotting,
  Scatter, histograms, exports — and the Nanowells page draws that
  nanowell-timepoint as a gap. It needs no number from you and no re-run, so it
  is **on by default** for a nanowell dataset. The line beneath it says, across
  the whole plate, how many nanowell-timepoints were out of focus, how many
  cells that excludes, and how many nanowells it could not check (a rim that
  could not be fitted, or a well with too few rims at that timepoint). That
  line is counted in the background, so it reads *Checking each nanowell's rim
  focus across the plate…* for a moment after a dataset opens or the setting
  changes; the rest of the app is usable meanwhile. The
  Segmentation overlay's **Show why cells were removed** outlines those cells in pink as
  *nanowell rim out of focus*, and the inclusion funnel lists them as
  *Nanowell out of focus*. The same switch is mirrored as **Rim focus** on the
  Nanowells page.

  The analysis records border contact for every cell as it segments
  (`qc_touches_border` in the per-cell CSV: 1 = touches, 0 = whole). A dataset
  analysed before that column existed has nothing to filter on; the line says
  so — in amber if the box is ticked, because then nothing you asked for is
  happening. A plate only partly analysed since then (a run continued with
  **Fill in what's missing**, or some wells re-run) is checked only for the cells analysed
  after it: the line then says how many cells were checked out of how many,
  and that the rest are kept unjudged, again in amber when the box is ticked.
  Only a **Redo it** re-run (Run scope) records the column for the older cells — an ordinary
  re-run skips every well whose results already exist, and an incremental one
  with the same settings finds them up to date. In the Segmentation
  view's **Show why cells were removed** overlay these cells are outlined in magenta and
  labelled *touches the image border*, not as debris.

  **Fields of view** chooses which FOV numbers count. The button reads
  *All FOVs* until you change it; click it for a checklist of every field of
  view in the dataset, untick the ones you want left out, and close the menu.
  From then on only cells in the ticked fields are used — in every plot,
  statistic, fraction-on value and export, in every well — exactly as if the
  others had been removed by the debris gate. The button then names what is
  kept (*FOVs 1–3, 5*), and the line beneath it says how many of the dataset's
  fields are being used. The Cell Gating curves and the optimizer use the kept
  fields too, so a threshold is never set from a field you excluded — and the
  same holds for every other way a cell leaves the analysis apart from the
  intensity minimum and the scatter gates themselves: a cell you deleted by
  hand, a field excluded in QC triage or flagged by the run, a focus or border
  cut, an excluded saved set, the chosen size class. **All**
  in the menu puts every field back; **None** keeps no cells at all.

  The choice is saved with the dataset, beside your gates, and comes back when
  you reopen it; a saved plot remembers the selection it was drawn with.
  Fields are matched by number, so a field written `1`, `01` or `f1` is the same
  field; a label that holds more than one number, such as `r1c1`, is matched
  exactly, so `r1c1` and `r2c1` stay two fields. Opening the menu just to look
  and closing it changes nothing, and a field your selection names that this
  dataset does not have is kept when you edit the others. A well whose FOV labels cannot be trusted (see *Exclude fields the run
  flagged*, above) is not filtered — every field there still counts — and the
  line names it. In the Segmentation view's **Show why cells were removed** overlay these cells
  are outlined in pale lime and labelled *field not in the FOV selection*.

  The counts under the checkbox are about the cells that would otherwise be in
  your analysis — a cell the debris gate, the crop, your gates or your own
  deletion has already removed is not counted here, in either direction. That
  matters most on a plate with a lot of debris: the fragments the debris gate
  removes are largely the same ones whose outlines cannot be measured, so
  without this every well on such a plate would be marked for review about
  cells you had already filtered out. The count is across the whole plate,
  which the sentence says, while the plots you are looking at are scoped to
  your selection.

  Cells whose outlines could not be measured at all are **kept**, and the line
  under the checkbox says how many. An outline needs contrast across it and
  enough pixels either side, so a nucleus with no readable boundary profile has
  no value —
  and so does a cell in a badly defocused field, where segmentation itself
  starts to fail. Those are not the same as a cell measured and found soft, and
  the app never treats them alike.

  If a dataset was analysed before this existed it carries no focus column and
  says so. Re-run it with **Analyze ▸ Measurements & filters ▸ Measure per-cell focus**
  ticked — it is on by default — to get one.

  On the **Home** tab's plate map, a well that needs a look carries a `!` and a
  legend row. Three things put it there, and hovering the well says which: the
  run flagged one of its fields; the well's median focus is below your cut, so
  the whole well is soft rather than part of it; or too much of the well could
  not be measured at all. The end-of-run log and the Analyze tab's pre-flight
  line report the field-level measurement for the folder as a whole.

  **Area and Region area are not the same measurement**, and the difference is
  the reason both exist. **Area** is the size of the one cell — how many pixels
  that cell's own outline encloses. **Region area** is the size of the connected
  bright blob the cell is sitting in: the app takes every bright pixel, joins the
  ones that touch, and asks how big the resulting island is.

  They only differ when the segmenter has been fooled. It draws small, roughly
  round shapes, so it cannot represent one large lump of debris as a single
  object — it shatters the lump into many small "cells" instead. Each fragment
  then looks like a perfectly normal cell by size, which is exactly what an area
  gate cannot see through:

  ```
                        Area        Region area
    a real nucleus      253 px         253 px      ← sits alone
    one debris fragment  64 px         729 px      ← 9 of these share one blob
  ```

  No `max area` setting can remove that debris: each fragment (64 px) is
  *smaller* than the real nucleus (253 px), so any rule big enough to catch them
  deletes real cells first. A `max region area` of, say, 400 removes all nine
  fragments and keeps the nucleus, because it is judging the lump rather than the
  pieces. In one line: **Area is how big I am; Region area is how big the crowd
  I am standing in is.**

  The same reasoning is the caution. Cells that genuinely touch each other also
  form one crowd, so on a dense or confluent plate a tight `max region area` can
  start discarding real cells that happen to be packed together. Change it in
  steps and watch the QC line in the inclusion funnel below the table: if the
  number it removes jumps far beyond the amount of visible debris, the bound is
  catching neighbours rather than junk. Datasets processed before this
  measurement existed have no region area recorded, and the bound is ignored for
  them rather than excluding everything.

  The other two bounds are about shape, not size. **Solidity** is the cell's area
  divided by the area of a rubber band stretched round it, so low values mean
  ragged or fragmented outlines; there is no upper bound, because a perfectly
  smooth cell is not a defect. **Circularity** is 1.0 for a perfect circle and
  falls as an outline becomes jagged or elongated, and it is bounded on both
  sides — a maximum is useful when something in the image is *too* perfectly
  round to be a cell.
- **Fraction-on** — which of the included cells count as ON. Removes no cells. Choose
  the per-channel **ON cutoff**, or a scatter gate. The two questions have
  **independent** gate pickers, so you can include cells by one set of gates and
  compute fraction-on from a different set.

  This question has **two** cutoffs per channel, because the answer depends on
  what you are plotting. `ON > (ThreshFracOn)` is the brightness a cell must
  exceed, and applies when the selected Property is an intensity.
  `ON > (ThreshCountOn)` is the number of spots it must exceed, and applies when
  the Property is an smFISH Count. Every cutoff on this tab is read the way
  its header is written, strictly above: at an `Include >` of 50 a cell
  measuring exactly 50 is left out, and at an `ON >` of 50 it is not ON. They are separate values on purpose: one asks
  how *bright* a cell is, the other how many *spots* it holds, and the two live
  on scales that share no useful number. A channel with no spot-count column has
  no count cutoff to set, and shows an em-dash in that column.

  ThreshCountOn starts at **-1**, below the smallest tally a cell can have, so
  every cell counts as on — including cells carrying no spots at all, which are
  a real measurement and not missing data. Raise it to N to plot "the fraction
  of cells with more than N spots"; the mean, the fraction-on panel and the
  events panel all follow it.

Each question has **its own table** directly under it, with a row per
fluorescence channel and ratio metric. They are kept apart on purpose: the
numbers have the same shape but answer different questions — the inclusion floor
decides whether a cell is in the dataset at all, the ON cutoffs only decide how
the cells already in it are counted — and a single table serving both would need
a heading that names neither. The inclusion floor is always measured against
per-cell mean fluorescence intensity, whichever Property is selected elsewhere. A
readout channel's ON cutoff starts at 50; the nuclear (segmentation) channel
starts at 0, because an ON/OFF brightness cut has no meaning for the channel
nuclei are *found* with — every segmented cell is by construction a detection in
it, so a non-zero cut there only hides nuclei from the Image Table's
"> threshold" view. Whichever channel it is, a value you set yourself always wins
over the starting one.

Two helpers sit beside the fraction-on section:

- **Auto-threshold all channels** — an Otsu pass over per-cell + matched
  background pixels, to derive sensible ON cutoffs for every channel at once.
  Cells are sampled from the masks as you have edited them in the track editor,
  so a deleted or redrawn cell counts as it now stands.
- **Optimize ON cutoff…** — opens the optimizer in its own window (which you can
  leave open while you read the CDFs behind it). Pick two wells and a timepoint,
  and it applies the cutoff that best separates them, opening a validation graph
  so you can sanity-check the pick.

  **Well A is the positive arm.** The cutoff it looks for is the one that turns
  the most of Well A on while turning the least of Well B on, and those two are
  not interchangeable: if you pick them the other way round the window says so
  and applies nothing, rather than optimising backwards.

  **It will not buy a clean-looking result with a handful of cells.** The score
  behind each candidate cutoff is not the gap between the two wells but the gap
  that *survives its own error bars* at 95 % confidence. A cutoff far out in the
  tail, where 30 cells of Well A are on and none of Well B are, looks perfect and
  is measured on 30 cells, so it scores near nothing; a cutoff at the crossing,
  with 60,000 on against 5,000, scores highly. The status line reports both wells
  as counts over their totals for exactly this reason — `A01 3,084/5,000 ON
  (61.7%)` tells you what the number rests on in a way `61.7%` does not.

  **If no cutoff separates the two wells, it says so** instead of applying one.
  Two wells drawn from the same population have no threshold between them, and a
  confident-looking number there is worse than a refusal — check the wells are
  the ones you meant and that the assay worked.

  The remaining fields:

  - **Min / Max** bound the search. They autofill to the data's range when you
    change channel or well.
  - **Spec. weight** is what a cell counted ON in Well B costs relative to a cell
    missed in Well A. `1`, the default, weighs the two alike — the textbook
    choice. Raise it when Well B is a negative control and background-on in it
    would contaminate every other well's readout: on a badly overlapping pair,
    `1` left 0.70 % of Well B above the cutoff, `3` left 0.50 % and `10` left
    0.30 %, with Well A at 68.9 %, 68.6 % and 66.5 % of its cells in turn.
  - **Max points** is a ceiling, not a resolution. The scan already tries every
    cutoff the data can tell apart — one between each pair of neighbouring cell
    values — and this only caps that list on very large wells. You will rarely
    touch it.

  Independent Control / Baseline pickers let you optimize on a
  fold-change-adjusted fraction-on instead. Those adjusted fractions are no
  longer plain counts, so that mode keeps the older relative-gap score; the
  status line names which score produced the number.

Below the table is the readout:

- **The inclusion funnel** — each layer applied on top of the one above it, so
  you can see *which* layer removed what rather than only the final total:

  ```
  20,000 segmented cells
     Intensity gate: −1,240  →  18,760
     Deleted by hand: −35  →  18,725
     QC debris gate: −1,169  →  17,556
     Crop region: not applied
     Scatter gates: not applied
     Touching image border: not applied
  ```

  A layer reads "not applied" when it is not in play at all — which is different
  from a layer that ran and removed nothing, and is never shown as `−0`. Manual
  curation and the intensity gate share a line because they write the same
  underlying column and cannot be told apart after the fact.
- **A well whose verdict could not be recomputed is named.** If applying the QC
  gate, or a crop, to a particular well fails — a measurements column that is not
  numeric, most often — that well's verdict is dropped rather than left showing
  the previous settings' answer, which means every one of its cells then counts.
  That is the honest outcome but an invisible one, so a warning names the wells
  in a message and in a pop-up notice: the controls in front of you would
  otherwise say those wells are filtered when they are not. The crop's own
  "Crop region set…" line carries the warning along with it, so writing the
  outcome does not wipe it off the status line a moment later.
- **Included for analysis** — a live count under the gate controls, e.g.
  `Included for analysis: 12,345 / 20,000 cells  ·  1,204 failed QC`. The first
  number is the population every plot, statistic, and export actually uses, so
  it is the quickest way to confirm a gate did something; the total is every
  segmented object across all loaded wells (not just the selected ones the
  curves below show). The QC figure is a diagnostic alongside, not a separate
  slice — a cell can fail QC *and* be gated out. It updates as you edit
  thresholds, toggle the scatter-gate modes, or change the QC gate, and reads
  `updating…` while a pass is running. The ON cutoff deliberately does not move
  it: that cutoff decides which included cells count as *on*, not which cells
  count.

The fluorescence **CDFs** come next, directly under the numbers they explain, so
you can place a threshold and see where it falls without scrolling. They respect
the crop region and the QC gate.

**Optimal use** — set the QC gate first, auto-threshold to get baseline ON
cutoffs, then use the optimizer on the one channel that separates your
conditions.

#### Sample Map

One tab, one plate, and a switch across the top with three segments naming what
the plate is showing: **Replicates**, **Variables** or **Well Labels**. Only one
plate is on screen at a time, so the control in front of you is the control that
acts, and the line under the switch says what that layer is for.

Arriving on **Replicates** selects no group, so a click on the plate has no
consequence until you pick one — otherwise the first click would edit whichever
group was still active from your last visit.

Under the switch, one line says what your plots are **currently pooling by** —
*"Plots are grouped by Dose (6 values); your 4 groups are not pooling."* That is
the consequence of the **Group by** control on the plotting band, said on the
page where the groups and the variables are made, because picking a variable
there stops your groups pooling anything in every tab at once and the control
itself only says what it is set to. The same line appears beside that control.
When a variable is chosen but matches no wells, the line says so and names what
is being used instead, because that is what the plots actually drew.

The selection travels between **Variables** and **Well Labels**, because on both
it means the same thing — the wells you are about to act on — and it is also
what Cell Gating's CDFs and **Add prefix** read. It does **not** travel into
**Replicates**: there the plate is the current group's membership, and a drag on it
edits that group, so carrying a selection in would hand a group wells you never
put in it.

##### Replicates

Name a set of wells as replicates; every plot, the Statistics tab, and Batch
Export can then treat them as one condition. A group **is** exactly one
condition — its wells are its replicate set (no mixed sub-sets or solo wells
inside a group). Build one with **Add group** (a graphical plate picker —
rubber-band select, row/column headers), or let **Quick Replicates** chunk the
current selection into groups of a chosen size via the **Replicates per group**
spinbox (default 2), walking the wells along the Rows / Columns direction. On
the Replicates plate every well is tinted by its **group's** color, so all wells in
a group read as one condition and match the group's row swatch.

Every action on the groups sits in one row directly above the group list:
**Add group**, **Make replicates from variables** and **Clear all groups**.
While there are no groups the list names them.

**On a plotting tab, the plate shows your groups once you have any.** A click
on a well in a group shows or hides that whole group on every plot. A click on
a well in no group puts that one well on the plots by itself, beside the
groups and labelled with its own name; click it again to take it off. Both
reach Bar Plots, Line Graphs, Scatter and Distribution alike.

**Make replicates from variables.** If you have already recorded what you did
to each well on the **Variables** tab, the button above the group list turns
that into replicate groups: press **Make replicates from variables**, and wells
whose values are identical for every variable become replicates of one group,
named by those values (`HeLa · 10 µM`). Two wells with the same dose but
different cell lines are different conditions and land in different groups. A
well missing a value is grouped with the wells missing the same one, and the
group's name lists its wells (`HeLa (C01/C02)`) so it cannot be mistaken for a
fully described condition. The result replaces your current groups — you are
asked first — and the groups it makes are ordinary groups: rename, recolor, or
click wells in and out of them like any other. The status line says how many
groups were made, which of them hold only one well (no error bar can be drawn
for those), and which wells have no values at all and so are in no group. If the
plotting band's **Group by** is still set to a variable, the plots go on pooling
by that variable and the status line says so; set Group by back to *Wells /
groups* to plot the new groups.

**Once you have filled in Variables, new groups are named after them.** A group
whose wells all hold `HeLa` and `10 µM` is created as `HeLa · 10 µM`, whether it
came from **Quick Replicates** or from **Add group**, instead of the placeholder
each of those used to give it — `A01/A02` from Quick Replicates, `Rep 3` from
**Add group**. In the
**Add group** dialog the name box fills in as you pick the wells, and stops doing so
the moment you type a name of your own. Two groups that would end up with the
same name — four replicates of one dose split into two groups, say — each carry
their wells after it (`1 µM (A01/A02)`), so you can tell them apart.

Where the variables cannot answer, the wells stay in the name. A group whose
wells hold two different doses is named for what they *do* agree on plus the
wells themselves (`HeLa (A01/A03)`), because a group spanning two doses must not
read like one that is only ever `HeLa`; and a group on a plate with no variables
filled in keeps the placeholder it always had — `A01/A02` from Quick
Replicates, `Rep 3` from **Add**. A variable you have created
but not yet filled in anywhere is not counted against a group — it is something
you have not done to the plate, not something that makes this group ambiguous,
and marking every group at once would say nothing.

Nothing here guesses: a well you have not annotated is never given a
neighbour's value.

**The name is a snapshot, not a live readout.** It is worked out once, when the
group is made. Renaming a value afterwards, or moving a well to a different one,
leaves the group called what it was called — the same as any name you type
yourself. Rename a group by double-clicking it in the list; and if you want the
current answer rather than the stored one, the **By group** list under the
Variables plate rolls every group up live and says `—mixed—` where its wells
disagree.

**Editing a group on a partly-loaded plate keeps the wells you cannot see.** If
you opened a folder that holds only some of the plate's wells, the picker can
only paint those — but the group's other members are still part of it. Adding
or removing a well changes only what you clicked; the members the plate cannot
show stay in the group.

##### Variables

A **variable** is anything you varied: cell line, dose, the timepoint you
treated at. You name it, list its values in order, and then fill those values
onto the wells.

It is not a group, and that is the point of having it. Two cell lines at six
doses is twelve conditions; without variables you would paint twelve group names
by hand to plot them apart. With them you say "Cell line: HeLa, U2OS" and
"Dose: 0, 0.1, 0.3, 1, 3, 10" once, and the plots can group, color and split by
either.

On a plate with no variables yet, the page is a single panel where the plate will go — what a variable buys you, and a **Add variable** button. Nothing else is drawn, because there is nothing yet to draw it about.

On **Home → Sample Map → Variables** the page is a plate with the definition beside it. The
strip across the top always says which variable the plate is showing, and which
one is drawn on top of it, because one click in the list on the left decides four
things at once: what the form below it is editing, what the value buttons assign,
what color the wells are, and what a fill rewrites. Under that strip is one line
that says what just happened — what a fill changed, what an edit was refused for
— and an **Undo** button that puts the variables back the way they were before
your last change.

**Defining one.** **Add variable** adds one and puts the cursor in the name field.
Pick its type, and type its values into the box under the list — commas work, so
`0, 0.1, 0.3, 1, 3, 10` adds six in one go. If you type a value it already has,
it says so rather than quietly clearing the box. Double-click a value to correct
it: that is a rename, so every well already holding it follows, and fixing `1uM`
to `1 µM` after you have filled the plate costs nothing. The arrows beside the
list set the order, which is the order a fill walks and the direction a dose axis
runs, so it is worth getting right — each row carries the color its wells will
take, so you can watch a reorder change the plate.

**No color means two things at once.** Every value on the plate gets its
own ink, across variables and not just within one — the second variable's
values carry on from where the first one's left off, rather than both
starting at the same blue. Previously `HeLa` and `0 µM` could be the same
color, one in the chip row and the other on the plate a click later. The
price of that is worth knowing: adding or removing a value on one variable
shifts the colors of every variable below it in the list. Nothing about
your data changes, and you see it happen.

**Text or Number.** Number is what lets a variable be a plot's x axis, and it is
the only type that takes a unit. You can switch at any time and your values are
re-read, not retyped. A value that is not a number — a `vehicle` row in a dose
series — is kept, and the tab tells you which ones they are: they still group and
color, they just have no place on a numeric axis.

**Am I finished?** Every variable in the list carries how much of the plate it
annotates — `88/96`, or `96/96 ✓` when it is done. That is the number to aim for,
because a plot grouped by a variable leaves out any group containing a well with
no value, and says how many on the figure. The wells that are short are **ringed**
on the plate, and the **unassigned (8)** link under it selects exactly those eight
so you can fix them in one go.

**Selecting wells.** Drag a box on the plate, or click a row letter or column
number. The wells you pick get a white rim — even the ones that already have a
color — and the line under the plate says how many you have and what they
currently hold: *4 wells selected — 3 hold 1 µM, 1 holds 10 µM*. Beside it are
four shortcuts: **all** (the wells this dataset has, not always ninety-six),
**none**, **unassigned**, and **same value**, which grows your selection to every
well holding what you have already picked. That last one is how you fix four
wells that got the wrong dose: click one of them, press **same value**, and the
rest are found for you.

**Assigning.** Pick wells, then click one of the value buttons under
*Set the selected wells to*. **No value** unassigns them, putting them back to
ringed and uncounted.

**Filling the plate.** Under the buttons is a sentence:
*Give each **[row or column]** the next Dose, **[N]** rows per value.* Six doses
down the columns two columns per value fills a 12-column plate; two cell lines
across the rows four rows per value fills the eight rows. Any block design is one
click. **N counts rows or columns**, whichever you picked, and the sentence says
so.

The line under it says what the fill will do before you press it — how many wells
it covers and how many existing values it will replace. If you have wells
selected it fills only those, and says so. **Preview** paints the result on the
plate without saving it; click anywhere to put the plate back. **Apply fill**
does it and reports how many wells changed — including when the answer is none,
so re-running a fill to check it took does not look like a broken button. If it
was not what you wanted, **Undo**.

A well the dataset does not have costs only itself: the wells either side of a
gap keep the value their row or column carries, so a plate missing one
acquisition is still the block design you asked for, minus that well.

**Seeing two variables at once.** *Also show* draws a second variable on top of
the first as a short mark, with a key under it. When every value starts with a
different letter you get initials — `H` and `U` for HeLa and U2OS, which need no
key at all. When they do not, every value is numbered instead, so a mark is
always either a real initial or visibly a code, and never something you could
read as a value it is not.

Hovering a well gives you the whole row: `A01 — shCtrl · Cell line: HeLa ·
Dose: 1 µM`. A variable the well has no value for shows as `Dose: —` rather than
being left out, so you can tell "nothing was assigned" from "there is no such
variable".

**By group.** If you have replicate groups defined, a list under the plate shows
what each one resolves to. A group whose wells all agree shows that value. One
whose wells disagree reads *—mixed—*. One containing even a single well with no
value reads *no value*, and names the wells that are short. **Select a row and
press Select wells under the list — or double-click the row — to select that
group's wells on the plate.**

That last case is the one to know about. Wells are never given a value they were
not assigned: if you add a well to a group after filling, it stays unassigned and
the group stops having a value. Nothing is inherited from its neighbours and
nothing is guessed from the majority, because a bar built that way would carry a
dose those wells were never given and would look exactly like a correct one.
Assign the well, and the group resolves again.

**Plotting by a variable.** Once a variable is defined, a **Group by** control
appears in the band at the top of the plotting pages, next to Channel and
Property. Set it to `Dose` and every plot — bars, lines, statistics, heat map,
the exports — draws one member per dose instead of one per replicate group. You
do not need to have defined any groups at all.

It applies everywhere at once, deliberately: a Bar tab grouped by dose beside a
Statistics tab still grouped by your replicate sets would be two descriptions of
one plate with nothing saying which you were looking at.

Wells with no value for that variable are not plotted, and the figure's own
title says how many and which — on the figure rather than the status line, so a
saved copy carries it and so the sentence goes away the moment you fix it. If
nothing at all is assigned, the plots fall back to your own groups rather than
going blank; the Variables tab is where you fix that, and the note on the figure
says that is what happened rather than claiming wells are missing.

If you have not defined any replicate groups, grouping by a variable also
sets aside the wells you had selected: every loaded well holding a value is
pooled, so one well selected can be four drawn. That is what "group the plate by this
variable" has to mean, and the note on the figure counts the wells it brought in
so it is not a silent change to every number on screen.

**Clicking a well on the plate shows or hides its value.** While the plots are
grouped by a variable, the plate on a plotting tab is colored by value, and a
click on a well hides that well's whole value from every plot — click any well
holding it to bring it back. Clicking a row or column header hides or shows
every value on that line, and the plate's corner shows or hides them all. Your
own replicate groups are not touched: they are not what the plots are drawing.
Hiding every value leaves the plots empty rather than going back to your
groups. A well with no value is not plotted at all under the grouping, so a
click on it changes nothing and the status line says why. Changing Group by
shows every value again.

Group by, Color by, Split by and Then by are cleared when you open a different
dataset.
They name that plate's variables, and the next plate's are different ones.

**Color by and Split by**, on the band's **Color & split** page beside it, use a
*second* variable to say how the bars look rather than what they are. Neither
moves a single number: with two cell lines at six doses, set **Group by** to
`Dose` and **Color by** to `Cell line` and you get the same twelve bars in two
colors, with a legend naming the two lines. **Split by** the same variable and
those bars are laid out in two labelled bands instead of one run; each of the
bar figure's panels — the mean, the fraction and the events — names the bands
above it, so any panel can be read on its own.

Because they only decorate, nothing is dropped: a group whose wells hold two
different values gets its own ink and its own band called `—mixed—`, and one
containing a well you have not filled in yet gets `no value`. Those are
different mistakes with different fixes, so they are never the same color.

The bar tab already uses bands for timepoints and for wells, so if **Split by**
replaces a layout you had, it says so on the figure — and the header it took
away moves onto each bar's own label rather than disappearing. With several
timepoints selected every bar reads `<sample> <timepoint>` (`CTRL 24 h`)
inside its variable band, whether you had grouped by well or by timepoint.

**Then by** adds a second level of bands *inside* each Split-by band. Split by
`Cell line` and then by `Dose`, and each cell line's band is divided into one
sub-band per dose, in the order you gave the doses: the cell lines are named on
a row above the doses, and a wider gap separates two cell lines than two doses
within one. Then by is greyed out until Split by holds a variable, and clearing
Split by clears it too — bands inside nothing would just be bands. It never
offers the variable Split by is using, since sub-bands by the same variable
would only repeat the band names. Batch Export draws both header rows too, over every
panel, with each panel's title moved up to clear them. Like the
first split, it moves no number and drops no bar.

**Batch Export draws them the same way.** A plate exported group by group gets
the same inks and the same bands as the tab on screen, so a figure you check
once is the figure that lands in the folder.

**Filling a variable also names the wells.** A well you have not given a label
of its own is drawn as the values it holds — `HeLa · 10 µM` rather than `A01` —
on every tick label, in every legend, on the Image Table's captions and in the
`well_name` column of every CSV you export. Two wells holding the same values
read the same, because they are replicates of one condition; pool them into a
group, or with **Group by**, and the figure draws one of them. A well that one
variable names and another does not carries the well it came from —
`HeLa (A01)` — so a dose you have not filled in yet cannot be mistaken for a
dose of nothing. Type a label on **Well Labels** for any well you want called
something else.

Variables are saved with the dataset, alongside your groups and well labels.
**Reset analysis** clears them under their own heading, separately from sample
definitions, so redoing your groups does not cost you a plate of doses.

##### Well Labels

Give a **well** a human-readable name; it shows in every plot legend instead of
the raw well token — or instead of the name the well's own variables would give
it, since a label typed here is the one you asked for by hand and wins. A label pools nothing and changes no number — it is display
only, and it names wells rather than groups: a group is renamed on the Replicates
tab by typing over its name there. A label set here is what every legend names,
[Line Graphs](#line-graphs)' included — where the on-screen legend stops after
twelve traces and says how many it left out. **Add prefix** and **Add suffix**
apply to the
wells currently selected on the plate beside the tab.

**One place a label does reach a group.** When a group's name looks
auto-generated — `1`, `Rep 2`, `Group 3` — figures label it with its member
wells instead, so that an axis does not read `1, 2, 3`; and those wells are
named the way any well is — by their labels, or by the variables they hold. That means a label typed here can become a group's
identity on every figure. The Replicates page says so when it applies, naming each
group and what a figure will call it, and typing a real name over the group's
stops the substitution.

Labels are stored with the dataset, and editing one on a load that holds only
part of the plate leaves the rest of the plate's labels alone. Clearing a label
on a well that *is* loaded still deletes it, and
[Starting over](#starting-over) → **Sample definitions** still clears every
label on the plate, loaded or not.

#### Ratios

Define a ratio channel (e.g. `GFP/MCHERRY`) computed at read time as
*numerator / max(denominator, ε)*; it appears as a virtual channel in the
channel selector everywhere. **ε** is the floor the denominator is clamped to
before dividing rather than a constant added to it, which matters on
background-subtracted channels: those read slightly negative for some cells,
and adding ε there flips the divisor's sign and produces an arbitrarily large
ratio, while clamping keeps it positive. A cell whose denominator reads 0
yields `NaN` and drops out at ε = 0, or survives with the ratio biased toward 0
at a small positive ε. **Apply** commits the table and persists it with the
dataset.

#### Pipeline Info

Read the schema + channel tokens + FOVs + timepoints the dataset was built with.
It is read-only — it reports what the run recorded, not something you set here.

The **Acquisition** section ends with the Z rows. Each reads *not recorded* where the run's files do not say; a
dataset written before the Z handling existed reads *not recorded* on every one, and a row never reads 1 for a value
nobody recorded.

- **Z planes**: how many planes each image of the run held. For a dataset whose stacks were collapsed when it was
  converted, the number of planes it was acquired with.
- **Measured on**: what the run measured, in the same one line Home's *Run parameters* card shows. *Max projection*,
  *Mean projection* or *Best-focus plane* (each field's own sharpest plane), followed by the planes it was narrowed to
  when the run used a range or every nth plane (*Max projection · planes 3 to 9, every 2nd*); *One plane (plane 6)* for a
  run given one plane (the number you read, counting from 1). *Plane 1 (earlier version)* is a run made before there was a choice, which measured plane 1 of each stack and
  ignored the rest (also what a folder reads when every well in it was kept that way, whatever the rest of its record
  says); the run log says so, one warning per well (for example *Well C01: 2 images hold 3 Z-planes each;
  this run measured plane 1 of each and ignored the rest.*). *max projection at import (11 planes)* is a dataset
  whose stacks were collapsed when it was converted, so the run saw one plane per image.
- **Z step**: the distance between planes, such as *0.5 µm*, as the run recorded it; a run that recorded none reads
  *not recorded*, followed by the reason when the dataset's acquisition record gives one: *Not recorded (the source
  states no Z step)* for a source that never stated a spacing, *Not recorded (the tiles do not all state the same Z
  step)* when its tiles disagreed, *Not recorded (the merged plates do not state one Z step)* for plates merged with
  different steps, or a pick of planes that are not evenly spaced. A dataset whose stacks were max-projected at import
  states no reason, since one plane is stored and no spacing is owed, and reads plain *not recorded*.
- **Nanowells located on**: *each tile's best-focus phase plane*, shown only for a nanowell run that located its
  wells that way. A folder located before the rule was recorded shows no such row.

A plate of single-plane images has no Z block, so its rows read *not recorded*.

#### QC Triage

Every problem the dataset's own records know about, one row each, so you do
not have to read Validate & Repair, the Cell Gating panel, the Segmentation
overlay and the `errors/` folder separately. The columns are **Stage**
(*processing* — something went wrong running the pipeline — or *acquisition* —
the run measured a field as unlike the rest of the plate), **Well**, **Field**,
**Time**, **Problem**, and **Decision**. The line above the table counts how
many findings there are and how many are still open.

It reports the dataset's existing records and measures nothing new: the
completeness record the run writes at its end (wells with missing or failed
field groups, missing measurements, measurements with no output archive, wells
never processed, wells the check could not read, folder-level findings), each
nanowell timepoint the run located but could not address — with the reason its
grid record gives, such as *No accepted fiducial, array centre, or plate-rigid
prediction* — the failure records in `errors/` that still stand (each says
whether the latest run wrote it or an earlier one did; a record from before
its well was last processed whole is not listed, and a run that finishes a well
whole moves that well's old records to `errors/superseded/`), the run's
field-quality flags, and each field of a **Best focus** Z-stack run whose sharpest plane was the first or last plane
measured (*Best focus on the last plane (11 of 11). The stack may have missed focus.*, or, when a Z range or stride was set, *Best focus on the last plane measured (9 of 11). Focus may lie outside planes 3 to 9; try a wider range.*; when a plane stride skipped planes after it, *Focus may lie on planes skipped after it; try a smaller plane stride.*). When one of those cannot answer — no completeness record,
a check that was turned off, a plate too partly measured to score — that is a
row too, so an empty table really does mean nothing is known to be wrong. The
completeness record names only the first few missing field groups per well; the
rest appear as one row saying how many more there are. A field you excluded
keeps its row even after the run stops flagging it — the exclusion still
removes its cells, so it stays where you can see it and **Reopen** it.

What you can do depends on the row:

- **Re-run wells…** (processing rows) opens Analyze set up to re-segment just
  the selected wells from scratch — *Only these wells* and *Force these wells*
  both filled in, without switching *If a well already has output* to *Fill in
  what's missing* — and leaves every other well alone. This works for a
  nanowell plate on a remote host too, even if that choice is still set from
  an earlier run. Nothing runs until you
  press **Run** there. Re-running replaces those wells' results; it cannot be
  undone.
- **Exclude field…** (acquisition rows) asks why, then leaves that field out of
  every plot, statistic and export. The reason is shown in the Decision column,
  the Segmentation overlay outlines the field's cells in white, and **Reopen**
  puts the field back. A field in a well whose filenames do not identify its
  fields cannot be excluded; the Decision column says so.
- A **best-focus end-plane** row means the sharpest plane of that field's stack
  was at the edge of the planes measured, so the true focus may lie outside
  them. Either re-acquire the field with a taller stack, or re-run with a wider
  **Z range** in Analyze; if the field is simply unusable, **Exclude field…**.
  The run's end-of-run summary and Analyze's pre-flight line carry the same
  count (*7 of 96 fields focused on an end plane.*).
- **Set anchor…** (a nanowell timepoint left *unaddressed*) opens **Nanowells →
  Array** on that well and timepoint with **Set anchor** on: click the central
  square there, then re-run the well (the row's **Re-run wells…**, or **Re-run
  anchored wells…** on the Nanowells page). Double-clicking the row does the
  same. A timepoint not addressed for another reason (a refused orientation, no
  lattice found) says so and does not offer it, because an anchor set by hand
  cannot change those.
- **Accept** marks a finding as seen and acceptable; **Reopen** undoes it.
- **Open in Segmentation** shows the row's field in Image Browser.

Exclusions and accepted findings are saved with the dataset, are cleared by
**Reset analysis → Curation**, and are recorded in the dataset's history
(`provenance.jsonl`). Re-running a single field rather than a whole well is not
offered yet.

### The Review window at a glance

```
┌─────────────────────────────────────────────────────────────────┐
│ All-Well v…  [Review|Analyze|Datasets] ‹ ›   ◫ ↻ ⛶ ⌂ ⛁ ≡● ▯ i  │  ← title bar
├──────────────┬╭─────────────────────────────────────────────────╮
│ 📁 my_run  ▾ ││ Bar Plots  Line Graphs  Scatter  …               │  ← page tabs
│   12 wells   ││ Channel  Property                                │
│  ⊙ Plotting  ││ [GFP ▾] [Mean ▾]  Data·Appearance·Detail·Share   │  ← controls
│   …          ││  ┌────────────────────────────────────────────┐  │
│   …          │  │                                            │  │
│   …          │  │            (plot canvas)                   │  │
│   …          │  └────────────────────────────────────────────┘  │
│              │                                                  │
│              │                                                  │
│              │                                                  │
│ ┌──────────┐ │                                                  │
│ │  Plate   │ │                                                  │
│ │  8×12    │ │                                                  │
│ │  picker  │ │                                                  │
│ └──────────┘ │                                                  │
│ Select all   │                                                  │
│ Select none  │                                                  │
├──────────────┴──────────────────────────────────────────────────┤
│ ● Ready.                       ⌘O Open  ⌘E Export  ⌘W Close     │  ← status bar
└─────────────────────────────────────────────────────────────────┘
```
**Getting around the window.**

- **Title bar** — one row carrying everything that steers the window: the app
  name and the version; the `[Review | Analyze | Datasets]` switch and the
  **‹ ›** history arrows beside it; and at the far right Refresh (re-read the
  folder) and the presentation toggle (flip every plot Screen ↔ Publication),
  which act on the loaded dataset and so appear in Review only. The commands
  about the dataset itself — copy analysis, reveal its folder, storage, and the
  two resets — are **Dataset tools**, the last group of the dataset menu at the
  head of the left panel (the button that names the open dataset); the resets
  are described under [Starting over](#starting-over) and storage under
  [Freeing disk space](#freeing-disk-space). The **`i`** Help drawer button sits
  at the title bar's right end in all three modes. Help stays in that
  same spot in every mode, because the manual it
  opens documents all three; `Ctrl+/` opens it too. Opening it from a Datasets
  tool lands on that tool's section of the manual, and from Analyze on the form
  section you have scrolled to. A build that ships a reduced feature set trims
  the manual to match, so the drawer describes only what that build has; if the
  trim cannot be applied it says so at the top of the manual rather than
  quietly showing you the full one.
- **Section rail** — the left navigator lists every centre tab (Plotting, etc.)
  under the dataset control at its head: **Home** first, then four groups —
  **Analysis** (Plotting, Statistics, Multivariate, Spatial: methods that work
  on any plate), **Assays** (Nanowells, smFISH: pages that need that kind of
  input data, and say so when a dataset has none), **Inspect** (Image Browser,
  Review CSV: the images and per-cell rows behind a number) and **Output**
  (Saved Plots, Batch Export). Tabs that own sub-tabs (e.g. Plotting) show them
  as the first row of the page itself. `Ctrl+B` collapses the rail, as does the
  small button floating on the rail's right edge — it stays put when the rail
  hides, so it is also how you bring the rail back. The dataset button at the
  rail's head names the open dataset on its first line and says how many wells
  it holds on the second.
- **Plate map, selection footer and Saved selections** — directly under the
  section list, in that order: the plate, a line with the selection count and
  **All** / **None** (quiet buttons), then the Saved selections drawer. The well selection they
  drive is what every tab plots (see below).
- **Controls band** — the row directly above the plot canvas: what is shown on
  the left (channel, property, timepoint, threshold, and buttons such as
  *Fold change* that read a choice and open its options), each with its name
  above it, and on the
  right the same group on every page: **Data | Appearance | Detail | Share**.
- **Inspector** — the column that opens at the right of the page when you press
  **Data**, **Appearance** or **Detail**, or one of the band's `›` buttons. Everything that
  changes what the page shows is in it, on one of its tabs; see
  [The inspector](#the-inspector) below.
- **Status bar** — a live status dot on the left, keyboard-shortcut chips on
  the right.
- **Back and Forward** — **‹** and **›** in the title bar, just right of the
  Review · Analyze · Datasets switch (or `Ctrl+←` / `Ctrl+→`) step back and forward through the
  places you have been, like a browser's: each section, each page tab within it
  (Bar Plots, Line Graphs, …), and each switch between Review, Analyze and
  Datasets is a step. Going somewhere new after stepping back forgets the way
  forward. A button is greyed out when there is nowhere to go that way.

### Controls shared by every tab

These affordances are global — set them once and every tab honours them.

#### Typing a number

A number you type into a box — bins, a cluster count, a moving-average
window, ε, an axis limit — takes effect when you press **Enter**, click into
another box, or stop typing for a second — not as you type each digit. Typing
`200` redraws once, at 200, rather than at 2, then 20, then 200. Clicking a plot
or a tab after typing is fine: the number applies a second after your last
keystroke either way. Until it applies, the number is shown in *italics*; it
turns upright once it is in force — so if you pause mid-number, the upright text
is what was applied. The box's up/down arrows and the mouse
wheel still apply each step straight away.

Each box takes a range of numbers. Type one outside it — 96 in a box that takes
1 to 95 — and the box goes back to the number in force when you press Enter,
click elsewhere or stop typing. The **Rim focus** boxes (on the Nanowells page
and in Cell Gating) also say so on the status line and on their own row: which
percentages they take, and that yours was not applied. A number on its way to
one the box takes — the 4 of 45 — waits for the next digit.

#### Channel selector

The single channel dropdown at the top of every plotting sub-tab is shared
across the whole window — picking a different channel re-renders every
plot, every axis label, every threshold range, and every export against
the new channel. Ratio channels (e.g. `GFP/MCHERRY`) defined under the
Home → Ratios editor appear here as virtual channels.

#### Population — one size class, or every cell

Once two size classes are set on [Home → Cell Gating](#cell-gating) (for
example *T cells* and *DCs*), the Plotting row offers **Population**: *All
cells*, *T cells only* or *DCs only*. Picking a class restricts the whole
analysis to it. Every cell plot, every statistic, the cell counts, the Fraction
and Events above threshold, every fold change, and every export are then of that
class alone. Comparing a count or a fold change between the classes is a matter
of switching here. A cell is in a class when its area falls in the class's
range — the same area the debris gate reads. Cells in neither range belong to
neither population. A cell with no recorded area cannot be shown to be in a
class, so it is left out too.

Every cell figure says which population it was drawn from, in a line at its
foot, for example *Population: T cells only (80–250 px; DCs and cells in neither
class left out)*. The line is kept in a saved or exported copy of the figure. If
a selected well's table has no cell-area column, the line names those wells,
because none of their cells could be classed. Spatial and Multivariate figures
carry the same line. On the Statistics page it sits under the *Replicates*
line, because the tests there are run on the same cells. The choice is saved with the
dataset. It runs the same way as a Cell Gating edit, behind a progress window.
Changing a class's range while that class is picked moves cells in or out of
every number the same way. In the Segmentation view's **Show why cells were removed** overlay,
the cells left out are outlined in turquoise as *not in the chosen size class*.
The Cell Gating funnel lists them as *Outside the chosen size class*.

**Each class's share.** While both classes are complete, the channel list's
*Shape Features* section also offers **T cells share** and **DCs share** (named
after your classes). Each is a cell's membership of the class: 1 in it, 0
outside it, blank for a cell with no recorded area. A well's mean of it is
therefore the class's share of the well's kept cells. It can be plotted like
any other per-cell value, over time, per group, on the heat map and as a fold
change. Renaming a class renames its share, and clearing the classes removes
both. A share is of the cells the plot keeps, so it is offered under
**Population: All cells** only — with one class left out, that class's share
would be 1 everywhere.

**The ratio of the two classes.** The same section offers **T cells : DCs
ratio**. It is a count of one class over the other, taken over exactly the cells
each value stands for. At each timepoint of a well it is that well's T cells over
its DCs. For a group of wells it is the group's T cells over its DCs together,
not an average of the wells' ratios. With *Spread* set per field of view, the
error bar is the spread of each field's own ratio. Without it there is no error
bar, because one well's cells are not replicates of its ratio. Its fold change
works like any other: the ratio at each timepoint over the ratio at the baseline
or the control. Cells in neither class are on neither side. Where a well or field
has no DC there is no ratio — never zero or infinity — and the point is left out.
The *Fraction above threshold* of the ratio is the first class's share, and its
*Events* the first class's count, since a ratio has no cutoff. On the Statistics
page its *Mean (all cells)* is the ratio and there is no *Median*.

Views that draw one value per cell have no ratio to draw, and say so rather than
plotting its 1s and 0s: Distribution (and its *Export CSV*), Line Graphs'
cumulative-distribution panel, Bar Plots' *Violin* and *Beeswarm*, and the
Statistics page's KS test. Bar Plots' *Show: All points* draws the bars without
dots. The per-cell Scatter and Spatial do not list it. Like the shares, the
ratio is offered under **Population: All cells** only, because with one class
left out it has no denominator. Choosing one class while a plot shows a share or
the ratio moves that plot to the first fluorescence channel.

The control is shown only while both classes are complete, and only on a plot
drawing cells. It changes cell plots only. On a nanowell dataset the Nanowells
page and the *Observations: Nanowells* plots are always of every kept cell. There
each class has metrics of its own: *T cells count*, *DCs count*, the *T cells :
DCs ratio*, the share, and the fold change of each count and of the ratio over
the page's Baseline. Under *Observations: Nanowells* the Population control is
not shown.

#### Plate-map well picker

The 8×12 plate map in the left sidebar drives every plot and table. Click
a well to toggle it; drag across wells to multi-toggle; click a row letter
or column number to toggle the whole row / column. Under the plate, the
**selection footer** says how many wells are selected ("3 wells selected"), and
its **All** and **None** buttons fill or clear the selection in one click. With
replicate groups defined, the plate on a plotting tab shows groups rather than
wells: a click on any well of a group shows or hides the whole group — so a click
on a group that is already shown hides it — and a short message says which
("drug hidden (B01, B02): click one of its wells again to show it."). A hidden
group's wells are dimmed and marked **×**. The footer then counts the groups shown
("2/3 sets visible"), and **All** / **None** show or hide every group. On Home and Review CSV, which edit wells
one at a time, the plate always selects wells and **All** / **None** select and
clear them. On a page that shows one well at a time (smFISH, Playground) the
plate picks a single well and **All** is not offered — unless groups are
defined, when the plate shows groups as it does elsewhere. The Image Table's own picker ends in
the same footer; with no well picked the table is built from every well, and its count line says so ("All 12 wells (none picked)"). The selection survives across tabs and is what every plot /
aggregate / export consumes.

The plate lights a well (or dims a group) the moment you click it; the plots
redraw half a second after your last click, so picking several wells
one after another redraws them once rather than once per well. A drag across
the plate redraws once, when you let go.

Every plate map in the app — this one, the pickers on the Statistics, Image
Browser, Preview and Home panels, the Datasets tools' own well
pickers, and the status map on a running job's dashboard — is the same control
at the same size, centred in whatever panel holds it. A plate looks the same
wherever you meet it, so a well you can find on one is in the same place on
the next.

#### Saved selections and Split View

- **Saved selections** — the collapsible drawer directly under the selection
  footer saves the current well selection under a name so you can reload it in
  one click. Its header shows how many you have saved — "Saved selections (3)" —
  so you can tell it holds something without opening it. A
  saved selection only restores which wells are lit: it pools nothing, so it is
  neither a group nor a replicate set. Loading one drives both the plate
  selection and, where a tab keeps its
  own well set, that tab's set too. The Image Table sidebar carries the same
  drawer, so a saved set can drive the image grid as well — and **Add** there
  saves the wells picked on the Image Table's own plate, which is a separate
  selector from the one on the plotting sidebar. When Sample
  Definition groups are defined, the plots draw one trace per *visible*
  replicate set rather than per well, and the drawer follows suit in both
  directions: **Add** saves every set that is currently shown (plus any solo
  wells), however many that is, and loading the group shows exactly those sets
  again and hides the rest — any well the group names that belongs to no set is
  carried alongside them. Only visibility changes; no replicate set's membership
  is edited.
- **Split View** — the **Split** toggle in the top bar puts two *different*
  centre tabs side-by-side, both live (e.g. Scatter Plot beside Cell Browser).
  Click into a pane to focus it. There is still only **one well picker**, and it
  belongs to the focused pane: the unfocused section shows its own controls
  without a second picker. The picker sits in the same place on the rail
  whichever pane owns it, so clicking between the panes swaps which plate you
  are painting on without moving it, or anything under it. **Both panes' sidebar
  sections are on screen
  at once** — split Plots against Segmentation and Segmentation's own controls
  sit in the sidebar straight away, without focusing that pane first — and both
  panes refresh on a selection or channel change.

  **There is still only one well picker.** A couple of pages carry their own
  plate map in the sidebar (Image Table and Segmentation pick the wells to
  show), and while split you get the focused pane's, not both stacked. Click
  into the other pane and the picker goes with the focus. Focus decides this for
  the same reason it decides drag-and-drop on the Heat Map: a plate click means
  different things to different pages, and only one of them can win. Every
  picker that reaches the sidebar means the same *kind* of thing, though —
  which wells am I looking at — which is why **Statistics keeps its plate on its
  own page** rather than in the sidebar: a click there does not select a well,
  it paints one into a comparison group, and a sidebar that showed that plate
  only while the Statistics pane had the focus would leave you adding empty
  groups beside a picker that was quietly doing something else. On
  **Statistics** and **Batch Export** the sidebar shows no well picker at all:
  each page's own plate decides which wells go into which group, and nothing on
  either page reads the sidebar's selection. Each
  pane keeps its own row of page tabs at its top, so a page's sub-tabs stay
  where its content is and either side can be switched without focusing it
  first. It needs a second tab to show something; a tab can't be split against
  itself.
  A Review-only control — it's hidden while Analyze or Datasets is active,
  and switching to either exits an active split automatically.

#### The title bar and the page

The window is drawn as one dark frame with the page set into it as a rounded
panel. The frame's top row, the title bar, carries the name and version, the
**Review / Analyze / Datasets** switch with the **‹ ›** history arrows beside
it, and the window's commands at the right. The rail and the status bar sit on
the same frame, with no dividing lines between them.

The page's own tabs — *Bar Plots · Line Graphs · Scatter Plot · …*, *Image
Table · Segmentation · Cell Browser · Playground*, or Batch Export's modes
*Bar Plots · Line Graphs · Response Curves · Scatter Plot (cells) · …* — are the first
row inside the page panel, above its controls. Pages without sub-tabs
(Statistics, Spatial, smFISH, Review CSV, Saved Plots) start with their
controls. In Split View each pane carries its own row of tabs at its top
instead, since one row cannot name two pages.

In phone layout the frame's gaps and rounded corners go, and the switch and the
arrows move back into a row of their own under the title bar, where there is
room for them.

#### One controls row on every tab

Every tab in the Review pane states its controls the same way, in one row above
the content: **what is shown** on the left — channel, property, timepoint,
threshold, and whatever else scopes the data — and **what to do with it** on the
right, flush to the edge: one connected button, **Data | Appearance | Detail**,
and beside it **Share ▾**, the same on every page. The three parts are the Inspector's tabs:
press one to open the Inspector on it, another to switch, and the lit one to close
the Inspector. A tab the page has nothing for is greyed out rather than missing, so
the group always has the same shape; **Share ▾** is a menu and never lights. While
the Inspector is open beside the page, the group moves to the top of the
Inspector, as wide as it and level with the row, and the row gets its width;
closing the Inspector puts it back at the end of the row.
Nothing is centred; which view you are looking at is the tab bar's job. When the
pane is too narrow the left side wraps onto a second line rather than squeezing
its controls, so nothing ever becomes unreachable.

#### The inspector

Anything that changes what a page shows opens in one place: the **inspector**,
a column at the right of the page. It stays open while you work — the plot is
beside it, not under it — and from page to page: on a page with nothing for it,
it closes, and it opens again on the next page that has, including a page you
are opening for the first time. Close it to keep it closed. You can drag its left
edge to make it wider or narrower; the width is remembered. Its tabs are the same on every page:

- **Appearance** — how the computed values are shown and how the figure looks,
  on one page: the page's own display options first (layout, axes and scale,
  color maps, ranges, overlays, highlighting, image brightness), then the
  figure's style under *Figure style* (fonts, axes, legend, limits, layout) as a
  list of sections; press one to open its settings, and **‹** to come back. A page
  with no display options of its own (Line Graphs, Response Curves) shows its
  figure's style alone.
- **Detail** — the one thing you last picked: the cell behind a point on the
  Scatter plot, for instance. Picking another updates it in place.
- **Data** — what is plotted, and the choices that change its numbers: which
  wells and cells are counted (subsets, gates, exclusions), how replicates are
  pooled and summarised (**Statistics**: the error band's SEM / SD and whether
  its spread is per well or per FOV), and which image is read. In the desktop
  layout this is the controls band itself, above the plot, and its `›` rows
  open here; in phone layout the band is a list in the panel.

A band button that ends in **›** reads its current choice under the setting's
name — *Fold change* over `vs DMSO ›`, *Color & split* over `Dose · none ›` —
and opens that choice's options as a
page of the inspector. Press it again, or **‹**, to leave the page. Picking
several of a list (timepoints, series, fields of view, gates) is always the same
page: each item a row with its name on the left and a small tick box on the
right, under **All** and **None**, applied as you tick.

A page of the inspector reads down as rows, divided by thin lines: each setting's
name on the left and its control on the right. A name too long for a narrow
panel is cut short with "…" — rest the pointer on it to read it whole. A single
on/off setting is a switch at the right of its row, and a row that opens a page of
its own reads its name, its current value and **›**; press anywhere on the row.

**✕**, at the inspector's top right, closes it; so does pressing the lit part of
the group again. A tab the page has nothing for is greyed out, never missing.
Nothing in the inspector opens another panel on top of it.

**Share ▾**, beside the group, is a menu of commands — save the figure, copy
it, save its data, send it to Saved Plots.

The Image Table is the one deliberate exception. Its crop and ON-threshold
controls act on the images directly below them, so they stay in a strip beside
the images rather than moving to a row at the top of the tab.

One row means one row. The five Plotting tabs share it: the controls common to
all of them — channel, property, threshold — stay put as you move between Bar
Plots, Line Graphs, Scatter, Distribution and Heat Map, and only the part that
belongs to the tab you are on changes beside them.

That row is also where every page starts. It is drawn at the same height on
every page, in all three modes, and a page with no controls of its own keeps the
row empty rather than starting its content higher — so moving between pages
never shifts the top of what you are looking at. It grows only when it has to:
on a narrow window, where the left side wraps onto a second line.

#### Figure actions — Share · Style

Every plot tab (Bar Plot, Line Graphs, Scatter, Distribution, Heat Map,
Spatial, Multivariate) carries the same **Share ▾** dropdown on its controls
row, holding five actions:

- **Save plot data…** (Spatial says *Save summary data…*) — writes the plotted
  summary: one row per bar, per line point, per heat-map cell.
- **Save cell data…** — writes the **raw per-cell rows the plot was computed
  from**, every column: the filename, well, field, timepoint and nucleus id
  each cell came from, its area, every channel's intensity metrics, the
  `shape_*` morphology columns, and the inclusion verdicts the app holds in
  memory and the CSVs on disk do not (`QC_Pass`, `Crop_Pass`, `Gate_Pass`).

  The file holds the plot's whole cell population and marks what the plot did
  with each row rather than filtering any of it away — `plot_in_population` for
  the cells the statistic was computed over, `plot_above_threshold` for the
  "on" half of it, `plot_in_gate` on Scatter, and so on. That is deliberate:
  the cells a cutoff excluded are the denominator a fraction was computed
  against, so a file without them could not reproduce the number on the figure.
  A `#` comment block above the table records the value column, timepoints,
  threshold, the full inclusion rule the rows were filtered by (every layer:
  curation, QC, crop, gates, and the field, focus, border and FOV exclusions),
  and the wells that produced it, and names the line the
  table starts on. Read it with
  `pandas.read_csv(path, comment="#", float_precision="round_trip")` — the
  values are written at full precision, and pandas' default reader does not
  return all of them exactly.

  Large plates are written on a background thread, so the window stays
  responsive; the file appears only when the write finishes. If the data
  changes underneath it — you move a gating or QC threshold, edit the crop, or
  open another dataset — the export stops and says so rather than writing a
  file that is half one state and half another.

  A well whose rows cannot be read when the export starts is named in the `#`
  block (*wells that could not be read*) and contributes no rows. A well that
  reads at the start and then cannot be read for its rows — the computer ran
  out of memory part-way through, most often — stops the export, which names the
  well and writes no file, rather than a file missing a well its own `#` block
  lists. A batch export's per-cell files follow the same rule: such a group's
  file is not written, and the run's report names the well. On the Spatial tab,
  a well that could not be read while the export chose its position columns and
  timepoint is named in the `#` block too.
- **Save figure…** — saves to disk; the file dialog picks the format from the
  extension (`.svg` / `.pdf` / `.eps` / `.png`).
- **Copy figure as SVG** — puts a vector copy of the figure on the clipboard
  (paste into Illustrator / Inkscape / Keynote / Slides). On macOS the
  clipboard is written natively (PDF + SVG) so Illustrator pastes editable
  vector; this needs `pyobjc-framework-Cocoa` (see `requirements.txt`).
  The same copy is reachable by hovering a plot and clicking the floating
  **copy** button at the top-right of the panel under the cursor. On a
  multi-panel tab that copies just that panel; on a single-plot tab it copies
  the figure, which is what the tooltip says it will do.
- **Save to Saved Plots** — sends the whole figure, plus the exact parameters
  that produced it, to the per-dataset [Saved Plots](#saved-plots) gallery.
  The same capture is also reachable by hovering a plot panel's top-right
  corner and clicking the floating **save** button, which on a multi-panel tab
  (Bar Plot, Line Graphs) saves just the one panel under the cursor — handy
  when you only want one of the stacked subplots. On a single-plot tab it saves
  the whole figure, title included. Either way the
  figure is captured twice — once as a high-resolution image, once as vector —
  which is what later lets the gallery export it to PowerPoint as shapes you can
  edit rather than as a picture.
- **Appearance** — opens the Inspector's Appearance tab: the page's display
  options, then *Figure style*, which styles the active figure:
  axis label / tick / title sizes, grid on/off + alpha + linestyle, legend,
  line / marker widths, axis limits + log-scale (with the **log base** each
  logarithmic axis is drawn in — 10, 2, 3, e, or anything else above 1), layout
  engine, and an export-profile picker. A logarithmic axis also carries the
  standard subdivisions between its labelled powers — 2, 3, … 9 in each decade,
  unlabelled — so you can read a value between two labels; they are part of the
  scale rather than of the **Minor ticks** row, which governs the linear axes.
  On a view wide enough that only every other power is labelled they are left
  off, since a tick between two unlabelled powers tells you nothing. They are
  also left off where the plot has chosen its own tick positions rather than
  the powers — the Response Curves dose axis, which ticks the concentrations
  you gave — because a subdivision belongs to the power beneath it, so under
  ticks that are something else the marks fall unevenly between one label and
  the next and say nothing about either. **The panel shows only the settings the
  plot can use.** A per-cell scatter has no Error bars or Time section, a heat map
  has no Legend or Lines & markers, and *Statistics → Show* and *Group label
  size* appear on Bar Plots alone, since no other plot reads them. On the
  Nanowells page the Beeswarm section appears on the Distribution view only; a
  spacing you set there is kept while you look at the other views. A line at the
  foot of the panel counts the settings this plot is not offered — open it to
  see each one and why. Some of this follows the plot as it is drawn: the Legend
  section appears while the plot has a legend (Multivariate draws one only for
  dimensionality reduction, Spatial not on its maps, Bar Plots only in Plate
  colors), **Axis #** appears only when there is more than one panel to choose
  from, and **X log** is not offered on an axis of categories or positions (Bar
  Plots' bars, a correlation matrix, the Distribution violins), where it would
  move nothing. **Error bars** offers *None* and *95% CI* on Bar Plots and the
  Heat Map, which draw them; the other plots draw SEM or SD and are offered
  those two. **Tight** and **Constrained** are one choice — turning one on turns
  the other off — and in phone layout, which fits each plot itself, both are
  greyed with a note saying so. Statistics, Overlays, Time, Colors, Bars and
  Beeswarm are shared, and each says so at its top: a change there reaches every
  plot that uses it. **Lines & markers** styles the data: a threshold or
  reference line keeps its own dash, a curve drawn without points (a density
  curve, a CDF, a fitted response) gets no markers, and marks that carry a
  meaning keep it — the bar plot's *n/a* cap stays a cap, and hollow markers for
  doses off the axis stay hollow. **X tick angle** at 0 keeps the angle each plot
  picks for its own labels (slanted bar labels past eight bars, the heat map's
  column labels); any other angle applies as typed, also on a crowded axis, where
  the labels shrink to fit rather than being turned on end. A plot whose cells are the
  data — the Multivariate matrices — keeps its grid off. **Every other
  setting applies only to the plot you edit it on** — sizes, fonts, grid, legend, ticks, limits, log scale,
  line and marker styling, layout and the export profile. Raising the axis-label
  size on Line Graphs leaves Bar Plots as it was; the Scatter tab's Cells and
  Wells views are separate plots here, so sizing markers for five aggregate
  points won't blow up a fifty-thousand-cell cloud; and each Nanowells view
  (Distribution, Array, Trajectories, Position, Extremes) keeps its own
  settings, so a range typed on the Distribution never reaches the Array map.
  A plot you have never styled keeps the look saved by an earlier version of
  All-Well, until you change it there. A **Batch Export** run draws each figure
  with the style of the plot it comes from, and the **Style Preset** chosen in
  the Batch Export panel applies to that run's figures only, never to the plots
  on screen. On the Bar Plots tab (a Value /
  Fraction / Events panel stack) axis limits are stored **per panel**, so a
  limit set on the Fraction or Events panel sticks instead of that panel
  auto-scaling. **Auto scale**, in the same Limits & scale section, gives the
  limits back to the plot: it clears what you typed on *every* panel of that
  figure and redraws it, so the axes fit their data again. The Heat Map has no
  Limits & scale section: its axes are the plate's rows and columns, which a
  typed limit could only crop, and its color range is set under Display. Clearing the four
  boxes by hand does not do this — an axis keeps the bounds it was last given
  until the plot is drawn again — which is what the button is for. It leaves
  the log scaling and the log base alone: an axis you set to logarithmic stays
  logarithmic and simply chooses its own range.
  **Color limits**, in the same section, set the range of a plot's color
  scale, like MATLAB's `clim` — for example the Nanowells **Array** view's
  filled nanowells, or the Spatial and Multivariate maps: values below the low
  end take the first color, values above the high end the last, and the color
  bar follows. Leave a box blank to keep the plot's own end. It applies to every
  plot with a color bar on that figure, and **Auto scale** clears it too. The
  Heat Map has no Color limits row: its range is set under **Display**. Settings persist across
  redraws — and across the **Screen / Publication** switch, which decides
  colors and one thing more: on **Screen** a figure's title, axis labels and
  tick labels are drawn at about six tenths of their Properties sizes (11 pt at
  the default 18), so a plot on the page reads at the size of the page's own
  text. **Publication**, and every figure you save, copy, file in Saved Plots
  or send through Batch Export, carries the sizes exactly as set. Raising a size
  in Properties raises it on Screen by the same share. **Show grid** in particular reaches the files you
  export: a figure saved, copied, filed in Saved Plots or sent through Batch
  Export carries the grid exactly as the plot on screen carries it, in the same
  dash and opacity. It did not: every capture flips the figure into the
  publication look for the moment it is written, and that flip switched the
  grid back on, so a plot drawn without one was exported with one. The **legend keeps up**: change
  the line width, dash, marker shape or marker size and the little sample beside
  each legend entry is redrawn to match, so the key never describes a figure you
  are no longer looking at. **Font size and Show legend reach every key on the
  figure**, including a plot that draws more than one — the Scatter Plot's
  aggregate view has a separate key for the wells and for the timepoints, and
  each carries its heading at the size you set. Those two keys keep the corners
  they are drawn in; **Location** moves the plot's main legend.

  **The panel shows a figure only the sections it can change.** Most of it is
  shared across every plot, but a section that would style something a
  particular figure does not draw is left out of that figure's panel rather
  than offered and left inert — the same rule the **Colors**, **Density**,
  **Gates** and **Cell values** sections already followed. On the Heat Map that
  means no **Legend** (the color bar is the key, and it is not a legend this
  panel reaches), no **Lines & markers** (there are no lines or markers in a
  grid of cells), no **Overlays** (the threshold marker and the value labels
  are drawn by the bar, line and distribution renderers; the number in a cell
  is formatted under **Cell values**), no **Group label size** (that sizes the
  bar plot's second row of x ticks), no **Show: Mean / Mean+spread / All
  points** (a cell is one value), and no **Log scale** or **Log base** rows —
  the two axes carry row and column positions rather than values, and coloring
  the grid on a log scale is **Display → Log scale**, which acts on the
  colors. Everything the Heat Map does use is still there, including
  **Statistics → Error bars** and **Across**, which pick the interval the
  per-cell `±` prints. The **Axis #** picker lists the figure's plot panels and
  leaves out its color bar, which no setting in this panel has ever moved.

The **Axis #** picker opens on **All**, on every plot: a change applies to every
panel of the figure until you pick one axis from the list or click a subplot.
Limits you set earlier on one axis stay on that axis.

On Bar Plots, **Group label size** sizes every label that names a group of bars:
the sample under each block of timepoint bars, and the *Split by* / *Then by*
band labels above each panel (the inner, *Then by* row one point smaller). The
plot changes as you type, and the rows above a panel and its title move up to
make room for a larger size.

#### Bar colors — Plate or Grey

The Bar Plots tab's Appearance tab carries a **Colors** section with two
modes for the bars themselves.

**Plate** is the default and is what the tab has always drawn: each column takes
the color its well — or its replicate group — carries on the plate picker, so
the plate beside the figure doubles as its legend. Read a color off a bar and
you can find the well it came from without checking the tick label.

**Grey** paints every column one neutral grey instead. That is the mode for a
figure whose columns are already named on the axis, where the colors are
decoration competing with the data — most often a figure headed for a paper, or
one going next to another plot that uses color to mean something else.

The setting applies to the whole tab, not just to the bars: switch **Show** to
**Beeswarm**, **Violin** or **Histogram** and those follow the same mode, as does the Events-above-threshold
panel beneath them. The **Batch Export** bar figures follow it too, so a plate
exported in bulk matches the figure you set the mode on.

Two things deliberately keep their own colors in Grey mode. A column whose value
could not be computed still draws its dashed placeholder, and a bar whose spread
was never computable still draws its "n/a" mark — greying those to match a real
bar would make a measurement that does not exist look like one that does. Error
bars are unchanged as well.

The mode is saved with the rest of the view state, so a dataset reopens in the
mode you left it in.

#### Bar width and timepoint groups

With more than one timepoint selected, the bars of one timepoint group sit
close together, a sliver apart, so each group reads as one block:

- under **Group by well**, each sample's bars across the timepoints (`A01 0 h`,
  `A01 24 h`);
- under **Group by timepoint**, each timepoint's bars across the samples
  (`A01 0 h`, `A02 0 h`).

Groups themselves stay a full bar apart, and bands from **Split by** and
**Then by** keep their wider gaps. With one timepoint nothing changes.

The Bar Plots tab's Appearance tab has a **Bars** section with two
settings for this:

- **Width** — **Auto** (the default) narrows the bars as more of them share the
  plot. Switch Auto off to set a width yourself, as a fraction of one bar's
  slot: 1.0 makes neighbouring bars touch.
- **Group spacing** — the gap between the bars of one timepoint group, as a
  fraction of the bar width. 0 makes them touch; the default is 0.20.

Both apply to the Batch Export bar figures too, and are saved with the view
state.

#### Beeswarm point spacing

The Appearance tab of the **Bar Plots** tab (Beeswarm and All points) and
of the **Nanowells** page (Distribution view) has a **Beeswarm** section with
one setting, **Point spacing**:

- **Auto** (the default) is each plot's own layout. On the Bar plot each
  column's swarm is stretched to fill its column, so a column of a few cells is
  spread as wide as one of thousands. On the Nanowells page the dots sit edge
  to edge.
- Switch Auto off to set the spacing yourself, as a multiple of one dot's width:
  **1.0** makes neighbouring dots touch, lower packs them tighter (they
  overlap), higher spreads them out. On the Bar plot every column is then drawn
  at the same spacing, up and down as well as across, so a sparse column stays
  narrow and a column of near-identical values spreads sideways rather than
  piling its dots on top of each other; a swarm too wide for
  its column at that spacing is still squeezed to fit it. The spacing follows
  **Lines & markers → Marker size**. On the Nanowells page a lower spacing fits
  more dots in each slot before the "+N" count of dots that did not fit.

It applies to the matching Batch Export figures too, and is saved with the view
state.

#### Line colors — Plate or Grey

The Line Graphs tab has the same **Colors** section, with the same two modes,
and **Plate** means the same thing: each trace keeps the color its well or
replicate group carries on the plate picker.

**Grey** means something different here, because a line has no tick label under
it. Painting every trace the one grey the bars use would leave a panel of
identical curves with nothing but a legend to unpick, which is worse than the
colors it replaced. So grey mode gives each trace **three** things to be
recognised by:

- its own **shade** of grey, from a five-step ramp running dark to light;
- its own **dash pattern** — solid, dashed, dash-dot, dotted;
- its own **marker** — a circle, a square, a triangle, a diamond, an inverted
  triangle, a plus, and then the same six again hollow.

All three change from one trace to the next, and the three counts are chosen so
that no two of them ever advance in step — a shade and a dash that always moved
together would be one cue wearing two coats. No two of the twelve traces the
legend names look alike. Past twelve the cycle starts again, which is also the
point where the on-screen legend stops naming traces one by one and tells you
how many it has left out.

The marker is the trace's identity rather than the panel's, so the same shape
appears on the Value, Fraction and Events panels: a curve you have found in one
panel is the same shape in the next. The CDF panel gets the marker too, spaced
along the curve rather than drawn at every point — it is the only panel with no
error band, so without a marker its grey curves would be the one place the mode
made things harder to read. In Plate mode the CDF stays a plain line, as it
always has, because there the color already names it.

The ramp spans as much of the grey range as it can while every shade stays
visible on both a white page and the dark plot card. The two backgrounds make
opposite ends hard — the darkest shade is strongest on paper and weakest on the
card, the lightest the other way round — so the shade is the quick,
approximate cue, and the dash and the marker are the ones to rely on when two
traces sit close together. Neither of those costs anything in contrast. The
legend shows each trace's dash and marker beside its name, which is what makes
the figure readable without color at all.

The **Batch Export** line figures follow the switch too, so a plate exported in
bulk is drawn the same way as the figure you set it on, and the mode is saved
with the rest of the view state.

#### Curve colors — Series or Grey

The Response Curves tab has the same **Colors** section, and its two modes are
named for what that figure actually does. **Series** is the default: each series
— each value of the Series variable, pooled across every well that holds it —
takes its own color, in the order you arranged that variable's values. There is
no *Plate* option here, because a curve is not a well or a group; it is a
condition drawn from however many wells carry it, so there is no plate color it
could take.

**Grey** gives each series its own **shade** and its own **marker**, from the
same cycles the Line tab uses — and its own **dash** as well, whenever the
timepoints are not using it. On a figure drawn at more than one timepoint the
dash already means something: solid, dashed, dash-dot and dotted are the
**timepoints**, so a series measured at 24 and 48 hours is one shade in two
patterns and you can see at a glance which curves are the same condition and
which are the same moment. Spending the dash on the series there would quietly
replace one of those with the other, so it is left alone. Draw a single
timepoint and nothing is using it, so grey mode takes it: three series come out
solid, dashed and dash-dot rather than three solid lines a shade apart.

The mode reaches a figure with no Series variable set too — a plate drawn as one
curve per timepoint comes out in grey, told apart by the dashes. That is the
common case, and a mode that skipped it would be the request refused on the
figure where color is most obvious.

The **off-scale** column — the zero doses parked one decade below the axis on a
log plot, behind the dotted break — takes its curve's own color in both modes,
so a grey figure has no stray colored mark on it. The mode is saved with the
rest of the view state.

#### Value labels — printing the numbers on the plot

Under **Style → Overlays** is a **Show value labels** switch. Turn it on
and every plotted point states its own value beside it — `1200 ± 85` above a
bar, `0.420 ± 0.050` above a Line Graphs marker — so a figure can be read
without going back to the CSV.

It applies to the **Bar Plots** tab (all three panels: Value, Fraction and
Events-above-threshold, in the grouped and per-well layouts, and the
Events panel of the Violin / Beeswarm views), to the **Line Graphs** tab's
three time panels, and to the **Scatter Plot** tab's **Aggregate** view. The CDF
panel takes none: its points are one per cell rather than a mean of anything, so
there is no spread to state and one label per cell would bury the curve. The
**Batch Export** bar, line and scatter-aggregate figures follow the switch too,
so a plate exported in bulk is labelled like the figure you set the switch on.
One caveat on the bar figures: the batch ones have always drawn a plain SEM
whisker regardless of Style → Statistics, so with *95 % CI* or *Error bars:
None* selected their labels state that SEM — each figure's label matches its own
whisker, but the exported figure and the tab will disagree.

On the aggregate scatter a label states **both** of the point's coordinates —
`(1200 ± 85, 0.420 ± 0.050)` — because both axes there carry a measured
statistic, unlike a bar or a line marker where only the height was measured.
Each label is drawn in its own point's color, so on a plate with several wells
and timepoints you can tell which number belongs to which marker.

The Scatter tab's **per-cell** view takes no labels at all: one point there is a
single segmented cell, not a mean of anything, and a plate's worth of cells is
tens of thousands of points. With the switch on, that view prints a short note
in its top-left corner saying so, rather than leaving you to wonder whether the
switch is working.

**A label always states the spread the panel beside it draws, and never any
other.** On the Bar Plots tab that means the Style → Statistics controls
reach the text as well as the whisker: set *Show: Mean* or *Error bars: None*
and the labels print the mean alone, set *95 % CI* and they state the interval
rather than the SEM behind it. The Line Graphs tab has no such control — it
draws a ±spread band whenever there is a spread — so its labels carry a ± to
match. (*Error bars: SEM* / *SD* does reach the Line tab, because it chooses
which spread is computed; the labels follow it, as the band does.)

A bar whose spread could not be computed — one replicate, or FOV labels that
don't identify the fields — is labelled with its mean alone, and keeps its
"n/a" mark, drawn on its own line just beneath the value. A label reading `± 0`
over a spread that was never measured would claim the replicates agreed, which
is exactly the confusion that mark exists to prevent.

**Value format** beside the switch takes a printf-style format for the numbers —
`%.2f` for two decimals, `%.1e` for scientific notation, `%d` for a whole
number. A format you type governs both halves of a label, so the pair reads as
one number the way you wrote it; the one exception is a spread that format
would round to `0`, which keeps enough precision to stay visible rather than
reading as a measured zero.

Leave it blank and each half is formatted from its own magnitude: whole numbers
print without decimals, so a count of events reads `310` rather than `310.00`,
fractions get three places, and anything past a hundred thousand goes to
scientific notation. The two halves are formatted separately on purpose. A
replicate set of two wells counting 27 and 33 events has a mean of exactly 30
and a spread of 4.24, and a shared whole-number format would truncate that to
`30 ± 4` — a label understating the whisker drawn right beneath it.

Panels make room for the text: the y-axis gains extra headroom while the labels
are on — below the axis as well as above it, for bars a subtractive fold change
has pushed negative — and the Fraction panels' usual ceiling of 1.05 opens up,
so a bar or trace at the top of its range is not labelled over the panel title.
Where you have pinned a panel's own upper limit under Style → Axes, that
limit wins, and a label that would sit above it is drawn inside the bar
instead. Both the switch and the format are saved with the rest of the view
state.

#### Interval per timepoint, and Offset

Under **Style → Time** are two controls that together state what the
timepoints on your plate really are, and correct the numbers printed on every
time axis to match. They are there for plates whose filenames don't encode the
real acquisition schedule.

**Interval per timepoint** states how far apart the timepoints are, in hours,
and it **opens at this dataset's own spacing** — measured from the hours the
pipeline read out of the filenames. A plate imaged every four hours reads `4`
before you touch anything; a run numbered `T01 … T12`, whose filenames give the
pipeline 1, 2, 3 … hours, reads `1`.

Type a different number and the time axes are relabelled to that interval. For
the `T01 … T12` run imaged every four hours, setting `4` makes the axes read
4, 8, 12 … Typing the number that is already true is a no-op: on a plate whose
filenames already carry real hours, setting `4` leaves the axis alone rather
than multiplying it to 0, 16, 32.

Some plates have no single interval — timepoints at 0, 4, 8 and then 24, say,
with a final overnight point. There is nothing to state for those, so the row
falls back to being a plain multiplier on the filename hours (`1` = off) and the
section summary says the spacing is uneven, rather than showing one gap as
though it described all of them. A plate with a single timepoint has no spacing
either, and falls back the same way without being called uneven.

**Offset** states where the first image sits, and adds a fixed amount to every
printed number. It is applied *after* the interval, so the axis reads
(filename value × interval) + offset. For the same `T01 … T12` plate imaged
every four hours, but with the first image taken two hours after the treatment
rather than at it, an interval of `4` and an offset of `−2` make the axes read
2, 6, 10 … Negative values are ordinary — moving a first image back off the
origin is what the control is mostly for. `0` — the default — turns it off.

The two are independent: a plate can need either without the other, and each
control leaves the other alone.

They change **labels only**. The plotted points, the **Timepoint** dropdowns, the
Statistics tab and every exported CSV keep the hours read from the filenames, so
while a correction is in force a bar reading `16 h` sits under a Timepoint menu
reading `4 h`. That is deliberate — nothing that another part of All-Well reads is
touched — and it is why any axis either control changes names the whole
correction in its axis label (`Time (hours, filename value × 4 − 2)`), so a
corrected figure can't be mistaken for one drawn on the hours the run recorded.
Both values are saved with the rest of the view state.

Applies to the Line Graphs panels, the Bar Plots tick labels and panel titles,
the Spatial summary panel, and every Batch Export figure. Batch **CSV** columns
and output **filenames** are unaffected: those hold what the pipeline measured
and what you picked from the timepoint list, so a downstream script reads the
same numbers whatever these are set to.

**A figure with no time axis names the corrected hour in its title.** The Heat
Map, the Distribution tab, Response Curves and the Batch Export scatter figures
all name their timepoints rather than drawing an axis of them, so the title is
the only place the hour appears — which makes it the only place the correction
can be stated, not a reason to leave it out. Each of those titles carries the
whole correction beside the number, the way a corrected axis carries it in its
axis label: `24 h, filename value × 4`. Set nothing and they read the
plain `6 h` they always read.

**Response Curves names its hours in four places, and all four move together.**
That tab draws a curve per timepoint, so the hour appears in the title, in every
legend entry, in the `No fit at …` note under the axes and in the caption naming
members that had no control — and a title reading `24 h, 48 h` over a legend
reading `6 h` would be a worse figure than one corrected nowhere, because the
two would disagree with each other rather than with another tab. The numbers are
corrected on all four; the `filename value × 4` marker is printed **once**, on
the title, since it describes the plate rather than each curve.

The **fold-change** suffix is the fifth place, and it lands inside that same
title: normalising against a baseline timepoint prints `fold change vs 24 h`,
and that hour is corrected too. Left raw it named the same moment twice in one
sentence, once corrected and once not. Bar Plots and Line Graphs append the same
suffix and are corrected with it — they carry the marker on their time axis, so
the suffix does not repeat it.

#### Fold-change normalization

The Bar Plots and Line Graphs tabs (and their Batch Export panels) carry
two parallel dropdowns on the controls row:

```
Fold change:  Control [No control ▾]   Baseline [No baseline ▾]
```

- **Control** — pick a loaded well or replicate set to divide every bar
  / curve by its mean at the matching timepoint. **No control** turns
  this axis off. (The Bar Plots control combo also includes any replicate sets
  defined on Home → Sample Map → Replicates.) When a group name happens to match a well
  token, the well's entry is shown as `A01 (well)` so the two can be told
  apart on screen. The suffix is only a label: the entry records which of
  the two you picked, so a group named `A01 (well)` is still selectable
  and still means the group, and hiding a group cannot make its name
  capture a well. Titles and CSV exports print the plain name.
- **Per-sample control…** — the entry directly under **No control**. Instead of one
  control for the whole figure, each plotted sample names its own, so a
  plate carrying four conditions each with its own paired control goes on
  one fold-change axis. Picking it opens the editor described below; once
  active the dropdown reads `Per-sample control (22/24)`, counting the
  samples whose control actually resolved.
- **Baseline** — pick `t0 (first timepoint)` to divide every bar / curve
  by its own value at the earliest available timepoint, so each
  member's first point becomes 1.0. **No baseline** turns this axis off.

Both axes are independent and may be combined. With both active the
math is ΔΔCt-style: `(X(t)/C(t)) / (X(0)/C(0))` — each member's value
normalized to the control at the same timepoint, then re-normalized to
its own pre-control baseline at t0.

On Line Graphs the normalization applies to all three stacked panels —
**mean**, **fraction-on**, and **N-events** — each divided by the
control's / baseline's value for that same quantity (in FOV-spread mode
the N panel uses per-FOV mean counts).

The Bar Plots tab applies normalization in all three view modes — bar,
violin, and beeswarm. In violin and beeswarm, each well's per-cell
values are divided by the resolved denominator before plotting, so the
distribution lives on the fold-change axis.

State is shared between the Bar Plots and Line Graphs tabs — toggling
on one is reflected on the other when you switch back. The
batch-export panels keep their own copies so a batch job isn't tied
to whatever the on-screen plot has set.

Normalized figures gain a "(fold change vs …)" suffix on the mean
axis title / label, and the batch-export figure suppresses the raw
threshold reference line on the mean panel (it's in raw-fluorescence
units and would be misleading on a normalized axis; the CDF panel's
threshold line stays because per-cell distributions aren't
normalized).

When a control is requested but cannot be used — nobody assigned one, the
one assigned no longer exists, or it has no sample at the plotted timepoint
— the affected bars / points are rendered as dashed placeholders and the
status bar says how many fell short and why. They are never drawn raw: a
value that is not a fold change has no business on an axis that says it is.

##### Per-sample controls

Picking **Per-sample control…** opens a window listing one row per plotted
sample, in the order the plot draws them:

| Column | What it says |
| --- | --- |
| Sample | The bar or curve, in its own color |
| Control | Its control — the same list the single-control dropdown offers |
| Status | `paired`, `own control`, `no control set`, `control not found`, or `no data at this timepoint` |
| Resolves to | The wells actually used as the denominator |

Read **Resolves to** when checking your work: the other columns describe what
was asked for, and this one shows what happened.

Edits apply to the plot immediately, so the window stays open beside it —
there is no OK/Cancel, only **Close**. Two bulk actions sit in the footer:
**Set all to ▾** assigns one control to every sample (which is exactly the
single-control behaviour, and the axis title says so), and **Auto-pair ▾**
walks the samples in blocks of 2, 3, 4 or 6 and makes the first or last of
each block that block's control — the layout a plate of "control then
treatments" repeats.

**Pair by variable** pairs samples by what the plate says they are rather than
where they sit, so it keeps working when groups are reordered, hidden or
un-pooled. It needs sample variables (Home → Variables). Pick the variable and
value that mark a control — say *Compound* = *DMSO* — and tick the variables
the control is matched *within*, such as *Cell line*; then press **Pair**. Each
sample is paired with the one sample that has DMSO and the same cell line, so
HeLa wells are normalised to the HeLa vehicle and U2OS wells to the U2OS
vehicle. The boxes start ticked for the variables your controls differ on;
a variable all your controls share (the vehicles are all at Dose 0) is left
unticked, because matching on it would demand a vehicle at every dose.

Under the row, a sentence says how many samples were paired and names every
sample that was not, with the reason: a variable is not set on it, its wells
disagree, no sample matches, or more than one does. When more than one
matches, nothing is picked for you — tick another variable that tells them
apart (a replicate number, for instance) or put them in one group. A sample
the rule could not pair loses any control it had, so the table matches the
sentence. Pairing is a one-off fill: if you change the plate's variables
afterwards, press **Pair** again.

##### Then relative to (Bar Plots)

Per-sample controls answer "how does each sample compare with its own
control?". **Then relative to** answers the next question: is that comparison
different under one condition than under another? For example, *how does a
mutant RNA behave relative to WT under a drug, compared with under vehicle?*

1. Pair each sample with its WT control within its treatment, as above:
   **Pair by variable** with control *RNA = WT*, within each *Treatment*.
2. Open **Fold change** on the Bar Plots tab. Under **Then relative to**,
   choose *Treatment* = *Vehicle*. *RNA* is ticked under "within each" for
   you, because the vehicle bars differ on it.

Each remaining bar is now
`(Mut·Drug / WT·Drug) / (Mut·Veh / WT·Veh)` — the mutant's ratio to WT under
the drug, divided by the same ratio under the vehicle — with an error bar that
combines all four. With **Subtract** it is the difference of differences. The
conditions that are 1 by definition (WT under either treatment, and the mutant
under vehicle) are not drawn as bars; the dotted line at 1 stands for them. The
axis label ends in `÷ (Treatment = Vehicle)`.

Above each bar is the p-value of the **interaction test**: whether the
mutant-vs-WT ratio really differs between drug and vehicle. It is a test of
the RNA × Treatment interaction on the log scale (on raw values for Subtract),
run on the Mean panel with wells as replicates (fields of view in FOV mode, and
the note then warns that this over-counts), and adjusted for multiple
comparisons (`p_BH`) when there are several bars or timepoints. The note on the
figure names the test and reminds you that the test's estimate is a ratio of
*geometric* means, while the bar is a ratio of means; the two are usually close
but are not the same number.

Each bar's label names both layers, on two lines: the bar, then `÷ WT-drug ÷
Vehicle` — its own control, then the baseline value. `÷ Vehicle` stands for the
bar's own ratio at Treatment = Vehicle (here `Mut-veh ÷ WT-veh`), which the
note above the bars says once. Under Fold change = Subtract each stage is a
difference, and the label, the note and the axis all say so with `−`
(`− WT-drug − Vehicle`; the bar is a difference of differences of means). When the bars are too narrow for the second line,
it breaks between the two terms rather than inside a name, and the panels move
apart to make room for the extra lines. Each bar's p value sits just above its
own error bar, and the Mean panel's y axis is raised as far as it takes for the
bars and p values to stay below the note.

When something cannot be computed, the note says which bar and why: no
vehicle sample matches it, two do (tick another variable, or pool them), a
condition has a single well so there is no test, or a value is zero or below so
there is no logarithm (use Subtract, or check background subtraction).

**Step 1 has to pair within each treatment.** The ratio of ratios needs each
sample divided by the control *at its own treatment* — Mut·Drug by WT·Drug,
Mut·Vehicle by WT·Vehicle. If every sample shares one control (for example
after **Set all to** WT·Vehicle), that control cancels out and the result would
just be Mut·Drug ÷ Mut·Vehicle — a drug effect, not a ratio of ratios — so the
bar is left empty and the note says which controls are the problem. Re-pair
with **Pair by variable**, control *RNA = WT*, within each *Treatment*. The
setting is **not applied** — and the note says so — without a per-sample
control, with a **Baseline** (vs t0) set, or in the violin, beeswarm and
all-points views. While it is applied, significance brackets from the
Statistics tab are withheld, because those compare raw values.

**Save plot data…** keeps the `fold_change_*` columns as the per-sample ratio
and adds `relative_to_baseline_*` (the bar's value, spread, baseline bar and
outcome) and `interaction_*` (test, scale, estimate with 95% interval, p,
`p_BH`, df, wells per condition, and the reason when no test ran). The setting
is saved with the view. It applies to Bar Plots only; Line Graphs, Response
Curves and Batch Export show the per-sample ratio without it.

A sample that is itself another sample's control draws as a flat 1.0 (0 for
subtract) with a propagated error bar, which is the ΔΔCt convention; the
**Controls: hide from plot** toggle leaves it out instead. There is no
option to draw it raw, because a raw control beside ratio bars would put two
units on one axis.

Error bars are propagated the same way on Bar Plots and Line Graphs, in all
three panels: the spread of the control and of the baseline timepoint is
combined with the sample's own. A sample with no spread of its own — a
replicate set holding one well — stays without one after normalising, on a bar
and on a curve alike, rather than borrowing its control's.

Assignments are kept, never silently reset. A control whose group is deleted
shows as `Veh_old (missing)` and comes back when the group does; an
assignment for a sample that is no longer plotted collects under **Unused
assignments** rather than disappearing. Renaming a group follows it through
every assignment that names it.

The axis title says how many controls are in play: one is named as usual,
two are both named, and three or more read `vs own control` — with the CSV's
`fold_change_control` column carrying which sample used which.

A Batch Export panel inherits the per-sample mapping in force when you open
it, so a batch run reproduces the figure on screen, and its Control dropdown
says so: while the inherited mapping is what the panel will export, the dropdown
reads **Per-sample (from the plot tab)**. The mapping itself is edited on the
plot tab, not here — picking any single control in the panel switches that panel
to that one control and the inherited entry disappears from the list. A group member the inherited mapping does not
name is exported blank rather than falling back to one control, since the
panel's groups are its own and need not match the plot tab's. A control naming a replicate
set in a *different* batch group works: one group per condition, with the
control as its own group, is the layout batch export is for.

**CSV exports — additive schema.** Both the line and bar exporters
keep the standard `mean_<ch>_<metric>` and `err_<band>_<ch>_<metric>`
columns carrying the RAW values, and append four columns when
fold-change is active:

* `fold_change_mean` — normalized mean
* `fold_change_<sd|sem>` — normalized spread
* `fold_change_mode` — `control`, `t0`, or `control+t0`
* `fold_change_control` — **that row's** control (they differ under
  per-sample controls)
* `fold_change_outcome` — why the row is what it is: `ok`, `self`,
  `unmapped`, `control_unresolved`, or `control_no_sample`. All but the
  first two leave `fold_change_mean` empty, and this column is what tells
  a normalization that failed from one that was never asked for.

(Earlier versions of the bar CSV overwrote the raw mean column with
the normalized value; downstream tools that depended on that behaviour
should switch to reading the `fold_change_mean` column.)

**Events columns.** `events_total` keeps its long-standing meaning — the
integer count of events, summed across a replicate set's wells. The number the
Events panel *draws* is a mean, which is a different quantity and gets its own
columns:

* `events_per_replicate_mean` — the plotted value
* `events_per_replicate_<band>` — its spread across replicates, empty when
  there was only one and nothing could be computed
* `replicate_unit` — `well` or `fov`, and empty on a row where nothing
  was measured: a single well with Aggregate-FOVs off, or a member that has no
  point at that timepoint at all

The unit column matters because nothing else in the row records whether
Aggregate-FOVs was on, which would leave the other two ambiguous. With the
toggle **off**, the mean is over the set's wells (`well`), and a single well —
which is not a replicate aggregation — reports its own count with the spread and
the unit left **empty**; a `0.000000` there would read as "the replicates
agreed" on a row that had no replicates. With the toggle **on**, all three
columns describe the fields: the mean is the per-FOV mean the panel draws, its
spread is the field-to-field one, and the unit reads `fov` — for a single well
as much as for a set, since a well's fields are its replicates.

**`cells_total` is a cell count, not a denominator.** It is the cells the row was
computed from: one well's at that timepoint, or the sum across a replicate
set's wells. On a set's row it is **not** what `fraction_above_threshold` was
divided by
— a set's fraction is the mean of its wells' fractions, so
`events_total / cells_total` matches it only when the wells contributed
equally many cells. The cell is empty only where there is no count to report.

**Fraction columns.** `fraction_above_threshold` is the plotted fraction and
`fraction_<band>` is the spread the Fraction panel bands the curve with — the
same pair on the line and bar CSVs. It is empty, never `0.000000`, when nothing
could be computed: one well with Aggregate-FOVs off has a single sample of the
fraction and nothing to vary across.

**Every error column in every export follows one rule.** A spread that was
measured is written, including a spread of exactly `0` — that says the
replicates agreed. A spread that could not be computed is an **empty cell**,
never `0` and never the word `nan`: a spreadsheet reads `nan` as text, which
stops the whole column being numeric and quietly drops the series from any
chart built on it. This holds for the line, bar, Heat Map, Scatter (Wells view)
and Response CSVs alike, from the tab's own Save menu and from Batch Export.

The rule reaches the **fold-change** columns too. `fold_change_<band>` is
written only for a row that has a `fold_change_mean`: where the control could
not be resolved the normalization did not happen, so both cells are empty and
`fold_change_outcome` says why. An infinity — which dividing by a control that
reads zero can produce — is not a measurement either, and is blank in both.

And a row that measured **nothing** says nothing: a member with no data at a
timepoint leaves every value, every spread and every unit cell empty rather
than reporting the placeholder its collector carries.

**And every file says what its error is over.** SD across wells and SD across
fields are different numbers, so a file carrying one names the unit: the line
and bar CSVs in `replicate_unit`, the Heat Map, Scatter (Wells view)
and Response CSVs in `spread_unit`. Which interval it is — SD, SEM, or a 95%
CI — is in the spread column's own name (`fraction_sem`,
`gfp_mean_intensity_sd`, `x_ci95`), so no file has to restate it.

**Statistical consistency.** The control denominator uses the same
averaging statistic as the displayed bar / curve — mean-of-per-well-means
for rep-set controls, single-well aggregation for solo wells, per-FOV
pool when the Aggregate-FOVs toggle is on. Earlier versions mixed
statistics across numerator and denominator, which produced biased
ratios; bar / curve values for fold-change vs multi-well controls may
shift slightly after this fix.

### Bar Plots

**What it shows.** Per-well summaries of a metric at one or more timepoints, as
grouped **bars**, a **beeswarm** of individual cells, a **violin** of the
per-cell distribution, or a **histogram** of it.

- **Needs** — at least one selected well and a channel. The **Timepoints**
  button (reads e.g. `Timepoints: 3/8 selected`) fills from the selected wells'
  `timepoint_hours`; tick any set.
- **Channel** opens on the first fluorescence channel. A run that segmented on a
  phase (brightfield) image lists that channel last: its "mean intensity" is the
  brightness of a brightfield image, not a fluorescence measurement.
- **An ON threshold nobody set** on the segmentation channel cuts nothing (it
  starts at 0), so *Fraction of cells above threshold* would be 1.0 and *Events
  above threshold* the cell count for every well. Those two panels then say
  "ON threshold not set — every cell counts as above it" instead of drawing bars
  (Line Graphs does the same). Set a threshold — even 0, on purpose — and they draw.
- **Statistics** (a `›` row on the band, opening on the Data tab) — what each
  column's number is:
  - **Pooled** — collapse each replicate set's wells into one column (off = one
    column per well). For **bars** this averages the per-well means; for
    **beeswarm** / **violin** / **histogram** it pools every cell across the set
    into a single distribution. Enabled once ≥1 replicate set is active.
  - **Error Band** (SEM / SD) and **Spread** (FOV) — the same app-wide toggles
    as on Line Graphs; the row, captioned *Statistics*, reads what is in force,
    e.g. `SEM · per well ›`.
- **Controls** (the **Display** menu gathers the view options):
  - **Grouping** — how bars are grouped (default *Well*; a replicate set groups
    its members).
  - **Show** (Bars / Beeswarm / Violin / Histogram) — how each column is drawn:
    its mean (or median) with its spread, every cell as a dot, a smoothed
    density of its cells, or its cells binned into a vertical histogram
    mirrored about the column. One choice at a time, so the selector always
    says which is on. **Smooth** appears only under Violin and tunes the KDE
    bandwidth; **Bins** (2–200, default 30) appears only under Histogram.
  - **Histogram** is built so its widths compare across columns: every
    column's bars sum to 1 (a column of 90 cells and one of 2,500 are read on
    the same scale), every column is binned on one set of edges spanning the
    figure, and the widest bar in the figure fills its slot with every other
    bar measured against it. A note at the top right says so — e.g. *30 bins ·
    widest bar = 23% of a column*. A count metric (smFISH spots) bins on whole
    numbers, one bin per value when the range fits; with **Style → Y log**
    on, the bins are log-spaced and the note counts any values ≤ 0 that a log
    axis cannot place. A column with fewer than three cells is drawn as its
    values — every one of them — and so is a violin's column whose cells all
    hold one value. Under a fold change the bins are of the scaled values.
  - **Show significance** (a switch) — draw pairwise significance brackets from the
    comparisons the [Statistics](#statistics) tab has run. A bracket appears
    over the two bars its comparison was computed from, whether those bars are
    replicate sets or individual wells — a group holding a single well brackets
    that well's own bar.

    **Comparisons accumulate rather than replace each other.** Each run is
    stored under the channel, timepoint and statistic it was run on, so testing
    a second channel does not discard the first, and a Mean test and a Fraction
    test of the same bars appear together on their two panels. Re-running one
    configuration replaces that one; the others stay. Changing the Statistics
    tab's selectors sets up the *next* test and leaves the stored ones alone —
    the results panel clears, because it shows one run at a time.

    A bracket is drawn only where a stored comparison describes what the bars
    show. The Statistics tab carries its own **Channel**, **Property** and
    **Timepoint** selectors, separate from the Plotting band's, so what you are
    looking at and what you last tested drift apart in ordinary use — and a
    comparison drawn over data it wasn't computed from would be worse than no
    comparison at all. So the panel asks the store for the runs whose channel,
    metric and timepoint fit the bars in front of it, rather than checking
    whichever run happened to be the most recent: switching the plot to another
    channel shows that channel's own comparison, not none.

    Nothing is drawn when that lookup comes back empty — no comparison stored on
    this channel (the note names the measures the store does hold), none at this
    timepoint (it names the timepoints it has), or none at all. Nor when a
    comparison is found but cannot be placed: a group spread across several bars
    has no single bar to sit over, and the note suggests pooling replicates so
    each compared group is one bar. A Fraction test looked at on a figure with no
    Fraction panel, and a build with the Statistics feature left out, say so in
    the same way.

    **Violin**, **Beeswarm** and Style → Statistics → **Show: All points**
    draw per-cell points instead of bars, so there is no bar for a bracket to
    sit on and none is drawn in those modes. "All points" is the one worth
    knowing about: it is a sidebar setting rather than a visible mode switch, so
    turning it on makes the asterisks disappear from what still looks like the
    same plot.

    **Whenever they are withheld, the panel says why**, in small type in its
    top-left corner — naming the measures the store holds against the one the
    bars show, the timepoints it has against the one drawn, or the per-cell mode
    that is on, so you can see which control to move. It is on the figure rather than in the status line so that it cannot outlive the thing it describes — it is redrawn with the plot, so if the note is there the reason is true right now. The note is part of the
    figure, so a copied or exported plot carries it too: a plot with no
    asterisks never leaves you guessing whether a comparison was withheld or
    simply never run. With **Show significance** off, nothing is drawn and nothing is
    said — that absence is the one you asked for.

    The brackets stack above the tallest bar, and they respect an axis limit
    you set for that panel: if you have typed a **Y max** under
    Style → Axes, they are fitted underneath it rather than drawn above it
    where the limit would hide them. If the limit leaves no room above the bars
    at all, the panel says so instead of annotating nothing.

    Changing any of the Statistics tab's test settings — **Channel**,
    **Property**, **Statistic**, **Test** or **Timepoint** — clears the results
    panel, which shows one run at a time. It does **not** discard the
    comparisons already stored: each of those still describes its own channel
    and timepoint, and still draws over the bars it was computed from.
  - **Label** — what the text over each significance bracket says. *Stars (\*)*
    is the familiar asterisk code (`***` below 0.001, `**` below 0.01, `*` below
    0.05, `ns` otherwise) and is the default; *p-value* prints the number
    itself, to three significant figures; *Stars + p-value* prints both, as
    `* (p = 0.0312)`. The picker is usable once **Show significance** is on, since
    that is when there is a bracket for it to change.

    The stars are conventional on a figure, but they are buckets: `***` covers
    everything below 0.001, so a p of 9e-4 and a p of 3e-40 draw identically.
    Print the number when a reader needs to tell those apart, or when a journal
    asks for exact p-values. The Statistics tab's own results panel prints the
    same number in the same spelling, so the figure and the text agree.

    Two things the label will not do. A p-value the Statistics tab adjusted for
    multiple comparisons is printed as **`p_BH`**, the same name that tab's
    report gives it — the raw `p` and the adjusted one are different claims
    about the same pair, and with three or more groups the raw one overstates
    the result. And a p-value that came back as a flat zero, meaning the test
    underflowed what a floating-point number can hold, is printed as
    **`p < 5e-324`** rather than as `p = 0`: a probability of zero is not
    something a test can measure, and the honest statement is a bound. Every
    p-value the number system *can* hold is printed as itself, however small.

    **Numbers need room, and past a point a panel runs out.** Each bracket sits
    on its own level above the bars, so the panel is divided into one row per
    comparison — fine for an asterisk, which is a single glyph, and not fine for
    a whole expression once there are enough rows. Above roughly six compared
    groups the brackets keep their p-values only if the panel is tall enough;
    where it is not, they fall back to stars and the panel says so in its
    top-left corner. Nothing is dropped but the precision, and you are told it
    was — compare fewer groups, or make the plot taller, to read the numbers.
  - **Order** ▸ **Reset** — restore the default order after you **drag bars to
    reorder** them.
  - The shared [Fold-change](#fold-change-normalization) dropdowns, applied in
    all three view modes.
- **Optimal use** — reorder so your control condition reads first; switch to
  violin / beeswarm when the story is spread or per-cell scatter rather than a
  mean; normalize vs a control well or replicate set to put every bar on a
  fold-change axis.

### Line Graphs

**What it shows.** A metric over time as three stacked panels — **mean ±
SD/SEM**, **fraction above threshold** (fraction-on), and **N events** — plus a
CDF. For a replicate set, **N events is the mean of its per-well counts**, the
same way the mean and fraction panels average their wells, so all three panels
describe one well's worth of signal and the three can be read together. A
two-well set of 5 events each plots 5, not 10. The Bar Plots tab reports the
same number, so the two tabs can be compared directly; the cross-well total is
still exported (see below).

A timepoint at which no cell is above the ON cutoff is drawn at zero on the
fraction and N events panels, for a well and for a replicate set alike: nothing
ON is a measurement. The mean panel has no point there, because the mean is the
average intensity of the ON cells and there are none to average.

- **Needs** — selected wells spanning more than one timepoint to see a trend
  (single-timepoint data draws a single point).
- **Controls** (under **Statistics**, a `›` row on the band) — the **error band** (SEM / SD); the
  **per-FOV spread** toggle, which treats each field of view as a replicate so
  the band reflects field-to-field variability (for a multi-well group every
  FOV across *all* its wells is pooled as an independent replicate — see the
  pseudo-replication note under [Statistics](#statistics)); with replicate sets active the toggle stays live and
  computes each set's spread across the FOVs of its wells; the shared
  [Fold-change](#fold-change-normalization) dropdowns (all three panels — mean,
  fraction-on, and N — normalize together).
- **Optimal use** — turn on FOV spread when you have several fields per well
  and want the error band to reflect field-to-field variability; normalize vs
  **t0** to collapse every curve to a shared start of 1.0 for shape comparison.
- **Keys.** The Mean panel's key names every trace, and the CDF panel's names its
  traces and the threshold line. The Fraction and N panels draw the same traces in
  the same colors, so they draw no key of their own until you right-click the
  panel, which shows or hides its key (right-click again to hide it).
- **What the screen draws, and what a file gets.** Two shortcuts keep a
  full-plate selection responsive, and both are screen-only. Each panel's key
  names the first twelve traces and ends with a row saying how many it did not
  list — a legend with one entry per well of a 96-well plate overruns the panel
  it is meant to annotate, and drawing it costs more than drawing all of the
  data. Every trace is still plotted, and hiding one is still the way to read a
  crowded plot. The CDF panel is drawn from a sample of each well's cells rather
  than all of them; the count printed beside each curve is always the well's real
  one, never the sample's.

  **Exporting repaints the figure at full detail first**, so a saved image, a
  copied vector, a plot filed in Saved Plots and a batch export all name every
  trace and draw every cell — from this tab's own **Share ▾** menu as much as from
  the Batch Export tab. You may notice the plot flicker as it redraws during an
  export; that is the full-detail repaint, and the screen version comes back
  afterwards.
- **What the exported data file holds.** The tab's **Share ▾ → Save plot
  data…** writes one row per **drawn curve** per timepoint, so a file describes
  the figure beside it. With replicate sets active a row is one set, and the
  `replicate_set` / `wells` / `well_names` / `n_wells` columns say which wells
  it pooled; with wells selected directly a row is one well, under `well` /
  `well_name`. Beside the mean and its spread each row carries the fraction and
  its spread, the integer event count, the mean event count with its spread and
  the unit that mean is over — the same quantities the Bar Plots tab reports,
  under the same column names a Batch Export line run writes, so a script that
  reads one line CSV reads them all. Their exact meanings are under
  [Fold-change normalization](#fold-change-normalization).
- **When a spread can't be computed** — a bar or band with only one replicate
  has no spread to show. That is *not* zero, and the app no longer draws it as
  though it were: the bar carries a small **`n/a`** marker, and the exported CSV
  leaves the `err_…` cell **empty** instead of writing `0.000000`. A bar with no
  marker and no whisker (with error bars switched on) means the spread really is
  too small to see.
- **Remote runs: what the log shows while it stages** — before anything uploads,
  a remote run reads your input archives and builds the smaller set it is
  actually going to send (only the channels you selected — chosen by the filename
  schema's channel position exactly as the run groups them, so a file whose
  experiment name or channel merely contains a channel's text, such as `eGFP` for
  `GFP`, is not sent — and with **incremental** only the fields not already
  processed). The log narrates it: `scanning input`,
  `planning N well archive(s)`, then one `staged (i/N)` line per well that had to
  be rebuilt. A well with nothing new to process is skipped entirely, and a well
  whose archive is already exactly what would be sent is uploaded from your input
  folder untouched — nothing is copied to your local disk for it, and the log
  says how many archives took that route. Only wells that genuinely lose
  something (a channel you did not select, or fields **incremental** has already
  done) are rebuilt, into the app's scratch folder unless the *Scratch folder* field
  says otherwise. If your data is on a network or external drive, this pass reads
  only the images it will upload, so it is roughly as fast as the upload itself.
  Whether an archive counts as unchanged is judged on its images only, so the
  `.DS_Store` and other stray files a zip picks up never cause a rebuild.
- **If the app dies, the error dialog holds the whole traceback** — open
  *Show Details* and copy it; that text names the exact line that failed and is
  the single most useful thing to put in a bug report. It is also written to a
  log file, whose path the dialog gives you: `allwell-boot.log` in the app's
  own folder — `%LOCALAPPDATA%\allwell` on Windows, `~/.allwell` on macOS and
  Linux. Only if that folder cannot be written does it fall back (on Windows to
  `~/.allwell`), then to the system temp folder. That
  file is normally rewritten each time the app starts, **but a copy carrying a
  crash is kept** — as `allwell-boot.log.1`, `.2`, `.3`, newest first — so
  relaunching to try again no longer throws away the record of what went wrong.
  On a Mac the folder is hidden (it starts with a dot): in Finder use **Go → Go
  to Folder…** and type `~/.allwell`, or press ⌘⇧. to show hidden files. It is
  *not* `~/Library/Caches`, nor the `~/.cache/allwell` earlier versions used. The application log drawer (⌘L, or the terminal
  icon at the right of the status bar) names the exact path at its top. The
  files called `bootstrap-….log` beside it are from setting up remote hosts,
  not from the app crashing; they always land in the same folder as the crash
  log, and each one records the crash log's path and whether that file existed
  at the time (`app boot log: … (exists)` or `(MISSING)`).
- **If the app vanishes without any dialog** — most often macOS ending it for
  using too much memory while opening a very large dataset — there is no
  traceback to show, because the system stopped the process from outside. The
  log of that session is still kept as `allwell-boot.log.1`, with a note at the
  bottom saying it never shut down cleanly; while a dataset opens, the log
  records each phase of the load (`dataset load: Restoring channels and gates` and
  so on), so its last lines say how far the load got. The next time you start
  All-Well, the application log says the previous session ended this way and
  names the file — send it with the report, together with how much memory the
  Mac has.
- **If the app stops responding** — a load stuck on *Loading 7/61* that never
  moves on, say — wait at least 30 seconds before quitting it. After 30 seconds
  without a response, All-Well writes what every part of it was doing at that
  moment into the same `allwell-boot.log`, which says exactly where it is stuck;
  if it recovers, the log adds how long it was unresponsive. While a dataset
  opens, the log also names each well's file just before reading it
  (`dataset load: reading measurements_C05.csv.gz (7/61)`). Send the file with
  the report. `ALLWELL_HANG_DUMP_S` changes the 30 seconds; `0` turns this off.
  If a message like *"Timers cannot be stopped from another thread"* appears,
  the same log also records which part of the app caused it — send that file
  with the report, even if the app did not close.
- **You can look at the finished wells while the rest are still running** —
  Analyze and Review are two panes of one window, and the run is a separate
  process (or on the cluster), so switching to Review does not touch it. Open
  the run's output folder there and you get every well that has finished so far;
  press the refresh button in the title bar to pick up the ones that have
  landed since. Wells that have not finished yet are simply absent. Nothing is
  read half-written: each well's CSV and `_out.zip` appear complete or not at
  all. On a remote run the plate becomes openable a few seconds after the job
  starts on the cluster (not when it is still queued); until the run ends, the
  dataset description it reads is the running job's own, which for a batched
  run covers that batch's wells rather than the whole plate — so the timepoint
  and FOV lists can be short until the run finishes.
- **Remote runs: what came back, in a file you can read later** — a remote run
  writes `remote_fetch_report.txt` into the output folder listing every well the
  remote produced output for and what happened to it: `fetched`, `skipped`
  (with the reason its local copy was judged already complete), or
  `never-announced` (no completion marker was seen for it, so nothing was
  pulled). The run log says the same thing while it runs, but the log drawer
  closes and this does not — if a well's numbers look like the previous run's,
  this file is the first thing to read.
- **Zip Loose Folder in place: the folders go away as they are packed** — the
  in-place mode groups your images into per-well folders and packs each into a
  `<well>.zip`; each folder's TIFs are deleted as soon as its own archive is
  written and read back holding every one of them, at its size, with its data
  intact, so the source folder never holds two full copies of the plate. If the
  archive does not read back whole, that well's TIFs are all kept and the run
  stops with an error naming the well. A folder is kept in two cases: it contained
  no TIFs (nothing was packed, so nothing replaces it), or that well already had a
  zip from an earlier run (that archive is yours and was not checked against the
  folder). If a run dies partway, the wells already
  packed keep their archives — run it again and it picks up from there.
- **"N well(s) are incomplete" at load** — those wells' results cover fewer
  fields of view than their input holds: FOV-groups failed during the analysis
  run, and the well still wrote a CSV and an `_out.zip` from the ones that
  succeeded, so nothing about the files looks wrong. Every per-field number for
  those wells describes only the fields that made it through. The run records
  this itself now, and the analysis log names the failures; the per-FOV
  tracebacks are in `<output folder>/errors/`. The usual cause is the scratch
  disk filling mid-run — **scratch is not the folder your data is in**, it
  defaults to your home drive, so a dataset on a roomy external disk can still
  exhaust a full internal one. Free space (or point the Analyze tab's **Scratch
  disk** field at the roomy volume) and re-run with **incremental**, which
  reprocesses only the missing groups and merges them in.
- **"N timepoint(s) not addressed — see QC Triage" at load** — a nanowell well with timepoints the run
  reached but did not address (no lattice found, or no address under these settings); a nanowell well also
  missing timepoints the run never reached is counted in the "incomplete" message for those only. Nothing
  failed and running the well again alone will not change it; **QC Triage** lists the timepoints and why. This is
  said on its own line, apart from the "incomplete" message above, which stays for FOV-groups that failed; a
  dataset with both gets both, in one notice.
- **"No space left on device" when there is clearly space free** — the yardstick
  is misleading rather than the disk. Your `in/` archives are compressed, and
  nothing else in a run is: while a well is being processed its staging holds
  about six intermediate images per field of view, all uncompressed, for as many wells as are running at once — and every finished
  `<well>_out.zip` stays on the output volume for the rest of the plate. A run
  can therefore need many times the size of its own input folder, and it can
  start with room and run out at the fortieth well. Three things say so rather
  than leaving you to find out: before it reads an image the run sizes
  itself against the volumes it will write to and warns (or, if there is not
  room for even one well, stops — see **Start even if the disk looks too
  small** under Advanced ▸ Performance for when that refusal is wrong and how to
  overrule it); as wells complete it measures what they
  actually wrote — only what this run added, so results already in the output
  folder from earlier batches or an earlier run do not count against each new
  well — and warns once if the rest of the plate will not fit; and if a
  volume does fill, the error names *which* volume and how much is left on it
  instead of the bare system message. Free space, or point **Scratch folder** at a
  roomier volume, and re-run with **Fill in what's missing** — the wells already written are
  complete and are not redone.
- **"Unusable FOV labels" at load** — a warning naming specific wells means those
  wells' rows carry no usable field-of-view label, so all their fields pooled
  into one and nothing per field can be computed for them: no error bars, and
  the **N events** panel shows no bar rather than a total pretending to be a
  per-field mean. Their mean and fraction-on are unaffected — those don't depend
  on the field labels. The cause is upstream, in the analysis run: the image
  filenames didn't split into as many parts as the **filename schema** has
  fields, so the pipeline had no field token to record (it now warns about this
  during the run too). Re-run those wells with a schema matching their
  filenames to restore per-field statistics.

### Response Curves

Plots a measurement against a **number you varied** — concentration, seeding
density, MOI, temperature, how long you pre-treated for. A serial dilution is
one case of it, which is why the tab is not named for one.

The x axis comes from a **Number** variable you defined on
[Home → Sample Map → Variables](#variables): define it, fill it onto the plate, then pick it
under **X** in the band. Until a Number variable exists the tab says so and
points you there — there is nothing for it to plot.

One point per group, at that group's value, with error bars across its
replicates. Groups come from the same place every other page's groups come
from, so this tab and the Bar tab always agree about what a member is.

**Group by works here, and it splits the curves.** Picking a variable under
**Group by** on the band pools the plate by it everywhere — and on this tab a
member has to be one point, so the pooling is by *that variable and the dose
together*: `Group by: Cell line` against a dose series gives one point per
(dose, cell line) and one curve per cell line. That is the same picture the
**Series** control draws, reached from the plate-wide control instead. If the
grouping variable and the dose are filled on wells that do not overlap, the
curves fall back to your own groups and the figure's title says so rather than
leaving the band claiming a grouping that is not on screen.

**You do not need groups.** If you have not defined any saved selections, the wells
you have lit on the plate are the points — one each, at its own value, exactly
as the Bar and Line tabs treat them. A variable is filled onto the plate well by
well, so a well carries its value whether or not anybody grouped it. Grouping
wells is what pools replicates into one point with an error bar across them; a
lone well is a single measurement and is drawn without one.

**What the curves measure.** This tab has its **own** Channel and Property
controls, like the aggregate Scatter tab — and its Property list includes
two entries the shared band cannot offer: **Fraction above threshold**, the
proportion of cells above the ON cutoff, and **Events above threshold**, the
number of them. The events count is the same number the Bar and Line Events
panels draw — for a group of wells, the mean of each well's count (or each
field's, with the per-FOV spread on), with the error bar across them — so a
two-well group counting 27 and 33 plots 30. The fraction or the count is often
the readout a dose response is really about. The axis label follows what you
picked, and a fit works on any of them. Under fold change, a count is divided
by the control's count.

Because they are this tab's own, changing them here does not move Bar, Line,
Distribution or Heat Map. Until you touch them they follow the channel and
property you picked on the band, so a tab you have never configured is showing
the same measurement as everything else. The band's own Channel, Property and
ON-cutoff controls step aside while this tab is on screen — as they do on the
Scatter tabs — so the row carries one of each rather than two. The ON cutoff
the **Fraction above threshold** and **Events above threshold** properties
count against is the one on
[Home → Cell Gating](#cell-gating).

If you also turn on fold change, note that a control with **nothing** above the
threshold has a fraction of zero, and dividing by it is undefined. The figure
says so in as many words rather than reporting a missing control — switch the
operation to subtract, or plot the raw fraction.

**Error bars with one well.** Set **Spread** to **FOV** under **Statistics**
and each field of view counts as a replicate, so a condition run in a single
well still gets an error bar. Left on the default, spread is measured across
wells and a one-well condition has none — the caption under the figure names
the unit, because "add another well" and "add another field" are different
fixes. The exported CSV carries a `spread_unit` column beside `n` for the same
reason: `n` counts the condition's wells, and with FOV spread on the error bar
is taken across fields, so the two are not the pair you would combine to
recover a standard deviation.

**Several curves on one plot.** The **Series** button beside **X** opens a
checklist of the plate's other variables and splits the groups into one curve
per value — tick `Cell line` and a dose series run on HeLa and U2OS is drawn
as two curves rather than one line doubling back at every dose.

**Tick more than one and they cross.** `Cell line` and `RNA` together give one
curve per combination, labelled `HeLa · shGFP`, in the order you ticked them —
so ticking `RNA` first reads `shGFP · HeLa` instead. The button says what the
figure is split by once the menu is closed, and **None** at the foot of the
menu clears the lot.

**Group by** is a further, outer layer, for when you want the whole app pooled
that way rather than just this figure: it is the plate-wide control, so
grouping by `Cell line` there and adding `RNA` here gives the same four curves
while the Bar tab and Statistics pool by cell line too. Naming one variable in
both places is not an error — the second mention is ignored rather than
doubling the label. Color tells you the series and the dash pattern
tells you the timepoint, so with two cell lines at two timepoints you get four
curves in two colors and two dash patterns, and you can see at a glance which
share a cell line and which share a moment. For a figure that has to print
without color, Style → **Colors** switches the series onto shades of grey
and distinct markers and leaves the dashes to the timepoints — see
[Curve colors](#curve-colors--series-or-grey). Each curve is fitted on its own,
with the same model and the same pinned plateaus, so their EC50s are
comparable — which is the only reason to overlay them. The variable already on
**X** is not offered, since a series on the dose axis would be one curve per
dose with a single point on each. A group the series variable does not cover —
wells with no `Cell line`, or a group whose wells disagree about it — gets its
own curve, named for what is missing rather than quietly joining one of the
others.

**The title reads like the other tabs'.** It names the channel and Property
being plotted, whether the error bars are SD or SEM, and which timepoints are
drawn — the same clause the Bar Plots and Line Graphs titles carry, in the same
words — then the variable on X, and any note about wells the grouping left out.
It is the part of a figure that survives Save, so a plot in a folder six months
later still says what it is of and when it was measured.

**The axis picks itself.** If your doses span two decades or more the x axis
opens logarithmic, because a 0.1–10 µM series on a linear axis puts three
quarters of its points in the leftmost tenth. Every dose gets its own tick
rather than the decades matplotlib would otherwise label.

**A zero dose is drawn, off the scale.** Log axes cannot show zero, and the two
usual outcomes are both wrong: dropping the point makes a figure that is missing
its vehicle control look complete, and nudging it to some small positive number
states a concentration you never administered. It goes in its own column to the
left of a dotted break, ticked `0`, and it is left out of any fit.

**Which timepoints are drawn is this tab's own choice.** It opens on the one
timepoint the rest of the app is focused on, because a twelve-timepoint plate
opened as twelve overlapping curves per condition is not a plot anyone can
read. Add more from the **Timepoints** button, whose own label carries the
count of how many of how many are ticked (`Timepoints: 2/5 selected`), and
which offers **All** and **None** at the bottom of its menu. Changing them here
does not move the Heat Map or the Distribution tab.

A plate whose filenames carry no timepoint at all is a single timepoint of
`0`, listed and ticked like any other, so the tab draws it rather than
reporting that there is nothing to draw.

The picker reconciles with the plate every time it opens: timepoints you have
ticked or unticked keep your answer, and any the plate has that you have never
been asked about are added unticked. So a figure saved before the plate's
timepoints were readable offers all of them now, rather than staying pinned to
the one it was saved with.

**What could not be plotted is named on the figure.** A group whose wells hold
two different doses, and a group containing a well with no dose at all, are two
different mistakes with two different fixes, so they are counted separately in a
caption under the axes — not only on the status line, which does not travel with
a saved figure. The exported CSV carries a row for each of them too, with an
empty x and the reason, because a spreadsheet is exactly where someone counts
rows and believes the total.

**A figure with nothing on it says why.** Empty axes are the same answer to six
quite different situations, so instead the tab writes which one it is, and where
to fix it: no Number variable picked, no timepoint ticked, nothing selected on
the plate at all, no group filled in yet, groups whose wells disagree, values
that are not numbers, or a timepoint at which nothing was measured. The last two of those look identical on a blank
plot and have nothing to do with each other.

#### Fitting a curve

**Fit** in the band offers two models, and neither is on by default — a fitted
line through points is an assertion about the shape of the response, and it
should be yours rather than something you find already drawn.

- **4PL**, the four-parameter logistic: bottom, top, EC50 and slope all fitted.
- **Hill (bottom = 0)**, the same curve with its floor pinned at zero. The right
  model when your assay's zero is a real zero — a background-subtracted
  readout — and letting the bottom float would buy a better-looking fit by
  inventing a floor the experiment says is not there. It also needs one fewer
  dose than the 4PL, because a pinned parameter is not a fitted one.

Leave **Top** and **Bottom** blank to fit them, or type a number to pin a
plateau you already know — 100 on a normalised assay, 0 on a subtracted one.
Whatever you set applies to **every curve on the figure**: two timepoints fitted
with independently floating tops produce two EC50s that cannot be compared, and
comparing them is the only reason to draw both at once.

The curve is fitted against **log₁₀ of your x**, whatever scale the axis is
showing. Decade-spaced doses fitted in linear x weight the top dose almost
exclusively — the residual at 10 µM is a hundred times the residual at 0.1 µM
for the same proportional error — so a linear fit is effectively ignoring the
bottom half of the curve, which is the half that decides the EC50.

The EC50 appears in the legend entry for its own curve, with a 95% interval that
is **asymmetric**: it is symmetric about log₁₀(EC50), so the upper arm is longer,
which is the truth about a dose estimated on a log axis. A single ± would claim
a lower bound the fit does not support. The same numbers go into **Save plot
data…**.

**Comparing conditions.** With a fit on and the curves split into series (for
example one per cell line), **Compare EC50 to** on the Fit page picks a
reference series. Every other curve's EC50 is then reported as a multiple of
the reference's EC50 *at the same timepoint* — `EC50 ×4 (2.6–6.1)` means that
curve needs about four times as much to reach its half-maximal effect, with a
95% interval. The comparisons go under the axes and into **Save plot data…** as
`ec50 shift` rows, with the reference's own row reading `reference`. A
comparison that cannot be made — either curve has no fit, or the reference has
no curve at that timepoint — is listed with its reason. The comparison is most
meaningful when the curves have similar slopes, and the fit settings are shared
by every curve, so all EC50s are fitted on the same terms. Batch Export does
not include the comparison.

**When the data will not support a fit, you get an em dash and a reason** —
never a number. `EC50 — (no fit)` appears in the legend and the reason under the
axes, and no line is drawn. The five reasons are:

- **too few distinct doses** — the caption says how many the model needs.
  Replicates at the same dose do not count; three wells at 1 µM are one dose.
- **the response is flat** — nothing changed, so there is no half-maximal
  anything. Worth knowing that a flat line fits a 4PL *perfectly*, with the top
  equal to the bottom, at which point the EC50 is whatever the fitter started
  from. That number is not shown.
- **a parameter ran to the edge of its range** — usually the top or bottom
  plateau, meaning your doses never reached it.
- **the EC50 lies outside the doses you tested** — extrapolation, not
  measurement.
- **the fit did not converge.**

An interval can also be missing from a fit that otherwise worked, and it says
which: as many points as parameters leaves nothing to estimate an error from
(dose more, and it appears), whereas parameters that are not separable at these
doses will not be fixed by more of the same ones.

**Saving the plot keeps the fit.** A response plot sent to the gallery comes
back with its x variable, its timepoints, its model and any plateau you pinned —
the fit is the point of the page and none of it can be worked out again from the
plate.

If the axis went logarithmic because your doses span two decades rather than
because you asked, the caption says so and points at Style. Until you give
an answer of your own the switch there shows what is on screen, so an axis the
tab chose reads as log rather than contradicting the plot above it; once you set
it either way, your answer stands and the doses stop deciding.

**A log axis cannot start at zero.** If you set a limit of 0 — the natural
floor for a *fraction*, which runs 0 to 1 — on an axis you have also set to
logarithmic, that bound cannot be drawn: the logarithm of zero is undefined.
The upper limit you typed is kept, the floor is chosen from the data, and the
log drawer says so. Type a small positive floor instead (`0.01`, say), turn
the log scale off for that axis, or press **Auto scale** to hand the range back
to the plot.

**Style → Limits & scale → Log base** sets what that axis is logarithmic
in. **10** is the default, with **2**, **3** and **e** on the list, and you can
type any other number above 1. The base does not move the points relative to one another
— every base is the same axis stretched by a constant — so what it changes is
the spacing you read the gaps against, and on a response curve it also decides
where a zero dose sits: one step of your base below the lowest real dose, behind
the dotted break, rather than always a factor of ten. The field applies to any
figure's log axes, not only this tab's; on a plot ticked at decades (most of
them) picking base 2 re-ticks it at the powers of two. That includes the
Scatter Plot's log axes, which are drawn as log(value + 1) so a zero stays on
the axis: the label names the base (`(log₂, +1)`, `(ln, +1)`), and the ticks
sit at 0 and the powers of that base (every second, third… power for a base so close
to 1 that marking each would crowd the axis). When the values shown lie within one power of the base — cells from
100 to 135, say — a log axis, plain or log(value + 1), is ticked at round numbers across them (100, 110, 120, 130)
instead, since the powers would leave a single tick to read every point against. On the Scatter Plot's nanowell points, an
axis whose values include anything below zero (a shrinking nanowell's log₂ fold
change, a negative growth rate) is drawn linear instead, since log(value + 1)
cannot place it, and the footer says how many values made it so.

#### Fold change on a response curve

The band's **Fold change** page is the same one the Bar and Line tabs carry,
over the same shared setting — a control picked on one is picked on all three,
and the y-axis label says what it was normalised by so a normalised number is
never sitting under a raw label.

**vs t0 needs more than one timepoint drawn.** With one, every point is its own
baseline and the whole figure would be a flat line at 1.0, so the tab declines
it and says so under the axes rather than either obeying it or ignoring it
quietly.

Where a control could not be resolved — it names nothing loaded, or it has no
sample at a timepoint — the affected points are named under the axes rather
than dropped, because a curve that stops at its third dose looks exactly like a
plate that was never dosed higher. A point whose error bar could not be
propagated is counted too: no bar at all, rather than a zero-length one, which
would read as perfect agreement between replicates.

**There is no per-well mode here.** A dose is a property of a condition, so one
point per well at the same x would be a scatter of replicates rather than a
curve. If you have turned pooling off for the Bar tab, this tab still pools and
says so on the figure — the two pages would otherwise disagree with nothing on
either to explain why.

### Scatter Plot

**What it shows.** Two views, chosen with the **Points** toggle at the left of the
controls row — **Each observation** (one point per cell, X vs Y feature; one per
nanowell under *Observations: Nanowells*, below) and **Per well** (one point per
well/timepoint). Cells can be colored **by well** or, via **Color by time**, by
timepoint.

On a nanowell plate the X-axis and Y-axis pickers also list **Nanowell (of this
cell)** — *Nanowell ▸ Cell count*, *Nanowell ▸ Confluence* and the rest: each cell
takes its own nanowell's value at its timepoint, so you can plot a cell's GFP
against how crowded its nanowell is. A cell with no nanowell address has no value
there and is not drawn.

Each axis dropdown keeps one width whatever is chosen in it — as wide as its
longest entry — so the row does not shift as you change metrics, and its list
opens wide enough to read every entry in full.

The Channel, Property and ON cutoff controls that the other plot tabs share
disappear from the controls row here, and the Points toggle takes their place.
That is because this tab picks its channels per axis, from the X-axis and
Y-axis dropdowns below — the shared controls have nothing to act on. Each axis
still uses its own channel's cutoff from Cell Gating; since the quick-edit is
hidden here, that tab is where you change it.

In **Wells** view, a plot that comes back empty says which of the two reasons it
is empty for: no cells at the timepoints you picked, or cells that were all cut
by an axis's ON cutoff — naming the channel, the cutoff and how many of how many
cells it kept.

- **Needs** — a well selection, a **Channel**, and an **X-axis** and **Y-axis**
  metric (any intensity, ratio, or `shape_*` column) chosen from the axis
  dropdowns. A **Timepoints** multi-select button (reads e.g.
  `Timepoints: All 5 selected`) restricts the frames drawn.
- **Per-cell controls** — X-axis / Y-axis / Channel pickers inline, with
  **Layout** (*Overlay* all wells on one axis, or *Separate axes* one panel per
  well), **Color by time** (one well → a single cloud's trajectory; several
  wells → auto-stacked one panel per well so the time-colored clouds don't
  overlap) together under **Display**; **Cells** (below) is on the
  band, beside the timepoints, because it changes which cells are plotted. **Show
  gates** is in the Appearance tab; **draw rectangular gates** by dragging
  on the canvas.
- **Click a point to see that cell.** The cell opens in a panel on the right:
  one channel at a time, with the cell's boundary drawn in red, its well,
  field, timepoint and nucleus number in the title, and **Source** to switch
  between the raw and the corrected image. Its brightness is the same as in the
  [Cell Browser](#cell-browser) and the Image Table — typing a **Brightness
  min / max**, or dragging the slider between them and letting go, sets that
  channel's brightness in all three (while you drag, only this cell is redrawn),
  and **Auto** goes back to stretching each cell to itself; the line under the image says which
  one you are looking at. A cell that cannot be shown says why where the image
  would be (no segmentation mask for the field, the nucleus is not in it, or
  the plot is out of date and needs redrawing).
- **Highlight saved cells** (under **Display**, or **Highlight on scatter** in
  Cell Gating → Saved cells). Draws one saved set's cells solid in cyan over the
  rest of the cloud, which fades but keeps its colors. A line under the plot
  says how many of the set are shown and why the others are not (in wells you
  have not plotted, or filtered out here by timepoints, an axis floor, inclusion,
  gates or sampling), how many were lost to re-segmentation, and when the set is
  also excluded from analysis; the title says which set is highlighted. It
  changes no number. A saved plot remembers it, and says so if the set has been
  deleted since. The per-cell export gains an `in_saved_cells[<set>]` column (1 /
  0, blank for a well segmented again since the set was saved).
- **Cells: All | In gates** (on the band). This plot is the one place that shows the *whole* cloud even
  when your gates are filtering everything else — that is deliberate, because
  you draw the gates here and need to see what falls outside them to judge or
  resize a box. Choose **In gates** to plot only the cells inside the
  boxes shown here (**All**, the default, plots the whole cloud); the title gains a `· gate-filtered` tag so a copied or saved
  figure says which it is — and so a filter left on still announces itself. It filters against the boxes on screen, so it always
  agrees with what you are looking at, and it needs nothing switched on
  elsewhere. Two things to know: it is a *view* filter — it changes nothing
  about which cells other tabs count, which is the Cell Gating tab's job — and
  it steps aside while you are drawing or resizing a gate, so the cloud you are
  aiming at cannot vanish mid-drag. Gates drawn on a different X/Y metric pair
  are neither drawn nor applied here.
- **Aggregate controls** — X-axis / Y-axis pickers over aggregate metrics
  (e.g. *Mean Fluorescence*, *Fraction above threshold*, *Events above
  threshold*) with an **error band** (SEM / SD) on the points. *Events above
  threshold* is the number of cells above the ON cutoff — for a replicate set,
  the mean of its wells' counts, as on the Bar tab — and a well with none is
  plotted at 0 rather than left out, because zero is a measurement.
- **What the Wells view exports.** One row per well (or replicate set) per
  timepoint, with each axis's value and its error — the error column is the
  value column's name plus the interval, `…_sem` or `…_sd` — and a
  `spread_unit` column (`well` or `fov`) saying what that error is over. A point
  with one replicate — a single well, with **Spread** left on wells — has no
  error to report, so its cells are **empty**; the same points draw no whisker
  on the figure, in a batch export as well as on the tab.
- **Gates (definition).** Each gate you draw is auto-named (`Gate 1`, `Gate 2`,
  …), shown on the plot, and renameable in Style — where each entry also
  states the x and y metrics that gate was drawn on, so a list built up across
  several axis pairs stays readable. Gates become selectable
  **cell-inclusion** or **fraction-on** filters on the [Cell Gating](#cell-gating)
  tab, on whichever metric axes they were drawn. They are saved with the
  dataset and reload with it.
- **Optimal use** — draw a gate around a population of interest, then open Cell
  Gating and tick *Use scatter-plot gates* to make that gate define which cells
  count in every plot, statistic, and export. Watch the **Included for analysis**
  count there to confirm it took effect. **Cells: In gates** on the scatter is
  a separate, view-only convenience for looking at just the gated cells.

### Distribution

**What it shows.** The distribution of a per-cell metric at **one timepoint**,
as a histogram, KDE, CDF, violin, or one histogram per group. Every value on this tab belongs to one cell,
so there is no *Events above threshold* option here: a count of cells above the
ON cutoff is one number per well, not a value each cell has. Read it on Bar
Plots, Line Graphs, Response Curves, the Scatter Wells view or the Heat Map.

- **Needs** — a well selection, a channel, and a timepoint (**t (h)**).
- **Controls** — **Mode** (*Histogram*, *Histogram + KDE*, *KDE only*, *CDF*,
  *Violin (per group)*, or *Histogram (per group)*); **Layout** (*Overlay* all
  wells, or *Faceted (one per group)*); **Bins** count; the **Log x axis** / **Log y axis**
  switches; **Pool replicates**; the timepoint picker; the channel-wide
  threshold reference line.
- **A log x axis and values at or below zero** — a logarithmic axis cannot show a value
  at or below zero, which a background-subtracted intensity often is. With
  **Log x axis** on, the histogram's bins are log-spaced over the positive values, so
  the bars are equally wide on the axis, and the figure says how many values it
  leaves off (*"117 of 500 values (23.4%) are at or below zero and are not on
  the logarithmic axis"*). The counts in the legend and title still count every
  value, and the CSV export keeps them all.
- **The key** — with the wells overlaid, the y axis is raised until the key fits
  above the tallest bar or curve, so it never covers the data (on a linear y axis;
  a log y axis keeps its range).
- **Pool replicates** — with replicate groups defined, clicking a well on the
  plate shows its whole group. Ticked (the default), each group is drawn as one
  series of all its wells' cells. Unticked, every well of the shown groups is
  drawn as its own series, named and colored as that well, so one replicate can
  be read beside the others instead of merged into them. The same wells are
  plotted either way; only how they are grouped changes, and **Save plot
  data…** writes the grouping the figure shows. The box is greyed out while no
  group is defined, since every series is already one well. It also applies
  under *Observations: Nanowells*.
- **Histogram (per group)** lays the groups out side by side as *Violin (per
  group)* does, each drawn as a vertical histogram mirrored about its column
  with a tick at its median. Every group's bars sum to 1, all groups share the
  tab's bin edges (**Bins**; log-spaced under **Log y axis**, where a value ≤ 0 has
  no place and is left off and counted in the note) and one width scale, so
  widths compare across groups; a note at the top right states the bin count and
  what the widest bar means. A group drawn from a sample is binned over every
  value, as the tab's other histograms are. A group of fewer than three values
  has no histogram and is drawn as its values, which the note counts.
- **No error band** — this tab draws the whole population per group rather than
  reducing it to a mean, so there is no spread for a band to describe and no
  SEM/SD control on its controls row. The SEM/SD choice itself is app-wide: set
  it on Bar Plots or Line Graphs (under **Statistics**), or on the **Style**
  tab under *Statistics* → *Error bars*, and every tab that draws a band
  follows.
- **Optimal use** — compare a handful of wells at a single timepoint to read
  how a treatment shifts the *whole* population, not just its mean; facet when
  overlaid distributions get too crowded to read.

### Heat Map

**What it shows.** A custom-layout heatmap of one metric across wells — you
place cells in a grid that mirrors your plate or your experimental design.
This is the first Plotting sub-tab, and the one Plotting opens on.

- **Needs** — a well selection and a channel; a **Timepoint** chosen from the
  dropdown; and wells placed in the grid, from the **Layout** page.
- **The Layout page** — where you say which well goes in which cell. The
  **Layout** row on the controls row reads the grid's size (`Layout: 8 × 12 ›`)
  and opens the page in the inspector at the right of the window, where every
  page's options open; pressing the row again leaves it, and the inspector's
  **Close** closes it. While the grid is still empty the page opens by itself
  when you come to the Heat Map (in Split View, when you click into the Heat
  Map's pane), since the map has nothing to draw until a cell holds a well; once the grid is filled it stays out of the way until you press
  **Layout**. In it:
  - **Grid** — the number of rows × columns.
  - **Auto-populate from selection** — fills the grid with the wells the plate
    shows as selected (more below). **Clear** empties every cell and keeps the
    grid's size and any row / column names you typed.
  - **The grid itself.** Drag wells from the plate map at the left into its
    cells; drag a cell to another cell to move it (onto an occupied cell, the
    two swap). To empty a cell, select it and press **Empty cell** — or
    double-click it, or drag it back onto the plate map. Wells already placed
    are drawn as tinted tiles. A grid bigger than a whole 96-well plate
    scrolls.

  To rename a row or column, open **Display** and press **Labels**: the page
  has one field per row and per column, and a field left empty puts the grid's
  own label back. Double-clicking a label on the heat map itself renames it
  too.
- **Controls** — on the controls row:
  - **Aggregation** — how multiple cells/wells in a grid cell combine (e.g.
    *Rep-set avg*). **Events above threshold** colors each cell by how many
    cells clear the ON cutoff — for a rep-set cell, the mean of its wells'
    counts, the number the Bar tab's Events panel draws, not their total.
    With the per-FOV spread on, the fields are the replicates, so a cell shows
    the mean count per field instead, and the color scale follows.
    **Mean above threshold**, **Fraction above threshold** and **Events above
    threshold** are offered only for a Property that has an ON cutoff of its own — Mean
    Intensity (ThreshFracOn) and smFISH Count (ThreshCountOn). They grey out for
    Total / Max / Min / Std intensity, because the cutoff is a *mean* intensity
    and cutting a total with it would compare two different scales; those fall
    back to *Mean (all cells)*.
  - **Timepoint** dropdown (reads e.g. `Timepoint: 4 h`). The timepoint you
    were on is remembered with the dataset and comes back as *the same hour*, not
    the same position in the list — so extending a plate with more timepoints
    and reloading it (a **Fill in what's missing** re-run, see
    [Run scope](#8-run-scope)) still brings
    the map back on the timepoint you saved it on. If the plate no longer has
    that hour at all, the map opens on its default timepoint and the log says
    which hour was missing, rather than putting up a neighbouring one that would
    look exactly like the one you saved.

  Under **Statistics** (a `›` row on the band), since they change the number
  each cell holds:
  - **Rep-set avg** — show the whole rep-set's average in a cell whose well
    belongs to one, instead of that single well.
  - **Error Band** (SEM / SD) and **Spread** (FOV) — which spread **Show ±
    error** prints; the same app-wide toggles the bar and line plots use.

  Under **Display**, since these set how the grid is drawn rather than what
  it shows:
  - **Color map** (e.g. *Greys*, *RdYlBu_r*, *Muted*).
  - **Scale** — *Auto*, or *Fixed* with explicit **vmin** / **vmax**. The two
    fields are read one at a time: fill in both to pin the whole color range,
    or fill in one and leave the other blank to pin that end alone and let the
    data set the other — a **vmax** on its own caps a plate whose brightest
    well would otherwise flatten the rest. Any number is a limit, **zero
    included**; only an empty field means "take this end from the data". Typing
    into either field switches **Scale** to *Fixed* for you, so a range you
    entered is never sitting in the boxes unused. A pair that cannot describe a
    range — a **vmax** at or below the **vmin** it ends up beside — is refused
    and the status line says so, rather than drawing the automatic range as
    though nothing had been typed.
  - **Log scale** toggle — colors the map across orders of magnitude (values at
    or below zero drop out), and the color bar beside it is labelled on the same
    log scale. Needs at least two distinct positive values; when the data can't
    support it the status line says so and the linear scale stays. A log scale
    has no floor at zero, so a *Fixed* limit at or below zero cannot be used
    for one: the map falls back to the log range of the data's own positive
    values and the status line says that too.
  - **Transpose** — swap the rows and columns of the layout.
  - **Show ± error** — print each cell's spread across its replicates under its
    value. It is the same error the bar and line plots draw for the same set:
    the replicates are wells, or fields of view when the app-wide **per-FOV
    spread** toggle is on, and the interval is whichever one you picked under
    **Style → Statistics → Error bars**. All four choices govern the cell,
    not just two — **SEM** and **SD** as you would expect, **95% CI** scaling it
    by the same 1.96 the whisker is scaled by, and **None** silencing the cell
    annotation just as it hides the whisker. The title names which one you are
    looking at (`± SEM`, `± SD`, `± 95% CI`), because three different intervals
    over the same replicates look identical printed on a cell.

    Three kinds of cell print no error, and the difference matters: a cell
    holding a **single replicate** has no spread to measure (which is not the
    same as a spread of zero, and is never shown as one), the **Cell count**
    aggregation is a total rather than an average and so has none at all, and a
    cell whose value could not be computed draws nothing in the first place. A
    real but tiny spread is never rounded down to `0.00` either — it switches to
    two significant figures rather than print a zero it is not, since a cell
    with nothing to report prints nothing at all. **Save plot data…** writes
    the same numbers to an `<value column>_sd` / `_sem` / `_ci95` column, left
    blank on exactly the cells that show none, and a `spread_unit` column
    beside it saying whether that interval is across the cell's wells or
    across their fields — the **Spread** toggle changes which, and nothing
    else in the file recorded it.
  - **Label ticks from sample map** — name each row and column by the values
    every well on it shares, from
    [Home → Sample Map → Variables](#variables). A plate with the dose changing
    across the columns and the cell line changing down the rows labels itself
    `1 µM` / `10 µM` and `HeLa` / `U2OS` instead of `1`–`12` and `A`–`H`. Three
    rules keep the labels worth reading:
    - a **name you typed yourself** on a tick always wins. **Display › Labels**
      (or a double click on the label) still renames it, and the sample map will not overwrite
      what you wrote — clear the name and the tick goes back to being one the
      sample map can speak for;
    - a variable that is the **same everywhere** names nothing, because a tick
      label is there to tell its tick from the others. Where a variable is the
      same across only *part* of an axis — rows A–D HeLa, rows E–H U2OS — the
      ticks that would otherwise read alike carry their row letter or column
      number too (`HeLa (A)`, `HeLa (B)`, …), so you never lose track of which
      row is which;
    - a row or column whose wells **disagree**, or which holds a well you never
      annotated, keeps its own grid label while its neighbours take theirs from
      the sample map.

    Long names lean over and shrink slightly rather than overlapping, and are
    never shortened — a truncated condition name is a figure stating the wrong
    condition. On by default (a plate with no variables draws exactly what it
    always drew), and one click to turn off if you want the plate coordinates
    back.

  And elsewhere:
  - **Value format** (in the **Style** tab, under *Cell values*) — a
    printf-style format for the number written in each cell: `%.2f` for two
    decimals, `%.1e` for scientific notation, `%d` for a whole number. Leave it
    blank to let the tab choose per metric — counts as whole numbers, fractions to
    two places, intensities scaled to their size.
  - **On a phone** the **Layout** row is in the **⚙ Controls** sheet and
    opens the Layout page inside that sheet; **Back** returns to the controls
    and **Close** to the map. It does not open by itself there. Dragging by touch is not dependable, so choose wells under
    **Wells** and use **Auto-populate from selection**.
- **Selecting wells.** The sidebar plate map does double duty on this tab: a
  *click* on a well selects or deselects it exactly as on every other tab, while
  a *press-and-drag* off a well carries it into the grid in the **Layout**
  panel. The one
  gesture the drag source takes over is press-and-drag selection across several
  wells — use the row / column headers, the corner all/none toggle, or
  **Auto-populate from selection** for bulk work. You can also click a heatmap
  cell to select its wells; **Shift**-click adds to the selection and
  **Ctrl**-click (**Cmd** on macOS) toggles individual wells in and out.
- **Auto-populate from selection** fills the grid with exactly the wells the
  plate is showing as active — which, with Sample Definition groups defined,
  means **every visible group *and* every well you clicked on individually**.
  A plate is very often mixed like that: a few replicate pairs plus some wells
  that stand alone, and both halves belong on the map. The **Rep-set avg**
  toggle decides what a cell stands for:
  - *Rep-set avg on* — **one cell per group**, holding all of that group's
    loaded wells so the heat map shows one averaged value per group, and **one
    cell per solo well** beside them. That is the same mixture of group
    averages and single wells the Bar Plots tab draws for the same plate. A
    multi-well cell shows as `A01+3` in the Layout panel's grid (hover for the
    full membership) and moves as a unit when dragged.
  - *Rep-set avg off* — **one cell per well**, in plate order, across every
    visible group and every solo well. The map is per-well, so the grid is too.

  With no groups defined it lays out one cell per selected well, in plate order.
  Either way the grid grows (up to 32×32) if the selection needs more cells than
  it currently has, and nothing the plate shows as active is left out of it.
- **Optimal use** — build a layout once that matches your plate, pin the color
  **Scale** to *Fixed* vmin/vmax so frames are comparable, then step through
  the **Timepoint** dropdown to watch the metric evolve.
- **A session that never opens this tab leaves its saved settings alone.** The
  color map, the scale mode and its vmin/vmax, the log-scale, rep-set-average,
  ± error and sample-map tick-label toggles and the timepoint are all stored
  with the dataset, and they are
  rewritten from the controls only once the controls exist. So opening a plate,
  working entirely on other tabs and closing it leaves them exactly as you left
  them last time. Resetting the view clears them, as it does the rest of the
  view.

### Statistics

**What it shows.** Significance tests across your saved selections / replicate
sets — pairwise **t-tests** (Welch or Student), **Wilcoxon rank-sum**,
**Mann-Whitney U** and a **KS** test with its CDF plot, plus four tests that
answer a different question: **Dunnett** against one control group, a **paired
t-test** and **Wilcoxon signed-rank**, and a **two-way ANOVA**. Wilcoxon rank-sum
and Mann-Whitney U are one test under two names (the report prints *W* for one
and *U* for the other), and its p is **exact** whenever the groups are small
enough to count every arrangement, tied values included — so three wells against
three can never read below p = 0.1, whichever name you pick. Each comparison's
difference of means carries a 95% interval: Welch's *t* interval when a group
holds fewer than 30 values, a bootstrap from there. A pair whose test cannot be
computed (two groups that are the same constant) says so, and is left out of the
Benjamini-Hochberg adjustment of the others.
The KS test compares the per-cell values of each well's **ON** cells, and ON
means there what it means on Bar Plots and Line Graphs: the cells above the ON
cutoff, or — while [Cell Gating](#cell-gating) takes fraction-on from the
scatter gates — the cells inside the thresholding gate.

- **Needs** — at least two groups. On first visit the tab auto-populates from
  the replicate sets defined on [Home → Sample Map → Replicates](#replicates).
- **Controls** — the group editor is on the page itself, a strip between the
  controls band and the results: the well map on the left, and beside it the
  group list with **Add group**, **Clear all** and **Load from replicates**
  at its foot. Click a group to arm it — the armed one carries an accent rule
  down its left edge — then drag wells on the map to assign them to it. On a
    narrow pane — a small window with the rail open and Split View on — the map
  moves above the list rather than shrinking beside it, and the page scrolls
  rather than squeezing either. Narrower still than the map itself can go, the
  page scrolls sideways too: the editor is never quietly cut off at the edge. **Click the section header to fold the editor
  away** once the groups are defined; folded, it still says how many there are,
  and the results get the height back. It is on the page rather than in the
  sidebar so that defining groups never depends on which pane has the focus —
  see [Saved selections and Split View](#saved-selections-and-split-view).
  The sidebar shows no well picker on this page: the map here is the one
  that decides which wells go into which group, and nothing on the page reads
  the sidebar's selection. Everything else is on the
  same one-row controls band every tab uses — **Channel**, **Property**,
  **Statistic**, **Timepoint** and **Test**, then an FOV-replicate indicator
  that mirrors the plot tabs' FOV mode, with **Run test** at the right. Three
  more pickers appear only when the chosen test needs them: **Control** for
  Dunnett, **Pair by** for the paired tests, and **Factor** / **and** for the
  two-way ANOVA.
- **When a test cannot run, the page says why above the results.** Pressing
  **Run test** with fewer than two groups that hold wells, with a group of one
  solo well while FOV mode is off, or with the KS test and more than two
  groups, shows an attention notice — *The test did not run.* — with the
  reason and what to change. The next press of **Run test** clears it. The
  reason is also written into the **Full report**, which stays the whole record
  of the last press. The tables and the report sit directly under the groups,
  with any spare height below them.
- **Every run reports the size of the difference, not only its p-value.** Under
  each pairwise result you get Hedges' *g* and a 95% confidence interval on the
  difference of means, in the data's own units. With three replicate wells a
  p-value on its own says very little, and this is the number worth quoting.
- **With three or more groups it asks the omnibus question first** — a one-way
  ANOVA, or Kruskal-Wallis if the test you picked is rank-based — printed above
  the pairwise block. It does not hide the pairwise results when it comes back
  non-significant; that is your call, not the app's. It just says what it found.
- **Dunnett** compares every group to one control instead of comparing all
  pairs. That is usually the design you ran, and it is the more powerful test,
  because it corrects for the handful of comparisons you actually care about
  rather than for all of them. Pick the control from your own comparison groups.
- **Paired tests and the two-way ANOVA read a sample variable.** A paired test
  needs to know which replicate in one group matches which in the other, and
  that only exists if you have said so — declare a batch or day variable on
  [Home → Sample Map → Variables](#variables) and choose it under **Pair by**. The tab will
  not pair by list order and says so rather than guessing: replicates present in
  only one group are named in the report rather than quietly dropped. The
  two-way ANOVA takes two variables and reports both main effects and their
  interaction — "does the drug effect depend on the cell line". **Two-way
  ANOVA** runs on the raw values, so its interaction asks whether the
  *difference* between two conditions changes; **Two-way ANOVA (log scale)**
  runs on their logarithms, so its interaction asks whether the *ratio*
  changes — the right test for "is Mut/WT different under the drug than under
  vehicle". Each report says on its second line which question it answers. The
  log-scale run declines, with a count, if any value is zero or below.
- **A test that cannot run says why, in the panel.** A confidence interval that
  did not converge, an ANOVA with a combination no well holds, a paired test
  with nothing to pair: each prints its reason where the number would have been,
  never a blank and never a zero.
- **Replicate unit.** What counts as one replicate is the single rule shared
  with the bar / line error bars, so the test's `n` and the plotted spread never
  disagree. With FOV mode **off**, each well in a group is one replicate. With
  FOV mode **on**, every field of view **across all of the group's wells** is an
  independent replicate (`n` = total FOVs), not just the well count.
  > **Note.** Pooling FOVs across wells treats each field as an independent
  > replicate — statistically this is pseudo-replication and tends to produce
  > smaller p-values than a well-level test. It's an explicitly-chosen mode;
  > leave FOV mode off for well-level replicates.
- **Optimal use** — define replicate sets first so the tests run on
  biologically meaningful groups rather than single wells.

Every page that needs a dataset — the plot tabs, Statistics, Multivariate,
Spatial, Review CSV, Batch Export and smFISH — shows the same centred placeholder
when it has nothing to draw, instead of an empty table or a blank panel that
looks like something failed. The placeholder says *which* nothing it is: before a
dataset is open it asks you to load a directory, and once one is open it names
what the page is still waiting for. On the plot tabs, Multivariate, Review CSV
and smFISH that is a well selection, so they read "No wells selected." — "No well
selected." on smFISH, which shows one well at a time — with a
line telling you to click wells on the plate at the left (or open Saved selections
below it) until you pick some. Statistics asks for two comparison groups instead — it names the gap when you
have one as well as when you have none —
because it compares groups rather than plotting the plate directly, and the Heat
Map asks you to put wells on its grid — press **Auto-populate from selection**,
or drag them in from the plate.

Inside the Image Browser, **Image Table** and **Cell Browser** are not driven by
the plate: Image Table has its own well picker, and Cell Browser follows whatever
the plots are showing and its own cell filters. Both still show the load-a-directory
placeholder before a dataset is open — Image Table used to ask you to choose wells
and press Generate when there were no wells to choose, and Cell Browser showed a
blank panel with no explanation at all.

Messages about anything else stay on the plot itself: no timepoints chosen, a
channel the run never produced, gating that excluded every cell. So a centred
placeholder always means "this page is waiting for you to choose something", and
a line on the axes always means "the page ran and this is what it found".

### Multivariate analysis

The **Multivariate** tab analyses *many* per-cell features together, on the
cells in your current well selection (honouring the same inclusion + gating +
crop masks as every other plot). Where the plotting tabs show one metric at a
time, this tab is for questions like "which features move together?", "do the
cells fall into distinct phenotypes?", and "what separates my conditions in
high-dimensional space?".

**Workflow.** Select wells (and optionally replicate sets) as usual, open the
tab, then:

1. **Features** — click **Features…** and tick the columns to analyse
   (intensity/count metrics per channel, `shape_*` morphology features, and any
   ratio channels). This feature set is the matrix every mode operates on.
2. **Timepoint** — restrict to one or more timepoints, or leave as *all*.
3. Pick a **mode** from the page's tabs: **Correlation**, **Dimension
   reduction**, **Clustering**, or **Faceting**.
4. **Export** / **Copy** / **Save** (row-1 buttons) write the data / figure out
   (see below).

**Standardize (z-score).** The **Standardize** switch z-scores every feature
column — subtract its mean, divide by its standard deviation — *before* PCA and
clustering. This is on by default and almost always what you want: multivariate
features live on wildly different scales (raw intensities in the thousands next
to solidity in `[0, 1]`), and both PCA and Euclidean-distance clustering are
dominated by whichever feature has the largest raw numbers unless you put them
on a common scale first. Turn it **off** only when your features are already
comparable and you deliberately want the high-variance ones to dominate.
Constant features (identical in every cell) collapse to zero rather than
divide-by-zero.

**The four modes.**

- **Correlation** — a feature×feature Pearson correlation heatmap (scale
  invariant, so unaffected by Standardize), or a scatter-plot matrix (SPLOM)
  via the view toggle. Up to twelve features each cell prints its r value;
  when a cell is too narrow to hold it (a phone held upright, a small window)
  the value is left out and the color bar reads it instead. Long feature
  names break onto two lines beside and below the matrix, in every heatmap of
  this tab.
- **Dimension reduction** — project every cell to 2-D. **PCA** (default, always
  available), or **UMAP** / **t-SNE** if `umap-learn` / `scikit-learn` are
  installed. Color the points **by group / well / timepoint / cluster**. For
  PCA the axis captions report each PC's explained-variance %, and a **PCA
  loadings** panel is drawn beside the scatter (see below).
- **Clustering** — **k-means** or **hierarchical** clustering into **k** groups
  (the `k` spinbox). Three panels: a PCA scatter colored by cluster; a stacked
  bar of each well/group's **phenotype composition** (fraction of its cells in
  each cluster); and a **cluster feature-profile** heatmap (see below).
  Hierarchical clustering on large selections is fit on a random subsample and
  the rest assigned to the nearest cluster (a footnote says how many cells were
  sampled).

> **t-SNE / UMAP performance.** These run on the UI thread and scale poorly, so
> on a large selection they're capped to a seeded random subsample of the cells
> (a footnote reports "N sampled cells (of M)"); a wait cursor shows while they
> compute. PCA is exact and never capped.
- **Faceting** — pivot one feature into a row-factor × column-factor grid
  (e.g. well × timepoint), aggregated by mean / median / count / std. It reads
  only the column under **Value**, so it draws with nothing ticked under
  **Features**.

#### Extracting PCA weightings (loadings)

A PCA score plot shows *where* cells land but not *why*. The **loadings** are the
answer: each principal component is a weighted combination of your original
features, and the loading is that weight — a feature with a large-magnitude
loading on PC1 is one of the things PC1 is measuring; same-sign features move
together along that axis, opposite-sign features trade off.

- **On screen** — in **Dimension reduction → PCA** mode, the panel to the right of the
  scatter is a **PCA loadings** heatmap: rows are your features, columns are
  PC1 / PC2, and each cell is that feature's loading (value-annotated,
  red = positive, blue = negative).
- **In a file** — click **Export** and, alongside the per-cell matrix CSV, a
  companion **`<name>_pca_loadings.csv`** is written whenever the matrix supports
  PCA (≥ 2 features, ≥ 2 cells). It has one row per feature, one column per
  principal component (`PC1`, `PC2`, …), and a final `explained_variance_ratio`
  row giving the share of total variance each PC captures. Loading vectors are
  unit-norm per PC (they're the SVD right-singular directions).

#### Making t-SNE / UMAP actionable

t-SNE and UMAP are *non-linear* embeddings, so — unlike PCA — they have **no
loadings**: the axes aren't a weighted combination of features, and "tSNE-1 =
high GFP" has no meaning. You read them a different way:

- **Interpret the clusters, not the axes.** In **Clustering** mode the far-right
  **cluster feature-profile** heatmap shows each cluster's mean value per feature
  (z-scored across the population: red = above average, blue = below). That's the
  interpretable substitute for loadings — it tells you *what each region/cluster
  actually is* ("cluster 2 = high GFP, low area"). Exported as a companion
  **`<name>_cluster_profiles.csv`** (rows = clusters, columns = features).
- **Export the coordinates.** In **Dimension reduction** (or Clustering) mode, **Export**
  adds each cell's embedding coordinates as `pca_1/pca_2`, `tsne_1/tsne_2`, or
  `umap_1/umap_2` columns — matching exactly what's plotted (including any t-SNE /
  UMAP subsample) — so the map is quantifiable downstream.
- **Color by cluster** and read the **phenotype-composition** bars to see what
  fraction of each condition falls in each region.
- **Click a point to see that cell.** On the projection (and on Clustering's
  left panel) a click makes the nearest cell the *focused cell* — the status
  bar names it, and clicking its name opens it in Segmentation. The focused
  cell is ringed in yellow wherever it was drawn. t-SNE and UMAP draw a sample
  of at most 2,500 cells; when the focused cell is in one of the plotted wells
  but not in that sample, the plot says so instead of showing no ring.

#### Which cluster each cell belongs to

In **Clustering** mode, click **Export** to write the per-cell feature matrix
with a **`cluster`** column appended — one row per cell, giving its `well`,
`group`, `timepoint_hours`, every feature value, its embedding coordinates, and
its integer cluster id (`0 … k-1`). That's the raw phenotype assignment for
downstream analysis (count cells per cluster per condition, cross-tabulate
against treatment, etc.). The cluster ids match the colors in the on-screen
scatter and the phenotype-composition bars.

### Spatial analysis

The **Spatial** tab (under **Analysis** on the rail, next to Multivariate) analyses per-cell
positions in the well plane — the pipeline emits `shape_centroid_row` /
`shape_centroid_col` for every segmented cell (in pixels of its field), and a
nanowell run also each cell's position across the whole well in µm, which the
tab then uses instead, labelling distances in µm. Where a well was imaged in
several fields and positions are in pixels, a cell's neighbours are looked for
in its own field only: distances, densities, Ripley's L and colonies never
join cells of two fields, although the Spatial map draws the fields over one
another. The tab uses them to
answer questions the plotting and multivariate tabs can't: *"Do my cells
form colonies, and are they growing or sparse?"*, *"Do edge cells behave
differently from interior cells?"*, *"How much of the GFP variability is
between colonies versus inside each one?"*.

Every cell on a **Spatial map** can be clicked: it becomes the focused cell,
named in the status bar, ringed on the map and outlined in Segmentation.

With several wells selected, each is drawn in a panel of its own, and every row
of panels keeps a readable height: on a phone, where the wells stack in one
column, the page grows and you scroll down through them.

Everything runs on the **currently selected well and one timepoint** at a
time (spatial statistics are per-frame). Pick a well in the plate map, open
Spatial, and use the controls row:

- **Level** — the scale of the analysis:
  - **Cell** — per-cell distance metrics and clustering statistics in the
    well plane (nearest-neighbour distance, k-NN density, Ripley's L).
  - **Colony** — one aggregate per auto-detected colony (size, hull area,
    packing density, per-colony metric spread).
  - **Intra-colony** — each cell's position relative to its colony
    (distance to centroid, distance to hull edge, boundary flag).
- **Viz** — the visualisation. The dropdown shows only the visualisations
  that make sense at the current level; hover any option for its meaning.
- **Metric** — the per-cell CSV column used as the signal in color maps,
  radial profiles, per-colony violins, and boundary/interior splits. Any
  `<channel>_<property>` intensity column, any `shape_*` morphology column,
  or any user-defined ratio is eligible.
- **Timepoint** — which frame to analyse. *First available* uses the
  smallest finite `timepoint_hours` in the well. Greyed out at **Summary**
  level, which walks every timepoint and draws them as the columns of its
  well × timepoint matrix — there is no single frame to choose there. Hover it
  for the same explanation.
- **Recompute** — forces a fresh compute. The per-frame levels (Cell, Colony,
  Intra-colony) recompute on every control change, so this is only strictly
  needed at Summary level, where changes are queued until you press it (one
  DBSCAN per well × timepoint is expensive to run on every keystroke).

The rest of the row controls **colony detection** — colonies are computed, not
manually annotated. These controls appear only at the levels that use them, so
the row stays short at Cell level and grows at Colony / Intra-colony / Summary:

- **Method** — **DBSCAN** (default) is density-based: cells whose
  ε-neighbourhood contains ≥ min-samples other cells seed a colony; the
  rest are marked *noise* (grey on the map). **Single-linkage** chains any
  two cells closer than ε into the same colony — simpler, but doesn't
  reject outliers.
- **ε × median NND** — the colony-membership radius as a multiple of this
  frame's median nearest-neighbour distance. Self-scaling to density: the
  same multiplier gives roughly the same "grain" of clustering whether the
  well is packed or sparse. Larger multiplier → fewer, bigger colonies.
- **Min. samples** — DBSCAN's min-neighbours threshold (ignored by
  single-linkage). Higher → tighter, purer colonies + more noise cells.
- **Boundary %** — the bottom-N-percentile of *distance to the colony hull
  edge*, per colony, that counts as boundary for the Boundary-vs-Interior
  viz.

**Which visualisation for which question**

| If you want to answer… | Level | Viz | What you see |
|---|---|---|---|
| Are my cells clustered, dispersed, or random? | Cell | Ripley L(r) − r | Sample curve vs a Monte-Carlo CSR envelope. Above the envelope = clustered at that radius; below = dispersed; inside = consistent with random. |
| How closely packed are my cells? | Cell | NND histogram | Distribution of each cell's nearest-neighbour distance, with a median marker (the reference scale for the ε multiplier). |
| How many colonies did I get, and how big? | Colony | Colony size histogram | One bar per colony-cell-count bucket. |
| **How much of my GFP (or any metric) is between colonies vs inside them?** | Colony | **Per-colony distribution** | One violin per colony, sorted by median. The top-left callout gives the intraclass correlation `ICC`, `σ²_between`, `σ²_within`, and the cell / colony count. **ICC → 1** means variability is almost entirely between colonies; **ICC ≈ 0** means colony identity tells you nothing about the signal (it can dip slightly below zero by chance). It is the ANOVA estimate, ICC(1), which stays near zero on unstructured data however small the colonies are; it reads "not defined" with a single colony or when no colony holds two cells. |
| Do edge cells look different from centre cells? | Intra-colony | Radial profile | Metric ± SEM binned by normalised radius `r/R` (0 = colony centre, 1 = furthest cell). |
| Do boundary cells look different from interior cells? | Intra-colony | Boundary vs interior | Split violin of the metric partitioned by the Boundary % percentile. |
| Where are my cells / colonies in the well? | any | Spatial map | Scatter of centroids in the well plane, colored by metric / colony id / r/R, with optional convex-hull overlays per colony. |
| **How do wells / timepoints compare *grossly*?** | **Summary** | **Summary panel** | Per-(well, timepoint) matrix of one summary scalar (median NND, colony count, mean colony size, packing density, ICC on the picked metric, …). Renders as either a wells × timepoints heatmap or one line per well over time. Click **Save summary data…** to write one long-format row per (well, timepoint) with every summary column, or **Save cell data…** for the cells behind them. This is the cross-condition view — everything else on the tab is a single-frame view. |

Every metric name, control label, and viz option carries a hover tooltip
with the same one-line reading — the table above is what's on screen when
you rest the mouse.

**Summary panel — the "gross comparison" viz.** Selecting Level → *Summary*
switches the tab into an aggregate mode: instead of one well + one
timepoint, it walks every well in your plate selection × every loaded
timepoint and computes a small dataclass (`FrameSummary`) of scalar
summaries per frame — cell count, colony count, median NND, median k-NN
mean distance, median local density, mean colony size, median hull area,
median packing density (both medians are over the colonies of three or more
cells, which are the ones that have a hull; *Colonies with a hull* is how many
that is), and (if you picked a per-cell Metric) the
between-vs-within ICC on that column. Pick which one to plot from the
**Summary metric** dropdown and choose *Heatmap* or *Line plot* from
**Summary as**. **Save summary data…** writes every summary column at once (long
format: one row per `well × timepoint_hours`), so downstream analysis
in pandas or Excel isn't restricted to whichever summary is currently
plotted. The single-timepoint picker in row 1 is disabled at Summary
level — timepoints are already the X-axis.

### Nanowells

The **Nanowells** page (under **Assays** on the rail, beside smFISH) draws a dataset analysed in nanowell mode (Analyze ▸
Nanowells): one dot per nanowell, so you see how the nanowells of a well spread, how that spread changes over
time, and how wells and replicate groups compare. A dataset without nanowell tables shows a page saying so.

The band across the top of the page is **one row on every view** and holds what is plotted: **Metric**, **Channel**,
the **Well** and **Timepoint** on the views that draw one, and **Along x** where the view has one, ending in
the group **Data | Appearance | Detail | Share**; the QC view adds **Resolve**. On *Distribution* that is Metric, Channel,
Timepoint (shown while *Along x* is *Wells*, a single timepoint) and Along x. Everything else is in the Inspector
beside the figure, in sections, each shown only on the views that use it:

- its **Data** tab holds what changes the numbers: **Subset** (the list of presets and saved subsets, and its
  *Conditions*), **Cohort** (*Rim focus*, *Fixed cohort*), **Baseline** (*Baseline*, *Average over*), **Smoothing**
  (the *Moving average* and Distribution's *Responding above*), **Statistics** (the unit, the test and what it
  compares against) and **Wells** (*Exclude*, and *Excluded (n)* while a well is excluded);
- its **Display** tab holds how the open view draws them: **Plot** (*Show*, *Bins*, *Group by*, *Color & split*),
  the open view's own section (**Array**, **QC**, **Identity**, **Extremes**), **Go to a nanowell** (see below) and
  **Pictures** (*Display range*).

In phone layout the ⚙ Controls sheet's Data tab is the band itself; its first row, **Settings ›**, opens the Data
tab's sections.

**Appearance** opens the Inspector's Appearance tab, whose
**Display range** row in *Pictures* sets the brightness window of every picture of the image channel on the page (see *Display
range* below).

#### Going to one nanowell

The **Nanowell** box goes to one nanowell, the same way on every view. Type its address and press Enter — as the
addresses are written on the images (`q,r`, for example `-2,3`) or as a ring label such as `3.7` — and lead it with
a well to go to a nanowell in another well: `B04 2,-1` (also `B04: 2,-1`, `b4/3.7`). Without a well, the address is
in the well the **Well** control shows. **Origin** goes to nanowell `0,0`. On every view the nanowell is then
selected: its well becomes the page's well, the site detail opens as the inspector's Detail tab with its
plots over time and its crops (and **Pop out** shows it large), and then each view shows where it is —

- **Distribution** rings its dot in each timepoint's swarm;
- **Trajectories** draws its own line over the others, in the ring's color;
- **Array** zooms onto it and rings it, as double-clicking it does;
- **Identity** zooms onto it (see the Identity view below);
- **Position**, **Statistics** and **Largest & smallest** summarise many nanowells, so it is shown in the site detail.

A well that is not selected on the plate, an address the well's table does not hold, or text that is not an address
is said on the status line, and nothing is selected. An address the well's table does not hold still moves the page to
its well, so the nanowell selected before is let go and the site detail closes; the other two change nothing. The box is not shown on the **QC**, **Statistics** and
**Position** views, whose figures draw no single nanowell (one row per well, a test's table, each ring's summary).

**The status line.** Under the figure, a row of chips says what is shaping it, one chip for each that applies —
**Subset** (its conditions), **Excluded** (the wells left out), **Window** (a Distribution window's range),
**Cell Gating** (how many cells Home's Cell Gating leaves out) and **Resolve** (where a Resolve walk is). Press a
chip to open what owns it: the Subset's conditions, the menu that brings excluded wells back, the Window's page,
Home ▸ Cell Gating, or the Resolve walk's guide. On the Distribution the row ends in **Details** (below). The row is
always one line: when its chips do not all fit, the ones that do not are in the **⋯** menu at its end, and Details
stays. With nothing applying and no Details there is no row. In phone layout the row is not under the figure: it
joins the bar at the bottom after **Share**, and what does not fit there — upright, usually all of it, Details too —
is in its **⋯**.

**Each view shows only the controls it uses.** A control with no role on a view is not shown, on the band or in the inspector: the **QC** and
**Identity** views draw no nanowell's value, so Metric, Channel, the Subset (with its editor, if
open) and the Cohort, Baseline and Smoothing sections are not shown there; QC shows no Group by; and QC, Statistics and Position show no Nanowell box. On a view that does use a control but
the current settings leave it unused — the Metric on an Array whose layers draw no value — it stays in place, greyed,
and its tooltip says why.

In a narrow window a row wraps onto a second line of its own rather than mixing with the next row.

#### Nanowell plates in the other tabs

A nanowell dataset also opens in every other Review tab, which read it like this:

- **Observations: Cells | Nanowells** is the first control on the Plotting row. *Cells* plots the cells, pooled per
  well as on any plate; every figure then ends with "Observations: cells · pooled from N occupied nanowells per
  well" (only nanowells holding a cell have cell rows, so N counts those). *Nanowells* plots the nanowell metrics —
  cell count, confluence, cell fluorescence, nanowell fluorescence, their fold changes, growth rate and **Occupied** (holds
  at least one cell) — computed exactly as this page computes them, with this page's Baseline and Rim focus:
  - **Scatter** sets any nanowell metric against any other, one point per nanowell and timepoint, or per well (the
    median over its nanowells) with *Points: Per well*. It draws the nanowells this page draws: wells left out with
    **Exclude well** are not plotted, only the nanowells in this page's **Subset** are, and with **Fixed cohort** on
    only the nanowells with both plotted values at every timepoint. The footer says each, names the Baseline when an
    axis is a fold change, and — with a Subset — says that gate percentages are of the subset's nanowells; the
    subset itself is named at the figure's top left, as on this page's own figures. Its
    **Subset** and **Baseline** pickers are this page's own two settings: pick a saved subset (or *All
    nanowells*) or the timepoint fold changes are measured from, and this page changes with it. Click a nanowell's
    point to open it here, selected, at that point's timepoint; hovering names it. Its
    Appearance tab works as on the cell scatter: **X log** / **Y log** (on by default for each nanowell, as for
    each cell, drawn as log(value + 1) so an empty nanowell's zero stays on the axis), the **Log base**, and the
    marker size and shape. Density shading and error bars are not offered, because nanowell points are drawn solid
    and a per-well median draws no spread. **Save plot data…** writes cell data, so on a Scatter page drawing
    nanowells it writes nothing and says why: switch Observations to Cells to export what that figure draws.
    The other plots below draw every nanowell of the selected wells;
  - **Bar Plots**, **Line Graphs** and **Heat Map** draw each well's median over its nanowells, and a replicate set
    as the mean of its wells' medians with error bars over **wells** — nanowells are never treated as replicates.
    Bar and Line add the **occupied share** and how many nanowells had a value;
  - **Distribution** draws every nanowell's value.

  Under *Nanowells* the Channel, Property and ON threshold controls give way to one **Metric** picker. The Fold
  change menu applies to cell plots; for nanowells pick a fold-change metric, which uses this page's Baseline. Every
  nanowell figure's footer begins "Observations: nanowells" and counts the nanowells used and left out, with why.
  A plot that cannot draw nanowells (Response Curves) says so in the row. On a standard plate the toggle is not
  shown.
- **Multivariate** lists a **Nanowell** feature family: each cell's own nanowell's metrics.
- **Image Table** lays nanowell wells side by side with its usual crop, zoom, LUT and export. Each picture is one
  whole well at one timepoint (the FOV setting does not apply), and three kinds are offered as channels:
  - **MONTAGE** — the stitched phase picture the run analysed, in grey.
  - **MONTAGE GFP** (one per fluorescence channel) — the same stitch built from that channel's raw tiles, which needs
    the `in` folder beside the results. The run keeps no fluorescence montage, so the first Generate reads every
    tile of each well shown and can take a few seconds per well. Leave the row's LUT on **Auto** to give every well
    one brightness window; tick **per cell** in its LUT row to scale each well to its own range instead, which shows
    a dim well at the cost of comparing wells.
  - **NW: *metric name*** (one per nanowell metric: cell count, confluence, cell and nanowell fluorescence, fold changes, growth rate,
    occupied) — each nanowell drawn as a disc in its metric's color, *viridis* by default. A fold change is drawn in
    blue-to-red, and its color range works like every other LUT's: **Auto** spans the values shown, and a typed min
    or max is used as typed. Tick **centre on 1** on its LUT row to centre the range on no change instead, on a log
    scale, so grey means unchanged and a doubling and a halving are equally strong; the color key always marks where
    1 falls. The values
    follow the Nanowells page's **Baseline** and the Cell Gating rules, so they match the page and the plots. To take
    a fold change from a particular timepoint instead, press the channel's ⚙ and choose under **Fold change
    relative to**: the page's baseline, the earliest or first measurable timepoint, or any timepoint of the run. The
    row then reads e.g. *NW: Count fold change vs 0h*, and adding the same metric twice with two baselines shows them
    side by side. The color key always says what each fold change is relative to.
    Outside the nanowells is dark grey, so even the lowest values stand out; a nanowell with no value (no cells for
    a cell fluorescence, out of focus, gated out) is an **empty ring**, never a colored disc.

  The metrics sit behind **Nanowell metrics** in the Channels tray (click it to show them), and a new table starts
  with MONTAGE and the raw channels only. Under the grid a **color key** names each metric as its row does and
  then in full, shows its colors with the values at each end ("1 = no change" for a fold change), says whether
  every well shares one window (and, while a crop is set, that Auto fitted it to the cropped region — so a cropped
  export's colors can differ from a whole one's), and shows the empty ring; the saved figure and the PowerPoint slide carry the same key. The status line
  sums, per metric, how many nanowells have no value and why.

  All three line up pixel for pixel, so one crop shows the same part of the well in every row, and a cropped metric
  map is redrawn finer so its discs stay round (the montages show their real pixels). The scale bar is measured at
  the montage's own scale, not at **Pixel µm/px**, and every scale bar writes its length beside it (untick
  **Label the bar** under Scale bar to hide it). Labels and titles leave out the FOV, since each picture is a whole
  well. NUC+SEG is not offered, because a nanowell run never writes it. The raw tiles stay available as PHASE / GFP.
  Opening the `out` folder directly finds the `in` folder beside it.
- **Segmentation** shows the tile with each counted cell as a dot and each nanowell as a ring. A nanowell run
  records cells as points, not outlines, so Delete cell, Crop cells and Edit are greyed out, and the line above the
  image says why.

A build of All-Well without the Nanowells feature still opens a nanowell dataset, plots its cells and shows its
phase montages (without a scale bar, and without the fluorescence montages and metric maps), and says on every cell
figure and in Segmentation that the nanowell views are not in this build.

Pick wells on the plate at the left. Replicate sets from Sample Definitions are used exactly as the plot tabs
use them.

**Controls**

- **Views** — *Distribution* (the beeswarm, described below), *Array*, *Trajectories*, *Position*,
  *Extremes*, *Identity* and *Statistics*, chosen from the tabs in the top bar, where the Plotting and Home
  pages show their sub-tabs. Hover a tab for what it shows. Each view shows only the controls it uses.
- **Metric** — what each dot is: cell count, confluence, **cell fluorescence** and **nanowell fluorescence** (both
  explained under *Cell fluorescence and nanowell fluorescence* below), their fold changes against the baseline,
  log₂ count fold change (with +1 on both counts, so an empty nanowell has one), growth rate (the slope of
  ln count against time, per hour, over at least three timepoints with cells) and occupancy at baseline.
  Cell fluorescence and nanowell fluorescence, and their fold changes, are of the fluorescence channel chosen in **Channel**.
  With **size classes** set on Home ▸ Cell Gating, five more, each named with your labels: the count of each
  class (*T cells count*, *DCs count*), *Cells in no size class*, the ratio of the first class to the second
  (*T cells : DCs ratio*, put the class you want on top in the first row) and the first class's share of the
  classified cells (*T cells share of classified cells*, between 0 and 1). A nanowell with no cells counts 0 in
  each class and has no ratio or share; a nanowell with no cell of the second class has no ratio — never 0 or
  infinity — and the footer counts it with its reason. **Each well's value of these five is the mean over its
  nanowells**, not the median the other metrics use, and the figure's note says so; the dots of the
  *Distribution* view show how they spread across the nanowells. The footer states the ranges and how many of
  the counted cells fell in neither class. A well whose cells could not be read with an area, or did not match
  its nanowells, has none of the five, and the footer says why. *Save nanowell data…* writes the columns `size_1`, `size_2`,
  `size_unclassified`, `size_ratio` and `size_1_share` with a `size_classes` column naming the ranges. Until
  the classes are set, these metrics are empty and say so.

  Three fold changes follow them, over the same **Baseline** as *Count fold change*: *T cells count fold change*,
  *DCs count fold change* and *T cells : DCs ratio fold change*. Each is the value at a timepoint divided by the
  same nanowell's value at the baseline. A class with no cell at baseline has no count fold change, and a ratio
  of zero at baseline has no ratio fold change. The footer counts each such nanowell with that reason, as it does
  for *Count fold change*. Unlike the five above, and like *Count fold change*, each well's value is the median over
  its nanowells: a mean of ratios is pulled up by the nanowells that started from one cell. The Moving
  average and its baseline window apply to them as to the other fold changes. The export writes them as
  `size_1_fc`, `size_2_fc` and `size_ratio_fc`. Each has its own baseline timepoint column
  (`size_1_fc_baseline_timepoint`, …). Under *First measurable* the ratio's baseline is the first timepoint at
  which it exists, which can be later than the count's `baseline_timepoint`. When a fold change has no value
  because its baseline does not, the reason given is the baseline's own, for example *baseline: second class
  empty*.

**Cell fluorescence and nanowell fluorescence.** Both are measured in the channel chosen in **Channel** (for example DAPI),
but they answer different questions. Both are measured above the same background, the one the run was set up
with (*Fluorescence background*, in the Analyze section), and every axis says which:

| The run measured above | Axis label says | Site detail row says |
|---|---|---|
| this well's nanowell floor (the default) | *own-well background subtracted* | *minus own well* |
| the empty reference well's floor | *empty-well background subtracted* | *minus empty well* |
| — a run from before the choice existed | cell fluorescence: *background included*; nanowell fluorescence: *own-well background subtracted* | *with background* / *minus own well* |

For example *Cell fluorescence (mean per cell, empty-well background subtracted) · GFP*. Wells measured differently
drawn together say *background differs between wells*. A run from before the choice left the background in its
cell fluorescence, which pulls a cell fluorescence fold change toward 1 (a steady floor sits in both halves of the
ratio); analysing it again removes it. The Metric menu names the metrics alone, since it is built before a dataset
is read.

- **Cell fluorescence** (of the chosen channel, e.g. *Cell fluorescence … · DAPI*) is *how bright the cells are*. It is the average, over the cells counted in the
  nanowell, of each cell's mean pixel intensity inside its segmented outline. It does not change with how many cells
  there are: one cell at 800 or ten cells at 800 both give 800. The run's fluorescence background is taken off it,
  the same level as off nanowell fluorescence (see *Fluorescence background* in the Analyze section). It needs segmented cells: a nanowell with no counted cell has no cell fluorescence (blank,
  not zero).
- **Nanowell fluorescence** (e.g. *Nanowell fluorescence … · DAPI*) is *how much light the whole nanowell gives off above its empty floor*. It
  is the sum of every pixel inside the nanowell (within 90 % of its radius, clear of the rim) minus the background
  level times the number of pixels. By default that level is read from the same imaging tile — the typical level of
  the nanowells' bare floor in that channel, with or without cells on it — so no empty nanowell is needed; a run set
  to the empty reference well takes that well's floor at the same timepoint instead. It uses no
  segmentation, so it counts light from cells the segmentation missed too. An empty nanowell reads near zero and
  can come out slightly negative.

So nanowell fluorescence grows with *both* the number of cells and how bright each one is; cell fluorescence follows only
the second. Ten cells as bright as one cell give about ten times the nanowell fluorescence and the same
cell fluorescence. With a nuclear stain such as DAPI, nanowell fluorescence tracks the amount of nuclear material — close
to cell number — and cell fluorescence tracks staining or DNA content per nucleus (a dividing or condensing nucleus is
brighter). Use cell fluorescence to ask whether the cells changed; use nanowell fluorescence to ask how much stained
material is in the nanowell, including when cells clump and the count is unreliable.

Their fold changes divide each timepoint by the baseline. A nanowell fluorescence at or below zero at the baseline
gives no fold change ("no signal above background at baseline"), since a ratio over nothing has no meaning; a
cell fluorescence fold change needs counted cells at both timepoints. Below the empty well's floor a value can be
negative, and a fold change over a baseline at or below zero has no meaning, so it is left blank.

**Cell Gating applies here too.** A nanowell's cell count, and its cell fluorescence, use only the cells the rest of
Review counts: the size and shape gate, cells excluded by hand and the scatter gates set on Home ▸
[Cell Gating](#cell-gating). So to drop objects by size from the nanowells, set *min area* / *max area* there. A
field left out as a whole — excluded in QC triage, flagged by the run while *exclude flagged fields* is on, or not
among the FOVs chosen on Cell Gating — is a tile at one timepoint here, and every nanowell it holds is left out with
the reason *field excluded*, empty ones included, rather than counted as emptied. Each nanowell's count is the run's count less the cells gated out of it, and cell fluorescence is
averaged over the cells kept; everything computed from the count follows — fold changes, growth rate, occupancy,
*Starting cells* and the *Subset* conditions. Confluence and nanowell fluorescence are measured from the
nanowell's pixels rather than from its segmented cells, so a gate cannot change them. While a gate leaves any cell
out, every figure says how many (*Cell Gating leaves out N of M cells …*), and Batch Export's Nanowells mode exports
the same numbers with the same sentence. A well whose per-cell table cannot be read keeps the run's own counts, and
the sentence names it.

- **Channel** — beside Metric, on every view: the fluorescence channel Cell fluorescence and Nanowell fluorescence are drawn for,
  in the figures, the site detail and the crop captions. It starts on the channel the Plotting tabs use when the
  run measured it, else on the first channel it measured. A channel the run read but did not measure in the
  nanowells is listed greyed, as *(not measured)*; its tooltip says to re-run the wells with it among the
  fluorescence channels. When the run measured no fluorescence at all, the list is empty and the fluorescence
  metrics are greyed, saying so.
- **Along x** — *Time*: one panel per well, or per replicate set with each member well side by side,
  timepoints along the axis and each well's median joined over time. *Wells*: one timepoint (the latest by
  default), wells and replicate sets along the axis. Growth rate and occupancy have one value per nanowell,
  so they are drawn across wells only.
- **Baseline** (in the Data tab's *Baseline* section) — what a fold change is measured from: the well's *earliest* timepoint, each nanowell's
  *first measurable* one (for a bubble that clears after the first timepoint), or any one timepoint of the dataset,
  listed after those two by its hours — for example the timepoint a treatment was added, so every fold change reads
  against it. Under a named timepoint, a well that was never imaged at it has no fold change (the figure counts its
  nanowells as excluded, "baseline timepoint not in this well") rather than one measured from another timepoint.
  The occupancy colors and *Starting cells* use the count at the same baseline.
- **Subset** — which nanowells every view uses. The quick choices keep the nanowells that held a given number of
  cells at the Baseline: *All nanowells*, *Starting cells ≥1 (occupied)*, *1 (single cell)*, *1–2* and *≥2*.
  *Custom subset…* or the **Conditions** row beside the list (it reads how many conditions the subset has) opens
  the subset editor as a page of the inspector — beside the figure at a desk, in the ⚙ Controls sheet on a phone —
  where you can combine any number of
  conditions. The page reads as rows: **Match** chooses whether a nanowell must meet *All conditions* or *Any
  condition*; **Saved** (its **⋯** menu holds Save, Rename and Delete) and **Name** (below) name the subset; then the
  conditions, one row each reading its rule — *Starting cells* on the left, *≥1* on the right; then **Add
  condition**, with **Clear** at its right to remove them all; and at the page's foot **Reset** and **Apply**. Press
  a condition's row to edit it on a page of its own, **Condition**: **Test** (what it tests), **At** (the timepoint,
  for a value read at one), **Compare** and **Value** (**Values** for imaging fields or verdicts, **Gate** for a
  gate), and **Remove condition** at the foot; **Back** returns to the list, whose row now reads the edited rule.
  Edits still wait for **Apply**. The page scrolls once it holds more than fits; the figure keeps its place either
  way. **Back** or **Close** in the inspector's header leaves the editor. A condition on the imaging
  field or the identity verdict picks its values on a page of ticks. Each condition tests one of:
  - **Starting cells** — the count at the Baseline;
  - **a metric** — cell count, confluence, cell fluorescence and nanowell fluorescence (per channel), any fold change or the growth
    rate. A metric with a value per timepoint is read *at baseline*, at the well's *earliest* or *latest*
    timepoint, at a timepoint you name, or *at any* / *at every* timepoint (*every*: the nanowell needs a passing
    value at each of its well's timepoints);
  - **position** — the *ring* (lattice steps from the central nanowell), the *distance from the centre* in µm (on
    the well's lattice at its measured pitch), or the address *q* / *r*;
  - **imaging field** — the tile the nanowell was cut from, *is one of* or *is not one of* the tiles you tick;
  - **on a tile seam** — *yes* or *no*: whether no one tile held the nanowell with margin, so it was counted from
    an image blended from the tiles covering it (a nanowell near the scan's outer edge counts too). Read at a
    timepoint like a metric: *no* *at every timepoint* leaves out every nanowell that was ever on a seam; *yes*
    *at any timepoint* keeps only those. Datasets analysed before seam nanowells were counted have them with no
    count;
  - **identity verdict** — the identity check's verdict on the nanowell's timepoint, *is one of* or *is not one of*
    the verdicts you tick: *confirmed*, *reference* (the timepoint the others are compared with), *partial* (most
    nanowells confirmed, some left out), *inconclusive* (the check could not decide — for one, the array's fitted
    rim centre disagreed with where the central square placed it), *contradicted*, or *not checked*. Read at a
    timepoint like a metric. The verdict belongs to the whole timepoint of the well, so every nanowell there shares
    it; *Identity contradicted* below is the answer for the nanowell itself. **Identity verdict · at every timepoint
    · is one of confirmed, reference** keeps only wells whose every timepoint the check confirmed;
  - **the nanowell's state at a timepoint** — eight more *yes* / *no* properties, read at a timepoint the same way,
    and each independent of the others (a nanowell in a field you left out is still *found by the run* if the run
    found it):
    - *Found by the run* — the run recorded the nanowell at that timepoint. **Found by the run · at every
      timepoint · yes** keeps only the nanowells tracked through the whole dataset; one that was lost and picked
      up again later is left out.
    - *Timepoint not addressed* — the run could not address that timepoint of the well at all, so every nanowell
      in it is unfound. Add *Timepoint not addressed · at every timepoint · no* to tell a single lost nanowell
      apart from a whole timepoint that failed.
    - *Array outline fitted* — the run fitted a circle to the outer edge of the well's whole nanowell array at that
      timepoint (it locates the array's centre from it). It is one answer for every nanowell of the well, and says
      nothing about any one nanowell's rim. *No* when no circle could be fitted, and always for an array whose
      outline is not a circle; no value for a timepoint the run could not place a lattice in at all.
    - *Nanowell rim fitted* — the nanowell's own rim was fitted at that timepoint (its rim focus was measured).
      *No* exactly where its crop is captioned *rim not fitted*; no value where the run did not measure the
      nanowell. **Nanowell rim fitted · at every timepoint · yes** keeps only the nanowells whose rim was fitted
      in every image.
    - *Identity contradicted* — the identity check found that the nanowell's address at that timepoint may name
      a different nanowell (a contradicted timepoint, or a nanowell a partial check left out).
    - *Occluded or clipped* — found, but its contents could not be measured.
    - *Rim out of focus* — flagged by the rim-focus rule (always *no* while that rule is off).
    - *In a field left out* — its imaging field is left out by Cell Gating, QC triage or the FOVs you chose.
    - *Measured without a count* — measured, but the run recorded no cell count.
    - *Count-disagreeing* — the run's cell count and its estimate from the cells' area differ by more than 30 % and
      by at least one cell (often a clump outlined as one cell).
    - *Partly visible* — only part of the nanowell was seen or imaged.

    *at any timepoint · no* on one of the last seven keeps the nanowells it never touched; *yes* keeps only those
    it did. With **Seam** and *Identity contradicted*, *Count-disagreeing* and *Partly visible* are the flags the run
    marks a nanowell with without removing it: a Subset of them set to *no* at the Timepoint leaves the same flagged
    nanowells out of every view, so the Distribution view and the Statistics tests compare the same nanowells.
    *No* keeps only the nanowells the run recorded as not flagged. A nanowell with no value for the flag at that
    timepoint is left out too, since nothing says it is clean: the run records no *Count-disagreeing* for any
    nanowell of a tile in which no cell stood alone (so no typical cell area could be measured), and no *Partly
    visible* for a nanowell it did not measure. The figure counts these apart from the flagged ones, under "with no
    value for a condition" in its Subset sentence.
  - **scatter gate** — *inside* or *outside* a gate you drew on the Scatter Plot over two nanowell metrics (with
    Observations set to Nanowells, or on its "Nanowell ▸" axes). Read at a timepoint like a metric: each nanowell at
    a timepoint is one point on that scatter, and *inside* means the point lies in the box. The condition follows
    the gate: move or resize it on the Scatter Plot and the subset changes with it. If the gate is deleted or
    renamed, the condition says "no nanowell gate by that name" and keeps no nanowell until you choose a gate
    again. Gates drawn over a cell metric are not offered, since they place cells rather than nanowells.

  A number is compared with ≥, ≤, =, *between* or *not between* (both ends included). Edits change only the
  conditions written in the editor: the line under them says *Not applied yet* and what they are, and nothing is
  redrawn until you press **Apply**. **Reset** puts back the conditions of the subset in use. A range typed upside
  down is said under the conditions, and Apply waits until it is fixed. Choosing a quick choice or a saved subset in
  the Subset box replaces any edits not applied.
  Distribution, Trajectories, Position and Extremes then draw, summarise and rank only the nanowells in the subset,
  and every figure says what the subset is and how many nanowells it kept of how many — and how many were outside
  it or had no value for a condition (a count that was occluded, a timepoint the nanowell was not seen at, a well
  whose pitch was not recorded: such a nanowell is never treated as zero). The subset comes before every other
  exclusion, so under *≥1* the empty nanowells are counted in that sentence rather than as "empty at baseline".
  Wells keeping fewer than ten nanowells are named, since each well counts once in a group's statistic whatever its
  size. The *Array* view keeps every nanowell and dims the ones outside; the occupancy key fades the classes the
  subset removes; a selected nanowell outside it still opens its detail, which names the condition it failed. The
  box is outlined while a subset is set, and the subset is kept with the page's settings. For clonality use the
  *Earliest* baseline: a count taken later — at a first measurable or a named timepoint — may follow a division,
  and the figure counts those nanowells.

  **Saving a subset by name.** The editor's **Name** box names the subset as written: type a name and choose
  **Save** in the **⋯** menu at the end of the Saved row (or press Enter) to keep it in this dataset. The same menu
  holds **Rename** and **Delete**; an entry that cannot act yet is greyed, and its tooltip says why. Save keeps the subset in use, so it waits while edits are not
  applied: press **Apply** first. Saved subsets are listed by name in the Subset box, between the
  quick choices and *Custom subset…*; choosing one makes it the subset again. Inside the editor, the **Saved**
  dropdown above the Name box lists them too, so you can switch between saved subsets while editing: choosing one
  makes it the subset in use, fills the conditions and the Name box from it, and discards any edits not yet
  applied (as **Reset** does). It reads *(not saved)* while the subset in use has no name, and is greyed out until
  something is saved. The box shows a saved subset's name
  only while its conditions are exactly the saved ones — change one and it reads *Custom subset…*, with the saved
  one left as it was (save under the same name to replace it). **Rename** gives the saved subset in use the name
  typed; **Delete** forgets it, and the figure keeps using its conditions until you choose another. Each dataset
  keeps its own saved subsets (up to 50, names up to 60 characters), in its `persistence.json` with the page's
  other settings. The same conditions are saved under one name only: saving them again under another says which
  name already has them. **Reset view** puts the page's controls back to their defaults and keeps the saved
  subsets. Restoring a Saved Plot keeps them too: the plot comes back with the subset it was drawn with, but your
  list of saved subsets stays as it is now. If that subset has since been deleted or renamed, the box reads
  *Custom subset…*, since it is no longer saved under that name.

  **The figure names its subset.** Every view drawn with a subset (all but Identity) writes it at the figure's top
  left: **Subset: “name”** for a saved subset, or the conditions themselves for one that is not saved. The line is
  part of the figure, so a plot sent to Saved Plots, exported or put on a slide still says which nanowells it shows.
  It names a saved subset only while the conditions drawn are exactly the saved ones, and it follows a rename on the
  next redraw. Batch Export's Nanowells figures and the Scatter Plot's nanowell scatter carry the same line.
- **Timepoint** (on *Along x: Wells*) — the timepoint drawn. **vs**, the group to compare against, is offered on the
  **Statistics** view only: the Distribution view writes no comparison beside its swarms.
- **Names.** Wells and groups are called what every other tab calls them: a replicate group by its name, a well by
  the name you gave it on Well Labels or, failing that, by the sample variables it holds (`HeLa · 1 µM`). When two
  wells drawn side by side share a name, each gets its well added (`HeLa · 1 µM (A01)`); the views of one well and
  the **Well** list always show both. Under a group of several wells, each well's own swarm is marked with its well.
- **Group by** (once the plate has a variable, Home → Sample Map → Variables) and **Color & split** (always
  listed; with no variables its page says so and where to define them) — the same
  controls as on the Plotting row, and the same settings: choosing one here changes it on every plot, and one chosen
  on a Plotting tab shows here. **Group by** pools the page's wells by a variable's values instead of by your
  replicate groups, one group per value, on every view; wells with no value are not drawn. **Color & split** (on
  *Distribution*) holds **Color by**, **Split by** and **Then by**, which change how the groups look, never a
  value. *Color by* colors each group's dots by its value, with a key naming the values at the top right, in
  place of the occupancy colors — those come back when *Color by* is set to *Occupancy* again, and the
  footer says so while they are off. *Split by* arranges the groups into one labelled band per value: on *Along x:
  Wells* the band names sit under the group names with a line between bands, and *Then by* adds a second row of
  bands inside them; on *Along x: Time* each panel's title starts with its band. A group whose wells hold
  different values is colored and banded as `—mixed—`, and one with a well you have not filled as `no value`.
  Batch Export's Nanowells mode draws its figures without them.
**Fixed cohort**, **Moving average**, **Baseline average**, **Rim focus** and **Responding above**, below, are on the
inspector's Data tab, in its *Cohort*, *Baseline* and *Smoothing* sections:

- **Fixed cohort** (on *Distribution*, *Trajectories* and *Statistics*) — use only the nanowells with a value at every
  timepoint of their well, so a line over time follows one set of nanowells instead of whichever could be
  measured at each timepoint. The others are counted among the exclusions as "outside the fixed cohort", and
  the footer gives the cohort's size.
- **Moving average** (on *Distribution*, *Trajectories* and *Statistics*) — a number of timepoints, 1 (off) or 2 to 9: each nanowell's
  value at a timepoint becomes the mean of its values at that timepoint and the ones before it, that many in
  all. The window counts timepoints, not hours, so with unevenly spaced acquisitions it covers a different
  stretch of time at each step. A value is averaged only when the nanowell has a value at every timepoint of
  its window, so the first timepoints (before a full window), and any window with a gap or a timepoint whose
  nanowell identity is not confirmed, have no value; they are counted among the exclusions with that reason
  rather than averaged over fewer timepoints. With *Fixed cohort* ticked too, the cohort is chosen from the
  measured values and then averaged. The footer states the window, and the figure's top-left line — where the
  Subset's name goes — says *Moving average over 3 timepoints (trailing)* (or *centred*, and *; baseline over 2*
  when the baseline has its own window), beside the subset's name or on its own, so a saved or copied figure still
  says its values are averaged. The Distribution window's pop-out says the same in its title. Views the moving
  average does not reach (Array, Position, Extremes) and metrics with one value per nanowell say nothing of it.

  The menu in place of the label chooses the kind of window. **Moving average** (the default) is the one above:
  it ends at the timepoint, so no later timepoint — one that may already show a treatment — reaches it, but every
  change is drawn about half a window late. **Centred average** puts the timepoint in the middle: the mean of it,
  as many timepoints before it and as many after it, so the line does not lag. Only an odd window has a middle, so
  a centred window is 3, 5, 7 or 9 (the box steps by two, and an even window is taken one down, which the status
  line says); the first and last timepoints, without a full window around them, have no value, counted as
  "before the first full moving window" and "after the last full moving window". For a fold change the centred
  window must also start after the baseline, so it reaches a timepoint only from half a window plus one after the
  baseline: a centred window of 3 over fold changes from the *Earliest* baseline has no value at the second
  timepoint (its window would hold the baseline) and starts at the third, while a measured value such as the count
  has one at the second. The *Baseline average* always looks back only. The footer says
  which kind of window was used.

  A window longer than the series allows leaves nothing to draw — for example a window of 3 on a plate with
  two timepoints, a fold change whose baseline has fewer timepoints after it than the window, or *Along x:
  Wells* at the first timepoint. The figure then says so in place of the plot, with the reason and the longest
  window that would draw something (or that none would, in which case set the window to 1).

  For a **fold change**, each window starts *after* the baseline timepoint: a window that included the baseline
  would average in its fold change of exactly 1 and pull the first values after it towards 1, and one that
  reached before it would mix in values from before the reference point. Those timepoints are counted as
  "moving window reaches the baseline". By default the baseline itself is the single value measured at the
  baseline timepoint — only the endpoint is averaged — and the footer says so. log₂ count fold changes are
  averaged as logs, which is a geometric mean of the ratios.
- **Baseline average** (beside *Moving average*, for a fold change) — a number of timepoints, 1 (off) or 2 to 9: the baseline
  becomes the mean of the nanowell's measured values (its count, confluence, cell fluorescence or fluorescence) over
  that many timepoints, of the same kind as the *Moving average*: with **Moving average** (trailing), the baseline
  timepoint and the ones before it; with **Centred average**, the baseline timepoint and as many after it as before
  it — so 3 or 5 (an odd number; the box steps by two), and with the baseline at the second timepoint a window of 3
  is the first, second and third timepoints. A centred baseline window takes in timepoints after the baseline, which
  may already show a treatment applied at the baseline; choose the trailing kind when they must not count. Like the
  moving average it is used only when every timepoint of its window has a
  value; a nanowell whose baseline window is incomplete has no fold change, counted as "baseline window before
  the first timepoint", "baseline window after the last timepoint" (centred), "baseline window has a gap" or
  "baseline window not joinable". It is greyed, with the
  reason in its tooltip, while the *Moving average* is off, for a metric that is not a fold change, and with the
  *Earliest* and *First measurable* baselines — the first has nothing before it, and every timepoint before the
  first measurable one has no value, so no window could ever be complete — choose a timepoint. The footer states
  the baseline's window. A window that cannot fit around the baseline — trailing and wider than the timepoints up to
  it, or centred and reaching past the first or last timepoint — leaves no fold change at all, and every view says
  so in place of the plot ("Baseline average over 5 timepoints, centred: no fold change is left to draw … Set
  Baseline average to 3 or less, or choose another Baseline.").
- **Rim focus** (a switch, on by default) and its percentage box on the same row — leave out a nanowell at any timepoint where its own rim
  was out of focus. Every nanowell run measures each nanowell's rim sharpness (the `focus` column of
  `nanowells/<well>.csv`), so this works on datasets you already have, with no re-run. A nanowell is out of
  focus at a timepoint when its rim is less sharp than this percentage (75 % by default, any from 1 to 95; a
  number outside that is refused, and the status line says so) of the sharpest tenth
  of its well's rims at that timepoint — so one soft tile is caught while the rest of the well is sharp. There
  it has no count, confluence or fluorescence, no fold change from or to it and no growth rate through it; its
  state reads *rim out of focus*, the Array view hatches it with dots, its detail names the timepoint, and the
  footer counts the nanowells left out. Two things it cannot see, and the footer counts both: a timepoint
  blurred evenly across the whole well (there is nothing sharp to compare with), and a nanowell whose rim could
  not be fitted (it has no rim focus, so it is kept unchecked). A well with fewer than ten rims at a timepoint
  is not judged. The footer says it briefly — *Out of focus, left out: 12 nanowell-timepoints (6 nanowells; rim
  under 75% of its well's sharpest)* and *Focus unchecked: 3 rim not fitted* — where "the well's sharpest" is the
  sharpest tenth described above. A percentage typed into the box takes effect as any typed number does (see
  *Typing a number*): on Enter, on Tab, or a second after you stop typing; the page redrawing meanwhile (tiles arriving on the Array view) never puts the old number back. It is the same switch as **Exclude out-of-focus nanowells** on the Cell Gating tab — ticking
  either ticks both — so the cells of an out-of-focus nanowell also leave Plotting, Scatter, histograms and
  exports, not only this page. Turning it on changes the numbers a figure draws, so a figure saved before it
  existed redraws with it applied; untick it to see the run's own counts. Batch Export's Nanowells mode uses the
  same setting.
- **Responding above** (on *Distribution*) — the number a nanowell's value must be above to count as
  responding, for the metric shown. Set one for each metric you use (a fold change, a count, a confluence, an
  intensity); each is remembered separately, and a channel's cell fluorescence separately from another's. The figure
  draws it as a dashed line and states each group's fraction responding — the mean of its wells' fractions —
  at the latest timepoint, or at the timepoint drawn along wells. With the field empty no fraction is
  computed, and the footer says so: there is no default.
- **Well** and **Timepoint** (on *Array*) — the one well drawn, from the wells selected, and its timepoint; the
  view starts at the well's first timepoint. The Timepoint control is the same as on the Plotting tabs: the
  timepoints in time order, named by their hours (or by name when a timepoint has no recorded time). One timepoint is shared by
  every view, so a timepoint chosen on one carries to the next wherever it exists.
- **Well**, **Timepoint** and **Largest & smallest** (on *Extremes*) — the well whose nanowells are ranked, the
  timepoint they are ranked at (the well's latest by default), and how many each block shows (1 to 12, 5 by
  default). **Timepoints** chooses which of the well's timepoints the montage shows (all by default),
  **Cells** draws the cells the run counted on every crop (see *Site detail*), **Metrics** shows or hides the
  numbers written on each crop (its fold change and its line of measurements), the box after it chooses the
  image the crops are cut from — *Phase* or a fluorescence channel — and the page's **Display range** (Display ▸
  Display range) sets how bright they are drawn (see *Site detail*).

**Reading the figure**

- The figure's footer is on a **Details** page rather than on the figure or under it, so the panels have the
  room. **Details** is the last button of the row under the figure, and reads how many alerts there are
  (*Details · ⚠ 2*); hover over it for the line of counts. Press it to open the page — beside the figure at a desk,
  a sheet over it on a phone — and press it again or ✕ to close it. The page starts with the line of counts and how
  many alerts and notes it holds, in the warning color when there are alerts, then the alerts (wells selected without a nanowell table, excluded
  fields, gated cells, rims out of focus, what the Subset kept, a fixed cohort or moving average, the fraction
  responding at your cut, the timepoint names under the hours axis, the identity marks, and anything the figure had
  no room to draw), then the notes on how to read it (how whole-number values are packed, how the line is drawn). The
  key to the dots' colors stays on the figure. Batch Export writes the whole footer on its figures, which have no
  Details beside them.
- Dots are colored by the number of cells in the nanowell at baseline: an open ring for 0, then 1, 2 and 3+
  (the key at the top right names the baseline). Grey ("?") is a nanowell whose count at baseline is unknown.
  Saved and copied figures use the white-background shades of the same key.
- Counts and occupancy are whole numbers, so hundreds of nanowells share a value; their dots are packed into
  a band within ±0.4 of the value, starting on the value itself, and the notes in **Details** say so.
- A swarm with more dots than its slot can hold says how many were not drawn under it — "+N at 0", or
  "+N at 0–4" — beside its exclusions. Every nanowell with a value is either a dot or counted there. When the
  window is too narrow to write those under each swarm, only the number used is written above it and the footer
  says the rest are in its totals; widen the window to see them per swarm.
- The panels share one y scale, written on the left column, so wells read against each other. Over time the
  axis is in hours (*Time (h)*, under the bottom row), and the footer names the timepoint at each hour; if any
  timepoint has no recorded time, the axis is ticked by timepoint name instead. Fold changes carry a dotted line
  at no change (1×, or 0 on log₂).
- Text on this page is drawn at a share of the **Style** font sizes, scaled to the size of a panel, so a
  grid of wells stays legible; raising a size in Style still raises it here.
- **Show** (Auto / Beeswarm / Violin / Histogram), in the Appearance tab's *Plot* section, chooses how each well's nanowells are
  drawn. **Auto** draws dots while a column holds four wells or fewer, and past that one violin per well, with its
  median (or mean, for a metric averaged per well), since a slot shared by many wells is too narrow for readable
  dots. **Beeswarm** always draws dots — a crowded slot draws what fits and writes "+N" under it for the rest —
  **Violin** always draws violins, and **Histogram** always draws each well as a vertical histogram mirrored
  about its slot, with the same median tick. A well no shape can be drawn for — a violin of nanowells all holding
  the same value (every nanowell one cell, at a single-cell-seeded start), or a histogram of fewer than three
  values — is drawn as its dots instead, and the footer counts how many. Single nanowells can be clicked only where
  dots are drawn; a window (below) reaches them anyway, and the footer says when violins or histograms stand in for
  dots.
- **Bins** sets the histograms' bin count (2–200, default 30). Every well's bars sum to 1, and every well in the
  figure — across all its panels, which share one y axis — is binned on one set of edges and measured against one
  width scale, so widths compare across wells. A cell count bins on whole numbers, one bin per value when the
  range fits, so a request for 30 bins over counts of 0–4 draws 5; with **Style → Y log** on, the bins are
  log-spaced. The footer says how many bins were drawn and what the widest bar means. Greyed unless Show is
  Histogram.
- **Smoothing** sets how smooth the violins are: their kernel bandwidth as a multiple of the automatic one
  (Scott's rule), from 0.25× to 3.00×. 1.00× is the automatic bandwidth; lower follows the data more closely and
  shows separate clusters, higher merges them. The figure redraws when the slider is let go, and the footer
  states any setting other than 1.00×. Greyed under Beeswarm and Histogram, which draw no violins. Show,
  Smoothing and Bins are kept with the page's settings, and Batch Export's Nanowells mode draws its Distribution
  figures with them.
- **Nothing without a number is drawn, and nothing is dropped silently.** Under each swarm, "excl. N" counts
  the nanowells that have no value there, and the footer lists them by reason: occluded, clipped, no address,
  not located, fused (no count), empty at baseline, no cells at baseline (none at the baseline, cells later), and so on.
  "Nanowells used U of R" (on *Along x: Time*, "Nanowell × timepoint values", since a nanowell is counted at
  each timepoint) adds up the panels drawn, and the number of wells; past twelve panels the rest are named,
  not counted. A selected well with no nanowell table is named in the footer, not drawn.
- **Nothing is drawn or written beside a swarm** — no summary marker, no interval, and no comparison with
  the control group: the dots are the figure. To compare groups with a control, use the **Statistics** view,
  which tests them with wells as the replicate unit.
- Times are each timepoint's recorded start from the acquisition record. When the record cannot give every
  timepoint a time, the timepoint labels are used and the footer says so.

**Drawing a window**

Drag a rectangle on a Distribution panel to select the nanowells by where their values fall, rather than by which dot
you can click — which includes the nanowells in a density and those counted under "+N at …", that no click reaches. A
short press (a few pixels) is still a click and selects one nanowell; a longer drag draws a window.

- The window is a **range of the metric** (both ends included) over the **swarms you drew around**: a column is a
  timepoint along *Time* or a group along *Wells*, and a replicate group draws each of its wells side by side inside
  it. A swarm is taken when the box reaches its middle, so a box around one well's dots takes that well and not the
  one beside it, and a box that strays a little past a column's edge does not take the next column. A box over a
  whole column covers that column on every panel. Where a dot sits sideways inside its swarm never matters. A
  translucent band marks what it covers, and a ring marks each member's dot.
- While a window exists for the metric and axis drawn, a **Window** chip under the figure reads its range, and its
  **Window** page in the Inspector (opened for you when you draw one) says the range and how many
  nanowells are inside — over several timepoints, both **inside at every covered timepoint** and **at any** — and how
  many members have no dot on the figure, by reason: *in panels not drawn* (past the twelve a figure draws), *in
  densities*, *in overflow*. A nanowell with no value is never inside.
- The page is the sentence on a line of its own with the controls wrapping beneath it, so on a phone every control
  stays whole and reachable.
- **Low** and **High** take typed numbers (Enter to apply; a number the wrong way round is swapped, text that is not a
  number is put back), which is also the way to adjust a window on a phone. **every timepoint | any timepoint**
  chooses which of the two counts is the window's members: *every* needs a value inside the range at each covered
  timepoint the panel has, *any* needs one. **This panel only** restricts the window to the panel it was drawn in;
  by default it covers every panel, since the panels share one scale. **✕** clears it.
- The window reads the values as drawn, so Baseline, Fixed cohort, Moving average, Rim focus and the Subset are
  already applied. When one of them changes after the window was drawn, the strip says which, and how the count moved.
- There is one window per metric and axis, kept with the page's settings. Another metric or axis hides it; coming back
  shows it again.
- **Hold Shift while dragging to add a box to the window** instead of replacing it, so one window can hold separate
  regions — say the high tail of one well and the low tail of another, or two ranges in one column. Each box draws its
  own band, a nanowell inside any box is a member, and the strip says how many more boxes the window holds. Low and
  High edit the newest box; *every | any timepoint* and **This panel only** apply to them all.
- **Open in pop-out** shows the nanowells inside the window in the pop-out (see *Nanowell crops*).
- **Use as subset** keeps only the nanowells inside the window: they are added to the page's **Subset** as a
  condition, *inside “Window 1” · N nanowells*, applied at once, so the Distribution — and every view
  the Subset governs — loses the others. The window is then cleared. **The Subset holds one window at a time**: drawing
  another box takes the earlier window out of the Subset first (the status bar says so), so the new box selects from
  every nanowell rather than from what the last one kept, and pressing the button again replaces it. **Hold Shift**
  while drawing that box to keep the earlier window's nanowells as well: they are carried into the new window (the
  strip counts them as *kept from the earlier window*), so pressing **Use as subset** again keeps both regions. Repeat
  to build a Subset from as many separate regions as you need. Your other Subset conditions stay. The list of nanowells is frozen when you press the button; it does not follow
  the window afterwards. It cannot narrow a Subset that keeps nanowells meeting *any* of several conditions — the strip
  says so; set the Subset to *all* first. The Subset's editor lists each window as a row you can switch between
  *inside* and *outside* or remove (**×**, then **Apply**), which brings the other nanowells back.
- Once a window is in the Subset, the inspector's **Detail** tab shows it (and opens on it when you press **Use as
  subset**): how many nanowells it keeps and from which wells, then **Remove from subset**, then the metric, range and
  timepoints it was drawn over, and the nanowells themselves with the values the Distribution plotted for each — tap one to see its own detail, and **Clear selection** brings you back. **Remove from
  subset** there undoes **Use as subset**: the window leaves the Subset, the other nanowells come back, and its box is
  drawn on the Distribution again exactly as it was, so you can adjust it or clear it. The box comes back however the
  window leaves the Subset — removed in the Subset's editor, or **All nanowells** or a saved subset chosen instead.
  While you look at one of its nanowells, the top of that nanowell's detail reads *In “Window 1”* with the same
  **Remove from subset**. For six seconds after **Use as
  subset** a message at the bottom right also offers **Undo**, which does the same. The Subset chip in the line under
  the figure (on a phone, in the bottom bar) is the last thing there to give way to a narrow screen: it shortens to
  **Subset ›** before it goes into the **⋯**, and tapping it opens the Subset's conditions.

**The other views**

- **QC** — the whole plate at a glance: every well down the side, every timepoint across the top, and each cell
  saying what, if anything, needs doing about that timepoint. It reads every well's records itself, so it works
  with nothing selected on the plate. Each cell is one of:
  - **not addressed** (solid amber, `!`) — the run could not number the nanowells, usually because it could not
    find the central square; an anchor fixes it. If the last run already tried the anchor set there and could not
    use it, the hover text says so;
  - **anchor waiting** (blue, horizontal lines, `A`) — an anchor is set and no run has used it yet: **Re-run
    anchored wells…** addresses it;
  - **not located** (grey, vertical lines, `–`) — the run could not place the array at all (no lattice, a refused
    orientation, …); an anchor cannot change that;
  - **contradicted** (`xx`, `X`), **inconclusive** (`//`, `?`), **partial** (`\\`, with how many nanowells it leaves
    out) and **not checked** (`..`) — what the identity check said (see *Is each nanowell the same
    nanowell at every timepoint?* below), with the same hatches the line plots use;
  - **minor partial** (`\\` in green) — a partial timepoint leaving out at most 5% of the nanowells it compared,
    and **addresses agree** (`//` in green) — an inconclusive one whose every address lands on itself, doubted only
    by the array's fitted outline. Neither needs a look: the first's few left-out nanowells already stay out of every
    comparison, and no anchor changes the second. They are not counted in the title, which says how many there are
    in a note beneath it;
  - **reference** (`R`) and **confirmed** — nothing to do.

  A timepoint that was not addressed is shown as such even when the identity check calls it inconclusive: the
  anchor is what fixes it. The title says how many timepoints need a look and in how many wells, and the legend
  counts every state on the plate. **Show** chooses the rows: *Needing a look* (the default) shows only wells with
  something to look at and says how many it left out; *All* shows every well. On a large plate the rows are banded
  by plate row and labelled by its letter; pointing at a cell names it in the readout, and its tooltip says what
  the state means and what a click does. **Click a cell** that needs a look to resolve it: it opens where it is
  fixed, with a card saying what is wrong, what to click and where, and what happens next, and the walk goes on to
  the next timepoint of the same class (see *Setting the anchor by hand*). A confirmed or reference cell opens on
  **Identity**. Beside **Show**, **Problem ›** opens a page that chooses the class of problem to resolve, each listed with its count
  (until you choose, the worst class on the plate); **Resolve** — the highlighted button, which says what it will
  walk (*Resolve: 330 timepoints*) — steps through that class from its first timepoint; the **One per well** box
  narrows the walk to each well's first (*Resolve: 61 wells*); and **Re-run anchored wells…** puts the anchors to
  use. While there is anything to walk, the figure says to press Resolve or click a cell. A contradicted or
  inconclusive timepoint whose doubt is not its central square — most often an inconclusive one whose addresses all
  land on themselves while the array's fitted outline disagrees — is left out of the walk, because an anchor only
  says where the square is and cannot change it; the figure says how many were left out and why. Clicking such a
  cell still opens it, with *Set anchor* off and a card saying what the doubt is.
- **Trajectories** — one panel per well: a thin line per nanowell through its values over time, colored by
  its occupancy at baseline, and a thick line for each occupancy class's median. A gap is a timepoint without
  a value. Growth rate and occupancy have one value per nanowell, so they are greyed here.
- **Position** — the metric by ring (lattice steps from the central nanowell), per well: the median and the
  interquartile band, and below it the share of each ring's nanowells without a value — including those not
  seen at that timepoint. It checks for an edge effect, and makes no test. A selected well with no addressed
  nanowells at the timepoint is named in the footer.
- **Extremes** — a montage of one well's nanowells with the largest and the smallest fold change of the
  Metric at the chosen timepoint: the top block holds the largest, most extreme first, the bottom block the
  smallest, and each nanowell is a row of its crops at every timepoint of the well, so you can see what the
  biggest responders and the non-responders looked like over time. Every metric is ranked by its fold change
  against the Baseline — Cell count by the count fold change, Confluence by the confluence fold change, and so
  on; growth rate and occupancy have no fold change over time and are greyed. Each row is labelled with its
  rank, address and the fold change it was ranked by, and the ranking timepoint's column is outlined. Each crop
  carries its own numbers inside it, so they take no room from the crops: the fold change at that timepoint in its
  top-left corner, and along its foot as many of the nanowell's measurements there as fit one line — cell count,
  confluence, then the channel's nanowell fluorescence and cell fluorescence. The pop-out writes all of them under each panel. The
  montage fills the figure: the Largest and Smallest blocks sit side by side whenever that gives bigger crops, and
  **Timepoints** (beside *Largest & smallest*) chooses which timepoints are shown — fewer give bigger crops; the
  ranking timepoint is always shown. Crops too small to hold a line of measurements show the fold change only, and
  the caption says so. All crops share one brightness scale, so a nanowell that filled
  with cells reads brighter than one that emptied. Nanowells without a fold change at the ranking timepoint
  (occluded, no cells at baseline, and so on) are not ranked and are counted by reason in the caption; a well with
  fewer nanowells than both blocks need splits them between the two and never shows one twice. Click any crop
  to open that nanowell's site detail. The crops are cut from the run's raw images as for the site detail, in
  one pass for the whole montage, so it fills in a moment after the ranking is drawn.
- **Statistics** — tests whether wells, or groups of wells, differ in the **Metric** at the **Timepoint** (the
  latest by default), modelled on the Statistics tab. It compares exactly the dots the Distribution view draws
  *Along x: Wells*: the **Baseline**, **Subset**, **Fixed cohort**, **Moving average** and excluded wells all apply
  (the report states the cohort and the window when they are on), and every nanowell
  left out is counted under its sample. The report's first line names the timepoint by its label and its hours
  (*at t_a · 5 h*), so it can be matched to the Timepoint menu, which lists the hours. **Compare** chooses what one value is:
  - *Wells (nanowells as values)* — each well is a sample and its nanowells are the values. This says whether
    these wells' distributions differ. It says nothing about the conditions behind them, because the nanowells
    of one well share its medium and handling and are not independent replicates; the figure says so whenever
    this is chosen.
  - *Groups (well medians as values)* — each replicate set from Sample Definitions (or a well standing alone) is
    a sample and its wells' medians are the values, one per well. This is the comparison of conditions; a group
    needs two wells with a value to be tested.

  **Test** is a Welch or Student t-test, Mann-Whitney U, Kolmogorov-Smirnov (which compares whole distributions,
  and the figure then draws each sample's cumulative curve), or Dunnett. **vs** lists the samples: with none
  chosen every pair is compared; with one, each other sample is compared with it only — fewer comparisons, the
  family a plate design usually means. Dunnett always needs a control and corrects for its own family
  (*p_Dunnett*); the other tests print the raw *p* and the Benjamini-Hochberg adjusted *p_BH* when more than one
  comparison has a p, and the stars are of the adjusted p. A family of one — or one in which only one comparison
  could be computed — prints that p as plain *p*, and the line under the comparisons counts how many were made, how
  many were computed, and whether anything was corrected. With three or more samples an omnibus (one-way
  ANOVA, or Kruskal-Wallis for the rank tests) is stated first. Each sample gets a line with its n, mean, sd,
  median and interquartile range (and a 95% interval on Groups); each comparison its statistic, p, stars, Hedges'
  *g* and the difference of means with its 95% interval (Welch's *t* interval when a sample holds fewer than 30
  values, a bootstrap from there). Mann-Whitney's p is exact whenever the two samples are small enough to count
  every arrangement, tied values included. Above the report a box per sample (the dots
  over it, the mean as a diamond — with its 95% interval on Groups) shows what was compared, with a bracket and
  stars over each comparison below 0.05. A comparison that cannot be made says why in its row (fewer than two
  values, two samples holding the same constant), never a number. More than 15 comparisons are not run: choose
  a control under **vs** or exclude wells. *Save figure* saves the figure and its report together.

  **Test: Rare responders (vs control, wells as units)** asks a different question: does a treatment group hold a
  *handful* of nanowells per well that grew far more than control nanowells ever do, while the rest of each well
  looks like control? ([Statistics primer: Rare responders](#statistics-primer-rare-responders) explains each test
  and how to read it.) A mean or rank test is blind to an effect that sparse. Wells are the units throughout: the
  nanowells of one well share its medium and handling, so they are not independent replicates.

  **One test decides, two support it.**
  - The **exceedance test** decides the verdict. It counts, per well, the nanowells that grew past the **control
    cutoff** — the control's 99th percentile, for nanowells that started with the same number of cells — and asks
    whether the treatment wells hold more of them than the control wells do (a beta-binomial regression that allows
    wells to differ). It is the question asked, in counts you can check.
  - **Higher Criticism** (a few extreme nanowells, with no fixed cutoff) and the **upper-tail shape test**
    (Anderson–Darling: any difference in the top of the distribution) are reported beside it and never change the
    verdict. When one of them finds what the exceedance test did not, the figure says what that usually means:
    Higher Criticism alone points at nanowells just under the cutoff; the shape test alone is a shift of the tail,
    which by itself is not rare responders.

  Choose the control group under **Control** (the band's *vs* combo, captioned *Control* while this test is chosen),
  with the control and treatment groups shown on the plate. When one group's name says it is a control — *ctrl*,
  *control*, *DMSO*, *vehicle*, *untreated*, *mock*, *negative* — and no control is chosen yet, choosing this test
  preselects it, and the figure says so at its top, under the groups line ("ctrl was taken as the control because of its name…"); choosing a
  control yourself ends the guess. Two such names, or none, and nothing is guessed. With replicate
  sets defined, a click on a well in the plate shows or hides that well's whole group, so a click on a group that is
  already shown hides it: when the control is hidden the figure says so and names the wells that bring it back, and
  when every group is hidden the page says that rather than "No nanowell wells selected". **All** under the plate shows
  every group again; *vs* keeps the control you chose meanwhile. Every other group drawn is tested against the
  control.

  **Several donors.** Cells from different donors differ in how often a nanowell grows and in whether a molecule
  wakes any T cell at all, so each donor is its own experiment. Define a sample variable that says which donor each
  well comes from (Home → Sample Map → Variables; name it *Donor* and it is used without being chosen) and the
  **Donor** combo beside the Test reads it. Each treatment group is then tested against the control group **of its
  own donor**, and q corrects each p across the groups tested **for the same donor**, never across donors. The
  control you choose under *Control* is your donor's; each other donor's control is the group that matches it on
  the variables that set it apart within its donor — choose *D1 DMSO* (Donor 1, Molecule DMSO) and donor 2's
  control is the group with Donor 2 and Molecule DMSO. A variable every group of a donor shares, such as the donor's
  age, plays no part. Every group must come from one donor, so define replicate sets per donor (*D1 Drug X*,
  *D2 Drug X*) rather than grouping by a variable that pools donors. The figure names, at its top, every group it
  did not test and why: wells from more than one donor, a well with no donor value, or a donor with no group (or
  two groups) matching the control. Choose **— none** under Donor to test every group against the one control and
  correct them together; the combo is hidden while the plate has no variable. **With no donor given** — no variable
  named Donor and none chosen, or a Donor variable that no drawn well has a value for — every group is treated as
  one donor, tested against the one control and corrected together, and a warning at the top of the figure says so
  (*⚠ No donor given: …*). Choosing *— none* yourself draws no warning.

  The value is the page's **Metric** at the **Timepoint** — a fold-change metric compares each nanowell
  with its own **Baseline** — with no grouping by starting cells, and **Responders higher / lower** (beside the Test)
  chooses the tail the tests look in. When the Timepoint names one the drawn wells were not imaged at (the page has
  one Timepoint for every view, and the Array view offers a single well's), the test reads the latest timepoint they
  have, as the other tests on this view do, and Details names the timepoint read. **Subset**, Cell Gating, the rim focus rule and the **Moving average** apply:
  with the moving average on, each nanowell's value is its moving average at the Timepoint, taken exactly as the
  other tests on this view take it, and the figure carries the *Moving average over N timepoints* tag. The Fixed
  cohort does not apply, and the report says so when it is ticked; *Compare* is hidden while this test is chosen,
  since it never applies. Nanowells with no cell at the start, or not measurable at the timepoint, are left out and counted in the
  report. A Metric with one value per nanowell — the growth rate, the occupancy class — has no timepoint: the
  Timepoint does not apply to it, and a nanowell is left out only where that Metric is undefined (a growth rate needs
  three timepoints with cells), so the test is on the same nanowells the other tests on this view compare. A group or control with fewer than two wells is not tested as a group, and the figure says so.

  **Reading the figure.** The figure's first line says how its plots are grouped: how many groups were tested,
  each with its wells, and the comparisons that makes — each group against the control (for example *4 groups
  tested: control DMSO (A01, A02, A03) · Drug X (B01, B02, B03) · … → 3 comparisons, each against DMSO*). Split by
  donor, it lists each donor's control and groups in turn, and each comparison's name ends with its donor
  (*Comparison 3 of 3: D2 Drug X vs D2 DMSO (Donor 2)*). Then each
  comparison's answer, under its name (*Comparison 1 of 3: Drug X vs DMSO*), in counts — and when it is *cannot be
  decided*, why, on the same line (for example *— the deciding test needs at least 3 control wells (this design has
  2)*): for example *drug: rare responders detected. 12 of 180 drug nanowells (6.7%) grew past the control cutoff (its
  top 1%), against 0 of 240 control nanowells (0.0%) · 3 drug vs 4 control wells.* With 16 wells or fewer the verdict
  also needs the relabeling of the wells to agree, and when it does not, the same line says why (for example
  *cannot be decided with these wells — with 3 + 2 wells … relabeling gives p = 0.1, the lowest 3 + 2 wells allow
  (1 in 10) … These wells cannot say more: add control wells, or test fewer groups*).

  Then **one block per test**, each framed and headed by the test's name, whether it decides the verdict, what it
  asks, and every comparison's p. The bar down a block's left edge gives its role: blue for the test that decides,
  grey for the supporting tests, amber for the one that is description only.
  1. **Exceedance test — decides the verdict.** Every well's share of nanowells past the control cutoff, with its
     count (*4/60*), all comparisons on one plot: the control wells in grey, the shaded band the range they span
     (what chance gives on this plate), then each group's wells in their plate colors, with the group's name and p
     over them. A treatment dot above the band is the effect. Under it, one plot per comparison of the Metric's
     distribution (titled with the Metric): for each value along the bottom (2×, 4×, 8×… for a fold change), the
     share of nanowells at or below it — the group solid in its plate color, control dotted, the cutoff dashed.
     Responders higher show as the solid curve stopping short of the top, past the cutoff; responders lower as it
     rising early; a whole curve moved sideways is a general shift instead.
  2. **Higher Criticism — supporting.** Every well's highest excess score on one plot, then one plot per comparison
     of each well's excess score over its nanowells, most extreme first. A well whose most extreme nanowells are all
     past all but a few control values gets **no HC score** — Higher Criticism leaves those out by definition — and
     is marked so on both plots rather than left out; so does a well of fewer than 10 nanowells, which is too small
     for Higher Criticism, and its mark says that instead. The group's HC p is then computed from its other wells, and
     says so: *p = 0.25 — from D01, D03; D02 has no HC score*. That p is still valid, but it says nothing about the
     unscored well, which is usually the strongest; the exceedance test is the one that counts it.
  3. **Shape test — supporting.** Every well's upper-tail Anderson–Darling score against the control wells, on one
     plot, wells as the units like the two above.
  4. **Pooled shape test — description only.** One plot per comparison of the gap between the control's and the
     group's share of nanowells at or below each value (the two curves of block 1, one subtracted from the other),
     shaded to 0. Above 0, more of the group lies above that value than of the control. The test squares that gap
     and sums it over every value, on both sides, which is what the shading shows. Its heading
     says it treats every nanowell as **independent**, so its p is not calibrated: nanowells of one well are not
     independent, and this p overstates the evidence. It can never change the verdict.

  The plots of one comparison sit side by side as far as the width allows (one across on a phone) and continue
  below inside the same row; no comparison is ever left off, and the page scrolls when the figure is taller than
  the window. Under the rows, every **⚠ caveat**, named by its comparison — too few wells for the supporting tests
  to reach significance at all, no control nanowell past the cutoff (so the spread between wells could not be
  estimated and the exceedance p treats nanowells as independent, which overstates the evidence), or nanowells too
  extreme for Higher Criticism to see. "Not detected" is not evidence that there is no effect: read it with the
  caveats. The full report — every statistic, interval and q, each well's own count and p, the comparison tests
  that treat nanowells as independent, and every note — is on the **Details** page: press **Details** at the end of the row under the figure.

  The tests run in the background; the figure says what is being tested against what meanwhile. **Review flagged
  crops** opens the pop-out on the nanowells that grew past the control cutoff — the ones the verdict is counted
  from — as rows of crops over time, the most extreme first (labelled with the Metric), so segmentation errors,
  doublets and debris can be
  ruled out by eye; it is greyed out, with the reason on it, before a result and when nothing grew past the cutoff.
  The pop-out's **Show** switches between them, the selected nanowell and the Distribution window. Its columns name
  each timepoint as the band does (by its hours, *5 h*), and each row names its nanowell by its address as the Array
  view writes it — *B01 5,0* — with the selected-nanowell panel and the crop captions writing *B01 · nanowell 5,0*.
- **Array** — one well at one timepoint, built from layers you turn on and off, so one view does what a map,
  a QC picture and a full-resolution montage each did. Its **Well**, **Timepoint** and **Positions** are on the
  band among the central selections; its viewing controls hold how the picture is drawn — **Image** and **Layers** — then **Set
  anchor**, **Clear anchor** and **Re-run wells…** (*Re-run anchored wells…* on the QC view). The zoom and
  **Overlays** sit under the figure,
  beside its navigation buttons:
  - **Image** — what is drawn under the nanowells: *Off*; *Run montage*, the downsampled stitched phase
    montage the run kept (read in the background: the footer says *Reading the montage…* meanwhile); or *Full
    resolution*, drawn from the raw images in `in/` where the run placed each tile — of the channel chosen in the
    box beside Image: *Phase*, or any fluorescence channel the run read — sharpening as the tiles in
    view are read (the footer names the channel, says how many tiles are read, and names any that could not be).
    The run montage is phase only: with a fluorescence channel chosen, the footer says so and points to Full
    resolution. Where tiles overlap,
    the later tile is shown, not a blend. Full resolution needs the dataset's `in/` folder beside its results.
    On a Z-stack dataset the status line and **Details** also say which plane each image is of: *Wells located
    on each tile's best-focus phase plane; GFP measured on max projection (11 planes).* (The same words as the
    plot line and Pipeline info; a dataset cut to some of its planes says, for example, *7 of 11 planes*.) The phase image and its
    crops are the plane each tile's wells were located on; a fluorescence channel is shown as the run measured it.
    If a run did not record the plane a tile was located on, that tile is left out and named, never shown at another plane.
    **Z bar.** With **Full resolution** on a Z-stack dataset, a bar under the figure lets you look through the stack:
    **Show** (*As measured*, *One plane*, *Max projection*, *Mean projection*), the ‹ › buttons, and a slider
    (keys `,` and `.` step, Shift + wheel over the figure steps; the plain wheel still zooms). *As measured* is
    what the run measured; stepping or dragging shows one plane, numbered as the acquisition numbered it. On a phone,
    **Show** is in the Controls sheet. The bar is the page's own: it does not move the plane another page shows, and it
    is not saved with the page. A chip over the figure says what the wells were located on beside what you are looking
    at (*Located on phase, best-focus plane · showing GFP, plane 6 of 11*). Only the picture changes: the wells
    stay where they were registered, **no count, value or table changes with the bar**, and while you are looking at a
    plane or a projection a nanowell's hover value begins *measured:* to say it is the run's. The bar is absent on
    the run montage, on the other views and on a dataset with no Z handling, and is greyed with *This field has one plane.*
    when the tiles hold one plane. The crops (Extremes, the window, the site detail) are cut at the bar's plane too, and
    their note says so in the chip's words; the Image Table's fluorescence montage follows the table's own **Plane**.
  - **Positions** — *Measured*: each nanowell where the run found it, over the image. *Lattice*: each
    nanowell in its place on an ideal lattice of the well's pitch, so it keeps its place as you move the
    slider, even if the plate went back on the stage rotated. The image, the tiles and the anchor have no
    place on the lattice, so they are greyed there, and the figure says so. A well whose grid record has no
    pitch says so instead of drawing a lattice.
  - **Layers** — *Nanowells*, either *filled by the metric* (the color bar names it; a nanowell without a
    value is a grey outline, never a color) or *outlined by state* in the colors Test detection uses (blue
    measured, green empty, amber occluded, red clipped, grey for the other states). Either way every reason a
    nanowell has no value draws its own mark, so no two can be confused: occluded is hatched with diagonal lines,
    clipped dashed, absent from the roster dotted, not located dash-dotted, unaddressed (no address) dotted with
    horizontal lines inside, identity contradicted cross-hatched, in an excluded field gridded, rim out of focus
    filled with dots; a measured nanowell without a value is a plain ring with its reason written inside it. A
    fused nanowell keeps its state's hatch inside its purple dashed ring, and one outside the **Subset** is dimmed
    under a veil. A key along the top of the array shows each
    outline the view holds as a small ring drawn the same way — color, dash and hatch — with how many
    nanowells it covers, and lists only what is on screen. Its words are in the figure's own ink, so they read on
    the dark screen theme and on publication white alike. A plain grey ring keyed *no value* is a nanowell that
    was measured — cells may be plainly visible in it — but has no value of the chosen **Metric**. For a fold change
    that is almost always its baseline: *no cells at baseline* when it held none at the baseline timepoint, or
    *baseline occluded* / *baseline rim out of focus* when the baseline could not be measured. The key has one entry
    per reason (the commonest three, then *other reasons*), each with a short tag in quotes — *no value: no cells
    at baseline ("0 at base") · 3* — and with **Values** on each such nanowell writes that tag inside itself, so you
    can read the reason of the one you are looking at. Each reason also has its own ring, shown beside it in the
    key: the commonest a plain grey ring, the next with vertical lines, then back-diagonal lines, then stars for
    *other reasons* — so the reasons can be told apart with **Values** off too. Every key entry ends with its count. The outline's width follows the nanowell's size on screen (about
    6 % of its diameter, never under 2.5 or over 8 screen pixels), so it stays visible zoomed out and on a phone. Either way a nanowell on a tile seam is dashed in purple and
    the square marks the central one. *Addresses* writes each nanowell's `q,r` inside it once it is drawn
    large enough, and *Values* writes its value of the chosen **Metric** (three significant figures; under the
    `q,r` when both are on). A nanowell without a value never has a number written (never a 0): it writes why instead, as above. A label
    in a nanowell without a fill has a thin outline of the background color, and one in a hatched nanowell sits on a
    small patch of it, so it reads over the hatch. *Cells* (off until you turn it on) puts a dot at the centre of every cell the run counted,
    from the run's cell table, so you can see where cells were found and where none were; at the array's scale the
    dot is the cell's centre, not its shape (the crops below draw each cell's outline). The dots are the cells the counts hold:
    a cell Home's Cell Gating leaves out, or one in a field excluded in QC triage, by the field-quality flag or by
    the FOVs chosen on Cell Gating, is not drawn, and the footer counts how many were left out for each. On
    *Lattice* positions each dot keeps its place inside its nanowell, and **Overlays** hides the dots with the
    other colored layers. Datasets
    analysed before this setting existed show their cells too: nothing needs re-running. *Tiles* outlines each tile, colored by how it was placed (green on the lattice, blue by
    overlap, amber where the acquisition record put it), with its registration residual; a tile whose size the
    record does not give is marked at its corner, and the figure says so. *Anchor* shows the anchor set by
    hand and says how the timepoint was addressed (and, where it was not, how to anchor it), which is what lets
    **Set anchor**, **Clear anchor** and **Re-run wells…** act (see *Setting the anchor by hand* above; the
    **Resolve** walk is on the QC view). *Run
    record* lists beside the figure the grid record of this timepoint (status, how the origin was found,
    pitch, angle, overlap, nanowells detected of the roster), the empty-nanowell template the counts were
    divided by, and the status of every other timepoint; a template the run found far from the well's
    earliest one is shown in amber: most nanowells there may hold cells, and that timepoint's counts and
    confluence may be biased. *Notes* (off until you turn it on; also the **Notes** button beside **Overlays**, under the figure)
    explains how to read the figure — how the positions are drawn, what the fill and outlines mean, what the tile
    colors mean — under the footer's lines, which stay exactly where they are, saying only what applies to what is on screen. That space is kept whether Notes is on or off, so the array never moves, shrinks or is covered
    when you turn it on. The footer under the figure is the same either way: the page's
    notes, one line of counts that adds up to the roster in the key's own groups (*19 nanowells: 13 with a value ·
    4 no value · 2 rim out of focus*), and anything that went wrong or is missing — no addresses, nothing placed,
    no montage, a grid status other than *ok*.
  - **Layers** lists the layers as rows, each with a small box at its right, under **All** and **None**, which
    tick or clear every layer the view can draw.
  - **Layers → Show as** sets every layer at once — each preset a row with its name and, under it, what it shows;
    press anywhere on the row: *Array map* (lattice places filled by the metric), *Array
    QC* (the run montage, the tiles and the nanowells by state, with the run record) or *Full montage* (full
    resolution, nanowells by state with their addresses and values, and the anchor). *Notes* stays as you set it.
  - **Overlays** (under the figure) — one button that takes every colored layer (the nanowells, the tiles, the
    anchor and the cells) off the image and puts them back, for a quick look at what is underneath. The Layers menu's choices are kept,
    so pressing it again restores exactly what was on; while they are hidden the footer says so, and Set
    anchor is greyed.

  The controls on the band stay where they are whatever the layers say: a control a layer makes useless is
  greyed rather than hidden, and its tooltip says why — **Metric** and **Baseline** with nothing drawn by the
  metric; **Image** on *Lattice* positions; the image's channel unless Image is *Full resolution*
  (the run montage is phase only and drawn as the run saved it); **Set anchor** naming what is missing (measured
  positions, the anchor layer and Overlays, an `in/` folder, or a timepoint an anchor can change); **Clear
  anchor** with no anchor set; **Re-run wells…** with no anchor that no run has used yet.

  Drag to pan, scroll to zoom about the pointer; under the figure, **−** and **+** zoom about the centre,
  **Fit** (or the home button beside it) shows the whole well, and **1:1** shows one image pixel per screen
  pixel; the readout between − and + says how far the view
  is zoomed against Fit (from a quarter of it out to 500×). On a phone over RealVNC a two-finger swipe up or
  down is sent as the scroll wheel, so it zooms the view; a pinch is the viewer zooming its own picture of the
  desktop and never reaches All-Well. The swipe zooms about the pointer when the pointer is on the image, and
  about the view's centre when it was last left elsewhere on the figure.

  Rest the pointer on a nanowell for a second to see what its row of the nanowell table says at this timepoint: its address and
  ring, its state (and why, when it has no value), the value it is colored by, its cell count and
  confluence, each channel's fluorescence, its fold changes from the baseline and growth rate, its rim focus
  against the well's sharpest rims with the verdict (in focus, out of focus, or why it was not judged), the
  identity check, and where it sits. The readout beside the pointer also leads with the nanowell's address,
  state and value. A value the nanowell does not have reads *no value*, never 0.

  Click a nanowell to open its site detail, as on the beeswarm (with **Set anchor** on, a click sets the anchor
  instead). Double-click a nanowell to centre it, zoom until it fills the view and open its site detail —
  anywhere inside its rim counts, and it works with the overlays hidden. The footer counts the nanowells in the key's groups. The page remembers the layers with its
  other settings; a page saved on the old *Array map* or *Array QC* view opens on the Array view with the
  layers that view drew.

**Site detail.** Click a dot to open that nanowell's history as the **Detail** tab of the inspector, down the right
of the window — drag its edge to share the width with the page: cell count,
confluence, cell fluorescence and nanowell fluorescence against time. One nanowell is shown at a time: clicking another dot
shows that one instead, whatever keys are held. **Clear selection** at the top of the site detail deselects the
nanowell and empties the tab, as does clicking empty space on the plot; the inspector's **Close** closes the
inspector and leaves the nanowell selected. In phone layout the site detail opens in the ⚙ Controls sheet over the
lower half of the screen, with the plot still above it, and its crops wrap into rows. A timepoint where the
nanowell has no number is a gap and a hatched band, with its state written above the plot — never a zero.
Under the plots, a strip of crops shows the selected nanowell at each timepoint, cut at full resolution
from the image the run segmented (the well's archive in `in/`). When that archive is not beside the dataset
(an output folder copied on its own), cannot be read, or the nanowell has no single owner tile (a fused one),
the crop is cut from the lower-resolution montage instead, and the caption under the strip says so and why; a
timepoint with no crop says why. **Pop out**, above the strip, opens the crops large in a window of their own —
one panel per timepoint, all of a channel's panels on one brightness scale, so a cell that appears, divides or fades reads as a change
between panels. The window follows the selection while it is open and leaves the page's plot where it was; close
it like any window. Its own row of controls sets the crops where you look at them: the image channel, **Cells**, **Metrics** (the measurements under each crop — the cell count first and, with size classes set on Home ▸ Cell
Gating, the count in each class and in neither, *4 cells · 2 T cells · 1 DCs · 1 in neither* — ending with the rim's focus — *rim 88% of sharpest* — as a
percentage of its well's sharpest rims at that timepoint, the same scale as the **Rim focus** threshold, so a crop
reading below the threshold is the one left out as out of focus; *not judged* where the well had too few rims, *rim
not fitted* where the rim was not found), **Labels** (each crop's timepoint
and the caption; the title stays) and **Go to nanowell**. They are the page's settings, so the strip and the
Extremes view follow them. A second row shapes the montage and saves it. **Timepoints** chooses which of the
nanowell's timepoints are panels (fewer panels are drawn larger); the menu stays open while you tick several, as
**Channels**' does. *All* shows every one again; *None* clears every
tick, so you can tick just the two or three you want from nothing — until one is ticked the pop-out says no timepoint
is chosen rather than drawing an empty figure (unticking the last one does the same).
**Channels** adds channels beside the image channel — tick EGFP while the image channel is phase, say — each drawn as
a row of crops of its own on its own brightness scale (that channel's **Display range** when it has one, else its own 1st to
99th percentile), and the caption names each channel's scale. **Grid** sets the shape: *Auto* (one channel wraps into
a near-square grid; several take a row each, the timepoints across), *One row*, *One column* (the timepoints down, a
column per channel) or *N across* (the timepoints wrap every N panels, each wrapped line keeping its channels
together). **Share ▾** saves the figure exactly as drawn — *Save figure…* names the file after the nanowell and its
channels (`A01_q3_r-2_phase_EGFP_over_time.png`) — copies it as SVG, or files it in Saved Plots. These choices are
kept with the page's settings. The plot of the selected nanowell over time and the strip of crops under it carry the
same hover **save** button as every other plot, so each of the page's figures — the main plot on any view, the detail,
the strip and the pop-out — can be filed in Saved Plots. A figure saved from the detail, the strip or the pop-out is
named after it (*Nanowells · crops*), and **Restore settings** returns the page to the settings it was drawn with; the
PowerPoint export and the headless report keep the picture you saved rather than redrawing it, since a redraw would
draw the page's main plot instead. **Cells**, beside *Pop out*, draws the outline of each cell the run counted in the
crop's own nanowell — the pixels the run counted it on — on every crop: the strip, the pop-out and the Extremes
montage. A cell the run kept no outline of (a plate analysed before outlines were kept, or one whose
`nanowells/<well>_outlines.npz` is missing) is a dot at its centre instead, and the caption says how many are dots
and why. A crop is cut a little wider than its nanowell, so its edges show parts of the neighbours; their cells are
not drawn, so every outline is a cell the selected nanowell's count is made of. It is one setting, also offered on the Extremes view, and kept with the page's
settings. As on the Array view, a cell Cell Gating leaves out, or one in an excluded field, is not drawn. The caption
counts the cells drawn and those left out, and a well without a cell table is named there rather than shown as empty.
With size classes set on Home ▸ Cell Gating, each cell is outlined (or dotted) in its class's color — green for the
first class, blue for the second, white for a cell in neither — and the caption names each color with its count:
*size classes: T cells in green (4), DCs in blue (1), white in neither (2)*.
The box beside **Cells** chooses what the crops are an image of: *Phase* (the image the run segmented), or any
fluorescence channel the run read — EGFP, say — cut from that channel's image of the same tile, at the same place.
It is one setting for every picture on the page: the strip, the pop-out, the Extremes montage and the Array view's
Full resolution, and is offered on each and kept with the page's settings. Each caption names the channel. A
fluorescence crop is never cut from the run montage, which is phase only: a timepoint whose archive holds no image
of that channel, or whose archive is not beside the dataset, says so in its place.
**Display range** — the one row of the page's Appearance tab (**Appearance** in the band's group; in phone layout, the
Controls sheet's Appearance tab) — sets the display range the pictures of the page's image channel are drawn with — a *min* and *max* in the image's own intensity units,
as in Review Image, the Image Table and the Cell Browser — or **Auto**, which leaves each picture stretched from
the 1st to the 99th percentile of its own pixels. The row names the range in force (*Display range: auto ›*,
*Display range: 200–4000 ›*) and opens the *min* / *max* / **Auto** page, which also has a slider spanning the pixels of
the crops read so far: drag either end, and the pictures are redrawn on the new range when you let go. It holds for every picture of that channel — the strip,
the pop-out, the Extremes montage and the Array view's *Full resolution* image — through every redraw, view switch
and selection, until you change it again here; each caption names it. Each channel keeps its own range, so
switching the channel and back brings yours back. It is the Nanowells page's own and is saved with the page's
settings: the ranges in Review Image, the Image Table and the Cell Browser neither change it nor are changed by it.
A crop cut from the run montage, which is an 8-bit picture rather than the raw image, keeps a scale of its own and
the caption says so, as does the Array view's *Run montage* image.
Selecting nanowells does not change the plate selection.

The pop-out has a **Show** choice: **This nanowell** (the crops above) or **Window (N)**, the nanowells inside the
Distribution window. In **Window** mode they are drawn as **Rows**: one row per nanowell, one column per timepoint, each
row labelled with its rank, its well and address, and the value it is ranked by (the metric's value at the window's
latest covered timepoint, largest first; a nanowell with none there last; ties by well, then address). Twenty-four rows
make a page until you choose otherwise: while many nanowells are shown, **Grid** sets how many rows a page holds (1, 2,
3, 4, 6, 8, 12, 16 or 24) instead of a grid's shape, fewer rows being drawn larger, and the page count recounts to
match, keeping the row at the top of the page on screen. ◀ ▶ turn the pages. Every crop is on one brightness scale, the Timepoints, Channels, Range, Cells, Metrics and
Save controls apply as they do to one nanowell, and a click on a row selects its nanowell, so the side panel follows. A
nanowell clicked anywhere else — on the page's figure, or on a plot that shows single nanowells such as the Scatter
Plot's nanowell scatter — turns the pop-out back to **This nanowell**, so it shows the nanowell you clicked without
switching **Show** by hand; **Pop out** does the same. A click inside the pop-out leaves it on the window.
A row whose crops are not yet cut says so; one that cannot be cut says why.

The pop-out's settings are in its **Controls** panel: rows reading their caption on the left and their setting on the
right — *Image channel*, *Show* (and *Layout*, *Color*, *Sort*, *Corner* where they apply), *Timepoints*, *Channels*
and *Grid* (each opening its list), and *Cells*, *Metrics* and *Labels* as switches — with **Go to nanowell** and
**Share** at its foot. At a desk the panel stands beside the figure; on a phone it slides up over the lower part of the
figure. **Controls** (top left of the pop-out) opens and closes it, and its ✕ closes it too; **Reset zoom** stays in
view either way. On a phone the pop-out opens with the panel closed, so the figure is what you see first; tap
**Controls** to change what it draws. Turning phone layout on or off with the pop-out open moves the panel to the new
layout's place at once, closing it the first time the window goes to a phone.

Home ▸ Cell Gating has a **Jump to the CDFs** button at the top that scrolls to the cumulative distributions, which sit under the gate controls. On a phone's Nanowells ▸ Trajectories and Position, a footer too long for the figure is cut and ends with a line saying how many lines were left out; enlarge the card to read them.

**Layout: Hex** draws the same nanowells all at once as an **artificial hex array — a composite, not a well**. Each
source well has its own labelled patch, and inside a patch the nanowells fill the hexagon **row by row from its top
left**, so a position says nothing about where a nanowell sat in its well. **Sort** (beside **Color**) chooses the
order: *Window rank* (the default), or any of the page's metrics at the latest timepoint shown, with **Descending**
(largest first) or **Ascending**; a nanowell with no value sorts last, and the title says what the tiles are placed
by. The order runs across the whole window, so the first page holds the largest (or smallest) of all its nanowells. The wells' patches follow the same order. **Corner** writes a metric of your choice — cell count, confluence, a fluorescence, a
fold change — in each tile's top-left corner, at the timepoint of the panel the tile is in (a dash where the nanowell
has no value there); the caption names it. With size classes set on Home ▸ Cell Gating, *Cell count* is written with
its split, first class then second — *4 (2/1)* is 4 cells, 2 T cells and 1 DC, the rest in neither class — and the
caption names the classes. Zoom in to read it on a full page. Tiles are
drawn apart inside a dashed frame — the edge of each timepoint's panel, so it stays put when you zoom or pan — and the
title says it is not a real array. Each tile has a colored **stripe**
along its foot, and **Color** (beside **Layout**, in the Hex layout) chooses what it says: *Source well* (a well keeps its color on every page and whatever the Sort), any of the
plate's sample variables (each well's value of it, in the same color that value has on every plot — a well left
unfilled is named as such), or *None* for no stripe. A key under the title names each color drawn. Every tile is its nanowell's crop at one size and
all are on one brightness scale, so wells of different exposure compare. It shows 91 nanowells a page (◀ ▶ turn it),
drawn once for each timepoint ticked in **Timepoints**, side by side in one row — the same tile at the same place in
every copy, all on the one brightness scale, so a change over time reads as a change in the picture. Pick the
timepoints to compare with *None* and a tick or two; the menu stays open while you tick. **Scroll** over the
composite to zoom about the pointer, and **drag** to pan (**Reset zoom**, top right of the pop-out, returns the whole
composite and is greyed while it is whole): every copy moves together, and the view holds while crops
arrive, until another page, window or layout is shown. A click (a press that does not move) still selects the tile's
nanowell. **Cells** draws each tile's counted cells as their traced outlines — a dot only for a cell the run kept no
outline of, which the caption counts — and **Labels** off leaves out each
copy's timepoint and the caption (the wells' names stay, as the stripes' key). **Channels**, **Grid** and **Metrics**
are not offered here: the composite draws the image channel alone, its copies always sit in one row, and a tile is too
small for a line of numbers. The crops are cut a timepoint at a time, the first timepoint shown first, so the copies
fill in one after another, and a timepoint you have not ticked is never cut: to see one timepoint quickly, tick only
that one. A tile still being cut is a hatched hexagon that the caption counts as *not cut yet*. A tile with no image
at a timepoint is a **hatched hexagon**, never a blank, and the caption counts those by reason. Pointing at a tile names
its nanowell in the status bar (*Tile 37 · A03 3,-2*) and, once the pointer has rested on it for a second, shows the
same card the Array view shows for a nanowell —
state, counts, fluorescence, fold changes, rim focus — at the timepoint of the copy under the pointer; a click selects
it, so the side panel follows. The composite is only a view: it is not a well of the plate, joins no selection, and is
never exported as one. While the pop-out shows the window — Rows or Hex — **Go to nanowell** is hidden, since the
figure is of many nanowells rather than one.

**What is read.** The page reads the nanowell tables (and the per-cell CSVs behind cell fluorescence) of the wells it
draws, and only those: opening it with nothing selected reads nothing, and each well is read the first time it
is selected and kept, so selecting it again is instant. Wells clicked one after another on the plate are read
together, a quarter of a second after the last click, rather than one load per click. While a newly selected well is read, or the figures are
recomputed, the page dims the figure and shows *Computing…* across it — but only when the result can change what
the figure shows. Each well's numbers depend on that well alone, so while wells added to the selection are read,
the views that show one well (Array, Identity, Extremes) stay live unless the added well is the one they will
switch to, and the views of every well (Distribution, Trajectories, Position, Statistics) stay live when the added
well has no nanowell table or is excluded on the page. A change of baseline, Cell Gating or the rim focus rule
dims every view. Before the first figure is drawn the page
says *Reading the nanowell tables…* with a progress bar under it: it counts the wells as their tables are read
(*Reading the tables: 12 of 40 wells.*), then starts again as their cells are counted for Cell Gating (*Counting
the gated cells: …*).

**Excluding a well.** On the views that show a **Well** box (Array, Identity, Extremes), **Exclude** beside it
leaves that well out of every figure on the Nanowells page and out of *Save nanowell data*; each figure then says
which wells are left out. It applies only to this page — the well stays in the rest of Review — and is remembered with
the page's settings. **Excluded (n) ▾** on the band brings back one well or all of them.

**Saving.** *Share ▾ → Save nanowell data…* writes every nanowell, timepoint and metric of the wells the page
draws as one long CSV, with the baseline and where the times came from. Its `n_cells` and cell fluorescence are the
page's, so they leave out the cells Home's Cell Gating leaves out; beside them `n_cells_run` is the run's own
count, `cells_left_out` how many cells the gating took from it, and `cell_gating` says what the gating left out
(empty when nothing). With a Subset set, every
row is still written, flagged in `in_subset` with the subset (`subset`) and its baseline (`subset_baseline`) beside it. Right after you change the baseline it waits:
until the page has drawn the new baseline's numbers — or, after you change which cells count (QC limits, curation,
gates), the new counts — saving says so and writes nothing. *Save cell data…* writes the per-cell rows of the
drawn wells that carry a nanowell address — the cells the page's counts count, so a cell Cell Gating leaves out
(QC limits, curation, a scatter gate) is not in the file. The page's choices are kept with the dataset and restored when it
is opened again.

**Is each nanowell the same nanowell at every timepoint?** Every comparison over time — fold changes,
trajectories, starting cells, growth rate — pairs a nanowell with itself by its address. If one timepoint's
addresses were assigned a step off, turned, mirrored, or one imaging tile was placed a step off, every nanowell
there would be paired with a neighbour, and the numbers would look normal. So after each well the analysis checks
the addresses against the images: it registers each timepoint's whole-well montage onto a reference timepoint's
(the earliest whose central square was found, or on which you set the anchor by hand — the anchor counts as the central square) by the central square, which is the array's one feature that does not
repeat, then confirms that every nanowell, carried through that registration, lands on the nanowell with its own
address — within a quarter of the spacing between nanowells. It also checks that no imaging tile sits differently
against the others than it did at the reference, and, on a plate of five or more wells with stage positions, that
each well's array moved with the plate. Each timepoint gets one of:

- **confirmed** (or **reference**) — the addresses were checked and agree;
- **partial** — the timepoint registered cleanly and most of its nanowells land on themselves, but some do not:
  those whose address landed on a neighbour, and every nanowell of an imaging tile that was placed a whole nanowell
  spacing off in the montage. Only those nanowells are left out of comparisons over time; the rest of the timepoint
  is used. The line plots hatch it (`\\`), the Identity view's *Status* coloring shows which were left out, and
  the analysis log names the timepoint and how many nanowells it leaves out;
- **contradicted** — the registration itself, or every address at once, is wrong (all one step off, turned, a decoy
  taken for the square). Its values are still drawn — a count at that timepoint is a count of some nanowell — over a
  cross-hatched (xx) background, but as points joined to nothing: no fold change, growth rate or trajectory line
  uses them, and the footer names the timepoint. The analysis log says
  what was found: *every address one lattice step off*, *a turn by 60°*, *a reflection*, *tile F3*, or a decoy
  taken for the central square;
- **inconclusive** — the check could not decide (no central square visible, the plate moved too far, the timepoint
  had no addresses, the tiles were not acquired on one grid, or the array's outline and its central square disagree)
  and the footer says so. **These timepoints are still used in every comparison over time**: inconclusive means
  unverified, not wrong. In *Trajectories* and in *Distribution* over time each one is drawn hatched (//) and
  labelled *inconclusive* at its place on the time axis, and every line into or out of it is dashed. Look at them
  in the Identity view before relying on them;
- **not checked** — the tables were analysed before this check existed, or changed after it ran (a Validate
  relabel, a concatenation), or the check that ran on them was an earlier version whose rules have changed since
  (run it again, below). The footer says so, and these timepoints are used as they are. When only some of a
  well's timepoints are unchecked (a timepoint added later), the line plots dot-hatch those (..).

When two timepoints disagree and nothing tells which is right, both are **contradicted**; when the earliest
timepoint is the one that disagrees with the rest, the rest are kept and it is the one left out.

Small differences in where an imaging tile was placed — tens of micrometres, typical of a corner tile with few or no
nanowells, which can only be placed where the stage said it was — do not change any nanowell's name and are only
reported, as are nanowells whose fitted position is a little off. An empty tile is not considered at all.

**How the run keeps a tile from landing a whole nanowell off.** Neighbouring imaging tiles are placed against each
other by the nanowell pattern they share, which says where a tile sits only up to a whole nanowell spacing: every
spacing looks the same. The run settles which spacing in this order:

1. **What is in the overlap.** Cells, debris, the central square and the edge of the array do not repeat, so the run
   removes the repeating pattern from both tiles and matches what is left. When one placement matches clearly better
   than every other — by well beyond what the overlap gives by chance — it is used, whatever the stage recorded. An
   overlap with little in it, or one only a corner wide, decides nothing, which is the usual case: most corrections
   come from step 3.
2. **The tiles around it.** Tiles form closed loops, so once the overlap has settled some pairs, a pair between them
   (two tiles meeting only at a corner, say) must fit with them.
3. **The well's other timepoints.** The microscope repeats the same tile layout at every timepoint, so when most
   timepoints (three at least, counting those an earlier run kept) agree where two tiles sit and one timepoint is a
   whole spacing off, that timepoint is placed again with their layout. Its grid record says which tiles disagreed
   and by how much (`tile_layout`).
4. **The stage's record**, which is right as long as the stage was off by less than half a spacing.

When what the overlaps decided and the stage's record for the rest cannot all be true at once (the tiles would not
fit together), the run places the tiles by the record alone rather than half a spacing astray, and step 3 then
corrects a tile left a whole spacing off.

Each timepoint's grid record lists, for every pair of tiles, which of these settled it (`registration.steps`). A
timepoint an earlier run kept is not placed again by an incremental run; analyse the plate again in full to put it
right.

What the check cannot see: a turn of the array by a symmetry it shares with the central square — a half turn
(180°), or on a square lattice a quarter turn (90°). The array looks the same either way, so such a turn would be
confirmed. A keyed plate is put back within a few degrees, so this matters only if the array itself can turn in its
well. The check expects the plate to turn less than 30° between timepoints (45° on a square lattice).

To see every well's verdicts at once, open the **QC** view: each timepoint is a cell hatched by its verdict, and a
click opens it here.

**The Identity view** shows the check for one well at one timepoint against the well's reference timepoint; the
Well list says each well's worst verdict, and it opens on the first timepoint that is not confirmed. *Compare*
chooses what it draws:

- **Distance map** — every nanowell at its place. *Color* chooses how it is filled: **Status** sorts the
  nanowells into lands on itself (green), imprecise (amber), wrong name (red), in a misregistered tile (red,
  hatched) and not compared (grey), with a count of each in the legend, so the few that fail stand out among many
  that pass. In a timepoint contradicted as a whole every nanowell is left out of the figures, so none is green:
  those that land on themselves are drawn red and cross-hatched as *Lands on itself, timepoint left out*; **Distance** fills each by how far its address landed from itself in nanowell spacings (the
  quarter-spacing limit is marked on the color bar); **Auto** shows Status unless the timepoint is confirmed.
  Failing nanowells are outlined in red. An imaging tile a whole spacing off is drawn in red labelled with how far
  it moved; one placed slightly differently, in amber, with how far off it is.
- **Blink** — the two whole-well images alternating twice a second, the later one turned and moved onto the
  reference by the registration, with addresses written on both. When the addresses are right the array and its
  labels stay still; when they are wrong, the labels jump a nanowell or turn.
- **Side by side** — the two images next to each other; point at a nanowell on either and it lights on both, with a
  cross where the registration says it should be.
- **Diagnostics** — how the central square was found. The verdict comes first, in the largest type, with its ✓, ✗
  or ! and why. Then three pictures: the reference image around its square, outlined dashed (what was looked for);
  the later image turned into the reference's orientation, with the match outlined and the square the run itself
  picked circled round it (where it was found); and the match score across the search area, with a cross where the
  square was, a circle on the best match and a diamond on the next-best place (how clearly). Each picture names its
  marks in a small key under it, with the scores. Below the pictures, one line per check with a ✓, ✗ or ! — the
  square, how the plate moved, the array's outline, the tiles and the addresses — and a check that could not run says
  why. The page arranges all of this for the size of the plot: on a short, wide window the checks move beside the
  pictures, and resizing the window or opening the site detail lays it out again. On a very small plot (a phone held
  upright, say) the footer is left out first and then the checks fold into one line that counts them — for example
  *Checks: 4 passed, 1 failed, 1 noted* — so the verdict and the pictures keep their room; make the plot larger to
  read each check.

Every Compare mode zooms with the scroll wheel and pans by dragging. Side by side's two images move together, as do
Diagnostics' two images. **Reset zoom** on the controls row shows the whole of every image again (a double click on
an image does the same for that image). The zoom stays while the same well, timepoint and mode are shown and resets
when any of them changes.

An address typed in the **Nanowell** box (*Going to one nanowell*, above) is also where the Identity view looks: the
Distance map, Blink and Side by side zoom onto it and stay there as you change the timepoint, the well or the mode,
and a sentence at the top right says how far its address landed from itself. A ring marks where the reference puts
the nanowell; a cross marks where the later timepoint's nanowell of the same name lands. On a correct timepoint they
sit together; when the addresses name other nanowells, the cross sits on a neighbour. Text that is not an address is
explained there too. Clear the box to go back to the whole view. Diagnostics shows the central square rather than the
array, so there the nanowell is selected but not zoomed onto. **Origin** goes to nanowell `0,0`, the centre the
addresses count from.

Pointing at a nanowell names it beside the pointer — `T1 · nanowell 2,-1 · ring 2.9` — before its `x · y`. On Blink
it names the address the frame on screen gives it, so a wrong address reads as its wrong name when the frame flips.
Blink's labels are bold with a dark outline, green on the reference and amber on the later timepoint.

**Go to nanowell**, in the header above the crops in the side panel and at the top of the pop-out window, shows the
selected nanowell on Identity ▸ Blink, in its well and zoomed onto it.

To check a dataset analysed earlier without analysing it again, press **Run identity check** on the Identity or QC
view. It is offered while any well has a timepoint the check has not judged — a dataset analysed before the check
existed, or tables a Datasets tool rewrote — and greyed while it runs; when it finishes the status line says how many
wells it checked, every view shows the verdicts, and the button goes away. A well with a grid record but no sites
table cannot be checked: the status line names it, and the button is not offered for it again. The Identity view's message for an
unchecked timepoint points at it. From a terminal the same check is
`python -m pipeline.nanowell_identity <output folder>` (add `--well A01` to check one well; the check of
stage positions still compares that well with the whole plate): it writes
`nanowells/<well>_identity.json` beside the tables, prints each well's verdicts, and Review picks them up the next
time the dataset is opened. It exits 1 when any timepoint is contradicted (by the images or by the stage
positions), 2 when any is inconclusive, and 3 when any is partial (some of its nanowells left out); 0 means every
timepoint is confirmed. The summary lists every timepoint that is not confirmed, partial ones included. Add
`--numbers` to print, in place of the summary, one CSV row per well and timepoint with the measurements each verdict
was decided from (how clearly the square was found, how far the addresses landed, how far the array's outline, the
tiles and the stage disagreed) and a short code for why a timepoint is not confirmed — numbers only, no images or
paths, so they can be shared to check the thresholds against real plates:
`python -m pipeline.nanowell_identity <output folder> --numbers > identity_numbers.csv`.
In the packaged app there is no `python` to run this with: run the app's own executable from a terminal with
`--run-identity` as its first argument, followed by the same arguments — on a Mac,
`<where the app is>/AllWell-<version>.app/Contents/MacOS/AllWell --run-identity <output folder>`. A dataset
made by Subset, Concatenate, Merge Plates or a Validate relabel always starts out not checked, since its tables are new;
run the check on its output folder.

#### Calibrating the central square's thresholds

When the QC view asks for an anchor at a timepoint and the ring it draws — the run's own guess at the central square,
which it did not trust — keeps turning out to be right, the run is refusing squares it found correctly. It accepts a
square only when the square's score leads the next most square outline by more than 0.15 and is at least 3 times
it; both numbers were set on synthetic images, not on a real plate. To see what your plate supports, run
`python -m pipeline.nanowell_square_calibration <output folder>` (in the packaged app,
`<where the app is>/AllWell-<version>.app/Contents/MacOS/AllWell --run-square-calibration <output folder>`). The
output folder is the run's `out/` folder, the one holding `nanowells/`; the dataset folder above it, or `nanowells/`
itself, is taken to mean the same. A path it cannot use is named back with what it resolved to and what that folder
holds, or as unreadable when the Terminal is not allowed into it. It reads
the anchors you have set (from the `in/` folder beside the output folder, or `--input_dir <folder>`): a guess within
half a nanowell spacing of your click counts as right, any other as wrong. Squares the run accepted itself count as
right when the identity check confirmed the timepoint, and as wrong when it found the run took something else for
the square. It then prints how many right and wrong guesses today's thresholds accept, the lead and ratio of each,
and the strictest thresholds that accept the most right guesses and no wrong one, with how many of today's refused
timepoints they would accept. Last it says where every timepoint stands: how many the run left unaddressed (or
not located), and for the addressed ones the identity check's verdict and, when it is not good, a short reason code —
the same reading the QC view's matrix makes, so it shows which kind of problem the timepoints needing a look are. Under
that, for the partial timepoints, how many nanowells each leaves out and why, and for those inconclusive on the
array's outline, how far the outline's centre lands from the square's (in nanowell spacings). With few wrong guesses to test against it says so: check a sample of the newly
accepted timepoints before relying on the suggestion. It changes nothing in the dataset. Add `--csv` for one row per
timepoint (scores and labels only, no images or paths) to share.

### Cell tracking

The **Tracking** page, in the **Assays** group of the rail beside Nanowells and smFISH, explores the cell tracks that
Analyze writes when **Track cells** is ticked (see *11. Track cells* under Analyze mode). A track is one cell followed from
timepoint to timepoint, and the page reads the track files each analysed well holds in the dataset's `out/tracks/` folder.
It acts on the wells selected on the plate, or on the active groups in replicate mode, and its view tabs are **Traces**,
**Lineage**, **Divisions**, **Motility** and **Table**. A dataset with no tracks opens as an ordinary dataset, and the page
says why it has nothing to show.

Tracking is made on a remote host and only read here: Review needs no tracking software, so a tracked dataset opens on any
computer. The page is absent from a build made from a profile without the Tracking feature; such a build still opens the
dataset, and the Datasets tools still look after its track files (see *The Datasets tools and tracks*, below).

#### What tracking is, and what the host needs

After a well has been segmented and measured, a tracking step links every cell to the same cell in the next timepoint of
the same field. It follows the well's segmentation masks and raw nuclear frames, so it works whether the plate was
segmented with StarDist or with Cellpose. It runs on the **remote host**, in the host's `allwell-cellpose` environment
whichever segmenter the plate used, as a separate process started when each well finishes, one well at a time on a node.
It does not run in a local run, and it does not run for nanowell arrays: the **Track cells** box is greyed, with its
reason, while **Run on** is Local or **Plate type** is **Nanowell array**.

The host must have been bootstrapped (the **Manage…** button beside **Run on**, then **Bootstrap…**; see *Tracking cells
over time (remote runs)* under Install). Bootstrap installs the tracking packages into the `allwell-cellpose` environment, fetches the
linking model's weights onto the host's own disk (a run never downloads them) and runs a short self-test. A host whose
tracking environment is not ready still analyses the plate: each well is measured and marked as skipped, with the reason
in its record, and the run log says so. Only wells the run itself processes are tracked, and a well in which no cell was found has no tracking record at all. A well that already has
output is skipped by the run and so is never tracked; to track it, choose **Redo it** under **If a well already has
output**, or name it under **Force these wells**. The run log says, before uploading, how many such wells there are. A
tracked run cannot add to a well part-way, so a resume of one goes well by well: every well finished under these settings
is kept, and every other well is sent whole.

A field with a missing timepoint is tracked on both sides of the gap and its tracks are split at it. Each field is tracked
on its own, so a track never crosses from one field to another. A well that fails or is skipped is recorded as such, in its
record and in the log, and does not stop the run or stop the well being sealed. On the run dashboard a tracked run gains a
**Tracking** row.

#### Stacks: which image Tracking shows, and which it re-measures

When the images are Z stacks, the Tracking page draws every frame of a track (the films, the strip and the editor) from the
plane or projection the run measured, whatever the Z bar's choice is for the other pages, and says so: the editor's frame
chip's tooltip and the inspector's frame summary say, for example, `As measured · max of 11 planes`, and the film page's note says the
same once for the whole track. There is no Z control on the page: the track and its outlines belong to the measured image. A dataset of
flat (2-D) images shows no such words. **Re-measuring** a cell you redrew reads the raw frames the way the run read them (the
same planes, reduced the same way, and under best focus the plane the run recorded for that field and timepoint) so its
numbers are the run's kind of numbers. A well the run kept from before Z handling existed is re-measured from its first
plane, as its numbers were. Re-measuring says why it cannot, and writes nothing, when a best-focus field has no recorded
plane.

#### The tracking files

Each tracked well adds up to five files to `<output_dir>/tracks/`, named for the well. They are fetched from the host with
the well, and a well whose tracking files did not all arrive is not counted as done and is fetched again.

- `<WELL>_links.csv.gz` — one row per cell: which cell it came from in the previous timepoint, its drift-corrected
  position, and the track numbers derived from the links.
- `<WELL>_tracks.csv.gz` — one row per track: where it starts and ends and how it moved.
- `<WELL>_exchange.zip` — the tracks in two standard exchange formats, for other software: for each field, a GEFF store
  (`tracks.geff`), a Cell Tracking Challenge track table (`man_track.txt`) and the well's timepoint list
  (`timepoints.txt`). It holds no masks.
- `<WELL>_record.json` — written last: what made the tracks (linking mode, model, whether drift was corrected, the frame
  interval), each field's status (tracked, skipped or failed, with the reason), its drift, how many cells were linked and
  not, and what every column means. A well the run did not track holds a record that says so and why, and no other file.
- `<WELL>_edits.json` — your corrections to the links (below). A tracking run never writes or deletes it; the Datasets tools may
  (see *The Datasets tools and tracks*).
- `<WELL>_mask_corrections.json` — your corrections to the cell outlines: cells you drew, redrew, erased or merged in the editor,
  or that came back from Motile Tracker (below). A tracking run never writes or deletes it either, and the Datasets tools treat
  it exactly as they treat `<WELL>_edits.json`. Neither file changes the run's own data: the label images, the per-cell tables and
  the track files stay as the run wrote them, and deleting a corrections file returns the original.

`pipeline_info.json` also gains a `tracking` block saying what the run asked for. Review joins the per-well files to the
per-cell table when it loads it, so every cell carries its `track_id`, `parent_track_id`, `root_track_id`, `generation`,
`track_n_cells`, `spans_movie`, `step_px` and `track_edited`; the per-cell CSV itself is not changed. A field whose
segmentation changed after it was tracked (its label images no longer match the ones the tracks were made from) is
out of date: its tracks are not joined, the page says so, and running the well again with **Track cells** ticked makes
them again.

The two tables, column by column. **key** columns say which cell a row is, **stored** columns are what the link step
wrote, and **derived** columns are computed from the links every time they are read, so a correction changes them. Lengths
are in pixels and durations in frames in the files; the page converts them for display.

*The links file, one row per cell:*

| Column | Kind | Unit | Meaning |
|---|---|---|---|
| `fov` | key | — | The field of view, exactly as the per-cell table names it. |
| `timepoint` | key | — | The cell's timepoint token, exactly as the per-cell table names it. |
| `nucleus_id` | key | — | The cell's label in its frame, unique only within one field and timepoint. |
| `prev_timepoint` | stored | — | Timepoint of the cell this one came from, in the same field; empty where a track starts. |
| `prev_nucleus_id` | stored | — | Label of the cell this one came from; empty where a track starts. Two cells sharing one link are the daughters of a division. |
| `corrected_row_px` | stored | px | Row of the cell's centroid with the field's cumulative drift added. |
| `corrected_col_px` | stored | px | Column of the cell's centroid with the field's cumulative drift added. |
| `track_id` | derived | — | The cell's track, unique within the well and numbered across its fields. |
| `parent_track_id` | derived | — | The track this one divided from; empty for a track with no parent. |
| `root_track_id` | derived | — | The first ancestor's track: one value per lineage. |
| `generation` | derived | — | Divisions between the lineage's root and this track. |
| `track_n_cells` | derived | — | How many cells the track has. |
| `spans_movie` | derived | — | Whether the track runs from the field's first timepoint to its last. |
| `step_px` | derived | px | Distance from the cell's predecessor on the corrected positions; empty where the cell has no link. |

*The tracks file, one row per track:*

| Column | Kind | Unit | Meaning |
|---|---|---|---|
| `fov` | derived | — | The field of view the track is in. |
| `track_id` | derived | — | The track, unique within the well. |
| `parent_track_id` | derived | — | The track this one divided from; empty for a track with no parent. |
| `root_track_id` | derived | — | The first ancestor's track: one value per lineage. |
| `generation` | derived | — | Divisions between the lineage's root and this track. |
| `first_timepoint` | derived | — | Timepoint token of the track's first cell. |
| `last_timepoint` | derived | — | Timepoint token of the track's last cell. |
| `n_cells` | derived | — | How many cells the track has. |
| `span_frames` | derived | frames | How many timepoints of the well the track spans, first to last inclusive. |
| `start` | derived | — | Why the track begins: first_frame, born (a daughter of a division), after_gap or appeared. |
| `fate` | derived | — | Why the track ends: divided, present_at_end, before_gap, left_field or lost. |
| `cycle_frames` | derived | frames | span_frames, only for a track that is born and divides: a whole cell cycle; otherwise empty. |
| `path_px` | derived | px | Distance travelled along the track, over consecutive frames, on corrected positions. |
| `net_px` | derived | px | Distance from the track's first position to its last, on corrected positions. |
| `mean_step_px` | derived | px | Mean distance per frame over consecutive frames; empty when the track has no such step. |
| `straightness` | derived | — | net_px divided by path_px; empty when the track did not move. |

A track's **start** is one of `first_frame`, `born` (a daughter of a division), `after_gap` or `appeared`; its **fate** is
`divided`, `present_at_end`, `before_gap`, `left_field` or `lost`. *Lost* means the link ends: a missed link, a missed
segmentation, or the cell's death, which tracking cannot tell apart.

#### The Tracking page

The band holds the view tabs, the controls of the open view and, at its end, **Correct tracks**, the **Share** menu,
**Display** and **Style**. **Share ▸ Save track table…** writes the Table view's rows, as its filters leave them, whichever
view is open. Every group statistic takes the **well** as the unit: a group's value is taken across its wells, never
across a pool of its cells, so a well of 20 cells counts as much as one of 2. Lengths are shown in micrometres when the
acquisition record gives one pixel size that is the same at every timepoint, otherwise in pixels; durations are shown in
hours when the frame interval is known, otherwise in frames, and a box that sets a length of time is in the same unit. The
interval is taken from the acquisition record's clock, else from the hours in the timepoint labels, and only as a last
resort from the value typed in **Frame interval (min)** on the Analyze form (the record keeps that value, or none).

When some selected wells have no usable tracks (not tracked, skipped, failed, out of date or unreadable) and others do,
the page draws the others, names the left-out wells and why in a notice, in the status line and in the figure's first caption
line, and labels a group drawn from fewer wells than it has (for example `2 of 3 wells`). When none of them has tracks the
page says that instead of drawing.

- **Traces** — a measurement against time, one thin line per track, with each well's mean and each group's mean over
  them. **Channel** and **Property** choose the measurement; **Time axis** is *Real time* or *Since birth*, which starts each
  track at the division that made it (only tracks born in the movie are drawn, and a mean stops where fewer than five
  tracks of a well remain). **Tracks** is *All tracks*, *Whole movie* or *Born in movie*; **Shortest track** leaves out
  tracks spanning fewer frames than it says, counted the way a cell cycle's length is (first to last frame, inclusive: a
  track spanning 4 frames, 0.5 h apart, is 4 frames or 2.0 h long, and a box of 4 frames or 2.0 h keeps it; a one-frame track is always left out). On **Display**: **Panels** (*One per group* or *Together*),
  **Lines drawn at most** (a random sample that stays the same on a redraw; the means always use every track), and the
  switches **Single tracks**, **Well means** and **Band: ± SD across wells**.
- **Lineage** — the family tree of one lineage: time along x, one branch per track, forks at divisions. **Lineage** picks it
  (*Of the focused track*, or any lineage of the selected wells, the largest first); **Color by** is *Property* (with
  **Channel** and **Property**) or *None*, and the caption says what range the color runs over.
- **Divisions** — three panels: **Cell-cycle length**, divisions over time and **Fraction divided**. A cycle counts only when
  it was seen from one division to the next; the caption says how many of the cells born that is (`<n> of <m> cells born`)
  and, when fewer than half were seen whole, that the estimate is biased short because the end of the movie cut the rest
  off. **Shortest cycle counted** leaves out a cycle shorter than it, most often one division linked as two.
- **Motility** — **Speed**, **Straightness** (net distance over path length) and **Displacement** against lag, with a panel of
  **Paths**, each drawn from its own start. **Shortest track**, **Shortest track for displacement** (both counted in frames seen, as above) and **Longest lag** set
  what is counted; displacement is never drawn beyond half the movie, and the caption says when that cut it short. The caption
  says whether positions are drift-corrected.
- **Table** — one row per track: well, field, track, parent, lineage, generation, first and last time, frames, start, fate,
  cell-cycle length, speed, net and path length and straightness, plus a **Corrected** column once any track holds a
  corrected cell. **Start**, **Fate** and **Search** (a well, track or lineage number) filter it, and a column header sorts it.

A figure taller than the window — many groups stacked on a phone, or Motility's panels on a short screen — scrolls
inside the page, so each panel is drawn at its full height rather than squeezed.

A click on a track in any figure view, or a click on a row of the Table, **follows** that cell: the track is highlighted in
every view and the track viewer opens. Changing view keeps it; **Clear focus** in the viewer, selecting wells that leave its
well out, or loading another dataset clears it. The focus and the open view are kept by a Saved Plot. A cell can also be
followed from another page: **Show track** in the Scatter Plot's cell viewer opens the Tracking page on the track that holds
that cell.

#### The track viewer

The viewer is in the inspector's **Detail** tab. It answers one question: *is this track really one cell?* It shows the
track's own images, cut to one square window centred on the cell, with the nucleus outlined; the window is the same size at
every timepoint (so the cell does not seem to grow or shrink), and the display range is one pair of numbers for the whole
track (so a cell that gets brighter looks brighter). **Channel** and **Source** (*Raw*, or *Corrected*, the pipeline's
top-hat output) choose the picture. The brightness slider spans the track's own pixels: drag either end and every frame
is redrawn as you go; **min** and **max** type an exact range, and **Auto** returns to the track's own. A
scrubber with step-back, play and step-forward buttons moves through the track, and a filmstrip shows every frame of it;
a timepoint in which the track has no cell is a named placeholder, never a black square. Under the filmstrip, a track that
has a parent or daughters shows a card for each (`Parent #<id>`, `Daughter #<id>`); pressing a card focuses that track, and the
card to look at next is lit at the track's first or last frame. **Open in Segmentation** (only in a build that has the
Image Browser) opens the field at the current timepoint in the Image Browser, and **Pop out** puts the viewer in a window of its own. The scrubber and the Traces
view's cursor follow each other. Images load off the main window, and an image that cannot be found is named in the viewer.

#### Edited cells are stated on every plot

When a well has saved mask edits (cells removed, reshaped or drawn), every plot that can show it carries a line at the foot of the
figure, for example "Includes cells edited in the track editor (1 removed, 1 reshaped, 1 created; well A01).". If the original
images (`in/<WELL>.zip`) are not on this computer, the edited cells cannot be measured again: their numbers are blank (NaN),
never zero and never the old values, and a second line says so and why. Withdrawing the edits removes the line the next time the
plot is drawn.

#### Correcting tracks and cell outlines in All-Well

Tracking, and the segmentation it follows, are not perfect. The **editor** lets you fix both inside All-Well: draw a cell the
segmentation missed, redraw or erase one it got wrong, merge two that were split, and link, cut or remove cells in the tracks. It
is for the desk. Nothing is ever relinked for you: a cell you draw or split starts with no parent, and a cell you merge starts with no parent and no daughter, until you link it.

**Opening it.** Press **Correct tracks** on the Tracking page's band and choose **Correct** *well* **· field** *field* **in
All-Well…** (it is for the focused track's field, or, with no track focused, the first tracked field of the first selected well),
or press **Edit in All-Well…** under the track viewer's frame to open the field you are looking at, at the frame on show. The editor is a
window of its own, one at a time. Which editor the **Correct tracks** button leads with is the **Correct tracks in** choice on the
**Display** page, section **Corrections**: *All-Well* (the default, which needs nothing installed) or *Motile Tracker*. The other
is always in the menu.

**What you see.** The whole field, one frame at a time. The window takes about 95% of the screen. One toolbar row runs along the top. From the left it names the field and the frame on show (*02h00m · 5 / 12*: the frame's time, then which frame of how many), says how many edits this window has saved (*No edits yet*, *3 edits saved*, or *Last edit not saved*; the dot beside it is green just after a save and turns grey a moment later), and then holds the tools in two joined groups, **Mask** (Draw, Redraw, Erase cell, Merge) and **Links** (Link, Cut, Remove from tracks, Swap parents), each tool with its key letter inside its button and the armed one highlighted; then **Undo** and **Redo**; and at the right end a **View ▾** menu, which chooses the layout of the three frames and how the outlines are colored. On a window too narrow for the whole row, the group titles *MASK* and *LINKS* are left out first, and on a narrower one the key letters too; each tool's tooltip still names its key. Under the toolbar are the three frames, then the lineages, then a bar with the step buttons, *02h00m · 5 / 12* again and a slider. The cell inspector runs the window's whole height on the right, like the Properties sidebar, and ends with the auto-advance switch and the jump buttons on one line. The cell inspector and the lineages along the bottom each fold from a thin handle on their own edge: the inspector's on its left edge, the lineages' on their top edge; the handle stays when the panel is folded, and a click on it brings the panel back. Step with the slider, the step buttons or the Left and Right keys; zoom with the mouse wheel.

**Keys work wherever you clicked last.** After pressing a jump button, *Copy values* or the auto-advance switch, the Left and Right keys still step the frame, and the tools' letters, **T**, **V**, **P** and the jump digits still work; only a box you type into keeps its keys. **Esc never closes the editor**: it cancels what is waiting or half drawn, then disarms the armed tool, then lets a pinned cell go, then does nothing. Close the window with its title bar. The middle frame has the keyboard when the window opens. Tab moves through the window: the tools, the middle frame, the inspector and its jumps, then the band and the frame bar.

**The notice and the messages.** A notice over the middle frame (under it when **All equal** puts the frames in two rows) says what is waiting on you: what the armed tool wants next, or a question to confirm. With no tool armed it says what to do next: *Hover a cell to read it, click it to pin it, or pick a tool to edit.* Clicking a cell with no tool armed pins it: the inspector and the side frames keep reading it (its parent and daughters outlined) wherever the pointer goes, and the notice says *Cell 3 is pinned. Esc or a click on empty space lets it go.* Stepping to another frame lets it go too. It is always there and always two lines high, so the pictures do not move when you arm a tool or its sentence changes; a longer sentence ends in … and its tooltip holds all of it. When something waits for you to confirm it (a Merge, a Swap, or a Link that would cut a link), the notice turns amber, says what will happen, and shows one **Confirm** button; Enter confirms too, and the notice ends with *Esc cancels*. What has already happened is a short message at the window's lower right that goes by itself a few seconds later, the newest replacing the one before: green for a saved edit, an undo or a redo (*Merged cells 3, 4 into 3. Cell 4 was removed.*), amber for something refused (*There is no cell there.*), red for a save that failed, and grey for the rest, such as what a jump found.

**The three-frame strip.** The window shows the frame before the one you are editing on its left and the frame after it on its right, with the frame you
edit, larger, in the middle (every picture has the image's own shape, so nothing is padded with empty bars, and the side frames take the room the middle one leaves). Zoom (the wheel, over any of the three), scrolling and **dragging the middle frame with the mouse** move all three together, and stepping moves the whole strip. The side frames draw cells at the same size as the middle frame, so beside a large middle frame they show the part of the field around the cell you have picked or are hovering, with its relatives (or around the middle of what the middle frame shows, when you are reading no cell), and their title ends with what they are centred on, for example *around cell 3*. A title too long for its frame drops whole words (the side's name first) rather than being cut in the middle of one; hover it to read all of it. A press that moves less than the system's drag distance (about 10 pixels) is still a click, so a tool's click lands where the button went down; a longer one pans. Hover a cell, or
pick one, and its **parent is ringed in the previous frame** and its **daughter or daughters in the next**, with the same blue ring the picked cell has in the
middle frame, and the frame's title names them (when two cells are picked, a small label on each relative says which picked cell it belongs to);
every other cell in those frames is darkened in the picture itself, so the relatives are the brightest cells there. Every outline in the side frames keeps
its full color, the same as in the middle frame and on the legend. What is ringed follows your saved corrections: cut a link and the ring goes, restore it and it comes back. At
the first or last frame the missing side is titled *Previous* or *Next* and says *No earlier frame* or *No later frame*. **A frame the segmentation skipped**
stays in the sequence: stepping onto it shows *No segmentation at 03h00m* where the picture would be, the frame count includes it, and the lineage band hatches
its column (hover it to read the same words), so a missing frame never looks like an ordinary step of one. The side frames are for reading: clicking a cell in one with Draw, Redraw,
Erase cell, Merge, Cut or Remove from tracks does nothing but say so in a message. They are only for **Link**: with Link armed, click a cell in the middle frame,
then click its parent in the previous frame, or its daughter in the next, to save the link without stepping (stepping to an earlier frame and clicking the parent still
works). **Link** also draws a line from the picked cell to the pointer, across into the other frame, and outlines in green the cell a click there would link
(the line goes on Esc, another tool, stepping, or zooming). A cell of the previous frame that **no cell of this frame continues** is drawn in this frame as a
**dashed amber outline with a ?** at its old place (a ghost of a lost cell): with Link armed and a cell picked, click the ghost to make that cell the picked
cell's parent. A ghost is only a picture; no other tool can pick it. The View menu's **Color** section, **Link state** or **Track** (or **T**), outlines every cell in the color
of its track, the same in all three frames, instead of the link-state colors; the key to the colors (below) follows it, and the choice lasts until the
window is closed. **Hold P** to see the previous frame's outlines in white on the middle frame; let go and they go. Outlines stay sharp when you zoom in, and a picked cell
is ringed just outside its edge by a double line, so it is told from any cell's outline by its shape as well as its color. Each cell's number is written beside it, inside the picture; where cells are too crowded for a number to fit without covering another number or another cell, that number is left out until you zoom in, except the picked and the hovered cells' numbers, which are always shown. The View menu's **Layout** section, **Middle large** or **All equal** (or **V**), shows the three frames the same size instead of the frame being
edited large, each showing the whole field, in whichever arrangement draws them larger: one row of three, or two rows with the next frame under the previous one and the editor's hint or question in the space beside it, under the frame being edited (on a 1440 × 900 screen two rows are larger with the lineages band open or folded); the editor opens the way you last left it. The editor is available only in desk layout.

**The lineages along the bottom.** Between the pictures and the frame slider, under the pictures' column, a band shows every lineage of the field, one row per
branch, on the slider's own time axis: a frame's place in the band is straight above the slider's handle for that frame, and the times along the band's foot,
right over the slider, label both. Its top line is the key: the number of lineages and the marks the band uses. A thin white line marks the frame you are
editing, and two small triangles under the axis mark the frames before and after it. Each row's track number stands at its left. A branch is drawn in the colors
the pictures outline its cells in, so a track that starts with no parent or ends with no daughter shows a cyan or red end, and in **Track** color mode each
branch takes its track's color. A branch that does not divide ends in a mark in its own color that says why: ▶ present at the end, □ left the field, × lost,
| before a gap (the Lineage view's marks). A small ring on a branch marks a cell you edited in this window, at that cell's own frame (the edits the inspector lists
under *Edits to this cell*); hovering it says *edited here*. The cell you have picked (or jumped to) has its branch drawn thicker in blue and its track number
highlighted, and its lineage is scrolled into view. **Click a branch** to go to that frame with that cell picked, as a jump does; this
only navigates, even with Link armed. Hover a branch to read the cell, track and time. Scroll the wheel over the band to see more lineages. Every correction you
save redraws it at once. The handle on its top edge folds it and gives its height back to the pictures; the editor opens with it the way you
left it.
Every cell is outlined and carries its label number, and the outline is colored by its link state. The key to the colors is the cell
inspector's **Cells by link state** rows, each with a small square in its state's color; with the inspector folded it is one line on the lineage
band's top line, after the band's own key (beside the slider while the band is folded), which also names the ghosts of lost cells while the frame shows one and the previous frame's
outlines while **P** is held (an entry that does not fit the line is named in its tooltip). Hover a cell to read its state in words in the
inspector. A linked cell, the usual case, is outlined in a quiet light grey, so the three problem colors and divisions stand out. Every outline reads at 3:1 or more on the dark frame, and the division's magenta at 4.5:1:

| Outline | Meaning |
|---|---|
| Linked (light grey) | The cell is linked to a cell before it and to one after it, or it is at the field's first or last timepoint, where there is none to link to |
| No parent (cyan) | No cell in the timepoint before links to this one, and it is not at the field's first timepoint |
| No daughter (red) | No cell in the timepoint after links to this one, and it is not at the field's last timepoint |
| No parent, no daughter (light violet) | Both: an isolated cell in the middle of the field |
| Division (magenta) | The cell divides into two cells in the timepoint after it (the mother, in the frame where she divides), or is one of the two cells a division gave (each daughter, in the frame it appears). A mother with no parent, or a daughter with no daughter, is shown in that problem color instead |

The first timepoint of a field is never "no parent" and the last is never "no daughter", because there is nothing before or after
them. The track viewer outlines its cell in the same colours, and the lineage band draws each cell's stretch of its branch in its cell's color. They follow whatever
the cause: the tracker's own result, a link you cut, a cell you erased or drew; cutting one daughter from her mother leaves no division, so all three lose the magenta. The words are on the legend and the cards as well,
so the colour is never the only signal.

**The tools.** One is active at a time; its key arms it, and pressing the key again disarms it. Each tool's tooltip says what to click.

| Tool | Key | What it does |
|---|---|---|
| Draw | D | Add a cell: click vertices around its edge. Enter, a double-click, or a click on the first vertex closes the shape; Backspace removes the last vertex; Esc cancels. From the third vertex the pixels it would take are previewed, and the notice says how many, whose, and which cells would be left empty. A drawn shape **takes the pixels it overlaps** from the cells already there, so splitting a cell is drawing a shape over part of it |
| Redraw | R | Click a cell, then click around its new edge. The cell keeps its label and its links |
| Erase cell | E | Remove a cell's pixels from the label image. The raw image is untouched |
| Merge | M | Click two or more cells, then press **Confirm** in the notice or Enter (Esc drops it). The first cell clicked keeps its label, and the merged cell starts with no parent and no daughter until you link it; each other one leaves the tracks, and the daughters of every cell merged start tracks of their own, because a track has one parent. While the merge waits, the middle frame outlines every picked cell, the side frames outline their parents and daughters each marked with its cell ("2 (of 3, 4)" for a parent they share), and the notice says which cell survives and how many links will be dropped (they are the ones outlined beside) |
| Link | L | Click a cell, then click its parent in the previous frame beside it (or its daughter in the next), or the dashed ghost of a lost cell in the middle frame; or step to an earlier frame (the choice is kept) and click its parent there. If the cell already has a different parent, nothing is saved yet: the notice says exactly which link would be cut, and a second click on the same cell (**Confirm**, or Enter) saves the cut and the new link as **one** edit, which one Undo takes back together; While it waits, the side frame outlines the parent you chose in green and the parent that would be cut dashed in amber, and its title reads "parent 2 → 1 (pending)" (a daughter you clicked in the next frame is outlined in green, with the parent it would leave named in its title). Esc, any other key, any other click or a step to another frame cancels. A link that would give its parent a third daughter is refused, naming the two it has, and cannot be confirmed |
| Cut | C | Cut a cell's link to its parent |
| Remove from tracks | X | Take a cell out of the tracks. Its pixels stay and its daughters start tracks of their own |
| Swap parents | S | Click two cells of this frame that have different parents, then press **Confirm** in the notice or Enter: each takes the other's parent. It saves what cutting both cells and linking each to the other's parent by hand saves, as one edit. A cell with no parent, or two cells with the same parent, is refused with the reason. The side frames outline the parents and daughters of **both** picked cells, each marked with the cell it belongs to ("3 (of 5)"), and once two are picked each parent says which cell it would take ("3 (of 5) → 4") |

The bar under the frames holds the step arrows, the frame's time and number (*02h00m · 5 / 12*) and the slider, as wide as the pictures' column (so the lineages above have the same time
axis). At the foot of the inspector, on one line, are the **Auto-advance after link** switch and the jumps **Orphans · 1** (cells with no parent), **Ends · 3** (cells with no daughter) and **Splits · 2** (divisions): each names how
many of its kind the whole field holds, whatever frame is on show, and its tooltip says where it goes, what the count counts (*The count is of the whole field: 2 divisions.*) and names its key (**1**, **2**, **3**). The inspector's frame summary counts divisions two other ways, and says which: **In a division** under *Cells by link state* counts the cells on this frame in a division (a mother where she divides, each daughter where she appears), and **Divisions ahead** under *Problems ahead* counts the divisions from this frame to the end of the field. When the line is too narrow for all of them the switch is the first to move under the line's **⋯** button (a ticked entry there while it is on; choosing it turns the switch on or off), then the last jump; at the inspector's usual width all three jumps stay on the line and only the switch is under the **⋯**. With the inspector folded the line moves to the right end of the slider's row, and back when the inspector opens. Each jumps from the frame on show forward to the next cell of that kind (the field's first frame is exempt from "no parent" and its last from "no daughter"), shows that cell's relatives in the strip, and says how many more lie further on. The search stops at the end of the field and says so rather than wrapping. **Auto-advance after link** (a switch, off when the window opens, not remembered) steps to the next frame after a saved link and picks the linked cell's daughter there as the next child when it has exactly one; otherwise it stays and says why. Stepping forward one frame past a frame that still has cells with no daughter says in a message how many and which. The step buttons' tooltips name their keys, ← and →.

The window can be made smaller, but not so small that the frame being edited drops below about 300 pixels; with room to spare across, the three frames sit in the middle of their space rather than at its left.

The **cell inspector** is a column beside the canvas, laid out like the inspector on the right of Review's pages: a title at the top, and the rows in folding sections, each a label and its value (the handle on its left edge folds the whole column away, and the choice is remembered; a section you fold stays folded as you move from cell to cell). With one cell picked or pinned, or
the pointer resting on one while none is pinned (headed *Hovering*), it shows the cell's number, track, timepoint and link state in words and in the outline's own color;
its parent and daughters and the start and end of its track as buttons that step to that frame and select the cell; its measurements as the
analysis wrote them for the cell as it is now (a cell you redrew shows the area of its new outline; a value that was not measured says *not
measured*, with the reason when there is one, and is never shown as 0; per-channel maximum, minimum and standard deviation are under a fold);
whether the cell is edited, created, reshaped or removed; and the edits you made to it in this window, each with an **Undo** link that withdraws that edit
alone. **Copy values**, at the foot of the column, puts them on the clipboard. Values are right-aligned so their digits line up, and each is written to the same decimals on every cell (areas and totals whole, ratios such as circularity to three places, everything else, centroids included, to a tenth), and a section you
fold says on its header what it holds (*track 6*, *12 values*). With nothing picked it shows the frame, headed *This frame*: how many cells are in each link state, each
row with its color's square (press the state's name to go to the first of them, **Next** for the others, **Frame summary** to come back); the cells
lost since the previous frame, under *Lost after 01h30m* (the previous frame's time), each a button (*cell 7*, with the ghost's dashed square) that steps back to that cell; how many cells with no parent,
cells with no daughter and divisions lie from here to the end of the field (the jumps at the foot of the inspector go to them); and how many edits you have
made and that they are saved. Every count stands at the right edge of the column. With two cells
picked for **Swap parents** it shows each cell's parent now and after the swap; for **Merge**, both areas and the area of the merged cell. Each picked cell has its own block of rows under its name (*Cell 32*: state, track, area, parent), so the view fits the column whole however many cells a merge takes.

**Undo** (Ctrl+Z, or the toolbar's arrow) and **Redo** (Ctrl+Shift+Z or Ctrl+Y) walk back and forward through what you saved in this window, one edit at a
time; a new edit clears Redo. Every edit is checked before it is saved: if it cannot apply, a message says `Not saved:` and
why, and nothing is written. Erase cell, Remove from tracks and Segmentation's **Delete** are three different things: erase removes a
cell's pixels, remove takes it out of the tracks only, and Segmentation's **Delete** leaves the cell's pixels and excludes its numbers.

**Edits are an overlay, and they can be withdrawn.** Saving an edit writes it to `<WELL>_mask_corrections.json` (outlines) or
`<WELL>_edits.json` (links); the run's own files are never rewritten. An edit made on a frame that was later re-segmented no longer
applies and is reported, not used. Undo withdraws an edit made in the open window, and deleting the corrections file returns the
original. **Discard corrections of** *well* **· field** *field* in the **Correct tracks** menu removes all of a field's corrections,
the *link* corrections and the *outline* corrections alike (see below). A cell you erased leaves its track (its daughters start tracks of their own) and drops out of the numbers on every page, and a cell
you redrew or drew is measured again from its new outline (see *Other pages follow*, below).

**Without the raw images.** Redrawing or drawing a cell is measured again from the raw images (`in/<WELL>.zip`). If they are not on
this computer, Draw, Redraw, Erase cell and Merge are greyed out, with the reason in their tooltips and in the editor's note, and the
link tools (Link, Cut, Remove from tracks) still work. An outline edit saved earlier whose images have since gone is not shown with
stale numbers: that cell's measured columns are blank (NaN), never zero and never the old values, and the plots say why (see *Edited cells are stated on every plot*, above). A
run that cannot be measured again at all, such as a nanowell run or one made with a blank-well flat-field or background model, gives
the same blanks with the reason. Drawing and redrawing also need the run's recorded settings (`pipeline_info.json`): when they cannot be recovered the same four
tools are greyed out with the reason, so a cell is never drawn only to come back blank. The archive may be spelled `A1.zip` or
`A01.zip`. Loading another dataset closes the editor window, so an edit can never be saved into a dataset other than the one it
was opened on.

**On a phone layout.** Correcting tracks is for the desk only. In a phone layout **Correct … in All-Well…**, **Correct … in Motile
Tracker** and **Edit in All-Well…** are greyed out with the reason *Editing needs the desk layout*, which is also written in the
Tracking page's status line, and they come back when the window is made wide again. An editor window that is already open stays
open.

**Other pages follow.** The corrections are applied wherever the cells are read, not only on the Tracking page. Plots, gating, the
plate views and the Auto-threshold button count the cells as they now stand, and every plot says so (*Edited cells are stated on
every plot*, above). The Tracking page, the track viewer and the editor show a saved edit at once; a page that already holds the
well's numbers picks the edit up as soon as the edit is saved or undone: the new numbers are measured in the background, the editor stays usable meanwhile, and when they are ready every plot, Segmentation's status line and the Cell Browser's count are redrawn, and an Image Table that was generated and the Cell Browser's loaded thumbnails draw the edited outlines, without a reload (an Image Table on another page is drawn when you return to it). Saving two edits quickly shows both after one refresh. The Segmentation, Image Table and Cell Browser pages draw the edited outlines, and the Scatter plot's cell viewer
cuts the edited cell. Plots that draw the edited cells say so at their foot; the three image pages' own captions are described
under those pages.

**smFISH counts of edited cells.** On a dataset with smFISH, a cell you redrew or drew shows a spot count on every page, counted
inside its new outline with the threshold the last **Apply global threshold** used (the run's own files are not changed, and
**Discard corrections** brings the original counts back). The cells around an edit keep the counts the run wrote, since a cell's spots
depend only on its own pixels. Until **Apply global threshold** has been used there is no threshold to count with, so an edited cell's
count stays blank; the same happens, with the reason in the plots' note, when a field has no smFISH image in the well's archive or the
cell could not be re-measured. Apply global threshold counts the edited cells again at the new threshold, in the background, before
the plots refresh.

**Cells beside an edit.** The `qc_region_area` column of a cell is read from the whole label image of its frame, so drawing, redrawing or
erasing one cell changes that column for the other cells in the same field and timepoint even though their own pixels did not move. After
a saved edit those cells have their `qc_region_area` calculated again, and the new value is simply shown: unlike a cell you edited, they
carry no "edited" marker and the plots do not count them as edited cells. When the run's raw images are not on this computer the
value cannot be calculated again, so it is left blank (NaN) for those cells, never zero and never the old number, and the plots say so
in the same note that names the unmeasured edited cells.

#### Correcting tracks with Motile Tracker

The same corrections can be made in **Motile Tracker**, a separate program, and brought back: **Correct tracks** on the Tracking
page's band sends one field out, you correct it there, and **Send back to All-Well** returns the result. The field is sent as it
now stands: the label images in the bundle are the *edited* outlines and the links have every correction applied, so Motile Tracker
shows what All-Well shows.

*Install Motile Tracker once* into an environment of its own (Motile Tracker itself requires Python 3.11 or later and its own versions of numpy and Qt, so it cannot share
All-Well's):

```sh
conda create -n motile python=3.11
conda activate motile
python -m pip install motile-tracker==5.0.1
```

Then open the **Correct tracks** menu, choose **Set Motile Tracker location…** and pick that environment's Python
(`…/envs/motile/bin/python`, or `python.exe` on Windows). All-Well asks that Python which versions of `motile-tracker`,
`funtracks`, `geff` and `napari` it holds, and says which version of `motile-tracker` it found; a different version of Motile Tracker from the one the
round trip was checked with (the one pinned above) is allowed, with a warning that names the checked version. Until the check passes, the send
action is disabled and its tooltip says why. It is also disabled when no selected well has tracks, when the field's tracks
are out of date, when the well's images (`in/<WELL>.zip` and `<WELL>_out.zip`) are not on this computer, while any session
is open in Motile Tracker or has a return waiting (this field's included), and for a movie too long to number (see the limits below).

*The round trip.*

1. **Correct** *well* **· field** *field* **in Motile Tracker** (the menu's first item) sends the field of the focused track, or, with
   no track focused, the first field with tracks of the first tracked well of the selection. All-Well writes a bundle (the
   nuclear frames, the label images, the links and a manifest) to a folder under `out/.aw_roundtrip/` and starts Motile
   Tracker on it, with the variables that would point it at All-Well's own Python and Qt removed from its environment. The
   status line names the well and field as open in Motile Tracker and says to press **Send back to All-Well** there when
   you are done. **Cancel the Motile Tracker session** ends it and changes nothing.
2. In Motile Tracker, remove or add links and delete cells, then press **Send back to All-Well**. Closing the window without
   pressing it changes nothing.
3. A notice appears under the band: `Corrections came back from Motile Tracker.`, then `<well> · field <field>:` and, in words,
   what changed, each count left out when it is 0: links removed, links added, cells deleted, and a `Masks:` sentence for the
   outlines, for example `Masks: 3 cells redrawn, 1 added, 2 erased.` A cell added in Motile Tracker whose number was taken or not
   usable is given a new number, and the notice says so. With every count 0 it says nothing was changed. Nothing has been written
   yet and the figures are as they were.
4. **Apply** writes the outline corrections to `<WELL>_mask_corrections.json` and the link corrections to `<WELL>_edits.json`,
   redraws every page, and says what it saved (`5 corrections applied to A01 · field 001 (1 cell redrawn, 1 added).`); the notice's
   close symbol, **Discard**,
   drops the return and writes nothing. A return left by an earlier session, or by closing All-Well, is offered again when
   the page is next built or the dataset is loaded.

**A mask that comes back changed is imported.** A cell you redrew in Motile Tracker, a cell you added there and a cell you erased
there become outline corrections, exactly as if you had made them in the editor: they are measured again from the raw images and
count on every page. The return is compared with the outlines that were *sent*, so an outline you erased in All-Well before sending
is not reported as erased again.

**A return is refused if you edited the field after sending it.** If any outline or link correction of the field was added or
withdrawn since the field was sent to Motile Tracker, the notice reads `The corrections are out of date.` and says how many were
added or withdrawn; it offers no **Apply**, only **Discard** (the close symbol). Two edit histories are never merged: discard the
return, then send the field again to correct it as it stands now.

Applied link corrections are stored as operations in `<WELL>_edits.json` and applied on top of the tracking files every time the
well is read: the tracks, lineages and every figure change, the cells carry `track_edited`, and the Table gains its
**Corrected** column. An operation that no longer applies, because the field was tracked again or its images changed, is
reported and left out. **Discard corrections of** *well* **· field** *field* in the **Correct tracks** menu (shown when the
field has any and has no session open or return waiting) removes that field's corrections, link and outline alike, and returns it to what tracking found. It first asks, naming how many of each it
will remove (for example "This removes 2 track corrections and 3 outline corrections of this field"), and *No* leaves everything as it was. Other fields
keep their corrections, and every page shows the result as soon as the outline corrections are gone. What is removed cannot be undone except by correcting the field again. Each session's files stay in `out/.aw_roundtrip/` until its return is applied
or discarded; the folder of a session that was cancelled or failed is kept, and may be deleted by hand.

#### The Datasets tools and tracks

Merge Plates and Subset carry a well's track files with the well. Merge Plates renames them in step with a renamed well,
except that the well's `_exchange.zip` (which names the well inside it) is not carried for a renamed well, and the log says
so.
Subset does so only when it takes nothing from inside a well, because a timepoint, field or channel cut changes what the
tracks were made from; it says which wells' tracks it left out. **Concatenate** makes a new movie, so tracks are not
carried and the log says so for each well that had them; run the result with **Track cells** to track it. Concatenating in
place deletes the tracking files of every well it appended to, `<WELL>_edits.json` and `<WELL>_mask_corrections.json` (your corrections) included, and removes the
`tracking` block of `pipeline_info.json` when no tracked well is left. **Validate &
Repair** reports each well's track files (present, not tracked and why, out of date, unverified because the archive is
missing, orphaned, or without a record) and repairs nothing; tracking findings are never errors.

#### What tracking does not do

- It tracks within a field, never across fields.
- It makes no death call. A track that ends before the movie does is *lost*, and the cause (a missed link, a missed
  segmentation, the cell dying) is not told apart.
- It does not run locally, and does not run for nanowell arrays.
- It does not track a well the run did not process (see above).
- Nothing is relinked for you after an edit. A cell you draw or split starts with no parent, and a cell you merge starts with no parent and no daughter, until you link it.
- A cell can be drawn, redrawn or erased only where the run's raw images are on this computer; without them the link tools still
  work and an earlier outline edit shows blank values, not stale ones. The editor is for the desk layout only.
- A track has one parent, so two cells you merge become one cell and the others leave the tracks.
- A movie of more than about 2,147 timepoints cannot be sent for correction: Motile Tracker numbers a cell by its timepoint
  and label together, and the largest number it accepts is 2,147,483,647. The tables, the page and the exchange archive are
  unaffected.
- It was planned for frames at most 30 minutes apart, where linking is expected to work; the interval is recorded from the
  data, and a movie with longer gaps is linked in the same way.
- A field with more than a few hundred cells per frame is linked in overlapping tiles and stitched, and the record keeps the
  grid. How long a plate takes, and the GPU memory it needs, depends on the host and on how dense the cells are; this manual
  gives no figure for either, so time one well before a plate-wide run.

### Image Browser

The **Image Browser** rail entry (under **Inspect**, beside Review CSV) hosts four image-review
sub-tabs on a sub-tab bar: **Segmentation**, **Image Table**, **Cell Browser**,
and **Playground**. All read the per-well processed-image ZIPs, loaded on
demand — if a sub-tab reports "No images found", confirm the results folder
holds `<well>_out.zip` files.

#### Segmentation

**What it shows.** A per-FOV overlay of the segmentation on the raw image, for
reviewing and curating individual cells.

**The focused cell.** Clicking a nucleus here, a point on the per-cell Scatter
plot, a cell in the Cell Browser or a row in Review CSV makes that cell the
*focused cell*. The status bar names it — `● A02 · F001 · 24h · #28 ✕` — on
every page: click the name to come back to it here, or ✕ to let it go.
**Show in Segmentation** — from the chip, the Scatter cell popup or the Cell
Browser — opens the cell's field zoomed in so the cell fills about 40% of the
view, centred — or as near as a large field allows: the view zooms no further
than a field about 8,000 pixels across, so a very small cell in a large field
fills less of it. Segmentation outlines the focused cell in yellow, twice as thick
as the red round the other cells, whenever its field is on screen, and the
Scatter plot rings its point. If the field opens but the cell is not in its
segmentation, the status line says so. Opening another dataset clears it.

**The Z bar.** When the dataset holds Z stacks, a bar sits on its own row directly under the image, above the tool row:
**‹ ›** step buttons, a number readout and a slider, one position for each plane of the field on screen. Press **.** for the next
plane and **,** for the previous one (click the image first so it has the keys), or hold **Shift** and scroll over the image
(the plain wheel still zooms). The ends stop; nothing wraps. The bar opens on **As measured**, the image the run measured, and
says so in a chip over the corner of the image (`As measured · max of 11 planes`, `Plane 3 of 5 · measured on max projection`, and
`Raw · plane 3 of 5 · measured on max projection` once Stage is not Corrected). On a phone, **Show** (As measured, a plane, Max
projection, Mean projection) is in the Controls sheet; at the desk it is the bar's own list. The phone's Show is greyed with
the bar's reason where the bar is, and a dataset with no stacks shows no bar, no chip and no Show, and its image is
unchanged. The smFISH page and the Playground follow the same rule: the bar is there for every field of a dataset that holds stacks and for none of a dataset of 2-D images, and a field with one plane (or no input image) shows it greyed with the reason instead of hiding it, so the bar does not come and go as you move between fields. (A dataset from before Z handling was recorded whose first image has a single page counts as 2-D, so those two pages show no bar for it.)

Anything other than As measured is a look at the raw input, not what was measured, so Segmentation says so everywhere:
outlines are drawn dashed, the binary render is off, the ON threshold stepper is greyed, **Delete cell**, **Crop cells** and
**Edit** are greyed, and **Stage** is forced to Raw (your own Stage comes back when you return to As measured). Each greyed
control carries its reason as a tooltip. The cell values in the hover read `measured: …` because they belong to the measured
image, while the pixel value is the one on screen. The first time a field's planes are read the bar says `Loading planes…`; the
neighbouring planes are then read ahead so stepping is quick. When a plane cannot be shown, the image area says why instead of
showing another image: the plane the channel does not have, a file that is corrupt or truncated, a compression this
installation cannot decode, a field whose input folder is missing (`Planes need the dataset's in/ folder.`), or a field stored as one
page (the bar is greyed with that reason).

**A plane the run did not measure.** A run that measured a range or every *n*th plane, or one plane, or a best-focus plane, left
the other planes of the file unmeasured: they are in the file and you can step to them, but no cell was ever segmented on them.
Such a plane reads `Plane 1 of 11 · not measured` in the chip (`Raw · plane 1 of 11 · not measured` once Stage is not
Corrected), and, unlike the other look-only views, it has **no outlines at all** (dashed outlines there would suggest the plane
had been segmented), no cell values in the hover, and a click finds no cell; the status line under the image says why, and
**Delete cell**, **Crop cells** and **Edit** stay greyed. A plane the run did measure but that is not the image it measured on
(a plane of a maximum-projection run, say) still shows its outlines dashed. On a run that measured one plane, the chip says where
the cells are: `Raw · plane 3 of 5 · not measured (measured on plane 2)`, and for a best-focus field
`Plane 6 of 11 · not measured (measured on best-focus plane 4)`, once the field's best-focus plane is recorded for it (a field with
no record cannot say which plane it was measured on, so only the planes outside the run's range or stride read `not measured`, and
the others keep the dashed look-only outlines and the chip names the handling). A best-focus run given a range or a stride
searched only those planes, so the others read `not measured` in every field. A stacked dataset written before Z handling was
recorded was measured on its first plane: its chip is always shown, reading `As measured · plane 1 of 11` on plane 1 and
`Plane 6 of 11 · not measured` on the others (the total is the depth of the stack on the bar).

Plane lists use the numbers the acquisition gave its planes. A dataset converted with a plane cut holds only some of the
acquired planes (source planes 3 to 9 of 11, say): the readout of its first plane is `3 / 11` and its list starts at `3`, not
`1 / 7`, because the numbers come from the acquisition record's kept planes and the total from its plane count; the chip and the
image label (`Z:3/11`) use the same numbers, on the smFISH page's bar and the Playground's as on this one. A bar opens on the page the run measured; where the run measured a plane the file does not hold (a dataset cut after the run) it opens on the first page. Where a plane
list names the planes of a run that measured only some of them (every 2nd plane, a range), each plane the run left out carries
`(not measured)` after its number.

- **Needs** — a loaded well with image ZIPs; pick the FOV / timepoint / channel
  from the in-tab pickers.
- **Navigational controls** — click a nucleus to **flag / unflag** it for
  inclusion; **Delete cell** turns the canvas into a delete tool, where a click
  drops one cell and a dragged rectangle drops every cell inside it (see
  *Deleting a region across the plate* below); **draw a crop rectangle** to keep
  only cells whose centroid is inside it (applied across every
  FOV/timepoint/channel/well by default, or only the frames **Crop scope ▾**
  names — see *Scoping the crop to particular frames* below),
  with **Reset** to restore every cell and **Clear crop** to remove just the
  box; click-drag to pan and scroll to zoom (zoom is kept when you switch
  wells). **Zoom controls** sit on the control row — **−** and **+** step
  through the zoom levels, **Fit** returns to the whole image, and the readout
  between them shows the current factor, where 100% is fit-to-window. It tracks
  every way the view can change, including the scroll wheel and the zoom that
  happens when you double-click a Review CSV row. Also on the row: **Stage**
  (`Stage: Corrected ›`, opening **Raw / Flat-field / Corrected** on the Data
  tab — which image is shown, so it sits with the channel and frame); LUT + colormap +
  binary + mask-overlay controls; the QC debris gate. **Hover** a nucleus to
  read its pixel value, cell id, and **mean fluorescence (MFI)** for the current
  channel (the same per-cell readout the Image Table shows).
- **Show why cells were removed** — a switch in the **View ▾** menu that outlines every *excluded*
  cell in the color of the layer that removed it: you deleted it, the
  intensity gate (lavender), the debris gate, the crop, the scatter gates, the run's field verdict, the focus cut,
  the image border, a field you excluded in **Home → QC Triage** (white), or a
  field left out of the Cell Gating **Fields of view** selection (pale lime).
  Every one of these colors is clearly different from the red outline round
  the cells that are kept and the yellow outline round the focused cell.
  A color key appears under the picture, listing only the layers this field
  actually has cells for, and if the toggle is on and nothing here is excluded
  the line says that rather than leaving you with an unchanged picture and no
  way to tell whether the control worked.
- **Size classes** — once two size classes are set on Home ▸ Cell Gating, every
  kept cell whose area falls in a class is outlined in that class's color
  instead of red: green for the first class, blue for the second. A kept cell in
  neither range keeps the red outline. The area is the one the debris gate reads,
  from the measurement table, not counted from the picture. A key under the
  picture names each class with its color and how many of this field's kept
  cells it holds, and how many are in neither. If the table has no area column,
  the key says the outlines could not be colored by class. Changing the classes
  redraws the field at the zoom you had. Excluded cells keep their **Why
  removed** colors, which are all clearly different from the two class colors.

  Being *included* is the AND of all of these layers, so a cell can fail more than
  one and an outline can only be one color — it shows the first, and hovering
  the cell names every layer that dropped it. A cell you deleted and a cell below
  the intensity gate are told apart — the first is "deleted here", the second
  "below the intensity gate" — so a deletion you never made is never shown as
  yours. To bring back a cell another layer removed, raise that threshold or
  switch that layer off. The overlay works in the binary (> threshold)
  view too, which is usually where the question comes up, since a binary mask is
  already a picture of which cells counted.
- **The status line says when it is showing you less than it was asked for.**
  Two cases, each of which would otherwise look like an ordinary picture. If reading the
  well's archive stopped part way, the line ends with **INCOMPLETE** and the
  reason — the FOV and timepoint menus above it are then shorter than the dataset
  actually is, which is otherwise indistinguishable from a well that holds that
  few frames. And if you switch on the binary (> threshold) view for a field the
  measurements do not cover — no rows for the well, or none for this
  FOV/timepoint — the binary view is declined rather than drawn: you get the
  ordinary intensity image and a line saying the threshold could not be measured
  for this field. An all-black binary image means *measured, and no cell passed*,
  which is a real result; a field nothing measured is a different fact and no
  longer draws the same picture.
- **Definition.** *Included* is the per-cell keep/drop flag every plot and
  export honours. A cell counts only when it is manually **kept** *and* it
  passes QC. Overrides persist to `cell_overrides.json` next to the CSVs.
- **Optimal use** — exclude a well's edge artifacts in one gesture with the
  crop rectangle, narrowing **Crop scope ▾** to the wells that need it; click
  away obvious mis-segmentations.

##### Deleting a region across the plate

A dragged delete normally lands on the one frame you are looking at. Artifacts
rarely do: a dust speck at a fixed stage position, a bright corner, a scratch on
the plate bottom all sit in the same part of the image in well after well, field
after field, timepoint after timepoint. **Delete scope ▾**, next to the Delete
Cell button, widens the next drag to cover them in one gesture.

Open it and tick the wells, FOVs and timepoints you want. The button then reads
back what is armed — *Delete scope: this frame*, or *Delete scope: 3 wells · all
FOVs · 2 TPs* — so a wide scope is always visible on the control row rather than
hiding inside a menu. **Use plate selection** arms whatever wells you have
selected on the plate (it does not change that selection), and **Reset to this
frame** disarms everything. The scope stays armed across drags until you reset
it, and is cleared whenever you load a different dataset.

Two things are worth knowing about what "inside the box" means:

- On the frame you drew on, a cell is deleted if **any of its pixels** fall in
  the rectangle — its mask is loaded, so the box means exactly what it looks
  like.
- On every other frame in scope, a cell is deleted if its **centroid** falls in
  the rectangle. Those masks are not loaded, so the cell's recorded centre is
  what decides; this is the same rule the crop rectangle uses. A dataset
  processed without shape features has no centroids, so nothing can be deleted
  in those wells — a warning appears rather than a quietly smaller number. The
  same warning covers wells whose data will not load and wells the scope names
  that this dataset does not have.

The status line reports both counts after every drag, e.g. *Region delete: 412
cell(s) Included=0 — 38 in this frame (pixel overlap); 374 across 11 other
frame(s) in 3 well(s) (centroid inside).* The deletes are ordinary per-cell
edits, saved to `cell_overrides.json` like any other, and **Edit ▾ → Reset**
undoes them along with the rest of your curation.

A wide scope takes a few seconds: the app reads every scoped well's data and
re-applies your curation across it, with the cursor showing busy while it does.
A plate-wide drag over roughly 300,000 cells takes about two and a half seconds
on a warm dataset, longer if the wells have not been read yet.

##### Scoping the crop to particular frames

The crop rectangle filters **every frame in the dataset** unless you say
otherwise, which is right for an artifact that sits in the same place
everywhere — an objective vignette, a consistently bad image edge. It is wrong
when only some wells need clipping: cropping the whole plate to fix two of them
throws away good cells in all the others.

**Crop scope ▾**, next to the Crop cells button, is the same control as **Delete
scope ▾** and works the same way — tick the wells, FOVs and timepoints the crop
should apply to, use **Use plate selection** to arm the wells you have selected
on the plate, and read the armed scope straight off the button (*Crop scope: all
frames*, or *Crop scope: 2 wells · all FOVs · 1 TP*). A field you never touch
keeps meaning **all** of that field, so narrowing by well leaves every FOV and
timepoint of those wells cropped. **Reset to all frames** widens it back.
On a narrow window, where part of the tool row moves into its **⋯** menu, each
scope goes there with its tool, never one without the other, and a tool that
is switched on shows a tick in that menu.

The one difference from the delete's scope is the default, and it follows from
what each control does. A drag-delete is one gesture on one frame, so its scope
starts at *this frame* and you widen it. A crop is a standing filter on the
whole analysis, so its scope starts at *all frames* and you narrow it.

Cells in frames outside the scope are left alone entirely — the crop neither
includes nor excludes them, and they keep whatever inclusion state your curation
and gating gave them. Changing the scope takes effect as soon as you stop ticking — a run of ticks
is applied together rather than one at a time, since each one re-filters every
loaded well. The status line then reports how many cells the crop excludes, so a
scope that turns out to match nothing shows up as *excluding 0* rather than
looking like a working crop.
On a frame the scope does not name, the crop outline is still drawn where the
box sits, but **dashed and dimmed**, so you can see the rectangle without
mistaking it for a filter that is running there.

The scope is saved with the crop, in `persistence.json`, and reloads with the
dataset — a two-well crop stays a two-well crop across sessions. Each dataset
carries its own: opening another one loads that one's saved crop and scope, or
none if it has never been cropped. **Edit ▾ → Clear crop** and **Edit ▾ → Reset
crop + curation** both clear the scope along with the box, so the next
rectangle you draw starts at all frames again.

#### Image Table

**What it shows.** A configurable grid of per-FOV image thumbnails for
side-by-side comparison — now across **any combination** of wells / channels /
timepoints / FOVs, including more than two at once (e.g. a time-course of every
channel for every well).

- **Needs** — image ZIPs present, and a well set (drive it from the plate
  picker, or save/pick a **saved selection** in this sidebar's Saved selections panel).
- **Opens as** — **Rows = Wells › Channels** (each well's channels nested under
  it), **Columns = Timepoint**, and FOV pinned under **Fixed**. Only the **last**
  timepoint is selected: timepoints are the column axis, so selecting the whole
  run would multiply the grid by its length before you have chosen anything. Add
  the rest from the Timepoint picker.
- **Build with the shelf** — the top **Build** shelf is a drag-and-drop tree.
  Drag a **channel** from the **Channels** tray onto the **Rows** or **Columns**
  zone; drag a **root** dimension (Well / Timepoint / FOV) onto a zone to make that
  axis vary by it, with its channels nested underneath (*root ↓ channels* for Rows,
  *root → channels* for Columns). Then press **Generate** to render. Editing the
  shelf only stages the layout — **Generate** draws the images, and brings the
  table to the top of the page (the shelf is one scroll up). A Generate that
  takes more than a moment shows a progress bar above the table: *Loading
  images* as each image is read, then *Drawing images* as the cells are placed. More than two
  dimensions can vary at once (e.g. Rows = *Well › Channels*, Columns = *Timepoint*).
- **Reorder the nested channels** — the order of the channel chips under a root is
  the order their rows or columns appear in, and you set it by dragging a chip
  onto another chip rather than onto the zone. An accent rule lights up on the
  top or bottom edge of the chip you are hovering, showing the side the dragged
  channel will land on; drop it there. Dropping onto the zone's empty background
  still sends the channel to the end of the list, and a channel dragged from the
  **Channels** tray can be dropped straight onto a chip to arrive in position.
- **Fixed panel** — every root dimension **not** on an axis is listed under
  **Fixed**, pinned to a single value you choose. Drag a root out of Fixed onto an
  axis to make it vary; click the **×** on a root to drop it back to Fixed.
  On a dataset whose images are Z-stacks the Fixed area also offers **Plane**,
  which every cell is drawn at: *As measured* (the image the run measured, the
  default), *Max projection*, *Mean projection*, or one plane by its number from 1.
  A plane or projection is a look at the data, not what was measured, so the
  outlines the table draws over it are dashed and the hover's cell value reads
  `measured: MFI…`. Plane is pinned only; it has no grip and cannot go on Rows or
  Columns. The choice is saved with the table's layout, and a layout saved on a
  deeper stack than the open dataset holds is pinned to its last plane with the
  status line saying so (`Plane 4 is not in this stack (3 planes). Using 3.`).
  Every label the table writes (burned into a cell, a PNG's titles, a movie frame, a
  PowerPoint slide) ends with a `Z:` token (`Z:max`, `Z:6/11`, `Z:focus 4/11`),
  for *As measured* too, so a stack's image is never unmarked; a dataset of 2-D
  images shows no Plane and no token.
- **Press a chip instead of dragging it** — pressing any chip (a root, a nested
  channel, a Fixed root or a channel in the tray) opens a menu of where it can go:
  *Move to Rows / Columns / Fixed*, *Nest under Rows / Columns*, or *Back to
  Channels*. Each does what dropping the chip there does. On a phone the Controls
  sheet is several screens long and a dragged chip does not scroll it, so this is
  the way to reach a zone that is off screen. Wells
  come from the sidebar plate; changing that selection — including **Select all /
  none** — re-runs the layout in place.
- **Per-channel render options** — each channel chip's **⚙** opens a page of its options: **Raw /
  Corrected**, **Mask**, **> threshold** (renders that channel's
  ON-cutoff binary — ThreshFracOn, or ThreshCountOn when the selected Property
  is a spot count — positive cells white), **Color cells**, a **boundary** outline
  overlay, and a **colormap + LUT** min/max. The options travel with the channel
  wherever it sits, so the same channel looks identical on either axis. Remove a
  chip with its **×**.
- **The render is part of the row** — drop the same channel twice and give each
  chip a different render to see them side by side: DAPI's corrected image on one
  row and its cell mask on the next. Each render gets its own row, labelled
  **DAPI**, **DAPI (mask)**, **DAPI (raw)** or **DAPI (binary)**, so a channel can
  appear as many times as you have renders for it.
- **Cells the analysis has dropped are not drawn.** A cell you deleted on the
  Segmentation tab, one a crop excluded, one that failed the QC debris gate, and
  one outside your gating all get no outline when the table renders, and do not
  appear in the **Mask** or **> threshold** views — the table shows the same
  population every plot, statistic and export counts. A grid drawn *before* such
  an edit does not repaint itself (re-rendering a plate is seconds of work): the
  header cues **edited — press Generate**, and the grid is current again after
  that. The one place that still shows every segmented cell is the pipeline's
  own **NUC+SEG** overlay channel, whose boundaries are drawn into the saved
  image before All-Well ever sees it.
- **Color cells** — in the **Mask** and **> threshold** views, give every cell its
  own color instead of painting them all white. Two nuclei that touch are
  otherwise a single white shape, which is exactly the mistake you are looking at a
  mask to catch. The color is a fixed function of the cell's label id, so it does
  not change between redraws, and it is the same color the Playground gives that
  cell. Off by default; it has no effect on a **Raw** or **Corrected** row, where
  there are no per-cell labels to color, and the menu item is greyed out there.
- **Separate ↔ Overlay** — a switch on each root's channel group: **Separate** shows
  one cell per channel; **Overlay** additively blends that root's channels into one
  composite cell (LUT-colored, clipped to white).
- **Wrap cols** folds the columns into vertically-stacked bands of *N* (handy for a
  long column axis), repeating the whole rows axis under each band. It works with
  any axis pairing, including one whose channels are nested under a root — with,
  say, **FOV › Channel** down the rows and **Wells** across the columns, wrapping
  at 3 gives three wells per band and repeats every FOV/channel row beneath it. The
  one place it is unavailable is **Plate A–H × 1–12** below, which pins both axes to
  the plate's own rows and columns and so has nothing left to band; the box is
  greyed out while Plate mode is on. One thing a wrapped table gives up: the column
  headers along the top disappear. There is a single header strip for the whole
  grid, and a column that holds A01 in the first band and A04 in the second cannot
  be described by one label — so those labels are dropped rather than shown stale.
  The row labels are unaffected and repeat under every band. **Clear builder**
  empties the shelf and starts fresh (it leaves the rendered images — use
  **Clear images** for those).
- **Plate A–H × 1–12** lays each selected well's image out in its true 96-well-plate
  position — rows labelled **A–H**, columns **1–12** — using the first channel in the
  builder as the image. Toggle it on in the shelf header; wells come from the plate
  selection (a partial selection renders a correctly-labelled partial plate), and it's
  mutually exclusive with **Wrap cols** — dragging any root or channel onto Rows /
  Columns switches Plate mode back off. Prefer this over well-on-columns + Wrap when
  you want a plate view: a wrapped grid loses its column headers entirely (see
  above), whereas Plate labels every row and column correctly. Because both axes are the plate, Plate mode shows **one
  channel** — the first in the builder — unless **Overlay** is on, when every
  well blends all of the builder's channels (GFP and NIR together, say), as an
  overlaid table does on any other layout, and the LUT panel offers a row for each.
  Without Overlay the LUT panel offers a row for the one channel shown and names
  the others as not shown, so you are never editing a brightness nothing on screen
  reads.
- **Cells marked `raw`** have no corrected image for that field, so the table is
  showing you the uncorrected frame instead. It still carries the camera offset and
  the background that correction removes, which puts it on a different brightness
  scale from its neighbours: one LUT window cannot suit both, and a window set for
  the corrected cells usually leaves the marked ones washed out and unresponsive to
  further LUT changes. They are also left out of **Auto**'s pooled brightness window,
  so they cannot darken the rest of the grid. The status line after **Generate**
  counts them; the badge says which. If a whole block of the plate is marked, the
  correction never ran for those wells — check the run's `errors/` folder. An
  **Overlay** cell and a **ratio** cell are marked when *any* of the channels they
  are built from was served raw — a blend or a ratio carrying one uncorrected
  input is an uncorrected image — and the status line counts marked *cells*, so
  the number matches what you can see rather than counting a three-channel
  overlay three times.
- **A well whose images could not all be listed says so.** If reading a well's
  archive stops part way — a damaged zip, a drive that drops out — the table
  still draws the frames it did get, because a partial answer beats none. But a
  short list of real images looks exactly like a well that genuinely holds that
  few, so the status line after **Generate** names the wells whose inventory was
  cut short and why — and so does **every way of getting the table out of the
  app**: Save figure, Copy figure as PNG, Copy figure as SVG and Save to Saved Plots all repeat
  it. Those artifacts outlive the status line and are short by however many
  frames were never reached, with nothing in them to say so. It is the same
  sentence in all five places, beside the one about a scale bar that would not
  fit, and the two always appear together: a line naming one and staying quiet
  about the other would read as a full account of what is wrong with the file.
- **Action strip** — **Generate** · **Layout ▾** (*Reset table layout*, back to
  defaults; *Clear rendered images*, which keeps the layout so Generate re-renders
  in one click; *Transpose rows and columns*, which swaps what runs down the rows
  with what runs across — each axis moves whole, with its channels and its
  Overlay switch — and redraws a table already on screen. The grid holds at most
  12 columns, so a tall table turned on its side can leave images off the end;
  the status line says how many, and **Wrap** bands the columns to show them
  all. In Plate mode it turns the plate on its side — columns 1–12 down the rows,
  rows A–H across — and a second Transpose turns it back) · **Crop view ▾** (**Start cropping**, then drag a region on any image — the button reads
  the current crop, `Crop view · (full FOV)` when there is none). This crops what
  the images *show*; it is not the Segmentation tab's **Crop cells**, which
  excludes cells from every plot, statistic and export. · an **ON threshold** value
  with a **channel** dropdown choosing which channel it applies to (the same
  cutoff shared with Cell Gating and the plot tabs; it follows the picked
  channel, and reads 0 for the nuclear channel until you set one). It also
  follows the selected **Property**: with **smFISH Count** selected the caption
  reads **ON spots**, the box shows a spot count, and it edits that channel's
  ThreshCountOn instead. Caption, value and write target move together, so the
  number you see is the number you are changing. A channel with no spot-count
  column has no count cutoff, so it keeps editing its ON threshold whatever the
  Property says · **Share ▾** (Save figure… ·
  Export to PowerPoint… · Copy figure as PNG / SVG · Save to Saved Plots) · **zoom** (− · the current % · +; click the
  % to reset to 100) · **Cell ›** (one cell's own well / channel / timepoint / FOV) ·
  an **Appearance** button that opens the inspector's Appearance tab with the grouped
  view's **spacing gaps** and **label font sizes**,
  plus the **Scale bar** and **Cell labels** options below.
- **Scale bar** — **on by default**: enter the **pixel size (µm/px)** and a **bar
  length (µm)** in the Appearance tab to burn a scale bar into the images (pixel
  size isn't stored by the pipeline, so you supply it). Choose which cell(s) show it
  (**every cell**, or a single grid corner), where in the image it sits, its
  **thickness**, and its color (**Auto** picks black or white for contrast against
  the pixels underneath). The bar's length is written beside it ("50 µm") on a
  small plate behind both; untick **Label the bar** to leave it unlabelled. The bar is drawn
  into the pixels, so the live grid and the exported figure match exactly.

  **If the box is ticked and no bar appears, the status line says why.** There are
  four reasons a bar is asked for and not drawn, and each names the control that
  would change it: no pixel size (the one value the pipeline cannot supply, so an
  uncalibrated table never shows a bar rather than showing one at the wrong
  scale); a bar length of 0; a **Show on** setting naming a cell this grid does
  not have, which a view saved by an older layout can carry; and a grid with no
  images in it. A fifth, reported separately because it is per cell rather than
  per table, is a bar longer than the cells can hold — refused rather than drawn
  short, since a shortened bar is a wrong number burned into the picture.
- **Cell labels** — set **Mode → Identity** to burn each cell's *well · channel ·
  timepoint* label into the image (calling each well what the plots call it —
  a Well Label, or the variables it holds), with the same
  which-cell / in-image-corner / color / background-box controls as the scale bar —
  handy for a single-panel figure where the axis strips don't apply.
  On a dataset measured from Z stacks the label ends with a **Z token** saying which image the
  picture is: `Z:max` or `Z:mean` for a projection, `Z:6/11` for plane 6 of 11, `Z:focus 4/11` for a
  best-focus field whose sharpest plane was 4 of 11. A phase-channel image from a max, mean or best-focus
  run was drawn on one plane, so it carries that plane (`Z:7/11`). The token is present when the picture is the
  measured image too, so a label with no token only ever means "no stack". The same label is
  burned into exported figures and movies and written into the PowerPoint text boxes.
- **Dragging a display range** — between each LUT row's **min** and **max** sits a slider whose track spans
  that channel's data in the last Generate. Drag either end and the numbers follow; let go and the table is
  marked *edited — press Generate*, the same as typing a number. Type into a field for an exact value. Before the
  first Generate the slider is greyed out, since there is no data yet to drag along.
- **Matched brightness** — a channel left on **Auto** LUT now shares **one** intensity
  window across every cell of that channel (pooled over the grid), so the same channel
  is directly comparable cell-to-cell; set an explicit LUT min/max on the channel to
  override.
- **Pixel readout** — hover a rendered cell to see that pixel's intensity (prefixed
  with the cell's combo identity), plus the segmented cell's id and **mean intensity
  (MFI)** when the cursor is over one. The MFI is read in the background, so the
  first hover over a cell may show `MFI: loading…` briefly; the readout fills in by
  itself when the value arrives, even if the cursor is resting, and only the cell
  under the cursor is ever waited for. While Cell Gating is re-gating or
  re-projecting the cells, a first hover shows `MFI: waiting for the cell update…`
  and asks again on the next hover once that work has finished; a value that could
  not be read shows `MFI: unavailable` rather than nothing. The readout stays put when the cursor comes
  to rest instead of reverting to the plain cell tooltip. Opening another dataset,
  or reloading this one, drops every remembered MFI, so the readout always quotes
  the data that is open.
- **Per-cell tweak** — press **Cell** on the action strip to override one
  cell's well / channel / timepoint / FOV: choose the cell by its row and
  column, then the value to change. Right-clicking a rendered cell opens the
  same page on that cell.
- **Export to PowerPoint…** — writes the grid as a slide of **editable frames**
  rather than as a picture of it. Every field of view becomes its own PowerPoint
  group holding that field's image, its identity label as a text box you can
  retype, and its scale bar as a rectangle you can recolor — so a figure can be
  rearranged, relabelled or cut down for a talk without coming back to All-Well.
  The row and column axis labels sit outside the field groups, so moving one
  field leaves its row header where it was. A scale bar too long for its field is
  left out of the slide exactly as it is left out of the picture, because a bar
  shortened to fit would state a distance nobody measured. The same slide comes
  out of **Saved Plots → Share ▾ → PowerPoint deck** for a grid saved to the
  gallery. A field the app could not read keeps its place and its labels and is
  marked *(no image)*, and the slide says how many; if *no* field could be read
  there is nothing to lay out, and the gallery deck falls back to the flat
  picture rather than giving you a page of empty boxes.
- **Output: Table | Movie** — the switch above the action strip says what
  **Generate** makes of the layout the shelf describes. **Table** (the default)
  draws it as the grid below. **Movie** plays the *same* layout over time and
  saves it as an **MP4**, an **AVI**, an animated **GIF** or a **TIFF stack**; Generate then reads **Export
  movie…**. Nothing has to be drawn first: the movie renders every frame itself
  from the shelf's layout, so you can go straight from arranging the shelf to
  Export movie…. Every cell keeps its well, channel and field and its display
  settings (LUT, colormap, binary or mask view, boundaries, crop, scale bar and
  identity label), and each frame redraws the whole layout at the next timepoint.
  In Movie output four settings appear beside the switch: **Frames per second**
  (1–30; each frame is one timepoint, so 4 fps plays four timepoints a second),
  **Format**, **Cell size** (Small 280 px, Standard 480 px or Large 800 px on the
  longest side; a cell is never enlarged beyond its own pixels) and whether to
  **write the timepoint above each frame** (`24 h`, or the dataset's own name for a timepoint
  that states no hours, such as `T03`, in a strip above the images so it never covers one). The switch and its
  settings are saved with the view.
  - **Which timepoints play:** Timepoint must sit in the shelf's **Fixed** panel.
    In Movie output its chip stops pinning one value and reads
    **▶ Timepoint · all 24 ›** (or *12 of 24*); press it to tick the timepoints
    the movie plays. A layout with Timepoint on Rows or Columns is refused with
    that instruction, because a movie of it would replace all those timepoints
    with one, and so is a movie of fewer than two timepoints.
  - **What a frame is short of is in the movie:** a cell with no image at some
    timepoint is drawn as a grey box naming why (*(no image)*), and the status
    line says how many cell-frames that happened to.
  - **Which format:** **MP4** (H.264) is the small file that plays in
    QuickTime, PowerPoint, Keynote and a browser. **AVI** holds Motion JPEG,
    which is what Fiji / ImageJ opens (File ▸ Import ▸ AVI…; it cannot read the
    MP4) and Windows players play; files are several times larger than MP4, and
    on a Mac QuickTime, Quick Look and Keynote open no AVI at all, so use MP4
    there (VLC and IINA play either). **GIF** plays anywhere, including chat,
    but holds at most 256 colours a frame and makes much larger files, so
    prefer MP4 for anything long. **TIFF stack** writes every frame as an
    uncompressed RGB image in one `.tif`, on ImageJ's time axis at your frames
    per second, so Fiji opens it as a time series and plays it at that speed
    with no compression loss. The frames are the rendered picture — LUT,
    labels and all — not the raw measurements, so analyse the original images,
    not this stack. The files are the largest of the four. TIFF and GIF need
    nothing installed.
  - **MP4 and AVI need ffmpeg**, which All-Well does not ship: install it
    (`brew install ffmpeg` on a Mac, or `pip install imageio-ffmpeg` into
    All-Well's environment) and restart, and both become available. Until then
    they are greyed with that reason and GIF still works.
  - **Cancel** on the progress window stops the export and deletes the partial
    file.
- **Exported layout** — the other ways out of the table (**Save figure…**, **Copy figure as PNG**,
  **Copy figure as SVG**, **Save to Saved Plots**) reproduce the grid as you see it: the row and
  column axis labels, the vertical group strips, the corner label, and the extra
  spacing between groups. The saved image also reads at the same brightness as the
  grid on screen. Because the axis labels already identify every cell, the per-cell
  titles are off — switch **Show titles** on under *Export* on the **Appearance** page if you want
  them repeated above each image as well.
- **Save to Saved Plots quality** — a per-cell/whole-grid resolution preset (**Draft**,
  **Standard**, **High**), picked under *Export* on the **Appearance** page, with the other
  export settings (margin, cell gap, titles, PNG DPI, transparent background);
  each applies as you change it. It also sets how large each field's own picture is
  inside the saved grid's PowerPoint frames — a saved grid keeps one image per
  field, so it takes noticeably more room in the dataset folder than the single
  snapshot did, and this preset is the control over that. Save to Saved Plots
  pre-shrinks each cell and caps the
  assembled grid's longest side before saving (Save figure / Copy figure as PNG / as SVG
  always render full resolution), so a large grid saves faster at the cost of per-cell
  detail; raise it to **High** when the saved image needs to hold up in a full-page PDF
  report. Save to Saved Plots also reuses whatever the last **Generate** already
  decoded, and warms anything it hasn't with the same parallel prefetch Generate uses —
  saving right after generating decodes nothing twice.
- **Cells that can't be drawn say so** — a cell never shows a different picture
  than the one you asked for. `(no image)` means nothing decoded for that well /
  channel / timepoint / FOV; `(no mask)` means the cell's **Mask** or
  **> threshold** view has no segmentation mask for that frame (the intensity
  image is *not* shown in its place, so a threshold view is never half
  silhouettes and half pictures — and such a cell draws from its mask alone, so a
  missing fluorescence frame does not stop it); `(render failed)` means that one cell errored —
  the rest of the table still draws, and the status line counts how many cells
  could not be drawn. A cell that failed because the source was briefly
  unavailable (an external drive spinning down, a network share that dropped)
  comes back the next time you press **Generate**, so there is no need to
  reload the dataset. Changing zoom, LUTs, spacing or the crop never searches
  for a missing frame again — only **Generate** does — and a frame that simply
  isn't in the dataset is remembered until you reload it — a
  plate brought back from a remote run usually has its corrected frames but not
  its raw inputs, so its **Raw** cells read `(no image)`; switch those rows to
  **Corrected**. If you add frames to a dataset while it is open, reload it.
- **Large grids** — the images a Generate decodes are held in one bounded cache
  sized to your machine's RAM, and nothing else keeps them: the grid on screen
  holds thumbnails, not full-resolution frames. A grid whose images exceed that
  budget therefore re-reads some of them on the next pass, so a plate-wide walk
  of large frames takes longer to Generate — but it stays within memory instead
  of failing to load images part-way through. If a big grid is slow, narrow the
  well or timepoint selection, or crop the view.
- **Well labels** — where a well would show its `A01` position (axis / group labels,
  cell tooltips, exported labels and titles), its custom label is shown instead when
  one is set under Home → Sample Map → Well Labels.
- **Optimal use** — drag **Well** onto Rows and nest a couple of channels, drag
  **Timepoint** onto Columns → one row per well×channel, one column per timepoint,
  for a treatment's full time-course at a glance. Flip a root to **Overlay** for a
  merged view; if the grid gets large, narrow the well/timepoint selection, then
  save the composed grid to Saved Plots. To read a single channel across the whole
  plate at a glance — e.g. a GFP reporter — select all wells, drag that channel into
  the builder, and toggle **Plate A–H × 1–12**.

#### Cell Browser

**What it shows.** A scrollable gallery of individual segmented-cell
thumbnails, filtered by criteria — for eyeballing what a gate or phenotype
actually looks like at the single-cell level.

- **Needs** — a well selection (the gallery is scoped to the selected wells)
  and image ZIPs.
- **Controls** — the sidebar **criteria** filter (per-metric ranges) plus
  timepoint / FOV pickers; centre-row **channel toggles**, **Image** (*Raw* or
  *Corrected* — which image each crop is cut from), a **page size**, and
  **Load next** (the gallery fills incrementally). **Display** holds how the
  crops are drawn: **Brightness**, **Boundaries** and **Spot counts**. Each
  channel's **Brightness** page has a slider under its *min* and *max* spanning
  that channel's pixels in the cells on the page, once a page has been drawn.
- **Z stacks.** On a dataset measured from Z stacks, every thumbnail is the image the
  run measured, never a plane or projection chosen elsewhere in Review, and the count
  label says so on a second line, for example "Tiles show the measured image (max of
  11 planes)." A tile that cannot be drawn (for example a best-focus field with no recorded
  plane) is counted under the count with the reason, such as "1 tile not shown: No
  best-focus plane is recorded for this field." There is no Z control on the Cell Browser. The Scatter cell popup cuts
  its crop from the same measured image and states it on the first line under the picture, in the same words as
  an image's corner chip, for example "As measured · best-focus plane 4 of 11".
- **Source.** The menu at the top of the sidebar chooses which cells the gallery
  shows: **Criteria** (the filter rows below), **Scatter gates** (exactly the
  cells inside the gate(s) drawn on the Scatter Plot), or **Saved cells: …** (a
  set you saved with **Lasso cells** on Spatial or Multivariate — those cells
  exactly, from whichever wells hold them). Only Criteria uses the filter rows;
  with another source they grey out and a line says so.
- **Optimal use** — pair it with the Scatter Plot in Split View: gate a
  population on the scatter and watch the matching cells populate the gallery.

#### Playground

**What it shows.** An interactive testbed for the pipeline's
background-flattening / subtraction methods **and its StarDist segmentation**,
on a **single frame**, without re-running the pipeline (it shares the pipeline's
exact correction and segmentation code).

- **Needs** — nothing. With a dataset loaded it works on that dataset's frames
  and can show the pipeline's saved mask alongside; with no dataset at all,
  **Open image…** loads any TIFF from disk. That second source is what makes
  this usable *before* a plate has been run, which is when segmentation settings
  most want choosing.
- **Choosing the frame** — either pick the **well on the ever-present left-rail
  plate** (single-well here — the tab has no plate of its own, it drives the
  sidebar picker) plus the **channel / timepoint / FOV** dropdowns, or press
  **Open image…** and choose a file. While a file is open the dropdowns grey out
  and **Use dataset** returns to the plate. When the dataset holds no image for
  the frame chosen, the canvas says so where the image would be. A lone file has no reference well to
  sample, so the `empty_well` and `basic` correction modes cannot run on one —
  the status line says which correction was skipped rather than showing you an
  uncorrected frame labelled as corrected.
- **A stack** — on a dataset whose run measured a Z stack, the Playground
  shows and tunes on the image the run measured: the plane a *Best focus* run
  chose for that field, or the projection a *Max* or *Mean* run made, never page
  0. A best-focus field the run recorded no plane for says so where the image
  would be. A loose multi-plane TIFF opened with **Open
  image…** has no run to say which plane was measured, so it is opened as its
  **max projection**, and the status line names it ("`name.tif`: max projection
  of 11 planes"). A single-page file is read exactly as before.
- **The Z bar** — on a dataset of stacks, a bar under the image (**Show**, ‹ ›, a slider; keys
  `,` and `.`, Shift + wheel over the image) chooses what the Playground works on:
  *As measured* (the default), one plane, or the max or mean projection. The
  Playground's live correction (**Correct up to**) and live segmentation
  (**Segment**) run on **the frame shown**, whatever the run measured, and the
  status line says so: "Tuning on plane 6 of 11; the run measured on max
  projection." — so parameters tuned on one plane are not carried into a run that
  measured another without your knowing. The run's own outlines (the pipeline
  mask) belong to the measured frame, so on any other view they are drawn
  **dashed**. A chip over the image's corner says what is shown against what
  the run measured. A loose stack has no run: its **As measured** entry is greyed
  ("A loose file has no run; it opens as its max projection."), and its chip reads
  "Max of 11 planes · loose file, not measured". On a phone, **Show** is in the
  controls panel. A field with one plane, or with no input image, shows the bar
  greyed with the reason rather than hiding it.
- **Correct up to** — the first control in the Correction section, and the one
  that decides what everything below it does: **Raw** shows the unprocessed
  frame and runs no correction at all, **Flat-field only** applies the
  flat-field and ignores the background method, **Corrected** applies both (what
  a run produces). Controls the chosen stage does not use are greyed out, so you
  can see at a glance why one is not responding.
- **Correction controls** — all in the **right-hand panel**, where every other
  per-tab inspector in the app sits: any flat-field + background method and its
  parameters. Correction re-runs as you change them; segmentation waits for the
  Segment button. On a window too short to show the whole panel, it scrolls.
  - The `empty_well` and `basic` modes first estimate a field from every frame
    of the **Bg well** you choose, for the channel you are viewing. That takes a
    moment the first time you pick a well, a channel or one of those two modes;
    afterwards it is cached. If the chosen well has no readable frames for that
    channel, the read-out says the field could not be built and names it — and
    the Stage line then shows the correction that *actually* ran, which is
    `none` for that half. A correction that could not run never looks like one
    that did.
- **Display controls** — LUT / colormap / binary + outlines; pan / zoom;
  a slider under LUT min/max spanning the frame on screen (drag either end and
  the frame is redrawn once, when you let go); per-stage LUT memory; a frame-local binary threshold; a hover pixel-intensity
  readout; a QC size-cleanup preview.
- **What you're looking at** — the read-out at the bottom of the panel. None of
  what it says is visible in the picture, which is why it is written out:

  - **Frame** and **Stage** — the frame on screen and the correction *actually*
    applied to it (not what the controls say, if the stage ignores some of them).
  - **Image** — the displayed image's **range and mean**. Worth watching: the
    LUT auto-scales to whatever is on screen, so a background change can leave
    the picture looking identical while the data underneath it moved. If these
    numbers change, the correction ran.
  - **Mask** — where the outlines came from, how many labels it holds, how many
    the QC size filter removed, and a warning if the mask does not fit the frame.
    *pipeline mask* is the mask a run already produced: it does **not** respond
    to the Correction controls, because changing a correction does not
    re-segment. *live StarDist* is what this tab computed; press **Segment** to
    refresh it.
  - **Shown** — exactly what is drawn. This matters most in Binary mode, which
    can mean three different things that all look like white shapes on black:
    each label filled when its **mean** intensity clears the threshold (the real
    per-cell measurement); every **pixel** above the threshold, if there is no
    usable mask; or every labelled pixel with the threshold ignored. The
    read-out names which one you are seeing, and where the threshold came from —
    set on this tab, or the channel's app-wide ON cutoff (its ThreshFracOn, or
    its ThreshCountOn when the selected Property is a spot count).
  - **Color cells** (on by default) gives every cell its own color in Binary
    mode instead of painting them all white. Two nuclei that touch are one white
    shape otherwise, so a segmentation that merged them looks exactly like one
    that separated them. Each color is fixed to the label, so it does not
    change as you redraw. The per-pixel fallback stays white — there are no
    cells there to color.
- **Segmentation controls** — tick **Live StarDist**, set **Probability** and
  **Overlap (NMS)** (blank = the pretrained model's own values), and press
  **Segment**. The nuclei it finds replace the pipeline's saved mask in the
  overlay, so you can see what a threshold change actually does. The status line
  reports the nucleus count and the thresholds that produced it.
  - **Cells** — directly under the Segment button, the count the thresholds are
    being tuned against: how many objects the current picture actually draws,
    what the QC size filter dropped, and — in Binary mode with a usable mask —
    how many of them clear the threshold. It reads **—**, not `0`, whenever
    there is no count to give: no mask at all, or labels that no longer describe
    this frame. Zero cells and an unknown number of cells are different answers.
  - **The first Segment of a session is slow** — around 10–30 seconds, because
    it loads TensorFlow and the StarDist model into the application, and about
    1–2 GB stays in use until you quit. Every later Segment takes a few seconds.
    The status bar at the bottom of the window shows a progress bar while it
    runs and says which phase it is in, so the long first load is visibly a load
    rather than a hang. Building an `empty_well` or `basic` reference field
    shows the same bar, counting the frames it samples. Ordinary corrections do
    not: they run on the interface's own thread, take a second or two, and
    finish before a bar could tell you anything.
  - Change the frame or any correction setting and the labels no longer describe
    what is on screen, so they are **removed** and the status line says they are
    stale. Press **Segment** again.
  - Segmentation always runs on the **corrected** frame, whatever stage you are
    looking at — that is what the pipeline segments. If you press Segment while
    viewing Raw, the status says so rather than letting the count look like it
    came from the picture.
- **Nanowell array** — finds the nanowell array in one well and tells you what
  to type into **Analyze → Nanowells**, so the first run of a new plate does not
  start from guesses. Two sources:
  - **Well archive…** — choose a raw well archive (`<well>.zip`, with the
    dataset's `acquisition.json` beside it, as in a dataset's `in/` folder). Its
    tiles at the first timepoint, in the phase (or brightfield) channel, are
    stitched exactly as a nanowell run stitches them. With a dataset loaded the
    picker opens on that dataset's archive for the well selected on the plate.
    Without an acquisition record the tiles cannot be placed; open one tile or an
    already-stitched image instead and use the second source.
  - **From this frame** — searches the raw frame on screen (a dataset frame, or a
    file opened with **Open image…**) at the **Pixel size (µm)** you type beside
    it. Every length is measured in that pixel size, so a wrong one suggests the
    wrong plate format.

  The search runs in the background and opens a **Nanowell array** window: the
  image with every lattice site of the array ringed (green where a nanowell was
  found, amber where the image shows the site dark, as under a bubble), the
  array's outline, the central square and the address origin (`0.0`); beside it,
  every Nanowells field with what to enter and why; and the measurements behind
  them — lattice kind, pitch and row angle, nanowell diameter, outline, site
  counts, where the origin was anchored and how many rings the array has.
  **Copy settings** puts all of it on the clipboard as text.

  What it suggests, and from what:
  - **Plate format** — a known format when both its nanowell diameter and its
    pitch agree with what was measured (within the tolerances a run reports a
    disagreement beyond); otherwise **Custom size**, with the measured **Nanowell
    diameter** and **Lattice pitch** to enter.
  - **Array geometry** — *Hexagonal lattice in a circle* when that is what the
    array is; *Infer from the image* for a square lattice or an outline that is
    not a circle. Left **blank** when the image never shows the array's rim —
    one tile from inside a large array, wells running off every edge — since the
    only outline such an image has is its own rectangle; the outline, the array
    centre and the ring count are then reported as not in view rather than
    measured. Search a stitched well archive, or a tile that shows the rim.
  - **Square edge angle** — the angle of the central square's edges to a lattice
    row. Left at the default 0 when the square sits within 5° of a row, or when
    no square was found (it is hidden, or the plate has none). On a hexagonal
    lattice a lattice turned past ±30° folds onto another row and shifts the
    reading by 30°, so a reading more than 15° from a row is reported as a fold
    and no value is offered: left at 0, a run refuses that rotation instead of
    addressing on the wrong row. A smaller non-zero value is flagged for
    checking against the plate's mask.
  - Everything it cannot measure is left **blank** with the reason: cell
    diameter, margin, the occlusion and clipping thresholds, and the tile-grid
    fields (blank whenever an acquisition record places the tiles, which it
    always does for a well archive).

  Use **Test detection…** on the Analyze form afterwards to see the addresses a
  run would give with those settings.
- **Optimal use** — two jobs, both here. *Before* a run: **Open image…** a
  representative frame, dial in a correction method and the two segmentation
  thresholds, then type those values into the Analyze tab's matching fields and
  run the plate. *After* a run: load the dataset and check a well that came out
  wrong, comparing live segmentation against the pipeline's own saved mask.

### smFISH

**What it shows.** Single-molecule FISH spot detection on channels you
configured as smFISH, with a parameter sweep and an **Apply to All** threshold.
Operates on **one well at a time** (spot detection is per-frame).

- **Needs** — at least one channel configured as smFISH at pipeline time (its
  CSV carries a `_smfish_count` column) and image ZIPs. Selecting several wells
  collapses the view to a single well.
- **Controls** — **Channel / FOV / Timepoint** pick the frame, **Threshold**
  sets the spot-detection cut-off (it writes the CSV's `smFISH_Thresh`), and
  **LUT Min / LUT Max** set the display brightness, typed or dragged on the
  slider beneath them, which spans the frame on screen. On the right: **Apply Global
  Threshold** to push one threshold across the whole dataset, **Refresh**,
  **Hide Overlays**, and **This frame CDF**.
- **A dataset of Z stacks.** Spots are counted on the **measured** image: the
  run's LoG-filtered output, which exists only as the run measured it (one
  plane, or one projection, per field). A **Show** choice and a plane scrubber
  under the image (keys `,` and `.`, Shift + wheel; the plain wheel still
  zooms) offer the channel's raw *input* at another plane or as a projection
  instead. That image has no spots to draw, so the outlines are drawn dashed,
  **Threshold**, **Show overlays**, **This frame CDF** and **Apply Global
  Threshold** are greyed with "Switch Show to As measured to count spots.", and
  the status line says what is shown against what the run measured. A dataset
  of 2-D images has no bar.
- **Apply to All progress** — the run counts spots in every well, then writes
  the counts into the per-well CSVs. Both passes drive the progress bar in the
  status row at the bottom of the window — the same bar a dataset load uses —
  alongside a per-well message on the tab's own status line. The bar clears
  when the run finishes, is cancelled, or fails. The app stays usable while it
  runs; switching datasets mid-run cancels it rather than writing counts into
  the wrong folder.
- **Cells that could not be counted are left blank, never 0.** A cell whose
  field has no spot image or no mask in the well's archive, or one that could
  not be read, gets an empty count rather than a zero, so it drops out of the
  fraction above threshold instead of counting as negative. The closing message
  says how many cells were left blank, and the log names the wells.
- **Cells you edited in the track editor.** Apply to All counts the cells of the
  run's own masks and writes those counts into the CSVs, and never changes them
  for an edit. A cell you redrew or drew is counted inside its new outline, at the
  threshold you applied, wherever its count is shown (see *Cell tracking*).
- **Optimal use** — sweep the threshold on one representative well, confirm the
  spot overlay, then Apply to All.

### Review CSV

**What it shows.** A tabular view of the loaded per-well CSVs — the raw
per-nucleus rows behind every plot.

- **Controls** — the **Well** picker; column filtering; select a row and press
  **Open in Segmentation** (or double-click the row)
  to jump to that cell in the Segmentation tab. The jump switches wells for
  you: the row's well becomes the Segmentation sidebar's selected well, and the
  view opens on that cell's field of view and timepoint, zoomed to the nucleus.
- **Optimal use** — sanity-check outliers: filter to a suspicious metric range,
  then double-click into Segmentation to see the actual cell.
- **When a well cannot be read** — out of memory, most often — the table shows
  the other wells' rows and the line under it ends *Not shown: N selected
  well(s) whose rows could not be read (…)*, so its rows and counts are never
  presented as the whole selection's.

### Saved Cells

**What it shows.** Every population of cells you have saved, in one place, and
the way to look at each. Two lists, because they are two kinds of thing — and
on a nanowell plate a third, the subsets saved on the Nanowells page:

- **Cell sets** — cells saved by name with **Lasso cells** on a Spatial
  map or a Multivariate projection. A set is a fixed list of cells. Each row
  gives its size and wells, where it was drawn, and every place it is in force
  now (*Excluded from analysis*, *Highlighted on Scatter*, *Shown in Cell
  Browser*, or *Saved only*). A line above the list names every set in force and
  where, so you need not select each row to find the one leaving cells out; it
  also names a set a restored saved plot asked to highlight that has since been
  deleted. Renaming a set keeps it highlighted, excluded and as the Cell
  Browser's Source under its new name; deleting one ends all three. Under the
  list, for the selected set: **View in Cell Browser** (Image Browser → Cell
  Browser with the set as its Source), **Highlight on scatter** and **Exclude
  from analysis** (click again to undo; one set at a time can be highlighted and
  one excluded), a box to rename it, and **Delete**. A set saved before some of
  its wells were segmented again says how many of its cells it leaves out.
- **Gates** — rectangles drawn on the per-cell Scatter Plot. A gate is a rule
  over two measurements, so it takes whatever cells are loaded. Each row gives
  its axes, the wells it was drawn on, **Inside** — how many cells it
  holds, of how many, counted at every timepoint in those wells among the cells
  every other layer keeps (so excluding a saved set lowers it) — and whether it
  is in force: *Defines the
  Included cells* or *Defines the ON cells* when Cell Gating applies it, *Not
  applied* otherwise. **View in Cell Browser** shows the cells inside that gate
  alone; **Manage on Cell Gating** takes you to Home → Cell Gating, where gates
  are applied. Under the list, the per-channel intensity gates in force.
- **Nanowell subsets** (nanowell plates only) — every subset you save with
  **Subset** on the Nanowells page appears here as soon as you save it; there is
  nothing to do to add it. A subset is a rule over nanowells (their starting
  cells, a metric, their place in the array). Each row gives its conditions,
  how many nanowells it keeps once Nanowells has read the wells, and whether it
  is the page's Subset now — the one the Nanowells page and the Scatter Plot's
  nanowell scatter draw. **Use on Nanowells page** makes the selected subset the
  page's Subset and takes you there. Renaming or deleting a subset on the
  Nanowells page updates the list.

- **Optimal use** — before reading a plot, check here what is excluded and what
  is gating the cells; to look at a population, select it and click **View in
  Cell Browser**.

### Saved Plots

**What it is.** A per-dataset gallery of plots you have captured. Hover any plot
panel's top-right corner and click the **save** button to send that panel —
plus the exact parameters / thresholds that produced it — here. On a multi-panel
figure a **one-click whole-figure save** captures the entire figure at once
rather than a single panel.

- **Per-card controls** — **Restore settings** (re-apply the plot's saved
  parameters and take you to the tab it was captured from, so you arrive looking
  at the figure it recreated), **Export**, **Rename**, **Delete**, and a
  collapsible parameter summary.
  - **A restore never edits your sample definitions.** It brings back the view —
    the tab, the axes, the channel, the timepoints, which wells were soloed —
    and leaves the Replicates, Variables and Well Labels tabs exactly as you
    left them. Restoring a figure saved before you reorganised your groups
    therefore draws it with the groups you have *now*, which may not be the
    figure in the thumbnail; when that happens the status line names the groups
    the plot was saved with that this dataset no longer defines, or that now
    hold different wells, so a changed figure is never mistaken for a restore
    that failed.
  - A saved **Image Table** grid comes back as its settings: wells, timepoints,
    channels, LUTs, layout and scope, all filled back into the shelf. The
    pictures are not re-read from disk — that tab draws when you press
    **Generate** and at no other time, so a restore never spends minutes
    decoding a grid you may only have wanted the settings from. The shelf header
    says **edited — press Generate** so it is clear the images below it are not
    yet of what the shelf now describes.
  - A plot saved with **statistics** comes back with its comparison groups in
    the editor on the Statistics page, not only in the test it re-runs. The
    groups are listed and colored on the group-editor map exactly as if you
    had defined them, so you can see what the restored brackets were computed
    from and edit it from there.
  - **Every comparison you had run is saved, not just the last one.** The
    Statistics tab keeps comparisons side by side — a second channel, a second
    statistic, a second timepoint each add one rather than replacing what was
    there — and a saved plot carries all of them, so a figure drawn with
    brackets from two tests comes back with both. If the data behind one of them
    is no longer available, the status line says how many of the saved
    comparisons could not be re-run, rather than leaving you a figure with fewer
    brackets than you saved and no reason given.
  - A plot saved before its tab began recording its own settings can only
    restore the settings shared across tabs — channel, metric, wells, gating.
    The status line says so by name when it happens, because a silent partial
    restore looks exactly like a broken one. Re-save the plot from the tab and
    the new card carries everything.
  - A setting can also fail to come back for a reason particular to this
    dataset — a saved channel it does not have, a well that is not in it. Each
    setting is restored independently, so one failing never costs the others,
    and the status line names how many were missed and which ones. The same
    line goes to the log drawer, where it stays after the status line has moved
    on.
- **Clear all** asks first, and only clears if you say yes. If the
  confirmation cannot be shown at all, nothing is cleared — an answer that could
  not be obtained is not consent.
- **Share ▾** — send the whole gallery, in the order the cards are arranged
  here, to a single file. Two formats:
  - **PDF report** — a cover page plus one full-quality page per plot, each with
    its parameter summary. The figure on the page is the picture that was
    captured.
  - **PowerPoint deck (editable figures)** — a cover slide plus one slide per
    plot, with each figure **redrawn as PowerPoint shapes**. Click a bar and you
    select that bar; its fill, its outline and its size are PowerPoint's to
    change. Axis labels, tick labels and titles are real text boxes you can
    retype. The whole figure is grouped, so it moves and resizes as one piece
    until you double-click into it. Nothing is linked back to All-Well — the
    deck is a normal `.pptx` that opens anywhere, and no add-in is needed.

  - **An Image Table grid** is neither of those, and gets its own treatment. A
    grid is a set of photographs, so there is nothing to redraw mark by mark —
    but there is structure worth keeping. Each **field of view arrives as its own
    group**: that field's picture, its identity label as a text box you can
    retype, and its scale bar as a rectangle you can recolor or move. Drag a
    field out on its own, drop the ones you do not want, regroup the rest — all
    on the slide, without coming back here. The row and column labels stay
    outside the fields, so moving a field does not drag its row header along.

    A grid saved before this existed still exports as a picture. Re-save it from
    the Image Table to get the frames.

  Both exports show a progress bar in the status row while they run, naming what
  they are doing — redrawing an older plot, building a slide, writing the file.
  A deck of plots that all need redrawing takes a few seconds each and moves
  between tabs as it goes; that is the repair happening, and the page you were
  on comes back at the end.
- **Every slide puts its plot in the same place.** Two figures drawn at the same
  size arrive on their slides with their plotting areas at the same position and
  the same size, whatever their axis labels, titles and legends measure — so you
  can pull several slides into one and build a composite figure without nudging
  each panel into line by hand. The tick labels and legends around the plotting
  area still take whatever room they need; it is the axes themselves that are
  pinned. The deck sizes that shared position from the plots it contains, so the
  one figure with a legend beside it does not push its legend off the slide.

  Plots saved before this existed do not record where their axes sit, so they
  cannot be lined up with the rest; those slides are fitted to the slide as
  before, and each says so under the figure. Re-save the plot in All-Well to have
  it match. A plot placed as a picture (see below) cannot be aligned either.

  One thing does still pull two plots apart, and it is upstream of the export:
  the Appearance tab's **Layout › Tight** and **Layout › Constrained**
  switches move the plotting area *inside* the figure to fit whatever the labels
  need, so two plots of the same size genuinely end up with plotting areas of
  different sizes and no export can reconcile them. Measured on a pair of plots
  that line up to the pixel with both switches off, turning either on leaves them
  about half an inch apart. Leave both off for figures you intend to tile.
- **A plot saved from one panel stays that panel.** If you saved a single panel
  of a multi-panel figure, the export leaves it as a picture rather than
  redrawing it, because a redraw would give you every panel of that figure under
  the one panel's title. The same applies to any plot saved before this existed
  from a multi-panel tab — the record does not say which it was, so it is left
  alone. Save it again to get an editable version.
- **Older plots are repaired automatically.** A plot saved by an earlier version
  of All-Well is only an image, so the export **redraws it** from the settings the
  card carries and captures it properly — once. From then on that plot exports as
  editable shapes like any other. The export takes a moment longer the first time
  it meets such a plot, and the page you were on is put back afterwards. Those
  slides carry a line saying the figure was redrawn rather than captured when you
  saved it: a redraw uses today's data, so if the CSVs have changed since, the
  figure will reflect that rather than the picture you filed.
- **When a slide still says "placed here as a picture."** An **Image Table** grid
  is assembled from your microscopy images rather than drawn as a chart, so there
  is no chart to redraw; it stays a picture at full quality, with a line under it
  saying so.
- **Very large figures stay editable too.** A per-cell scatter exports as shapes
  like anything else, up to about twenty-five thousand points. Past that the
  export gives up the least it can: the *point cloud* becomes a single image
  while the axes, tick labels, title and legend stay editable, so you can still
  restyle everything anyone restyles. The limit is set by how long the deck takes
  to open — a slide of a hundred thousand separate shapes takes minutes, and a
  quarter of a million will not open at all.
- **A figure can be editable and still be missing a detail.** A **hatch** has no
  PowerPoint equivalent this export can produce, so hatched bars arrive as plain
  outlines. When that or anything like it happens, the slide carries a line under
  the figure naming exactly what could not be redrawn, and the status line
  repeats it. Everything else on that slide is still editable.
- **Optimal use** — capture each figure as you finalize it. Export the gallery as
  one PDF to hand off alongside your analysis, or as a PowerPoint deck when the
  figures still need restyling for a talk or a thesis.

#### Drawing the gallery without opening the app

```bash
python allwell_report.py --dataset /data/plate-01 --output /reports/plate-01
```

draws every saved plot of a dataset from its **current** data — the same as
pressing Restore on each — without opening a window, and writes:

```
/reports/plate-01/
├── figures/01_<title>.png  (+ .svg)   ← one per plot that could be drawn
├── report.pdf                         ← the drawn plots, one per page
└── manifest.json                      ← every saved plot, drawn or not, and why
```

`report.pdf` opens with a cover that says where the numbers came from:

- **Needs attention** — anything that makes the figures less than they look:
  wells the last run did not finish, error records it left, a missing or
  damaged history, plots that could not be redrawn, and plots saved before the
  dataset last changed.
- **Dataset, Pipeline settings, Last run** — channels, timepoints, fields and
  cell count; the segmentation and correction settings the run used; when and
  where it ran and how many wells came out complete.
- **Analysis state** — when the gates, groups, QC thresholds and other analysis
  settings were last changed.
- **History** — every run, edit, reset, copy, repair and earlier report recorded
  in the dataset's `provenance.jsonl`, newest first.

Because each plot is redrawn from the dataset **as it is now**, a plot saved
before a re-run or a gate change carries a line under its title naming what
changed since it was saved — so a figure that no longer matches the one you
saved says so. `manifest.json` carries the same information under `cover`.

A plot that cannot be redrawn — an Image Table grid, or one panel of a
multi-panel figure — is listed in `manifest.json` (and on the cover) with the
reason rather than left out, and one drawn from fewer wells than it names (a plot copied from
another plate, say) carries a note naming them. The command's exit code says how it went: `0` everything drawn, `3`
some drawn (the manifest names the rest), `1` nothing drawn, `2` the folder is
not a dataset (or this build has no Saved Plots), `4` the dataset has no saved
plots. The dataset itself is not changed; the run is noted in its history
(`provenance.jsonl`). In the packaged app, run the app's executable with
`--run-report` as its first argument, followed by the same flags.

### Batch export

Define one or more groups (replicate sets + solo wells), pick a set of
timepoints, and the Batch Export tab generates one figure + one CSV per
group per timepoint into a folder of your choosing. Useful for paper
figures where every condition needs the same plot at the same time
points. The bar and line batch panels also expose the same
[Fold-change normalization](#fold-change-normalization) dropdowns, with
panel-local state so a batch run isn't tied to whatever the on-screen
plot has set.

Pick the mode from the tabs at the top of the page — *Bar Plots · Line Graphs ·
Response Curves · Scatter Plot (cells) · Scatter Plot (aggregate) · Nanowells*, where every other page's tabs are.
Each mode is called by the Plotting page it exports, in Plotting's order.
The page is titled with the mode (*Batch Export · Bar Plots*); **Sync from app** beside
the title replaces the export groups with the app's replicate sets, and
**Export** starts the run. Below it, the **Groups** card (with **Clear all**,
**Quick setup** and **Add group** in its header) sits beside the **Output** card,
which holds the output and plot settings and, at its foot, what each group will
produce and the run's progress. The groups you build are
**shared by every mode** — define them once and they are there whichever you
export. They describe your plate's conditions, not the shape of
the plot. (Datasets analysed before this carried a separate set per mode; those
are merged on first open, with a group appearing in more than one of them kept
just once.)

**Bar Plots** draws each group's [Bar Plots](#bar-plots) figure. Its **Mean panel
display** chooses how the top panel draws each column — **Bars**, **Beeswarm**,
**Violin** (with its own **Violin smoothing**) or **Histogram** (with its own
**Histogram bins**, 2–200, default 30) — independently of what the tab shows,
and the whole run uses the choice made when it started. A histogram is the
tab's: every column's bars sum to 1, on one set of bins and one width scale per
figure, log-spaced when the run's Value row sets a log scale (or the plot's
Appearance tab does).

**Response Curves** exports the [Response Curves](#response-curves) figure one group at
a time: a curve per timepoint (and per series value, if you pick a series
variable) plotted against a Number sample variable, with the same fit models the
tab offers. The panel carries its own Channel and Property — including *Fraction
above threshold* — x variable, series split, x scale, fit model with optional
pinned top and bottom, and timepoint selection, so a batch run is not tied to
what the tab is currently showing. Its CSV holds the drawn points, **a row for
every member that could not be placed** with the reason it was left out, and a
row per curve's fit — including a fit that was refused, carrying the reason.
A group with no placeable points writes nothing at all rather than an empty
figure and an empty file.

**Nanowells** (on a dataset with nanowell tables) exports the
[Nanowells](#nanowells) page's figures one group at a time. Choose the **View**
(Distribution, Array map, Trajectories or Position), tick the **Metrics**, and
set **Along x**, **Baseline** (Earliest, First measurable or one of the dataset's
timepoints), **Timepoint** (Latest, Earliest or one of the
dataset's), **Fixed cohort**, **Moving average** (with **Trailing** or **Centred**) and **Baseline average** as
on the page — each greyed where it does not reach the view; the summary CSV's `moving_average` column gives the
window each row used, its `moving_average_window` column whether it was trailing or centred, and its
`baseline_moving_average` column the baseline's window (empty where none was used: the moving average off, a
metric that is not a fold change, or the *Earliest* baseline). **Responding above** asks for a number for each ticked metric,
filled in from the page's where you set one there, and the run will not start
while any is empty. **Subset** — *Use the page's subset*, ticked by default, draws
with the Nanowells page's Subset, named beside the box each time the panel opens (build or
change it on the page); unticked, every nanowell is used. The figures and the summary CSV
are of the nanowells it keeps, and the CSV names the subset in its `subset` column. Each group writes one figure per metric, drawn exactly as the
page draws it (the Array map — the page's Array view as *Show as → Array map* draws it, with no image —
shows one well, so it writes one figure per well),
and one summary CSV: for each metric, well and timepoint the median, quartiles,
the fraction responding above that metric's number (and the number itself),
the fraction occupied, the nanowells used, and those excluded by reason. A metric
drawn as Cell count because the channel has no site intensities carries no
fraction responding, since its number was set for the other metric. A group's replicate sets are drawn as sets and its single wells on their
own, as on the page. A well excluded on the Nanowells page with **Exclude** is still drawn when its group holds
it: that exclusion is the page's own, so take the well out of the group to leave it out of the export. A well of
the group with no nanowell table is named on the figure and gets its own row in the CSV; a group with none at all is skipped and
the run says so. Saved Plots records made by this mode restore the Nanowells page
to the figure's view and metric.

Fold change is a setting the Response panel does not carry: response
curves normalise through the shared fold-change setting on the plotting band,
the same one the tabs use, so set it there. Line Graphs, Bar Plots and Scatter Plot keep their own; Nanowells measures a
fold change against the baseline chosen on its panel.

Groups are built on a **plate map**, the same plate control used everywhere else
in the app rather than a separate grid of squares. Left-drag across it to add
wells to the selected group, or drag across wells the group already has to
remove them — the direction is decided by the well you start on, so one sweep
adds or removes throughout instead of flipping each well under the cursor.
Wells belonging to a **sample definition** are added and removed as that whole
sample, not one well at a time — touch any well of it and the condition joins
the group; touch it again and the condition leaves. A well no sample claims
joins on its own. Each group has its own color and a well takes the color of
the group that owns it; the wells of the group you are **currently editing** also carry an accent
ring, so "which group is this well in" and "which group am I editing" stay
readable at the same time. Wells the dataset doesn't have are drawn as empty
sockets and ignore the drag.

Groups can also be built **by sample variable** — what the
[Variables](#variables) tab says the wells *are*, rather than where they
sit. The **Select by variable:** row above the plate takes a variable and one
of its values; **Add wells** puts every loaded well holding that value into the
selected group (or into a new group, if none is selected), and **Remove wells**
takes them out. Pick *(not set)* to find the wells never given a value. A new
group filled this way is named after the value — `HeLa`, then `HeLa + U2OS` if
you add a second — and keeps that name when you later drag wells on or off;
renaming it yourself replaces it for good. **Quick Setup → One group per value
of…** replaces every group with one per value of the chosen variable, named by
the value (with its unit) and in the variable's own value order, after asking
first if you already have groups; a value no well holds makes no group. Either
way the selection is taken **when you make it**: the groups hold wells and
samples exactly as hand-built ones do, and do not follow later edits to the
variables. On a plate with no variables the row says where to define them.

A sample definition whose wells all hold the value joins as a whole sample, as
on the plate. One whose wells hold *different* values is not pulled in whole —
that would export wells under a value they do not hold — so only its matching
wells join, as single wells, and a warning line under the row names the
sample that was split and the wells that joined. Removing a value keeps a
sample that also holds other values and says so; use its − button on the group
card to remove it. Wells with no value for the variable are listed after a
Quick Setup rather than left out silently.

Batch figures are drawn through the **same renderers as the on-screen plots**, so
a group's figure matches what the plotting tab shows for that selection: each
group is drawn in its own **distinct color**, **solo wells are labelled by their
sample name** (their Well Label) rather than the raw well token, and line-graph
batch panels carry the **timepoint ticks and x-axis label on every time panel**.
Building a batch no longer writes to the dataset on every click — the panel edits
are held and saved once.

#### Fixing the axes, and choosing which panels to draw

OUTPUT SETTINGS carries an **AXES** block. The top row is the shared X min, max
and scale; below it, one row per panel the mode draws — Line has four (Value,
Fraction above cutoff, N above cutoff, CDF), Bar has three, and Scatter and
Response have one — each with its own Y min, Y max and Y scale. The columns are
headed `min`, `max` and `scale`, so a row still reads as a range once its
placeholder text is replaced by your numbers.

Every field is optional, and **blank means the figure keeps whatever the Export
Style sidebar gives it** — usually an autoscaled bound, but if you have set a
hard limit in that sidebar, that limit. It is not the same promise as "auto",
which is what this hint used to say: leaving the fields empty is *not* a way to
get an autoscaled figure out of a sidebar that holds a fixed range. A value
that will not read as a number is treated as blank rather than kept from a
previous edit, so a mistyped `1OO` falls through instead of quietly capping
your axis at 100.

Two ranges cannot be drawn, and the run is refused rather than written: a `min`
at or above its `max` (the columns say which is which, so this is a typo, and
matplotlib answers an equal pair by inventing a range of its own), and a **Log**
scale bounded at or below zero (log has no position for zero, so matplotlib
would drop the bound and autoscale). The dialog names every row it found, so
two mistyped rows are fixed in one pass.

Not every mode offers every column. The Bar modes have **no X row at all**:
their x is one position per group member, so a numeric bound there is not a
zoom, it is three bars crushed into the left of the frame. The Scatter modes
have **no scale column**: their own `X log` / `Y log` checkboxes apply
`log10(v + 1)`, chosen so cells at zero stay on the figure, and a second
control doing a plain log would silently override the one that is not lossy.
On the Scatter and Response modes the AXES block sits *below* the rows that
choose what the axes are, because a range on an axis you have not picked yet is
a question in the wrong order.

The scale has three settings, not two. **Auto** leaves the figure to decide,
which for a Response dose axis means the logarithmic scale it derives from the
doses themselves; **Linear** and **Log** override it. Auto is not the same as
Linear, which is why a plate you have never touched the control on keeps the
axis the tab would have drawn.

On the stacked modes each panel's checkbox decides whether it is **drawn at
all**. Untick Fraction and CDF on a Line export and every group comes out as a
two-panel figure, shorter to match, rather than a four-panel one with two empty
frames. Untick everything and the run is refused — a figure with no panels is a
blank page.

A note on the Y rows: each panel plots a different quantity, so they take
different ranges. One Y range across a mean, a fraction and a count would be
meaningless on two of the three, which is why there is a row each rather than
one for the figure.

The X row is shared because the time panels of a stack share their x axis — but
it does **not** reach the Line mode's CDF, whose x is intensity rather than
time. Setting X to 0–48 hours leaves the CDF autoscaled rather than clipping it
to intensity 0–48.

#### Writing the raw rows behind each figure

**Also write: Raw per-cell CSV** puts the same file the plot tabs' *Save cell
data…* produces beside each group's figure — one row per cell the figure was
computed from, carrying the `#` scope block that names what produced it and the
marker columns saying which cells the figure actually counted. It is the file
to reach for when you want to re-derive a fraction, or check what a bar is a
mean of.

Off by default, and worth leaving off unless you want it: it is one row per
cell per well rather than one per group, so it can be orders of magnitude
larger than the summary CSV every run already writes. That summary CSV is
unaffected either way — this is an extra file, not a replacement.

If a group's rows cannot be written, the figure and the summary CSV are still
written and the run's status line says which of the four reasons it was: no
loaded wells, none of their rows readable, a tab that declines to describe its
population before a first draw, or cell gating still recomputing (the file
would otherwise mix two gating states, which is the same refusal *Save cell
data…* makes). Losing the
files you asked for to a problem with one you merely also ticked would be the
wrong trade.

#### Choosing where a run's figures go

The first row of OUTPUT SETTINGS is **Write to:**, and it is the first question
because everything under it is a consequence of the answer:

```
Write to:  [x] Image files   [x] PowerPoint deck   [x] Saved Plots gallery
```

Tick any combination. None of the three is privileged and none needs the
others — a deck built from a run that wrote no image files holds exactly the
same figures, because each destination renders its own copy from the figure in
memory rather than from a file on disk.

- **Image files** — one figure per export group in the folder below, in the
  chosen format, with the summary CSV of its plotted numbers beside it.
- **PowerPoint deck** — one deck in that same folder, a slide per group, each
  figure as editable shapes rather than a picture.
- **Saved Plots gallery** — a record per figure inside All-Well. Not a file:
  it stays with the dataset, so a gallery-only run writes nothing to disk at
  all and does not even create the output folder.

The row is locked while an export is running, and the destinations a run
started with are the ones it finishes with — a click mid-run changes the next
run, never this one.

**Folder:** and **Format:** grey out when nothing needs them. Format describes
the image files alone; the folder is wanted by the image files and by the deck,
but not by the gallery. Untick all three and the run is refused — it would
produce nothing.

**The summary CSVs follow the image files**, because they are files in that
same folder. A deck-only or gallery-only run therefore saves no numbers, only
pictures. That is a real trade and it is stated in as many words in the block
above the progress line before you start, because afterwards it is an absence, and
an absence is the thing nobody notices. If you want both the deck and the
numbers, tick *Image files* as well.

**Saved Plots gallery** files every exported figure in the [gallery](#saved-plots), with
the export group's own settings, so you can browse, rename and reorder them,
restore one onto its plotting tab, and include them in the gallery's PDF report.
Restoring one re-applies the group it was exported for — its members, its
channel, its column — and puts you on the tab the figure came from. It does not
re-apply Batch Export's own layout options (bars, beeswarm, violin or histogram, one figure per
timepoint or one spanning them, the scatter facet mode), which live on the panel
rather than in the saved view, so the restored figure can be laid out
differently from the file that was exported; the gallery entry says so, and so
does the status line when you restore it.

**PowerPoint deck** writes one deck into the output folder — `batch_export_line.pptx`,
`batch_export_bar.pptx`, and so on, one per mode so exporting two modes into one
folder leaves you two decks — with a slide per group. Each figure arrives as
**editable PowerPoint shapes** rather than a picture, exactly as in the
gallery's own [PowerPoint export](#saved-plots): a bar is a rectangle you can
recolor, an axis label a text box you can retype. A figure whose vector capture
fails is placed as a picture and its slide says so.

Both are produced **only if the whole run succeeds**. A run that
fails partway leaves your previous export untouched, and it leaves nothing in
the gallery and no deck either — so what you find in the folder, in the gallery
and in the deck always describes the same run. The status line at the end names
what they produced, and separately anything they could not: a figure that could
not be captured, one the gallery would not accept (a read-only or full dataset
folder), one filed without its settings so Restore will not reproduce it, and
how many reached the deck as a picture rather than as shapes.

One thing it will also tell you: if you export the same mode into a folder
again **without** ticking PowerPoint, the deck from your earlier run is still
sitting there under the same name, now describing different figures. All-Well
says so rather than deleting it — the decks are named per mode, not per run, so
this is the one leftover you cannot spot from a file name.

#### Reading what a run will produce, before running it

At the foot of the Output card, **Each export group produces:** lists what one group's
share of the run will be. It is written from the controls as they stand, not
from a fixed description of the mode, so it changes as you work: untick two
panels and it says "3 of 4 panels" and names them; tick **Raw per-cell CSV** and
the extra file appears in the list with a note that it is typically far larger
than the summary CSV; tick the deck or the gallery and a closing line
names them, using the verb that says where each one lands — the run *writes* a
deck into the folder, and *files* a record per figure. Untick **Image files**
and the per-group bullets are replaced by the one line that matters then: no
images, no CSVs, and the numbers behind each figure not saved anywhere. On the
Bar and Scatter modes it also tracks
the toggle that decides how many figures a group gets, so "One figure per
selected timepoint" becomes "One figure spanning every selected timepoint" when
you turn the spanning toggle on.

It is worth reading before a long run for exactly the reason it is derived: a
folder that comes out with three times as many files as expected, or without
the one file you were after, is usually a control that was left where the
previous run put it.

### Starting over

Two commands under **Dataset tools** — the last group of the dataset menu at the
head of the left panel — discard saved state, and they divide it between them.
Neither ever touches your image or CSV files.

**Reset view** returns the window to how a freshly-opened
dataset looks, in one step: selected wells and group visibility, fold-change
scopes, per-tab controls, plot and figure preferences, draw order, the heatmap
arrangement, the Multivariate configuration, and the Image Table grid. Nothing it
clears is a decision about your samples, so it asks once and clears the lot.

**Reset analysis** discards decisions, and asks which ones. It
opens a checklist — everything ticked by default — and clears only what you
leave ticked, then reloads the dataset:

| Item | What you lose |
|---|---|
| **Sample definitions** | Well labels, groups, notes, saved selections. |
| **Gating** | FluorGating floors, ThreshFracOn cutoffs, drawn scatter gates, and the QC debris gate — the last returning to the settings the pipeline run itself used, not to no gate at all. |
| **Curation** | The crop region, every manual include/exclude on individual cells, and every field excluded or finding accepted in QC Triage. |
| **Ratio metrics** | Every ratio channel you defined. |
| **smFISH thresholds** | The saved per-channel thresholds. |
| **Batch Export groups** | The export groups on each Batch Export panel. |

Each item is cleared everywhere it is stored — some of this state lives in
`persistence.json`, some in `pipeline_info.json` beside your data, and manual
curation in its own `cell_overrides.json` — so a reload cannot bring back
something you asked to discard. If one item fails (an unreadable file, say), the
others still run and the status line names the one that did not.

Smaller resets stay next to the thing they affect: **Clear all groups** on
Home → Sample Map → Replicates, and **Reset crop + curation** in the Segmentation
tab's Edit menu, which is the same action as the Curation checkbox above.

### Freeing disk space

The **storage** button (the hard-drive icon, to the left of Help, in every mode)
shows how much room the app's own files take and clears them. Everything the
app keeps on this computer outside your dataset folders is in one folder — its
logs and caches, an Analyze run's scratch, the CZI scan cache, and your
settings, remote hosts, job queue and suspended runs:

- **Windows:** `%LOCALAPPDATA%\allwell` — usually
  `C:\Users\<you>\AppData\Local\allwell`.
- **macOS and Linux:** `~/.allwell`. It is hidden (it starts with a dot); in
  Finder use **Go → Go to Folder…** and type `~/.allwell`, or press ⌘⇧. to show
  hidden files. **Open folder** in the dialog takes you there either way.

Earlier versions spread these over several places (`~/.config/allwell`,
`~/.cache/allwell`, `%APPDATA%\allwell`, and the system's own settings store).
The first time this version starts, your settings, remote hosts, queued jobs
and suspended runs are moved into the folder above; the old scan cache is not
moved — it rebuilds as you open plates — and the dialog offers it for deletion.
Nothing changes on a remote host: a run there keeps its scratch in
`~/.allwell/scratch` (or the host's *Remote scratch dir*) and its scan cache in
`~/.cache/allwell`, as before.

The dialog lists what can go, each with its size, and clears what you tick:

- **Font cache** — the list of the app's fonts, rebuilt the next time it starts.
- **Temporary working files** — folders the app makes while it works (the cells
  behind a large Scatter or Distribution view, a Batch Export that writes no
  files) that a crash or a forced quit left behind. Any still in use is skipped.
- **Old logs** — the crash logs kept from earlier launches and the logs of
  finished remote setups. This launch's own log is kept, and so is the log of a
  remote setup that may still be running (the newest one, and any written to in
  the last three hours).
- **App files in other places** — earlier versions kept their logs and font
  cache in `~/.cache/allwell`, a copy run from source kept its font cache in
  the checkout's `.mplcache`, and temporary folders went to the system temp
  folder. On Windows, an older version also kept Analyze's scratch in
  `C:\Users\<you>\.allwell\scratch`; it is listed here too, unless the
  *Scratch folder* field points at it. Nothing reads them any more.
- **Analyze run scratch** — unticked to begin with, and marked with a warning.
  The intermediate images and per-field checkpoints Analyze runs keep in the
  `scratch` folder inside the folder above. It can grow to many gigabytes. A
  suspended or interrupted run resumes from these files, so clearing them makes
  that run reprocess those wells from the beginning; results already in your
  output folders are not affected. Clear asks you to confirm first (Cancel is
  the default), and refuses while an Analyze run is going. Anything written to
  in the last hour is skipped, and a *Scratch folder* you chose yourself in
  the Analyze form is never touched.
- **Row cache of the open dataset** — unticked to begin with. Fast copies of the
  dataset's CSVs, kept in `.aw_parquet` folders beside them (or in the app's
  folder, for a dataset on a drive All-Well cannot write to). Clearing it frees
  that space but makes the next open of the dataset slower while the copies are
  rebuilt.
- **Fast copies of datasets on read-only drives** — unticked to begin with. The
  same copies for every dataset that was opened from a drive All-Well cannot
  write to, kept in the app's folder. Each is rebuilt the next time its dataset
  is opened, which is then slower.

A file something is still holding open (on Windows, often an antivirus scan)
is left in place, and the dialog says how many and which; close what holds it,
or restart the app, and clear again. The total it reports counts only what was
actually removed. What is in use is checked again at the moment you press
Clear, so leaving the dialog open while you work is safe; if you open another
dataset meanwhile, Clear updates the list for it instead and asks you to press
Clear again. A shortcut or link inside these folders is removed as a link —
whatever it points to is never touched.

On Linux, if your home folder is shared between several machines, a temporary
folder made by the app on another machine is never cleared from this one.

The dialog never touches your images, CSVs or analysis, your settings, remote
hosts, queued jobs or suspended runs, or an Analyze run's own files. A run's
scratch folder is the `scratch` folder inside the app's folder above (or the
*Scratch folder* you set), and the CZI scan cache is its `czi-scans` folder; both
belong to runs — a suspended run resumes from what is in its scratch — and are
not offered. To reclaim scratch space, delete the `scratch` folder by hand while
no run is going or suspended.

### Copying analysis from another dataset

The **copy** button beside the trash can copies what you decided about one
plate onto the plate that is open — useful when the next plate in a series has
the same layout and the same gates. It opens a menu:

- **Copy analysis from another dataset…** — pick the other dataset's folder.
- **Copy analysis from a recipe file…** — pick a recipe file saved earlier.
- **Save this dataset's analysis as a recipe file…** — write the open
  dataset's analysis to one file (`<name>.allwell-recipe.json`) you can keep,
  share, and apply to other plates without the dataset it came from.

Whichever source you pick, before anything is written a checklist shows each
item and how well it fits this plate:

| Item | What is copied |
|---|---|
| **Sample variables** | The plate's variables and every well's values. |
| **Sample definitions** | Well labels, groups, notes, saved selections. |
| **Gating** | FluorGating floors, ThreshFracOn cutoffs, scatter gates, and the QC debris gate. |
| **Ratio metrics** | Every ratio channel. |
| **Batch Export groups** | The export groups on each Batch Export panel. |
| **Saved plots** | Added beside this dataset's own plots, never in place of them. |

Under each item a sentence says whether it **copies cleanly**, or copies but
names wells this plate does not have, uses channels this plate was not imaged
with, or replaces values this plate already has (the run's own automatic
thresholds, usually). An item the other dataset has nothing for, or whose file
could not be read, is shown greyed out with the reason. Nothing is changed until
you press **Copy**; then the dataset reloads, and the status line names
anything that did not copy.

Two things are never copied: **curation** (the crop, per-cell includes and
excludes, and fields excluded in QC Triage all point at particular cells and
fields of the other plate) and **smFISH thresholds** (each one belongs to the
spot counts already written into that plate's CSVs).

**Copied saved plots are not drawn yet.** Their picture would show the other
plate's data, so they arrive without one, marked *Copied from … and not yet
drawn on this dataset* on the gallery card, in the Home strip, and in the PDF
and PowerPoint exports. **Restore** replays a copied plot's settings on this
plate's data; if they name wells this plate does not have, the plot is drawn
from the wells that are here and the status line names the ones left out.

A recipe file holds the same items a dataset does and is checked the same way.
A file that is not an All-Well recipe, or was saved by a newer version, is
refused with the reason; a dataset whose files cannot be read is not saved as a
recipe, because the file would claim it had nothing to copy.

Every copy is recorded in the dataset's history (`provenance.jsonl`).

---

## Datasets mode — dataset-level tools

Switch to **Datasets** with the title-bar segmented control (the third segment,
beside Review and Analyze). Unlike Review there is no plate/well picker — the left
sidebar is just a list of dataset-level tools, grouped under **Combine**
(Concatenate, Merge Plates, Subset / Split), **Convert** (OME-TIFF, CZI, ND2, Zip
Loose Folder) and **Maintain** (Validate & Repair, Watch Folder, Automation).

Every tool's page reads the same way: its title and a line saying what it does
(where there is more to say — the edge cases, what Pause and Stop do — press
**More about this page ▸** under it), then cards — **Folders** first, then what the tool does with them — and at the
foot the reason it cannot run yet (when it cannot), **Add to queue** and the
tool's own action, last. The tool's action is the blue button; until it can run
it is grey with a blue edge, so you can tell it from the buttons beside it.

**Your exclusions travel with the data.** Subset, Merge Plates and Concatenate
carry what decides which cells count: cells you excluded by hand, your QC limits
(Home ▸ Cell Gating), the crop region, and fields you excluded during QC triage —
renamed along with the wells and timepoints they belong to. A merged plate can
hold only one set of QC limits and one crop, so it takes the first dataset's,
and the run log says by name when the second dataset's were different, so you
can check them before comparing the plates. Anything that could not be carried
(an unreadable settings file, an exclusion of a well or timepoint the tool did
not keep) is counted in the log.

### Convert OME-TIFF

Turns a single packed OME-TIFF (one file holding every well, channel, Z-plane and
timepoint of a plate scan) into an ordinary dataset folder of per-well images —
the layout Analyze processes. Do this first, then open the result in Analyze.

A multi-file OME-TIFF set (such as `tubhiswt_C0_TP0.ome.tif` to `tubhiswt_C1_TP42.ome.tif`, whose files
point at each other) is converted by picking **one** of its files, with every file beside it: All-Well reads the whole set
through that one file as a single packed image. Such an image's time axis is a frame sequence, so set **FOVs per well**
and **Frame order** (step 3) or its timepoints become fields.

1. **OME-TIFF source** — pick the `.ome.tif` file. All-Well reads its metadata
   immediately and suggests a **Destination folder** (`<name>_dataset` beside the
   file); change it if you like. The converted wells go into an `in/` folder
   *inside* the destination, so a destination itself named `in` is refused —
   choose the folder above it (the same holds on every Datasets tool). The readout then shows the file's **target** —
   how many stage positions (or, for a single packed image, frames) it holds, and
   once you set FOVs per well, the well count that implies (positions ÷ FOVs). Use
   it to guide how many wells to place before you touch the grid or the plate.
2. **Which wells did you image?** — this group has one job: produce the order in
   which the stage visited the wells. **Well grid (rows × cols)** is the block you
   imaged (e.g. `2 × 3`), **Origin** is its top-left well (default `A01`),
   **Sweep** is the axis the stage swept along (by row or by column), and
   **Snake** is what it did at the end of each line. Ticked, alternate lines run
   backwards — the stage never travels back across the plate empty. Unticked,
   every line runs the same way (a raster), the stage flying back to the near
   edge between them. Get this wrong and every second line is labelled
   *backwards* while the well count stays right, so it is worth a glance at the
   plate below, which shows the resulting path live.
3. **How was each well sampled?** — **FOVs per well** is the fields-of-view per
   well; leave it blank to derive it, or enter a value and the converter refuses
   to run if it doesn't match the file. **Frame order** appears here for a
   single-image file (step 6).
4. **Acquisition path** — the plate mockup below the settings shows how stage
   positions map onto the plate: each visited well is numbered in visit order and
   a subtle arrow traces the sequence across the plate. Entering a grid seeds this
   with that path automatically, so for a normal rectangular scan you
   only need to glance at it to confirm the labelling. If your scan **isn't**
   rectangular — an L-shape, a plate with rows left out, a scattered subset — the
   converter reads it straight from the stage coordinates and fills the plate in
   for you, describing it as e.g. *5 wells in a 3×3 block*; the wells you never
   imaged stay empty and no archive is written for them. Skipping whole rows or columns is
   read correctly as long as some part of the scan visits two neighbouring wells
   — if *every* step skips (say rows A, C and E in one column, and nothing
   else), the file gives no way to tell that from three wells side by side, so
   check the plate and correct it by clicking if needed — unless the file
   records the *unit* of its stage coordinates, which most do. Then the spacing
   is known in millimetres rather than only relative to itself, any selection of
   wells maps exactly however scattered it is, and a plate-referenced file fills
   in the starting well as well as the shape. Rows and columns have
   to be on the same spacing, as they are on any standard plate; if they are
   not, the converter says so rather than guessing a grid. To define a visit order
   by hand instead, or to correct one, click
   the wells directly, in the order the stage visited them: the first click is
   position 1, the next is position 2, and so on. Clicking a numbered well removes
   it and the rest renumber.

   **The two are alternatives, not layers.** Your first click takes the path over
   from the grid — the wells the grid was showing are dropped, so position 1 is
   the well you clicked and nothing you did not choose is in the order. The grid,
   origin and serpentine boxes then grey out, with a note saying so, because a
   hand-drawn path is what will be used and those three no longer reach the
   conversion. **Generate path from grid** refills the plate with the serpentine
   of the current grid as an editable starting point; **Clear path** empties it,
   hands the three boxes back, and returns to the live grid preview.
5. **Workers** — beside the **Convert** button, since it changes only how fast the
   run goes and nothing about what comes out. How many wells to convert in
   parallel (blank = auto, capped at the number of wells). Lower it if converting
   to a single spinning disk feels slower rather than faster.
6. **Keep every nth timepoint** — blank converts the whole timelapse. Set it
   to 3 and the run converts the first timepoint and then every third one after
   it, for taking a densely-sampled acquisition into a dataset at a coarser
   time resolution without re-exporting it. The kept timepoints keep their own
   names, so every third point of a four-hourly run is `0h`, `12h`, `24h`,
   `36h` — the real elapsed hours of the images kept, never renumbered. The
   first timepoint is always kept, since on a treatment timecourse that is the
   reading everything else is measured against. The readout states both counts,
   *"4 of 12 timepoint(s) (0h, 12h, 24h, 36h)"*, because a dataset converted
   this way otherwise looks exactly like a plate that was only imaged four
   times. The same control, with the same behaviour, is on the Convert CZI page.

   **Timepoints**, beside it, picks which of the file's timepoints to convert
   — a menu of every timepoint by the name it will be written under, all
   ticked to begin with. The stride then thins the ticked set. It behaves
   exactly as it does on the [Convert CZI](#convert-czi) page, including that
   a top-up into an existing dataset must tick the same timepoints. On a
   single-image file the list follows the frame order, so it appears once
   the grid and frame order resolve a split.
7. **Frame order** — *shown only for a single-image file that packs every
   position into its T axis*. Because an OME image has no position dimension, the
   positions live in the T axis, possibly interleaved with real timepoints. Say
   how the frames are ordered: **Single timepoint** (every frame is a distinct
   position), **Positions within timepoint** (all positions, then the set repeats
   next timepoint), or **Timepoints within position**. Positions come from your
   grid × FOVs; timepoints are then `frames ÷ positions`.
8. **Channel roles** — one row per channel read from the OME metadata, each with a
   role: **Nuclear / segmentation**, **Fluorescent**, **Phase / brightfield**, or
   **Skip**. The roles are seeded from the channel names: a `DAPI` / `Hoechst`-type
   stain is guessed as the nuclear/segmentation channel, or failing that a
   `NIR` / `RFP` channel (the usual far-red segmentation markers), with the rest
   fluorescent; change any of them. A channel whose name reads as brightfield
   (`DIC`, `BF`, `Phase`, `Trans`) is never guessed as the segmentation channel
   unless there is nothing else to segment. This is only a convenience: the channel names are always written into the
   output filenames regardless, but the roles you set here **pre-fill Analyze's
   channel-token fields** when you open the dataset there, so you don't retype them.


**Z stacks.** When the source holds a stack, a **Z stacks** row appears among the conversion options (a source of one
plane has no such row). **Keep all planes**, the default, stores every plane of each image as one multi-page file
inside the well's archive, so Analyze can choose how to combine them; the readout says what that costs before you
press Convert, for example `11 Z-planes, kept · about 11× the size`; with *Keep every nth Z-plane* or a pick of Z-planes it also says how many are kept and how far apart they then sit (`11 Z-planes, every 2nd kept (6) · about 6× the size · planes 1 µm apart`), or that the source states no Z step. **Max projection only** stores one
maximum-intensity image per stack, reads `11 Z-planes, max projection`, and cannot be undone: the other planes are
not kept. The choice travels with a job you add to the queue and with a saved recipe.

Two more rows appear with it. **Keep every nth Z-plane** keeps the first plane and every nth plane after it (leave it
blank to keep every plane; `2` keeps planes 1, 3, 5 and so on). **Z-planes** lists the source's planes by the
number they were acquired at, all ticked; untick the ones you do not want. A pick and a stride together keep every
nth of the ticked planes, counting from the first ticked one. Ticking none is refused. A kept plane keeps its original
number, so the second of a stride of 2 over planes 1 to 11 is still plane 3, never renumbered; the dataset's
acquisition record states which planes were kept and, only when the kept planes are evenly spaced, the Z step between
them. Both rows stay available under **Max projection only**, where they choose which planes are projected. A plane
that only some channels hold is marked `(not in every channel)`, and a plane restored from a queued job that the
source does not hold is marked `(not in this source)` and refused until you untick it. Both travel with a queued job.

The readout shows how the file splits into wells × FOVs × timepoints and lists the
channel names (a Z stack is kept whole unless you choose **Max projection only**; labels stay within
the 96-well plate `A01`–`H12`). It names the **wells at both ends of the order**
and says which input produced them — `4 well(s) C03→D03 (clicked path)` — so you
can see at a glance that the run starts where you meant it to, which a count on
its own cannot tell you. A line below it in red says why **Convert** is unavailable:
a grid that doesn't divide into the file's positions, a box that isn't a whole
number (FOVs per well, Workers and the grid all say so rather than quietly
treating a typo as "auto"), or a destination folder that already holds a
converted plate. Press **Convert** — the acquisition plate above
becomes the progress view: each well fills clockwise as its images are written,
the same dial every other plate map in the app uses, and the plate locks against
clicks until the run finishes so the order being converted can't be edited
under it. A progress bar for the run as a whole appears below (Cancel stops it
cleanly), and when the run ends a line under that bar says how it went — a green
summary, or the reason in red if it failed or was cancelled. You never have to
open **Show raw log** to find out whether it worked. The output is one
per-well `<WELL>.zip` in `<destination>/in/`, the layout Analyze reads directly
(no regrouping step).

**Converting only part of a plate.** Click wells on the plate to convert just
those; leave nothing selected and the whole plate is converted, which is the
default. The wells offered are the ones this file actually holds, so a
selection can never name a well that is not there.

The readout says both numbers — *"2 of 3 well(s), selected"* — and so does the
run log, because a dataset converted this way otherwise looks exactly like a
plate that only ever had that many wells.

**You can convert the rest later into the same folder.** Point the same source
at the same destination with the same settings, pick the wells you skipped,
and they are added alongside the ones already there. Change anything that
decides which image becomes which well — the well source, the grid, the
experiment name, the timepoint stride — and it is refused instead, the same
way a resume is, because the two runs would write files with the same names
from different images. A folder holding a plate this converter did not write
is refused as before.

The selection is locked while a conversion is running.

**If a conversion is interrupted, running it again finishes it.** Each well is
written in one piece, so whatever was completed before the interruption is
already correct on disk. Point the same source at the same destination with the
same settings and the readout says *"Resuming an interrupted run: 12 well(s) are
already converted and will be kept"*; only the missing wells are converted, and
the summary at the end says how many were kept. Change anything that alters
which stage position becomes which well — the grid, origin, serpentine
direction, FOVs per well, the timepoint stride, the clicked path, or the source
file — and it is
refused instead, because the two runs would produce files with the same names
from different images. Empty the folder and start again in that case. Then **Open dataset in Analyze** — the Segmentation /
fluorescent channel tokens arrive pre-filled from the channel roles you set (step
8; adjust if needed), so you can run straight away. Because the wells now exist on
disk, background-well and control-well options work normally.

**The file is checked as soon as you pick it**, and a file that can't be
converted honestly is refused there rather than part-way through a run. The check
reads metadata only — no images — so it costs nothing however large the plate is.
What it catches, and what each one means:

- **"has no readable OME metadata"** — the file is named `.ome.tif` but its OME
  block can't be read. A copy or download that stopped part-way does this: what
  is left is still a valid TIFF, so it opens without complaint and reads as a
  small fraction of the plate. Check its size against the original and copy it
  again. (A plain `.tif` image stack is fine and is not caught by this.)
- **"carries OME metadata that does not describe its pages"** — the OME block is
  there but doesn't match the images, so which channel and timepoint each plane
  belongs to is a guess. Re-export from the acquisition software.
- **"declares SizeT=… but the image series it produced holds …"** — the header
  and the pages disagree about how many frames there are.
- **"is incomplete: … carry no image data"** — the metadata declares planes the
  file has nothing behind, which would land in the dataset as solid black images
  indistinguishable from real ones. The message names the likely cause, and the
  three need different fixes: **companion files** listed but not in the same
  folder (put them back beside the source), an **acquisition stopped early** (the
  planned dimensions are in the header — re-export with the dimensions it really
  holds), or a **broken index map**, where the message says "No image data is
  missing" — every image is in the file and only the metadata is wrong, so
  re-export or repair the metadata rather than re-running the plate.
- **"has 2 channels whose names all reduce to the filename token …"** — two
  channels (or two timepoints) whose names differ only by spacing or punctuation,
  such as `488 nm` and `488nm`, or `GFP-1` and `GFP_1`. Converted images are
  named from those labels with everything but letters and digits stripped, so
  both channels would be written to the same filename inside a well's archive and
  only one of them would be readable afterwards — while the conversion reported
  writing both. Rename the channels in the acquisition software so they differ by
  more than punctuation, and export again.

**Timepoints are named from the times the file records.** Where an OME-TIFF
carries a `DeltaT` for each frame, the converted filenames use it — `0h`, `1h`,
`24h` — whatever unit the file states them in (milliseconds, seconds, minutes,
hours or days). If the file states a unit All-Well does not recognise — or
records times that would give two timepoints the same name — the timepoints are
named by position instead (`t0`, `t1`, …): the order is still right and nothing
claims an elapsed time the converter could not work out. When that happens the
page says so in the line under the settings, before you run, rather than leaving
it to the log afterwards.

**A run that kept one interval is named at that interval.** An acquisition set
to four hours does not produce readings exactly four hours apart — the stage
takes as long as it takes — so the raw numbers come out more like 0, 4.00139
and 8.00278 hours, and using them literally would put `4.00139h` in a filename:
true, unhelpful, and different on the next plate of the same experiment.
All-Well measures the gaps, takes the interval the run actually kept, and names
every timepoint at a whole multiple of it. A plate with no single interval — 0,
4, 8 and then an overnight point at 24 — keeps the times it really recorded,
and the page says that is what it did. The Convert CZI page does exactly the
same thing with the times a `.czi` records, so one acquisition exported both
ways converts to the same timepoint names.

All-Well looks for those coordinates in **both** places a file keeps metadata:
the OME block, and the original metadata the microscope wrote, which conversion
tools copy in alongside it. Plenty of files record positions only in the second.

**Not every OME-TIFF carries stage coordinates anywhere.** When yours does not, the page
says so where the suggestion would have been, **and names the metadata the file
does hold** — how large its OME block is, and which of the instrument's own
blocks it carries. Open **Show raw log** for a sample of that metadata's keys.
That sample is what to send if a file you believe records positions still comes
back with none: the keys say whether the coordinates are truly absent or merely
spelled in a way All-Well does not match yet.

The message reads — *"This file records no stage
coordinates, so the well grid cannot be read from it"* — and you enter the grid
and FOVs/well yourself. If what you enter doesn't fit, the refusal now names
the splits the file's frame count *can* take (`14 position(s) × 7 timepoint(s)`,
and so on): a frame count has only so many divisors, and seeing them is usually
enough to recognise your own experiment.

**Most of the form fills itself from the file.** Microscopes record where on the stage
each image was taken, and All-Well reads those coordinates: wells sit 9 mm apart
while the fields of view inside one well are a fraction of a millimetre apart, so
the grid falls out of the spacing. When the file carries them, a line under the
settings reads *"Read from the file: 2×3 wells × 4 FOV(s), snaking by row, 4
timepoint(s), starting at C04"* — and, on a form you have not answered yet, it is
already applied. Between the coordinates and the rest of the metadata that
covers the **well grid**, **FOVs per well**, **serpentine direction**,
**frame order** (how the packed frame sequence splits into positions and
timepoints — read from which coordinates repeat, and how), the **channel names
and roles**, and the **timepoint labels**. A scan that isn't a plain serpentine
is handed over as a clicked path instead, since the grid fields cannot express
one.

**A file of one place over time is read as time.** A single-image file with a T axis
could be a plate scan packed into frames or one position imaged repeatedly, and the
form's defaults read every frame as a field. When the file says which it is, the page
tells you before Convert. It does when every frame carries a stage coordinate and they
all name one place, or when the file records no coordinates and its OME declares a time
lapse (the public `tubhiswt-4D` set is one image of 2 channels, 43 timepoints and 10
planes, and does). The line under the settings then reads *"Read from the file: one
well with one field and 43 timepoint(s) in time order. The file is one image with a T
axis and it records no stage coordinates and declares a time lapse, so its T axis is
read as time rather than as fields."* (for the coordinate case: *"…and all of its 43
stage coordinates name one place…"*). On a form you have not answered it is already
applied: a 1×1 grid, **FOVs/well** 1 and **Frame order** *Timepoints within
position*. **Apply again** restores it after you change those. A file with a T axis
that says neither stays your call: its note adds that if this is one position imaged
over time you should set Frame order to *Timepoints within position* and FOVs/well
to 1. A file with several stage positions is read as a plate scan as before.

The **starting well** usually comes from the file too. Many plate scanners
report positions in the *plate's* own frame — A01 at the origin — so every well
centre is a whole number of well-pitches out and the well is arithmetic: a block
at 27 mm, 18 mm is C04. All-Well believes that only when every well in the scan
lands on its grid position within a third of a pitch and inside the plate;
otherwise the coordinates are in the microscope's own frame, with an arbitrary
zero, and say nothing about the plate. Failing that, acquisition software usually
writes the well into each position's name — `B02`,
`Well B2, Site 1`, `scan_B02_f0` — and when every position parses, All-Well uses
those names directly: the origin is filled in and the whole visit order comes
from the file rather than from a grid. Only when the names say nothing does the
**Origin** box need you.

A suggestion never overwrites an answer you have given. It applies itself while
the form still holds its defaults; edit anything and it stops, leaving
**Apply again** to re-apply on demand.

**And you can always correct the starting well.** When the file supplies the
order itself, the plate fills in but **Origin** stays live — type another well
and the whole order moves there, keeping its shape. That matters because the
starting well is the one thing the coordinates can get wrong in a way only you
can see. Clicking the plate still takes the order over completely, and *then*
the grid controls grey out, because a hand-drawn path replaces them.

**If it says the run does not fit a plate, check the field spacing.** The well
grid is read from the *spacing* of the coordinates — nothing about the shape of a
well is involved — by looking for gaps between wells that are wider than the gaps
between fields inside one. A dense montage leaves no such gap: sixteen fields
spaced a quarter of the well pitch apart tile the well exactly, every step in the
file is identical, and the scan reads as one well per field. When the file
records the unit of its coordinates the converter recovers from that by itself;
when it does not, enter the grid and FOVs per well and the plate map follows what
you typed.

**A batched remote run queues once, not once per batch.** With **Remote batch size** set, the plate is uploaded and processed in slices so the cluster never holds all of it at once. The compute node is now requested a single time and held for the whole run, so on a busy cluster you wait in the queue once instead of once per batch. Two consequences worth knowing: the `--time` in your host's launcher is scaled up automatically (it sized one batch and now covers the plate, plus one batch's worth again for the transfers that happen while the node is held, capped at 24 hours — the log says what it asked for), and a batch that fails no longer ends the run. The remaining batches still process, and the summary names which ones failed so you can re-run just those. **If the node itself goes away part way** — the walltime runs out, the node fails, the cluster cancels the job — the run is reported as failed with that reason (`the allocation ended during batch 3/5 — no more batches will run`), not as stopped: the wells already finished keep downloading, a Job Queue goes on to its next job rather than pausing, and Resume continues from the finished wells. Each batch is handed to the node by one small file; if the host stops answering at that moment the log says it could not confirm the hand-off, and the run goes by what the node itself reports — a batch the node says it started is not given up on. **A batch that runs past its time** — the `--time` your launcher gives one batch — is stopped and the log says `batch N exceeded its time budget`; its finished wells are kept and the remaining batches still run. While a batch is running the log says `batch N still running (Xm)` every five minutes, so a long batch is never mistaken for a connection that has gone quiet. The node waits for each batch's upload for as long as All-Well keeps signalling that it is still there; it gives the node back after two minutes without that signal, or after two hours when the host cannot see it at all. If that signal itself stops reaching the host — the connection is failing — the log warns after two missed beats and, after three, says at what time the host will give the node back (and, mid-batch, suspend the batch) unless it recovers. **A node that fails to boot is retried automatically.** On a cluster that powers idle nodes down, Slurm can give a run a sleeping node; if that node does not start within the cluster's own limit, `srun` reports `srun: error: Nodes … are still not ready` and then `Something is wrong with the boot of the nodes`. All-Well then waits 30 seconds and asks for another node with the failed one excluded, and keeps doing so for as long as it takes — there is no limit on the number of retries, because on some clusters nodes routinely take longer to boot or to be granted than the cluster's own limit allows. Each retry says so in the log and names every node that has failed so far, which is the list to send your cluster's admins (`node(s) n01 failed to boot — requesting another node in 30 s (retry 1; failed to boot so far: n01)`). If every node that can take the request has failed once, it tries them all again rather than stopping. The only thing that ends the wait is the host's **Max queue wait** in Remotes, which counts booting as waiting; set it to 0 and the run never gives up on its own (Stop still ends it at any point, including between two retries). Before each attempt it also checks which nodes are powered on (`idle`, `mix`, or busy but running) and steers the job away from the ones that are asleep, booting or out of service; when none of the powered-on nodes can take the request — they are a different instance type from the one the command asks for, say — it finds that out first, without queuing anything, says `no powered-on node matches this request — Slurm will start one`, and lets Slurm boot one. Starting a node can take several minutes. It also stops avoiding them when every powered-on node is already running a job: the log then says `no free powered-on node in … — Slurm will boot one`, and Slurm starts a powered-down node instead of keeping the job queued behind other people's jobs. On a cluster that does not power nodes down there is nothing to start, and the log says so instead: `every powered-on node in … is busy and none is powered down to boot — the job waits in the queue for one to free`. A run that does end before its node starts keeps the wells it had already uploaded, so retrying the same plate with the same settings does not send them again. This applies when the host's launcher is an `srun` command. **A word left on its own in that command is refused**, both when you save the host and when a run starts: `srun` would take it for the program to run and the job would fail with `execve(): … No such file or directory` only after a node had started. An instance or node type belongs in a constraint, for example `--constraint=g4dn.12xlarge`.

If you start the same plate with the same settings from a second window while the first is still running, the second one stops and says so rather than starting (`another session is already running this exact dataset and configuration on this host (job …, in …)`): both would use the same folder on the cluster, and the second would clear the first's input out from under it. The first run is left exactly as it was — the refused one cancels nothing. Wait for the first to finish, or change something about the run. A **Resume** is checked the same way against every earlier attempt of the plate the output folder's journal remembers, because it writes into the attempt it resumes: if that attempt's job is still running on the cluster and an app is still feeding it, the resume stops with the same message; if no app has fed it for a few minutes — the window that ran it was closed or crashed — it is your own abandoned attempt, and it is cancelled (`cancelled a job left over from an earlier run of this dataset (…, in an earlier attempt's run directory, …)`) before the resume starts. Only a job the scheduler still lists as running counts: **Resume straight after Stop works**, because a stopped run's job has ended. If a Stop could not reach the cluster (the network was down), the job may still be running; the message then tells you to wait two minutes or cancel it yourself with `scancel <job>`.

**The stage path is drawn under the plate**, at the same scale, whenever the
file carries coordinates. **Scroll on it to zoom, drag to move around, and
press Fit whole path under it (or double-click it) to fit the whole run again.** Each position numbers itself in
acquisition order as soon as there is room to print the number — so zoom into a
well and its fields of view are labelled 1, 2, 3… in the order the stage took
them, which is the detail a plate map can never show. A number is only printed
where it does not touch one already printed, so on a dense scan some are left
off rather than piling on top of each other; zoom in further and the rest
appear. Numbers that overlap are not numbers, and a run of several thousand
positions is labelled with four digits apiece. If the run turns out not to fit a 96-well plate at
the well spacing read from the file, the drawing is scaled down to show all of
it and the caption says so — a square is then no longer a well, and it usually
means the grid and FOVs per well need checking too. Otherwise: one dot per image — not per well — joined in the order
they were taken, with a larger green dot where the scan starts.
**If the map comes out mirrored, flip it.** Under the drawing are two
checkboxes — **left ↔ right** and **top ↔ bottom**. A microscope's stage axes are
not the plate's: depending on how the plate sits in the holder, a scan that swept
left to right can be recorded with X running the other way, and read straight the
whole block is mirrored. Every count still looks right, so the giveaway is the
picture: the path starts at the wrong end, or runs off the side of the plate.
Ticking a box reflects the coordinates and re-reads everything from them — the
suggested grid, the visit order, the map, and the wells the conversion will
actually write into — so the drawing and the run stay in step. If you have typed
your own grid, that is left alone and only the drawing moves, which is what a
grid that no longer matches the coordinates should look like.

**A timelapse is drawn once.** The stage walks the same route at every
timepoint, so drawing every coordinate would be one map laid over itself a
dozen times — each dot on top of the last, and the numbers running to a
dozen times the number of places actually visited. Only the first visit to
each place is drawn, and the caption says how many coordinates the file
holds so you can see that is what happened. The tight
clusters are the fields of view within a single well, which the plate map above
cannot show at all: every field in a well is the same square there. Use it to
check the shape of the run before converting — that the block sits where you
think, that the snake turns the way you think, and that the fields inside each
well were taken in the order you expect. It is anchored at whichever well
position 1 will land in: the **Origin** you typed, or the first well of a
hand-drawn path.

An OME-TIFF or ND2 conversion also writes `in/acquisition.json`: each tile's
stage position in µm where the file states one with a unit, the pixel size where
the file states a calibration, and the tile size. Anything the file does not
state is left unknown rather than guessed (an ND2 that was never calibrated
records no pixel size). For a stacked source the record also says whether the
Z-stacks were kept or max-projected at import, and how many planes each stack
had, so a folder of projections is never mistaken for one the microscope took in
one plane. A plate converted by an older version carries no such record: it cannot say it
was projected, and opens as a plate taken in one plane, with its numbers unchanged. The log says how many tiles got a stage position. A
destination that already holds well archives from a different conversion (or
from another file converted with the same settings) gets no record, and the log
says which archive is in the way. Every Analyze run checks the record against the
well archives, so adding or deleting an archive by hand afterwards stops the run
with a message saying so: convert again, use Datasets → Subset to drop wells, or
delete `in/acquisition.json` to run without it. For a nanowell run the
stage positions are not enough to place the tiles, so describe the tile grid in
Analyze (see *Nanowell mode*).

### Convert CZI

Turns a Zeiss `.czi` plate scan into an ordinary dataset folder of per-well
images, the layout Analyze processes. Do this first, then open the result in
Analyze.

Conversion also writes `in/acquisition.json` with the pixel size and tile size
for each timepoint, the available mosaic and stage positions, and **one shared
acquisition start per timepoint**. That start is the earliest recorded tile
across the whole source acquisition, whichever wells this conversion writes,
even when scanning the plate takes an hour. Missing
readings are counted; mixing zoned and unzoned clocks leaves the start unknown
with a reason. No per-well or per-tile acquisition time is saved downstream.
Unknown metadata remains unknown, including the selected objective and declared
overlap whose native declarations have not yet been established.

After the last image is written the conversion is not finished yet: it builds
`in/acquisition.json` by reading the metadata of every tile it converted, which on a
large plate or a network drive can take minutes. The log says when it starts and
ends, and the status line beside the plate counts through it (*Writing the
acquisition record: 1,234 of 5,678 tile(s)…*); before the first image the same
line counts through *Reading acquisition times*. The run is done when the log
ends with *Wrote N image(s) for M well(s)* and the summary appears. Until then the
folder holds `in/acquisition.pending.json`, and Analyze refuses it; if the app was
closed in that window, run the same conversion again to finish it.

The record covers the archives actually written, including a stopped conversion
and complete wells kept by resume. If metadata publication fails or the process
is interrupted during publication, reading the record reports incomplete
publication. Resume the matching conversion to rebuild it; do not edit the JSON
to make an incomplete publication appear complete.

**ZEN saves a plate two ways, and this page reads both.** The ordinary raw save
is one file holding every scene, mosaic tile, channel, Z-plane and timepoint of
the run. The *Split Scenes* export — which is how a long acquisition is usually
saved — is a folder of one file per scene, `Exp7_A1.czi`, `Exp7_A2.czi`, and so
on. Nothing inside any one of those files says it is part of a plate: the plate
is the folder, which is why the page asks about it (step 2 below).

It is the same job [Convert OME-TIFF](#convert-ome-tiff) does for a packed
OME-TIFF, and it exists so you do not have to export the plate a second time to
get there. Z stacks are **kept whole** unless you choose **Max projection only**
(see below), and mosaic tiles are
kept as **separate fields of view**, never stitched — stitching is a decision
about overlap and blending that belongs in ZEN, and a silently stitched image is
not the image the microscope took.

**Z stacks.** When the source holds a stack, a **Z stacks** row appears among the conversion options (a source of one
plane has no such row). **Keep all planes**, the default, stores every plane of each image as one multi-page file
inside the well's archive, so Analyze can choose how to combine them; the readout says what that costs before you
press Convert, for example `11 Z-planes, kept · about 11× the size`; with *Keep every nth Z-plane* or a pick of Z-planes it also says how many are kept and how far apart they then sit (`11 Z-planes, every 2nd kept (6) · about 6× the size · planes 1 µm apart`), or that the source states no Z step. **Max projection only** stores one
maximum-intensity image per stack, reads `11 Z-planes, max projection`, and cannot be undone: the other planes are
not kept. The choice travels with a job you add to the queue and with a saved recipe.

Two more rows appear with it. **Keep every nth Z-plane** keeps the first plane and every nth plane after it (leave it
blank to keep every plane; `2` keeps planes 1, 3, 5 and so on). **Z-planes** lists the source's planes by the
number they were acquired at, all ticked; untick the ones you do not want. A pick and a stride together keep every
nth of the ticked planes, counting from the first ticked one. Ticking none is refused. A kept plane keeps its original
number, so the second of a stride of 2 over planes 1 to 11 is still plane 3, never renumbered; the dataset's
acquisition record states which planes were kept and, only when the kept planes are evenly spaced, the Z step between
them. Both rows stay available under **Max projection only**, where they choose which planes are projected. A plane
that only some channels hold is marked `(not in every channel)`, and a plane restored from a queued job that the
source does not hold is marked `(not in this source)` and refused until you untick it. Both travel with a queued job.

**Where the wells come from is the one thing this page asks that the OME-TIFF
page asks differently.** A packed OME-TIFF records stage coordinates and leaves
the plate layout to be reconstructed from them, which is why that page is mostly
about a grid. Zeiss software normally names each scene after the well it
scanned, so here the mapping is read straight out of the file and you confirm it
on the plate rather than supplying it.

1. **CZI file or folder** — **Browse** picks a single `.czi`; the
   **Choose a folder of .czi files instead…** button below it picks the folder
   a split export was written to. Two buttons rather than one dialog, because
   a file dialog that can open a folder cannot also accept a file. All-Well never reads a single image to work out what a plate
   holds, so none of this depends on how large the plate is; it also never
   reads it on the window's thread, so nothing freezes while a slow disk or a
   network share answers.

   **The plate map fills in first, from the file headers alone.** Naming the
   wells costs the 112-byte header of each file plus the small metadata block
   it points at — a few kilobytes for a whole plate — and for a folder of
   per-scene files they are read several at a time rather than one after
   another, so the wells appear essentially at once even over a NAS. The line
   beneath the plate says so:
   *"96 well(s) named in the file headers (69 KB read) — not yet checked."*
   That is your chance to see a wrong well before anything has been converted.

   **Then the rest is read**, which is what can actually say the plate is
   sound: how many tiles each scene holds, what the pixel format is, whether
   the files agree with each other. That walks each file's index — about a
   megabyte for a 96-well plate, still no images — and when it lands the
   readout describes the whole plate.

   **The plate map is where you choose which wells to convert.** Click wells
   to convert only those; click a row or column header to take a whole line;
   drag to sweep a block; or use the circle in the top-left corner to take
   everything. The line under the plate says what will happen —
   *"Converting all 96 well(s) — click to convert only some"*, or
   *"Converting 3 of 96 well(s); 93 ignored"* — and carries **Convert all**,
   which clears the selection, and **Invert**, which is the quick way to say
   "everything except these three". Picking is locked while a conversion is
   running, because the plate is the progress display then.

   **A folder holding a master file still converts.** A Split Scenes export
   writes one extra `.czi` describing the plate, with no images in it. It is
   passed over and named in the readout rather than refused.

   **So does a numbered series.** When ZEN writes an acquisition as
   `Exp(1).czi`, `Exp(2).czi`, … beside an un-numbered `Exp.czi`, the scenes
   are in the numbered files and `Exp.czi` holds the initial plate scan. A
   folder conversion leaves `Exp.czi` out and names it in the readout, even
   when its images happen to match the scenes' channels and size. To convert
   the plate scan itself, pick `Exp.czi` and untick *Convert all … .czi files
   in this folder as one plate*.

   **A source missing some images is converted anyway, and says so.** If the
   file holds fewer images than its scenes, tiles, timepoints and channels
   describe — an acquisition stopped early, or a channel imaged only at the
   first timepoint — the missing ones are skipped and everything else is
   converted. Nothing is invented in their place: a blank image would look
   exactly like a real dark field. You are told four times over, because a
   well that is short and looks complete is the worst thing this tool could
   hand you: the page says it before you start, the log names each skipped
   image as it goes, the closing line repeats it, and a file called
   `INCOMPLETE_WELLS.txt` is written beside the data listing each well and how
   many images it is short; its first line says whether those images were missing
   from the source, could not be read, or both. It used to refuse the whole plate instead, which
   on a split export meant losing ninety-five good wells because of one — and
   it only said so after reading everything.

   **Convert does not wait for any of it.** The button is available as soon as
   the folder holds a `.czi` and the fields make sense, and the verdict says
   plainly that the plate has not been read yet. The conversion reads and
   checks the plate itself, and writes nothing until it has — an unsound
   plate is refused with no archive created — so waiting was never what made
   the run safe. On a split export of several hundred files held on a network
   share, naming the wells alone can take an hour, and that hour is now yours
   to spend on the conversion rather than on a button that cannot be pressed.
   If the read does find something wrong, it says so and takes the button
   back.

   **Both reads count the files as they go.** A split export is up to
   ninety-six files, and over a share either read takes long enough that a
   single unchanging notice would look like a page that has hung, so the line
   reads *"Reading the file headers (7 of 96)…"* and then *"Reading the rest
   of the plate (7 of 96)…"*. A single `.czi` holding the whole plate is one
   file and gets the sentence without the count. When the read lands the count
   is replaced by the description of the plate, so a page that has finished
   never sits on a number.

   A **Destination folder** is suggested beside the source, named after it. For
   a folder of per-scene files the suggestion is that folder's name with
   `_dataset` on the end, so the dataset never lands among the `.czi` files it
   was read from.
2. **Convert all N .czi files in this folder as one plate** — *shown only when
   you picked a single file that has `.czi` neighbours*. It is **ticked by
   default**, because a folder of per-scene files is one plate and converting
   one well of ninety-six while reporting success is the worse answer. Untick it
   to convert only the file you picked. Picking the *folder* instead converts
   all of it and the box does not appear, since the folder already is the plate.

   The destination is named after the **folder**, not after the file you
   happened to click, and it sits beside that folder rather than inside it. So
   is the experiment name in the output filenames: naming a whole plate `Exp7_A1`
   would put one scene's well into every image on it.
3. **Well labels from** — **The file's own scene names** (the default) or
   **A plate grid I set below**. On the first, each scene's well is read from
   its metadata: a `<Shape>` naming the plate well, an `ArrayName`, or the
   scene's own name, which is commonly `A1`, `P1-A1` or `Scene-1-B07`. Choosing
   the grid reveals the grid fields and ignores the names entirely.
4. **The grid fields** — *shown only when you choose the grid*. **Rows** and
   **Columns** are the block you imaged, **Origin well** is its top-left well
   (default `A01`), **Order** is the axis the stage swept along, and
   **Serpentine** is what it did at the end of each line. Ticked, alternate
   lines run backwards — the stage never travels back across the plate empty.
   Unticked, every line runs the same way. Get this wrong and every second line
   is labelled *backwards* while the well count stays right, which is why it is
   a setting rather than an assumption.
5. **Experiment name** — the first token of every output filename. Blank takes
   it from the source — the file's name for a single file, the folder's for a
   set.
6. **FOVs per well** — blank uses the tiles the file holds per scene, which is
   what you want for a file whose scenes name their wells. A grid-mapped file
   needs it only when its positions do not divide evenly by themselves. Setting
   it to something the file contradicts is refused rather than silently
   preferring one of the two.
7. **Keep every nth timepoint** — blank converts the whole timelapse. Set it
   to 3 and the run converts the first timepoint and then every third one
   after it, which is how you take a densely-sampled acquisition into a
   dataset at a coarser time resolution without re-exporting it from ZEN.

   **The kept timepoints keep their own names.** On a plate whose file
   records acquisition times, every third point of a four-hourly run is
   written `0h`, `12h`, `24h`, `36h` — the real elapsed hours of the images
   that were kept. On a plate named by position it is `t0`, `t3`, `t6`, `t9`,
   not renumbered to `t0 … t3`, so the four stay three units apart and
   Review's *Interval per timepoint* rescales them exactly as it would a
   complete run. Renumbering would quietly tell Review the plate was imaged
   four times in a row at the original spacing.

   The first timepoint is always kept, since on a treatment timecourse that is
   the reading everything else is measured against. A stride larger than the
   run simply keeps that first point. Because a dataset converted this way
   otherwise looks exactly like a plate that was only imaged that many times,
   the readout says both numbers — *"4 of 12 timepoint(s) (0h, 12h, 24h,
   36h)"* — and the run log repeats it.

   **Timepoints**, beside it, picks *which* timepoints to convert. Its menu
   lists every timepoint the file holds, by the name it will be written under
   (`0h`, `24h`, … or `t0`, `t1`, …), all ticked to begin with — listed as
   soon as the file has been read, even while the verdict below still refuses
   the plate for something you have yet to fix on this page; untick the
   ones to leave out, or use **All** / **None**. The stride then keeps every
   Nth of the *ticked* ones, counting from the first ticked — so ticking
   `t1`, `t2` and `t4` with a stride of 2 converts `t1` and `t4`. The kept
   timepoints keep their own names here too, the readout says *"2 of 5
   timepoint(s) (t1, t4)"*, and the run log says how many were picked. With
   nothing ticked, Convert is off and the readout says why. A queued job
   carries its selection; if the source it is pointed at no longer holds one
   of the timepoints, the menu lists it as *(not in this source)* and the run
   is refused naming it — untick it, or press **All**.

   On a folder of files the timepoints are listed once the **first** file
   has been read, before the rest of the plate: the line under the source
   says *Reading the timepoints…*, then *Reading the rest of the plate (7 of
   96)…*, and you can choose timepoints during the second. Until they are
   listed, the button and the menu both say *Reading the timepoints…*; Convert is available
   meanwhile, and a conversion started then converts every timepoint.

   Unlike the wells, the timepoint selection must match when you add to an
   existing dataset: each well's archive holds one image per converted
   timepoint, so wells converted under two different selections would make a
   plate whose wells disagree about which timepoints they have. Converting
   more wells later into the same folder works as long as the timepoints
   ticked are the same.
8. **Worker threads** — how many wells to convert in parallel (blank = auto,
   capped at the number of wells). It changes only how fast the run goes and
   nothing about what comes out, which is also why changing it never blocks a
   resume. Lower it if converting to a single spinning disk feels slower rather
   than faster.
9. **Channel roles** — one row per channel read from the CZI metadata, each with
   a role: **Nuclear / segmentation**, **Fluorescent**, **Phase / brightfield**,
   or **Skip**, seeded from the channel names exactly as on the OME-TIFF page.
   The channel names are always what goes into the output filenames; the roles
   **pre-fill Analyze's channel-token fields** when you open the dataset there,
   so you do not retype them.

**The plate below the settings shows the mapping before you run it.** Every well
the conversion is about to write is filled in, so a well the file named wrongly
is visible while it is still cheap to fix — and on this page that is the only
place you can see what the file said. A line above it states the plan in words:
the wells at both ends of the order, which source produced them, and how many
images the run will write — `2 well(s) C07→A02 (named by the file) × 2 FOV(s) ×
2 timepoint(s) × 2 channel(s) (DAPI, GFP) — 16 image(s)`. The order matters as
much as the count, because a count alone reads the same whether the mapping
starts where you meant it to or one well earlier.

A line in red says why **Convert** is unavailable — a grid that does not divide
the file's positions, a box that is not a whole number, a destination that
already holds a converted plate, or anything the file check below turns up.
Press **Convert** and the plate becomes the progress view: each well fills
clockwise as its images are written, the same dial every other plate map in the
app uses. When the run ends, the headline above the plate says how it went in
green or red, so you never have to open **Show raw log** to find out whether it
worked. The output is one per-well `<WELL>.zip` in `<destination>/in/`, which
Analyze reads directly with no regrouping step. Then **Open dataset in
Analyze** — the channel tokens arrive pre-filled from the roles you set.

**Converting only part of a plate.** Click wells on the plate to convert just
those; leave nothing selected and the whole plate is converted, which is the
default. The wells offered are the ones this file actually holds, so a
selection can never name a well that is not there.

The readout says both numbers — *"2 of 3 well(s), selected"* — and so does the
run log, because a dataset converted this way otherwise looks exactly like a
plate that only ever had that many wells.

**You can convert the rest later into the same folder.** Point the same source
at the same destination with the same settings, pick the wells you skipped,
and they are added alongside the ones already there. Change anything that
decides which image becomes which well — the well source, the grid, the
experiment name, the timepoint stride — and it is refused instead, the same
way a resume is, because the two runs would write files with the same names
from different images. A folder holding a plate this converter did not write
is refused as before.

The selection is locked while a conversion is running.

**If a conversion is interrupted, running it again finishes it.** Each well is
written in one piece, so whatever completed before the interruption is already
correct on disk. Point the same source at the same destination with the same
settings and the readout says *"Resuming an interrupted run: 12 well(s) are
already converted and will be kept"*; only the missing wells are converted.
Change anything that alters which image becomes which well — the well source,
the grid, origin, sweep direction, serpentine, FOVs per well, the timepoint
stride, the experiment name, or the source file itself — and it is refused
instead, because the two
runs would write files with the same names from different images. Empty the
folder and start again in that case.

**Several positions per well.** A plate scan imaged at more than one position
per well writes one scene per position and names each after the well it sits in,
so a 96-well plate imaged at seven positions per well is a file (or a folder)
holding six hundred and sixty scenes that name ninety-six wells. Those scenes
are the wells' fields of view: each well's archive gets one field per scene that
names it, numbered `f0`, `f1`, … in the order the stage visited them, and a
scene that itself holds several tiles contributes all of them. The readout says
`96 well(s) A01→H12 (named by the file) × 7 FOV(s) × …` before you convert, so
you can check the grouping against what you set up in ZEN.

Wells need not all have been imaged the same number of times. When they differ,
the readout says `up to 7 FOV(s)` and then names the wells that hold fewer and
how many they hold — `3 well(s) hold fewer than 7 field(s): C04 (5), D07 (6),
E11 (6).` — and the run log repeats it. Each well is converted with the fields
it actually has.

**The second time you open a folder, the check is instant.** Reading a plate's
headers means parsing every file's metadata and walking its index — no pixels,
but on six hundred files over a network share it is the better part of an hour.
All-Well remembers what it read, so reopening the same folder costs no parsing
at all: measured on a 96-file export, the two passes went from 620 ms and
390 ms to 37 ms and 38 ms.

It is remembered per file and keyed on the file's size and modification time,
so a plate you re-export is read again and only the files that changed cost
anything. Nothing is written into the folder holding your images — a plate is
often on a read-only archive or a share you do not administer — it goes with
the app's other files, in the `czi-scans` folder of the app's folder
(`~/.allwell/czi-scans`, or `%LOCALAPPDATA%\allwell\czi-scans` on Windows), one small file per
folder you have opened. Deleting them costs one slow scan and nothing else. Set
`ALLWELL_SCAN_CACHE` to a folder to keep them somewhere else, or to `off` to
turn it off.

**The file is checked as soon as you pick it**, and one that cannot be converted
honestly is refused there rather than part-way through a run. What it catches:

- **a scene that names no well** — the message says which of the two ways this
  happens you have hit, because they are not the same problem.

  *"No well is named for any of the … scenes"* means the export carries no well
  names at all; use the plate grid.

  *"… of the … scenes name no well"* means some are named and some are not, and
  it lists which. A mapping that is half from the file and half from a grid is
  right exactly where you are most likely to spot-check it, so it is all or
  nothing: use the plate grid. For a split export each file's well comes from
  its scene metadata first and from its **filename** second — `Exp7_A1.czi` is
  well A01 — but only for a file holding a single scene, so a whole-plate file
  that happens to be called `Exp_A1.czi` is never read as one well of ninety-six
  fields.

  Several scenes naming the *same* well is not a problem and is not refused —
  see **Several positions per well** below.
- **"… and … disagree about the number of channels"** (or the channel names,
  timepoints, pixel format or image size) — two files you asked to convert
  together. They become one dataset, so a difference here would mean the same
  filename means different things in different wells. Convert them separately,
  or re-export with matching settings. Stack *depth* is allowed to differ: Z is
  projected away, so those files produce the same images.
- **"is one part of a multi-file CZI"** — ZEN splits a very large single
  acquisition into numbered companion files that share one index. This
  converter does not follow them. Re-export as a single file, or with the
  scenes split into one file per scene; it reads either.
- **"stores its images as Bgr24"** (or another color or complex format) — there
  is no single intensity per pixel to quantify, and picking one of the samples
  would be an unannounced decision about which. Export the acquisition channels
  as greyscale from ZEN.
- **"stores its tiles as JPEG, which is lossy"** — the intensities in the file
  are not the ones the camera measured. Re-export uncompressed or with
  Zstandard compression.
- **"stores its tiles with Zstandard high/low byte packing"** — All-Well cannot
  decode that variant. Unpacking it means interleaving a plane of high bytes
  with a plane of low bytes, and getting the order the wrong way round produces
  a complete, plausible image of entirely wrong intensities, so it refuses
  rather than guessing. Re-export uncompressed or with plain Zstandard.
- **"uses the H dimension with 3 positions"** (or R, I or V) — a dimension the
  filename schema has no field for, whose planes would all be written to one
  name with only the last surviving. Split it in ZEN and convert each part.
- **"holds scenes with different numbers of tiles"** — every well has to carry
  the same fields of view for the plate to line up.
- **"has 2 channels whose names all reduce to the filename token …"** — two
  channels differing only by spacing or punctuation, such as `488 nm` and
  `488nm`. Both would be written to the same filename inside a well's archive
  and only one would be readable afterwards, while the conversion reported
  writing both. Rename them in ZEN.
- **"is incomplete: … stores only …"** — the file's own coordinates describe
  more images than it holds, usually an acquisition stopped before it finished.
  Converting would leave images missing from wells that otherwise look
  complete.
- **"stores … tile(s) twice under the same … coordinates"** — which of each pair
  is the image cannot be decided. This is what a file concatenated from two
  acquisitions looks like; convert them separately.

**Timepoints are named by measured elapsed hours** — `0h`, `4h`, `8h`
when those are the recorded intervals. Each timepoint has one shared start:
the earliest readable tile instant across every tile of the source acquisition. Every
well uses that same time, including a scan that takes an hour. The first shared
start is the elapsed-time origin. Labels use the existing acquisition-jitter rounding rules; the record
retains the precise absolute starts.

The source preview samples one position and its labels are provisional. Before converting pixels, the converter reads tile metadata across every
source file and generates labels from the whole acquisition. Partial and full
conversions therefore use identical labels. A resume re-converts archives named
under the former sampled-field rule. Native timepoint ordinals in ZIP member comments make a failed
metadata publication recoverable without guessing which acquisition an hour
label denoted. A complete resume with unchanged labels leaves archives alone.

**A single frame is always named `0h`.** If it has no timestamp, its absolute
start remains unknown and the record says why. No absolute clock is invented.

**When a multi-frame acquisition has no usable times, timepoints are named by
position** — `t0`, `t1`, … — and the page identifies the sampled preview before you run, in the line under the settings,
rather than leaving you to notice afterwards. That happens when the file
records no acquisition times at all, when some timepoints have one and others
do not, when two of them work out to the same label, or when the first
timepoint is missing its stamp so there is nothing to measure from. Positional
tokens still order correctly and still state no elapsed time the file cannot
back up; if you need a real time axis on such a plate, set the spacing in
Review ([Interval per timepoint](#interval-per-timepoint-and-offset)).

One caveat worth knowing. The tag this reads is the one Zeiss's format
documentation describes, and it has not been checked against a file written by
your copy of ZEN. If a plate you know carries times converts to `t0`, `t1`, …
anyway, that is the thing to report — the converter is designed so that a tag
it cannot find costs you the hours and never gives you wrong ones.

**A split export is checked as a set, not just file by file.** Each file has to
be sound on its own, and then they all have to agree about everything the output
filenames depend on. A file that is short of an image is reported as itself
rather than as a disagreement, because "these two disagree about the channel
names" names the wrong remedy for a file that was cut short.

**Lower-resolution copies are discarded.** A CZI written for viewing carries
downsampled pyramid tiles alongside the acquisition ones. They are the same
pixels at the wrong scale, so they are dropped and never counted — a plate whose
readout says 2 scenes of 2 tiles means two wells of two real fields.

### Convert ND2

Turns a Nikon `.nd2` plate scan into an ordinary dataset folder of per-well
images, the layout Analyze processes. Do this first, then open the result in
Analyze.

NIS-Elements saves a plate scan as **one file** holding every stage position,
channel, Z-plane and timepoint of the run. It is the same job
[Convert OME-TIFF](#convert-ome-tiff) and [Convert CZI](#convert-czi) do for
their formats, and it exists so you do not have to export the plate a second
time to get here. Z stacks are **kept whole** unless you choose **Max projection only**
(see below), and each stage
position is kept as its own field of view, never stitched.

**Z stacks.** When the source holds a stack, a **Z stacks** row appears among the conversion options (a source of one
plane has no such row). **Keep all planes**, the default, stores every plane of each image as one multi-page file
inside the well's archive, so Analyze can choose how to combine them; the readout says what that costs before you
press Convert, for example `11 Z-planes, kept · about 11× the size`; with *Keep every nth Z-plane* or a pick of Z-planes it also says how many are kept and how far apart they then sit (`11 Z-planes, every 2nd kept (6) · about 6× the size · planes 1 µm apart`), or that the source states no Z step. **Max projection only** stores one
maximum-intensity image per stack, reads `11 Z-planes, max projection`, and cannot be undone: the other planes are
not kept. The choice travels with a job you add to the queue and with a saved recipe.

Two more rows appear with it. **Keep every nth Z-plane** keeps the first plane and every nth plane after it (leave it
blank to keep every plane; `2` keeps planes 1, 3, 5 and so on). **Z-planes** lists the source's planes by the
number they were acquired at, all ticked; untick the ones you do not want. A pick and a stride together keep every
nth of the ticked planes, counting from the first ticked one. Ticking none is refused. A kept plane keeps its original
number, so the second of a stride of 2 over planes 1 to 11 is still plane 3, never renumbered; the dataset's
acquisition record states which planes were kept and, only when the kept planes are evenly spaced, the Z step between
them. Both rows stay available under **Max projection only**, where they choose which planes are projected. A plane
that only some channels hold is marked `(not in every channel)`, and a plane restored from a queued job that the
source does not hold is marked `(not in this source)` and refused until you untick it. Both travel with a queued job.

**Where the wells come from is the same question the CZI page asks.**
NIS-Elements normally names each stage position after the well it scanned, so
the mapping is read straight out of the file and you confirm it on the plate
rather than supplying it; the grid is there for a file whose positions were
never named.

**Several positions naming one well are that well's fields of view.** A plate
scanned four fields per well appears as four consecutive positions all called
`C07`, and that is how the page reads it — which is why *FOVs per well* is
normally blank here. A plate that comes back to a well later in the run is
treated as two visits rather than as more fields of one well, and refused
rather than having the second visit overwrite the first.

1. **ND2 file** — **Browse** picks the `.nd2`. One button, unlike the CZI page:
   Nikon writes a plate as a single file, so there is no folder of per-position
   files to pick instead. All-Well never reads an image to work out what the
   plate holds, so none of this depends on how large the file is; it also never
   reads it on the window's thread, so nothing freezes while a slow disk or a
   network share answers. While it reads, the line beneath names the step it is
   on — *"Opening Plate7.nd2…"*, *"Reading the channel names…"*, *"Reading the
   acquisition times (4 of 24)…"* — rather than showing one notice that never
   changes, which over a share is indistinguishable from a page that has hung.
   When the read lands, the readout describes the file —
   *"4 position(s) × 3 timepoint(s) × 1 Z-plane(s) × 2 channel(s) — 2048×2048
   px, uint16."* — the plate map fills in, and **Convert** becomes available.

   A **Destination folder** is suggested beside the source and named after it.
2. **Well labels from** — **The file's own position names** (the default) or
   **A plate grid I set below**. On the first, each position's well is read
   from the name NIS-Elements saved with it. Choosing the grid reveals the grid
   fields and ignores the names entirely.
3. **The grid fields** — *shown only when you choose the grid*. **Rows** and
   **Columns** are the block you imaged, **Origin well** is its top-left well
   (default `A01`), **Order** is the axis the stage swept along, and
   **Serpentine** is what it did at the end of each line. Ticked, alternate
   lines run backwards — the stage never travels back across the plate empty.
   Unticked, every line runs the same way. Get this wrong and every second line
   is labelled *backwards* while the well count stays right, which is why it is
   a setting rather than an assumption.
4. **Experiment name** — the first token of every output filename. Blank takes
   it from the file's name.
5. **FOVs per well** — blank uses the positions the file holds per well, which
   is what you want whenever the positions name their wells. A grid-mapped file
   needs it only when its positions do not divide evenly by themselves. Setting
   it to something the file contradicts is refused rather than silently
   preferring one of the two.
6. **Keep every nth timepoint** — blank converts the whole timelapse. Set it to
   3 and the run converts the first timepoint and then every third one after
   it, which is how you take a densely-sampled acquisition into a dataset at a
   coarser time resolution without re-acquiring it. It behaves exactly as it
   does on the [Convert CZI](#convert-czi) page: the kept timepoints keep their
   own names rather than being renumbered, the first timepoint is always kept,
   and the readout says both numbers — *"4 of 12 timepoint(s) (0h, 12h, 24h,
   36h)"* — because a dataset converted this way otherwise looks exactly like a
   plate that was only imaged that many times.

   **Timepoints**, beside it, picks which of the file's timepoints to convert,
   and the stride then thins the ticked set — exactly as on the
   [Convert CZI](#convert-czi) page, including that a top-up into an existing
   dataset must tick the same timepoints.
7. **Worker threads** — how many wells to convert in parallel (blank = auto,
   capped at the number of wells). It changes only how fast the run goes and
   nothing about what comes out, which is also why changing it never blocks a
   resume.
8. **Channel roles** — one row per channel read from the ND2 metadata, each with
   a role: **Nuclear / segmentation**, **Fluorescent**, **Phase / brightfield**,
   or **Skip**, seeded from the channel names exactly as on the other two
   converter pages. The channel names are always what goes into the output
   filenames; the roles **pre-fill Analyze's channel-token fields** when you
   open the dataset there, so you do not retype them.

**The plate below the settings shows the mapping before you run it.** Every well
the conversion is about to write is filled in, so a well the file named wrongly
is visible while it is still cheap to fix — and on this page that is the only
place you can see what the file said. A line above it states the plan in words:
the wells at both ends of the order, which source produced them, and how many
images the run will write — `2 well(s) C07→A02 (named by the file) × 2 FOV(s) ×
3 timepoint(s) × 2 channel(s) (DAPI, GFP) — 24 image(s)`. The order matters as
much as the count, because a count alone reads the same whether the mapping
starts where you meant it to or one well earlier.

A line in red says why **Convert** is unavailable — a grid that does not divide
the file's positions, a box that is not a whole number, a destination that
already holds a converted plate, or anything the file check below turns up.
Press **Convert** and the plate becomes the progress view: each well fills
clockwise as its images are written. When the run ends, the headline above the
plate says how it went in green or red, so you never have to open
**Show raw log** to find out whether it worked. The output is one per-well
`<WELL>.zip` in `<destination>/in/`, which Analyze reads directly with no
regrouping step. Then **Open dataset in Analyze** — the channel tokens arrive
pre-filled from the roles you set.

**Converting only part of a plate.** Click wells on the plate to convert just
those; leave nothing selected and the whole plate is converted, which is the
default. The wells offered are the ones this file actually holds, so a
selection can never name a well that is not there.

The readout says both numbers — *"2 of 3 well(s), selected"* — and so does the
run log, because a dataset converted this way otherwise looks exactly like a
plate that only ever had that many wells.

**You can convert the rest later into the same folder.** Point the same source
at the same destination with the same settings, pick the wells you skipped,
and they are added alongside the ones already there. Change anything that
decides which image becomes which well — the well source, the grid, the
experiment name, the timepoint stride — and it is refused instead, the same
way a resume is, because the two runs would write files with the same names
from different images. A folder holding a plate this converter did not write
is refused as before.

The selection is locked while a conversion is running.

**If a conversion is interrupted, running it again finishes it.** Each well is
written in one piece, so whatever completed before the interruption is already
correct on disk. Point the same source at the same destination with the same
settings and only the missing wells are converted. Change anything that alters
which image becomes which well — the well source, the grid, origin, sweep
direction, serpentine, FOVs per well, the timepoint stride, the experiment
name, or the source file itself — and it is refused instead, because the two
runs would write files with the same names from different images. Empty the
folder and start again in that case.

**The file is checked as soon as you pick it**, and one that cannot be converted
honestly is refused there rather than part-way through a run. What it catches:

- **"does not name a well for every one of its stage positions in a way that
  lays over a plate"** — some positions are named and some are not, the wells
  they name take different numbers of fields each, or one well is visited
  twice. A mapping that is half from the file and half from a grid is right
  exactly where you are most likely to spot-check it, so it is all or nothing:
  switch to the plate grid and set the imaged rows and columns.
- **"stores pixel type … which is not a single-intensity greyscale format"** —
  there is no single intensity per pixel to quantify. Export the acquisition
  channels as greyscale from NIS-Elements.
- **"has 2 channels whose names all reduce to the filename token …"** — two
  channels differing only by spacing or punctuation, such as `488 nm` and
  `488nm`. Both would be written to the same filename inside a well's archive
  and only one would be readable afterwards, while the conversion reported
  writing both. Rename them in NIS-Elements.
- **"holds no images to convert"** or **"reports a zero-sized image"** — the
  file's own metadata describes nothing readable, usually an acquisition that
  was stopped before it wrote anything.
- **"could not be read as an ND2 file"** — the file is truncated or was still
  being written when it was copied. Copy it again once the acquisition has
  finished.

**Timepoints are named by elapsed time when the file records it** — `0h`, `4h`,
`8h`, the same names the other two converters write, so a plate exported from
one microscope as an ND2 and from another as a CZI carries comparable
timepoints. NIS-Elements stores the frame times in the file, and the converter
reads **the first well the scan visited**, and only that one: a plate scan
crosses its wells in turn, so the last well of a round can be half an hour
behind the first, and mixing them would fold the time it takes to cross the
plate into the numbers on your axis.

**When the times cannot be used, timepoints are named by position** — `t0`,
`t1`, … — and the page says so before you run, in the line under the settings,
rather than leaving you to notice afterwards. That happens when the file
records no acquisition times at all, when some timepoints have one and others
do not, when two of them work out to the same label, or when the first
timepoint is missing its stamp so there is nothing to measure from. Positional
tokens still order correctly and still state no elapsed time the file cannot
back up; if you need a real time axis on such a plate, set the spacing in
Review ([Interval per timepoint](#interval-per-timepoint-and-offset)).

**Reading ND2 files needs the `nd2` package.** It ships with the packaged
application, so nothing is needed if you installed All-Well that way. Running
from source, `pip install -r requirements.txt` brings it in; without it this
page says so and names the command, and points at Convert OME-TIFF as the way
round it, rather than failing part-way through a run.

Like the OME-TIFF converter, an ND2 conversion writes `in/acquisition.json` with
each position's stage coordinates, the pixel size when the file was calibrated,
and the tile size — see the end of [Convert OME-TIFF](#convert-ome-tiff).

### Concatenate datasets

Use this when the *same plate* was imaged in two separate sessions and you want a
single continuous timelapse instead of two datasets. It appends **dataset 2**
onto **dataset 1**, shifting dataset 2's timepoints so they carry on after dataset
1's last one, by a **time gap you can see and edit**. The two datasets can be
analysed datasets, or **raw datasets** (just an `in/` folder, straight from the
CZI import or Import Loose, merged *before* analysis), or an analysed dataset 1
followed by a raw dataset 2.

How it works:

1. Fill in the one-line **Dataset 1 + Dataset 2 = Destination** row: click each
   folder icon to pick a folder, and hover a filled-in field to see its full
   path (the box itself shows just the folder name). A field turns up its own
   hint below it if the folder isn't usable — **Dataset 1**/**Dataset 2** must
   each contain an `in/` folder and either an `out/` folder (an analysed
   dataset) or no results at all (a raw dataset — an empty `out/`, or one holding
   only a macOS `.DS_Store`, counts as no results). A folder of images that was
   never converted (no `in/` folder) is told to go through **Import Loose** or the
   OME/CZI import first; that is the step that turns loose images into a raw
   dataset. **Destination** must be a
   new, empty folder, different from both datasets. Both originals are left
   untouched either way.
2. Choose where the result goes. **Create a new dataset in the destination
   folder** (the default) writes a complete new dataset and leaves both
   originals as they are. **Add dataset 2 to dataset 1 in place** adds dataset
   2's images to dataset 1 itself and copies nothing — see
   [Adding a timepoint in place](#adding-a-timepoint-in-place) below. The
   destination field is greyed out in that mode, since nothing is written there.
   If the two datasets can't be combined that way, the option is greyed out and
   the reason is shown beneath it.
3. Check the **Gap** field. It is the time between dataset 1's *last*
   timepoint and dataset 2's *first*, written like `24h`, `90m`, `1.5d`, `1d 6h 30m` or a
   bare number of hours (a comma works as the decimal point, `1,5`). Anything
   that could be read two ways, such as `6h30`, `12:30`, `1d6` or `1,500`, is
   refused with a message and never guessed, and the field works to the whole
   minute. It comes pre-filled with the best answer available —
   the gap between the two acquisitions' recorded start times when both
   datasets carry an acquisition record, otherwise dataset 1's usual interval
   — and says which it used. Type over it with the real gap whenever you know
   it (the plate may have been in the incubator for any length of time). If
   neither source exists, as when dataset 1 has a single timepoint and no
   record, the field starts empty and Concatenate stays disabled until you
   enter one. If what you type differs from the recorded gap by more than 2 %
   (or a minute), the page shows both numbers and goes with yours. Underneath,
   the page lists dataset 2's resulting timepoint labels, updating as you type,
   so you can see the result before anything is copied.
4. Once both folders are picked, a status panel appears below showing a
   "Ready — N well(s)" plate preview of what the merge will actually touch —
   before you've pressed anything. Press **Concatenate** and that same plate
   starts coloring per well as the merge progresses (grey → the accent
   color while "merging" → green "merged" with a checkmark, or amber with a
   "!" if a well's images survived without a matching measurements file on one
   side), alongside a
   phase rail (Validate → Merge → Verify → Finalize) and an overall progress
   bar. The full text log is still there if you want it — tick **Show raw
   log** to reveal it below the plate.
5. On success, click **Open merged dataset in Review** to load the result
   straight into Review (now the page's highlighted default action, in place
   of Concatenate, until you change one of the source folders again).

If something goes wrong — even before any well is touched, like an
incompatible schema between the two datasets — the headline above the plate
turns red with the reason, so the failure is visible whether or not the raw
log is showing.

What it does to the data:

- **Timepoints.** Dataset 2's first timepoint is relabelled to *dataset 1's last
  timepoint + the gap you entered*, and the rest of dataset 2 keeps its
  spacing. New labels are
  written in **dataset 1's own format** — so a compound-format dataset 1
  (`00d00h00m`, `00d08h00m`) gets compound-format continuations, not a mix of
  conventions in the same file. Every value a row's timepoint is stored in —
  the label, the numeric hours column, and the image filename it was measured
  from — is shifted together, so dataset 2's data plots and its images open
  exactly like dataset 1's.
- **Wells.** The union of both datasets' wells is written. A well in both is
  stitched (dataset 1's rows, then dataset 2's shifted rows); a well in only one
  is copied across.
- **Raw datasets.** Two raw datasets merge into a raw dataset: the
  destination holds the combined `in/` and no `out/` at all, ready for one
  Analyze run over every timepoint. The filename pattern is worked out from the
  image names themselves, and Concatenate **refuses unless that reading is
  confident and finds a timepoint field** — a wrong guess would shift the
  wrong part of every name. The two datasets may use different tile plans (a
  different number of tiles per well) and different pixel sizes: each
  timepoint keeps its own acquisition record, so Analyze places each
  timepoint's tiles from its own geometry. A pixel size differing by more than
  1 % is flagged in the log, because it is almost always a different objective.
  The Z step is held to the same 1 % (dataset 1's last timepoint against dataset 2's first); depth is compared
  exactly, with no tolerance:
  datasets of different numbers of Z-planes are joined, and the page and the log say so (*Dataset 1 has 11 Z-planes and
  dataset 2 has 9 Z-planes.*; *Z step differs: 0.5 µm in dataset 1, 1 µm in dataset 2.*). Two more warnings are the ones Merge
  Plates gives (the first in the same words, the second said as a fact about the join): stacks kept in one dataset and max-projected at import in the other (*Dataset 1's
  stacks were kept and dataset 2's were max-projected at import, so dataset 2's wells will be measured on projections
  whatever Analyze is asked.*), and a Z step recorded for one dataset only (*The Z step (0.5 µm) is recorded at the join for
  dataset 2 only.*, not said when the dataset without a step holds a single
  plane). A step that either dataset does not record is never a *difference* between them. Under the two dataset fields the page states what each holds
  (*Dataset 1: 11 Z-planes, 0.5 µm apart, measured on max projection*); a raw dataset with no acquisition record has
  its depth read from the first image's header and says *(read from the images)*, and a dataset that was cut
  with Subset is counted by the planes it holds. The merged acquisition record keeps each timepoint's own Z record,
  and the merged dataset's saved Z settings leave blank any of the planes' range, stride, depth or step that the two
  datasets do not share.
  The merge is verified on the images themselves: every shifted name, with the
  size and checksum of the original, must be present in the destination
  archive. When the datasets carry `in/acquisition.json`, the merged record is
  written and checked against the archives; if only one of them has a record,
  the log says so and the merged dataset has none rather than a half-true one.
  A raw merge has no sidecar to record the gap in, so when neither dataset has a
  record the gap you entered exists only in the run log, and the log says that.
  An image of dataset 2 whose name carries no timepoint cannot be shifted: it is
  copied unchanged, named in the log and counted in the summary. Datasets that
  spell one well differently (`A01.zip` against `A1.zip`) are refused, because
  the merged file names would carry two spellings of it.
- **Analysed dataset 1, raw dataset 2.** Dataset 1's results are kept exactly
  as they are and dataset 2's images are added to `in/`. Nothing of dataset 2
  is analysed yet; run Analyze on the destination and only the new timepoints
  are processed. A raw dataset 1 followed by an analysed dataset 2 is refused
  (put the analysed one first), since the analysed data cannot be kept without
  also being re-based.
- **Everything else** — measurement CSVs, per-well QC-image zips, raw input
  images, saved cell-inclusion overrides, and `pipeline_info.json` — is merged
  accordingly, with dataset 2's timepoints rewritten throughout. Gating
  thresholds and sample definitions carry over from dataset 1 and apply to
  dataset 2's rows too — worth reviewing after the merge, since they were set
  from dataset 1's imaging conditions. Dataset 1's record of what its run
  failed or left missing is not carried, since it says nothing of dataset 2's
  timepoints: Home says the new dataset has no completeness record until you
  run **Validate & Repair** on it (or analyse it).
- **Carried-over cell-inclusion overrides are re-stamped against the copy.**
  Each override records a fingerprint of the segmentation it was made on, so a
  later re-run of the pipeline drops overrides that would otherwise re-attach to
  different cells. Copying a dataset re-stamps that fingerprint from the new
  folder's own QC archive. If a well has no QC archive in the destination — a
  run made without QC images, say — the override is carried **without** a
  fingerprint rather than with the source's, which would have looked stale to
  the next check and been thrown away; the log line says how many, and what it
  costs: those overrides will no longer be dropped if that well really is
  re-segmented. Subset and Merge Plates do exactly the same.
- **Before finishing, the merge verifies itself** — that it actually wrote
  measurement data at all (rather than only copying images), that every row's
  timepoint label and its numeric hours agree, that dataset 2's timepoints
  actually land after dataset 1's with no overlap, and that every image a row
  references really is in the merged output. A verification failure aborts
  before anything is marked complete, so a broken merge can never masquerade
  as a finished dataset. A well whose images exist but has no measurements
  (it segmented zero cells) is called out by name in the status window rather
  than silently skipped.

It refuses (with an explanation on the dashboard headline) when the two datasets
weren't analysed the same way (different filename schema, channel positions, or
segmentation method, or results measured with different Z handling: *These datasets were measured differently: Dataset 1 on max projection, Dataset 2 on mean projection. Re-run one so they match.*), when a timepoint can't be read as a time, when the gap is
empty or can't be read (a single-timepoint dataset 1 no longer needs an
interval: enter the gap), when a raw dataset's filename pattern can't be read
with confidence, or when a dataset stores its QC images as per-well folders
rather than zip archives (a layout Concatenate doesn't support). A column present in one dataset's
measurements but not the other's — a channel one dataset didn't collect,
say — gets called out too, since those rows will have a blank value for it.

**A dataset that spells one well two ways is refused before anything is
copied** — and the same is true of Subset and Merge Plates. If a folder holds
both `in/A1.zip` and `in/A01.zip` (or two `A01_out.zip`-style QC archives, or
two measurements CSVs for one well under the same prefix), those are the same
plate position written two different ways, which happens when a plate is
exported by one tool and later topped up by another. Everything that looks a
well up by name — the pipeline, Review, and all three copy tools — can only
see one of them, so a copy would silently be a whole well's images short and
the well count would never mention it. The refusal lists every well affected and
every file claiming it, so you can see which two spellings to reconcile. To see
the rest of the plate at the same time, run
[Validate & Repair](#validate--repair-dataset), which reports the same thing as
a finding rather than stopping at the first one.

#### Adding a timepoint in place

For an experiment that is still running — a new timepoint converted every day,
say — writing a fresh copy of the whole plate for each new timepoint quickly
costs more disk and time than the imaging itself (at 60 wells, 25 tiles and
3–4 channels, twenty timepoints would mean several terabytes of copying).
**Add dataset 2 to dataset 1 in place** avoids that: dataset 2's images are
added to dataset 1's own per-well archives (`in/<WELL>.zip`), under their
shifted timepoint names, and nothing that is already there is moved, copied or
rewritten.

- **When it is offered.** Dataset 2 must be a raw dataset (converted images,
  not yet analysed). Dataset 1 can be raw or analysed. Dataset 1's wells must
  be zip archives, not folders. If dataset 1 has an acquisition record
  (`in/acquisition.json`), dataset 2 needs one too, because the record must
  keep describing every image dataset 1 holds. When any of this is not true the
  option is greyed out and the page says why.
- **What changes.** Only dataset 1's `in/` folder: each well's archive gains
  dataset 2's images, a well only dataset 2 has gets a new archive, and the
  acquisition record gains dataset 2's timepoints. An analysed dataset 1's
  results (`out/`) are left exactly as they are. Then run **Analyze** on dataset
  1 with Run scope set to **Fill in what's missing**: only the new timepoint is processed, and its
  rows are added to each well's measurements and nanowell tables.
- **Dataset 2 is left where it is.** Nothing in it is changed or deleted. The
  end of the run log lists every one of dataset 2's files that was added and
  checked, well by well, so you can delete them yourself once you are happy.
  Operating-system clutter in its archives (`.DS_Store`, `._` files) is not
  copied across.
- **Every image is checked.** Each added image is read back from dataset 1's
  archive and compared with dataset 2's original before the run counts as done.
- **All or nothing.** If anything goes wrong — a full disk, an image that does
  not check out, a press of Stop — every archive the run had touched is put
  back exactly as it was, byte for byte, along with the acquisition record, and
  the log says what was restored. Dataset 1 never ends up with the new
  timepoint in some wells only. Before each archive is touched, a small hidden
  file beside it (`.<WELL>.zip.aw-append-journal`, a few kilobytes) records how
  to undo the change, and `in/.aw-append-run.json` marks the run as unfinished.
- **After a crash.** If the app or the machine stops in the middle, the next
  time the dataset is opened — in Review, by an Analyze run, or by Concatenate —
  the unfinished addition is undone first and the log says so. Then run the
  addition again. Subset, Merge Plates, Validate and Import Loose refuse the
  dataset until that has happened, so none of them can copy a half-added
  timepoint. If the addition is still running in another window, or was started
  on another computer, it is left alone and you are told. When you know it is
  not running any more — that computer is gone, say — pick the dataset in
  Concatenate and press **Undo the unfinished addition**; you are asked to
  confirm, and asked again, with the reason, before anything recorded as still
  running is undone.
- **It never undoes over a changed archive.** If something else has rewritten
  a well's archive since the addition stopped, the undo refuses rather than
  damage it and says which archive changed. Copying the dataset to another disk
  or a sync folder does not count as a change. Concatenate's **Undo the
  unfinished addition…** then offers to **keep the archives as they are**: nothing is
  restored, the notes are discarded, and the log lists every archive — exactly
  as it was before, or with the files added since the addition began, by name —
  and whether `in/acquisition.json` changed. Analyze checks that record against
  the archives before it runs.
- **The notes are hidden files in `in/`**: one `.<WELL>.zip.aw-append-journal`
  per archive the addition touched (a few kilobytes) and `.aw-append-run.json`.
  Leave them alone; the app removes them. To check an archive by hand, list it
  (`unzip -l in/A01.zip`, or open it in Finder or Explorer) and look for the new
  timepoint's file names.
- **Folder wells take longer to start.** If dataset 2 keeps a well's images in a
  folder rather than a zip, every file is read once to checksum it before
  anything is written; the log says so per well, and Stop ends it there.
- **The saving is on your own disk.** Remote Analyze runs still upload a
  well's whole archive again after it grows, because the remote copy is
  recognised by the archive's size and date (tracker row M24).
- **Adding the same data twice is refused.** If dataset 2's images (by name, or
  by content) are already in dataset 1, nothing is added and the message names
  the files, so a second press of Concatenate cannot duplicate a timepoint.

**If a new-dataset run is interrupted** (the app is closed, the machine loses power, the
disk fills up) partway through, just point Concatenate at the same three
folders and press Concatenate again. The app can tell an interrupted attempt
apart from a folder you've already finished into or one holding unrelated
files: only a destination it itself marked as in-progress is offered as
resumable, and you're asked to confirm before its partial contents are cleared
and rebuilt. A destination that already looks like a finished dataset is
refused outright rather than risked; a destination with files that were never
part of any concatenation attempt (a plate zipped but not yet analyzed, say) is
refused too, so nothing is deleted on a guess.

### Validate & Repair Dataset

Use this to check whether an Analyze run actually finished — a crash or a
partial run can leave `pipeline_info.json` advertising more timepoints than
`out/` actually holds, so Review would show gaps with no obvious cause and a
plain re-run would skip the very wells that need finishing.

Every run already records its own completeness when it ends (see
[What the pipeline writes](#what-the-pipeline-writes)), and the two answer
different questions. That record is a snapshot of the moment the run finished,
free, and always there. This tool is the on-demand sweep: it re-reads the
dataset as it stands *now*, checks things the end-of-run record does not —
sidecar metadata that has drifted out of sync, CSVs that look like a well's data
but aren't, stale cell-inclusion overrides — and it can repair what it finds.
Reach for it when a dataset has been moved, edited, merged or hand-repaired
since the run, or when the run's own record is missing. Both use the same
definition of a complete well, so they will never disagree about one.

**A completed check writes its own record.** When the scan finishes it stores
what it found into `pipeline_info.json`, in the same block a run writes at its
end — so a dataset produced before that check existed, or by a run with the
check turned off, gets a completeness record from here and Review's **Home**
page fills in. The record says which of the two produced it, and Home words
itself accordingly: *checked \<date\>* for this tool, *run finished \<date\>* for a
run. That matters because they describe different moments — a run's record is
about the run, this one is about the folder as it stood when you scanned it.
If the dataset is already open in Review, switching back to Review shows the new
record without reloading — including when Home is the page you left from, which
is where you started if you got here through Home's own **Check it now**. If the record cannot be written — a read-only volume,
say — the raw log says so and the findings are unaffected.

1. Pick the dataset folder. As soon as it's recognized, a status panel
   appears showing a "Ready — N well(s)" preview of the plate, before you've
   pressed anything. Press **Check** and that same plate stays on screen and
   fills in well by well as each one is read, so a scan over a full plate
   shows its progress rather than sitting still until it's done. Each well
   takes its actual state (green with a checkmark = complete, yellow with a
   "!" = missing some `(FOV, timepoint)` work, red with a "!" = no
   measurements recorded, grey = not read yet), and a findings list below names
   anything wrong — exactly which timepoints a well is missing, a sidecar
   that's out of sync with what's on disk, a CSV that looks like a well's
   data but isn't, cell-inclusion overrides that no longer match the
   current segmentation, or a plate position that more than one file claims
   under two different spellings (`in/A1.zip` beside `in/A01.zip`). That last
   one is listed first and counts as an error, because everything that looks a
   well up by name can only see one of the two files, and the Datasets copy
   tools refuse to run on such a dataset at all — the finding names every
   colliding position and the exact paths, which is what you need to reconcile
   them. Before a check there is no findings list on screen at
   all — it appears with the first thing it has to say, and disappears again
   when you pick a different dataset rather than leaving an earlier check's
   results up.
   Where the run left records of its own — the per-well completeness block in
   `pipeline_info.json` and any tracebacks still standing in `out/errors/` (not
   those in `out/errors/superseded/`, whose wells were since processed whole) — the findings
   use them rather than guessing. A well with images and no measurements CSV
   is reported three different ways depending on what the run recorded: as
   normal ("processed every field and segmented zero cells in all of them —
   nothing to recover"), as a real failure (naming the FOV-groups that failed
   and the traceback files to read), or as unknown when the run died before
   writing a record. Only the last two are worth re-running, and only those
   are put on the force list when you complete the run.
   Tick **Show raw log** for the line-by-line record: one line per well as
   it's read, and a final line stating what the check concluded.
   For a dataset with Z stacks, Validate also opens each image to count its
   planes and compares the count with the acquisition record. An image with
   fewer planes than its channel should have is listed as
   `A03 FOV 2, 4 h, GFP: 9 of 11 Z-planes`, and its well is marked `!` and
   drawn amber on the plate, never green, with the count in the tooltip (a
   well that is also missing fields stays as partial as it was). A record that disagrees with the archives (more planes than it
   says, or stacks it says were kept stored as single planes) is an error.
   When the dataset has no acquisition record the expected depth is the
   most common depth of that channel across the whole dataset, and each
   finding says so; this cannot see a plate whose images are all equally
   short, and on a plate merged from two depths it flags the minority depth.
   Images stored uncompressed are all checked; compressed ones are checked
   only up to a limit, and the findings say how many were left unopened.
   These findings are never repaired by **Apply repairs**: re-convert or
   re-zip the source, because Validate does not invent planes.
2. If any findings are metadata-only (the sidecar's timepoint/FOV lists don't
   match what's on disk, or stale cell overrides), **Apply repairs** fixes
   just that metadata. It never touches measurement CSVs or images — gating
   thresholds, sample definitions, and every other saved setting are
   preserved untouched. If it's greyed out despite findings being listed,
   hover it — the tooltip explains when a finding genuinely can't be
   auto-repaired.
   **Nanowell wells whose timepoints disagree on addresses.** In a dataset
   analysed before the run checked this, a timepoint that could not read the
   central square may have been addressed a nanowell off the others. Each
   nanowell is then paired with its neighbour over time, which corrupts fold
   change and trajectories. Validate lists such a well ("timepoint(s)
   addressed a lattice step off …"), and **Apply repairs** relabels it from
   the tables, with no re-run and no images needed. The timepoint with the
   most trusted origin (an anchor set by hand, then the central square, then
   the array's centre) keeps its addresses, and the others are renamed onto
   it. Every measured value inside the array is kept as it was. At the rim,
   the misaddressed timepoint measured a crescent of floor beyond the array
   and missed the matching crescent inside it: the first is dropped, and the
   second is written as `clipped` with no values. The Array view then shows,
   for that timepoint, that it was relabelled and how many rim nanowells it
   has no values for. The log reports each well as it is checked and
   relabelled, and counts each cell table's rows as it rewrites them.
   The original tables are copied to
   `out/nanowells/relabel_backup/` first. Two kinds of well are listed and
   left alone. In one, two timepoints anchored equally well disagree, and
   nothing in the tables says which is right: set an anchor by hand on the
   central square at one of them, then re-run the well. In the other, no
   small step explains the disagreement: re-run the well. A relabelled well
   can still hold such a timepoint; Validate names it, and the repair leaves
   it flagged, so Review keeps warning about it and the next run of the well
   still re-analyses it. Only a timepoint the original run itself flagged is
   ever relabelled. A bubble or glare over one side of the array's rim leaves
   the tables looking just as a step off would, so when a timepoint the run
   found consistent has one side of its rim empty, Validate notes it (an
   information line, "the rim of timepoint(s) … is empty on one side") and
   changes nothing; look at that timepoint in the Array view, and re-run the
   well if its addresses really are a nanowell off.
3. If a well is genuinely missing FOV/timepoint work, **Complete this run in
   Analyze** opens the dataset there set up to finish it: the Analyze form is
   filled in from the dataset's own recorded settings (schema, separator,
   channel roles, QC options, CSV prefix — everything the original run used),
   and **Run scope** is set to **Fill in what's missing** for you. You land
   with Run scope already unfolded so you can see that choice, and a line
   across the top of the run panel naming the dataset and confirming what was
   set up, including any wells listed under **Force these wells** — those are
   wells whose images exist but whose measurements CSV is gone, which an
   incremental run would skip forever, so they are re-segmented in full.
   **Only these wells** is filled with the wells that need work — the partial
   ones and the forced ones — so the run touches nothing that is already
   whole. **Skip these wells** is emptied, and **Force these wells** holds only
   the wells this handoff names, whatever was typed there before or recorded
   by the dataset's earlier run; the same is true of every button that opens a
   dataset in Analyze (Review's *Finish this run* and *Re-run wells*, the
   import pages' *Open in Analyze*). Press Run and only the missing `(FOV, timepoint)` pairs are
   processed, merged into the existing per-well CSVs and `<WELL>_out.zip`
   archives; wells that are already complete are left untouched. Without that
   tick a plain re-run would skip every well that already has any output at
   all — which is most of the wells you need finished. If the dataset's
   settings can't be read, the handoff still happens but that same line says
   the settings were **not** loaded — check the schema, channel tokens and CSV
   prefix by hand before running in that case.

If a check fails, the findings list says why instead of emptying, and the
**Complete this run in Analyze** button disappears — the offer belonged to the report that failed, and taking
it would hand Analyze a dataset whose settings had just proved unreadable.

### Subset / Split Dataset

Use this to copy part of a dataset — some wells, some timepoints, some
FOVs, some Z-planes — into a new folder, without re-running the pipeline. Useful for
sharing one condition with a collaborator, dropping a contaminated well, or
trimming a drifted tail of timepoints.

1. Pick the **source dataset** folder. The well plate, timepoint checkboxes,
   and FOV checkboxes fill in from what's actually in that dataset, all
   selected by default (meaning "keep everything" until you narrow it down).
   Selected wells get a distinct highlight color on the picker, separate
   from any color a finished run leaves behind.
2. Uncheck the wells, timepoints, or FOVs you don't want kept, and pick a
   **destination folder** (must be new and empty). A status panel below
   shows "Ready — N well(s) selected" as you adjust the selection, before
   you've pressed anything.
3. Press **Subset**. The same well plate you picked wells with now shows
   each one being copied — locked against further clicks until the run
   finishes, so it can double as the progress view instead of a second
   plate map elsewhere on the page. A well being copied fills clockwise as a
   dial, the same way Analyze's run plate does, so you can see whether a big
   well is nearly through or has barely started; it ends as a full circle
   with a ✓, or as a plain `!` well if nothing in it matched your filter. A
   well you kept whole is the exception: it is copied as a single file, so it
   goes straight from empty to full with nothing to report in between.

**Z-planes.** When the source is a dataset that has not been analysed and its images are Z-stacks, a **Z-planes**
row lists one box per plane, numbered as you read them (1, 2, 3 …), all ticked. Unticking planes keeps only the ticked
ones in the copy; each plane keeps its original number, so cutting a stack that was already cut again keeps the planes
you see ticked. For a source whose planes are listed, unticking every plane leaves Subset and Add to queue disabled, with
"Tick at least one Z-plane." beside them (the message stays even if a folder field changes afterwards). For a dataset that has been analysed the row only says why planes cannot be cut. For a source that is another
queued job's output the row says how many planes it will hold is known only when that job runs, and unticking every
box there keeps every plane; a queued Subset that
names planes its source does not hold is refused, naming them.

Subsetting copies files rather than rebuilding them, so it runs at roughly
the speed of copying the archives yourself in Finder or Explorer. Narrowing
by well only is the fastest case — nothing inside those wells' archives has
to be touched at all — and narrowing by timepoint or FOV costs roughly in
proportion to how much you keep.

**What an analysed dataset can be cut by.** Wells, timepoints and FOVs (FOVs not on a dataset with nanowell results).
Not channels, not editing in place, and not Z-planes: asked to cut a stack down to some of its planes, Subset refuses
and says how the results were measured ("These results were measured on a max projection of planes 1 to 11. Planes
cannot be removed from under them. Subset the unanalysed dataset, or re-run after cutting."), because the measurements
describe planes the cut would remove.

#### A dataset that has not been analysed yet

The source can also be a dataset with only an `in` folder — a plate written by
**Convert OME-TIFF**, **Convert CZI**, **Convert ND2** or **Import Loose**, before
Analyze has run on it. The page then shows three more things:

- **Filename schema.** To choose timepoints, FOVs or channels, Subset has to
  know which part of each image name is which. It reads that from the plate's
  acquisition record (`in/acquisition.json`, which every converter writes). With
  no record it tries to read it from the names themselves. If neither works, or
  your images are named some other way, type the schema (for example
  `experiment:channel:well:fov:timepoint`) and its separator. The line under the
  field says where the schema came from. A typed schema that disagrees with the
  acquisition record is refused, because the record was written from the source
  file itself. With no schema at all you can still choose wells.
- **Channels.** Untick a channel to leave it out. This exists only for a plate
  that has not been analysed: an analysed dataset's measurements are per
  channel, and Subset does not rewrite them.
- **Edit in place.** Instead of copying what you keep into a new folder, remove
  what you untick from this dataset's own archives — for example to delete a
  timepoint or a channel you don't need. There is no destination, and the
  button reads **Remove from dataset**. Each well's archive is rewritten on its
  own and then swapped in, so the edit needs only that much free space, never
  room for a second copy. Nothing removed is kept anywhere, and it cannot be
  undone. A well left with no images, and any well you untick, is deleted. If
  the edit is interrupted (cancelled, or the app closed part-way), choosing the
  folder again shows a warning naming what that edit keeps, with its choices
  shown and locked, and the button reads **Finish the interrupted edit**:
  pressing it finishes exactly that edit and nothing else. Until then Subset
  refuses to copy from the half-edited folder. Edit in place is not
  offered for an analysed dataset, whose results would go on describing the
  images removed.

A subset of an unanalysed plate is itself an unanalysed plate: an `in` folder
and no `out` folder, so there is nothing to open in Review until Analyze has
run on it. The acquisition record and any nanowell anchors set by hand are cut
to the images kept. If the plate has an `INCOMPLETE_WELLS.txt`, it keeps the
lines of the wells kept, both the counts and the notes on short Z stacks; after removing timepoints, FOVs or
channels, it still describes the source and the log says so. A record left with no well is removed.

A well archive need not be flat. One made with Finder's **Compress**, which
holds each image inside a folder named for the well beside macOS's hidden
`__MACOSX` copies, is subset like any other: members keep the names they have,
and each kept measurement row is checked against the images by filename.

A dataset that spells one well two ways (`in/A1.zip` beside `in/A01.zip`, say)
is refused before anything is copied, for the reason given under
[Concatenate datasets](#concatenate-datasets).

If a well's measurements CSV was written by an older run that left the numeric
timepoint column blank, its rows are still matched against your timepoint
filter — the label column and the image filename are read as fallbacks, so the
rows and the images agree about what a timepoint is. When a subset genuinely
ends up with no measurement rows at all, the error says which of the three
reasons it was: the rows could not be read against the filter at all, the images
matched a filter the rows did not, or nothing in the source matched.

A subset does not carry the source run's record of what failed or what was
missing: that record describes the source's whole input, so a subset that
leaves out a damaged timepoint would go on reporting it. Home therefore says
the new dataset has no completeness record until you run **Validate & Repair**
on it, which writes one from what the subset actually holds. A nanowell
dataset's identity check is run again on the subset's own tables as part of the
subset (the log lists each well's verdicts), so its QC page is checked from the
start.

Timepoints keep their original hours — a subset spanning 24h–72h stays
labelled 24h–72h in the new dataset, it isn't relabelled to start at 0. Cell-
inclusion overrides carry over for cells that survive the filter (dropped for
ones that don't) and gating thresholds / sample definitions carry over from
the source, same as Concatenate. The source dataset is never modified.

### Zip Loose Folder

Use this to group a folder of loose, ungrouped TIFs (no `in/<WELL>.zip`
structure yet) into the layout Analyze reads. Analyze itself accepts only
per-well zips, so this is the step a folder of loose images or per-well folders
goes through first.

1. Pick the folder of loose TIFs, then describe their filenames. The separator
   box and the position dropdowns are the same control as
   [Analyze → Filename schema](#2-filename-schema) — the same field vocabulary
   in the same order, so the schema you build here is the one Analyze will use
   on the result. A readout below it shows how the files split into
   wells × FOVs × timepoints × channels, updating on every keystroke, so a wrong
   separator or schema is obvious before you convert rather than partway
   through. A schema the run would reject — no **Well** field, or two of them,
   or no **Channel** — says so under the control and holds **Zip folder**
   disabled instead of scanning every file and grouping none of them.

   When nothing comes back, the readout says *which* of the three reasons it
   is, because two of them are not about the schema at all: the folder holds no
   images; its images are one level down, in per-condition subfolders (this tool
   reads only the top level); or the images are there and the schema does not
   describe them. **Zip folder** stays disabled while the answer is nothing, and
   the readout names a couple of the files that did not match — usually enough
   to spot a wrong separator at a glance.

   **Per-plane files.** If a microscope wrote one file per Z-plane
   (`exp_GFP_A01_f0_t0_z01.tif`, `…_z02.tif`, …), put **Z plane** at the position
   that numbers them. The readout then adds `11 Z-planes per image, stacked into
   one file each` (or `9 to 11 Z-planes per image…` when images differ in depth),
   and the run writes each image's planes as **one multi-page TIF** in the
   archive, named like the files without the Z position (`exp_GFP_A01_f0_t0.tif`),
   in plane order by number (`z2` before `z10`; plane 0 is honoured when your
   numbering starts there). The Z step is not in a file name, so the stacks record
   none. An image that lacks some planes the others of its channel have is
   written with the planes it has, never padded, and the log and the closing
   summary say how many such images there were (`A01 GFP f0 t0: 3 of 4
   Z-planes`). A file whose Z position holds no number is left alone and counted
   with the files that did not match the schema. Two files that claim the same
   plane of one image (`z3` and `z03`), or channels numbered from 0 and from 1,
   are refused before anything is written or deleted, and the readout names them.
   The readout and the closing summary say whether planes are numbered from 0 or 1. With **Group in place**, the
   plane files are deleted only after each stack has been read back out of its
   archive and every plane compared, pixel for pixel, with the file it came from.
   The archives follow the schema without the Z position, because the planes are
   now inside each file.

   **Multi-page files.** Whatever the schema, the readout reports `Multi-page
   TIFs: 11 planes each` when the files it samples already hold several pages
   (the header is read, not the pixels). Under a schema that has a Z position
   that is a stack of stacks, so the page says `… already holds 11 planes, and
   the schema names a z slot. Remove z from the schema to keep these files as
   they are.` and **Zip folder** stays disabled.
2. By default the result is written to a **new destination folder** you pick,
   leaving the loose TIFs exactly where they are. It has to be a different
   folder from the source, and one that doesn't already hold a dataset — the
   field says so under itself either way. Check **Group in place** instead to
   group the files directly in the source folder and delete the loose TIFs once
   each well is safely zipped. The archives go into an `in/` folder inside the
   source (or stay where they are when the source is itself named `in`), which
   is the layout Analyze reads; an archive already in `in/` under the same name
   is never overwritten — the run fails naming it instead. Checking it
   shows an explicit warning under the checkbox spelling out that this deletes
   the originals and can't be undone, and the destination field (unused in this
   mode) stays visible but greyed out rather than disappearing. You're still
   asked to confirm before anything is deleted, and that confirmation names the
   folder, how many files and wells it is about to zip, and how many files it is
   leaving alone. Once an in-place run succeeds, **Zip folder** goes dark — the
   folder holds archives now, not loose images, and a second run would replace
   the result with a failure.

   **Group in place also converts well folders that were already there.** The
   scan above it looks at loose TIFs only, but the in-place run zips — and
   deletes the TIFs of — every `A01/`-style subfolder in the source, not just
   the wells it groups out of the loose files. That is deliberate: it leaves the
   folder in one uniform ready-to-run layout, and it is what lets a run that was
   interrupted be started again, since the wells it already grouped have no
   loose TIFs left to find. So the folders are named rather than skipped: as
   soon as you tick **Group in place**, the readout adds a line listing them, the
   confirmation dialog repeats it above the delete warning, and the run's own
   summary says how many of the wells it produced came from folders that were
   already in the source rather than from loose images.
3. As soon as the scan finds any wells, a status panel appears below showing
   a "Ready — N well(s) to zip" plate preview. Press **Zip folder** and
   that same plate fills in as each well is zipped, the same graphical
   progress view Analyze itself uses. On success, **Open dataset in Analyze**
   sends the resulting folder there.

Files that don't match the schema are left alone and reported rather than
guessed at; a broken symlink is skipped rather than crashing the conversion
(a new-destination run says how many in its log).

### Merge Plates

Use this when the *same plate* imaged in two separate sessions isn't what
you have — instead, you have **two different plates** you want to treat as
one 96-well dataset (e.g. two 24-well runs of different conditions). This is
the well-axis counterpart to Concatenate, which joins the same plate across
time.

1. Fill in **Dataset 1 + Dataset 2 = Destination**, the same way as
   Concatenate.
2. If the two plates used any of the same well positions, the merge refuses
   — a well in both datasets is treated as two different samples, not one to
   stitch together. Check **Place dataset 2 starting at well** and enter a
   well (e.g. `E01`) to shift all of dataset 2's wells as a block to start
   there, landing on free positions. If the two plates are already disjoint,
   leave it unchecked — nothing needs remapping.
3. Once both folders (and any remap) are valid, a status panel appears below
   showing a "Ready — N well(s)" plate preview, with dataset 2's wells shown
   at their remapped positions if you checked the block-placement option.
   Press **Merge** and that same plate colors dataset 1's wells and dataset
   2's wells differently as the merge progresses — dataset 2's wells also
   carry a small "2" marker so the two are distinguishable even without
   relying on color.

Two plates analysed with different settings are refused, and that includes the Z handling: a plate measured on the max projection
cannot be merged with one measured on the mean projection, or on another plane. The message names both (*These datasets were measured
differently: Dataset 1 on max projection, Dataset 2 on mean projection. Re-run one so they match.*). Plates measured the same way over
different plane ranges are not refused.

The Z step is part of the calibration: two plates whose records state two different spacings between planes are refused, saying
so. A spacing recorded for only one of them is not a conflict; the merged record states none, and the page says so. Plates of a different number of Z-planes, or one whose stacks were kept and one whose were max-projected at import, are
joined, and the page says so before you merge (*Dataset 1 has 11 Z-planes and dataset 2 has 9 Z-planes.*): above the status panel it
states each dataset's planes, spacing and (for an analysed dataset) what it was measured on. A plate converted before Z was
recorded merges with one converted after. If both plates have wells still measured on the first plane of each stack, the
merged plate lists the wells of both, dataset 2's at their new positions. The merged plate's saved Z settings leave blank any of the planes' range, stride, depth or step that the two
plates do not share, so they never state one plate's range for the other's wells.

When nothing needs remapping, the merge is a pure copy — nothing about a
well's images, measurements, or filenames is rewritten. When wells are
remapped, every value tied to that well moves together: the images' file
names, the measurements' `well` column, the archive names, and any saved
cell-inclusion overrides. Gating thresholds carry over from dataset 1 (same
"set under dataset 1's imaging conditions, worth reviewing" caveat as
Concatenate); sample definitions from both datasets are merged, with dataset
2's group/replicate-set names disambiguated rather than overwritten if they
happen to share a name with one of dataset 1's. Neither plate's record of what
its run failed or left missing is carried, since each describes one plate only:
Home says the merged plate has no completeness record until you run
**Validate & Repair** on it.

It refuses when the two datasets weren't analysed the same way (same checks
Concatenate applies), when a remap target isn't a valid 96-well position, when a
remap would push a well past the edge of the plate, or when either dataset
spells one well two ways (see
[Concatenate datasets](#concatenate-datasets)), or when their acquisition
records cannot be merged — only one dataset has one, or the two disagree about a
timepoint's start or calibration. All of these are found when you choose the
datasets, before anything is written. Timepoints
differing between the two plates is only a warning, not a refusal — the
merged plate is legitimately ragged in that case, and plots will show gaps
for the combinations one plate doesn't have.

It also refuses when a remapped well holds an image whose filename does not
match the dataset's schema closely enough for the well token in it to be
rewritten — a name with the wrong number of separator-delimited fields, or one
naming a different well than the folder it sits in. Such a file would land in
the destination well's archive still labelled for the plate position it came
from, and nothing downstream could tell that apart from a correct merge, since
Review matches a measurement row to an image by filename. The message names the
file, both wells, and what is wrong with the name, so you can fix or remove it —
or merge that well without remapping it. Files that were never images —
`.DS_Store`, an editor's backup, a `readme.txt` you put in an archive on
purpose — carry no well token, are not this tool's business, and pass through
under their own names.

### Watch Folder

Waits for a folder to finish receiving files, so the jobs queued after it run
as soon as an acquisition is complete — without anyone checking on the
microscope. Put it first in a chain in the Job Queue: **Watch Folder**, then a
conversion, then Analyze.

1. Choose the **Folder to watch** — where the microscope, or a copy from
   another machine, writes the acquisition. It may not exist yet; the watch
   waits for it to appear.
2. Set **Settled after no change for (minutes)** — how long the folder must go with no
   file added, removed, growing or being modified before the watch counts it
   as finished. Make it longer than the longest pause the acquisition takes
   between writes, such as the gap between two timepoints. 5 minutes by
   default.
3. Leave **Wait for new files before counting** on to watch an acquisition
   that has not started yet: the countdown starts only once something in the
   folder changes, so files already there from an earlier run do not count.
   Turn it off to process a folder that is already complete — it then settles
   after one quiet period.
4. **Give up after (hours, 0 = never)** fails the watch, and holds up the jobs
   after it, if the folder has not settled in that long. 0 waits indefinitely.
5. Press **Add to queue** (or **▶ Start watching** to watch without the queue).

The status line under the buttons counts down: "Receiving files — 3 files,
quiet for 1:20 of 5:00." The folder is looked at every few seconds by listing
its files' names, sizes and modification times, which works on network shares
and USB drives where the operating system's change notifications often do not.
Files that the operating system or a file browser leaves behind — `.DS_Store`,
`._` sidecars, `Thumbs.db`, Office `~$` lock files — and anything in a hidden
folder are ignored, so opening the folder in Finder to look at it does not
restart the countdown.

A watch fires once. To process the next acquisition, queue the chain again —
a [recipe](#job-queue) does that in two clicks. A running watch does not hold
up other work: it runs beside the queue's jobs on this computer, and its row
in the queue shows the same countdown as its page. **⏸ Pause queue** pauses a
watch rather than cancelling it — the jobs after it keep waiting. Only one watch
runs at a time, though: a second Watch Folder job waits in the queue until the
first has settled, so two acquisitions running at once are watched one after
the other.

A queued watch remembers when it first started. If you pause it, or the app
closes or crashes while it is watching, starting the queue again resumes it
and counts every file written since it first started — so an acquisition that
finished while the app was down settles after one quiet period instead of
waiting for a change that already happened. (This compares the files'
modification times with this computer's clock; on a file server whose clock is
far behind, a resumed watch can still wait for a new change — then choose
**Edit…**, untick **Wait for new files before counting**, and save.)
**Retry** starts a watch over, waiting for new files again.

**Converting what lands in the watched folder.** Queue the conversion as usual
— set its page up on an earlier acquisition from the same protocol, so the
plate layout and channel roles are right, and set its **destination** to a
folder named after the watched one (watching `run7`, convert into
`run7_dataset`; the page suggests a name taken from the earlier file, which
would already hold that plate) — then on its row choose **Input from ▸** the
Watch Folder job. When the conversion starts it is handed the
watched folder and chooses the file itself: Convert ND2 and Convert OME-TIFF
use the one `.nd2` / `.ome.tif` file in the folder (in any subfolder), and the
job fails naming what it found if there is none or more than one, rather than
converting one of several plates; Convert CZI reads every `.czi` in the folder
as one plate, as it does when you pick a folder on its page. **Zip Loose
Folder** can take the watched folder as its source in the same way, for loose
TIFs.

### Automation

Everything about running work unattended is on one page, **Automation**, in
three tabs:

- **Queue** — the jobs: what is running now and what runs next (the
  [Job Queue](#job-queue), below).
- **Recipes** — the plans: chains of jobs saved to apply to each new
  acquisition ([Recipes](#recipes)).
- **Runs** — the record: every time a recipe was applied, how far it got and
  its log, kept after the jobs are cleared from the queue.

Each leads to the next: applying a recipe adds its jobs to Queue and takes you
there; a job queued from a recipe opens its run in Runs (**Recipe log…** in its
**⋯** menu); a recipe shows how often it was applied, and **Show runs** opens
Runs filtered to it.

### Job Queue

Lines up Analyze runs and Datasets-tool runs to work through unattended,
instead of babysitting each one.

**Adding a job** — three routes, all equivalent:

- **Add job** on the Job Queue page lists Analyze and every Datasets tool, and
  your saved recipes under **From a recipe**. While the queue is empty it is
  the button in the middle of the page; once a job is queued it moves to the
  row at the top. Pick a tool and
  All-Well takes you to that tool's page with a strip across the top saying
  you are setting up a queued job; fill the page in as usual and press **Add
  to queue**. Picking **Analyze** switches to the Analyze pane, where every
  option on the form is yours to set; **Add to queue** checks the form the
  same way **Run Pipeline** does (a missing input folder or a bad value is
  named and nothing is queued — the strip itself then says "Not added to
  the queue" and why, and the full list is under **Run Pipeline**), then
  brings you back to the Job Queue.
  **Cancel** brings you back without queueing anything.
- **Add to queue** beside any Datasets tool's own run button, which queues
  whatever that page currently holds.
- **Add to queue** beside Analyze's **Run Pipeline** button, which captures the
  whole Analyze form — every option, not just the input folder.

**Queuing an Analyze run whose input does not exist yet** — for example, one
that analyses what a converter earlier in the queue will produce:

- Tick **Detect schema & channels at run time** under *Filename schema*. The
  schema picker greys out: when the run starts, All-Well reads the filename
  schema and the channels from the input's filenames, as **Detect from
  filenames** does. When the job runs after a converter, the converter's own
  file naming and the channel roles you picked on its page are used instead of
  a guess.
- The channel that is segmented is the *Segmentation channel* you set, if the
  input has it; otherwise one is chosen from the channel names (a nuclear stain
  such as DAPI or Hoechst). Label-free runs segment the phase/brightfield
  channel. For Cellpose with a cell-body model, name the cell-body channel —
  a channel chosen from the names would be a nuclear stain, so the run refuses
  to guess.
- The input folder may be one that has not been written yet, or blank if you
  are about to link the job with the row's **Input from…** menu. A blank job
  that is never linked says so on its row, and fails when it starts. The
  easiest way to set one up is **New job using this output ▸ Analyze…** on
  the earlier job's row (below), which fills the input in and ticks **Detect
  schema & channels at run time** for you.
- If the layout cannot be read — a single-channel plate, no image files, no
  channel that can be segmented — the job **fails and says why** rather than
  running with the form's values. It also fails if an option that names a
  channel (an smFISH mark, the cytoplasm channel, the Cellpose nuclei channel,
  a label-free phase channel) names one the input does not carry.
- What was detected is written to the Analyze log when the run starts and
  shown on the finished job's row in the Job Queue.

**Looking at a job** — click its row and All-Well takes you to that tool's
page. What you find there depends on the job:

- A **running** job's page is left exactly as it is and simply shown, so you
  land on that run's own live progress — its dashboard and its plate filling
  in. Nothing is written to the page, because those fields *are* the progress
  display.
- Any **waiting or finished** job has its settings loaded into the page first,
  so you arrive looking at what that job will run.
- If the tool is busy with a *different* run, the click is refused and says so
  — its page is describing the run in flight, and loading another job's
  settings over it would misdescribe both.

**Changing a queued job** — open the row's **⋯** menu and choose **Edit…**.
The job's tool page opens with all of its settings restored and the same
strip across the top; change what you came to change and press **Save
changes**, and the job is updated in place, keeping its position in the
queue. **Cancel** leaves it exactly as it was. Editing is refused while that
job is running, or while that tool is busy with a run of its own, and while
you have a job open for editing All-Well will not let you click another row
onto the same page underneath it.

If the page cannot show everything the job holds — most often because the
dataset it points at has moved, so Subset cannot rebuild its timepoint and
FOV lists — All-Well says which settings are missing before you save, since
saving would otherwise quietly widen the job to everything. Editing a job
that has already finished is allowed, and says so: it updates what the job
would do, but the job does not run again until you choose **Retry**.

**Why a job failed** — a failed or cancelled job's row leads its second line
with the reason ("Failed — …"); hover it for the whole message, or choose
**Why it failed…** from the row's **⋯** menu to read all of it in a window you
can select and copy from.

The **⋯** menu also offers **Duplicate** (a copy directly below — the
quickest way to queue the same operation over several plates, or to try one
setting differently on the same input), **Retry** on a job that ran and
failed, was cancelled or finished, **Input from** (below), **New job using this output** (below),
**Move up** / **Move down**, and **Remove from queue**. A row can also be
opened with **Enter** once it has keyboard focus, and its menu with the
**Menu** key or **Shift+F10**.

The queue works through the jobs in the order shown, and never starts on
its own — press **▶ Start queue** to begin, and **⏸ Pause queue** (the same
button) to stop: a running Analyze job is wound down so it can resume where
it left off, and a running Datasets tool is cancelled.

**One job at a time — except a remote Analyze.** Jobs on this computer run one
at a time, because each works it hard and two at once would each be slower.
An Analyze job set to run on a remote host does its work there, so it can run
beside one job on this computer — converting the next plate while the last
one is analysed on the cluster, say. Its row says which host it runs on
("runs on “cluster”"). Two jobs never run together when they share a folder:
a remote Analyze waits for a conversion above it that writes the folder it
reads, linked or not, and a job below it that writes the folder it is
reading waits for it to finish. A remote and a local Analyze also take turns,
since they share the Analyze pane.
A **Watch Folder** job only looks at its folder every few seconds, so it
runs beside everything else rather than taking this computer's turn; a job
that writes into the folder being watched waits for the watch to finish.

**Recipes — queue the same chain again on the next acquisition.** Once a
chain is set up the way you want it — Watch Folder → Convert → Analyze, say —
open any of its jobs' **⋯** menu and choose **Save chain as recipe…**, and
give it a name. The recipe keeps every job in the chain, how they are linked,
and their settings. To use it, press **Add job** on the Job Queue and, under
**From a recipe**, choose **Apply “*name*”…**, then choose the folder (or, for a chain that
starts with Convert ND2 or Convert OME-TIFF, the file) to run it on. The whole
chain is queued, linked as before. Everything else about recipes — their
steps, renaming, copying, sharing, deleting, and every run's log — is on the
[Recipes](#recipes) tab (**Add job**, then **Manage recipes…** under *From a recipe*).

Paths in the recipe follow the input you apply it to. The original input, a
path inside it, and a path beside it **named after it** are rewritten for the
new one: a destination `/scope/run7_dataset` saved from `/scope/run7` becomes
`/scope/run8_dataset` when the recipe is applied to `/scope/run8`. Any other
path, such as a shared reference plate in the same folder
(`/scope/reference_plate`) or a calibration file elsewhere, is kept as it was.
A step that writes a new folder must name it after the input; a recipe whose
conversion writes to, say, `run6_dataset` while watching `run7` is refused when
you save it, because every use of it would write into that one folder.

What belongs to one acquisition rather than to the protocol is worked out when
each job runs instead of being saved: a conversion's experiment name is taken
from the new file's name, its timepoint selection by name is cleared (each
file names its own timepoints; the every-Nth-timepoint setting is kept), its
ticked Z-planes are cleared (each file holds its own planes; the every-Nth
Z-plane setting and the Z stacks choice are kept), and an
Analyze job reads its filename schema and channels from its input when it
starts, as **Detect schema & channels at run time** does. Analyze's list of
wells to redo and its Force re-run are left out. The well selection, the plate
grid, the channel roles and every other setting are kept. Applying a recipe
says what it left out. A chain — every job linked to the one you save from,
in either direction — can be saved as a recipe only if it starts from one job
(two watches feeding a Concatenate have two inputs, whichever of the three you
save from) and that job has its input set. Every job queued from a recipe says so on its row ("recipe “Nightly” · step
2/3"), and **Recipe log…** in its **⋯** menu opens that run in the Runs tab.

### Recipes

The **Recipes** tab of Automation keeps the plans themselves; the Queue tab
holds the jobs a plan becomes, and the Runs tab what each use of one did.

- **The list** — every saved recipe. Choose one to see its **steps** in order,
  each with its settings and where its input comes from ("source from step
  1"). Paths that follow the input are written as ‹input›, ‹input's folder› and
  ‹input name›; a fixed path is shown as it is.
- **Apply to…** queues the recipe on a folder or file you choose, as the
  queue's **Add job** menu does under *From a recipe*, and takes you to the Queue tab.
- **Rename…**, **Duplicate** (a copy to change), **Export…** (a file to send
  to a colleague or another computer), **Delete…** (jobs already queued from it
  are not affected). **Import…** adds an exported recipe; one with the same
  name as yours is imported as "*name* (2)" rather than replacing it, and a
  file from a newer version of All-Well, or one that is damaged, is refused
  with the reason.
- **Open the result in Review when the last Analyze step finishes** — tick
  it, and every run applied from then on puts its analysed result in front of
  you when it is ready, carefully, since nobody may be expecting it:
  - **nobody is using the app** (the mouse has not moved for two minutes, or
    another application is in front): it loads the result and switches to
    Review;
  - **you are working in Analyze or Datasets**: it loads the result in Review
    behind you and leaves the window where it is;
  - **you are reading another dataset in Review**: it leaves Review alone,
    since loading would replace what you are reading, and says the result is
    ready — on screen, on the Analyze job's row and in the run's log.

  What it did is written on the Analyze job's row and in the run's log. A
  recipe with no Analyze step has nothing to open, and the box is greyed out.
- Under the steps, how often the recipe was applied and how its last run
  stands; **Show runs** opens the Runs tab filtered to it.

**The Runs tab** lists every time a recipe was applied — all recipes, or one
chosen in **Recipe** — newest first: when, to what, how many steps are done,
and how it stands (waiting, running, paused, interrupted, failed, cancelled,
done). A recipe since renamed or deleted keeps its runs, under the name it was
applied with. Choose a run to read its **log**: when
  it was applied and to what, when each step started and on which folder,
  when the watch began receiving files and settled, which file the conversion
  chose, how each step ended and what it wrote, any pause, retry or removal,
  and any app restart that interrupted it. The list and the log update while
  the run is going.

Recipes are saved in `job_recipes.json` beside the queue, in the app's folder
(`~/.allwell` on macOS and Linux, `%LOCALAPPDATA%\allwell` on Windows), and
each run's log in `recipe_runs/`, one file per run, written line by line as
things happen — so a crash loses at most the line being written, and the log
stays after the run's jobs are cleared from the queue. A run applied under a
name you later renamed keeps its old name in its log.

**A run you start on a tool's own page joins the queue.** Press **Run** on
Analyze or any Datasets tool and the run appears in the Job Queue as a
running job, above every job still waiting, marked "started on its own
page". Jobs you queue after it wait for it as they would for any queued job
— and run when it finishes, once the queue is started — and you can link
one to its output with **Input from**. Its row records how it ended. If the
app is closed while it runs, it comes back **cancelled** rather than
resuming from the queue: resume it on its own page (Analyze offers it
there), or choose **Retry** on its row. While two jobs run, **■ Stop job** reads
**■ Stop both jobs** and cancels both; to cancel one, choose **Stop this job**
from that row's **⋯** menu. Either way the queue pauses. Queued
jobs persist across app restarts, but a relaunch always comes up paused —
you always decide when unattended work resumes. If a restart interrupted a
job, the page says so above the list when it next opens.

Each row names what the job actually runs — "Subset — plateA → plateA_sub",
"Analyze — plate7" — with a status chip (pending / running / succeeded /
failed / cancelled / blocked / interrupted / suspended) and, underneath, the
folders it works on, the job it waits for, and its latest message. That
second line is shortened with "…" when it does not fit; hover it for the
full text. Every row is numbered by its place in the queue ("1.", "2.", …),
and the menus that name jobs use the same numbers, so "3." is always the
same job. A running job also shows a moving progress strip.

Drag a row by its handle at the left to reorder it, or use **Move up** /
**Move down** from the menu. The whole row is a click target — hover it and
the pointer changes to say so — click it to open that job on its own tool's
page (without running it) so you can double-check what it will do.
Reordering a job ahead of one it depends on, or removing the job currently
running, is refused, and All-Well says why. The move actions disappear once
a job has reached a final outcome, since there is nothing left to reorder.

Above the list, a one-line summary counts what is in each state, and **Clear
completed** removes every job that ran — succeeded, failed or cancelled —
leaving pending, running and blocked ones alone. A failed or cancelled job
that blocked jobs are still waiting on is kept too, and All-Well says so
("Kept “…” — 2 job(s) wait on it; Retry it to release them"): its **Retry** is
what releases the chain.

**Clear all** next to it empties the queue: every job that is not running goes,
including the ones still waiting and the paused or interrupted ones. It asks
first, says how many of each state it will remove, and defaults to **No**. A
running job is left where it is (stop it first to remove it), the output any
job already wrote stays on disk, and a paused or interrupted job can no longer
be resumed from here once cleared. The button is greyed out when there is
nothing it would remove.

**Queuing the next step before the first has run.** Every job's **⋯** menu has
**New job using this output**, which sets up a job that works on what this one
will write — before it has written anything:

- **Analyze…**, **Validate…** or **Subset…** of this job's output (an
  Analyze job is not offered Analyze of itself).
- **Concatenate with ▸** or **Merge plates with ▸** another queued job's
  output, or a folder you pick on the page. This job's output becomes
  dataset 1 and the one you name becomes dataset 2. The jobs this one reads
  from, and those that read from it, are not offered — combining a dataset
  with its own source is never meant.

The tool's page opens with the strip across the top. Each input that comes
from a queued job shows the folder that job is set up to write, marked **⧗**
and naming the job, with a note that it is not written yet. Set the rest of
the page as usual — a destination, a gap, the wells to keep — and press **Add
to queue**. The page's own run button stays greyed out while an input is
marked ⧗ (Analyze's **Run Pipeline** says why instead), because there is
nothing there to run on yet — or worse, something an earlier run left behind.

- **Swap dataset 1 and 2** under the Concatenate and Merge plates fields
  exchanges the two, together with which job each comes from. For a
  Concatenate, dataset 1 is the one whose timepoints come first.
- Browse to a different folder for an input and that input stops waiting on
  the job; it uses the folder you picked.
- **Starting from the tool's page works too.** Every dataset input on the
  Datasets pages has an arrow on its **Browse** button, and Analyze has a **▾**
  beside its own: **Output of a queued job ▸** lists the queued jobs by number.
  Picking one fills the field with the folder that job will write, marks it
  **⧗** and shows the strip, exactly as **New job using this output** does —
  so a Concatenate of two queued conversions can be set up entirely from the
  Concatenate page. Jobs that failed, were cancelled or are blocked are not
  listed, since their output is not coming; when nothing can be, the menu
  says so.
- The page's own **Add to queue** does the same as **Add to queue** while the strip
  is showing, so the job keeps waiting on the jobs it reads from.
- Concatenate's gap, left untouched, is worked out from the two datasets'
  acquisition times when the job runs. Whether dataset 2 can be added in place
  is also checked then.
- **Subset** offers the wells the earlier job is expected to write — for a
  conversion, the wells its page mapped the plate to; for a Concatenate or a
  Merge, both datasets' wells together. Timepoints and FOVs it cannot know
  yet say *All — known only when it runs*. Leaving every well ticked keeps
  every well the job actually writes. If the job names a well, timepoint or
  FOV that the real output turns out not to hold, it **fails and names
  them** rather than copying less than you asked for.
- **Analyze** takes the file naming and channel roles from the conversions
  earlier in the chain — through a Concatenate or Merge of two conversions too,
  as long as both were set up with the same channel roles — and ticks **Detect
  schema & channels at run time**, so the real files are still checked when it
  runs. When you add the job or cancel, the Analyze form goes back to exactly
  what it held before.
- Editing a queued Subset whose source is still to be written keeps the
  timepoints and FOVs it names, even when which others exist cannot be known
  yet; untick them all to keep every one.

For example, to convert two scans of one plate, join them into one timelapse
and analyse it: queue both conversions, choose **New job using this output ▸
Concatenate with ▸ (the second conversion)** on the first one and add it,
then **New job using this output ▸ Analyze…** on the Concatenate.
Start the queue and the four jobs run in order, each reading what the one
before it wrote.

**Linking an existing job** to another's output works from the other end.
Open the **⋯** menu on the job that should read the output, choose **Input
from**, and pick the job whose output it reads; **Nothing (use the folder on
its page)** in the same submenu breaks the link again. Concatenate and Merge
plates, which take two datasets, have **Dataset 1 from** and **Dataset 2
from** instead, so each dataset can come from a different job (the job already
feeding one dataset is not offered for the other). Jobs in these menus carry the
same numbers as the rows, so two copies of one job can be told apart. Jobs
above it are listed first; jobs below it follow, marked **(moves this job
below it)** — a job cannot run before the one it reads from, so choosing one
moves this job to just under it. That is how a conversion re-added at the
bottom of the queue is linked to an analysis already waiting above it. A job
that reads from this one is never offered, and when no job can be the input
the submenu says so. The converters and Zip loose read files, not
datasets, so they have no **Input from**. The second job's input folder is
filled in only once the first one finishes, not when you queue it — so you can
queue a Subset and a Validate of its result together, without knowing yet
where that result will land. A job's row says where its input comes from:
"input from “…”", or on a two-dataset job "dataset 1 from “…” · dataset 2 from
“…”". A job that reads from two others starts only once both have finished.

If a job fails, everything chained after it is marked **blocked**, not
failed — those jobs never ran. A blocked row starts its second line with why,
naming the job in the way: "Blocked — waiting on “Convert CZI — day2…”, which
failed". Further down a chain it names the job that actually went wrong: an
Analyze after a Concatenate after a failed conversion reads "waiting on
“Concatenate…”, held up because “Convert CZI — day2…” failed". A job that reads from two jobs is blocked when either one fails, and
goes back to pending once neither is failed — by retrying the failed job, or
by pointing that input somewhere else with **Dataset 1 from ▸ Nothing** or an
edit. Linking a job to one that has already failed blocks it at once, rather
than leaving it waiting. **Retry** on the *failed* job puts it back in the
queue and returns everything it blocked to pending, so a whole chain recovers
in one step; a blocked job has no Retry of its own — it never ran, and the job
that stopped it is still there to fix.

**Retrying a job whose output was already used.** When jobs that read from a
job have already finished, its **Retry** becomes a submenu: **This job and
the N job(s) that use its output** puts them all back in the queue, so the
chain runs again end to end; **This job only — mark those out of date** keeps
their results but starts their second line with "Out of date — “…” was run
again after this finished", since what they describe no longer exists.
Retrying an out-of-date job clears the mark.

**Duplicating a linked job** keeps its links: the copy waits on the same jobs
as the original (and is blocked with it if one of them failed). To point the
copy at another dataset, use **Input from ▸ Nothing** or Browse on its page.

Removing a finished job hands its folder to the jobs that read from it.
Removing one that never wrote its output — still waiting, failed or cancelled
— leaves the jobs that read from it **blocked**, saying that job was removed,
until you choose their input again (**Input from**, **Dataset 1 from**, or an
edit). They are not released onto the folder they were set up with, which
nothing will now write — or which a failed job left half-written. Stopping the currently-running job pauses the queue
rather than skipping ahead to the next one, so a run you meant to cancel
cannot be silently followed by one you did not get to review.

A queued run proceeds without the confirmation dialog its own page would
normally show for a destructive step (resuming into a partially-written
destination, or grouping loose TIFs in place) — there's no one there to
answer it, so queuing a job is an implicit "yes, go ahead" for whatever that
step would have asked.

---

## Using All-Well from a phone

If you reach the PC that runs All-Well from your phone — RealVNC, Microsoft
Remote Desktop and similar viewers resize the Windows desktop to your phone's
shape and shrink it to fit the screen — switch to **phone layout**. It is the same
window with the same data: one column instead of a sidebar beside the page, text
and plots sized for the phone, and buttons big enough for a thumb, whatever
resolution the remote desktop has. Switching never touches a run in progress.

**Turning it on.** Tap the phone icon among the small buttons at the top right of
the window, just left of ⓘ (help). If All-Well notices the screen has turned phone-shaped (too
small for the desktop window, or a phone's long proportions either way up), a
strip across the top offers the switch — tap **Switch**, or **Not now**. It never
switches on its own.

**Rows of buttons stay on one line.** Where a row of commands is wider than the
screen — a server's Edit / Test / Bootstrap / Storage / Delete, a page's foot, the
Image Table's strip — the buttons that fit stay as buttons and the rest are under
**⋯** at the row's end; a destructive one such as **Delete** is the first to move
there, and a page's main action (Convert, Start queue, Generate) always stays. With
room for all of them, at a desk or with the phone turned, every button shows and
there is no ⋯.

The switch takes a few seconds while every control is redrawn at the new size; a
*Resizing for your screen…* sheet covers the window meanwhile, and taps made then
are ignored rather than landing on whatever is underneath. Turning the phone does
the same, once, for the new shape.

**On the iPhone Duo**, phone layout works folded and unfolded, and All-Well
recognises both screens and offers phone layout on either, whichever way the
phone is held, and at any display scale the remote desktop uses (100 %,
125 %, 150 % and so on). If the remote desktop is set to a resolution other than the
Duo's own and no offer appears, tap the phone icon to switch. Buttons stay a
thumb's size and text stays at the chosen text size on each — an icon button as
wide as it is tall. A number box has no up/down arrows on a phone: tap it and
type the value. A greyed control
says why when you tap it: the reason you would see by hovering at a desk
appears beside it for a few seconds.

- **Folded**, the screen is a little wider than a regular phone's and laid out
  like one: one column, the controls at the bottom.
- **Unfolded**, the page's **⚙ Controls** are docked in a column on the left,
  beside the plot, so you can watch the plot change as you change them. The
  column follows you from page to page; **Hide controls** at the bottom hides
  it and **⚙ Controls** brings it back. The ☰ sidebar slides out as a panel
  along the left, **›** (Forward) sits beside **‹** in the top bar, and held
  sideways the top bar keeps its full height.

Folding or unfolding re-sizes the window once, like turning the phone. An iPad
(or a 4:3 monitor) is not offered phone layout: either way up, its screen holds
the desktop layout.

**On a tablet or laptop.** Phone layout can be switched on from the phone icon on
any screen. A screen that is not a phone's shape — a 16:9 or 16:10 Windows
tablet, a laptop — is sized as a tablet rather than as a big phone: buttons and
text are drawn at their ordinary size (on a 1280 × 720 screen a button is 44
pixels tall, not 101), so pages such as Analyze ▸ Progress fit on the screen and
the ⚙ Controls panel takes about a third of the width when the screen is held
sideways. Seen through a remote-desktop viewer, an older 16:9 phone (an iPhone
SE) is sized the same way, so its text is a little smaller than on a longer
phone; use **Text size** in **⋯** to make it larger.

**Getting around.** The top bar holds:

| Control | What it does |
|---|---|
| **☰** | Slides the sidebar out over the page from the left: the dataset, every section (Home, Plotting, Statistics, …) as a grid of tiles, the well plate and saved selections, just as at the desk. For picking wells, **Wells** in the bottom bar (below) is quicker. Its top line shows the well and nuclei counts the desktop's status bar shows. Tap wells as usual — the sidebar stays out while you pick several; a row or column label selects the whole row or column (except on the smFISH page, which picks one well at a time). Tap a section, **✕**, or the dimmed page at the right to slide it away. In Datasets it holds the tools. Analyze has no sidebar in phone layout — its form is the page — so **☰** is not shown there. |
| **Review · Analyze · Datasets** | Switches mode, as on the desktop. |
| **‹** | Back to where you were before — the previous page, page tab or mode, as on the desktop. Greyed out when there is nowhere to go back to. A screen reader names it *Back to the previous page*. |
| **⋯** | **Text size** (S, M, L), **Reload dataset**, **Help**, **App log**, **Forward ›** (where **‹** came from; greyed out when there is nowhere to go forward to), and **Desktop layout** — the way back. A **!** on it means the app log has something new. Holding the phone sideways, **›** sits beside **‹** in the bar instead. |

In Review a bar along the bottom of the screen — where your thumb already is —
holds:

| Control | What it does |
|---|---|
| **Bar Plots ▾** | Picks a page within the section you are in (Bar Plots, Line Graphs, Heat Map, …). To change section (Home, Statistics, Image Browser, …), use **☰**. In a section with no pages to pick between (Saved Cells, Saved Plots, Spatial, Statistics) the same place shows the section's name as a title. |
| **Wells** | Slides the well plate and its **All** / **None** up from the bottom, with the plot still in view above them: tap wells and watch them appear in the plot. A row or column label selects the whole row or column. The button shows how many wells are selected (**Wells · 4**); **Close**, at the panel's top right, or the button again puts the plate away. On pages that do not pick wells (Home, Statistics) the button is greyed out. |
| **⚙ Controls** | Slides the **inspector** up from the bottom, with the plot still in view above it so you can watch it change. It has the desktop's tabs: **Data** — the page's controls (channel, property, timepoints, threshold, …), one per row with its name on the left and its value on the right; a row ending in **›** opens that choice's options as a page of the same panel — **Appearance** (the page's display options and its figure's style) and **Detail**. **‹** goes back a page and **Close**, at the top right, puts the panel away. Nothing opens on top of it. A page of settings long enough to need it (a table of pairs, an editor) takes the full height, and so does a plot's **Appearance** tab, whose list of settings scrolls above its **Reset · Save preset · Export…** row. |
| **Share ▾** | The page's menu of commands: save the figure, copy it, save its data. Greyed out on a page with nothing to share. |

**Wells** and **⚙ Controls** both rise from just above the bar, and the button
you tapped stays where it was, shown as pressed, so the same tap puts the panel
away; opening one puts the other away. The four buttons are in the same place on
every page — one a page cannot use is greyed out, never removed. Saved
selections, and the extra panels some pages add under the plate, stay in
**☰**. The Heat Map's **Layout** page is not one of those: it opens from the
**Layout** row in **⚙ Controls**.

The **Style** button among those controls (the sliders icon) puts the
controls away and opens the figure's Appearance tab across the whole screen.
Its **✕** closes it and returns you to the plot.

In Datasets the bottom bar holds **‹tool› ▾** — the tool on screen (Convert CZI,
Merge Plates, Job Queue, …); tap it to pick another, as you would from **☰**.
Every tool's page fits the phone's width: fields that sit side by side at the
desk are stacked, and long option labels wrap, so nothing needs a sideways
scroll. On Merge Plates and Concatenate the two datasets and the destination
stack without the **+** and **=** that sit between them at the desk.

**Home** reads top to bottom in phone layout: the dataset's name and path,
the next step, the plate, its legend, your notes, the counts, Health, Run
parameters, your work, saved plots and recent datasets, one under another, with
nothing to scroll sideways for. Long folder paths and dataset names wrap.

**Sample Map** keeps its **Replicates · Variables · Well Labels** tabs at the
top and scrolls everything under it, one column at the phone's width:

- **Replicates** — the plate as wide as the screen, then Quick Replicates as a
  short form (*Group along*, *Replicates per group*, *Order*, one under another)
  with **Apply quick replicates** across the full width, then the row of group
  actions (what does not fit is under **⋯**), the active group and the group
  list, which shows five groups before it scrolls inside its own box.
- **Variables** — the plate first (or, before you have defined a variable, the
  **Add variable** prompt in its place), then what to set the selected wells to,
  the fill, and the group roll-up, and under all of that the list of variables
  and the selected one's name, type, unit and values.
- **Well Labels** — the help sentence, **Add prefix** and **Add suffix** side
  by side under it, then the 8 × 12 grid of label cells across the screen's
  width. Held upright the cells are narrow, so a long label shows only its start
  while you type into it; turn the phone sideways for cells several times wider.

**The Image Table** opens on its images in phone layout, sized so the columns
fill the screen; **−** and **+** zoom from there, and past 100 % the table
scrolls sideways. The table builder and the Generate, Crop, ON threshold, Save and
zoom controls are under **⚙ Controls**, with Generate first. The table is redrawn
to fit when you turn the phone or switch layouts.

Holding the phone sideways, the top bar is slimmer, the page menu, **Wells**,
**⚙ Controls** and **Share** stay in the bar at the bottom, the sidebar is a
narrower panel, and **Wells** and **⚙ Controls** open as a panel on the right.
**Pin** (the pin beside the panel's ✕) keeps that panel beside the page instead of over it: the page moves left to
make room, so the plot stays in view while you change its controls or read its **Detail** tab, and the panel stays
open as you move from page to page. Pressing ✕ closes it until **⚙ Controls** opens it again; press the pin again to
unpin it (while pinned, ✕ reads *Hide (stays pinned)*, and **⚙ Controls** looks pressed exactly while the panel
shows). The choice is remembered, and comes back whenever you turn the phone sideways. Upright the panel rises from
the bottom over the plot, and has no pin; nor does a phone too narrow on its side to keep the panel at full width
beside the page (under 750 points across, such as an iPhone SE), where the panel stays over the page.
On a page with a row of its own under the figure — Nanowells' **Subset**,
**Excluded** and **Details** — that row joins the bottom bar after **Share**, in
any orientation; what does not fit is in its **⋯** (upright, usually all but the Subset, which shortens to
**Subset ›** first). Plots keep a
readable height and the page scrolls, rather than squashing several plots into
the screen's height.

Everything that scrolls scrolls by dragging it with a finger — pages, the
sidebar, the controls, the Appearance tab, Home, logs, lists, a drop-down's
list, and any window that opens on top. A drag that starts on a well plate
still selects wells, one on a slider still moves it, one on a color picker
still picks, and one on an Image Table chip still carries the chip (press the
chip without dragging for a menu of where it can go). A drag on a
log scrolls the log, not the page it sits on — drag beside the log to scroll the
page. Text boxes you type into keep their drag for selecting text. Scroll bars
are a fingertip wide, with a handle that stays at least a row long, for the long
jump. The
plot toolbar's pan and zoom are hidden in phone layout; switch back to the
desktop layout for them. An **ⓘ** shows its explanation when tapped.

**Windows that open on top** — Manage Remote Servers and its Add, Edit and
Storage windows, the Storage window, the nanowell crops' **Pop out**, Test
detection, the per-sample control editor and the other editors and curves a page
opens — fill the phone's screen in phone layout, whichever way the phone is held.
What does not fit scrolls with a finger, and rows of controls that would run off
the side are stacked. The window's own buttons (Save and Cancel, or Open folder,
Clear and Close) sit in a bar along its bottom edge, in reach however far you
have scrolled, and a **Close** there does what the window's title-bar ✕ does —
it is not added when the window's own Close or Cancel is already in that bar.
Small questions (Yes / No) keep their own size. Switching back to the desktop
layout gives an open window its desktop size again. The Windows file pickers
(*Browse…* for a folder or a file) are Windows' own and cannot be rearranged by
All-Well; on a phone they open at whatever size Windows gives them.

The commands about the open dataset — Copy analysis, Reveal folder, Storage,
Reset view and Reset analysis — are under **⋯ → Dataset tools…**, a full-screen
list. The two resets ask first and do nothing until you confirm, so a stray tap
cannot discard work. **⋯ → Manage remote servers…** opens the server list: each server a row with its
name and, beneath it, its address; tap one to show its commands (Edit, Test, Bootstrap,
Storage, Z-stack measurements, Delete) and its granted node under the list. **Storage…** lists the server's
folders the same way — the project, then its kind, size and expiry — with *Keep
forever*, *Expire in N days*, *Use host rule* and *Delete* shown once a folder is
chosen; with room for it (a desk, or a wide window) it is a table of every column. The
publication look, and the Review CSV and Batch Export sections, are not offered
in phone layout; switch back to the desktop layout to use them.

**Analyze** has two views, picked from the button in the bottom bar:

- **Settings ▾** — the run form fills the screen, under a strip with the run's
  headline (*Running · 52 of 96 wells · 1 failed*) and its overall bar.
- **Progress ▾** — the headline, the overall bar, the stages, and the plate map
  colored by each well's progress, one above the other, with a key to the well
  colors (pending, processing, processed, complete, partial, failed — or, for a
  remote run, uploaded, on server and downloaded) in a few lines just under the
  plate. Tap a well to see what it is doing on the line under the plate. The log is below, with long lines
  wrapped, and scrolls inside its own box. Everything fits on one screen: on a
  short screen the plate map is drawn smaller to leave room for the last few
  lines of the log. On a screen too short even for the smallest plate map, the
  page scrolls instead of drawing things on top of each other. Sideways, with
  the log shown, the progress sits on the left — the color key in two small
  lines above the stages and the plate beside them — and the log on the right,
  at its full width; with the log hidden, the progress takes the whole width
  and the color key fits on one line.

**Run Pipeline**, **Suspend**, **Add to queue** and **Stop** sit in the bottom bar,
to the right of the **Settings ▾** / **Progress ▾** button, in both views, so they
are always in reach. Starting a run —
from **Run Pipeline**, the queue, or a resumed job — switches to **Progress**.
Closing the window while a run is in progress asks first in phone layout, because
closing stops the run.

**Text size.** **⋯** → **Text size**: **S**, **M** or **L**. Medium sets body text at
15 points, a phone's usual reading size; the others are a step either side. Plots follow the
screen, so their text reads at its intended size on the phone.

**Back at the desk.** **⋯** → **Desktop layout**, or tap **Switch** on the strip that
appears when the screen is desktop-shaped again. If you close All-Well in phone
layout, it reopens in phone layout only when the screen is still phone-shaped;
on a desktop-sized screen it opens as usual. The desktop window's size and
position are never overwritten by the phone's.

---

## Statistics primer: Rare responders

This section explains the statistics behind the **Rare responders** test on the Nanowells page's
**Statistics** view: what each test asks, why it is built the way it is, and how to read what it reports. It
uses the app's own labels throughout. For where the controls are, see the Nanowells page's
[Statistics](#nanowells) entry; this section is about the reasoning behind them.

### The question: a few fast growers among a thousand

The **Rare responders** test asks whether a treatment group holds a *handful* of nanowells per well that grew
faster than any control nanowell would, while the rest of each well looks like control. A well holds about
1,000 nanowells; the effect it looks for may be 5 or 10 of them.

The view's other tests cannot see that. A **t-test** compares means, **Mann-Whitney U** compares ranks and
**Kolmogorov-Smirnov** compares the largest gap between two cumulative curves. Ten responders among 1,000
nanowells move the mean by a percent or two, shift almost no ranks, and open a gap of 0.01 in the cumulative
curve — each lost under the ordinary scatter between wells. These tests ask "is the bulk different?", and in a
rare-responder experiment the bulk is, by design, the same.

So the Rare responders test asks three questions built for a sparse excess, each about the **upper tail**:

1. **Test A — Exceedance count:** do more of this well's nanowells pass a high bar set by the controls than
   control wells do?
2. **Test B — Higher Criticism:** with no bar chosen, is there a small set of nanowells more extreme than
   chance allows?
3. **Test C — Upper-tail Anderson–Darling:** is there any excess of mass in the upper half of the distribution?

A and B are the evidence for rare responders. C is the broader check: it also fires on a general shift of the
upper tail.

### The well is the unit, not the nanowell

Every p-value the test reports is measured against the spread between **control wells**, never against
nanowells counted as independent replicates. This is the one rule everything else follows from.

The nanowells of one well share its medium, its seeding density, its position on the plate, its handling and
its imaging. If a well happens to run warm, all 1,000 of its nanowells grow a little faster together. Counted
as 1,000 independent samples, that one accident looks like overwhelming evidence; counted as one well, it is
one observation among the control wells' natural scatter. A test that treats nanowells as replicates is
answering "do these two wells differ?", which they always do slightly, rather than "does the treatment differ
from control?".

The Statistics view's **Compare: Wells (nanowells as values)** unit makes that distinction for the other tests,
and says on the figure that it compares wells, not conditions. The Rare responders test has no such option: it
always takes **groups** of wells, from Sample Definitions, and always uses the wells as the units. That is why
**Compare** is greyed out while it is chosen, and why **vs** lists groups.

"Calibrated over wells" means, concretely:

- **The control wells set the null.** Each statistic is computed for every control well as if it were a
  treatment well, and those values are the distribution a treatment well is placed in.
- **A control well never judges itself.** When a control well is scored, the reference is built from the
  *other* control wells only (*leave-one-well-out*), exactly as a treatment well is scored against controls it
  is not part of.
- **Group tests shuffle whole wells.** When treatment and control labels are permuted, whole wells change
  label, never single nanowells, so the shuffle preserves everything that wells share.
- **The supporting tests use no asymptotic formula.** Textbook null distributions for Higher Criticism and the
  shape statistic assume independent samples; those two tests read their null from the plate in front of them
  instead. The exceedance test is the exception: its p-value comes from large-sample theory (the likelihood-ratio
  statistic referred to the normal curve), which is why the report prints a p from relabeling whole wells beside it
  and says when the wells are few.

The cost is honesty about replication: with three control wells, the strongest result a per-well comparison can
give is 1 in 4. The report always states the smallest p-value the design could reach.

### What is measured: the page's Metric, each nanowell on its own

Each nanowell contributes one number: the page's **Metric** at the view's **Timepoint** — the value the
Distribution view draws *Along x: Wells*. Choose a fold-change metric (count fold change, a brightness fold
change, their log₂ forms) to compare each nanowell with its own **Baseline**; choose a level (cell count,
brightness, cell area) to compare the values as measured. If no Timepoint is chosen, the latest one the drawn wells
have is used, and the figure names it.

**Direction.** *Responders higher* (the default) looks for nanowells far **above** anything the control wells reach
— growth, a rise in signal; *Responders lower* looks for nanowells far **below** — death, a loss of signal. All three
tests are one-sided and read the tail chosen; the figure and the report show the values as measured, and the
cutoff is the control's top 1% or its bottom 1%.

**No strata.** Every nanowell is compared with the whole pool of control nanowells. A fold-change metric already
measures each nanowell against its own starting value, which is what grouping nanowells by their starting cell
count approximated, and fixed starting-cell groups could be empty on a plate seeded outside them. Two consequences
the figure states when they apply:

- **A level is not a change.** With a level metric, nanowells that started higher (or lower) can be past the cutoff
  without having responded; the figure says so and points to the metric's fold-change form.
- **A count fold change from one cell is noisier.** One cell that divides four times gives FC = 16; four cells
  reaching 64 between them need every one to divide four times. With no strata, a treatment well that happened to
  hold more single-cell nanowells can look like it holds more extreme fold changes; read a count-fold-change result
  with the loading distribution the report gives per well.

**What is left out, and counted.** Before any test, a nanowell is excluded — with its reason logged and counted
in the report — when:

- it has **no value of the Metric at the Timepoint** — for a fold change, no cell at the Baseline (N0 = 0), whose
  fold change is undefined, not infinite;
- it has **no count at the Timepoint**, or is not measurable there (occluded, clipped, unaddressed): its state
  is the reason.

**The run's flags.** At each timepoint the run also flags some nanowells, without removing them:

- **count-disagreeing**: its cell count (the cells Cellpose outlined) and the estimate from the cells' area (that
  area divided by the tile's typical isolated cell) differ by more than 30 % and by at least one cell — often a
  clump outlined as one cell, or cells larger than the tile's typical cell;
- **partly visible**: only part of the nanowell was seen or imaged;
- **on a tile seam (fused)**: measured from a blend of two tiles;
- **identity not confirmed**: its address may name another nanowell at this timepoint.

Every view draws flagged nanowells, and so does the Rare responders test. To leave them out, use the **Subset**: each
flag is a condition there (*Count-disagreeing*, *Partly visible*, *Seam*, *Identity contradicted*), and a Subset
with a flag set to *no* at the Timepoint leaves those nanowells out of every view at once — the Distribution view,
the other Statistics tests and this one — so what you compare is the same set of nanowells everywhere, and the
figures name the Subset at their top left. Leaving a flag out guards against a miscount or a nanowell that is not
what it seems, at the cost of fewer nanowells. A nanowell with no value for the flag at that timepoint is left out
as well, not kept as unflagged: a whole tile in which no cell stood alone has no *Count-disagreeing* value, for
example. The Subset's sentence (in Details on this page) counts such nanowells separately, as "with no value for a
condition", beside those outside the subset.

When these leave the control group, every treatment group, or every group with no nanowell at all, the test does
not run and the figure says, for each group, how many nanowells were excluded and why; a treatment group they empty
while others remain is left out of the test and named among the warnings (for example *every one of the 40 nanowells was excluded before
testing … no value of the metric at the Timepoint: 40*). The usual cause is a Metric with no value at the chosen
Timepoint — a size class with no Cell Gating rule, a fluorescence channel not imaged then — so choose another
Metric or Timepoint.

The page's **Subset**, **Cell Gating** and the **rim-focus rule** have already been applied to the counts. The
**Fixed cohort** does not apply, and Details says so when it is ticked.

**With the moving average on**, the value each nanowell is tested on is its **moving average** of the Metric at the
Timepoint — the same window, kind (trailing or centred) and **Baseline average** as the Distribution view and the
other Statistics tests use — and the figure's top-left line says *Moving average over N timepoints*. Details says
the values are moving averages and states the window. A nanowell the window leaves without a value — before its
well's first full window, after its last one (centred), with a gap or an unconfirmed identity inside the window, or
a fold change whose window would reach the baseline — is **excluded**, and counted in the report under that reason
(for example *moving average: before the first full window*); it is never tested as a zero. When the window leaves
no value at the Timepoint at all, the figure says why in place of a result, as the other views do.

Averaging narrows each nanowell's spread over time, so it moves the **control cutoff** as well as the treatment
values: the cutoff, the counts past it and every p-value are computed on the averaged values. A result with the
moving average and one without it are therefore **different tests** of different quantities, not the same test
made less noisy — compare like with like, and report which one you ran (the figure's tag and Details say).

**Per-well normalisation** — dividing out each well's bulk (the median and spread of its central 80 %) — is
available in the analysis and **off** by default. It removes a plate-position effect, but it also removes a real
treatment effect on the bulk, so it is not used on the page.

### Test A — Exceedance count (the primary test)

Test A counts how many of a well's nanowells clear a bar that almost no control nanowell clears, and asks
whether treatment wells clear it more often than control wells do.

**The threshold T.** T is the **99th percentile** of the control nanowells' values (the **1st**, looking lower): by
construction about 1 % of control nanowells exceed it. A treatment well is counted against T built from every
control well. A control well is counted against T built from the **other** control wells (leave-one-out), so its
own top nanowells cannot raise the bar it is measured against. A threshold may instead be fixed before running.

**The count.** For each well, k nanowells are past T out of the n it keeps. Under no effect, k/n
sits near 1 % in every well — but not exactly, because wells differ.

**Why beta-binomial, not binomial.** A binomial model says every nanowell is an independent coin with the same
1 % chance; then the counts of different wells would scatter only by coin-flip noise. Real wells scatter more,
because each well has its own true rate. The **beta-binomial** lets each well's rate vary around the group's,
and estimates how much from the data: that extra spread is the **overdispersion ρ** (rho), the correlation
between two nanowells of the same well. ρ = 0 is the binomial; a larger ρ means the wells disagree more and the
nanowells count for less.

```
k_w ~ BetaBinomial(n_w, p_w, ρ)          logit(p_w) = β0 + β1 · treatment_w
```

The report gives:

- the **odds ratio** OR = exp(β1): how many times higher the odds of exceeding T are in a treatment well, with
  its **95 % interval**;
- **ρ**, so the reader can see how much the wells disagree. When the wells of each group agree as closely as
  counting alone allows, the best ρ is zero and the report says **ρ ≈ 0** in words; it does not print a number such
  as 1e-06. The test is then the one that treats nanowells as independent;
- **z**, the signed root of the likelihood-ratio statistic, and the **one-sided** p-value it gives for β1 > 0.
  Only an *excess* of fast growers counts; a treatment that slows growth gives p near 1, not a small p;
- **a p on wells alone**: the mean share of nanowells past the cutoff in the treatment wells, against every way of
  relabeling whole wells (a random sample of them when there are too many to list). It rests on no large-sample
  approximation and on no estimate of ρ, and it cannot go below one over the number of relabelings: 1/70 with
  four control and four treatment wells.

**How far to trust the p with few wells.** The exceedance p is a large-sample approximation. On simulated plates
where the treatment does nothing, with four to eight wells a group, 7 to 8 % of plates gave p below 0.05 where 5 %
is promised, and the excess is larger further out: 1.5 to 4 times too many below 0.01 and 0.001. The reason is that
ρ is estimated from a handful of wells and usually comes out too small. So with **16 wells or fewer** in a
comparison, *rare responders detected* needs both: the regression's q below 0.05 **and** the relabeling p, corrected
by Benjamini–Hochberg the same way (within the donor), below 0.05. Relabeling is exact whatever the model gets
wrong, so this holds false calls to 5 % exactly where the regression overstates. The report says so beside the
verdict and gives both. With more than 16 wells the regression's p is close enough and decides alone.

An interval whose end cannot be found, because the likelihood stays flat as the odds ratio grows (no control
nanowell past the cutoff), is reported as unbounded (0 or ∞), never as a very large number.

With wells on more than one plate, a **plate** term is added, so a plate that runs fast cannot pass for a
treatment.

**With too few wells.** The regression needs at least **3 control** and **2 treatment** wells to estimate ρ.
Below that, each treatment well's exceedance rate is placed among the control wells' leave-one-out rates (an
*empirical null*, below), and a pooled **Fisher exact test** is printed with the label *"ignores between-well
variance; anti-conservative"*. Fisher treats every nanowell as independent, so its p-value is too small whenever
wells differ; it is shown for orientation and the interpretation never rests on it.

**Sensitivity percentiles.** The test is run at the **95th, 99th and 99.9th** percentiles and every result is
shown: the 99th in full, the other two on a line of their own in Details (*at other cutoffs*), each with its odds
ratio and p. Choosing the percentile that happens to give the smallest p after seeing the data would turn three tests
into one unreported search. The 99th is the primary result; the others say whether the conclusion depends on the
bar.

### Test B — Higher Criticism (no threshold to choose)

Higher Criticism asks whether a well's most extreme nanowells are more extreme, as a group, than chance allows —
and finds for itself how many of them to look at.

**Step 1: a p-value per nanowell.** Each nanowell is compared with the pooled control nanowells: its p-value is the
share of control nanowells at least as extreme, in the direction chosen.

```
p_i = (1 + number of control nanowells with FC ≥ x_i) / (N_control + 1)
```

The 1 in the numerator and denominator count the nanowell itself as one more possible value, so p is never 0.
As in Test A, a treatment well is scored against every control well and a control well against the others only.

**Step 2: compare the sorted p-values with what chance predicts.** With no effect, p-values are spread evenly
between 0 and 1: of n nanowells, about 1 % should have p below 0.01, 5 % below 0.05, and so on. Sort a well's
p-values from smallest up, p(1) ≤ p(2) ≤ … ≤ p(n). At each rank i, compare the share actually observed (i/n) with
the share expected (p(i)), in units of its own standard error:

```
HC+ = max over i with 1/n < p(i) and i ≤ α0·n  of   √n · (i/n − p(i)) / √( p(i) · (1 − p(i)) )
```

A large value at some rank means "more nanowells sit this far out than chance can explain". Ten responders among
1,000 nanowells produce ten p-values far smaller than ten evenly spread ones would be, and HC peaks near
i = 10 — without anyone having chosen a 99th or 99.9th percentile in advance.

Two limits make it stable:

- **i ≤ α0·n, with α0 = 0.1**: only the most extreme 10 % of a well's nanowells are searched. A rare effect lives
  there; the bulk only adds noise.
- **p(i) > 1/n** (the "+" in HC+): the very smallest p-values are skipped. There the denominator is tiny and a
  single nanowell could dominate the statistic on its own.

**Candidate responders.** The rank where HC peaks is **i\***, and its p-value **p(i\*)** is the threshold HC
chose. The nanowells of that well at or below it are its **candidate responders**, listed in the report and sent
to **Review flagged crops**.

**Resolution.** The smallest p-value a control pool of N nanowells can give is 1/(N + 1). HC works at the scale
of 1/n, one nanowell in the well, so the pool must be much larger than a well. With **two control wells**, each
control well's leave-one-out pool is a single other well, and the report warns that HC cannot resolve that
scale. It also warns when the pool holds fewer than three wells' worth of nanowells.

As with every statistic here, HC's significance is not read from a textbook distribution, but from the control
wells (see *Calibration* below).

### Test C — Upper-tail Anderson–Darling (the broad check)

Test C measures how much of a well's distribution sits further up the upper tail than the controls' does,
weighting the far tail most.

Lay the well's cumulative curve over the controls' (the figure's ECDF panel). Where the treatment curve runs
**below** the control curve, the well has less of its mass under that fold change and so more of it above.
Test C adds up those gaps, squared, only above the **control median**, and only where the gap is an *excess* —
a well whose tail is thinner than control's scores zero, and nothing below the median counts at all.

```
A²R = n · ∫ over x > median(F0) of  [ max(F0(x) − Fn(x), 0) ]² / (1 − F0(x))  dF0(x)
```

F0 is the pooled control curve (leave-one-out for a control well), Fn the well's own, n its nanowell count.
Dividing by 1 − F0 is the Anderson–Darling weighting: a gap of 0.01 where only 2 % of controls remain counts as
much as a gap of 0.05 at the median, so the far tail is not drowned by the bulk.

On the page there are no strata, so the statistic is over the whole control pool. (When strata are set — an analysis
run outside the page — they combine by a weighted sum, each stratum's value weighted by its share of the well's
nanowells, with the per-stratum values reported beside it.)

**What it is for.** A²R reacts to rare responders, but it also reacts to a *general* shift of the upper half —
every nanowell growing a little faster. It is therefore the complementary test, not the primary one: significant
on its own, with A and B not significant, it is read as **"a general upper-tail shape difference"**, not as
evidence of rare responders.

**The Scholz–Stephens line.** The report also prints the standard two-sided k-sample Anderson–Darling test of the
pooled treatment nanowells against the pooled control nanowells, labelled *"uncalibrated; i.i.d. assumption"*.
It treats every nanowell as independent and uses the textbook null, so its p-value is too small whenever wells
differ. It is a description of how different the pooled distributions look, never a test of the treatment.

### Calibration: where every p-value comes from

Every calibrated p-value in the report is read from the plate's own control wells, in one of two ways:

| Route | Built from | Gives |
| --- | --- | --- |
| Control wells → leave-one-out pool → statistic per well | every control well, each scored against the others | the **control null** |
| Treatment wells → pool of all control wells → statistic per well, placed among the control null | each treatment well | the **per-well empirical p** |
| All wells → shuffle whole wells within plates → mean statistic per shuffle | every relabelling of the wells | the **permutation p** (Tests B and C), then BH q and the verdict |

Test A's group p comes from the beta-binomial regression on the same per-well counts.

**Per well — an empirical null.** Each statistic (the exceedance rate, HC, A²R) is computed for every control
well against its leave-one-out pool. Those values are what that statistic looks like on a well that received no
treatment. A treatment well's value, computed against all the control wells, is placed among them:

```
p_well = (1 + number of control wells whose value ≥ this well's) / (number of control wells + 1)
```

This is the **per-well empirical p** in the report: the answer to "is *this* well unusual?". It needs no
assumption about the statistic's distribution, only that the control wells are fair examples of untreated wells.
Its floor is 1/(n + 1): 1/4 with three control wells, 1/7 with six.

**Per treatment — a permutation of whole wells.** For a group-level answer ("does this treatment, across its
wells, differ from control?"), the labels are shuffled. Every way of choosing which wells are "treatment" is
tried; for each, the pseudo-treatment wells are scored against the pool of the pseudo-control wells, and the
**mean** of their statistic is recorded. The p-value is the share of shufflings whose mean is at least the real
one.

Three properties matter:

- **Whole wells move, never nanowells.** Anything a well's nanowells share travels with them through the
  shuffle, so it is in the null too.
- **Within each plate.** With wells on several plates, each plate keeps its own count of treatment wells, so a
  plate that runs fast cannot pass for an effect.
- **Counted, not assumed.** Up to 10,000 shufflings are enumerated exhaustively; above that, 10,000 distinct
  ones are drawn with a fixed **seed**, so the result is reproducible. The report states the number used and
  whether it was exhaustive.

**The smallest attainable p.** Each permutation p-value has a floor of 1 divided by the number of shufflings, and
it is printed beside every result. With 3 control and 2 treatment wells there are 10 shufflings and the floor is
0.1: no result from that design can be significant at 0.05, however strong the effect. With 6 and 3 there are
84 and the floor is 0.012. The floor is a property of the design, known before the experiment, and the
self-check (below) measures it on your plate.

The beta-binomial regression of Test A is the one parametric piece. Its ρ is what lets it respect well-to-well
variation, and the self-check measures whether it holds its false-positive rate on your controls.

### Guardrails, multiple testing, and what a result means

**Replication guardrail.** A group, or a control, with fewer than **2 wells** gets no group-level result at all:
no regression, no Fisher test, no permutation p. The figure says *"too few wells to test the group"*. With two or
more control wells the report still gives each treatment well's own empirical p; with fewer, a lone control well's
leave-one-out pool is empty, so there is no control null and those columns are empty. One well per condition cannot separate a
treatment from that well's own luck, and the test refuses to pretend otherwise.

**What each design can do.**

| Wells (control + treatment) | Test A | Tests B and C (permutation) |
| --- | --- | --- |
| 0 or 1 + any | no calibrated result | no calibrated result |
| 2 or more + 1 | per-well empirical p only | per-well empirical p only |
| 2 + 2 | empirical null; Fisher shown, not used | 6 shufflings, smallest p 0.17 |
| 3 + 2 | beta-binomial regression | 10 shufflings, smallest p 0.1 |
| 3 + 3 | beta-binomial regression | 20 shufflings, smallest p 0.05 |
| 6 + 3 | beta-binomial regression | 84 shufflings, smallest p 0.012 |

**Several treatments.** Each group other than the control is tested against it. Across groups, each test's
p-values are corrected separately by **Benjamini–Hochberg** (the *q* in the report), which controls the expected
share of false discoveries among the results called significant. "Significant" in the report means q < 0.05.

**Several donors.** With a Donor variable on the plate, each donor is its own experiment: its groups are tested
against its own control, and the correction runs over that donor's groups only, so *m* below is the number of
treatments tested for that donor. A donor with many molecules then cannot dilute the evidence for a donor with few,
and a donor that grows faster than another is never read as a response.

**How many treatments a design can test.** Benjamini–Hochberg turns a raw p into

```
q = p × m / rank
```

where *m* is the number of treatments tested against the control (for that donor, when the groups are split by
donor) and *rank* is the p-value's place when all *m*
are sorted from smallest. A result is significant when q < 0.05, which is the same as p < 0.05 × rank / m. So
every treatment added makes a hit need a smaller raw p, and q is never smaller than p. With 20 treatments and one
real hit, that hit needs p < 0.05 × 1/20 = 0.0025; with 10 real hits, the weakest of them (rank 10) needs
p < 0.05 × 10/20 = 0.025.

What that means depends on whether a test's p has a floor:

- **The exceedance test (A), which decides the verdict, has no floor.** Its p comes from the beta-binomial
  regression, so there is no fixed cap on the number of treatments: a strong enough effect can reach the corrected
  threshold. The cap is power — each extra treatment raises the effect a hit must show.
- **Higher Criticism (B) and the upper-tail shape test (C) have a floor.** Each treatment is shuffled only with the
  control wells, never with the other treatments, so its floor is 1 / C(c + t, t) for c control and t treatment
  wells, whatever else is on the plate. With 3 control and 3 treatment wells that is 1/20 = 0.05, and since q is
  never below p, neither test can be significant at any number of treatments — one included. A single treatment
  whose p sits on the floor stays significant after correction only while floor × m < 0.05:

| Control wells (3 treatment wells each) | Shufflings | Smallest p for B and C | Most treatments a lone B or C hit survives |
| --- | --- | --- | --- |
| 3 | 20 | 0.05 | none |
| 4 | 35 | 0.029 | 1 |
| 6 | 84 | 0.012 | 4 |
| 8 | 165 | 0.006 | 8 |

- **Each well's own empirical p** has a floor of 1 / (control wells + 1) — 0.25 with three control wells — so with
  three controls no single well is ever called unusual.

More control wells help every one of these at once: they lower the permutation floor, the per-well floor and the
uncertainty in the regression's ρ, and the self-check needs at least four of them to run and at least five to
check the exceedance test (see *The self-check* below). With three controls the regression's p rests on
large-sample theory fitted to six wells per comparison, and the self-check that would measure its calibration
cannot run.

**Replicates a verdict needs.** The verdict is the exceedance test's alone, so these are the conditions under
which a treatment can be called *rare responders detected*:

1. **At least 3 control wells and 2 treatment wells.** That is what the beta-binomial regression needs to give a
   group p. With 2 or more wells a side but fewer than that, each treatment well gets only its own empirical p and
   the figure says *cannot be decided with these wells* whenever a nanowell is past the cutoff; with fewer than 2
   wells on either side it says *too few wells to test the group*. Wells from every plate are pooled, with a plate
   term in the regression, so the counts may be spread over plates.
2. **At least one nanowell past the cutoff** in some well of the comparison. With none, the verdict is *not
   detected* — or *cannot be decided* when the cutoff sits on a tie the treatment piles onto.
3. **q < 0.05 after Benjamini–Hochberg across the m treatments tested** (for the same donor), which is raw
   p < 0.05 × rank / m. The regression's p has no floor, so with more than 16 wells any number of treatments can be
   tested; each one added raises the effect a hit needs.
4. **With 16 wells or fewer, the relabeling q < 0.05 too.** The relabeling p cannot go below one over the number of
   ways to relabel the wells, and q = p × m / rank, so the design caps how many treatments a lone hit can be tested
   beside. Several hits at the floor share it — three of four at 1/70 have q = 0.019 and all pass — but a lone one
   needs floor × m < 0.05:

   | Wells (control + treatment) | Relabelings | Floor | Treatments a lone hit can be tested beside (itself included) |
   | --- | --- | --- | --- |
   | 3 + 2 | 10 | 0.1 | none |
   | 3 + 3 | 20 | 0.05 | none |
   | 4 + 2 | 15 | 0.067 | none |
   | 4 + 3 | 35 | 0.029 | 1 |
   | 5 + 2 | 21 | 0.048 | 1 |
   | 5 + 3 | 56 | 0.018 | 2 |
   | 4 + 4 | 70 | 0.014 | 3 |
   | 6 + 3 | 84 | 0.012 | 4 |
   | 5 + 4 | 126 | 0.008 | 6 |
   | 6 + 4 | 210 | 0.005 | 10 |
   | 8 + 4 | 495 | 0.002 | 24 |

   When the regression is significant and the relabeling p is already at its floor but corrects to 0.05 or above,
   the wells cannot say more: the figure says *cannot be decided with these wells* and why (*add control wells, or
   test fewer groups*). When the relabeling p is above its floor and not significant, the verdict is *not detected*,
   with both q's beside it.

Three control and two treatment wells give the regression a p but can never be called *detected*: ten relabelings
put the relabeling floor at 0.1. Besides, the between-well spread ρ comes from five wells, ρ cannot be estimated when no control nanowell is past the cutoff (the figure then warns
that its p overstates the evidence), the self-check cannot test the regression with fewer than five control wells,
and each well's own p cannot go below 0.25.

| Goal | Control wells | Treatment wells per treatment |
| --- | --- | --- |
| A group p from the regression | 3 | 2 |
| *Detected* possible for one treatment | 4 (or 5) | 3 (or 2) |
| *Detected* possible for a lone hit among three treatments | 4 | 4 |
| A verdict the self-check can test on the plate, one treatment | 5 | 2 |
| Higher Criticism and the shape test able to pass correction beside several treatments (floor 0.012 or less) | 6 or more | 3 |

Control wells count most: every treatment is compared with the same ones, and they set every floor and the
estimate of ρ.

**The interpretation rule.** The exceedance test (A) alone decides, so the verdict is never given two chances:

| The exceedance test, after correction | The figure says |
| --- | --- |
| q < 0.05 — and, with 16 wells or fewer, the relabeling q < 0.05 too | **rare responders detected** |
| q < 0.05, 16 wells or fewer, the relabeling p at its floor and its q ≥ 0.05 | **cannot be decided with these wells** — the wells cannot say more |
| q < 0.05, 16 wells or fewer, the relabeling q ≥ 0.05 above its floor | **rare responders not detected** — the relabeling did not confirm it |
| otherwise, or no nanowell in any well past the cutoff | **rare responders not detected** |
| no group p (fewer than 3 control or 2 treatment wells for its regression) while nanowells are past the cutoff | **cannot be decided with these wells** — with the wells it needs |
| no nanowell past a cutoff that sits on a tie the treatment piles onto (below) | **cannot be decided with these wells** — because the control cutoff sits on a tie |
| Fewer than 2 wells on a side | **too few wells to test the group** |

Higher Criticism (B) and the upper-tail shape test (C) are reported beside the verdict as supporting evidence and
never change it. A finds rare responders against a fixed bar; B finds its own, which can point at nanowells just
under the cutoff; C cannot distinguish a few fast nanowells from a whole tail that moved. "Not detected" is not
evidence of no effect: read it with the caveats the figure prints under it, and the self-check's power.

**Limits the figure states, beside the verdict.** Each is printed as a ⚠ caveat when it applies:
- the supporting tests' floor is at or above 0.05 (3 control and 2 treatment wells: 0.1), so they can neither
  confirm nor rule out anything;
- no control nanowell grew past the cutoff, so the regression cannot estimate the spread between wells (ρ at its
  bound) and its p behaves as if nanowells were independent, which overstates the evidence — with the smallest p a
  test on whole wells could give;
- Higher Criticism, in the HC+ form used here, leaves out nanowells whose p is at or below 1/n — with a control pool
  larger than a well those are exactly the most extreme ones, so it says nothing about them;
- the control cutoff sits on a tie: more control nanowells share one value than the tail holds (a fold change of 0
  under *Responders lower*, when a few control nanowells died), and the treatment holds significantly more nanowells
  at it. A nanowell has to be strictly past the cutoff to count, so those cannot be seen; with none past it, the
  verdict is *cannot be decided* rather than *not detected*;
- control and treatment nanowells started with different numbers of cells. Nanowells seeded with fewer cells reach
  extreme fold changes more easily, so a difference in seeding alone can look like rare responders; the verdict is
  left as it is, and this says why it may not be one.

The upper-tail shape test weighs the control's top value too (its cumulative share is counted out of N + 1, as
every empirical p here is), so a nanowell beyond everything the controls reach — a rare responder — counts, also
with whole-number fold changes (2×, 3×, 4×). It is undefined only when the control pool holds a single value.

### Reading the figure, the report and the crops

On the **Statistics** view, choose **Test: Rare responders (vs control, wells as units)**, then the control
group under **Control**. The tests run in the background; the figure says what is being tested until they finish.
The figure then reads from the top:

1. **The groups tested and the comparisons they make**, each group with its wells — so you know how the plots are
   grouped before reading any.
2. **Each comparison's answer**, under its name (*Comparison 1 of 3: Drug X vs DMSO*): the verdict in bold and the
   counts behind it.
3. **One framed block per test**, headed by the test, its role and every comparison's p, with a bar down its left
   edge in its role's color (blue decides, grey supports, amber is description only). A plot of one dot per well holds
   every comparison on one set of axes — control wells once, in grey with the band they span, then each group's
   wells in their plate colors with the group's name and p over them. A plot of curves is drawn once per
   comparison and captioned with it, side by side as far as the width allows and continuing below inside the same
   row (one across on a phone):
   * **Exceedance test** (decides): each well's share past the cutoff with its count (*4/60*; control wells scored
     leave-one-out, so each treatment well's own p — in the report — cannot go below 0.25 with 3 control wells);
     then each comparison's distribution of the Metric — group solid, control dotted, the cutoff dashed, on a log
     axis marked 2×, 4×, 8× for a fold change. When strata are set (an analysis run outside the page), one shade
     per number of starting cells, from the occupancy ramp.
   * **Higher Criticism** (supporting): each well's highest score, then each comparison's curves, most extreme
     nanowells first. A curve rising well above the grey bundle near the left edge is a sparse excess. A well whose
     most extreme nanowells are all past all but a few control values has **no HC score**, said on both plots, as
     does a well of fewer than 10 nanowells (too small for it, and said so); the group's HC p then names the wells
     it was computed from.
   * **Shape test** (supporting): each well's upper-tail Anderson–Darling score.
   * **Pooled shape test** (description only): for each comparison, the gap between the control's and the group's
     cumulative shares, shaded — what the test sums. It treats every nanowell as independent, says so in its heading, and its p is not
     calibrated.
4. **The caveats**, each named by its comparison, and the notes.

Nothing is left off the figure: it is as tall as it needs, and the page scrolls.

The full **report** is on the **Details** page (**Details**, at the end of the row under the figure). It says what each test asks, and per group: the verdict;
the exceedance test's counts, odds ratio with its 95 % interval, ρ, p and q, with the anti-conservative Fisher
line under it; Higher Criticism's mean score, permutation p and q, the number of relabelings and the lowest
possible p; the same for the upper-tail shape test, or why it is not computable, with the uncalibrated
Scholz–Stephens line (its p shown as *≥ 0.25* where scipy caps it); each treatment well's count and own p; and any
warnings (a stratum with too few control nanowells to resolve the percentile, a pool too small for HC, a plate
effect that could not be estimated). Its first line counts the nanowells kept and left out.

The two supporting tests run independently. When **Higher Criticism** cannot be computed — a well with fewer than
ten nanowells leaves it no rank to look at, so the supporting line reads *Higher Criticism not computable* — the
**shape test** still runs and reports its own p, and the caveat on the lowest possible p is said for whichever of
the two has one.

**Review flagged crops.** A statistic can be fooled by an imaging artefact: a doublet counted as two cells,
debris counted as a cell, a segmentation that split one cell into several. Every nanowell the verdict is counted
from is therefore shown for review by eye. **Review flagged crops** opens the crops pop-out on **Show: Flagged
(N)**: each treatment-well nanowell past the control cutoff, as a row of crops over every timepoint, the most
extreme first, 24 to a page until **Grid** chooses fewer rows a page, which draws each row larger. Click a row to select that nanowell on the page. Higher Criticism's own candidates
are not flagged: it always has a peak, so on a plate with no responders every well still has candidates. The
button is greyed out, with the reason on it, when nothing grew past the cutoff.

If the flagged crops in treatment wells are artefacts, the result is too, however small its p. If the same kinds
of artefact appear in control wells at the same rate, they are already in the null and the result stands — but
they are still worth fixing upstream.

### The self-check: false positives and power on your own plate

The self-check answers two questions about a design before its result is trusted: how often do the tests fire
when there is nothing to find, and how small an effect can they find? It uses only the plate's control wells, so
its answer is about this plate's wells, nanowell counts and loading.

**False positives — control against control.** The control wells are split at random into a fake treatment half
and a fake control half, 20 times, and all three tests are run on each split. Nothing differs between the
halves, so a well-calibrated test gives p < 0.05 in about **5 %** of splits or fewer. A much higher share means
the tests are over-confident on this plate. With few control wells only a handful of distinct splits exist and
they share wells, so the share is a rough estimate; the report says how many splits were run.

**Power — synthetic responders.** For each **k = 1, 3, 5, 10 and 20**, k nanowells of each fake treatment well
are replaced by synthetic responders whose value is drawn between **2× and 4×** the 99th percentile of the fake
control wells (in the direction looked for). The tests are run, 20 times per k, and the share of runs reaching
p < 0.05 is each test's **power at k**. The result reads, for example, *"HC detects 10 responders per well 90 %
of the time; 3 responders, 20 %"* — the smallest effect this design can see.

On a synthetic plate of 8 control wells of 300 nanowells, the false-positive shares were 10 % for each test over
20 splits (2 of 20, within chance of 5 %), and HC's power rose from 20 % at k = 1 to 100 % at k = 10 and 20.
Your plate's numbers will differ; that is the point of running it.

**How to use it.** Run the self-check when planning a screen, not after reading a result. If power at the effect
size you expect is low, the remedy is more wells — especially more **control** wells, which raise the floor of
every per-well p and every permutation p — not more nanowells per well. The self-check needs at least **4
control wells** to run at all (two halves of two), and at least **5** to check the exceedance test, which
decides the verdict: its regression needs 3 control and 2 treatment wells, and a split of 4 control wells gives it
only 2 and 2, so with 4 the self-check reports Higher Criticism and the shape test and leaves the exceedance
test's rows empty. With 5 the split is 3 and 2, and only 10 distinct splits exist, so its false-positive share
is a rough estimate; more control wells sharpen it. The self-check re-runs every test dozens of times, so it is
not run on the Statistics view; the view's report covers the analysis itself.

### Glossary of the Rare responders labels

| Label | Where it appears | Meaning |
| --- | --- | --- |
| **Rare responders (vs control, wells as units)** | Statistics view, **Test** | The test this section describes |
| **Control** (*vs*) | Statistics view band | The control group every other group is tested against; captioned Control for this test |
| **Metric** / **Timepoint** / **Baseline** | Page band | The value tested, where, and what a fold-change metric is relative to |
| **Responders higher / lower** | Statistics band | The tail the tests look in |
| **Donor** | Statistics band | The sample variable naming each well's donor: each donor's groups are tested against its own control and corrected among themselves; *— none* tests every group against one control |
| **FC**, count fold change | Report, first panel | Nt / N0: count at the Timepoint over count at the Baseline (one Metric among the page's) |
| **Control cutoff** (T, threshold) | Headline, first panel (dashed), report | The control's 99th percentile of the value (its top 1%), or its 1st (its bottom 1%) looking lower |
| **Exceedance test**, k / n | Second panel's counts, report | Nanowells past the cutoff, out of those kept; the test that decides the verdict |
| **OR** | Report, Test A | Odds ratio of exceeding T, treatment over control |
| **ρ** (rho) | Report, Test A | Overdispersion: how much wells differ beyond nanowell noise |
| **Higher Criticism** (HC+), **i\***, **p(i\*)** | Third panel, report | Supporting test; its excess score, the rank where it peaks and the p threshold it picked |
| **Upper-tail shape test** (A²R) | Supporting line, report | Upper-tail, one-sided Anderson–Darling statistic; *not computable* when the control pool has no value between its median and its top |
| **Leave-one-out** | Report notes | A control well scored against the other control wells only |
| **Per-well empirical p** | Report | A treatment well's value placed among the control wells' values (≥ 0.25 with 3 control wells) |
| **Permutation p**, **labelings** | Report, Tests B and C | Group p from shuffling whole wells between treatment and control |
| **Lowest possible** p | Figure, report | The floor a design's permutations or control-well count allow |
| **q** | Report | Benjamini–Hochberg corrected p across groups — across one donor's groups when split by donor |
| **anti-conservative** | Report, Fisher line | Ignores well-to-well variation; p too small; shown, never used |
| **uncalibrated; i.i.d. assumption** | Report, Scholz–Stephens line | Textbook test over pooled nanowells; description only |
| **rare responders detected / not detected** | Headline | The verdict, decided by the exceedance test alone |
| **too few wells to test the group** | Headline | Fewer than 2 wells on a side; no group-level result |
| **⚠** | Under the panels | A caveat that limits the verdict |
| **Review flagged crops**, **Show: Flagged (N)** | Statistics band, crops pop-out | The nanowells past the control cutoff as rows of crops over time, for review by eye |

---

## Filename schema

The schema is a colon-separated list of field names applied left-to-right
to filename tokens (split on the chosen separator). See
[Analyze mode → Filename schema](#2-filename-schema) above for the
recognised field names and worked examples.

`pipeline_info.json` records the schema you ran the pipeline with, so the
viewer doesn't need you to re-enter it.

A schema that names `z` also records `z_index`; every other schema's record is unchanged.

**A lower-case `f` followed by digits is read as a field, never as row F.** When
Review has to find a well's images in a folder whose filenames it cannot parse
positionally, it falls back to looking for a well token anywhere in the name —
and `A01_GFP_f1_t0.tif` contains `f1`. Reading that as well `F01` meant every
plate written in the standard `…_{well}_f{fov}_{tp}` layout answered "yes, this
is F01" for every well's first field, so selecting F01 in Review drew A01's
image, F02 drew B02's, and each well showed another well's picture with nothing
on screen to say so. Row letters are matched case-insensitively for every row
except **F**, where only the upper-case spelling counts. The cost is narrow and
deliberate: a plate whose filenames spell a row-F well in lower case (`f01_GFP_…`)
is no longer found by that free-text fallback — such names are genuinely
ambiguous — while a plate whose filenames match the schema you gave the run is
read by position, which is not ambiguous at all, and is unaffected.

---

## CSV output format

One CSV per well, one row per nucleus. Standard columns:

```
filename, experiment, channel, well, fov, timepoint, timepoint_hours
nucleus_id, area_px, Included
<token>_total_intensity      ← one set per quantified channel
<token>_mean_intensity
<token>_max_intensity
<token>_min_intensity
<token>_std_intensity
<token>_smfish_count          ← only if <token> is configured as smFISH
```

`<token>` is the lowercase channel token (`gfp`, `mcherry`, `w2turq`, …).
The nuclear/segmentation channel is also quantified, so it appears as a
normal channel in viewer selectors.

`Included` is `0` or `1` and starts as the cell-gating-default verdict;
the Segmentation tab and the Cell Gating sub-section let you override it
per cell, with overrides persisted to `cell_overrides.json` next to the
CSVs.

Every column is measured on the one image the run segmented, so intensities, area, shape and smFISH counts all depend on a
Z stack's handling. `qc_edge_focus` (per-cell focus, when **Measure per-cell focus** is on) is singled out because its scale
shifts even for the same cell's sharpness: it is on another scale under a projection than under one plane (see *Per-cell focus*). A CSV has no
plane or projection column; which image a dataset was measured on is the `z` block of `pipeline_info.json` (see *Z stack*).

---

## Performance and GPU usage

The pipeline spawns one worker per well, up to a configurable maximum. Each
worker loads StarDist once and reuses it across every FOV in that well.

- **Apple Silicon (Metal) — the default.** Workers default to 2. Metal
  serialises GPU calls across processes; more workers do not improve GPU
  throughput, they only add RAM pressure. Two workers overlap I/O and
  CPU preprocessing with GPU inference.
- **CPU-only.** Workers default to `floor((cpu_count − 1) / tf_threads)`,
  with `tf_threads` defaulting to 4. Adjust under Advanced ▸ Performance if your
  machine has very many cores.

**Memory while the app is in the background.** Review keeps the wells,
images and statistics it has read in memory so redraws are quick. Once All-Well
has been in the background for 5 minutes (another window in front, or the
screen locked), it gives that memory back; the first redraw after you return
reads back from disk what it needs, which takes a moment on a large plate.
While wells are being read back, the QC, crop and gating counts say how many
wells they were counted over. Set the environment variable
`ALLWELL_IDLE_RELEASE_MIN` to change the minutes, or to `0` to keep everything
in memory. Analysis runs are not affected.

Stopping a run, or closing the app while one is running, now ends all of its
worker processes. On Windows, before this, the workers of a stopped run could
stay behind out of sight, each holding gigabytes of memory, until the computer
was restarted.

Temporary directories (`_tmp_extract_*`, `_tmp_images_*`) are removed when
each well completes, even after a worker error. Stragglers from a crashed
run of the same plate are cleaned up at the start of its next run; those of
any other plate are left alone until nothing in them has changed for a day,
because the scratch folder is shared and they may belong to a run that is
still going — a second app instance, or a second remote job on the same host.
That is what lets two runs work side by side.

---

## Building the macOS bundle

PyInstaller produces a binary for the host architecture; the build itself
must run on a Mac. The `allwell` mamba environment must be active.

```sh
mamba activate allwell
chmod +x _Docs/_Installation/build_all_well.sh
_Docs/_Installation/build_all_well.sh
```

The finished bundle is named for its version, so a full build and a thin
feature-subset build are distinguishable at a glance:
`dist/AllWell-<version>.app` for the full app, or
`dist/AllWell-<version>-<profile>.app` for a subset (e.g.
`AllWell-<version>-thin.app`), with `<version>` taken from the repo-root
`version.py`. The internal executable stays `AllWell`, so
launching is unchanged. To distribute it:

```sh
cd dist && zip -r AllWell-mac.zip AllWell-<version>.app
```

For a Universal binary (Intel + Apple Silicon in one bundle):

```sh
TARGET_ARCH=universal2 _Docs/_Installation/build_all_well.sh
```

This needs a `universal2` Python from python.org — the Miniforge Python is
architecture-specific and can't produce a universal binary.

---

## Keyboard shortcuts

| Shortcut | Action |
|---|---|
| `⌘O` / `Ctrl+O` | Open a results folder |
| `⌘E` / `Ctrl+E` | Save the active figure (drives the visible plot card's Save figure action) |
| `⌘←` / `Ctrl+←` | Back (the **‹** button) |
| `⌘→` / `Ctrl+→` | Forward (the **›** button) |
| `⌘/` / `Ctrl+/` | Open the help drawer |
| `⌘L` / `Ctrl+L` | Open the application log drawer — including the lines background work writes while a run is going, and every warning or error from anywhere in the app: the Analyze run log, each Datasets tool's log, Qt, and any uncaught exception. Each entry starts with the time it was logged (hours, minutes, seconds), and a blank line separates one entry from the next, so a multi-line entry such as a traceback reads as one. While the drawer is shut, a "!" badge on the status bar's log button says new lines have arrived — blue for routine messages, amber once a warning has come in, red once an error has — and it clears when you open the drawer. The drawer takes most of the window's height, and dragging its scroll bar moves the log at most a line per pixel you drag, so a long log can be read while you scroll it; tap above or below the handle to jump a page |
| `⌘B` / `Ctrl+B` | Collapse / expand the left sidebar (same as the top-bar panel button) |
| `⌘W` / `Ctrl+W` | Close window |

The bottom status bar shows these chip-style hints at all times. The header
**`info`** icon opens a help drawer with the same list plus a few more
quick-reference notes.

---

## Where to read next

- [`ARCHITECTURE.md`](ARCHITECTURE.md) — the developer-oriented
  architectural overview: what each module does, how the pieces fit
  together, where to add features, and how to debug.
- [`process_microscopy.py`](../../process_microscopy.py) — the pipeline. It's
  also a usable CLI (`python process_microscopy.py --help`).
- [`_Docs/_Installation/`](../_Installation/) — the PyInstaller spec
  + build script for producing the macOS bundle.
- [`requirements.txt`](../../requirements.txt) — the pinned
  pip-managed dependencies, with environment-setup comments.
