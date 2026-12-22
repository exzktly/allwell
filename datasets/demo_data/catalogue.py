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

An entry's ``preset`` (the Analyze settings that suit it) is ``None`` until it has been measured on the real data.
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


def _download_size(archive: str, host: str) -> str:
    return f"{ARCHIVES[archive].size / 1e6:.1f} MB · {host}"


CATALOGUE: tuple[SampleEntry, ...] = (
    SampleEntry(
        id=SYNTHETIC_ID,
        title="Synthetic test plate",
        exercises="Four wells of drawn nuclei whose positions are known, so the run can be checked. "
                  "Needs no internet.",
        size_text="About 3 MB, made on this computer",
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
    ),
)


def entry(sample_id: str) -> SampleEntry:
    """The entry *sample_id*; raises :class:`KeyError` for an unknown one."""
    for sample in CATALOGUE:
        if sample.id == sample_id:
            return sample
    raise KeyError(sample_id)
