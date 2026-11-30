"""The Image Table's style page as specs (``ui.controls``): the grouped table's spacing gaps and label font sizes, the
scale bar, the burned-in cell labels, and the export options — each a row of the page the **Appearance** button opens,
applied live as it is changed.

What each control is is written here once; ``tab_view._build_style_panel`` renders the specs into the page and one
:class:`ui.controls.binding.Binder` keeps them on ``ImageTableState`` (and on its ``export_opts``, which every export
reads). :class:`ImageTableStore` is the only place that knows how a path maps onto either, and a write goes through
the controller's own setters, which clamp the value and re-render a table that exists.

Not specs: the builder shelf (a drag-and-drop authoring surface), the action strip (Generate, the Table, Crop view and
Share menus, the zoom buttons), and the ON threshold (a channel pick and a stepper shared with every page's quick edit). The Cell page is specs too
(``_cell_controls``: which cell is a small state of its own, the values are the grid's).
"""

from __future__ import annotations

from typing import Any

from review.features.image_browser.image_table import export as export_mod
from review.features.image_browser.image_table.controller import image_table_set_display, image_table_set_spacing
from ui.controls import spec as k
from ui.controls.spec import ControlSpec, Option

#: The spacing gaps and label font sizes (``image_table_set_spacing``), px.
SPACING_KEYS = ("cell_gap", "row_group_gap", "col_group_gap", "label_font_pt", "group_font_pt")

CELLS = (("All cells", "all"), ("Top-left", "tl"), ("Top-right", "tr"), ("Bottom-left", "bl"), ("Bottom-right", "br"))
CORNERS = (("Top-left", "tl"), ("Top-right", "tr"), ("Bottom-left", "bl"), ("Bottom-right", "br"))
COLORS = (("White", "white"), ("Black", "black"), ("Yellow", "yellow"), ("Cyan", "cyan"), ("Magenta", "magenta"))
BAR_COLORS = (("Auto (contrast)", "auto"),) + COLORS

#: Section titles of the page, in order (the host draws each as a caption).
SECTIONS = ("Spacing (px)", "Label font (px)", "Scale bar", "Cell labels", "Export")

#: ``export_opts`` keys and the type each is read back as.
_EXPORT_CAST = {"pad_inches": float, "cell_pad": float, "title_fontsize": int, "dpi": int,
                "show_titles": bool, "transparent_bg": bool}


class ImageTableStore:
    """The Image Table style page's state as paths: ``image_table.<field>`` and ``image_table.export.<key>``."""

    def __init__(self, ctx) -> None:
        self.ctx = ctx

    def read(self, path: str) -> Any | None:
        its = self.ctx.state.image_table
        if path == "image_table.export.gallery_quality":
            return export_mod._export_opts(self.ctx).get("gallery_quality", export_mod.DEFAULT_GALLERY_QUALITY)
        if path.startswith("image_table.export."):
            key = path.rsplit(".", 1)[1]
            if key not in _EXPORT_CAST:
                raise KeyError(path)
            return export_mod._export_opts(self.ctx).get(key)
        if path.startswith("image_table."):
            return getattr(its, path.split(".", 1)[1])
        raise KeyError(path)

    def write(self, path: str, value) -> None:
        if path == "image_table.export.gallery_quality":
            export_mod.set_gallery_quality(self.ctx, value)
        elif path.startswith("image_table.export."):
            key = path.rsplit(".", 1)[1]
            export_mod._export_opts(self.ctx)[key] = _EXPORT_CAST[key](value)
        else:
            key = path.split(".", 1)[1]
            (image_table_set_spacing if key in SPACING_KEYS else image_table_set_display)(self.ctx, key, value)


def _pick(id_, label, section, key, choices, tip):
    return ControlSpec(id=id_, kind=k.CHOICE, label=label, place=k.appearance(section), bind=f"image_table.{key}",
                       options=tuple(Option(value, text) for text, value in choices), tooltip=tip)


def _number(id_, label, section, key, lo, hi, tip, *, step=1, decimals=0):
    return ControlSpec(id=id_, kind=k.NUMBER, label=label, place=k.appearance(section), bind=f"image_table.{key}",
                       minimum=lo, maximum=hi, step=step, decimals=decimals, tooltip=tip)


def _switch(id_, label, section, key, tip):
    return ControlSpec(id=id_, kind=k.SWITCH, label=label, place=k.appearance(section), bind=f"image_table.{key}",
                       tooltip=tip)


_SPACING, _FONT, _BAR, _LABELS, _EXPORT = SECTIONS

