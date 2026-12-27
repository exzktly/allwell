"""The tools that plan and start work: conversions, changes of datasets and runs, their jobs, a saved connection's
test, folders and node on a host, and the sample datasets."""

from __future__ import annotations

import os
from typing import Annotated, Literal

from mcp.server.mcpserver import Context
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.mcpserver.resolve import Elicit, ElicitationResult, Resolve
from mcp.types import CallToolResult
from pydantic import Field

from agent.mcp_server.questions import (
    _QuestionsAsked,
    approval_question,
    change_lines,
    explain,
    node_question,
    run_lines,
    sample_question,
    storage_question,
)
from agent.mcp_server.schemas import (
    AddInPlace,
    AfterJob,
    AfterJobs,
    Analyse,
    Answer,
    Approval,
    ChangeApproval,
    Chosen,
    ConversionSettings,
    CutInPlace,
    DatasetFolder,
    Destination,
    FirstDataset,
    Folder,
    ForAnchors,
    JobId,
    KeepNode,
    NewDataset,
    NodeApproval,
    Replace,
    RunApproval,
    RunOn,
    RunSettings,
    SavedConnection,
    SecondDataset,
    Settings,
    Source,
    StorageApproval,
)
from agent.mcp_server.tools.kit import (
    DELETES_ON_A_HOST,
    DOWNLOADS,
    LONGEST_WAIT_S,
    READ_ONLY,
    STARTS_ON_A_HOST,
    STARTS_WRITING,
    STOPS_WORK,
    Kit,
    _JobsTold,
    _about,
    by_window_too,
    must_be_able_to_ask,
    must_be_approved,
    said,
)
from agent.protocol import Refused


