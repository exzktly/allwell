"""What a whole-volume run will cost, said on the Z stack card before Run (the plane cost module N2 and N7 extend).

Qt-free, in the shape of :func:`analyze.nanowell_preflight.nanowell_input_report`: ``(problems, warnings)``, each a list of
sentences. A whole-volume run holds every measured plane of a field group in memory at once, so it runs fewer wells in
parallel than a flat plate does and writes whole stacks. The numbers are the run's own: the worker count is cut by
:func:`pipeline.zstack_volume.fit_workers`, which asks :func:`pipeline.parallelism.volume_worker_cap` (the very call the run
makes, so the form cannot promise a figure the run will not keep), the group's size is read the way the run reads it
(:func:`pipeline.zstack_volume.group_bytes`'s header read, made once by the input scan and carried on the probe), and the
output is sized by :func:`pipeline.capacity.estimate_well_output_bytes`.
"""

from __future__ import annotations

from types import SimpleNamespace

from pipeline.zstack_volume import PEAK_KEY_3D, VolumePlan, VolumeScale, fit_workers, measured_pages, peak_key


def _plan(method: str) -> VolumePlan:
    return VolumePlan(method, None, VolumeScale(None, None, None))


def _bytes(n: int) -> str:
    from core.local_storage import format_bytes

    return format_bytes(int(n))


def volume_cost_report(probe, opts: dict, *, available: int | None, cpu_workers: int,
                       this_computer: bool = True) -> tuple[list[str], list[str]]:
    """``(problems, warnings)`` for a whole-volume run over *probe*'s plate under the form's *opts*.

    *opts* holds the card's run options (``z_range_index``, ``z_step_every``, ``z_volume_method``), the form's
    ``segmentation_method`` and ``channels`` (how many channels a field group holds). *available* is the memory the run
    may use (``None`` where it cannot be read) and *cpu_workers* the wells in parallel the run would start with. Both are this
    computer's figures, so with ``this_computer=False`` (the run is on a remote host) the worker and memory sentence is left out
    rather than stated of the wrong machine; the planes held and the output size do not depend on the host.
    Nothing is reported for a plate whose stacks are not known to be deep, nor for a range the run would refuse (a plane
    the stack does not hold, a first plane after the last).
    """
    from pipeline.capacity import estimate_well_output_bytes
    problems: list[str] = []
    warnings: list[str] = []
    depth = int(probe.planes) if probe is not None and probe.planes else 0
    if depth < 2:
        return problems, warnings
    args = SimpleNamespace(z_handling="volume", z_range_index=opts.get("z_range_index"), z_step_every=opts.get("z_step_every"))
    pages = measured_pages(args, getattr(probe, "record", None), depth)   # the run's own: the kept planes, ``None`` on a range it refuses
    if not pages:
        return problems, warnings       # the range typed so far is not one the run accepts; the card's own checks say why
    held = len(pages)
    planes = f"{held} plane" + ("" if held == 1 else "s")
    warnings.append(f"Whole volume holds {planes} per image in memory.")
    member = getattr(probe, "member_bytes", None)
    engine = str(opts.get("segmentation_method") or "")
    method = str(opts.get("z_volume_method") or "linked")
    key = peak_key(_plan(method), engine, str(opts.get("classical_seeds") or "") or None) if method != "3d" or engine in PEAK_KEY_3D else "linked"
    if member:
        size = member * max(1, int(opts.get("channels") or 1)) * held // depth
        if this_computer:
            _workers, sentence = fit_workers(max(1, int(cpu_workers)), size, available, key)
            if sentence:
                warnings.append(sentence)
        warnings.append(f"Each field group's output takes about "
                        f"{_bytes(estimate_well_output_bytes(member * held // depth, 1, planes=held, keeps_planes=True))}.")
    return problems, warnings
