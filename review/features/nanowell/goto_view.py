"""The texts of the Nanowells page's **Nanowell** box and **Origin** button (specs, ``_section_controls``): go to one
nanowell on any view (``_goto_controller``).

One control in one place on every view — the first of the band's viewing controls — so the same address goes to the same
nanowell whichever view is open. Greyed, saying why, on the one view with no nanowell to go to (Array QC).
"""

from __future__ import annotations

TIP = ("Go to one nanowell: type its address and press Enter. Write it as the addresses are drawn, q,r (for\n"
        "example -2,3), or as a ring label such as 3.7, and lead it with a well to go to another well: B04 2,-1.\n"
        "The nanowell is selected on every view: its plots over time and its crops open in the site detail, and the\n"
        "Distribution and Array views ring it. The Array view zooms onto it; the Identity view's Distance map, Blink\n"
        "and Side by side zoom onto it and keep it as you change the timepoint, the well or the mode, with a ring\n"
        "where each timepoint puts the address and a cross where the other timepoint's address of that name lands.\n"
        "Clear the box to take the Identity view back to its whole view.")
DIAGNOSTICS_TIP = TIP + ("\n\nDiagnostics draws the central square and its match, not the array: the nanowell is selected "
                           "but not zoomed onto there.")
ORIGIN_TIP = "Go to the origin: nanowell 0,0, the centre of the array the addresses count from (ring 0)."
