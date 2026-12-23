"""The sample datasets the app offers: what each is, how big, where it comes from and on what terms.  Qt-free.

The terms are shown beside each download with no acceptance tick (rulings S2, S7).  The app downloads only from
the original host and never bundles or re-hosts an archive.

**CHO (Fluo-N3DH-CHO).**  The Cell Tracking Challenge names no licence; it lists conditions of use, quoted in
:data:`CHO_TERMS` from https://celltrackingchallenge.net/datasets/ and
https://celltrackingchallenge.net/3d-datasets/ (fetched 2026-12-22).

**tubhiswt-4D.**  The download host and the published docs page did not answer on 2026-12-22, but the page's
source in OME's documentation repository did (:data:`OME_DOCS_SOURCE`, fetched 2026-12-22).  :data:`TUBHISWT_TERMS`
quotes its licence sentence and its description of the sample; :data:`TUBHISWT_ATTRIBUTION` its credit.  This
replaces the generic text of ruling S8, which was the fallback for a host that could not be read.

**Suggested settings.**  An entry's ``preset`` is ``{"execution_options": {...}}`` in argparse keys, the shape
``analyze/pinfo.py::_apply_pipeline_info`` restores onto the Analyze form.  It states every setting that changes the
answer, so nothing left on the form from earlier work reaches the run.  ``expected_objects`` is the number of
objects per field a run of it found at the first timepoint, measured on the real data through the form's own argv
(``tests/test_demo_public.py``):

* **synthetic**: the answers are exact and are the renderer's own (``demo.json``).
* **CHO**: a whole-volume classical run with a 20 um nucleus diameter (the nuclei are about 130 pixels, 26 um,
  across) finds 10 and 9 objects against the challenge's 10 and 4 nuclei.  All nine of sequence 02's include the
  four, matched; the other five touch the edge of the image (four are small fragments, one a nucleus the truth does
  not annotate), and no setting of the form drops edge objects from a volume run (the run records
  ``qc_touches_border``).  Matched to the challenge's silver truth (intersection over union above 0.5), the run's
  labels find 8 of sequence 01's 10 nuclei and all 4 of 02's.  With a 10 um diameter (the form's default) the counts
  are 12 and 9, and 10 and 4 of the truth's nuclei are matched.  Tracking is on, with
  the challenge's 9.5 minute time step.
* **tubhiswt**: c0 is transmitted light (a bright, structured background) and is the form's Phase channel; c1 is the
  fluorescence (dark background), diffuse over the embryo, with one compact bright body, the polar body.  Judged by
  looking at the planes: at these early stages there is no distinct nucleus to see.  The file states no pixel size,
  so the classical segmenter does not smooth and finds about 5,000 specks; FFT band-pass background with a 10 px
  high cutoff (6 to 12 px give the same) leaves one object per timepoint, the polar body.
"""
from __future__ import annotations

from dataclasses import dataclass

from datasets.demo_data.synthetic_compute import SAMPLE_ID as SYNTHETIC_ID
from util.public_archives import ARCHIVES

CTC_PAPER = "https://doi.org/10.1038/s41592-023-01879-y"
CTC_EARLIER_PAPER = "https://doi.org/10.1038/nmeth.4473"
CTC_DATASETS_PAGE = "https://celltrackingchallenge.net/datasets/"
CTC_3D_PAGE = "https://celltrackingchallenge.net/3d-datasets/"
OME_FOLDER = "https://downloads.openmicroscopy.org/images/OME-TIFF/2016-06/"
OME_DOCS_PAGE = "https://docs.openmicroscopy.org/ome-model/latest/ome-tiff/data.html"
OME_DOCS_SOURCE = "https://github.com/ome/ome-model-documentation/blob/master/ome-tiff/data.rst"
CC_BY_4 = "https://creativecommons.org/licenses/by/4.0/"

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
TUBHISWT_TERMS = (
    "The Open Microscopy Environment's terms for its OME-TIFF sample data, quoted:\n"
    '"All the OME-TIFF sample data discussed below are available from our OME-TIFF sample images resource and '
    'licensed under Creative Commons Attribution 4.0 International License unless specified otherwise."\n'
    '"The following OME-TIFF datasets consist of tubulin histone GFP coexpressing C. elegans embryos."'
)
TUBHISWT_ATTRIBUTION = (
    '"Many thanks to Josh Bembenek for preparing and imaging this sample data." '
    f"Licence: Creative Commons Attribution 4.0 International ({CC_BY_4})."
)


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
        "track": "", "track_model": "general_2d", "track_no_drift": False, "track_interval_min": "",
    }
    options.update(changes)
    return {"execution_options": options}


#: The synthetic plate's answers need the maximum projection and no flat field (``synthetic_compute.REQUIRES``); the
#: top-hat is off so the measured intensity is the raw one.
SYNTHETIC_PRESET = _preset(nuclear_token="DAPI", fluor_tokens=["GFP"], no_tophat_nir=True, no_tophat_fluor=True)
#: The Z step (1.0 um) and pixel size (0.202 um) come from the record ``prepare_cho`` stamps, so neither is typed.
CHO_PRESET = _preset(nuclear_token="nuc", fluor_tokens=["nuc"], z_handling="volume", z_volume_method="3d",
                     expected_nucleus_um=20.0, track="greedy", track_model="ctc", track_interval_min="9.5")
TUBHISWT_PRESET = _preset(nuclear_token="c1", fluor_tokens=["c1", "c0"], phase_token="c0",
                          background="fft_bandpass", fft_small_nir=10)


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
        expected_objects=(("f0", 10), ("f1", 9)),
    ),
    SampleEntry(
        id="tubhiswt",
        title="Worm embryo (4-D, two channels)",
        exercises="An OME-TIFF with two channels in Z over time, converted to a plate.",
        size_text=_download_size("tubhiswt", "Open Microscopy Environment"),
        source_name="Open Microscopy Environment",
        source_url=OME_FOLDER,
        terms=TUBHISWT_TERMS,
        links=(("Terms", OME_DOCS_PAGE), ("Licence", CC_BY_4), ("Terms source", OME_DOCS_SOURCE)),
        attribution=TUBHISWT_ATTRIBUTION,
        archive="tubhiswt",
        preset=TUBHISWT_PRESET,
        expected_objects=(("f0", 1),),
    ),
)


def entry(sample_id: str) -> SampleEntry:
    """The entry *sample_id*; raises :class:`KeyError` for an unknown one."""
    for sample in CATALOGUE:
        if sample.id == sample_id:
            return sample
    raise KeyError(sample_id)
