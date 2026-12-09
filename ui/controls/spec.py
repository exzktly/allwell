"""What a control is, as data: one :class:`ControlSpec` per control, never a widget.

A page used to build each of its controls by hand — create, parent, connect, register, and push its value in and
read it back under ``blockSignals`` — once per home the control could live in (the band, an inspector page, the
phone's Controls sheet, a form card, a dialog). A spec says what the control *is*: its kind, its label, the state
path it is bound to, where it is placed, when it is shown and enabled (and why not), and its help. The builder
(:mod:`ui.controls.build`) renders a spec into whichever home asks for it, and the binding layer
(:mod:`ui.controls.binding`) keeps every rendered control on its state. Moving a control is changing its
:class:`Placement`; adding one is adding a spec.

The design language's rules for choosing a control (``_Docs/Markdowns/ARCHITECTURE.md`` §8, *Choosing a control*
and *The four button kinds*) are checked here, when a spec is made, so a page cannot be written that breaks them:

* a **switch** only where the change takes effect at once and only in an inspector row — a switch placed on a
  band, a form card or a dialog is refused; a **checkbox** is for a setting a later command applies;
* a **segmented** control holds two to five choices; more is a pop-up (``choice``);
* an **action** is one of the four button kinds;
* a label is sentence case's mechanical half: no trailing colon, and "…" rather than "...".

Qt-free: a spec names kinds and placements as strings, and its predicates are plain callables of the page's
*store* (:class:`ui.controls.binding.Store`), the one object that reads and writes the page's state. Tests and the
measured layout checks read specs without building a widget.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

# ── kinds ───────────────────────────────────────────────────────────────────

#: An on/off setting that takes effect at once; inspector rows only.
SWITCH = "switch"
#: An on/off setting applied by a later command (Run, Export, Create).
CHECKBOX = "checkbox"
#: One of many, as a pop-up.
CHOICE = "choice"
#: One of two to five closely related choices, labelled with nouns.
SEGMENTED = "segmented"
#: Which view of a page is on screen — a row of tabs (``widgets.view_tabs.ViewTabs``), never a segmented control:
#: the design language keeps a segmented control for a value that changes what the page computes.
TABS = "tabs"
#: A line of text.
TEXT = "text"
#: A whole number in a range.
NUMBER = "number"
#: A folder or file on disk, typed or browsed for.
PATH = "path"
#: A low and a high bound.
RANGE = "range"
#: Any subset of a list.
MULTI = "multi"
#: A row reading ``Label: summary ›`` that opens a page of its own.
PAGE_ROW = "page_row"
#: A command.
ACTION = "action"

KINDS = (SWITCH, CHECKBOX, CHOICE, SEGMENTED, TABS, TEXT, NUMBER, PATH, RANGE, MULTI, PAGE_ROW, ACTION)
#: The kinds that hold a value bound to state (an action and a page row hold none).
VALUED = frozenset({SWITCH, CHECKBOX, CHOICE, SEGMENTED, TABS, TEXT, NUMBER, PATH, RANGE, MULTI})

# ── the four button kinds (``ui.buttons``, spelled here so this module stays Qt-free) ───────────────────────

PRIMARY = "primary"
DEFAULT = "default"
QUIET = "quiet"
DESTRUCTIVE = "destructive"
BUTTON_KINDS = (PRIMARY, DEFAULT, QUIET, DESTRUCTIVE)

# ── homes ───────────────────────────────────────────────────────────────────

#: A Review page's one-row band, the label above each control.
BAND = "band"
#: The inspector's Data, Appearance and Detail pages, in a named section.
DATA = "data"
APPEARANCE = "appearance"
DETAIL = "detail"
#: A form page's card (Analyze, a Datasets tool): a label column and the field, in a named card.
CARD = "card"
#: A dialog's body (a form grid) and its foot row of commands.
DIALOG_BODY = "dialog_body"
DIALOG_FOOT = "dialog_foot"
#: The window's own chrome — the title bar, the rail's section list, the phone's strip — whose controls are custom
#: widgets the shell builds itself and adopts into its binder (``ui.shell_controls``).
SHELL = "shell"

HOMES = (BAND, DATA, APPEARANCE, DETAIL, CARD, DIALOG_BODY, DIALOG_FOOT, SHELL)
#: The homes that are rows of an inspector page: the only ones a switch may live in.
INSPECTOR_HOMES = frozenset({DATA, APPEARANCE, DETAIL})

#: A segmented control's bounds (ARCHITECTURE.md §8: "two to about five").
SEGMENTED_MIN, SEGMENTED_MAX = 2, 5


@dataclass(frozen=True)
class Placement:
    """Where a control lives. *home* is one of :data:`HOMES`; *section* names the inspector section or the form
    card it is in (empty on the band and the dialog foot); *group* puts controls that read as one setting into one
    row or flow item (the well and the timepoint of the Where item; a moving average's kind and its window)."""

    home: str
    section: str = ""
    group: str = ""

    def __post_init__(self) -> None:
        if self.home not in HOMES:
            raise ValueError(f"{self.home!r} is not a home; the homes are {HOMES}")


def band(group: str = "") -> Placement:
    return Placement(BAND, "", group)


def data(section: str, group: str = "") -> Placement:
    return Placement(DATA, section, group)


def appearance(section: str, group: str = "") -> Placement:
    return Placement(APPEARANCE, section, group)


def card(section: str, group: str = "") -> Placement:
    return Placement(CARD, section, group)


def shell(section: str, group: str = "") -> Placement:
    return Placement(SHELL, section, group)


@dataclass(frozen=True)
class Option:
    """One entry of a choice, a segmented control or a multi-select: the *value* the state holds, the *label* a
    reader sees, whether it can be chosen now, and its tooltip (the reason, when it cannot)."""

    value: Any
    label: str
    enabled: bool = True
    tip: str = ""
    #: A rule drawn between entries of a choice (``QComboBox.insertSeparator``): never selectable, never a value. It
    #: carries no value and no label; make one with :func:`separator`. A choice (``CHOICE``) only.
    separator: bool = False
    #: A caption over the entries that follow it (a family of columns): never selectable, never a value, never
    #: written. It carries a label and no value; make one with :func:`heading`. A choice (a disabled row of the combo)
    #: or a multi-select (a caption among the check rows) only.
    heading: bool = False


def separator() -> Option:
    """The rule between two groups of a choice's entries."""
    return Option(None, "", separator=True)


def heading(label: str) -> Option:
    """A caption over the entries that follow it."""
    return Option(None, label, heading=True)


#: What a predicate or a provider receives: the page's store (``ui.controls.binding.Store``).
Store = Any
Options = Sequence[Option] | Callable[[Store], Sequence[Option]]
Text = str | Callable[[Store], str]


def _no_reason(_store: Store) -> str | None:
    return None


def _always(_store: Store) -> bool:
    return True


@dataclass(frozen=True)
class ControlSpec:
    """One control, as data.

    * *id* — unique on its page; the rendered widget carries it as its ``specId`` property.
    * *kind* — one of :data:`KINDS`.
    * *label* — what the control is called, shown outside it (above it on a band, in the label column of a form,
      in the text of a checkbox or switch). Sentence case, no colon. A function of the store when what the control
      means changes with the page's state; the binder re-reads it on every refresh.
    * *bind* — the state path the control reads and writes (``"nanowell.metric"``), resolved by the page's store.
      Empty only for an action and a page row.
    * *place* — :class:`Placement`.
    * *options* — the entries of a choice, segmented control or multi-select: a sequence, or a function of the store
      for entries that follow the data.
    * *visible* — whether the control is offered now; hidden, never greyed, where the page has no use for it.
    * *disabled* — the reason the control cannot be used now, or ``None`` when it can. A greyed control always says
      why: the reason is shown after its tooltip.
    * *tooltip*, *help* — the control's own help: hover text, and a line under it in a form card.
    * *button* — an action's kind, one of :data:`BUTTON_KINDS`.
    * *minimum*, *maximum*, *step* — a number's range and step; *decimals* above 0 makes the number a decimal one,
      its value a float. *step*, *minimum* and *decimals* may each be a function of the store, for a number whose
      meaning follows the page's state (the Plotting band's ON cutoff: a spot count from −1 in whole numbers, an
      intensity from 0 to one decimal place); a number whose *decimals* follow the store is always a decimal box and
      holds a float, rounded to the places in force, and the binder sets its range and places before its value.
    * a *path* is a ``widgets.path_field.PathField`` — the field draws its own label — given ``extra["pick"]`` (a
      ``Picker``; a folder picker by default) and, optionally, ``extra["validator"]``.
    * *placeholder* — what an empty text field reads.
    * *summary* — a page row's value (``"3 of 12"``), a function of the store.
    * *on_press* — what an action or a page row does, a function of the store.
    * *commit* — when a text field writes: ``"finish"`` (Enter or leaving the field), ``"change"`` (each edit) ``"set"`` (every change of the text, typed or set from code: a field a restore also writes) or ``"enter"`` (Enter only: a field
      whose value is a command, such as an address to go to, that must not fire when focus merely moves on).
    * *to_text* / *from_text* — a text field's conversion between its state value and what it shows.
    * *compact* — a choice that sizes to its current entry (``widgets.labeled_combo.unlabelled``) rather than to
      its widest.
    * *extra["owns_tooltip"]* — a widget that words its own tooltip (a status indicator, a toggle that says what it is
      now): the binder leaves its tooltip alone. *extra["owns_enabled"]* — a widget whose owner enables and disables it
      (the phone strip's buttons, which a page may have nothing for): the binder leaves that alone too.
    * *max_width* — a ceiling on the control's width at the desk, in desk pixels. Phone layout scales it with the
      type and never lets it fall under the touch floor (``theme.hold_desk_ceiling``).
    * *refresh_on_open* — a choice whose entries follow data that fires no event (the wells and timepoints a
      dataset holds): re-list its options and re-read its value from the store each time its popup opens, unless the
      popup is already showing.
    * *registry* — the name the page has always registered the widget under (``ctx.widgets``), kept while other
      code still reaches the widget by name.
    * *trailing* — on a band, pin the item to the end of the scope zone (``ControlBand.add_scope(trailing=True)``).
    * *label_hidden* — the written reason a control's label is not drawn beside it (its value names it, as the
      moving average's kind does: "Moving average" / "Centred average"); empty means the label is shown.
    """

    id: str
    kind: str
    label: Text
    place: Placement
    bind: str = ""
    options: Options | None = None
    visible: Callable[[Store], bool] = _always
    disabled: Callable[[Store], str | None] = _no_reason
    tooltip: Text = ""
    help: str = ""  # noqa: A003 — the word a reader uses
    button: str = ""
    minimum: float | Callable[[Store], float] = 0
    maximum: float = 99
    step: float | Callable[[Store], float] = 1
    decimals: int | Callable[[Store], int] = 0
    placeholder: str = ""
    summary: Callable[[Store], str] | None = None
    on_press: Callable[[Store], object] | None = None
    commit: str = "finish"
    to_text: Callable[[Any], str] | None = None
    from_text: Callable[[str], Any] | None = None
    compact: bool = False
    max_width: int = 0
    registry: str = ""
    label_hidden: str = ""
    trailing: bool = False
    refresh_on_open: bool = False
    extra: dict = field(default_factory=dict, compare=False, hash=False)

    def __post_init__(self) -> None:
        problems = spec_problems(self)
        if problems:
            raise ValueError(f"control spec {self.id!r}: " + "; ".join(problems))

    @property
    def valued(self) -> bool:
        return self.kind in VALUED

    def label_for(self, store: Store | None = None) -> str:
        """The label as it reads now: a label that names what a control means in the page's present state (a
        picker that is *Pair by* for a paired test and *Factor* for a two-way one) is a function of the store."""
        if callable(self.label):
            return str(self.label(store)) if store is not None else ""
        return self.label

    def tooltip_for(self, store: Store) -> str:
        return self.tooltip(store) if callable(self.tooltip) else self.tooltip

    def options_for(self, store: Store) -> list[Option]:
        if self.options is None:
            return []
        return list(self.options(store) if callable(self.options) else self.options)

    def step_for(self, store: Store) -> float:
        step = self.step(store) if callable(self.step) else self.step
        return float(step) if self.decimals_for(store) else int(step)

    def minimum_for(self, store: Store) -> float:
        """A number's minimum as it is now (a function of the store, or the spec's own)."""
        return float(self.minimum(store)) if callable(self.minimum) else self.minimum

    def decimals_for(self, store: Store) -> int:
        """A number's decimal places as they are now (a function of the store, or the spec's own)."""
        return int(self.decimals(store)) if callable(self.decimals) else self.decimals

    @property
    def bounds_follow_store(self) -> bool:
        """Whether a number's minimum or decimal places are read from the store, so the binder sets them on every
        refresh, before the value (a value set first would be clamped to the range it is leaving)."""
        return callable(self.minimum) or callable(self.decimals)


def spec_problems(spec: ControlSpec) -> list[str]:
    """Every way *spec* breaks the design language's rules for a control, or ``[]``."""
    out: list[str] = []
    if not spec.id:
        out.append("has no id")
    if spec.kind not in KINDS:
        out.append(f"{spec.kind!r} is not a kind; the kinds are {KINDS}")
        return out
    if spec.kind == SWITCH and spec.place.home not in INSPECTOR_HOMES:
        out.append("a switch takes effect at once and lives only in an inspector row; a setting a later command "
                   "applies is a checkbox")
    if spec.kind == ACTION:
        if spec.button not in BUTTON_KINDS:
            out.append(f"an action is one of the four button kinds {BUTTON_KINDS}, not {spec.button!r}")
        if spec.on_press is None:
            out.append("an action does nothing without on_press")
    elif spec.button:
        out.append("only an action has a button kind")
    if spec.kind == PAGE_ROW and spec.on_press is None:
        out.append("a page row opens its page through on_press")
    if spec.valued and not spec.bind:
        out.append("a control that holds a value is bound to a state path")
    if not spec.valued and spec.bind:
        out.append(f"a {spec.kind} holds no value to bind")
    if spec.kind == SEGMENTED and not callable(spec.options):
        n = len(spec.options or ())
        if not SEGMENTED_MIN <= n <= SEGMENTED_MAX:
            out.append(f"a segmented control holds {SEGMENTED_MIN} to {SEGMENTED_MAX} choices, not {n}; more is a "
                       "pop-up (choice)")
    if spec.kind in (CHOICE, SEGMENTED, MULTI) and spec.options is None:
        out.append(f"a {spec.kind} needs options")
    if spec.kind != CHOICE and spec.options is not None and not callable(spec.options) and any(
            o.separator for o in spec.options):
        out.append(f"a separator is a rule between a choice's entries, not an entry of a {spec.kind}")
    if spec.kind not in (CHOICE, MULTI) and spec.options is not None and not callable(spec.options) and any(
            o.heading for o in spec.options):
        out.append(f"a heading captions the entries of a choice or a multi-select, not those of a {spec.kind}")
    if spec.bounds_follow_store and spec.kind != NUMBER:
        out.append("only a number has a minimum and decimal places to read from the store")
    if spec.refresh_on_open and spec.kind != CHOICE:
        out.append("only a choice re-lists its entries when its popup opens")
    if spec.commit not in ("finish", "change", "set", "enter"):
        out.append(f"commit is 'finish', 'change', 'set' or 'enter', not {spec.commit!r}")
    if callable(spec.label):
        return out              # a label read from the store is checked where it is drawn (``spec_labels_clipped``)
    label = spec.label.strip()
    if not label:
        out.append("has no label (an unlabelled control still has a name: give it one and say why it is hidden)")
    if label.endswith(":"):
        out.append("a label has no colon")
    if "..." in label:
        out.append('a label writes "…", not "..."')
    return out


def by_id(specs: Sequence[ControlSpec]) -> dict[str, ControlSpec]:
    """*specs* by id, refusing a page whose ids are not unique."""
    out: dict[str, ControlSpec] = {}
    for spec in specs:
        if spec.id in out:
            raise ValueError(f"two controls share the id {spec.id!r}")
        out[spec.id] = spec
    return out


def in_home(specs: Sequence[ControlSpec], home: str, section: str | None = None) -> list[ControlSpec]:
    """The specs placed in *home* (and *section*, when given), in page order."""
    return [s for s in specs if s.place.home == home and (section is None or s.place.section == section)]
