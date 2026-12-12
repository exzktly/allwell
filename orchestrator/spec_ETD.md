### 10.11 Section E

Written against HEAD `cf93496` on `claude/kind-hypatia-zqnzam`; every file:line below is as of that commit. Names
follow §10.1 and the specifications of sections H/S (`spec_HS`), P, I, R, K and V: `pipeline.zstack.read_stack`,
`read_plane`, `page_count`, `reduce_stack`, `write_stack`, `ZSpec`; `pipeline.zstack.colour_or_stack` (H1, moved by
S1); `pipeline.io.load_2d_reduced` and `ReducedFrame` (P2); `pipeline/zstack_record.read_z_block` (P1/P3);
`pipeline.field_quality_record.FOCUS_PLANE_KEY` (P3); `util.acquisition_record.dataset_z` (I5);
`datasets/import_loose/import_loose_compute.stack_groups` (I7); `review/domain/z_view.ZView` (R1);
`tests/_page_datasets.image_plate(..., planes=)` and the `stacks` page dataset (R14); `tests/fixtures/tracked_dataset`
(K11). Where this section needs a name nobody rules, it proposes one and lists it at the end.

**A lane for the public data, used by every E row.** E1 creates it; E2, E3, E6 and E7 put their files in it. It is
designed to sit beside the three gated lanes of CLAUDE.md §2 and to behave like them in every respect except one
(the cache):

- **Roster** `tests/_lanes.py::PUBLIC_DATA_FILES` (dict file name → reason), **marker** `public_data` (registered in
  `pyproject.toml`'s `markers`, applied by `tests/conftest.py::pytest_collection_modifyitems` from the roster, as the
  other three are), **flag** `scripts/test.sh --public-data` (`MARK="public_data and not slow"`), **gate**
  `GATES["public-data"]` in `tests/_lanes.py`, so `scripts/lane_needed.py public-data` selects the reached files the
  same way it does for `remote`. The fast lane's `FAST` marker gains `and not public_data`.
- **What is in it.** Only the *short forms*: three timepoints of `Fluo-N3DH-CHO`, three of `tubhiswt-4D`. The full
  forms (92 and 43 timepoints) are marked `slow` as well, so the lane never runs them; they are run by hand,
  `scripts/test.sh tests/<file> -m ""`, a file at a time, before a stage closes.
