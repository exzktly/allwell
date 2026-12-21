# R18 — The 3-D view window (option E, Q163, Q171; stage 3)

Spec sources: tracker row R18 and §8a Q163, Q171 (`_Docs/Markdowns/Z_STACK_TRACKER.md` lines 1261, 1688, 1696 at
`e1ee72dee`); the build measurement /tmp/claude-0/s/965629431244/scratchpad/r18_measure.md (§1 backends and frame times, §2
PyInstaller, §4 the Mac checklist M1–M8, §5 its recommendation); the design review
/tmp/claude-0/s/965629431244/scratchpad/ux3d_report.md (§2 "Option E", and its warning that *a volume render must never be
presented as the measurement*). Style follows R17a's brief (r17a_brief.md) and R30's (r30_brief.md).

**The ruling (Q171).** Build it behind a profile flag, **off by default**, with an OpenGL 2.1 check run **in a subprocess,
before vispy is imported anywhere in the app's process**, that falls back to a sentence pointing at the side views (R17) and
the per-cell inspector (R30). The user runs the Mac checklist M1–M8 before it is turned on by default; turning it on is a
later one-line change (§1.4), not part of this row.

**Depends on R17a being merged.** The readers it needs exist only on branch `zstack/r17a` (commit `28ec316f9`, worktree
`.claude/worktrees/r17a`), not on `zstack/pr-next`: `review/data/frame_load.field_stack` (line 664 there),
`review/data/volume_mask.label_stack` (line 101), `review/data/dataset_dims.dataset_scale` (line 221) and `source_planes`
(line 180), and the words in `review/domain/side_views.py` (`SPACING_UNKNOWN`, `TRUE_SCALE`, `plane_aspect`, `stretch_lines`).
Re-read them on the merged tree first; never write a second stack reader. R30 (the inspector) is not built yet; the
fallback sentence names it only in a build that has it (§4.4).

---

## 1. The profile flag — what exists, and the one mechanism this row must add

### 1.1 What exists (read, verified)
- `core/profile.py` (191 lines; ARCHITECTURE's *Build profiles* section still calls it `review/core/profile.py` at line
  ~6554 — stale, fix it in the same docs pass). `Profile(name, features, subtabs)`; `features is None` means *the full app,
  admit everything*; `active_profile()` reads `ALLWELL_PROFILE`, then a baked `active_profile.txt`, else `FULL`.
- `profiles/full.toml` is the catalog of removable features: `name`, `paths`, `tests`, optional `keep`, and optional
  **`deps`** (import names, e.g. Multivariate's `["sklearn", "umap", "pynndescent"]`, Cellpose's
  `["cellpose", "torch", "torchvision"]`). `profiles/thin.toml` and `plotting_only.toml` are allowlists (`features = [...]`).
- `scripts/profile_build.py`: `admits(entry, features, subtabs)` (mirrors `Profile.includes`), `compute_exclusions(catalog,
  features, subtabs) -> Exclusions(features, repo_paths, deps)`, `trim_readme_for_profile` (drops `###` sections mapped in
  `README_SECTION_FEATURES`, line 127), `bundle_name`.
- `_Docs/_Installation/all_well.spec` (924 lines): lines 92–117 compute exclusions **only when `_profile_active`** (a profile
  other than unset/`full`); line 205 filters the bundled packages and line 233 trims the README under the same condition;
  `_dep_included(*names)` (line 646) gates a package's collect; `_qt_excludes` (lines 772–793) excludes
  `PySide6.QtTest` (line 791), `PySide6.QtOpenGL` and `PySide6.QtOpenGLWidgets` (line 792) on **every** build, under the
  comment "The app imports only QtCore, QtGui, QtWidgets and QtSvg" (line 766).
- How a removable feature is held removable: `tests/test_feature_removal.py` (comment-out via `_prune_registry`, deletion
  via an `_ImportBlocker` on `sys.meta_path`, `_exercise` sweeps every page and sub-tab; all `slow`),
  `tests/test_feature_profile.py` (registry filtering, `test_thin_profile_matches_this_branch` lists what thin leaves out on
  purpose, `test_every_non_removable_subleaf_is_absent_from_the_strip_catalog` holds a descriptor flag against the
  catalog), `tests/test_profile_build.py` (binary dep-gating), `tests/test_derive_profile.py` (the strip plan).
- A feature with no rail entry is a descriptor with no `group` and no `build`, offering `services` (R30's plan uses the same
  shape; `FeatureRegistry.top_level()` returns only descriptors with a `group`, `review/core/feature_registry.py:314`).
  Callers reach a removable feature only through a service and build their control only when it exists — the pattern is
  `review/features/tracking/viewer_view.py:577` (`if self.ctx.features.service("image_browser.show_cell") is not None:`).

