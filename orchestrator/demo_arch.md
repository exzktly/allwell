# Demo datasets + analysis presets — architecture

Checkout read: `/home/user/allwell/.claude/worktrees/demo` at `6ebdf2094` (= origin/main). "Verified" means I read the code or ran it; "inferred" means I did not.

## 0. Facts that change the brief

1. **The sizes in the brief are wrong.** Both archives are about 108.5 MB: CHO `108_592_002` B and tubhiswt `108_469_270` B, about 217 MB together (`scripts/fetch_public_data.py:47-62`, verified).
2. **CHO's URL, size and SHA-256 are written down in three places:**
   - `scripts/fetch_public_data.py:47`
   - `pipeline/zstack_measure.py:57-59` (`CHO_URL`/`CHO_BYTES`/`CHO_SHA256`), which also has a fourth, weaker downloader (`_download` :181, with no stamp and no cleanup on error)
   - the CI cache key, which is the hash of the whole script (`ci.yml:373`, `slow-lane.yml:263`)

   The move below folds all three into one record.
3. **A form-shaped preset can already be applied: `hydrate_options`.** `analyze/domain/presets.py` holds named presets in the form's own spelling. They load through `AnalyzeJobEditMixin.hydrate_options` (`analyze/domain/job_edit.py:136`), which wraps the opts as `{"execution_options": _opts_as_pinfo_keys(opts)}` and calls `_apply_pipeline_info`.
4. **A Datasets tool can already open a dataset in Analyze with settings.** The path is:
   - `DatasetsTab._open_in_analyze` (`datasets/tab.py:645`)
   - → `AllWellApp._open_dataset_in_analyze` (`allwell.py:2082`)
   - → `AnalyzeTab._apply_pipeline_info` (`analyze/pinfo.py:266`). Its `_pinfo_flat` (:153) takes `execution_options` whole when it is present.
   - The input folder is set after that, under `z_restore_sets_input()`.

   Every restorer the demo needs reads argparse keys:
   - `_restore_seg_method` (segmentation method)
   - `_restore_classical_picks` (classical foreground and seed choices)
   - `_restore_channel_rows` (channel rows)
   - `_apply_z_settings` (`analyze/z_stack_section.py:~518`): `z_handling`, `z_volume_method`, `z_step_um`, `pixel_size_um`
   - `_apply_tracking_settings` (`analyze/tracking_section.py:~269`)
   - `no_tophat_*`, `background`, `flatfield`, `no_auto_threshold`, `no_run_check`, `csv_prefix`

   **So a demo preset is a `pipeline_info`-shaped dict, `{"execution_options": {...argparse keys...}}`, sent through the existing `on_open_in_analyze` callback.** No new route from the Datasets pane to the Analyze pane is needed, and Datasets never imports Analyze. (I verified this by reading the code; I have not run it in the app.)
5. **The arrival message would be false for a demo preset.** `_announce_analyze_handoff` (`allwell.py:~2160`) prints "settings loaded from its pipeline_info.json" whenever any settings were passed. For a demo preset that is not true (CLAUDE.md §7: degraded or substituted output must say so). The call needs a `settings_source` text that is carried through.
6. **`tests/test_datasets_tool_isolation.py` forbids one tool importing another.** It checks every `_Feature.kind` plus `job_queue`. A demo tool that imported `datasets.import_loose.apply` or `datasets.ome_import.apply` would break it, or it would slip past the check because a page with no `kind` is not in its roster. **Answer: `tab.py` passes the two converter functions in as callables**, the same way it already passes `on_open_in_analyze`, and the test's roster adds `"demo_data"` explicitly.
7. **CHO's pixel size reaches no run unless the demo writes it down.**
   - The CTC TIFFs carry XResolution 0.202 µm (cited in `tests/test_zstack_public_volume.py:18-22`), but Zip Loose writes no pixel size into the record (grep of `datasets/import_loose/` for pixel or resolution: nothing).
   - The form collects `pixel_size_um` only for a whole-volume run (`_z_volume_option_values`, `analyze/z_stack_section.py:~435`).
   - Without it, classical seeding falls back to pixels, which found 188 objects where the truth has 10 (`test_zstack_public_classical_seeding.py` docstring).
   - **So the demo's CHO conversion must stamp `pixel_size_um` 0.202 and `z_step_um` 1.0 into `in/acquisition.json`**, citing the dataset page.