- **The cache.** Downloads land in `ALLWELL_PUBLIC_DATA_DIR`, default `~/.cache/allwell-zstack-data` (the location
  `spec_HS` M5 already uses), outside the tree. A test asks for a dataset through `tests/_public_data.require(name)`;
  a dataset that is cached and verified is returned without touching the network; one that is not is fetched once;
  a fetch the network refuses **skips** the test with the reason (the host and the error), except when
  `ALLWELL_PUBLIC_DATA_REQUIRED=1`, which turns the skip into a failure. CI sets that variable, because a lane that
  skips silently in CI is a guard that reads as run and is not (CLAUDE.md §2, `requirements-dev.txt`'s Parquet note).
- **CI.** One job, `public-data`, written like the `features` job in `.github/workflows/ci.yml` (about line 225): it
  asks `python scripts/lane_needed.py public-data --base origin/<base>` on a pull request and runs only what is
  reached, or nothing; it runs whole on a push to `main` and under the `full-ci` label. Before the run it restores
  `actions/cache@v4` at `~/.cache/allwell-zstack-data` keyed on `hashFiles('scripts/fetch_public_data.py')` (the file
  that holds the URLs, sizes and hashes), so a cache hit fetches nothing and a miss fetches about 217 MB once per
  change to the manifest. `timeout-minutes: 20`. Its test step is `scripts/test.sh --public-data
  --junitxml=.pytest-report.xml || true` followed by `python scripts/junit_gate.py .pytest-report.xml`, as every other
  job. That is the "no 200 MB on every run" rule: a pull request that reaches no public-data test starts no
  download, and one that does reads the cache.
- **Why a gated lane and not `slow`.** `slow` means "never in CI" here, and a pipeline change that broke a real
  file's decode would then reach `main` unseen. The short forms take seconds of pipeline time each with the
  classical segmenter (below), so gating them on reach is the right cost.

**The segmenter every E run uses.** `--segmentation_method classical_threshold` (`pipeline/cli_args.py:96–110`), which
needs nothing beyond scipy and scikit-image (`tests/test_segmentation_e2e.py:18–23` says the same), so the E tests run
on the test stack. StarDist and Cellpose variants are separate tests that `importorskip` their stack, exactly as
`tests/test_pipeline_e2e.py:22–25` does, and are run where that stack exists.

#### E0 — A compressed TIF the app cannot decode: established on each install path, made loud, and decodable in the test stack

Must land first: nothing. Lands before H1, H2, H7 and P2 if possible, because it edits `pipeline/io.py`'s read line
(`load_2d_gray_with_ceiling`, line 154) that each of them moves; if one of them has landed, the edit moves with the
read (into `pipeline.zstack.read_plane` / `read_stack` once S1 exists) and the test below is unchanged.

**Reproduce first.**

1. In the test venv (`~/.allwell-test-venv`, tifffile 2023.9.26) `python -c "import imagecodecs"` raises
   `ModuleNotFoundError`, and `tifffile.imread` on an LZW file raises
   `ValueError: <COMPRESSION.LZW: 5> requires the 'imagecodecs' package` (reproduced on a 5-page LZW file; tifffile
   turns the codec lookup's `AttributeError`/`ImportError` into a `KeyError` and then that `ValueError`).
2. **The tracker's account of the GUI path is wrong.** §4a says "no line of `requirements.txt` begins with it".
   True, but `requirements.txt:168` is `-r requirements-remote.txt`, and `requirements-remote.txt:39` pins
   `imagecodecs==2023.9.18`; `requirements-remote-cellpose.txt:29` pins the same; the PyInstaller spec lists
   `imagecodecs` as a hidden import (`_Docs/_Installation/all_well.spec:455`) and bundles every compiled codec with
   `collect_all("imagecodecs")` (line 719), with a comment naming exactly the `lzw_decode` failure that bundling the
   shim alone produced. So the GUI install and the remote install have it; the built app has it by construction of
   the spec (read, not run: no macOS build here). Only the **test stack** lacks it:
   `tests/requirements-dev.txt:49` pins `tifffile==2023.9.26` and nothing else.
3. **What the app does without it, per surface** (run each in a subprocess with `sys.modules["imagecodecs"] = None`
   set before tifffile is imported, which is how a missing package looks to tifffile):
   - Pipeline: `pipeline/io.py:154` raises the `ValueError` above inside the image group; the run records it in
     `<output_dir>/errors/<well>_<fov>_pid<N>.txt` and the run log's PARTIAL warning. Not silent, but the sentence
     names an enum and a package, not what the user should do.
   - Review: `review/data/zip_members.py:318–410 open_imgref_as_array` catches everything at 408–410, logs
     `open_imgref_as_array failed for <name>: <exc>` at WARNING, and returns `None`; the frame then shows
     `missing_frame_note` (`review/data/frame_load.py:145`), which is **"(no image)"**. On screen, a frame that
     exists and could not be decoded is indistinguishable from a frame that does not exist (CLAUDE.md §7's rule).
   - Analyze's input scan reads names only and says nothing.
4. `tests/_standin_remote.py:615–618` writes an **empty stand-in** `imagecodecs.py` into the stand-in cluster's site
   directory, with the docstring "the harness env has no imagecodecs". Once the test stack has the real package, that
   stub shadows it inside the stand-in host. Its fixtures are uncompressed, so nothing breaks, but the stated reason
   becomes false.
5. `.claude/hooks/session-start.sh:68` skips the install whenever `import pytest, PySide6` succeeds, so a session
   whose venv was built before this row never gains a new pin. A pin added to `requirements-dev.txt` alone reaches
   CI and fresh containers, and not this one.

**Change.**

1. New Qt-free, standard-library-only module `pipeline/tiff_codecs.py`:
   - `class MissingCodecError(ValueError)` with attributes `codec` (e.g. `"LZW"`) and `name` (the image).
   - `missing_codec(exc: BaseException) -> str | None`: the codec name when *exc* is tifffile's "requires the
     'imagecodecs' package" error (match the pinned tifffile's message with one anchored regular expression,
     `<COMPRESSION\.(\w+): \d+> requires the 'imagecodecs' package`), else `None`. The pin makes the message stable;
     the subprocess test below fails if a tifffile upgrade changes it, which is the point.
   - `codec_error(exc, name) -> MissingCodecError | None`, whose message is exactly
     `"{name} is stored with {codec} compression, which needs the imagecodecs package, and it is not installed in this Python ({sys.executable}). Install the version requirements-remote.txt pins."`
   - It joins `services/remote_manifest.py::_REQUIRED_REMOTE_FILES` with a one-line reason (`tests/test_remote_manifest.py`
     requires every new `pipeline/` module there).
   It is a module of its own, not part of `pipeline/io.py`, because S1's `pipeline/zstack.py` must call it too and
   `pipeline/io.py` imports `pipeline/zstack.py` once H1/S1 land (a helper in `io` would be a cycle).
2. `pipeline/io.py:154`: the `imread` call is wrapped; a `ValueError` for which `codec_error` returns an error is
   re-raised as that `MissingCodecError` (`raise err from exc`). Nothing else in the function changes. **S1's
   `read_stack`/`read_plane`/`page_count` must apply the same wrapper** (named in the end list); when S1 has already
   landed, this row puts the wrapper there instead, at the one place tifffile decodes pixels.
3. `review/data/zip_members.py:408–410`: before the existing `logger.warning`, a `MissingCodecError` (or a
   `ValueError` that `codec_error` recognises) is logged at ERROR with the same sentence, **once per codec per
   process** (a module-level set), so a plate of 900 frames logs one line, not 900. The function still returns
   `None`; putting the sentence on the frame itself is R1's (its door returns a reason the caller shows; see the end
   list). This row does not change what the frame shows.
4. `tests/requirements-dev.txt`: `imagecodecs==2023.9.18` beside `tifffile==2023.9.26`, with a comment: the
   end-to-end tests read `Fluo-N3DH-CHO`, which is LZW-compressed, and the pin is the remote one so the test stack
   decodes exactly what a run decodes.
5. `.claude/hooks/session-start.sh:68`: the presence check becomes `import pytest, PySide6, imagecodecs`, so a venv
   built before the pin is rebuilt once. Its header comment's "NOT installed here" paragraph is unchanged
   (imagecodecs is not the ML stack).
6. `tests/_standin_remote.py:615–618`: write the stand-in only when `importlib.util.find_spec("imagecodecs") is
   None`, and say so in the docstring at 590–591. This is a remote-lane helper: `scripts/test.sh --remote` reaches it.
7. Record in this file's §4a (the orchestrator's edit, from the worker's report): the three install paths and what
   each has, with the line numbers above, replacing the sentence that `requirements.txt` lacks it.

**Tests.** New `tests/test_zstack_codecs.py` (fast lane, Qt-free):

- `test_every_install_path_pins_the_same_imagecodecs` — parse `requirements.txt` following `-r` includes,
  `requirements-remote.txt`, `requirements-remote-cellpose.txt` and `tests/requirements-dev.txt`; each resolves to
  `imagecodecs==2023.9.18` (assert the string, read from `requirements-remote.txt`, not a literal in the test); and
  `_Docs/_Installation/all_well.spec` contains `collect_all("imagecodecs")`.
- `test_the_test_stack_decodes_lzw` — write a 2-page `uint16` LZW TIF (`tifffile.imwrite(..., compression="lzw",
  photometric="minisblack")`) with page values 100 and 200 and read it through `pipeline.io.load_2d_gray_with_ceiling`
  (page 0 today, 100.0, ceiling 65535.0); after S1, through `pipeline.zstack.read_plane(src, 1)` too (200).
- `test_a_missing_codec_is_named_in_the_pipeline` — a subprocess (`sys.executable -I -c …` with
  `sys.modules["imagecodecs"] = None` before any import) calls `load_2d_gray_with_ceiling` on that file and prints
  the exception type and message; the test asserts `MissingCodecError` and the exact sentence with `LZW` and the
  file name.
- `test_review_logs_a_missing_codec_once` — the same subprocess shape calls `open_imgref_as_array` on two members
  of one LZW archive and captures the log: exactly one ERROR line carrying the sentence, and the return value `None`
  twice.
- `test_the_session_hook_rebuilds_a_venv_without_imagecodecs` — the hook's presence check line reads
  `import pytest, PySide6, imagecodecs` (a harness pin, asserted as the exact text, because the failure it prevents —
  a session that never installs the pin — is otherwise invisible).

**Wrong implementation.** (a) Catching every `ValueError` from `imread` and calling it a missing codec: the colour
refusal (`ColourImageError` is a `ValueError` raised later, but a malformed TIF raises `ValueError` from `imread`
too) would then be reported as a codec problem; the pipeline test must also feed a truncated TIF and assert the
original exception type survives (`test_a_broken_tif_is_not_called_a_codec_problem`). (b) Pinning imagecodecs in
`requirements-dev.txt` without touching the hook: every test passes in CI and in a fresh container, and this
container goes on lacking it; the hook test rejects it.

**Break it.** Remove the wrapper from `pipeline/io.py:154`. `test_a_missing_codec_is_named_in_the_pipeline` must fail
with an `AssertionError` showing `ValueError: <COMPRESSION.LZW: 5> requires the 'imagecodecs' package` where
`MissingCodecError` and the sentence were expected.

**Run.** Install the pin into the venv first (`pip install -r tests/requirements-dev.txt`); then
`ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_codecs.py tests/test_remote_manifest.py
tests/test_a_scan_worker_imports_no_pixels.py`; the guard family; `ruff check .`. `tests/requirements-dev.txt` and
the hook are harness files: every gated lane runs whole on this branch, so run `scripts/test.sh --remote` (the
stand-in edit is in it) and let CI run the nanowell lanes; do not run them locally in a worker (CLAUDE.md §6.1 #8).

**Docs.** ARCHITECTURE.md §10.6 (environment bootstrap): the test stack now includes imagecodecs and why, and the
hook's presence check. §6.2 (`process_microscopy.py`) or the image-reading paragraph beside §6.7: a TIF whose codec
is missing fails its group with `MissingCodecError`, and the sentence. §10.8 (the stand-in cluster): the stub is
written only when the package is absent. README_WellViewer.md §17-equivalent troubleshooting ("Troubleshooting" in
the manual, if it has one; else the Data section): what the sentence means and that the app's own installs include
the package.

**Review.** That the regular expression is anchored and matches the pinned tifffile's text exactly. That a
`ValueError` that is not the codec error passes through unchanged. That `pipeline/tiff_codecs.py` imports nothing
beyond the standard library (it must stay importable by the remote client). That the Review log line is once per
codec, not once per frame.

**Files.** new `pipeline/tiff_codecs.py`, `pipeline/io.py` (one call), `review/data/zip_members.py` (the `except`
clause), `services/remote_manifest.py`, `tests/requirements-dev.txt`, `.claude/hooks/session-start.sh`,
`tests/_standin_remote.py`, new `tests/test_zstack_codecs.py`, `_Docs/Markdowns/ARCHITECTURE.md`,
`_Docs/Markdowns/README_WellViewer.md`. (`requirements.txt` from the tracker's list needs no change.)

#### E1 — Fetch and verify the two public datasets; the public-data lane

Must land first: nothing (E0 is independent; the CHO pixels need E0 only for the tests of E2 that decode them).

**Reproduce first.** No test reaches the network today and none should by accident: `tests/conftest.py:751–820`
refuses real `ssh`/`rsync` binaries, and nothing reads a URL. Both datasets were downloaded by hand into the
scratchpad and their sizes and SHA-256 match §4a (`Fluo-N3DH-CHO.zip` 108,592,002 bytes, 796 entries under a top
folder `Fluo-N3DH-CHO/`: `01/` and `02/` with `t000.tif`–`t091.tif` each, `01_GT/SEG` 19 files, `02_GT/SEG` 24,
`0x_GT/TRA` 93 each (92 marker stacks and `man_track.txt`), `0x_ST/SEG` 92 each, and `0x_ERR_SEG` 92 each, which §4a
does not mention; `tubhiswt-4D.zip` 108,469,270 bytes, 87 entries under `tubhiswt-4D/`). Both hosts answered over the
session's HTTPS proxy on 2026-12-10. Read the existing gated-lane plumbing the new lane copies: `tests/_lanes.py:391`
`GATES`, `tests/conftest.py:1122` the roster hook, `scripts/test.sh:91–101` the marker switch,
`scripts/preflight.sh:106–126` `gated_lane`, `.github/workflows/ci.yml` the `features` job, and the harness checks
that enumerate the lanes by hand: `tests/test_the_fast_lane_stays_fast.py:416` `_ROSTER_MARKS`, `:526`, `:539`,
`:553`, `:563`.

**Change.**

1. New `scripts/fetch_public_data.py`, standard library only (it is under `PACKAGE_ROOTS`, so every guard reads it):
   - `PublicDataset` frozen dataclass `(name, url, filename, size, sha256)`; `DATASETS = {"cho": …, "tubhiswt": …}`
     with §4a's URLs, sizes and hashes.
   - `cache_dir() -> Path`: `ALLWELL_PUBLIC_DATA_DIR`, else `~/.cache/allwell-zstack-data`.
   - `class PublicDataUnavailable(Exception)` (the network refused, timed out, or the host answered non-200: the
     reason names the host and the error) and `class PublicDataCorrupt(Exception)` (size or hash differ: names both
     values; the partial or wrong file is deleted).
   - `fetch(name, *, timeout=60) -> Path`: when `<cache>/<filename>` exists with the right size and a stamp
     `<filename>.verified` holding `"<sha256> <size> <mtime_ns>"` that still matches, return it without hashing.
     Otherwise download to `<filename>.part` with `urllib.request` (which honours the proxy variables;
     `ssl.create_default_context()` honours `SSL_CERT_FILE`; verification is never disabled), check size, then
     SHA-256 while streaming, rename atomically, write the stamp. A corrupt result raises `PublicDataCorrupt`; it is
     never returned.
   - `main(argv)`: `python scripts/fetch_public_data.py [cho|tubhiswt|all] [--check]` prints one line per dataset
     (path, size, "verified" or the reason) and exits 0 / 1. `--check` downloads nothing.
   - No silent `except` (the guard reads `scripts/`); every caught exception becomes one of the two errors with its
     cause chained.
2. New `tests/_public_data.py` (test helper, not a test file):
   - loads the script with `importlib.util.spec_from_file_location`, as
     `tests/test_the_fast_lane_stays_fast.py:430 _lane_needed_module` loads `scripts/lane_needed.py`;
   - `require(name) -> Path`: calls `fetch`; on `PublicDataUnavailable` calls `pytest.skip(f"{name} not cached and
     the download failed: {reason}")`, or `pytest.fail` with the same text when `ALLWELL_PUBLIC_DATA_REQUIRED=1`;
     `PublicDataCorrupt` always fails;
   - `extract(zip_path, members, dest) -> list[Path]`: extracts only the named members (never the whole archive)
     into a per-test scratch directory taken from `conftest._scratch_dir` (CLAUDE.md §2 rule 4: no numbered temp
     directory per test). Session-scoped extraction for a lane run lives in a module-scoped fixture of each test
     file, keyed by the worker's `ALLWELL_SCRATCH_DIR`.
3. The lane, exactly as the section preamble says: `PUBLIC_DATA_FILES` in `tests/_lanes.py` (with
   `tests/test_zstack_public_data.py` as its first entry, so the roster is never empty — the harness tests take
   `next(iter(roster))`), the module docstring's roster list gains it; `GATES["public-data"] =
   ((PUBLIC_DATA_FILES,), _HARNESS + (r"^scripts/fetch_public_data\.py$",))`; `pyproject.toml` marker
   `public_data: test that reads the public datasets of the Z-stack work; own lane (scripts/test.sh --public-data),
   gated — see tests/_lanes.py`; `tests/conftest.py` rosters tuple gains `(PUBLIC_DATA_FILES,
   pytest.mark.public_data)`; `scripts/test.sh`: `FAST` gains `and not public_data`, a `--public-data)` case, and
   the gate switch gains `"public_data and not slow") GATE=public-data`; `scripts/preflight.sh` gains
   `gated_lane "public data lane" --public-data public-data`; `.github/workflows/ci.yml` gains the `public-data`
   job with the cache step and `ALLWELL_PUBLIC_DATA_REQUIRED: "1"` in the test step's `env`.
4. The harness tests that list lanes by hand are extended, not loosened:
   `tests/test_the_fast_lane_stays_fast.py` `_ROSTER_MARKS` gains `"PUBLIC_DATA_FILES": ("public_data",
   "--public-data")`; the loops at 530 (`for mark in (...)`), 544–547 (flags and gates), 557 (preflight) and 584
   (`for gate in (...)`) gain the new entry; `workflow.count("full-ci") >= 4` and the junit-gate count become `>= 5`.
5. `tests/_page_datasets.py` is not touched here (E5's).

**Tests.**

- New `tests/test_zstack_public_fetch.py` (fast lane, offline): a local "dataset" served by a `file://` URL into a
  scratch cache: `test_a_good_download_is_verified_and_stamped` (stamp contents asserted), `test_a_cached_file_is_not_hashed_again`
  (monkeypatch `hashlib.sha256` to raise after the first fetch: the second `fetch` returns), `test_a_wrong_hash_is_deleted_and_named`
  (message holds both hashes; no file left), `test_a_short_file_is_corrupt_not_unavailable`, `test_a_refused_url_is_unavailable_and_names_the_host`
  (an `http://127.0.0.1:9/` URL, nothing listening), `test_require_skips_with_the_reason` and
  `test_require_fails_when_the_data_is_required` (through `tests/_public_data.require`, the env var set and unset).
- New `tests/test_zstack_public_data.py` (public-data lane): `test_the_cho_archive_is_the_one_section_4a_describes` —
  `require("cho")`; 92 `t###.tif` under each of `01/` and `02/`; `01/t000.tif` has 5 pages, 443 × 512, `uint8`, LZW,
  and tifffile reports axes `IYX` (read with tifffile directly, not the app's reader); 92 files under `01_ST/SEG`.
  `test_the_tubhiswt_archive_is_the_one_section_4a_describes` — 86 `.ome.tif`, `tubhiswt_C0_TP0.ome.tif` 10 pages
  512 × 512 `uint8`, OME `SizeC=2 SizeT=43 SizeZ=10`.
- The lane plumbing is covered by the extended `tests/test_the_fast_lane_stays_fast.py`.

**Wrong implementation.** (a) A `require` that skips on every exception: a corrupt download would then read as "not
cached" and the lane would go green over a broken cache; `test_a_wrong_hash_is_deleted_and_named` and the
required-mode test reject it. (b) A fetch that returns the `.part` file when the size matches but before the hash is
checked: `test_a_wrong_hash…` (same size, different bytes) rejects it. (c) A lane added to `_lanes.py` and
`conftest.py` but not to `FAST` in `scripts/test.sh`: the fast lane would download 217 MB; the extended
`test_the_script_runs_each_roster_in_its_own_lane_only` rejects it.

**Break it.** In `fetch`, skip the SHA-256 comparison. `test_a_wrong_hash_is_deleted_and_named` must fail with an
`AssertionError` that no exception was raised and the file exists.

**Run.** `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_public_fetch.py tests/test_the_fast_lane_stays_fast.py
tests/test_a_gated_lane_runs_on_what_changed.py tests/test_change_scope.py`; `scripts/test.sh --public-data` once
(downloads into the cache here; about 217 MB); `python scripts/fetch_public_data.py all --check`; the guard family;
`ruff check .`. The change touches `scripts/test.sh` and `ci.yml`: every lane runs whole on this branch in CI; locally
run only the files above.

**Docs.** CLAUDE.md §1 (the command list gains `scripts/test.sh --public-data` and `python scripts/fetch_public_data.py`)
and §2 (a fourth gated lane, one paragraph: what is in it, the cache, the required-mode switch, its timing once
measured). ARCHITECTURE.md §10.4 (the lanes) and a new subsection §10.9 *The public datasets* (the manifest, the
cache, the stamp, the CI cache key, and the challenge's terms noted beside the URL: the data are fetched, never
committed or redistributed). The CLAUDE.md edit is a change to the project's instructions: the reviewer and the
orchestrator check it is limited to describing the lane.

**Review.** That the lane is excluded from `FAST`. That no test outside `PUBLIC_DATA_FILES` calls `require`
(grep). That the CI job runs under its gate and with the cache. That no download happens at import time or during
collection.

**Files.** new `scripts/fetch_public_data.py`, new `tests/_public_data.py`, `tests/_lanes.py`, `tests/conftest.py`
(the rosters tuple only), `pyproject.toml` (the marker only), `scripts/test.sh`, `scripts/preflight.sh`,
`.github/workflows/ci.yml`, `tests/test_the_fast_lane_stays_fast.py`, new `tests/test_zstack_public_fetch.py`, new
`tests/test_zstack_public_data.py`, `CLAUDE.md`, `_Docs/Markdowns/ARCHITECTURE.md`.

#### E2 — `Fluo-N3DH-CHO` as an All-Well dataset, run end to end at each 2-D handling

Must land first: **E0** (the pixels are LZW), **E1** (the data and the lane), **S1** (`write_stack`, `read_plane`,
`page_count`), **H1** (a 5-page file with no axes metadata is a stack, not colour), **S2** (the `z` schema field, for
the per-plane form below), **I7** (Zip Loose stacks per-plane files and keeps multi-page files), **P1** (the flags),
**P2** (the reduction), **P3** (the `z` block and `best_focus_plane_index`). The tracker lists E0, E1, I7, P2; S1, H1,
S2, P1 and P3 are what the assertions read. The *Whole volume* case is not part of this row: it is E7's (which needs
V1b and V4), so this row closes in stage 1.

**Reproduce first.**

1. `Fluo-N3DH-CHO/01/t000.tif` is a bare 5-page `uint8` LZW TIF, 443 × 512, axes `IYX` (E1's test). Its depth is 5,
   which is outside H1's colour lengths (3 and 4), so it reads as a stack by shape; confirm with
   `pipeline.zstack.colour_or_stack(tifffile.imread(p))` on the integration branch before writing the test. If it
   reads as anything else, stop and report: that is an H1 or S1 defect, not this row's to work around.
2. The CHO data have one channel. A run needs `--nuclear_token` and `--fluor_tokens`; with both set to the same
   token, `process_microscopy._derive_fluor_filename` (1305–1317) derives the nuclear file's own name, so the
   channel is measured under its own mask. Confirm on a 2-D plate that this runs and produces one intensity column
   set for the token; if the pipeline refuses equal tokens, use a second channel token whose files are byte copies
   (`nucb`), and say so in the test's docstring.
3. The archive layout (E1's Reproduce): sequences `01/` and `02/` are two fields of one well.

**Change.** Tests only (and E1's lane roster). Two ways into the same plate, because the tracker makes this row
I7's test on real data and the world has both shapes:

- **Multi-page form** (the shape the CHO files already have): extract `01/t000…` and `02/t000…` (three timepoints in
  the short form, 92 in the full form) into a loose folder as `ctc_nuc_A01_f0_t000.tif`, `ctc_nuc_A01_f1_t000.tif`,
  … (schema `experiment:channel:well:fov:timepoint`, separator `_`), and build the dataset with
  `datasets/import_loose/apply.convert_to_new_destination` (line 108). Assert I7's readout on the preview
  (`Multi-page TIFs: 5 planes each`) and that each archive member is the source file's bytes (no re-encode: Zip
  Loose writes a single-file group as `zf.write`, I7).
- **Per-plane form** (the shape I7 stacks): write each page of each source file as its own uncompressed TIF,
  `ctc_nuc_A01_f0_t000_z1.tif` … `_z5.tif` (unpadded, so a lexical sort would fail), schema with a `z` slot, build
  with the same function. Assert each stacked member has 5 pages and page *k* equals page *k* of the source file,
  pixel for pixel (read the source with tifffile, the member with `pipeline.zstack.read_plane`).

For each form, run the pipeline as a subprocess (`sys.executable process_microscopy.py --input_dir … --output_dir …
--segmentation_method classical_threshold --nuclear_token nuc --fluor_tokens nuc --filename_schema …
--workers 1 --no_run_check`), once per handling: `max`, `mean`, `best_focus`, `plane` with `--z_plane_index 2`.
A subprocess, not `pm.main()` in-process, because the pipeline imports its decoders at module scope and the point
is the decode path a user's run takes. Short form only in the lane; each handling's run is a few seconds with the
classical segmenter on 2 fields × 3 timepoints of 443 × 512.

**The oracles** — each built by the test from the source pixels with numpy, never through the app's reducer, so the
test does not agree with the code by construction (CLAUDE.md §7.8 face one):

- `max`: a second plate of 2-D members, each `stack.max(axis=0)` of the source, run as today (no Z flag). The two
  runs' per-well CSVs, decompressed, are equal byte for byte (gzip headers carry a time; compare the decompressed
  text), and so are the `_labels` members of their output archives. This is T4's oracle on real, LZW-compressed,
  metadata-free data.
- `plane` index 2: the same with page 2 of each source.
- `mean`: the same with the mean written as `float32` TIFs. Read P2's arithmetic first (S1's `reduce_stack`: the
  dtype the mean is taken in and the cast); write the oracle with the same documented definition in plain numpy. If
  the CSVs differ, that is a finding to report with the first differing row, not a tolerance to add.
- `best_focus`: the plane the run records per field and timepoint (`FOCUS_PLANE_KEY` in the field-quality record,
  P3) equals the argmax, over the five planes, of the normalised Tenengrad computed **in the test** from §8a Q50's
  definition, on the nuclear channel. See the end list: §8a Q50 says "divided by mean intensity", while S1's
  specification and `pipeline/field_quality.py:51–62` say "over image variance". The test follows whatever the
  orchestrator rules; until then the worker reports the two definitions' choices side by side on the six fields of
  the short form (they may agree, which would make the fixture unable to tell them apart: say so).
- For every handling: `pipeline_info.json`'s `z` block has `handling` as run, `planes_total == 5`, `plane_indices ==
  [0, 1, 2, 3, 4]`, `fallbacks == []`, `page0_wells == []`; there is no `errors/` directory; both fields and all
  timepoints have rows.

**Tests.** New `tests/test_zstack_public_cho.py` (public-data lane), module-scoped extraction per worker:

- `test_multipage_files_become_a_stack_dataset`, `test_per_plane_files_are_stacked_in_plane_order`;
- `test_max_run_equals_a_pre_projected_plate`, `test_plane_run_equals_a_plate_of_that_plane`,
  `test_mean_run_equals_a_pre_averaged_plate`, `test_best_focus_picks_the_sharpest_plane_per_field`;
- `test_each_run_records_what_it_did[max|mean|best_focus|plane]`;
- the full form: the same file's `test_full_sequence[...]` cases marked `slow` (92 timepoints, the `max` and
  `best_focus` handlings), run by hand with `-m ""`.

**Wrong implementation.** (a) A reducer that takes page 0 under every handling (today's behaviour): the `max` oracle
fails on the first field, because CHO nuclei sit at different depths. (b) Best focus chosen once per well rather
than per field and timepoint (§8 Q10): the per-field assertion fails if any two fields pick different planes; the
worker reports whether the short form's six fields do pick more than one plane, and if they all pick the same one
the fixture cannot reject (b) and the full form's assertion is the one that does (state which).

**Break it.** In P2's reducer, replace the max with page 0 for `max`. `test_max_run_equals_a_pre_projected_plate`
must fail with an `AssertionError` naming the first differing CSV line.

**Run.** `python scripts/fetch_public_data.py cho`; `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_public_cho.py`;
once before the stage closes, `scripts/test.sh tests/test_zstack_public_cho.py -m ""` (the full form; minutes); the
guard family; `ruff check .`.

**Docs.** ARCHITECTURE.md §10.9 (from E1): what the CHO tests prove and the oracles they use. The tracker's §4a gains
a line: the short form's run times and the best-focus planes chosen (the orchestrator writes it from the report).

**Review.** That every oracle is built from source pixels with numpy, not through `pipeline.zstack`. That the CSV
comparison is of decompressed text. That no test extracts the whole 108 MB archive.

**Files.** new `tests/test_zstack_public_cho.py`, `tests/_lanes.py` (one roster line).

#### E3 — `tubhiswt-4D` through Convert OME-TIFF, kept and projected, then the oracle

Must land first: **E1**, **I1**, **I4** (the OME converter keeps planes), **I5** (the record says what was done),
**P2**, and **T4** (its run helper, `tests/_zstack_oracle.py`, which this row reuses).

**Reproduce first — whether the converter takes a multi-file OME dataset at all.** The tracker leaves this open and
the row must answer it before anything else.

1. Extract the 86 files into one folder. `pipeline/ome_explode.py:1088 read_ome_layout` on
   `tubhiswt_C0_TP0.ome.tif`: record `SizeC`, `SizeT`, `SizeZ`, positions, and whether
   `_missing_companion_files` (1078) is empty (it should be: all 86 are beside it).
2. Call `explode_ome_tiff` (1318; I4's specification calls it `explode_ome`, which is not its name) on that one file
   with I4's `z_import="kept"` into a scratch `in/`, and list the members.
3. Read how the Convert OME-TIFF page (`datasets/ome_import/`) chooses its input: one file, or every `.ome.tif` in a
   folder. If it would convert all 86 files as 86 datasets (the same image 86 times), that is a defect to report
   with the evidence, and the test drives the converter the way a user who picks the first file would.
4. Write the answer into the row's report: **accepted** (one well, one field, 2 channels, 43 timepoints, 10-plane
   members), **refused with a sentence** (quote it), or **wrong without a word** (what it produced). Only the first
   continues to the tests below. The second and third stop the row; the orchestrator decides with the user whether
   the converter gains multi-file support (a new row, `pipeline/ome_explode.py`) or the limit is documented.

**Change.** Tests only, assuming *accepted*:

- Convert twice: `z_import="kept"` and `z_import="max_projection"`, into two datasets (short form: `timepoint_subset`
  of the first three timepoints, which the converter already offers).
- Read OME's channel names to choose the nuclear channel (histone; §4a says C0 and C1 are tubulin and histone
  without saying which is which: the test reads the `Channel@Name` values and fails with them if neither names a
  histone, rather than guessing).
- Run each through T4's helper: kept with `--z_handling max`, projected with no Z flag. The decompressed per-well
  CSVs and the `_labels` members are equal byte for byte. This is T4's oracle on a file another program wrote, with
  real OME axes and two channels — the case CHO cannot cover (a fluorescence channel measured under a nuclear mask).
- The kept dataset's acquisition record: `dataset_z(record)` gives `z_import == "kept"`, `z_planes == 10`, and the Z
  step the OME says (`PhysicalSizeZ` in µm, or `None` with a reason if absent; M5 measures which). The projected
  one gives `"max_projection"`, 10.

**Tests.** New `tests/test_zstack_public_ome.py` (public-data lane): `test_the_multi_file_dataset_converts_as_one_image`,
`test_kept_and_projected_runs_agree_byte_for_byte`, `test_the_record_states_the_z_import_and_step`; the full form (43
timepoints) as a `slow` case.

**Wrong implementation.** A kept conversion that writes the 10 planes in file order rather than `Z` order (the OME is
`XYZTC`; a converter that walks pages without the `TiffData` mapping can interleave channels): the oracle fails,
because the max of a mis-ordered stack mixes channels. State in the report whether the converter maps pages by
`TiffData` (`ome_explode.py`'s `_frame_index`, 1308).

**Break it.** In I4's kept path, drop the last plane (`stack[:-1]`). A reversed stack would not do: a max is
order-free, so the oracle cannot see it. `test_kept_and_projected_runs_agree_byte_for_byte` must fail with an
`AssertionError` naming the first differing CSV line (the dropped plane is the brightest for some nuclei; the worker
confirms on the short form that at least one field's max changes, and if none does, drops the plane that holds the
most maxima instead and says so).

**Run.** `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_public_ome.py`; the full form by hand with
`-m ""`; the guard family; `ruff check .`.

**Docs.** ARCHITECTURE.md §10.9: what the OME test proves. README_WellViewer.md, Convert OME-TIFF: whether a
multi-file OME dataset is accepted and how to pick it (one sentence, from the finding).

**Review.** That the Reproduce question was answered with evidence before the tests were written. That the
nuclear channel was read, not assumed.

**Files.** new `tests/test_zstack_public_ome.py`, `tests/_lanes.py` (one roster line), `_Docs/Markdowns/ARCHITECTURE.md`,
`_Docs/Markdowns/README_WellViewer.md`. Not `pipeline/ome_explode.py`: a converter change is a new row.

#### E4 — The public ND2 and CZI samples: which are multi-position with Z and T

Must land first: **E1** (the cache and the fetch helper). Runs **together with M5** (`spec_HS` §10.14a): one download,
one script, two records. E4 records what the files *are* (§4a); M5 records their Z calibration and raggedness (§4).

**Reproduce first.** §4a names two ND2 candidates (`ND2/aryeh/multipoint.nd2`, 277,604,034 bytes;
`ND2/karl/sample_image.nd2`, 218,652,672 bytes) and "every CZI under `Zeiss-CZI/`", none inspected. The host answered
over the proxy on 2026-12-10. List `https://downloads.openmicroscopy.org/images/ND2/` and `…/Zeiss-CZI/` first.

**Change.** No repository code. A scratchpad script (not committed), `m5_e4_public_samples.py`, which for every ND2
and every CZI under about 500 MB (record what was skipped and why) downloads into `ALLWELL_PUBLIC_DATA_DIR` with
`scripts/fetch_public_data.fetch`-style verification (record size and SHA-256 as computed, since none is published),
and opens each with the app's own readers only: `pipeline.nd2_read` (the layout: positions, `size_t`, `size_z`,
channels, dtype, frame shape) and `pipeline.czi_read` (scenes, tiles, `T`, `Z`, `C`). It records which files are
multi-position **and** Z **and** T.

