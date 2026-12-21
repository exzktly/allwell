# Seeing cells in 3-D in All-Well — comparison, options, recommendation and mock-up specifications

Author role: UI/UX review for tracker rows R17 (orthogonal slices) and R18 (volume rendering) in
`_Docs/Markdowns/Z_STACK_TRACKER.md` (§7 *R — Review*, lines 1258–1259; deferred by Q69). Read-only work: nothing in the
repository was changed. Date: 2026-12-20.

Inputs read in the tree: `Z_STACK_TRACKER.md` §6.5 (Z bar), §6.7 and §6.15 (phone), §6.8 (accessibility), §6.3/§6.13
(words; the chip strings at line 703); `ARCHITECTURE.md` (Z bar rows at 2459, 2657, 7421, 16057; Image Browser at 3121);
`review/features/image_browser/` (four sub-pages; `review_image/volume_view.py` already decides which mask a
whole-volume frame draws and which plane it opens on); `ui/theme.py` and `ui/palettes.py` (tokens below);
`requirements.txt` (no vispy, napari, pyqtgraph, VTK or PyOpenGL today; scikit-image is there, so
`skimage.measure.marching_cubes` is already available).

Facts about the data that shape every option below:

- A field is 2048 × 2048 px × ~11 planes × channels × timepoints. One uint16 channel of one field is
  2048·2048·11·2 B ≈ **92 MB**; a 96-well plate × FOVs × timepoints is far beyond memory, so any 3-D view is per field
  or per cell, never per plate, and decodes off the UI thread as the Z bar already does (§6.5 *Latency*).
- A whole-volume run is refused without a Z step (tracker §6.1, line 651), so **anisotropy is always known** when 3-D
  masks exist. Typical widefield/confocal screens: XY 0.3–0.65 µm/px, Z step 1–3 µm, i.e. **Z voxels 3–8× taller
  than XY**.
- Consequence nobody should discover late: an XZ cut through a whole 2048-px field at true µm aspect, drawn in a
  ~750 px wide canvas, is 2048 px → 750 px (scale 0.37) wide and 11 planes × ~4 (anisotropy) × 0.37 ≈ **16 px tall**.
  A whole-field side view is a ribbon. Side views are only legible **zoomed to a region or a cell**, or with a stated
  vertical exaggeration. Every option below is designed around this.
- 11 planes is shallow. A rotatable volume of a monolayer is mostly a flat slab; the 3-D questions users actually
  ask of such data are "did the 3-D cell split / merge across planes correctly?", "is this one cell or two stacked?",
  "where in Z is the signal?" — questions ortho cuts and per-cell views answer better than a free-rotating scene.

---

## 1. How other applications show cells in 3-D

Sources are cited inline. Where a claim is from general familiarity with the product rather than a fetched source it
is marked *(practitioner knowledge, not verified here)*.

