"""The classical segmenter thresholds with Li's minimum cross-entropy, not Otsu, in 2-D and in 3-D (tracker row P22, round 2).

A volume whose nuclei fade with depth and differ in brightness is the case Otsu loses: its one threshold lies between the
brightest nuclei and the background and above the dim ones, so a deep or dim nucleus gets no foreground (measured on the public
CHO stacks, ``tests/test_zstack_public_classical_seeding.py``, where it is 6 of 10 nuclei against 10 of 10 with Li). The stack
here is synthetic so the test runs in the fast lane: ellipsoidal nuclei (6 um in XY, 0.8 of that in Z, 14 of them), the signal
falling to one eighth of itself from the top plane to the bottom, each nucleus given its own brightness (log-normal, sigma 0.5),
a flat background of 10, a light blur and Gaussian noise (sigma 3); planes 1.0 um apart, pixels 0.4 um.

Every expectation is a measured number, not a bound that either threshold would pass: on seeds 0, 1 and 3 Li matches 14, 14 and 13
of the 14 nuclei and Otsu matches 11, 10 and 5.
"""
from __future__ import annotations

import math

import numpy as np
import pytest
from scipy import ndimage as ndi

from pipeline import classical_segment
from pipeline.classical_segment import segment_classical, segment_classical_3d
from pipeline.zstack_volume import VolumeScale

SCALE = VolumeScale(1.0, 0.4, 0.4)
SEEDS = (0, 1, 3)
LI_MATCHED = {0: 14, 1: 14, 3: 13}
NUCLEI = 14


def make_faded_stack(seed: int, *, ratio: float = 8.0, brightness_sigma: float = 0.5, nz=24, ny=200, nx=200, r_um=6.0):
    """``(volume, truth)``: ellipsoidal nuclei of different brightness whose signal falls by *ratio* from the first plane to the
    last, over a background of 10 with noise (the generator the P22 measurements used, kept here so the test stands alone)."""
    rng = np.random.default_rng(seed)
    z, y, x = np.ogrid[:nz, :ny, :nx]
    zu, yu, xu = z * SCALE.z_um, y * SCALE.y_um, x * SCALE.x_um
    rz, centres = 0.8 * r_um, []
    for _ in range(5000):
        if len(centres) == NUCLEI:
            break
        c = (rng.uniform(rz, nz * SCALE.z_um - 0.3 * rz), rng.uniform(0, ny * SCALE.y_um), rng.uniform(0, nx * SCALE.x_um))
        if all(math.dist(c, d) >= 2.1 * r_um for d in centres):
            centres.append(c)
    truth = np.zeros((nz, ny, nx), np.int32)
    for i, (cz, cy, cx) in enumerate(centres, 1):
        inside = ((zu - cz) / rz) ** 2 + ((yu - cy) / r_um) ** 2 + ((xu - cx) / r_um) ** 2 <= 1
        truth[inside & (truth == 0)] = i
    texture = ndi.gaussian_filter(rng.standard_normal(truth.shape), (1, 3, 3))
    texture = 1 + 0.2 * texture / texture.std()
    fade = np.exp(-(np.arange(nz) * SCALE.z_um) * math.log(ratio) / (nz * SCALE.z_um))[:, None, None]
    gain = np.concatenate([[0.0], np.exp(rng.normal(0, brightness_sigma, len(centres)))])
    img = 10.0 + 60.0 * fade * gain[truth] * texture
    img = ndi.gaussian_filter(img, (0.8 / SCALE.z_um, 0.3 / SCALE.y_um, 0.3 / SCALE.x_um)) + rng.normal(0, 3.0, img.shape)
    return np.clip(img, 0, None).astype(np.float32), truth


def matched(found: np.ndarray, truth: np.ndarray) -> int:
    """How many of the truth's nuclei have a found object at an intersection over union above 0.5 (the best one of each)."""
    n = 0
    for t in np.unique(truth)[1:]:
        inside = truth == t
        ids, hits = np.unique(found[inside], return_counts=True)
        best = max((k / (inside.sum() + (found == i).sum() - k) for i, k in zip(ids, hits) if i != 0), default=0.0)
        n += best > 0.5
    return int(n)