### 1.2 The gap
The mechanism is **subtractive**: the full app is everything declared, and a profile can only take away. There is no way to
declare a feature that the *default* run and the *default* build leave out. And because the spec computes exclusions only
under an active profile, `_dep_included("vispy")` is **True in the default build** — so a vispy collect added under it would
ship in every binary. "Off by default" therefore needs an opt-in rule, applied at the same three levels (runtime, binary,
source) through the one predicate, exactly as the existing rules are. **This changes the documented invariant "`features is
None` = admit everything", so it needs the orchestrator's agreement before code (Q-V1).**

### 1.3 The opt-in rule (recommended)
- `FeatureDescriptor.opt_in: bool = False` (`review/core/feature_registry.py`, beside `removable`, with a comment saying why).
- `Profile` gains `opt_in: frozenset = frozenset()`; `load_profile` reads a top-level `opt_in = [...]` list.
  `Profile.includes(d)`: a descriptor with `getattr(d, "opt_in", False)` is admitted **only** when its name is in
  `profile.opt_in` or in `profile.features`; everything else unchanged. `FULL` has an empty `opt_in`, so the default run
  leaves it out. (Duck-typed `getattr` because `scripts/derive_profile.py` passes a shim, `Profile.includes` docstring.)
- Catalog entry in `profiles/full.toml`, with `opt_in = true` mirrored on the entry so `admits()` (which reads the catalog,
  not descriptors) agrees:
  ```toml
  [[feature]]
  name = "3-D View"
  # Off by default (Q171): admitted only by a profile that names it in `opt_in` or `features`.
  opt_in = true
  paths = ["review/features/view_3d"]
  tests = ["tests/test_view_3d_*.py"]
  deps = ["vispy", "OpenGL", "freetype", "hsluv"]   # import names; kiwisolver is NOT here, matplotlib needs it
  ```
- `scripts/profile_build.admits(entry, features, subtabs, opt_in=())` honours `entry.get("opt_in")` the same way;
  `compute_exclusions(..., opt_in=())` passes it through. `derive_profile.py`'s shim carries `opt_in` too.
- New profile `profiles/with_3d.toml`: `name = "with_3d"`, no `features` (so: the full app), `opt_in = ["3-D View"]`.
  `ALLWELL_PROFILE=with_3d python allwell.py` runs it; `ALLWELL_PROFILE=with_3d scripts/build_executable.sh --clean`
  builds `AllWell-<version>-with_3d`.
- `active_profile()`'s announcement says "features outside it are absent", which is false for `with_3d`; for a profile whose
  only difference is `opt_in`, log `Running the 'with_3d' feature profile, from <source>: the full app plus 3-D View.`
  (log line, listed in §9 anyway).
- **The spec must compute exclusions for every build**, the default included: `_ex = compute_exclusions(catalog,
  _prof.get("features") if _profile_active else None, …, opt_in=_prof.get("opt_in") if _profile_active else ())`; filter the
  bundled packages (line 205) and trim the README (line 233) whenever `_ex.repo_paths` / `_ex.features` is non-empty, not
  only under `_profile_active`. The bundle *name* stays keyed on `_profile_active`, so the default build is still
  `AllWell-<version>`. `trim_readme_for_profile` needs an `excluded=` (or `opt_in`) argument so the default build's manual
  drops the 3-D view section; map `"3-D view"` → `"3-D View"` in `README_SECTION_FEATURES`.
- Guard, in the shape of `test_every_non_removable_subleaf_is_absent_from_the_strip_catalog`: every descriptor with
  `opt_in=True` has a catalog entry with `opt_in = true`, and every such entry names an `opt_in` descriptor.

### 1.4 Turning it on later
After M1–M8 pass: set `opt_in=False` on the descriptor and delete `opt_in = true` from the catalog entry (one commit, with the
checklist's results in the tracker row). `with_3d.toml` then changes nothing and can be deleted. Say this in ARCHITECTURE.

---

## 2. The package, and where the window lives

New feature package **`review/features/view_3d/`** (not `volume_view`: `review/features/image_browser/review_image/
volume_view.py` already exists and means something else). Descriptor in `review/features/registry.py::_features()`:
`FeatureDescriptor(name="3-D View", opt_in=True, states=(StateSpec("view_3d", _state_view_3d),), services={"view_3d.open":
…, "view_3d.phone_note": …})`, no `group`, no `build`. Lazy factories, like every other service. Module names per
ARCHITECTURE §3 (`test_architecture_contracts.py::test_feature_module_naming`, line 615; `_private` names are allowed):

| Module | Qt? | What |
|---|---|---|
| `state.py` | no | dataclass: the target frame (well, fov, tp), channel, *Show* mode, Z stretch, the cached GL verdict |
| `probe_compute.py` | no | `parse_probe(returncode, stdout, stderr, timed_out) -> GlVerdict`, `MIN_GL = (2, 1)`, the software-renderer names, every probe sentence |
| `_gl_probe.py` | Qt, own process | the subprocess script (§5); spawned by path, so it puts the repository root on `sys.path` itself (CLAUDE.md §3) |
| `volume_compute.py` | no (numpy, skimage) | stride, shrinking, mesh budget, picking, scale, every window sentence (§4) |
| `collect.py` | no | the reads through R17a's readers, the included-cell set, the plane-spacing check |
| `controller.py` | Qt | `open_view(ctx, target, focus=None)`, the probe run, focus wiring, phone handling |
| `window_view.py` | Qt, **no vispy** | the window, its controls, info lines, the checking and fallback pages |
| `canvas_view.py` | Qt + **vispy** | the only app module that imports vispy; imported lazily by `window_view` **after** a passing verdict |

**The window.** One per app, non-modal, owned by `ctx.window`, shown and never `exec()`-ed — the pattern of
`TrackViewerWindow` (`review/features/tracking/viewer_view.py:1579`, a `QDialog` with `setModal(False)`,
`WindowMinMaxButtonsHint`, `WA_DeleteOnClose`). Opening it again re-targets it (new frame) rather than opening a second.
Closing it closes the vispy canvas (`canvas.close()`) and drops every array (textures, meshes, stacks). **On macOS, switch
the full-screen button off** (`setWindowFlag(Qt.WindowFullscreenButtonHint, False)`, so the green button zooms instead)
until M5 shows vispy #2724's SIGSEGV does not happen with PySide6; say so at the site. Build the canvas in the window's
`__init__`, not later (vispy #2489's flash).

**Desk only.** In phone layout (`core/phone_layout.is_on()`), no entry action opens the window; the entry point is replaced
by a help line in the page's Controls sheet carrying the phone sentence (§9 S-P1), declared per CLAUDE.md §3
(`widgets.form_registry.declare`/`register` in the view; no `phone_layout` reads outside `ui/`, `core/` and a `*_phone.py`).
If the app switches to phone layout while the window is open, close the window and show that sentence.

### 2.1 Entry points (verified to exist)
Each builds its control **only** when `ctx.features.service("view_3d.open") is not None`, so the default build shows nothing,
and only on a dataset of stacks (`review/data/dataset_dims.dataset_is_volume` / the Z bar's own rule; a 2-D dataset: no
control; a one-plane field: disabled with the Z bar's existing sentence `This field has one plane.`).
1. **Segmentation page tool row** — `review/features/preview/panel_view.py:161` (`tools_row = OverflowRow()`, registered as
   `_review_image_tools_row`, where *Delete cell* and *Crop cells* are added and R17a adds *Side views*). A plain button
   (not checkable, no menu, so no arrow — §7.12): opens the page's frame (well, fov, tp) with the page's channel and LUT, and
   the focused cell highlighted.
2. **The track viewer's actions row** — `review/features/tracking/viewer_view.py:575` (`actions = OverflowRow(...)`, beside
   *Open in Segmentation*, line 579): opens the frame on show with the tracked cell focused. Tracking is removable, so it
   calls the service; it imports nothing from `view_3d`.
3. **The R30 inspector card**, when both exist: a link opening the cell's field. R30 is not built; add it in whichever row
   lands second, through the same service.
Not entry points in this row: the Cell Browser (it has no per-tile action menu; its click already focuses the cell through
`image_browser/review_image/_navigate.show_in_segmentation` → `cell_focus.focus_cell`, which the window follows), the
Playground, plots.

### 2.2 Two-way selection (the row's "with the Cell Browser and plots")
The app's one selected cell is `review/core/cell_focus` (`focus_cell`, `focused_cell`; bus event `focused_cell_changed`,
`review/core/event_bus.py:52`). The window follows it and sets it; it keeps no selection of its own.
- **App → window:** on `focused_cell_changed`, if the cell is in the window's frame, recolour its mesh faces in `accent`
  (one `set_data` of face colours, no rebuild); if it is in another frame, no highlight and the status line says so (S-W14).
  The window does **not** jump to another field on its own (Q-V3).
- **Window → app:** a click that is not a drag (press-to-release under 4 px) casts a ray through the **label volume on the
  CPU** (`volume_compute.first_label_along`) — not vispy's picking render, which wants one visual per cell — and calls
  `cell_focus.focus_cell(ctx, well, fov, tp, nid)`. Scatter, Multivariate and Spatial already ring the focused cell
  (`review/core/cell_picking.py`; `scatter/cells_tab_view.py` listens), so "plots" need no change.
- **Cell Browser:** a tile click already focuses (above), so Cell Browser → window works. **Window → Cell Browser does not:**
  `git grep` finds no `cell_focus`/`focused_cell` in `review/features/image_browser/cell_browser/`, so a focused cell is not
  marked there. Making it two-way means the Cell Browser rings the focused cell's tile on `focused_cell_changed` (Q-V4).

---

## 3. What it reads (no new readers)
`collect.py`, called off the GUI thread through `core.worker_bridge.run_off_thread` (line 66; a result for a frame that is
no longer the target is dropped, as the track viewer does):
- The channel's stack: `frame_load.field_stack(ref)` (R17a). The label volume, corrections applied:
  `volume_mask.label_stack(ctx, mask_ref, well, fov, tp)` (R17a), only on a whole-volume run (`volume_mask.is_volume`,
  line 39). A stack with no whole-volume masks draws the image only and says so (S-W11).
- Scale: `dataset_dims.dataset_scale(ctx) -> (um_per_px, um_per_plane)`; kept planes: `dataset_dims.source_planes(ctx)`.
  An even cut (kept 2, 4, 6) gives a plane gap of 2, multiplied into Z. **An uneven cut (kept 3, 5, 8) is refused with the
  reason** (S-W10), as K9 rules for Motile Tracker (Q-V2 confirms the same answer here). Unknown spacing: one plane = one
  pixel, stated with R17a's `SPACING_UNKNOWN`, never drawn as if true.
- Which cells: the included cells, by the same rule R17a's side views use for their outlines (`ri.side_included` in
  `_side_views_page.py` on the r17a branch) — find the shared function there, do not write a second inclusion rule.
- Memory: decode cost is a whole field per channel (~92 MB uint16 at 2048²×11). Keep only the shrunk arrays after upload;
  measured whole-process RSS was 775–853 MB for 2048²×11 volume only, 763–835 MB at 512² with 485k faces (r18_measure §1.2).

---

## 4. What it draws, and the data limits (both stated in the window)
Controls row (left to right): **Channel** combo (default the page's channel; LUT colour and display range from the page,
as R17a's figure takes them), **Show** choice (`Image` / `Masks` / `Image and masks`, the last drawing the image as a faint
MIP — the measurement found MIP and meshes occlude each other, §1.2 "do not composite well"), **Z stretch** (Q-V5),
**Reset view**. Under the canvas, one help-text block of lines, each present only when it applies (§9 S-W*).

1. **XY shrunk to the texture limit.** `xy_stride(height, width, max_3d) = ceil(max(height, width) / max_3d)`, at least 1,
   with `max_3d` the context's `GL_MAX_3D_TEXTURE_SIZE` from the probe (llvmpipe: 2048). The **image** is shrunk by block
   **max** (a bright spot survives; a stride would drop it, a mean would dim it); the **labels** by stride (nearest), never
   averaged — a mean of ids 1 and 3 invents cell 2. Z is not shrunk (11 planes); if a stack's planes exceed `max_3d`,
   refuse with S-W12 rather than shrink Z silently. Line S-W3 when the stride is above 1.
2. **Mesh face cap.** Meshes come from the **shrunk** label volume: per cell, `skimage.measure.marching_cubes` on its
   bounding box (`ndi.find_objects`) padded by one voxel, `step_size=2`, `spacing` = the true voxel size. **Budget 500,000
   faces** (`FACE_BUDGET`; about 6 fps with no GPU, 2.2 M faces at stride 4 cost 478 ms a frame and 7.6 M faces 3.7 GB,
   r18_measure §1.2). Order: the focused cell first, then by distance from it (from the field centre when none is focused);
   build in that order and **stop before the budget is exceeded**, so no more than the budget is ever built. Cells left out
   are counted and named (S-W4), never dropped silently (CLAUDE.md §7). A cell that yields no faces at `step_size=2` (too
   small after shrinking) is counted separately (S-W5), never counted as drawn. Merge into **one** `Mesh` visual with a
   `face_label` array (for recolouring and checks); colours `ui.theme` tokens only (`cell_outline` for cells, `accent` for
   the focused one).
3. **Scale.** The volume and the mesh share one transform: `(um_per_px * stride, um_per_px * stride, um_per_plane * gap *
   z_stretch)` in vispy's (x, y, z); the line S-W6/S-W7 states it (reuse R17a's `TRUE_SCALE` / `SPACING_UNKNOWN` /
   `stretch_lines` words where they fit).
4. **Honesty.** A fixed line S-W8: the picture is a rendering, not the measurement (ux3d_report §2 Option E).
5. **Speed readout.** The window prints the last frame's time (S-W9), from the canvas's draw events; M6 asks for it, and it
   is the only way a user can tell slow from stuck.
6. **Software GL.** When the probe's renderer is a software one (`llvmpipe`, `softpipe`, `Apple Software Renderer`,
   `Microsoft Basic Render`, `SwiftShader`, `GDI Generic`), open anyway and add S-W2.

Not in this row (each a decision, Q-V6): a clipping plane or plane marker linked to the Z bar; stepping time; more than one
channel at once; translucent rendering (its timings were not understood, r18_measure §1.2); a snapshot or Saved Plots/report
entry (the report is headless and GL cannot be assumed there; vispy's EGL backend could, measured working, but that is a
second rendering path).

---

## 5. The GL check
**Why a subprocess:** below GL 2.1 vispy's first draw **segfaults** (measured with `MESA_GL_VERSION_OVERRIDE=1.4`), and under
the offscreen QPA it raises `IndexError` in `glir.py` with no context; a native crash kills All-Well's window. So the parent
process never imports vispy or PyOpenGL until a subprocess has drawn with them.

- **Spawn.** Source: `[sys.executable, <path of _gl_probe.py>]`. Frozen: `[sys.executable, "--run-gl-probe"]`, a new
  dispatch in `all_well_launcher._dispatch()` (line 172; the `--run-report` / `--run-identity` blocks are the pattern,
  `util.frozen_io.ensure_std_streams` included), and add it to `tests/test_bootstrap_frozen_dispatch.py`. Same environment
  as the parent (so `QT_QPA_PLATFORM`, `DISPLAY`, `MESA_*` pass through). Off the GUI thread; **timeout 20 s**.
- **What the probe does, in order, stopping at the first failure:** `QApplication`; `QOpenGLContext().create()`; make it
  current on a `QOffscreenSurface`; read `GL_VERSION`, `GL_RENDERER`, `GL_VENDOR` with `ctx.functions().glGetString`
  (r18m/probe_gl.py shape); **only if the version passes**, import `OpenGL.GL` and read `GL_MAX_3D_TEXTURE_SIZE`; then
  import vispy (`vispy.use("pyside6")`) and render one tiny `SceneCanvas` holding a 4×4×4 `Volume`, a small `Mesh` with a
  `ShadingFilter`, and a `Text` (every visual the window uses, so the frozen app's missing hidden import, `glsl/`, `GL.dat`
  or Quartz/CoreText load surfaces here, r18_measure §2.2 and §4). Print **one line** `ALLWELL_GL_PROBE {json}` on stdout
  with `created`, `version`, `renderer`, `vendor`, `max_3d_texture`, `draw` (`"ok"`, `"not tried"` or the error text) and
  `vispy`/`PyOpenGL` versions; exit 0.
- **Verdict** (`probe_compute.parse_probe`, pure): find the marked line (Qt writes warnings to the same streams; never
  `json.loads` the whole output). Parse the version as an integer tuple from the start of `GL_VERSION`; an `OpenGL ES …`
  string is refused (vispy reaches `glTexImage3D` through desktop PyOpenGL). Pass = created, version ≥ (2, 1), not ES,
  `max_3d_texture` read, `draw == "ok"`. Each failure maps to one reason and one sentence (S-F2…S-F8): no context, too old,
  ES, no 3-D texture limit, draw failed, packages missing (`ImportError` of vispy/OpenGL: a source run under `with_3d`
  without them installed), crashed (no marked line; name the exit code or signal), timed out.
- **Cache** the verdict for the session (on the feature's state); a *Check again* button re-runs it. Do not persist it
  across sessions (drivers and displays change). The window opens at once on a *Checking* page (S-W1), then shows the
  canvas or the fallback page.
- **The fallback page** (Q171): the sentence S-F1 with the reason, a pointer to what this build has — Side views always
  (the Segmentation page is not removable); the cell inspector only if `ctx.features.get("Cell Inspector")` — and
  **Copy details** (the probe's JSON and stderr tail to the clipboard). No canvas, and vispy never imported.

---

## 6. Packaging (`_Docs/_Installation/all_well.spec`; conditional on the profile)
Under `if _dep_included("vispy", "OpenGL"):` — which, with §1.3, is true only for a profile that opts in:
1. Take `PySide6.QtOpenGL`, `PySide6.QtOpenGLWidgets` and `PySide6.QtTest` out of `_qt_excludes` (lines 791–792):
   vispy's PySide6 backend imports `QOpenGLWidget` and **QtTest** (`vispy/app/backends/_qt.py` lines 119, 124). Rewrite the
   comment at line 766 to say which build imports them and why; do not leave it claiming four modules.
2. `hiddenimports += ["vispy.app.backends._pyside6", "vispy.app.backends._qt"]` (vispy picks its backend by computed import).
3. `datas += collect_data_files("vispy") + collect_data_files("OpenGL")` — vispy's `glsl/`, `util/fonts/data`, `io/_data`
   (vispy issue #1643), and **PyOpenGL 4.0's `GL.dat`**, which contrib's `hook-OpenGL.py` does not collect (the hidden import
   alone was measured insufficient). freetype-py ships its own hook.
4. **Fail the build loudly** when the profile opts in and `importlib.util.find_spec("vispy")` or `("OpenGL")` is None:
   `collect_data_files` on a missing package returns nothing, and the result would be a bundle whose 3-D view fails at run
   time — degraded output that looks like a good build.
5. macOS: vispy #2300 (`GLESv2.framework` / `user32.framework` from ctypes `find_library` scanning) is the likely failure;
   M2 records which workaround worked (a hook in `_Docs/_Installation/hooks/`, beside `hook-stardist.py`), and only then is
   it written into the spec. Do not guess one in advance.
6. Measured cost on Linux: **about 26 MB** (31.8 MB minus kiwisolver, already shipped through matplotlib); macOS unmeasured
   (M2, expect 25–35 MB); Windows unmeasured. The default build changes by nothing but its `excludes` list.
7. The frozen-app smoke test is `AllWell --run-gl-probe` itself: it imports the backend, `OpenGL.GL` and `vispy/glsl`, and
   draws every visual the window uses. M3 runs it.

## 7. Requirements
- `requirements.txt` (the GUI superset; no other file): `vispy==0.17.0` and `PyOpenGL==4.0.0` (the versions measured), each
  with a comment in the style of the pyarrow and duckdb blocks (lines 195–239): what uses it (the opt-in 3-D View only),
  OPTIONAL at runtime (without it, the fallback page says the packages are missing), the measured cost (+26 MB Linux,
  macOS to be measured), that vispy's `Requires-Dist` leaves numpy unpinned so it does not move numpy 1.24.4 (verify on the
  install, as the measurement did), and that PyOpenGL is required although vispy does not declare it (`_check_pyopengl_3D`,
  `vispy/gloo/glir.py:1593`). Transitive deps (freetype-py, hsluv) are not pinned, as the file pins none.
  **Not** `requirements-remote.txt` (Review-only). PyOpenGL 3.1.x was not tested; do not switch to it untested.
- **`tests/requirements-dev.txt` is not touched.** The fast lane must not need vispy (its tests are pure compute and the
  fallback path); adding it would put GL packages in every CI job for a feature that is off. The GL lane installs from a
  new `tests/requirements-gl.txt` (`-r requirements-dev.txt`, then the two pins).

---

## 8. Tests
Each test below names the wrong implementation it rules out (CLAUDE.md §7.8). Pure tests take arrays and strings, no stubs of
app objects.

### 8.1 Fast lane (no GL, no vispy installed)
`tests/test_view_3d_compute.py`
- `xy_stride`: 2048 px at limit 2048 → 1; 4097 → 3; a 1000 × 5000 field → 3 at 2048. *Wrong:* floor division (4097 → 2, a
  2049-px texture the context refuses); using the height only.
- `shrink_image`: one bright voxel at an odd (y, x) survives a stride of 2 at its full value; a 5 × 5 plane gives 3 × 3.
  *Wrong:* slicing `[::2, ::2]` (drops it), block mean (dims it), cropping the remainder.
- `shrink_labels`: ids 1 and 3 adjacent → output ids ⊆ {0, 1, 3}. *Wrong:* any averaging or interpolation (invents 2).
- Mesh budget: five synthetic balls with known face counts, budget between counts, the **largest** ball focused → it is drawn
  first; the S-W4 line is asserted exactly (`Masks: 3 of 5 cells drawn (limit 10,000 faces).` with the test's budget).
  *Wrong:* capping by cell count; sorting by size (drops a small focused cell); building everything then trimming (assert
  the builder is called no more times than the cells drawn plus one).
- Too small: a one-voxel cell yields no faces → counted in S-W5, not in "drawn". *Wrong:* counting it as drawn, or losing it.
- `face_label`: every face's centroid lies inside the ball whose label it carries. *Wrong:* labels shifted by one after a
  cell that produced no faces.
- `first_label_along`: two cells on one ray, the **back one larger** → the front one; a ray that misses → `None`; a ray
  starting inside a cell → that cell. *Wrong:* the label with most voxels on the ray; returning 0.
- Scale and spacing: (0.65 µm, 2.0 µm, gap 2, stride 2, stretch 1) → (1.3, 1.3, 4.0) and the stated line; kept (2, 4, 6) →
  gap 2; kept (3, 5, 8) → refusal S-W10 exactly; unknown spacing → (1, 1, 1) and `SPACING_UNKNOWN`. *Wrong:* ignoring the gap
  (draws a strided stack half as deep); treating unknown as true scale.

`tests/test_view_3d_probe.py`
- `parse_probe` on recorded outputs: `4.5 (Compatibility Profile) Mesa 25.2.8` / `llvmpipe` → pass, software; `2.1 Metal -
  76.3` → pass, not software; `2.0 …` → too old; `1.4 Mesa` → too old with renderer and version in the sentence; `OpenGL ES
  3.2 Mesa …` → refused as ES (*wrong:* a regex taking the first `\d+\.\d+`, which reads 3.2 and passes); `10.1` → pass
  (*wrong:* string comparison); created false → no context; return code −11 and no marked line → crashed, naming signal 11;
  timeout → timed out; Qt warnings before and after the marked line → still parsed (*wrong:* `json.loads(stdout)`); `draw`
  holding an error → refused with that error; missing `max_3d_texture` → refused.
- **The real probe**, `_gl_probe.py` run as a subprocess under `QT_QPA_PLATFORM=offscreen` (about 1–2 s): exit 0, `created`
  false, `draw` = `"not tried"`, verdict *no context*. *Wrong:* a probe that imports vispy before checking the context
  (crashes with the `IndexError` → verdict *crashed*, and the test asserts *no context* exactly).

`tests/test_view_3d_profile.py`
- `build_feature_registry(FULL).get("3-D View") is None`; `load_profile("with_3d")` admits it; `thin` leaves it out (add
  `"3-D View"` to `test_thin_profile_matches_this_branch`'s tuple too); `compute_exclusions(catalog, None)` lists the feature,
  `review/features/view_3d` and every dep; under `with_3d` none of them. *Wrong:* opt-in honoured by `Profile.includes` but
  not by `admits` — the app hides the window and the default binary still bundles vispy.
- `trim_readme_for_profile` for the default build drops `### 3-D view`. The descriptor/catalog `opt_in` agreement guard (§1.3).

