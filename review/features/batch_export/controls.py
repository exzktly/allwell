"""Batch Export's shared controls as specs (``ui.controls``), kept on the panel by one binder.

*Page and Groups commands* — *Sync from app* in the page's title, and *Clear all* and *Add group* in the Groups card's
heading; Clear all is greyed, saying why, while there is no group to clear.

*The Output form* — where this run's files go: **Write to** (Image files, PowerPoint deck, Saved Plots gallery),
**Folder** with Browse, **Format**, **Style preset** and **Also write** (the raw per-cell CSV). Each is bound to the
panel's :class:`state.OutputState`, which the runner reads (``base_panel._resolve_out_dir``, ``_ticked_destinations``,
the run's format), never a widget. What a destination makes unnecessary is greyed, with the reason: Format describes
the image files alone, the folder is needed by those and by the deck but not by the gallery, and the per-cell CSV is a
file beside the image files. While a run is in flight the destination boxes and the per-cell box are locked, saying so.

The widgets keep the registry names the panel has always given them (``_to_files_cb``, ``_to_deck_cb``,
``_to_gallery_cb``, ``_out_dir_edit``, ``_out_dir_browse_btn``, ``_fmt_cb``, ``_profile_combo``, ``_cell_rows_cb``).

What stays hand-built: **Export**, the title's one primary (``render_actions`` leaves a primary to its own row);
**Quick setup**, the Groups heading's menu button; and the Plot form (each mode's Channel, Property, Fold change,
Axes and timepoint rows), whose values are still read off their widgets.
"""

from __future__ import annotations

from typing import Any

from review.features.batch_export.state import FORMATS
from ui.controls import spec as k
from ui.controls.spec import ControlSpec, Option

NO_GROUPS = "There are no export groups to clear."
RUNNING = "An export is running."
NO_FILES_FOR_FORMAT = "Format describes the image files, and this run writes none."
NO_FILES_FOR_CELLS = "The raw per-cell CSV is a file beside the image files, and this run writes none."
NO_SMFISH = "This channel has no smFISH spot count."
NO_FOLDER = "Nothing this run writes goes in a folder: the gallery's records stay with the dataset."

_PATHS = {"batch.out_dir": "out_dir", "batch.fmt": "fmt", "batch.profile": "profile", "batch.to_files": "to_files",
          "batch.to_deck": "to_deck", "batch.to_gallery": "to_gallery", "batch.cell_rows": "cell_rows"}


class PanelStore:
    """The panel seen as a store: its Output state as paths, and what the commands do to it."""

    def __init__(self, panel) -> None:
        self.panel = panel

    @property
    def out(self):
        return self.panel._out

    def has_groups(self) -> bool:
        return bool(self.panel._groups)

    # ── paths ───────────────────────────────────────────────────────────────
    def read(self, path: str) -> Any | None:
        if path.startswith("pick."):
            _, attr, field = path.split(".")
            return getattr(self.panel._picks[attr], field)
        if path.startswith("axes."):
            _, key, name = path.split(".")
            return getattr(self.panel._axes_fields(key), name)
        if path == "fc.control":
            return self.panel._fc_control_value()
        if path == "fc.baseline_t0":
            return bool(self.panel._fc_vs_t0_on)
        field = _PATHS.get(path)
        if field is None:
            raise KeyError(path)
        return getattr(self.out, field)

    def write(self, path: str, value) -> None:
        if path.startswith("pick."):
            _, attr, field = path.split(".")
            self.panel._set_pick(attr, field, str(value or ""))
            return
        if path.startswith("axes."):
            _, key, name = path.split(".")
            setattr(self.panel._axes_fields(key), name, value if name in ("included", "scale") else str(value or ""))
            return
        if path == "fc.control":
            self.panel._set_fc_control(value)
            return
        if path == "fc.baseline_t0":
            self.panel._fc_vs_t0_on = bool(value)
            return
        field = _PATHS.get(path)
        if field is None:
            raise KeyError(path)
        if field == "profile":
            self.panel._on_export_profile_selected(str(value))     # sets the preset, and the format it implies
        elif field in ("out_dir", "fmt"):
            setattr(self.out, field, str(value or ""))
        else:
            setattr(self.out, field, bool(value))

    # ── what a destination makes unnecessary ────────────────────────────────
    def writes_files(self) -> bool:
        return bool(self.out.to_files)

    def writes_to_a_folder(self) -> bool:
        return bool(self.out.to_files or self.out.to_deck)


def _locked(s: PanelStore) -> str | None:
    return RUNNING if s.out.running else None


def _cell_rows_disabled(s: PanelStore) -> str | None:
    if s.out.running:
        return RUNNING
    return None if s.writes_files() else NO_FILES_FOR_CELLS


