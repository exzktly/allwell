"""Schema guess and Z-plane slots (``util.schema_infer``): a Z slot is never offered as the channel."""

from __future__ import annotations

import pytest

from util.schema_infer import infer_schema

WELLS = ("A01", "B02")
FOVS = ("f0", "f1")


def _names(channels, planes, *, channel_last=False):
    out = []
    for w in WELLS:
        for fv in FOVS:
            for c in channels:
                for z in planes:
                    if channel_last:
                        out.append(f"exp_{w}_{fv}_{z}_{c}")
                    else:
                        out.append(f"exp_{w}_{fv}_{c}_{z}")
    return out


def _planes(n):
    return tuple(f"z{i:02d}" for i in range(n))


CASES = {
    "3ch_2z": (("DAPI", "GFP", "RFP"), _planes(2), False),
    "1ch_5z": (("DAPI",), _planes(5), False),
    "4ch_3z_channel_last": (("DAPI", "GFP", "RFP", "CY5"), _planes(3), True),
    "2ch_11z": (("DAPI", "GFP"), _planes(11), False),
    "2ch_3z": (("DAPI", "GFP"), _planes(3), False),
}


@pytest.mark.parametrize("case", sorted(CASES))
def test_a_z_slot_is_never_the_channel(case):
    channels, planes, last = CASES[case]
    guess = infer_schema(_names(channels, planes, channel_last=last))
    assert guess is not None
    z_pos, chan_pos = (4, 3) if not last else (3, 4)
    if case == "1ch_5z":
        # one channel value is not eligible as a channel slot: the guess has none, and still must not take the Z slot
        assert guess.z_slot == z_pos
        assert "channel" not in guess.fields
        assert guess.channels == []
        return
    assert guess.z_slot == z_pos
    assert guess.fields[chan_pos] == "channel"
    assert guess.fields[z_pos] == "ignore"
    assert guess.channels == list(channels)


def test_the_summary_names_the_z_tokens():
    planes = tuple(f"z{i}" for i in range(1, 12))     # z1 .. z11: a lexical sort would end at z9
    guess = infer_schema(_names(("DAPI", "GFP"), planes))
    assert guess is not None
    assert guess.z_tokens[0] == "z1" and guess.z_tokens[-1] == "z11"
    assert guess.z_tokens == tuple(f"z{i}" for i in range(1, 12))
    assert "Position 5 reads as a Z-plane (z1 to z11), not a channel." in guess.summary()


def test_a_channel_starting_with_z_is_still_a_channel():
    guess = infer_schema(_names(("Az488", "Zs488", "z488x"), ("p",)))
    assert guess is not None
    assert guess.z_slot is None
    assert guess.z_tokens == ()
    assert guess.fields[3] == "channel"
    assert guess.channels == ["Az488", "Zs488", "z488x"]
    assert "Z-plane" not in guess.summary()


def test_a_slot_mixing_a_z_token_with_a_name_is_still_a_channel():
    guess = infer_schema(_names(("z1", "GFP"), ("p",)))
    assert guess is not None
    assert guess.z_slot is None
    assert guess.channels == ["z1", "GFP"]


def test_no_z_slot_leaves_the_guess_unchanged():
    stems = [f"exp_{c}_{w}_{fv}_t0" for w in WELLS for fv in FOVS for c in ("DAPI", "GFP")]
    guess = infer_schema(stems)
    assert guess is not None
    assert guess.fields == ["experiment", "channel", "well", "fov", "timepoint"]
    assert guess.channels == ["DAPI", "GFP"]
    assert guess.z_slot is None
    assert guess.summary() == "Detected experiment:channel:well:fov:timepoint, separator '_'. All 8 filenames sampled matched."
