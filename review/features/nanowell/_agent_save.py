"""``agent.save_nanowell_settings``: the Nanowells page of the open dataset, set as a person sets it.

The settings go through the page's own controls (``_agent_page``), on a copy of the page as the dataset has it saved, so
they have the page's limits and reasons. Only the page's ``nanowell`` block of ``persistence.json`` is written, and of it only
what the settings changed; every other block, and what the block holds besides, stays as it is in the file.

``before`` is the block as the file held it. Passed back as ``restore`` it is written back, so a person's own settings can be
put back. An agent's own figures and tests never read them: each request starts from All-Well's defaults.
"""

from __future__ import annotations

import copy
from pathlib import Path

from agent import open_windows
from agent.protocol import Refused, SavedNanowellSettings, SaveNanowellSettings, jsonable
from agent.settings import Settings
from review.domain.plot_members import plot_replicate_sets
from review.persistence import _doc, member_names
from review.persistence import nanowell as page_io
from review.persistence.checked_update import ABSENT, ChangedUnderneath, replace_blocks
from ui.controls import spec as k
from ui.controls.spec import ControlSpec

from . import _agent_data as nd
from . import _agent_page as ap
from . import controls
from .collect import nanowell_dir, nanowell_wells
from .state import NanowellState

#: Controls of the page whose value is not in its saved block, or is not an agent's to choose there.
KEPT_ELSEWHERE = {
    "subset_choice": "which nanowells the page shows is for the person to choose on the page. Give rules with a figure or test.",
    **dict.fromkeys(("rim_focus", "rim_pct"), "it is a quality filter of the dataset and changes every count. save_cell_rules "
                                              "saves it, as the quality filters nanowell_focus and nanowell_focus_percent."),
    "popout_source": "it follows what is clicked on the page.",
}


def save_nanowell_settings(ctx, params: SaveNanowellSettings) -> dict:
    """Save what *params* asks for and answer with ``before``, ``after`` and the changes, or :class:`Refused`."""
    nd.need_nanowell_run(ctx)
    was = _block(ctx)
    dataset = str(ctx.state.dataset.data_dir)
    if params.restore is not None:
        new, changes = _restored(params, dataset), None
        if new == was:
            raise Refused("The page's settings are as they were before that change already, so nothing was saved.")
    else:
        new, changes = _changed(ctx, params, was)
    open_windows.refuse_if_open(ctx.state.dataset.data_dir)
    _write(ctx, was, new)
    page_io.load_from_data_dir(ctx)
    return jsonable({"saved_to": str(_doc.path_for(ctx.state)), "before": SavedNanowellSettings(dataset, was),
                     "after": SavedNanowellSettings(dataset, new), "changes": changes, "restored": params.restore is not None,
                     "note": open_windows.SAVED})


# ── the change ───────────────────────────────────────────────────────────────
def _restored(params: SaveNanowellSettings, dataset: str) -> dict | None:
    want = params.restore
    if params != SaveNanowellSettings(restore=want):
        raise Refused("restore puts back everything as it was, so it cannot be combined with another change.")
    if want.dataset != dataset:
        raise Refused(f"restore holds the settings of {want.dataset}, and the dataset that is open is {dataset}.")
    if want.settings is not None and not set(want.settings) & set(NanowellState().to_config()):
        raise Refused("restore is not the before of an earlier answer: it holds no setting of the Nanowells page.")
    return copy.deepcopy(want.settings)


