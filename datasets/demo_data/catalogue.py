"""The sample datasets the app offers: what each is, how big, where it comes from and on what terms.  Qt-free.

The terms are shown beside each download with no acceptance tick (rulings S2, S7).  The app downloads only from
the original host and never bundles or re-hosts an archive.

**CHO (Fluo-N3DH-CHO).**  The Cell Tracking Challenge names no licence; it lists conditions of use, quoted in
:data:`CHO_TERMS` from https://celltrackingchallenge.net/datasets/ and
https://celltrackingchallenge.net/3d-datasets/ (fetched 2026-12-22).

**BBBC050 (mouse embryos).**  :data:`BBBC050_TERMS` quotes the licence sentence of
https://bbbc.broadinstitute.org/BBBC050 (fetched 2026-12-23): Creative Commons Attribution 3.0 Unported, by Akira
Funahashi.  :data:`BBBC050_ATTRIBUTION` carries that page's recommended citation.

**Suggested settings.**  An entry's ``preset`` is ``{"execution_options": {...}}`` in argparse keys, the shape
``analyze/pinfo.py::_apply_pipeline_info`` restores onto the Analyze form.  It states every setting that changes the
answer, so nothing left on the form from earlier work reaches the run.  ``expected_objects`` is the number of
objects per field a run of it found at the first timepoint, measured on the real data through the form's own argv
(``tests/test_demo_public.py``):

* **synthetic**: the answers are exact and are the renderer's own (``demo.json``).
* **CHO**: a whole-volume classical run with a 10 um nucleus diameter (the form's default; ruling S11) finds 11 and
  9 objects at t000 against the challenge's 10 and 4 nuclei, and all 10 and 4 are matched by the run's own 3-D labels
  against the challenge's silver truth (intersection over union above 0.5); the extra objects are edge pieces. Over the
  first ten timepoints of both fields no nucleus of the silver truth is cut in two and 131 of its 137 are matched.
  A 20 um diameter matched 8 of sequence 01's 10.  No setting of the form drops edge objects from a volume run (the
  run records ``qc_touches_border``).  Tracking is on, with the challenge's 9.5 minute time step.
* **BBBC050**: classical segmentation of the whole volume with the ``spacing`` seed rule (one nucleus per distance
  maximum within 8 um).  Against the test set's labels, matched at IoU above 0.5 and summed over the four embryos:
  t001 finds 8 of 8 (8 objects), t301 26 of 26 (32 objects), t501 86 of 134 (169 objects).  The default ``h_maxima``
  rule finds 431 objects at t501 and matches 75.  Not tracked: the frames are 500 minutes apart.
"""
from __future__ import annotations

from dataclasses import dataclass

from datasets.demo_data.synthetic_compute import SAMPLE_ID as SYNTHETIC_ID
from util.public_archives import ARCHIVES

CTC_PAPER = "https://doi.org/10.1038/s41592-023-01879-y"
CTC_EARLIER_PAPER = "https://doi.org/10.1038/nmeth.4473"
CTC_DATASETS_PAGE = "https://celltrackingchallenge.net/datasets/"
CTC_3D_PAGE = "https://celltrackingchallenge.net/3d-datasets/"
CTC_2D_PAGE = "https://celltrackingchallenge.net/2d-datasets/"
HELA_PAPER = "https://doi.org/10.1038/nature08869"
GOWT1_PAPER = "https://doi.org/10.1371/journal.pone.0027310"
BBBC050_PAGE = "https://bbbc.broadinstitute.org/BBBC050"
BBBC050_PAPER = "https://doi.org/10.1038/s41540-020-00152-8"
CC_BY_3 = "https://creativecommons.org/licenses/by/3.0/"