**Record.** In this file's §4a, under *Native ND2 and CZI*: one table row per file opened (URL, bytes, SHA-256,
positions, T, Z, C, dtype, frame size), and a sentence naming the files that qualify, or "none does" (§8 Q7: then T4
runs for ND2 and CZI on synthetic files only, and D3 lists that). If a qualifying file is under about 300 MB, the
report proposes adding it to `scripts/fetch_public_data.DATASETS` and a T4 case on it, as a new row for the
orchestrator; this row adds neither.

**Tests.** None (a measurement row). **Wrong implementation.** Recording a file as "Z" from its file name or
listing; only the reader's `size_z > 1` counts. **Break it.** Not applicable.

**Run.** The script, once; its output is the record. **Docs.** §4a only. **Review.** That the reader used is the
app's, and that every file opened has a size and hash recorded.

**Files.** `_Docs/Markdowns/Z_STACK_TRACKER.md` (§4a; the orchestrator writes it from the report).

#### E5 — The every-page tour on the CHO dataset

Must land first: **E2** (how the CHO dataset is built and run), **R14** (the tour's stack stops and the `stacks`
synthetic dataset, `tests/_page_datasets.py`, `tests/_page_tour.py`).

**Reproduce first.** After R14, `tests/_page_datasets.py:33 DATASETS` holds `("mini", "nanowell", "images",
"tracked", "stacks")`, and `tests/test_every_page_renders.py:105` builds `CASES` as every dataset × the seven screens
of `tests/_screens.py:38`, each case in a subprocess. R14's `stacks` dataset is synthetic (64 × 64, 11 planes). No
case has a real stack or a real time lapse.

