"""What a run's progress says, one frozen dataclass for each kind of event.

:class:`services.pipeline_runner.ProgressTracker` builds these from the pipeline's lines and
``analyze/progress.py`` dispatches on their class. An event also reads as the ``(kind, payload)`` pair that the
runner's queue and an agent's job files carry: it unpacks and indexes as the two and compares equal to them.
:func:`event_from` turns a pair back into its event.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass, fields
from typing import ClassVar, TypeVar

#: Kind name to event class, filled as each class is defined.
_BY_KIND: dict[str, type[ProgressEvent]] = {}


@dataclass(frozen=True, eq=False)
class ProgressEvent:
    """The pair view of an event. A subclass is a frozen dataclass declared with ``eq=False``.

    The payload of a one-field event is that field. Otherwise it is the tuple of the fields, without the
    optional ones left at ``None`` at its end.
    """

    KIND: ClassVar[str]

    def __init_subclass__(cls, **kwargs: object) -> None:
        super().__init_subclass__(**kwargs)
        _BY_KIND[cls.KIND] = cls

    @property
    def payload(self) -> object:
        values = [getattr(self, f.name) for f in fields(self)]
        if len(values) == 1:
            return values[0]
        while values[-1] is None:
            values.pop()
        return tuple(values)

    def __iter__(self) -> Iterator[object]:
        return iter((self.KIND, self.payload))

    def __getitem__(self, index: int) -> object:
        return (self.KIND, self.payload)[index]

    def __eq__(self, other: object) -> bool:
        if isinstance(other, ProgressEvent):
            return tuple(self) == tuple(other)
        return tuple(self) == other if isinstance(other, tuple) else NotImplemented


_EventT = TypeVar("_EventT", bound=ProgressEvent)


def event_of(cls: type[_EventT], payload: object) -> _EventT:
    """The *cls* event whose :attr:`~ProgressEvent.payload` is *payload*; ``TypeError`` when it cannot hold the fields."""
    build: Callable[..., _EventT] = cls
    if len(fields(cls)) == 1:
        return build(payload)
    if not isinstance(payload, (tuple, list)):
        raise TypeError(f"the payload of {cls.__name__} is a tuple of its fields, not {payload!r}")
    return build(*payload)


def event_from(kind: str, payload: object) -> ProgressEvent | None:
    """The event a ``(kind, payload)`` pair stands for; ``None`` for a kind that is not a progress event."""
    cls = _BY_KIND.get(kind)
    return None if cls is None else event_of(cls, payload)


@dataclass(frozen=True, eq=False)
class Workers(ProgressEvent):
    KIND: ClassVar[str] = "workers"
    count: int


@dataclass(frozen=True, eq=False)
class Stage(ProgressEvent):
    KIND: ClassVar[str] = "stage"
    name: str


@dataclass(frozen=True, eq=False)
class StageTotal(ProgressEvent):
    KIND: ClassVar[str] = "stage_total"
    stage: str
    total: int


@dataclass(frozen=True, eq=False)
class RemoteXfer(ProgressEvent):
    """The plate-wide transfer: ``direction`` is "up" or "down"."""

    KIND: ClassVar[str] = "remote_xfer"
    direction: str
    fraction: float


@dataclass(frozen=True, eq=False)
class XferEnd(ProgressEvent):
    KIND: ClassVar[str] = "xfer_end"
    direction: str


@dataclass(frozen=True, eq=False)
class Status(ProgressEvent):
    KIND: ClassVar[str] = "status"
    text: str


@dataclass(frozen=True, eq=False)
class Scheduler(ProgressEvent):
    KIND: ClassVar[str] = "sched"
    state: str
    job_id: str
    launcher: str


@dataclass(frozen=True, eq=False)
class SlurmJob(ProgressEvent):
    KIND: ClassVar[str] = "slurm_job"
    what: str
    specs: dict


@dataclass(frozen=True, eq=False)
class WellStage(ProgressEvent):
    """``record`` is the journal's word, carried only by the event that completes a well."""

    KIND: ClassVar[str] = "well_stage"
    well: str
    stage: str
    record: str | None = None


@dataclass(frozen=True, eq=False)
class WellXfer(ProgressEvent):
    KIND: ClassVar[str] = "well_xfer"
    well: str
    direction: str
    fraction: float


@dataclass(frozen=True, eq=False)
class WellPartial(ProgressEvent):
    KIND: ClassVar[str] = "well_partial"
    well: str
    why: str


@dataclass(frozen=True, eq=False)
class WellNotStarted(ProgressEvent):
    KIND: ClassVar[str] = "well_not_started"
    well: str


@dataclass(frozen=True, eq=False)
class WellReanchor(ProgressEvent):
    KIND: ClassVar[str] = "well_reanchor"
    well: str
    what: str
    timepoints: str


@dataclass(frozen=True, eq=False)
class WellRepeat(ProgressEvent):
    KIND: ClassVar[str] = "well_repeat"
    well: str


@dataclass(frozen=True, eq=False)
class WellTotal(ProgressEvent):
    KIND: ClassVar[str] = "well_total"
    total: int


@dataclass(frozen=True, eq=False)
class WellDone(ProgressEvent):
    KIND: ClassVar[str] = "well_done"
    done: int
    total: int


@dataclass(frozen=True, eq=False)
class WellFov(ProgressEvent):
    """``unit`` is ``None`` for a well counted field by field."""

    KIND: ClassVar[str] = "well_fov"
    well: str
    done: int
    total: int
    unit: str | None = None


@dataclass(frozen=True, eq=False)
class WellSites(ProgressEvent):
    KIND: ClassVar[str] = "well_sites"
    well: str
    timepoint: str
    done: int
    total: int


@dataclass(frozen=True, eq=False)
class WellTrack(ProgressEvent):
    KIND: ClassVar[str] = "well_track"
    well: str
    field: int
    fields: int


@dataclass(frozen=True, eq=False)
class WellNotTracked(ProgressEvent):
    KIND: ClassVar[str] = "well_not_tracked"
    well: str
    why: str


@dataclass(frozen=True, eq=False)
class WellUntracked(ProgressEvent):
    KIND: ClassVar[str] = "well_untracked"
    well: str
    fields: int
