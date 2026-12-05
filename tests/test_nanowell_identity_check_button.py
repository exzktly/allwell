"""**Run identity check** (UX review U11): the Identity and QC views told a reader to paste a ``python -m`` command into
a terminal to check a well the pipeline had not. The page runs the check itself now. Driven through the button a user
presses, on a page built by the real builder, against a dataset of its own (the check writes sidecars, so it must not
share the module-scoped dataset of ``test_nanowell_identity_view.py``: its fixture is built once for this module, and
each test here works on a copy of it, since every test writes to it).
"""

from __future__ import annotations

import pytest

from tests.test_nanowell_identity_view import _choose, dataset  # noqa: F401 — the fixture, a fresh copy here


@pytest.fixture
def page(qtbot, dataset, tmp_path):  # noqa: F811
    import shutil

    pytest.importorskip("PySide6")
    from tests.test_nanowell_page import _page

    out = tmp_path / dataset[0].name
    shutil.copytree(dataset[0], out)
    ctx = _page(qtbot, out)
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

    qtbot.waitUntil(lambda: st.identity_checking is None and st.data is not None and not st.computing, timeout=60000)
    assert ni.sidecar_path(out, "A03").is_file(), "the button ran nothing"
    # The page re-read the tables: the verdicts it holds are the check's, not the "not checked" it loaded with.
    assert ni.NOT_CHECKED not in {v for v, _why in st.data.identity["A03"].values()}, st.data.identity["A03"]
    # And with nothing left unchecked the button goes away rather than sitting greyed for good.
    qtbot.waitUntil(lambda: _button(ctx).isHidden(), timeout=20000)



def _on_identity(qtbot, ctx):
    from review.features.nanowell.tab_view import VIEWS
    from tests.test_nanowell_page import _loaded

    st = _loaded(qtbot, ctx)
    _choose(ctx, "_nw_view_bar", "identity", [k for k, _l in VIEWS])
    qtbot.waitUntil(lambda: _button(ctx) is not None and not _button(ctx).isHidden() and _button(ctx).isEnabled(),
                    timeout=20000)
    return st


def test_a_well_the_check_cannot_judge_does_not_keep_the_button_offered(page, qtbot, monkeypatch):
    """A well with a grid record and no sites table is listed by the plate's records as *not checked*, and the check
    writes nothing for it. The button stayed offered and enabled for good, each press re-running the check and
    reporting it had run. Now the press says why that well could not be checked, and the button goes."""
    from pipeline import nanowell_identity as ni

    ctx = page
    st = _on_identity(qtbot, ctx)
    out = st.data.out_dir
    (out / ni.NANOWELL_DIR / "A03.csv").unlink()
    said = []
    monkeypatch.setattr(icheck(), "_say", lambda _ctx, text: said.append(text))

    _button(ctx).click()
    qtbot.waitUntil(lambda: st.identity_checking is None and st.qc_records is not None, timeout=60000)
    assert not ni.sidecar_path(out, "A03").is_file()
    assert said == ["1 well(s) could not be checked, having no sites table: A03."], said
    qtbot.waitUntil(lambda: _button(ctx).isHidden(), timeout=20000)
    assert icheck().unchecked_wells(ctx) == []


def icheck():
    from review.features.nanowell import _identity_check

    return _identity_check


def test_a_dataset_opened_while_the_check_runs_is_not_shown_as_checking(page, qtbot):
    """The running mark belonged to no dataset, so a dataset opened mid-run read "Checking identity…" and could not
    run its own check until the old one landed."""
    ctx = page
    _on_identity(qtbot, ctx)
    old = ctx.state.dataset.data_dir
    _button(ctx).click()
    assert icheck().checking(ctx) and icheck().label(ctx) == icheck().RUNNING_LABEL
    ctx.state.dataset.data_dir = str(old) + "-another"
    try:
        assert not icheck().checking(ctx)
        assert icheck().label(ctx) == icheck().LABEL
        assert icheck().disabled_reason(ctx) != "The identity check is running."
    finally:
        ctx.state.dataset.data_dir = old
    qtbot.waitUntil(lambda: ctx.state.feature_slice("nanowell").identity_checking is None, timeout=60000)


def test_the_reload_after_a_check_forgets_the_old_verdicts_at_once(page, qtbot):
    """Between the check landing and the plate's records being read again, the old records still said *not checked*,
    so the button came back enabled and a second press checked every well again."""
    ctx = page
    st = _on_identity(qtbot, ctx)
    qtbot.waitUntil(lambda: st.qc_records is not None, timeout=20000)
    assert icheck().unchecked_wells(ctx) == ["A03"]
    icheck()._reload(ctx)
    assert icheck().unchecked_wells(ctx) == []
