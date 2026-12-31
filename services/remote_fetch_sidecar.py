"""What the local ``pipeline_info.json`` gives back to the one a remote run's fetch brings home.

The sidecar a remote run fetches is written on the host, which had none of this plate's earlier local state: it holds
no user-edited blocks (:mod:`pipeline.sidecar`) and no ``tracking`` block for the tracks an earlier run left here. So
the fetch reads those from the local sidecar before it is replaced (:func:`read_prior_blocks`) and puts them back
after (:func:`restore_prior_blocks`). The tracking block follows the rule the pipeline applies on this computer
(:func:`pipeline.tracking_launch.carry_tracking_block_into`: kept while ``tracks/*_record.json`` exist).

The host's claim that a combined run's segmentation frames were flat-fielded is taken out again while results from before
it remain here (:func:`pipeline.correction_shortfall.claim_flatfielded_input`).

This lives in its own module because ``services/remote_fetch.py`` is line-budgeted.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple

from pipeline.correction_shortfall import FLATFIELDED_INPUT_KEY, claim_flatfielded_input, read_prior_qc
from pipeline.sidecar import read_user_blocks, restore_user_blocks
from pipeline.tracking_launch import carry_tracking_block_into, read_tracking_block
from pipeline.zstack_record import merge_fetched_cell_gating, merge_fetched_z_block, read_prior_z_block
from util.json_write import try_write_json_atomic
from util.well_token import canonical_well_label

__all__ = ["PriorBlocks", "read_prior_blocks", "restore_prior_blocks"]


class PriorBlocks(NamedTuple):
    """The local sidecar's blocks a fetch must not lose."""

    user: dict
    tracking: dict | None
    #: The ``z`` block, whose ``page0_wells`` names wells the host's run cannot know about (``{"handling": None}``
    #: when there was none).
    z: dict = {"handling": None}      # read_prior_z_block's: also its ``z_previous`` and ``no_z_block`` marker
    qc: dict | None = None            # ``correction_shortfall.read_prior_qc``: what says whether older frames were flat-fielded


def read_prior_blocks(info_path: Path) -> PriorBlocks:
    """Read the blocks of the local sidecar, before the fetch replaces it."""
    return PriorBlocks(read_user_blocks(info_path), read_tracking_block(info_path),
                       read_prior_z_block(info_path), read_prior_qc(info_path))


def _withdraw_flatfielded_claim(info_path: Path, prior_qc: dict | None, local_output_dir: Path, *, measured_wells,
                                incremental: bool, csv_prefix: str) -> bool:
    """Drop the host's flat-fielded-segmentation claim when this computer keeps results from before it.

    The host only saw what was uploaded, so its sidecar says nothing about the wells (or, on an incremental run, the rows)
    kept here. Returns whether the sidecar was rewritten.
    """
    try:
        info = json.loads(info_path.read_text(encoding="utf-8"))
        qc = info["qc_options"]
        claimed = FLATFIELDED_INPUT_KEY in qc
    except (OSError, ValueError, KeyError, TypeError):
        return False
    local = {canonical_well_label(p.name[len(csv_prefix) + 1:].split(".")[0])
             for p in Path(local_output_dir).glob(f"{csv_prefix}_*.csv*")}
    older = incremental or bool(local - {canonical_well_label(w) for w in measured_wells})
    if not claimed or FLATFIELDED_INPUT_KEY in claim_flatfielded_input(qc, prior_qc, partial=older, force=True):
        return False
    return try_write_json_atomic(info_path, info)


def restore_prior_blocks(info_path: Path, prior: PriorBlocks, local_output_dir: Path,
                         log_fn: Callable[[str], None], *, measured_wells=(), incremental: bool = False,
                         csv_prefix: str = "measurements") -> None:
    """Put *prior* back into the fetched sidecar, and say what was put back.

    *measured_wells* are the wells the host reported finished: the earlier ``z`` block's page-0 wells are kept except
    for those (``pipeline.zstack_record.merge_fetched_z_block``). *incremental* and *csv_prefix* are the run's, for
    telling whether results from before it remain here.
    """
    if _withdraw_flatfielded_claim(info_path, prior.qc, local_output_dir, measured_wells=measured_wells,
                                   incremental=incremental, csv_prefix=csv_prefix):
        log_fn("[remote] left segmentation_frames_flatfielded out of pipeline_info.json: results from an earlier run "
               "remain here.\n")
    if merge_fetched_z_block(info_path, prior.z, measured_wells=measured_wells):
        log_fn("[remote] kept the wells of the local pipeline_info z block that this run did not measure.\n")
    if merge_fetched_cell_gating(info_path, prior.user.get("cell_gating"), prior.z):
        log_fn("[remote] kept the local cell_gating: your thresholds and gates stand, and the host's estimates replaced "
               "only automatic values.\n")
    restored = restore_user_blocks(info_path, prior.user)
    if restored:
        log_fn(f"[remote] restored local pipeline_info block(s) the fetched "
               f"sidecar did not carry: {', '.join(restored)}\n")
    if carry_tracking_block_into(info_path, prior.tracking, Path(local_output_dir) / "tracks"):
        log_fn("[remote] kept the local pipeline_info tracking block: earlier runs' tracks are still here.\n")
