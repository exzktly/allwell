"""The remote dialogs' controls as specs (``ui.controls``), each on a typed state of its own.

The Analyze pane's remote dialogs (``remote_dialog``, ``remote_storage_dialog``, ``granted_node_log_dialog``,
``scheduler_test_dialog``) each had a foot row of buttons whose labels, enabled state and visibility the dialog set by hand
as its work went on. The foot rows are action specs rendered with ``ui.controls.build.render_actions`` (``render_foot`` for a dialog with a
primary action, the dialog's default, so Enter does it; the viewers have none) and one binder per dialog keeps them on that
dialog's state. The store here
is the one all of them share: ``"<prefix>.<field>"`` paths over a state dataclass, and the named intents the actions raise.
"""

from __future__ import annotations

import inspect
import weakref

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from services.remote_cache_gc import IN_USE_WINDOW_S
from services.zstack_measure import MEASUREMENTS as ZMEASUREMENTS
from ui.controls import spec as k
from ui.controls.spec import ControlSpec


def _weakly(fn: Callable[[], object]) -> Callable[[], Callable[[], object] | None]:
    """A getter for *fn* that does not keep its object alive: a bound method — Python's or Qt's own (``reject``) —
    held through a weak reference to its object; a plain function as it is."""
    owner = getattr(fn, "__self__", None)
    if owner is None:
        return lambda: fn
    if inspect.ismethod(fn):
        return weakref.WeakMethod(fn)
    ref, name = weakref.ref(owner), fn.__name__
    return lambda: getattr(ref(), name, None) if ref() is not None else None


class DialogStore:
    """A dialog's state as ``"<prefix>.<field>"`` paths, and the named intents its action specs raise."""

    def __init__(self, state, prefix: str, intents: dict[str, Callable[[], object]] | None = None) -> None:
        self.state = state
        self._prefix = prefix + "."
        # A dialog's own methods are held weakly: the dialog holds its binder, the binder this store, and a strong
        # reference back would keep the dialog's Python wrapper alive after Qt has deleted it on close.
        self._intents = {name: _weakly(fn) for name, fn in (intents or {}).items()}

    def _name(self, path: str) -> str:
        if not path.startswith(self._prefix):
            raise KeyError(path)
        return path[len(self._prefix):]

    def read(self, path: str) -> Any | None:
        return getattr(self.state, self._name(path))

    def write(self, path: str, value) -> None:
        setattr(self.state, self._name(path), value)

    def press(self, name: str) -> None:
        fn = self._intents[name]()
        if fn is not None:
            fn()


_FOOT = k.Placement(k.DIALOG_FOOT)


# ── Test scheduler ───────────────────────────────────────────────────────────────────────────────────────────────

@dataclass
class SchedulerTestState:
    """The Test scheduler window: whether its test has ended (its one button then reads *Close*, not *Cancel*)."""

    finished: bool = False


SCHEDULER_CLOSE = ControlSpec(
    id="scheduler_close", kind=k.ACTION, button=k.DEFAULT, place=_FOOT,
    label=lambda store: "Close" if store.read("scheduler.finished") else "Cancel",
    on_press=lambda store: store.press("close"))


# ── Z-stack measurements ─────────────────────────────────────────────────────────────────────────────────────────

@dataclass
class ZMeasureState:
    """The Z-stack measurements window: which measurements are ticked, and where the run is."""

    m2: bool = True
    m6: bool = True
    m8: bool = True
    m10: bool = True
    #: Fewer and smaller cases: checks that the launch works, not what a plate costs.
    quick: bool = False
    running: bool = False
    #: A run has ended and left a result to copy or save.
    has_result: bool = False


_BODY = k.Placement(k.DIALOG_BODY)
ZMEASURE_RUNNING = "The measurements are running."


def _zmeasure_locked(store) -> str | None:
    return ZMEASURE_RUNNING if store.read("zmeasure.running") else None


def _zmeasure_run_reason(store) -> str | None:
    if store.read("zmeasure.running"):
        return ZMEASURE_RUNNING
    if not any(store.read(f"zmeasure.{name}") for name in ZMEASUREMENTS):
        return "Tick at least one measurement."
    return None


def _zmeasure_needs_result(store) -> str | None:
    return None if store.read("zmeasure.has_result") else "Run the measurements first."


ZMEASURE_CHECKS = [
    ControlSpec(id=f"zmeasure_{name}", kind=k.CHECKBOX, label=f"{name.upper()} · {text}", place=_BODY,
                bind=f"zmeasure.{name}", disabled=_zmeasure_locked)
    for name, text in ZMEASUREMENTS.items()]