`tests/test_vispy_is_imported_in_one_place.py` (whole-tree guard through `tests/_repo_scan.parse_source`): `vispy` and
`OpenGL` are imported only in `review/features/view_3d/canvas_view.py` and `_gl_probe.py`, and `canvas_view` is imported only
inside a function body. Add a violation case to `tests/test_guards_bite.py`. *Wrong:* a module-level `import vispy` in
`window_view.py`, which segfaults the app on a GL 1.x machine before any check.

### 8.2 Slow lane (full app; `scripts/test.sh tests/test_view_3d_app.py -m ""`; ≤ 4 app constructions)
- Default profile: the Segmentation tool row and the track viewer have **no** 3-D control, and `review.features.view_3d`,
  `vispy` and `OpenGL` are never imported through boot, load and `_exercise` (an `_ImportBlocker` as in
  `test_feature_removal.py`). *Wrong:* a control built always and hidden.
- `with_3d` profile on a whole-volume fixture, **through the real Segmentation page builder**: the button is there; pressing
  it opens a non-modal window; under offscreen it shows S-F1 with the *no context* reason, mentions Side views, and mentions
  the inspector only if `Cell Inspector` is registered; `vispy` is not in `sys.modules`. *Wrong:* a sentence naming a tool
  the build lacks; a window that tries the canvas and catches the error.
