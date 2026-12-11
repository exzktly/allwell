"""The settings a run states in its log before it starts, so a result can be read next to what produced it."""

from __future__ import annotations

import pipeline.stardist as _stardist

#: The segmentation methods that run StarDist, whose thresholds the log states.
STARDIST_METHODS = ("stardist_nuclei", "stardist_seeded_watershed_cell")


def log_segmentation_settings(args, fluor_tokens: list[str], log) -> None:
    """Log the segmenter, its thresholds, the channels and the top-hat options of the run *args* describes."""
    log.info("Segmentation method : %s", args.segmentation_method)
    if args.segmentation_method in STARDIST_METHODS:
        # A nucleus count is only interpretable next to the thresholds that
        # produced it, so the run states them even when they are the defaults.
        _prob = _stardist.parse_threshold(args.stardist_prob_thresh)
        _nms = _stardist.parse_threshold(args.stardist_nms_thresh)
        log.info("StarDist thresholds : prob=%s, nms=%s",
                 "model default" if _prob is None else f"{_prob:g}",
                 "model default" if _nms is None else f"{_nms:g}")
    if args.segmentation_method == "stardist_seeded_watershed_cell":
        log.info("Cytoplasm token     : %s", args.cytoplasm_token)
        log.info("Min nucleus area px : %d", args.min_nucleus_area_px)
    log.info("Fluor channels : %s", ", ".join(fluor_tokens))
    log.info("Tophat fluor   : radius=%d, enabled=%s",
             args.tophat_radius_fluor, not args.no_tophat_fluor)
    log.info("Save tophat    : %s  (storage=%s, phase=%s)", not args.no_save_tophat,
             args.tophat_dtype, args.phase_output)
