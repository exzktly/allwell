"""Whether a folder is a dataset the Sample Data page's code made, and the settings the page suggests for it.

The catalogue is the Datasets pane's (``datasets/demo_data/catalogue.py``). The Analyze pane, which imports nothing from that
pane, asks here for an agent's run what the page hands to the Analyze form for a person's.
"""

from __future__ import annotations

from pathlib import Path

from util.schema import DEFAULT_SCHEMA, DEFAULT_SEP


def sample_in(folder: Path) -> str | None:
    """The sample whose dataset *folder* is, by the answer key its making writes last."""
    # heavy: would load numpy, tifffile
    from datasets.agent_sample import sample_of

    return sample_of(folder)


def names_in(folder: Path) -> dict | None:
    """The filename layout of the sample in *folder*. A sample has All-Well's own, and its names alone do not always say so."""
    return {"schema": DEFAULT_SCHEMA, "separator": DEFAULT_SEP} if sample_in(folder) else None


def suggested(sample_id: str | None) -> dict | None:
    """The run options the page suggests for the sample, in the pipeline's own spelling, or ``None`` when it has none."""
    # heavy: would load numpy, tifffile
    from datasets.agent_sample import suggested_options

    return suggested_options(sample_id) if sample_id else None
