# R18 build measurement — vispy 3-D volume window (Linux container half)

Row: `_Docs/Markdowns/Z_STACK_TRACKER.md` R18 (option E, Q163), with R17 / R30 as context.
Tree read: `/home/user/allwell/.claude/worktrees/r18m` at `1cbc00c69` (origin/zstack/pr-next). Nothing in the repo was edited.
Scratch: `/tmp/claude-0/s/965629431244/scratchpad/r18m/` (scripts `bench_vispy.py`, `bench_pg.py`, `bench_mpl.py`, `probe_gl.py`, `pyi/app0.py`, `pyi/app1.py`, `pyi/files0.txt` / `files1.txt`, screenshots `shot_*.png`).

**What this measurement covers:** this is a Linux x86-64 container with **no GPU**. Every GL number below comes from Mesa's **llvmpipe** CPU rasteriser (Mesa 25.2.8, LLVM 20.1.2, 4 CPUs shared with other agents' work, load average about 3.3–3.7 during the runs). So the numbers are a **no-GPU worst case**, not what a Mac with a GPU will do. **Nothing here was run on macOS.** Everything in §4 has to be measured on a Mac.

## 0. Versions

| | |
|---|---|
| Python | 3.11.18 (`/usr/bin/python3.11`, new venv `r18m/venv`) |
| PySide6 | 6.7.3 (the app's pin) |
| numpy | 1.24.4 (the app's pin) |
| vispy | **0.17.0**, the latest on PyPI. Its `Requires-Dist` is freetype-py, hsluv, kiwisolver, numpy (unpinned) and packaging, so it does not move numpy |
| PyOpenGL | 4.0.0. vispy does not declare it, but **it is required**, see §1.1 |
| freetype-py / hsluv | 2.5.1 / 5.0.5 |
| PyInstaller / hooks-contrib | 6.1.0 (the app's pin) / 2026.11 |
| pyqtgraph | 0.13.7. **0.14.0 requires numpy ≥ 1.25**: installing it silently upgraded numpy to 2.4.6, which was caught and undone. pyqtgraph and matplotlib were re-measured on numpy 1.24.4 |
| matplotlib / scikit-image | 3.10.9 / 0.26.0 |
| GL | `llvmpipe (LLVM 20.1.2, 256 bits)`, `4.5 (Compatibility Profile) Mesa 25.2.8`, `GL_MAX_3D_TEXTURE_SIZE` = 2048 |

## 1. vispy + PySide6 6.7.3 with no GPU

### 1.1 Which backends work

| Backend | Result |
|---|---|
| Qt `offscreen` QPA (what the test suite uses) | **Fails.** Qt prints `QOpenGLWidget is not supported on this platform` and `Failed to create context`. vispy then raises `IndexError: list index out of range` in `glir.py` (`deactivate` → `stack[-1]`), which is **not a clean error**. `QOpenGLContext().create()` returns `False` under both `offscreen` and `minimal`, so a probe can detect this case |
| Qt `xcb` on Xvfb + Mesa llvmpipe (the real desktop path, software GL) | **Works**, after installing PyOpenGL |
| vispy `egl` backend, `EGL_PLATFORM=surfaceless` (headless, no Qt) | **Works.** Useful for a headless still image, for example the report |
| OSMesa | **Not available.** No libOSMesa is installed, and Mesa removed OSMesa in 25.1, so this is not a route on current distributions |
| `LIBGL_ALWAYS_SOFTWARE=1` | Has no effect here because llvmpipe is already the only driver. It is the setting to force the same path on a Linux machine that has a GPU |

**PyOpenGL is a hard requirement for volumes.** Without it, drawing raises `ImportError: PyOpenGL is required for 3D texture support` (`vispy/gloo/glir.py:1593`, `_check_pyopengl_3D`). vispy's own GL binding is the ES2 subset, and `glTexImage3D` is only reached through PyOpenGL. vispy does not list it as a dependency, so `requirements.txt` must pin it explicitly.

**A GL version that is too old crashes the process.** With `MESA_GL_VERSION_OVERRIDE=1.4`, vispy only warns (`OpenGL version 2.1 or higher recommended, got 1.4`), and the first draw then ends in a **segmentation fault** (exit 5 under `xvfb-run`). This was a simulated driver, not a real old one. It still means the app cannot rely on vispy to refuse a bad context, and a crash here would take the whole All-Well window down with it.

### 1.2 Frame times

Measured with `canvas.render()` on an 800×600 canvas. Each frame is one 5° azimuth step of a `TurntableCamera`, and the time includes reading the frame back, so on-screen drawing is slightly cheaper. The figure is the median of 10 frames (6 for translucent), with p90 in brackets. The image is drawn as a `Volume`. The labels are drawn as one `Mesh` built with `skimage.measure.marching_cubes` per label, with Z stretched ×4.

The synthetic stack is uint16 Gaussian "cells" with noise. Its cells are large: the radius is YX/40, which is 13 px at 512² and 51 px at 2048². So the meshes are heavy, about 2,600 faces per cell at 512² and about 7,800 per cell at 2048² downsampled to 1024².

| Data → rendered | Labels / faces | Backend | MIP volume only | Mesh only | MIP + mesh | Translucent + mesh | First frame | RSS |
|---|---|---|---|---|---|---|---|---|
| 11×512² → 11×512² | 62 / 162,908 | xcb (QOpenGLWidget) | 71.5 (91) | 48.1 (55) | 86.8 (110) | 63.5 | 0.77 s | 479 MB |
| 11×512² → 11×512² | 62 / 162,908 | EGL | 31.4 (34) | 41.9 (46) | 87.1 (115) | 50.0 | 0.42 s | 377 MB |
| 11×2048² → 11×2048² (full) | volume only¹ | EGL | **123.6** (148) | — | — | — | 0.46 s | 775 MB |
| 11×2048² → 11×2048² (full) | volume only¹ | xcb | **136.5** (141) | — | — | — | 0.36 s | 853 MB |
| 11×2048² → 11×1024² (stride 2) | 967 / 7,567,482 | EGL | 64.4 | 1,500 | **1,511** | 1,581 | 6.8 s | 3,679 MB |
| 11×2048² → 11×512² (stride 4) | 967 / 2,172,028 | EGL | 63.6 | 478 | 448 | 542 | 2.0 s | 1,441 MB |
| 11×2048² → 11×512², marching cubes `step_size=2` | 967 / 484,922 | EGL | 64.7 | 123 | **187** | 119 | 0.64 s | 763 MB |
| same | 967 / 484,922 | xcb | 45.5 | 124 | **166** | 128 | 0.62 s | 835 MB |

¹ This run used a single label (30,598 faces) to keep memory down. The **full-resolution 2048² run with every label's mesh was OOM-killed** in this 15 GB container, and it was the only heavy job at the time. Its 1024² equivalent had already reached 3.7 GB RSS with 7.6 M faces.

Readings:

- The **volume** is cheap even in software. At full 2048²×11 a MIP step takes about 125–135 ms, which is about 7–8 fps with no GPU, and stride 2 or 4 takes about 45–65 ms. 2048 is exactly llvmpipe's `GL_MAX_3D_TEXTURE_SIZE`, so a 2048² plane fits there. A 4096² tile would not, and the window must stride XY down to the context's own `GL_MAX_3D_TEXTURE_SIZE`, as napari does.
- The **meshes** are what cost. Software GL draws about 4–5 M faces/s, about 1,500 ms for 7.6 M faces. Mesh memory is the OOM risk. Face count has to be **capped by design**: build the meshes from the downsampled label volume, use `marching_cubes(step_size=2)`, and refuse or decimate above a stated face budget. About 500 k faces gives about 6 fps with no GPU.
- Marching cubes itself is cheap: 0.05 s for 62 labels at 512², and 0.26–1.9 s for 967 labels.
- The **translucent** timings were not investigated. At 2048² with almost no mesh they came out at 15–22 ms, which looks too low and may be early ray termination. In the screenshot, a translucent volume hides the meshes inside it.
- **Volume and mesh do not composite well together.** In `shot_egl_512_first.png` the MIP volume partly occludes the iso-surfaces (depth handling). The specification should draw them as alternatives (a *Show* choice of image, masks, or both with the image as a faint MIP), or must test their depth order on purpose.
- `make_data` for the 2048² synthetic stack took 5.3–5.6 s. That is test-fixture time, not app time.

## 2. PyInstaller

### 2.1 What the app's build would have to change (read from the tree)

- `_Docs/_Installation/all_well.spec` lines 772–792, `_qt_excludes`, excludes **`PySide6.QtOpenGL`, `PySide6.QtOpenGLWidgets` and `PySide6.QtTest`** on every build. vispy's PySide6 backend imports `PySide6.QtOpenGLWidgets.QOpenGLWidget` and **`PySide6.QtTest`** (`vispy/app/backends/_qt.py` lines 119 and 124). A vispy build has to take all three out of the list, and the spec comment there ("The app imports only QtCore, QtGui, QtWidgets and QtSvg") then stops being true.
- **There is no PyInstaller hook for vispy**, either in vispy or in `pyinstaller-hooks-contrib` 2026.11. contrib does ship `hook-OpenGL.py`, and freetype-py ships its own (`freetype/__pyinstaller/hook-freetype.py`, `collect_dynamic_libs`).
- The profile mechanism already fits. A feature's `deps = [...]` in `profiles/full.toml` is added to `excludes`, and its collect is skipped (spec lines 638–662, the sklearn/umap pattern). So `deps = ["vispy", "OpenGL", "freetype"]` on the R18 feature keeps it out of thin builds. The QtOpenGL / QtOpenGLWidgets / QtTest un-exclusion would have to be conditional on the same check, `_dep_included("vispy")`.

### 2.2 What the frozen app needed, measured one failure at a time

Each of these failed **at run time, not at build time**, with the error shown, in the order listed:

1. `ModuleNotFoundError: No module named 'vispy.app.backends._pyside6'`. Fix: `hiddenimports += ["vispy.app.backends._pyside6", "vispy.app.backends._qt"]`. vispy chooses its backend by a computed import.
2. `FileNotFoundError: …/_internal/vispy/glsl`. Fix: `collect_data_files("vispy")`, which covers `glsl/` (736 K), `util/fonts/data` and `io/_data`. This matches vispy issue #1643.
3. `ImportError: PyOpenGL is required for 3D texture support`. That message hides the real error, which is `PyOpenGL cannot read its declaration table 'GL.dat'`. **PyOpenGL 4.0 keeps its declarations as package data, and contrib's `hook-OpenGL.py` does not collect them.** `--hidden-import OpenGL.GL` alone was not enough. Fix: `collect_data_files("OpenGL")`, or pin PyOpenGL 3.1.x, which uses the classic layout the hook was written for. The 3.1.x route was **not tested**.

With all three in place, the frozen Linux app (`pyi/app1.py`: a MIP volume plus a Text visual, rendered with the PySide6 backend) printed `APP1 OK (300, 400, 4) 255 llvmpipe … 4.5`. Under the offscreen QPA, the same binary failed with the `IndexError` from §1.1.

### 2.3 Size

Both builds were onedir on Linux x86-64. Both used the app's `_qt_excludes` and excluded matplotlib, scipy, skimage and PIL, so only the delta is meaningful:

| Build | Bytes |
|---|---|
| `app0`: PySide6 + numpy, with QtOpenGL / QtOpenGLWidgets / QtTest excluded (as the app is today) | 224,475,985 |
| `app1`: the same + vispy + PyOpenGL + freetype + those three Qt modules | 256,278,626 |
| **Delta** | **31.8 MB** |

The new files, by size:

| Size | What |
|---|---|
| 11.62 MB | `PySide6/QtOpenGL.abi3.so`, the binding, pulled in by QtOpenGLWidgets. `libQt6OpenGL.so.6` was already in the baseline, because the xcb platform plugin links it |
| 5.57 MB | kiwisolver. **Already in the app through matplotlib**, so it adds 0 in the real build |
| 3.52 MB | PyOpenGL data and libraries, plus PYZ growth inside the executable (≈ +9 MB in total, mostly PyOpenGL bytecode) |
| 2.56 MB | vispy (data, plus the `_sdf_cpu` extension) |
| 2.16 MB | freetype (its own bundled `libfreetype.so`) |
| 0.24 / 0.13 MB | QtTest / QtOpenGLWidgets bindings |
| about 0.5 MB | Qt libraries and plugins |

So **the expected addition to the real All-Well bundle is about 26 MB on Linux** (31.8 − 5.6 for kiwisolver). That is about 2 % of a bundle that already carries TF, Torch and Qt. **The macOS figure was not measured.** The same modules are frameworks or dylibs there, and arm64 versus x86_64 differ. Expect the same order, 25–35 MB, and measure it as checklist item M2.

For comparison, from the wheel's own library sizes (not built): the alternative Qt 3D / Qt Quick 3D route would bring back `libQt6Qml` (6.1 MB), `libQt6Quick` (7.3 MB), `libQt6Quick3DRuntimeRender` (3.7 MB), `libQt63DRender` (3.0 MB) and about 30 smaller libraries, which is about 33 MB of Qt libraries before their Python bindings and QML plugins. The spec excludes all of these today.

## 3. Alternatives, measured where it was cheap

All on the same llvmpipe, Xvfb + xcb, numpy 1.24.4.

| Option | Measured | Notes |
|---|---|---|
| **pyqtgraph.opengl** 0.13.7 `GLMeshItem` (shaded) | 3,528 faces: **1.6 ms**. 122,984 faces: **15.5 ms** | Comparable to vispy's mesh throughput. Needs PyOpenGL and QtOpenGLWidgets too, so packaging is the same. Its volume is `GLVolumeItem`: 512×512×11 at **21.9 ms**, but it takes a pre-coloured RGBA uint8 array drawn as fixed-function textured slices, with **no MIP, no LUT/clim shader and no iso-surface**. It uses legacy GL. 0.14 cannot be used with numpy 1.24 |
| Qt's own `QOpenGLWidget` with our own shaders | not built | The only extra dependency is un-excluding QtOpenGL / QtOpenGLWidgets (about 12 MB). We would own the ray-caster, the camera and picking, which is weeks of work, and the macOS profile choice (§4) would be ours too |
| Qt 3D / Qt Quick 3D | not built | Qt 3D has no volume ray-casting primitive. Quick 3D needs the QML/Quick runtime the spec strips (about 33 MB, §2.3). Not recommended |
| **matplotlib mplot3d** `Poly3DCollection`, R30's approach, Agg drawing into a QtAgg canvas, `MATPLOTLIBRC` set to an empty file (CI-like, dpi 100) | see the next table | The Qt blit is 0.6–1.7 ms. **All of the cost is the Agg draw, and it grows with face count, not pixels**: about 40–45 µs per face (projection, depth sort and shading in Python) |

Matplotlib mplot3d, the median of 10 rotation steps of `view_init(azim += 5)`:

| Faces | 4×4 in, dpi 100 | 4×4 in, dpi 200 (Retina-like) | 8×6 in, dpi 100 |
|---|---|---|---|
| 2,056 | 89 ms | 100 ms | 102 ms |
| 3,528 | 175 ms | 159 ms | 164 ms |
| 8,056 | 348 ms | 354 ms | 349 ms |

On numpy 2.4.6 (first run, discarded) the 3,528-face figure was 133–141 ms. The variance comes from CPU contention.

**For R30:** a 3,000-face surface costs about **135–150 ms per rotation step, so about 7 fps** on this CPU. That is usable for drag-to-rotate only if the drag redraws at most once per paint (`draw_idle`) and the surface is decimated. About 1,000 faces (`marching_cubes(step_size=2)` on a typical cell) gives about 45 ms, about 20 fps. A faster desk CPU will do better, but the cost is single-threaded Python, so it will not improve with more cores. **Recommendation to R30:** cap the inspector's surface at about 1,500 faces for live dragging, draw the full mesh on release, and keep the phone's button-turned still surface as planned.

## 4. macOS: what is known, and what a Mac must check

### Known (cited)

- Apple deprecated OpenGL in macOS 10.14 (2018). Its ceiling is **GL 4.1 core**, or **2.1 legacy**, and on Apple Silicon it is implemented over Metal: vispy #2325 reports the context string `"2.1 Metal - 76.3"` on an M1. vispy requests **no profile or version** (`_qt.py`'s `_set_config` sets only buffer sizes and samples), so on macOS Qt gives the default **legacy 2.1 context**. vispy's GLSL 120 shaders target that, and `glTexImage3D` exists in GL 2.1. That is the path to verify; it was not verified here.
  The maintainers' position on the deprecation (vispy #1484, last comment Feb 2021): no move away from OpenGL is planned, a Metal backend would be close to a rewrite, and the future direction is wgpu / pygfx. #2703 (Oct 2025) only notes that Chrome ships ANGLE on macOS.
- **PyInstaller on macOS:** vispy #2300 (open, 2022–2023): builds failed with `FileNotFoundError: 'GLESv2.framework/GLESv2'` and, once vispy's `glsl` / `io/_data` were added, with `user32.framework/user32`. Those are the `ctypes.util.find_library` lookups in `vispy/gloo/gl/es2.py`, and PyInstaller's binary dependency scanning trips on them. No fix was confirmed; a maintainer suggested excluding GLESv2 from dependency scanning. **This is the most likely build failure on the Mac**, and it has to be tried.
- **ctypes framework loads at import:** on darwin vispy loads `objc`, `CoreFoundation`, `AppKit`, `Quartz` and `CoreText` through `ctypes.util.find_library` (`vispy/ext/cocoapy.py` lines 110–1438) for fonts (`util/fonts/_quartz.py`) and DPI (`util/dpi/_quartz.py`), and `OpenGL` in `gloo/gl/gl2.py:41`. vispy #2547: on Sonoma, `find_library('quartz')` failed and broke `import vispy`. It was fixed on main by PR #2635 (closed 2025-03-17); 0.17.0's `cocoapy.py:1268` uses `'Quartz'`. A frozen app must also resolve these, which is not tested.
- **Retina / HiDPI:** the Qt backend multiplies by `devicePixelRatioF()` (`_qt.py` lines 433 and 997–1001). Quarter-size or cropped canvases were reported for wx/pyglet on an M1 (#2325, fixed in PR #2326; the Qt backends were not affected there). A similar crop is still open on Linux/Mesa with all backends, PySide6 included (#2743, vispy 0.16.1, 2026). A Retina canvas has 4× the pixels, so a software renderer's volume time grows with it.
- **Crash:** clicking the green full-screen button crashes a vispy `SceneCanvas` with SIGSEGV on Apple Silicon, macOS 15.3, PyQt5, vispy 0.16.1 (#2724, open, no fix, maintainer unable to debug). This **matters for R18's "own window"** and must be tested with PySide6.
- arm64 and Rosetta x86 test-suite results were equivalent (#2335: 12–13 failures each, including `test_plane_depth` for volumes and a blend-function render test). Not architecture-specific, but some volume tests do fail on macOS.
- PySide6: a window flash on context creation (#2489, Linux Wayland, PySide6 6.5) is avoided by building the canvas in the main window's `__init__`.

### Checklist for the user. Run it on an Intel Mac, on an Apple Silicon Mac, and in a macOS VM with no GPU acceleration (UTM/Parallels, which gives the Apple Software Renderer)

- **M1. Source run.** `pip install vispy==0.17.0 PyOpenGL==<pin>` into the app environment, run the scratch `bench_vispy.py pyside6 11 512 0 shot.png`, and record `gl.vendor/renderer/version`, `max_3d_tex`, every frame time, and whether `shot_first.png` shows both the volume and the coloured meshes.
- **M2. Bundle.** Build `scripts/build_executable.sh --clean` with the spec changes from §2.1–2.2. Record whether it fails on `GLESv2.framework` / `user32.framework` (#2300); if so, add the exclusion and record which one worked. Record the `.app` size with and without the R18 deps (`du -sk`).
- **M3. Frozen run.** Start the `.app` from Finder, not a terminal, open the 3-D window and confirm the frame renders. Text labels must draw, which tests the Quartz / CoreText `find_library` loads. Read `allwell-boot.log` for any ctypes `OSError`.
- **M4. Retina.** On a built-in Retina display, check the canvas fills the window (not a quarter, not cropped). Drag the window to a non-Retina external display and back, and check again.
- **M5. Full-screen and close.** Press the green full-screen button (#2724 SIGSEGV). Close and reopen the 3-D window five times. Quit with the window open.
- **M6. Speed.** Drag-rotate 11×512² and 11×2048²×11 (strided), with masks on and off, and record fps (the window should print its own frame time). Watch Activity Monitor's memory figure for the 2048² stack.
- **M7. No GPU (the VM).** The same as M1–M6. Also record what the GL probe reports there (renderer string, version). If it is below the gate, the window must show its message and not crash.
- **M8. Intel versus Apple Silicon.** Each needs its own build, as the app is not universal2. Compare M2's sizes.

## 5. Recommendation for R18's specification

1. **Backend: vispy (0.17.0, pinned) with the PySide6 `QOpenGLWidget` backend, plus `PyOpenGL` pinned explicitly.** It is the only candidate that gives a real ray-cast volume (MIP, translucent, clim and LUT) and meshes in one camera, and it is what napari uses. pyqtgraph matches it on meshes but cannot draw a MIP or apply a LUT, so it would need our own shaders anyway. An own `QOpenGLWidget` means writing all of that ourselves. Qt 3D / Quick 3D has no volume primitive and drags in the QML runtime.
2. **Packaging:** make R18 a profile feature with `deps = ["vispy", "OpenGL", "freetype"]` in `profiles/full.toml`. In `all_well.spec`, under `if _dep_included("vispy")`:
   - drop `PySide6.QtOpenGL`, `PySide6.QtOpenGLWidgets` and `PySide6.QtTest` from `_qt_excludes`, and correct that block's comment;
   - add `hiddenimports += ["vispy.app.backends._pyside6", "vispy.app.backends._qt"]`;
   - add `datas += collect_data_files("vispy") + collect_data_files("OpenGL")`.
   Pin `vispy==0.17.0` and a PyOpenGL version in `requirements.txt` with the measured cost written beside them, as the pyarrow and duckdb lines do: **about 26 MB on Linux, macOS to be measured (M2)**. Add a frozen-app smoke test that imports `vispy.app.backends._pyside6`, `OpenGL.GL` and `vispy/glsl`, because every failure in §2.2 surfaced only at run time.
3. **Data limits are part of the specification, not tuning:**
   - stride XY so that every axis is at most the context's `GL_MAX_3D_TEXTURE_SIZE`, and print the stride on the window (`XY shown at 1/2`);
   - build the meshes from the downsampled labels with `marching_cubes(step_size=2)`, and stop at a face budget of about 500 k: about 6 fps with no GPU, and 7.6 M faces cost 3.7 GB here. Name what was cut (`masks: 400 of 967 cells shown, face limit`), never drop it silently (CLAUDE.md §7);
   - offer image and masks as a *Show* choice, because MIP and meshes occlude each other.
4. **Fallback when GL is missing or too old:** before vispy is imported, probe with Qt: `QOpenGLContext().create()`, `makeCurrent` on a `QOffscreenSurface`, then read `GL_VERSION` / `GL_RENDERER` and `GL_MAX_3D_TEXTURE_SIZE` (`probe_gl.py` shows the shape). Gate on **create succeeded and version ≥ 2.1**. vispy segfaults below that and raises an unhelpful `IndexError` with no context. Because a native crash kills the main window, consider running the probe **and one tiny vispy render** in a subprocess once per session and caching the verdict.
   When the gate fails, the window still opens, without a canvas, and says so in place:
   > *3-D view unavailable — this computer did not provide OpenGL 2.1 or newer (found: <renderer> <version> / no OpenGL context). The Side views (XZ / YZ) and the per-cell 3-D inspector work without it.*
   That gives a **Copy details** button with the probe output, and a pointer to the R17 side views and the R30 inspector. On a software renderer (renderer string `llvmpipe`, `softpipe`, `Apple Software Renderer` or `Microsoft Basic Render`), open anyway and show a one-line notice: *Drawing without a graphics card — rotation is slow; masks are limited to N faces.*
5. **Tests:** the suite runs under the offscreen QPA, where a GL context **cannot** be created. So the window's GL-dependent part must be optional behind that probe. The fallback page is what the fast lane and the every-page tour can test. A real render test needs Xvfb + xcb (llvmpipe works, as shown here) or the vispy EGL backend, which means a gated lane, not the fast lane.
6. **What to settle on a Mac before writing the row:** M2 (does the bundle build at all, #2300, and its size), M3/M4 (frozen Quartz and Retina), M5 (the full-screen crash, #2724) and M7 (the VM's verdict). If M2 or M5 fail with no workaround, R18 should be kept Linux/Windows-only behind the profile, or wait.

## Not done / caveats

- No macOS or Windows run. No real GPU.
- The PyInstaller builds were minimal applications, not the All-Well spec, and the size delta was measured on Linux only.
- The PyOpenGL 3.1.x alternative was not tested.
- The translucent frame times were not interpreted.
- The full-resolution 2048² run with all meshes was OOM-killed.
- Frame times were taken under CPU contention from other agents' work. Treat them as ±30 %.
- To free disk while the container's volume was full (0 MB free, caused by other work), I deleted `libQt6WebEngineCore.so.6` and the WebEngine resources from **my scratch venv only**. That venv cannot run WebEngine; no measurement used it.
