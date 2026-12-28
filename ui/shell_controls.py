"""The window's own controls as control specs (``ui.controls``) on one shell binder.

The title bar (the Review / Analyze / Datasets bar, Refresh, the presentation toggle, Help and the remote-node
indicator), the rail's section list and the phone strip (☰, Wells, Controls, Share) are custom widgets the shell builds
itself, so each is **adopted** into its spec with its own adapter instead of being re-rendered as a plain kind: its look
and kind are exactly what they were. What the specs add is that the values live on one typed state
(:class:`core.shell_state.ShellState`) and the binder writes them from it and reads them back:

* **Valued controls** — the mode, the presentation toggle, the current section, and the phone's three toggles — are
  written by the user through the binder, which hands the choice to the *action* the owner registered
  (:meth:`ShellControls.on`), and re-read whenever an owner reports what it did (:meth:`ShellControls.note`). A write
  the owner declines (Split View leaving the rail's choice alone) leaves the state as it was, and the control is
  re-read to where it was; no ``blockSignals`` mirror is needed anywhere.
* **Commands** — Refresh, Help, the remote-node indicator and the phone's Share — are ACTION specs over the existing
  handlers. They are icon-only or status buttons an action spec cannot render, so they are adopted.

Left hand-built, and why: the phone strip's page button and ⋯ menu button, which open menus of commands filled each
time they open (the specs have no menu kind); the title bar's history buttons, which belong to ``PageHistory``.

The binder leaves two things to a widget that owns them (``extra["owns_tooltip"]``, ``extra["owns_enabled"]``): a
tooltip the control words itself ("Presentation mode: currently publication", the remote node's status), and a
button the phone shell disables when its page has nothing for it.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from core.panes import PANE_MODES
from core.shell_state import PRESENTATIONS, ShellState
from ui.controls import spec as k
from ui.controls.binding import Binder
from ui.controls.spec import ControlSpec, Option

MODE_LABELS = {"review": "Review", "analyze": "Analyze", "datasets": "Datasets"}

#: The state field each path reads and the action that applies a write of it.
_PATHS = {
    "shell.mode": ("mode", "mode"),
    "shell.present": ("presentation", "presentation"),
    "shell.section": ("section", "section"),
    "shell.navigator": ("navigator_open", "navigator"),
    "shell.wells": ("wells_open", "wells"),
    "shell.controls": ("controls_open", "controls"),
}

_OWNS = {"owns_tooltip": True, "owns_enabled": True}

#: Why a strip button is greyed: the page on show has nothing for it.
NO_SHARE = "This page has nothing to share"
NO_CONTROLS = "This page has no controls"
NO_WELLS = "This page has no wells to pick"


def specs() -> dict[str, ControlSpec]:
    """The shell's controls by key. One spec each, ids ``shell_<key>``."""
    title, rail, phone = k.shell("Title bar"), k.shell("Rail"), k.shell("Phone strip")
    return {
        "mode": ControlSpec(
            id="shell_mode", kind=k.SEGMENTED, label="Mode", place=title, bind="shell.mode",
            options=tuple(Option(m, MODE_LABELS[m]) for m in PANE_MODES), label_hidden="its segments are the modes, each named by its own word",
            extra=dict(_OWNS)),
        "present": ControlSpec(
            id="shell_present", kind=k.CHECKBOX, label="Presentation mode", place=title, bind="shell.present",
            label_hidden="its icon, tooltip and accessible name name it: an icon button carries no caption",
            extra=dict(_OWNS)),
        "refresh": ControlSpec(
            id="shell_refresh", kind=k.ACTION, label="Reload", place=title, button=k.QUIET,
            tooltip="Reload the active dataset", on_press=lambda s: s.run("refresh"), label_hidden="its icon, tooltip and accessible name name it: an icon button carries no caption",
            extra=dict(_OWNS)),
        "help": ControlSpec(
            id="shell_help", kind=k.ACTION, label="Help", place=title, button=k.QUIET,
            tooltip="Open the help drawer", on_press=lambda s: s.run("help"), label_hidden="its icon, tooltip and accessible name name it: an icon button carries no caption",
            extra=dict(_OWNS)),
        "remote": ControlSpec(
            id="shell_remote", kind=k.ACTION, label="Remote nodes", place=title, button=k.QUIET,
            on_press=lambda s: s.run("remote"), label_hidden="its icon, tooltip and accessible name name it: an icon button carries no caption",
            extra=dict(_OWNS)),
        "mcp": ControlSpec(
            id="shell_mcp", kind=k.ACTION, label="MCP", place=title, button=k.QUIET,
            tooltip="MCP: connect Claude to All-Well, and decide what it may use and do", on_press=lambda s: s.run("mcp"),
            label_hidden="its icon, tooltip and accessible name name it: an icon button carries no caption",
            extra=dict(_OWNS)),
        "section": ControlSpec(
            id="shell_section", kind=k.CHOICE, label="Section", place=rail, bind="shell.section",
            options=lambda s: [], extra=dict(_OWNS),
            label_hidden="the rail's rows are the sections, named by their own words"),
        "navigator": ControlSpec(
            id="shell_navigator", kind=k.CHECKBOX, label="Menu", place=phone, bind="shell.navigator",
            label_hidden="its icon, tooltip and accessible name name it: an icon button carries no caption",
            extra=dict(_OWNS)),
        # Wells, Controls and Share are greyed when the page has nothing for them, and say why: the binder owns their
        # enabled state and their tooltip (the reason is appended to it), from what the phone shell reports.
        "wells": ControlSpec(
            id="shell_wells", kind=k.CHECKBOX, label="Wells", place=phone, bind="shell.wells",
            disabled=lambda s: None if s.shell.state.wells_usable else NO_WELLS),
        "controls": ControlSpec(
            id="shell_controls", kind=k.CHECKBOX, label="Controls", place=phone, bind="shell.controls",
            label_hidden="upright it is a glyph alone, named by its tooltip and accessible name; sideways its text says Controls",
            tooltip="Controls", disabled=lambda s: None if s.shell.state.controls_usable else NO_CONTROLS),
        "share": ControlSpec(
            id="shell_share", kind=k.ACTION, label="Share", place=phone, button=k.QUIET,
            tooltip="Share: save the figure, copy it, or save its data", on_press=lambda s: s.run("share"),
            label_hidden="upright it is a glyph alone, named by its tooltip and accessible name",
            disabled=lambda s: None if s.shell.state.share_usable else NO_SHARE),
    }