ZMEASURE_QUICK = ControlSpec(
    id="zmeasure_quick", kind=k.CHECKBOX, label="Quick check (small cases)", place=_BODY, bind="zmeasure.quick",
    disabled=_zmeasure_locked,
    tooltip=("On: a few small cases, to see that the launch, the environment and the GPU work on this server. "
             "The times it reports are not a plate's. Off: the full cases, which are the measurements."))
ZMEASURE_RUN = ControlSpec(
    id="zmeasure_run", kind=k.ACTION, button=k.PRIMARY, place=_FOOT, disabled=_zmeasure_run_reason,
    label=lambda store: "Running…" if store.read("zmeasure.running") else "Run",
    on_press=lambda store: store.press("run"))
ZMEASURE_COPY = ControlSpec(id="zmeasure_copy", kind=k.ACTION, label="Copy results", button=k.DEFAULT, place=_FOOT,
                            disabled=_zmeasure_needs_result, on_press=lambda store: store.press("copy"))
ZMEASURE_SAVE = ControlSpec(id="zmeasure_save", kind=k.ACTION, label="Save results…", button=k.DEFAULT, place=_FOOT,
                            disabled=_zmeasure_needs_result, on_press=lambda store: store.press("save"))
ZMEASURE_CLOSE = ControlSpec(
    id="zmeasure_close", kind=k.ACTION, button=k.DEFAULT, place=_FOOT,
    label=lambda store: "Cancel" if store.read("zmeasure.running") else "Close",
    on_press=lambda store: store.press("close"))


# ── Granted node log ─────────────────────────────────────────────────────────────────────────────────────────────

@dataclass
class GrantedLogState:
    """The Granted node log window holds nothing the foot row varies with."""


GRANTED_REFRESH = ControlSpec(id="granted_refresh", kind=k.ACTION, label="Refresh", button=k.DEFAULT, place=_FOOT,
                              on_press=lambda store: store.press("refresh"))
GRANTED_COPY = ControlSpec(id="granted_copy", kind=k.ACTION, label="Copy all", button=k.DEFAULT, place=_FOOT,
                           on_press=lambda store: store.press("copy"))
GRANTED_CLOSE = ControlSpec(id="granted_close", kind=k.ACTION, label="Close", button=k.DEFAULT, place=_FOOT,
                            on_press=lambda store: store.press("close"))


# ── Remote storage ───────────────────────────────────────────────────────────────────────────────────────────────

@dataclass
class StorageState:
    """The Remote storage window: the two day counts and what decides which buttons can be pressed."""

    #: Days *Expire in* sets on the selected folders.
    expire_days: int = 14
    #: The host-wide rule as typed, and as saved on the host (*Save* is offered while they differ).
    host_days: int = 0
    saved_days: int = 0
    #: A listing or an edit is in flight, a folder is selected, and the server's folders have been read.
    busy: bool = False
    selected: bool = False
    listed: bool = False


WAIT = "Wait for the server to answer."
SELECT_FOLDERS = "Select one or more folders first."
READ_FIRST = "Read the server's folders first."
UNCHANGED = "The days are unchanged."


def _folder_action(store) -> str | None:
    if store.read("storage.busy"):
        return WAIT
    return None if store.read("storage.selected") else SELECT_FOLDERS


def _storage_action(spec_id: str, label: str, button: str, intent: str, tooltip: str = "", *,
                    disabled=_folder_action) -> ControlSpec:
    return ControlSpec(id=spec_id, kind=k.ACTION, label=label, button=button, place=_FOOT, disabled=disabled,
                       on_press=lambda store: store.press(intent), tooltip=tooltip)


def _save_reason(store) -> str | None:
    if store.read("storage.busy"):
        return WAIT
    return None if store.read("storage.host_days") != store.read("storage.saved_days") else UNCHANGED


def _sweep_reason(store) -> str | None:
    if store.read("storage.busy"):
        return WAIT
    return None if store.read("storage.listed") else READ_FIRST


STORAGE_KEEP = _storage_action(
    "storage_keep", "Keep forever", k.DEFAULT, "keep",
    "The expiry rule, the cache clean-up, the earlier-attempt clean-up and a run's own Auto-delete never remove the "
    "selected folders. Delete still can.")
STORAGE_EXPIRE = _storage_action("storage_expire", "Expire in", k.DEFAULT, "expire",
                                 "Remove the selected folders automatically after this many days.")
