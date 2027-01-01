"""Count, read, reduce and write a Z-stack: the one place the pipeline knows what a stack is.

A microscope's TIFF member is one of three things, and the pixels alone do not
say which: a single plane ``YX``, a colour image (``YXS`` interleaved, or ``SYX``
planar), or a stack of planes ``ZYX``. A ``(3, H, W)`` array is a three-plane
stack *and* a planar-RGB page, and tifffile itself writes a 3- or 4-plane array
as one planar-RGB page unless it is given ``photometric='minisblack'``. So the
rule here is **metadata first, shape second**: the series axes tifffile reports
decide (see :func:`colour_or_stack`), and a file whose metadata says ``Z`` while
its only page is photometric RGB is refused, never guessed at.

What lives here:

* :class:`ZSpec` -- what the user asked of the Z axis (``--z_handling`` and its
  companions), validated once, with :meth:`ZSpec.planes` the plane indices that
  result. A plane *index* is 0-based and is what code and records store; a plane
  *number* is ``index + 1`` and is what a person reads (:func:`plane_number`,
  :func:`plane_index`).
* :func:`open_stack` -- a stack opened without decoding its pixels, which
  :func:`page_count`, :func:`read_plane` and the streamed :func:`reduce_stack`
  share.
* :func:`read_stack`, :func:`read_plane`, :func:`reduce_stack`,
  :func:`best_focus_index` -- the readers and the reductions (``max``, ``mean``,
  ``best_focus``, ``plane``).
* :func:`write_stack` -- the one writer of a ``ZYX`` TIFF, which passes
  ``photometric='minisblack'`` for the reason above, and :func:`read_plane_indices`, which reads back the
  original plane indices a cut stack records.

Qt-free, and numpy and tifffile are the only imports at module scope (scipy is
imported inside :func:`best_focus_index`): the remote worker imports this module,
so it is in ``services/remote_manifest.py``.
"""

from __future__ import annotations

import contextlib
import io
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np
import tifffile

from pipeline.tiff_codecs import codec_error
from pipeline.zstack_record import parse_range
from util.z_words import plane_list

#: The reductions that turn a stack into one 2-D image.
REDUCTIONS = ("max", "mean", "best_focus", "plane")
#: The handlings that keep every plane (they are not reductions).
EVERY_PLANE = ("volume",)

#: The TIFF compression :func:`write_stack` uses. ``None``: a stack member is
#: stored uncompressed inside a ``ZIP_STORED`` zip member, because measured
#: a stored member's page is reached in 100-240 ms and deflate is 4-5
#: times slower on every path, so a compressed member costs more than the bytes it
#: saves.
MEMBER_COMPRESSION: str | None = None


class ColourImageError(ValueError):
    """An input image holds colour, and the pipeline measures one grey plane."""


_UNDECIDABLE = "Cannot tell a 3-plane stack from a color image. Re-convert this dataset."


def plane_number(index: int) -> int:
    """The number a person reads for a 0-based plane ``index``."""
    if index < 0:
        raise ValueError(f"A plane index starts at 0, not {index}.")
    return index + 1


def plane_index(number: int) -> int:
    """The 0-based index of the plane a person calls ``number``."""
    if number < 1:
        raise ValueError(f"A plane number starts at 1, not {number}.")
    return number - 1


