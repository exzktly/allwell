"""The MCP window's controls as specs (``ui.controls``), rendered by ``view.McpWindow`` into its cards, and the store they read."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, get_args

from agent import preferences
from agent.protocol import NoteTopic
from ui.controls import spec as k
from ui.controls.spec import ControlSpec, Option, Placement
from ui.mcp_window.state import McpState

CONNECTION, FOLDERS, ALLOWED, RUNS, JOBS, NOTES = (
    "Connection to Claude Desktop", "Folders it may use", "What it may do", "Where its runs go", "Its jobs", "Lab notes")


class McpStore:
    """The window's state as ``mcp.<field>`` paths, and what its buttons do by name. *on_write* hears of what a person changed."""

    def __init__(self, state: McpState, intents: dict[str, Callable[[], None]], on_write: Callable[[str, Any], None]) -> None:
        self.state, self._intents, self._on_write = state, intents, on_write

    def read(self, path: str) -> Any:
        return getattr(self.state, path.removeprefix("mcp."))

    def write(self, path: str, value: Any) -> None:
        setattr(self.state, path.removeprefix("mcp."), value)
        self._on_write(path, value)

    def press(self, name: str) -> None:
        self._intents[name]()


def _busy(store) -> str | None:
    doing = store.read("mcp.doing")
    return f"{doing}: wait until that is done." if doing else None


def _connect_reason(store) -> str | None:
    if reason := store.read("mcp.cannot_connect") or _busy(store):
        return reason
    return None if store.read("mcp.folders") else "Add a folder first: Claude can use only the folders listed below."


def _folder_reason(store) -> str | None:
    if reason := _busy(store):
        return reason
    if not store.read("mcp.folder"):
        return "Choose a folder in the list first."
    if store.read("mcp.connected") and len(store.read("mcp.folders")) == 1:
        return "At least one folder must stay. To take them all away, disconnect."
    return None


def _run_places(store) -> list[Option]:
    names, left_out = store.read("mcp.connections"), store.read("mcp.left_out")
    if names:
        first = f"The first saved connection ({names[0]})"
    elif left_out:
        first = f"The first saved connection ({next(iter(left_out))}, which cannot be used)"
    else:
        first = "This computer (no connection is saved)"
    chosen = store.read("mcp.run_on")
    out = [Option("", first), *(Option(name, name) for name in names)]
    if names or left_out or chosen == preferences.HERE:
        out.append(Option(preferences.HERE, "This computer"))
    if chosen and chosen not in (preferences.HERE, *names):
        out.append(Option(chosen, f"{chosen} ({'cannot be used' if chosen in left_out else 'not saved any more'})"))
    return out


def _window_reason(store) -> str | None:
    job = store.read("mcp.job")
    if job is None:
        return "Choose a job in the list first."
    return None if job.has_a_window else "Only an analysis, a conversion and a change of datasets have a progress window."


def _stop_reason(store) -> str | None:
    job = store.read("mcp.job")
    if job is None:
        return "Choose a job in the list first."
    if store.read("mcp.stopping"):
        return "A job is being asked to stop."
    return None if job.live else "It is not running any more."


def _note_reason(store) -> str | None:
    return store.read("mcp.notes_problem") or None


def _delete_note_reason(store) -> str | None:
    return _note_reason(store) or (None if store.read("mcp.note") else "Choose a note in the list first.")


CONNECT = ControlSpec(
    id="mcp_connect", kind=k.ACTION, label=lambda s: "Connect again" if s.read("mcp.connected") else "Connect", place=k.card(CONNECTION),
    button=k.DEFAULT, disabled=_connect_reason, on_press=lambda s: s.press("connect"),
    tooltip="Add this All-Well to Claude Desktop's settings, after trying that it starts. The first time, it downloads a small Python "
            "environment for the connection.")
CERTIFICATE = ControlSpec(
    id="mcp_certificate", kind=k.ACTION, label="If the download stops with a certificate error", place=k.card(CONNECTION), button=k.QUIET,
    tooltip="If the download stops with a certificate error", on_press=lambda s: s.press("certificate"),
    label_hidden="its icon, tooltip and accessible name name it: an icon button carries no caption")
CHECK = ControlSpec(
    id="mcp_check", kind=k.ACTION, label="Check", place=k.card(CONNECTION), button=k.DEFAULT, disabled=_busy,
    on_press=lambda s: s.press("check"),
    tooltip="Start the connection as Claude does, and show what Claude Desktop logged of it. Changes nothing.")
DISCONNECT = ControlSpec(
    id="mcp_disconnect", kind=k.ACTION, label="Disconnect", place=k.card(CONNECTION), button=k.DESTRUCTIVE,
    disabled=lambda s: _busy(s) or (None if s.read("mcp.connected") else "Claude Desktop is not connected from this window."),
    on_press=lambda s: s.press("disconnect"), tooltip="Take All-Well out of Claude Desktop's settings. No dataset is touched.")

