# Sample datasets tracker

**Goal.** A quick way, inside the app, to download or generate sample ("demo") datasets for a diagnostic run, and to fill
Analyze with suggested settings for each, so a fresh install goes from nothing to a finished run in a few clicks. A sample with
known answers reports whether the run found them.

This is a live tracker (CLAUDE.md §6.1): one row per item, updated in the same commit as its fix, deleted by the PR that closes
the last row. Counts are read from the rows. Design: the architecture review (section A) and the UI review (section B), both
written against `origin/main` before any code.

## Rulings (user, 2026-12-22)

| # | Question | Ruling |
|---|---|---|
| S1 | Offline synthetic plate | Build a small renderer in the app (`datasets/demo_data/synthetic_compute.py`); a test holds its counts against the test suite's own generator. |
| S2 | Licences | Show the attribution and a terms link on each card; **no** acceptance tick. Download only from the original host. Record each host's actual terms (fetched, not from memory) in `catalogue.py`. |
| S3 | CHO tracking | **Always on** in the CHO preset. A fresh install without Trackastra is refused by the existing "needs Trackastra" reason, which the card and strip must make visible before the run starts. |
| S4 | Entry points | Datasets ▸ *Sample Data* page (a "Get started" rail group at the top); Analyze's Browse arrow menu ("Sample dataset ▸"); the rail dataset menu's "Sample datasets…" under Open…. **No** entry on Review ▸ Home. |
| S5 | Defaults taken without a ruling (recommended in the reviews) | Classical segmentation only; first 10 timepoints of CHO (the second sample, S9, converts all 11 of its own); downloads cached in the app folder (`util/state_dir`) with a "Delete downloaded files" action; no Analyze empty-state link. |
| S6 | Wording | Pre-approved (standing ruling Q200); new strings are listed in each row's report. |
| S7 | CHO and the CTC's conditions of use (D0 findings) | Offer it: the card downloads from the CTC host, quotes the conditions of use and the citation, and the user judges their own use. The app never re-hosts or bundles the data. |
| S8 | Fly-embryo (tubhiswt) terms, OME site unreachable | Show generic terms that send the user to the source's website (wording in the D0 findings); D6 proceeds without waiting. **Superseded** by the fetched OME terms (D0 findings): S8 was the fallback for a host that could not be read, and S2 asks for each host's actual terms, so the card now quotes them. The sample is a *C. elegans* embryo; its title is "Worm embryo (4-D, two channels)". |
| S9 | The worm-embryo sample has no distinct nuclei (one object per timepoint, the polar body) | Replace it, with BBBC050's mouse-embryo test set. Supersedes S8 and the tubhiswt parts of D0, D6 and D7. |
| S10 | Replacement sample | BBBC050 (mouse embryos, H2B-mCherry, CC BY 3.0, about 128 MB, per-nucleus ground truth), test embryos Emb1–4, chosen by the user over cells3d, BBBC032, BBBC024 and BBBC046 (research in D0 findings). |
| S11 | CHO preset nucleus diameter | CHO preset nucleus diameter 10 µm (all 10 and 4 real nuclei matched; a few extra edge pieces), chosen over 20 µm (8 of 10). |

## Rows

