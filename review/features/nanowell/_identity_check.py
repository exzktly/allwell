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

from review.features.nanowell import _qc_controller as qcc
from review.features.nanowell import controller as nwc
from review.features.nanowell.identity_compute import RUN_CHECK_LABEL as LABEL

log = logging.getLogger("review")

RUNNING_LABEL = "Checking identity…"
TIP = ("Run the nanowell identity check on every well whose timepoints have not been checked: it compares each "
       "timepoint's nanowell addresses with the well's reference timepoint and writes its verdicts beside the tables. "
       "Analyze runs it after each well; a dataset analysed before the check existed, or tables a Datasets tool "
       "rewrote, have none until it is run here.")
NOTHING_TO_CHECK = "Every well's timepoints have been checked."


def _data_dir(ctx) -> str:
    return str(ctx.state.dataset.data_dir or "")


def checking(ctx) -> bool:
    """Whether a check is running on the dataset now loaded (one started on another dataset does not count)."""
    st = ctx.state.feature_slice("nanowell")
    running = st.identity_checking if st is not None else None
    return bool(running) and running[0] == _data_dir(ctx)


def _uncheckable(st, data_dir: str) -> frozenset:
    held = st.identity_uncheckable
    return held[1] if held and held[0] == data_dir else frozenset()


def unchecked_wells(ctx) -> list[str]:
    """The wells with any timepoint the identity check has not judged, sorted; ``[]`` when there is none.

    Reads only what is in memory — the plate's records, else the loaded tables — never the disk, because it is asked
    on every refresh of the page's controls. A well the last run on this dataset could not check (a grid record with
    no sites table) is left out: running the check again cannot change it, so offering it would offer the button for
    good."""
    from pipeline.nanowell_identity import NOT_CHECKED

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
    skip = _uncheckable(st, _data_dir(ctx))
    return sorted(well for well, by_tp in verdicts.items()
                  if well not in skip and any((v or ("",))[0] == NOT_CHECKED for v in (by_tp or {}).values()))


def disabled_reason(ctx) -> str | None:
    """Why the button is greyed, or ``None`` when it can run."""
    if checking(ctx):
        return "The identity check is running."
    return None if unchecked_wells(ctx) else NOTHING_TO_CHECK


def label(ctx) -> str:
    return RUNNING_LABEL if checking(ctx) else LABEL


def _find_out_dir(data_dir: str):
    """The output folder holding ``nanowells/`` — on the worker, since it asks the disk."""
    from pathlib import Path

    from review.data.nanowell_focus_gate import nanowell_dir

    folder = nanowell_dir(data_dir) if data_dir else None
    if folder is None:
        raise RuntimeError("this dataset has no nanowell tables")
    return Path(folder).parent


def run(ctx) -> bool:
    """Run the check on a worker over :func:`unchecked_wells`; ``False`` when there was nothing to run it on."""
    from core.worker_bridge import run_off_thread

    st = ctx.state.feature_slice("nanowell")
    if st is None or checking(ctx):
        return False
    wells = unchecked_wells(ctx)
    if not wells:
        return False
    data_dir = _data_dir(ctx)
    known = getattr(st.data, "out_dir", None) if st.data is not None else None
    token = (data_dir, object())

    def job():
        from pipeline.nanowell_identity import audit, summary_lines

        out_dir = known if known is not None else _find_out_dir(data_dir)
        verdicts = audit(out_dir, wells)
        return summary_lines(verdicts), sorted(w for w, payload in verdicts.items() if not payload)

    def finish() -> bool:
        """Clear this run's mark; ``True`` when its dataset is still the one loaded."""
        if st.identity_checking is token:
            st.identity_checking, st.identity_check_bridge = None, None
        return _data_dir(ctx) == data_dir                 # otherwise another dataset was opened meanwhile

    def done(found):
        if not finish():
            return
        lines, skipped = found
        for line in lines:
            log.info("Nanowells identity check: %s", line)
        if skipped:
            st.identity_uncheckable = (data_dir, _uncheckable(st, data_dir) | frozenset(skipped))
        ran = len(wells) - len(skipped)
        said = f"Ran the identity check on {ran} well(s); the verdicts are on Identity and QC." if ran else ""
        if skipped:
            said += (f"{' ' if said else ''}{len(skipped)} well(s) could not be checked, having no sites table: "
                     f"{', '.join(skipped)}.")
        _say(ctx, said)
        _reload(ctx)

    def failed(message):
        if not finish():
            return
        log.warning("Nanowells: the identity check could not run: %s", message)
        _say(ctx, f"The identity check could not run: {message}")
        _reload(ctx)

    st.identity_checking = token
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
    """Read the tables and the plate's records again: the sidecars the check wrote change both.

    The records are dropped as well as the tables, so until the new ones land nothing reads the old *not checked*
    verdicts — which would offer the button again, enabled, and a press would check every well a second time."""
    st = ctx.state.feature_slice("nanowell")
    st.request += 1                                      # a load still running read the tables before the check
    st.reset_data()
    st.qc_records, st.qc_signature, st.qc_matrix_for = None, None, None
    qcc.ensure_read(ctx, force=True)
    nwc.ensure_loaded(ctx, force=True)
    nwc._call(ctx, "_nw_refresh_controls")
    nwc.redraw(ctx)