STORAGE_CLEAR = _storage_action("storage_clear", "Use host rule", k.DEFAULT, "clear",
                                "Drop the selected folders' own setting; the host-wide rule applies again.")
STORAGE_DELETE = _storage_action("storage_delete", "Delete", k.DESTRUCTIVE, "delete")
STORAGE_REFRESH = _storage_action("storage_refresh", "Refresh", k.QUIET, "refresh",
                                  disabled=lambda store: WAIT if store.read("storage.busy") else None)
STORAGE_SAVE = _storage_action(
    "storage_save", "Save", k.DEFAULT, "save",
    "Applied at the start of every run on this host. Folders in use, kept folders, and datasets a run used in the last "
    f"{IN_USE_WINDOW_S // 86400} days are never removed.", disabled=_save_reason)
STORAGE_SWEEP = _storage_action("storage_sweep", "Remove expired now", k.DEFAULT, "sweep", disabled=_sweep_reason)
STORAGE_CLOSE = _storage_action("storage_close", "Close", k.DEFAULT, "close", disabled=lambda _store: None)
STORAGE_HOST_DAYS = ControlSpec(
    id="storage_host_days", kind=k.NUMBER, label="Remove folders left untouched for (days, 0 = never)",
    place=k.card("Automatic clean-up"), bind="storage.host_days", minimum=0,
    label_hidden="the form row's own caption names it")
STORAGE_EXPIRE_DAYS = ControlSpec(
    id="storage_expire_days", kind=k.NUMBER, label="Expire after days", place=k.card("Folders on the server"),
    bind="storage.expire_days", minimum=1, label_hidden="the row's own caption reads “Expire in … days”")


# ── Bootstrap log ────────────────────────────────────────────────────────────────────────────────────────────────

@dataclass
class BootstrapState:
    """The Bootstrap log window: the bootstrap is running until it ends, and Cancel and Close take turns."""

    running: bool = True
    #: Cancel was pressed: the signal is sent, and the process is on its way out.
    cancelling: bool = False


def _cancel_reason(store) -> str | None:
    if not store.read("bootstrap.running"):
        return "The bootstrap has already ended."
    return "Cancel was sent; waiting for the bootstrap to stop." if store.read("bootstrap.cancelling") else None


BOOTSTRAP_CANCEL = ControlSpec(
    id="bootstrap_cancel", kind=k.ACTION, label="Cancel", button=k.DESTRUCTIVE, place=_FOOT,
    disabled=_cancel_reason, on_press=lambda store: store.press("cancel"))
BOOTSTRAP_CLOSE = ControlSpec(
    id="bootstrap_close", kind=k.ACTION, label="Close", button=k.DEFAULT, place=_FOOT,
    disabled=lambda store: "The bootstrap is still running: Cancel stops it." if store.read("bootstrap.running") else None,
    on_press=lambda store: store.press("close"))


# ── Add / edit remote server ─────────────────────────────────────────────────────────────────────────────────────

@dataclass
class RemoteFormState:
    """The Add / Edit remote server form, as typed. ``result_host`` writes the saved remote from it, so a field is here
    under the name of the ``RemoteHost`` field it becomes (the boxes the form shows only as text: the extra arguments as
    one line, the three default-able paths as typed, blank meaning the default)."""

    name: str = ""
    ssh_alias: str = ""
    ssh_key_path: str = ""
    #: ``"local"`` (run on the SSH host) or ``"scheduled"`` (on a node the scheduler command asks for).
    compute_loc: str = "local"
    compute_launcher: str = ""
    exclusive_node: bool = False
    jupyterhub_config_path: str = ""
    queue_wait_timeout_min: int = 0
    keep_node: bool = True
    granted_time_limit_h: int = 0
    granted_idle_release_min: int = 0
    cache_budget_gb: int = 1
    extra_args: str = ""
    cpu_only: bool = False
    remote_project_dir: str = ""
    remote_staging_dir: str = ""
    remote_scratch_dir: str = ""
    remote_python: str = ""
    #: Editing a saved server rather than adding one (its alias is fixed, and *Save* replaces *Add*).
    editing: bool = False
    #: Why the form cannot be saved yet ("" when it can): the alias, the SSH alias, a duplicate.
    ok_reason: str = ""
    #: An ssh probe (Test SSH) or a profile fetch is in flight: its button waits for the answer.
    testing_ssh: bool = False
    fetching: bool = False
    #: The *Remote paths* disclosure is open.
    advanced_open: bool = False


