# E5 round 2 (review REJECT of zstack/e5 9d5ee6dec)

Work on branch zstack/e5 (fetch it; continue from 9d5ee6dec; first merge origin/claude/kind-hypatia-zqnzam).
The full review is the reviewer's report; items below are what to do.

1. BLOCKING. tests/_page_datasets.py `prepare`: the cho Image Table preset sets
   active_channels = {"nuc"}; the table's channel tokens are upper case (NUC, NUC+SEG), so the
   grid is six identity-less "(no image)" cells ("generated 0 of 6"). Use {"NUC", "NUC+SEG"}.
   Make the mistake fail a test: after image_table_generate in prepare, assert every cell has a
   well and a channel (ctx.runtime.image_table.cells) AND the status line reads "generated N of N".
   Prove it: with {"nuc"} the new check fails with an AssertionError naming the dataset.
   Reviewer's repro: /tmp/claude-0/s/965629431244/scratchpad/e5r/repro.py
2. tests/_page_datasets.py public_data_missing (~line 106) catches only pytest.skip.Exception. Under
   ALLWELL_PUBLIC_DATA_REQUIRED=1, require raises Failed (and PublicDataCorrupt), out of the module-scoped
   all_cases fixture, so all 35 non-cho cases error. Catch pytest.fail.Exception and PublicDataCorrupt
   too; carry ("skip"|"fail", reason); `rendered` calls pytest.skip / pytest.fail for the cho cases only.
   Test it cheaply (no render): monkeypatch require to raise each, check the classification.
3. tests/_public_data.py fetch_module: puts the module in sys.modules before exec_module finishes, so a
   second thread gets a half-built module; a failed exec leaves it registered. Add a module-level
   threading.Lock around the load, and sys.modules.pop on failure. One cheap test (two threads, a slow
   fake module, or exec failure leaves nothing registered). Keep asking once per dataset before the pool;
   change the comment so it no longer blames the helper.
4. Docs, re-measured honestly:
   - CLAUDE.md:167 headline "~62 minutes with two workers" — state the total for six datasets, saying
     which part was measured with one worker (cho 2,224 s, PARALLEL_CASES=3) and which with two.
   - CLAUDE.md:474 check-in "its 62 minutes plus margin" -> the new figure.
   - CLAUDE.md:175 "except the `stacks` dataset's Z bar" -> name cho too.
   - ARCHITECTURE.md ~28392 "~62 minutes … 141 tests" -> 42 cases × 4 + 1 = 169 (re-count with
     --collect-only; report the count you get).
5. Optional: tests/_page_tour.py::_plane_two's `kind == "cho" and name == "smFISH"` exemption — derive it
   from EMPTY rather than restating it, if small.
6. After 1: re-run ONLY the cho cases: `ALLWELL_PAGE_SHOTS=$S/e5shots ALLWELL_TEST_WORKERS=1
   scripts/test.sh tests/test_every_page_renders.py -m "" -k cho --timeout=3600` (~37 min). Open the
   two Image Table PNGs (desk, phone-upright) and confirm a real labelled cell grid. If the page's
   findings change now it has content, report them; do not silence a new finding without saying why.
Run only touched files + guard family with ALLWELL_TEST_WORKERS=1. Commit with the standard trailer,
push origin zstack/e5, hand back the commit and what each item measured.
