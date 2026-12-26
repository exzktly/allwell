"""A page's settings as an agent sees them, read off the page's own control specs.

A page of the app describes each of its controls once, as a ``ControlSpec`` (``ui/controls/spec.py``): its name, label,
choices, range, when it is shown and why it is greyed. :class:`Settings` offers those to an agent and writes values
through the page's own store, so a control added to a page, a new choice or another range reaches the agent with nothing
to change here. No setting is listed by hand; what is written down by hand is only what an agent may *not* set, and why.

A page is made of :class:`Source`\\ s: some specs and the store they read and write. Two things are said beside them, by
spec id: ``fields`` (the request has a field of its own for it) and ``withheld`` (with the reason).

**Nothing is accepted and then ignored.** :meth:`Settings.apply` writes what can be written, in the page's order whatever
order the values came in, until nothing more changes, because one setting can reveal another, limit it or reset it. What
is then hidden, greyed, unknown to its list or no longer reads what was asked is refused, in the app's words.
"""

from __future__ import annotations

import difflib
import math
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from agent.protocol import Refused
from ui.controls import spec as k
from ui.controls.spec import ControlSpec

#: The most choices one setting lists. The rest are counted, and every one of them is accepted.
MAX_CHOICES = 60
#: Where a value came from.
REQUEST, DATASET, APP = "the request", "the dataset", "the app"
#: What a listing by names alone says of the rest.
_PLAIN = (str, int, float, bool)


@dataclass(frozen=True)
class Source:
    """Some of a page's specs, and the store that reads and writes them."""

    specs: Callable[[], Iterable[ControlSpec]]
    store: Any
    #: The app's reason for a spec it does not show, where the page keeps one; ``""`` when it does not.
    why_hidden: Callable[[ControlSpec], str] = lambda _spec: ""
    #: Why this page never has a control that its specs describe for other pages, or ``""``. Such a one is not listed.
    absent: Callable[[ControlSpec], str] = lambda _spec: ""
    #: Why this page has no use for a spec that is shown all the same (another mode's controls), or ``""``.
    no_use: Callable[[ControlSpec], str] = lambda _spec: ""
    #: Why this page cannot give a spec one of its values, or ``""``.
    refuses: Callable[[ControlSpec, Any], str] = lambda _spec, _value: ""
    #: The lowest and highest a range (``spec.RANGE``) can be given now, for a page that knows; ``None`` for the spec's own.
    bounds: Callable[[ControlSpec], tuple[int, int] | None] = lambda _spec: None
    #: A figure of several panels: ``names(spec)`` is ``{panel: what it shows}`` for those *spec* can be set on alone, and
    #: ``on(name)`` is a context in which the store reads and writes that panel.
    panels: Any = None


