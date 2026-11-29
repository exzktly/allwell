"""What the Validate & Repair page offers after a check, as one typed object.

The page used to keep this in the enabled and visible flags of its two follow-up buttons and in a ``_dataset_root``
string, and every method that touched a report re-set the buttons by hand. They are fields here; the buttons are
rendered from specs (``datasets.validate.controls``) and a binder keeps them on this state. The dataset folder is a
field too, kept equal to the page's ``widgets.path_field.PathField``, which owns what the field says about the path.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class ValidateState:
    """The follow-ups the last check offers."""

    #: The dataset folder chosen for the next check.
    dataset: str = ""
    #: The dataset root of the last report: what *Complete this run in Analyze* hands to Analyze.
    root: str = ""
    #: The last report found something to repair (``DatasetReport.repairable``).
    repairable: bool = False
    #: The last report listed findings at all (a greyed *Apply repairs* beside findings says why).
    has_findings: bool = False
    #: The last report found a run to complete: missing (field, timepoint) pairs, or a well with images and no
    #: measurements file.
    needs_completion: bool = False

    def clear(self) -> None:
        """Withdraw both offers: a dataset was picked or a check was started or failed, and the report they
        belonged to is no longer the page's."""
        self.root = ""
        self.repairable = False
        self.has_findings = False
        self.needs_completion = False
