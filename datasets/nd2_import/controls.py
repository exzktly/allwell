"""The Convert ND2 page's controls as specs (``ui.controls``).

The form is the one every packed-scan converter asks (``datasets.core.packed_form``); this module says what is ND2's own:
the source is one file, the well labels come from the position names, and two tooltips talk about positions.
``view.Nd2ImportPage`` renders the specs into its layout and keeps them on a binder over a
:class:`datasets.core.packed_form.PackedFormState`. Hand-built, and why: the timepoint picker and the well picker (they
follow the file).
"""

from __future__ import annotations

from collections.abc import Callable

from datasets.core.packed_form import packed_specs
from ui.controls.spec import ControlSpec

WELL_SOURCE_LABELS = {"file": "The file's own position names", "grid": "A plate grid I set below"}


def build_specs(*, pick_source: Callable, source_rule: Callable, pick_dest: Callable,
                dest_rule: Callable) -> dict[str, ControlSpec]:
    return packed_specs(
        source_label="ND2 file", pick_source=pick_source, source_rule=source_rule, pick_dest=pick_dest,
        dest_rule=dest_rule, well_source_labels=WELL_SOURCE_LABELS, folders="Folders",
        fovs_tip=("Leave blank to use the positions the file holds per well. Only a grid-mapped file needs this set, "
                  "and then only when its positions do not divide evenly by themselves."),
        stride_tip=("Leave blank to convert every timepoint. Set 3 to convert the first and then every third one "
                    "after it, which is how a densely-sampled timelapse is converted at a coarser resolution "
                    "without re-acquiring it. The kept timepoints keep their own names, so t0, t3, t6 stay three "
                    "hours apart in Review."))
