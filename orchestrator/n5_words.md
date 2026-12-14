# N5 words for the 9am questions (from implementer report, 452e7b598)
- RIM_NOT_APPLIED_NOTE: "Whole volume: the cell count is made on the stack as imaged, not divided by the empty-nanowell template, which exists on the plane the wells were located on only"
- SEAM_NOT_MEASURED_NOTE: "{n} nanowell(s) lie on a seam between tiles: fused sites are not yet measured in a Whole volume run"
- empty-well per channel: "{channel}: a Whole volume run needs a floor level for each plane, which the empty well's one level is not"
- planes mismatch: "{channel} on tile {owner} holds {n} plane(s) and the phase channel holds {m}: a Whole volume run needs every channel to hold the same planes."
- missing plan: "A Whole volume nanowell run needs its volume plan (the Z step and pixel size it measures at), and this run carries none."
- missing stack: "Tile {owner} has no phase stack to measure in a Whole volume run."
- README bullet under Nanowells output files (see report).
Deviations to put to user only if review upholds: seam sites unmeasured until G2; reported background = mean of per-plane floors.
