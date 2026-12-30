"""The tools that show images and cells, keep lists of cells, try a segmentation and say what needs a look."""

from __future__ import annotations

import asyncio
from typing import Annotated, Literal

from mcp.server.mcpserver import Context
from mcp.types import CallToolResult
from pydantic import Field

from agent import protocol
from agent.mcp_server.schemas import (
    Answer,
    CellAddress,
    CellChannel,
    CellRange,
    ChangedCellList,
    Channel,
    First,
    GridBands,
    GridBlend,
    GridChannels,
    GridColumns,
    GridCrop,
    GridFields,
    GridPlate,
    GridProjection,
    GridRows,
    GridTimes,
    GridWells,
    Hours,
    NanowellAddress,
    NanowellRules,
    Panel,
    PictureAnswer,
    Plane,
    Projection,
    Rules,
    SavedWindow,
    SettingValue,
    TrackAddress,
    TryAnswer,
)
from agent.mcp_server.tools import kit as kit_module
from agent.mcp_server.tools.kit import ADDS_TO_SAVED, CHANGES_SAVED, Kit, said, with_its_pictures
from agent.protocol import NanowellProblem


#: How long a try waits for StarDist before it answers that it is still going. What comes before and after takes time too.
TRY_WAIT_S = 45.0
#: The states of a job that has not ended (``agent.jobs.LIVE``, whose module does not run in this Python).
GOING = ("waiting", "starting", "running", "stopping")


