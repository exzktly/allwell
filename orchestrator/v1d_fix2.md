# V1d round 2 (review REJECT of zstack/v1d 74f20b53d)

Work on zstack/v1d from 74f20b53d; merge origin/zstack/v1b (its latest) first if V1b has moved. One commit, push
zstack/v1d. ALLWELL_TEST_WORKERS=1; touched files + guard family; ruff. Never git checkout/reset in mutation scripts.

1. seeds_outside_mask is a PER-NUCLEUS count everywhere (orchestrator ruling): the number of kept nuclei that grew
   no cell on any plane. Today the linked path counts plane seeds (one per plane per nucleus), so with nucleus 1
   inside the cytoplasm and nucleus 2 outside on two planes it logs "2 of 2 watershed seed voxel(s) …" with a
   nucleus denominator. Fix segment_seeded_linked's count and its log sentence; test asserts 1 for linked.
   Keeps pipeline/field_quality.py:539's docstring true.
2. A test that tells `3d` from `linked` by structure, through process_image_group: reuse _dim_plane() via _run —
   under 3d the stack's one threshold leaves the dim plane with no voxels; under linked it keeps its own threshold.
   Assert values (voxel count or mean). Mutation M1 (segment_seeded_group sends 3d to segment_seeded_linked) must
   fail it after fix 1.
3. Anisotropic EDT sampling: an anisotropic fixture (e.g. z 5 µm, xy 0.65 µm) asserting the expected partition by
   value. Mutations: drop `sampling=` from segment_seeded_volume, and swap its axes — each must fail.
4. Duplication:
   - The 2-D seeded function calls _log_seeding with a unit word ("seed(s)" / "seed voxel(s)") instead of its
     inline copies (stardist.py ~668–695); 2-D text stays byte-identical — pin it with a test reading the logged
     line.
   - One helper in pipeline/ for the cytoplasm-token check, called by zstack_volume.segment_seeded_group and
     process_microscopy._segment_image_group (lines ~949–958); one error message.
   - The per-plane top-hat stack written twice → one helper.
   Re-run the reviewer's 2-D oracle (/tmp/claude-0/s/965629431244/scratchpad/v1d_mut/oracle.py) after the refactor:
   0 mismatches.
5. ARCHITECTURE seeded-watershed bullet (~line 25025): under linked, a plane with no slice of a nucleus gets no
   cytoplasm (cytoplasm above/below a nucleus is lost under linked, grown under 3d); define seeds_outside_mask as
   a per-nucleus count.
No reader of seeds_outside_mask is built here (held for the user as a later row).
6. (added after V1c's review) V1c makes VOLUME_PEAK_FACTOR a dict keyed by peak_key, and peak_key will RAISE for a
   `3d` plan with no key. Merge origin/zstack/v1c (once its round 2 is pushed; ask the orchestrator if it is not
   yet) and add a measured "seeded_3d" key (tracemalloc, whole-group peak over input bytes, smallest realistic
   group: nucleus + cytoplasm + one fluorescence channel) with the figures in its comment, and peak_key's branch
   for the seeded engine. Resolve the conflicts in zstack_volume.py, cli_args.py help, ARCHITECTURE by keeping both
   rows' content.
