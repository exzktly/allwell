"""The film's Z bar on a phone: *Show* is in the Controls sheet, and choosing Max there changes the film.

The bar's own *Show* has no room on a phone, so every page that has a bar puts the choice in its band
(``review.core.z_bar_view.add_phone_show``). The page is the Tracking page built by ``tests/test_tracking_fits_a_phone.py``'s ``_phone``
(touch sizes, the phone layout on before the page is built, the Controls sheet as ``PhoneShell`` lays it out; a real ``PhoneShell`` is built before the page, as the app builds one, and the Show item reaches its phone form when the page registers it, with no call from the test) on the whole-volume fixture of ``tests/test_zstack_tracking_film.py``.
"""
from __future__ import annotations

import json

import pytest

pytest.importorskip("tifffile")
pytest.importorskip("review.features.tracking", reason="the Tracking feature is not in this build")

from PySide6.QtWidgets import QComboBox  # noqa: E402

from review.domain.z_view import ZView  # noqa: E402
from review.features.tracking import controller, viewer_view  # noqa: E402
from tests.test_tracking_fits_a_phone import _form, _phone, phone_layout_on  # noqa: E402, F401
from tests.test_zstack_tracking_film import UNEVEN, clean_memo  # noqa: E402, F401
from tests._screens import pump  # noqa: E402
from tests.test_tracking_settings_headings import _read  # noqa: E402
from review.features.tracking._film_load import DASHED, SOLID  # noqa: E402


@pytest.fixture
def phone_shell(qtbot):
    """The app's ``PhoneShell``, built before the page as ``allwell.py`` builds it: it is what hands a Show item registered with
    ``adapt_on_register`` the phone's form (``build_page`` makes only the Review page, and no shell)."""
    from PySide6.QtWidgets import QWidget

    from ui.phone_shell import PhoneHandles, PhoneShell

    host = QWidget()
    qtbot.addWidget(host)
    shell = PhoneShell(host, PhoneHandles())
    shell.desk_button.setParent(host)
    shell._rail_status.setParent(host)
    yield shell


def _make_it_a_volume(ctx, ds) -> None:
    """The ``z`` block a whole-volume run writes (the fixture writes none), on the dataset the page already loaded."""
    info = {"handling": "volume", "planes_total": len(UNEVEN), "plane_indices": list(UNEVEN)}
    ctx.state.dataset.pipeline_info["z"] = info
    path = ds.out_dir / "pipeline_info.json"
    on_disk = json.loads(path.read_text())
    on_disk["z"] = info
    path.write_text(json.dumps(on_disk))


@pytest.mark.parametrize("held", ("upright", "sideways"))
def test_the_controls_sheet_offers_show_for_the_film_and_choosing_max_draws_footprints(held, qtbot, qapp, tmp_path, phone_layout_on, phone_shell):
    with _phone(qtbot, qapp, tmp_path, held, wells=("A01",), depth=len(UNEVEN), plane_indices=UNEVEN, z_step_um=1.0,
                pixel_size_um=0.75) as phone:
        ctx = phone.ctx
        _make_it_a_volume(ctx, phone.dataset)
        controller.set_focus(ctx, "A01", 1)
        viewer = ctx.widgets.get("_tr_viewer")
        qtbot.waitUntil(lambda: viewer.loaded_count() == 12, timeout=10000)
        item = ctx.widgets.get_or_none(viewer_view.PHONE_SHOW_KEY)
        assert item is not None, "the film's Z bar put no Show item in the page's band"
        with _form(phone) as page:
            pump(qapp, 20, 100)
            assert item.isVisibleTo(page) and item.isEnabled()
            assert _read(ctx.widgets.get(viewer_view.BAND_KEY))[-2:] == ["TRACK FILM", "Show"]      # under its own heading
            combo = next(c for c in item.findChildren(QComboBox) if c.count() == 4)
            assert combo.currentText() == "One plane"                       # the film opened on a plane
            assert all(v.style == SOLID for v in viewer._loaded.values())
            combo.setCurrentIndex(combo.findText("Max projection"))
            qtbot.waitUntil(lambda: viewer.loaded_count() == 12 and all(v.style == DASHED for v in viewer._loaded.values()), timeout=10000)
            assert ctx.state.image_view.z_view == ZView("max")
