"""**Run identity check** (UX review U11): the Identity and QC views told a reader to paste a ``python -m`` command into
a terminal to check a well the pipeline had not. The page runs the check itself now. Driven through the button a user
presses, on a page built by the real builder, against a dataset of its own (the check writes sidecars, so it must not
share the module-scoped dataset of ``test_nanowell_identity_view.py``, whose fixture it imports for a fresh copy).
"""

from __future__ import annotations

import pytest

from tests.test_nanowell_identity_view import _choose, dataset  # noqa: F401 — the fixture, a fresh copy here


@pytest.fixture
def page(qtbot, dataset):  # noqa: F811
    pytest.importorskip("PySide6")
    from tests.test_nanowell_page import _page

    ctx = _page(qtbot, dataset[0])
    ctx.state.selection.selected_wells = {"A03"}
    return ctx


def _button(ctx):
    return ctx.widgets.get_or_none("_nw_identity_check_btn")


def test_the_button_checks_the_unchecked_well_and_the_page_reads_its_verdicts(page, qtbot):
    from pipeline import nanowell_identity as ni
    from review.features.nanowell.tab_view import VIEWS
    from tests.test_nanowell_page import _loaded

    ctx = page
    st = _loaded(qtbot, ctx)
    out = st.data.out_dir
    _choose(ctx, "_nw_view_bar", "identity", [k for k, _l in VIEWS])
    # A03 is the dataset's unchecked well: the view says so, and the button is offered and pressable. (Hidden, not merely out of
    # sight: the button sits in the inspector's Appearance page, which is not the page the inspector opens on.)
    assert {v for v, _why in st.data.identity["A03"].values()} == {ni.NOT_CHECKED}
    assert not ni.sidecar_path(out, "A03").is_file()
    qtbot.waitUntil(lambda: _button(ctx) is not None and not _button(ctx).isHidden()
                    and _button(ctx).isEnabled(), timeout=20000)

    _button(ctx).click()

    qtbot.waitUntil(lambda: not st.identity_checking and st.data is not None and not st.computing, timeout=60000)
    assert ni.sidecar_path(out, "A03").is_file(), "the button ran nothing"
    # The page re-read the tables: the verdicts it holds are the check's, not the "not checked" it loaded with.
    assert ni.NOT_CHECKED not in {v for v, _why in st.data.identity["A03"].values()}, st.data.identity["A03"]
    # And with nothing left unchecked the button goes away rather than sitting greyed for good.
    qtbot.waitUntil(lambda: _button(ctx).isHidden(), timeout=20000)
