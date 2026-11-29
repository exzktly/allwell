"""What the Subset page holds, as one typed object.

The page kept its source and destination, its filename schema and separator, its Edit in place choice and the
destination of its last run in widgets and loose attributes, and every method that changed one hand-set the others
(show the destination, grey the schema, show the Open button). They are fields here; the controls are rendered from
specs (``datasets.subset.controls``) and one binder keeps them on this state. The two folders are kept equal to the
page's ``widgets.path_field.PathField``s, which own what a path says about itself (a refused folder, a queued job's
pending output).

The pickers for wells, timepoints, FOVs and channels are not here: their entries follow the source dataset, and the
page builds them from it.
"""

from __future__ import annotations

from dataclasses import dataclass

from util.schema import DEFAULT_SEP


@dataclass
class SubsetState:
    """The Subset page's settings and what it knows of its source."""

    source: str = ""
    destination: str = ""
    #: The typed filename schema of an in-only source ("" reads the acquisition record).
    schema: str = ""
    separator: str = DEFAULT_SEP
    #: Edit in place: remove what is unticked from the source's own archives instead of copying the rest.
    in_place: bool = False
    #: The source holds only ``in/`` (a converted plate not yet analysed): the controls for one are offered.
    raw: bool = False
    #: The interrupted in-place edit the source holds (``.aw_subset_in_place``'s contents), or ``None``.
    interrupted: dict | None = None
    #: A subset is running: its inputs are locked.
    running: bool = False
    #: The destination of the last successful run, which the Open button opens; empty when no run has finished
    #: since the source last changed or a run started.
    dest_root: str = ""

    @property
    def finishing(self) -> bool:
        """The page is offering only to finish an interrupted in-place edit."""
        return self.raw and self.interrupted is not None

    @property
    def editing_in_place(self) -> bool:
        return self.raw and self.in_place
