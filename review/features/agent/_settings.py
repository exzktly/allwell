"""The settings a request gives, on the figure it asks for: applied, drawn, read back, and said.

The figure is drawn plainly first, which gives every setting its default and leaves the plot's page on screen. The values
are then written on that page through its own stores, as a person's would be, and the page's state becomes the record the
final figure is a replay of. So what is saved is what was drawn. Each value is read again after that replay: one that a
record does not carry is refused rather than lost.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from agent.protocol import Refused

from ._settings_pages import Page


@dataclass
class InForce:
    """The settings of one figure, once it is drawn."""

    page: Page
    given: Mapping[str, Any]
    #: What each setting read, and held, on the figure drawn without any.
    before: dict[str, Any] = field(default_factory=dict)
    _held: dict[str, Any] = field(default_factory=dict)
    #: Those of *given* without which the figure is the same picture.
    idle: list[str] = field(default_factory=list)

    @classmethod
    def on(cls, page: Page, given: Mapping[str, Any]) -> InForce:
        """On the figure as it was drawn without *given*."""
        page.ready()
        offered = page.settings.offered()
        return cls(page, given, {n: s.said() for n, s in offered.items()}, {n: s.held() for n, s in offered.items()})

    @property
    def defaults(self) -> dict[str, Any]:
        return self.before | self.page.known_defaults

    def apply(self) -> None:
        self.page.settings.apply(self.given)

    def draw(self, plain_png: bytes, record: Callable[[], Any], render: Callable[[Any], Any]) -> tuple[Any, Any]:
        """``(record, rendered)`` with the settings in force. *record* describes the page as it is; *render* replays one."""
        self.apply()
        made = record()
        done = render(made)
        self.page.ready()
        try:
            self.page.settings.need_held(self.given)
        except Refused as exc:
            raise Refused(f"All-Well took the settings and drew the figure without one of them. {exc}", exc.available) from exc
        moved = [n for n in self.given if isinstance(self.given[n], dict) or self._now(n) != self.before.get(n)]
        if self.given.keys() == set(moved) and len(moved) == 1:
            self.idle = moved if done.png == plain_png else []
            return made, done
        layout = self.page.grid.layout() if self.page.grid is not None else None
        for name in moved:
            if self._put_back(name) and render(record()).png == done.png:
                self.idle.append(name)
            # A replay of the figure's own record is the state it was drawn from, whatever putting one back moved; the
            # Heat Map's grid is the page's own again, not one the replay brought.
            if layout is not None:
                self.page.grid.put(layout)
            done = render(made)
            self.page.ready()
        self.page.settings.need_held(self.given)
        return made, done

    def _now(self, name: str) -> Any:
        return self.page.settings.offered()[name].said()

    def _put_back(self, name: str) -> bool:
        """Set *name* as it was before; whether that can be done. One another setting brought (a row of a longer grid) has
        no value before, and one that has none to write (a cutoff there was not) has nothing to put back."""
        setting = self.page.settings.offered()[name]
        if name not in self._held or self._held[name] == float("-inf"):
            return False
        for panel in self.given[name] if isinstance(self.given[name], dict) else [None]:
            setting.write_on(panel, self._held[name])
        return True

    def said(self) -> list[dict]:
        """Every setting in force that is not the default, for the answer."""
        rows = self.page.settings.not_default(self.given, self.defaults, self.before)
        for row in rows:
            if row["name"] in self.idle:
                row["changed_nothing"] = True
        return rows