def _fmt_disabled(s: PanelStore) -> str | None:
    return None if s.writes_files() else NO_FILES_FOR_FORMAT


def _folder_disabled(s: PanelStore) -> str | None:
    return None if s.writes_to_a_folder() else NO_FOLDER


def _profile_options(s: PanelStore) -> list[Option]:
    return [Option(name, name) for name in s.panel._export_profile_names()]


_SPECS_COMMANDS: tuple[ControlSpec, ...] = (
    ControlSpec(id="sync", kind=k.ACTION, label="Sync from app", place=k.card("Title"), button=k.QUIET,
                on_press=lambda s: s.panel._sync_from_app(),
                tooltip="Replace the export groups with the app's replicate sets."),
    ControlSpec(id="clear_all", kind=k.ACTION, label="Clear all", place=k.card("Groups"), button=k.QUIET,
                on_press=lambda s: s.panel._grp_clear_all(),
                disabled=lambda s: None if s.has_groups() else NO_GROUPS),
    ControlSpec(id="add_group", kind=k.ACTION, label="Add group", place=k.card("Groups"), button=k.DEFAULT,
                on_press=lambda s: s.panel._grp_add()),
)

_SPECS_OUTPUT: tuple[ControlSpec, ...] = (
    ControlSpec(id="to_files", kind=k.CHECKBOX, label="Image files", place=k.card("Output", "write_to"),
                bind="batch.to_files", disabled=_locked, registry="_to_files_cb",
                tooltip="One figure per export group in the folder below, in the chosen "
                        "format, with the summary CSV of its plotted numbers beside it.\n"
                        "Untick for a run that produces only a deck or only gallery "
                        "records — no images, and no CSVs."),
    ControlSpec(id="to_deck", kind=k.CHECKBOX, label="PowerPoint deck", place=k.card("Output", "write_to"),
                bind="batch.to_deck", disabled=_locked, registry="_to_deck_cb",
                tooltip="One deck in the folder below — a slide per group, each "
                        "figure as editable PowerPoint shapes rather than a "
                        "picture.\n"
                        "Named per mode (batch_export_line.pptx and so on), not per "
                        "run, so a later run into the same folder replaces it.\n"
                        "A figure whose vector capture fails is placed as a picture "
                        "and the slide says so."),
    ControlSpec(id="to_gallery", kind=k.CHECKBOX, label="Saved Plots gallery", place=k.card("Output", "write_to"),
                bind="batch.to_gallery", disabled=_locked, registry="_to_gallery_cb",
                tooltip="File each exported figure in the Saved Plots gallery, with "
                        "the export group's own settings, so it can be restored, "
                        "reordered and included in the gallery's PDF report.\n"
                        "A record, not a file: it stays with the dataset rather than "
                        "with the output folder, so a gallery-only run writes nothing "
                        "to disk at all.\n"
                        "Records are added only if the whole run succeeds."),
    ControlSpec(id="out_dir", kind=k.TEXT, label="Folder", place=k.card("Output", "folder"), bind="batch.out_dir",
                disabled=_folder_disabled, registry="_out_dir_edit"),
    ControlSpec(id="out_dir_browse", kind=k.ACTION, label="Browse…", place=k.card("Output", "folder"),
                button=k.DEFAULT, on_press=lambda s: s.panel._browse_out_dir(), disabled=_folder_disabled,
                registry="_out_dir_browse_btn"),
    ControlSpec(id="fmt", kind=k.CHOICE, label="Format", place=k.card("Output"), bind="batch.fmt",
                options=tuple(Option(f, f) for f in FORMATS), disabled=_fmt_disabled, registry="_fmt_cb"),
    ControlSpec(id="profile", kind=k.CHOICE, label="Style preset", place=k.card("Output"), bind="batch.profile",
                options=_profile_options, registry="_profile_combo"),
    ControlSpec(id="cell_rows", kind=k.CHECKBOX, label="Raw per-cell CSV", place=k.card("Output"),
                bind="batch.cell_rows", disabled=_cell_rows_disabled, registry="_cell_rows_cb",
                tooltip="Beside each group's figure, write every cell row the figure was "
                        "computed from — the same file the plot tabs' “Save cell data…” "
                        "produces, with its scope block and marker columns.\n"
                        "Large: one row per cell per well, not one per group."),
)

def _channel_options(s: PanelStore) -> list[Option]:
    return [Option(name, name) for name in s.panel._all_export_channels()]


def _property_options(attr: str):
    def options(s: PanelStore) -> list[Option]:
        return [Option(label, label, enabled, "" if enabled else NO_SMFISH)
                for label, enabled in s.panel._property_items(attr)]
    return options