| id | title | scope / files | depends | done-evidence | state |
|---|---|---|---|---|---|
| D0 | Licence terms recorded | Fetch the CTC and OME terms pages; record them verbatim in `catalogue.py` docstrings; the card shows attribution and a terms link (S2, no tick) | — | `datasets/demo_data/catalogue.py`: CHO's conditions quoted with both page URLs and the fetch date, its attribution (both papers, the challenge, Dr. J. Essers); tubhiswt quotes OME's licence sentence (CC BY 4.0 "unless specified otherwise") and sample description, credits Josh Bembenek as the page words it, and links the docs page, the licence and the page's source (D0 findings). `tests/test_demo_prepare.py` pins both terms texts, both credits and the whole `demo.json` source block as literals; rewording any of them goes red | done |
| D1 | One archive record and fetcher in `util/` | `util/public_archives.py`, `util/public_data.py`, script slimmed, `tests/_public_data.py`, `pipeline/zstack_measure.py`, manifest, `_lanes.py:627`, two cache keys | — | `tests/test_public_data_fetch.py`, `tests/test_public_archives_are_written_once.py` (run over a worktree of the base it finds the script's and `zstack_measure`'s copies), `test_zstack_public_fetch.py`, `test_zstack_measure.py`; the archive tests of the public-data lane were not run here. Design change: `zstack_measure.py` is sent to the host alone, so `services/zstack_measure.py` sends `util/public_archives.py` and `util/public_data.py` beside it, on standard input. Review round 1 (9 findings) fixed: on the host the shipped sibling files are imported before any `util` package (`test_the_copy_leaves_a_folder_the_script_can_fetch_from` with a shadow `util` on the path); the CLI and `tests/_public_data.require` fail on `PublicDataLocalError`. The CI cache key `hashFiles('util/public_archives.py')` also changes when a record's `licence`/`attribution`/`terms_url` is filled in, which costs one 217 MB re-download per such change: accepted | done |
| D2 | Resume, cancel, progress, disk check | `util/public_data.py` | D1 | `tests/test_public_data_fetch.py`: Range resume, 200 restart, 416, short body, cancel (callable and event), progress, free space and the lock, each mutated. Review round 1 fixed: only `EWOULDBLOCK`/`EAGAIN`/`EACCES`/`EDEADLOCK` mean a held lock, any other lock error downloads unlocked with a warning (ENOSYS/ENOLCK/EOPNOTSUPP test); network reads through `read1`, 64 KiB; `PublicDataLocalError` names the path for this machine's failures; progress during hashing and `(total, total)` on every success; cancel heard while hashing; a 206 whose `Content-Range` does not start at the part's end restarts; a wrong resumed download is fetched once more from the start; `remove()` deletes an archive with its `.lock`/`.part`/`.verified`. 18 mutations, each red | done |
| D3 | Synthetic renderer and answers | `datasets/demo_data/synthetic_compute.py` | — | `tests/test_demo_synthetic.py`: a real `process_microscopy.py` run finds 64 of 64 nuclei with mean 7·g; a changed GFP profile fails the check; DAPI and GFP pixels equal the suite's generator's; a well with blank DAPI is a miss, not an unfinished run; `requires` (Measure on, Planes, Use every nth plane, Flat-field correction) measured by real runs: each changes the means (fails without `requires`, not checked with it), two background methods still pass. 4 wells, 96 px, about 3 MB. Its flags come from the catalogue's preset (D7) | done |
| D4 | Result checker | `check_compute.py`, `demo.json` schema | D3 | `tests/test_demo_check.py` (60): passed, failed (misses, extras, wrong means, a well that held no cells, from the pipeline's real record), partial (no record, no or skipped `run_check`, unreadable completeness record, stopped early, failed fields, a well not finished named once, missing or unreadable CSV, a record with no CSVs), not run, not checked (no key, unreadable key, settings that differ from `requires`, results from another local dataset, unmeasured channel); default output `<root>/results`; 18 mutations of its branches each red, and dropping `requires` from the renderer turns `test_demo_synthetic.py` red | done |
| D5 | Hand-off names its source | `datasets/tab.py:645`, `allwell.py:2082/~2160`, `test_only_wells_handoff.py` | — | `tests/test_handoff_settings_source.py` (real `DatasetsTab` + `AnalyzeTab`, both sources, settings key by key, not-loaded case); six mutations each red: forwarding dropped in `datasets/tab.py`, dropped before `_announce_analyze_handoff`, source ignored, default wording changed, source overriding "NOT loaded", one settings key dropped | done |
| D6 | CHO and tubhiswt prepare steps | `demo_data_compute.py` (`prepare_cho`, `stamp_scale`, `prepare_tubhiswt`) with injected converters | D1 | `tests/test_demo_prepare.py` (19: real Zip Loose and Convert OME-TIFF on small fakes; the record read back by `acquisition_record`, `validate_against_archives` and the Z probe; refusal, failure, cancel, short archive), 32 mutations each red. Run once on both real archives: CHO record reads 0.202 µm and 1.0 µm and a volume run's `pipeline_info.json` states them; tubhiswt converts (10 planes). For D7: that CHO run at the form's plain classical flags found 12 and 9 objects at t000 (truth 10 and 4). `convert_ome` is passed with `ConversionParams` beside it, so `tab.py` passes `ome_apply.convert, ConversionParams`. Review round 1 (adversarial, with both real archives: CHO 20 members, 0.202 µm, 1.0 µm; tubhiswt byte-equal to `C{c}_TP{t}` for both channels at t0 and t9) fixed: terms and source block pinned; `.aw_converted`'s `source` names the archive; a killed prepare's `.sample-source-*` folder is removed by the next prepare when its owner (`core.process`) has ended, never a live, unowned, foreign-host, misnamed or linked one; tile `source_file`, a cancel during the OME conversion and a converter's link in a failed destination (removed, not followed) tested; a member not named by the schema is `PrepareError`. 27 tests; 15 new mutations each red. CHO's 9.5 min time step is not written: the acquisition record has no interval field, only an absolute `started_at` | done |
| D7 | Presets measured on real data | `catalogue.py` presets and expected values; `test_demo_public.py` (public-data lane). Note from D6's review: which tubhiswt channel is the histone (nuclear) one is not documented by OME; at t0 (uint8, 10 planes) `c0` has mean 84.0 and `c1` mean 4.26, so decide by looking at the planes | D6 | `tests/test_demo_presets.py` (6, fast lane): each preset through the real hand-off and `start_run` onto a form holding other values, argv read back with the pipeline's parser key by key; CHO tracked with `ctc` at 9.5 min, and refused without Trackastra. `tests/test_demo_synthetic.py` takes its argv the same way. `tests/test_demo_public.py` (public-data lane, run here on the real archives, 2 passed). Ruling S11 later set CHO's `expected_nucleus_um` to 10, the form's default: t000 finds 12 and 9 and matches 10 of 10 and 4 of 4 at IoU > 0.5 (public test re-pinned). Measured at 20 um before that ruling: **CHO** (`expected_nucleus_um` 20, else as the form) t000 f0 10, f1 9 (truth 10 and 4; all other five of f1 touch the image edge: four small fragments and one nucleus the truth does not annotate, so f1 is 4 counted away from the edge; no form setting drops edge objects in a volume run, and Remove debris only flags). At the default 10 um: 12 and 9. t000 to t009 at 20 um: f0 10,12,10,12,10,11,11,10,11,10; f1 9,11,10,9,9,9,9,10,10,9 (truth f0 10,10,10,9,9,9,9,9,9,9; f1 4,4,4,4,5,4,5,5,5,4). **tubhiswt**: nuclear `c1`, decided by looking at the planes (c0 is transmitted light; c1 is dark-background fluorescence, diffuse over the embryo with one compact bright polar body; no distinct nuclei). No pixel size in the file, so plain classical finds about 5,000 specks per timepoint; `fft_bandpass` with `fft_small_nir` 10 (6, 8, 12 the same; 15 is not) gives 1 per timepoint, the polar body (170 to 228 px, solidity above 0.9). Not measured: tracking itself (no Trackastra here); the public test takes the tracking flags off. Review round 1 (adversarial) fixed: (1) a run-time detection box left ticked replaced the preset's channels or refused the run (CHO refused under either; tubhiswt ran `c0` alone), so a hand-off with a `settings_source` now unticks both, and `run_detect.add_detected_channels` keeps a listed segmentation channel (it removed CHO's listed `nuc`; `test_a_listed_segmentation_channel_is_kept`, red first); (2) `_dirty` now also holds the schema, separator, nanowell mode and both detection boxes at other values (`z_plane_index` and `cytoplasm_token` are never sent under these presets); (3) the CHO test matches the run's labels to the silver truth at IoU > 0.5: 8 of 10 and 4 of 4 (the form's 10 um default matches 10 of 10 but finds 12; 25 and 30 um, min area 500 and the linked method all match 8 and 4); (4) `tests/_demo_argv.py` drives the runner's real `start` and `_run_pipeline_thread`, replacing only `_run_pipeline_subprocess` and the tracking interpreter's check. Mutations of the hand-off's untick (8 red), the schema, the separator and the nanowell restore (3 red each) are red. Mutations of the restore (classical picks, debris, flat-field, background, top-hat switch and radii, both FFT cutoffs, min area, nucleus diameter, channel rows, seg method, csv prefix, tracking, Z) and of the presets (tracking off, CHO 10 um, tubhiswt no FFT cutoff, synthetic mean) each red | done |
| D8 | The Sample Data page | `controller.py`, `worker.py`, `view.py`, `card_compute.py`, `_Feature` line, `help_topics`, isolation-test roster | D2–D6 | The queue's return page is found by its builder (`_build_automation`), because Sample Data, first in the rail, has no job kind either and `_page_name_for(None)` had started returning it (`test_queue_an_analyze_job_from_datasets.py` red before, green after). Merged with D6 at `84ecdc69c`: a `PrepareError` is shown as its own sentence, and every catalogue link and each entry's attribution is on its card (both mutated, red). `tests/test_demo_page_buttons.py` (38 functions, 49 cases: every card state Qt-free; through the controller with `util.public_data.fetch` and the prepare steps faked and the synthetic plate drawn for real: Download and analyze fetches, prepares with the right converter, hands over a copy of the preset with `settings_source`; a ready sample hands over at once, or without settings and as *Open in Analyze* while its preset is `None`; checking a held archive vs downloading; MB progress; one sample at a time; Cancel; offline (DNS, no route), no answer, damaged, no space, local error, a refused preparation and Try again; inline Delete, Keep, a failed delete; the diagnostic of the folder Analyze wrote (`<sample>/out`, not `<sample>/results`: Analyze has no output field, so the page checks the planner's output folder) and Open in Review; a missing converter; the S3 tracking note; terms and links, no tick) and `tests/test_demo_handoff.py` (4: the real `DatasetsTab` joined to a real `AnalyzeTab` by the shell's hand-off; each card's main button puts the sample's settings on the form key by key, the sample's folder as input, and the arrival names the sample; Analyze's own `_local_tracking_problem` reaches the CHO card). Mutations: the builder reported 43 of the four modules and `tab.py` red, but an adversarial review then made 12 more and 10 of them left every test green (Cancel re-enabled, Cancel disabled when heard, the stage's progress line, the progress row at rest, the failure tone, the confirmation closed when work starts, one check at a time, the delete busy guard, the tracking check's fallback, the results-folder fallback). The review round fixed six findings: a half-made sample folder (no `demo.json`) is cleared before preparing, so a sample left by closing the app during Converting prepares again; Delete is refused, with the reason on the card, while `pipeline.suspend.live_pipeline_pid` finds a pipeline writing the sample's results; a cancel's notice stays on the card and says the next try resumes the download; local and unexpected errors are sentences; each check is keyed by the sample's generation and a `_teardown` drops checks landing after close. Re-measured after that round: 23 mutations (those 12 and 11 of the new code), 23 red, each named by its test. `_page_tour` stop `datasets/Sample Data ▸ working`; `test_every_page_renders.py -k mini` 28 passed (7 screens, CI's font). Not done: `test_demo_synthetic.py` still uses its hand-written `FLAGS` because every catalogue `preset` is still `None` (moves to D7); `test_demo_handoff.py` uses the architecture review's §3 settings as stand-ins until then; *Download only* and the folder's *Change…* of the mock-up are not built; buttons on a phone stay one `OverflowRow` (the house rule, `wrapped_buttons`), not full width; each card's main button is `default`, not `primary` (`one_primary`) | done |
| D10 | Entry points and the Analyze strip | Analyze Browse arrow "Sample dataset ▸" (one arrow, §7.12 case in `test_a_menu_button_draws_one_arrow.py`), rail dataset menu "Sample datasets…", the "Filled from the sample" strip with changed-settings count and Reset to sample (UI review §3); CHO preset states tracking needs Trackastra before the run (S3) | D5, D8 | `tests/test_demo_entry_points.py` (real `DatasetsTab` + `AnalyzeTab` joined by the shell's hand-off, each sample with the stand-in or catalogue preset; the arrow's two submenus and labels, a ready sample filled key by key, an unready one scrolled to on its page, the strip's scan wait, count, Reset, clearing, tracking note, phone width in DejaVu Sans; the dataset menu row, and a slow case on a real `AllWellApp`) and a §7.12 case in `test_a_menu_button_draws_one_arrow.py`. 33 mutations, each red; the count is also 0 after the hand-off and after Reset on every catalogue preset, and includes the two run-time detection boxes. No entry on Review ▸ Home and no empty-state link (S4, S5). The design's *Presets ▸ Sample settings* section is not built. A D8 page file is not changed; `DatasetsTab._open_sample_in_analyze` wraps the page's hand-off | done |
| D11 | Replace the worm embryo with BBBC050 (S9, S10) | `util/public_archives.py`, `demo_data_compute.prepare_bbbc050`, `catalogue.py`, tests, docs | D7 | `tests/test_demo_prepare.py` (fake archives: four wells of all 11 frames, train and fifth embryo left out, record 0.8 and 2.0 um, short archive, cancel at three points, failure, refusal, stale-source sweep, pinned terms), `tests/test_demo_presets.py`, `tests/test_demo_public.py` (public-data lane, run on the real archives, 2 passed): against the ground truth at IoU above 0.5, t001 8 of 8 (8 objects; 2 in every well), t301 26 of 26 (32), t501 86 of 134 (169). Preset: classical, whole volume 3-D, `classical_seeds` `spacing` (default `h_maxima`: 431 objects and 75 matched at t501; `linked`: thousands of objects; `expected_nucleus_um` 8 to 16 changes nothing under `spacing`), not tracked. 18 mutations of the step and the preset and 4 of the page's wiring and the CHO diameter each red. The tubhiswt archive record stays for the Z-stack public-data tests. D8's page, its hand-off and button tests and README's Sample datasets section name BBBC050; D10 (entry points) still names `tubhiswt` in its own branch | done |
| D9 | Documentation and frozen-app TLS | ARCHITECTURE §6b, README section; `.app` download check | D8 | Documentation tests green; a download that works in a built `.app` (manual, reported) | open |

---

## A. Architecture review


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
| D1 | One archive record and fetcher in `util/` | `util/public_archives.py`, `util/public_data.py`, script slimmed, `tests/_public_data.py`, `pipeline/zstack_measure.py`, manifest, `_lanes.py:627`, two cache keys | `tests/test_public_data_fetch.py`, `tests/test_public_archives_are_written_once.py` (run over a worktree of the base it finds the script's and `zstack_measure`'s copies), `test_zstack_public_fetch.py`, `test_zstack_measure.py`; the archive tests of the public-data lane were not run here. Design change: `zstack_measure.py` is sent to the host alone, so `services/zstack_measure.py` sends `util/public_archives.py` and `util/public_data.py` beside it, on standard input. Review round 1 (9 findings) fixed: on the host the shipped sibling files are imported before any `util` package (`test_the_copy_leaves_a_folder_the_script_can_fetch_from` with a shadow `util` on the path); the CLI and `tests/_public_data.require` fail on `PublicDataLocalError`. The CI cache key `hashFiles('util/public_archives.py')` also changes when a record's `licence`/`attribution`/`terms_url` is filled in, which costs one 217 MB re-download per such change: accepted | done |
| D2 | Resume, cancel, progress, disk check | `util/public_data.py` | `tests/test_public_data_fetch.py`: Range resume, 200 restart, 416, short body, cancel (callable and event), progress, free space and the lock, each mutated. Review round 1 fixed: only `EWOULDBLOCK`/`EAGAIN`/`EACCES`/`EDEADLOCK` mean a held lock, any other lock error downloads unlocked with a warning (ENOSYS/ENOLCK/EOPNOTSUPP test); network reads through `read1`, 64 KiB; `PublicDataLocalError` names the path for this machine's failures; progress during hashing and `(total, total)` on every success; cancel heard while hashing; a 206 whose `Content-Range` does not start at the part's end restarts; a wrong resumed download is fetched once more from the start; `remove()` deletes an archive with its `.lock`/`.part`/`.verified`. 18 mutations, each red | done |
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


---

## B. UI review


Read against `.claude/worktrees/demo` (CLAUDE.md, README Quick start and phone layout, ARCHITECTURE "Empty states",
`widgets/empty_state.py`, `review/core/app_shell_view.py`, `datasets/tab.py`, `analyze/presets.py`,
`analyze/run_spec.py::offer_queued_outputs`, `widgets/path_field.py::add_browse_alternative`, `ui/theme.py`,
`scripts/fetch_public_data.py`).

**Correction to the brief.** `scripts/fetch_public_data.py` records both archives at almost the same size:
`Fluo-N3DH-CHO.zip` 108,592,002 bytes and `tubhiswt-4D.zip` 108,469,270 bytes (not ~190 MB and ~27 MB). The picker
shows 108.6 MB and 108.5 MB, read from that catalogue, which must move into an importable package (`services/` —
`scripts/` is not app code) so the app and the `--public-data` lane share one size and SHA-256. The on-disk size
after conversion has not been measured; measure it before writing "uses N MB".

## 1. Entry points (ranked)

| Rank | Where | Control and wording | Why |
|---|---|---|---|
| 1 (primary discovery) | Review ▸ Home placeholder, the first screen of a fresh install | The action stays **Open a dataset**. The entries column, which is empty when there are no recents, shows one row: **Try a sample dataset** / *Download a small test plate and run it start to finish*. With recents, the row is the last one under them, in the same style | ARCHITECTURE allows one action per placeholder, and the action is already taken. The entries column is free on exactly the install that needs it, so this adds no second button |
| 2 (the picker's home) | Datasets rail, a new first group **Get started**, page **Sample Data** (icon `download`) | Page title "Sample data" | Every tool in Datasets is a rail page. On a phone it's reached through ☰, which "holds the tools" in Datasets. No new chrome |
| 3 | Analyze ▸ Data, the arrow beside **Browse…** | The menu gets a second list, **Sample dataset ▸**, above **Output of a queued job ▸** | The user is already asking "what do I point this at?" here |
| 4 | Rail dataset menu (`_dataset_menu`) | **Sample datasets…** directly under **Open…** | This mirrors Fiji's File ▸ Open Samples |
| 5 | Manual | A Quick start step 0: "No images yet? Datasets ▸ Sample Data" | |

All four controls open the same page, so the app has one picker and one set of states.

**How comparable apps do it, and what to borrow:**
- **Fiji / ImageJ** puts *File ▸ Open Samples* in the main menu and downloads each item from imagej.net when you
  click it. Several item names carry their size. Borrow the size in the row and a menu item next to Open (rank 4).
  Don't copy the silent download with no cache or checksum.
- **napari** has *File ▸ Open Sample*, grouped by the plugin that contributes each sample, and downloads are
  hashed and cached (pooch). Borrow the declared catalogue with a recorded hash, and samples declared by the feature
  that needs them. Then a build without tracking simply has no CHO row (CLAUDE.md §4: a feature can be removed with
  one line).
- **CellProfiler** ships example pipelines on its website as one download per example, holding the images and the
  pipeline that analyses them, with the expected output described. Borrow the pairing of data and settings into one
  thing (the "suggested settings").
- **Imaris** offers demo images as a separate download, small enough to keep, so a demo works offline. Borrow
  the offline synthetic plate.
- **QuPath** has no built-in sample data; its docs point users to external test slides. That's the gap this feature
  closes: the first-run stall where the user has no data.
- **Better than all five:** none of them checks the result. Here, a sample that has an answer key reports
  pass or fail.

## 2. The picker (Datasets ▸ Sample Data)

**Top:** one line of help, then the folder line: "Samples are kept in ~/.allwell/samples" with a quiet
**Change…** button.

**One row per sample, as a card:**
- **Line 1:** the name in primary ink, plus a state chip on the right (secondary ink; amber `warn` while
  working; `success` for ready; `danger` for failed).
- **Line 2:** what it exercises, in one sentence.
- **Line 3, secondary ink:** size · source link · terms link.
- **Line 4:** the actions.

| Sample | What it exercises | Size · source |
|---|---|---|
| **Synthetic test plate** | 4 wells of drawn nuclei with known positions. Checks segmentation and counting, and works offline | About 3 MB, made on this computer · no download |
| **CHO nuclei (3-D, over time)** | One well, two fields, three timepoints, five planes: Z stacks and tracking | 108.6 MB · Cell Tracking Challenge · terms |
| **Fly embryo (4-D, two channels)** | An OME-TIFF converted to a plate: multichannel Z stacks over time | 108.5 MB · Open Microscopy Environment · terms |

**Actions, in this order:** **Analyze with suggested settings** (primary, accent fill), **Open in Review**
(shown only once a sample's results exist), **Download**, and **Delete** (quiet, at the far right).
- **Download** and **Analyze** share a slot. Before the sample is ready, the primary button reads **Download and
  analyze**, and a quiet **Download only** sits next to it.
- **Cancel** takes the primary button's slot while work is going, so the thumb doesn't move.

**States.** Every row is always drawn. A sample that can't be fetched is never removed from the list.

| State | Chip | Line 4 |
|---|---|---|
| Not downloaded | "Not downloaded" | Download and analyze · Download only |
| Downloading | "Downloading" | Progress bar "42 of 108.6 MB" · **Cancel** |
| Verifying | "Checking" | Indeterminate bar "Checking the download…" · Cancel |
| Converting | "Converting" | Bar "Converting to a plate — timepoint 2 of 3" · Cancel |
| Ready | "Ready" | Analyze with suggested settings · Open in Review (if results exist) · Delete |
| Failed | "Failed" | The reason in danger ink, then **Try again** |
| Offline | "Offline" | "No connection to data.celltrackingchallenge.net." The synthetic row is unaffected |

The synthetic sample has no download state. Its "Not downloaded" reads "Not made yet", and its primary button
reads **Make and analyze**.

**Delete** asks for confirmation inline, not in a modal dialog: the row's line 4 becomes "Delete this sample
and its results (240 MB)?" with **Delete** in danger style and **Keep**.

**Phone layout.** The page is one column, and the cards fill the width. Line 4 wraps into full-width buttons, the
primary on top. Delete moves to its own quiet line under them. The progress bar stretches across the card. Nothing
has a fixed width. Source and terms open in the browser.

## 3. The Analyze hand-off

**Analyze with suggested settings** does four things:
1. Switches to Analyze.
2. Fills the form through `hydrate_options` (input folder included).
3. Sets the output to `<sample>/results`.
4. Shows a notice strip at the top of the Data card.

The strip reads: **"Filled from the sample “CHO nuclei”.** You can change any setting before you run. Its settings
are also under Presets ▸ Sample settings." **Reset to sample** is a quiet button on the strip.

**After an edit.** The strip's first sentence becomes "Filled from the sample “CHO nuclei”, with 2 settings changed."
Changed fields keep the form's existing changed styling, so it isn't a new colour. Changing the input folder removes
the strip, because the form no longer describes that sample.

**Presets menu.** It gains a read-only **Sample settings** section, one entry per sample. These entries can't be
deleted.

**Choosing a method.** The suggested settings choose only a method this build can run (`seg_method_options`):
classical threshold + watershed. It needs no TF or Torch, and it's what the CHO tests already exercise.

**Reporting the diagnostic.** The answer key is checked once the run ends. Results go to three places, in the same
words:
- the run footer's status line;
- a `[ok]` / `[warn]` log line;
- a **Diagnostic** card at the top of Review ▸ Home. The card is shown only for a sample dataset and carries a
  **Details** disclosure listing the misses.

Degraded results must not look like a pass (CLAUDE.md §7). A sample with no answer key says "not checked", never
"passed".

## 4. New strings (final wording)

Entry points:
- `Try a sample dataset` / `Download a small test plate and run it start to finish`
- `Sample datasets…` (rail dataset menu)
- `Sample dataset` (Browse arrow submenu). Its items: `CHO nuclei — downloaded`, `CHO nuclei (108.6 MB, downloads
  first)`.
- `Get started` (rail group), `Sample Data` (rail page, Title Case like its neighbours)

Picker:
- Help: `Small datasets with settings that suit them, for trying All-Well or checking an install. A run takes a few
  minutes.`
- `Samples are kept in {folder}` · `Change…`
- `Synthetic test plate` · `Four wells of drawn nuclei whose positions are known, so the run can be checked. Needs
  no internet.` · `About 3 MB, made on this computer`
- `CHO nuclei (3-D, over time)` · `Hamster ovary nuclei in Z stacks over time: exercises Z stacks and tracking.`
- `Fly embryo (4-D, two channels)` · `An OME-TIFF with two channels in Z over time, converted to a plate.`
- `Source` · `Terms`
- `Download and analyze` · `Download only` · `Make and analyze` · `Analyze with suggested settings` ·
  `Open in Review` · `Delete` · `Keep` · `Cancel` · `Try again`
- Chips: `Not downloaded` · `Not made yet` · `Downloading` · `Checking` · `Converting` · `Ready` · `Failed` ·
  `Offline`
- Progress: `{done} of {total} MB` · `Checking the download…` · `Converting to a plate — timepoint {i} of {n}`
- Failures:
  - `{host} did not answer ({reason}).`
  - `The download is damaged (its checksum does not match) and was deleted.`
  - `Not enough space: needs {n} MB in {folder}.`
  - `Download cancelled. Nothing was kept.`
  - `No connection to {host}.`
- Delete confirmation: `Delete this sample and its results ({n} MB)?`

Analyze:
- `Filled from the sample “{name}”.` · `Filled from the sample “{name}”, with {n} setting(s) changed.`
- `You can change any setting before you run. Its settings are also under Presets ▸ Sample settings.`
- `Reset to sample` · `Sample settings` (Presets menu section)

Diagnostic:
- `Diagnostic passed: 40 of 40 nuclei found.`
- `Diagnostic failed: 31 of 40 nuclei found. Missed in B02 (fields 1, 3) and C04 (field 2).`
- `Diagnostic passed: {found} of {expected} nuclei found on planes 3, 5, 8, matched to the challenge's markers.`
  This one assumes the CTC TRA markers become the CHO key; the tolerance and numbers are still to be measured.
- `Ran, but not checked: this sample has no answer key. It shows that a 4-D OME file converts and runs.`
- `A nucleus counts as found when one is detected within {r} px of where it was drawn.`
- `Diagnostic` (card title) · `Details`

## 5. Pitfalls specific to this app

1. **Two arrows (§7.12).** The Browse arrow and the Presets button already carry `hasMenu`. Put no "▾" or "▸" in
   any new label. Analyze's `QueuedOutputButton` menu is the list itself today. Making it two submenus changes its
   structure: add a case to `tests/test_a_menu_button_draws_one_arrow.py`, because the menu only appears after a
   press.
2. **Fixed widths on phone (§7.10 #3).** The chip, the size column and the buttons use `setMaximumWidth` or
   nothing. Touch scaling makes a fixed 90 px into 153 px.
3. **Content that changes after a fit (§7.10 #2).** A row's height grows when it goes from Download to the
   progress bar to a failure reason. `phone_fit` has to watch the layout request, not only show and resize.
4. **Only visible after a press (§7.10 #1).** Downloading, failed, the delete confirmation, the Analyze strip and the
   Diagnostic card are not on any page as it opens. Each needs a phone-size test through the real builder, plus a
   `_page_tour` stop driven by a fake catalogue state ("Sample Data ▸ downloading").
5. **Modal dialogs.** Delete and failures are inline. **Change…** uses `QFileDialog`, which tests must stub. Don't
   reuse the presets' `QMessageBox` pattern.
6. **Colours.** Use `Colors.warn`, `Colors.success` and `Colors.danger` through QSS object names
   (`SampleStateChip[state="failed"]`), never hex values.
7. **UI thread.** Download, the 108 MB SHA-256, unzip and conversion all run on a worker. Progress returns
   through a queued signal: `QTimer.singleShot` from a worker drops the call.
8. **Tests never touch the network.** Fake the fetcher. Real downloads stay in the `--public-data` lane.
9. **Profiles.** A build without tracking or Cellpose shows no CHO tracking preset and never suggests a method it
   can't run. Declare samples in the feature registry so removing a feature removes its row.
10. **Honesty (§7).** A partial conversion, or a run with failed fields, must not report "passed". Count what was
    checked.
11. **Licensing.** Don't redistribute either archive. Download from the host, link the host's terms, and confirm the
    attribution text with the user before release. I have not checked each host's licence wording.

Mock-up: `/tmp/claude-0/s/965629431244/scratchpad/demo_ui_mock.html` (desk and phone at 390 px, colours from
`ui/theme.py`).


## D0 findings (fetched 2026-12-22)

**Cell Tracking Challenge, Fluo-N3DH-CHO** (https://celltrackingchallenge.net/datasets/, https://celltrackingchallenge.net/3d-datasets/).
No named licence; a list of conditions of use. Quoted: "All 2D+t and 3D+t datasets are available for download to anyone."
"Please include a reference to this Nature Methods paper and optionally to its predecessor" (https://doi.org/10.1038/s41592-023-01879-y;
predecessor https://doi.org/10.1038/nmeth.4473). "acknowledge the data source (the Cell Tracking Challenge) in any publication".
"Any CTC-related use of our datasets ... does not require explicit consent". "Any public non-CTC-related, scientific use of our
datasets requires explicit permission from the challenge organizers." "Any commercial use of our datasets requires explicit
permission from the challenge organizers and the data providers". "Cloning of our datasets or their parts, including reference
annotations, is strictly forbidden." Data provider: "Dr. J. Essers. Dept. of Cell Biology, Erasmus Medical Center, Rotterdam, The
Netherlands". (The page's Erasmus link points to an unrelated domain; do not reproduce it.)
Consequence: the app may point a user at the original download, but a diagnostic use is neither CTC-related nor clearly covered;
the user ruled to offer it with the conditions shown (S7), and the app must never cache or bundle the data elsewhere.

**OME tubhiswt-4D** (https://raw.githubusercontent.com/ome/ome-model-documentation/master/ome-tiff/data.rst, HTTP 200, fetched
2026-12-22; viewable at https://github.com/ome/ome-model-documentation/blob/master/ome-tiff/data.rst; it is the source of the docs
page https://docs.openmicroscopy.org/ome-model/latest/ome-tiff/data.html, whose URL is inferred from the repository and was not
reachable). The download host and the docs site reset connections that day. Quoted: "All the OME-TIFF sample data discussed below
are available from our OME-TIFF sample images resource and licensed under Creative Commons Attribution 4.0 International License
unless specified otherwise." "The following OME-TIFF datasets consist of tubulin histone GFP coexpressing *C. elegans* embryos. Many
thanks to Josh Bembenek for preparing and imaging this sample data." No other licence is specified for the tubhiswt sets. The
generic S8 text this replaces was: "Sample image from the Open Microscopy Environment (OME). Check the source's website for its
terms of use and how to credit it before you publish or share results from it."

**BBBC050, mouse embryos** (https://bbbc.broadinstitute.org/BBBC050, HTTP 200, fetched 2026-12-23). Quoted: "The images and
ground truth are licensed under a Creative Commons Attribution 3.0 Unported License (Commercial use allowed) by Akira
Funahashi." Recommended citation, quoted: "We used image set BBBC050 [Tokuoka, Yuta, et al. npj Syst Biol Appl 6, 32 (2020)],
available from the Broad Bioimage Benchmark Collection [Ljosa et al., Nature Methods, 2012]." Paper:
https://doi.org/10.1038/s41540-020-00152-8. Licence text: https://creativecommons.org/licenses/by/3.0/. The page states, for the
test set, 0.8 x 0.8 x 2.0 um voxels, 10 minutes between frames and 4 embryos (the TIFFs record no scale); its train set's Z
step is 1.75 um. The files are every 50th frame. `Images.zip` is 134,087,127 bytes and `GroundTruth.zip` 2,103,460 bytes;
their SHA-256 values are in `util/public_archives.py`.

