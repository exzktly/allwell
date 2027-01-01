"""Design tokens for the All-Well interface, plus a base Qt stylesheet builder.

This module is the single source of truth for colours, typography, spacing and
radii. Widget code reads the constants here rather than hardcoding values —
``tests/test_hardcoded_tokens.py`` enforces that, and names this module as the
one place a raw colour literal may be written — and the application-wide chrome
comes from :func:`qss`.

It lives in :mod:`ui` because all three panes share it and none of them owns
it. It imports nothing above the shared domain layer: ``widgets/`` is required
to reach for this module and nothing else, so a dependency here is a dependency
every reusable widget inherits. Its one import — :mod:`domain.well_palette`,
the 96 well-rank colours — is a module that imports nothing at all, and it sits
there rather than here because those colours are written to disk and two panes
must agree on them.
"""

from __future__ import annotations

import os
import sys

# ── Well palette ─────────────────────────────────────────────────────────────
# The 96 well-rank colours live in :mod:`domain.well_palette` and are
# re-exported here under the same name, so ``theme.WELL_COLORS_TUPLE`` reads
# the same as it always has.
#
# They are not screen chrome: a selection's colour is baked from its lowest
# well's rank and then *written to disk* in the ``sample_definitions`` block,
# where Review writes it and Datasets re-bakes it on a merge. Two panes that
# disagreed about the list would write two colours for the same well into the
# same file, which makes the palette shared subject matter and puts it below
# the GUI layers rather than inside them.
#
# ``widgets/`` still reaches for this module and nothing else. The dependency
# it now inherits is a module that imports nothing and holds one tuple, which
# is the reason that rule exists rather than an exception to it.
from domain.well_palette import WELL_COLORS_TUPLE



