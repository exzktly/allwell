# I15 round 2 (review: ACCEPT WITH SMALL FIXES of zstack/i15 9067f0f54)
1. Tiles that DISAGREE on the step now read "the source states no Z step" on the uncut path too:
   pipeline/converter_record.py ~107-111 and pipeline/czi_acquisition.py ~375-385 — _agreed returns None for different
   steps, that None becomes z_step_acquired_um, and effective_z_step(None, …) writes the stepless reason (probe: tiles at
   0.3 and 0.5 µm, uncut -> 'the source states no Z step'). Record a distinct reason when tiles/files state steps that do
   not agree ("the tiles state different Z steps" — CZI may say files), keeping the stepless reason for "every tile states
   none". ONE shared helper used at both sites. Test through build_record and the CZI builder: 0.3 + 0.5, uncut and
   strided, exact sentence.
2. util/acquisition_record.py ~712-716 merge_plate_records: stepless kept plate + 0.3 µm plate -> z_step_um None,
   z_step_reason None (the indistinguishable state this row removes); also old no-reason uncut stepless + new stepless ->
   None. After the key loop: if merged z_step_um is None and z_step_reason is None, set "the merged plates do not state one
   Z step" when either side stated a step, else "the source states no Z step". Tests in tests/test_zstack_merge_plates.py
   for both; validate_record must accept the result.
3. The row asks where Pipeline info shows the reason, and today nothing displays z_step_reason (Pipeline info, Home and
   the readouts read z_step_um only). Show it: wherever Pipeline info (and Home's run parameters, if it shows the step)
   prints the Z step as "not recorded", append the record's reason in the shared wording style (e.g. "Not recorded (the
   source states no Z step)"); go through util/z_words / the existing Z-row helpers, not a hand string. Test the row text
   for a stepless record and for the merged case. Update ARCHITECTURE and the README's Pipeline info description. A
   stepless projection still shows a null step with no reason: say so in the docs (no fix).