**Change.**

1. `tests/_page_datasets.py`: a builder `cho_plate(root)` that takes the CHO short form (E2's extraction: 1 well, 2
   fields, 3 timepoints, 5 planes) through Zip Loose and runs the pipeline with `--z_handling max`, the classical
   segmenter and the same arguments as E2, writing a complete analysed dataset. The builder calls
   `tests/_public_data.require("cho")`.
2. `DATASETS` gains `"cho"` **only when** `require` can return the data without a network fetch failing: the case
   list is built at collection, so the case is added always and **skipped** at run time with `require`'s reason when
   the data are absent (failing when `ALLWELL_PUBLIC_DATA_REQUIRED=1`). Seven more cases.
3. The pressed stops of R14 (`"<page> ▸ plane 2"`) apply to `cho` as to `stacks`, reading `2 / 5`.

**Tests.** The every-page test's new cases. Plus, in `tests/test_zstack_public_cho.py` (fast to run, public-data
lane), `test_the_page_dataset_builder_writes_an_analysed_stack_dataset` — the builder's output has a `z` block with
`planes_total == 5`, both fields' rows, and `out/` archives — so a broken builder is caught in the lane rather than
after a 50-minute tour.

**Wrong implementation.** A `cho` case that is silently dropped from `CASES` when the data are missing: the case count
then differs between machines and nothing says so; the case must exist and skip with the reason.

**Break it.** In `cho_plate`, omit `--z_handling max`: the run measures page 0 (H2's record), and the builder test
must fail on `handling` being `None`.

**Run.** `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_public_cho.py`; then
`scripts/test.sh tests/test_every_page_renders.py -m "" -k cho` in the background with a `send_later` check-in at
about 25 minutes (CLAUDE.md §2 *Waiting on a long run*), `ALLWELL_PAGE_SHOTS=<scratch dir>` for the reviewer.

**Docs.** ARCHITECTURE.md §10.4 (the page-render mechanism): the `cho` dataset and its skip rule. CLAUDE.md §2's
every-page sentence ("four datasets × …") and its timing, re-measured.

**Review.** The PNGs of the `cho` stops at desk and phone-upright. That the 35 existing cases are unchanged.

**Files.** `tests/_page_datasets.py`, `tests/test_every_page_renders.py` (only if the case list or the timeout is
written there), `tests/test_zstack_public_cho.py`, `_Docs/Markdowns/ARCHITECTURE.md`, `CLAUDE.md` (the timing line).

#### E6 — Tracking on the CHO dataset at the default Z handling, scored against the challenge's tracks

Must land first: **E2**, **K0** (tracking reads a stack input in the 2-D modes; without it a stack input's raw
member is read at page 0 or refused, §3.2 j). The tracker lists E2 only. The *volume* case of this score is K11's
(stage 2), which extends this file.

**Reproduce first.** `tests/test_track_step.py:1883–1890` is the gated real-Trackastra test (`importorskip("torch")`,
`importorskip("trackastra")`, and `trk.weights_path("general_2d")` skipping with its reason); it is the pattern.
The challenge's tracking truth is `0x_GT/TRA/man_track###.tif` (a 3-D marker stack per timepoint, one label per
cell) and `0x_GT/TRA/man_track.txt` (`label begin end parent`). The run's own tracks are exported as a CTC table by
`pipeline/tracking.py:1587 ctc_rows` and written beside a GEFF store (1678–1711).

**Change.**

1. New `tests/_ctc_score.py` (Qt-free test helper, numpy only), written from the challenge's published definitions,
   not from the app's track tables:
   - `detection_matches(markers_2d, labels_2d) -> dict[int, int]`: a truth marker is matched to the run's nucleus
     whose label covers the marker's XY centroid (markers are projected by taking each label's centroid over its
     voxels, so a projection's overlapping markers do not merge);
   - `link_scores(truth_tracks, run_links, matches_by_t) -> dict`: the fraction of truth links (t → t+1 within a
     track, and parent → first frame of a child) that the run reproduces between matched cells (recall), and the
     fraction of the run's links between matched cells that the truth has (precision), plus the counts;
   - `seg_score(truth_labels, run_labels) -> float` (used by E7): the challenge's SEG — for each truth object, the
     Jaccard index with the run object covering more than half of it, else 0; the mean over truth objects.
   Each function has a hand-built test in `tests/test_zstack_ctc_score.py` (fast lane): two-frame tables whose
   answers are worked by hand in the docstring (one perfect, one missed link, one swapped identity, one division).
2. New `tests/test_zstack_public_tracking.py` (public-data lane): build E2's dataset (short form is too short to
   track meaningfully: this test uses the first **20** timepoints of `01/`, `slow`-marked, and a 5-timepoint
   `importorskip` case for the lane), run the pipeline with `--z_handling max --track greedy` (`pipeline/cli_args.py:659`; `--track_model general_2d`, the
   default), read the run's links, score them against `01_GT/TRA`, and **print** the
   numbers. The test asserts only that scoring ran over every truth timepoint used and that the counts are
   non-zero; the score is a measurement, not a pass mark (the tracker says so).
3. The orchestrator records the numbers in this file's §7 E6 row and §4a: detection recall, link recall, link
   precision, the Trackastra model and mode, the handling, timepoints used.

**Tests.** As above. `tests/test_zstack_ctc_score.py` is what makes the scorer trustworthy; the public test is the
measurement.

