"""What the Analyze form's mixins tell one another that no control shows.

The values the controls show are ``analyze.form_state.AnalyzeFormState``; this is the rest of the state that one mixin
writes and another reads. Each host of the form's mixins (``analyze.tab``, ``analyze.agent_form``) makes one in
``__init__``. Qt-free; read and written on the UI thread only.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass
class FormShared:
    #: The input folder the last pre-run report planned, ``""`` when it planned none: where the preview reads from.
    preflight_input: str = ""
    #: The output folder of the run the resume card is offering, so the pre-run report does not say it twice.
    resume_shown_dir: str = ""
    #: ``(input field's text, note)`` while the input shows the output of a queued job not yet written.
    pending_input: tuple[str, str] | None = None
    #: The scratch folder was typed, browsed to or restored, rather than left to the pipeline.
    scratch_user_set: bool = False
    #: The focus cut the form holds and the Z setting (``pipeline.zstack_record.z_setting``) it is for, as
    #: ``(text, setting)``: typed, restored from a dataset or a job, or remembered from the last session. The box shows
    #: it only while the Z card reads that setting (a cut is on the focus scale of the pixels it was measured on).
    focus_cut: tuple[str, dict | None] = ("", None)
    #: The Z setting the focus box was last synced for; ``None`` makes the next sync look again.
    focus_synced_for: dict | None = None
