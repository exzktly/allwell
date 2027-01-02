# A45/A55 review 1 at ecfa7706c — running notes
Leaning REJECT A45. Measured with real shells (tests/test_zz_probe_a45.py in reviewer worktree):
1. BLOCKING. as_read.seen keeps every earlier content of a file as "ours" until a later look. W1 excludes cells 11 then 22; W2 opens, un-excludes 22 (file bytes == W1's earlier write); W1 excludes 33, or just saves -> 22 is excluded again, no copy, no message. Same: deleted cell set comes back; persistence.json field exclusion undone by W2 comes back when W1 saves only its line order (seeded case). as_read.py:37-46, keep_copy.py:203-205, 348.
2. Race made permanent: W1's ratio save queued, W2 saves line order before it lands, W1 saves another section -> W1's ratio gone from file, and saving ratios again leaves the old (read_as says unchanged). _take_over keep_copy.py:406.
3. W1 resets QC (None) while W2 saved QC: file keeps W2's, window shows default, nothing said.
4. cost: cell_overrides GUI-thread save 20k cells ~130 ms, 100k ~0.8-1.2 s, state_mark 22/325 ms of it.
5. One window alone: 25 random sequences x 80 steps (two datasets, switches, 10% failed writes, background writer, removals): 0 copies, 0 messages, file == memory. Clean.
6. Two windows random (40 seqs x 60): collateral restores (finding 1) turned up by chance in 2 seeds (crop cleared by the other window came back on an exclusion save).
7. Close: same view -> no copy; both changed wells -> one copy, whole persistence.json of the first.
8. Base comparison (b20a0b42e, same probe): findings 2 and 3 are REGRESSIONS: at base W1's ratio ends in the file (also when W2's queued write lands over it, W1's next save of anything puts it back); now it stays gone for good, re-saving included, no copy/message. Finding 1 lost at base too (aim not met, not worse). Also failed-save-then-foreign: base heals on next save, now only when that section is saved again.
9. Fetch: cut-off/absent/leftover fine; a pull that raises leaves .arriving, next fetch cleans it. Crop drag 2 s = 4 writes, 15 ms each at 2.25 MB.
10. Race frequency (tests/test_zz_probe4): W1 ratio debounced, W2 line order debounced 0-500 ms later, write slowed: 0 s -> 0/14 lost; 0.15 s -> 4/14; 0.5 s -> 14/14 lost; re-saving ratios restored 0 of them. No copy, no message. _writer.py documents ~1 s autosaves on the lab share. BLOCKING (regression: permanence).
Mutations running: /tmp/claude-0/s/397635251236/scratchpad/mut.txt
Verdict: REJECT A45 (1, 2/10), A55 ACCEPT with minors. Probes in probes/.