class Setting:
    """One control of the page: its spec, on the store that holds its value."""

    def __init__(self, spec: ControlSpec, source: Source) -> None:
        self.spec, self.source, self.store = spec, source, source.store
        self.name = spec.id

    @property
    def group(self) -> str:
        place = self.spec.place
        return place.section or {k.BAND: "What is plotted"}.get(place.home, place.home)

    def label(self) -> str:
        return self.spec.label_for(self.store)

    def panels(self) -> dict[str, str]:
        return self.source.panels.names(self.spec) if self.source.panels is not None else {}

    # ── what it holds ──────────────────────────────────────────────────────

    def held(self) -> Any:
        return self.store.read(self.spec.bind)

    def said(self, held: Any = ...) -> Any:
        """A held value in the form an agent gives it."""
        held = self.held() if held is ... else held
        spec = self.spec
        if spec.options is not None:
            options = {_key(o.value): o for o in self._choices()}
            if spec.kind == k.MULTI:
                return [_name_of(options.get(_key(v)), v) for v in held or ()]
            return _name_of(options.get(_key(held)), held)
        if _is_order(held):
            return [token for token, _label in held]
        if spec.kind == k.TEXT:
            return spec.to_text(held) if spec.to_text is not None else str(held if held is not None else "")
        if spec.kind == k.RANGE and (held is None or self._bounds()):
            return None if held is None else list(held)
        if spec.kind == k.RANGE:
            return [float(end) for end in held] if all(map(_finite, held)) else []
        if spec.kind == k.NUMBER and not self.spec.decimals_for(self.store):
            return int(held) if _finite(held) else None
        return (float(held) if _finite(held) else None) if spec.kind == k.NUMBER else held

    def _bounds(self) -> tuple[int, int] | None:
        """The first and the last there are of what a range counts; ``None`` for a range of measured values."""
        return self.source.bounds(self.spec)

    def reads(self, said: Any) -> dict:
        """``{"reads": the label}`` for a choice whose value is not the words the app shows for it."""
        if self.spec.options is None or self.spec.kind == k.MULTI:
            return {}
        label = next((o.label for o in self._choices() if _name_of(o) == said), said)
        return {} if label == said else {"reads": label}

    # ── whether it can be set ──────────────────────────────────────────────

    def why_not(self) -> str:
        """Why it cannot be set as the page is now, or ``""``."""
        if unused := self.source.no_use(self.spec):
            return unused
        watched = _Watched(self.store)
        if not self.spec.visible(watched):
            return self.source.why_hidden(self.spec) or self._why_hidden(watched)
        return self.spec.disabled(self.store) or ""

    def _why_hidden(self, watched: _Watched) -> str:
        """A spec states when it is shown and not in words, so the settings it asked about are named."""
        asked = [f"{path.rsplit('.', 1)[-1]} is {value!r}" for path, value in watched.asked.items()]
        return ("All-Well does not show it while " + " and ".join(asked) + "." if asked
                else "All-Well does not show it here.")

    # ── what an agent gives ────────────────────────────────────────────────

    def read_given(self, given: Any) -> Any:
        """*given* as the store takes it, or :class:`Refused` with what it takes."""
        spec = self.spec
        if spec.options is not None:
            if spec.kind != k.MULTI:
                return self._chosen(given)
            if not isinstance(given, list):
                raise self._takes("a list", given)
            return [self._chosen(v) for v in given]
        if _is_order(held := self.held()):
            return self._ordered(held, given)
        if spec.kind in (k.SWITCH, k.CHECKBOX):
            if not isinstance(given, bool):
                raise self._takes("true or false", given)
            return given
        if spec.kind == k.NUMBER:
            return self._number(given)
        if spec.kind == k.RANGE:
            return self._whole_range(given) if self._bounds() else self._open_range(given)
        if spec.kind == k.TEXT:
            if isinstance(given, bool) or not isinstance(given, (str, int, float)):
                raise self._takes("text", given)
            text = given.strip() if isinstance(given, str) else f"{given:.12g}"
            problem = spec.extra["problem"](text) if "problem" in spec.extra else None
            if problem:
                raise Refused(f"{self.name} cannot be {given!r}: {problem}")
            value = spec.from_text(text) if spec.from_text is not None else text
            if text and not self.said(value):
                raise Refused(f"{self.name} cannot be {given!r}: All-Well reads nothing from it.")
            return value
        raise NotImplementedError(f"{self.name}: a {spec.kind} has no form an agent can give")

    def _whole_range(self, given: Any) -> tuple[int, int]:
        """The first and the last of what is counted, such as planes."""
        low, high = self._bounds()
        if isinstance(given, list):         # a client may write a whole number as 2.0
            given = [int(v) if isinstance(v, float) and v.is_integer() else v for v in given]
        if not (isinstance(given, list) and len(given) == 2 and all(type(v) is int for v in given)):
            raise self._takes("the first and the last, as two whole numbers", given)
        if not low <= given[0] <= given[1] <= high:
            raise Refused(f"{self.name} must run from a first to a last between {low} and {high}, not {given!r}.")
        return tuple(given)

    def _open_range(self, given: Any) -> tuple:
        if given == []:
            return None, None
        if not (isinstance(given, list) and len(given) == 2 and all(_finite(v) and not isinstance(v, bool) for v in given)
                and given[0] < given[1]):
            raise self._takes("two rising numbers, [low, high], or [] for automatic", given)
        return tuple(map(float, given))

    def _takes(self, what: str, given: Any) -> Refused:
        return Refused(f"{self.name} takes {what}, not {given!r}.")

    def _number(self, given: Any) -> float:
        spec, store = self.spec, self.store
        if isinstance(given, bool) or not isinstance(given, (int, float)):
            raise self._takes("a number", given)
        low, high, places = spec.minimum_for(store), spec.maximum, spec.decimals_for(store)
        if not low <= given <= high:
            raise Refused(f"{self.name} must be from {low:g} to {high:g}, not {given:g}.")
        if not math.isclose(round(given, places), given, rel_tol=0, abs_tol=1e-9):
            raise Refused(f"{self.name} takes {f'at most {places} decimal places' if places else 'a whole number'}, "
                          f"not {given:g}.")
        return float(given) if places else int(given)

    def _choices(self) -> list:
        return [o for o in self.spec.options_for(self.store) if not (o.separator or o.heading)]

    def _chosen(self, given: Any) -> Any:
        """The choice *given* names: by its value or its label, exactly, else by a label that differs only in case."""
        choices = self._choices()
        hits = [o for o in choices if _is_same(o.value, given)] or [o for o in choices if o.label == given]
        if not hits and isinstance(given, (int, float)) and not isinstance(given, bool):
            hits = [o for o in choices if o.value == f"{given:g}"]
        if not hits and isinstance(given, str):
            hits = [o for o in choices if o.label.casefold() == given.casefold()]
        if len(hits) > 1:
            raise Refused(f"{self.name} has {len(hits)} choices called {given!r}.")
        if not hits:
            # By label, which is accepted too and says more where the value is an id; the listing has both.
            raise _unknown(f"choice of {self.name}", given, [o.label or str(_name_of(o)) for o in choices if o.enabled])
        if not hits[0].enabled:
            raise Refused(f"{self.name} cannot be {given!r} now. {hits[0].tip}".strip())
        if refused := self.source.refuses(self.spec, hits[0].value):
            raise Refused(f"{self.name} cannot be {given!r}: {refused}")
        return hits[0].value

    def _ordered(self, held: list, given: Any) -> list:
        """The rows of an order list with those *given* names first, in that order."""
        if not isinstance(given, list):
            raise self._takes("a list of names, first to last", given)
        rows = {token: (token, label) for token, label in held}
        for name in given:
            if name not in rows:
                raise _unknown(f"name in {self.name}", name, list(rows))
        if len(set(given)) != len(given):
            raise Refused(f"{self.name} names one of them twice.")
        return [rows[name] for name in given] + [row for token, row in rows.items() if token not in given]

    # ── writing ────────────────────────────────────────────────────────────

    def write(self, value: Any) -> None:
        self.store.write(self.spec.bind, value)

    def write_on(self, panel: str | None, value: Any) -> None:
        """:meth:`write` for one *panel* of the figure, or for all of it."""
        _on(self, panel, lambda: self.write(value))

    def holds(self, value: Any) -> bool:
        """Whether it reads *value* now."""
        held = self.held()
        if self.spec.kind == k.MULTI:
            return {_key(v) for v in held or ()} == {_key(v) for v in value}
        if self.spec.kind == k.RANGE:
            return self.said(held or self._bounds()) == self.said(value)
        if self.spec.kind == k.TEXT and not _is_order(held):
            return _same_text(self.said(held), self.said(value))
        return _is_same(held, value)

    # ── describing ─────────────────────────────────────────────────────────

    def described(self, default: Any) -> dict:
        spec, store = self.spec, self.store
        out: dict[str, Any] = {"name": self.name, "label": self.label(), "kind": spec.kind, "value": (now := self.said()),
                               **self.reads(now), "default": default}
        if words := " ".join(" ".join(str(t).split()) for t in (spec.tooltip_for(store), spec.help) if t):
            out["help"] = words
        if spec.options is not None:
            choices = self._choices()
            out["choices"] = [_choice(o) for o in choices[:MAX_CHOICES]]
            if len(choices) > MAX_CHOICES:
                out["choices_not_listed"] = len(choices) - MAX_CHOICES
        if spec.kind == k.NUMBER:
            out |= {"minimum": spec.minimum_for(store), "maximum": spec.maximum, "decimals": spec.decimals_for(store)}
        if spec.kind == k.RANGE:
            if bounds := self._bounds():
                out["minimum"], out["maximum"] = bounds
        if len(panels := self.panels()) > 1:
            out["panels"] = panels
        if why := self.why_not():
            out["not_now"] = why
        return out