class Colors:
    """Color tokens (DESIGN_TOKENS.md §1)."""

    # ── Surfaces ─────────────────────────────────────────────────────────
    # Three surface roles (``ui/palettes.py`` names every role): the page, a
    # card on it, and a control's fill. ``hover`` / ``active`` are the states a
    # control passes through; ``titlebar`` / ``rail`` are the shell's regions.
    titlebar        = "#0A0E15"   # top window chrome
    frame           = "#06090F"   # the window's ground under the header, sidebar and status bar (ARCHITECTURE.md §8, *The window*, W1)
    canvas          = "#0B0F17"   # the page: app canvas and a field's fill
    rail            = "#0E131C"   # left rail + properties rail base
    card            = "#131A24"   # a card on the canvas
    control         = "#1D2633"   # a button's fill
    hover           = "#212B3B"   # hover state for controls/rows
    active          = "#2A3548"   # pressed / selected state
    well_unavailable = "#1F2937"  # fill for a batch-export plate button not in the dataset

    # ── Edges ────────────────────────────────────────────────────────────
    # Three edges, in increasing contrast. A field's edge is at least 3 : 1 on
    # a card so a field can be found without reading its label
    # (``tests/test_theme_contrast.py``); a button's is quieter; a hairline
    # outlines a card and divides inside one.
    hairline        = "#2A3343"   # a card's outline, dividers inside a card, painted outlines
    button_edge     = "#5C677A"   # a button's, a menu's and a popover's resting edge, at least 3 : 1 on a card
    field_edge      = "#5E6B82"   # a field's edge; also a button's edge under the pointer
    # Seams between the shell's regions (the top bar's rule, the splitter
    # handle) and the structural dividers that funnel through ``#Separator``.
    border_subtle   = "#1B2331"
    border_strong   = "#3B475C"   # an input's hover / focus-adjacent edge

    # ── Text ─────────────────────────────────────────────────────────────
    # Three inks: primary for text and values, secondary for labels, help,
    # anything quieter and a value that reads *not set*, disabled for a disabled
    # control's label and a placeholder.
    text_primary    = "#E6E9EF"
    text_secondary  = "#98A2B3"
    text_disabled   = "#717D90"
    #: Ink for a plot element that stands for something **undefined** — today
    #: the dashed edge of the bar plots' "could not be computed" placeholder
    #: and their disabled-well outline. It was called ``text_disabled`` once and
    #: documented as "disabled control label text", which it never was: both
    #: consumers are matplotlib painters, and re-pointing it at a quieter grey
    #: took the placeholder's contrast against ``plot_bg`` from 7.75:1 to
    #: 3.23:1, on the one marker whose whole job is to be noticed.
    plot_undefined_ink = "#A0AEC0"

    # ── Accent (interactive / selected) ──────────────────────────────────
    accent          = "#6B8AFD"
    accent_hover    = "#84A0FF"
    accent_pressed  = "#5772E6"   # darkened accent for :pressed
    #: The accent as the colour of text — a link, a kicker, a selected value: the accent itself where it reads at
    #: 4.5 : 1 on a card and a control, lighter where it does not (grey's accent measured 4.33 and 3.77; #1385
    #: review row D7). Fills, edges and marks keep ``accent``.
    accent_text     = "#6B8AFD"
    on_accent       = "#0B0F17"   # the label drawn on an accent fill
    selected        = "#24315C"   # a selected item's fill
    selected_fg     = "#C9D4FF"   # a selected item's text
    # A second, distinct hue for "this belongs to the other of two normal
    # groups" (e.g. Merge Plates' dataset-2 wells) — never used for an anomaly
    # or a warning. Deliberately not ``accent``: several plate-map dashboards
    # already use ``accent`` to flag an anomalous well (Concatenate's
    # merged-with-no-CSV, Subset's no-rows-matched), so a well merely
    # belonging to "the other source" must not read as suspect.
    accent2         = "#B98CF7"   # second-group tint, never an anomaly colour

    # ── Brand cue (version pill) ─────────────────────────────────────────
    # A small, theme-swappable brand chip. The default (blue) palette keeps it a
    # transparent pill with white text; a variant theme (e.g. grey) can recolour
    # the text — see ``THEMES``.
    brand           = "transparent"  # --brand    : version-pill fill
    brand_fg        = "#FFFFFF"      # --brand-fg : version-pill text

    # ── Status ───────────────────────────────────────────────────────────
    success         = "#4ADE80"   # --success
    warn            = "#F59E0B"   # --warn
    danger          = "#F87171"   # --danger
    # A well whose numbers are whole and whose output archive is gone. Its own
    # hue because the plate's contract is that no two states share a colour:
    # `warn` would say the run has work left, `success` would say it finished,
    # and the uncoloured cell would say nobody checked. Chosen by measuring
    # against every colour the plate already paints — the first two attempts
    # (`accent2`, `threshold`) were respectively reserved for non-anomaly use
    # and indistinguishable from `warn` once painted, which the plate's own
    # render guard caught.
    stale           = "#22D3EE"   # --stale : output present, archive missing

    # ── Run plate (Analyze's per-well run status map) ────────────────────
    # The run plate paints its states at once and has to stay readable for
    # someone with red/green colour vision deficiency, the commonest kind.
    # Under it, red and green collapse onto one yellow-brown axis and what is
    # left to tell colours apart is lightness and blue-against-yellow. Two
    # earlier palettes failed that: "complete" green and "failed" red read as
    # one olive, and later a light green "complete" and an amber "processing"
    # at the same lightness were reported as hard to tell apart (CIEDE2000
    # ≈ 4 between a complete well and a just-started processing dial).
    #
    # This palette puts the two states a running plate shows most on opposite
    # ends of the axis that survives: "complete" is a forest green that reads
    # as a dark khaki, and "processing" a plum that reads as a slate blue.
    # Every pair of states — including the pale "remaining" tint of each dial
    # (a well just started) — stays at CIEDE2000 ≥ 13 under normal vision and
    # under deuteranopia and protanopia at full and partial severity (Machado
    # et al. 2009). The four coloured states sit at a matched, moderate
    # chroma, so no one of them shouts; "on server" keeps blue.
    #
    # Problems are not a colour. A failed well and a partial or unfinished one
    # are both white (``run_problem``, the one fill no other state takes, and
    # the same under every vision) and say which problem with their glyph: a
    # red ✕ (``run_failed_mark``) or a dark "!". A red fill for "failed" was
    # the hue a red/green deficient viewer loses, set apart only by its ✕.
    #
    # They are plate-local on purpose, and not re-pointed status tokens:
    # ``success`` / ``danger`` / ``stale`` colour text, badges and other plates
    # across the app, and re-tuning those would repaint all of them. No theme
    # overrides these: the separation is measured against the dark panel both
    # shipped themes use, and every one is at least 3:1 against it.
    # tests/test_run_plate_is_colour_blind_safe.py holds all of that.
    run_pending     = "#918A83"   # grouped, queued for processing (warm grey)
    run_uploaded    = "#F0C74C"   # on the remote, waiting its turn (gold)
    run_processing  = "#B24DA1"   # computing right now, also re-anchoring (plum)
    run_on_server   = "#0095FF"   # computed: on the server, or locally before threshold (azure)
    run_done        = "#00854D"   # downloaded (remote) / thresholded (local) (forest green)
    run_problem     = "#F5F5F5"   # failed, partial or unfinished — the glyph says which
    run_failed_mark = "#DC2626"   # the ✕ on a failed well

    # ── Home plate (Review Home's per-well "what the run produced" map) ──
    # Held to the run plate's bars, by the same measurement, because it is the
    # same kind of map read by the same people. It reuses the run tokens where
    # the two plates show the same fact — ``run_done`` for a complete well,
    # ``run_pending`` for one staged and never processed, ``run_problem``'s
    # white for one with failures recorded — and the shared status tokens
    # ``accent`` and ``stale`` for the two anomalies it shares with
    # Concatenate and Validate. This is the one state with no match: a partial
    # well, drawn as a dial of its coverage.
    #
    # Not ``warn``. Home painted partial in ``warn`` beside a ``success``
    # complete and a ``danger`` failed, which red/green deficiency reads as
    # three shades of one olive (CIEDE2000 4.4 between complete and failed
    # under deuteranopia in the grey theme). With the new neighbours ``warn``
    # is far enough from the other states, but the grey theme's ``#FFB300`` is
    # so light that its dial's two shares come within 11.3 of each other under
    # deuteranopia, under the run plate's 12. This amber is darker, so its
    # pale uncovered share stands 15.9 off the covered one under every
    # simulated vision, and it stays ≥ 17 from every other state.
    # tests/test_home_plate_is_colour_blind_safe.py holds all of that, in
    # every theme. Not overridden by any theme, like the run tokens.
    home_partial    = "#D89820"   # partial: part of the well's fields covered (amber)

    # ── Data-viz / trace colors (categorical, keyed to wells) ────────────
    # The 96-colour ``WELL_COLORS_TUPLE`` is the canonical palette and is
    # used as-is here so that matplotlib's ``axes.prop_cycle``
    # (configured by ``widgets/plot_card.plot_palette()``) hands out the
    # same colours every other tab uses for the matching well-rank.
    trace           = WELL_COLORS_TUPLE
    threshold       = "#F5A524"   # --threshold  : dashed line + threshold chip
    threshold_dim   = "#3A2E12"   # --threshold-dim : fill behind threshold-coloured text
    gate            = "#E24A4A"   # scatter gate outline / rubber-band selector
    err_bar         = "#4A5568"   # bar-chart error-bar color
    plot_bg         = "#131A24"   # plot card fill (== panel)
    plot_grid       = "#1F2733"   # --plot-grid  : gridlines inside the figure
    plot_spine      = "#3A4658"   # --plot-spine : axis spines

    # Plot accents with a specific job, kept here rather than inline at the
    # renderer so a palette change is one edit and a reader can see them
    # beside the rest of the plot surface.
    heatmap_selection = "#FF6B35"   # outline around selected heat-map cells
    # Segmentation overlay: a cell the image border cuts (Border_Pass). Magenta
    # because it is a hue the overlay's other inks leave free that is not
    # green — and green is the app's "good" colour, while every outline the
    # overlay draws marks a removed cell. Measured ΔE ≥ 42 (CIE76) to each of
    # the overlay's other eight inks (``review_image.display_view._layer_inks``).
    exclusion_border  = "#E879F9"
    # Segmentation overlay: a cell in a field the Cell Gating FOV selection
    # leaves out (FOV_Pass). Pale lime: the yellow it was (#FDE047) sat ΔE 5
    # from the focused-cell outline (``focused_cell``), the same yellow to the
    # eye. Measured ΔE ≥ 39 (CIE76) to every other overlay ink and to the kept
    # and focused outlines; relative luminance 0.90.
    exclusion_fov     = "#DDFFAA"
    # Segmentation overlay: a cell you deleted (Curation_Pass). Salmon, not
    # ``danger`` (#F87171), which sat ΔE 28 from the red outline drawn round
    # every kept cell, so a deletion was hard to pick out. Measured ΔE ≥ 42 to
    # every other overlay ink and to both outlines; luminance 0.46.
    exclusion_deleted = "#FF9988"
    # Segmentation overlay: a cell the focus cut removed (Focus_Pass). Magenta,
    # not the borrowed ``heatmap_selection`` (#FF6B35), which sat ΔE 21 from the
    # kept-cell outline. Measured ΔE ≥ 40 to every other ink and both outlines;
    # luminance 0.29.
    exclusion_focus   = "#FF00FF"
    # Segmentation overlay: a cell of a nanowell whose rim was out of focus at its timepoint (NW_Focus_Pass).
    # Pink, the most separated hue left: measured ΔE ≥ 34 (CIE76) to the overlay's other nine inks, relative
    # luminance 0.35.
    exclusion_nanowell_focus = "#F472B6"
    # Segmentation overlay: a cell below the intensity gate (Included). It
    # shared "deleted here" with hand curation until curation got its own
    # column. Lavender, not green; measured ΔE ≥ 32 (CIE76) to the overlay's
    # other ten inks, relative luminance 0.52.
    exclusion_intensity = "#C4B5FD"
    # Segmentation overlay: a cell in the saved-cell set excluded from analysis
    # (Saved_Cells_Pass). Khaki; measured ΔE ≥ 44 (CIE76) to the overlay's
    # other eleven inks, relative luminance 0.32.
    exclusion_saved_cells = "#AA9955"
    # Segmentation overlay and nanowell crops: a kept cell's outline in the first and the second of Cell Gating's
    # size classes (``review.domain.size_classes``); a kept cell in neither keeps the ordinary kept-cell outline.
    # Green and blue, the two hue families the overlay's other inks leave free — green is fine here because these
    # are kept cells, not removed ones. Measured CIE76 ΔE ≥ 34.8 to every exclusion ink, to the kept-cell red and to
    # the focused-cell yellow, ΔE 151 to each other; relative luminance 0.72 and 0.28 (the overlay's floor).
    size_class_1      = "#11FF00"
    size_class_2      = "#1199DD"
    # Segmentation overlay: a cell outside the size class the analysis is restricted to (Population_Pass, the
    # Plotting band's Population). Turquoise: of the hues that are not green — green is the first class's own ink,
    # and a removed cell must not read as one of its members — the one furthest from everything else drawn:
    # measured CIE76 ΔE ≥ 39 to every other overlay ink, to the kept and focused outlines and to both class inks;
    # relative luminance 0.77.
    exclusion_population = "#00FFDD"
    # Segmentation overlay: a cell whose mask was removed in the track editor (MaskEdit_Pass). Olive-chartreuse
    # (hue 70): of a 5-step sweep of every colour at relative luminance >= 0.28 outside the greens, the one furthest
    # from everything else drawn. Measured CIE76 ΔE 35.4 to the nearest of the overlay's other thirteen inks, the
    # kept and focused outlines and both size-class inks; relative luminance 0.33.
    exclusion_mask_edit = "#8CA50A"
    # One cell shown on its own (the Scatter cell popup): its boundary, the
    # Segmentation overlay's default boundary ink so a cell reads the same in
    # both. And the focused cell — the one the status-bar chip names — ringed
    # on every plot that draws it and outlined in Segmentation, the overlay's
    # default "selected" ink.
    cell_outline      = "#FF4040"
    # The track viewer's and the track editor's cell outline by what its links say
    # (``review.features.tracking.link_state_compute``): a cell linked both ways (``track_linked``), and a cell with no
    # parent, with no daughter, and with neither. Linked is the healthy majority of every frame, so it is a quiet neutral
    # grey and the three problem states keep saturated hues (cyan, red and violet) that stand out against it. Linked has a
    # token of its own rather than recolouring ``cell_outline``, which is the app-wide boundary ink (the Scatter cell popup,
    # Segmentation's kept cells) and stays red there. No daughter is red, not the yellow it was: that yellow was the
    # value of ``focused_cell``, the app-wide mark of the one cell you are looking at, which Review's tracking pages draw
    # the focused track in beside crops outlined by link state, so a cell with no daughter read as the focused one; the
    # red left free when Linked went grey is the hue furthest from everything else the editor draws, and it is a darker
    # red (not ``cell_outline``'s) because a brighter one sits within CIEDE2000 13 of the grey theme's success green
    # under deuteranopia. Linked is a light grey (9.04:1 on black) and the violet a lighter, bluer violet than the
    # saturated #B040FF it was, because together they leave room for the division's magenta below to reach 4.5:1: with
    # the darker #8C8C8C grey no magenta of 4.3:1 or more keeps CIEDE2000 18 from Linked and the grey theme's accent
    # under deuteranopia, whatever the violet is, and with the old violet none keeps 18 from it under protanopia and
    # tritanopia (row U83, the user's choice). Measured CIEDE2000 >= 18.4 between every pair of the four under normal
    # vision, deuteranopia, deuteranomaly, protanopia, protanomaly and tritanopia (no parent against the violet under
    # deuteranopia); Linked >= 19.0 and no daughter >= 18.4 from the peek white, the ghost's amber, the pick accent, the
    # success green and the focused yellow in both themes; and every ink >= 3:1 against black, the dark background a
    # crop is drawn on
    # (``tests/test_tracking_link_inks_are_colour_blind_safe.py``). The words in the legend and on the cell's card carry
    # the state as well, so colour is never the only signal.
    track_linked       = "#AAAAAA"
    # Where a tracked cell is on a plane its object does not occupy (the film of a whole-volume run draws its footprint there,
    # one thin dotted line on the same dark halo as every link ink): a warm sand, chosen by measurement rather than for being quiet.
    # The blue-grey #6F86A0 it replaced was CIEDE2000 4.7 from track_division under deuteranopia (12.4 from
    # no_parent_no_daughter, 16.3 from linked). This one is >= 22.6 from every link ink above under normal vision, the four
    # red/green simulations and tritanopia, and 12.4:1 against black; it is a colour no link state uses, and the line sits on the
    # halo so it reads over a mid-grey cell as the link inks do. The solid outline of the planes the cell does occupy is told
    # from it by colour and by its dots (``viewer_view.faint_dot_mask``) (``tests/test_tracking_link_inks_are_colour_blind_safe.py`` holds it apart).
    track_off_plane    = "#F0C060"
    track_no_parent    = "#00E5FF"
    track_no_daughter  = "#C40014"
    track_no_parent_no_daughter = "#BA66FC"
    # A division (``link_state_compute.DIVISION``): the mother in the frame where she divides and her daughters in the
    # frame they appear, a magenta. It keeps every bar of ``tests/test_tracking_link_inks_are_colour_blind_safe.py`` at
    # 4.52:1 against black: CIEDE2000 >= 18.2 from the four inks above (Linked under deuteranopia is the nearest) and
    # >= 18.0 from the peek white, the ghost's amber, the pick accent, the success green and the focused yellow (in every
    # theme; the grey theme's accent under deuteranopia is the nearest) under normal vision, the four red/green simulations
    # and tritanopia, and chroma 50. The room is narrow: a search of the RGB cube found that a magenta this light fits only
    # beside a Linked grey of #A8A8A8 to #ACACAC (or one of #5A5A5A to #606060, too dark to read as the field) and a violet
    # moved off #B040FF, which is why those two inks are what they are.
    track_division    = "#B45190"
    # The editor's hold-to-peek overlay (the previous frame's outlines laid over the frame being edited): white, a neutral
    # that no link-state ink, the pick accent, the success green or the warning amber is, measured CIEDE2000 >= 14 from
    # each of them under normal vision, the four red/green simulations and tritanopia, and >= 3:1 against black, the ground
    # the picture is drawn on (``tests/test_tracking_peek_ink.py``). It was ``accent2``, a violet within a few units of the
    # "no parent and no daughter" violet.
    peek_outline      = "#FFFFFF"
    focused_cell      = "#FFE640"
    # The highlighted saved cells on the per-cell Scatter: solid points over a
    # faded cloud. Cyan, apart from the focused yellow and the khaki the same
    # set takes in Segmentation when it is excluded from analysis.
    saved_cells_highlight = "#00E5FF"
    spatial_observed  = "#4AA3FF"   # observed curve on the Spatial tab
    spatial_reference = "#FF9C4A"   # its random-reference curve
    gate_curve_a      = "#4FC3F7"   # Cell Gating optimizer, control well A
    gate_curve_b      = "#FF8A65"   # …and control well B
    hist_fill         = "#4C78A8"   # Multivariate per-feature histograms
    selection_default = "#888888"   # a saved selection with no colour of its own
    # Bar plots drawn in the "Grey" colour mode (Properties → Colours). One
    # neutral ink for every bar, for figures where the plate-rank colours are
    # decoration rather than information. A single mid grey rather than a
    # screen/publication pair because bar fill is *data* ink and follows
    # ``trace`` — ``Colors.trace`` and ``CPub.trace`` are the same tuple, so a
    # bar must not change colour when the card flips to publication mode.
    #
    # One value therefore has to read on two very different grounds, and the
    # bars are drawn at ``alpha=0.85``, so the number that matters is the
    # *composited* one. Measured (WCAG contrast of the drawn pixel against the
    # ground it sits on): 3.38:1 on the publication white ``CPub.bg``, 3.20:1
    # on the dark card fill ``plot_bg``. Both clear the 3:1 floor for
    # non-text — narrowly, because moving either way trades one ground for the
    # other, and the publication side is the one this mode mostly exists for.
    # The first choice here was a lighter #8A9099, which measures 2.61:1 on
    # white once the alpha is applied under a comment claiming it read on both.
    # ``tests/test_bar_color_mode.py`` pins the pair, so a future palette edit
    # that fails one ground fails a test rather than a reader.
    #
    # Deliberately NOT listed in any ``THEMES`` bundle. The single-token
    # argument above rests on bar fill being theme-independent the way
    # ``WELL_COLORS_TUPLE`` is; a bundle that overrode this one would restore
    # exactly the screen/publication divergence the token exists to avoid,
    # silently, since nothing downstream would notice.
    plot_mono = "#727880"

    # The Line-graph "Grey" mode's shade ramp (Properties → Colours). Several
    # greys rather than the one ``plot_mono`` the bars take, because bars are
    # already told apart by their tick labels and traces are not: collapsing
    # every line onto one ink would leave a panel of curves with nothing but a
    # legend to separate them.
    #
    # Five shades spanning ``#585858``…``#A8A8A8``, twenty levels apart. The
    # span is the point and it was arrived at by measuring, because the obvious
    # rule — "every shade clears the 3:1 non-text floor on **both** the
    # publication white and the dark card" — turns out to *cap* the range at
    # ``#686868``…``#949494``. Fitting a fifth shade inside that band takes the
    # step from 14 levels down to 11 and makes the ramp harder to read, not
    # easier: the rule was buying a guarantee at the cost of the separation it
    # was supposed to protect.
    #
    # What the measurement shows is that the two grounds fail at *opposite*
    # ends, so no shade is ever weak on both. WCAG contrast against white /
    # ``#131A24`` / the darkest bundle ground ``#0A0C10``:
    #
    #   #585858 → 7.11 / 2.46 / 2.75
    #   #6C6C6C → 5.25 / 3.33 / 3.73
    #   #808080 → 3.95 / 4.43 / 4.96
    #   #949494 → 3.03 / 5.76 / 6.45
    #   #A8A8A8 → 2.38 / 7.35 / 8.23
    #
    # So every shade clears 3:1 on at least one ground, the weakest reading
    # anywhere is 2.38:1 — for a two-point line, not text — and the ends that
    # soften are the ends the other ground renders strongest. The identity a
    # reader can rely on regardless is the *marker* and the *dash pattern*,
    # neither of which costs anything in contrast; the shade is the fast,
    # approximate cue that separates neighbouring traces at a glance.
    #
    # Evenly spaced rather than eyeballed: an uneven ramp spends its band
    # unevenly, and the pair that ends up closest is the pair a reader cannot
    # separate. ``tests/test_line_color_mode.py`` pins the floors, the
    # at-least-one-ground rule and the spacing, so a palette edit that breaks
    # any of them fails a test rather than a reader. Theme-independent for the
    # same reason ``plot_mono`` is: a trace is data ink and must not change
    # colour when the card flips to publication.
    plot_grey_ramp = (
        "#585858",
        "#6C6C6C",
        "#808080",
        "#949494",
        "#A8A8A8",
    )

    # The nanowell occupancy ramp: cells in a nanowell at baseline, 0 / 1 / 2 / 3+ (the Nanowells page).
    # Occupancy is ordinal, so it is one hue with lightness rising with occupancy, not four unrelated hues,
    # and it sits in the accent family, clear of the metric colour maps and of the status colours.
    #
    # **A stated exception to "data ink does not flip".** That rule protects *identity* colours — which
    # well is which — and occupancy is a magnitude. A ramp that rises in lightness on the dark card must
    # fall in lightness on publication white, or its top class vanishes (#E6ECFF is 1.18:1 on white), so
    # ``CPub.occupancy_ramp`` is the same ramp with the order of contrast reversed: more cells, more
    # contrast, on whichever ground the figure has. Every shade clears 3:1 against its ground, and class 0
    # is also drawn hollow, so 0 and 1 never rest on colour alone. ``tests/test_nanowell_theme.py`` pins
    # the contrast, the ordering and the pairing.
    occupancy_ramp = ("#7C8AA8", "#4E6BD8", "#8FA8FF", "#E6ECFF")
    # A nanowell whose baseline has no count: occupancy unknown. Neutral, as every no-number mark is.
    occupancy_unknown = "#727880"

    # ── Contrast inks for "always opaque against any background" use ─────
    # Widgets that paint white-on-dark or black-on-light edges should use
    # these instead of hardcoded ``#FFFFFF`` / ``#000000``. They remain
    # constant across theme switches because the highlight/shadow
    # semantics (lighter than the surface vs darker than the surface)
    # already hold regardless of palette polarity in the v2 dark design.
    ink_light       = "#FFFFFF"
    ink_dark        = "#000000"

    # ── Translucent overlays (rgba; kept as editable constants) ──────────
    inset_hilite    = "rgba(255, 255, 255, 0.30)"  # top inset on "lit" wells
    inset_shadow    = "rgba(0, 0, 0, 0.30)"        # bottom inset on "lit" wells
    focus_ring      = "rgba(107, 138, 253, 0.35)"  # --ring-focus
    drop_shadow_md  = "rgba(0, 0, 0, 0.35)"        # --sh-2 floating overlay shadow
    inner_line_dk   = "rgba(0, 0, 0, 0.40)"        # --sh-1 hairline drop
    success_glow    = "rgba(74, 222, 128, 0.12)"   # halo around the "saved" dot
    # Laid over a figure that is being recomputed, under a "Computing…" message.
    # A figure can be the dark plot theme or publication white, and a busy one
    # (the nanowell array is hundreds of coloured marks); text drawn straight on
    # it was lost on both, and invisible on white. The scrim dims whatever is
    # beneath to one dark, even ground, which makes the message legible on
    # either and also says the figure under it is about to change.
    busy_scrim      = "rgba(10, 12, 16, 0.72)"


class CPub:
    """Publication-preview plot surface (DESIGN_TOKENS.md §9).

    A *plot-canvas* theme, not app chrome — the surrounding panel stays dark even
    when the figure interior is white. These feed matplotlib ``rcParams``
    (``figure.facecolor`` / ``axes.facecolor`` / ``axes.edgecolor`` /
    ``xtick.color`` / ``ytick.color`` / ``text.color`` / ``grid.color``); they do
    not appear in :func:`qss`. Used for the "Publication" mode of `PlotCard` and
    as the default background for exported figures.
    """

    bg          = "#FFFFFF"   # --pub-bg        : figure facecolor (print white)
    bg_subtle   = "#F8F9FB"   # --pub-bg-subtle : axes facecolor when a slight inset reads better
    text        = "#1A1D24"   # --pub-text      : title / label text
    text_muted  = "#4C5360"   # --pub-text-muted: tick labels, secondary annotations
    text_faint  = "#999999"   # --pub-text-faint: placeholder/unavailable-content text
    grid        = "#E5E7EB"   # --pub-grid      : gridlines
    spine       = "#4C5360"   # --pub-spine     : axis spines

    # Ink levels for the chrome an exported figure draws around its content.
    # A saved figure is transparent and lands on a white page, so this side of
    # the palette runs dark-on-light — the app's own chrome colours are
    # unreadable there. Named for what each one draws rather than by shade, so
    # a caller picks a role and not a grey.
    label_group = "#111111"   # faceted group-band label (the strongest)
    label_inner = "#333333"   # inner (per-cell) axis label
    label_corner = "#666666"  # the corner label where the two axes meet
    band_face   = "#DFE5EC"   # fill behind a rotated group band
    err_bar     = "#333333"   # error bars on an exported bar/scatter figure
    well_disabled = "#404040" # a well the export deliberately greys out
    placeholder = "#9AA0A6"   # "no data here" text inside an exported cell

    # Publication-mode trace cycle. Uses the same ``WELL_COLORS_TUPLE`` as
    # ``Colors.trace`` (screen mode) so a well's colour is consistent
    # regardless of whether the plot card is in screen or publication
    # mode, and every other tab agrees with what the plot is drawing.
    # If a future iteration needs darkened variants for paper-figure
    # contrast, derive them here from the canonical tuple rather than
    # diverging by hand.
    trace       = WELL_COLORS_TUPLE

    # The nanowell occupancy ramp on publication white (see ``Colors.occupancy_ramp``): the same four
    # classes, darkening with occupancy so the top class has the most contrast against white.
    occupancy_ramp = ("#6B7588", "#6F86E8", "#3F5BC4", "#1C2B73")


