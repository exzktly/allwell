"""A Datasets tool page opens with a line or two of help, the rest behind a toggle (UX review U24).

Five pages — Concatenate, Convert CZI, Convert ND2, Zip Loose Folder and the Job Queue — opened with a paragraph of
400 to 540 characters, nine lines on a phone, which pushed the page's first card below the fold.
``datasets.core.tool_page`` takes the rest as *more*, shown under a "More about this page" toggle.
"""

from __future__ import annotations

import ast

import pytest
from PySide6.QtWidgets import QLabel, QPushButton, QWidget

from datasets.core import tool_page as tp
from tests._repo_scan import REPO_ROOT, parse_source

#: The longest help line a page may open with: three lines in the desk's 720 px column, about five on a phone.
HELP_LINE_MAX = 280


def _help_lines():
    for path in sorted((REPO_ROOT / "datasets").rglob("*.py")):
        for node in ast.walk(parse_source(path)):
            if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "tool_page" and len(node.args) > 2:
                yield path.relative_to(REPO_ROOT).as_posix(), node.args[2]


def test_the_scan_finds_the_tool_pages():
    assert len(list(_help_lines())) >= 12


@pytest.mark.parametrize("site, arg", list(_help_lines()), ids=lambda v: v if isinstance(v, str) else "")
def test_each_page_opens_with_a_short_help_line(site, arg):
    text = ast.literal_eval(arg)
    assert len(text) <= HELP_LINE_MAX, (
        f"{site}: the help line is {len(text)} characters; move what is past its first sentence or two into "
        f"tool_page(..., more=...)")


def test_more_is_closed_until_pressed_and_closes_again(qtbot):
    page = QWidget()
    qtbot.addWidget(page)
    tp.tool_page(page, "Tool", "What it does.", more="The detail.")
    page.resize(800, 600)
    page.show()
    qtbot.waitExposed(page)
    toggle = page.findChild(QPushButton, "ToolPageMore")
    body = next(lb for lb in page.findChildren(QLabel) if lb.text() == "The detail.")
    assert toggle.text() == tp.MORE_SHUT and not body.isVisible()
    toggle.click()
    assert toggle.text() == tp.MORE_OPEN and body.isVisible()
    toggle.click()
    assert toggle.text() == tp.MORE_SHUT and not body.isVisible()


def test_a_page_with_nothing_more_has_no_toggle(qtbot):
    page = QWidget()
    qtbot.addWidget(page)
    tp.tool_page(page, "Tool", "What it does.")
    assert page.findChild(QPushButton, "ToolPageMore") is None


def test_the_job_queue_keeps_what_pause_and_stop_do_behind_its_toggle(qtbot):
    """Through a real page's constructor: the detail moved, not dropped."""
    from datasets.job_queue.view import JobQueuePage

    page = JobQueuePage()
    qtbot.addWidget(page)
    toggle = page.findChild(QPushButton, "ToolPageMore")
    assert toggle is not None
    texts = [lb.text() for lb in page.findChildren(QLabel)]
    assert any("Pause winds the running job down" in t for t in texts)
    assert not any(t.startswith("Line up Analyze runs") and "Pause" in t for t in texts)