def _changed(ctx, params: SaveNanowellSettings, was: dict | None) -> tuple[dict, list[dict]]:
    """The block with the settings of *params* in it, and each that is other than it was."""
    if not params.settings:
        raise Refused("Nothing was asked for: name settings, as list_settings gives them for this kind, or an earlier answer's before.")
    held = member_names.for_nanowell(ctx, was or {})
    page = _page(ctx, params.kind, held)
    settings = Settings(ap.PAGE, lambda: _sources(page), {}, ap.WITHHELD | KEPT_ELSEWHERE)
    before, block_before = settings.values(), page.st.to_config()
    settings.need_offered(params.settings)
    settings.apply(params.settings)
    after, block_after = settings.values(), page.st.to_config()
    # A dataset with nothing saved opens on the page's defaults, its default Subset among them, and one with a block that
    # names no Subset shows every nanowell. So the first block written is a whole one.
    page_opens_on = NanowellState()
    base = held if was else {**block_before, "view": page_opens_on.view, "popout_source": page_opens_on.popout_source}
    new = {**base, **{key: value for key, value in block_after.items() if value != block_before[key]}, member_names.MARK: True}
    offered = settings.offered()
    changes = [{"name": name, "label": offered[name].label(), "was": before.get(name), "is": value}
               for name, value in after.items() if name in before and value != before[name]]
    if block_after == block_before:
        raise Refused("The page has these settings already, so nothing was saved.")
    return new, changes


def _page(ctx, kind: str, held: dict) -> ap.AskedPage:
    """The page as the dataset has it saved, on the view *kind* is of, over the dataset's groups or else each of its wells."""
    about = ap.KINDS[kind]
    data = nd.read_tables(ctx, _with_tables(ctx))
    groups = {s.name: [w for w in s.wells if w in data.wells] for s in plot_replicate_sets(ctx)}
    groups = {name: wells for name, wells in groups.items() if wells}
    grouped = {w for wells in groups.values() for w in wells}
    st = NanowellState()
    st.apply_config(held)
    shown = ap.fresh_state(data, groups, about)
    st.view, st.popout_source = shown.view, shown.popout_source         # what can be set depends on what is shown
    st.data = data
    st.given_groups = groups | {w: [w] for w in data.wells if w not in grouped}
    return ap.AskedPage(ctx, st, about)


def _with_tables(ctx) -> list[str]:
    folder = nanowell_dir(Path(ctx.state.dataset.data_dir))
    return [] if folder is None else [w for w in nanowell_wells(folder) if w in ctx.state.dataset.well_paths]


def _sources(page: ap.AskedPage):
    """What of the page is kept in its block: a request's own sources without the plots' shared coloring."""
    def on_this_view(spec: ControlSpec) -> str:
        return "" if spec.place.home == k.BAND else ap.absent_from(page.about, spec)

    for source in ap.sources_of(page):
        if isinstance(source.store, controls.NanowellStore) or source.store.__class__ is ap.ExcludedStore:
            yield ap.with_absent(source, on_this_view)


# ── the file ─────────────────────────────────────────────────────────────────
def _block(ctx) -> dict | None:
    """The page's block as this process read it, ``None`` for none."""
    doc, dataset = _doc.read(ctx.state), ctx.state.dataset
    if dataset.persistence_doc_foreign or dataset.persistence_doc_degraded:
        raise Refused("This dataset's persistence.json cannot be read by this version of All-Well, so nothing can be saved "
                      "in it.")
    return copy.deepcopy(doc.get(page_io.SECTION))


def _write(ctx, was: dict | None, new: dict | None) -> None:
    path, block = _doc.path_for(ctx.state), ABSENT if new is None else new
    blocks = {page_io.SECTION: block}
    if not path.exists():
        blocks = {"schema_version": _doc.SCHEMA_VERSION, **blocks}
    try:
        replace_blocks(ctx, path, blocks, {page_io.SECTION: ABSENT if was is None else was}, create_missing=True)
    except ChangedUnderneath as exc:
        raise Refused("The Nanowells page's saved settings were changed by another program since the dataset was opened here, so "
                      "nothing was saved. Open the dataset again first.") from exc
    except OSError as exc:
        raise Refused(f"persistence.json could not be written, so nothing was saved: {exc}") from exc
    doc = _doc.read(ctx.state)       # what this process read stays what the file says
    if new is None:
        doc.pop(page_io.SECTION, None)
    else:
        doc[page_io.SECTION] = new