CHO_TERMS = (
    "The Cell Tracking Challenge's conditions of use, quoted:\n"
    '"All 2D+t and 3D+t datasets are available for download to anyone."\n'
    '"Please include a reference to this Nature Methods paper and optionally to its predecessor"\n'
    '"acknowledge the data source (the Cell Tracking Challenge) in any publication"\n'
    '"Any CTC-related use of our datasets ... does not require explicit consent"\n'
    '"Any public non-CTC-related, scientific use of our datasets requires explicit permission from the challenge '
    'organizers."\n'
    '"Any commercial use of our datasets requires explicit permission from the challenge organizers and the data '
    'providers"\n'
    '"Cloning of our datasets or their parts, including reference annotations, is strictly forbidden."'
)
CHO_ATTRIBUTION = (
    f"Cite {CTC_PAPER} (and optionally {CTC_EARLIER_PAPER}) and acknowledge the Cell Tracking Challenge. "
    "Data provider: Dr. J. Essers. Dept. of Cell Biology, Erasmus Medical Center, Rotterdam, The Netherlands."
)
HELA_ATTRIBUTION = (
    f"Cite {CTC_PAPER} (and optionally {CTC_EARLIER_PAPER}) and acknowledge the Cell Tracking Challenge. "
    f"Data provider: Mitocheck Consortium ({HELA_PAPER})."
)
GOWT1_ATTRIBUTION = (
    f"Cite {CTC_PAPER} (and optionally {CTC_EARLIER_PAPER}) and acknowledge the Cell Tracking Challenge. "
    "Data provider: Dr. E. Bártová. Institute of Biophysics, Academy of Sciences of the Czech Republic, Brno, Czech "
    f"Republic ({GOWT1_PAPER})."
)
BBBC050_TERMS = (
    "The licence of the Broad Bioimage Benchmark Collection's image set BBBC050, quoted:\n"
    '"The images and ground truth are licensed under a Creative Commons Attribution 3.0 Unported License '
    '(Commercial use allowed) by Akira Funahashi."'
)
BBBC050_ATTRIBUTION = (
    f"Credit: Akira Funahashi. Cite {BBBC050_PAPER}. The page's recommended citation, quoted: "
    '"We used image set BBBC050 [Tokuoka, Yuta, et al. npj Syst Biol Appl 6, 32 (2020)], available from the Broad '
    'Bioimage Benchmark Collection [Ljosa et al., Nature Methods, 2012]." '
    f"Licence: Creative Commons Attribution 3.0 Unported ({CC_BY_3})."
)


@dataclass(frozen=True)
class SampleHolds:
    """What a sample's dataset holds once it is made, for whoever has to know before it is (an agent's plan of a run on it).
    Measured on the real sample; ``tests/test_agent_samples.py`` and ``tests/test_demo_public.py`` compare it with what is
    made."""

    #: Fields of view by well.
    wells: dict[str, int]
    channels: tuple[str, ...]
    timepoints: tuple[str, ...]
    z_planes: int
    pixel_size_um: float
    #: ``None`` for a sample of single planes.
    z_step_um: float | None
    #: The dataset's size, and the most disk its making takes at a time, the dataset included and the download not. Both are
    #: rounded up.
    dataset_bytes: int
    working_bytes: int


@dataclass(frozen=True)
class SampleEntry:
    """One sample.  ``archive`` names a record in ``util/public_archives.py``; ``None`` is made on this computer."""

    id: str
    title: str
    exercises: str
    size_text: str
    source_name: str = ""
    source_url: str = ""
    terms: str = ""
    #: ``(label, url)`` pairs shown under the terms.
    links: tuple[tuple[str, str], ...] = ()
    attribution: str = ""
    archive: str | None = None
    preset: dict | None = None
    #: ``(field, objects)`` measured at the first timepoint with ``preset``; empty where ``demo.json`` holds answers.
    expected_objects: tuple[tuple[str, int], ...] = ()
    #: ``None``: not recorded, and then nothing can be planned on the sample before it is made.
    holds: SampleHolds | None = None


