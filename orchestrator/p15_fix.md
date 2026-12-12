# P15 round-1 fix list (Opus review REJECT); user ruling Q79: refuse and reload
Branch zstack/p15 at dfb95da48. Merge claude/kind-hypatia-zqnzam (latest) in first.
1. The refusal notice is overwritten within a second by the gating pass's own status lines ("Applying cell gating — well N of M", "Cell gating applied."). Make it outlast the pass (post it when the pass ends, or a notice in the Cell Gating tab the pass does not overwrite). Test through the real handler cell_gating_on_threshold_frac_on_change after the pass settles (qtbot wait), asserting the notice is what remains. Reviewer probe: /tmp/claude-0/s/965629431244/scratchpad/p15probes/test_zz_p15_probe2.py.
2. Add a normal-sequence test through the real handler: three edits in a row all land; Reset analysis (clear) then an edit lands; an unrelated pipeline_info key rewritten then an edit lands; none refused. Must fail when _note_sidecar_block is deleted after the write in save_to_pipeline_info and when it is deleted in clear_from_pipeline_info. Reviewer probe: /tmp/claude-0/s/965629431244/scratchpad/p15probes/test_zz_p15_probe.py.
3a. Record sidecar_seen from the same block that was applied in load_from_pipeline_info (no second read), and from on_disk in _sidecar_moved_under_review.
3b. Set sidecar_seen before calling restore_gating_block.
3c. Neutral wording: "This dataset's cell gating changed on disk after it was opened here. Review now shows the saved values and your last edit was not saved; make it again if you still want it."
4. README Cell Gating section: one line on the refused edit. Wrap the ARCHITECTURE line like the surrounding prose.
Mutate each fix, record the failing test. ALLWELL_TEST_WORKERS=1 via scripts/test.sh. Do not push.
