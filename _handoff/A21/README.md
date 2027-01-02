# Hand-off for row A21

Built 2027-01-02T08:47:31Z from branch `claude/quality-a21` at `17db7d9860579db71b4ccac11da4830e0f8277e4`, which is this commit's parent.
The row's brief, the rulings that bind it and the rules for workers are in its tracker under
`_Docs/Markdowns/` on this branch.

## The row as the tracker on this branch states it

| A21 | "Save to Saved Plots" shows a failed save as a success toast | C11 | review | Reproduced through the real card before the fix: with no dataset and with an unwritable `saved_plots` folder the hover buttons and Share's *Save to Saved Plots* showed *Save failed: …* in the success colour; the full app lets a user reach it (Plotting ▸ Heat Map with nothing loaded, Share ▸ Save to Saved Plots). `save_figure_to_gallery` returns `widgets.outcome.Outcome`, which replaces `CopyResult`; the card's toast, the Image Table, the Cell Inspector, Batch Export's count and the agent's refusal read it. `tests/test_a_failed_save_is_typed.py`, `tests/test_cell_inspector_app.py::test_the_save_button_says_what_the_save_did`, `tests/test_batch_export_destinations.py` (a refused record, and a batch part refused and part filed), a handler that returns no `Outcome` is toasted as a failure (`tests/test_a_failed_save_is_typed.py`), the copy default of a build without the library is a failure (`tests/test_plot_card_actions_a8.py`), `tests/test_agent_save_plot_app.py`. |
| A21 | Extend `render_views.py` to cover the new panel and plate map with flagged fields present | `done` | `tests/visual/render_views.py::_capture_field_quality` | two PNGs, drawn from a block shaped like a real plate. The harness got it wrong twice and both failures were silent: Cell Gating is a sub-tab of Home rather than a rail page, so the first grab was skipped, and the refresh was handed the window rather than the ReviewApp, so the second came back byte-identical from a refresh that never ran. Both now report rather than produce a shorter manifest |
| A21 | **Z-bar construction** (register, margins, hide, `install_keys`, `add_phone_show`, Shift+wheel) | `review/features/smfish/zbar_view.py:27` + `:66` · r8 `playground/zbar_view.create_bar`/`attach` · the review_image builder | R9 · R8 · R5 | Agree in substance; Shift+wheel is written twice (matplotlib vs Qt event) | `review/core/z_bar_view.build_bar(ctx, key, parent, layout, phone_key)` | ~25 |

## The last commits on this branch

- 17db7d986 Merge the gating batch into batch a21
- 4efc95930 Merge the integration branch into the gating batch
- 4dffeee94 Merge batches a12, a17 and a-review of the quality tracker
- af89925d6 Add tracker rows A27 and A28 from the review of the gating batch
- d94e15326 Close the review's findings on the typed save and the text-decided outcomes
- 10c231bf8 A25: quitting with a thread still running ends the process, not aborts it
- 59598ef78 A24: a cancelled gating pass writes nothing after its cancel
- 707ce36a4 Name saved selections in the load report, and bring two tests up to the merged batches
- f62893a00 Record batch a21's first review and the start of a-gating in the tracker
- 177d23907 Decide a refused track save and an interrupted job without reading their messages
- 58f480f73 Return a typed result from the save to Saved Plots
- 9770207e1 Add tracker rows A25 and A26, and record that A24 is reproduced
- 08c770df5 trial: a-review-r5
- 8bb6d7370 trial: a17-r3
- bfd0a5484 trial: a12

## What comes next

If the row's State above is `open` or `in progress`, finish its brief. If it is `review`, an agent
that did not build it reviews it with the review brief in the tracker.
