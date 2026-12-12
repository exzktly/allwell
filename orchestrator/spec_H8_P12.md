# Specifications for rows H8 and P12

Read against commit `11f59e7` (the integration branch `claude/kind-hypatia-zqnzam`). Where a specification depends on
row H1, its code is read at `59ec9e4`, the head of branch `zstack/h1`: **H1 is not merged at `11f59e7`** (its State
cell there reads `in progress`, and `pipeline/io.py` has no `colour_or_stack`). Line numbers are those commits'; find
each symbol by name before changing it (§10.0, step 0).

Every check of tifffile's behaviour below was made with the pinned `tifffile==2023.9.26`
(`tests/requirements-dev.txt:49`, `requirements-remote.txt:38`).

#### H8 — A planar colour page is never measured at one channel, and no writer stores a 3- or 4-plane stack as one colour page

**Depends on:** H1 (its `colour_or_stack` and the `axes` keyword of `first_2d_plane`; at `11f59e7` H1 is on
`zstack/h1`, not merged) and H4 (done; H8 edits the lines H4 wrote in `pipeline/auto_threshold.py`). **Must land
before H7** (H7 also edits `pipeline/auto_threshold.py`, and its per-site tests gain a planar-colour case, below), and
preferably before S1, I1–I4 and every other row that writes a stack in a test: once H8 is in, an ambiguous write fails
the suite, so those rows find their own mistakes instead of shipping them.

**Reproduce first.** The row's finding has three halves, and the tree has moved under the first.

1. *The run's own reader.* At `11f59e7`, `pipeline/io.py::first_2d_plane` (85–120) reduces a `(3, H, W)` array by
   the stack rule (index 0 until two axes are left), because its colour test looks for a *trailing* axis of 3 or 4.
   tifffile hands a planar-RGB page back as exactly `(3, H, W)` (series axes `SYX`), so
   `load_2d_gray_with_ceiling` (128–161, reading with `tifffile.imread` at 154) returns the red plane. Measured with a
   48 × 64 page whose only signal is a green square: maximum `0.0`. (The tracker's §10 preamble, about line 1708, says
   `first_2d_plane` "moves a leading axis of 3 or 4 to the end"; it does not, but the outcome it describes — the red
   plane — is right.) **H1 fixes this half**: at `59ec9e4` the loader reads `TiffFile(...).series[0]` and passes
   `series.axes` to `first_2d_plane`, whose `colour_or_stack` reads `S` as colour; the same page then raises
   `ColourImageError` ("… is a color image (64 x 48, 3 planes that differ) …"), and a page whose three planes are
   equal reads as that grey plane. The callers of the loader inherit it: `pipeline/empty_well.py::_load_image_source`
   (returns `None` for a colour blank), the Playground (`review/features/image_browser/playground/controller.py:461`),
   tracking's re-measure (`review/features/tracking/_remeasure_reads.py:96, 99`). Review's decoder
   (`review/data/zip_members.py::open_imgref_as_array`) is H1's too, and `review/data/auto_threshold.py::_open_image_at`
   (70–89), which takes the decoder's colour `(H, W, 3)` through `first_2d_plane`, then refuses it.
2. *The pipeline's auto-threshold pass still measures the red plane after H1.* `pipeline/auto_threshold.py::_sample_one_well`
   (273–318) reads both members with `tifffile.imread` (`from tifffile import imread`, line 28; calls at 297–298)
   and calls `first_2d_plane(arr, name)` **without** `axes` (304–305), so H1's rule never sees the series axes. H4's
   review recorded this (§7 row H4: "H7 or H8 must pass the axes"). Reproduced at `11f59e7` with a scratch script: a
   labels member with one cell, and a planar-RGB `_tophat` member whose cell holds red 7, green 500, blue 90 —
   `per_channel == {"cy5": [7.0, 0.0]}`, `decode_failed == {}`. The pass sampled the red plane, counted nothing, and
   said nothing. The `_tophat` members the pipeline writes are 2-D, so the live route to this is the input-frame
   fallback (`input_frames`, read from the input archive for a channel with no archived `_tophat`, 288–291) and an
   output folder written by another program or an earlier build.
3. *The writers.* tifffile stores a `(3, H, W)` or `(4, H, W)` array, of any dtype, as **one planar-RGB page**
   (photometric RGB, planar configuration separate, series axes `SYX`) unless `photometric` is passed; adding
   `metadata={'axes': 'ZYX'}` or `{'axes': 'TYX'}` does not stop it, and neither does `planarconfig='separate'`
   alone. `ome=True` and `imagej=True` write separate minisblack pages. A `(2, 3, H, W)` array is two planar-RGB
   pages. Every such write emits a `DeprecationWarning` beginning `<tifffile.TiffWriter.write> data with shape (3, …)
   and dtype '…' are stored as RGB with separate component planes`; a `(H, W, 3)` array (written as interleaved RGB)
   and a `(5, H, W)` array (five pages) emit nothing. `pyproject.toml` (36–39) ignores every `DeprecationWarning`, so
   the suite has never seen one. The writers:
   - **`review/features/tracking/bundle_compute.py::write_bundle`, lines 341–342** — `tifffile.imwrite(dest /
     NUCLEAR_FILE, nuclear)` and `(dest / LABELS_FILE, labels)`, where both arrays are `(T, H, W)` with `T` the well's
     timepoint count (`_scatter`, 241–258). A field of a three- or four-timepoint well is written as one colour page.
     Nothing in the app misreads it today (every reader — `read_returned` 408, `roundtrip_compute.py:483`,
     `_motile_launcher.py:329–330, 374` — uses `tifffile.imread`, which returns `(T, H, W)` either way), but any
     program that honours the file's photometric (Fiji, a napari reader, a later reader that uses the series axes as
     H1's rule does) sees a colour image, and S1/H7's reader would refuse it. This writer is not in the row.
   - `pipeline/zstack.py::write_stack` — does not exist yet (S1). S1's specification already requires
     `photometric='minisblack'` and pins it with its own **Break it** (`test_write_stack_writes_one_page_per_plane[3]`).
     H8 therefore does not edit `pipeline/zstack.py`; the suite-wide check below holds S1 to it.
   - `pipeline/io.py::_safe_imwrite` (621–680) and `pipeline/explode_common.py::encode_tiff` (318–322) write 2-D
     arrays only today; a volume run (V-rows) or a stack-keeping converter (I1) will change that, and the check below
     is what will tell them.
   - Test fixtures: 119 `imwrite(` calls in 64 files under `tests/`, 8 of them with `photometric`. Read by eye, the
     ones that can write a 3- or 4-plane array without it are in the tracking tests (`tests/test_tracking_return.py`
     382–384, `tests/test_tracking_return_notice.py:137`, `tests/test_tracking_roundtrip_session.py:184, 589`,
     `tests/test_tracking_launcher_window.py:53–54, 134`, `tests/test_tracking_bundle.py:591, 600`,
     `tests/fixtures/tracked_dataset.py:143`, `tests/_track_well_fixture.py:38`), where the first axis is a timepoint
     count; every one read uses 2, 5, 6 or 12 timepoints, so the expected number of fixture hits is **zero**, and the
     check below is what establishes it rather than this reading.

