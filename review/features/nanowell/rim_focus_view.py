"""The text of the Nanowells page's rim focus controls (``_section_controls``): **Rim focus** (on / off) and the fraction
of the well's sharp rims a nanowell must reach, as a percentage.

A mirror of the Cell Gating panel's nanowell focus switch, never a setting of its own: both write the dataset's QC
parameters (``QCParams.exclude_soft_nanowells`` / ``nanowell_focus_fraction``) through the controller's
``set_rim_focus``, so the cells of an out-of-focus nanowell leave every tab (``NW_Focus_Pass``) when the nanowell
leaves this page. ``review.domain.nanowell_rim_focus`` decides which nanowells are out of focus.
"""

from __future__ import annotations

RIM_FOCUS_TIP = (
    "Leave out a nanowell at any timepoint where its own rim was out of focus — its tile was soft while others in "
    "the well were sharp. Each nanowell's rim sharpness is measured by every nanowell run (the focus column of "
    "nanowells/<well>.csv), so this needs no re-run.\n\n"
    "A nanowell is out of focus when its rim is less sharp than this percentage of the sharpest tenth of its "
    "well's rims at that timepoint. There it has no count, confluence or fluorescence, no fold change from or to "
    "it and no growth rate through it; the Array view hatches it with dots, the nanowell's detail names it, and the "
    "figure's note counts what was left out.\n\n"
    "Not seen: a timepoint blurred evenly everywhere (nothing sharp to compare with), and a nanowell whose rim "
    "could not be fitted (no rim focus; kept, and counted in the note).\n\n"
    "The same switch as Cell Gating's \"Exclude out-of-focus nanowells\": ticking either ticks both, and the cells of "
    "an out-of-focus nanowell leave every tab in Review — Plotting, Scatter, histograms and exports — not only this "
    "page.")
