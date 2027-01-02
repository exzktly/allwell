"""What the local ``pipeline_info.json`` gives back to the one a remote run's fetch brings home.

The sidecar a remote run fetches is written on the host, which had none of this plate's earlier local state: it holds
no user-edited blocks (:mod:`pipeline.sidecar`) and no ``tracking`` block for the tracks an earlier run left here. So
the fetch reads those from the local sidecar just before it is replaced (:func:`fetch_over_sidecar`) and puts them back
after (:func:`restore_prior_blocks`). The tracking block follows the rule the pipeline applies on this computer
(:func:`pipeline.tracking_launch.carry_tracking_block_into`: kept while ``tracks/*_record.json`` exist).

This lives in its own module because ``services/remote_fetch.py`` is line-budgeted.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple

from pipeline.sidecar import read_user_blocks, restore_user_blocks
from pipeline.tracking_launch import carry_tracking_block_into, read_tracking_block
from pipeline.zstack_record import merge_fetched_cell_gating, merge_fetched_z_block, read_prior_z_block
from util.aw_safe import swallowed
from util.retry_io import retry_io

_logger = logging.getLogger("allwell.remote_fetch")

__all__ = ["PriorBlocks", "fetch_over_sidecar", "read_prior_blocks", "restore_prior_blocks"]


class PriorBlocks(NamedTuple):
    """The local sidecar's blocks a fetch must not lose."""

    user: dict
    tracking: dict | None
    #: The ``z`` block, whose ``page0_wells`` names wells the host's run cannot know about (``{"handling": None}``
    #: when there was none).
    z: dict = {"handling": None}      # read_prior_z_block's: also its ``z_previous`` and ``no_z_block`` marker


def read_prior_blocks(info_path: Path) -> PriorBlocks:
    """Read the blocks of the local sidecar, before the fetch replaces it."""
    return PriorBlocks(read_user_blocks(info_path), read_tracking_block(info_path),
                       read_prior_z_block(info_path))


def fetch_over_sidecar(info_path: Path, pull: Callable[[Path], bool]) -> tuple[PriorBlocks, bool]:
    """*pull* the host's sidecar and put it at *info_path*; the blocks it replaced, and whether it arrived.

    It is pulled beside the local one, and the local blocks are read once it is here, just before it takes their place:
    a download can take minutes, and what Review saves meanwhile is in the local file."""
    arriving = info_path.with_name(f"{info_path.name}.arriving")
    try:
        pulled = pull(arriving)
        prior = read_prior_blocks(info_path)
        # What an interrupted transfer left is not the host's sidecar.
        if pulled and arriving.exists():
            try:
                retry_io(lambda: os.replace(arriving, info_path), what=info_path.name, path=info_path)
            except OSError as exc:
                _logger.warning("The fetched %s could not take the local one's place, which is as it was: %s",
                                info_path.name, exc)
                pulled = False
    finally:
        try:
            arriving.unlink(missing_ok=True)
        except OSError:
            swallowed(f"could not remove {arriving}")
    return prior, pulled


def restore_prior_blocks(info_path: Path, prior: PriorBlocks, local_output_dir: Path,
                         log_fn: Callable[[str], None], *, measured_wells=()) -> None:
    """Put *prior* back into the fetched sidecar, and say what was put back.

    *measured_wells* are the wells the host reported finished: the earlier ``z`` block's page-0 wells are kept except
    for those (``pipeline.zstack_record.merge_fetched_z_block``).
    """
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