- `with_3d` profile with `review.features.view_3d` blocked: the app boots and loads (removability under the profile that
  admits it — the existing parametrised deletion test runs under `FULL`, where the feature is already absent, so it would
  pass vacuously).
- Phone layout (real builder): no button; the Controls sheet carries S-P1.

### 8.3 The GL lane (new, gated: `scripts/test.sh --gl`)
Marker `gl_lane`, roster `GL_FILES` in `tests/_lanes.py` (selected by `scripts/lane_needed.py gl` like the others). Each test
runs its body in a **subprocess** with `QT_QPA_PLATFORM=xcb` and a `DISPLAY` from an `Xvfb` the fixture starts
(`Xvfb -displayfd`, killed by pid) — the suite's QPA is set process-wide to offscreen (`tests/conftest.py:21`,
`scripts/test.sh:49`), where no GL context exists. `importorskip("vispy")`; skip with the reason when `Xvfb` is absent,
**fail** when `ALLWELL_GL_REQUIRED=1` (the public-data lane's pattern). `/usr/bin/Xvfb` exists in this container but nothing
in the repo installs it (not the session-start hook, not `scripts/install_qt_system_libs.sh`); GitHub's Ubuntu runner is
believed to ship it — verify before relying on it. `tests/test_view_3d_gl.py`:
- Probe under xcb + llvmpipe → pass, software, `max_3d_texture` ≥ 2048. *Wrong:* a probe that always fails (the fast lane
  cannot see it: every case there is a refusal).
- **Real builder** (one app, small whole-volume dataset, `with_3d`): open from the Segmentation button; `canvas.render()` is
  not blank in Image mode; in Masks mode pixels of `cell_outline` exist; after `focus_cell` of a known nid, `accent` pixels
  exist and the mesh's face colours for that label changed. With the verdict's limit forced to 1024 on a 2048-wide field,
  the uploaded texture is 1024 wide and S-W3 reads `1/2`. *Wrong:* the stride computed but not applied; the info line
  hard-coded.
- Picking: a synthesized click at the projected centroid of a known front cell focuses that cell (the bus event carries it).
  *Wrong:* the back cell; a drag counted as a click.
- Open/close five times, then quit with the window open: subprocess exit 0 (the Linux half of M5).
- `MESA_GL_VERSION_OVERRIDE=1.4`: the verdict is *too old*, the fallback page shows, the app process exits 0. *Wrong:* an
  in-process probe — the measured segfault.
Harness cost: a new lane edits `scripts/test.sh`, `tests/_lanes.py`, `pyproject.toml` markers and (if wired) `ci.yml`, so
that PR runs every lane whole once. Whether CI runs the GL lane now or only when the feature turns on is Q-V7. Record the
lane's measured time in CLAUDE.md §2's table.

### 8.4 Break it (§7.7)
State and make each edit on HEAD and watch the named test fail: drop `opt_in` from `admits` → `test_view_3d_profile`; ignore
`FACE_BUDGET` → the budget test; compare versions as floats or take the first number → the ES and `10.1` cases; move
`import vispy` to `window_view.py` top → the import guard.

---

## 9. Every new user-visible string (for the user's approval; none goes in silently)
Entry points
- S-E1 Segmentation tool row button: `3-D view`; tooltip: `Open this field's stack and its cells in a window you can turn`
- S-E2 Track viewer action: `Open in 3-D view`; tooltip: `Open the frame on show in a window you can turn`
- S-P1 Phone (Controls sheet help line): `3-D view needs a desk-sized window. Side views show this field in depth on a phone.`
  (`…Side views and the cell inspector show…` when the build has the inspector)
Window
- Title: `3-D view: C04 · field 3 · t 12`
- Controls: `Channel`; `Show` with `Image` / `Masks` / `Image and masks`; `Z stretch` with `×1 (true scale)`, `×2`, `×4`,
  `×8` (Q-V5); `Reset view`; `Check again`; `Copy details`
- S-W1 `Checking this computer's graphics…`
- S-W2 `Drawing without a graphics card ({renderer}): turning may be slow.`
- S-W3 `XY shown at 1/{stride}: this computer draws at most {limit:,} pixels a side.`
- S-W4 `Masks: {drawn:,} of {total:,} cells drawn (limit {budget:,} faces).`
- S-W5 `{n:,} cells are too small to draw at this size.` (singular: `1 cell is too small to draw at this size.`)
- S-W6 `Z at true scale · {um_per_plane} µm per plane` / `Z stretched ×{k} · true: {um_per_plane} µm per plane` (R17a's words)
- S-W7 `Z spacing unknown: one plane per pixel row` (R17a's existing string)
- S-W8 `A rendering, not a measurement: how big a cell looks here depends on brightness and on the drawn surface.`
- S-W9 `Last frame {ms} ms`
- S-W10 `This field cannot be drawn in 3-D: its planes were kept unevenly ({planes}), so there is no single plane spacing.`
- S-W11 `This run made no whole-volume masks, so only the image is drawn.`
- S-W12 `This field has {n} planes, more than this computer can draw ({limit:,}).`
- S-W13 `Click a cell to select it; drag to turn; scroll to zoom.`
- S-W14 `The selected cell is in another field ({well} · field {fov} · t {tp}).`
- S-W15 `Reading the stack…` / `Could not read this field's stack: {error}`
Fallback (Q171)
- S-F1 `3-D view is not available on this computer: {reason}. Side views on the Segmentation page show this field in depth
  without it.` (+ ` So does the cell inspector.` in a build with it)
- Reasons: S-F2 `no OpenGL context could be created`; S-F3 `it provides OpenGL {version} ({renderer}), and 3-D view needs
  2.1 or newer`; S-F4 `it provides OpenGL ES {version}, and 3-D view needs desktop OpenGL`; S-F5 `it did not report its 3-D
  texture limit`; S-F6 `the test drawing failed: {error}`; S-F7 `this build does not include the 3-D drawing packages`;
  S-F8 `the graphics check stopped (exit code {code})` / `(signal {n})`; S-F9 `the graphics check did not answer in 20 s`
Log (not UI): `Running the 'with_3d' feature profile, from {source}: the full app plus 3-D View.`

## 10. Questions for the orchestrator / user before code
- **Q-V1** Add the opt-in rule to the profile mechanism (§1.3) — it changes "full = everything" at runtime, in the spec and in
  the strip tool. (Recommended; the alternative, an environment variable read by the feature, is not a profile flag.)
- **Q-V2** Uneven Z cut: refuse with the reason, as K9 does (recommended), or draw kept planes at their true depths with
  empty planes between?
- **Q-V3** A cell focused in another field: leave the window on its field and say so (recommended), or follow it?
- **Q-V4** Make the Cell Browser ring the focused cell's tile, so window → Cell Browser is two-way (recommended: yes, small,
  through `focused_cell_changed`), or leave the Cell Browser one-way?
- **Q-V5** Z stretch in a turnable view: a ×1/×2/×4/×8 choice defaulting to true scale (recommended), or always true scale?
- **Q-V6** Left out of this row: Z-bar clipping plane, time stepping, several channels, translucent mode, snapshot/report.
- **Q-V7** Run the GL lane in CI now (recommended: yes, gated by `lane_needed.py`, so it costs nothing on unrelated PRs) or
  only once the feature is on by default.
- Windows: nothing was measured there (bundle size, Qt's software GL fallback, `opengl32sw.dll`). Suggest W-items beside
  M1–M8 before it is turned on by default.

## 11. Docs (by heading; same commits)
- `_Docs/Markdowns/ARCHITECTURE.md`: *Build profiles — running / building / shipping a feature subset* (line 6548: the opt-in
  rule at all three levels, `with_3d`, how it is turned on; rewrite "An empty/missing `features` means the full app"; fix the
  stale `review/core/profile.py` path); §3 *Top-level directory map* (the package); a new section beside *5.10 Split View
  (optional, one-line removable)* (line 9062) for the 3-D view: the window, the subprocess probe and why, the limits, the
  vispy-in-one-module rule and its guard; *10.3 Build / packaging* (the conditional spec block, the loud failure, `--run-gl-
  probe`); *10.4 Running the tests* (the GL lane, Xvfb, `ALLWELL_GL_REQUIRED`); *12.8 "The app died with no Python
  traceback"* (GL crashes are confined to the probe); *17 Troubleshooting* → *GPU / models / build output* (vispy #2300 and
  what M2 found).
- `_Docs/Markdowns/README_WellViewer.md`: new `### 3-D view` (mapped in `README_SECTION_FEATURES`, so builds without it drop
  it): how to get a build with it, what it shows, the limits and every fallback reason in plain words; *4. Segmentation*
  (line 1548, the button); *The track viewer* (line 8883, the action); *Building the macOS bundle* (line 13840, the
  `with_3d` profile and the M1–M8 checklist).
- `CLAUDE.md` §1 (`scripts/test.sh --gl`) and §2 (the lane, its measured time).
- `Z_STACK_TRACKER.md` row R18: the opt-in decision, the strings approved, what each test pins, and that M1–M8 remain.

## 12. The biggest risks (10 lines)
1. The opt-in rule touches the profile mechanism at three levels; a mismatch between `Profile.includes` and `admits` ships vispy in every binary or hides the window in the one build meant to have it.
2. The default build changes path: the spec now computes exclusions and trims the README for every build, not only for profiles.
3. macOS is untested end to end: vispy #2300 may stop the bundle building, #2724 may crash on full screen, Retina and frozen Quartz loads are unchecked (M2–M5).
4. Windows was never measured at all: size, software GL fallback, and whether the frozen probe finds a context.
5. A GL crash outside the probe (a driver that passes 2.1 then fails on a 3-D texture or shader) would still kill the app; the probe's test drawing narrows this, does not remove it.
6. Software GL is slow at full size (125–190 ms a frame) and memory-heavy (up to ~850 MB measured); the face budget and stride are the only guards.
7. The GL lane needs Xvfb and vispy in CI; nothing in the repo installs Xvfb today, and the new lane makes its PR run every lane whole.
8. R17a's readers are unmerged; building on its branch couples R18 to R17a's review.
9. Two-way selection with the Cell Browser needs new Cell Browser behaviour (Q-V4), outside this feature package.
10. A volume render can be read as a measurement; the honesty line (S-W8) and the stated limits are the only defence.

## User rulings (2026-12-20) — these override §1.3 and §10
- Q172 (Q-V1): NO opt-in rule. Ship vispy and PyOpenGL in every build; the window is on in every build and shows the GL check's
  fallback sentence where GL is below 2.1. Drop profiles/with_3d.toml and the opt_in field; the spec lifts the QtOpenGL/
  QtOpenGLWidgets/QtTest exclusions unconditionally and adds the hidden import, shaders and GL.dat for every build.
- Q173: Q-V2 refuse uneven Z cuts with the reason (as K9); Q-V3 stay on the field and say so; Q-V4 yes, the Cell Browser rings
  the focused cell's tile through focused_cell_changed; Q-V5 Z stretch ×1/×2/×4/×8 defaulting to true scale.
- Q174 (Q-V7): GL lane in CI now, gated by lane_needed.py; add Windows items beside M1-M8.
- Q-V6 (left out of this row): accepted as listed.

## Done-checklist (apply before reporting; 2026-12-20)
- Every new branch has a test that fails when it is mutated; show each mutation.
- Fixtures where right and wrong differ: uneven cut (refused), strided volume, no pixel size, two or more cells, another field selected.
- No volume-sized work on the UI thread; GL check fallback tested.
- Guard family as a set + your files + ruff; every-page stacks desk case if a page changed.
- Any new user-visible string listed in the report for approval.
- Also run tests/test_deferred_imports.py and tests/test_monolith_budgets.py with the guard family (a function-local 'from review.features' import counts against a budget).
