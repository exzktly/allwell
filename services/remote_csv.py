"""Remote-side CSV compression, and tidying the local twin of a fetched CSV.

Split out of ``services.remote_fetch`` (whose line budget only moves down). See
ARCHITECTURE §6.5b for the whole story: a finished well's CSV is ``.csv.gz``, a
run started before compression existed leaves plain ones on the remote, and a
reader prefers ``x.csv`` over ``x.csv.gz``.
"""

from __future__ import annotations

import re
import subprocess
from collections.abc import Callable
from pathlib import Path

from util.aw_safe import swallow
from util.csv_gz import glob_csvs, gz_path, is_gz_csv_name, plain_path
from util.bounded_run import run_bounded
from services.remote_delete import refusal
from services.remote_transport import _remote_quote, guard_script


def compress_remote_csvs(host, remote_output_dir: str, well: str,
                         log: Callable[[str], None]) -> None:
    """gzip the well's plain CSVs on the remote, in place, before they move.

    A no-op for a remote pipeline that already compressed its output, which is
    the normal case; it matters for a run that was started before CSVs were
    compressed. Each file is compressed to a hidden ``.part`` sibling and
    renamed over its ``.gz`` before the original is removed, so a dropped
    connection leaves a complete plain file and never a lone partial. Failure is
    logged and the plain CSV is fetched as it is.
    """
    # The directory quoted (a space or a ``*`` in it must not change which files the loop reaches and removes); only
    # the pattern after it is left for the shell to expand.
    script = (
        f'for f in {_remote_quote(remote_output_dir)}/*_{_remote_quote(well)}.csv; do\n'
        f'  [ -f "$f" ] || continue\n'
        f'  if gzip -c -- "$f" > "$f.gz.part" && mv -f -- "$f.gz.part" "$f.gz"; then\n'
        f'    rm -f -- "$f"\n'
        f'  else\n'
        f'    rm -f -- "$f.gz.part"; echo "allwell-gzip-failed: $f"\n'
        f'  fi\n'
        f'done\n'
    )
    try:
        res = run_bounded(
            host.ssh_argv(allocate_tty=False) + ["bash", "-s"],
            input=guard_script(script).encode("utf-8"), capture_output=True, timeout=600)
    except (subprocess.TimeoutExpired, OSError) as exc:
        log(f"[remote] ↓ {well}: WARN could not compress its CSV(s) on the "
            f"remote ({exc}); fetching them as they are.\n")
        return
    out = res.stdout.decode("utf-8", errors="replace") if res.stdout else ""
    if "allwell-gzip-failed" in out:
        log(f"[remote] ↓ {well}: WARN gzip failed on the remote for some "
            f"CSV(s); fetching them uncompressed.\n")


def retire_superseded_csvs(remote_paths: list[str], dest_dir: Path) -> None:
    """Remove the other spelling of every CSV just pulled into *dest_dir*.

    A reader prefers ``x.csv`` over ``x.csv.gz`` when both exist, so a freshly
    fetched ``.csv.gz`` landing beside an older plain ``x.csv`` from a previous
    run would be shadowed by the stale file. Only a CSV that actually arrived
    retires its twin.
    """
    for rp in remote_paths:
        name = rp.rsplit("/", 1)[-1]
        landed = dest_dir / name
        if not landed.is_file():
            continue
        twin = (plain_path(landed) if is_gz_csv_name(name)
                else gz_path(landed))
        with swallow("remove superseded CSV spelling"):
            twin.unlink()


def remote_csv_globs(remote_output_dir: str, well: str) -> str:
    """The remote globs of a well's CSV in both spellings, space-separated and
    shell-quoted for a listing script (a run begun before compression leaves
    plain CSVs). Only the pattern is left for the shell to expand."""
    out_q, well_q = _remote_quote(remote_output_dir), _remote_quote(well)
    return f"{out_q}/*_{well_q}.csv {out_q}/*_{well_q}.csv.gz"