ADD_FOLDER = ControlSpec(
    id="mcp_add_folder", kind=k.ACTION, label="Add folder…", place=k.card(FOLDERS), button=k.DEFAULT, disabled=_busy,
    on_press=lambda s: s.press("add_folder"))
REMOVE_FOLDER = ControlSpec(
    id="mcp_remove_folder", kind=k.ACTION, label="Remove", place=k.card(FOLDERS), button=k.DEFAULT, disabled=_folder_reason,
    on_press=lambda s: s.press("remove_folder"), tooltip="Claude may no longer use this folder. Nothing in it is deleted.")

MAY = ControlSpec(
    id="mcp_may", kind=k.CHOICE, label="Claude may", place=k.card(ALLOWED), bind="mcp.may", extra={"clear_unmatched": True},
    options=(Option(preferences.CHANGE, "Look and change"), Option(preferences.LOOK, "Look only")),
    help="Look only: it can open datasets, draw plots and run tests, but not start, save or stop anything. Look and change: it can, and "
         "still asks you before a run, a conversion or anything that replaces results. This counts from its next request on.")

RUN_ON = ControlSpec(
    id="mcp_run_on", kind=k.CHOICE, label="Usual place", place=k.card(RUNS), bind="mcp.run_on", options=_run_places,
    help="Used unless you tell Claude another place. Connections are saved in Manage Remotes.")
KEEP_NODE = ControlSpec(
    id="mcp_keep_node", kind=k.CHECKBOX, label="Request and keep a node when a run starts", place=k.card(RUNS), bind="mcp.keep_node",
    visible=lambda s: s.read("mcp.can_keep_node"),
    tooltip="The connection's own setting, the one Manage Remotes has: it holds for the runs you start in All-Well too. A kept node goes "
            "on costing until it is released or its idle limit is reached.")

SHOW_JOB = ControlSpec(
    id="mcp_show_job", kind=k.ACTION, label="Show progress", place=k.card(JOBS), button=k.DEFAULT, disabled=_window_reason,
    on_press=lambda s: s.press("show_job"), tooltip="Open the window with this job's plate.")
STOP_JOB = ControlSpec(
    id="mcp_stop_job", kind=k.ACTION, label="Stop…", place=k.card(JOBS), button=k.DESTRUCTIVE, disabled=_stop_reason,
    on_press=lambda s: s.press("stop_job"))

NOTE_TOPIC = ControlSpec(
    id="mcp_note_topic", kind=k.CHOICE, label="Topic", place=k.card(NOTES), bind="mcp.note_topic", disabled=_note_reason,
    options=tuple(Option(topic, topic.capitalize()) for topic in get_args(NoteTopic)))
NOTE_TEXT = ControlSpec(
    id="mcp_note_text", kind=k.TEXT, label="Note", place=k.card(NOTES), bind="mcp.note_text", commit="change", disabled=_note_reason,
    placeholder="Blanks are always in column 12")
SAVE_NOTE = ControlSpec(
    id="mcp_save_note", kind=k.ACTION, label=lambda s: "Save changes" if s.read("mcp.note") else "Add note", place=k.card(NOTES),
    button=k.DEFAULT, on_press=lambda s: s.press("save_note"),
    disabled=lambda s: _note_reason(s) or (None if s.read("mcp.note_text").strip() else "Write the note first."))
NEW_NOTE = ControlSpec(
    id="mcp_new_note", kind=k.ACTION, label="New note", place=k.card(NOTES), button=k.QUIET, on_press=lambda s: s.press("new_note"),
    disabled=lambda s: _note_reason(s) or (None if s.read("mcp.note") else "The fields are for a new note already."))
DELETE_NOTE = ControlSpec(
    id="mcp_delete_note", kind=k.ACTION, label="Delete", place=k.card(NOTES), button=k.DESTRUCTIVE, disabled=_delete_note_reason,
    on_press=lambda s: s.press("delete_note"))

CLOSE = ControlSpec(id="mcp_close", kind=k.ACTION, label="Close", place=Placement(k.DIALOG_FOOT), button=k.DEFAULT,
                    on_press=lambda s: s.press("close"))

SPECS: tuple[ControlSpec, ...] = (
    CONNECT, CERTIFICATE, CHECK, DISCONNECT, ADD_FOLDER, REMOVE_FOLDER, MAY, RUN_ON, KEEP_NODE, SHOW_JOB, STOP_JOB, NOTE_TOPIC, NOTE_TEXT, SAVE_NOTE,
    NEW_NOTE, DELETE_NOTE, CLOSE)
