"""The window of a conversion, or of a change of datasets, that an AI agent started: the dashboard of the tool's own page.

``agent/job_window.py`` is what it shares with the other work an agent starts. The work says ``plate``, with the tool and its wells, and
``well`` for each step of one: a stage by the page's name for it, or how many of its images are written.
"""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtWidgets import QWidget

from agent import jobs
from agent.job_window import JobWindow
from widgets.plate_progress import PlateProgress

CONVERSION = "conversion"


def _converter(parent: QWidget) -> PlateProgress:
    from datasets.core.converter_dashboard import ConverterDashboard

    dashboard = ConverterDashboard(parent)
    dashboard.report_only()
    return dashboard


def _concatenate(parent: QWidget) -> PlateProgress:
    from datasets.concatenate.dashboard import ConcatDashboard

    return ConcatDashboard(parent)


def _subset(parent: QWidget) -> PlateProgress:
    from datasets.subset.dashboard import SubsetDashboard

    return SubsetDashboard(parent)


def _merge(parent: QWidget) -> PlateProgress:
    from datasets.merge_plates.dashboard import MergePlatesDashboard

    return MergePlatesDashboard(parent)


#: By the tool's own name (``Change.TOOL``).
DASHBOARDS: dict[str, Callable[[QWidget], PlateProgress]] = {
    CONVERSION: _converter, "concatenate": _concatenate, "subset": _subset, "merge_plates": _merge}


class DatasetsWindow(JobWindow):
    def make_dashboard(self) -> PlateProgress:
        return self._of(CONVERSION)

    def _of(self, tool: str) -> PlateProgress:
        dashboard = DASHBOARDS[tool](self)
        dashboard._title_label.setVisible(False)            # the window says what it is
        dashboard.reset()
        self._tool, self._wells = tool, 0
        return dashboard

    def draw(self, kind: str, what: object) -> None:
        if kind == "plate":
            if what["tool"] != self._tool:
                old, self._dashboard = self._dashboard, self._of(what["tool"])
                self._column.replaceWidget(old, self._dashboard)
                old.deleteLater()
            self._begun = True
            self._wells = sum(map(len, what["wells"]))
            self._dashboard.set_wells(*what["wells"])
            if hasattr(self._dashboard, "set_phase"):
                self._dashboard.set_phase("merge")
            self._dashboard.set_headline(f"{self._wells} well(s)")
        elif kind == "well":
            well, step = what
            if isinstance(step, str):
                self._dashboard.set_well_stage(well, step)
            else:
                self._dashboard.set_well_progress(well, *step)

    def _ask_the_job(self) -> None:
        super()._ask_the_job()
        if self._begun and not self.ended:
            self._dashboard.set_headline(self.stage() or f"{self._wells} well(s)")

    def draw_end(self, state: str, result: dict) -> None:
        if state != jobs.DONE or result.get("shortfall"):
            self._dashboard.set_headline("Ended short")
            return
        if hasattr(self._dashboard, "set_phase"):
            self._dashboard.set_phase("finalize")
        self._dashboard.set_done(f"Complete: {self._wells} well(s)")
