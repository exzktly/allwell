# Sample datasets and a diagnostic run — UI design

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