# Convenience alias retained for back-compat with callers that imported
# the older ``TRACE_PUB`` name (e.g. matplotlib rcParam loaders).
TRACE_PUB = list(CPub.trace)


class Typography:
    """Type tokens (DESIGN_TOKENS.md §2)."""

    # NOTE: Qt's QSS parser treats every name in the family list as a real
    # face. The CSS generics ``sans-serif`` / ``monospace`` / ``system-ui``
    # are NOT in Qt's font registry — using them triggers an alias-table
    # walk on every QSS evaluation and Qt logs ``qt.qpa.fonts: Populating
    # font family aliases took NN ms. Replace uses of missing font family
    # …``. The values below are placeholders; ``allwell.main`` overwrites
    # both at startup with the platform's real default UI family
    # (``QApplication.font().family()`` — e.g. "Segoe UI" on Windows,
    # ".AppleSystemUIFont" on macOS) and real fixed-pitch family
    # (``QFontDatabase.systemFont(FixedFont).family()`` — e.g. "Menlo"
    # on macOS, "Consolas" on Windows) so QSS interpolation always
    # resolves to a registered family.
    family      = "sans-serif"
    family_mono = "monospace"

    # font sizes (px) — ARCHITECTURE.md §8, *Seven rules*
    caption_size = 12   # eyebrows, tick labels — the design language has four sizes: 12, 13, 15, 17
    small_size   = 12   # --fs-small   : buttons, segmented text, status bar
    body_size    = 13   # --fs-body    : default body, list rows, property labels
    emph_size    = 13   # emphasized inline labels, control values (the body size; weight carries the emphasis)
    h3_size      = 15   # --fs-h3      : panel sub-titles
    h2_size      = 17   # --fs-h2      : plot card titles, dialog titles

    # weights — ARCHITECTURE.md §8, *The six text roles* (CSS numeric values; map to QFont.Weight in widget code)
    regular  = 400
    medium   = 500
    semibold = 600
    bold     = 700

    # (size, weight) pairs per role
    title   = (h2_size,      semibold)   # plot card / dialog titles
    heading = (h3_size,      semibold)   # panel sub-titles ("Quick select")
    body    = (body_size,    regular)    # default body text, list rows
    label   = (small_size,   medium)     # labels-on-controls, button text
    caption = (caption_size, medium)     # uppercase eyebrow section labels, ticks
    mono    = (small_size,   regular)    # numeric readouts (use ``family_mono``)


class PlotType:
    """Point sizes for text drawn **inside a matplotlib figure**: the plot's type scale, as ``Typography`` is the
    chrome's. Every renderer names one of these rather than writing a number, so a change to how plot text is sized
    — larger for a phone, smaller for a dense figure — is an edit here rather than at 240 call sites
    (``tests/test_hardcoded_tokens.py::test_no_literal_plot_text_sizes``).

    Titles, axis labels and ticks of a figure that goes through the style pass are resized from the Properties
    sidebar's preferences after the renderer draws them; these sizes are what a renderer draws first, and what every
    other text in a figure keeps — notes, counts, cell values, a colour bar's label, a key's entries."""

    micro   = 6     # the smallest a figure prints: a crowded panel's per-dot counts, a key's fine print
    caption = 7     # footers, captions, per-cell values, "n = …" counts, notes under a panel
    small   = 8     # annotations, colour-bar labels, legends, a panel's own heading in a grid of panels
    body    = 9     # a figure's running text: a message drawn in place of a plot, a key's title
    emph    = 10    # a panel title, an empty figure's message
    title   = 11    # a figure's own title where no style pass sets it


class ReportType:
    """Point sizes of the headless PDF report (``review/features/saved_plots/_report.py``): a document, laid out
    on a page rather than in a plot card, so a type scale of its own."""

    body     = 12
    subtitle = 13
    heading  = 16
    section  = 22
    cover    = 28


class Spacing:
    """4-px linear spacing scale (DESIGN_TOKENS.md §3)."""

    xs  = 4    # --s-1 : icon ↔ label gap, tightest gutter
    sm  = 8    # --s-2 : default control gap
    md  = 12   # --s-3 : field-row gap, padding inside cards
    lg  = 16   # --s-4 : padding inside panels, gap between blocks
    xl  = 24   # --s-6 : outer gutter between major panels


class Radii:
    """Border-radius tokens: three radii — a control 4, a card 6, an overlay 10.

    Shared by every palette (``ui/palettes.py`` overrides colours only).
    """

    xs   = 4     # file chip, logo tile, tiny inline indicators: a control's radius
    sm   = 4     # buttons, inputs, chips — a control
    md   = 6     # cards (plot card, plate card, panel sections)
    lg   = 10    # floating overlays (toasts, drawers, menus, dialogs)
    pill = 999   # --r-pill : status dot rings, count badges


class Metrics:
    """Control padding tokens (px) — themeable for density.

    Split out from :class:`Spacing` (a pure 4-px layout scale) so the *inside* of
    buttons/inputs can be tightened (a denser, flatter "instrument-panel" control
    feel) without disturbing the layout gutters. :func:`qss` reads these for the
    button / tool-button / input / combo paddings. These tightened values are the
    shared default for both bundled themes (``blue`` and ``grey``).
    """

    #: How far in from the rail's edge every full-width row on it starts and stops: the rail head
    #: (``QToolButton#DatasetButton``'s side margins) and each page row (``RailNavRowBody``'s), so the grey head and
    #: the blue selected row are one width. Both rules read this; a rule that writes its own number lets them drift.
    rail_inset   = Spacing.sm

    btn_pad_v    = 4   # QPushButton / QToolButton vertical padding
    btn_pad_h    = 9   # QPushButton horizontal padding
    toolbtn_pad_h = 4  # QToolButton horizontal padding (kept compact)
    input_pad_v  = 4   # QLineEdit / QSpinBox / QComboBox vertical padding
    input_pad_h  = 8   # …horizontal padding
    # Floor under a spin box's *text* area, so a short range still leaves room
    # for the number in it.
    #
    # Measured rather than chosen: Qt sizes a QSpinBox's text area to the widest
    # value the range can hold plus a margin that does not grow with the range:
    # **5 or 6 px** at the UI size, the exact figure depending on how the font's
    # digit widths round to whole pixels (6 throughout in DejaVu Sans; 5 for a
    # 0–65535 box in Inter). Either figure is under half a digit, so
    # any platform whose text renders slightly wider than the metric predicted —
    # a different font fallback, a hinting difference, a fractional-DPI scale —
    # clips the value, and on a two-digit box there is nothing left to read.
    # Groups' "Replicates per group" (range 1–12) is the one that was reported.
    #
    # A floor rather than more padding, because padding does not help: Qt lays
    # the up/down buttons out *inside* the box's right padding, so
    # ``padding-right`` widens the widget and leaves the text area exactly as it
    # was. ``min-width`` applies to the contents rect and is the only lever that
    # grows the part the number is drawn in.
    #
    # 28 px takes a one- or two-digit box from 5–6 px of slack to 20 / 15, and
    # costs at most 14 px of width. Boxes whose own range already asks for more
    # than this are untouched.
    #
    # It is a floor under the *size hint* only. Qt's stylesheet engine also
    # turns ``min-width`` into an explicit minimum width on the widget (60 px at
    # this size), which a layout short of room squeezes the box down to — a
    # 14 px text area. ``widgets.spin_box.SpinBox`` raises that minimum to the
    # whole size hint, which is why the app builds no bare ``QSpinBox``.
    spin_min_w   = 28
    # Right padding a spin box reserves for its own up/down buttons, so they are
    # laid out in space of their own rather than over the number.
    #
    # Qt puts the stepper INSIDE the box's right padding. With the app's ordinary
    # 8 px there, the 14 px buttons have 6 px more than the padding allows for,
    # and whether that comes out of the text depends on the platform style —
    # which is the shape of a bug that clips the value on one operating system
    # and not another. Reserving the buttons' own width plus the normal gutter
    # removes the question: measured here, it widens the control and leaves the
    # text area exactly as wide as it was, which is what "reserved" means.
    spin_buttons_w = 14 + 8
    # Width of a right-hand inspector dock. One number for every dock in the
    # Review pane, so the Properties sidebar and the Playground's controls do
    # not open to different widths and read as two different kinds of panel.
    dock_w       = 360
    # The label column of a right-dock inspector's section (``widgets.collapsible_section.dock_grid``): the
    # Properties panel's rows and the track editor's cell inspector's, one width so the two read as one kind of panel.
    dock_label_w = 96
    # Width of the track editor's cell inspector, the column beside the three-frame strip (the width the Detail tab's
    # track viewer is designed for: ``_Docs/design/tracking/DESIGN.md`` §4). It looks like the docks above but is not
    # ``dock_w`` wide: on a 1440 x 900 screen (the editor window 1368 x 855) a 360 px column takes the middle frame from
    # 628 to 580 px square, under the 600 px the strip is held to (``test_tracking_editor_strip_fits_a_desk``), the next
    # frame from 209 to 193, and three equal frames from 349 to 322.
    cell_inspector_w = 280
    # The smallest the track editor's middle frame (the picture being edited) may be: the editor's minimum window size is
    # built from it (``strip_compute.minimum_strip``), so shrinking the window keeps a frame a cell can still be clicked on
    # (at 920 x 424 the middle frame was 119 px before this held it).
    editor_min_frame = 300
    # The navigation rail down the left of a pane: Review's sidebar and the
    # Datasets tool panel both set exactly this width, and the title bar's mode
    # segment is pinned to it so they line up as one column rather than two
    # that nearly agree. It lived as
    # `app_shell_view.RAIL_W` inside the Review pane while the other two panes
    # imported it across a package boundary to stay aligned.
    #: How far in from a Review page's left edge its content starts: its first line, its controls, its notes. A
    #: canvas, a table or a scroll area may run to the edge. Measured on every page by the page tour
    #: (``tests/_layout_checks.page_inset``).
    page_inset   = Spacing.md
    rail_w       = 329
    # Analyze's form column. Analyze has no rail (ARCHITECTURE.md §8, *The pages*): the form
    # is the page's left column, its sections cards holding a label column and
    # a field column, about 430 wide in the mock-up.
    form_column_w = 430
    # A Datasets tool page's column: title, help, cards and the foot row stop
    # here, on the canvas, rather than stretching across a wide window (ARCHITECTURE.md §8, *The pages*).
    tool_page_w = 720
    # Vertical and horizontal padding the item delegate takes inside a list or
    # tree row. Tokens rather than literals in the QSS because a caller sizing a
    # row's **index widget** has to add them back: Qt gives that widget the
    # item rect minus this padding, so a size hint taken from the widget alone
    # comes out short by exactly this much. The × on a Variables rail row was
    # laid out 10 px tall inside an 18 px button and rendered as its top half.
    list_item_pad_v = 4
    list_item_pad_h = 6
    # Thickness of a divider hairline. One pixel is the design intent
    # everywhere; the token exists so the number is stated once rather than
    # written out at each of the dozen frames and QSS pins that use it.
    hairline     = 1
    # The ring round the focused cell's Cell Browser tile: the style sheet's ``#CellThumb[focused="true"]`` border, and the
    # ring a Side view tile paints again over its pictures (``cell_browser/tiles_view.paint_focus_ring``), so the two agree.
    focus_ring   = 2

    # Control geometry shared across panes. Each is one *role*, not a size on a
    # scale: two roles that happen to share a number today stay separate tokens
    # so either can move without dragging the other with it. Values are the
    # ones the call sites already carried.
    combo_min_w    = 140  # channel / property combos
    combo_min_w_sm = 120  # the narrower combos in the Cell Browser panels
    num_field_w    = 70   # a numeric entry (LUT min/max, vmin/vmax)
    num_field_w_lg = 80   # …where the value can run longer
    short_field_w  = 64   # a short control beside a longer one (steps, sort dir)
    stepper_w      = 96   # a Stepper and any label pinned to match it
    icon_btn_w     = 28   # a square glyph-only button (zoom, close, delete)
    # The height of every control in the track editor's window (``review/features/tracking``): a button, a switch, a
    # segment of a tool cluster, the View menu button. One height, so a row of them reads as one family (the UI review
    # measured five heights, 25 to 34 px, in that window).
    control_h      = 26
    swatch_w       = 28   # a colour swatch chip (its height varies by host)
    cell_square    = 56   # one plane of a Cell Browser *Planes strip* tile: the square a cell's crop is fitted in
    scroll_max_h   = 200  # a scroll area capped so it cannot eat its page
    # Everything a QCheckBox occupies beside its label text: the indicator, the
    # QSS ``spacing`` between it and the label, and Qt's own focus/frame margin.
    # A measurement, not arithmetic over the QSS tokens — those account for only
    # 26 px of it. Taken as ``sizeHint().width() - fontMetrics().horizontalAdvance(text)``
    # on a polished checkbox under this stylesheet, which reads 30–33 across the
    # fluor-row labels; rounded up so the widest of them still clears. It is a
    # floor for call sites that cannot use ``sizeHint()`` because they run before
    # the global stylesheet is applied and it under-reports there.
    checkbox_chrome_w = 34
    # The label column of a form (``widgets/form_grid.FormGrid``): one width for every row, so the controls
    # line up. The redraws' 112.
    form_label_w   = 112
    # The widest a band's choice field (``ControlSpec(max_width=…)``) is held at, so one long entry elides rather than
    # pushing the band onto a second row. Wide enough for every Property entry the Plotting band offers ("Mean
    # Intensity" needs 121 px under this stylesheet); 112, the label column's width, cut every one of them short.
    band_choice_w  = 136


