# H9f round 4 (review: ACCEPT WITH SMALL FIXES of zstack/h9f 7b649166c)
1. review/data/zip_members.py ~367 `_held_page` writes "(it holds planes " + plane_words(held) -> "planes planes 3 to 5".
   Drop the literal; make tests/test_zstack_cut_planes.py ~299 match the whole sentence.
2. Q96 "so the number matches the plate": review/features/nanowell/controller.py ~877 passes wells=data.wells, which is
   only the current selection (load_nanowell_data(..., wells=sorted(wells)) ~613). Pass every well with a table
   (data.available) or the dataset's well_paths. Rebuild the controller test's fixture so the selection is smaller than
   the plate (not a SimpleNamespace with hand-set wells).
3. analyze/z_stack_section.py ~30: _UNOFFERED["volume"] = HANDLING_WORDS["volume"] gives "This run measured Whole volume
   (3-D), …" mid-sentence. Use handling_phrase("volume"); update tests/test_zstack_card.py ~424.
4. Q97 one sentence: Analyze's problem line (~347/358) uses PLANES_DIFFER = planes_differ_note(None) + instruction ("of
   those that were acquired") while the card note says "of the 11 that were acquired". Analyze appends the instruction to
   planes_differ_note(state.z_acquired); keep PLANES_DIFFER for the pipeline (no count there). Test the two match.
5. Leftovers: review/domain/z_view.py ~142 docstring "planes 3–9" (en-dash) -> rule's form; pipeline/czi_explode.py
   ~425-426 picks "plane"/"planes" by hand around _plane_numbers: call plane_list(i + 1 for i in held).
6. plane_list edge cases: an empty list returns "planes " — make it raise or return "" consistently with its callers
   (say which in the docstring); duplicates give "3, 3 to 4" — dedupe.
