"""The ``tracking`` block of a fetched ``pipeline_info.json``, kept from before the fetch.

A remote run's sidecar is written on the host, which had no earlier wells of this plate to carry the block from, so a
fetch that overwrote the local sidecar would drop the settings an earlier run's tracks were made with. The block is
read before the sidecar is fetched and put back after it, by the same rule the pipeline applies on this computer
(:func:`pipeline.tracking_launch.carry_tracking_block_into`: kept while ``tracks/*_record.json`` exist).
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from pipeline.tracking_launch import carry_tracking_block_into, read_tracking_block

__all__ = ["carry_fetched_tracking_block", "read_prior_tracking_block"]


def read_prior_tracking_block(info_path: Path) -> dict | None:
    """The local sidecar's ``tracking`` block, to be read before the fetch replaces the sidecar."""
    return read_tracking_block(info_path)


def carry_fetched_tracking_block(info_path: Path, prior: dict | None, local_output_dir: Path,
                                 log_fn: Callable[[str], None]) -> bool:
    """Put *prior* back into the fetched sidecar when the plate still holds tracks; say so when it did."""
    kept = carry_tracking_block_into(info_path, prior, Path(local_output_dir) / "tracks")
    if kept:
        log_fn("[remote] kept the local pipeline_info tracking block: earlier runs' tracks are still here.\n")
    return kept
