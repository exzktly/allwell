# Hand-off for row C19

Built 2027-01-02T08:46:51Z from branch `claude/quality-c-shell` at `9d69c40b4cddf6f4a157c1f1059c90be3dfc35f1`, which is this commit's parent.
The row's brief, the rulings that bind it and the rules for workers are in its tracker under
`_Docs/Markdowns/` on this branch.

## The row as the tracker on this branch states it

| C19 | Agent tool parameters are declared three times |  | review | Partly done. Every tool default whose name is a field of the request the tool sends is read from that request's dataclass, except None and the empty list of a default_factory field, which has no class attribute to read (tests/test_agent_tool_defaults.py, which finds every wrapper that sends a request and rejects any other literal, equal or drifted); the MCP surface dump is byte-identical to the one of the tracker's base commit; the detach keywords of the processes left to run are in agent/mcp_server/detach.py, and hand mutations of the helper, of all five call sites and of defaults each fail a test. Not done: the forwarding functions of allwell_agent.py stay, because METHODS_HERE string targets name feature-registry services only, and module-path strings would hide imports from PyInstaller. |

## The last commits on this branch

- 9d69c40b4 Test the run wells' transitions and the held toast, and remove what nothing reaches
- a02f0486d Read the remaining agent tool defaults from the protocol, and widen the guard that holds them
- 7261e406d Drop the phone shell's spacing roster entry, which the flow-spacing call replaced.
- aee715bbd Record what c-shell left of C8 and C19 in the quality tracker.
- 82a700f9f Cover the two window launches and report a detach failure cleanly.
- 5362efe48 Write each agent tool default once, in the protocol, and the detach keywords in one helper.
- 9af73a629 Remove the guards for an optional matplotlib from PlotCard and MplToolbar.
- 22186b46e Move the run dashboard into the Analyze pane and its per-well state into a Qt-free module.
- 1240346c2 Have the phone shell ask widgets what they declare instead of testing their class or duck-typing them.
- 200bdc61e Give allwell.py public calls for the toast, figure export and mode bar instead of reaching into private members.
- 7ca00aaf4 Cut the quality tracker's waiting: builders test what they touched, sweeps are scripted, and two batches get sessions of their own
- 67338fcd5 Let the backup loop save a transcript that names a host under a reserved example domain
- 991012571 Record in the quality tracker what the first review found, so later briefs name it
- 0ba874268 Give each session's test records a branch of their own, and recognise a live backup loop by its command line
- d4c01891e Start the backup loop from the session-start hook, so a container restart brings it back

## What comes next

If the row's State above is `open` or `in progress`, finish its brief. If it is `review`, an agent
that did not build it reviews it with the review brief in the tracker.
