"""What a run records about how it measured Z stacks, and the rule that keeps a well measured before that existed.

Standard library at module scope, plus ``util/``: the remote client (``services/remote_finished_wells``) and the
pipeline both import it, and neither should need the imaging stack to ask whether a well is kept. The one function
that reads an image header (:func:`first_member_depth`) imports ``pipeline.zstack`` where it runs.

**Page-0 wells.** A well measured by a build that had no Z handling read page 0 of every multi-page member. Its
settings record holds a digest taken without the four Z keys; once those keys are keyed (``util.settings_digest``),
the same options with ``--z_handling max`` give another digest, and the well would be recomputed. Settings the user
did not change should not discard numbers, so :func:`page0_settings_key` — the key a run of that earlier build
would have recorded — is accepted by the whole-well skip alone (``pipeline.well_skip.finished_output``). It is never
given to the incremental path or the field checkpoints: a well is kept whole or measured whole, never both.
Re-measuring such a well is *Redo it* (``--force`` / ``--force_wells``).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from util.aw_safe import swallow
from util.json_write import write_json_atomic

#: The four options that say which pixels a measurement is made on. Each defaults to ``None``, which the settings
#: digest skips, so a run that sets none of them keeps every digest recorded before they existed.
Z_KEYS = ("z_handling", "z_plane_index", "z_range_index", "z_step_every")


def parse_range(text) -> tuple[int, int]:
    """``"A:B"`` as ``(A, B)``: two integers (surrounding spaces allowed). The one parser of a Z range, standard
    library only, shared by the CLI validation and ``pipeline.zstack``. Raises ``ValueError`` with the sentence a
    person reads; the order and the sign are the caller's to check."""
    parts = str(text).split(":")
    try:
        if len(parts) != 2:
            raise ValueError
        return int(parts[0]), int(parts[1])
    except ValueError:
        raise ValueError(f"A Z range is written A:B, two plane indices; got {text!r}.") from None


def page0_settings_key(opts: dict) -> str:
    """The settings key of *opts* with the four Z keys unset: what a build without Z handling recorded for them.

    Legacy aliases are included, because it goes through ``settings_key_for`` like the run's own key.
    """
    from util.settings_digest import settings_key_for

    return settings_key_for({**opts, **{k: None for k in Z_KEYS}})


def read_z_block(info_path) -> dict:
    """The sidecar's ``z`` block, or ``{"handling": None}`` when it is absent or unreadable (a dataset written before
    Z handling existed)."""
    block = None
    with swallow(f"reading the z block of {info_path}"):
        info = json.loads(Path(info_path).read_text())
        block = info.get("z") if isinstance(info, dict) else None
    return dict(block) if isinstance(block, dict) else {"handling": None}


def first_member_depth(zip_path) -> int:
    """How many planes the first image member of the well archive *zip_path* holds (1 when it holds none, or cannot
    be read). Reads the header only."""
    import zipfile

    from pipeline.zstack import page_count
    from util.image_exts import is_run_input_member

    depth = 1
    with swallow(f"counting the planes of the first image in {zip_path}"):
        with zipfile.ZipFile(zip_path) as zf:
            for name in sorted(zf.namelist()):
                if is_run_input_member(name):
                    with zf.open(name) as fh:
                        depth = page_count(fh)
                    break
    return depth


@dataclass
class Page0Reuse:
    """The page-0 key a run offers the whole-well skip, and the wells the skip kept because of it.

    ``key`` is empty when the run sets no Z handling: then the run's own key already is the page-0 key, and nothing
    is kept *as* page 0. ``kept`` collects the wells whose existing output was measured before Z handling existed.
    """

    key: str = ""
    kept: set[str] = field(default_factory=set)
    #: Every well the skip let stand, whatever key it stood under: a well *not* in it was handed to the pool to be
    #: measured. The run's page-0 list loses a well only when it was measured.
    stood: set[str] = field(default_factory=set)

    @classmethod
    def for_run(cls, opts: dict) -> Page0Reuse:
        return cls(key=page0_settings_key(opts) if opts.get("z_handling") else "")


def _wells_of(value) -> list[str]:
    return [str(w) for w in value] if isinstance(value, (list, tuple, set, frozenset)) else []


def merge_z_block(info_path, opts: dict, *, prior_page0=(), measured=(), kept: dict | None = None) -> None:
    """Write this run's Z settings into the sidecar's ``z`` block, and keep ``page0_wells`` right.

    *kept* maps each well the skip kept as a page-0 well to its archive; only a well whose first image holds more
    than one plane is listed (on a single-page input every handling reads the same pixels, so nothing was ignored).
    ``page0_wells`` is the union of the wells the sidecar already lists (``pipeline.run_report`` lists the wells whose
    own record says they read page 0), the *prior_page0* wells this run did not *measure* (a well it was given and
    left standing, as well as one it was not given, still holds its earlier output), and the kept ones. *prior_page0* is read before the sidecar
    is rewritten at the start of the run, which drops the block. Nothing is written for a run with no handling and no
    page-0 well to carry, so a 2-D run's sidecar is unchanged.
    """
    path = Path(info_path)
    handling = opts.get("z_handling")
    keep = sorted(w for w, zip_path in (kept or {}).items() if first_member_depth(zip_path) > 1)
    try:
        info = json.loads(path.read_text())
    except (OSError, ValueError):
        return
    if not isinstance(info, dict):
        return
    z = info.get("z") if isinstance(info.get("z"), dict) else {}
    carried = set(_wells_of(prior_page0)) - set(_wells_of(measured))
    listed = sorted(set(_wells_of(z.get("page0_wells"))) | carried | set(keep))
    if handling is None and not listed and "page0_wells" not in z:
        return
    z = {"handling": None, **z, "page0_wells": listed}
    if handling is not None:
        rng = opts.get("z_range_index")
        z.update(handling=handling, plane_index=opts.get("z_plane_index"),
                 range_index=[int(p) for p in str(rng).split(":")] if rng else None,
                 step_every=int(opts.get("z_step_every") or 1))
    info["z"] = z
    with swallow(f"writing the z block into {path}"):
        write_json_atomic(path, info)