def _control_options(s: PanelStore) -> list[Option]:
    panel = s.panel
    options = [Option(None, panel._FC_NO_CONTROL_LABEL)]
    if panel._fc_per_sample_in_force():
        options.append(Option(panel._FC_PER_SAMPLE, panel._FC_PER_SAMPLE_LABEL))
    return options + [Option(ref, text) for text, ref in panel._fc_control_entries()]


#: The Fold change row of the line, bar and scatter modes (Response normalises inside its collector and has none).
FOLD_CHANGE_SPECS: tuple[ControlSpec, ControlSpec] = (
    ControlSpec(id="fc_control", kind=k.CHOICE, label="Control", place=k.card("Plot"), bind="fc.control",
                options=_control_options, registry="_fc_ctrl_combo",
                tooltip="Divide each bar / curve by the picked well or replicate set's mean at the same timepoint. "
                        "No control turns this axis off. \"Per-sample\" means the panel inherited a different control "
                        "per member from the plot tab; picking any single entry here replaces that mapping for this "
                        "export."),
    ControlSpec(id="fc_baseline", kind=k.CHOICE, label="Baseline", place=k.card("Plot"), bind="fc.baseline_t0",
                options=(Option(False, "No baseline"), Option(True, "t0 (first timepoint)")),
                registry="_fc_baseline_combo",
                tooltip="Divide each bar / curve by its own value at the reference timepoint. "
                        "No baseline turns this axis off."),
)


NOT_DRAWN = "This panel is unticked, so it is not drawn."
_LIMIT_TIP = "Leave blank to autoscale this bound."
_SCALE_TIP = ("Auto leaves the scale to the figure — which for a dose axis means the one it derives from the doses, "
              "and elsewhere the app-wide Export Style setting.")


def axes_row_specs(key: str, *, label: str, ticked: bool, scale_labels: tuple[str, ...] | None,
                   limit_width: int) -> list[ControlSpec]:
    """One row of the Axes block: (a tick for a panel,) min, max and (where the mode offers it) a scale.

    *key* is ``x`` or a panel's key; the controls are bound to ``axes.<key>.<field>`` and registered as
    ``_axes_<key>_<field>``. A panel's three fields are greyed, saying why, while the panel is unticked."""
    group = f"axes_{key}"
    place = k.card("Axes", group)

    def off(store: PanelStore) -> str | None:
        return None if key == "x" or store.panel._axes_fields(key).included else NOT_DRAWN

    specs = []
    if ticked:
        specs.append(ControlSpec(
            id=f"axes_{key}_included", kind=k.CHECKBOX, label=label, place=place, bind=f"axes.{key}.included",
            registry=f"_axes_{key}_included",
            tooltip=f"Draw the {label} panel, and set its y range.\nUnticked, the figure comes out with one fewer row "
                    "rather than with an empty frame where it was."))
    for field_, name in (("low", "min"), ("high", "max")):
        specs.append(ControlSpec(
            id=f"axes_{key}_{field_}", kind=k.TEXT, label=f"{label} {name}", place=place,
            bind=f"axes.{key}.{field_}", placeholder=name, max_width=limit_width, disabled=off,
            tooltip=_LIMIT_TIP, registry=f"_axes_{key}_{field_}",
            label_hidden="a field in the Axes table, named by its column heading and its placeholder"))
    if scale_labels:
        specs.append(ControlSpec(
            id=f"axes_{key}_scale", kind=k.CHOICE, label=f"{label} scale", place=place, bind=f"axes.{key}.scale",
            options=tuple(Option(i, text) for i, text in enumerate(scale_labels)), disabled=off, tooltip=_SCALE_TIP,
            registry=f"_axes_{key}_scale",
            label_hidden="a column of the Axes table, named by its heading"))
    return specs


def channel_specs(attr: str) -> tuple[ControlSpec, ControlSpec]:
    """The Channel and Property rows of a Plot form, for the pair kept under *attr* (``_line_channel_cb``, ...).

    The widgets are registered under *attr* and ``<attr>_metric``, the names the panel has always given them."""
    return (
        ControlSpec(id=attr, kind=k.CHOICE, label="Channel", place=k.card("Plot"), bind=f"pick.{attr}.channel",
                    options=_channel_options, registry=attr),
        ControlSpec(id=f"{attr}_metric", kind=k.CHOICE, label="Property", place=k.card("Plot"),
                    bind=f"pick.{attr}.metric", options=_property_options(attr), registry=f"{attr}_metric"),
    )


SPECS: tuple[ControlSpec, ...] = _SPECS_COMMANDS + _SPECS_OUTPUT
