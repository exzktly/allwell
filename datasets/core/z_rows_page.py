"""The half of a converter page that all three Convert pages (CZI, ND2, OME-TIFF) build the same way.

Hashing each method's normalised AST across the three pages found these methods identical: the bound-control builder
(``_spec_widget``), the section heading, the ``params`` reading, *Open dataset in Analyze*, and the Z-stack rows' two
readers: ``_plane_fields`` (what the plane stride and pick put into ``RawFields``) and ``_restore_z_rows`` /
``_restore_timepoints`` (what a queued job's params put back into the form). They live here once, as a mixin each page
lists before its other bases; ``datasets.core.packed_page.PackedConverterPage`` builds on it for the two packed-file
pages.

A page names the prefix its form store is registered under with ``_BIND`` (``"packed"`` for CZI and ND2, ``"ome"``), and
provides what the methods read: ``_state``, ``_binder``, ``_specs``, ``_plane_pick``, ``_timepoint_pick``,
``refresh_readout``, ``raw_fields``, ``_open_btn`` and ``_run_btn``. ``tests/test_zstack_shared_converter_helpers.py``
holds that each of the three goes through these methods.
"""

from __future__ import annotations

from typing import Any

from PySide6.QtWidgets import QLabel, QVBoxLayout

from datasets.core.dataset_fields import promote_open_button
from datasets.core.import_form import follow
from ui.controls import spec as k
from ui.controls.build import build_control
from widgets.field_fit import fit_field_width


class ZRowsMixin:
    """Methods every converter page shares (see the module docstring for what a page supplies)."""

    #: The prefix of the page's form-store paths (``"packed.rows"``), set by each page.
    _BIND = ""

    def _spec_widget(self, spec_id: str, *, after=None, width: int = 0):
        """The widget for the spec *spec_id*, bound to the page's binder and followed into the state on every
        change (a path field reports its own through ``stateChanged``)."""
        spec = self._specs[spec_id]
        widget, adapter = build_control(spec, None, store=self._binder.store)
        bound = self._binder.attach(spec, widget, adapter, home=spec.place.home)
        name = spec.bind.split(".", 1)[1]
        if spec.kind == k.PATH:
            widget.stateChanged.connect(lambda: setattr(self._state, name, widget.path()))
        else:
            follow(bound, self._binder.store, after or self.refresh_readout)
        if width:
            fit_field_width(widget, width)      # no narrower than "auto" or its value needs, at any text size
        return widget

    def _put(self, name: str, value) -> None:
        """Set a form field from code (a suggestion, a queued job being shown): the state, the control showing it,
        and — when it changed — the readout, as the box's own change signal used to."""
        path = f"{self._BIND}.{name}"
        changed = self._binder.store.read(path) != value
        self._binder.write(path, value)
        if changed:
            self.refresh_readout()

    def _sub_heading(self, text: str, outer: QVBoxLayout) -> QLabel:
        """A section title inside the form, matching the Import Loose page."""
        label = QLabel(text, self)
        label.setProperty("textRole", "sectionHeading")
        outer.addWidget(label)
        return label

    def _plane_fields(self) -> dict:
        """The plane stride and pick, carried only while the *Z stacks* rows are offered (a flat source has none)."""
        if not self._state.z_offered:
            return {}
        pick = self._plane_pick.subset()
        return {"z_plane_stride": self._state.z_stride, "z_plane_indices": pick or (),
                "z_planes_ticked": pick is not None}

    def _set_z_offered(self, offered: bool) -> None:
        """Show the *Z stacks* row when the source holds a stack, hide it when it does not."""
        if self._state.z_offered != offered:
            self._state.z_offered = offered
            self._binder.refresh()

    def _restore_z_rows(self, params: Any) -> None:
        """Put a queued job's Z choice back into the form.

        A job that carries a Z choice came from a stacked source, so the choice stands before the scan has read the
        source again (a queued job is shown and launched back to back).
        """
        self._set_z_offered(params.z_import is not None)
        self._put("z_import", params.z_import or "kept")
        self._put("z_stride", "" if params.z_plane_stride in (0, 1) else str(params.z_plane_stride))
        self._plane_pick.set_subset(params.z_plane_indices)

    def _restore_timepoints(self, params: Any) -> None:
        """Put a queued job's timepoint stride and pick back into the form."""
        self._put("stride", "" if params.timepoint_stride in (0, 1) else str(params.timepoint_stride))
        self._timepoint_pick.set_subset(params.timepoint_subset)

    def params(self) -> Any:
        return self.raw_fields().to_params()

    def show_open_in_analyze(self, dest_root: str) -> None:
        self._state.dest_root = dest_root
        self._binder.refresh()
        promote_open_button(self._open_btn, self._run_btn)
