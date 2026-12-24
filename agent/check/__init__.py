"""The check a person runs on their own files, to send what it wrote to somebody who cannot see them (``allwell_check.py``).

=============  ====================================================================================================
``run``        the command: one process per section with a time limit, and the files at the end
``sections``   what each section looks at, through the requests an agent makes of the worker (``allwell_agent.py``)
``report``     a section's items and verdicts, and what is cut to keep the file small
``scrub``      what may be written about a person's files: names are taken out here, and nowhere else
``pictures``   the contact sheets, and the answers that are kept apart from them
=============  ====================================================================================================

No check is made here a second time: a section calls what the app and its agent call, and turns the answer into a verdict.
What must run on the open dataset is a service of Review (``review/features/agent/_same_as_page.py``,
``review/features/nanowell/_agent_check.py``).
"""
