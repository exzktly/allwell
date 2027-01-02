# Fix round 1 for A45 (branch claude/quality-a45, from ecfa7706c)

A55 is accepted. A45 is rejected with two blocking findings. Read /tmp/allwell-handoff-notes/A45/review1.md; the reviewer's
probes are in /tmp/allwell-handoff-notes/A45/probes/ (copy into tests/ and set PROBE_OUT to run them; do not commit them).

## Blocking
B1. The other window's undo is reversed silently. `as_read.seen` keeps every earlier content of a file as "ours" until a
    later one is seen on disk, and `_known` / `ds.wrote` never forget. So when window 2 puts a value back to one window 1
    once had, window 1 replaces it. The question must be "is the file as I last saw or left it?", not "did I ever have this
    content?". Close both routes: `seen`, and `_known` in `_both_changed` and in `may_replace` for a file noted ABSENT.
B2. A regression. The queued write has no check at the write, and window 1 then takes the older value on disk as window 2's
    work; because `read_as` equals window 1's own value, saving that section again keeps the old value for good.

Suggested shape, to be judged against the code: decide at the write, on the writer thread, not when the save is queued. The
job carries the sections this window changed (and the value each had when last read or landed); the writer reads the file's
bytes, merges those sections into them, copies first what both changed, writes, and reports back what landed through the
existing queued signal. `read_as` moves only when a write has landed or a loader has read, never when a save is queued. That
closes both halves, and it also takes the parsing and the marks off the UI thread.

## Not blocking, same round
1. A reset or a copied-in setting that equals the value read at opening (None included) is an edit made by the person, and
   reaches the file: QC reset (`reset_scopes.py:184`), `recipe.py:227-230`.
2. A failed write heals on the next save of any section, as before this row.
3. When both changed a section and the other window removed or emptied it, say so, although there is nothing to copy.
4. `cell_overrides.json`: `_state_mark` costs 325 ms of about 1 s at 100,000 excluded cells on the UI thread. Less, if it is
   cheap to do.
5. `remote_fetch_sidecar.py`: the `os.replace(arriving, info_path)` is unguarded; use `_io._retry_on_permission_error` (or its
   Qt-free equivalent, since services may not import review) and report a failure rather than raising out of `verify()`.
6. Tests for the two surviving mutations: `keep_copy.py:212-213` (the same copy announced twice) and `:344` (a file that
   vanished: this window's stale copy of a section must not replace a value carried on from the other window).

## Must stay true
One window alone: no copy, no message, the file equal to the window, nothing parsed twice. Turn the reviewer's random
sequences (one window, and two windows with saves in flight and a slowed writer) into tests that stay under ten seconds each.
For two windows the property is: after every step that has landed, each value anyone saved is in the file or in a copy, and
nothing anyone removed has come back.
Cases to run by name: the four rows of B1; B2 with a write slowed to 0.5 s; each with sections, cell exclusions and cell sets;
a file that vanishes; a dataset switch with writes queued; the agent's checked writes as the third writer.