def add(kit: Kit) -> None:
    ask, tool, within, within_the_allowed, allowed = kit.ask, kit.tool, kit.within, kit.within_the_allowed, kit.allowed

    # ── a conversion, a change of datasets and a run: planned, started once approved, and followed ──

    @tool
    async def list_conversion_settings(source: Source, settings: Settings = ConversionSettings()) -> Annotated[
            CallToolResult, Answer]:
        """List what can be set of a conversion of these files: each setting's value, choices and help. Writes nothing.

        One with "not_now" would change nothing for these files, for the reason it gives, and is refused if it is given.
        """
        return said(await ask("list_conversion_settings", source=source, settings=settings.model_dump()))

    @tool
    async def plan_conversion(source: Source, destination: Destination,
                              settings: Settings = ConversionSettings()) -> Annotated[CallToolResult, Answer]:
        """Work out what converting CZI, ND2 or OME-TIFF files, or a folder of loose TIFF images, into an All-Well dataset
        would do. Writes no dataset.

        The answer lists the wells, fields, channels, timepoints and Z planes found, what is left out, the settings in
        force, what is at the destination, what would be written and roughly how large, and every warning All-Well shows a
        person. If needs_an_answer is not empty, put each question to the person and call this again with the settings it
        names; do not answer for them, because a wrong answer can put images in the wrong wells. A question's suggested
        settings are All-Well's reading of the files: show them to the person, and send them only if they agree.
        Otherwise plan_id is what start_conversion takes. The first look at many files can take minutes.
        """
        return said(await ask("plan_conversion", source=source, destination=destination,
                              settings=settings.model_dump()))

    async def ask_the_person(ctx: Context, source: str, destination: str, plan_id: str,
                             settings: ConversionSettings) -> Elicit[Approval]:
        must_be_able_to_ask(ctx, "convert the files in All-Well themselves, on its Datasets pane")
        plan = await ask("start_conversion", source=source, destination=destination, plan_id=plan_id,
                         settings=settings.model_dump(), approved=False)
        return Elicit(approval_question(plan), Approval)

    async def start_conversion(
        source: Source, destination: Destination,
        plan_id: Annotated[str, Field(description="The plan_id of plan_conversion's answer to these same arguments.")],
        settings: Settings = ConversionSettings(), *, approval,
    ) -> Annotated[CallToolResult, Answer]:
        """Convert files into an All-Well dataset, as plan_conversion planned it. Writes files.

        The person is asked to approve it on their own screen, and sees the source, the destination, the wells, the size
        and what is already there. Only that answer counts: telling this tool that they agreed is not approval. It is
        refused if the files, the destination or the settings are no longer what was planned. The conversion runs by
        itself and continues if this connection ends: the answer carries a job_id for job_status. The source files
        are never changed.
        """
        must_be_approved(approval, "convert", "conversion")
        return said(await ask("start_conversion", source=source, destination=destination, plan_id=plan_id,
                              settings=settings.model_dump(), approved=True))

    # Set as an object: the SDK looks a written annotation up among the module's names, and the function that asks is
    # made here, with the worker it asks about.
    start_conversion.__annotations__["approval"] = Annotated[ElicitationResult[Approval], Resolve(by_window_too(ask_the_person))]
    tool(start_conversion, STARTS_WRITING)

    # ── a new dataset out of others, and repairs ──

    async def ask_of_change(method: str, **params) -> dict:
        """A question about work on datasets, once every folder it reads or writes is one this server may use. A plan_id says
        nothing of where, so the folders are the ones the answer names."""
        for job_id in params.get("after_jobs", ()):
            await job(job_id)
        try:
            for name in ("dataset1", "dataset2"):
                if name in params:
                    params[name] = (allowed.check_new if params["after_jobs"] else allowed.check)(params[name])
            if params.get("destination", "") is None:
                params.pop("destination")
            answer = await ask(method, **params)
            for folder in [*answer["folders"]["reads"], *answer["folders"]["writes"]]:
                allowed.check_new(folder)
        except Refused as exc:
            raise ToolError(explain(exc)) from exc
        return answer

    @tool
    async def plan_concatenate(
        dataset1: FirstDataset, dataset2: SecondDataset, destination: NewDataset = None,
        gap: Annotated[str | None, Field(description=(
            "The time from dataset 1's last timepoint to dataset 2's first, like 24h, 90m or 1d 6h. Leave it out unless the "
            "person said it."))] = None,
        in_place: AddInPlace = False, after_jobs: AfterJobs = [],
    ) -> Annotated[CallToolResult, Answer]:
        """Work out joining dataset 2 after dataset 1 in time: the same plate, imaged again later. Writes no dataset.

        Wells of the same name are one well followed further, so for two different plates use plan_merge_plates. Dataset 2's
        timepoints are renamed to follow dataset 1's; the answer gives each new name. If needs_an_answer is not empty, put
        the question to the person and call this again with the answer. Otherwise plan_id is what start_dataset_change
        takes. Tell the person about the differences and warnings. With in_place, dataset 2 has to be raw images only, and
        there is no undo once it has finished.
        """
        return said(await ask_of_change("plan_concatenate", dataset1=dataset1, dataset2=dataset2, destination=destination,
                                        gap=gap, in_place=in_place, after_jobs=after_jobs))

    @tool
    async def plan_subset(
        source: Annotated[str, Field(description="The absolute path of the dataset to copy from, the folder that holds in.")],
        destination: NewDataset = None, wells: Chosen = None, timepoints: Chosen = None, fovs: Chosen = None,
        channels: Annotated[list[str] | None, Field(description=(
            "The channels to keep. Only for a dataset that is not analysed. Left out: all."))] = None,
        z_plane_indices: Annotated[list[int] | None, Field(description=(
            "The Z planes to keep, counted from 0. Only for a dataset that is not analysed. Left out: all."))] = None,
        filename_schema: Annotated[str | None, Field(description=(
            "Only for a dataset that is not analysed, when the answer asks for it: what each part of a file name is, like "
            "experiment:channel:well:fov:timepoint."))] = None,
        filename_separator: Annotated[str | None, Field(description="With filename_schema: what parts them. Left out: _")] = None,
        in_place: CutInPlace = False, after_jobs: AfterJobs = [],
    ) -> Annotated[CallToolResult, Answer]:
        """Work out copying part of a dataset, by wells, timepoints, fields, channels or Z planes, into a new one. Writes no
        dataset.

        Measurements are copied with their images. To split a dataset, plan and start one subset for each part. A name the
        dataset does not hold is refused with what it does hold. plan_id is what start_dataset_change takes. Tell the person
        about the warnings. With in_place, tell them first what "deletes" lists: nothing brings it back.
        """
        return said(await ask_of_change(
            "plan_subset", source=source, destination=destination, wells=wells, timepoints=timepoints, fovs=fovs,
            channels=channels, z_plane_indices=z_plane_indices, filename_schema=filename_schema,
            filename_separator=filename_separator, in_place=in_place, after_jobs=after_jobs))

    @tool
    async def plan_merge_plates(
        dataset1: FirstDataset, dataset2: SecondDataset,
        destination: Annotated[str, Field(description=(
            "The absolute path of the new dataset's folder, outside the others. It need not exist, and must hold no dataset."))],
        dataset2_first_well: Annotated[str | None, Field(description=(
            "Where the top left corner of dataset 2's wells goes, like E01; they move together. Leave it out unless the person "
            "said it: every well then keeps its place."))] = None,
        after_jobs: AfterJobs = [],
    ) -> Annotated[CallToolResult, Answer]:
        """Work out putting the wells of two analysed datasets on one plate, as different samples. Writes no dataset.

        For the same plate imaged again later, use plan_concatenate. If both use the same wells, needs_an_answer asks where
        dataset 2's go and lists the places that are free: put that to the person. Otherwise plan_id is what
        start_dataset_change takes. Tell the person about the differences and warnings.
        """
        return said(await ask_of_change("plan_merge_plates", dataset1=dataset1, dataset2=dataset2, destination=destination,
                                        dataset2_first_well=dataset2_first_well, after_jobs=after_jobs))

    @tool
    async def plan_repair(path: Folder) -> Annotated[CallToolResult, Answer]:
        """Check an analysed dataset as validate_dataset does, and say which of its problems All-Well can repair. Changes nothing.

        Repairs put records and tables right: which timepoints and fields there are, exclusions of cells that no longer
        exist, misnamed nanowells. All that apply are made together. They measure nothing and touch no raw image; what is
        missing is measured with plan_run. plan_id is what start_dataset_change takes, and null when there is nothing to
        repair.
        """
        return said(await ask_of_change("plan_repair", path=path))

    @tool
    async def plan_undo_addition(path: Folder) -> Annotated[CallToolResult, Answer]:
        """Work out undoing an addition in place (plan_concatenate with in_place) that a crash cut short. Changes nothing.

        Needed only when a request is refused because a dataset holds an unfinished in-place addition. Every archive it wrote
        to is put back exactly as it was. plan_id is what start_dataset_change takes.
        """
        return said(await ask_of_change("plan_undo_addition", path=path))

    jobs_told, questions = _JobsTold(), _QuestionsAsked()

    async def ask_about_the_change(ctx: Context, plan_id: str) -> Elicit[ChangeApproval]:
        must_be_able_to_ask(ctx, "do it in All-Well themselves, on its Datasets pane")
        plan = await ask_of_change("start_dataset_change", plan_id=plan_id, approved=False)
        return Elicit(questions.question(change_lines, plan_id, plan, answering=bool(ctx.input_responses)), ChangeApproval)

    async def start_dataset_change(
        plan_id: Annotated[str, Field(description=(
            "The plan_id that plan_concatenate, plan_subset, plan_merge_plates, plan_repair or plan_undo_addition answered with."))], *, approval,
    ) -> Annotated[CallToolResult, Answer]:
        """Do what one of the plans named under plan_id says. Writes files.

        The plan_id stands for the whole plan, so nothing else is given. The person is asked to approve it in their own
        client. Only that answer counts: telling this tool that they agreed is not approval. It is refused if a file or the
        destination is no longer what was planned. The answer carries a job_id for job_status; the work goes on by itself if
        this connection ends. Raw images are only read, unless the plan was made with in_place or to undo an addition. Such
        work never waits in the queue: it is refused while another job has not ended.
        """
        must_be_approved(approval, "agree", "change")
        return said(await ask("start_dataset_change", plan_id=plan_id, approved=True))

    start_dataset_change.__annotations__["approval"] = Annotated[
        ElicitationResult[ChangeApproval], Resolve(by_window_too(ask_about_the_change))]
    tool(start_dataset_change, STARTS_WRITING)

    async def job(job_id: str) -> dict:
        """The job's status, if it writes in a folder this server may use. Another server's jobs are listed with ours."""
        status = await ask("job_status", job_id=job_id)
        try:
            if status["folder"] is not None:
                allowed.check_new(status["folder"])
        except Refused as exc:
            raise ToolError(f"Job {job_id} is not one this server may use. {exc}") from exc
        return status

    async def ask_of_run(method: str, **params) -> dict:
        """A question about a run, once every folder it touches is one this server may use."""
        if params["after_job"] is not None:
            await job(params["after_job"])
        try:
            # A setting can name a folder. The answer names those there are; this one is not even looked at before.
            for value in params["settings"]["other"].values():
                if isinstance(value, str) and os.path.isabs(value):
                    allowed.check_new(value)
        except Refused as exc:
            raise ToolError(explain(exc)) from exc
        return within_the_allowed(await ask(method, **params))

    @tool
    async def list_run_targets() -> Annotated[CallToolResult, Answer]:
        """List where an analysis can run: this computer, and each connection the person has saved in All-Well.

        Each has its name, what it is (ssh, or slurm with its partition and what is asked of it) and its host. Connections
        are made by the person in All-Well. Never ask for a password or a key.
        """
        return said(await ask("list_run_targets"))

    @tool
    async def list_run_settings(
        path: DatasetFolder = None, after_job: AfterJob = None, settings: Analyse = RunSettings(), run_on: RunOn = None,
        replace: Replace = False,
        group: Annotated[str | None, Field(description="One group of settings, to get each one's value, default, choices, "
                                                       "range and help. Leave out to get every group's names.")] = None,
    ) -> Annotated[CallToolResult, Answer]:
        """List every setting of an analysis that plan_run takes in settings.other: segmentation, background, Z stacks,
        tracking, filters, nanowells, resources.

        Ask without a group first, then for the group that holds what the person's words need. Give what the plan has so far
        too, because what can be set depends on it: a setting with "not_now" cannot be set until the reason it gives is gone.
        """
        return said(await ask_of_run("list_run_settings", path=path, after_job=after_job, settings=settings.model_dump(),
                                     run_on=run_on, replace=replace, group=group))

    @tool
    async def plan_run(path: DatasetFolder = None, after_job: AfterJob = None, settings: Analyse = RunSettings(),
                       run_on: RunOn = None, replace: Replace = False,
                       rerun_for_anchors: ForAnchors = False, keep_node: KeepNode = None) -> Annotated[CallToolResult, Answer]:
        """Work out what analysing a plate would do. Writes nothing in the dataset.

        The answer lists the wells, timepoints and channels found; every setting in force under "said",
        "read_from_the_dataset" or "app_defaults", with those that are blank left to All-Well; where it would run; which
        wells it would run, leave alone, and whose results it would replace or add to; and every warning. Any other setting of
        the Analyze form goes in settings.other, by the names list_run_settings gives; "settings_in_force" says which are not
        All-Well's default and who chose them. If needs_an_answer is not empty, put each question to the person and call
        this again with the settings it names; do not answer for them, because a wrong answer measures the wrong thing
        without an error. Otherwise plan_id is what start_run takes. A run always covers every timepoint.
        After set_nanowell_anchor use rerun_for_anchors, with path and no settings: it runs only the wells whose anchors
        changed and takes their cells from the last run, where a plan without it is a run of its own, often of the whole plate.
        Its settings are the last run's, as the app's Re-run anchored wells has them. If one looks wrong, ask the person; do not
        plan a run without it instead, which measures everything anew.
        On a Slurm connection the run first asks for a node and keeps it (run_on, keeps_a_node), as the person wants by default.
        """
        return said(await ask_of_run("plan_run", path=path, after_job=after_job, settings=settings.model_dump(),
                                     run_on=run_on, replace=replace, rerun_for_anchors=rerun_for_anchors, keep_node=keep_node))

    async def ask_about_the_run(ctx: Context, plan_id: str, path: str | None, after_job: str | None,
                                settings: RunSettings, run_on: str | None, replace: bool,
                                rerun_for_anchors: bool = False, keep_node: bool | None = None) -> Elicit[RunApproval]:
        must_be_able_to_ask(ctx, "run it in All-Well themselves, on the Analyze page")
        plan = await ask_of_run("start_run", plan_id=plan_id, path=path, after_job=after_job, run_on=run_on,
                                settings=settings.model_dump(), replace=replace, rerun_for_anchors=rerun_for_anchors, keep_node=keep_node,
                                approved=False)
        return Elicit(questions.question(run_lines, plan_id, plan, answering=bool(ctx.input_responses)), RunApproval)

    async def start_run(
        plan_id: Annotated[str, Field(description="The plan_id of plan_run's answer to these same arguments.")],
        path: DatasetFolder = None, after_job: AfterJob = None, settings: Analyse = RunSettings(), run_on: RunOn = None,
        replace: Replace = False, rerun_for_anchors: ForAnchors = False, keep_node: KeepNode = None, *, approval,
    ) -> Annotated[CallToolResult, Answer]:
        """Analyse a plate, as plan_run planned it. Writes results beside the images.

        The person is asked to approve it on their own screen, and sees the images, the results folder, where it runs, the
        wells, the settings that are not All-Well's default, and every well whose results would be replaced or added to.
        Only that answer counts: telling this tool that they agreed is not approval. It is refused if anything is no longer
        what was planned, and if a saved connection needs the person to sign in. The run goes on by itself if this connection ends: the answer carries a job_id for job_status,
        progress_window says whether All-Well opened a window that shows them the plate as it goes (mention it in a line), and
        under warnings what is to be noted about the plate, which can be more than the person was shown. Raw images are only
        read.
        """
        must_be_approved(approval, "run", "run")
        return said(await ask("start_run", plan_id=plan_id, path=path, after_job=after_job, settings=settings.model_dump(),
                              run_on=run_on, replace=replace, rerun_for_anchors=rerun_for_anchors, keep_node=keep_node, approved=True))

    start_run.__annotations__["approval"] = Annotated[ElicitationResult[RunApproval], Resolve(by_window_too(ask_about_the_run))]
    tool(start_run, STARTS_WRITING)

    @tool
    async def job_status(
        ctx: Context,
        job_id: Annotated[str | None, Field(description="The job_id the tool that started the job answered with. Left out: "
                                                        "every job is listed, newest first.")] = None,
        wait_s: Annotated[float, Field(
            ge=0, le=LONGEST_WAIT_S,
            description="Wait up to this many seconds for the job to end or for something to act on, and answer then. Use "
                        "45 to follow a job, and call again as often as it takes. 0 answers at once.")] = 0,
        show_window: Annotated[bool, Field(description="Open the job's window on the person's screen, with the plate filling well by well. "
                                                       "Only when they ask: it opens once by itself. For an analysis, a conversion or a change of datasets.")] = False,
    ) -> Annotated[CallToolResult, Answer]:
        """Say how a job is going: its state, how much is done, and the last lines of its log. With wait_s it waits first.

        "done" comes with the result, which names the folder to use next and states under "shortfall" anything that is
        missing; tell the person about a shortfall. "partial" is an analysis that measured less than it was asked to:
        its result names partial_wells and failed_wells and counts the error records, which run_errors explains. "failed"
        comes with the error. "died" means the job's process ended
        without saying how it went. For any of those that did not finish, what_next says how to go on. While a run goes on,
        attention under progress names wells that failed or came out short; tell the person, who may want it stopped.
        """
        if job_id is None:
            if wait_s:
                raise ToolError("wait_s needs the job_id of the job to wait for.")
            if show_window:
                raise ToolError("show_window needs the job_id of the run to show.")
            answer = await ask("job_status", job_id=None)
            return said({**answer, "jobs": [j for j in answer["jobs"] if within(j["folder"])]})
        if show_window:
            await job(job_id)
            return said(await ask("job_status", job_id=job_id, show_window=True))
        status = await (jobs_told.follow(ctx, job, job_id, wait_s) if wait_s else job(job_id))
        jobs_told.note(job_id, status)
        return said(status)

    async def stop_job(
        job_id: JobId,
        force: Annotated[bool, Field(description="End the job even if it does not stop when asked. Use only after a "
                                                 "plain stop left it in the state \"stopping\".")] = False,
    ) -> Annotated[CallToolResult, Answer]:
        """Stop a job, or take one that waits out of the queue. It is asked to finish what it is in the middle of, so that what it
        has made stays usable. Jobs that were to follow it do not start. The run_id of a recipe that waits for the person gives
        that recipe up: what is done stays, and nothing more of it starts.

        Answers with its status. "stopping" means it has not stopped yet: look again with job_status. Stop a job only
        when the person wants it stopped.
        """
        await job(job_id)
        status = await ask("stop_job", job_id=job_id, force=force)
        jobs_told.note(job_id, status)
        return said(status)

    tool(stop_job, STOPS_WORK)

    async def suspend_job(job_id: JobId) -> Annotated[CallToolResult, Answer]:
        """Suspend an analysis run, as Suspend on All-Well's Analyze page does: it finishes the images it is measuring, writes
        what it has, and ends as "suspended". On a remote host it also brings its results back and gives up its node.

        plan_resume then goes on with it, and so can the person in All-Well. While it is still "running" it is finishing: look
        again with job_status. The jobs under jobs_that_follow_it need its whole result, so they end without starting; tell the
        person, and plan them again after the resumed run. Only an analysis that has begun can be suspended; stop_job is for
        the rest. Do it when the person wants it.
        """
        await job(job_id)
        status = await ask("suspend_job", job_id=job_id)
        jobs_told.note(job_id, status)
        return said(status)

    tool(suspend_job, STOPS_WORK)

    @tool
    async def plan_resume(path: Folder) -> Annotated[CallToolResult, Answer]:
        """Work out what going on with a dataset's unfinished run would do, as Resume on All-Well's Analyze page does: one that was
        suspended, stopped, failed or cut off, by you or by the person. Starts nothing.

        "resumes" says which run it is and how it ended; the rest is what plan_run answers. To go on, call start_run with
        plan_id and exactly what start_with has, and the person is asked to approve it as for any run. The finished wells are
        kept, and wells left part-way are named under adds_to_wells or replaces_wells.
        """
        return said(within_the_allowed(await ask("plan_resume", path=path)))

    kit.job = job

    # ── a saved connection, tested ──

    async def test_connection(
        run_on: Annotated[str, Field(description="A saved connection's name, as list_run_targets gives it.")],
        test: Annotated[Literal["ssh", "scheduler", "node"], Field(
            description="ssh: whether the host lets All-Well in. scheduler: launch a small job as a run is launched. node: the same "
                        "on the node that is kept between runs.")] = "ssh",
    ) -> Annotated[CallToolResult, Answer]:
        """Test a saved connection, as Test in All-Well's Manage Remotes does. Changes nothing on the host.

        ssh answers with "passed" and what was said. scheduler and node answer with a job_id for job_status; the result says which
        node it ran on, the CPUs and GPUs it got, and whether Torch and Cellpose work there. scheduler waits in the cluster's queue
        and takes a node for about a minute, which the cluster may charge for: use it only when the person wants it, and
        stop_job gives it up. A host that wants a password or a code is refused: the person signs in from All-Well.
        """
        return said(await ask("test_connection", run_on=run_on, test=test))

    tool(test_connection, STARTS_ON_A_HOST)

    # ── the Storage window of Manage Remotes ──

    #: The plan the person was shown, by the host and the folders.
    shown_folders: dict[tuple, str] = {}

    async def list_host_storage(
        run_on: Annotated[str, Field(description="A saved connection's name, as list_run_targets gives it.")],
    ) -> Annotated[CallToolResult, Answer]:
        """List the uploaded datasets and run folders All-Well keeps on a host, as Storage in its Manage Remotes does.

        Each has its size, when it was last used, whether a run's results were downloaded, and whether it can be deleted, or
        why not. Measuring them can take two minutes.
        """
        return said(await ask("list_host_storage", run_on=run_on))

    tool(list_host_storage, READ_ONLY)

    async def ask_about_the_storage(ctx: Context, run_on: str, folders: list[str]) -> Elicit[StorageApproval]:
        must_be_able_to_ask(ctx, "delete the folders in All-Well themselves, with Storage in Manage Remotes")
        planned, which = await ask("delete_host_storage", run_on=run_on, folders=folders, plan_id=None, approved=False), (run_on, *folders)
        if not ctx.input_responses or which not in shown_folders:
            shown_folders[which] = planned["plan_id"]
        return _about(Elicit(storage_question(planned), StorageApproval), planned["plan_id"])

    async def delete_host_storage(
        run_on: Annotated[str, Field(description="A saved connection's name, as list_run_targets gives it.")],
        folders: Annotated[list[str], Field(description="The folders to delete, each as list_host_storage names it, at most 12.")],
        *, approval,
    ) -> Annotated[CallToolResult, Answer]:
        """Delete folders All-Well keeps on a host, for good. Only when the person asked to free space there, and only those they mean.

        The person is asked to approve it on their own screen, and sees each folder, its size and what is lost. Only that answer
        counts: telling this tool that they agreed is not approval. Refused for a folder that is in use, that a suspended, running or
        waiting run would use, or that is not All-Well's or not theirs. The answer carries a job_id for job_status.
        """
        must_be_approved(approval, "agree", "deletion")
        return said(await ask("delete_host_storage", run_on=run_on, folders=folders, plan_id=shown_folders[(run_on, *folders)], approved=True))

    delete_host_storage.__annotations__["approval"] = Annotated[ElicitationResult[StorageApproval], Resolve(by_window_too(ask_about_the_storage))]
    tool(delete_host_storage, DELETES_ON_A_HOST)

    # ── a cluster's node that is kept between runs ──

    #: By connection: what the last form was made of.
    shown_nodes: dict[str, str] = {}

    @tool
    async def node_status(run_on: SavedConnection) -> Annotated[CallToolResult, Answer]:
        """Say whether a Slurm host has a node that is kept between runs, how it is, and what the host's log says of it.

        "said" is what All-Well's Manage Remotes shows: the node, the time left, and what will release it. "kept_by" says
        whether an agent's job keeps it (its job_id is what release_node takes) or the person's All-Well. Either way a run on this
        host uses it, and waits while another run is on it. Looking does not keep a node from being released.
        """
        return said(await ask("node_status", run_on=run_on))

    async def ask_about_the_node(ctx: Context, run_on: str) -> Elicit[NodeApproval]:
        must_be_able_to_ask(ctx, "request the node in All-Well themselves, in Manage Remotes")
        planned = await ask("request_node", run_on=run_on, plan_id=None, approved=False)
        if not ctx.input_responses or run_on not in shown_nodes:
            shown_nodes[run_on] = planned["plan_id"]
        return _about(Elicit(node_question(planned), NodeApproval), planned["plan_id"])

    async def request_node(run_on: SavedConnection, *, approval) -> Annotated[CallToolResult, Answer]:
        """Ask a Slurm host for a node and keep it, so that the runs that follow need not queue, as Request a node in All-Well's
        Manage Remotes does. Only when the person wants several runs, or tries, on a node that is slow to get.

        The person is asked to approve it on their own screen, and sees the host, the partition, what is asked for, the time
        limit and what releases it. Only that answer counts: telling this tool that they agreed is not approval. It is refused
        when the host has a node already, since runs use that one. The answer carries a job_id: job_status follows the wait and
        the node, and the job lives as long as the node. Start runs at once, also while it is queued. A kept node costs money
        while it is idle: give it back with release_node when the work is done.
        """
        must_be_approved(approval, "agree", "node")
        return said(await ask("request_node", run_on=run_on, plan_id=shown_nodes[run_on], approved=True))

    request_node.__annotations__["approval"] = Annotated[ElicitationResult[NodeApproval], Resolve(by_window_too(ask_about_the_node))]
    tool(request_node, STARTS_ON_A_HOST)

    async def release_node(job_id: JobId) -> Annotated[CallToolResult, Answer]:
        """Give back a node that request_node asked for, or give up the request while it waits in the queue.

        Answers with the job's status. It is refused while a run is on the node, because that run would end with it. A node
        the person's All-Well keeps is not an agent's to release.
        """
        await job(job_id)
        return said(await ask("release_node", job_id=job_id))

    tool(release_node, STOPS_WORK)

    # ── the Sample Data page: what there is, and download and make one ──

    async def ask_of_sample(method: str, **params) -> dict:
        """A question about making a sample, once every folder the dataset is made in is one this server may use. The download goes
        where the page keeps its own, which the answer and the form name."""
        answer = await ask(method, **params)
        try:
            for folder in answer["folders"]["writes"]:
                allowed.check_new(folder)
        except Refused as exc:
            raise ToolError(f"{explain(exc)} A downloaded sample is unpacked beside its dataset, so choose a new folder inside an "
                            "allowed one.") from exc
        return answer

    @tool
    async def list_samples() -> Annotated[CallToolResult, Answer]:
        """List All-Well's sample datasets: public or drawn images to try it on, or to check an installation with.

        Each has its id (sample), what it shows, the licence's own words (terms) and credit, what is downloaded and from
        where, the disk it needs in bytes, and the folders on this computer where it already is, to use as it is.
        "elsewhere" counts the places this server may not use. Tell the person the terms before they choose one. plan_sample
        makes one.
        """
        answer = await ask("list_samples")
        return said({**answer, "samples": [
            {**sample, "on_this_computer": [p for p in sample["on_this_computer"] if within(p)],
             "elsewhere": len([p for p in sample["on_this_computer"] if not within(p)])} for sample in answer["samples"]]})

    @tool
    async def plan_sample(
        sample: Annotated[str, Field(description="The id list_samples gives.")],
        destination: Annotated[str, Field(description=(
            "The absolute path of the dataset folder to make. It must be new or empty, and inside a folder this server may use."))],
    ) -> Annotated[CallToolResult, Answer]:
        """Work out what downloading a sample and making its dataset would do. Downloads and writes nothing.

        The answer says what is downloaded, from which host, how large it is and how much of it is here already, where the
        dataset is made and what it will hold, and the terms. Its plan_id is what start_sample takes.
        """
        return said(await ask_of_sample("plan_sample", sample=sample, destination=destination))

    async def ask_about_the_sample(ctx: Context, plan_id: str) -> Elicit[ChangeApproval]:
        must_be_able_to_ask(ctx, "get the sample in All-Well themselves, on the Sample Data page")
        return Elicit(sample_question(await ask_of_sample("start_sample", plan_id=plan_id, approved=False)), ChangeApproval)

    async def start_sample(
        plan_id: Annotated[str, Field(description="The plan_id plan_sample answered with.")], *, approval,
    ) -> Annotated[CallToolResult, Answer]:
        """Download a sample, check the file and make its dataset, as plan_sample planned it.

        The person is asked to approve it on their own screen, and sees the host, the size, the folders and the terms. Only
        that answer counts: telling this tool that they agreed is not approval. The answer carries a job_id for job_status;
        stop_job stops it, and what was downloaded is kept for the next time. To analyse the sample with the settings
        All-Well suggests for it, call plan_run with settings {"sample_settings": true}, and with after_job while it is
        still being made.
        """
        must_be_approved(approval, "agree", "sample")
        return said(await ask("start_sample", plan_id=plan_id, approved=True))

    start_sample.__annotations__["approval"] = Annotated[ElicitationResult[ChangeApproval], Resolve(by_window_too(ask_about_the_sample))]
    tool(start_sample, DOWNLOADS)
