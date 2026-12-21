"""Every read of the bounded row cache, enumerated from the syntax tree (tracker M3).

The row cache (``review/data/row_cache.py``) holds the wells that fit its memory
budget, not necessarily the plate. Code that iterates ``dataset.cache`` — or asks
it for a well without loading one — therefore sees the held wells only, and on a
plate larger than the budget a reader that means "every well" undercounts with no
error at all: the Statistics tab's median turned NaN that way for any well evicted
between two reads.

So the readers are a roster, keyed by the **function** that reads (the site, not
the file — CLAUDE.md §7.5 #10), each with why reading only the held frames is
right there. A new reader fails this test until it is listed with its reason; a
listed reader that no longer exists fails it too, so the roster cannot outlive
its sites. A reader that means the plate goes through ``get_rows``, one well at a
time, or through the per-well summaries — and needs no entry.
"""

from __future__ import annotations

import ast

from tests import _track_build
from tests._repo_scan import parse_source, python_sources, rel

#: ``path::function`` → why that function may read only the held frames.
_HELD_ONLY_READERS: dict[str, str] = {
    "review/core/idle_memory.py::release_idle_memory": (
        "Empties the cache when the app goes idle: the held frames are exactly what it gives back."),
    "review/data/data_loading.py::get_rows": "The lazy read itself: a held frame is returned, a missing one loaded.",
    "review/data/population_gate.py::_release": (
        "After a size-class rewrite failed part-way, drops the held frames so each is read back under the new rule: "
        "the held frames are exactly the ones the failed rewrite may have left half-written."),
    "review/data/data_loading.py::load_and_project": "Stores the frame it has just read, pins and re-measures it.",
    "review/data/data_loading.py::_read_making_room": (
        "On a MemoryError, releases the held frames for one retry and names what was held in the error."),
    "review/data/cell_pool.py::cells_upper_bound": (
        "A row count per well: the summary's, else a held frame's length, else the well is read."),
    "review/data/narrow_rows.py::narrow_rows": (
        "One well: a held frame is returned as held, and a missing one read narrowly from disk."),
    "review/data/narrow_rows.py::well_column_names": (
        "One well's column names: a held frame's columns, and a missing well's from its Parquet schema (else read)."),
    "review/data/data_loading.py::held_wells_note": "Counts the held wells, to say when a readout covers only them.",
    "review/core/background_read.py::wells_not_held": (
        "Asks which wells are not held, to decide whether a view's draw would read from disk and so go to a worker."),
    "review/data/observations.py::_occupied_in": (
        "One well: a held frame is counted as held, and a missing one read as its two address columns from disk."),
    "review/features/tracking/controller.py::_refresh_after_write": (
        "One well: after a correction is written, projects the new tracks onto the well's frame only when that frame "
        "is held. A well that is not held is projected by the registered cache projector (`register_cache_projector`) when it is next read, from the store "
        "this function has just invalidated, so loading it here would read a well from disk only to project what the "
        "next read projects anyway."),
    "review/features/lineplot/controller.py::_nuclei_counted": (
        "The Line Graphs status line's included count, refreshed on every redraw: counts the held wells through "
        "df_included_mask, takes an unheld well's total from its summary, and says the included count does not "
        "cover it rather than reading it from disk."),
    "review/features/image_browser/image_table/_hover_mfi.py::_lookup_context": (
        "One well: copies a held frame on the GUI thread so the hover thread never reads one being rewritten; "
        "a missing one is read from disk by the thread, into its scratch cache."),
    "review/data/cache_projectors.py::drop_verdict_column": (
        "A projector walk: a verdict switched off is dropped from the held frames, and an evicted frame is "
        "re-projected from the same switch when it is read again."),
    "review/data/cache_projectors.py::project_verdict_column": (
        "A projector walk over the held frames; every frame read later is projected on load."),
    "review/data/field_exclusions.py::apply_field_exclusions_to_cache": "A projector walk, as above.",
    "review/features/tracking/_mask_projector.py::apply_mask_edits_to_cache": (
        "A projector walk, as above: it writes the mask edits onto the held frames in place and a frame read later is "
        "projected on load."),
    "review/features/tracking/_mask_projector.py::refresh_well": (
        "One well: after its mask edits changed, drops the held frame (if any) and reads it again, so the projector "
        "writes onto the original values; a well that is not held is projected when it is next read."),
    "review/data/track_join.py::apply_tracks_to_cache": (
        "A projector walk, as above: it assigns the track columns onto the held frames in place, by position, "
        "and a frame read later is projected on load."),
    "review/data/fov_selection.py::apply_fov_selection_to_cache": "A projector walk, as above.",
    "review/data/field_quality_cache.py::apply_field_quality_to_cache": "A projector walk, as above.",
    "review/data/focus_gate.py::apply_focus_gate_to_cache": "A projector walk, as above.",
    "review/data/well_repository.py::rows_or_none": (
        "The named cache-only lookup, for a projector writing onto the frame load_and_project has just stored "
        "and pinned (the gating projector). Statistics used it to read rows and now reads through `rows`, "
        "because a cache-only read of an evicted well answered None."),
    "review/data/focus_gate.py::dataset_has_focus_column": (
        "Whether the dataset carries the focus column: every well's summary answers it; without summaries any "
        "held frame does, since the column is written for every row of a run or for none, and an empty cache "
        "answers None (unknown), never 'no'."),
    "review/data/border_gate.py::dataset_has_border_column": (
        "Whether the dataset carries the border-contact column, the same question and the same answer as "
        "dataset_has_focus_column: summaries first, else any held frame, and an empty cache answers None."),
    "review/features/image_browser/playground/controller.py::_focus_caveats": (
        "The same question as dataset_has_focus_column, asked of any held frame; nothing held says nothing."),
    "review/features/spatial/collect.py::_sample_loaded_df": (
        "Picker discovery from any well's columns: a held frame first, else the first well read through "
        "get_rows, so an empty cache does not read as an empty dataset."),
    "review/features/qc/controller.py::qc_excluded_count": (
        "The QC row's live 'flagged' readout, recomputed on every debounced keystroke: it counts the held "
        "frames, and the readout appends held_wells_note when they are not the plate."),
    "review/features/crop/controller.py::_crop_effect_counts": (
        "The crop's status line, counted over the held frames; both lines that print it append held_wells_note."),
    "review/features/home/cell_gating/controller.py::cell_gating_refresh_included_count": (
        "'Included for analysis', counted over the held frames; the line appends held_wells_note."),
    "review/features/smfish/tab_view.py::_smfish_refresh_app_cache": (
        "Re-reads each HELD well through load_and_project after the smFISH write-back rewrote its CSV, so it "
        "carries every verdict layer again. An evicted well needs nothing: its next read sees the new file, whose "
        "fingerprint invalidates the Parquet cache, and is projected like any other read."),
    "review/core/dataset_state.py::begin_load": "Clears the cache on a dataset swap.",
    "review/core/channel_state_controller.py::_sample_frame": (
        "Channel detection reads column names and the first row's channel token, shared by every well of a run: "
        "a held well answers it without a read, and with none held the first well is read through get_rows."),
    "review/core/load_controller.py::_open_wells": (
        "Reads the cache's eviction count and description to stop loading rows once the plate stops fitting."),
    "review/core/channel_state_controller.py::set_active_metric": (
        "Checks the first held frame for the new metric's column and clears the cache when it is missing (a "
        "stale cache). Any held well answers that; with none held there is nothing stale to clear."),
    "review/persistence/reset_scopes.py::clear_curation": "Clears the cache so frames reload without overrides.",
    "review/persistence/reset_scopes.py::_clear_saved_cells": (
        "Clears the cache so frames reload without the excluded set's Saved_Cells_Pass."),
    "review/persistence/reset_scopes.py::_clear_gating": (
        "Clears the cache so frames reload ungated; restore_gating_block forgets the applied gating first, so a "
        "well read before the restarted pass runs is not re-gated with the cleared configuration."),
    "review/data/well_summary.py::well_summaries": (
        "Summarises a held frame for a well that has no stored summary — a supplement to the summaries, which "
        "cover every opened well, never a substitute for them."),
    "review/runtime_app.py::_invalidate_dataset_cache": "Clears the cache.",
}