def _preset(**changes) -> dict:
    """``{"execution_options": ...}``: the settings every sample shares, with *changes* over them."""
    options = {
        "filename_schema": "experiment:channel:well:fov:timepoint", "filename_sep": "_", "csv_prefix": "measurements",
        "segmentation_method": "classical_threshold", "nanowell_format": None, "cytoplasm_token": "",
        "smfish_tokens": [], "phase_token": "",
        "classical_foreground": "li_otsu_switch", "classical_seeds": "", "expected_nucleus_um": 10.0,
        "min_nucleus_area_px": 50,
        "background": "none", "flatfield": "none", "no_tophat_nir": False, "no_tophat_fluor": False,
        "tophat_radius_nir": "", "tophat_radius_fluor": "", "fft_small_nir": 0, "fft_small_fluor": 0,
        "no_auto_threshold": False, "no_run_check": False, "qc_remove_debris": False,
        "z_handling": "max", "z_plane_index": None, "z_range_index": None, "z_step_every": None,
        "z_step_um": None, "pixel_size_um": None,
        "track": "", "track_model": "general_2d", "track_no_drift": False, "track_no_division_filter": False,
        "track_interval_min": "",
    }
    options.update(changes)
    return {"execution_options": options}


#: The synthetic plate's answers need the maximum projection and no flat field (``synthetic_compute.REQUIRES``); the
#: top-hat is off so the measured intensity is the raw one.
SYNTHETIC_PRESET = _preset(nuclear_token="DAPI", fluor_tokens=["GFP"], no_tophat_nir=True, no_tophat_fluor=True)
#: The Z step (1.0 um) and pixel size (0.202 um) come from the record ``prepare_cho`` stamps, so neither is typed.
CHO_PRESET = _preset(nuclear_token="nuc", fluor_tokens=["nuc"], z_handling="volume", z_volume_method="3d",
                     expected_nucleus_um=10.0, track="greedy", track_model="ctc", track_interval_min="9.5")
#: The two 2-D samples (HeLa, GOWT1) state no Z handling: the form sends none for an input of single planes, and a preset
#: states each setting as the form collects it.
#: The pixel size (0.645 um) comes from the record ``prepare_ctc`` stamps; the challenge's frames are 30 minutes apart.
HELA_PRESET = _preset(nuclear_token="nuc", fluor_tokens=["nuc"], z_handling=None, classical_foreground="li", expected_nucleus_um=9.0,
                      track="greedy", track_model="general_2d", track_interval_min="30")
#: The pixel size (0.240 um) comes from the record ``prepare_ctc`` stamps; the challenge's frames are 5 minutes apart.
GOWT1_PRESET = _preset(nuclear_token="nuc", fluor_tokens=["nuc"], z_handling=None, classical_seeds="spacing",
                       track="greedy", track_model="general_2d", track_interval_min="5")
#: The pixel size (0.8 um) and Z step (2.0 um) come from the record ``prepare_bbbc050`` stamps.
BBBC050_PRESET = _preset(nuclear_token="nuc", fluor_tokens=["nuc"], z_handling="volume", z_volume_method="3d",
                         classical_seeds="spacing")


def _download_size(archive: str, host: str) -> str:
    return f"{ARCHIVES[archive].size / 1e6:.1f} MB · {host}"


