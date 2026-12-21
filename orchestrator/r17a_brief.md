# R17a — Side views on the Segmentation page (stage 3, first slice of R17)

Spec sources: the tracker row R17 and §8a Q161-Q164 (`_Docs/Markdowns/Z_STACK_TRACKER.md`), and the design
review's mock-up 1 in /tmp/claude-0/s/965629431244/scratchpad/ux3d_report.md (section "Mock-up 1 — Option A",
and Options A/B in §2). The drawn design is the "A · Side views" frames of the canvas
https://claude.ai/artifact/WwWpdXRC2sUV6Zcb72BESy (you cannot open it; the report has every number).

Build, on the **Segmentation page only** (Playground, Tracking film and Batch Export are R17b, a later row):
1. A Qt-free compute module (`review/domain/` or the feature's `collect.py`/`*_compute.py`, per ARCHITECTURE §3
   naming) that, from the field's stack reader (reuse `review/data/frame_load.read_for_field` / `review/domain/z_view.py`
   ZView/ZRead — never a new stack reader), the crosshair (x, y, plane) and the shown XY region, returns the XZ and YZ
   images (mode *cut*: the row/column through the crosshair; mode *max*: max over the shown region's rows/columns)
   and, for whole-volume runs, the matching cuts of the 3-D label volume (for outlines). Pure numpy; unit-tested.
2. The Z stretch rule (Q161): strips are drawn at true µm aspect (pixel size and Z step from the run's record /
   `util/acquisition_record` — reuse the existing readers), stretched by the smallest integer factor that brings a
   strip to at least 96 px, only when true scale is under 96 px; the factor and the true spacing are printed on the
   figure (`Z stretched ×3` / `true: 2.0 µm per plane`). No stretch → `Z at true scale`. A dataset with no recorded Z
   step: draw with one plane = one pixel-width and print `Z spacing unknown: one plane per pixel row` (stated, never
   silently treated as true scale — CLAUDE.md §7 design rule).
3. The renderer (matplotlib, `renderer.py` naming): one figure with XY, YZ to its right and XZ under it, shared axes,
   a crosshair in the accent colour with a small gap at the centre, the plane line in YZ/XZ, outlines per the app's
   existing conventions (cells on the shown plane solid, footprints dashed off-plane, selected cell accent 2 px), the
   corner text block (stretch, true spacing, x/y, plane). Colours from `ui.theme` tokens only.
4. Controls (Segmentation page): a checkable **Side views** button, and a **Side views show** choice with
   `Cut through the crosshair` / `Max over the shown region`; clicking the XY image moves the crosshair; the Z bar's
   plane drives the plane line; **Follow selected cell** (on by default) centres the crosshair on the selected cell.
   A 2-D dataset shows no button; a one-plane field shows it disabled with the Z bar's sentence `This field has one plane.`
   State on the feature's typed state object; one arrow on any menu button (CLAUDE.md §7.12).
5. Status line: `Side views cut through x 1,204, y 688. Click the image to move the cut; , and . change the plane.`
   (max mode: `Side views show the brightest value over x 900–1,500, y 400–1,000.`)
6. Phone layout: only the XZ strip under the image (no YZ), stretch text in its corner, and the Controls sheet row
   `Side view: XZ under the image (YZ needs a wider screen)`. Declare forms per CLAUDE.md §3 (no class-name sniffing).
7. Tests: compute (cut and max against hand-built arrays; stretch rule at 15, 95, 96, 200 px true heights; unknown Z
   step); one test through the real Segmentation page builder that presses the Side views button, clicks the image,
   steps the plane and asserts the drawn axes' data and the printed stretch text (boundary, not internals — §7.4);
   a phone-size test through the real builder that YZ is absent and the sheet row says why. Name the wrong
   implementation each test rules out (§7.8). Break it: make the stretch always 1 and watch the stretch test fail.
8. Docs: README_WellViewer (Segmentation page) and ARCHITECTURE (the new module and figure). New user-visible strings
   above are approved; any other new string goes in your report for approval, not in the code silently.
