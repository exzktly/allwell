# V1c round 3 (review of 0a8c797f8: ACCEPT WITH SMALL FIXES) — tests and one doc sentence

On zstack/v1c from 0a8c797f8. One commit, push. ALLWELL_TEST_WORKERS=1; touched files + guard family; ruff. Mutations on
copies, restored by cp.

A. tests/test_zstack_classical3d.py::test_a_nucleus_cut_by_the_first_plane_keeps_its_seed measures nothing: mutation
   `maximum_filter(..., mode="constant", cval=1e9)` (suppresses every seed near the border) still passes, because with
   no seed anywhere the half-ball falls into the connected-components fallback. Add a second, interior ball so a
   border-excluding rule gives a marker-present watershed and the half-ball gets no label. Prove the mutation fails.
B. The 2-D oracle never reaches the no-marker fallback: mutation `_label(mask).astype(np.int32)` →
   `mask.astype(np.int32)` in _watershed_from_seeds passes all tests. Add the reviewer's case to the oracle's
   fixtures: a 40×40 image with two 4×4 blobs within 5 px of the edge (mutant [0 1], base [0 1 2]). Prove it.
C. Pin the 3×3×3 connectivity of plateau labelling: add to test_a_box_is_one_cell an 11-plane box rotated 45° in XY
   (16 px wide, 50 px long): 1 seed with 26-connectivity, 25 with 6. Mutation: ndi.label default structure → fails.
D. In 3-D the no-seed fallback cannot happen (the global distance maximum always equals its window maximum). Reword
   segment_classical_3d's docstring (~line 84) and ARCHITECTURE.md (~line 25030) so they no longer say a volume with
   foreground but no seed becomes its 3-D connected components; say the fallback is reached from 2-D only.
E. Add the one-line roster test: set(PEAK_KEY_3D) == BUILT_3D and every PEAK_KEY_3D value is a key of
   VOLUME_PEAK_FACTOR.
F. Docstring note (no code change): two equal-radius touching balls whose distance maxima tie exactly are split in 3-D
   where 2-D's min_distance may merge them; state it in segment_classical_3d's docstring as measured
   (/tmp/claude-0/s/965629431244/scratchpad/r2/dumb.py).