**Change.**

1. **The auto-threshold pass reads the series axes.** In `pipeline/auto_threshold.py::_sample_one_well`, replace the
   two `imread(io.BytesIO(...))` calls and the two axes-less `first_2d_plane` calls (297–305) with a private helper in
   the same module, `_read_one_plane(raw: bytes, name: str) -> np.ndarray`: open `tifffile.TiffFile(io.BytesIO(raw))`,
   take `series[0]`, and return `first_2d_plane(series.asarray(), name, axes=series.axes)` — the same three steps
   H1's `load_2d_gray_with_ceiling` takes, without its float cast (labels stay integer, H4's review rule). A
   `ColourImageError` (and the `ValueError` `colour_or_stack` raises for two extra axes) lands in the existing
   `except Exception` at 306, which increments `decode_failed[ch]` and logs at debug — so a colour pair is **counted**,
   and the existing ≥ 25 % warning in `_otsu_per_channel` (321–340) reports it when it matters. Drop the now-unused
   `from tifffile import imread`. No new public name: S1 adds `pipeline.zstack.read_plane`, and H7 replaces this
   helper with it.
2. **The tracking bundle writes pages.** `review/features/tracking/bundle_compute.py:341–342`: pass
   `photometric="minisblack"` to both writes. Nothing that reads the bundle changes (`imread` returns the same
   `(T, H, W)` array; `T == 1` still reads `(1, H, W)`, which `read_returned` and `roundtrip_compute` already accept).
3. **An ambiguous write fails the suite.** In `pyproject.toml`'s `[tool.pytest.ini_options] filterwarnings`, append,
   *after* the two `ignore` entries (pytest applies the last matching entry):
   `"error:.*are stored as RGB with separate component planes:DeprecationWarning"`. The ini form of the message field
   is a regular expression matched from the start of the message, hence the leading `.*`. A comment above it says
   what it catches and why (the two facts of point 3 above). This turns every ambiguous `imwrite` reached by a test —
   in a fixture or in app code — into a test error naming the call. It does not reach a pipeline that a test runs in
   a subprocess (`tests/test_incremental_e2e.py` style); say so in the comment.
4. **Fix every write the filter names**, each by stating what it writes: `photometric="minisblack"` for a stack,
   `photometric="rgb"` (with `planarconfig="separate"` where a planar page is the point) for a colour fixture. A
   fixture that writes a planar-RGB page on purpose (H1's `tests/test_zstack_decode_rule.py` already passes
   `photometric="rgb", planarconfig="separate"` at line 44 of `59ec9e4`, and `photometric="rgb"` at 148) needs
   nothing.
