"""The sample datasets the app offers: what each is, how big, where it comes from and on what terms.  Qt-free.

The terms are shown beside each download with no acceptance tick (rulings S2, S7, S8).  The app downloads only from
the original host and never bundles or re-hosts an archive.

**CHO (Fluo-N3DH-CHO).**  The Cell Tracking Challenge names no licence; it lists conditions of use, quoted in
:data:`CHO_TERMS` from https://celltrackingchallenge.net/datasets/ and
https://celltrackingchallenge.net/3d-datasets/ (fetched 2026-12-22).

**tubhiswt-4D.**  The OME pages did not answer on 2026-12-22, so :data:`TUBHISWT_TERMS` is the generic text of
ruling S8, to be replaced by the host's own terms once they have been read.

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
    "Sample image from the Open Microscopy Environment (OME). Check the source's website for its terms of use and "
    "how to credit it before you publish or share results from it."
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
        links=(("Terms", OME_FOLDER),),
        archive="tubhiswt",
    ),
)


def entry(sample_id: str) -> SampleEntry:
    """The entry *sample_id*; raises :class:`KeyError` for an unknown one."""
    for sample in CATALOGUE:
        if sample.id == sample_id:
            return sample
    raise KeyError(sample_id)
