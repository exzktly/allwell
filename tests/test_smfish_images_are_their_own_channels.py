"""An smFISH image belongs to one channel, and is found under that channel alone.

With two smFISH channels every frame has a filtered image of each. The scan took the first of them for whichever channel was
asked for, so the smFISH page showed and counted one channel's spots under the other's name.
"""

from __future__ import annotations

import zipfile

import pytest

from review.data.image_discovery import classify_member as of_the_page
from review.data.image_discovery import scan_folder_members
from review.data.smfish_frames import make_classifier, scan_well_zip
from tests.fixtures.smfish_dataset import FIELDS, HOURS, build_smfish_dataset, name_of

SCHEMA = {"schema_fields": ["experiment", "channel", "well", "fov", "timepoint"], "separator": "_"}


@pytest.mark.parametrize("name", ["exp_{}_A01_1_24h_smfish.tif", "exp-{}-A01-1-24h_smfish.tif", "exp {} A01 1 24h_smfish.tif"])
def test_without_a_schema_the_channel_is_read_off_the_name_whatever_the_separator(name):
    assert of_the_page(name.format("Cy3"), "cy3")[0] == "smfish"
    assert of_the_page(name.format("Cy5"), "cy3")[0] == ""
    assert of_the_page(name.format("xcy3"), "cy3")[0] == "", "a longer channel name that ends the same is another channel"


def test_the_schema_s_channel_decides_where_another_part_of_the_name_is_a_channel_too():
    name = "cy3_cy5_A01_1_24h_smfish.tif"
    assert of_the_page(name, "cy5", _pipeline_info=SCHEMA)[0] == "smfish"
    assert of_the_page(name, "cy3", _pipeline_info=SCHEMA)[0] == ""
    counting = make_classifier("_", 1)              # what Apply global threshold reads the archives with
    assert (counting(name, "cy5")[0], counting(name, "cy3")[0]) == ("smfish", "")
    assert make_classifier("_")(name, "cy3")[0] == "smfish", "with no channel position on record either name is taken"


def test_a_scan_finds_each_channel_s_own_image_of_every_frame(tmp_path):
    archive = next((build_smfish_dataset(tmp_path / "plate") / "out").rglob("A01_out.zip"))
    for channel in ("cy5", "cy3"):
        own = {f"{name_of('A01', f, h, channel)}_smfish.tif" for f in FIELDS for h in HOURS}
        found, _mask = scan_well_zip(zip_path=archive, channel=channel, classifier=make_classifier("_", 1))
        assert {ref.zip_member.rsplit("/", 1)[-1] for ref in found.values()} == own
    folder = tmp_path / "loose"
    zipfile.ZipFile(archive).extractall(folder)
    inside = next(p.parent for p in folder.rglob("*_smfish.tif"))
    assert {ref.disk_path.name for ref in scan_folder_members(inside, "cy3")[4].values()} == {
        f"{name_of('A01', f, h, 'cy3')}_smfish.tif" for f in FIELDS for h in HOURS}