def middle_plane(planes: Iterable[int]) -> int | None:
    """The middle of the 0-based plane *indices*: the upper middle when their number is even (the rule every Z surface shares), ``None``
    for none. The one place a blank field's reference plane (``pipeline.io.load_2d_reduced``, and Review's reading of it in
    ``review.domain.z_view.reference_read``) and a whole-volume dataset's opening plane (``review.domain.z_view.volume_default_plane``)
    take it from."""
    ordered = sorted(int(i) for i in planes)
    return ordered[len(ordered) // 2] if ordered else None


def plane_words(indices: Iterable[int]) -> str:
    """The planes of 0-based *indices* as a sentence names them: ``plane 4``, ``planes 3 to 9`` for a run (a pair included),
    else ``planes 3, 5, 7`` (:func:`util.z_words.plane_list`, over plane numbers, never indices). Subset's and Validate's
    sentences use it."""
    return plane_list(plane_number(int(i)) for i in indices)


def _not_in_stack(index: int, depth: int) -> str:
    if index < 0:
        return f"Plane index {index} is not in this stack ({depth} plane{'' if depth == 1 else 's'})."
    return f"Plane {plane_number(index)} is not in this stack ({depth} plane{'' if depth == 1 else 's'})."


# ---------------------------------------------------------------------------------------------------------------------
# What the user asked for
# ---------------------------------------------------------------------------------------------------------------------


def _parse_range(text: str) -> tuple[int, int]:
    return parse_range(text)


@dataclass(frozen=True)
class ZSpec:
    """The Z axis as asked for: how to measure a stack, which planes to consider.

    ``handling`` is ``None`` (today's behaviour: page 0), one of
    :data:`REDUCTIONS`, or one of :data:`EVERY_PLANE`. ``range_index`` is
    ``(first, last)`` inclusive and 0-based; ``step_every`` takes every *n*th
    plane of it starting at its first.

    Every index a spec holds and :meth:`planes` returns is an **acquisition** index, never a member page. ``kept`` is
    what ties the two together for a dataset whose converter kept only some of the acquired planes: the acquisition
    index of each page of the member (``z_plane_indices_kept`` of the acquisition record), in page order, or ``None``
    when the member holds every plane, where an index is its page. It is not an option of the run and never reaches
    the settings digest; the run sets it from the record (:meth:`with_kept`).
    """

    handling: str | None = None
    plane_index: int | None = None
    range_index: tuple[int, int] | None = None
    step_every: int = 1
    kept: tuple[int, ...] | None = None

    def __post_init__(self) -> None:
        if self.handling == "planes":
            raise ValueError("--z_handling planes is reserved; not built.")
        if self.handling is not None and self.handling not in REDUCTIONS + EVERY_PLANE:
            raise ValueError(f"Unknown Z handling {self.handling!r}; expected one of {REDUCTIONS + EVERY_PLANE}.")
        if self.handling == "plane" and self.plane_index is None:
            raise ValueError("Z handling 'plane' needs the plane to measure on (a plane index).")
        if self.plane_index is not None and self.handling != "plane":
            raise ValueError("A plane index is only for Z handling 'plane'.")
        if self.plane_index is not None and self.plane_index < 0:
            raise ValueError(f"A plane index starts at 0, not {self.plane_index}.")
        if self.step_every < 1:
            raise ValueError(f"Every n-th plane needs n of at least 1, not {self.step_every}.")
        if self.range_index is not None:
            first, last = self.range_index
            if first < 0 or last < 0:
                raise ValueError(f"A Z range cannot start or end below plane index 0: {first}:{last}.")
            if first > last:
                raise ValueError(f"A Z range runs from its first plane to a later one, not {first}:{last}.")

    @classmethod
    def from_args(cls, args) -> ZSpec:
        """Read ``z_handling``, ``z_plane_index``, ``z_range_index`` (``"A:B"``) and ``z_step_every`` from a namespace.

        A namespace from before those flags existed reads as all-``None``.
        """
        rng = getattr(args, "z_range_index", None)
        step = getattr(args, "z_step_every", None)
        return cls(
            handling=getattr(args, "z_handling", None),
            plane_index=getattr(args, "z_plane_index", None),
            range_index=_parse_range(rng) if isinstance(rng, str) else (tuple(rng) if rng is not None else None),
            step_every=1 if step is None else int(step),
        )

    @classmethod
    def from_block(cls, block) -> ZSpec | None:
        """The spec a run was made with, read back from its ``pipeline_info.json`` ``z`` block (the reading twin of
        :func:`pipeline.zstack_record.z_block_for_run`); ``None`` for a block that records no handling (a dataset from
        before Z handling existed, or a run that read page 0), which readers treat as page 0.
        """
        if not isinstance(block, Mapping) or block.get("handling") is None:
            return None
        rng = block.get("range_index")
        return cls(
            handling=block["handling"],
            plane_index=block.get("plane_index"),
            range_index=(int(rng[0]), int(rng[1])) if rng else None,
            step_every=int(block.get("step_every") or 1),
        )

    def with_kept(self, kept: Sequence[int] | None) -> ZSpec:
        """This spec for members whose pages hold the acquisition planes *kept* (``None``: every plane)."""
        return replace(self, kept=None if kept is None else tuple(int(i) for i in kept))

    def held(self, depth: int) -> tuple[int, ...]:
        """The acquisition index of each of a member's *depth* pages: ``kept`` when it describes a member of this
        depth, else every page its own index (a record that does not fit the member is not guessed at)."""
        if self.kept is not None and len(self.kept) == depth:
            return self.kept
        return tuple(range(depth))

    def page_of(self, index: int, depth: int) -> int:
        """The page of a *depth*-page member that holds acquisition plane *index*. Refuses a plane the member lacks."""
        held = self.held(depth)
        if index not in held:
            raise ValueError(self._not_held(index, held, depth))
        return held.index(index)

    def pages(self, depth: int) -> list[int]:
        """The member pages of the planes :meth:`planes` considers, in order."""
        return [self.page_of(i, depth) for i in self.planes(depth)]

    @staticmethod
    def _not_held(index: int, held: Sequence[int], depth: int) -> str:
        if tuple(held) == tuple(range(depth)):
            return _not_in_stack(index, depth)
        if index < 0:
            return f"Plane index {index} is not in this stack."
        return (f"Plane {plane_number(index)} was not kept in this dataset. "
                f"It holds {plane_words(held)}.")

    def planes(self, depth: int) -> list[int]:
        """The acquisition indices this spec considers in a member of ``depth`` pages, in order.

        A range or a plane index the member does not hold is refused with plane *numbers*,
        never clipped: clipping measures a different set from the one asked for. On a member that kept only some
        planes (``kept``), the stride counts the *kept* planes of the range, and a plane or a range end that was not
        kept is refused naming the planes that were.
        """
        held = self.held(depth)
        if self.plane_index is not None and self.plane_index not in held:
            raise ValueError(self._not_held(self.plane_index, held, depth))
        if self.range_index is None:
            chosen = list(held[::self.step_every])
        else:
            first, last = self.range_index
            for end in (last, first):
                if end not in held:
                    raise ValueError(self._not_held(end, held, depth))
            chosen = [i for i in held if first <= i <= last][::self.step_every]
        if self.plane_index is not None and self.plane_index not in chosen:
            raise ValueError(
                f"Plane {plane_number(self.plane_index)} is not among the planes asked for "
                f"({plane_words(chosen)})."
            )
        return [self.plane_index] if self.plane_index is not None else chosen


# ---------------------------------------------------------------------------------------------------------------------
# Colour or stack
# ---------------------------------------------------------------------------------------------------------------------


def _more_than_one_axis(axes: str) -> str:
    return (
        f"This image has more than one axis besides Y and X (axes {axes}); "
        "it cannot be read as one plane or one stack."
    )


def _classify(axes: str, shape: Sequence[int]) -> tuple[str, list[int]]:
    """``("plane" | "colour" | "stack", the indices of the axes besides Y, X, S longer than 1)`` from metadata alone."""
    if len(axes) != len(shape):
        raise ValueError(
            f"This image's axes ({axes}) do not match its shape {tuple(shape)}; it cannot be read as one plane or one stack."
        )
    others = [i for i, ax in enumerate(axes) if ax not in "YXS" and shape[i] > 1]
    if "S" in axes:
        if shape[axes.index("S")] > 4:
            raise ValueError(_UNDECIDABLE)
        if len(others) > 1:
            raise ValueError(_more_than_one_axis(axes))
        return "colour", others
    if len(others) > 1:
        raise ValueError(_more_than_one_axis(axes))
    return ("stack" if others else "plane"), others


def colour_or_stack(arr: np.ndarray, axes: str | None = None) -> tuple[str, np.ndarray]:
    """Say whether an array read from an image file is one plane, a colour image, or a stack.

    Returns ``("plane", YX)``, ``("colour", YXS)`` or ``("stack", ZYX)``.

    Metadata first, shape second. ``axes`` is the series axes tifffile reports
    for the file (``"YX"``, ``"ZYX"``, ``"SYX"`` for a planar-RGB page,
    ``"YXS"`` for an interleaved one, ``"QYX"`` or ``"IYX"`` for pages with no
    metadata). Shape alone cannot tell a three-plane stack from a planar-RGB
    page — both are ``(3, H, W)`` — and tifffile itself writes a 3- or 4-plane
    array as one planar-RGB page unless ``photometric='minisblack'`` is passed,
    so with ``axes`` the answer is read from the file instead of guessed:

    * ``S`` among the axes: colour, with ``S`` moved last. An ``S`` longer than
      4 cannot be colour and raises :class:`ValueError`.
    * exactly one other axis besides ``Y`` and ``X`` longer than 1 (``Z``,
      ``Q``, ``I``, ``C``, ``T``): a stack along it, moved first.
    * two or more such axes: :class:`ValueError` naming the axes.

    With ``axes=None`` (a decoded PNG, an array from ``imageio``) the shape rule
    applies, as it always has: a trailing axis of 3 or 4 counts as colour only
    when the other two are both longer than 4, and any other 3-D array is a
    stack. Leading axes beyond three are dropped to their first index.
    """
    a = np.asarray(arr)
    if axes is None:
        while a.ndim > 3:
            a = a[0]
        if a.ndim == 3 and a.shape[-1] in (3, 4) and min(a.shape[:2]) > 4:
            return "colour", a
        if a.ndim == 3:
            return "stack", a
        return "plane", a
    kind, others = _classify(axes, a.shape)
    if kind == "colour":
        # One other axis (a multi-page colour file): its first page, as before.
        a = a[tuple(0 if i in others else slice(None) for i in range(a.ndim))]
        left = [ax for i, ax in enumerate(axes) if i not in others]
        keep = [i for i, ax in enumerate(left) if ax in "YXS"]
        a = a.reshape([a.shape[i] for i in keep])
        return "colour", np.moveaxis(a, keep.index(left.index("S")), -1)
    keep = [i for i, ax in enumerate(axes) if ax in "YX" or i in others]
    a = a.reshape([a.shape[i] for i in keep])
    return kind, a


# ---------------------------------------------------------------------------------------------------------------------
# Opening a stack
# ---------------------------------------------------------------------------------------------------------------------


class StackSource:
    """A TIFF opened for its planes: what it is, how deep, and one plane at a time. Made by :func:`open_stack`."""

    def __init__(self, tif: tifffile.TiffFile, name: object) -> None:
        self._tif = tif
        self.name = name
        if not tif.series:
            # What tifffile raises for a file it cannot begin to read; one it can begin and finds empty gave an IndexError.
            raise tifffile.TiffFileError("This TIFF file holds no image: it is damaged, or was not copied whole.")
        series = tif.series[0]
        self._series = series
        self.axes: str = series.axes
        self.shape: tuple[int, ...] = tuple(series.shape)
        z_and_c = [ax for ax in "ZC" if ax in self.axes and self.shape[self.axes.index(ax)] > 1]
        if len(z_and_c) == 2 and "S" not in self.axes:
            raise ValueError(
                f"This image has a Z axis and a channel axis (axes {self.axes}). Split the channels into separate files."
            )
        self.kind, others = _classify(self.axes, self.shape)
        if self.kind == "stack":
            if tif.pages[0].photometric == tifffile.PHOTOMETRIC.RGB:
                raise ValueError(_UNDECIDABLE)
        self.depth: int = self.shape[others[0]] if self.kind == "stack" else 1

    def header(self) -> tuple[int, int, np.dtype, int]:
        """``(rows, columns, dtype, depth)``: see :func:`stack_header`."""
        page = self._tif.pages[0]
        return int(page.imagelength), int(page.imagewidth), np.dtype(page.dtype), self.depth

    def plane(self, index: int) -> np.ndarray:
        """Plane ``index`` decoded alone (``YX``; ``YXS`` for a colour image's only plane)."""
        if not 0 <= index < self.depth:
            raise IndexError(_not_in_stack(index, self.depth))
        try:
            if self.kind == "stack":
                pages = self._series.pages
                if len(pages) == self.depth:
                    return np.asarray(pages[index].asarray())
                # A contiguous ImageJ series keeps one IFD: decode the series and take the plane.
                return colour_or_stack(self._series.asarray(), self.axes)[1][index]
            return colour_or_stack(self._series.asarray(), self.axes)[1]
        except ValueError as exc:
            # The one place tifffile decodes pixels here: a missing codec is named as an install problem (E0).
            err = codec_error(exc, Path(str(self.name)).name)
            if err is None:
                raise
            raise err from exc

    def all_planes(self) -> Iterator[np.ndarray]:
        for i in range(self.depth):
            yield self.plane(i)

    @property
    def z_step_um(self) -> float | None:
        """The spacing between this file's adjacent planes in micrometres, as :func:`write_stack` recorded it."""
        meta = self._tif.shaped_metadata
        step = meta[0].get("z_step_um") if meta and isinstance(meta[0], dict) else None
        return float(step) if isinstance(step, (int, float)) and not isinstance(step, bool) else None

    @property
    def plane_indices(self) -> list[int] | None:
        """The original (0-based) indices of the planes this file holds, as :func:`write_stack` recorded them.

        ``None`` when the file records none, which means every plane is its own index. A recorded list that
        does not match the plane count is refused: reading it as "no record" would let a cut keep the wrong
        planes.
        """
        meta = self._tif.shaped_metadata
        recorded = meta[0].get("plane_indices") if meta and isinstance(meta[0], dict) else None
        if recorded is None:
            return None
        if (not isinstance(recorded, list) or len(recorded) != self.depth
                or not all(type(i) is int and i >= 0 for i in recorded)
                or any(a >= b for a, b in zip(recorded, recorded[1:]))):
            raise ValueError(
                f"{self.name} records the plane indices {recorded!r} but holds {self.depth} plane(s); "
                "the record cannot be trusted to say which planes these are.")
        return list(recorded)


def _as_tiff_input(source):
    if isinstance(source, (bytes, bytearray, memoryview)):
        return io.BytesIO(bytes(source)), "<bytes>"
    if hasattr(source, "read"):
        return source, getattr(source, "name", "<file>")
    return str(source), source


@contextlib.contextmanager
def open_stack(source) -> Iterator[StackSource]:
    """Open a path, an open binary file or bytes as a stack, decoding no pixels.

    Raises :class:`ValueError` for a file this module will not guess at: a
    ``Z`` axis over a photometric-RGB page, a stack with a channel axis, two
    extra axes.
    """
    handle, name = _as_tiff_input(source)
    with tifffile.TiffFile(handle) as tif:
        yield StackSource(tif, name)


def page_count(source) -> int:
    """How many planes ``source`` holds, without decoding any pixel. 1 for a 2-D member and for a colour image."""
    if isinstance(source, StackSource):
        return source.depth
    with open_stack(source) as st:
        return st.depth


def stack_header(source) -> tuple[int, int, np.dtype, int]:
    """``(rows, columns, dtype, depth)`` of a TIFF from its headers; no pixel is decoded. The one header peek.

    ``rows`` and ``columns`` are the page's own ``imagelength`` and ``imagewidth``, never ``page.shape``: a planar
    colour page's ``shape`` leads with its colour planes (``(3, H, W)``), so a caller that took it would see a 3-row
    image. ``depth`` is :func:`page_count`'s, so a colour image is 1 deep and a stack of colour pages is refused
    (``ValueError``, the file's axes cannot be read as planes) here exactly as it is by every other read; a caller
    that turns that into a skipped field does so around this call. *source* is what :func:`open_stack` takes, or an
    open :class:`StackSource`.
    """
    if isinstance(source, StackSource):
        return source.header()
    with open_stack(source) as st:
        return st.header()


def read_page0_2d(source, name: object = "") -> np.ndarray:
    """Page 0 of a TIFF member as one 2-D plane in the member's own dtype. The one page-0 read.

    A grey member (a plane, or the first page of a stack, decoded alone) is returned as it is. A colour image whose
    colour planes are equal is its grey plane, and one whose planes differ raises :class:`ColourImageError` naming
    *name* (``pipeline.io.first_2d_plane``'s rule). *source* is what :func:`read_plane` takes.
    """
    plane = read_plane(source, 0)
    if plane.ndim == 3:
        # cycle: zstack -> io -> zstack
        from pipeline.io import first_2d_plane   # io imports this module: the rule lives there, the import is late

        return first_2d_plane(plane, name, axes="YXS")
    return plane


def native_dtype(plane: np.ndarray, dtype) -> np.ndarray:
    """*plane* (the float32 a reduction returns) cast back to the member's *dtype* when that loses nothing.

    Exact for an integer plane up to 24 bits (every ``uint8`` and ``uint16`` value survives float32); a plane
    whose values do not round-trip, such as a ``mean`` of two planes, comes back unchanged and never rounded.
    """
    cast = plane.astype(dtype)
    return cast if np.array_equal(cast.astype(np.float32), plane) else plane


def colour_image_error(st: StackSource) -> ColourImageError:
    """The refusal for an opened member that is a colour image, naming it: every reader of a whole member says it alike."""
    return ColourImageError(
        f"{st.name} is a color image (axes {st.axes}). "
        "The pipeline measures one grey plane per channel; export each channel as its own greyscale image."
    )


def read_stack(source) -> np.ndarray:
    """Every plane of ``source``: ``ZYX``, or ``YX`` for a 2-D member. A colour image is refused, never read as a stack."""
    if isinstance(source, np.ndarray):
        if source.ndim not in (2, 3):
            raise ValueError(
                f"An array of {source.ndim} dimensions (shape {source.shape}) cannot be read as one plane or one stack; "
                "a stack is ZYX."
            )
        kind, arr = colour_or_stack(source)
        if kind == "colour":
            raise ColourImageError(
                f"An array of shape {arr.shape} is a color image, not a stack. "
                "The pipeline measures one grey plane per channel; export each channel as its own greyscale image."
            )
        return arr
    with open_stack(source) as st:
        if st.kind == "colour":
            raise colour_image_error(st)
        if st.kind == "plane":
            return st.plane(0)
        return np.stack(list(st.all_planes()))


def held_planes(own: Sequence[int] | None, kept: Sequence[int] | None, depth: int) -> tuple[int, ...] | None:
    """The acquisition index of each page of a *depth*-page member, or ``None`` when its pages are the acquisition's own planes.

    The member's own record (*own*, ``ZStack.plane_indices``, which refuses a list that does not match its pages) is the one
    that describes it and always wins. Failing that the dataset's kept planes (*kept*) describe it **only when their number is
    the member's depth**: a record that does not fit the member is not guessed at (the rule of :meth:`ZSpec.held`). The one
    place Review's decode door and its reference-frame reader take it from.
    """
    if own is not None:
        return tuple(int(i) for i in own)
    if kept is not None and len(kept) == depth:
        return tuple(int(i) for i in kept)
    return None


def read_plane_indices(source) -> list[int] | None:
    """The original plane indices ``source`` records (see :func:`write_stack`), or ``None`` when it records none.

    ``None`` means every plane is its own index: a member no cut has touched. No pixel is decoded.
    """
    if isinstance(source, StackSource):
        return source.plane_indices
    with open_stack(source) as st:
        return st.plane_indices


def read_plane(source, index: int) -> np.ndarray:
    """Plane ``index`` of ``source``, decoding that page alone. A colour image's plane 0 comes back ``YXS``."""
    if isinstance(source, StackSource):
        return source.plane(index)
    with open_stack(source) as st:
        return st.plane(index)


# ---------------------------------------------------------------------------------------------------------------------
# Reducing
# ---------------------------------------------------------------------------------------------------------------------


def _depth_of(stack) -> int:
    if isinstance(stack, StackSource):
        return stack.depth
    return 1 if np.ndim(stack) == 2 else int(np.shape(stack)[0])


def _plane_of(stack, index: int) -> np.ndarray:
    if isinstance(stack, StackSource):
        return stack.plane(index)
    return np.asarray(stack) if np.ndim(stack) == 2 else np.asarray(stack[index])


def reduce_stack(stack, spec: ZSpec, *, focus_index: int | None = None) -> np.ndarray:
    """One ``YX`` image from a stack (an ``ndarray`` or an :func:`open_stack` source) as ``spec`` asks.

    ``max`` keeps the dtype and ``mean`` returns float32; both walk the planes of
    ``spec.planes(depth)`` one at a time, so a source is never held whole.
    ``plane`` returns that plane; ``best_focus`` returns ``focus_index`` (which
    the caller chose with :func:`best_focus_index` and records); no handling
    returns plane 0, as the pipeline always has. A depth-1 stack returns its one
    plane for every reduction. ``spec`` and ``focus_index`` speak in acquisition indices; ``spec.kept`` says which
    page of a cut stack holds each, and the pages are what is read.
    """
    if spec.handling in EVERY_PLANE:
        raise ValueError(f"{spec.handling} keeps every plane; it is not a reduction")
    depth = _depth_of(stack)
    if spec.handling is None or depth == 1:
        return _plane_of(stack, 0)
    if spec.handling == "plane":
        spec.planes(depth)
        return _plane_of(stack, spec.page_of(spec.plane_index, depth))
    if spec.handling == "best_focus":
        if focus_index is None:
            raise ValueError("best_focus needs the chosen plane (focus_index); choose it with best_focus_index.")
        page = spec.page_of(focus_index, depth)
        if focus_index not in spec.planes(depth):
            raise ValueError(
                f"Plane {plane_number(focus_index)} is not among the planes asked for "
                f"({plane_words(spec.planes(depth))})."
            )
        return _plane_of(stack, page)
    planes = spec.pages(depth)
    if not planes:
        raise ValueError("No planes are left to reduce.")
    return reduce_pages(stack, spec.handling, planes)


def reduce_pages(stack, kind: str, pages: Sequence[int]) -> np.ndarray:
    """``max`` or ``mean`` over exactly the *pages* of *stack* (any set, in the order given), one page at a time.

    The one reduction arithmetic: ``max`` keeps the dtype, ``mean`` accumulates in float64 and returns float32.
    :func:`reduce_stack` calls it with the pages its spec names, and Review's reader (``review.data.zip_members``)
    with the pages a ``ZRead`` names, so the two can never disagree on a dtype or an order. *pages* must not be empty
    (the callers refuse that in their own words first).
    """
    if kind == "max":
        return running_max(_plane_of(stack, i) for i in pages)
    total = _plane_of(stack, pages[0]).astype(np.float64)
    for i in pages[1:]:
        total += _plane_of(stack, i)
    return (total / len(pages)).astype(np.float32)


def running_max(planes: Iterator[np.ndarray] | Sequence[np.ndarray]) -> np.ndarray | None:
    """The element-wise maximum of *planes*, taken as they arrive so only the running maximum and one plane are held.

    The dtype is the planes' own. The first plane is **copied**, never referenced: a plane read from a memory-mapped
    file is a view that dies with the file's handle, and the maximum of one plane is the common case. ``None`` for no
    planes, which the caller words in its own error. :func:`reduce_pages` and the converters' projections
    (``pipeline.nd2_read``, ``pipeline.ome_explode``, ``pipeline.czi_read``), whose planes come from a reader rather
    than a :func:`open_stack` source, are all this one loop.
    """
    out: np.ndarray | None = None
    for plane in planes:
        if out is None:
            out = np.array(plane, copy=True)
        else:
            np.maximum(out, plane, out=out)
    return out


#: Scale, in pixels, of the Laplacian of Gaussian the fluorescence focus score uses.
FOCUS_LOG_SIGMA = 3.0


def best_focus_index(stack, planes: Sequence[int]) -> int:
    """The plane of ``planes`` that is sharpest.

    **Every channel kind, fluorescence, phase and brightfield alike: the variance of the Laplacian of Gaussian at
    sigma = 3 px, divided by the plane's variance.** Both terms scale with the
    square of gain, so the ratio is unchanged by it; the Laplacian is zero on a
    constant, so a camera offset adds nothing to the numerator, and the variance
    in the denominator is offset-free by definition. That matters because the
    simpler scores each fail on a real stack. Gradient energy over variance (the
    earlier rule) is won by a dim, noise-dominated plane, whose variance is mostly
    noise: on the public CHO stack it picked the near-empty last plane in 9 of 10
    frames. Gradient energy over mean squared is right only while the camera floor
    stays in the mean (every CHO plane sits on 4-5 grey levels): with the floor
    clipped off it falls to 10 of 20 frames at 3 grey levels and 0 of 20 at 5.
    Sigma 3 smooths away most pixel noise before the second derivative, which is why
    the variance denominator no longer rewards a noisy plane; sigma 1 does not (it
    is right on 5 of 20 CHO frames and picks the dim plane on the synthetic
    dim-noisy-plane stacks).

    Measured, with plane 0 the sharpest by ``edge_focus``: CHO sequences 01 and 02,
    frames t000-t009, 19 of 20 with the floor kept and with 3 and 5 grey levels
    removed; 14 of 14 synthetic stacks (defocus V, dim noisy plane, a plane at twice
    the gain, a tilted field), with and without a camera offset. Known limits: one
    CHO frame still picks the dim plane; and sigma 3 is a nucleus-scale measure, so on
    nuclei under about 10 px across it can pick a defocused plane (measured on synthetic
    discs whose true plane is 2: 4 px picked planes 4,0,0,0,0; 6 px picked 3,1,1,1,3; 8 px
    picked 2,2,1,2,3; 10 to 60 px always picked 2). That is below the smallest nuclei the app
    targets: the minimum setup is a 10x objective on a 6.25 um camera pixel, 0.625 um per image
    pixel, so a nucleus of 10 um or more spans about 16 px or more.

    **Phase and brightfield channels use this same score**, through this same code path. Its comparison
    ran on real stained-brightfield stacks (BBBC034, CCCID) as well as fluorescence and synthetic stacks,
    but no real phase-contrast stack was tested: no public phase-contrast Z stack with a known focus
    plane was found.

    Computed in float; a plane with zero variance scores 0; ties go to the lowest index.
    """
    from scipy import ndimage

    if len(planes) == 0:
        raise ValueError("No planes to choose a best focus from.")
    best_index, best_score = None, None
    depth = _depth_of(stack)
    for i in sorted(planes):
        if not 0 <= i < depth:
            raise ValueError(_not_in_stack(i, depth))
        p = _plane_of(stack, i)
        score = 0.0
        p = p.astype(np.float32)
        var = float(p.var(dtype=np.float64))
        if var > 0.0:
            log = ndimage.gaussian_laplace(p, sigma=FOCUS_LOG_SIGMA)
            score = float(log.var(dtype=np.float64)) / var
        if best_score is None or score > best_score:
            best_index, best_score = i, score
    assert best_index is not None
    return int(best_index)


# ---------------------------------------------------------------------------------------------------------------------
# Writing
# ---------------------------------------------------------------------------------------------------------------------


def write_stack(path_or_buffer, stack: np.ndarray, *, z_step_um: float | None,
                plane_indices: Sequence[int] | None = None) -> None:
    """Write ``stack`` (``ZYX``) as a multi-page TIFF, one page per plane, with ``axes='ZYX'`` in its metadata.

    ``photometric='minisblack'`` is not optional: tifffile stores a ``(3, H, W)`` or
    ``(4, H, W)`` array as one planar-RGB page by default, and metadata naming the
    axes ``ZYX`` does not stop it, which produces exactly the file this module
    refuses to read.

    ``plane_indices``, when given, are the original (0-based) indices of the planes the
    stack holds, one per plane, written into the metadata beside ``z_step_um`` so a stack
    that has been cut still says which planes it kept; :func:`read_plane_indices` reads it back.
    """
    arr = np.asarray(stack)
    if arr.ndim != 3:
        raise ValueError(f"write_stack writes a ZYX stack; got an array of shape {arr.shape}.")
    if isinstance(path_or_buffer, Path):
        path_or_buffer = str(path_or_buffer)
    if plane_indices is not None and len(plane_indices) != arr.shape[0]:
        raise ValueError(
            f"write_stack was given {len(plane_indices)} plane indices for {arr.shape[0]} planes.")
    metadata: dict = {"axes": "ZYX", "z_step_um": z_step_um}
    if plane_indices is not None:
        metadata["plane_indices"] = [int(i) for i in plane_indices]
    tifffile.imwrite(
        path_or_buffer,
        arr,
        photometric="minisblack",
        metadata=metadata,
        compression=MEMBER_COMPRESSION,
    )