def _form_action(spec_id: str, label: str, intent: str, tooltip: str = "", *, disabled=None) -> ControlSpec:
    kwargs = {"disabled": disabled} if disabled is not None else {}
    return ControlSpec(id=spec_id, kind=k.ACTION, label=label, button=k.DEFAULT, place=_FOOT, tooltip=tooltip,
                       on_press=lambda store: store.press(intent), **kwargs)


FORM_TEST_SSH = _form_action(
    "remote_form_test_ssh", "Test SSH", "test_ssh",
    disabled=lambda store: "A test is already running." if store.read("remote.testing_ssh") else None)
FORM_SETUP_KEY = _form_action(
    "remote_form_setup_key", "Set up SSH key…", "setup_key",
    "Generate a passphrase-less Ed25519 key and walk through copying it to the remote so future runs don't need a "
    "password.")
FORM_FETCH = _form_action(
    "remote_form_fetch", "Fetch", "fetch",
    "Read jupyterhub_config.py on the remote and list its compute profiles (no JupyterHub webpage needed).",
    disabled=lambda store: "Reading the profiles…" if store.read("remote.fetching") else None)
FORM_TEST_SCHEDULER = _form_action(
    "remote_form_test_scheduler", "Test", "test_scheduler",
    "Send a short job through this command the way a run is sent, and report the node it got: CPUs, GPUs, and whether "
    "Cellpose can use them.")

FORM_OK = ControlSpec(
    id="remote_form_ok", kind=k.ACTION, button=k.PRIMARY, place=_FOOT,
    label=lambda store: "Save" if store.read("remote.editing") else "Add",
    disabled=lambda store: store.read("remote.ok_reason") or None, on_press=lambda store: store.press("ok"))
FORM_CANCEL = ControlSpec(id="remote_form_cancel", kind=k.ACTION, label="Cancel", button=k.DEFAULT, place=_FOOT,
                          on_press=lambda store: store.press("cancel"))

FORM_KEEP_NODE = ControlSpec(
    id="remote_form_keep_node", kind=k.CHECKBOX, label="Request and keep a node when a run starts", place=_BODY,
    bind="remote.keep_node",
    tooltip=("A run on this host first requests a node, as Request a node does, and the node stays when the run ends or "
             "fails, so the next run does not queue. It is billed until it is released. Off: a run gets a node of its "
             "own, which ends with it."))

#: ``(state field, the dialog's attribute holding the box, how it is read)``.
FORM_FIELDS = (
    ("name", "_name_edit", "text"), ("ssh_alias", "_ssh_alias_edit", "text"), ("ssh_key_path", "_ssh_key_edit", "text"),
    ("compute_loc", "_compute_loc_combo", "data"), ("compute_launcher", "_compute_launcher_edit", "text"),
    ("exclusive_node", "_exclusive_cb", "checked"), ("jupyterhub_config_path", "_jhub_path_edit", "text"),
    ("queue_wait_timeout_min", "_queue_wait_spin", "value"), ("granted_time_limit_h", "_granted_limit_spin", "value"),
    ("granted_idle_release_min", "_granted_idle_spin", "value"), ("cache_budget_gb", "_cache_budget_spin", "value"),
    ("extra_args", "_extra_args_edit", "text"), ("cpu_only", "_cpu_only_cb", "checked"),
    ("remote_project_dir", "_project_dir_edit", "text"), ("remote_staging_dir", "_staging_dir_edit", "text"),
    ("remote_scratch_dir", "_scratch_dir_edit", "text"), ("remote_python", "_python_edit", "text"),
)


def follow_form_fields(dialog) -> None:
    """Bring ``dialog._state`` to what each box of the form shows and keep it equal on every change, typed or set.

    The followers hold the state, never the dialog: a slot that closes over the dialog keeps its Python wrapper alive
    after Qt deletes it on close (``tests/test_remote_dialog_defects.py``)."""
    state = dialog._state
    for field, attr, how in FORM_FIELDS:
        widget = getattr(dialog, attr)
        if how == "text":
            setattr(state, field, widget.text())
            widget.textChanged.connect(lambda text, f=field, s=state: setattr(s, f, text))
        elif how == "checked":
            setattr(state, field, bool(widget.isChecked()))
            widget.toggled.connect(lambda on, f=field, s=state: setattr(s, f, bool(on)))
        elif how == "value":
            setattr(state, field, widget.value())
            widget.valueChanged.connect(lambda v, f=field, s=state: setattr(s, f, v))
        else:
            setattr(state, field, widget.currentData())
            widget.currentIndexChanged.connect(
                lambda _i, f=field, w=widget, s=state: setattr(s, f, w.currentData()))


