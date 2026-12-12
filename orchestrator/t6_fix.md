# T6 round 2 fixes (review of fd3e2a639)
1. BLOCKING tests/test_backwards_compat.py:234: read_record already adds in/, so read_record(PROJECTED / "in") reads
   nothing and the test is vacuous. Use dataset_z(read_record(PROJECTED)) and assert the record was found (not None, and
   its timepoint count). Confirm the mutation 'dataset_z defaults a missing z_import to max_projection' now fails it.
2. Keep the generating machine's scratch paths in the fixture (byte-faithful); no change.
3. Docstring: the disc is 149 px (area_px 149), not 154.
4. Move the ARCHITECTURE paragraph to the persistence section (§5.7) / the sidecar section the spec names.
5. Optional but wanted: add the commoner interrupted state — in-progress marker only, no done marker, one well missing —
   and assert a resumed max-projection run writes the missing well and leaves the others' bytes/mtimes alone.
Run tests/test_backwards_compat.py, the guard family, ruff; push origin zstack/t6; report commit, totals, mutation result.