8. **Tracking cannot run on a fresh install.** It needs its own Trackastra interpreter. `_tracking_validation_error` refuses a run that ticks *Track cells* on a computer that cannot track (`analyze/tracking_section.py:219`). So the CHO preset leaves tracking off.

## 1. Module plan

Placement follows the four rules in CLAUDE.md §3:
- The archive record is used by `pipeline/` (zstack_measure), `datasets/`, `scripts/` and `tests/`. The widest Qt-free scope that `pipeline/` may import is **`util/`**: `services/` is not in the remote manifest, and the pipeline must stay self-sufficient.
- Everything else is used by one Datasets tool, so it goes in its own package.

| New / changed file | What | Rule |
|---|---|---|
| `util/public_archives.py` (new, data only, stdlib) | `PublicArchive` dataclass (`name, url, filename, size, sha256, host_terms_url`) and `ARCHIVES = {"cho": …, "tubhiswt": …}`. The one copy of the URLs and hashes. | 1, 4 |
| `util/public_data.py` (new, stdlib only) | `cache_dir(default)`, `fetch(name, *, dest_dir, progress=None, cancelled=None, opener=urllib.request.urlopen, timeout=60)`, `check()`, `PublicDataUnavailable`, `PublicDataCorrupt`, `DownloadCancelled`. The body is today's script logic with four additions: resume into a stable `<file>.part` with an HTTP `Range` request (re-hashing the part's existing bytes first; a 200 reply to a Range request restarts), a free-space check (`shutil.disk_usage` ≥ size − part + 10%), a `cancelled()` check per 1 MiB chunk, and a `progress(done, total)` callback. The `opener` parameter is the seam tests replace. | 1, 4 |
| `scripts/fetch_public_data.py` (shrinks) | The command-line interface only. It inserts the repository root into `sys.path` (four lines, CLAUDE.md §3) and calls `util.public_data`. The default cache stays `~/.cache/allwell-zstack-data`, honouring `ALLWELL_PUBLIC_DATA_DIR`. | — |
| `tests/_public_data.py` | `fetch_module()` (the importlib load) is deleted; `require()` calls `util.public_data.fetch` directly. | — |
| `pipeline/zstack_measure.py:57-59,181-195` | `CHO_*` and `_download`/`_sha256` are deleted; `load_cho` calls `util.public_data.fetch("cho", dest_dir=data_dir)`. | no copies |
| `datasets/demo_data/__init__.py` | Package. | 1 |
| `datasets/demo_data/catalogue.py` (Qt-free) | `DemoEntry(id, title, exercises, archive: str or None, size_text, licence, attribution, terms_url, converter: "loose_cho" or "ome_tubhiswt" or "synthetic", preset: dict, preset_label, expected: Expected or None)` and `CATALOGUE`. Each preset is a `{"execution_options": …}` dict (§3). | 1, 4 |
| `datasets/demo_data/demo_data_compute.py` (Qt-free) | `prepare_cho(archive, dest, convert_loose, *, times, log, cancelled)` extracts only the needed members, renames them `ctc_nuc_A01_f{0,1}_t{NNN}.tif` (the scheme in `tests/test_zstack_public_cho.py:54`), calls the injected converter, then `stamp_scale(dest, 0.202, 1.0)` through `util.acquisition_record`. `prepare_tubhiswt(archive, dest, convert_ome, …)` extracts the 86 files and converts from `tubhiswt_C0_TP0.ome.tif`. `prepare_synthetic(dest)`. All write `dest/demo.json` (entry id, archive SHA-256, licence, expected answers). | 4 |
| `datasets/demo_data/synthetic_compute.py` (Qt-free) | The offline plate (§4). Uses `pipeline.zstack.write_stack` and `util.zip_write.atomic_zip`; it must not import `tests/`, which does not ship. | 1, 4 |
| `datasets/demo_data/check_compute.py` (Qt-free) | `check_result(dataset_root) -> CheckReport`: reads `demo.json` and `out/<csv_prefix>_<well>.csv.gz` and compares against the expected answers, giving pass or fail per line. A missing output reads "not run", never "0 cells" (§7 #3). | 4 |
| `datasets/demo_data/worker.py` | A `QThread` that runs the download and then the prepare step, emitting `progress(stage, done, total)`, `log`, `succeeded(dest)` and `failed(text)` as queued signals. | suffix |
| `datasets/demo_data/controller.py` | Subclasses `DatasetToolController` (`datasets/core/tool_controller.py:33`). Constructor: `(on_open_in_analyze, on_open_in_review, converters: dict[str, Callable or None])`. An entry whose converter is `None` is shown disabled with the reason, so a build without Zip Loose or Convert OME-TIFF still loads the page. | — |
| `datasets/demo_data/view.py` | The page, built with `tool_page` / `cards` / `foot_row` (`datasets/core/tool_page.py`). Shows the catalogue list, what each entry exercises, its size, licence text and terms link, an "I accept these terms" box (required before a download), the destination field, Download & prepare, Cancel, Open in Analyze, Check result, Open in Review, and Delete downloaded archives. | suffix |
| `datasets/tab.py` | Adds `_build_demo_data` (which passes `{"loose": il_apply.convert_to_new_destination, "ome": ome_apply.convert}`) and one `_Feature(name="Demo Data", icon=…, build=_build_demo_data, group=…)`. `kind=None`, because it is not queueable. | one-line removable |
| `datasets/tab.py:645` and `allwell.py:2082`/`~2160` | Both take a new `settings_source: str = ""` keyword. When it is set, the announcement reads "settings from the demo preset “…”" instead of the `pipeline_info.json` sentence. | §7 |

**Guards and rosters to update in the same change:**
- `services/remote_manifest.py`: both new `util/` files. `tests/test_remote_manifest.py::test_manifest_includes_all_pipeline_and_util_files` fails without them.
- `tests/_lanes.py:627`: the public-data trigger regex becomes `^util/public_archives\.py$`, plus `util/public_data.py`.
- `ci.yml:373` and `slow-lane.yml:263`: the cache key becomes `hashFiles('util/public_archives.py')`. Hashing only the data file means a change to the downloader does not throw away 217 MB of cache.
- `ui/help_topics.py::DATASETS_PAGE_HELP`: `"Demo Data": "Demo data"`, plus the README heading. `tests/test_help_topics.py:146,169` enforce this both ways.
- `tests/test_datasets_tool_isolation.py::_tool_packages`: add `"demo_data"`.
- `_Docs/Markdowns/ARCHITECTURE.md` §6b (new tool, injected converters, preset hand-off) and the module tree near :1915.
- `README_WellViewer.md`: a new "Demo data" section next to "Zip Loose Folder" (:12647).
- Not needed: `PACKAGE_ROOTS` (no new top-level package), the feature registry and `profiles/*.toml` (those cover Review features; a Datasets tool is removed by deleting its `_Feature` line), and an exemption in `test_a_module_lives_at_its_widest_use` (nothing outside `datasets/` imports `demo_data`).
- To check:
  - `test_monolith_budgets` for `allwell.py` (2,569 lines; this adds about 6).
  - That the chosen icon exists.
  - That a `demo.json` and an `out/` at the dataset root do not upset `datasets/core/dataset_paths` / Validate (inferred safe, because Analyze writes `out/` there anyway).

## 2. Data flow

1. **Catalogue entry.** For example, `cho`:
   - title "Fluo-N3DH-CHO — 3-D nuclei time lapse"
   - exercises "Z stacks as a whole volume, classical 3-D segmentation, per-timepoint counts"
   - archive `"cho"`, which points to the `util.public_archives` record (URL, size, SHA-256)
   - converter `"loose_cho"`
   - `preset`, `expected`, licence text and `terms_url`
2. **Download** (`worker.py` → `util.public_data.fetch`):
   - The cache is `ALLWELL_PUBLIC_DATA_DIR`, else `util.state_dir.gui_state_dir()/"demo-data"`, so the app never writes into a developer's `~/.cache`.
   - The stamp means a second request is not hashed again.
   - Proxy: plain `urllib`, so `HTTPS_PROXY` / `NO_PROXY` are honoured. On macOS and Windows, `urllib.request.getproxies()` also reads the system proxy settings (from memory, not verified here). TLS is never disabled.
   - Risk: the frozen macOS app's CA bundle (§6).
   - Cancel is checked per chunk and leaves the `.part` in place for resume. A size or hash mismatch deletes the file and raises `PublicDataCorrupt`, and the error names both values.
   - Free space is checked before the first byte arrives.
3. **Convert**, in the same worker:
   - **CHO** goes through `datasets.import_loose.apply.convert_to_new_destination(folder, dest, filename_schema="experiment:channel:well:fov:timepoint", filename_sep="_")`, passed in as `converters["loose"]`. This is the "multipage" route the public-data lane pins byte for byte (`tests/test_zstack_public_cho.py:79-98`). Inputs: sequences 01 and 02 become fields `f0`/`f1` of well `A01`, timepoints t000–t009. After conversion the demo stamps the scale into the record.
   - **tubhiswt** goes through `datasets.ome_import.apply.convert(first, dest, ConversionParams(grid_rows=1, grid_cols=1, fovs_per_well=1, frame_order="time_in_pos", experiment="E", z_import="kept", timepoint_subset=t0..t9))`, the `SETTINGS` of `tests/test_zstack_public_ome.py:46`. `ConversionParams` is built in `tab.py`'s injected wrapper, so `demo_data` never imports `ome_import_compute`.
   - **Synthetic** needs no converter.
4. **Hand-off.** The view's *Open in Analyze* calls `on_open_in_analyze(dest, entry.preset, settings_source=entry.preset_label)`, which reaches `_open_dataset_in_analyze`. That restores the form, sets the input folder after the restore, sets Run scope to *Skip*, switches to the Analyze pane and announces what it did. The user presses Run, which keeps the person in control and goes through `analyze.run_spec._collect_run_spec` like every other run.
   - An optional later row could also offer "Queue it": `on_add_to_queue("analyze", spec)`. It needs a full RunSpec, so it is not in the first cut.
5. **Check and Review.** Back on the Demo page:
   - *Check result* runs `check_compute.check_result` and prints one pass or fail line per expectation.
   - *Open in Review* uses the existing `tab._open_in_review(dest)`.

## 3. The presets (argparse keys inside `execution_options`)

Common to all three: `filename_schema: "experiment:channel:well:fov:timepoint"`, `filename_sep: "_"`, `segmentation_method: "classical_threshold"` (needs no TensorFlow, StarDist or Cellpose, so a fresh install always runs it), `csv_prefix: "measurements"`, `no_run_check: False`, `workers: "2"`.

- **CHO**
  - Settings: `nuclear_token: "nuc"`, `fluor_tokens: ["nuc"]`, `z_handling: "volume"`, `z_volume_method: "3d"`, `z_step_um: 1.0`, `pixel_size_um: 0.202`, `track: ""`.
  - Expected nuclei at t000: f0 10±1, f1 4±1. The CTC silver truth is 10 and 4. `test_zstack_public_volume.py:67` pins the matched counts of this exact run for t0–t4 (`01: [10,10,9,7,5]`, `02: [4,4,4,4,2]`).
  - Inferred: that the *total* object count per field is within ±1 through the app's form. Row D7 measures it.
- **tubhiswt**
  - Settings: `nuclear_token: "c1"`, `fluor_tokens: ["c0"]`, `z_handling: "max"`. The test pins c1 as the dark-background fluorescence channel and c0 as transmitted light (`test_zstack_public_ome.py:166`).
  - The OME states no pixel size, so classical seeding falls back to pixels. Row D7 must measure the counts and may need `expected_nucleus_um` plus an assumed pixel size. Until then the check is "≥ 1 cell per timepoint, CSV holds two channels", not a count.
- **Synthetic**
  - Settings: `nuclear_token: "DAPI"`, `fluor_tokens: ["GFP"]`, `z_handling: "max"`, `background: "none"`, `flatfield: "none"`, `no_tophat_fluor: True`, `no_tophat_nir: True`.
  - Expected: exact counts per field and timepoint, and GFP mean = 7·g per cell (§4).

**Checks before building on this:**
- Whether `_apply_z_settings` accepts `z_handling: "volume"` before the folder scan has answered. That is what `z_restore_sets_input` exists for, but I have not run it.
- Whether `_restore_classical_picks` needs `classical_foreground` / `classical_seeds` given explicitly, or keeps the form's defaults. The demo should state the defaults explicitly so it does not inherit whatever is already on the form. The same applies to every key the form might hold from an earlier session: **a demo preset must state every setting that changes the answer** (background, flatfield, top-hat, auto-threshold, QC gates, shape features). Row D5's test collects the form after the hand-off and compares it key by key.

## 4. The offline synthetic plate

`tests/fixtures/zstack_plate.py::render_plate` is the right design, but it **cannot be reused**:
- `tests/` does not ship.
- `tests/test_zstack_fixtures.py:310` (`test_the_fixtures_import_no_app_code`) keeps that oracle free of app code on purpose. Moving it into the app would make the test oracle app code.

So the app gets its own small renderer in `datasets/demo_data/synthetic_compute.py`, using the same physics: discs of radius 6, DAPI blurred away from its focus plane, GFP as flat discs of radius 16 with profile (1,3,7,4,2), and g = 4001+7i. **This is a second renderer, not a copy**: a different module, for a different purpose, with its own test. The user should rule on whether that is acceptable.

Measured here by running the fixture as a stand-in:
- `render_plate(size=128)`: 2 wells × 2 fields × 2 timepoints, DAPI/GFP 5 planes, BF 3. It took **0.5 s** and wrote **3.4 MB**.
- `process_microscopy.py` with classical, `--z_handling max --background none --flatfield none --no_tophat_*`, 2 workers: **2.0 s**, return code 0.
- Result: **16 cells per well** (4 nuclei × 2 × 2), and `gfp_mean_intensity` exactly 7·g (28007 = 7·4001).

The diagnostic is therefore "every count equal, every GFP mean within relative 1e-6". That covers decoding, Z reduction, segmentation and measurement, offline, in well under a minute including app overhead. I suggest varying the counts per well (A01 four nuclei, B01 nine) so a well that is mixed up with another shows.

## 5. Licences (from memory; must be verified before release)

The repository records no terms. It only says the terms are each host's own (`scripts/fetch_public_data.py:4-6`).

- **Cell Tracking Challenge.** My recollection is that the data is free for research and non-commercial use, with citations of Maška et al., *Nat Methods* 2023 and Ulman et al., *Nat Methods* 2017. I also recall that Fluo-N3DH-CHO is credited to J. Essers (Erasmus MC). **Uncertain**: whether commercial use is allowed, and whether redistribution is allowed.
- **OME `tubhiswt-4D`.** OME sample images carry per-dataset terms on downloads.openmicroscopy.org. I do not know this one's terms or its originating lab. **Unknown.**

What the app must do:
- Download only from the original host, never mirror the data.
- Show the title, source host, attribution, a licence summary and a link to the host's terms *before* the download.
- Require the "I accept" box for each entry.
- Write the licence text and the citation into `demo.json` and the dataset's provenance (`datasets/core/provenance.record_derivation`).
- Show the attribution again in the Check result.

Row D0 fetches the terms pages and records them word for word. It is a ruling for the user.

## 6. Risks and test plan

**Risks:**
- TLS in the frozen app. The macOS PyInstaller Python may have no system CA bundle, so it needs `certifi` via `SSL_CERT_FILE`. Measure this in a built `.app` (row D9).
- `allwell.py` hand-off signature churn. Five tests call it directly (`tests/test_only_wells_handoff.py:171-237`).
- Hosts that ignore `Range` must be handled: a 200 reply to a Range request restarts the download.
- The page tour: the every-page test will render the new page, so it needs to fit on a phone (CLAUDE.md §7.10).

**Fast-lane tests (no network; the `opener` seam serves bytes from a small in-test zip whose SHA-256 the test computes and substitutes into an `ARCHIVES` monkeypatch):**

| Test file | Holds |
|---|---|
| `test_public_data_fetch.py` | Resume after a partial `.part` (a Range request is sent; a 200 reply restarts). A wrong size or hash deletes the file and raises. Cancel leaves the `.part`. Low disk refuses before the first byte. A stamped file is not re-hashed (mutation target: the stamp check). Rewrites the old `test_zstack_public_fetch.py`. |
| `test_public_archives_single_source.py` | A whole-tree scan with `tests/_repo_scan`: no other module holds either SHA-256 literal. Run `scripts/prove_guard.sh`; it must fail on the base, which has 2 copies. |
| `test_demo_synthetic.py` | The renderer's answers match an independent numpy computation, and a **real `process_microscopy.main` run** (about 2 s, through the `tests/_zstack_oracle.run_plate` pattern) gives exactly the expected counts and means. Mutation: change one GFP profile value and the check must fail. |
| `test_demo_check.py` | Pass, fail, "not run" (no `out/`) and a missing well. Mutation: treating an absent CSV as 0 cells must fail the test. |
| `test_demo_prepare_cho.py` | On a fake CTC zip with 2×2 small stacks: names, the injected converter is called, and the record holds a 0.202 pixel size and a 1.0 Z step. Mutation: deleting `stamp_scale`. |
| `test_demo_handoff.py` | **Through the real constructor**: build `DatasetsTab` with an `AnalyzeTab` and a stub shell (the `test_only_wells_handoff` shape), select CHO with the archive pre-staged, press *Open in Analyze*, then `analyze._collect_run_options()` must equal the preset key by key (z_handling volume, pixel 0.202, classical, no tracking), and the dashboard text must name the preset rather than `pipeline_info.json`. Mutation: dropping `settings_source`, or dropping one preset key. |
| `test_demo_page_buttons.py` | Drives the real buttons (CLAUDE.md §7.6): Download is disabled until accepted, Cancel stops the worker, and an entry whose converter is `None` shows its reason. |

**Gated public-data lane**, joining the `PUBLIC_DATA_FILES` roster: `test_demo_public.py` prepares CHO and tubhiswt from the real archives and runs each preset's argv. CHO counts are asserted within ±1 of 10 and 4; tubhiswt counts are recorded.

**Guards that will bite:**
- `test_remote_manifest`
- `test_help_topics`
- `test_datasets_tool_isolation`
- `test_first_party_imports_resolve` (because of the removed `fetch_module`)
- `test_no_silent_except` (the download error paths)
- `test_monolith_budgets` (`allwell.py`)
- `test_architecture_contracts` (`util/` stays Qt-free)
- `test_root_holds_only_entry_points` (stays untouched)
- `test_doc_version_sync`
- The every-page tour

## 7. Tracker rows

| id | title | scope / files | depends | done-evidence |
|---|---|---|---|---|
| D0 | Licence ruling | Fetch the CTC and OME terms pages; record them verbatim in `catalogue.py` docstrings; user ruling on what is shown | — | User's ruling recorded in the tracker |
| D1 | One archive record and fetcher in `util/` | `util/public_archives.py`, `util/public_data.py`, script slimmed, `tests/_public_data.py`, `pipeline/zstack_measure.py`, manifest, `_lanes.py:627`, two cache keys | — | `test_public_data_fetch.py` and the single-source guard proved red on the base; the public-data lane's archive tests still pass |
| D2 | Resume, cancel, progress, disk check | `util/public_data.py` | D1 | Range, restart, cancel and low-disk tests, each mutated |
| D3 | Synthetic renderer and answers | `datasets/demo_data/synthetic_compute.py` | — | `test_demo_synthetic.py` with a real pipeline run; profile mutation goes red |
| D4 | Result checker | `check_compute.py`, `demo.json` schema | D3 | `test_demo_check.py`, including the not-run case |
| D5 | Hand-off names its source | `datasets/tab.py:645`, `allwell.py:2082/~2160`, `test_only_wells_handoff.py` | — | Dashboard text test; mutation |
| D6 | CHO and tubhiswt prepare steps | `demo_data_compute.py` (`prepare_cho`, `stamp_scale`, `prepare_tubhiswt`) with injected converters | D1 | `test_demo_prepare_cho.py`; tubhiswt with a fake OME |
| D7 | Presets measured on real data | `catalogue.py` presets and expected values; `test_demo_public.py` (public-data lane) | D6 | Measured counts recorded; CHO ±1 asserted; tubhiswt seeding decided |
| D8 | The Demo Data page | `controller.py`, `worker.py`, `view.py`, `_Feature` line, `help_topics`, isolation-test roster | D2–D6 | `test_demo_handoff.py` (real constructor), `test_demo_page_buttons.py`, every-page phone fit |
| D9 | Documentation and frozen-app TLS | ARCHITECTURE §6b, README section; `.app` download check | D8 | Documentation tests green; a download that works in a built `.app` (manual, reported) |

**Rulings to ask the user before building** (CLAUDE.md §6.2 #4):
- Rail group and position ("Get started" first?).
- Classical only, or also a StarDist variant of the synthetic check.
- Whether a second renderer is acceptable.
- How many CHO and tubhiswt timepoints (10 suggested).
- Cache location (app folder, with a "Delete downloaded archives" button).
- Whether to add an Analyze empty-state link to the Demo page, routed through the shell.