class ShellStore:
    """The shell state as paths; a write is handed to the action the control's owner registered."""

    def __init__(self, shell: "ShellControls") -> None:
        self.shell = shell

    def read(self, path: str) -> Any:
        field, _action = _PATHS[path]
        value = getattr(self.shell.state, field)
        return value == PRESENTATIONS[1] if path == "shell.present" else value

    def write(self, path: str, value) -> None:
        field, action = _PATHS[path]
        if path == "shell.present":
            value = PRESENTATIONS[1] if value else PRESENTATIONS[0]
        fn = self.shell.actions.get(action)
        if fn is not None:
            fn(value)               # the owner applies it, and notes back what it did
        else:
            self.shell.note(**{field: value})

    def run(self, command: str) -> None:
        fn = self.shell.actions.get(command)
        if fn is not None:
            fn()


class _ButtonAdapter:
    """A plain button: a checkable one is its checked state (``toggled``), any other holds no value (``clicked``)."""

    def __init__(self, button) -> None:
        self.w = button

    def set_options(self, _options) -> None:
        return

    def value(self):
        return bool(self.w.isChecked()) if self.w.isCheckable() else None

    def set_value(self, value) -> None:
        if self.w.isCheckable() and self.w.isChecked() != bool(value):
            self.w.setChecked(bool(value))

    def shown(self):
        return self.value()

    def connect(self, on_user_change) -> None:
        signal = self.w.toggled if self.w.isCheckable() else self.w.clicked
        signal.connect(lambda *_a: on_user_change(self.value()))


class _KeyedAdapter:
    """A widget that offers ``bindingAdapter()`` (``getter, setter, signal``): the mode bar, the rail."""

    def __init__(self, widget) -> None:
        self.w = widget
        self._get, self._set, self._signal = widget.bindingAdapter()

    def set_options(self, _options) -> None:
        return

    def value(self):
        return self._get()

    def set_value(self, value) -> None:
        if value not in (None, "") and self._get() != value:
            self._set(value)

    def shown(self):
        return self._get()

    def connect(self, on_user_change) -> None:
        self._signal.connect(lambda *_a: on_user_change(self._get()))


class ShellControls:
    """The shell's state, its one binder, and the actions its controls' owners registered."""

    def __init__(self) -> None:
        self.state = ShellState()
        self.actions: dict[str, Callable[..., None]] = {}
        self.specs = specs()
        self.binder = Binder(ShellStore(self))

    def on(self, name: str, fn: Callable[..., None]) -> None:
        """Register what the control named *name* does when the user changes it: ``mode``, ``presentation``,
        ``section``, ``navigator``, ``wells``, ``controls`` take the new value; ``refresh``, ``help``, ``remote``, ``mcp``
        and ``share`` take none."""
        self.actions[name] = fn

    def adopt(self, key: str, widget) -> None:
        """Bind the shell's own *widget* to the spec *key*, and show the state in it."""
        adapter = _KeyedAdapter(widget) if hasattr(widget, "bindingAdapter") and key in ("mode", "section") \
            else _ButtonAdapter(widget)
        spec = self.specs[key]
        widget.setProperty("specId", spec.id)
        self.binder.attach(spec, widget, adapter, home=k.SHELL)
        self.binder.refresh()

    def note(self, **fields) -> None:
        """An owner reports what it did (the pane now showing, the section, a sheet opened): the state follows and every
        control is re-read."""
        changed = False
        for name, value in fields.items():
            if getattr(self.state, name) != value:
                setattr(self.state, name, value)
                changed = True
        if changed:
            self.binder.refresh()
