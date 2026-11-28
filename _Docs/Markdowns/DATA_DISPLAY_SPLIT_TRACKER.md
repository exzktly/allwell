# Data / Display / Style split — remediation tracker

Live state for moving Review's controls onto the inspector tab their effect
belongs to. Deleted by the pull request that closes its last row.

The rule every row is judged by:

* **Data** — changes which cells or wells are counted, or the numbers computed
  from them: filters, subsets, gates, pooling, the replicate unit, statistics,
  the image a measurement or crop is read from.
* **Display** — how the computed values are shown: layout, axes and scale,
  ranges, colour encoding, overlays, highlighting.
* **Style** — the figure's export look (``export_style``).

| # | Page | Control | From | To | State |
|---|---|---|---|---|---|
| 1 | Bar Plots | Pooled | Display | Data (Statistics) | done — `test_data_controls_are_not_on_display.py[Bar Plots]`, failed on the old placement |
| 2 | Bar Plots | Significance + label mode | Display | Data (Statistics) | declined — the brackets annotate results of tests run on the Statistics tab; no number changes (reason at the site in `barplot/tab_view.py`) |
| 3 | Bar Plots | Error band + Spread: FOV | Display | Data (Statistics) | done — same test, `sem` / `fov` banks |
| 4 | Line Graphs | Error band + Spread: FOV | Display | Data (Statistics) | done — same test[Line Graphs]; Display slot is now the placeholder |
| 5 | Response Curves | Error band + Spread: FOV | Display | Data (Statistics) | done — same test[Response Curves]; Display slot is now the placeholder |
| 6 | Scatter (aggregate) | Error band | Display | Data (Statistics) | done — same test[Scatter Plot] |
| 7 | Heat Map | Rep-set avg | Display | Data (Statistics) | done — same test[Heat Map]; the Heat Map gains the shared SEM/FOV toggles, which already governed its Show ± error |
| 8 | Scatter (cells) | Apply gates | Display | Data (band) | done — same test[Scatter Plot], moved to the band |
| 9 | Cell Browser | Source: Raw/Corrected | Display | Data (Source panel) | done — same test[Cell Browser]; band scope labelled *Image* (the sidebar already has a *Source* menu) |
| 10 | Image Review | Stage: Raw/Flat-field/… | Display | Data (Stage panel) | done — same test[Segmentation], a Data row `Stage: Corrected ›` |
| 11 | Spatial | band scope named "Display" | — | renamed "Summary as" | done — renamed; no test (a label) |
| 12 | Heat Map | Color map | Display | — | declined — a colour map encodes values, which is Display; Style is the export look |
| 13 | Image Review | Colours (boundary/selected/tint) | Display | — | declined — overlay colours are how overlays are drawn, which is Display |
| 14 | Heat Map | Label ticks from sample map | Display | — | declined — which labels name the axes is presentation, which is Display |
| 15 | Image Table | its own Style panel | Style | — | declined — the table is the page's figure, so its own style panel is the Style tab |
| 16 | all | a guard that holds rows 1–10 | — | test | done — `tests/test_data_controls_are_not_on_display.py`, 7 pages + the Statistics row's summary, each watched failing |