@pytest.mark.parametrize("seed", SEEDS)
def test_the_volume_keeps_every_nucleus_that_fades_with_depth_and_differs_in_brightness(seed):
    volume, truth = make_faded_stack(seed)
    assert truth.max() == NUCLEI
    got = matched(segment_classical_3d(volume, SCALE), truth)
    assert got == LI_MATCHED[seed], f"{got} of {NUCLEI} nuclei matched on seed {seed}, Li matches {LI_MATCHED[seed]} (Otsu 11, 10, 5)"


def test_a_plane_run_thresholds_with_li_too():
    """The 2-D path: the volume's middle plane on its own (plane 12 of seed 0: 8 nuclei cut there, of the 14), where the plane's
    dimmer nuclei lie below Otsu's threshold. Matched against the nuclei's sections on that plane: Li 5 of 8, Otsu 3 of 8."""
    volume, truth = make_faded_stack(0)
    plane = truth[12]
    assert len([t for t in np.unique(plane) if t]) == 8
    got = matched(segment_classical(volume[12], SCALE.x_um, seeds="spacing"), plane)
    assert got == 5, f"{got} of the 8 nuclei on plane 12 matched, Li matches 5 (Otsu 3)"
    # With the default seed rule (h-maxima on the distance map) the touching nuclei the 8 um spacing merged are split. Both rules
    # search the distance map inside the same border band (8 um = 20 pixels from the frame's edge; this field is 80 um across, so
    # half of its eight nuclei reach into it), and two of those nuclei are lost under both rules: 5 of 8 match, the ``spacing``
    # rule's count too (4 before a piece of the mask with no h-maximum was given a marker of its own; 7 before the band was applied,
    # which labelled each fragment of a nucleus there).
    got = matched(segment_classical(volume[12], SCALE.x_um), plane)
    assert got == 5, f"{got} of the 8 nuclei on plane 12 matched under the default seed rule, which matches 5"


@pytest.mark.parametrize("seed", (0, 1))
def test_a_camera_offset_or_a_gain_leaves_the_mask_unchanged(seed):
    """Adding 100 to every pixel, or multiplying by 100, changes no label: the threshold follows the image's own scale. A
    log-intensity threshold, the alternative measured for P22, moves with the offset; a fixed threshold moves with both."""
    volume, _truth = make_faded_stack(seed)
    base = segment_classical_3d(volume, SCALE)
    assert base.max() > 0
    assert np.array_equal(segment_classical_3d(volume + np.float32(100.0), SCALE), base), "an offset of 100"
    assert np.array_equal(segment_classical_3d(volume * np.float32(100.0), SCALE), base), "a gain of 100"


def test_the_one_foreground_is_li_for_the_plane_and_the_volume_path(monkeypatch):
    """Both segmenters call ``_foreground`` and it calls ``threshold_li`` with nothing else (no starting value, no tolerance)."""
    calls = []
    real = classical_segment.threshold_li

    def spy(*args, **kwargs):
        calls.append((len(args), tuple(kwargs)))
        return real(*args, **kwargs)

    monkeypatch.setattr(classical_segment, "threshold_li", spy)
    volume, _ = make_faded_stack(0, ny=64, nx=64)
    segment_classical(volume[0], SCALE.x_um)
    segment_classical_3d(volume, SCALE)
    # the plane's and the volume's own (on the smoothed volume), each Li, bare. The empty-plane gate takes no threshold of its
    # own: it judges each plane against the one the volume's mask was cut at (``_planes_with_signal``), because a threshold
    # recomputed on the raw volume lay above the dim planes of a nucleus that fades with depth and deleted them
    assert calls == [(1, ()), (1, ())]


# ── the run's record and settings key ───────────────────────────────────────────────────────────────────────────────────