SPECS: tuple[ControlSpec, ...] = (
    _number("cell_gap", "Cell gap", _SPACING, "cell_gap", 0, 200, "Gap between adjacent images within a group."),
    _number("row_group_gap", "Row-group gap", _SPACING, "row_group_gap", 0, 400,
            "Vertical gap between row facet groups. Only applies when the Rows axis "
            "nests a root + channels (≥2 dimensions)."),
    _number("col_group_gap", "Col-group gap", _SPACING, "col_group_gap", 0, 400,
            "Horizontal gap between column facet groups. Only applies when the "
            "Columns axis nests a root + channels (≥2 dimensions)."),
    _number("label_font_pt", "Axis labels", _FONT, "label_font_pt", 6, 48,
            "Font size of the row / column axis value labels."),
    _number("group_font_pt", "Group labels", _FONT, "group_font_pt", 6, 48,
            "Font size of the facet-group band labels (nested axes only)."),

    _switch("scale_bar_show", "Show scale bar", _BAR, "scale_bar_show",
            "Burn a scale bar into the rendered images (on by default). Enter the "
            "Pixel µm/px below to make it appear; untick to hide it without clearing "
            "the values."),
    _number("pixel_size_um", "Pixel µm/px", _BAR, "pixel_size_um", 0.0, 100.0,
            "Physical size of one pixel in microns — the one value the pipeline "
            "can't supply. Set it to your objective's value; the bar appears once "
            "it's > 0. 0 = no bar.", step=0.05, decimals=3),
    _number("scale_bar_um", "Bar length µm", _BAR, "scale_bar_um", 0.0, 5000.0,
            "Scale-bar length in microns. Bar pixels = length ÷ pixel size. 0 = no bar.", step=1.0, decimals=1),
    _number("scale_bar_thickness_px", "Bar thickness px", _BAR, "scale_bar_thickness_px", 1, 40,
            "Bar thickness (px, relative to a 240 px cell). Increase it if the bar "
            "is too thin to see once cells are downscaled."),
    _switch("scale_bar_label", "Label the bar", _BAR, "scale_bar_label",
            "Write the bar's length (e.g. 50 µm) beside it, in the bar's color."),
    _pick("scale_bar_cells", "Show on", _BAR, "scale_bar_cells", CELLS,
          "Which cell(s) show the scale bar: every cell, or one grid corner."),
    _pick("scale_bar_img_corner", "Position", _BAR, "scale_bar_img_corner", CORNERS,
          "Where in the image the bar sits."),
    _pick("scale_bar_color", "Color", _BAR, "scale_bar_color", BAR_COLORS,
          "Scale-bar color. 'Auto' picks black or white per cell for contrast "
          "(so a white bar isn't lost on a light 'Greys' background)."),

    _pick("label_mode", "Mode", _LABELS, "label_mode", (("None", "none"), ("Identity", "identity")),
          "Burn a well · channel · timepoint label into the image."),
    _pick("label_cells", "Show on", _LABELS, "label_cells", CELLS,
          "Which cell(s) show the label: every cell, or one grid corner."),
    _pick("label_img_corner", "Position", _LABELS, "label_img_corner", CORNERS,
          "Where in the image the label sits."),
    _number("label_font_px", "Font (px)", _LABELS, "label_font_px", 6, 48,
            "Label font size (relative to a 240 px cell, so live and export match)."),
    _pick("label_color", "Color", _LABELS, "label_color", COLORS, "Label text color."),
    _switch("label_bg", "Background box", _LABELS, "label_bg",
            "Draw a translucent dark box behind the label for legibility."),

    # What the "Export settings…" dialog and the Saved Plots quality submenu held: rows of this page, applied as
    # they are changed. Each writes its key of ``export_opts``, which every export reads.
    ControlSpec(id="gallery_quality", kind=k.CHOICE, label="Saved Plots quality", place=k.appearance(_EXPORT),
                bind="image_table.export.gallery_quality",
                options=tuple(Option(key, f"{export_mod.GALLERY_QUALITY_LABELS[key]} — {px[1]}px")
                              for key, px in export_mod.GALLERY_QUALITY_PRESETS.items()),
                tooltip="Resolution → speed trade-off for “Save to Saved Plots” only "
                        "(Save figure / Copy figure as PNG / as SVG always render full resolution).",
                registry="_image_table_export_quality"),
    ControlSpec(id="pad_inches", kind=k.NUMBER, label="Outer margin (in)", place=k.appearance(_EXPORT),
                bind="image_table.export.pad_inches", minimum=0.0, maximum=4.0, step=0.05, decimals=2,
                tooltip="Outer margin around the saved figure.", registry="_image_table_export_pad"),
    ControlSpec(id="cell_pad", kind=k.NUMBER, label="Cell gap", place=k.appearance(_EXPORT),
                bind="image_table.export.cell_pad", minimum=0.0, maximum=4.0, step=0.05, decimals=2,
                tooltip="Gap between adjacent cells and label strips, as a fraction of the font size.",
                registry="_image_table_export_cell_pad"),
    ControlSpec(id="show_titles", kind=k.SWITCH, label="Show titles", place=k.appearance(_EXPORT),
                bind="image_table.export.show_titles",
                tooltip="Repeat the well/channel/timepoint label above every image. The exported "
                        "figure already carries the grid's row and column axis labels, so this is "
                        "off unless you want the per-cell titles as well.",
                registry="_image_table_export_titles"),
    ControlSpec(id="title_fontsize", kind=k.NUMBER, label="Title font size", place=k.appearance(_EXPORT),
                bind="image_table.export.title_fontsize", minimum=4, maximum=24,
                tooltip="Font size of the per-image titles.", registry="_image_table_export_title_size"),
    ControlSpec(id="dpi", kind=k.NUMBER, label="PNG DPI", place=k.appearance(_EXPORT),
                bind="image_table.export.dpi", minimum=72, maximum=1200, step=25,
                tooltip="Raster DPI used for PNG output.", registry="_image_table_export_dpi"),
    ControlSpec(id="transparent_bg", kind=k.SWITCH, label="Transparent background", place=k.appearance(_EXPORT),
                bind="image_table.export.transparent_bg",
                tooltip="Save with a transparent background. Off for an opaque white one.",
                registry="_image_table_export_transparent"),
)
