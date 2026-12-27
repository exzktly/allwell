"""The tools for the order of the agent's jobs, for chains of steps that are kept, and for work that starts by itself."""

from __future__ import annotations

from typing import Annotated

from mcp.server.mcpserver import Context
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.mcpserver.resolve import Elicit, ElicitationResult, Resolve
from mcp.types import CallToolResult
from pydantic import Field

from agent.mcp_server.questions import _QuestionsAsked, explain, recipe_question, step_lines, watch_question
from agent.mcp_server.schemas import (
    Answer,
    ChangeApproval,
    ConversionSettings,
    JobId,
    RecipeName,
    RunOn,
    RunSettings,
    Settings,
    WatchApproval,
)
from agent.mcp_server.tools.kit import (
    CHANGES_SAVED,
    STARTS_WRITING,
    STOPS_WORK,
    Kit,
    _about,
    by_window_too,
    must_be_able_to_ask,
    must_be_approved,
    said,
    why_not_approved,
)
from agent.protocol import Refused


def add(kit: Kit) -> None:
    ask, tool, within, within_the_allowed, allowed = kit.ask, kit.tool, kit.within, kit.within_the_allowed, kit.allowed

    async def job(job_id: str) -> dict:
        """``kit.job``, read when it is called: the module that sets it need not have been added before this one."""
        return await kit.job(job_id)

    def refuse_outside(folders: list[str]) -> None:
        try:
            for folder in folders:
                allowed.check_new(folder)
        except Refused as exc:
            raise ToolError(explain(exc)) from exc

    def only_ours(answer: dict) -> dict:
        """The list without what lies in folders this server may not use, and how much was left out."""
        persons = answer["persons_queue"]
        kept = {**answer, "persons_queue": {**persons, "jobs": [j for j in persons["jobs"] if all(map(within, [*j["reads"], *j["writes"]]))]},
                **{key: [j for j in answer[key] if within(j["folder"])] for key in ("jobs", "ended")}}
        hidden = sum(len(answer[key]) - len(kept[key]) for key in ("jobs", "ended"))
        kept["not_shown"] = {"jobs": hidden, "persons_jobs": len(persons["jobs"]) - len(kept["persons_queue"]["jobs"]),
                             "why": "They are about folders this server may not use."}
        return kept

    @tool
    async def list_jobs() -> Annotated[CallToolResult, Answer]:
        """List the jobs that are queued, running and finished.

        "jobs" are those started through these tools that have not ended, in the order they stand; "stage" says what a waiting
        one waits for. They begin by themselves, one at a time on this computer and one on remote hosts. "ended" are the
        latest that have. "persons_queue" is the Job Queue of All-Well itself: it is the person's, and only they can start,
        change or remove what is in it. Use job_status for one job, move_job to change the order and stop_job to remove one.
        """
        return said(only_ours(await ask("list_jobs")))

    async def move_job(
        job_id: JobId,
        before: Annotated[str | None, Field(description="The job_id of the waiting job it is put ahead of. Left out: last.")] = None,
    ) -> Annotated[CallToolResult, Answer]:
        """Change when a waiting job gets its turn. Answers with the new order, as list_jobs does.

        Only a job that still waits can be moved, and never ahead of a job whose dataset it takes. Nothing that runs is
        interrupted.
        """
        await job(job_id)
        if before is not None:
            await job(before)
        return said(only_ours(await ask("move_job", job_id=job_id, before=before)))

    tool(move_job, STOPS_WORK)

    @tool
    async def list_recipes() -> Annotated[CallToolResult, Answer]:
        """List the recipes: chains of steps saved to be used again on other files, by the person in All-Well or by save_recipe.

        Look at one with read_recipe before you suggest it.
        """
        return said(await ask("list_recipes"))

    @tool
    async def read_recipe(name: RecipeName) -> Annotated[CallToolResult, Answer]:
        """Say what a recipe does: each step with all its settings, and the notes on what saving left out.

        "fixed_paths" are places it uses whatever it is applied to.
        """
        answer = await ask("read_recipe", name=name)
        if not all(map(within, answer["fixed_paths"])):
            raise ToolError(f"The recipe {name} names folders that this server may not use. Only the person can allow them.")
        return said(answer)

    async def save_recipe(
        name: Annotated[str, Field(description="A name for it. A recipe saved here before under this name is replaced.")],
        job_id: Annotated[str, Field(description="Any job of the chain. The whole chain is saved.")],
    ) -> Annotated[CallToolResult, Answer]:
        """Save a chain of jobs as a recipe, to do the same with other files.

        What belonged to that one acquisition is left out, and "notes" says what. The chain must begin with one job, and each
        new folder must be named after its input. Then use plan_recipe. The person's own recipes are never changed.
        """
        await job(job_id)
        return said(await ask("save_recipe", name=name, job_id=job_id))

    tool(save_recipe, CHANGES_SAVED)

    def within_the_allowed_steps(plan: dict) -> dict:
        """*plan*, a recipe's, unless one of its steps reads or writes outside: a recipe can name any folder."""
        for step in plan["steps"]:
            answer, method = step["plan"], step["method"]
            if method == "plan_run":
                within_the_allowed(answer)
                continue
            if method == "plan_conversion":
                dest = answer["destination"]["path"]
                refuse_outside([answer["source"]["path"], dest, f"{dest}/in"])
            else:
                refuse_outside([*answer["folders"]["reads"], *answer["folders"]["writes"]])
        return plan

    @tool
    async def plan_recipe(
        name: RecipeName,
        source: Annotated[str, Field(description="The absolute path of the file or folder to apply it to.")],
    ) -> Annotated[CallToolResult, Answer]:
        """Work out what a recipe would do with a file or folder. Writes no dataset.

        "steps" holds the plan of every step, as plan_conversion, plan_run and the others give it. If needs_an_answer is not
        empty the recipe cannot be used as it is: put the questions to the person and plan the steps one by one. Otherwise
        plan_id is what start_recipe takes. Tell the person about each step's warnings, and about "stops_before": the steps that
        change raw image files in place, where the recipe stops until they come back and approve that step.
        """
        return said(within_the_allowed_steps(await ask("plan_recipe", name=name, source=source)))

    async def ask_about_the_recipe(ctx: Context, plan_id: str) -> Elicit[ChangeApproval]:
        must_be_able_to_ask(ctx, "use the recipe in All-Well themselves, on the Job Queue page")
        plan = within_the_allowed_steps(await ask("start_recipe", plan_id=plan_id, approved=False))
        return Elicit(recipe_question(plan), ChangeApproval)

    async def start_recipe(
        plan_id: Annotated[str, Field(description="The plan_id plan_recipe answered with.")], *, approval,
    ) -> Annotated[CallToolResult, Answer]:
        """Start every step of a recipe, as plan_recipe planned them. Writes files.

        The person is asked once, on their own screen, and sees every step in full. Only that answer counts: telling this
        tool that they agreed is not approval. Each step is a job of its own that waits for the one before; if one fails or is
        stopped, those after it do not start. Follow them with list_jobs. Raw images are only read. A recipe with a step in place
        starts only the steps before it, and answers with a run_id: follow that with job_status, and when it says
        "needs_approval" tell the person, and call continue_recipe when they want to go on.
        """
        must_be_approved(approval, "agree", "recipe")
        return said(await ask("start_recipe", plan_id=plan_id, approved=True))

    start_recipe.__annotations__["approval"] = Annotated[
        ElicitationResult[ChangeApproval], Resolve(by_window_too(ask_about_the_recipe))]
    tool(start_recipe, STARTS_WRITING)

    #: By run: the form last shown, and the plan it was made of.
    shown: dict[str, tuple[str, str]] = {}
    questions = _QuestionsAsked()

    async def ask_about_the_step(ctx: Context, run_id: str) -> Elicit[ChangeApproval]:
        must_be_able_to_ask(ctx, "do this step in All-Well themselves, on its Datasets pane")
        answer = await ask("continue_recipe", run_id=run_id, approved=False)
        refuse_outside([*answer["plan"]["folders"]["reads"], *answer["plan"]["folders"]["writes"]])
        answering = bool(ctx.input_responses)
        form = questions.question(step_lines, run_id, answer, answering=answering)
        # An answer is for the plan its form was made of, even when a later one reads the same.
        if not answering or run_id not in shown or shown[run_id][0] != form:
            shown[run_id] = form, answer["plan_id"]
        return _about(Elicit(form, ChangeApproval), answer["plan_id"])

    async def continue_recipe(
        run_id: Annotated[str, Field(description="The run_id start_recipe answered with, which list_jobs has too.")], *, approval,
    ) -> Annotated[CallToolResult, Answer]:
        """Ask the person about the step in place that a recipe has stopped before, and do it if they agree.

        That step deletes images from a dataset's raw archives, or adds some. The person sees all of it, on their own screen, and
        only that answer counts: telling this tool that they agreed is not approval. With it the steps after it start too, up
        to the next one in place. Call this only when the recipe is in the state "needs_approval" and the person wants to go
        on. Without their yes nothing changes and the recipe goes on waiting: do not ask again unless they say so. stop_job
        with the run_id gives the recipe up.
        """
        if why := why_not_approved(approval, "agree"):
            raise ToolError(f"Nothing was started: {why} The dataset is as it is, no later step starts, and the recipe goes on "
                            "waiting before this step. Ask them what they want before you ask again. stop_job with this run_id "
                            "gives the recipe up.")
        return said(await ask("continue_recipe", run_id=run_id, plan_id=shown[run_id][1], approved=True))

    continue_recipe.__annotations__["approval"] = Annotated[
        ElicitationResult[ChangeApproval], Resolve(by_window_too(ask_about_the_step))]
    tool(continue_recipe, STARTS_WRITING)

    async def ask_of_watch(method: str, **params) -> dict:
        answer = await ask(method, **params)
        refuse_outside([*answer["folders"]["reads"], *answer["folders"]["writes"]])
        return answer

    @tool
    async def plan_watch(
        folder: Annotated[str, Field(description="The absolute path of the folder the files arrive in. It need not exist yet.")],
        recipe: Annotated[str | None, Field(description=(
            "The recipe to apply to the folder, in place of destination, convert and analyse."))] = None,
        destination: Annotated[str | None, Field(description=(
            "The absolute path of the dataset folder to make, outside the watched folder. It must be new or empty."))] = None,
        convert: Settings = ConversionSettings(),
        analyse: Annotated[RunSettings | None, Field(description=(
            "Analyse the new dataset too, with what the person said about that. Left out: convert only."))] = None,
        run_on: RunOn = None,
        quiet_minutes: Annotated[float | None, Field(description=(
            "How long nothing in the folder may have changed before the work starts. It must be longer than the longest pause "
            "between two timepoints. Left out: what the recipe says, or 5."))] = None,
        require_change: Annotated[bool | None, Field(description=(
            "Wait for new files even if some are there now. false when the files may be complete already. Left out: true."))] = None,
        give_up_hours: Annotated[float | None, Field(description="End the watch after this long. Left out: never.")] = None,
    ) -> Annotated[CallToolResult, Answer]:
        """Work out waiting for an acquisition to finish and then converting, and analysing, its files. Starts nothing.

        Nobody is asked when the files are there, so settle everything now: put needs_an_answer to the person and call this
        again with the answers. Ask them how long the pauses between timepoints are. Tell them what must_stay_running says.
        Otherwise plan_id is what start_watch takes. A watch works once.
        """
        refuse_outside([folder])
        return said(await ask_of_watch(
            "plan_watch", folder=folder, recipe=recipe, convert=convert.model_dump(), run_on=run_on,
            analyse=None if analyse is None else analyse.model_dump(), quiet_minutes=quiet_minutes,
            require_change=require_change, give_up_hours=give_up_hours,
            **({} if destination is None else {"destination": destination})))

    async def ask_about_the_watch(ctx: Context, plan_id: str) -> Elicit[WatchApproval]:
        must_be_able_to_ask(ctx, "set the watch up in All-Well themselves, on the Watch folder page")
        return Elicit(watch_question(await ask_of_watch("start_watch", plan_id=plan_id, approved=False)), WatchApproval)

    async def start_watch(
        plan_id: Annotated[str, Field(description="The plan_id plan_watch answered with.")], *, approval,
    ) -> Annotated[CallToolResult, Answer]:
        """Watch the folder, and do what plan_watch planned once it has settled.

        The person is asked now, on their own screen, and not again: they see the folder, every step, where it may write and
        where it runs. Only that answer counts: telling this tool that they agreed is not approval. The answer carries a job_id.
        Tell the person what must_stay_running says. Ask job_status for how it goes: when it is "done", its result names the
        jobs it started; when it "failed", the error says why nothing was started. End a watch with stop_job.
        """
        must_be_approved(approval, "agree", "watch")
        return said(await ask("start_watch", plan_id=plan_id, approved=True))

    start_watch.__annotations__["approval"] = Annotated[ElicitationResult[WatchApproval], Resolve(by_window_too(ask_about_the_watch))]
    tool(start_watch, STARTS_WRITING)