def _opts(threshold=None, *, method="classical_threshold", pixel=0.202):
    from pipeline.classical_segment import classical_seeding

    block = classical_seeding(pixel, seeds="spacing").record()
    if threshold is None:
        for entry in ("threshold", "seeds", "h_um", "h_px"):          # an Otsu-era record: neither the threshold nor the seed rule
            block.pop(entry, None)
    else:
        block["threshold"] = threshold
    return {"segmentation_method": method, "nuclear_token": "DAPI", "classical_seeding": block}


def test_the_record_states_the_threshold_method():
    from pipeline.classical_segment import classical_seeding, classical_seeding_3d

    default = classical_segment.DEFAULT_FOREGROUND
    assert default == "li_otsu_switch"
    assert classical_seeding(0.202).record()["threshold"] == default == classical_seeding(None).record()["threshold"]
    assert classical_seeding_3d(SCALE).record()["threshold"] == default
    assert classical_seeding(0.202, "li").record()["threshold"] == "li"


@pytest.mark.parametrize("pixel", [0.202, None], ids=["micrometres", "pixels"])
def test_the_threshold_method_is_part_of_the_settings_key_whatever_the_pixel_size(pixel):
    from util.settings_digest import settings_difference, settings_digest, settings_key_aliases, settings_key_for

    li, otsu = _opts("li", pixel=pixel), _opts(None, pixel=pixel)
    assert settings_digest(li) != settings_digest(otsu)
    assert settings_digest(otsu) not in settings_key_aliases(settings_key_for(li)), "an Otsu run is not accepted as a Li one"
    assert settings_difference(otsu, li) == ["classical_threshold"]
    assert settings_difference(li, li) == []


# What the Otsu build (the commit before this row's) computed for ``_opts(None, pixel=...)``, read off that build's own
# ``classical_seeding(...).record()``: a fixed string, not computed here.
OTSU_BUILD_DIGESTS = {0.202: "8c72472a073da421", None: "e59d1921eb2741f3"}


@pytest.mark.parametrize("pixel", [0.202, None], ids=["micrometres", "pixels"])
def test_the_digest_of_an_otsu_era_record_is_the_one_the_otsu_build_recorded(pixel):
    """A record with no ``threshold`` entry adds nothing to the key, so its digest is what the Otsu build wrote for the same
    options. Were it keyed as ``"otsu"``, the digest would differ from the recorded one, and an incremental run over the old
    output would find nothing it recognised."""
    from util.settings_digest import settings_digest

    assert settings_digest(_opts(None, pixel=pixel)) == OTSU_BUILD_DIGESTS[pixel]


@pytest.mark.parametrize("pixel", [0.202, None], ids=["micrometres", "pixels"])
def test_a_record_that_states_otsu_has_the_digest_of_one_that_states_nothing(pixel):
    """Otsu is what every record with no ``threshold`` entry was made with, so stating it adds nothing to the key: an explicit
    ``otsu`` run is the Otsu build's digest, one measurement under one key, and not a Li run."""
    from util.settings_digest import settings_difference, settings_digest

    assert settings_digest(_opts("otsu", pixel=pixel)) == OTSU_BUILD_DIGESTS[pixel]
    assert settings_difference(_opts("otsu", pixel=pixel), _opts(None, pixel=pixel)) == []
    assert settings_digest(_opts("otsu", pixel=pixel)) != settings_digest(_opts("li", pixel=pixel))


def test_another_engine_has_no_threshold_to_key():
    from util.settings_digest import settings_digest

    assert settings_digest(_opts("li", method="stardist_nuclei")) == settings_digest(_opts(None, method="stardist_nuclei"))


def test_the_difference_reads_as_the_threshold_method_in_plain_words():
    from util.settings_digest import difference_phrase, settings_difference

    (key,) = settings_difference(_opts(None), _opts("li"))
    assert difference_phrase(key) == "the classical segmenter's threshold method"
