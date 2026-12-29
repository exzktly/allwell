"""What the Analyze form holds, as one typed object.

The form used to be a set of widgets that every reader asked for its value — ``_collect_run_options`` when a run is
collected, preflight and validation, the presets, *Copy from a run* and a queued job being edited. Those values are
fields here, and the readers read the fields; the widgets that show them are control specs the form's binder keeps equal
to the fields in both directions, so a restore that sets a widget (a preset, a sidecar, a queued job) still reaches the
state through the same change signal it always raised. The on-disk keys of a preset, a saved run and a queued job are not touched: they are
written from these values by the same code as before.

Every card of the form is a set of control specs on these fields (``analyze.form_controls``, ``qc_controls``,
``advanced_controls`` and, with the Nanowells and Tracking features, ``nanowell_controls`` and ``tracking_controls``), except the footer's *Run on* pop-up and
the *Presets* menu (see ``analyze.run_footer`` and ``analyze.presets``).
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass, field
from typing import Any

from analyze.domain.fields import positive_number
from pipeline.background import DEFAULT_BACKGROUND_METHOD

#: The method a fresh form selects, and what a blank selection means.
DEFAULT_SEG_METHOD = "stardist_nuclei"
#: The segmentation channel a fresh form names, and what a blank entry means.
DEFAULT_NUCLEAR_TOKEN = "NIR"


_CHANNEL_IDS = itertools.count(1)


@dataclass
class ChannelState:
    """One channel row: the name as typed and its role (Quantify is neither flag; smFISH and Phase never both)."""

    name: str = ""
    smfish: bool = False
    phase: bool = False
    #: Names the row for the specs bound to it (``analyze.channel.<uid>.name``): an index moves when a row is removed.
    uid: int = field(default_factory=lambda: next(_CHANNEL_IDS), compare=False)

    @property
    def role(self) -> str:
        return "phase" if self.phase else "smfish" if self.smfish else "quantify"

    @role.setter
    def role(self, value: str) -> None:
        self.phase = value == "phase"
        self.smfish = value == "smfish"


@dataclass
class AnalyzeFormState:
    """The Analyze form's converted cards."""

    #: Data: the input folder as shown (the raw text; readers strip it).
    input_dir: str = ""
    #: Segmentation parameter pages (``analyze.seg_params``): the StarDist thresholds, the watershed's cytoplasm channel and
    #: minimum nucleus area, and the Cellpose model, nucleus channel, diameter and thresholds, as typed.
    cytoplasm_token: str = ""
    min_nucleus_area: str = "50"
    cellpose_model: Any = None
    classical_seeds: Any = None           # its seed rule (a ``--classical_seeds`` value)
    classical_foreground: Any = None      # the classical segmenter's foreground method (a ``--classical_foreground`` value)
    expected_nucleus_um: str = "10"        # the nucleus diameter its split by the depth of the dip scales with, as typed
    cellpose_nuclei_channel: str = ""
    cellpose_diameter: str = "0"
    cellpose_flow_threshold: str = "0.4"
    cellpose_cellprob_threshold: str = "0.0"
    stardist_prob_thresh: str = "0.2"
    stardist_nms_thresh: str = ""
    #: Filename schema (``analyze.schema_section``): the schema string the picker writes, and its separator.
    filename_schema: str = ""
    filename_sep: str = "_"
    #: Segmentation: the method (its CLI value) and the channel the cells are found in, as typed.
    seg_method: str = DEFAULT_SEG_METHOD
    nuclear_token: str = DEFAULT_NUCLEAR_TOKEN
    #: Segmentation: the method is fixed (a nanowell array is always segmented label-free).
    method_locked: bool = False
    #: Image correction (``analyze.qc_section``): the flat-field and background methods (pipeline values), the blank
    #: well(s) they read, the radii and their Disable boxes, the FFT and mesh settings. The boxes hold what was typed.
    flatfield: str = "none"
    background: str = DEFAULT_BACKGROUND_METHOD
    background_well: str = ""
    #: Blank is "the default radius", which the pipeline settles from the method and the pixel size
    #: (``pipeline.background.default_background_radius``); a number typed here is used as typed.
    tophat_radius_nir: str = ""
    tophat_radius_fluor: str = ""
    no_tophat_nir: bool = False
    no_tophat_fluor: bool = False
    fft_small_nir: str = "0"
    fft_small_fluor: str = "0"
    mesh_ratio: str = "3.0"
    mesh_sigma: str = "3.0"
    #: QC: the debris gate and the focus measurement.
    qc_remove_debris: bool = False
    qc_min_area: str = "0"
    qc_max_area: str = "0"
    qc_min_solidity: str = "0"
    measure_focus: bool = True
    focus_min: str = ""
    #: Output, Performance, Scratch, Run scope and Remote options (``analyze.advanced_section``,
    #: ``analyze.well_scope``, ``analyze.run_footer``), the Run-on choice and the run-time detection boxes.
    csv_prefix: str = "measurements"
    run_check: bool = True
    tf_threads: str = "0"
    workers: str = "0"
    stardist_tile_px: str = "0"
    cpu_only: bool = False
    allow_low_disk: bool = False
    scratch_dir: str = ""
    auto_detect: bool = False
    add_detected_channels: bool = False
    existing_output: Any = None
    remote_batch_size: str = "0"
    remote_upload_ahead: Any = None
    cleanup_remote: bool = True
    dry_run_cleanup: bool = False
    #: The remote chosen in the run footer, or ``None`` for Local.
    remote_name: str | None = None
    #: The remotes configured in ``remotes.toml`` (names, in file order): what *Run on* offers after Local.
    remotes: list[str] = field(default_factory=list)
    #: Nanowells (``analyze.nanowell_section``): the mode, and the section's other values by run-option key (the
    #: boxes as typed; the choices by their data).
    nanowell_on: bool = False
    #: Whether this build can run the mode at all: it needs label-free (Cellpose) segmentation, which a profile may leave
    #: out. Decided when the section is built, once the method picker lists what the build offers.
    nanowell_available: bool = True
    nanowell: dict[str, Any] = field(default_factory=dict)
    #: Tracking (``analyze.tracking_section``): the box, the linking mode, the model, drift correction, the
    #: doubtful-division cleanup and the frame interval in minutes as typed. They stay in every build and are unused where the section is absent.
    track_on: bool = False
    track_mode: str = "greedy"
    track_model: str = "general_2d"
    track_drift: bool = True
    track_division_filter: bool = True
    track_interval_min: str = ""
    #: What this computer can do about tracking (``analyze.tracking_local``). Both describe the computer and are not
    #: settings: no spec, preset or restore carries them. ``track_local`` is one of ``unset``, ``checking``, ``ready``,
    #: ``not_ready`` and ``unsupported``; ``track_local_result`` is the last check's ``LocalTracking``, or ``None``.
    track_local: str = "unset"
    track_local_result: Any = None
    #: Z stack (``analyze.z_stack_section``): *Measure on*, the plane as typed (a plane NUMBER, counted from 1), the range of
    #: planes to consider as plane numbers (``None`` until the input scan has said how deep the stacks are), and the stride as
    #: typed. ``z_stacks`` and ``z_projected`` are not settings but what the input scan found: the depth of the plate's
    #: stacks (``1`` for none, ``None`` until it has answered) and whether the dataset was projected when it was converted.
    z_handling: str = "max"
    z_plane: str = ""
    z_range: tuple[int, int] | None = None
    z_step_every: str = ""
    #: Whole volume: the Z step and the XY pixel size as typed (µm, blank for the acquisition record's), the 3-D or plane-linked
    #: segmentation and the 3-D or per-plane smFISH filter as asked (``"3d"`` / ``"linked"``, ``"3d"`` / ``"per_plane"``).
    #: ``z_record`` is not a setting but the acquisition record the input scan found, which the run's own volume rule is asked.
    z_step_um: str = ""
    pixel_size_um: str = ""
    z_volume_method: str = "3d"
    smfish_filter_z: str = "3d"
    z_record: Any = None
    z_stacks: int | None = None
    z_projected: bool = False
    #: What the input scan found about a dataset a converter cut with only some of the acquired planes (also not settings):
    #: ``z_kept`` is the acquisition's plane NUMBER of each page of its stacks, in page order, when every timepoint of the
    #: record kept the same planes and that list fits the stacks (``None`` for an uncut dataset); ``z_acquired`` is how many
    #: planes were acquired; ``z_kept_unknown`` is set for a cut whose planes cannot be named (the timepoints keep different
    #: ones, or the record does not fit the stacks), where a plane number would mean a different plane in each timepoint.
    z_kept: tuple[int, ...] | None = None
    z_acquired: int | None = None
    z_kept_unknown: bool = False
    #: Run scope (``analyze.well_scope``) and storage (``analyze.storage_options``): the three well lists as typed, and the
    #: two storage boxes.
    only_wells: str = ""
    skip_wells: str = ""
    force_wells: str = ""
    phase_reference: bool = True
    tophat_source_dtype: bool = True
    #: Auto-threshold (``analyze.form``) and the shape metrics (``analyze.qc_section``).
    auto_threshold: bool = True
    auto_threshold_method: str = "otsu"
    pos_control_well: str = ""
    neg_control_well: str = ""
    shape_features: list[str] = field(default_factory=list)
    #: The run row (``analyze.run_spec``): a run is going, the input is a queued job's output, and the Datasets pane has
    #: given the form a queue to add to.
    running: bool = False
    input_pending: bool = False
    queue_sink: bool = False
    #: Channels: one entry per row, in the rows' order (``analyze.channel_rows`` adds and removes them with the rows).
    channels: list[ChannelState] = field(default_factory=list)

    def fluor_tokens(self) -> list[str]:
        """The channel names listed, in order, blanks left out."""
        return [c.name.strip() for c in self.channels if c.name.strip()]

    def smfish_tokens(self) -> list[str]:
        return [c.name.strip() for c in self.channels if c.smfish and c.name.strip()]

    def phase_token(self) -> str:
        """The single channel flagged as the phase/brightfield image, or ``""``."""
        return next((c.name.strip() for c in self.channels if c.phase and c.name.strip()), "")


    # ── Whole volume: what the Z card's rows read, so a predicate needs only the store ──

    @property
    def has_smfish(self) -> bool:
        """Whether a channel is flagged smFISH (named): a whole-volume run then has a spot filter to choose."""
        return bool(self.smfish_tokens())

    @property
    def z_step_typed(self) -> float | None:
        """The Z step typed, in µm, or ``None`` when the box is blank or does not hold a positive number."""
        return positive_number(self.z_step_um)

    @property
    def pixel_size_typed(self) -> float | None:
        """The pixel size typed, in µm, or ``None`` when the box is blank or does not hold a positive number."""
        return positive_number(self.pixel_size_um)

    @property
    def z_3d_blocked(self) -> str:
        """Why a 3-D option cannot run on this form, in the card's words, or ``""`` when it can: the answer of the run's own
        rule (``pipeline.zstack_volume.plan_volume``), asked in ``analyze.z_volume_rule.three_d_blocked``."""
        from analyze.z_volume_rule import three_d_blocked

        return three_d_blocked(self)

    @property
    def z_volume_method_shown(self) -> str:
        """The volume method as the row shows it: a 3-D one asked for where the run cannot do it reads ``linked``, which is what
        the run would do and record. The ask is kept, so a step typed afterwards brings the 3-D one back."""
        return "linked" if self.z_3d_blocked else self.z_volume_method

    @z_volume_method_shown.setter
    def z_volume_method_shown(self, value: str) -> None:
        self.z_volume_method = value

    @property
    def smfish_filter_z_shown(self) -> str:
        """The smFISH filter as the row shows it (the counterpart of :attr:`z_volume_method_shown`)."""
        return "per_plane" if self.z_3d_blocked else self.smfish_filter_z

    @smfish_filter_z_shown.setter
    def smfish_filter_z_shown(self, value: str) -> None:
        self.smfish_filter_z = value