### napari
- **Views**: one canvas with a 2-D/3-D toggle (`ndisplay`); in 3-D the image layer is ray-cast (MIP, attenuated MIP,
  iso, translucent) and the **labels layer renders as `iso_categorical`** (lit isosurface per label) or `translucent`
  ([napari Labels API](https://napari.github.io/api/napari.layers.Labels.html);
  [labels how-to](https://napari.github.io/howtos/layers/labels.html)).
- **Selection/measurements**: hover shows the label value in the status bar; measurement tables come from plugins
  (e.g. napari-skimage-regionprops), not the core *(practitioner knowledge)*.
- **Performance**: multiscale is used only in 2-D; **in 3-D only the lowest-resolution level is displayed**, and
  labels are **not editable in 3-D** ([labels docs](https://napari.github.io/howtos/layers/labels.html);
  progressive-loading proposal, [napari#5561](https://github.com/napari/napari/issues/5561)).
- **Praise/complaints**: praised as the Python standard, scriptable; complaints are install weight, its own Qt
  application object and theme, and 3-D on large data *(practitioner knowledge)*. **For All-Well: embedding napari
  means a second application framework inside ours, its theme, and a large PyInstaller payload — not recommended.**

### Imaris (Oxford Instruments)
- **Views**: *Surpass* 3-D scene with *Surfaces* (meshes per object) and *Spots*; an *Ortho Slicer* object (pick
  XY/XZ/YZ, position by slider, slab thickness) and a separate *Section* view showing three orthogonal planes at once
  ([UNMC Imaris reference](https://www.unmc.edu/research-resources/_documents/cores-resources/amcf-imaris-referencemanual.pdf);
  [QBI Imaris manual](https://qbi.uq.edu.au/files/70622/ImarisManual.pdf)).
- **Selection/measurements**: a Statistics tab with Overall / Detailed / **Selection** sub-tabs; Select mode +
  click (Ctrl-click for several); selecting a point in a Vantage plot **highlights the object in Surpass**
  ([QBI quick-start](https://qbi.uq.edu.au/files/70612/QuickStartTutorials9_8_0.pdf);
  [Imaris learning path](https://imaris.oxinst.com/assets/uploads/documents/imaris-learning-path-04-2021.pdf)).
- **Performance**: pyramidal .ims format, GPU rendering *(practitioner knowledge)*.
- **Praise/complaints**: the reference for "click a cell, see its numbers, see it in the plot"; complaints are
  price, licence dongles and GPU requirements *(practitioner knowledge)*. **Lesson: the two-way link plot ↔ object is
  the feature; the rendering is the vehicle.**

### ZEISS arivis Pro (Vision4D)
- **Views**: synchronized split views, 2-D and 3-D side by side; an Objects table listing each object's features,
  sortable by column ([Vision4D Analysis Guide 3.0](https://imb.uq.edu.au/files/31627/arivis%20Vision4D_Analysis_Guide_ver%203_0_May_2019.pdf)).
- **Performance**: built for terabyte data, bricked out-of-core storage *(practitioner knowledge)*.
- **Lesson**: the **2-D and 3-D views side by side, synchronized**, rather than a modal switch.

### ZEISS ZEN (3-D toolkit)
- **Views**: ortho view and 3-D render *(practitioner knowledge; not reached by search)*.
- **Selection**: the 3-D analysis *Objects table* appears after analysis; **ticking an entry highlights the object in
  the 3-D view and vice versa** ([ZEN Analysis Objects Table](https://knowledge.zeiss.com/rms/en/zen/toolkits-modules/visualization-and-analysis-toolkits/3d-image-analysis/analysis-objects-table)).

### Fiji / ImageJ
- **Orthogonal Views** (Image ▸ Stacks ▸ Orthogonal Views): XY with XZ below and YZ beside, a yellow crosshair, all
  linked — the most-used 3-D check in biology; **3D Viewer** (texture volume, surfaces, orthoslices; dated and
  unmaintained); **3Dscript** (GPU, scripted animations); **BigDataViewer** (arbitrary reslicing of very large
  3-D+t data, multiresolution, locked views); **MorphoLibJ** (labels and 3-D region measurement, no display)
  ([Vellutini 3-D tutorial](https://bruvellu.github.io/3d-tutorial);
  [ImageJ 3D Viewer](https://imagej.net/imagej-wiki-static/3D_Viewer);
  [BigDataViewer paper](https://arxiv.org/pdf/1412.0488);
  [Duke Fiji 3D/3DT slides](https://qlscenter.duke.edu/files/2025/05/Fiji-Plugins-for-3D-and-3DT-Data.pdf);
  [CSHL QuantLabs 3-D lab](https://qi-cshl.github.io/QuantLabs2024/Lab06_3D_Image_Analysis.html)).
- **Lesson**: the ortho layout (XZ under, YZ right, crosshair) is the convention users already read without
  instruction. Copy its geometry exactly.

### CellProfiler / CellProfiler Analyst
- CellProfiler 3.0 brought 3-D modules; its figures showed up to 9 slices, top-down only, and the Broad lab's own
  blog recommends **Fiji's orthogonal views to verify CellProfiler's 3-D segmentation**
  ([Carpenter–Singh lab blog](https://carpenter-singh-lab.broadinstitute.org/blog/it-is-plane-to-z-how-fiji-is-a-great-companion-for-visually-verifying-cellprofilers-3d-segmentation);
  [CellProfiler 3.0, PubMed 29969450](https://pubmed.ncbi.nlm.nih.gov/29969450/)). A later 3-D viewer window with plane
  controls exists in CellProfiler 4 (figure caption only; capability not verified).
- **Lesson**: a screening tool's users needed ortho cuts *first*; CellProfiler shipped analysis without them and
  sent users to another app. That is exactly All-Well's position today.

### Cellpose GUI
- A separate 3-D GUI (`python -m cellpose --Zstack`) with XY plus **orthogonal XZ/YZ views**; the docs tell users to
  look at YZ/XZ when 3-D segmentation fails; `anisotropy` = Z pixel size / XY pixel size; `stitch_threshold` stitches
  per-plane masks by IoU ([Cellpose 3-D docs](https://cellpose.readthedocs.io/en/latest/do3d.html);
  [GUI docs](https://cellpose.readthedocs.io/en/latest/gui.html)).
- **Lesson**: the segmentation authors themselves treat ortho cuts as **the** 3-D QC view. All-Well's users choose
  between 3-D watershed, Cellpose native 3-D and per-plane stitched — the ortho cut is where those differ visibly
  (stitching errors show as steps in XZ).

### ilastik
- Three orthogonal slicing views (x-view shows YZ, y-view XZ, z-view XY) plus a dockable 3-D view whose slicing-plane
  toggles can obstruct rotation ([ilastik navigation](https://www.ilastik.org/documentation/basics/navigation)).
- **Lesson**: a quad layout (XY, XZ, YZ, 3-D) is common in segmentation tools; ilastik's own docs concede the 3-D
  pane is secondary.

### Aivia (Leica)
- 3-D/4-D rendering, meshes per object group with solid / wireframe / points modes; a Relational Spreadsheet
  ([Aivia mesh display](https://aivia-software.atlassian.net/wiki/spaces/AW/pages/102268939/Mesh+display);
  [Object Relation Tool](https://aivia-software.atlassian.net/wiki/spaces/AW/pages/1849294867/Object+Relation+Tool)).
  Whether a spreadsheet row highlights the object in 3-D was not confirmed by the docs found.

### Harmony / Columbus (Revvity) and MetaXpress (Molecular Devices) — plate scale
- Harmony: interactive 3-D and XYZ viewers, **Z-stack overviews and galleries**, 3-D spheroid analysis on Opera
  Phenix data ([Revvity spheroid note](https://resources.revvity.com/pdfs/tch-3d-volumetric-and-zonal-analysis-of-solid-spheroids.pdf);
  [Harmony flyer](https://resources.revvity.com/pdfs/fly-harmony-software.pdf);
  [HCS in three dimensions](https://resources.revvity.com/pdfs/wht-high-content-screeninig-in-three-dimensions.pdf)).
- MetaXpress: a 3-D Analysis Module rebuilds a Z stack into 3-D objects; a 3-D viewer exists but is thinly
  documented ([MD 3-D module flyer](https://www.moleculardevices.com/sites/default/files/en/asset/dd/data-sheets/flyer-3d-image-analysis-module.pdf);
  [IN Carta VoluMetrics guide](https://www.moleculardevices.com/sites/default/files/en/assets/user-guide/dd/img/in-carta-volumetrics-user-guide-5087399a.pdf)).
- **At plate scale neither shows 3-D per well**: the plate is a heat map of 3-D readouts; 3-D is opened for one well
  or one field *(practitioner knowledge, consistent with the galleries in the Revvity material)*. **Lesson: no
  plate-scale 3-D; per-well projection thumbnails at most.**

### Vaa3D
- Global 3-D viewer on a **downsampled** volume plus a local viewer at full resolution for a chosen region
  ([Vaa3D, Wikipedia](https://en.wikipedia.org/wiki/Vaa3D); [Vaa3D-x, PMC9832945](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC9832945/)).
- **Lesson**: the global-overview / local-detail split is the performance trick worth copying — a whole field at
  reduced resolution, one cell at full resolution.

### Neuroglancer and vizarr (web)
- Neuroglancer: WebGL, arbitrary cross-sections plus 3-D meshes, multiresolution chunked "precomputed" format with
  per-segment meshes; reads OME-Zarr ([neuroglancer](https://github.com/google/neuroglancer);
  [precomputed volume spec](https://github.com/google/neuroglancer/blob/555679c8656858ba92b9892680e7c65a94d19d87/src/neuroglancer/datasource/precomputed/volume.md)).
  Its standard layout is **three ortho panels plus a 3-D panel where clicking a segment shows its mesh**.
- vizarr (Viv): serverless, multiscale, best for 2-D; 3-D ray-casting supported but secondary
  ([Viv/vizarr, PMC9637380](https://pmc.ncbi.nlm.nih.gov/articles/PMC9637380)).
- **Lesson**: Neuroglancer's "click a segment → only that segment's mesh appears in 3-D" is the cleanest pattern for
  dense label volumes: render the selected cells, not all of them.

### Summary table

| App | Main 3-D view | Selecting a cell → numbers | Performance trick | Take for All-Well |
|---|---|---|---|---|
| napari | 2-D/3-D toggle, iso label surfaces | status-bar hover; plugins for tables | lowest pyramid level in 3-D | don't embed; borrow `iso_categorical` look |
| Imaris | Surpass scene, Surfaces, Ortho Slicer, Section view | Statistics *Selection* tab; plot ↔ scene highlight | pyramids, GPU | two-way plot ↔ object link |
| arivis | synced 2-D + 3-D split | sortable objects table | bricked out-of-core | 2-D and 3-D side by side |
| ZEN | ortho + 3-D render | table tick ↔ 3-D highlight | — | table ↔ view highlight |
| Fiji | Orthogonal Views; 3D Viewer; BDV | via ROI Manager / MorphoLibJ tables | BDV multiresolution | copy the ortho geometry |
| CellProfiler | XY only (users sent to Fiji) | CPA plots ↔ images | — | ortho is the missing first step |
| Cellpose | XY + XZ/YZ | none | — | ortho is the 3-D QC view |
| ilastik | 3 ortho + optional 3-D | object features table | blockwise | 3-D pane is secondary |
| Aivia | 3-D render, mesh modes | relational spreadsheet | — | solid / outline modes |
| Harmony / MetaXpress | per-field 3-D viewer, Z galleries | well/field tables | plate = readout heat map | no 3-D at plate scale |
| Vaa3D | global (downsampled) + local (full res) | — | two-tier resolution | overview + per-cell detail |
| Neuroglancer / vizarr | 3 ortho + 3-D meshes | click segment → its mesh | chunked multires, per-segment meshes | render selected cells only |

---

## 2. Options for All-Well

Six options, cheapest first. Shared ground rules for all of them, from the tracker's §6:
nothing said by colour alone (§6.8); no fixed widths (§6.7, CLAUDE.md §7.10 #3); theme tokens only; each surface hidden
until used gets a phone-size test through its page's real builder (§7.10 #1); the Z bar stays the one Z control,
and every 3-D surface reads its plane from `ctx.state.image_view.z_view` rather than keeping its own.

### Option A — Orthogonal slices on the image surfaces (R17)
- **Sees/does**: the XY image with an XZ strip under it and a YZ strip to its right, Fiji geometry. A thin crosshair
  marks the chosen point; clicking the XY image moves the crosshair's X,Y; the Z bar (or clicking in a strip) moves Z,
  and the XY image shows that plane. Mask outlines are drawn in each strip as the cut through each 3-D cell, solid; the
  selected cell's cut is in the selection ink.
- **Where**: Segmentation page and Playground (desk: a toggle *Side views* in the image tool row). Tracking film:
  later, in the editor's middle frame only. Phone: the XZ strip only, under the image, above the Z bar; YZ is not
  shown on phone (no width) — the Controls sheet says so.
- **Links**: crosshair follows the selected cell's centroid when a cell is chosen (Cell Browser click, Scatter
  popup); tracks: stepping a frame keeps the crosshair on the tracked cell's new centroid.
- **Tech**: matplotlib, three `Axes` in one figure (GridSpec) — the strips are cheap slices of the already-decoded
  stack (`arr[:, y, :]`, `arr[:, :, x]`). The aspect issue: strips zoom with XY (they show the XY view's visible X/Y
  range), drawn at true µm aspect when tall enough, otherwise with a stated exaggeration (minimum strip height
  96 px desk, 72 px phone).
- **Cost/risk**: low. No new dependency, no GL, works on phone and on headless report rendering. Memory: needs the
  whole stack of the field decoded (92 MB/channel) — the Z bar's prefetch already pays this for scrubbing.
- **Accessibility**: crosshair is two lines plus a numeric readout `x 1,204 · y 688 · plane 6`; keyboard: arrow keys
  move the crosshair while the canvas has focus (Z keys stay `,` `.`).
- **Can't show**: shape in any direction other than the axes; a cell oblique to the axes looks thinner than it is.

### Option B — Side projections (max-intensity XZ / YZ)
- Same frame as A with a *Cut / Max* choice on each strip: *Max* projects along Y (for XZ) over the **visible** XY
  window or over the selected cell's bounding box, so the strip shows every cell in that region, not only those under
  the crosshair.
- Cheap (one `max(axis=1)` over the visible window); honest caption required: `Max along y over the shown region`.
- Weakness: overlapping cells merge; label outlines can't be drawn meaningfully on a MIP (draw label MIP outlines only
  in *Cut*). Best as a **mode of A**, not a separate feature.

### Option C — Per-cell 3-D inspector
- **Sees/does**: selecting one cell (on any image page, in the Cell Browser, or a Scatter point) opens a card in the
  right dock: the cell's crop as XY / XZ / YZ at full resolution and true aspect (a 64–160 px crop × 11 planes is
  legible at any size), a **small rotatable surface** of that one 3-D mask, a per-plane area profile (the cell's
  footprint area on each plane — which shows a stitching split at a glance), and its measurements (volume µm³,
  surface area, sphericity, Z extent, centre plane, mean intensity per channel). A timepoint stepper shows the same
  tracked cell over time.
- **Where**: desk — the existing right dock (`Metrics.dock_w` 360 px); Tracking — the editor's cell inspector
  (280 px, `cell_inspector_w`) gets the ortho triplet only. Phone — a full-screen sheet from the cell's long-press /
  "Inspect cell" button; the surface becomes a still with ⟲ ⟳ buttons (45° steps).
- **Tech**: mesh by `skimage.measure.marching_cubes` on the cell's crop (already a dependency), spacing = (z_step, px,
  px), decimated to ≤ 3,000 faces; drawn with matplotlib `mplot3d` `Poly3DCollection` (software, no GL, renders
  offscreen for phone and for exports) — interactive drag-rotate at ~10–20 fps for that size *(estimate; to be
  measured)*. An optional GL path (pyqtgraph.opengl `GLMeshItem`) can replace the painter later behind the same view.
- **Cost/risk**: medium. No new dependency in the matplotlib path. mplot3d has no true depth sorting for intersecting
  meshes — fine for one closed surface, unfit for many cells (which is why C draws one cell, plus optionally its
  touching neighbours as faint wireframes).
- **Accessibility**: rotate by buttons and arrow keys as well as drag; every measured number is text; the surface is
  decoration of numbers, never the only carrier.
- **Can't show**: the cell in its tissue context (the crop is the cell's box + margin); intensities inside the surface.

### Option D — Cell Browser "planes" tile
- **Sees/does**: a Cell Browser display choice *Tile shows: Centre plane / Planes strip / Side view*. *Planes strip*
  makes each tile a small horizontal film of the cell's planes (only those it occupies, plus one either side),
  outline per plane; *Side view* makes each tile the cell's XY crop with its XZ cut under it.
- Lets a user scan hundreds of 3-D cells for stitching errors (a cell that vanishes and reappears) faster than any
  rotatable view. Matplotlib/QImage compose, reuses the tile pipeline; tile height grows (state it). Phone: tiles in
  one column already; *Planes strip* wraps to two rows.
- **Cost/risk**: low–medium; memory per tile is the crop × planes, small. Rotating tiles (animated) rejected: motion
  across a grid of hundreds of tiles is noisy, costly and hard on vestibular-sensitive users.

### Option E — Full volume render (R18) in a separate window
- **Sees/does**: a *3-D view* window for one field: volume ray-cast (MIP or attenuated) of chosen channels, label
  surfaces of the whole-volume masks (all, or only selected/filtered cells — Neuroglancer's pattern), clipping plane
  linked to the Z bar, turntable, snapshot export. Selection is two-way: pick a surface → selects the cell app-wide.
- **Tech**: vispy (`scene.visuals.Volume`, `Isosurface`/`Mesh`) in a `QOpenGLWidget`; **not napari** (own
  application object, theme, plugin stack, payload; 3-D uses lowest pyramid level; labels uneditable in 3-D).
  Downsample 2× in XY for the field (1024² × 11 ≈ 23 MB/channel uint16 texture), full res for a selected cell's box
  (Vaa3D's two-tier trick).
- **Cost/risk**: high. New dependency (vispy + PyOpenGL-free but GL-dependent); **macOS deprecates OpenGL**
  (frozen at 4.1; still works but unmaintained by Apple, [PCL#3370](https://github.com/PointCloudLibrary/pcl/issues/3370));
  PyInstaller bundling of GL frameworks has a history of macOS breakage
  ([PyInstaller changelog](https://pyinstaller.org/en/v6.3.0/CHANGES.html);
  [VTK + PyQt + macOS no rendering](https://discourse.vtk.org/t/vtk-9-pyqt-macos-no-rendering/3358));
  remote desktops/VMs without GPU get Mesa software GL or nothing. The fast lane's offscreen QPA has no GL context, so
  tests need an EGL/OSMesa path or a stub. Phone: no interactive GL; an offscreen still with rotate buttons at most.
- **Can't show / risk to honesty**: rendering transfer functions change apparent cell size — a volume render must
  never be presented as the measurement.

### Option F — Plate-scale side view
- A Plate/Image Table column or tooltip showing each well's XZ max projection as a thumbnail strip (e.g. 96 × 24 px),
  for spheroid/organoid-like screens where thickness differs by condition. Matches what HCS vendors do (readout heat
  map + per-well gallery), never a 3-D render per well.
- Cost: medium (needs a per-field projection cached at run time or computed lazily); value only for thick samples.
  Lowest priority for 11-plane monolayers.

### Recommendation and phased path

1. **Phase 1 — R17 as Option A with B as its mode** (Segmentation + Playground; XZ-only on phone). It answers the
   question users ask first (Cellpose and the Broad both point users at ortho cuts for 3-D QC), costs no dependency,
   renders everywhere the app renders, and fixes nothing that isn't on screen. Two decisions for the user: the
   exaggeration rule (true aspect where ≥ 96 px, else stated stretch) and whether Tracking's film gets it in phase 1.
2. **Phase 2 — Option C (per-cell inspector) and Option D (planes tile).** This is where a 3-D cell becomes
   tied to its numbers and its track — the Imaris/ZEN "select ↔ highlight ↔ statistics" loop — at the scale where
   software rendering is fast enough. It satisfies most of R18's intent (a rotatable 3-D view of whole-volume masks)
   without GL.
3. **Phase 3 — Option E only if asked for after phase 2**, as a desk-only window behind a profile flag
   (`profiles/*.toml`), preceded by a spike: build the macOS .app with vispy, open it on Intel and Apple Silicon and
   on a GPU-less VM, measure the .app's size increase, and decide. Option F only for a thick-sample user.

R18's wording ("an embedded OpenGL viewer (vispy or napari)") should be rewritten when phase 2 is decided: what is
wanted is "a rotatable 3-D view of a cell and its whole-volume mask"; GL is one way to get it.

---

## 3. Mock-up specifications (static frames)

### Palette (grey theme — `ui/theme.DEFAULT_THEME = "grey"`, values from `ui/palettes.GREY`)

| Token | Hex | Use in the frames |
|---|---|---|
| `frame` | `#0B0D0F` | window ground |
| `titlebar` | `#191B1E` | title bar |
| `canvas` | `#141618` | page background |
| `rail` | `#1F2226` | left rail, right dock base |
| `card` | `#24272C` | cards in the dock |
| `control` | `#2D3137` | button fills |
| `hover` / `active` | `#373C43` / `#3E444D` | states |
| `hairline` | `#3F444B` | dividers, strip frames |
| `button_edge` / `field_edge` | `#6C727A` / `#787E86` | control edges |
| `text_primary` | `#EAECEE` | values, labels that matter |
| `text_secondary` | `#A1A7AF` | captions, units, help |
| `text_disabled` | `#7F858D` | disabled labels |
| `accent` | `#2D8CEB` | selection outline, crosshair, slider fill |
| `accent_text` | `#4F9EEE` | links, selected value text |
| `selected` / `selected_fg` | `#22415E` / `#D6E6F8` | selected row / its text |
| `plot_bg` | `#0A0C10` | image/plot backgrounds |
| `warn` | `#FFB300` | only for a real warning (not used in these frames) |
| `success` / `danger` | `#3FB950` / `#FF6B6B` | not used here |
| `cell_outline` | `#FF4040` | the app-wide mask outline ink (grey theme does not override the base value) |
| `track_off_plane` | `#F0C060` | the dashed footprint on a plane the cell does not occupy (existing convention) |
| `accent2` | `#6D5BE5` | neighbouring cells' faint wireframe in the inspector (a second normal group, never an anomaly) |

Layout metrics from `ui.theme.Metrics`: `rail_w` 329, `dock_w` 360, `dock_label_w` 96, `cell_inspector_w` 280;
44 pt touch floor on phone (`core/phone_layout.py`). Title bar height drawn as 44 px (approximate; use the app's).
Fonts: the theme's sans-serif (Inter where installed), numbers tabular.

Image content used in all frames: a DAPI-like nuclear channel shown in grey LUT on `plot_bg`, plus a GFP channel
in green LUT where noted; data = 2048 × 2048 px, 11 planes, 0.65 µm/px, Z step 2.0 µm (anisotropy 3.08).

---

### Mock-up 1 — Option A: *Side views* on the Segmentation page (desk 1440 × 900)

Regions (x, y, w, h in px):
1. **Title bar** (0, 0, 1440, 44) `titlebar`. Unchanged.
2. **Left rail** (0, 44, 329, 856) `rail`. Unchanged; *Image Browser ▸ Segmentation* selected (`selected` fill,
   `selected_fg` text).
3. **Centre page** (329, 44, 751, 856) `canvas`, content inset `Metrics.page_inset`.
   - **Tool row** (345, 56, 719, 32): existing controls, then a new checkable button **`Side views`** (checked: `active`
     fill, `accent` 2 px underline, text `text_primary`), then a choice **`Side views show: Cut ▾`** with entries
     `Cut through the crosshair` / `Max over the shown region` (a plain combo; Qt's own popup arrow only — one arrow,
     CLAUDE.md §7.12).
   - **Image figure** (345, 96, 719, 664) one matplotlib figure, `plot_bg`, three axes:
     - **XY** (345, 96, 575, 575): plane 6 of 11, view zoomed to a 600 × 600 px region (x 900–1500, y 400–1000) so
       nuclei ~ 40 px wide on screen. Mask outlines: cells present on plane 6 solid 1 px `cell_outline #FF4040`; 3-D
       cells not on this plane drawn as their footprint dashed in `track_off_plane #F0C060` (today's convention).
       Selected cell (#1,482): outline 2 px `accent #2D8CEB`. Crosshair: two 1 px `accent` lines at x 1,204 / y 688,
       with a 6 px gap around the centre so the pixel under it stays visible.
     - **YZ strip** (928, 96, 136, 575) right of XY, same Y scale. 11 planes at true aspect: 11 × 2.0 µm = 22 µm;
       XY scale 575 px / (600 × 0.65 µm = 390 µm) = 1.47 px/µm → 32 px wide at true aspect, under the 96 px minimum,
       so drawn **×3 stretched** to 97 px plus axis ticks (plane numbers 1, 6, 11 at top in `text_secondary` 10 pt).
       Content: the column x = 1,204 through all planes, nuclei as vertical ellipses ~ 6 planes tall; each 3-D cell's
       cut outlined solid `cell_outline`; selected cell's cut `accent` 2 px; a horizontal `accent` 1 px line at
       plane 6 (Z crosshair) and a vertical one at y 688.
     - **XZ strip** (345, 679, 575, 81) under XY, same X scale, ×3 stretch → 97 px drawn into 81 px plot + ticks
       (minimum honoured by the figure growing; figure total height 664). Same drawing rules; a stitched cell that
       split shows as two stacked outlines.
     - **Corner box** (928, 679, 136, 81): text block in `text_secondary` 11 pt: `Z stretched ×3` / `true: 2.0 µm per
       plane` / `x 1,204 · y 688` / `plane 6`. (Text — not colour — states the stretch, §6.8.)
     - Burned-in chip top-left of XY (existing): `Plane 6 of 11 · measured as a whole volume` neutral tone.
   - **Z bar** (345, 768, 719, 36): unchanged — `[Show: One plane]  ‹  ›  6 / 11  ━━━━━●━━━━━━`, slider fill `accent`.
   - **Status line** (345, 812, 719, 20) `text_secondary`: `Side views cut through x 1,204, y 688. Click the image to
     move the cut; , and . change the plane.`
4. **Right dock** (1080, 44, 360, 856) `rail`: existing Properties; a new card **`Side views`** (`card`), rows with
   label column 96 px: `Show` → `Cut through the crosshair`; `Follow selected cell` switch (on); `Stretch Z` →
   `Automatic (×3)`; help line `Automatic stretches only when a true-scale strip would be under 96 px tall.`
- **Honest / not shown**: the stretch factor and true plane spacing are printed; the strip shows only the region the
  XY view shows (caption on hover: `Side views cover the shown region, x 900–1,500`); oblique shape is not shown.
- **Disabled states**: a 2-D dataset shows no button; a one-plane field shows it disabled, tooltip
  `This field has one plane.` (the Z bar's own sentence).

**Phone variant (390 × 844 upright; the test suite's phone is 432 × 936 — same structure)**: top bar 56; image
(0, 56, 390, 390) XY; XZ strip (0, 450, 390, 72) at the same X scale with `Z ×3` printed in its top-right corner
in `text_secondary`; Z bar below (chevrons 44 × 44, slider on its own full-width row, §6.7); status two lines,
wrapping; YZ omitted — the ⚙ Controls sheet's *Side views* row reads `Side view: XZ under the image (YZ needs a
wider screen)`. No fixed widths.

---

### Mock-up 2 — Option C: per-cell 3-D inspector (desk 1440 × 900, dock card)

Context: same Segmentation page as mock-up 1 with *Side views* off; cell #1,482 selected (well C04, field 3, t 12).

- Regions 1–3 as above; XY image (345, 96, 719, 664) shows the cell outlined 2 px `accent`, neighbours in
  `cell_outline`.
- **Right dock** (1080, 44, 360, 856) `rail`, one card **`Cell 1,482`** (1088, 52, 344, 840) `card`, radius from
  theme, sections separated by `hairline`:
  1. **Header row** (1088, 52, 344, 40): title `Cell 1,482` `text_primary` 14 pt semibold; right-aligned secondary
     `C04 · field 3 · t 12`; a ✕ close tool button (no arrow).
  2. **Ortho triplet** (1100, 100, 320, 300): three panels on `plot_bg`, at **true µm aspect** (crop 96 × 96 px =
     62 µm; 11 planes = 22 µm):
     - XY at plane 6 (1100, 100, 200, 200): the nucleus filling ~60% of the crop, outline 2 px `accent`, neighbours'
       edges 1 px `cell_outline` at 60% opacity, a 1 px `accent` crosshair.
     - YZ (1308, 100, 71, 200): elongated vertical cut, outline `accent`.
     - XZ (1100, 308, 200, 71), under XY at the same X scale (200 px = 62 µm → 3.22 px/µm, so 22 µm = 71 px).
     - Caption at (1100, 383, 320, 16) (secondary 10 pt): `True scale · 0.65 µm per pixel, 2.0 µm per plane`.
  3. **Surface** (1100, 404, 320, 200) `plot_bg`: the cell's mask as a lit surface (marching cubes, ~2,000 faces),
     face colour `accent #2D8CEB` at 85% lightness variation by lighting, edges none; neighbours touching it drawn as
     `accent2 #6D5BE5` wireframe at 40% opacity (toggle). A 3-axis gizmo bottom-left (x, y, z letters in
     `text_secondary`) and a 10 µm scale bar in `text_primary`. Under it a control row (1100, 608, 320, 32):
     `⟲` `⟳` tool buttons (tooltips `Rotate left 45°` / `Rotate right 45°`), `Reset view`, a check `Show neighbours`.
     Caption: `Drawn from the measured mask. Drag to turn.`
  4. **Planes profile** (1100, 648, 320, 84): a small bar chart, one bar per plane 1–11, height = footprint area µm²,
     bars `text_secondary` grey, the current plane's bar `accent`, planes the cell does not occupy left empty with a
     dotted baseline in `plot_undefined_ink`. Title `Area on each plane` and axis labels in `text_secondary`. A gap in
     the middle of occupied planes is the stitching-error signature, and the caption says so when it happens:
     `This cell skips plane 5. Check the stitching.`
  5. **Measurements** (1100, 740, 320, 120) label column 96 px, values right-aligned `text_primary`, units
     `text_secondary`: `Volume  1,312 µm³` · `Surface  742 µm²` · `Sphericity  0.81` · `Planes  3–9 of 11` ·
     `Centre plane  6` · `DAPI mean  2,410` · `GFP mean  618`. Link text `Show in Scatter` in `accent_text`.
  6. **Track row** (1100, 864, 320, 24): `‹  t 12 of 48  ›` stepping the same tracked cell; when the track ends:
     `Track ends at t 31.` (secondary).
- **Honest / not shown**: the surface is a picture of the mask, not of the signal; numbers come from the run's CSV,
  not recomputed from the mesh (the card says `Values from the run` on hover); a cell clipped by the crop margin
  shows `Cut at the field edge` in place of Volume.

**Phone variant (390 × 844)**: a full-screen sheet opened by `Inspect cell` (44 pt) after tapping a cell; sections
stack in the same order, each full width minus 16 px insets: ortho triplet 358 × 224, surface 358 × 240 as a
**still** re-rendered offscreen on each ⟲ / ⟳ tap (no drag), planes profile 358 × 96, measurements as rows, track
stepper with 44 pt chevrons; `Done` top-right. Scrolls vertically only.

---

### Mock-up 3 — Option D: Cell Browser *Planes strip* tiles (desk 1440 × 900)

- Regions 1–2 as above; centre page (329, 44, 1111, 856) with the dock closed.
- **Control row** (345, 56, 1079, 32): existing sort/criteria controls, plus a choice **`Tiles show: Planes strip ▾`**
  with entries `Centre plane` (today's default) / `Planes strip` / `Side view`.
- **Tile grid** (345, 96, 1079, 744), `canvas`, 16 px gutters: each tile 520 × 104 → two columns × six rows visible.
  A tile: header line (secondary 10 pt) `C04 · f3 · cell 1,482 · planes 3–9`; below it the cell's planes 2 to 10
  (occupied ± 1) as 9 squares of 56 × 56 px on `plot_bg`, 2 px apart, each with its plane number burned bottom-left
  in the Image Table chrome font; occupied planes outlined solid `cell_outline`, the two flanking planes with no
  outline and the number in `text_disabled`; the centre plane's square framed 2 px `accent`. A tile whose cell skips
  a plane shows that square with `no mask` in `plot_undefined_ink` and a dashed `hairline` frame — the gap is text and
  shape, not colour alone.
- **Selected tile**: `selected #22415E` backing behind the header, `selected_fg` header text.
- **Status line** (345, 848, 1079, 20) secondary: `Showing 12 of 2,304 cells · each tile shows the planes the cell
  occupies, plus one either side.`
- **Side view variant** of the same tile: 104 × 140: XY crop 104 × 104 above its XZ cut 104 × 36 at true aspect
  (stretch printed `×1` or `×N` in the cut's corner).
- **Phone (390 × 844)**: one column; a planes-strip tile wraps to two rows of 5 squares at 64 px; header wraps.

---

## 4. Open questions to put to the user before building

1. Ortho strips: true aspect with automatic stretch (recommended) or always true aspect (strips may be 16 px)?
2. Should *Side views* also appear in the Tracking editor's middle frame in phase 1?
3. Is a software-rendered, one-cell surface (Option C) enough for R18's purpose, with GL (Option E) re-decided only
   after it ships?
4. Option D's default stays *Centre plane* (today's behaviour); confirm.
5. Exports: should the ortho figure and the inspector's surface join Batch Export / the report (`allwell_report.py`)?
   Option A and C are matplotlib, so they can; Option E could not render headless.