**Wrong implementation.** A scorer that reads the run's tracks through `pipeline.track_tables` to build its answer
(K11's warning: then score and code agree by construction); the review checks `tests/_ctc_score.py` imports nothing
from `pipeline` or `review`.

**Break it.** In `link_scores`, count a link as reproduced when either end is matched (instead of both): the
"missed link" hand-built case must fail with recall 1.0 where 0.5 was worked out.

**Run.** `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_ctc_score.py`; on a host with Trackastra (a
bootstrapped remote, or a local tracking environment), `scripts/test.sh tests/test_zstack_public_tracking.py -m ""`.
This container has no Trackastra: the public test skips here with its reason, and the row is `blocked` on a host
with the tracking environment until the numbers are recorded.

**Docs.** §4a / §7 (numbers). ARCHITECTURE.md §10.9: the scorer and that the score is recorded, not asserted.

**Review.** The hand-worked cases in the scorer's tests. That the scorer is independent of the app.

**Files.** new `tests/_ctc_score.py`, new `tests/test_zstack_ctc_score.py`, new `tests/test_zstack_public_tracking.py`,
`tests/_lanes.py` (one roster line), `_Docs/Markdowns/ARCHITECTURE.md`; the tracker's numbers are the orchestrator's.

#### E7 — 3-D segmentation of CHO scored against the challenge's segmentations

Stage 2. Must land first: **E2**, **E6** (the scorer's `seg_score`), **V1b** (linked plane masks), **V4** (volume
outputs as stacks), and for the Cellpose case **V1** (native 3-D). The tracker lists E2, V4, V1b.

**Reproduce first.** `0x_ST/SEG/man_seg###.tif` are 3-D `uint16` label stacks for every timepoint (the challenge's
silver truth, machine-made); `0x_GT/SEG/` hold human-annotated segmentations of selected planes or timepoints (19
files for `01`, 24 for `02`). Read one of each with tifffile to confirm their shapes match the 5 × 443 × 512 raw
stack before scoring (a GT/SEG file may be a single plane; then score that plane of the run's volume only).

**Change.** New `tests/test_zstack_public_volume.py` (public-data lane; the StarDist and Cellpose cases
`importorskip` their stacks, so in CI only the classical segmenter's two methods run):

- For each method available — classical `--z_volume_method linked`, classical `3d` (V1c), StarDist (linked, V1b),
  Cellpose (`3d`, V1) — run `--z_handling volume` on the first three timepoints of both fields, read the run's 3-D
  `_labels` members (V4), and compute `seg_score` against `ST/SEG` for every timepoint and against `GT/SEG` where a
  truth file exists. Print a table: method, field, timepoint, SEG vs ST, SEG vs GT.
- Assert only that every method that ran produced a score for every timepoint; the numbers are recorded, not passed.
  CHO has no Z step in its metadata (§4a), so the `3d` methods fall back per §8a Q36 unless the test supplies one:
  run them with the Z step the challenge's own page gives for this dataset if the worker can cite it, else record
  the fallback (`z.fallbacks`) as the result for those methods.

**Record.** The orchestrator writes the table into this file's E7 row and §4a: the scores per method, separately for
Cellpose and for linked masks, as §8 Q6 asks.

**Wrong implementation.** Scoring each plane's 2-D masks against the truth's planes and averaging: a linker that
splits one cell into two objects across planes scores perfectly that way. `seg_score` takes the 3-D label stacks
whole; the review checks the call.

**Break it.** Not a pass mark, so the break is in the scorer: E6's.

**Run.** `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_public_volume.py`; the Cellpose case on a GPU host
with `-m ""`.

**Docs.** §4a / §7 (numbers); ARCHITECTURE.md §10.9 one sentence.

**Review.** That the Z step used, or the fallback, is stated beside each number.

**Files.** new `tests/test_zstack_public_volume.py`, `tests/_lanes.py` (one roster line), `_Docs/Markdowns/ARCHITECTURE.md`.

### 10.12 Section T

Written against HEAD `cf93496`. The fixture rule of section R holds here too and is the reason T1 exists: a stack
fixture is written with `photometric="minisblack"` (tifffile writes a `(3, H, W)` or `(4, H, W)` array as planar
RGB otherwise, even with `metadata={"axes": "ZYX"}` — `spec_HS`'s first contradiction), and plane *k* holds a value
that names it, so that page 0, any wrong plane, a max and a mean all give different numbers.

#### T1 — Stack fixtures that carry the mess of real data, and a rendered plate with known answers

Must land first: **S1** (`pipeline.zstack.write_stack` exists, so the fixtures can be checked against it; the
fixtures themselves write with tifffile directly) and **E0** (the LZW variant needs imagecodecs in the test stack).
Land it in the round right after S1: rows specified after that point should take their stacks from here, and rows
already specified with local fixtures (R's, H1's, I7's) keep them — this row does not rewrite other rows' tests.

**Reproduce first.** `tests/fixtures/` holds `dataset_builder.py`, `mini_dataset.py`, `nanowell_dataset.py`,
`synthetic_pipeline.py`, `tracked_dataset.py` and `legacy_dataset/`; none writes a file with more than one page.
`tests/fixtures/synthetic_pipeline.py` (`DEFAULT_CENTERS`, `write_synthetic_fov`, `write_synthetic_well_zip`) is the
2-D model this row follows for the plate. Confirm each trap's behaviour with tifffile 2023.9.26 in a scratch script
before writing its assertion: what `tifffile.TiffFile(p).series[0].axes` reports and how many pages there are.

**Change.**

1. New `tests/fixtures/zstack_stacks.py` — one small function per shape, each returning a frozen
   `StackFile(path, pages, shape, dtype, axes_reported, photometric, plane_values)` that states what tifffile must
   report and what each plane holds (the self-test checks the first five against tifffile, never against the app):
   - `minisblack_stack(path, depth, *, dtype="uint16", size=(16, 24))` — `axes="ZYX"` in the metadata.
   - `bare_stack(path, depth, …)` — `metadata=None`, so the file carries no shape description: tifffile reports
     `IYX`, as for the CHO files (§4a).
   - `imagej_hyperstack(path, depth, *, z_step_um=0.5)` — `imagej=True`, `metadata={"axes": "ZYX", "spacing": …,
     "unit": "um"}`.
   - `ome_stack(path, depth, *, z_step_um=0.5)` — `ome=True`, `PhysicalSizeZ`.
   - `lzw_bare_stack(path, depth)` — `bare_stack` with `compression="lzw"` (E0).
   - The colour traps: `rgb_interleaved(path)` `(H, W, 3)` `photometric="rgb"`; `rgb_planar(path)` `(3, H, W)`
     `photometric="rgb", planarconfig="separate"`; `three_plane_stack(path)` and `four_plane_stack(path)`
     (minisblack, the stacks that look like colour by shape); `one_page(path)` (2-D) and `one_plane_stack(path)`
     (`(1, H, W)` minisblack).
   - Dtypes through a `dtype=` keyword on each: `uint8`, `uint16`, `float32`.
   - Plane values: plane *k* is `10 * (k + 1)` inside a centred disc and `k` outside it, so the background differs per
     plane too (otherwise the mean and the middle plane coincide at the background, R1's note).
   - `well_archive(path, members: dict[str, np.ndarray], *, compression=zipfile.ZIP_STORED)` — a well zip of stack
     members, with **ragged depth across channels** expressed by the caller (`{"exp_GFP_A01_f0_t0.tif": 5-plane,
     "exp_DAPI_A01_f0_t0.tif": 3-plane}`), plus the junk real archives carry (CLAUDE.md §7.1 #4): a directory entry,
     a `.DS_Store`, a `__MACOSX/._exp_GFP_A01_f0_t0.tif` AppleDouble sidecar, and a `notes.txt`; `junk=False` leaves
     them out.
   - `per_plane_files(folder, *, wells, channels, fovs, timepoints, depth, pad=False, missing=())` — loose files
     `exp_<ch>_<well>_f<fov>_t<tp>_z<k+1>.tif`, unpadded by default (`z10` sorts before `z2` lexically), `missing`
     naming planes to leave out (a short stack).
2. New `tests/fixtures/zstack_plate.py` — `render_plate(dest, *, wells=("A01", "B02"), fovs=2, timepoints=2,
   depths={"DAPI": 5, "GFP": 5, "BF": 3}, size=96, z_step_um=0.5) -> PlateAnswers`, writing `dest/in/<well>.zip`
   (minisblack `ZYX` members, `ZIP_STORED`) and an acquisition record through `util.acquisition_record`'s writer
   with I5's keys if I5 has landed (`z_import: "kept"`, `z_planes`, `z_step_um`), else without them:
   - Four nuclei per field at known centres, radius 6 px, well apart.
   - **DAPI** (the nuclear channel) is sharp at a focal plane `z0` and blurred with `scipy.ndimage.gaussian_filter`
     at `sigma = 0.5 + 1.5 * |k - z0|` on the other planes; `z0` differs between the two fields **and** moves by one
     plane between the two timepoints, so best focus per well (wrong, §8 Q10) and per field and timepoint (right)
     give different planes.
   - **GFP** is a flat disc of radius 9 px (wider than any nuclear mask the classical segmenter can draw on a 6 px
     nucleus), value `g_cell * f(k)` with `f = (1, 3, 7, 4, 2)` and `g_cell` different per nucleus. Because the
     region is flat and covers the mask, the per-cell GFP mean is exact whatever the mask's edge: `max` →
     `7 g`, `mean` → `3.4 g`, `plane` *j* → `f(j) g`, best focus → `f(z0) g`, page 0 → `1 g` — five different
     numbers.
   - **BF** has 3 planes (ragged against the other two) and the phase-like contrast of `tests/fixtures/nanowell_dataset.py`'s
     phase render, so §8 Q9's rule (a phase channel takes its own best-focus plane) has something to act on.
   - `PlateAnswers`: for each (well, fov, timepoint) the nuclei (centre, `z0`, `g_cell`) and, per handling, each
     nucleus's expected GFP mean and the expected best-focus index; computed in the fixture with numpy from the
     values above, never by calling `pipeline` or `review`. The docstring states the run flags the answers hold under
     (`--background none --flatfield none` and whichever of `--no_tophat_fluor` / `--no_tophat_nir` makes the
     measured intensity the raw one: read `process_microscopy.process_image_group` and name the flags; a top-hat of
     radius 100 on a 96 px image is not a no-op).
3. `tests/fixtures/__init__.py` needs no change (it exists).

**Tests.** New `tests/test_zstack_fixtures.py` (fast lane, Qt-free):

- `test_each_trap_reads_as_declared[...]` — for every builder × dtype, tifffile reports the declared pages, axes and
  photometric, and plane *k* holds `10 (k + 1)` at the centre and `k` at a corner.
- `test_the_three_plane_stack_is_not_written_as_colour` — `three_plane_stack` reports `photometric=MINISBLACK` and 3
  pages; `rgb_planar` reports `RGB` and 1 page. The pair is H1's undecidable-by-shape case, held apart by metadata.
- `test_the_archive_carries_its_junk` — the member list includes the four junk entries; `junk=False` removes exactly
  them.
- `test_per_plane_files_are_unpadded_and_can_be_short` — names and the `missing` plane.
- `test_the_plate_answers_match_a_hand_table` — for two nuclei, every handling's expected GFP mean and best-focus
  index equal a table written by hand in the test (the arithmetic above).
- `test_the_plate_answers_differ_by_handling` — for every nucleus, the five numbers (page 0, plane 2, max, mean, best
  focus) are pairwise different, and the best-focus index differs between the two fields of a well and between the
  two timepoints of a field. This is what makes the plate able to reject a wrong handling.
- `test_the_fixtures_import_no_app_code` — the two modules' ASTs import nothing from `pipeline`, `review`,
  `analyze`, `datasets`, `services` (except `util.acquisition_record`'s writer, named).

The run of the plate through the pipeline is T4's (`test_zstack_known_answers.py`), because it needs P1–P3.

**Wrong implementation.** (a) `three_plane_stack` written without `photometric="minisblack"`: the trap test fails
with `RGB` and 1 page — and every downstream test using it would silently test a colour image. (b) Answers computed
by running the reducer from `pipeline.zstack`: the import test fails. (c) A plate whose `z0` is the same in every
field: the "differ by handling" test fails on the field pair.

**Break it.** In `zstack_plate.render_plate`, use one `z0` for every field. `test_the_plate_answers_differ_by_handling`
must fail with an `AssertionError` naming the well and the two fields with the same best-focus index.

**Run.** `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_fixtures.py`; the guard family; `ruff check .`.

**Docs.** ARCHITECTURE.md §10 (the test-fixtures paragraph, beside `tracked_dataset`): the two modules, the traps,
and the plate's answers and the flags they hold under.

**Review.** The independence of the answers. That every colour trap is confirmed against tifffile, not assumed.

**Files.** new `tests/fixtures/zstack_stacks.py`, new `tests/fixtures/zstack_plate.py`, new
`tests/test_zstack_fixtures.py`, `_Docs/Markdowns/ARCHITECTURE.md`.

#### T2 — The one-reader guard (resolved: folded into H7)

**Resolution.** `spec_HS` H7 already specifies all of T2: the guard `tests/test_one_image_reader.py` with
`test_every_image_read_goes_through_zstack`, the `ALLOWED` roster with a reason per entry, the liveness test
`test_the_allowed_roster_is_live`, and the `tests/test_guards_bite.py` case (an aliased `from tifffile import imread as
r`). Writing it twice would give two workers the same file. So **T2 has no worker of its own**:

- It becomes `done` in the same merge as H7, with H7's evidence, and its row text says "specified and delivered
  under H7".
- What H7 does not cover, and T2 keeps as a **closing check** at the end of each stage (the orchestrator runs it,
  no code change unless it fails): after R1 has removed `review/data/zip_members.py::open_imgref_as_array` from
  `ALLOWED`, and after every later row that reads an image member (I7's `archive_falls_short`, I13a's depth probe,
  K1's `read_field_stacks`, V4's outputs), `scripts/prove_guard.sh tests/test_one_image_reader.py` is re-run and the
  roster is read entry by entry: no entry was added without a site-specific reason (CLAUDE.md §7.5 #10), and the
  roster holds exactly H7's allowed set minus R1's entry plus any entry a later row justified in its own review. A
  difference is a finding for the row that made it.

**Files.** none (H7's). **Run.** `scripts/test.sh tests/test_one_image_reader.py`; `scripts/prove_guard.sh
tests/test_one_image_reader.py` at each stage close.

#### T3 — A guard: every frame a Review feature decodes names its Z view

Must land first: **R1** (`load_frame_array(..., z_view=)`, `ImageRepository.array(..., z=)`), and the reader rows
that add the argument at each site: **R5–R11**, **N9**, **G3**. The tracker lists R2 only; landing the guard before
the reader rows would fail on every unconverted site, or need an exemption per site that each reader row then
removes — more churn than waiting. If the orchestrator wants it earlier, it lands with a roster of the unconverted
sites, each entry naming the row that removes it, and the liveness test then holds the rows to it.

**Reproduce first.** The doors a Review feature decodes a frame through today, found by grep on HEAD:
`review/data/frame_load.load_frame_array` (called at `image_table/image_compose.py:64`,
`cell_browser/worker.py:82`, `tracking/_film_load.py:66`, `tracking/editor_view.py:164`),
`review/data/image_repository.ImageRepository.array` (`review_image/collect.py:118`, `playground/worker.py:61`),
`review/data/frame_load.load_well_channel` (`playground/worker.py:48`), `review/data/cell_crop.load_cell`
(`scatter/cell_viewer_view.py:282`), and the direct member reads that H7 and R9/R11 reroute
(`smfish/controller.py:28–35`, `smfish/worker.py:63–73`, `tracking/_smfish_overlay.py:115–119`, the nanowell tile
readers). After R1 every door has a Z keyword with a default (`ZView.MEASURED` / `None`), and a default is exactly
how a reader silently shows the measured frame while the user's Z bar says plane 6. Section R already passes the
keyword **explicitly** at every site it touches (R7 point 1, R10 point 1, R6's `image_compose`); nothing holds the
next site to it.

**Change.** New guard `tests/test_zstack_frame_reads_name_a_view.py`:

- **The scan surface, from the registry.** Parse `review/features/registry.py` with `tests/_repo_scan.parse_source`
  and collect every string literal of the form `review.features.<package>…` (the lazy builders, hooks, state
  factories and services name their modules that way, `registry.py:51–82`); the set of `<package>` directories is
  the guard's scan surface. A companion assertion: every directory under `review/features/` that has an
  `__init__.py` is in that set, or in `_NOT_A_FEATURE` with a reason (so a package the registry does not name is a
  decision, not an omission).
- **The doors**: `DOORS = {"load_frame_array": "z_view", "load_well_channel": "z_view", "load_cell": "z_view",
  "array": "z", "open_imgref_as_array": "z"}`, matched by the called name whether reached as a bare name, as
  `frame_load.load_frame_array`, or as `ImageRepository.array` (the `array` entry only when the receiver's name is
  `ImageRepository`, so a numpy `np.array` is not a door). Use the R1 keyword names exactly; if R1 named them
  otherwise, follow R1.
- **The rule**: every call to a door from a scanned package passes its keyword explicitly. A call to
  `pipeline.zstack.read_plane` / `read_stack` from a scanned package is also flagged (a feature reads through the
  door, R1/R11), unless allowed.
- **The shared view**: the three single-frame viewers of §6.1 (Segmentation, Playground, smFISH) must pass a value
  that reads `z_view` from the shared state. `SHARED_VIEW_SITES = {"<path>::<qualname>": "<reason>"}` lists their
  door calls; for each, the keyword's value expression must contain an `Attribute` or `Name` whose identifier is
  `z_view` (e.g. `ctx.state.image_view.z_view`, or a local bound from it in the same function). Every other site
  may pass any explicit value (`ZView.MEASURED` for cell tiles, R7; the Image Table's own pinned plane, R6).
- **Exemptions** `ALLOWED = {"<path>::<qualname>": "<reason>"}`, each site-specific, with
  `test_the_allowed_roster_is_live` (every key still names a function that calls a door without its keyword, so an
  entry cannot outlive its site, §7.5 #10) and the same liveness for `SHARED_VIEW_SITES` (every key still calls a
  door).
- A case in `tests/test_guards_bite.py` (through `_run_scan`, as the existing cases do): a synthetic feature module
  calling `load_frame_array(ctx, cache, well, ch, tp, fov)` fires; the same call with `z_view=ZView.MEASURED` does
  not; a synthetic Segmentation site passing `z_view=ZView.MEASURED` where `SHARED_VIEW_SITES` requires the shared
  view fires.

**Tests.** The guard file: `test_every_feature_package_is_named_by_the_registry`,
`test_every_door_call_names_its_view`, `test_the_single_frame_viewers_pass_the_shared_view`,
`test_the_allowed_roster_is_live`, `test_the_shared_view_roster_is_live`; and the guards-bite case.

**Wrong implementation.** (a) A guard that walks `review/features/` by glob instead of from the registry: it passes
today and also passes when a new feature package is mounted from elsewhere; `test_every_feature_package_is_named…`
holds the two to each other. (b) A guard that only checks `load_frame_array`: R7's `load_cell` and the Playground's
`ImageRepository.array` slip past; the bite cases include one of each. (c) Accepting any explicit value at the three
viewers: a Segmentation that passes `ZView.MEASURED` forever passes (b) but not the shared-view test.

**Break it.** In `review/features/image_browser/image_table/image_compose.py`, drop the `z_view=` argument R6 added.
`test_every_door_call_names_its_view` must fail with an `AssertionError` naming
`review/features/image_browser/image_table/image_compose.py::_load_array` (or the function R6 edited). Prove it with
`scripts/prove_guard.sh tests/test_zstack_frame_reads_name_a_view.py` **only if** R1 has merged to the base ref the
script uses; otherwise mutate HEAD (CLAUDE.md §7.5 #1, "it cannot prove a guard over code that is new on this
branch"), and compare the site count it prints with the grep count above.

**Run.** `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_frame_reads_name_a_view.py tests/test_guards_bite.py`;
the guard family; `ruff check .`.

**Docs.** ARCHITECTURE.md §5.6 (the data layer): the doors, that each takes a Z view and every feature names it, and
the guard. Beside CLAUDE.md §3's "derive the list from the registry" this is an instance, not a new rule; no
CLAUDE.md edit.

**Review.** That the scan surface comes from the registry. That each `ALLOWED` and `SHARED_VIEW_SITES` reason is
specific. That the guard is not in any lane roster (`test_no_guard_is_in_a_lane`).

**Files.** new `tests/test_zstack_frame_reads_name_a_view.py`, `tests/test_guards_bite.py`,
`_Docs/Markdowns/ARCHITECTURE.md`.

#### T4 — The oracle: kept stacks run with `max` equal import-projected plates run as today, for ND2, CZI and OME; and the rendered plate's known answers

Must land first: **I2**, **I3**, **I4** (each converter keeps planes and can still project), **I5** (the record),
**P1**, **P2**, **P3**, **T1** (the plate), and **S2** only if a converter's member names change (they should not:
§2, Z never enters a member name).

**Reproduce first.**

1. The synthetic writers exist: `tests/_nd2_fixture.write_nd2(path, *, n_pos=2, n_t=2, n_c=1, n_z=1, width=8,
   height=8, …)` (line 126; `plate_value(pos, t, c, z)` at 104 gives each plane its value), `tests/_czi_fixture.write_czi`
   (182) with `plate_tiles` (227), and the OME writer the OME tests use (`tests/test_ome_explode.py`; I4's spec says
   axes `"TCZYX"`). The converters: `pipeline/nd2_explode.explode_nd2` (146), `pipeline/czi_explode.explode_czi`
   (280), `pipeline/ome_explode.explode_ome_tiff` (1318), each gaining `z_import` in I2–I4.
2. The in-process run harness pattern: `tests/_pipeline_plate.run_main` (lines 24–83) runs `process_microscopy.main`
   serially with the well pool replaced by a loop over `process_well_zip_task`; but it wraps
   `process_image_group` and is used with a stub segmenter. This row needs the real group and the real classical
   segmenter, so it gets a helper of its own rather than a flag on that one.
3. 8 × 8 frames (the ND2 fixture's default) are too small to segment. The oracle needs frames with objects:
   check that each writer accepts a pixel array or a value function for its planes; where it only writes
   `plate_value` constants, extend the call (not the writer) with a size of 64 × 64 and paint discs by plane through
   the writer's existing per-plane hook, or report that the writer has none (then the oracle compares CSVs whose
   rows are a single whole-frame object, which still compares the reduction but measures less).
4. Under `max`, §8 Q9 makes a phase or brightfield channel take its own best-focus plane: the oracle's fixtures
   carry **no phase channel**, and one separate test shows the phase channel differs, as decided.

**Change.**

1. New `tests/_zstack_oracle.py` (test helper): `run_plate(input_dir, output_dir, *, nuclear, fluor, extra=()) ->
   Path` — `process_microscopy.main` in process, serial pool (as `_pipeline_plate`), the real
   `process_image_group`, `--segmentation_method classical_threshold --workers 1`. It must not pass `--no_auto_threshold`: keep the
   auto-threshold pass on (it is one of the three readers §2 says need the
   reduction themselves), and pass `--background none --flatfield none` only where T1's answers require it.
   `csv_text(output_dir, well) -> str` (the per-well CSV, decompressed, through `util.csv_gz.open_csv_text`) and
   `label_members(output_dir, well) -> dict[str, bytes]`.
2. New `tests/test_zstack_oracle.py` (fast lane if each run is under a few seconds in process; measure, and move it
   to a gated roster with its cost if not):
   - `test_kept_max_equals_projected[nd2|czi|ome]` — convert the same synthetic file twice, `z_import="kept"` and
     `z_import="max_projection"`; run the first with `--z_handling max`, the second with no Z flag; assert the
     decompressed per-well CSVs are equal **byte for byte**, the `_labels` and `_tophat` members are equal byte for
     byte, and the field-quality records are equal after removing the keys P3 adds (`best_focus_plane_index`,
     `z_planes`, `phase_plane_index`), listed by name in the test — any other differing key is a failure to report
     (P2's saturation-before-reduction rule is the likely candidate: a pixel saturated in any plane is saturated in
     the max, so the fraction should agree; if it does not, that is a finding, not a key to drop).
   - `test_ragged_czi_channels_agree_too` — a CZI fixture whose GFP has 5 planes and DAPI 3 (I3's ragged case).
   - `test_a_phase_channel_does_not_follow_max` — the ND2 fixture with a brightfield channel named as
     `--phase_token`: the kept run's phase measurements differ from the projected run's, and the kept run's field
     record names the plane it took (`phase_plane_index`), per §8 Q9. Asserting the difference, with the plane, is
     what stops a later change from "fixing" the oracle by projecting the phase channel.
3. New `tests/test_zstack_known_answers.py` (same lane decision): T1's `render_plate` through `run_plate` at each
   handling (`max`, `mean`, `best_focus`, `plane --z_plane_index 2`) and with no Z flag (page 0, H2's record), with the
   flags T1's docstring names; for every nucleus the CSV's GFP mean equals `PlateAnswers` exactly, matched by
   centroid; the field-quality record's best-focus index per field and timepoint equals the answer; `z.plane_indices`
   and `z.planes_total` are as run. This is §8 Q11's rendered multi-well, multi-field, multi-channel Z time lapse.

**Wrong implementation.** (a) A `max` reduction done after the float cast with a different rounding than the
converter's projection (for instance a mean of the top two planes, or a max over float32 of a `uint16` stack
converted with an offset): the byte-for-byte CSV fails. (b) A reduction that skips the auto-threshold reader (§2's
"three readers do not go through `_load_image_group`"): the thresholds differ, and with them the CSV's above-threshold
columns, so (a)'s test catches it only because the pass is left on — which is why `run_plate` must not pass
`--no_auto_threshold`. (c) Best focus chosen per well: the known-answers test fails on the field pair.

**Break it.** In P2's reducer, make `max` read page 0. `test_kept_max_equals_projected[nd2]` must fail with an
`AssertionError` naming the first differing CSV line; `test_zstack_known_answers.py`'s `max` case must fail naming
the nucleus and `7 g` against `1 g`.

**Run.** `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_oracle.py tests/test_zstack_known_answers.py`;
`ALLWELL_TEST_WORKERS=0 scripts/test.sh tests/test_zstack_oracle.py --durations=0` once, to decide the lane (§2:
a fast-lane file that costs tens of seconds is a harness cost); the converter test files the I rows name; the guard
family; `ruff check .`.

**Docs.** ARCHITECTURE.md §6.2a/§6.2b and the OME converter paragraph: one sentence each, that a kept plate run with
`max` measures what the projected plate measured, and the test that holds it. §10.4: the two files' lane.

**Review.** That the oracle compares decompressed CSV text, whole, not a selection of columns. That the list of
field-record keys dropped from the comparison is exactly P3's additions. That no phase channel is in the oracle's
fixtures, and the phase test asserts the difference.

**Files.** new `tests/_zstack_oracle.py`, new `tests/test_zstack_oracle.py`, new `tests/test_zstack_known_answers.py`,
`tests/_lanes.py` (only if the timing moves them to a roster), `_Docs/Markdowns/ARCHITECTURE.md`.

#### T5 — New test files are placed in their lanes, and every new guard has a bite case

Must land first: **T3** and **H7** (the two guards this work adds that read the whole tree), **E1** (the public-data
roster). Lands at the end of stage 1; its rules then hold every stage-2 file as it is written.

**Reproduce first.** Two placement rules exist today and neither reaches this work's files:

1. `tests/test_the_fast_lane_stays_fast.py:474 test_a_nanowell_test_file_joins_a_nanowell_roster` globs
   `test_nanowell*.py` only. Section R's `tests/test_zstack_nanowell_reads.py` and `test_zstack_nanowell_bar.py`
   (R11, N9) are nanowell tests under another prefix: they fall into the fast lane unseen, which is how the fast
   lane once came to spend a third of its time on nanowell tests. (Measured on HEAD: widening that glob to
   `test_*nanowell*.py` finds 15 loose files today — Scatter, Image Table, Multivariate tests that read nanowell
   observations — so widening it is a separate decision, not this row's.)
2. Nothing requires a test that imports the remote test hosts (`tests._fake_remote`, `tests._standin_remote`,
   `tests._hold_cluster`) to be in a gated roster. Measured on HEAD: the two that do and are not in `REMOTE_FILES`
   are both in `NANOWELL_E2E_FILES`/`NANOWELL_FEATURE_FILES`, i.e. in *a* gated roster. `tests/test_zstack_remote.py`
   (P6) and `test_zstack_remote_channel_slot.py` (H6) are this work's candidates.
3. Nothing checks that a guard has a case in `tests/test_guards_bite.py`; its docstring asks for one (lines 1–20).

**Change.** New guard `tests/test_zstack_tests_are_placed.py`, stated over the files this work names
(`tests/test_zstack_*.py` and `tests/test_one_image_reader.py`), decided from their imports and source, not from a
list:

- `test_a_zstack_test_that_reaches_a_remote_host_is_in_a_gated_roster` — a file importing one of the three remote
  helpers is in `REMOTE_FILES` or a nanowell roster.
- `test_a_zstack_nanowell_test_is_in_a_nanowell_roster` — a file that imports `tests._nanowell_synth`, or anything
  under `review.features.nanowell` or `pipeline.nanowell_`, is in `NANOWELL_E2E_FILES` (it renders tiles and
  detects) or `NANOWELL_FEATURE_FILES`, unless it is a full-app file (same exemption regex as line 485).
- `test_a_public_data_test_is_in_its_lane` — a file that calls `tests._public_data.require` is in
  `PUBLIC_DATA_FILES`, and every file in that roster calls it.
- `test_every_zstack_guard_has_a_bite_case` — a file in the set that reads the whole tree (the regex of
  `test_no_guard_is_in_a_lane`, line 497: `python_sources|parsed_sources|root_modules`, plus `parse_source`) is named,
  as a module string, in `tests/test_guards_bite.py`.
- Each rule gets a bite case in `tests/test_guards_bite.py` (a synthetic `test_zstack_x.py` importing
  `tests._fake_remote` and in no roster must fire), so the meta-guard is itself held.

**Tests.** As above.

**Wrong implementation.** (a) A hand list of this work's test files with their lanes: every new file escapes it until
someone edits the list. The rules read imports. (b) A rule that only checks the `test_zstack_` prefix for a roster
entry: a nanowell test named `test_zstack_x.py` is in no roster and passes; the import rule rejects it.

**Break it.** Remove `test_zstack_public_cho.py` from `PUBLIC_DATA_FILES`. `test_a_public_data_test_is_in_its_lane`
must fail naming the file.

**Run.** `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_zstack_tests_are_placed.py tests/test_guards_bite.py
tests/test_the_fast_lane_stays_fast.py`; the guard family; `ruff check .`.

**Docs.** ARCHITECTURE.md §10.4: the placement rules for this work's test files. `tests/_lanes.py`'s module docstring
gains one sentence pointing at the guard.

**Review.** That the rules decide from imports. That the guard is in no roster.

**Files.** new `tests/test_zstack_tests_are_placed.py`, `tests/test_guards_bite.py`, `tests/_lanes.py` (docstring;
and roster lines for any file the guard finds misplaced, each a finding named in the report), `_Docs/Markdowns/ARCHITECTURE.md`.

#### T6 — Datasets written before this work load and run unchanged

Must land first: **P3** (the `z` block and `read_pipeline_info`'s default), **I5** (the record's Z keys and
`dataset_z`), **I1** (the marker's `OMITTED_AT`, so an old done marker still resumes), **P1** (the settings digest
with Z flags that default to `None`), **R1** (`dataset_has_stacks`, `plane_options`).

**Reproduce first.** `tests/test_backwards_compat.py` (129 lines) reads `tests/fixtures/legacy_dataset/`
(`pipeline_info.json`, `measurements_A01.csv`) and asserts the sidecar's defaults
(`test_legacy_pipeline_info_defaults_new_keys`, line 28). It has no `in/` folder, no acquisition record, no
converter marker, no output archive. A dataset **projected at import** by today's converters is indistinguishable
from a 2-D dataset (`spec_I`'s last contradiction): its record and marker have no Z keys. That is the shape every
user's existing converted plate has, and nothing tests it.

**Change.**

1. A committed fixture `tests/fixtures/legacy_projected_dataset/`, generated **once from code before I2 landed**
   (the integration branch at the commit before I2's merge, or `origin/main`): a `write_nd2(n_pos=2, n_t=2, n_c=2,
   n_z=3, width=32, height=32)` file converted by `explode_nd2` as it then was (which projects), then run by
   `process_microscopy.main` as it then was, keeping `in/<well>.zip`, `in/acquisition.json`, the `.aw_converted`
   marker, `out/<well>.zip`, the per-well CSV and `pipeline_info.json`. Keep it small (a few hundred kB). The
   generating commands go in the test module's docstring with the commit used, so it can be regenerated. It is a
   binary fixture committed on purpose: it must be what the old code wrote, which no current code can produce.
2. `tests/test_backwards_compat.py` gains:
   - `test_a_legacy_sidecar_reads_as_no_z_handling` — `read_pipeline_info(LEGACY)` gives `info["z"] ==
     {"handling": None}`, and the same for the projected fixture.
   - `test_a_projected_import_reads_as_two_d` — on the projected fixture: `dataset_z(read_record(in/))` gives
     `z_import is None` (not `"max_projection"`: the old record cannot say so, and nothing may claim it did);
     `convert_marker.z_import_of(dest)` is `None`; `dataset_has_stacks` is `False` and `plane_options` is `[]`; every
     `in/` member has one page.
   - `test_an_old_conversion_still_resumes` — the converter, re-run on the fixture's source with
     `z_import="max_projection"`, reads the old done marker as matching and skips every well (I1's `OMITTED_AT`); with
     `z_import="kept"` it does not.
   - `test_an_old_run_is_reused_by_a_run_without_z_flags` — the settings digest the current code computes for the
     fixture's recorded arguments equals the digest stored in its `pipeline_info.json` / completion seal, so a plain
     re-run reuses every well (P1: flags that default to `None` do not join the digest).
   - `test_an_old_dataset_opens_without_a_z_surface` — through R1's `dataset_dims`, and (Qt-free) `ZView.MEASURED`
     resolving to plane 0 for every well via `resolve` with the default block.

**Wrong implementation.** (a) `read_pipeline_info` returning `None` for an absent block (P3's own wrong
implementation): the first test fails. (b) Reading an old record's missing `z_import` as `"max_projection"`
("it must have been projected"): the record does not say so, and a 2-D source would read the same; the second test
fails. (c) Adding the Z flags to the digest with their `None` defaults spelled out: every old well is re-run; the
reuse test fails.

**Break it.** In P1's digest, include `z_handling=None` explicitly. `test_an_old_run_is_reused_by_a_run_without_z_flags`
must fail with the two digests in the message.

**Run.** `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_backwards_compat.py`; the I-row and P-row test files that
`python scripts/lane_needed.py fast` names; the guard family; `ruff check .`.

**Docs.** ARCHITECTURE.md §5.7 (persistence) or the sidecar section: datasets from before the work read as "no
handling", and a projected-at-import plate reads as 2-D, with the reason. README_WellViewer.md, the converters'
section: an older converted plate cannot say it was projected (one sentence; `spec_I` puts it there too — whichever
row lands second checks the sentence is not duplicated).

**Review.** That the fixture was generated from pre-I2 code (the commit in the docstring is an ancestor of I2's
merge). That nothing in the tests regenerates it.

**Files.** new `tests/fixtures/legacy_projected_dataset/` (files), `tests/test_backwards_compat.py`,
`_Docs/Markdowns/ARCHITECTURE.md`, `_Docs/Markdowns/README_WellViewer.md`.

### 10.13 Section D and W1

These rows change documents and close the work. None of them changes behaviour, so none has a "Break it" in the
mutation sense; each has instead the check that would fail if the document said something the tree does not do.

#### D1 — ARCHITECTURE.md describes the Z work as it now is, in one pass at each stage's close

Must land first: every row of the stage being closed. The rows themselves each carry a **Docs** line and edit the
section they touch as they land; D1 is the reconciliation of those edits, not their substitute. It runs once at the
close of stage 1 and once at the close of stage 2, and is `done` only after the second.

**Reproduce first.** ARCHITECTURE.md is about 28,600 lines (CLAUDE.md says ~8,700: stale, see the contradictions).
Before writing, list every heading the stage's rows edited (`git log --format= -p <stage base>..HEAD --
_Docs/Markdowns/ARCHITECTURE.md | grep '^@@'`) and every new module the stage added (`git diff --name-status --diff-filter=A
<stage base>..HEAD -- '*.py'`).

**Change.**

1. **The module map (§3).** Every new module appears in its package's row with one line of purpose: as the sibling
   specs name them, `pipeline/zstack.py`, `pipeline/zstack_record.py`, `pipeline/zstack_link.py`,
   `pipeline/tiff_codecs.py` (E0), `review/domain/z_view.py`, the Analyze Z-stack controls module and section (P5's
   names), `widgets/step_scrubber.py` and `review/core/z_bar_view.py` (R's names), `datasets/core/z_plane_picker.py`
   (I's name) — use the names the merged rows actually used, read from the tree, not from this list.
2. **The data flow.** One place states the whole chain once — kept at import (§6.2a–c), read and reduced at
   `_load_image_group` and the three readers that bypass it (§2), recorded in the `z` block (§6b), resolved through
   `ZView` in Review (§6.1) — and the other sections point at it rather than restating it.
3. **No history.** Each section describes the code as it is: no "now", "no longer", "was", "new"; `python -m pytest`
   is not run for this but `tests/test_doc_version_sync.py` is, and its `test_no_introduced_in_version_markers`.
4. **Renamed and moved things.** For each rename the stage made, `scripts/rename_sweep_check.sh <old> <new>`; and
   the concept sweep CLAUDE.md §7.5 #6 asks for: grep the document for "max projection", "projected at import",
   "first page", "page 0", "Z planes are dropped" and read each hit against the code (before the work, the docs
   correctly said converters project; after it, a sentence saying so is false unless it names `z_import`).
5. **References to the tracker.** ARCHITECTURE.md:18759 cites `Z_STACK_TRACKER.md`, which D3 deletes: rewrite each
   such sentence to state the fact it pointed at.

**Tests.** No new test. `tests/test_doc_version_sync.py`, the docs lane (`scripts/test.sh` on a docs-only change
runs it), and the guards that read ARCHITECTURE.md (`python scripts/change_scope.py` names them).

**Wrong implementation.** Appending a "Z stacks" chapter that restates what each section should say, leaving the old
sentences about projection in place: two descriptions of one behaviour, one of them false.

**Check.** For every module in step 1's list, `grep -c` its path in ARCHITECTURE.md is at least 1; every grep hit
of step 4's concept words has been read and either matches the code or was rewritten; `grep -n Z_STACK_TRACKER
_Docs/Markdowns/ARCHITECTURE.md` is empty after stage 2's pass.

**Run.** `scripts/test.sh` (docs lane); `ruff check .` is not needed (no code).

**Review.** A reviewer reads the data-flow section against the code path, from `analyze.run_spec._collect_run_spec`
inward, and names any sentence the code contradicts.

**Files.** `_Docs/Markdowns/ARCHITECTURE.md`; `CLAUDE.md` only for the stale line count (one figure).

#### D2 — The manual explains Z stacks, and the help topics point at it

Must land first: P5 (the Analyze card), I8/I9-equivalent rows that add the converters' Z choice (the I rows' names),
R2/R3 (the Z bar), and, at stage 2's close, K's and V's user-visible rows. Same two-pass rhythm as D1.

**Reproduce first.** `_Docs/Markdowns/README_WellViewer.md` has sections "1. Data", "2. Filename schema",
"5. Image correction", "Convert OME/CZI/ND2", "Zip Loose Folder", "CSV output format", the Review pages. No section
mentions Z. `ui/help_topics.py` maps each Analyze section and each page to a manual heading;
`tests/test_help_topics.py::test_every_analyze_section_has_a_topic` fails when an Analyze section has no entry in
`ANALYZE_SECTION_HELP`, so **P5's card fails that test unless P5 adds the entry** (P5's Files omit
`ui/help_topics.py`: a contradiction; P5's worker should add it, and D2 only checks it).

**Change.**

1. A manual section "Z stacks" placed after "2. Filename schema" and before image correction, covering: what a
   stack is in All-Well's terms (one multi-page file per channel, or per-plane files joined at import); the
   choices in the Analyze card and what each measures (`max`, `mean`, `plane`, `range`, `best_focus`, `volume`
   in stage 2), with the rule that best focus is chosen per field and timepoint and that a phase channel takes its
   own plane; the converters' keep-or-project choice and what an older converted plate can and cannot say (T6);
   the Z bar in Review and which pages follow it; what the CSV records (the `z` block keys a user sees, by the
   §10.1 names); the missing-codec message (E0) and what to install.
2. Each section the Z work changed gains its sentence in place (Convert OME/CZI/ND2, Zip Loose Folder, CSV output
   format, Tracking at stage 2), not a pointer only.
3. `ui/help_topics.py`: the Z-stack card's entry names the new heading; any page whose Z bar the manual describes
   names it too if it has a topic entry.
4. Numbering: inserting a numbered section renumbers the ones after it. Check `ui/help_topics.py` and
   `tests/test_help_topics.py` for headings matched by number ("3. Channels", "4. Segmentation" are the first ones
   at risk) and change the topic strings with the headings in the same commit; an unnumbered heading avoids it.

**Tests.** `tests/test_help_topics.py` (every topic resolves to a heading that exists); the docs lane.

**Wrong implementation.** A Z section that lists the CLI flags and nothing about what each choice measures: the
manual is for a person choosing between max and best focus, and the choice changes their numbers.

**Check.** Every value of `--z_handling` in `cli_args.py` and every label in the Analyze card appears in the
section; every help topic resolves.

**Run.** `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_help_topics.py`; the docs lane.

**Review.** A reviewer who has not read the tracker reads the section and says what `max` and `best_focus` would
each give on a plate with cells in different planes; a wrong answer is a finding against the prose.

**Files.** `_Docs/Markdowns/README_WellViewer.md`, `ui/help_topics.py`, `tests/test_help_topics.py` (only if
headings are matched by number).

#### D3 — Reconcile the tracker against the tree, give its deferred decisions a home, and delete it

Must land first: every other row `done` or `declined`, D1's and D2's second pass, and the stage-2 measurements the
tracker waits on (M6, M7, M10).

**Reproduce first.** The tracker is a live document (CLAUDE.md §6.1 #7) and is deleted by the PR that closes its
last row. Three things in it outlive the work and are lost with the file: §9 (deferred rows and the decisions
behind them), the M-row results (M2, M6, M8, M10: measurements that justified choices; D4, which would have
retired the measurement tool, is declined, so the tool stays and its results need a place), and §8's answered
questions that the code now encodes. References to the file outside it, found on HEAD:
`services/zstack_measure.py:4`, `pipeline/zstack_measure.py:3`, `_Docs/Markdowns/ARCHITECTURE.md:18759`; and every
code comment or docstring that cites a row id (`grep -rn "Z_STACK_TRACKER\|tracker row\|row [A-Z][0-9]" --include=*.py`
at the time of D3, read by hand: a bare "E2" can also be a well id).

**Change.**

1. **Reconcile (CLAUDE.md §6.1 #6).** For every item of §3 (the findings) and every row of §7, re-read it against
   the tree — not against the row's state and not against its line numbers — and record in the row: the test that
   holds it, or the reason it is declined. Counts in the header are derived from the rows (rule 3). Any item found
   not done reopens; D3 waits for it.
2. **A home for §9.** The deferred items are decisions with reasons, not history: each goes either into
   ARCHITECTURE.md as a statement of what is not built and why, beside the section it concerns ("volume measurement
   is not offered for … because …"), or into a GitHub issue that the ARCHITECTURE sentence links. Which of the two is
   the user's choice; the spec's default is the ARCHITECTURE statement, with an issue only for items someone means to
   build.
3. **The measurement results.** M2/M6/M8/M10's numbers go into the module docstring of the measurement tool
   (`pipeline/zstack_measure.py`), each with the dataset and the command, since the tool stays.
4. **References.** Rewrite each reference found in "Reproduce first" to state the fact it pointed at; no code or doc
   names the tracker or a tracker row afterwards (`grep -rn Z_STACK_TRACKER` over the tree is empty).
5. **Delete** `_Docs/Markdowns/Z_STACK_TRACKER.md` in the PR that closes the last row, and say so in its body.

**Tests.** The guard family and the docs lane; `tests/test_doc_version_sync.py`. If any test reads the tracker by
path (check with grep before deleting), it is removed or repointed in the same commit.

**Wrong implementation.** Deleting the file with §9 in it: the next person to ask "why is there no volume mode for
the nanowell tab" finds nothing, and the decision is re-made from zero.

**Check.** The grep in step 4 is empty; every §9 item names where it now lives; the reconciliation table in the PR
body has one line per §3 item with its test or reason.

**Run.** The guard family; the docs lane; `scripts/rename_sweep_check.sh Z_STACK_TRACKER ARCHITECTURE`.

**Review.** A reviewer takes ten §3 items at random and finds each one's test in the tree.

**Files.** `_Docs/Markdowns/Z_STACK_TRACKER.md` (deleted), `_Docs/Markdowns/ARCHITECTURE.md`,
`pipeline/zstack_measure.py`, `services/zstack_measure.py`, any file citing a row.

#### W1 — Each row is built by one implementer and accepted by a different reviewer

This is a process row (§10.0); it has no code. It stays open until the last stage's PR is opened.

**What done means for each other row.** A row goes to `done` only when its line in §7 carries `reviewed: accepted
(round N)` written by the orchestrator after the reviewer's acceptance, together with the evidence the row's spec
asks for: the test that fails under the spec's **Break it** mutation, with its failure message quoted. A reviewer's
acceptance without that evidence is not acceptance.

**The rounds.** The implementer works from the row's spec in this file and its siblings; it runs only the files the
spec's **Run** line names (with `ALLWELL_TEST_WORKERS=1` when several implementers share the container, CLAUDE.md
§6.1 #8); it does not run the whole lane. The reviewer is a different agent, given the diff, the spec, and the
instruction to be adversarial: check the **Wrong implementation** named in the spec is rejected by a test, make the
**Break it** edit itself on a scratch worktree, and read every new roster entry's reason. A rejection returns to the
same implementer with the reviewer's findings; after a third rejected round the orchestrator decides the row with
the user rather than starting a fourth.

**What the orchestrator does between rounds.** Merges accepted rows in dependency order (each spec's "Must land
first"); runs the guard family and the lanes the merged rows reach once per round, on the merged commit, and records
which commit the result belongs to (CLAUDE.md §2: a run is evidence only for its tree); starts the next round on rows
that are unblocked and share no files.

**Naming.** No model, vendor or product name appears in the tracker, the specs, commit messages or PR bodies for this
work; the two roles are "implementer" and "reviewer".

**Check for closing W1.** Every `done` row in §7 has its `reviewed:` line; the count of such lines equals the count
of `done` rows; the last stage's PR is open.

**Files.** `_Docs/Markdowns/Z_STACK_TRACKER.md` (row lines only).

## Names this section needs that §10.1 does not rule

- `pipeline/tiff_codecs.py` with `MissingCodecError(ValueError)`, `missing_codec(exc)`, `codec_error(exc, name)` (E0):
  stdlib-only, joins the remote manifest; S1's `read_stack`/`read_plane` and `pipeline/io.py:154` must route decode
  failures through it, and R1's door should surface it on the frame instead of "(no image)".
- `scripts/fetch_public_data.py` with `PublicDataset`, `DATASETS`, `cache_dir()`, `fetch()`, `PublicDataUnavailable`,
  `PublicDataCorrupt` (E1); `tests/_public_data.py` with `require()` and `extract()`.
- Environment variables `ALLWELL_PUBLIC_DATA_DIR` (default `~/.cache/allwell-zstack-data`, the same path M5 uses) and
  `ALLWELL_PUBLIC_DATA_REQUIRED` (CI sets it, turning skip into failure).
- The lane: roster `PUBLIC_DATA_FILES` in `tests/_lanes.py`, marker `public_data`, flag `scripts/test.sh
  --public-data`, gate `public-data` in `scripts/lane_needed.py`, CI job `public-data` with a cache keyed on
  `hashFiles('scripts/fetch_public_data.py')`; `tests/test_the_fast_lane_stays_fast.py`'s hand-enumerated lane
  checks gain the fifth lane.
- `tests/_ctc_score.py` with `detection_matches`, `link_scores`, `seg_score` (E6).
- `tests/_zstack_oracle.py` with `run_plate`, `csv_text`, `label_members` (T4).
- Fixtures `tests/fixtures/zstack_stacks.py` (`StackFile` and the builders), `tests/fixtures/zstack_plate.py`
  (`render_plate`, `PlateAnswers`), `tests/fixtures/legacy_projected_dataset/` (T1, T6).
- The page dataset `"cho"` and builder `cho_plate` in `tests/_page_datasets.py` (E5), beside R14's `stacks`.
- Test files: `test_zstack_codecs`, `test_zstack_public_fetch`, `test_zstack_public_data`, `test_zstack_public_cho`,
  `test_zstack_public_ome`, `test_zstack_public_tracking`, `test_zstack_public_volume`, `test_zstack_ctc_score`,
  `test_zstack_fixtures`, `test_zstack_frame_reads_name_a_view`, `test_zstack_oracle`, `test_zstack_known_answers`,
  `test_zstack_tests_are_placed`.
- T3's rosters `DOORS`, `SHARED_VIEW_SITES`, `ALLOWED`, `_NOT_A_FEATURE`.
- An ARCHITECTURE.md subsection under §10 for the public datasets and their lane (proposed §10.9, "The public
  datasets"; renumber if §10.9 is taken when it lands).

## Contradictions with §7 or §8 found while reading the code

| Row | Tracker says | Code shows |
|---|---|---|
| E0 | `requirements.txt` lacks `imagecodecs` | It includes it through `-r requirements-remote.txt` (line 168; pinned `imagecodecs==2023.9.18` at `requirements-remote.txt:39`), and `all_well.spec:455/719` bundles it. Only the test stack (`tests/requirements-dev.txt`) lacks it; the session hook's presence check (`.claude/hooks/session-start.sh:68`) will not reinstall a cached venv; `tests/_standin_remote.py:615–618` writes a stub `imagecodecs.py`. A decode failure in Review today shows "(no image)" (`review/data/zip_members.py:318–410` → `frame_load.py:145`) with a warning in the log. |
| §4a | CHO zip contents | The zip also holds `01_ERR_SEG`/`02_ERR_SEG` (92 files each), not listed. |
| E2 | Depends on I7 (and earlier rows) | Also needs S1, H1, S2, P1, P3. |
| E3 | I4's converter is `explode_ome` | The function is `explode_ome_tiff` (`pipeline/ome_explode.py:1318`); E3 also needs I1, I5, T4. |
| E6 | Depends on E2 | Also needs K0 (tracking on a reduced field); blocked in this container (no Trackastra; `--track` choices greedy/greedy_nodiv/ilp, `cli_args.py:659`). |
| E7 | Depends on V-rows | Also needs E6 and V1 (Cellpose 3-D). |
| T2 | A separate guard row | Duplicates H7 (`spec_HS`), which writes the same file, liveness test and bite case. Resolved: T2 is delivered under H7 plus a stage-close roster check. |
| T3 | Depends on R2 | Needs R1 and every reader row (R5–R11, N9, G3), or it fails on unconverted sites. |
| T4 | Depends on I2–I4, P2 | Also P3, I5, T1; the synthetic ND2 frames (8 × 8 default) are too small to segment. |
| T5 | — | `test_a_nanowell_test_file_joins_a_nanowell_roster` (`tests/test_the_fast_lane_stays_fast.py:474`) globs `test_nanowell*.py`, so `test_zstack_nanowell_*.py` escapes it; widening the glob catches 15 existing fast-lane files. |
| T6 | Extend backwards-compat tests | A projected-at-import plate cannot be produced by current code once I2 lands: needs a committed fixture generated from pre-I2 code. |
| §8a Q50 | Normalised Tenengrad divides by mean intensity | `pipeline/field_quality.py:51–62` and `spec_HS` S1 divide by image variance. |
| P5 | Files list | Omits `ui/help_topics.py`; `tests/test_help_topics.py::test_every_analyze_section_has_a_topic` fails on the new card without it. |
| D3 | Delete the tracker | Deleting it deletes §9 and the M-row results; references at `services/zstack_measure.py:4`, `pipeline/zstack_measure.py:3`, `ARCHITECTURE.md:18759` must be rewritten first. |
| (CLAUDE.md) | ARCHITECTURE.md is ~8,700 lines | It is ~28,600 lines. |