def _icon_path(name: str) -> str:
    """Absolute forward-slash path to a bundled UI icon (dev + frozen).

    Used by :func:`qss` for native subcontrol glyphs — the dropdown chevron on
    combo boxes / menu-backed tool buttons and the spin-box up/down arrows — so
    they paint a consistent shipped SVG instead of Qt's inconsistent (and on the
    dark theme, invisible) native arrows.
    """
    # `assets/` is repository-level and this module is one level down in `ui/`,
    # so the source-tree base is the *parent* of this file's directory. Resolving
    # it beside the file instead points at `ui/assets/icons`, which does not
    # exist — and `qss()` embeds the path into a stylesheet string rather than
    # opening it, so Qt silently draws no glyph and every affected control loses
    # its chevron with nothing logged. A frozen build keeps `_MEIPASS`, the
    # bundle root, where the spec ships `assets/icons` directly.
    base = getattr(sys, "_MEIPASS",
                   os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return os.path.join(base, "assets", "icons", name).replace(os.sep, "/")


def size_class_inks() -> tuple:
    """``((colour, name), …)``, one per size class in the rule's order (``review.domain.size_classes``): the ink a
    kept cell of that class is outlined in, and the word a caption names that ink by. One place, so the
    Segmentation overlay and the nanowell crops cannot give one class two colours."""
    return ((Colors.size_class_1, "green"), (Colors.size_class_2, "blue"))


def row_remove_qss(object_name: str) -> str:
    """The rules for the × that takes a row off a list, for *object_name*.

    An emitter for the same reason :func:`link_row_qss` is one: Home's Recent
    datasets card takes its styling from the application sheet while an
    ``EmptyState`` sets its own, so the two surfaces cannot share a rule unless
    something writes it twice.

    Quiet by default and warning-coloured under the cursor. The button is
    already revealed by hover — see ``widgets/removable_row`` — so this is the
    second half of the same statement rather than the whole of it: what appears
    is a muted mark, and what it will do is only said once the pointer is on the
    mark itself.
    """
    c, t, r = Colors, Typography, Radii
    return f"""
QPushButton#{object_name} {{
    background: transparent;
    border: none;
    border-radius: {r.sm}px;
    color: {c.text_secondary};
    font-size: {t.small_size}px;
    padding: 0px;
}}
QPushButton#{object_name}:hover {{
    background-color: {c.hover};
    color: {c.warn};
}}
"""


def link_row_qss(object_name: str) -> str:
    """The rules for a row in a column of secondary links, for *object_name*.

    Two places draw this row — Home's Recent datasets card and the column of
    entries an ``EmptyState`` can carry — and they must look identical, because
    on Home they *are* the same list shown in the two states of one page. They
    cannot share an object name (a button on a card is not part of an empty
    state, and the name is what a reader greps), and they cannot share a
    stylesheet host either: ``EmptyState`` sets its own, so that its placeholder
    renders the same wherever it is embedded. So they share this instead. Two
    copies of four rules is how the same control ends up looking like two
    controls after one of them is adjusted.

    A list, not a row of tiles: borderless until hovered, left-aligned so the
    names form an edge the eye can run down, full width so the whole row is the
    target rather than the text in it. A disabled row is a folder that is not
    reachable right now and stays legible — the point of showing it at all is
    that the user can see their history is intact and a drive is missing.
    """
    c, t, r, s = Colors, Typography, Radii, Spacing
    return f"""
QPushButton#{object_name} {{
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: {r.sm}px;
    color: {c.text_primary};
    font-size: {t.small_size}px;
    padding: {s.xs}px {s.sm}px;
    text-align: left;
}}
QPushButton#{object_name}:hover {{
    background-color: {c.hover};
    border-color: {c.field_edge};
}}
QPushButton#{object_name}:pressed {{
    background-color: {c.control};
}}
QPushButton#{object_name}:disabled {{
    color: {c.text_disabled};
}}
QPushButton#{object_name}:focus {{
    border-color: {c.accent};
}}
"""



#: The named buttons the focus ring reaches (:func:`_focus_ring_named`): each the full selector of the button's own
#: rule, so the ring's rule has the same specificity and, written later, wins. Buttons that carry a widget-level
#: sheet of their own are ringed there (``widgets.empty_state``, and :func:`link_row_qss`).
FOCUS_RING_NAMED = (
    "#ChipGroup QToolButton#Chip",
    "SegmentedControl QToolButton#Segment",
    "QToolButton#IconButton",
    "QToolButton#DatasetButton",
    "QToolButton#InspectorBack",
    "QToolButton#LutReset",
    "QToolButton#LutReverse",
    "QPushButton#LutTrigger",
    "QToolButton#PhoneMenuButton",
    "QToolButton#PhonePageButton",
    "QToolButton#PhoneOptionsButton",
    "QToolButton#PhoneControlsButton",
    "QToolButton#PhoneWellsButton",
    "QPushButton#PlotCardStatsChip",
    "QPushButton#HomeThumbTile",
    "QToolButton#RailToggle",
    "QToolButton#RepBtn",
    "QToolButton#RowChip",
    "QPushButton#VariableValueChip",
    "QPushButton#VariablesLink",
    "QToolButton#TrackRelativeCard",
    # The Image Table's shelf (``review/features/image_browser/image_table/_shelf_qss.py``): its option, channel and
    # LUT-fit buttons and the plate's Clear draw a hairline edge, so they take the ring like every other edged button.
    "QToolButton#ITBOpt",
    "QToolButton#ITBSeg",
    "QToolButton#ITBLutFit",
    "QToolButton#ITBClear",
)

#: Of :data:`FOCUS_RING_NAMED`, the states whose edge is already the accent: ringed in ``selected_fg`` instead.
FOCUS_RING_ON_ACCENT = (
    "#ChipGroup QToolButton#Chip:checked",
    "QToolButton#IconButton:checked",
    'QToolButton#TrackRelativeCard[lit="true"]',
)


#: Named buttons in a state drawn on the accent fill: ringed in the label's ink on that fill, ``on_accent``.
FOCUS_RING_ON_ACCENT_FILL = (
    "QToolButton#PhoneTextSizeButton:checked",
    "QToolButton#PhoneMenuButton:checked",
)


def _focus_ring_named(c) -> str:
    """The focus-ring rules for :data:`FOCUS_RING_NAMED`, :data:`FOCUS_RING_ON_ACCENT` and
    :data:`FOCUS_RING_ON_ACCENT_FILL`, in colours *c*."""
    rules = ((FOCUS_RING_NAMED, c.accent), (FOCUS_RING_ON_ACCENT, c.selected_fg),
             (FOCUS_RING_ON_ACCENT_FILL, c.on_accent))
    return "\n".join(",\n".join(f"{sel}:focus" for sel in sels) + f" {{\n    border-color: {ink};\n}}"
                     for sels, ink in rules)


def apply_app_stylesheet(app, sheet: str) -> bool:
    """Give *app* the application stylesheet *sheet*, unless it already has it.

    ``QApplication.setStyleSheet`` re-polishes every widget alive in the
    process, whatever the text — and a widget built later is styled from the
    application's sheet anyway, so applying the same text again changes
    nothing on screen. It is not free: the shell and Review each applied the
    sheet while the window was built, and in a process that has built windows
    before (the slow test lane, where a built app is never reclaimed) each
    call walked every leftover widget too — 55 s of a 65 s fourth build, over
    13,788 widgets. Returns whether the sheet was applied.
    """
    if app is None or app.styleSheet() == sheet:
        return False
    app.setStyleSheet(sheet)
    return True


def qss() -> str:
    """Return the application-wide base stylesheet.

    All color values are interpolated from :class:`Colors` / :class:`Typography`
    / :class:`Radii` / :class:`Spacing`; there are no hardcoded hex literals in
    the returned string.
    """
    c, t, r, s, m = Colors, Typography, Radii, Spacing, Metrics
    _chev = _icon_path("chevron-down.svg")
    _chev_up = _icon_path("chevron-up.svg")
    _check = _icon_path("check.svg")
    _link_row_home = link_row_qss("HomeRecentTile")
    _row_remove_home = row_remove_qss("HomeRecentTileRemove")
    # The six text roles and the unset value (ui/text_roles.py), last among the label rules so a role is what
    # a label that carries one looks like. Imported here, not at module scope: that module builds Qt labels,
    # and this one is read by every widget before Qt is needed.
    # heavy: would load PySide6
    from ui import buttons as _button_kinds
    from ui import text_roles as _text_roles
    _roles = _text_roles.qss(c, t)
    _buttons = _button_kinds.qss(c, t)
    # heavy: would load PySide6
    from widgets import notice as _notice
    from widgets import status_chip as _status_chip
    _notices = _notice.qss(c, r)
    _chips = _status_chip.qss(c, t, r)
    # cycle: theme -> component_qss -> theme
    from ui import component_qss as _component_qss
    _components = _component_qss.qss(c, t, r)
    return f"""
* {{
    font-family: {t.family};
    font-size: {t.body_size}px;
    color: {c.text_primary};
    selection-background-color: {c.accent};
    selection-color: {c.on_accent};
    outline: 0;
}}

QWidget {{
    background-color: {c.canvas};
    color: {c.text_primary};
}}
QMainWindow, QDialog {{
    background-color: {c.canvas};
}}
QScrollArea {{
    background-color: {c.canvas};
    border: 0;
}}

/* ── Structural frames (opt-in via objectName / dynamic property) ─────── */
QFrame#Panel, QFrame[panel="true"] {{
    background-color: {c.card};
    border: 1px solid {c.border_subtle};
    border-radius: {r.md}px;
}}
/* Home's saved-plot thumbnails. A tile is a button that looks like a card: it
   carries the figure and its title as child labels, so the chrome here is the
   frame around them and the hover state that says it can be pressed. */
QPushButton#HomeThumbTile {{
    background-color: {c.card};
    border: 1px solid {c.border_subtle};
    border-radius: {r.md}px;
    padding: 0;
    text-align: center;
}}
QPushButton#HomeThumbTile:hover {{
    border-color: {c.accent};
}}
QPushButton#HomeThumbTile:pressed {{
    background-color: {c.hover};
}}
/* A value chip on Home -> Variables: click one to give it to the wells
   selected on the plate. Reads as a token rather than a command button — the
   plate is what the user is acting on, and a row of full-weight buttons above
   it would compete with it.

   The border is stated once, for all four sides. The chip's left edge carries
   the value's own plate colour, and that block is set per chip in
   ``plate_view.value_chip`` because it is the only part that varies — so this
   rule deliberately says nothing about the left edge on its own. A separate
   ``border-left`` here would be a second declaration of the same edge, present
   only to be overridden, and every value chip in the app renders with the
   override in force. */
QPushButton#VariableValueChip {{
    background-color: {c.control};
    border: 1px solid {c.button_edge};
    border-radius: {r.sm}px;
    color: {c.text_primary};
    font-size: {t.small_size}px;
    padding: {s.xs}px {s.sm}px;
}}
/* The × that deletes a variable, on its own rail row. Quiet until the row is
   under the cursor: it destroys a definition and every well assignment under
   it, so it should not read as the row's primary action while the user is
   picking which variable to look at. */
QToolButton#VariableRowDelete {{
    background: transparent;
    border: none;
    border-radius: {r.sm}px;
    color: {c.text_secondary};
    font-size: {t.small_size}px;
    padding: 0px;
}}
QToolButton#VariableRowDelete:hover {{
    background-color: {c.hover};
    color: {c.warn};
}}
QPushButton#VariableValueChip:hover {{
    background-color: {c.hover};
    border-color: {c.border_strong};
}}
/* The Variables tab's own chrome. The header band states which variable the
   plate is showing — one rail selection decides four things and nothing else on
   the page writes the answer down. The message line under it is the tab's one
   place for "what just happened"; it is styled as an accent note rather than as
   a muted hint precisely so it is not mistaken for the standing captions
   around it, which is how the fill's confirmation used to go unread. */
QWidget#VariablesHeader {{
    background-color: {c.card};
    border-radius: {r.sm}px;
}}
QLabel#VariablesCaption {{
    font-size: {t.caption_size}px;
    font-weight: {t.semibold};
    color: {c.text_secondary};
    letter-spacing: 0.08em;
}}
QLabel#VariablesHeaderValue {{
    font-size: {t.small_size}px;
    font-weight: {t.semibold};
    color: {c.text_secondary};
}}
QLabel#VariablesMessage {{
    color: {c.accent_text};
    font-size: {t.small_size}px;
    padding: {s.xs}px 0px;
}}
/* What the plate currently has selected. Body weight rather than muted: it is
   the answer to the question the user is in the middle of asking, and every
   other line on this half of the page is a caption or a hint. */
QLabel#VariablesSelection {{
    color: {c.text_primary};
    font-size: {t.small_size}px;
}}
/* The four selection shortcuts. Borderless until hovered, so a row of them
   reads as links beside the sentence they act on rather than as four more
   command buttons competing with the chips below. */
QPushButton#VariablesLink {{
    background-color: transparent;
    border: 1px solid transparent;
    color: {c.accent_text};
    font-size: {t.small_size}px;
    padding: {s.xs}px {s.sm}px;
}}
QPushButton#VariablesLink:hover {{
    background-color: {c.hover};
    border-color: {c.field_edge};
}}
QPushButton#VariablesLink:disabled {{
    color: {c.text_disabled};
}}
/* Home's recent-dataset rows, and the × that takes one off the list — one
   definition each, shared with EmptyState's entries; see ``link_row_qss`` and
   ``row_remove_qss``. */
{_link_row_home}
{_row_remove_home}
/* A panel the app has just navigated the user to. Set for a moment after a
   jump-to-this-card action, so the eye lands on the right card in a gallery of
   near-identical ones — the arrival is otherwise silent and the reader has to
   re-find by title what the click already picked out. */
QFrame#Panel[focusflash="true"] {{
    border: 1px solid {c.accent};
}}
QFrame#Rail, QFrame[rail="true"] {{
    background-color: {c.rail};
    border: none;
}}
QFrame#Titlebar {{
    background-color: {c.titlebar};
    border-bottom: 1px solid {c.border_subtle};
}}
/* The shared control band that sits under every Review tab's name row. It is
   chrome, not content, so it takes the rail's fill rather than the canvas's and
   is separated from the content below by the same hairline every other divider
   uses. See ``widgets/control_band.py``. */
/* The rail's collapse toggle. It floats over the boundary between the rail and
   the centre pane with nothing behind it, so unlike every other icon button it
   needs its own fill and edge — without them it is a glyph hanging in mid-air
   over whichever pane happens to be underneath. */
QToolButton#RailToggle {{
    background-color: {c.control};
    border: 1px solid {c.button_edge};
    border-radius: {r.sm}px;
}}
QToolButton#RailToggle:hover {{
    background-color: {c.hover};
    border-color: {c.border_strong};
}}

/* The rail head: the loaded dataset's name plus its actions. In window style W1 (ARCHITECTURE.md §8, *The window*) a raised
   button at the head of the sidebar, inset from its edges and rounded, on the window's ground. */
QToolButton#DatasetButton {{
    background-color: {c.control};
    color: {c.text_primary};
    border: 1px solid transparent;
    border-radius: {r.md}px;
    margin: {s.xs}px {m.rail_inset}px {s.sm}px {m.rail_inset}px;
    /* Extra room on the right: the rail's collapse toggle floats over this
       row's outer corner, and without the inset it sat on top of the caret. */
    padding: {s.sm}px {s.xl}px {s.sm}px {s.md}px;
    text-align: left;
    font-weight: {t.semibold};
}}
QToolButton#DatasetButton:hover {{ border-color: {c.button_edge}; }}
/* With its second line (wells and timepoints), the name moves up to make room for it. */
QToolButton#DatasetButton[detail="true"] {{ padding-bottom: {s.sm + t.caption_size + s.md}px; }}
QToolButton#DatasetButton::menu-indicator {{
    subcontrol-position: right center;
    subcontrol-origin: padding;
    right: {s.xl}px;
}}

QWidget#ControlBand {{
    background-color: {c.rail};
    border-bottom: 1px solid {c.border_subtle};
}}
/* The band's flow host and its label/control groups are pure containers. The
   blanket ``QWidget`` rule above would fill each of them with the app canvas
   colour, painting a lighter rectangle over the band; naming them lets that be
   undone here without the rule also reaching the controls they contain. */
QWidget#ControlBandScope, QWidget#ControlBandGroup,
QWidget#ControlBandForm, QWidget#ControlSheetSection, QWidget#ControlSheetRow {{
    background-color: transparent;
}}
/* Divider hairlines. Every divider in the app funnels through this rule so a
   rule drawn in one pane can never read differently from the same rule in
   another. ``HRule`` / ``VRule`` are the Analyze pane's and the run
   dashboard's names for the same thing; ``Separator`` is the Review shell's.
   Without an explicit ``border: none`` a QFrame carrying HLine/VLine paints
   Qt's default etched line, which ignores the theme entirely and reads as a
   near-white bar on the dark surfaces. The min/max sizing pins the painted
   band to a single pixel: once the border is gone the frame has no intrinsic
   thickness of its own, and callers that set HLine/VLine without also calling
   ``setFixedHeight(1)`` would otherwise stretch to whatever the layout hands
   them. */
QFrame[hline="true"], QFrame[vline="true"], QFrame#Separator,
QFrame#HRule, QFrame#VRule {{
    background-color: {c.border_subtle};
    border: none;
}}
/* The rule under an Analyze form section title: the default control border,
   because border_subtle is near-invisible against the grey theme's canvas. */
QFrame#Separator[section="true"] {{
    background-color: {c.hairline};
}}
QFrame#HRule {{
    min-height: 1px;
    max-height: 1px;
}}
QFrame#VRule {{
    min-width: 1px;
    max-width: 1px;
}}

/* ── Labels ──────────────────────────────────────────────────────────── */
/* A label's look comes from its text role (ui/text_roles.py, included at the
   end of this sheet); the named rules below are the ones not yet expressed as
   a role. */
QLabel {{
    background: transparent;
    color: {c.text_primary};
}}
/* A group heading inside an Analyze form section ("Output", "Performance"):
   body size, semibold, so it reads below a section title and above a row label. */
QLabel#FormSubheading {{
    font-weight: {t.semibold};
    color: {c.text_primary};
}}
QLabel#Accent, QLabel[accent="true"] {{
    color: {c.accent_text};
}}
QLabel#PlotCardTitle {{
    font-size: {t.h3_size}px;
    font-weight: {t.semibold};
    color: {c.text_primary};
}}
/* The Nanowells page's "Computing…" overlay, sized to the whole plot card
   while the page's figure is recomputed. A scrim, not bare text: the figure
   beneath may be dark or publication white and is dense with marks. */
QLabel#NanowellComputing {{
    background-color: {c.busy_scrim};
    color: {c.text_primary};
    font-size: {t.h2_size}px;
    font-weight: {t.semibold};
}}
/* ── The Home page (features/home/) ──────────────────────────────────────
   Home is a page of cards read at a glance rather than a form operated
   control by control, so its surfaces are panels on the app canvas and its
   type carries the hierarchy: the dataset name largest, block titles at
   heading size, tile values large enough to read across a desk, and
   everything explanatory muted. */
QScrollArea#HomeScroll, QScrollArea#HomeScroll > QWidget > QWidget {{
    background: {c.canvas};
}}
QWidget#HomeTile {{
    background: {c.card};
    border: 1px solid {c.border_subtle};
    border-radius: {r.md}px;
}}
/* A comparison-group row on the Statistics page, and the one of them that is
   armed. The editor's own instruction is "select a group below, then drag wells
   on the map to assign them to it", so which row is selected is the difference
   between a drag landing where the user meant it and landing somewhere else —
   and until this rule existed the ``state="selected"`` property was set on
   every pass and painted nothing at all. A left rule in the accent rather than
   a filled row: each card already carries its group's rank colour as a dot, and
   a tinted background would compete with it for the same meaning. */
QFrame#StatsGroupCard {{
    background: transparent;
    border: 1px solid transparent;
    border-radius: {r.sm}px;
}}
QFrame#StatsGroupCard:hover {{
    background: {c.hover};
}}
QFrame#StatsGroupCard[state="selected"] {{
    background: {c.control};
    border: 1px solid {c.border_subtle};
    border-left: 3px solid {c.accent};
}}
/* The two-line strip at the top of Home's Sample Map tab: what this layer of
   the plate means, and where to go when the answer is one of the others. The
   sentence carries the page's ordinary text weight and the frame a hairline
   under it, so it reads as a statement about the tab rather than a caption on
   the control beneath it. */
QWidget#HomeRoleStrip {{
    border-bottom: 1px solid {c.border_subtle};
}}
/* Channel chips and the "default" marker beside a threshold nobody chose. */
QLabel#HomeChip, QLabel#HomeChipSeg {{
    background: {c.control};
    border: 1px solid {c.hairline};
    border-radius: {r.xs}px;
    padding: 1px 6px;
    font-family: {t.family_mono};
    font-size: {t.small_size}px;
    color: {c.text_primary};
}}
QLabel#HomeChipSeg {{
    border-color: {c.accent};
}}
QLabel#HomeWellChips {{
    font-family: {t.family_mono};
    font-size: {t.small_size}px;
    color: {c.text_primary};
}}
QPushButton#HomeWellChip {{
    font-family: {t.family_mono};
    font-size: {t.small_size}px;
    color: {c.accent_text};
    background: transparent;
    border: none;
    text-decoration: underline;
    padding: 0px;
}}
/* Commands to copy and a program's own output, in the fixed-pitch face. */
QPlainTextEdit#MonoBox, QTextEdit#MonoBox {{
    font-family: {t.family_mono};
}}
/* The notes box is styled as prose, not as a form field: no fill and no
   border at rest, so the page reads as something you look at, and a lift on
   hover that says this one region accepts typing. Adding a mode ("click to
   edit") to a page whose whole premise is that it only reports would cost
   more than the ambiguity it removes. */
QPlainTextEdit#HomeNotes {{
    background: transparent;
    border: 1px solid transparent;
    border-radius: {r.xs}px;
    color: {c.text_primary};
}}
QPlainTextEdit#HomeNotes:hover {{
    background: {c.control};
    border-color: {c.border_subtle};
}}
QPlainTextEdit#HomeNotes:focus {{
    background: {c.control};
    border-color: {c.field_edge};
}}
QWidget#ActiveGroupBanner {{
    background-color: {c.card};
    border-radius: {r.sm}px;
}}
/* A refusal, a validation failure, a scan that declined. Same colour as
   Danger because the palette has one "this did not work" tone and two names
   for it would be two tones within a release; the names differ in what they
   describe, not in how loud they are -- Danger warns about what an action
   WILL do, Error reports what something DID. Unstyled until now, which meant
   the schema-validation labels in the Analyze form and the Zip Loose Folder
   page rendered their errors in ordinary body colour. */
/* A result the user must not skim past, that is NOT a failure: a detection
   that could not guess, or a shortfall in what a guess covers. Two choices,
   both deliberate.

   Amber, not red. In this app red means a run died -- "Failures recorded" on
   the plate legend, "failed" in the Wells legend -- and a scan that declined
   to guess broke nothing and put no data at risk. Amber is already the tone
   for "look at this, it is not what you wanted" (Partial, Completeness), and
   spending red here would devalue it where it matters.

   A panel, not only a colour. Sampled off the rendered audit, the muted body
   grey and the danger red have relative luminance 0.241 and 0.233 -- a 3%
   difference, so desaturated the two states were the same picture, with hue
   carrying the whole signal for a state the user must not miss. The wash and
   the left rule change the block's SHAPE, which survives greyscale, colour
   vision deficiency, and the edge of vision. */

/* ── Buttons ─────────────────────────────────────────────────────────── */
QPushButton, QToolButton {{
    background-color: {c.control};
    color: {c.text_primary};
    border: 1px solid {c.button_edge};
    border-radius: {r.sm}px;
    padding: {m.btn_pad_v}px {m.btn_pad_h}px;
    font-size: {t.small_size}px;
    font-weight: {t.medium};
}}
QToolButton {{
    /* Match QPushButton's vertical padding so tool buttons (Crop / Export /
       Build / More / Channels) are the same height as push buttons on toolbars;
       keep horizontal padding compact. The hasMenu padding-right caret rule
       below still overrides the right side. */
    padding: {m.btn_pad_v}px {m.toolbtn_pad_h}px;
}}
/* A control held at the track editor's one control height (Metrics.control_h; editor_toolbar_view.fit_control marks
   it): the vertical padding above would ask for more than that height and clip its frame, so it keeps only its sides. */
QToolButton[editorControl="true"], QPushButton[editorControl="true"] {{ padding-top: 0px; padding-bottom: 0px; }}
/* A square glyph button there (editor_toolbar_view.fit_square: Undo, Redo, the frame steps) is as wide as it is high:
   no side padding either. */
QToolButton[editorSquare="true"], QPushButton[editorSquare="true"] {{ padding: 0px; }}
QPushButton:hover, QToolButton:hover {{
    background-color: {c.hover};
    border-color: {c.field_edge};
}}
/* The focus ring. Keyboard focus on a button changed no pixel at all before this rule: the shared rules above style
   no ``:focus`` state and a styled button gets no native focus rectangle. The ring recolours the button's own 1 px edge
   in the accent, so it costs no geometry: a focused button is exactly the size it was. It comes after the hover rule,
   so a focused button stays ringed under the pointer. Qt has no keyboard-only focus state, so a push button that takes
   focus by a click (``Qt.StrongFocus``, the push button's default) shows the ring after a click too; a tool button
   takes focus only by Tab (``Qt.TabFocus``) unless its owner says otherwise. A button with an object-name rule that
   sets its own border outranks this one and draws no ring (ARCHITECTURE.md §8, *Focus*). */
QPushButton:focus, QToolButton:focus {{
    border-color: {c.accent};
}}
QPushButton:pressed, QToolButton:pressed,
QPushButton:checked, QToolButton:checked {{
    background-color: {c.active};
}}
QPushButton:disabled, QToolButton:disabled {{
    color: {c.text_disabled};
    background-color: {c.control};
    border-color: {c.hairline};
}}

/* A relative's card in the track viewer: the track's parent or a daughter. It is lit (``lit`` true) when it is the next
   thing to look at, which the viewer sets and re-polishes. The id selector outranks the shared button rules above, so
   the hover and disabled edges they set are written again here; the width is the same lit and unlit, so the card's
   content does not move by a pixel when the light changes. The lit rule is last, so a lit card stays accent on hover. */
QToolButton#TrackRelativeCard {{ border: 2px solid {c.button_edge}; }}
QToolButton#TrackRelativeCard:hover {{ border-color: {c.field_edge}; }}
QToolButton#TrackRelativeCard:disabled {{ border-color: {c.hairline}; }}
QToolButton#TrackRelativeCard[lit="true"] {{ border-color: {c.accent}; }}

/* A menu button that draws no indicator of its own: one whose label carries the caret (``ui_helpers
   .make_action_menu_button``) or that says what it opens in words. Keyed on a property so the hide is one rule
   here rather than a style sheet on each button (CLAUDE.md §7.12: one arrow, from one source). */
QToolButton[menuIndicator="none"]::menu-indicator {{
    image: none;
    width: 0px;
}}

/* Dropdown-caret tool buttons (those marked ``hasMenu``). Every one of these is
   InstantPopup (the whole button opens the menu — no split default-action
   region anywhere in the app), so only ``menu-indicator`` is live; it's purely
   decorative, a fixed 10x10 chevron inset from the right edge. Reserve room on
   the right and paint one shared chevron so every menu caret is the same size. */
QToolButton[hasMenu="true"] {{
    padding-right: 20px;
}}
QToolButton[hasMenu="true"]::menu-indicator {{
    image: url({_chev});
    width: 10px;
    height: 10px;
    subcontrol-origin: padding;
    subcontrol-position: center right;
    right: 6px;
    border: none;
    background: transparent;
}}

/* Split tool buttons (``MenuButtonPopup``, ``popupMode`` 1): clicking the body
   runs the button's own action and only the strip on the right opens the menu
   (``widgets.path_field.PathField.add_browse_alternative`` is the one in use).
   Both of that strip's subcontrols are styled here on purpose: any subcontrol
   the stylesheet leaves unstyled is handed to the platform style, and macOS
   then paints its own drop-down bevel *and* its own arrow — two arrows of
   different sizes beside each other. Styling both makes the shared chevron
   the only arrow drawn, the same 10x10 as every ``hasMenu`` caret. */
QToolButton[popupMode="1"] {{
    padding-right: 16px;
}}
QToolButton[popupMode="1"]::menu-button {{
    subcontrol-origin: padding;
    subcontrol-position: center right;
    width: 16px;
    border: none;
    background: transparent;
}}
QToolButton[popupMode="1"]::menu-arrow {{
    image: url({_chev});
    width: 10px;
    height: 10px;
}}


/* The four kinds of button — primary, default, quiet, destructive — and the pressed-in tool, from
   ui.buttons.qss. A change of kind after polish needs unpolish()/polish(), which ui.buttons.set_kind does. */
{_buttons}

/* Nested sub-tab bars (Plotting / Image Browser / Home). The call
   sites carried comments claiming this name "picks up the existing
   rectangular-tab QSS"; no such rule existed, so all of them fell through to the
   generic QTabBar::tab rule and were indistinguishable from the top level. */
QTabBar#HomeSubTabs::tab,
QTabBar#ImageBrowserSubTabs::tab,
QTabBar#PlottingSubTabs::tab,
QTabBar#AutomationSubTabs::tab,
QTabBar#ViewTabs::tab {{
    padding: {s.xs}px {s.md}px;
    min-width: 72px;
    color: {c.text_secondary};
}}
QTabBar#HomeSubTabs::tab:selected,
QTabBar#ImageBrowserSubTabs::tab:selected,
QTabBar#PlottingSubTabs::tab:selected,
QTabBar#AutomationSubTabs::tab:selected,
QTabBar#ViewTabs::tab:selected {{
    color: {c.text_primary};
    border-bottom: 2px solid {c.accent};
}}

/* ── Plate-map well buttons (WellButton grid) ─────────────────────────── */
/* DEAD, and kept only until someone verifies it can go. Nothing in this tree
   sets the ``WellButton`` object name, so none of these selectors can match:
   `grep -rn WellButton --include='*.py'` finds this block and nothing else.
   Every symbol the previous version of this comment cited is gone too —
   ``WellButton``, ``build_plate_grid``, ``WellButton.set_state``,
   ``_style_plate_button`` and ``review.views.well_button.WELL_SIZE`` — and the
   package rename rewrote the last of those prefixes, which made a long-stale
   reference read as freshly maintained. Plate maps are drawn by
   ``widgets/well_plate_selector.py`` now. Removing the rules is a change to
   the stylesheet and belongs in its own commit, with the QSS diffed before and
   after. */
QPushButton#WellButton {{
    min-width: 18px; min-height: 18px; max-width: 18px; max-height: 18px;
    padding: 0;
    border-radius: 9px;
    border: 1px solid transparent;
    background-color: {c.control};
}}
QPushButton#WellButton[state="empty"]      {{ background-color: {c.card};         border: 1px solid transparent; }}
QPushButton#WellButton[state="available"]  {{ background-color: {c.control}; border: 1px solid {c.hairline}; }}
/* A selected well's edge is the label ink on the accent (5.6 : 1 in grey), not the accent's pressed shade, which a
   pressed-state contrast fix brought to 1.2 : 1 against the fill (#1385 review row G9). */
QPushButton#WellButton[state="selected"]   {{ background-color: {c.accent};         border: 1px solid {c.on_accent}; }}
QPushButton#WellButton[state="active"]     {{ background-color: {c.accent};         border: 1px solid {c.on_accent}; }}
QPushButton#WellButton[state="rep_hidden"] {{ background-color: {c.card};          border: 1px solid {c.border_subtle}; }}
QPushButton#WellButton[state="group"]      {{ background-color: {c.success};        border: 1px solid {c.success}; }}
QPushButton#WellButton[state="warn"]       {{ background-color: {c.warn};           border: 1px solid {c.warn}; }}
QPushButton#WellButton[state="danger"]     {{ background-color: {c.danger};         border: 1px solid {c.danger}; }}
QPushButton#WellButton:hover               {{ background-color: {c.hover}; }}
QPushButton#WellButton:disabled            {{ background-color: {c.card};          border: 1px solid transparent; }}

/* ── Text inputs / steppers ──────────────────────────────────────────── */
QLineEdit, QPlainTextEdit, QTextEdit, QSpinBox, QDoubleSpinBox {{
    background-color: {c.canvas};
    color: {c.text_primary};
    border: 1px solid {c.field_edge};
    border-radius: {r.sm}px;
    padding: {m.input_pad_v}px {m.input_pad_h}px;
    selection-background-color: {c.accent};
    selection-color: {c.on_accent};
}}
QLineEdit:hover, QPlainTextEdit:hover, QTextEdit:hover,
QSpinBox:hover, QDoubleSpinBox:hover {{
    border-color: {c.text_secondary};
}}
QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus,
QSpinBox:focus, QDoubleSpinBox:focus {{
    border-color: {c.accent};
}}
QLineEdit:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled {{
    color: {c.text_disabled};
    background-color: {c.card};
}}
/* See ``Metrics.spin_min_w``: Qt gives a spin box's text area the width of its
   widest value plus 5–6 px (the figure depends on the font), however wide the
   range, and that is under half a digit. */
QSpinBox, QDoubleSpinBox {{
    min-width: {m.spin_min_w}px;
    padding-right: {m.spin_buttons_w}px;
}}
QSpinBox::up-button, QDoubleSpinBox::up-button,
QSpinBox::down-button, QDoubleSpinBox::down-button {{
    background-color: {c.control};
    border: none;
    width: 14px;
}}
QSpinBox::up-button:hover, QDoubleSpinBox::up-button:hover,
QSpinBox::down-button:hover, QDoubleSpinBox::down-button:hover {{
    background-color: {c.hover};
}}
/* Paint the spin arrows with the shipped chevrons — Qt's native arrows are
   invisible on the dark theme (e.g. the Image Table grid-size boxes looked
   like they had no buttons even though they worked). */
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {{
    image: url({_chev_up});
    width: 8px;
    height: 8px;
}}
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {{
    image: url({_chev});
    width: 8px;
    height: 8px;
}}

/* ── Combo box ───────────────────────────────────────────────────────── */
QComboBox {{
    background-color: {c.canvas};
    color: {c.text_primary};
    border: 1px solid {c.field_edge};
    border-radius: {r.sm}px;
    padding: {m.input_pad_v}px {m.input_pad_h}px;
}}
QComboBox:hover {{
    border-color: {c.text_secondary};
}}
QComboBox:focus, QComboBox:on {{
    border-color: {c.accent};
}}
/* A filter control with a bound set (the Nanowells page's Subset): outlined in
   the accent whatever its focus, so a filter restored with a page's settings is seen. */
QComboBox[filterActive="true"] {{
    border-color: {c.accent};
}}
/* Every other input type here has a disabled rule and this one did not, so a
   combo that a tab had greyed out rendered pixel-identical to a live one —
   ``setEnabled(False)`` took effect (the popup would not open) with nothing on
   screen to say so. Setting ``color`` in the base rule is what makes the
   omission total: a stylesheet colour with no disabled variant is applied in
   every state, so the palette's disabled group never gets a look in. Matches
   the ``QLineEdit`` family, whose base rule this one mirrors token for token. */
QComboBox:disabled {{
    color: {c.text_disabled};
    background-color: {c.card};
}}
QComboBox::drop-down {{
    border: none;
    width: 18px;
}}
QComboBox::down-arrow {{
    image: url({_chev});
    width: 10px;
    height: 10px;
}}
QComboBox QAbstractItemView {{
    background-color: {c.card};
    color: {c.text_primary};
    border: 1px solid {c.button_edge};
    border-radius: {r.sm}px;
    selection-background-color: {c.selected};
    selection-color: {c.text_primary};
    outline: 0;
}}

/* ── Check / radio ───────────────────────────────────────────────────── */
/* ``spacing`` is the indicator↔label gap; the vertical ``padding`` gives each
   row breathing room so stacked checkboxes aren't cramped and inline rows don't
   collide with neighbours. */
QCheckBox, QRadioButton {{
    background: transparent;
    color: {c.text_primary};
    spacing: {s.sm}px;
    /* Vertical only — horizontal padding would insert dead space before a
       text-less indicator (e.g. the WrapCheckBox composite), pushing its label
       away from the box. */
    padding: {s.xs}px 0;
}}
QCheckBox::indicator, QRadioButton::indicator {{
    width: 16px;
    height: 16px;
    background-color: {c.control};
    border: 1px solid {c.field_edge};
    /* No margin here. ``spacing`` above is the single source of the
       indicator↔label gap; a margin on top of it stacks, so the gap became
       spacing + margin everywhere — visible as over-padded rows, and as dead
       space in front of the label of a *text-less* indicator, which is exactly
       what the ``padding`` comment above says not to do (the WrapCheckBox
       composite is built from one). It was added to compensate for a platform
       style offsetting the label short of the declared width; a fixed constant
       cannot do that, because the shortfall is per-style and per-context. */
}}
QCheckBox::indicator {{
    border-radius: {r.xs}px;
}}
QRadioButton::indicator {{
    border-radius: 8px;
}}
QCheckBox::indicator:hover, QRadioButton::indicator:hover {{
    border-color: {c.text_secondary};
}}
QCheckBox::indicator:checked, QRadioButton::indicator:checked {{
    background-color: {c.accent};
    border-color: {c.accent};
}}
/* A checkmark glyph on the accent fill — a bare filled square reads ambiguously
   (is it on or off?); the tick makes the checked state unmistakable. */
QCheckBox::indicator:checked {{
    image: url({_check});
}}
QCheckBox:disabled, QRadioButton:disabled {{
    color: {c.text_disabled};
}}

/* ── Slider ──────────────────────────────────────────────────────────── */
QSlider::groove:horizontal {{
    height: 4px;
    background-color: {c.border_subtle};
    border-radius: 2px;
}}
QSlider::sub-page:horizontal {{
    background-color: {c.accent};
    border-radius: 2px;
}}
QSlider::handle:horizontal {{
    width: 14px;
    height: 14px;
    margin: -5px 0;
    background-color: {c.control};
    border: 2px solid {c.rail};
    border-radius: 7px;
}}
QSlider::handle:horizontal:hover {{
    background-color: {c.hover};
}}

/* ── Tabs ────────────────────────────────────────────────────────────── */
QTabWidget::pane {{
    background-color: {c.canvas};
    border: 1px solid {c.border_subtle};
    border-radius: {r.md}px;
}}
/* The two nested page widgets show no bar of their own — theirs is mirrored
   into the mode band (app_shell_view.mirror_tab_widget) — so the pane's border
   closes a frame that is not drawn, and its top edge would start the body
   inside a pixel below where an un-nested page's body starts. */
QTabWidget#ImageBrowserSubTabs::pane,
QTabWidget#HomeSubTabs::pane {{
    border: none;
    border-radius: 0;
}}
QTabBar {{
    background: transparent;
}}
QTabBar::tab {{
    background: transparent;
    color: {c.text_secondary};
    border: none;
    padding: 8px 14px;
    font-size: {t.small_size}px;
    font-weight: {t.medium};
}}
QTabBar::tab:hover {{
    color: {c.text_primary};
}}
QTabBar::tab:selected {{
    color: {c.text_primary};
    border-bottom: 2px solid {c.accent};
}}

/* ── Menus ───────────────────────────────────────────────────────────── */
QMenu {{
    background-color: {c.card};
    color: {c.text_primary};
    border: 1px solid {c.button_edge};
    border-radius: {r.sm}px;
    padding: 4px;
}}
QMenu::item {{
    padding: 5px 18px;
    border-radius: {r.xs}px;
}}
QMenu::item:selected {{
    background-color: {c.selected};
}}
QMenu::separator {{
    height: 1px;
    background-color: {c.border_subtle};
    margin: 4px 6px;
}}

/* ── Tooltip ─────────────────────────────────────────────────────────── */
QToolTip {{
    background-color: {c.card};
    color: {c.text_primary};
    border: 1px solid {c.hairline};
    border-radius: {r.xs}px;
    padding: 4px 6px;
}}

/* ── Group box ───────────────────────────────────────────────────────── */
QGroupBox {{
    background-color: {c.card};
    border: 1px solid {c.border_subtle};
    border-radius: {r.md}px;
    margin-top: {s.md}px;
    padding: {s.md}px;
    font-weight: {t.semibold};
}}
QGroupBox::title {{
    subcontrol-origin: margin;
    subcontrol-position: top left;
    left: {s.md}px;
    padding: 0 4px;
    color: {c.text_secondary};
}}

/* ── Lists / trees / tables ──────────────────────────────────────────── */
QListView, QListWidget, QTreeView, QTreeWidget, QTableView, QTableWidget {{
    background-color: {c.card};
    /* Every view's alternate rows, not only a table's: a tree or list with alternating rows otherwise takes the
       palette's, which is white, and its every other row drew pale text on white (Remote storage's folders). */
    alternate-background-color: {c.control};
    color: {c.text_primary};
    border: 1px solid {c.border_subtle};
    border-radius: {r.sm}px;
    outline: 0;
    selection-background-color: {c.selected};
    selection-color: {c.text_primary};
}}
QListView::item, QListWidget::item, QTreeView::item, QTreeWidget::item {{
    padding: {m.list_item_pad_v}px {m.list_item_pad_h}px;
    border-radius: {r.xs}px;
}}
QListView::item:hover, QListWidget::item:hover,
QTreeView::item:hover, QTreeWidget::item:hover {{
    background-color: {c.hover};
}}
QListView::item:selected, QListWidget::item:selected,
QTreeView::item:selected, QTreeWidget::item:selected {{
    background-color: {c.selected};
}}
QHeaderView::section {{
    background-color: {c.control};
    color: {c.text_secondary};
    border: none;
    border-bottom: 1px solid {c.border_subtle};
    padding: 5px 8px;
    font-weight: {t.medium};
}}
QTableView, QTableWidget {{
    gridline-color: {c.border_subtle};
    alternate-background-color: {c.control};
}}
QTableView::item, QTableWidget::item {{
    padding: 4px 8px;
}}
/* The Heat Map's Layout panel (review/features/heatmap/layout_view.py) is a
   right-dock panel on the rail's ground, like Properties beside it. Its
   scrolling body and the rows inside it are containers, so they take the
   panel's ground rather than the blanket QWidget rule's app canvas. */
QWidget#HeatmapLayoutPanel,
QScrollArea#HeatmapLayoutScroll, QScrollArea#HeatmapLayoutScroll > QWidget > QWidget {{
    background-color: {c.rail};
}}
QWidget#HeatmapLayoutHeader, QWidget#HeatmapLayoutRow {{
    background-color: transparent;
}}
/* Its grid holds one-well cells in caption-sized type; layout_view.py
   measures each cell from this font, so the cells follow it at every UI
   scale. The table's default padding would leave a row-number header no room
   for its digits, and a cell none for its well token. */
QTableWidget#HeatmapLayoutTable, QTableWidget#HeatmapLayoutTable QHeaderView {{
    font-size: {t.caption_size}px;
}}
QTableWidget#HeatmapLayoutTable QHeaderView::section {{
    padding: 0px 2px;
}}
QTableWidget#HeatmapLayoutTable::item {{
    padding: 0px;
}}

/* ── Job Queue rows ──────────────────────────────────────────────────── */
/* Selector-scoped on purpose. A bare `border-bottom` set on the row widget
   itself has no selector, so Qt applies it to every child too and each label,
   tool button and progress bar inside the row draws its own underline. */
QWidget#JobRow {{
    border-bottom: 1px solid {c.border_subtle};
}}
QWidget#JobRow:hover {{
    background-color: {c.hover};
}}
QWidget#JobQueueList {{
    background-color: {c.card};
    border: 1px solid {c.border_subtle};
    border-radius: {r.sm}px;
}}

/* ── The Analyze pane's folder banners ───────────────────────────────── */
/* Two strips at the head of the Analyze sidebar, reporting what the folder in
   the form already holds: the resume offer (analyze.suspend) and the pre-run
   report (analyze.preflight). Both were built with an object name and styled
   nowhere, so they had no fill, no edge and no separation from the form —
   loose page chrome that happened to have buttons in it. Contained here, and
   ranked against each other: the resume strip carries an action the user can
   take right now and takes the accent edge; the pre-run report states what is
   already true and takes the neutral one. The shared fill keeps them one
   family. Both call sites set WA_StyledBackground, without which a plain
   QWidget subclass ignores its own background rule entirely.

   `card`, the fill every notice takes, and the reason is measured rather than
   a preference: these carry three tiers — identity, prose, tally — and a
   tinted fill takes contrast from the quietest of them first. On `card` every
   tier clears 4.5 : 1 in every palette (``tests/test_theme_contrast.py``). */
QWidget#ResumeBanner {{
    background-color: {c.card};
    border: {m.hairline}px solid {c.accent};
    border-radius: {r.md}px;
}}
QWidget#PreflightBanner {{
    background-color: {c.card};
    border: {m.hairline}px solid {c.hairline};
    border-radius: {r.md}px;
}}
/* The four text tiers inside them. Scoped to the banners rather than reusing
   the global QLabel[muted="true"] / [secondary="true"] roles, because those
   are colour-only and these need their own size and weight ramp — one that
   has to stay legible against `card` rather than against the app canvas. */
QLabel#AnalyzeBannerKicker {{
    color: {c.accent_text};
    font-size: {t.caption_size}px;
    font-weight: {t.semibold};
}}
QLabel#AnalyzeBannerTitle {{
    color: {c.text_primary};
    font-size: {t.body_size}px;
    font-weight: {t.semibold};
}}
/* Ranked below the prose by size, not by colour. It is the one line in the
   strip carrying numbers the user is meant to read, so it keeps the secondary
   ink rather than anything quieter. */
QLabel#AnalyzeBannerTally {{
    color: {c.text_secondary};
    font-size: {t.caption_size}px;
}}

/* ── Nanowells: the Resolve walk's guide card ────────────────────────── */
/* review/features/nanowell/resolve_view.py: what is wrong with the timepoint
   shown, what to do and where, and what happens next. The resume banner's
   family (`card` fill, accent edge) for the same measured reason — three text
   tiers that must all stay legible — and an accent edge because it carries
   the action the reader is in the middle of. */
QWidget#NanowellResolveGuide {{
    background-color: {c.card};
    border: {m.hairline}px solid {c.accent};
    border-radius: {r.md}px;
}}
QLabel#NanowellResolveKicker {{
    color: {c.accent_text};
    font-size: {t.caption_size}px;
    font-weight: {t.semibold};
}}
QLabel#NanowellResolveTitle {{
    color: {c.text_primary};
    font-size: {t.body_size}px;
    font-weight: {t.semibold};
}}
QLabel#NanowellResolveTerm {{
    color: {c.text_secondary};
    font-size: {t.small_size}px;
    font-weight: {t.semibold};
}}
QLabel#NanowellResolveBody {{
    color: {c.text_primary};
    font-size: {t.small_size}px;
}}

/* ── Splitter ────────────────────────────────────────────────────────── */
/* A styled ::handle with no width/height collapses the grab area to ~1px and
   overrides setHandleWidth — so give it an explicit size per orientation. */
QSplitter::handle {{
    background-color: {c.border_subtle};
}}
QSplitter::handle:horizontal {{
    width: 6px;
}}
QSplitter::handle:vertical {{
    height: 6px;
}}
QSplitter::handle:hover {{
    background-color: {c.border_strong};
}}

/* ── Scrollbars ──────────────────────────────────────────────────────── */
QScrollBar:vertical {{
    background: transparent;
    width: 10px;
    margin: 0;
}}
QScrollBar:horizontal {{
    background: transparent;
    height: 10px;
    margin: 0;
}}
QScrollBar::handle:vertical, QScrollBar::handle:horizontal {{
    background-color: {c.button_edge};
    border-radius: 5px;
    min-height: 24px;
    min-width: 24px;
}}
QScrollBar::handle:hover {{
    background-color: {c.border_strong};
}}
QScrollBar::add-line, QScrollBar::sub-line {{
    width: 0;
    height: 0;
    background: transparent;
}}
QScrollBar::add-page, QScrollBar::sub-page {{
    background: transparent;
}}

/* ── Progress bar ────────────────────────────────────────────────────── */
QProgressBar {{
    background-color: {c.control};
    border: 1px solid {c.border_subtle};
    border-radius: {r.sm}px;
    text-align: center;
    color: {c.text_primary};
}}
QProgressBar::chunk {{
    background-color: {c.accent};
    border-radius: {r.sm}px;
}}

/* ── Phone layout's band controls (ui/phone_shell.py) ─────────────────────
   Built from the scaled tokens like everything else, so they grow with the
   text size. ☰ is lit while the drawer it opens is open. The menu buttons
   carry no drop-down arrow: the "Bar Plots ▾" label already says a menu
   opens, and the arrow Qt draws in the corner is a second, smaller target
   beside the real one. */
QWidget#PhoneStrip {{
    background-color: {c.rail};
    border-top: 1px solid {c.border_subtle};
}}
/* The foot of a window phone layout gives its phone form (ui/phone_window.py):
   the window's own row of buttons and Close, outside what scrolls. */
QWidget#PhoneWindowFoot {{
    background-color: {c.rail};
    border-top: 1px solid {c.border_subtle};
}}
/* Analyze's run controls, moved to the foot of the pane in phone layout
   (analyze/phone_view.py) so Run and + Queue stay in reach. */
QWidget#PhoneRunBar {{
    background-color: {c.rail};
    border-top: 1px solid {c.border_subtle};
}}
/* Lent to the bottom strip (ui/phone_shell._lend_strip_row), the run bar is part
   of the strip's one row: the strip draws the background and the edge. */
QWidget#PhoneStrip QWidget#PhoneRunBar {{
    background-color: transparent;
    border-top: none;
}}
/* Analyze's run footer at the desk, pinned under the scrolling form
   (analyze/run_footer.py). A step lighter than the form, with the default
   control border as its top edge: the subtle hairline is near-invisible on the
   grey theme, and the footer has to read as "not part of what scrolls". */
QWidget#AnalyzeRunFooter {{
    background-color: {c.card};
    border-top: 1px solid {c.hairline};
}}
/* Its two rows are plain QWidgets, which the app-wide QWidget rule fills with
   the canvas colour; left to it they paint over the footer's own fill and edge. */
QWidget#AnalyzeRunFooter > QWidget {{
    background-color: transparent;
}}
QToolButton#PhoneMenuButton, QToolButton#PhonePageButton,
QToolButton#PhoneOptionsButton, QToolButton#PhoneControlsButton,
QToolButton#PhoneWellsButton {{
    background-color: transparent;
    border: 1px solid {c.button_edge};
    border-radius: {r.sm}px;
    padding: {m.btn_pad_v}px {m.btn_pad_h}px;
    font-weight: {t.semibold};
}}
QToolButton#PhoneMenuButton, QToolButton#PhoneOptionsButton {{ font-size: {t.h2_size}px; }}
QToolButton#PhoneTextSizeButton:checked {{
    background-color: {c.accent};
    color: {c.on_accent};
    border-color: {c.accent};
}}
QToolButton#PhoneMenuButton:checked {{
    background-color: {c.accent};
    color: {c.on_accent};
    border-color: {c.accent};
}}
QToolButton#PhoneMenuButton:hover, QToolButton#PhonePageButton:hover,
QToolButton#PhoneOptionsButton:hover, QToolButton#PhoneControlsButton:hover,
QToolButton#PhoneWellsButton:hover {{
    background-color: {c.hover};
}}
/* A Review section with no pages of its own (Saved Cells, Spatial, …) keeps the slot, naming the section, with
   nothing to pick: it reads as the page's title, not as a greyed button that looks broken. */
QToolButton#PhonePageButton:disabled {{
    color: {c.text_primary};
    border-color: transparent;
}}
QToolButton#PhonePageButton::menu-indicator,
QToolButton#PhoneOptionsButton::menu-indicator {{
    image: none;
    width: 0px;
}}
QLabel#PlateHeadline[phone="true"] {{
    font-size: {t.h3_size}px;
    font-weight: {t.semibold};
}}
QLabel#PhoneMenuCaption {{
    color: {c.text_secondary};
    font-size: {t.caption_size}px;
    font-weight: {t.semibold};
    padding: {s.md}px {s.lg}px {s.xs}px {s.lg}px;
}}
QLabel#PhoneRailStatus {{
    color: {c.text_secondary};
    padding: {s.sm}px {s.md}px;
}}
QLabel#PlateWellDetail {{
    color: {c.text_secondary};
    padding: {s.xs}px 0px;
}}
/* ── Components ──────────────────────────────────────────────────────── */
/* Last but for the text roles, so on equal specificity a component's own rule
   wins as it did when each set its own sheet: the notice (widgets/notice.py; the
   context banner is one), the status chip, and the named pieces and reusable
   widgets of ui/component_qss.py. */
{_notices}
{_chips}
{_components}
{_roles}
/* ── The focus ring on named buttons ─────────────────────────────────── */
/* A button with an object-name rule that sets its edge outranks the shared ``QPushButton:focus`` rule, so each one
   that takes focus is ringed here, last, so the ring also wins over its own hover rule. Each recolours an edge the
   button already has, so none moves. One whose resting or checked edge is already the accent is ringed in the
   selected item's text instead, and one drawn on the accent fill in ``on_accent``. Left out on purpose: buttons drawn
   with no edge (``border: none``: the row-remove crosses, the Home well chip, the row ghost, the variable-row delete,
   the stepper's arrows, whose frame shows its own focus), where a ring would add an edge and move the label; and
   ``WellButton``, whose rules no widget in the application carries any more (the plate is painted by
   ``widgets.well_plate_selector``). ``tests/test_a_focused_button_shows_a_ring.py`` holds the roster. */
{_focus_ring_named(c)}
""" + (_touch_qss(_TOUCH_UNIT[0]) if _TOUCH_UNIT[0] else "")


# ─────────────────────────────────────────────────────────────────────────────
# Theme registry
# ─────────────────────────────────────────────────────────────────────────────
# A *theme* is a bundle of token overrides applied onto the token classes above
# (``Colors`` / ``Metrics`` / ``Radii``) before the UI is built. Because
# :func:`qss` reads those classes at call time and every ``widgets/*`` builder
# reads ``theme.Colors.*`` at construction, applying a theme up-front (see
# ``ui.palette_setting.apply_startup_palette``) re-skins the whole app with no
# per-widget rewiring. Which palette: ``--theme``, else ``ALLWELL_THEME``, else
# the palette the user chose in the app, else :data:`DEFAULT_THEME`. A choice
# made in the app applies at the next start, because many widgets cache inline
# QSS built from the tokens (ARCHITECTURE.md §8). ``WELL_COLORS_TUPLE``
# (categorical data identity) and ``CPub`` (white-bg publication export) are
# deliberately theme-independent.

import os as _os
import logging as _logging

_LOG = _logging.getLogger(__name__)

#: The theme the app starts in when nothing names one. ``grey`` is the
#: shipped default; ``blue`` is offered beside it, chosen in the app (the rail
#: head's Palette menu, ``ui/palette_setting.py``), by ``ALLWELL_THEME=blue`` or
#: by ``--theme blue``.
#:
#: Note what this does *not* change: the token classes above still hold blue's
#: values, because that is what makes them the restore baseline
#: :func:`apply_theme` resets to (``_THEME_DEFAULTS`` captures them at import).
#: Nothing here applies a theme on its own — the app applies one at startup via
#: ``ui.palette_setting.apply_startup_palette``, and a caller that reads ``Colors.*`` without
#: having applied one is reading blue.
DEFAULT_THEME = "grey"

# Classes a theme bundle may override, by name.
_THEMEABLE_CLASSES = {"Colors": Colors, "Metrics": Metrics, "Radii": Radii}

from ui.palettes import GREY as _GREY  # noqa: E402 — the palettes are data; see ui/palettes.py

# name → override bundle. ``blue`` is the *baseline* palette — no overrides,
# because the class values above are it. ``grey`` is a colour-only variant
# sharing blue's Radii/Metrics, and is what ``DEFAULT_THEME`` names, so the app
# starts grey unless told otherwise.
#
# Spelled with a literal ``"blue"`` rather than ``DEFAULT_THEME``. It read
# ``DEFAULT_THEME: {}`` while that constant was ``"blue"`` and the two happened
# to coincide; pointing the constant at ``grey`` would then have written the key
# ``grey`` twice in one literal, and the second entry wins silently — leaving a
# registry with no ``blue`` in it at all, ``apply_theme("blue")`` raising
# KeyError, and nothing to restore the baseline from.
THEMES = {
    "blue": {},
    "grey": _GREY,
}

# Capture the default value of every attribute any theme may touch, so switching
# back to ``blue`` (or between themes) restores untouched tokens.
_THEME_DEFAULTS: dict = {}
for _cname, _bundle in THEMES.items():
    for _k, _attrs in _bundle.items():
        _cls = _THEMEABLE_CLASSES[_k]
        _slot = _THEME_DEFAULTS.setdefault(_k, {})
        for _attr in _attrs:
            if _attr not in _slot:
                _slot[_attr] = getattr(_cls, _attr)

_THEME_HOOKS: list = []


def available_themes() -> tuple:
    """Names of the registered themes (``ALLWELL_THEME`` accepts any of these)."""
    return tuple(THEMES.keys())


def register_theme_hook(fn):
    """Register ``fn(name)`` to run after every :func:`apply_theme`.

    Used by :func:`refresh_legacy_palette` at the bottom of this module to
    re-derive its ``get_color()`` palette from the freshly-applied ``Colors``.
    Idempotent; returns ``fn`` (usable as a decorator).
    """
    if fn not in _THEME_HOOKS:
        _THEME_HOOKS.append(fn)
    return fn


#: Size tokens a UI scale multiplies: every type size, and the padding inside
#: controls (which is what makes a button bigger to touch, not just its text).
#: Layout widths — ``Metrics.rail_w`` / ``dock_w`` — are deliberately absent:
#: a scaled rail would be wider than a phone-shaped screen, and phone layout
#: lifts those widths anyway. ``Spacing`` (gutters) stays put for the same
#: reason — it is space between things, not the size of a thing.
_SCALED_TOKENS = (
    (Typography, ("caption_size", "small_size", "body_size", "emph_size",
                  "h3_size", "h2_size")),
    (Metrics, ("btn_pad_v", "btn_pad_h", "toolbtn_pad_h", "input_pad_v",
               "input_pad_h", "spin_min_w", "spin_buttons_w")),
)
# The values the scale multiplies, captured when a scale is first applied and
# dropped when it returns to 1, so scales never compound: 1.5 then 2.0 is 2.0
# of the original, never 3.0.
_SCALE_BASE: dict = {}
_UI_SCALE = [1.0]


def ui_scale() -> float:
    """The UI scale currently applied to the size tokens (1.0 = none)."""
    return _UI_SCALE[0]


def desk_body_size() -> int:
    """The body type size before any UI scale."""
    return _SCALE_BASE.get((Typography, "body_size"), Typography.body_size)


# Phone layout's touch unit — logical pixels per phone point — or None at the
# desk. Set, it adds :func:`_touch_qss` to the application stylesheet.
_TOUCH_UNIT: list = [None]


def touch_unit() -> float | None:
    """Logical px per phone point while phone layout's touch sizing is on."""
    return _TOUCH_UNIT[0]


#: A widget property holding a width ceiling set at the desk, in desk pixels (``ui.controls``' ``max_width``). Phone
#: layout scales it with the type (``phone_shell.rescale_widgets``), since a ceiling sized for the desk's text clips
#: the phone's, and never lets it fall under the touch floor.
DESK_CEILING = "_awDeskCeiling"


def desk_ceiling(px: int) -> int:
    """The width ceiling a control held to *px* at the desk has now: *px* at the UI scale, and in phone layout at
    least the touch floor, so the ceiling never undoes the floor the touch sheet puts under the control."""
    out = round(px * ui_scale())
    unit = touch_unit()
    if unit:
        # cycle: theme -> phone_layout -> theme
        from core import phone_layout

        out = max(out, round(phone_layout.TOUCH_MIN_PT * unit))
    return out


def hold_desk_ceiling(w, px: int) -> None:
    """Hold *w*'s width to *px* at the desk, scaled as :func:`desk_ceiling` says, now and on each change of scale."""
    w.setProperty(DESK_CEILING, int(px))
    w.setMaximumWidth(desk_ceiling(px))


def set_touch_unit(unit: float | None) -> None:
    """Turn touch sizing on at *unit* px per phone point, or off with None.

    Tokens only, like :func:`apply_ui_scale`: the caller re-applies
    :func:`qss`.
    """
    _TOUCH_UNIT[0] = float(unit) if unit else None


def _touch_qss(u: float) -> str:
    """Minimum sizes for anything a thumb taps, in phone points × *u*.

    ``core.phone_layout.TOUCH_MIN_PT`` for controls and ``TOUCH_ROW_PT`` for
    menu and list rows — the floors Apple and Material set — so a control is
    never smaller than a thumb whatever its text size. Read from those
    constants on every call, so the stylesheet and the widgets the phone shell
    pins stay on one floor. Appended last, so it wins over the desk rules
    above it.
    """
    # cycle: theme -> phone_layout -> theme
    from core import phone_layout

    def pt(n: float) -> int:
        return round(n * u)
    floor = pt(phone_layout.TOUCH_MIN_PT)
    row = pt(phone_layout.TOUCH_ROW_PT)
    # Every other length below is a spacing token, scaled: the touch sizes are
    # the desk's grid at the phone's unit (core/phone_layout.py), not numbers
    # of their own.
    xs, sm, md, lg, xl = (pt(n) for n in (Spacing.xs, Spacing.sm, Spacing.md, Spacing.lg, Spacing.xl))
    # A thumb-wide track with a slimmer handle drawn centred in it: the whole
    # track takes the press, the handle stays a quiet mark of where you are.
    bar = pt(phone_layout.SCROLLBAR_PT)
    handle = pt(phone_layout.SCROLL_HANDLE_PT)
    inset = max(0, (bar - handle) // 2)
    c, t = Colors, Typography
    return f"""
/* ── Phone layout: touch sizes (theme.set_touch_unit) ─────────────────── */
QPushButton, QToolButton, QComboBox, QLineEdit, QAbstractSpinBox {{
    min-height: {floor}px;
}}
QPushButton, QComboBox {{ padding-left: {md}px; padding-right: {md}px; }}
/* The floor is a width too, for a button whose face is one glyph (``widgets.touch_glyph``): a ‹, ⇪, a pencil, ✕, a
   swatch or Fit is as narrow as its glyph at the desk, and a thumb is not. Only for those: ``min-width`` becomes an
   explicit minimum width, which would let a labelled button be squeezed below its text and hide a row's overflow from
   ``ui.phone_fit``. It sizes the contents rect, so each floor is the touch floor less the padding and the 1 px border
   either side. */
QPushButton[touchGlyph="true"] {{ min-width: {floor - 2 * md - 2}px; }}
QToolButton[touchGlyph="true"] {{ min-width: {floor - 2 * Metrics.toolbtn_pad_h - 2}px; }}
/* The track editor's square glyph buttons have no padding (editorSquare), so their floor is the touch floor less the
   border alone: the Cells view's frame steps, which a thumb taps on a phone. */
QToolButton[editorSquare="true"][touchGlyph="true"] {{ min-width: {floor - 2}px; }}
/* A field one character wide (a filename's separator) is marked the same way, and is a thumb wide. Only marked
   ones: on polish the style sheet's minimum replaces one a builder set in code, so a floor on every line edit took a
   160 px field down to 49. */
QLineEdit[touchGlyph="true"] {{ min-width: {floor - 2 * Metrics.input_pad_h - 2}px; }}
/* A spin box's arrows are half its height by construction, so no floor makes them a thumb's size. On a phone the
   box is the target: a tap types the value with the keyboard, the way a phone's own number fields work, and the
   arrows and the room reserved for them are gone. A value worth stepping is a ``widgets.stepper.Stepper``, whose
   − / + take their touch form beside the field. */
QSlider:horizontal {{ min-height: {floor}px; }}
QSlider:vertical {{ min-width: {floor}px; }}
QSpinBox, QDoubleSpinBox {{ padding-right: {md}px; }}
QSpinBox::up-button, QDoubleSpinBox::up-button,
QSpinBox::down-button, QDoubleSpinBox::down-button {{ width: 0px; }}
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow,
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {{ image: none; width: 0px; }}
QComboBox QAbstractItemView::item, QListView::item, QListWidget::item,
QTreeView::item {{
    min-height: {row}px;
}}
QMenu::item {{
    padding: {md}px {xl}px {md}px {lg}px;
    min-height: {row - 2 * md}px;
}}
QFrame#RailNavRow {{ min-height: {row}px; }}
/* A fold's header is what a thumb presses to open it: a touch row, like a list's. */
#CollapsibleSectionHeader {{ min-height: {row}px; }}
QWidget#Drawer[phoneSheet="true"] QPushButton,
QWidget#Drawer[phoneSheet="true"] QToolButton,
QWidget#Drawer[phoneSheet="true"] QComboBox,
QWidget#Drawer[phoneSheet="true"] QLineEdit,
QWidget#PhoneWindowFoot QPushButton {{
    min-height: {row}px;
}}
QMenu::separator {{ height: 1px; margin: {xs}px 0px; }}
QCheckBox::indicator, QRadioButton::indicator {{
    width: {xl}px; height: {xl}px;
}}
QCheckBox, QRadioButton {{ spacing: {sm}px; min-height: {floor}px; }}
/* An item of a list of on/off choices (``widgets.check_row.CheckRow``) keeps a small box at the right of its
   row: the row is a touch row tall, and the whole of it takes the press. */
QCheckBox#CheckRow::indicator {{ width: {lg}px; height: {lg}px; }}
QScrollBar:vertical {{ width: {bar}px; }}
QScrollBar:horizontal {{ height: {bar}px; }}
QScrollBar::handle {{
    background-color: {c.border_strong};
    border-radius: {handle // 2}px;
}}
QScrollBar::handle:vertical {{
    min-height: {row}px;
    margin: 0px {inset}px;
}}
QScrollBar::handle:horizontal {{
    min-width: {row}px;
    margin: {inset}px 0px;
}}
QScrollBar::handle:pressed {{ background-color: {c.accent}; }}
/* The Controls sheet's form (widgets/control_band_form.py): section titles in
   the rail's caption style, labels in a column, hints as captions, and a
   value-only button reading left like the combos above and below it. */
QWidget#ControlBandForm QLabel#ControlSheetSectionTitle {{
    color: {c.text_secondary};
    font-size: {t.caption_size}px;
    font-weight: {t.semibold};
    padding-top: {sm}px;
}}
QWidget#ControlBandForm QLabel#ControlSheetLabel,
QWidget#ControlBandForm QLabel[sheetLabel="true"] {{
    color: {c.text_secondary};
    font-size: {t.body_size}px;
}}
QWidget#ControlBandForm QLabel[sheetHint="true"] {{
    color: {c.text_secondary};
    font-size: {t.caption_size}px;
}}
QWidget#ControlBandForm QPushButton[sheetValue="true"] {{
    text-align: left;
    padding-left: {md}px;
}}
QWidget#ControlBandForm QToolButton#IconButton[sheetButton="true"] {{
    background-color: {c.control};
    border: 1px solid {c.button_edge};
    border-radius: {Radii.sm}px;
}}
QWidget#ControlBandForm QToolButton#IconButton[sheetButton="true"]:checked {{
    background-color: {c.selected};
}}
"""


def apply_ui_scale(factor: float) -> float:
    """Multiply the type sizes and control paddings by *factor*.

    Measured from the unscaled values every time, so calls never compound,
    and ``apply_ui_scale(1.0)`` restores exactly what was there before the
    first scale. Changes the tokens only: the caller re-runs :func:`qss` and
    rebuilds whatever froze a size at construction (phone layout's rescale
    pass, ``ui/phone_shell.py``). Returns the factor applied.
    """
    factor = float(factor) if factor and factor > 0 else 1.0
    if not _SCALE_BASE:
        for cls, names in _SCALED_TOKENS:
            for name in names:
                _SCALE_BASE[(cls, name)] = getattr(cls, name)
    for (cls, name), base in _SCALE_BASE.items():
        setattr(cls, name, max(1, round(base * factor)) if base else 0)
    t = Typography
    t.title, t.heading = (t.h2_size, t.semibold), (t.h3_size, t.semibold)
    t.body, t.label = (t.body_size, t.regular), (t.small_size, t.medium)
    t.caption, t.mono = (t.caption_size, t.medium), (t.small_size, t.regular)
    _UI_SCALE[0] = factor
    if factor == 1.0:
        _SCALE_BASE.clear()
    return factor


def apply_theme(name: str) -> str:
    """Apply the named theme's token overrides onto the token classes.

    Resets every themeable attribute to its captured default first, then applies
    the bundle, so calls are idempotent and switching between themes is clean.
    Fires the registered post-apply hooks. Raises ``KeyError`` for unknown names.
    """
    if name not in THEMES:
        raise KeyError(f"unknown theme {name!r}; choose from {available_themes()}")
    # 0) take any UI scale off first, so the reset below restores unscaled
    # values and the scale is re-applied on top of the new theme's (step 3).
    scale = ui_scale()
    apply_ui_scale(1.0)
    # 1) restore defaults for anything any theme might have changed
    for _cname, _defaults in _THEME_DEFAULTS.items():
        _cls = _THEMEABLE_CLASSES[_cname]
        for _attr, _val in _defaults.items():
            setattr(_cls, _attr, _val)
    # 2) apply this theme's overrides
    for _cname, _attrs in THEMES[name].items():
        _cls = _THEMEABLE_CLASSES[_cname]
        for _attr, _val in _attrs.items():
            setattr(_cls, _attr, _val)
    # 3) put the UI scale back, measured from this theme's values.
    apply_ui_scale(scale)
    for _hook in list(_THEME_HOOKS):
        try:
            _hook(name)
        except Exception:  # a broken hook must not break theming
            _LOG.exception("theme hook %r failed", _hook)
    return name


def select_theme_from_env(default: str = DEFAULT_THEME,
                          var: str = "ALLWELL_THEME") -> str:
    """Apply the theme named by the ``ALLWELL_THEME`` env var (dev-facing).

    Falls back to ``default`` — :data:`DEFAULT_THEME`, i.e. ``grey`` — when the
    var is unset/blank or names an unknown theme (logged). Returns the applied
    theme name. Call once at startup, before building any widgets.
    """
    name = (_os.environ.get(var) or "").strip() or default
    if name not in THEMES:
        _LOG.warning("unknown %s=%r; falling back to %r (available: %s)",
                     var, name, default, ", ".join(available_themes()))
        name = default
    return apply_theme(name)


# ── Legacy colour accessor ───────────────────────────────────────────────────
#
# The last two named colours without a `Colors` home of their own, and the
# `get_color` accessor that reads them. Everything else this pair used to carry
# has migrated into `Colors` above — as a direct alias, as a new attribute, or
# by fixing a call site that hardcoded a stale pre-v2 hex value. What is left is
# the two `batch_export` progress-label colours: `CLR_DANGER` tracks
# `Colors.danger`, and `CLR_SUCCESS_DARK` is its own value because it does not
# match `Colors.success` closely enough for the swap to be safe. Give those an
# exact `Colors` home and this whole section goes.

def _build_legacy_palette() -> dict[str, str]:
    # Rebuilt on demand rather than captured once, so a theme switch — which
    # mutates `Colors` in place — is reflected by `get_color()`. The hook
    # registered at the bottom of this block is what re-runs it.
    return {
        "CLR_DANGER": Colors.danger,
        "CLR_SUCCESS_DARK": "#047857",
    }


_LEGACY_PALETTE: dict[str, str] = _build_legacy_palette()


def get_color(name: str) -> str:
    """The named legacy colour, or black for a name that has no entry."""
    return _LEGACY_PALETTE.get(name, "#000000")


def refresh_legacy_palette(_name: str | None = None) -> None:
    """Re-derive the legacy tokens from the freshly-applied :class:`Colors`.

    Registered below as a theme hook, so after :func:`apply_theme` runs,
    ``get_color("CLR_DANGER")`` tracks the active theme's ``danger`` token.
    """
    _LEGACY_PALETTE.clear()
    _LEGACY_PALETTE.update(_build_legacy_palette())


# Keep get_color() in sync when the app applies a non-default theme. Registering
# here, in the module that owns both halves, is why no caller has to import
# anything for the side effect of wiring it up: the hook exists as soon as the
# theme module does.
register_theme_hook(refresh_legacy_palette)
