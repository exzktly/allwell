"""Choosing "Per-sample control…" actually opens the editor.

The combo entry and the ``Edit…`` link are the only two ways in, and both go
through one closure. That closure wrapped the call in ``with swallowed():``,
which raises ``AttributeError: __enter__`` *before* the body — so selecting the
entry switched the plot into per-sample mode and then opened nothing, and the
link did nothing at all.

A lane of ~4,950 tests stayed green over it. Every test that exercised the
editor called ``open_pairing_editor`` directly; none went through the control
that a user has to go through. That is CLAUDE.md §7.4 #1 exactly — assert the
outbound call, not the derivation behind it — so this drives the real combo and
asserts a window came back.
"""
from __future__ import annotations


import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QVBoxLayout, QWidget

from review.core import fold_change_controls_view as view
from review.domain.control_ref import ControlRef

from tests.conftest import MockApp, make_agg

_SETS = [
    {"id": 1, "name": "CTRL", "wells": ["A01"], "source": "rep_set"},
    {"id": 2, "name": "DRUG", "wells": ["B01"], "source": "rep_set"},
]


def install_fold_change_controls(ctx, parent, layout, *, scope):
    """The Fold change controls of *scope*, built into *layout* on a binder of their own."""
    from review.core import fold_change_controls_view as fccv

    fccv.build_fold_change_page(ctx, parent, layout, scope=scope,
                                binder=fccv._fold_change_binder(ctx, scope, None))


class _StubBus:
    class _Sig:
        @staticmethod
        def emit(*_a):
            return None

    plot_options_changed = _Sig()


class _Registry:
    """A real dict-backed stand-in for ``ctx.widgets``.

    The editor stores its window under a scope-namespaced key and looks it up
    on the next open, so a registry that drops what it is handed would make
    this test pass without the window ever existing.
    """

    def __init__(self):
        self.by_name: dict = {}

    def register(self, name, widget):
        self.by_name[name] = widget

    def get_or_none(self, name):
        return self.by_name.get(name)

    def has(self, name):
        return name in self.by_name


@pytest.fixture
def shown(monkeypatch):
    """What was shown as a page of the inspector. This fixture's context is a
    stand-in with no window to host one, so the one call that shows a page is
    captured; ``tests/test_band_panels_open_in_the_inspector.py`` presses the
    same row on a real page and reads the real inspector."""
    from review.core import inspector_service
    seen: list[dict] = []

    def _push(_ctx, key, title, widget, **kw):
        seen.append({"key": key, "title": title, "widget": widget, **kw})
        return True
    monkeypatch.setattr(inspector_service, "push", _push)
    return seen


@pytest.fixture
def installed(qapp, shown):
    """The Fold-change controls, built into a real parent widget."""
    app = MockApp(
        per_well_pts={"A01": [make_agg(0.0, 100.0)],
                      "B01": [make_agg(0.0, 200.0)]},
        selections=[dict(s) for s in _SETS],    # each test's own: one that adds a set must not add it to the next
    )
    ctx = app._ctx
    ctx.bus = _StubBus()
    ctx.widgets = _Registry()
    ctx.window = None
    parent = QWidget()
    layout = QVBoxLayout(parent)
    install_fold_change_controls(ctx, parent, layout, scope="bar")
    return ctx, parent


def _control_combo(ctx):
    combo = ctx.widgets.get_or_none("_fc_ctrl_combo_bar")
    assert combo is not None, "the installer did not register the Control combo"
    return combo


def test_choosing_per_sample_control_opens_the_editor(installed, shown):
    ctx, _parent = installed
    combo = _control_combo(ctx)

    idx = next((i for i in range(combo.count())
                if combo.itemData(i) is view.PER_SAMPLE), None)
    assert idx is not None, "the Per-sample control entry is not in the combo"

    combo.setCurrentIndex(idx)          # fires currentIndexChanged → _open_editor

    assert ctx.state.plot.fc_control_mode == "per_member", \
        "the state switched, which is the half that always worked"
    win = ctx.widgets.get_or_none("_fc_pairing_window_bar")
    assert win is not None, (
        "per-sample mode turned on and no editor opened — the user is left in a "
        "mode with no way to configure it"
    )
    ctx_, _p = installed
    assert shown and shown[-1]["widget"] is win, "the editor was built and never shown"
    assert shown[-1]["title"] == "Per-sample control" and shown[-1]["large"] is True


def test_the_edit_link_opens_the_editor(installed, shown):
    """The second way in, and the only one once the combo already reads
    per-sample: re-selecting the item already showing fires no signal."""
    ctx, _parent = installed
    view.set_fold_change_state(
        ctx, vs_control_on=True, control_mode="per_member", initiating_scope="")
    summary = ctx.widgets.get_or_none("_fc_summary_label_bar")
    assert summary is not None, "the installer did not register the summary label"

    summary.linkActivated.emit("#edit")

    win = ctx.widgets.get_or_none("_fc_pairing_window_bar")
    assert win is not None, "the Edit… link opened nothing"
    assert shown and shown[-1]["widget"] is win


def test_the_visible_row_turns_the_mode_on_and_opens_the_editor(installed, shown):
    """Per-sample control was reachable only as the last entry of a combo. It
    is a row of the Fold change page: pressing it turns the mode on and shows
    the editor — and pressed again with the mode already on, shows it again,
    which re-selecting the combo's entry cannot do (no signal fires)."""
    from PySide6.QtWidgets import QPushButton
    ctx, parent = installed
    row = parent.findChild(QPushButton, "FoldChangePairsRow")
    assert row is not None and row.text() == "Per-sample control ›"
    assert ctx.state.plot.fc_control_mode != "per_member"
    row.click()
    assert ctx.state.plot.fc_control_mode == "per_member"
    assert len(shown) == 1 and shown[0]["widget"] is ctx.widgets.get_or_none("_fc_pairing_window_bar")
    row.click()
    assert len(shown) == 2, "a second press, with the mode already on, opened nothing"


def test_the_editor_lists_the_plotted_members(installed):
    """A window that opened but described the wrong plot would satisfy the two
    tests above."""
    ctx, _parent = installed
    ctx.state.plot.fc_control_map = {"DRUG": ControlRef.for_replicate_set("CTRL")}
    from review.core.fold_change_pairing_view import open_pairing_editor

    open_pairing_editor(ctx, "bar")
    from review.core.fold_change_pairing_view import pairing_rows

    rows = pairing_rows(ctx, "bar")
    assert [r["member"] for r in rows] == ["CTRL", "DRUG"]
    assert next(r for r in rows if r["member"] == "DRUG")["resolves_to"] == ["A01"]