def run_csv_name(csv_prefix: str, well: str) -> str:
    """The remote file name of the run's CSV for *well*: ``<csv_prefix>_<well>.csv`` (add ``.gz`` for the compressed
    twin). A prefix the delete guard would refuse as a file name (a space, a quote: ``remote_delete.refusal``) would
    make the whole delete list refuse, and the guard looks only at the last part of a path, so a prefix holding
    ``/`` would reach a listing script unquoted. Either is spelled ``*`` instead, the pattern every remote path here used before
    the prefix was named; the run directory holds only this run's CSVs, so the pattern reaches no other run's. It is for a delete list or a
    listing: a pull takes a real name (``rsync_remote`` escapes a ``*``)."""
    ok = not refusal("/r", f"/r/{csv_prefix}_{well}.csv.gz") and "*" not in csv_prefix and "/" not in csv_prefix
    return f"{csv_prefix if ok else '*'}_{well}.csv"


def csvs_of_well(files: list[str] | None, well: str, csv_prefix: str) -> list[str] | None:
    """*files* (a listing of ``remote_csv_globs``, which matches any prefix) kept to the ones that are the run's CSV
    for *well* — ``<csv_prefix>_<well>.csv[.gz]`` (``remote_finished_wells.well_of_csv``). ``None`` stays ``None``:
    a listing that failed is unknown, not empty."""
    from services.remote_finished_wells import well_of_csv
    from util.well_token import canonical_well_label

    if files is None:
        return None
    want = canonical_well_label(well) or well
    return [f for f in files if well_of_csv(f.rsplit("/", 1)[-1], csv_prefix) == want]


def local_csvs_of_well(directory: Path | str, well: str, csv_prefix: str) -> list[Path]:
    """The logical CSVs in *directory* that are the run's for *well* — ``<csv_prefix>_<well>.csv[.gz]``, each once, as
    the path that holds it (plain preferred, ``util.csv_gz.glob_csvs``). The local twin of ``csvs_of_well``, on the
    same definition (``remote_finished_wells.well_of_csv``): ``other_A01.csv`` is not ``measurements``'s A01."""
    from services.remote_finished_wells import well_of_csv
    from util.well_token import canonical_well_label

    want = canonical_well_label(well) or well
    return [p for p in glob_csvs(directory, "*") if well_of_csv(p.name, csv_prefix) == want]


_CSV_FILE_OR_PARTIAL = re.compile(r"\.?(.*?\.csv(?:\.gz)?)(?:\..*)?$", re.IGNORECASE)


def csv_bytes_landed(directory: Path | str, well: str, csv_prefix: str) -> int:
    """Bytes on disk of the run's CSV files for *well* in *directory*, rsync's partials included (a dot-file named
    ``.<csv>.<random>``, or ``<csv>.part``): the same accounting the zip half of a fetch uses, over several files."""
    from services.remote_finished_wells import well_of_csv
    from util.well_token import canonical_well_label

    want = canonical_well_label(well) or well
    total = 0
    try:
        for p in Path(directory).iterdir():
            m = _CSV_FILE_OR_PARTIAL.match(p.name)
            if m and well_of_csv(m.group(1), csv_prefix) == want:
                with swallow("size a landing CSV"):
                    total += p.stat().st_size
    except OSError:
        return 0
    return total


def list_remote_csvs(host, remote_output_dir: str, well: str,
                     log: Callable[[str], None], *, compress: bool, csv_prefix: str = "measurements") -> list[str] | None:
    """The end-of-run retry's listing of a well's remote CSVs, compressing the
    plain ones first when *compress* (the well was never transferred). ``None``
    when the listing itself failed — an ssh that exited non-zero or timed out —
    which is never the same answer as "the well has no CSV" (row A10)."""
    from services.remote_listing import list_remote_glob

    if compress:
        compress_remote_csvs(host, remote_output_dir, well, log)
    _alias, files, _bytes = list_remote_glob(
        host, f"{host.ssh_alias}:{remote_csv_globs(remote_output_dir, well)}", timeout=30,
        on_failure=lambda why: log(f"[remote] retry: listing {well} failed: {why}\n"))
    return csvs_of_well(files, well, csv_prefix)
