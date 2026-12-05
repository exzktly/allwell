"""**Run identity check**: the nanowell identity check, run from the Nanowells page rather than a terminal.

The pipeline runs the check (``pipeline.nanowell_identity.audit``) after each well it analyses, so a dataset analysed
before the check existed, or tables a Datasets tool rewrote without it, read *not checked* on every Identity and QC
figure. The views used to answer with a ``python -m`` command line to paste into a terminal — an instruction no
reader of a figure should need. This runs the same function on a worker over the wells that need it, then re-reads the
tables and the plate's records so every view shows the verdicts at once.

Which wells need it is read from the plate's records (``_qc_controller.matrix``, read on a worker for the whole plate)
when they are in, otherwise from the tables the page has loaded: a well with any timepoint *not checked*.
"""

from __future__ import annotations

import logging

from review.features.nanowell import controller as nwc
from review.features.nanowell.identity_compute import RUN_CHECK_LABEL as LABEL

log = logging.getLogger("review")

RUNNING_LABEL = "Checking identity…"
TIP = ("Run the nanowell identity check on every well whose timepoints have not been checked: it compares each "
       "timepoint's nanowell addresses with the well's reference timepoint and writes its verdicts beside the tables. "
       "Analyze runs it after each well; a dataset analysed before the check existed, or tables a Datasets tool "
       "rewrote, have none until it is run here.")
NOTHING_TO_CHECK = "Every well's timepoints have been checked."


def _out_dir(ctx):
    from pathlib import Path

    from review.data.nanowell_focus_gate import nanowell_dir

    folder = nanowell_dir(ctx.state.dataset.data_dir) if ctx.state.dataset.data_dir else None
    return Path(folder).parent if folder is not None else None


def unchecked_wells(ctx) -> list[str]:
    """The wells with any timepoint the identity check has not judged, sorted; ``[]`` when there is none."""
    from pipeline.nanowell_identity import NOT_CHECKED
    from review.features.nanowell import _qc_controller as qcc

    st = ctx.state.feature_slice("nanowell")
    if st is None:
        return []
    records = st.qc_records
    verdicts = getattr(records, "verdicts", None)
    if verdicts is None and st.data is not None:
        verdicts = getattr(st.data, "identity", None)
    if verdicts is None:
        qcc.ensure_read(ctx)                             # on a worker; the controls refresh when it lands
        return []
    return sorted(well for well, by_tp in verdicts.items()
                  if any((v or ("",))[0] == NOT_CHECKED for v in (by_tp or {}).values()))


def disabled_reason(ctx) -> str | None:
    """Why the button is greyed, or ``None`` when it can run."""
    st = ctx.state.feature_slice("nanowell")
    if st is not None and st.identity_checking:
        return "The identity check is running."
    if _out_dir(ctx) is None:
        return "This dataset has no nanowell tables."
    return None if unchecked_wells(ctx) else NOTHING_TO_CHECK


def label(ctx) -> str:
    st = ctx.state.feature_slice("nanowell")
    return RUNNING_LABEL if st is not None and st.identity_checking else LABEL


def run(ctx) -> bool:
    """Run the check on a worker over :func:`unchecked_wells`; ``False`` when there was nothing to run it on."""
    from core.worker_bridge import run_off_thread

    st = ctx.state.feature_slice("nanowell")
    out_dir, wells = _out_dir(ctx), unchecked_wells(ctx)
    if st is None or st.identity_checking or out_dir is None or not wells:
        return False
    data_dir = str(ctx.state.dataset.data_dir or "")

    def job():
        from pipeline.nanowell_identity import audit, summary_lines

        return summary_lines(audit(out_dir, wells))

    def done(lines):
        st.identity_checking, st.identity_check_bridge = False, None
        if str(ctx.state.dataset.data_dir or "") != data_dir:
            return                                       # another dataset was opened meanwhile
        for line in lines:
            log.info("Nanowells identity check: %s", line)
        _say(ctx, f"Ran the identity check on {len(wells)} well(s); the verdicts are on Identity and QC.")
        _reload(ctx)

    def failed(message):
        st.identity_checking, st.identity_check_bridge = False, None
        if str(ctx.state.dataset.data_dir or "") != data_dir:
            return
        log.warning("Nanowells: the identity check could not run: %s", message)
        _say(ctx, f"The identity check could not run: {message}")
        _reload(ctx)

    st.identity_checking = True
    st.identity_check_bridge = run_off_thread(job, on_done=done, on_failed=failed)
    nwc._call(ctx, "_nw_refresh_controls")
    nwc.redraw(ctx)
    return True


def _say(ctx, text: str) -> None:
    """The run's outcome on the status line, where every page reports what a long action did."""
    notify = getattr(ctx, "notify", None)
    if notify is not None:
        notify.set_status(text)


def _reload(ctx) -> None:
    """Read the tables and the plate's records again: the sidecars the check wrote change both."""
    from review.features.nanowell import _qc_controller as qcc

    st = ctx.state.feature_slice("nanowell")
    st.request += 1                                      # a load still running read the tables before the check
    st.reset_data()
    qcc.ensure_read(ctx, force=True)
    nwc.ensure_loaded(ctx, force=True)
    nwc._call(ctx, "_nw_refresh_controls")
    nwc.redraw(ctx)