class _Watched:
    """A store that notes what a predicate reads off it."""

    def __init__(self, store: Any) -> None:
        self._store = store
        self.asked: dict[str, Any] = {}

    def read(self, path: str) -> Any:
        self.asked[path] = self._store.read(path)
        return self.asked[path]

    def __getattr__(self, name: str) -> Any:
        return getattr(self._store, name)


def _finite(value: Any) -> bool:
    return isinstance(value, (int, float)) and math.isfinite(value)


def _key(value: Any) -> Any:
    """*value* as something that can be looked up, a ``bool`` never being the number it equals."""
    return (type(value) is bool, value)


def _is_same(a: Any, b: Any) -> bool:
    if isinstance(a, bool) != isinstance(b, bool):
        return False
    if isinstance(a, float) or isinstance(b, float):
        return _finite(a) and _finite(b) and math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-9)
    return bool(a == b)


def _same_text(a: str, b: str) -> bool:
    """Whether two texts are one, or are one number written two ways."""
    if a == b:
        return True
    try:
        return math.isclose(float(a), float(b), rel_tol=1e-9)
    except ValueError:
        return False


def _is_order(held: Any) -> bool:
    """Whether a text setting is a list of ``(token, label)`` rows to put in order (the draw orders)."""
    return isinstance(held, list) and all(isinstance(row, tuple) and len(row) == 2 for row in held)


