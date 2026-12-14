# V1 words for the 9am questions (d078db78b)
- Volume segmentation row options for Cellpose: "Native 3-D" / "Each plane, stitched" (others keep "3-D watershed" / "Each plane, linked").
- Row tooltip: "How the cells are segmented in a whole volume: as one 3-D watershed, or plane by plane with the pieces that overlap joined into one cell. Cellpose does it in its own 3-D mode, which is much slower, or on each plane with the masks stitched."
- Whole volume tooltip: "Segments and measures each cell as one 3-D object. The classical segmenter, the seeded watershed and Cellpose can do it in 3-D; StarDist segments each plane and joins the pieces that overlap."
- Preflight native: "Cellpose in 3-D takes about 38 minutes to 1.7 hours for each field on an NVIDIA L4, and holds about 22.1 GB of memory and 4.5 GB of GPU memory at a time."
- Preflight stitched: "Cellpose on each plane, stitched, takes about 67 seconds to 2 minutes for each field on an NVIDIA L4, and holds about 1.8 GB of memory and 2.0 GB of GPU memory at a time."
- Restore note: "This run asked for the native 3-D. <reason> The plane-by-plane options are shown." (awkward; propose "This run used Cellpose in 3-D, which this dataset cannot use: <reason> …")
- Run log: "No GPU memory could be read; the number of wells in parallel is fitted to host memory alone."
Departure to put to user: no 'needs the Z step' refusal for Cellpose (greys native 3-D, falls back to stitched) — Q36 premise changed by Q134.
