"""The Statistics view's control texts: the tooltips and the reasons a greyed control gives. The controls are specs
(``_section_controls``).

The Statistics view's controls on the Nanowells page: *Compare* (what one value is) and *Test*.

The view also uses the band's shared controls — Metric, Channel, Baseline, Subset, Fixed cohort, Timepoint and
*vs* (the control the comparisons are made against) — which ``tab_view.refresh_controls`` shows on it. Every control
writes through the controller, which redraws.
"""

from __future__ import annotations

_UNIT_TIP = ("What one value of a sample is.\n"
             "Wells: each well is a sample and its nanowells are the values — whether these wells' distributions\n"
             "differ. The nanowells of one well share its medium and handling, so this says nothing about the\n"
             "conditions behind the wells.\n"
             "Groups: each replicate set (Sample Definitions), or a well standing alone, is a sample and its wells'\n"
             "medians (means, for a size class) are the values — wells are the replicate unit, so this compares\n"
             "conditions. A group needs two wells with a value.")
_TEST_TIP = ("The test each comparison is made with.\n"
             "t-tests compare means; Mann-Whitney U compares ranks; Kolmogorov-Smirnov compares whole distributions\n"
             "(the figure draws their cumulative curves); Dunnett compares each sample with the control chosen\n"
             "under vs, corrected for that family. With three or more samples an omnibus (ANOVA, or Kruskal-Wallis\n"
             "for the rank tests) is stated first. Other tests' p-values are Benjamini-Hochberg adjusted (p_BH).\n"
             "Rare responders: each group against the control group under vs, wells as the units: does it hold a\n"
             "handful of nanowells past anything the control wells reach, on the Metric? The exceedance test decides;\n"
             "Higher Criticism and an upper-tail shape test are reported beside it. The value is the count fold change.")
_FLAGGED_TIP = ("Show the nanowells past the control cutoff — the ones the verdict is counted from — in the "
                "pop-out, as rows of crops over time, to rule out segmentation errors, doublets and debris.")
#: Why **Review flagged crops** is greyed out, said on the button itself.
FLAGGED_NONE_TIP = "No nanowell was past the control cutoff, so there is nothing to review."
FLAGGED_NOT_RUN_TIP = "Choose the control group under Control: the nanowells the test flags can then be reviewed here."
FLAGGED_RUNNING_TIP = "Available once the test has run: the nanowells it flags can then be reviewed here."
STATS_CONTROL_TIP = ("Compare each sample with this one only — fewer comparisons than every pair, and the family a "
                     "plate design usually means. Dunnett needs one. None: every pair is compared.")


#: The Rare responders test's direction choices, as the band offers them: ``(label, NanowellState.rare_direction)``.
DIRECTIONS = (("Responders higher", "higher"), ("Responders lower", "lower"))
_DIRECTION_TIP = ("Which tail of the Metric a rare responder is in. Higher: a few nanowells far above anything the\n"
                  "control wells reach (growth, a rise in signal). Lower: far below (death, a loss of signal).")


_STRATA_TIP = ("A sample variable whose values must not be compared with one another — a donor, a patient, an animal,\n"
               "a batch (Home → Sample Map → Variables). Each value is its own experiment: its groups are tested\n"
               "against its own control — the group that matches the one chosen under Control, as Molecule = control,\n"
               "say — and q is corrected within each value. A group whose wells hold more than one value, or none, is\n"
               "named and not tested. None: every group against the one control, corrected together.")
#: What the *Stratify by* combo calls "do not stratify".
STRATA_NONE = "— none"
