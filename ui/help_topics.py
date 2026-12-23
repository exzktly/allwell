"""Which section of the reference manual documents which page of the app.

The help drawer (``AllWellApp._toggle_help_drawer`` in ``allwell.py``) renders
``_Docs/Markdowns/README_WellViewer.md`` into one scrolling browser and, on
open, jumps to the heading that documents whatever the user is currently looking
at. These are the maps that decide where it jumps.

They live here rather than in ``allwell.py`` for two reasons. The module is
Qt-free, so ``tests/test_help_topics.py`` can check every entry against the real
manual in the fast lane without building a window. And the three panes whose
pages are mapped -- Review's centre tabs, the Analyze form's sections, and the
Datasets rail -- are maintained in three different places, so a single import
site makes it obvious that adding a page means adding a topic.

Keys are what the app calls a page; values are the **exact heading text** in the
manual. The two differ often enough that none of these can be an identity
lookup: the Datasets rail says "Validate & Repair" where the manual says
"Validate & Repair Dataset", and the Analyze form's "Scratch disk" is the
manual's "10. Scratch disk". ``allwell._gh_slug`` turns the value into the
GitHub-style anchor that ``allwell._render_manual_html`` injected at that
heading.
"""

from __future__ import annotations

from pathlib import Path

#: Where the manual can be found, in the order the drawer tries them: the source
#: tree first, then the path PyInstaller bundles it to at the app root.
README_RELPATHS: tuple[tuple[str, ...], ...] = (
    ("_Docs", "Markdowns", "README_WellViewer.md"),
    ("Markdowns", "README_WellViewer.md"),
)


def readme_candidates(base: Path) -> tuple[Path, ...]:
    """The manual's possible locations under *base* (the app root)."""
    return tuple(base.joinpath(*parts) for parts in README_RELPATHS)


#: The heading that introduces each top-level mode. Used when a pane cannot say
#: which of its own pages is showing, and as the Review ladder's last resort.
MODE_OVERVIEW: dict[str, str] = {
    "review": "Review mode — exploring results",
    "analyze": "Analyze mode — running the pipeline",
    "datasets": "Datasets mode — dataset-level tools",
}

#: Review leaf tab (as returned by ``review.core.tab_controller.
#: current_centre_tab``) -> manual heading. Every Review leaf has its own
#: per-feature heading; a leaf missing from here falls back to the Review
#: overview, and a renamed or prefixed leaf ("Bar Plots (split)") is caught by
#: the loose substring match in ``AllWellApp._help_section_for_current_page``.
SECTION_BY_PAGE: dict[str, str] = {
    "Home": "Home",
    "Bar Plots": "Bar Plots",
    "Line Graphs": "Line Graphs",
    "Response Curves": "Response Curves",
    "Scatter Plot": "Scatter Plot",
    "Distribution": "Distribution",
    "Heat Map": "Heat Map",
    "Statistics": "Statistics",
    "Multivariate": "Multivariate analysis",
    "Spatial": "Spatial analysis",
    "Nanowells": "Nanowells",
    "Tracking": "Cell tracking",
    "Spatial Map": "Spatial analysis",
    "Image Table": "Image Table",
    "Segmentation": "Segmentation",
    "Review Image": "Segmentation",
    "Cell Browser": "Cell Browser",
    "Playground": "Playground",
    "smFISH": "smFISH",
    "Review CSV": "Review CSV",
    "Saved Cells": "Saved Cells",
    # Home's sub-tabs. `current_centre_tab` resolves them all to "Home" -- the
    # leaf resolver deliberately does not descend into Home -- so these are
    # reached by `_review_help_section` asking Home which sub-tab is current
    # before it falls back to the page's own key.
    "Cell Gating": "Cell Gating",
    # The three ways of annotating a well are layers of one sub-tab, and the
    # sub-tab is what ``_review_help_section`` asks Home for. The layer names
    # stay mapped because each is still a heading of its own under the tab's,
    # so a caller that knows which layer is showing lands on that paragraph.
    "Sample Map": "Sample Map",
    # Keyed on the layer name the tab reports, which is "Replicates"; the value
    # is the manual heading it lands on, which follows the rename in the README
    # so the two halves of this row stay the same word.
    "Replicates": "Replicates",
    "Variables": "Variables",
    "Well Labels": "Well Labels",
    "Ratios": "Ratios",
    "Pipeline Info": "Pipeline Info",
    "QC Triage": "QC Triage",
    "Saved Plots": "Saved Plots",
    "Batch Export": "Batch export",
}

#: Analyze form section title (the ``_section(...)`` titles in
#: ``analyze/form.py``) -> manual heading. The manual's Analyze block is
#: numbered in the order the form builds its sections, so these read in step.
ANALYZE_SECTION_HELP: dict[str, str] = {
    "Data": "1. Data",
    "Filename schema": "2. Filename schema",
    "Channels": "3. Channels",
    "Z stack": "3a. Z stack — how a stack is measured",
    "Segmentation": "4. Segmentation",
    "Nanowell array": "Nanowell arrays (Analyze ▸ Plate type, or the command line)",
    "Image correction": "5. Image correction — field flatness & background",
    "Measurements & filters": "6. Measurements & filters",
    "Auto-threshold": '7. Auto-threshold — picking each channel\'s "on" cut',
    "Run scope": "8. Run scope",
    "Advanced": "9. Advanced — output, performance, scratch folder",
    "Remote options": "10. Running on a remote host",
    "Track cells": "11. Track cells",
}

#: Datasets rail label (the ``_Feature.name`` values in ``datasets/tab.py``,
#: which are also the ``RailNav`` keys) -> manual heading.
DATASETS_PAGE_HELP: dict[str, str] = {
    "Sample Data": "Sample datasets",
    "Concatenate Datasets": "Concatenate datasets",
    "Convert OME-TIFF": "Convert OME-TIFF",
    "Convert CZI": "Convert CZI",
    "Convert ND2": "Convert ND2",
    "Validate & Repair": "Validate & Repair Dataset",
    "Subset / Split": "Subset / Split Dataset",
    "Zip Loose Folder": "Zip Loose Folder",
    "Merge Plates": "Merge Plates",
    "Watch Folder": "Watch Folder",
    "Automation": "Automation",
}
