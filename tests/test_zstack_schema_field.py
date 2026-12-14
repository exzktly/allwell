"""The ``z`` filename-schema field: parsed, validated, labelled, recorded in the sidecar, and never a CSV column."""

from __future__ import annotations

from domain.image_identity import load_schema
from pipeline.cli_args import build_parser
from pipeline.pipeline_info_schema import schema_index_block
from process_microscopy import parse_filename
from util.schema import DEFAULT_SCHEMA, parse_schema, validate_schema
from util.schema_infer import infer_schema
from widgets.schema_picker import FIELD_TO_LABEL


def test_z_parses_as_a_field():
    assert parse_schema("experiment:well:fov:channel:z")[-1] == "z"


def test_two_z_slots_are_refused():
    errors = validate_schema(parse_schema("experiment:channel:well:z:z"))
    assert errors == ['"z" may appear at most once in the schema (found 2).']


def test_one_z_slot_is_valid():
    assert validate_schema(parse_schema("experiment:channel:well:fov:z")) == []


def test_every_field_has_a_picker_label():
    assert FIELD_TO_LABEL["z"] == "Z plane"


def test_parse_filename_writes_no_z_column():
    with_z = parse_filename("exp_DAPI_A01_f1_z03.tif", parse_schema("experiment:channel:well:fov:z"))
    with_ignore = parse_filename("exp_DAPI_A01_f1_z03.tif", parse_schema("experiment:channel:well:fov:ignore"))
    assert "z" not in with_z
    assert list(with_z) == list(with_ignore)
    nan_free = lambda d: {k: v for k, v in d.items() if k != "timepoint_hours"}   # noqa: E731  (NaN != NaN)
    assert nan_free(with_z) == nan_free(with_ignore)


def test_a_schema_without_z_writes_the_same_index_block():
    assert schema_index_block(DEFAULT_SCHEMA) == {
        "schema_fields": ["experiment", "channel", "well", "fov", "timepoint"],
        "well_index": 2, "channel_index": 1, "fov_index": 3, "tp_index": 4,
    }
    block = schema_index_block("experiment:channel:well:fov:z")
    assert list(block) == ["schema_fields", "well_index", "channel_index", "fov_index", "tp_index", "z_index"]
    assert (block["z_index"], block["tp_index"]) == (4, -1)


def test_pipeline_schema_reads_z_idx():
    assert load_schema({"schema_fields": ["experiment", "channel", "well", "fov", "z"], "z_index": 4}).z_idx == 4
    assert load_schema({"schema_fields": ["experiment", "channel", "well", "fov", "timepoint"], "z_index": -1}).z_idx is None
    assert load_schema({"schema_fields": ["experiment", "channel", "well", "fov", "timepoint"]}).z_idx is None


def test_the_guesser_labels_the_z_slot():
    names = [f"exp_{w}_{f}_{c}_z{z:02d}" for w in ("A01", "B02") for f in ("f0", "f1")
             for c in ("DAPI", "GFP", "RFP") for z in range(2)]
    guess = infer_schema(names)
    assert guess is not None and guess.z_slot == 4
    assert guess.fields[guess.z_slot] == "z"
    assert guess.schema_str == "experiment:well:fov:channel:z"


def test_the_cli_help_names_z():
    action = next(a for a in build_parser()._actions if "--filename_schema" in a.option_strings)
    assert "experiment, channel, well, fov, timepoint, z, ignore" in action.help
    assert '"z" marks a slot that numbers Z-planes of one image' in action.help