def _is_row_cache(node: ast.AST, in_dataset_state: bool) -> bool:
    """``dataset.cache`` in any spelling: the attribute, or ``getattr(dataset, "cache", …)``."""
    if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "getattr"
            and len(node.args) >= 2 and isinstance(node.args[1], ast.Constant) and node.args[1].value == "cache"):
        owner = node.args[0]
    elif isinstance(node, ast.Attribute) and node.attr == "cache":
        owner = node.value
    else:
        return False
    if isinstance(owner, ast.Attribute):
        return owner.attr == "dataset"
    if isinstance(owner, ast.Name):
        return owner.id in ("dataset", "ds") or (in_dataset_state and owner.id == "self")
    return False


def _readers() -> dict[str, int]:
    found: dict[str, int] = {}
    for path in python_sources():
        name = rel(path)
        if name.startswith("tests/") or name == "review/data/row_cache.py":
            continue
        tree = parse_source(path)
        in_state = name == "review/core/dataset_state.py"
        for fn in ast.walk(tree):
            if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            hits = sum(1 for node in ast.walk(fn) if _is_row_cache(node, in_state))
            # Count each site once, at its innermost function: an outer function's
            # walk also visits its nested functions' nodes.
            nested = sum(1 for inner in ast.walk(fn) if inner is not fn
                         and isinstance(inner, (ast.FunctionDef, ast.AsyncFunctionDef))
                         for node in ast.walk(inner) if _is_row_cache(node, in_state))
            if hits - nested:
                found[f"{name}::{fn.name}"] = hits - nested
    return found