CATALOGUE: tuple[SampleEntry, ...] = (
    SampleEntry(
        id=SYNTHETIC_ID,
        title="Synthetic test plate",
        exercises="Four wells of drawn nuclei whose positions are known, so the run can be checked. "
                  "Needs no internet.",
        size_text="About 3 MB, made on this computer",
        preset=SYNTHETIC_PRESET,
        holds=SampleHolds({"A01": 2, "A02": 2, "B01": 2, "B02": 2}, ("DAPI", "GFP"), ("t0", "t1"), z_planes=5,
                          pixel_size_um=0.65, z_step_um=0.5, dataset_bytes=3_000_000, working_bytes=3_000_000),
    ),
    SampleEntry(
        id="cho",
        title="CHO nuclei (3-D, over time)",
        exercises="Hamster ovary nuclei in Z stacks over time: exercises Z stacks and tracking.",
        size_text=_download_size("cho", "Cell Tracking Challenge"),
        source_name="Cell Tracking Challenge",
        source_url=CTC_3D_PAGE,
        terms=CHO_TERMS,
        links=(("Terms", CTC_DATASETS_PAGE), ("Paper", CTC_PAPER), ("Earlier paper", CTC_EARLIER_PAPER)),
        attribution=CHO_ATTRIBUTION,
        archive="cho",
        preset=CHO_PRESET,
        expected_objects=(("f0", 11), ("f1", 9)),
        holds=SampleHolds({"A01": 2}, ("nuc",), tuple(f"t{t:03d}" for t in range(92)), z_planes=5, pixel_size_um=0.202,
                          z_step_um=1.0, dataset_bytes=97_000_000, working_bytes=200_000_000),
    ),
    SampleEntry(
        id="hela",
        title="HeLa nuclei (2-D, 46 hours)",
        exercises="HeLa cells with fluorescent nuclei, 92 frames 30 minutes apart in two fields: from about 40 and 125 "
                  "nuclei to about 140 and 360, with some 300 divisions. Exercises counting crowded nuclei and tracking "
                  "through divisions over two days.",
        size_text=_download_size("hela", "Cell Tracking Challenge"),
        source_name="Cell Tracking Challenge",
        source_url=CTC_2D_PAGE,
        terms=CHO_TERMS,
        links=(("Terms", CTC_DATASETS_PAGE), ("Paper", CTC_PAPER), ("Earlier paper", CTC_EARLIER_PAPER),
               ("Data paper", HELA_PAPER)),
        attribution=HELA_ATTRIBUTION,
        archive="hela",
        preset=HELA_PRESET,
        expected_objects=(("f0", 35), ("f1", 123)),
        holds=SampleHolds({"A01": 2}, ("nuc",), tuple(f"t{t:03d}" for t in range(92)), z_planes=1, pixel_size_um=0.645,
                          z_step_um=None, dataset_bytes=180_000_000, working_bytes=400_000_000),
    ),
    SampleEntry(
        id="gowt1",
        title="Mouse stem cell nuclei (2-D, moving)",
        exercises="Mouse embryonic stem cells with fluorescent nuclei, 92 frames 5 minutes apart in two fields of 20 to "
                  "30 nuclei that wander across the field. Exercises tracking cells that move far between frames.",
        size_text=_download_size("gowt1", "Cell Tracking Challenge"),
        source_name="Cell Tracking Challenge",
        source_url=CTC_2D_PAGE,
        terms=CHO_TERMS,
        links=(("Terms", CTC_DATASETS_PAGE), ("Paper", CTC_PAPER), ("Earlier paper", CTC_EARLIER_PAPER),
               ("Data paper", GOWT1_PAPER)),
        attribution=GOWT1_ATTRIBUTION,
        archive="gowt1",
        preset=GOWT1_PRESET,
        expected_objects=(("f0", 18), ("f1", 22)),
        holds=SampleHolds({"A01": 2}, ("nuc",), tuple(f"t{t:03d}" for t in range(92)), z_planes=1, pixel_size_um=0.240,
                          z_step_um=None, dataset_bytes=50_000_000, working_bytes=110_000_000),
    ),
    SampleEntry(
        id="bbbc050",
        title="Mouse embryo nuclei (3-D, over time)",
        exercises="Four mouse embryos in Z stacks, one per well, at eleven timepoints 500 minutes apart: exercises Z "
                  "stacks and counting nuclei as the embryos grow. The suggested settings find every nucleus at the early "
                  "timepoints and about two thirds by the last, with extra objects.",
        size_text=_download_size("bbbc050", "Broad Bioimage Benchmark Collection"),
        source_name="Broad Bioimage Benchmark Collection",
        source_url=BBBC050_PAGE,
        terms=BBBC050_TERMS,
        links=(("Terms", BBBC050_PAGE), ("Licence", CC_BY_3), ("Paper", BBBC050_PAPER)),
        attribution=BBBC050_ATTRIBUTION,
        archive="bbbc050",
        preset=BBBC050_PRESET,
        expected_objects=(("f0", 2),),
        holds=SampleHolds({"A01": 1, "A02": 1, "A03": 1, "A04": 1}, ("nuc",), tuple(f"t{t:03d}" for t in range(1, 502, 50)),
                          z_planes=51, pixel_size_um=0.8, z_step_um=2.0, dataset_bytes=40_000_000, working_bytes=100_000_000),
    ),
)


def entry(sample_id: str) -> SampleEntry:
    """The entry *sample_id*; raises :class:`KeyError` for an unknown one."""
    for sample in CATALOGUE:
        if sample.id == sample_id:
            return sample
    raise KeyError(sample_id)
