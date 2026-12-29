"""The public dataset archives the app and its tests download: one record each, and the only copy of each.

A record is where an archive is, what it is called in the cache, and what it must hold. The fetcher that
reads them is ``util/public_data.py``. Nothing else writes a URL, a size or a SHA-256 of one of these down
(``tests/test_public_archives_are_written_once.py``).

Standard library only, and no import from this repository: CI runs the fetch before the test stack is
installed.

``licence``, ``attribution`` and ``terms_url`` are each host's own and are empty until they are recorded from
the host's pages.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class PublicArchive:
    """One downloadable archive: where it is, what it is called in the cache, and what it must hold."""

    name: str
    url: str
    filename: str
    size: int
    sha256: str
    licence: str = ""
    attribution: str = ""
    terms_url: str = ""


ARCHIVES: dict[str, PublicArchive] = {
    "cho": PublicArchive(
        name="cho",
        url="https://data.celltrackingchallenge.net/training-datasets/Fluo-N3DH-CHO.zip",
        filename="Fluo-N3DH-CHO.zip",
        size=108_592_002,
        sha256="48d7e32b6408dddd04f1b6e4153e91f19181b405f4c75610629a25e05d40fe77",
    ),
    "tubhiswt": PublicArchive(
        name="tubhiswt",
        url="https://downloads.openmicroscopy.org/images/OME-TIFF/2016-06/tubhiswt-4D.zip",
        filename="tubhiswt-4D.zip",
        size=108_469_270,
        sha256="5302ba69f9ab99743b92b2338f9e46743b71ba3c33a65efc55efc25e1414073c",
    ),
    "bbbc050": PublicArchive(
        name="bbbc050",
        url="https://data.broadinstitute.org/bbbc/BBBC050/Images.zip",
        filename="BBBC050-Images.zip",
        size=134_087_127,
        sha256="29f100abbfebfb1986b8e87eac091e86d8ec27cd8194f9a1c02c805e76b6dcd8",
    ),
    "bbbc050-gt": PublicArchive(
        name="bbbc050-gt",
        url="https://data.broadinstitute.org/bbbc/BBBC050/GroundTruth.zip",
        filename="BBBC050-GroundTruth.zip",
        size=2_103_460,
        sha256="1f19b308730dccf217c4d4dcf5745ad0fcde4eeb9f9c9306b2c8abd1fe73e5d1",
    ),
    "hela": PublicArchive(
        name="hela",
        url="https://data.celltrackingchallenge.net/training-datasets/Fluo-N2DL-HeLa.zip",
        filename="Fluo-N2DL-HeLa.zip",
        size=199_337_935,
        sha256="35dd99d58e071aba0b03880128d920bd1c063783cc280f9531fbdc5be614c82e",
    ),
    "gowt1": PublicArchive(
        name="gowt1",
        url="https://data.celltrackingchallenge.net/training-datasets/Fluo-N2DH-GOWT1.zip",
        filename="Fluo-N2DH-GOWT1.zip",
        size=59_331_035,
        sha256="1a7bd9a7d1d10c4122c7782427b437246fb69cc3322a975485c04e206f64fc2c",
    ),
}
