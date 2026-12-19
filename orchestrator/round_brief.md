# Z-stack row implementer, round of 2026-12-19

Build row <ROW> of _Docs/Markdowns/Z_STACK_TRACKER.md on branch zstack/<row lowercase>, created from
origin/zstack/pr-next (51f01046a or later), in your own worktree (`git fetch origin zstack/pr-next` then
`git checkout -b zstack/<row> origin/zstack/pr-next`). Read, in order: /home/user/allwell/CLAUDE.md (esp. §2, §4,
§5, §7.7, §7.8); the tracker's §10.0 (Implementer rules, follow every one), §10.1, §10.2, your row in §7, its
`#### <ROW> —` specification, the §10.15/§10.16 entries naming it, and the §8/§8a decisions it cites (Q150/Q153:
Z in µm comes ONLY from util.acquisition_record.um_per_plane_index — never recompute it). Then the code it names.
Where the specification and the current code disagree, follow the code's current shared helpers and report it.

Rules:
- Commit and `git push origin zstack/<row>` after EVERY commit (work must never live only in the container).
  Full-prose commit messages ending with:
  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
  Claude-Session: https://claude.ai/code/session_012qFvb5fYpGtEmFmfb11pUm
- Tests only via `ALLWELL_TEST_WORKERS=1 scripts/test.sh <files>` (full-app files add `-m ""`), one pytest process
  at a time, never a whole lane. Never raise a budget or ratchet. Do not edit version.py or the tracker.
- No duplicated logic: search for the concept before writing a helper; call or extend the shared homes
  (pipeline/zstack.py, pipeline/zstack_record.py, util/acquisition_record.py, review/domain/z_view.py,
  review/data/frame_load.py, review/data/dataset_dims.py, datasets/core/dataset_paths.py, ui/dash_mask.py).
- Before each commit: `git diff origin/zstack/pr-next --stat` lists only files your row touches (anything else is a
  revert — undo it). Never `cp` files from another checkout.
- Do the spec's Break-it edit (or, if none, the one edit that would break the row) and watch the named test fail
  with an AssertionError, then undo it. One test goes through the real entry point the app/run uses.
- Update ARCHITECTURE.md / README_WellViewer.md where behaviour or structure changes (running description, no
  version markers).
- Any NEW user-visible string: keep it, list it verbatim in your report (the user approves wording).

Final reply: branch and commit shas; files changed; each test file run with pass/fail counts (row files, the guard
family as a set: test_optional_returns_declared test_no_unbound_names test_no_silent_except
test_safe_helpers_used_right test_architecture_contracts test_layering test_guardrails test_complexity_ratchet
test_monolith_budgets test_stale_app_attrs test_doc_version_sync test_ctx_app_burndown; `ruff check .`); each
mutation → failing test and message; new strings verbatim; anything in the spec that was wrong or undecided.

**Never `pip install` (or uninstall) anything into ~/.allwell-test-venv:** it is shared by every worker and by the
running test lanes, and an install there once upgraded numpy under them. If a test needs a package the stack lacks,
install it into your own throwaway venv (`python -m venv <your scratch dir>/v --system-site-packages`) and say so.