# ── Manage remote servers ────────────────────────────────────────────────────────────────────────────────────────

@dataclass
class ManageState:
    """The Manage remote servers window: whether a server is selected and whether a Test is in flight."""

    selected: bool = False
    testing: bool = False


PICK_SERVER = "Select a server first."


def _needs_server(store) -> str | None:
    return None if store.read("manage.selected") else PICK_SERVER


def _manage(spec_id: str, label, button: str, intent: str, tooltip: str = "", *, disabled=_needs_server) -> ControlSpec:
    return ControlSpec(id=spec_id, kind=k.ACTION, label=label, button=button, place=_FOOT, disabled=disabled,
                       on_press=lambda store: store.press(intent), tooltip=tooltip)


def _test_reason(store) -> str | None:
    if store.read("manage.testing"):
        return "A test is already running."
    return _needs_server(store)


MANAGE_EDIT = _manage("manage_edit", "Edit…", k.DEFAULT, "edit")
MANAGE_TEST = _manage("manage_test", lambda store: "Testing…" if store.read("manage.testing") else "Test", k.DEFAULT,
                      "test", disabled=_test_reason)
MANAGE_BOOTSTRAP = _manage("manage_bootstrap", "Bootstrap…", k.DEFAULT, "bootstrap")
MANAGE_STORAGE = _manage(
    "manage_storage", "Storage…", k.DEFAULT, "storage",
    "See the run and dataset folders this host holds, what project each came from, and delete them or set them to "
    "expire.")
MANAGE_ZSTACK = _manage(
    "manage_zstack", "Z-stack measurements…", k.DEFAULT, "zstack",
    "Run the measurements the Z-stack work needs from a server with a GPU: Cellpose and Trackastra on stacks, on "
    "the kind of node a run gets. Takes minutes; the results can be copied or saved.")
MANAGE_DELETE = _manage("manage_delete", "Delete", k.DESTRUCTIVE, "delete")
MANAGE_ADD = _manage("manage_add", "Add…", k.PRIMARY, "add", disabled=lambda _store: None)
MANAGE_CLOSE = _manage("manage_close", "Close", k.DEFAULT, "close", disabled=lambda _store: None)


# ── SSH key wizard ───────────────────────────────────────────────────────────────────────────────────────────────

@dataclass
class KeyWizardState:
    """The SSH key wizard: which step it has reached, and what is in flight."""

    #: *Generate key* is working (checking, replacing, generating).
    generating: bool = False
    #: Step 2 has its command (a key exists), so Copy and Verify are offered.
    step2: bool = False
    #: The ssh probe of *Verify* is in flight.
    verifying: bool = False
    #: A verify has passed: the key can be taken back to the form.
    verified: bool = False
    #: Copy was just pressed (its label reads *Copied* for two seconds).
    copied: bool = False


def _no_key_yet(store) -> str | None:
    return None if store.read("keywizard.step2") else "Generate the key first."


def _verify_reason(store) -> str | None:
    if store.read("keywizard.verifying"):
        return "Verifying…"
    return _no_key_yet(store)


KEY_GENERATE = ControlSpec(
    id="keywizard_generate", kind=k.ACTION, label="Generate key", button=k.DEFAULT, place=_FOOT,
    disabled=lambda store: "Working on the key…" if store.read("keywizard.generating") else None,
    on_press=lambda store: store.press("generate"))
KEY_COPY = ControlSpec(
    id="keywizard_copy", kind=k.ACTION, button=k.DEFAULT, place=_FOOT, disabled=_no_key_yet,
    label=lambda store: "Copied" if store.read("keywizard.copied") else "Copy",
    on_press=lambda store: store.press("copy"))
KEY_VERIFY = ControlSpec(
    id="keywizard_verify", kind=k.ACTION, label="I ran the command — verify now", button=k.DEFAULT, place=_FOOT,
    disabled=_verify_reason, on_press=lambda store: store.press("verify"))
KEY_USE = ControlSpec(
    id="keywizard_use", kind=k.ACTION, label="Use this key", button=k.PRIMARY, place=_FOOT,
    disabled=lambda store: None if store.read("keywizard.verified") else "Verify the key first.",
    on_press=lambda store: store.press("use"))
KEY_CLOSE = ControlSpec(id="keywizard_close", kind=k.ACTION, label="Close", button=k.DEFAULT, place=_FOOT,
                        on_press=lambda store: store.press("close"))
