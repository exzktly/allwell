### 3a. Z stack — how a stack is measured

**What a stack is.** A Z stack is the set of planes the microscope took at successive focus depths of one field, channel
and timepoint. All-Well holds it as one multi-page image per channel and field, or, for a source that wrote one file per
plane, as per-plane files that [Zip Loose Folder](#zip-loose-folder) joins into one multi-page image per channel and field.
Segmenting and quantifying work on one flat image, so a run first turns each stack into one: that choice is **Measure on**
below, and it decides the numbers, because the same cell reads differently on a maximum, a mean, one plane or the sharpest plane.
The converters ([Convert OME-TIFF](#convert-ome-tiff), [CZI](#convert-czi), [ND2](#convert-nd2)) either keep every plane
(the default) or project the stack when they write it, and a projection made there cannot be undone; the keep-or-project
choice is described under each converter.

**Choosing between max, mean, best focus and one plane.** Take a plate where the cells of some fields sit at plane 3 of 11
and the cells of others at plane 8, and where some fields hold cells at both depths:

| Measure on (card) | `--z_handling` | Image the field is measured on | On that plate |
|---|---|---|---|
| **Max projection** (default) | `max` | each pixel is its brightest value through the planes considered | Every cell is in the image whatever its depth, each near its in-focus brightness. Out-of-focus light from the planes above and below is in it too, so outlines are blurrier and a dim cell next to a bright one reads brighter than it is on any one plane. The choice when you want every cell counted and depth does not matter. |
| **Mean projection** | `mean` | each pixel is its average through the planes considered | Every cell is in the image, but a cell lit in a few planes is averaged with the many planes where it is dark, so it reads dimmer and deeper stacks read dimmer still. Intensities are only comparable between runs over the same planes. |
| **Best-focus plane** | `best_focus` | for each field and timepoint, the one plane the segmentation (nuclear) channel is sharpest on | Each field is measured on its own sharpest plane, so a field at plane 3 and a field at plane 8 are each in focus. A field holding cells at both depths is measured on one of them: the cells at the other depth are out of focus or missed. The choice when depth differs between fields and each field holds one layer. |
| **One plane** | `plane` with `--z_plane_index` | the same plane in every field and timepoint | Fields whose cells sit at another depth are measured out of focus. The choice only when you know the cells all sit at that plane, or want a plane compared on purpose. |

The sharpest plane is scored on the nuclear (segmentation) channel alone, once for the field and timepoint, and every other
channel is measured on that same plane, so the mask and the readout are never on different planes of the same cell. The score
is the variance of the image's Laplacian of Gaussian (sigma 3 pixels) divided by the plane's variance, which does not reward a
dim plane for its noise. A **phase** or label-free channel takes its own best-focus plane under **Max projection**, **Mean
projection** and **Best-focus plane**, because a projection of phase contrast is not an image anyone reads. **Planes** and
**Use every nth plane** limit which planes every choice considers, including the search for the sharpest one.
A field whose sharpest plane is the first or last plane considered is flagged in QC Triage, because focus may lie outside
the planes considered.