def add(kit: Kit) -> None:
    ask, tool, picture = kit.ask, kit.tool, kit.picture

    @tool
    async def field_image(
        well: Annotated[str, Field(description="A well id.")],
        fov: Annotated[str, Field(description="The field of view within the well.")],
        timepoint_h: Hours,
        channel: Channel,
        outlines: Annotated[bool, Field(description="Draw the outline of each cell that was measured.")] = protocol.FieldImage.outlines,
        max_px: Annotated[int, Field(description="The longest side of the picture, in pixels, from 100 to 2000.")] = protocol.FieldImage.max_px,
        stage: Annotated[Literal["corrected", "raw"], Field(
            description='"corrected": the image the run measured, its background removed. "raw": the camera\'s own.')] = protocol.FieldImage.stage,
        window_low: Annotated[float | None, Field(
            description="The value drawn black, in the image's units. Left out: the image's lowest.")] = None,
        window_high: Annotated[float | None, Field(
            description="The value drawn white. Left out: the image's highest, which a few bright pixels can set far "
                        "too high for the rest to show.")] = None,
        plane: Annotated[int | None, Field(
            description="One plane of a Z stack, from 1. Left out: the image as measured.")] = None,
        projection: Annotated[Literal["max", "mean"] | None, Field(
            description="Max or mean of a Z stack's planes, instead of one plane.")] = None,
    ) -> Annotated[CallToolResult, PictureAnswer]:
        """Show one microscope field in one channel, with the outlines of the cells All-Well measured.

        Use it to check whether cells were found correctly, or what an unusual value looks like. Counted cells are
        outlined in red, cells the dataset's own gates and filters leave out in turquoise (each listed with why),
        outlines with no row in the table in yellow. "drawn" states the source file, brightness window, scale and cell
        counts; its notes say when another window would show more. On a nanowell plate "nanowells_shown" names the
        nanowells in the field. Brightness is set for display: compare intensities with draw_plot or compare_groups, not
        by eye.
        """
        return await picture("field_image", well=well, fov=fov, timepoint_h=timepoint_h, channel=channel,
                             outlines=outlines, max_px=max_px, stage=stage, window_low=window_low, window_high=window_high,
                             plane=plane, projection=projection)

    @tool
    async def smfish_image(
        well: Annotated[str, Field(description="A well id.")],
        fov: Annotated[str | None, Field(description="The field within the well. Left out: the first with saved smFISH images.")] = None,
        timepoint_h: Annotated[float | None, Field(description="A timepoint in hours. Left out: the first.")] = None,
        channel: Annotated[str | None, Field(description="An smFISH channel. Left out: the one with a saved threshold.")] = None,
        threshold: Annotated[float | None, Field(
            description="What counts as a spot, in the filtered image's units. Left out: the page's; the answer says "
                        "where it is from.")] = None,
        show: Annotated[Literal["image", "cdf"], Field(
            description='"image": the field. "cdf": the distribution of filtered values inside cells, for choosing a '
                        "threshold.")] = protocol.SmfishImage.show,
        overlays: Annotated[bool, Field(description="Draw cell outlines and a circle on each pixel above the threshold.")] = protocol.SmfishImage.overlays,
        window_low: Annotated[float | None, Field(description="The value drawn black. Left out: the image's lowest.")] = None,
        window_high: Annotated[float | None, Field(description="The value drawn white. Left out: the image's highest.")] = None,
        plane: Annotated[int | None, Field(
            description="One plane of a Z stack, from 1, of the raw image: no spots are counted on it.")] = None,
        projection: Annotated[Literal["max", "mean"] | None, Field(description="The same, for the maximum or mean of the planes.")] = None,
        crop: Annotated[list[int] | None, Field(
            description="[left, top, right, bottom] in image pixels, to look closer. Counts stay the whole field's.")] = None,
        dpi: Annotated[int, Field(description="Resolution of the picture; the figure is 6 by 5 inches.")] = protocol.SmfishImage.dpi,
    ) -> Annotated[CallToolResult, PictureAnswer]:
        """Show one field of the smFISH page: the filtered image with its spots marked, and how many each cell has.

        "drawn" gives the threshold in force and its source, the spots of the field and of each cell, and what a count
        is: on a single plane, pixels above the threshold, not separate spots. Try thresholds on several fields before
        save_spot_counts writes one for every well. Only for a dataset whose run had smFISH channels.
        """
        return await picture("smfish_image", well=well, fov=fov, timepoint_h=timepoint_h, channel=channel, threshold=threshold,
                             show=show, overlays=overlays, window_low=window_low, window_high=window_high, plane=plane,
                             projection=projection, crop=crop, dpi=dpi)

    @tool
    async def volume_image(
        well: Annotated[str, Field(description="A well id.")],
        fov: Annotated[str, Field(description="The field of view within the well.")],
        timepoint_h: Hours,
        channel: Channel,
        show: Annotated[Literal["image", "masks", "both"], Field(
            description="The image as a maximum projection from this side, the cells' surfaces, or both.")] = protocol.VolumeImage.show,
        stretch: Annotated[Literal[1, 2, 4, 8], Field(description="Stretch the depth of a thin stack. 1 is true scale.")] = protocol.VolumeImage.stretch,
        azimuth: Annotated[float, Field(description="Degrees the view is turned around the depth axis, from -180 to 180.")] = int(protocol.VolumeImage.azimuth),
        elevation: Annotated[float, Field(description="Degrees above the field, from -90 to 90. 90 looks straight down on it.")] = int(protocol.VolumeImage.elevation),
        window_low: Annotated[float | None, Field(
            description="The value drawn black. With window_high. Left out: the person's saved range for the channel,"
                        " else the stack's.")] = None,
        window_high: Annotated[float | None, Field(description="The value drawn white.")] = None,
    ) -> Annotated[CallToolResult, PictureAnswer]:
        """Show one field's Z stack in 3-D from an angle, a still of All-Well's 3-D view. Only for a dataset of Z stacks.

        It needs OpenGL on the computer All-Well runs on; where there is none the answer says so, and field_image shows
        single planes. "drawn" gives the planes, the scale and the cells drawn and left out. The picture is not a
        measurement.
        """
        return await picture("volume_image", well=well, fov=fov, timepoint_h=timepoint_h, channel=channel, show=show,
                             stretch=stretch, azimuth=azimuth, elevation=elevation, window_low=window_low,
                             window_high=window_high)

    @tool
    async def image_grid(
        wells: GridWells = [], channels: GridChannels = [], timepoints_h: GridTimes = [], fovs: GridFields = [],
        rows: GridRows = [], columns: GridColumns = [], columns_per_band: GridBands = None, overlay: GridBlend = None,
        plate: GridPlate = None, crop: GridCrop = None, plane: Plane = None, projection: GridProjection = None,
        max_px: Annotated[int, Field(description="The longest side of the picture, in pixels, from 100 to 2000.")] = protocol.ImageGrid.max_px,
        settings: Annotated[dict[str, SettingValue], Field(
            description='How labels, spacing and scale bars look, by the names list_settings("Image Table") gives.')] = {},
    ) -> Annotated[CallToolResult, PictureAnswer]:
        """Show many images side by side as one picture: wells against timepoints, fields or channels.

        It is the app's own Image Table. What you leave out is as saved with the dataset; "from_the_saved_page" says
        what was. "windows" says how bright each channel is drawn. Where a low or high is null, each image has its own
        and brightness cannot be compared: to compare, give both ends, between "images_lowest" and "images_highest".
        "rows", "columns" and "in_every_cell" say what each image is of. Tell the person about every image in
        "cells_without_an_image" and "cells_showing_less", with the reason. A grid that is too large is refused, never
        cut. Take numbers from draw_plot or compare_groups, not from the picture. For one field with the reasons cells
        were left out use field_image; for single nanowells use nanowell_view.
        """
        return await picture("image_grid", wells=wells, channels=[c.model_dump() for c in channels], timepoints_h=timepoints_h,
                             fovs=fovs, rows=rows, columns=columns, columns_per_band=columns_per_band, overlay=overlay,
                             plate=plate, crop=crop, plane=plane, projection=projection, max_px=max_px, settings=settings)

    async def image_movie(
        destination: Annotated[str, Field(description="Absolute path of the file to write, in an existing folder that holds no raw "
                                        "images. Its ending is its kind: .mp4, .avi, .gif, or .tif for ImageJ.")],
        wells: GridWells = [], channels: GridChannels = [], timepoints_h: GridTimes = [], fovs: GridFields = [],
        rows: GridRows = [], columns: GridColumns = [], columns_per_band: GridBands = None, overlay: GridBlend = None,
        plate: GridPlate = None, crop: GridCrop = None, plane: Plane = None, projection: GridProjection = None,
        settings: Annotated[dict[str, SettingValue], Field(
            description='Frames per second, image size, labels and scale bar, by the names list_settings("Image Table movie") '
                        'gives, for example {"image_table_movie_fps": 8, "label_mode": "identity"}.')] = {},
    ) -> Annotated[CallToolResult, Answer]:
        """Write a movie of one well, or of several side by side, over time: one frame for each timepoint.

        Settle the channel, crop and brightness with image_grid first. What you leave out is as in the saved Image
        Table. Give window_low and window_high: without them each frame is stretched on its own, so a change in
        brightness over time cannot be seen. Frames name no well or channel unless the setting label_mode is "identity",
        so give that for several. The answer says what each place shows and names every missing image, a gray box in the
        movie. A file that is there is never written over. Tell the person where the file is.
        """
        return said(await ask("image_movie", destination=destination, wells=wells, channels=[c.model_dump() for c in channels],
                              timepoints_h=timepoints_h, fovs=fovs, rows=rows, columns=columns,
                              columns_per_band=columns_per_band, overlay=overlay, plate=plate, crop=crop, plane=plane,
                              projection=projection, settings=settings))

    tool(image_movie, ADDS_TO_SAVED)

    @tool
    async def cell_images(
        channels: Annotated[list[CellChannel], Field(description="Channels to show, blended when several. Left out: all.")] = [],
        wells: Annotated[list[str], Field(description="Wells to look in. Left out: all.")] = [],
        timepoints_h: Annotated[list[float], Field(description="Timepoints to look at, in hours. Left out: all.")] = [],
        fovs: Annotated[list[str], Field(description="Fields to look in. Left out: all.")] = [],
        where: Annotated[list[CellRange], Field(description="Only cells whose values are in all these ranges.")] = [],
        sort_by: Annotated[str | None, Field(description='The property that orders the cells: a measured one, "Well", "Timepoint" or '
                                        '"FOV".')] = None,
        highest_first: Annotated[bool, Field(description="With sort_by: false for the lowest first.")] = protocol.CellImages.highest_first,
        counted_only: Annotated[bool, Field(description="Only cells that the dataset's own gates and quality filters keep in its "
                                        "results.")] = protocol.CellImages.counted_only,
        cells: Annotated[list[CellAddress], Field(description="These cells, instead of a search.")] = [],
        saved_list: Annotated[str | None, Field(description="The cells of this saved list (see cell_lists), instead of a search.")] = None,
        follow: Annotated[CellAddress | None, Field(description="This cell at every timepoint of its track, instead of a search. Needs "
                                        "tracked cells.")] = None,
        values: Annotated[list[str], Field(description="More properties to give of each cell.")] = [],
        count: Annotated[int | None, Field(description="How many cells to show, 1 to 100. Left out: 50, or as many as fit.")] = None,
        skip: Annotated[int, Field(description="How many to pass over first, to see the next ones.")] = protocol.CellImages.skip,
        outlines: Annotated[bool, Field(description="Draw each cell's own outline.")] = protocol.CellImages.outlines,
        tile_shows: Annotated[Literal["centre plane", "planes", "side view"], Field(
            description='For a dataset measured as whole volumes: the cell on its centre plane, on each of its planes, or cut '
                        'through its depth.')] = protocol.CellImages.tile_shows,
        max_px: Annotated[int, Field(description="The longest side of the picture, in pixels, from 300 to 2000.")] = protocol.CellImages.max_px,
    ) -> Annotated[CallToolResult, PictureAnswer]:
        """Show single cells cut out of their images side by side, each with its values: the brightest cells, or one over
        time.

        Search with wells, timepoints_h, where and sort_by (the highest "GFP Mean Intensity" first, say), or name cells,
        a saved list, or one cell to follow. Each cell in the answer has the number written over it in the picture, its
        address and values. "cells_found" says how many fit and "cells_not_shown" how many of them are not here. The
        brightest cells are extremes: never present them as typical of a well. "counted" is false for a cell that is in
        no result: say so, or ask for counted_only. Without a window each cell is stretched on its own, as in the app,
        so a dim one looks as bright as a bright one: compare values, or give every channel a window. Tell the person
        about every "why_no_picture" and "shows_less". "track" says when a followed cell is lost before the images end.
        Not for a nanowell plate.
        """
        return await picture("cell_images", channels=[c.model_dump() for c in channels], wells=wells, timepoints_h=timepoints_h,
                             fovs=fovs, where=[w.model_dump() for w in where], sort_by=sort_by, highest_first=highest_first,
                             counted_only=counted_only, cells=[c.model_dump() for c in cells], saved_list=saved_list,
                             follow=follow.model_dump() if follow else None, values=values, count=count, skip=skip,
                             outlines=outlines, tile_shows=tile_shows, max_px=max_px)

    @tool
    async def read_cells(
        wells: Annotated[list[str], Field(description="Only these wells. Empty: all.")] = [],
        timepoints_h: Annotated[list[float], Field(description="Only these timepoints, in hours. Empty: all.")] = [],
        fovs: Annotated[list[str], Field(description="Only these fields. Empty: all.")] = [],
        where: Annotated[list[CellRange], Field(description="Only cells whose values lie in all these ranges.")] = [],
        columns: Annotated[list[str], Field(description="Columns to give, by the table's name or the app's. Empty: area and each "
                                        "channel's mean, with the names of all columns.")] = [],
        sort_by: Annotated[str | None, Field(description="Order by this column. Left out: by well, as in the table.")] = None,
        highest_first: Annotated[bool, Field(description="With sort_by: false for the smallest first.")] = protocol.ReadCells.highest_first,
        counted_only: Annotated[bool, Field(description="Only cells that the gates and filters keep in the results.")] = protocol.ReadCells.counted_only,
        count: Annotated[int, Field(description="Rows to list, 1 to 200.")] = protocol.ReadCells.count,
        skip: Annotated[int, Field(description="Rows to pass over first.")] = protocol.ReadCells.skip,
    ) -> Annotated[CallToolResult, Answer]:
        """Read the measurement table itself, a row a cell, with any column in it, as the Review CSV page does.

        For questions no other tool answers: how many cells fit a condition, which ones, what an unusual column holds.
        "summary_of_all_matched" is of every row that matched, listed or not, with cells of different wells pooled: never compare
        groups with it, use compare_groups. "counted" says whether a cell is in the results. cell_images shows cells by these addresses.
        """
        return said(await ask("read_cells", wells=wells, timepoints_h=timepoints_h, fovs=fovs, where=[w.model_dump() for w in where],
                              columns=columns, sort_by=sort_by, highest_first=highest_first, counted_only=counted_only, count=count, skip=skip))

    @tool
    async def cell_lists(
        name: Annotated[str | None, Field(description="A list, to get its cells. Left out: which lists there are.")] = None,
        count: Annotated[int, Field(description="Cells to give, 1 to 1000.")] = protocol.ReadCellLists.count,
        skip: Annotated[int, Field(description="Cells to pass over first.")] = protocol.ReadCellLists.skip,
    ) -> Annotated[CallToolResult, Answer]:
        """The lists of cells saved with the open dataset (the app's Saved Cells page), or the cells of one of them.

        "in_force" says where a list is in use: one that is "excluded from analysis" is left out of every result.
        "left_out" says wells were segmented again since, so the list's cells there are no longer used. cell_images
        shows a list's cells with saved_list.
        """
        return said(await ask("cell_lists", name=name, count=count, skip=skip))

    async def save_cell_list(
        name: Annotated[str | None, Field(description="The list to change; a new name makes a new list.")] = None,
        add: Annotated[list[CellAddress], Field(description="Measured cells to put on it.")] = [],
        remove: Annotated[list[CellAddress], Field(description="Cells to take off it. A list left without cells is gone.")] = [],
        note: Annotated[str, Field(description="For a new list: what its cells are, for the person.")] = protocol.SaveCellList.note,
        restore: Annotated[ChangedCellList | None, Field(
            description="The \"before\" of an earlier answer, unchanged: undoes that change. With nothing else.")] = None,
    ) -> Annotated[CallToolResult, Answer]:
        """Put cells on a list saved with the open dataset, or take them off it. All of a request is saved, or none of it.

        This writes to the dataset, and the list shows on the app's Saved Cells page. Do it when the person asked for
        it. Keep "before": passed back as restore it undoes the change exactly, until the list is changed again.
        "changes_results" is true when the list is left out of every analysis, so that plots and tests change with it:
        tell the person.
        """
        return said(await ask("save_cell_list", name=name, add=[c.model_dump() for c in add], remove=[c.model_dump() for c in remove],
                              note=note, restore=restore.model_dump() if restore else None))

    tool(save_cell_list, CHANGES_SAVED)

    @tool
    async def try_segmentation(
        ctx: Context,
        well: Annotated[str | None, Field(description="A well id. Left out: the well All-Well's Playground page opens on.")] = None,
        fov: Annotated[str | None, Field(description="The field of view. Left out: the page's first.")] = None,
        timepoint_h: Annotated[float | None, Field(description="The timepoint in hours. Left out: the first.")] = None,
        channel: Annotated[str | None, Field(
            description="The channel to find cells in, usually the nuclear stain. Left out: the page's first, which need not be "
                        "that one, so name it.")] = None,
        image: Annotated[str | None, Field(
            description="Absolute path of one image file (such as a TIFF) never analysed, in place of well, fov, "
                        "timepoint_h and channel; no dataset need be open. A file inside a zip archive cannot be "
                        "opened.")] = None,
        method: Annotated[str, Field(
            description="Only stardist_nuclei. For Cellpose, plan a run on one well.")] = protocol.TrySegmentation.method,
        settings: Annotated[dict[str, SettingValue], Field(
            description='The page\'s settings, by the names list_settings("Playground") gives, for example {"seg_prob": 0.3, '
                        '"seg_nms": 0.2, "background": "robust_mesh", "radius": 50}. seg_prob: lower finds more and fainter '
                        "cells. seg_nms: lower keeps fewer overlapping ones. Left out: as the page opens, with the "
                        "background subtraction of a default run and the model's own thresholds.")] = {},
        max_px: Annotated[int, Field(description="The longest side of the picture, in pixels, from 100 to 2000.")] = protocol.TrySegmentation.max_px,
    ) -> Annotated[CallToolResult, TryAnswer]:
        """Segment one field with the settings given and show the outlines, before a run of hours. Writes nothing in the
        dataset.

        It is All-Well's Playground page: call it again with other settings to compare them. "drawn" gives the cells
        found, how many the size bounds leave, the spread of their diameters and areas (in µm where the pixel size is
        known), StarDist's seconds, and the_run_found, the cell count of the dataset's own run. "as_a_run" is the same
        settings for plan_run's settings, word for word; its notes say where a run would differ. Tell the person what
        was tried. The first try on a computer may download StarDist's model, as All-Well does. If StarDist takes longer
        than this call can wait, the answer has "going" and no picture: call again with the same arguments.
        """
        clock = asyncio.get_running_loop().time
        began = clock()
        params = {"well": well, "fov": fov, "timepoint_h": timepoint_h, "channel": channel, "image": image, "method": method,
                  "settings": settings, "max_px": max_px}
        answer = await ask("try_segmentation", **params)
        while going := answer.get("going"):
            status = await kit.job(going["job_id"])
            stage = (status.get("progress") or {}).get("stage")
            if status["state"] not in GOING:
                answer = await ask("try_segmentation", **params, job_id=going["job_id"])
            elif clock() - began >= TRY_WAIT_S:
                return said({"going": {"job_id": going["job_id"], "state": status["state"], "stage": stage},
                             "what_next": "StarDist is still at it, by itself. Call try_segmentation again with the same "
                                          "arguments for the picture. stop_job stops it."})
            else:
                await ctx.report_progress(clock() - began, TRY_WAIT_S, stage)
                await asyncio.sleep(kit_module.LOOK_EVERY_S)
        return with_its_pictures("try_segmentation", answer)

    @tool
    async def nanowell_image(
        nanowells: Annotated[list[NanowellAddress], Field(description="Up to 8 nanowells, as test_nanowells or field_image "
                                                                      "lists them.")],
        channel: Annotated[str, Field(description='"phase", or a fluorescence channel.')],
        timepoints_h: Annotated[list[float], Field(
            description="Timepoints in hours, in the order to show them. Empty: every timepoint, one strip a "
                        "nanowell.")] = [],
        marks: Annotated[bool, Field(description="Mark the rim and the nanowell's own cells.")] = protocol.NanowellImage.marks,
        panel_px: Annotated[int, Field(description="Widest a panel may be, in pixels, 120 to 600.")] = protocol.NanowellImage.panel_px,
        window_low: Annotated[float | None, Field(
            description="The value drawn black, in the image's units. Left out: the Display range saved on the page, else "
                        "the 1st percentile of all panels.")] = None,
        window_high: Annotated[float | None, Field(
            description="The value drawn white. Left out: the 99th percentile of all panels.")] = None,
        saved_window: SavedWindow = protocol.NanowellImage.saved_window,
        first_timepoint_h: First = None,
        rules: Rules = NanowellRules(),
        more_channels: Annotated[list[str], Field(description="More channels of the same nanowells, a row each.")] = [],
        plane: Plane = None,
        projection: Projection = None,
        values: Annotated[bool, Field(description="Write each nanowell's measurements under its panel.")] = protocol.NanowellImage.values,
        size_classes: Annotated[bool, Field(description="Color counted cells by size class, if the dataset has size classes.")] = protocol.NanowellImage.size_classes,
        columns: Annotated[int | None, Field(description="Panels in a row. Left out: as many as fit.")] = None,
    ) -> Annotated[CallToolResult, PictureAnswer]:
        """Show single nanowells by address, at one timepoint or through time, with the cells that were counted.

        Use it to check what a number stands for: whether a nanowell past the cutoff holds that many cells, or debris, a
        blurred rim or a neighbor's cells. Counted cells are red, cells the dataset's own gates and filters leave out
        turquoise, the rim blue. "drawn" gives each nanowell's starting cells and whether it passes the rules (it is
        shown either way), and at each timepoint its count, its tile (the fov field_image takes), whether it lies on a
        seam between tiles, whether its rim was in focus, and the scale. All panels share one brightness window, so they
        can be compared. Only for a nanowell dataset. For a whole field use field_image.
        """
        return await picture("nanowell_image", nanowells=[n.model_dump() for n in nanowells], channel=channel,
                             timepoints_h=timepoints_h, marks=marks, panel_px=panel_px, window_low=window_low,
                             window_high=window_high, first_timepoint_h=first_timepoint_h, rules=rules.model_dump(),
                             saved_window=saved_window, more_channels=more_channels, plane=plane, projection=projection,
                             values=values, size_classes=size_classes, columns=columns)

    @tool
    async def track_images(
        track: Annotated[TrackAddress, Field(description="The track, as list_tracks names it.")],
        channel: Annotated[str | None, Field(description="A channel, or the nuclear stain. Left out: the one All-Well's track viewer "
                                        "opens on.")] = None,
        timepoints_h: Annotated[list[float], Field(description="Timepoints in hours, up to 24. Empty: up to 12, evenly spaced from the "
                                        "track's first to its last.")] = [],
        stage: Annotated[Literal["corrected", "raw"], Field(
            description='"raw": the camera\'s own image. "corrected": its background removed.')] = protocol.TrackImages.stage,
        window_low: Annotated[float | None, Field(description="With window_high: the brightness range. Left out: one range for the whole "
                                        "track.")] = None,
        window_high: Annotated[float | None, Field(description="The value shown brightest.")] = None,
        plane: Plane = None,
        projection: Projection = None,
        panel_px: Annotated[int, Field(description="The side of each frame, 240 to 480.")] = protocol.TrackImages.panel_px,
    ) -> Annotated[CallToolResult, PictureAnswer]:
        """Show one tracked cell over time, as All-Well's track viewer does: the cell stays in the middle, outlined.

        Use it to check that a track follows one cell before anything is concluded from it, for example a very fast
        track or a cycle that is too short. "frames" says at each timepoint whether the cell is linked to the one before
        and after. Take intensities from list_tracks, not from the picture. Corrections to tracks are made in All-Well
        by the person. Only for a dataset whose cells were tracked, with its images.
        """
        return await picture("track_images", track=track.model_dump(), channel=channel, timepoints_h=timepoints_h, stage=stage,
                             window_low=window_low, window_high=window_high, plane=plane, projection=projection, panel_px=panel_px)

    @tool
    async def list_files(
        path: Annotated[str, Field(description="The absolute path of a folder, a .zip archive or one image file.")],
        pattern: Annotated[str | None, Field(description='Only names like this, for example "*.tif" or "A01*".')] = None,
    ) -> Annotated[CallToolResult, Answer]:
        """List what lies in a folder or archive, or say how large an image file is and what values it holds.

        Use it to find image files for edit_image. A dataset's raw images are in the .zip archives of its in folder. Needs no
        open dataset. Changes nothing.
        """
        return said(await ask("list_files", path=path, pattern=pattern))

    @tool
    async def edit_image(
        panels: Annotated[list[Panel], Field(description="1 to 6 images, shown beside each other in this order.")],
        columns: Annotated[int | None, Field(description="Panels in a row. Left out: up to 3.")] = None,
        max_px: Annotated[int, Field(description="About the longest side of the picture you get, 200 to 2000. A saved file is not held "
                                                 "to it.")] = protocol.EditImage.max_px,
    ) -> Annotated[CallToolResult, PictureAnswer]:
        """Open any image, raw or not, and crop, brighten, smooth, color, mark or label it, alone or beside others. Saves
        nothing.

        All-Well does what you ask on a copy of the real image. Never draw an imitation of an image yourself: a person
        would take it for their data. Look first, then ask again with a closer region or with marks. Two panels of the
        same region show a before and an after. For a nanowell array's central square, once you have chosen it, always
        two montage panels of one region, both marked: "before" with a mark at "the_runs_square", "after" with one at
        your nanowell's name or "anchor". Such a mark is a ring with an x in the middle. "drawn" says where each panel's
        region lies in its image and where each mark came to stand. save_image keeps the picture as a file. For measured
        cells' outlines use field_image. A file needs no open dataset.
        """
        return await picture("edit_image", panels=[p.model_dump() for p in panels], columns=columns, max_px=max_px)

    async def save_image(
        panels: Annotated[list[Panel], Field(description="The panels of the edit_image call whose picture is kept, unchanged.")],
        destination: Annotated[str, Field(
            description="The new file: an absolute path in an existing folder that holds no raw images. .png: the "
                        "picture at the images' own resolution. .tif: one panel's own values, cropped, for measuring "
                        "elsewhere.")],
        columns: Annotated[int | None, Field(description="As in that call.")] = None,
    ) -> Annotated[CallToolResult, Answer]:
        """Save what edit_image showed as a new file, when the person wants to keep it.

        No file is written over and the original images are never changed. A re-run replaces what a run took for a nanowell
        array's square, so offer to save a before-and-after picture before one. Tell the person where the file is.
        """
        return said(await ask("save_image", panels=[p.model_dump() for p in panels], destination=destination, columns=columns))

    tool(save_image, ADDS_TO_SAVED)

    @tool
    async def qc_triage(
        wells: Annotated[list[str], Field(description="Only these wells. Empty: every row, with those of the whole plate.")] = [],
    ) -> Annotated[CallToolResult, Answer]:
        """List every known problem of the open dataset, as the QC Triage page does: failed and missing fields, blurred
        fields, nanowell timepoints without addresses.

        Each row has its stage, well, field and timepoint, the problem in the app's words, and what the person decided
        about it. save_triage records a decision. For what is wrong with nanowell arrays and how to mend it use
        nanowell_problems.
        """
        return said(await ask("qc_triage", wells=wells))

    @tool
    async def run_record(
        parameters: Annotated[list[str], Field(description="Only these recorded parameters, in full. Empty: the summary and "
                                                           "every parameter short enough to list.")] = [],
    ) -> Annotated[CallToolResult, Answer]:
        """Read how the open dataset was analysed: the settings and facts its run recorded, as Home's Pipeline Info page
        shows them.

        "summary" has the page's sections: acquisition and Z handling, channels, segmentation, background and quality
        control, shape features, execution. "parameters" is the whole record. "not recorded" means the run did not write
        it, never that it was off. These are the settings of the analysis that was run, not of the next one: for those
        use list_run_settings. Nothing is changed.
        """
        return said(await ask("run_record", parameters=parameters))

    @tool
    async def nanowell_fiducials(
        wells: Annotated[list[str], Field(description="Only these wells. Empty: all.")] = [],
    ) -> Annotated[CallToolResult, Answer]:
        """List where the run found each nanowell array's central square, timepoint by timepoint, and how sure it was.

        For a question about what the run did. When you are about to look for a square yourself, do not read this first:
        it gives the run's choice away, and a wrong one would lead you to the same nanowell. Use nanowell_problems and
        nanowell_anchor_view for that. "from" is what the addresses were counted from, "evidence" whether the run's
        sources agreed, "class" the QC view's verdict. Positions are in micrometres in the well's image, scores as the
        run recorded them, "square_to_outline" in nanowells.
        """
        return said(await ask("nanowell_fiducials", wells=wells))

    @tool
    async def nanowell_problems(
        wells: Annotated[list[str], Field(description="Only these wells. Empty: all.")] = [],
        problems: Annotated[list[NanowellProblem], Field(description="Only these kinds. Empty: all.")] = [],
    ) -> Annotated[CallToolResult, Answer]:
        """List the timepoints of a nanowell plate whose addresses are missing or in doubt, as the Nanowells page's QC view
        does.

        Addresses count from the array's central nanowell, which is square. Where the run missed it or took another
        nanowell for it, the timepoint has no addresses or wrong ones, and nanowells cannot be followed over time. "is"
        says what is wrong and "do_this" what the app tells a person to do, in its own words. Where an_anchor_can_help
        is true, look with nanowell_anchor_view and mark the square with set_nanowell_anchor. "anchors" are those
        already set, and by whom. "wells_to_run_again" have anchors no run has used yet: plan_run with rerun_for_anchors
        puts them to use. "sources_disagree" is a timepoint with addresses whose square may be another nanowell.
        """
        return said(await ask("nanowell_problems", wells=wells, problems=problems))

    @tool
    async def nanowell_anchor_view(
        well: Annotated[str, Field(description="The well.")],
        timepoint_h: Annotated[float, Field(description="The timepoint in hours.")],
        across: Annotated[float | None, Field(description="How many nanowells wide the picture is, 2 to 24. Left out: 8.")] = None,
        center_on: Annotated[str | None, Field(description='Center on this name of an earlier picture, such as "n41".')] = None,
        center_x_um: Annotated[float | None, Field(description="Center on this point. Left out: the middle of the image.")] = None,
        center_y_um: Annotated[float | None, Field(description="The same, downwards.")] = None,
        names: Annotated[bool, Field(description="Write a neutral name under every place a nanowell can be, also where the run "
                                                 "detected none.")] = protocol.NanowellAnchorView.names,
        picture_from: Annotated[Literal["montage", "tiles"], Field(description='"montage": the image the run stitched. "tiles": the '
                                                                        "microscope's own images, sharper up close.")] = protocol.NanowellAnchorView.picture_from,
    ) -> Annotated[CallToolResult, PictureAnswer]:
        """Show a nanowell array's stitched image with nothing drawn on it, to find its central square by its shape.

        Look for the one nanowell with four straight sides; all others are round. It is near the middle of the stitched
        image, where the first picture is. Cells or debris can cover part of it, and dirt round a round nanowell is not
        a square: in a blurred picture the two look alike, so there look at the well's other timepoints too. If you see
        none, make the picture wider, then move it outwards step by step until "all_of_it_shown" or every side has been
        seen. Once you see the square, ask for the same picture with names, read the name under it, and check close up
        (center_on, across 3) that it is the right one. Then show the person a before and an after with edit_image, an x
        on the square in both. What the run took for the square is withheld here, because it may be wrong: do not look
        it up in nanowell_view first. When no square is clearly visible, set nothing and tell the person which well and
        timepoint.
        """
        return await picture("nanowell_anchor_view", well=well, timepoint_h=timepoint_h, across=across, center_on=center_on,
                             center_x_um=center_x_um, center_y_um=center_y_um, names=names, picture_from=picture_from)