5. **The decision the row left open** — refuse, or convert by a stated rule — is answered by the code that already
   exists, and H8 does not reopen it: an interleaved colour page has been refused since `ColourImageError` was
   written (its docstring, `pipeline/io.py:89–100`, gives the reason: there is no one grey value of a coloured pixel),
   and H1 extends the same refusal to a planar page. The refusal is the run's record: the FOV-group fails, its
   traceback goes to `<output_dir>/errors/<well>_<fov>_pid<N>.txt`, and the well is reported PARTIAL. No conversion
   rule is built. If the orchestrator wants the user asked anyway (§7.11 #2), the question is "convert a colour page
   by a named rule (luminance weights, or one named channel) written into `pipeline_info.json`, or keep refusing";
   the recommendation is keep refusing.

**Tests.** New `tests/test_zstack_planar_colour.py`, fast lane, no app. Every fixture states its photometric (the
file runs under the filter it introduces). The colour fixture's planes are chosen so that each wrong reading gives a
different number: red 7, green 500, blue 90 inside the cell; background 0.

- `test_an_ambiguous_tiff_write_fails_the_suite`: calls `tifffile.imwrite(io.BytesIO(), np.zeros((3, 8, 8),
  np.uint16))` inside `try`/`except DeprecationWarning` and asserts the warning was raised as an error, with the
  message `"pyproject.toml's filterwarnings no longer turns tifffile's planar-RGB default into an error"`. Written
  with an explicit `assert raised, ...` rather than `pytest.raises`, so that the failure is an `AssertionError`. The
  docstring says what to do if a later tifffile stops warning because it now writes such arrays as pages: replace
  this test by one asserting `len(TiffFile(...).pages) == 3` for the default write.
- `test_auto_threshold_refuses_a_planar_colour_page`: `_sample_one_well` (the same call shape as
  `tests/test_zstack_auto_threshold_planes.py::_sample`) on a 2-D labels member and the colour `_tophat` member above,
  written with `photometric="rgb", planarconfig="separate"`. Asserts `per_channel["cy5"] == []`,
  `attempted["cy5"] == 1` and `decode_failed["cy5"] == 1`. Today: `[7.0, 0.0]` and `0` — the red plane.
- `test_auto_threshold_reads_a_grey_planar_page_as_its_grey_plane`: the same with all three planes 40 in the cell;
  `per_channel["cy5"] == [40.0, 0.0]`, `decode_failed["cy5"] == 0`. Rejects "refuse every `SYX` page".
- `test_auto_threshold_still_reads_plane_one_of_a_three_plane_stack`: a minisblack three-page `_tophat` member whose
  cell holds 10, 50, 90 by page; `per_channel["cy5"] == [10.0, 0.0]`. Rejects "treat every `(3, H, W)` read through
  the axes as colour" (which would refuse it, since its planes differ). The three tests together are the right and
  wrong answers of H1's rule on the one shape that cannot be told apart without the axes.
- `test_no_reader_measures_the_red_plane[reader]`, parametrised over the readers the run and Review use for one
  frame: `pipeline.io.load_2d_gray_with_ceiling` (raises `ColourImageError`), `pipeline.empty_well._load_image_source`
  on a `(zip, member)` pair (returns `None`), `review.data.auto_threshold._open_image_at` on an `ImgRef` to a disk file
  (returns `None`), and the auto-threshold helper (raises `ColourImageError`). Each asserts its refusal value, and —
  where it returns an array for the grey variant of the fixture — that the array equals the grey plane. This pins
  H1's half beside H8's, so a later reader change that loses the axes on any one of them is caught in one place.
- In `tests/test_tracking_bundle.py`, new
  `test_a_three_timepoint_field_is_written_as_three_pages`: `_mini(tmp_path, ["T1", "T2", "T3"], ["T1", "T2", "T3"])`
  and `_mini_write(...)` (the file's own helpers, 473–513), then for both `labels.tif` and `nuclear.tif`:
  `len(tifffile.TiffFile(path).pages) == 3` and `"S" not in TiffFile(path).series[0].axes`. Three is the depth that
  fails; the file's other tests use 6, 11 and 12 timepoints, which tifffile writes as pages anyway. (With the filter
  in place this test also errors at the write; the explicit page assertion is what makes it fail for the stated
  reason once the filter is gone.)

**Wrong implementation.** (a) Passing `axes` only for the `_tophat` read and leaving the labels read on the shape
rule: the labels member here is 2-D, so add one parametrised case in which the *labels* member is the three-page
minisblack stack of `tests/test_zstack_auto_threshold_planes.py::test_a_stacked_label_member_is_sampled_at_plane_one` — both readers must go
through the helper. (b) Catching `ColourImageError` in the helper and returning the first plane "to keep the pass
going": `test_auto_threshold_refuses_a_planar_colour_page` reads `[7.0, 0.0]`. (c) Adding `photometric="minisblack"`
to `bundle_compute`'s labels write only: the bundle test checks both files. (d) A filter entry placed *before* the
`ignore::DeprecationWarning` line, or with a message that does not match from the start: the liveness test fails.

**Break it.** Two edits, each undone after.
1. Restore `fluor_arr = first_2d_plane(imread(io.BytesIO(fluor_zf.read(fluor_name))), fluor_name)` (no `axes`) in
   `_sample_one_well`. `test_auto_threshold_refuses_a_planar_colour_page` must fail with `AssertionError: assert
   [7.0, 0.0] == []`.
2. Delete the new `filterwarnings` entry from `pyproject.toml`. `test_an_ambiguous_tiff_write_fails_the_suite` must
   fail with the `AssertionError` message above, and `test_a_three_timepoint_field_is_written_as_three_pages` must
   still pass (the bundle fix stands on its own); then also remove `photometric="minisblack"` from `bundle_compute`'s
   labels write and that test must fail with `assert 1 == 3`.

**Run.** Because this row changes `pyproject.toml`'s `[tool.pytest]`, `scripts/lane_needed.py` answers ALL for every
lane and CI will run every lane whole on the pull request. The implementer does not run a whole lane (§10.0): it runs,
with `ALLWELL_TEST_WORKERS=1`, every test file that writes a TIFF, in chunks of about ten through `scripts/test.sh`:
`grep -rlE 'imwrite\(|TiffWriter' tests | sort` (64 files at `11f59e7`, plus the new file), adding `-m ""` for the
full-app files among them (`tests/test_phone_layout_app.py`) one or two at a time, and every file
`python scripts/lane_needed.py fast` names for `review/features/tracking/bundle_compute.py` and
`pipeline/auto_threshold.py`. Each failure the filter raises is fixed per Change 4 and named in the report. Then the
guard family and `ruff check .`. **The orchestrator runs the fast lane and the three gated lanes whole on the
integration branch after merging H8**, before the next round branches, since a fixture that writes an ambiguous
stack in a file that never calls `imwrite` by that name (a helper in another module) is found only that way.

**Docs.** ARCHITECTURE.md: the `first_2d_plane` paragraph of §6.7 (about line 23808 at `11f59e7`; H1 rewrites it)
gains one sentence: the auto-threshold pass reads the series axes too, so a planar colour pair is a counted decode
failure. The testing chapter (§10.4, where the harness rules are) gains a short paragraph on the `filterwarnings`
entry: what tifffile does with a 3- or 4-plane array, why a stack writer passes `photometric='minisblack'`, and that a
pipeline run in a subprocess is outside the check. The tracking bundle's row states that its two TIFFs are
`TYX` minisblack pages. README_WellViewer.md: none — an auto-threshold pair that is skipped is already reported by the
pass's own warning, and the bundle files look the same to Motile Tracker; say so in the pull request.

**Review.** That `_read_one_plane` passes `series.axes`, not `pages[0].axes` (a page has no Z axis), and does not cast.
That the `filterwarnings` entry comes after the ignores and that the liveness test was seen failing with it removed.
That every fixture edit states what the array is (a stack gets `minisblack`, a colour fixture `rgb`), and none was
silenced by wrapping the write in `warnings.catch_warnings()`. That no change was made to `pipeline/io.py`'s rule
(H1's) or to `pipeline/zstack.py` (S1's).

**Files.** `pipeline/auto_threshold.py`, `review/features/tracking/bundle_compute.py`, `pyproject.toml`, new
`tests/test_zstack_planar_colour.py`, `tests/test_tracking_bundle.py`, `_Docs/Markdowns/ARCHITECTURE.md`; and any
of these test files only if the filter names a write in it: `tests/test_tracking_return.py`,
`tests/test_tracking_return_notice.py`, `tests/test_tracking_roundtrip_session.py`,
`tests/test_tracking_launcher_window.py`, `tests/fixtures/tracked_dataset.py`, `tests/_track_well_fixture.py`, plus
any other file under `tests/` the run names, which the implementer reports so the orchestrator can check it against
the rows running beside H8. (The row's `pipeline/io.py` and `pipeline/zstack.py` are not edited: the first is H1's,
the second S1's.)

#### P12 — An incremental run never adds to a well measured with other settings: refused, locally and on a remote host

**Depends on:** nothing. **Must land before P1 and P6**, whose Z-only incremental refusals it replaces (§8a Q49; the
amendments to both specifications are listed at the end of this one). No overlap with H8.

**Reproduce first.**

1. *The mix, local.* `process_microscopy.py::process_well_zip_task` (1953–2150). In the incremental branch
   (2046–2075), `well_settings_allow_reuse(prior, well_label, settings_key)` declining sets `prior = None` and logs
   "the recorded settings differ from this run's; recomputing every FOV-group" (2052–2056); the done-set is then
   empty, every group is computed under the new settings, and the incremental write (2094–2104) hands the rows to
   `merge_well_records` → `pipeline/io.py::merge_records_into_gz_csv` (858–970), in which an existing row wins on
   `(well, fov, timepoint, nucleus_id)`, and the images to `merge_images_into_zip` (1430–1470), in which an existing
   member wins. Then `record_well_settings` (2132) stamps the well with the **new** digest. Result: every group already
   present keeps its old numbers and old images, only new groups and nuclei with new ids carry the new ones, and the
   record says the whole well was measured the new way. Reproduce before changing anything with a scratch script on
   `tests/test_only_wells_run.py`'s harness (`stubbed_segmenter`, `_plate`, `_run_main` with `failing=`): run one with
   C01's F002 and F003 failing and the `_quantify` stub returning `area` 100; run two with `--incremental
   --min_nucleus_area_px 50` and the stub returning `area` 200; print C01's CSV — F001 at 100, F002 and F003 at 200 —
   and `.aw_settings/C01.json`'s digest, which is run two's.
2. *The sidecar is rewritten before any well.* `main` writes `pipeline_info.json` at 2687 (`write_pipeline_info`,
   2523–2581), with `execution_options=vars(args)` (2704), long before `settings_key` is computed (2904) and the wells
   are submitted (2906). So a refusal must come **before 2687**, or a refused run leaves a sidecar describing
   settings that produced nothing in the folder — the defect `util/settings_digest.py`'s docstring (lines 1–17)
   records as the reason the settings record exists. Between 2687 and 2904 no keyed option changes (the only `args`
   mutation there is `prepare_nanowell_run` adding to `force_wells`, which is not keyed, and only when the run is
   neither forced nor incremental — `pipeline/nanowell_task.py:1217`); the implementer confirms that with the test
   named below rather than trusting this reading.
3. *What differs can be named.* The record per well (`pipeline/settings_record.py`, `.aw_settings/<WELL>.json`) holds
   a digest only. The sidecar's `execution_options` holds the previous run's whole namespace, and is still on disk at
   the refusal point. `settings_digest`'s payload (`_digest`, 448–486) is the normalisation to compare with: the same
   key roster, the nanowell and Cellpose skips, `_CANONICAL`, the carried-blank rule, `json.dumps(default=str)`.
4. *The remote path.* The runner strips `--incremental` before the host sees it (`services/remote_runner.py:1090`),
   and the client's split takes a well's done groups "whatever settings it was made under"
   (`services/remote_staging.py:648–661 _done_here`, `settings_key=None`). The fetch merges the host's rows into the
   local CSV (`services/remote_fetch.py:1055–1068` via `merge_fetched_csv_dir`) and its images with
   `_materialize_incremental` (1219–1257), old members winning, and then pulls the host's settings marker over the
   local one (`_pull_settings_marker`, 1259–1287). So a remote incremental run under changed settings mixes exactly as
   a local one does, with no check on either side. The two existing remote incremental refusals,
   `refuse_remote_nanowell_incremental` and `refuse_remote_tracked_incremental`
   (`services/remote_run_state.py:66–90`), are called at `services/pipeline_runner.py:2575–2576`, after
   `_recover_remote_outputs` (2572) and before anything is staged.
5. *A remote run can become incremental without being asked.* `PipelineRunner._recover_remote_outputs` (2461–2510)
   returns `True` — "stage incrementally" — when it pulled wells an earlier attempt of the same run finished on the
   host, whatever the user chose. Then `_finished_here` is not consulted (2582), every local well's done groups are
   left out of the upload by `_done_here`, and a well still holding an older configuration's output is either not
   sent at all (kept, under a sidecar that names the new settings) or has only its missing groups measured and merged.
   This half is a **decision** (below), not built until answered.
6. *Nanowell mode.* `pipeline/nanowell_task.py::_prior_state` (around 530–570) returns `None` when the well's record
   does not match (`well_settings_allow_reuse`, 540–544), so an incremental nanowell run under changed settings
   recomputes every timepoint and keeps none of the old rows: by reading, it does not mix. §8a Q49 says "refusing it
   for every setting", so this specification refuses it too; whether nanowell runs are exempt is put to the user
   (decision 2 below). Remote nanowell incremental runs are already refused outright.

**Change.**

1. `util/settings_digest.py`: factor `_digest`'s loop into `_payload(opts, keys, *, skip_nanowell_outside_mode,
   skip_cellpose_outside_method, as_spelled=False) -> dict[str, str]` and make `_digest` hash that payload (byte-for-byte
   the same digests: `tests/test_a_half_finished_well_resumes_across_builds.py` pins earlier ones). New public
   `settings_difference(recorded_opts, current_opts) -> list[str]`: the sorted `KEYED_ON` keys whose `_payload` entry
   differs between the two (present in one and absent from the other counts), with the same skips `settings_digest`
   uses. Its contract, stated in the docstring and tested: `settings_difference(a, b) == []` exactly when
   `settings_digest(a) == settings_digest(b)`.
2. `pipeline/settings_record.py` (stays stdlib plus `util/` at module scope, so the client can import it):
   - `MIXED_INCREMENTAL_REFUSAL`, a format string (wording proposed; the orchestrator puts it to the user with the
     decisions below, §6 wording discipline):
     `"Fill in what's missing cannot add to {wells}: {it_they} measured with other settings, and the rows this run
     adds would sit beside rows measured the earlier way. {what} Name {it_them} under Force these wells
     (--force_wells) to measure {it_them} again in full, or choose Redo it under If a well already has output
     (--force)."` with `{what}` either `"What differs: --min_nucleus_area_px, --stardist_prob_thresh."` (flag
     spelling, `--` plus the `KEYED_ON` key) or `"This folder does not record what they were measured with."`
     `{wells}` lists up to twelve wells and then `"and N more"`, as `services/pipeline_runner.py:2350` does.
   - `mixed_incremental_wells(prior_dir, output_dir, wells, current_key, *, csv_prefix, also_accepted: str = "") ->
     list[str]`: the wells, in the order given, that have prior output — a per-well CSV in *prior_dir* or *output_dir*
     (`util.csv_gz.existing_csv`, either spelling) or a `<well>_out.zip` in *output_dir* — and a recorded digest, in
     *prior_dir* or in *output_dir* when they differ, that `settings_match` rejects against *current_key* and, when
     given, against *also_accepted*. A well with no record is accepted (the grandfathering of `settings_match`,
     unchanged and stated). A well with a record and no output is not listed: there is nothing to mix with.
     `also_accepted` is the seam P1 uses for the page-0 key (amendment below); P12 passes nothing.
   - `mixed_incremental_refusal(wells, *, prior_opts: dict | None, current_opts: dict, recorded: set[str]) -> str`:
     the sentence. `{what}` names `settings_difference(prior_opts, current_opts)` only when *prior_opts* is a dict
     whose `settings_key_for` accepts every digest in *recorded* (the listed wells' recorded digests) — i.e. the
     sidecar describes the run that measured them; otherwise the "does not record" clause. Never a guess.
   - `refuse_mixed_incremental(args, input_dir: Path, output_dir: Path, error) -> None`: does nothing unless
     `args.incremental` and not `args.force`. Computes `settings_key_for(vars(args))`; the run's wells from
     `pipeline.input_layout.find_well_zips(input_dir)`, scoped by `args.only_wells` (canonical labels) and less
     `pipeline.well_skip._canonical_force_wells(args.force_wells)` (forced wells are measured whole, which is the
     remedy, so they are never refused; import lazily — `well_skip` imports this module inside a function);
     `prior_dir = args.incremental_prior_dir or output_dir`; reads `execution_options` from `output_dir /
     "pipeline_info.json"` (any read failure → `None`); and on a non-empty `mixed_incremental_wells` calls
     `error(mixed_incremental_refusal(...))`. `error` is `parser.error`, so the run exits 2 with the sentence on
     stderr, as every other refusal in `main` does.
3. `process_microscopy.py`: **one line**, the call `refuse_mixed_incremental(args, input_dir, output_dir,
   parser.error)` placed immediately before the `carry = bool(args.incremental or args.only_wells)` line (2680), i.e.
   after `nanowell_options_from_args` / `tracking_options_from_args` (which normalise the namespace the key is taken
   from) and before the sidecar is written. Add `refuse_mixed_incremental` to the existing `from
   pipeline.settings_record import (...)` block on an existing line (178–181). **The file is at 3,004 lines against
   `PROCESS_MICROSCOPY_BUDGET = 3005`** (`tests/test_monolith_budgets.py:124`): this row may add one line and no
   more. The per-well branch at 2052–2056 is left as it is: after the refusal it is reached only by a well with no
   prior output, for which "recompute every group" is right.
4. `services/remote_finished_wells.py`: rename `_key_either_way` (168–178) to `settings_key_either_way` (public: the
   client's refusal needs exactly the key `finished_here` uses, host extras and the `--no_auto_threshold` aliasing
   included) and update its one caller (109) and the module docstring's mention (14).
5. `services/remote_run_state.py`: `refuse_remote_mixed_incremental(argv, input_dir: Path, output_dir: Path, *,
   extras=()) -> None`, raising `ValueError` with the same sentence (built by `mixed_incremental_refusal`) when
   `--incremental` is in *argv* without `--force`, from `settings_key_either_way([*flags, *extras])` (an empty key →
   no refusal, read as "cannot tell", and logged by the caller), the argv parsed with
   `pipeline.cli_args.build_parser().parse_known_args` for `only_wells`, `force_wells`, `csv_prefix` and the current
   options. Pipeline imports go inside the function (this module is imported widely and keeps no imaging import).
6. `services/pipeline_runner.py`: call it beside the two refusals at 2575–2576, with `extras` computed as
   `_finished_here` computes them (2340–2341; factor the two lines into a small method both use). It raises
   `ValueError` the way the two beside it do, so the run ends with the sentence through the same path.
7. `analyze/advanced_controls.py::EXISTING_OUTPUT_TIP` (115–121): the *Fill in what's missing* bullet gains "A well
   measured with other settings is refused; name it under Force these wells to measure it again." (wording put to
   the user with the sentence).

**Decisions to put to the user before the row is assigned** (CLAUDE.md §7.11 #2; recommendation marked):

1. *A remote run made incremental by recovery* (Reproduce 5). (a) Refuse it too, with its own sentence: "This run is
   finishing one that stopped, and adds to the plate rather than replacing it; wells A01, B02 here were measured with
   other settings…", same remedies. (b) Send those wells whole and have the fetch replace them rather than merge
   (touches `services/remote_staging.py` and `services/remote_fetch.py`; a row of its own). (c) Leave it.
   **Recommended (a) now**, (b) as a later row if the refusal proves to come up. Built only as answered; under (a)
   the call in point 6 passes `incremental=True` when `_recover_remote_outputs` returned `True` without the user's
   `--incremental`, and the sentence variant is a second constant.
2. *Nanowell runs* (Reproduce 6). (a) Refuse them as every other run (Q49's words). (b) Exempt them, because their
   incremental path already re-measures every timepoint of such a well and keeps none of its rows. **Recommended
   (b)**, conditional on a test that shows it (below); this specification is written for (a) and changes by one
   condition under (b).
3. The wording of `MIXED_INCREMENTAL_REFUSAL` and of the tooltip line.

**Tests.** Two new files.

`tests/test_zstack_incremental_refusal.py` (fast lane; built on `tests/test_only_wells_run.py`'s harness — import
`stubbed_segmenter`, `_plate`, `_run_main`; the segmenter is stubbed so no StarDist is needed, unlike
`tests/test_incremental_e2e.py`, which skips in CI):

- `test_settings_difference_names_each_keyed_option_alone[key]`, over `KEYED_ON` with
  `tests/test_reuse_is_keyed_on_the_settings.py`'s `BASE` and `OTHER` (46–128): changing `key` alone gives `[key]`,
  and `BASE` against itself gives `[]`. A nanowell key outside nanowell mode and a Cellpose key outside a Cellpose
  method give `[]`, as the digest does.
- `test_settings_difference_is_empty_exactly_when_the_digest_matches`: over the same mutations, pairwise.
- `test_an_incremental_run_under_other_settings_is_refused_and_writes_nothing`: run one with C01's F002 and F003
  failing; run two `--incremental --min_nucleus_area_px 50` with `check=False`, expecting `SystemExit` code 2. Then:
  every file under `out/` has the bytes it had after run one — the two CSVs, both `_out.zip`, `.aw_settings/*`,
  **and `pipeline_info.json`** (a refusal after the sidecar write fails here); and `ran` is empty. The stderr
  (`capsys`) holds the sentence with `C01`, `B02` and `--min_nucleus_area_px`. The fixture has a partial well (C01)
  so a wrong rule that refuses only "complete" wells, and the merge it would allow, are both visible.
- `test_the_same_settings_fill_in_as_before`: run two `--incremental` with run one's settings: exit 0, C01's CSV gains
  F002 and F003, B02 is untouched. Rejects "refuse every incremental run".
- `test_toggling_auto_threshold_alone_is_not_refused`: run one with `--no_auto_threshold`, run two `--incremental`
  without it (the harness passes `--no_auto_threshold`; the test removes it): runs. Rejects a comparison on the
  primary digest alone, which would refuse it (`settings_key_for` carries the toggled digest as an alias).
- `test_a_forced_well_is_measured_and_the_others_are_refused_only_if_they_differ`: run two `--incremental
  --min_nucleus_area_px 50 --force_wells C01 B02`: runs, and C01's CSV holds only rows of run two (the stub's area
  200 on every row). Then a run with `--force_wells C01` alone is refused naming only B02.
- `test_a_well_outside_only_wells_is_not_refused`: run two `--incremental --only_wells C01 --force_wells C01
  --min_nucleus_area_px 50`: runs; B02's files unchanged.
- `test_a_well_with_no_record_is_grandfathered`: delete `.aw_settings/C01.json` and B02's before run two: runs
  (pins today's documented rule, so the refusal does not silently tighten it).
- `test_the_well_record_decides_not_the_sidecar`: (i) rewrite `pipeline_info.json`'s `execution_options` to claim run
  two's settings while the wells' records stay run one's → still refused, with the "does not record" clause (the
  sidecar no longer describes them); (ii) rewrite it to claim other settings while the records match run two's → not
  refused. Rejects deciding "differs" from the sidecar.
- `test_the_refusal_key_is_the_run_key[argv]`: for a default argv, a label-free argv (`cellpose_labelfree` with a
  phase token), a nanowell argv and an empty-well argv, the key `refuse_mixed_incremental` computes equals the
  `settings_key` `main` passes to `process_well_zips` (captured by the harness's `_serial`). This is the check of
  Reproduce 2's claim that no keyed option moves between the two points.
- `test_the_tooltip_says_a_well_under_other_settings_is_refused`: the exact sentence in `EXISTING_OUTPUT_TIP`.
- Under decision 2 (b) only: `test_a_nanowell_incremental_run_under_other_settings_replaces_every_timepoint`, on
  `tests/test_nanowell_cli.py`'s harness, asserting no row of the first run survives; it goes in the
  `nanowell-features` roster (`tests/_lanes.py`). Without that test passing, (b) is not built.

`tests/test_zstack_incremental_refusal_remote.py` (remote lane: add it to `tests/_lanes.py`'s remote roster; built on
`tests/test_a_remote_rerun_skips_finished_wells.py`'s `_plate`, `_opts`, `_record`, `_run`, which drive the real
`PipelineRunner._run_pipeline_remote` and real staging with the host stubbed, under `offline_transport`):

- `test_an_incremental_remote_run_under_other_settings_is_refused_before_staging`: `_record` A01 and B02 under
  `_opts()`; `_run` with `_opts(incremental=True, min_nucleus_area_px=50)`: nothing sent (`sent == []`), the log
  lines hold the sentence naming A01 and B02 and `--min_nucleus_area_px`, and `stage_local_zips` was never called
  (patch it to record).
- `test_an_incremental_remote_run_under_the_same_settings_is_not_refused`: same records, `_opts(incremental=True)`:
  staging is reached.
- `test_the_client_s_key_matches_the_host_s_record`: records made with `host_extras` (the runner's
  `_host_argv_extras` for the run's output filter) are accepted by an incremental run with the same options. Rejects
  a client key computed without the extras.

**Wrong implementation.** (a) Refusing inside `process_well_zip_task` per well: the sidecar is already rewritten and
the other wells already filled in — the "writes nothing" test fails on `pipeline_info.json` and on `ran`. (b) Calling
the refusal after `write_pipeline_info`: the same test, on `pipeline_info.json`. (c) Comparing primary digests only:
the auto-threshold toggle test. (d) Deciding from the sidecar's options rather than the wells' records: the
record-decides test. (e) Refusing forced wells: the forced-well test. (f) On the client, reading the host's (empty)
output instead of the local folder, or forgetting the extras: the two remote tests.

**Break it.** (1) Delete the `refuse_mixed_incremental(...)` line in `process_microscopy.main`:
`test_an_incremental_run_under_other_settings_is_refused_and_writes_nothing` must fail with `AssertionError` that the
run exited 0 (the harness's own `assert not exc.code` turned around: the test asserts the code is 2), and, with the
exit assertion skipped, that C01's CSV changed. (2) Delete the call in `pipeline_runner.py`:
`test_an_incremental_remote_run_under_other_settings_is_refused_before_staging` must fail because staging was reached.

**Run.** `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_incremental_refusal.py
tests/test_reuse_is_keyed_on_the_settings.py tests/test_reuse_is_keyed_completely.py
tests/test_a_half_finished_well_resumes_across_builds.py tests/test_only_wells_run.py tests/test_incremental_e2e.py
tests/test_every_well_marker_reaches_the_plate.py tests/test_monolith_budgets.py`; then `python scripts/lane_needed.py
remote` and `ALLWELL_TEST_WORKERS=1 scripts/test.sh --remote` (it selects what `services/remote_run_state.py`,
`services/remote_finished_wells.py` and `services/pipeline_runner.py` reach, including the new file once rostered);
`python scripts/lane_needed.py nanowell-features` and run what it names; the guard family; `ruff check .`.

**Docs.** ARCHITECTURE.md, the `settings_record.py` + `util/settings_digest.py` row (about line 18790): an incremental
run refuses, before it writes anything, when a well in its scope has output recorded under other settings; where the
check sits in `main` and why it must precede the sidecar write; `settings_difference` and its contract with the
digest; the client's refusal beside the two existing remote ones; that a forced well and a well with no record are
never refused. The remote chapter's list of incremental refusals gains this one. README_WellViewer.md, under *If a
well already has output*: *Fill in what's missing* refuses a well measured with other settings, names what differs,
and points at *Force these wells* and *Redo it*; the same on a remote host.

**Review.** That nothing is written before the refusal (the sidecar test). That the key is the one `main` passes to
the wells (the parametrised test). That `process_microscopy.py` is within its budget without the budget being raised.
That `settings_difference` and `settings_digest` cannot disagree (one `_payload`). That the strings are the approved
ones and no string says "Force" alone where the control is *Force these wells* or *Redo it*. That the decisions'
answers are recorded in §8a, with the date, before the code.

**Files.** `util/settings_digest.py`, `pipeline/settings_record.py`, `process_microscopy.py` (one line),
`services/remote_finished_wells.py`, `services/remote_run_state.py`, `services/pipeline_runner.py`,
`analyze/advanced_controls.py`, new `tests/test_zstack_incremental_refusal.py`, new
`tests/test_zstack_incremental_refusal_remote.py`, `tests/_lanes.py`, `tests/test_every_well_marker_reaches_the_plate.py`
(only if a `Well …` string is added or removed), `_Docs/Markdowns/ARCHITECTURE.md`,
`_Docs/Markdowns/README_WellViewer.md`; under decision 2 (b) also `tests/test_zstack_incremental_refusal_nanowell.py`
or a case in an existing nanowell-features file. Not edited, despite the row: `pipeline/io.py` (the merge is
correct for what it is asked; the defect is in asking) and `analyze/preflight.py` (a pre-flight line computed when
the folder settles goes stale when the form's settings change afterwards, which is the §7.10 #2 shape; the refusal at
Run is computed from the argv actually sent, and P9 owns the pre-flight's settings-change sentence).

**Amendments this row makes to other specifications** (the orchestrator applies them when P12 is merged):

- **P1.** *Reproduce first* point 4 is answered by P12. In *Change*, the bullet "The incremental refusal" of point 6
  and `z_conflict` of point 4 go: the Z keys join `KEYED_ON` (P1's point 3), so P12's refusal covers a changed Z
  handling on its own. What P1 keeps is the one Z-specific rule: an incremental run from a page-0 record onto an
  input with **no** stacks is not refused, so P1 passes `also_accepted=page0_settings_key(vars(args))` into
  `mixed_incremental_wells` (through `refuse_mixed_incremental`, which gains the keyword) when `page_count` on the
  first image member of the first well is 1. P1's tests `test_an_incremental_run_with_another_handling_refuses` and
  `test_an_incremental_run_from_page0_on_a_stack_refuses` stay as cases of P12's refusal (their sentence is P12's);
  `test_an_incremental_run_from_page0_on_single_pages_runs` is the test of the `also_accepted` seam. P1's own
  placement ("before any well is submitted") must be P12's — before `write_pipeline_info` — because the sidecar
  rewrite at 2687 drops the `z` block P1 would read. P1 must also extract from `process_microscopy.py` before adding
  to it: after P12 the file is at its budget.
- **P6.** *Reproduce first* point 5 and *Change* point 2 (`refuse_remote_z_incremental`) go: P12's client refusal
  covers a changed Z handling once the Z flags are keyed. P6's tests `test_an_incremental_remote_run_with_another_
  handling_is_refused` and `..._with_the_same_handling_is_not` become cases in
  `tests/test_zstack_incremental_refusal_remote.py`'s style, using P12's sentence. P6's **Files** line loses
  `services/remote_run_state.py` and `services/pipeline_runner.py` unless something else in P6 needs them.

## Names this section needs that §10.1 does not rule

- `tests/test_zstack_planar_colour.py` (H8): the row's test file, named by §10.1's `tests/test_zstack_*.py` rule.
- The `pyproject.toml` `filterwarnings` entry `"error:.*are stored as RGB with separate component planes:DeprecationWarning"`
  (H8): a harness setting, not a code name; recorded because every later row that writes a stack in a test lives
  under it.
- `pipeline.auto_threshold._read_one_plane(raw, name)` (H8): private; listed only because H7 is to replace it with
  `pipeline.zstack.read_plane`.
- `util.settings_digest.settings_difference(recorded_opts, current_opts) -> list[str]` and the private
  `_payload(...)` it shares with `_digest` (P12): the one way to say what differs between two configurations, beside
  the one way to digest them.
- `pipeline.settings_record.MIXED_INCREMENTAL_REFUSAL`, `mixed_incremental_wells(...)`,
  `mixed_incremental_refusal(...)`, `refuse_mixed_incremental(args, input_dir, output_dir, error)` (P12): the
  refusal's sentence, its well list, its sentence builder, and the one-line entry `main` calls. In
  `pipeline/settings_record.py` because it already answers "may this well's output stand for this run".
- `services.remote_run_state.refuse_remote_mixed_incremental(argv, input_dir, output_dir, *, extras=())` (P12),
  beside the two existing `refuse_remote_*_incremental`.
- `services.remote_finished_wells.settings_key_either_way` (P12): the public name for today's private
  `_key_either_way`.
- `tests/test_zstack_incremental_refusal.py` and `tests/test_zstack_incremental_refusal_remote.py` (P12). P12 is not a
  Z feature, but it is a row of this tracker, and §10.1 names every new test file of this work `test_zstack_*`.

## Contradictions with §7 or §8 found while reading the code

- **H1 is not merged at `11f59e7`.** Its State cell reads `in progress`; its code is on `zstack/h1` (`59ec9e4`), and
  `pipeline/io.py` at `11f59e7` has no `colour_or_stack` and no `axes` keyword. H8 depends on it.
- **H8, "measured today at its red plane".** True at `11f59e7` for the run's own loader; **after H1 it is not**: the
  loader then refuses a planar colour page (or reads a grey one as grey). It stays true for
  `pipeline/auto_threshold.py::_sample_one_well`, which calls `first_2d_plane` without `axes` (reproduced: red 7
  sampled, green 500 ignored, nothing counted). The nanowell input tile readers (`pipeline/nanowell_task.py:327
  _read_tif`, `pipeline/nanowell_tiles.py:205 read_native`) do not take the red plane; they pass the whole
  `(3, H, W)` array on, which H7 reroutes.
- **H8's Files (`pipeline/io.py`, `pipeline/zstack.py`).** Neither needs this row: the reading rule in `pipeline/io.py`
  is H1's and done there; `pipeline/zstack.py` does not exist, and S1's specification already writes
  `photometric='minisblack'` and pins it. H8 instead edits `pipeline/auto_threshold.py`,
  `review/features/tracking/bundle_compute.py` and `pyproject.toml`.
- **An app writer the row misses:** `review/features/tracking/bundle_compute.py:341–342` writes the tracking bundle's
  `TYX` stacks with no `photometric`, so a field of a three- or four-timepoint well is stored as one planar-RGB page.
- **§10 preamble (about line 1708):** "`first_2d_plane` moves a leading axis of 3 or 4 to the end". At `11f59e7` it
  does not; it takes index 0 of a `(3, H, W)` array. Same outcome (the red plane), different mechanism.
- **H7's table** calls `review/features/nanowell/full_montage_compute.py::_tile_shape` (140–141) "fine" because it
  reads the header only. It reads `tif.pages[0].shape`, which for a planar-RGB page is `(3, H, W)`, so it returns
  `(3, H)`; `pipeline/nanowell_task.py:374` (`tif.pages[0].shape[:2]`, the tile sizes of a well with no acquisition
  record) does the same. Both should read `page.imagelength, page.imagewidth` (or the series axes). H7 should take
  both, and each of H7's per-site tests should add a planar-RGB case beside its three-page stack, now that H8's
  filter makes such a fixture state its photometric.
- **§10.0 says an implementer never runs a whole lane;** H8 changes `pyproject.toml`'s `[tool.pytest]`, which makes
  every lane run whole in CI. The orchestrator, not the implementer, runs the fast lane and the three gated lanes on
  the integration branch after merging H8.
- **P12's row text** is right about the mix (`pipeline/io.py` 858–970 is the merge) and about the host never seeing
  `--incremental` (`services/remote_runner.py:1090`). Its Files line lists `pipeline/io.py` and
  `analyze/preflight.py`, neither of which P12 needs to change (reasons in its Files line), and omits
  `util/settings_digest.py`, `pipeline/settings_record.py`, `services/remote_finished_wells.py` and
  `analyze/advanced_controls.py`, which it does.
- **A second remote route to the mix the row does not name:** a remote run the user did not make incremental is made
  incremental by `PipelineRunner._recover_remote_outputs` when it pulls wells an earlier attempt finished
  (`services/pipeline_runner.py:2461–2510`), and is then staged by `_done_here` with no settings key and fetched by
  merging. Put to the user as P12's decision 1.
- **Nanowell incremental runs do not mix** (by reading `pipeline/nanowell_task.py:540–544, 870–882`): a well whose
  record differs is re-measured at every timepoint and none of its rows is kept. §8a Q49's "for every setting" would
  refuse them anyway; put to the user as P12's decision 2.
- **P1's specification places its Z refusal "before any well is submitted", after `write_pipeline_info`** (which runs
  at `process_microscopy.py:2687`, before the wells), and reads the output's `z` block there. By then the sidecar has
  been rewritten without the `z` block, and a refused run has already replaced the plate's description. P12 moves the
  check before the sidecar write, and P1 inherits that placement.
- **`process_microscopy.py` is at 3,004 lines against a budget of 3,005** (`tests/test_monolith_budgets.py:124`).
  P12 takes the last line. P1's specification adds many lines to `main`, `process_well_zips` and
  `process_image_group` without saying what it extracts to stay within the budget; it must extract first.
- **P1 and P6 both specify a Z-only incremental refusal** (P1 `z_conflict`; P6 `refuse_remote_z_incremental`). §8a
  Q49 folds both into P12; the amendments above say what each keeps.