def _name_of(option, value: Any = None) -> Any:
    """How a choice is given: its value where that is a plain one, else its label."""
    if option is None:
        return value if isinstance(value, _PLAIN) else None
    return option.value if isinstance(option.value, _PLAIN) and option.value != "" else option.label


def _choice(option) -> Any:
    name = _name_of(option)
    said = name if name == option.label else {"value": name, "label": option.label}
    if option.enabled:
        return said
    return {**(said if isinstance(said, dict) else {"value": said}), "not_now": option.tip}


def _unknown(what: str, given: Any, offered: list[str]) -> Refused:
    near = difflib.get_close_matches(str(given), offered, n=5, cutoff=0.4)
    said = f"Closest: {', '.join(near)}." if near else f"Available: {', '.join(offered[:MAX_CHOICES]) or 'none'}."
    return Refused(f"Unknown {what} {given!r}. {said}", offered[:MAX_CHOICES])


@dataclass
class Settings:
    """What an agent can set on one page.

    *sources* is asked again at each step, because a setting can change which specs the page has.
    """

    #: What the page is called in a refusal: ``Bar Plots``.
    page: str
    sources: Callable[[], Iterable[Source]]
    #: ``{spec id: the field of the request that sets it}``.
    fields: Mapping[str, str] = field(default_factory=dict)
    #: ``{spec id: why an agent does not set it}``.
    withheld: Mapping[str, str] = field(default_factory=dict)
    #: What a setting that has no use now is refused for.
    where: str = "on this figure"

    def every(self) -> dict[str, Setting]:
        """Every control of the page that holds a value, offered or not, in the page's order."""
        found: dict[str, Setting] = {}
        for source in self.sources():
            for spec in source.specs():
                if not spec.valued:
                    continue
                if spec.id in found:
                    raise ValueError(f"{self.page}: two controls are called {spec.id!r}, so neither can be named")
                found[spec.id] = Setting(spec, source)
        return found

    def offered(self) -> dict[str, Setting]:
        return {n: s for n, s in self.every().items()
                if n not in self.fields and n not in self.withheld and not s.source.absent(s.spec)}

    def values(self) -> dict[str, Any]:
        """Each offered setting's value now."""
        return {name: setting.said() for name, setting in self.offered().items()}

    # ── listing ────────────────────────────────────────────────────────────

    def groups(self) -> list[dict]:
        """The groups, each with its settings' names and labels."""
        out: dict[str, list] = {}
        for setting in self.offered().values():
            out.setdefault(setting.group, []).append({"name": setting.name, "label": setting.label()})
        return [{"group": group, "settings": settings} for group, settings in out.items()]

    def in_group(self, group: str, defaults: Mapping[str, Any]) -> list[dict]:
        offered = self.offered()
        names = list(dict.fromkeys(s.group for s in offered.values()))
        hit = next((g for g in names if g.casefold() == group.strip().casefold()), None)
        if hit is None:
            raise _unknown(f"group of {self.page} settings", group, names)
        return [s.described(defaults.get(n)) for n, s in offered.items() if s.group == hit]

    def listed(self, group: str | None, defaults: Mapping[str, Any]) -> dict:
        """The names of every group, or with *group* everything about the settings of that one."""
        if group is not None:
            return {"settings": self.in_group(group, defaults)}
        every = self.every()
        return {"groups": self.groups(), "set_by_a_field": {n: said for n, said in self.fields.items() if n in every},
                "note": "Ask again with one of these groups for its settings' values, choices, ranges and help."}

    # ── applying ───────────────────────────────────────────────────────────

    def need_offered(self, given: Mapping[str, Any]) -> None:
        """Refuse a name that is set elsewhere, that cannot be set, or that the page does not have, saying which."""
        every, offered = self.every(), self.offered()
        for name in given:
            if name in self.fields:
                raise Refused(f"{name} is set by the request's own {self.fields[name]}, not in settings.")
            if name in self.withheld:
                raise Refused(f"{name} cannot be set here: {self.withheld[name]}")
            if name not in every:
                raise _unknown(f"setting of {self.page}", name, list(offered))
            if name not in offered:
                raise Refused(f"{self.page} has no {name}: {every[name].source.absent(every[name].spec)}")

    def apply(self, given: Mapping[str, Any]) -> None:
        """Write *given* onto the page, or refuse. A refusal can leave part of it written: the caller puts it all back."""
        for _round in range(len(given) + 2):
            if not self._write_once(given):
                break
        self.need_held(given)

    def _write_once(self, given: Mapping[str, Any]) -> bool:
        wrote = False
        offered = self.offered()
        # A value for some panels goes after one for all of them, which takes the panels' own away.
        for name in sorted((n for n in offered if n in given), key=lambda n: isinstance(given[n], dict)):
            setting = offered[name]
            if setting.why_not():
                continue
            try:
                missing = [(panel, value) for panel, value in _parts(setting, given[name])
                           if not _on(setting, panel, lambda s=setting, v=value: s.holds(v))]
            except Refused:
                continue                # what it takes can depend on a setting still to be written
            for panel, value in missing:
                setting.write_on(panel, value)
                wrote = True
        return wrote

    def need_held(self, given: Mapping[str, Any]) -> None:
        """Refuse when a setting of *given* cannot be set as the page is now, or does not read what was asked."""
        self.need_offered(given)        # asked last: a setting can add others (a longer grid has more rows to name)
        offered = self.offered()
        for name, asked in given.items():
            setting = offered[name]
            if why := setting.why_not():
                raise Refused(f"{name} ({setting.label()}) cannot be set {self.where}: {why}")
            for panel, value in _parts(setting, asked):
                if not _on(setting, panel, lambda s=setting, v=value: s.holds(v)):
                    reads = _on(setting, panel, setting.said)
                    beside = [n for n in given if n != name]
                    raise Refused(f"{name} was asked to be {asked!r} and reads {reads!r}" + (
                        f" once {', '.join(beside)} {'is' if len(beside) == 1 else 'are'} set too: they cannot hold "
                        "together." if beside else ", so All-Well did not take it."))

    # ── saying what is in force ────────────────────────────────────────────

    def not_default(self, given: Mapping[str, Any], defaults: Mapping[str, Any],
                    before: Mapping[str, Any]) -> list[dict]:
        """Each setting that is not at its default, or that *given* moved, with where it came from. *before* is what each
        read without *given*: a setting that is not in *given* and was the same before is the dataset's; one that moved followed
        another."""
        out = []
        for name, setting in self.offered().items():
            value, default = setting.said(), defaults.get(name)
            if name in given:
                if isinstance(given[name], dict):
                    value = given[name]
                source = REQUEST
            elif setting.why_not():
                continue
            else:
                source = DATASET if value == before.get(name) else APP
            # One that another setting brought along was in no list of defaults, and as it came it says nothing.
            brought = name not in defaults and name not in given
            # The request's own is said at the default too, where it stands in place of what the dataset has.
            replaces = name in given and name in before and value != before[name]
            if (value != default or replaces) and not brought:
                out.append({"name": name, "label": setting.label(), "value": value, **setting.reads(value),
                            "default": default, "from": source})
        return out


def _parts(setting: Setting, given: Any) -> list[tuple[str | None, Any]]:
    """``(panel, value)`` for each panel *given* names, or ``(None, value)`` for a value for the whole figure."""
    if not isinstance(given, dict):
        return [(None, setting.read_given(given))]
    panels = setting.panels()
    if len(panels) < 2:
        raise Refused(f"{setting.name} has one value for the whole figure, not one per panel.")
    for panel in given:
        if panel not in panels:
            raise _unknown(f"panel of {setting.name}", panel, list(panels))
    return [(panel, setting.read_given(value)) for panel, value in given.items()]


def _on(setting: Setting, panel: str | None, do: Callable[[], Any]) -> Any:
    if panel is None:
        return do()
    with setting.source.panels.on(panel):
        return do()