def test_every_reader_of_the_row_cache_is_on_the_roster():
    unlisted = sorted(set(_readers()) - set(_HELD_ONLY_READERS))
    assert unlisted == [], (
        "These functions read the bounded row cache directly. It holds the wells that fit its budget, not the "
        "plate: read every well through get_rows (or the per-well summaries), or add the function to "
        "_HELD_ONLY_READERS with why the held frames are what it means:\n  " + "\n  ".join(unlisted))


def test_the_roster_describes_real_sites():
    from tests.test_track_feature_removable import _inside

    # An entry for a file the Tracking feature owns describes nothing in a build that deleted the feature (row J14):
    # the join is the only such entry, and only a file that is *absent* from disk is let off, never one that is present.
    gone = {entry for entry in _HELD_ONLY_READERS
            if _inside(entry.split("::")[0]) and not _track_build.in_this_build()}
    stale = sorted(set(_HELD_ONLY_READERS) - gone - set(_readers()))
    assert stale == [], f"These roster entries no longer read the row cache; remove them: {stale}"


def test_the_scan_sees_each_spelling_of_the_cache():
    def hits(source, in_state=False):
        return sum(1 for n in ast.walk(ast.parse(source)) if _is_row_cache(n, in_state))

    assert hits("ctx.state.dataset.cache.items()") == 1
    assert hits("dataset.cache.get(label)") == 1
    assert hits("self.cache.values()", in_state=True) == 1
    assert hits("self.cache.values()") == 0
    assert hits("ctx.state.stats_cache.cache[key]") == 0
    assert hits('getattr(ctx.state.dataset, "cache", None) or {}') == 1
    assert hits('getattr(ctx.state.stats_cache, "cache", None)') == 0
