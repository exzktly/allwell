"""The Analyze form's **Z stack** card: its widgets, its run options, its problems and its restore.

The card is shown only when the input scan (``analyze.domain.input``, which hands each answer to
:meth:`ZStackSection._on_z_probe_changed`) found that the plate's wells hold Z stacks. Its control specs are in
``analyze.z_stack_controls``; the argument list its options become is ``services.pipeline_service._emit_z_flags``.

The card is not a profile feature (it is a way of reading the images every build reads), so the form reaches it directly
and not through a hook, as it does the Tracking section.

Plane numbers are what a person reads and types (1-based); the run options carry 0-based indices, and
``pipeline.zstack.plane_number`` / ``plane_index`` are the only conversion. They are the acquisition's own numbers: on a
dataset a converter cut with only some of the planes, the card offers the planes that were kept under the numbers they had
(a dataset keeping planes 3 to 9 of 11 offers 3 to 9 of 11), refuses a plane that was not kept with that reason, and the run
options carry the same original indices, which the pipeline maps to the page holding each (``ZSpec.kept``). When the
dataset's timepoints keep different planes no number means one plane, and a plane or a narrowed range is refused.
"""

from __future__ import annotations

from PySide6.QtCore import QSignalBlocker
from PySide6.QtWidgets import QLabel, QWidget

from analyze import z_stack_controls as zc
from pipeline.zstack import plane_index, plane_number

TITLE = "Z stack"
PHASE_NOTE = "The phase channel uses its own best-focus plane."
PLANES_DIFFER = ("The timepoints of this dataset keep different planes, so a plane number would mean a different plane "
                 "in each. Measure on a projection or the best-focus plane, over every plane.")
_UNOFFERED = {"volume": "the whole volume", "planes": "each plane separately"}
#: The handlings whose phase channel is measured on its own best-focus plane (§8 Q9); *One plane* applies to it too.
_PHASE_NOTED = ("max", "mean", "best_focus")

#: How many plane numbers the readout lists before it says "…" and ends with the last.
_READOUT_LIST_MAX = 8

NO_Z_OPTIONS = {"z_handling": None, "z_plane_index": None, "z_range_index": None, "z_step_every": None}


def _whole_number(text: str) -> int | None:
    """*text* as a whole number, or ``None`` when it is not one."""
    try:
        value = int(str(text).strip())
    except ValueError:
        return None
    return value


def _range_text(first: int, last: int) -> str:
    return f"{first}:{last}"


def kept_note(kept: tuple[int, ...], acquired: int | None) -> str:
    """The note on a dataset a converter cut, naming the planes it kept (*kept* are plane numbers)."""
    from pipeline.zstack import numbers_text

    of = f" of the {acquired} that were acquired" if acquired else " of those that were acquired"
    return f"This dataset keeps planes {numbers_text([n - 1 for n in kept])}{of}. Plane numbers here are the acquisition's."


def differ_note(acquired: int | None) -> str:
    """The note on a dataset whose timepoints keep different planes."""
    of = f" of the {acquired} that were acquired" if acquired else " of those that were acquired"
    return f"The timepoints of this dataset keep different planes{of}, so plane numbers cannot be used."


def planes_readout(depth: int, first: int, last: int, step: int, kept: tuple[int, ...] | None = None,
                   acquired: int | None = None) -> str:
    """``6 of 11 planes: 1, 3, 5, 7, 9, 11`` for the planes *first* to *last* (plane numbers) taking every *step*th.

    *kept* (the plane numbers a cut dataset's pages hold) makes it the dataset's own sentence, where the stride counts the
    kept planes: ``6 planes in this dataset (planes 1, 3, 5, 7, 9, 11 of 11 acquired); using 3: 1, 5, 9``."""
    from pipeline.zstack import ZSpec, numbers_text

    if kept:
        spec = ZSpec(range_index=(plane_index(first), plane_index(last)), step_every=step,
                     kept=tuple(plane_index(n) for n in kept))
    else:
        spec = ZSpec(range_index=(plane_index(first), plane_index(last)), step_every=step)
    chosen = [plane_number(i) for i in spec.planes(depth)]
    listed = (", ".join(str(n) for n in chosen) if len(chosen) <= _READOUT_LIST_MAX else
              ", ".join(str(n) for n in chosen[:_READOUT_LIST_MAX - 2]) + f" … {chosen[-1]}")
    if not kept:
        return f"{len(chosen)} of {depth} planes: {listed}"
    of = f" of {acquired} acquired" if acquired else ""
    return (f"{depth} planes in this dataset (planes {numbers_text([n - 1 for n in kept])}{of}); "
            f"using {len(chosen)}: {listed}")


class ZStackSection:
    """The Z stack card's builder and rules. Binds to the ``AnalyzeTab``."""

    # ── the card ────────────────────────────────────────────────────────────

    def _build_z_stack_section(self, parent: QWidget) -> None:
        sec = self._section(
            parent, "Z stack", collapsible=True, summary=self._z_folded_summary,
            info="How a Z stack becomes the one image each field is measured on: its max or mean projection, its "
                 "sharpest plane, or one plane you choose. The card appears when the input holds Z stacks.")
        row = self._row(sec, "Measure on", tooltip=zc.MEASURE_ON.tooltip)
        self._z_handling_combo = self._spec_control(row, zc.MEASURE_ON, item=row.parentWidget())
        row.layout().addStretch(1)
        row = self._row(sec, "Plane", tooltip=zc.PLANE.tooltip)
        self._z_plane_edit = self._spec_entry(row, zc.PLANE, item=row.parentWidget())
        row.layout().addStretch(1)
        row = self._row(sec, "Planes")
        self._z_range_control = self._spec_control(row, zc.PLANES, item=row.parentWidget())
        row.layout().addStretch(1)
        row = self._row(sec, "Use every nth plane", tooltip=zc.STEP.tooltip)
        self._z_step_edit = self._spec_entry(row, zc.STEP, item=row.parentWidget())
        row.layout().addStretch(1)
        self._z_readout_lbl = self._z_note(sec)
        self._z_phase_lbl = self._z_note(sec, PHASE_NOTE)
        self._z_kept_lbl = self._z_note(sec)
        self._z_restore_lbl = self._z_note(sec)
        #: What a restore had to change, in words, and the settings it was said of: shown while they still read so.
        self._z_notes: list[str] = []
        self._z_notes_of: tuple | None = None
        #: Whether the dataset's record says only some of the acquired planes were kept (what the note under the card says).
        self._z_kept = False
        self._section_widgets[TITLE].setVisible(False)          # until the input scan finds stacks
        self._after_form_refresh(ZStackSection._sync_z_stack)

    @staticmethod
    def _z_note(sec: QWidget, text: str = "") -> QLabel:
        note = QLabel(text, sec)
        note.setProperty("textRole", "help")
        note.setWordWrap(True)
        note.setVisible(False)
        sec.layout().addWidget(note)
        return note

    # ── what the input scan found ───────────────────────────────────────────

    def _z_depth(self) -> int | None:
        """The depth of the stacks in the input as the scan now says: ``1`` for none, ``None`` while it has not answered
        for the folder the field shows."""
        probe = self._z_probe
        if probe is None:
            return None
        return int(probe.planes) if probe.has_stacks else 1

    def _z_bounds(self, depth: int | None = None) -> tuple[int, int]:
        """The first and last plane NUMBER on offer: the kept planes' own numbers on a dataset a converter cut, else 1 to
        the depth the scan found."""
        state = self._form_state
        kept = state.z_kept
        if kept:
            return kept[0], kept[-1]
        return 1, depth if depth is not None else (state.z_stacks or 1)

    def _z_words(self, depth: int | None = None) -> str:
        """The planes on offer as a person reads them (``1 to 11``, ``3 to 9 of 11``)."""
        return zc.z_words(self._form_binder.store) if self._form_state.z_kept else f"1 to {depth or self._form_state.z_stacks}"

    def _on_z_probe_changed(self, probe) -> None:
        """Take the input scan's answer: the depth the card offers, the range and plane it holds, the card's visibility."""
        state = self._form_state
        before_bounds = self._z_bounds() if state.z_stacks is not None else None
        depth = int(probe.planes) if probe.has_stacks else 1
        subset = depth > 1 and probe.planes_subset
        kept = (tuple(plane_number(i) for i in probe.planes_kept)
                if subset and probe.planes_kept and len(probe.planes_kept) == depth else None)
        writes: dict[str, object] = {"analyze.z_stacks": depth,
                                     "analyze.z_projected": probe.z_import == "max_projection" and not probe.has_stacks,
                                     "analyze.z_kept": kept,
                                     "analyze.z_acquired": probe.acquired_planes if subset else None,
                                     "analyze.z_kept_unknown": subset and kept is None}
        self._z_kept = subset
        self._form_binder.write_many(writes)
        bounds = self._z_bounds(depth)
        writes = {}
        notes: list[str] = []
        held = state.z_range
        if depth > 1:
            self._z_set_range_bounds(bounds)
            range_write, range_notes = self._z_range_clamped(held, depth, bounds, before_bounds)
            writes["analyze.z_range"] = range_write
            self._z_plane_edit.setPlaceholderText(self._z_words(depth))
            plane_write, plane_notes = self._z_plane_clamped(depth, bounds)
            writes.update(plane_write)
            notes = range_notes + plane_notes
        elif held is not None and tuple(held) == before_bounds:
            writes["analyze.z_range"] = None            # the whole of a stack that is gone is not a setting
        self._form_binder.write_many(writes)
        if notes:
            self._z_say(notes)
        self._form_binder.refresh()

    def _z_set_range_bounds(self, bounds: tuple[int, int]) -> None:
        widget = self._z_range_control
        for box in (widget.low, widget.high):
            blocker = QSignalBlocker(box)
            try:
                box.setRange(*bounds)
            finally:
                blocker.unblock()

    def _z_range_clamped(self, held, depth: int, bounds: tuple[int, int],
                         before: tuple[int, int] | None) -> tuple[tuple[int, int] | None, list[str]]:
        """``(the range to hold, notes)`` for stacks *depth* deep whose planes are numbered *bounds*. The whole stack is
        held as ``None``: it is not a setting, so it follows a stack of another depth. A range beyond the stack is clamped,
        and the notes say so."""
        if held is None or (before is not None and tuple(held) == before):
            return None, []
        low, high = held
        lo, hi = bounds
        new_low, new_high = max(lo, min(low, hi)), max(lo, min(high, hi))
        new_high = max(new_low, new_high)
        notes = []
        if (new_low, new_high) != (low, high):
            where = (f"this dataset (planes {self._z_words(depth)})" if self._form_state.z_kept
                     else f"this stack ({depth} planes)")
            notes.append(f"Planes {low} to {high} are not all in {where}. Using {new_low} to {new_high}.")
        return (None if (new_low, new_high) == bounds else (new_low, new_high)), notes

    def _z_plane_clamped(self, depth: int, bounds: tuple[int, int]) -> tuple[dict[str, object], list[str]]:
        """The write that puts a plane typed beyond the stack on its last plane, and the note that says so."""
        number = _whole_number(self._form_state.z_plane.strip())
        if number is None or number <= bounds[1]:
            return {}, []
        where = (f"this dataset (planes {self._z_words(depth)})" if self._form_state.z_kept
                 else f"this stack ({depth} planes)")
        return ({"analyze.z_plane": str(bounds[1])},
                [f"Plane {number} is not in {where}. Using {bounds[1]}."])

    def _z_say(self, notes: list[str]) -> None:
        """Show *notes* until a setting they were said of is changed."""
        self._z_notes = list(notes)
        self._z_notes_of = self._z_settings_now()

    def _z_settings_now(self) -> tuple:
        state = self._form_state
        return (state.z_handling, state.z_plane, state.z_range, state.z_step_every)

    def _sync_z_stack(self) -> None:
        """What the card shows that no spec owns, from the state: its visibility, the readout and the notes."""
        state = self._form_state
        store = self._form_binder.store
        stacks = state.z_stacks
        card = self._section_widgets[TITLE]
        if stacks is not None:                      # unknown leaves the card as it was, so a path change does not flicker
            card.setVisible(stacks > 1 or zc.z_setting_dropped(store))
        # The readout: only when the range or the stride narrows the set, and never under One plane.
        readout = ""
        if stacks and stacks > 1 and state.z_handling != "plane":
            readout = self._z_planes_sentence(stacks)
        self._z_readout_lbl.setText(readout)
        self._z_readout_lbl.setVisible(bool(readout))
        phase = bool(stacks and stacks > 1 and state.z_handling in _PHASE_NOTED and self._phase_token())
        self._z_phase_lbl.setVisible(phase)
        kept_note_text = ""
        if stacks and stacks > 1 and self._z_kept:
            kept_note_text = (kept_note(state.z_kept, state.z_acquired) if state.z_kept
                              else differ_note(state.z_acquired) if state.z_kept_unknown else "")
        self._z_kept_lbl.setText(kept_note_text)
        self._z_kept_lbl.setVisible(bool(kept_note_text))
        shown = bool(self._z_notes) and self._z_notes_of == self._z_settings_now()
        self._z_restore_lbl.setText(" ".join(self._z_notes) if shown else "")
        self._z_restore_lbl.setVisible(shown)
        self._preflight_z_changed()         # the pre-flight strip compares this card with the folder's earlier output
        # The boxes show the whole stack while none is chosen (the state holds None, which a box cannot show).
        if stacks and stacks > 1 and state.z_range is None:
            widget = self._z_range_control
            for box, value in zip((widget.low, widget.high), self._z_bounds(stacks)):
                if box.value() != value:
                    blocker = QSignalBlocker(box)
                    try:
                        box.setValue(value)
                    finally:
                        blocker.unblock()

    def _z_planes_sentence(self, depth: int) -> str:
        """``6 of 11 planes: 1, 3, 5, 7, 9, 11`` while the range or the stride narrows the set, else ``""``."""
        state = self._form_state
        if state.z_kept_unknown:
            return ""                   # no number means one plane here; the note and the run's check say so
        first, last = self._z_range_numbers(depth)
        step = self._z_step()
        lo, hi = self._z_bounds(depth)
        if (first, last) == (lo, hi) and step == 1:
            return ""
        if not lo <= first <= last <= hi or (state.z_kept and not {first, last} <= set(state.z_kept)):
            return ""                   # a reversed or out-of-stack range is a problem the run's check names
        return planes_readout(depth, first, last, step, state.z_kept, state.z_acquired)

    def _z_range_numbers(self, depth: int | None) -> tuple[int, int]:
        held = self._form_state.z_range
        if held is None:
            return self._z_bounds(depth)
        return held

    def _z_step(self) -> int:
        """The stride typed, ``1`` for blank or one that is not a whole number of 1 or more (a problem says so)."""
        value = _whole_number(self._form_state.z_step_every)
        return value if value is not None and value > 1 else 1

    def _z_folded_summary(self) -> str:
        """``Max projection · 11 planes``, ``One plane · 6 of 11``, ``Best-focus plane · planes 3 to 9``."""
        state = self._form_state
        depth = state.z_stacks
        if not depth or depth < 2:
            return self._changed_summary(TITLE)
        name = dict(zc.HANDLINGS).get(state.z_handling, state.z_handling)
        if state.z_handling == "plane":
            number = _whole_number(state.z_plane)
            return f"{name} · {number} of {state.z_acquired or depth}" if number else name
        first, last = self._z_range_numbers(depth)
        if (first, last) != self._z_bounds(depth):
            return f"{name} · planes {first} to {last}"
        return f"{name} · {depth} planes"

    # ── the run options ─────────────────────────────────────────────────────

    def _z_option_values(self) -> dict:
        """The card's run options, always the same four keys: ``z_handling``, ``z_plane_index`` (an index), ``z_range_index``
        (``"A:B"`` in indices, only when it narrows the stack) and ``z_step_every`` (a whole number above 1).

        All four are ``None`` on an input the scan found to hold no stacks, and while the scan has not answered and the
        card is as a fresh form has it, so such a run's argv and settings digest are what they always were. A setting
        restored before the scan answers (a queued job being edited) is kept."""
        state = self._form_state
        depth = self._z_depth()
        store = self._form_binder.store
        if depth == 1 or (depth is None and not zc.z_setting_non_default(store)):
            return dict(NO_Z_OPTIONS)
        out = dict(NO_Z_OPTIONS, z_handling=state.z_handling)
        if state.z_handling == "plane":
            number = _whole_number(state.z_plane)
            if (number is not None and number >= 1 and not state.z_kept_unknown
                    and (depth is None or (number in state.z_kept if state.z_kept else number <= depth))):
                out["z_plane_index"] = plane_index(number)
            return out
        held = state.z_range
        if held is not None and not self._z_is_whole(held, depth):
            out["z_range_index"] = _range_text(plane_index(held[0]), plane_index(held[1]))
        step = self._z_step()
        if step > 1:
            out["z_step_every"] = step
        return out

    def _z_is_whole(self, held, depth: int | None) -> bool:
        """Whether *held* is the whole stack: the scan's depth when it has answered, else the last one it found."""
        return tuple(held) == self._z_bounds(depth)

    def _z_validation_error(self, *, check_input: bool, for_run: bool = True) -> str | None:
        """What stops a run before it starts, or ``None``: a plane outside the stack, a range reversed, a stride that is
        not a whole number."""
        state = self._form_state
        depth = self._z_depth()
        if depth == 1 or (depth is None and not zc.z_setting_non_default(self._form_binder.store)):
            return None
        problems: list[str] = []
        kept = state.z_kept
        top = self._z_words(depth) if depth else "1 or more"
        if state.z_handling == "plane":
            number = _whole_number(state.z_plane)
            if state.z_kept_unknown:
                problems.append(PLANES_DIFFER)
            elif not state.z_plane.strip():
                problems.append(f"Plane needs a plane number ({top}).")
            elif number is None or number < 1 or (depth is not None and number > self._z_bounds(depth)[1]):
                problems.append(f"Plane must be a whole number from {top}.")
            elif kept and number not in kept:
                problems.append(f"Plane {number} was not kept in this dataset. It holds planes {top}.")
        else:
            held = state.z_range
            if held is not None and state.z_kept_unknown and not self._z_is_whole(held, depth):
                problems.append(PLANES_DIFFER)
            elif held is not None and held[0] > held[1]:
                problems.append(f"Planes run from a first plane to a later one, not {held[0]} to {held[1]}.")
            elif depth is not None and held is not None and not self._z_in_bounds(held, depth):
                problems.append(f"Planes must lie within {top}.")
            elif kept and held is not None and not set(held) <= set(kept):
                lost = next(n for n in held if n not in kept)
                problems.append(f"Plane {lost} was not kept in this dataset. It holds planes {top}.")
            stride = state.z_step_every.strip()
            if stride and (_whole_number(stride) is None or _whole_number(stride) < 1):
                problems.append("Use every nth plane must be a whole number, 1 or more, or blank.")
        return "\n".join(problems) or None

    def _z_in_bounds(self, held, depth: int) -> bool:
        lo, hi = self._z_bounds(depth)
        return lo <= held[0] and held[1] <= hi

    # ── restore ─────────────────────────────────────────────────────────────

    def _apply_z_settings(self, d: dict) -> None:
        """Restore the card from argparse-style keys (a sidecar's ``execution_options``, a job's ``opts``, a preset's).

        An absent ``z_handling`` leaves the card alone (the dataset predates the Z options). One that is there and empty
        (the run was given none: its stacks, if any, were read at their first plane, and a form collected on an input with
        no stacks carries none) puts the card back to a fresh form's. Whatever cannot be restored as recorded is said on
        the card: a plane or a range beyond the stack is clamped, a value that cannot be read or a handling this card does
        not offer is replaced by the default."""
        if "z_handling" not in d:
            return
        handling = d.get("z_handling")
        notes: list[str] = []
        writes: dict[str, object] = {}
        if not handling:
            writes = {"analyze.z_handling": zc.DEFAULT_HANDLING, "analyze.z_plane": "", "analyze.z_step_every": "",
                      "analyze.z_range": None}
        elif handling not in dict(zc.HANDLINGS):
            what = _UNOFFERED.get(str(handling))
            notes.append(f"This run measured {what}, which this card does not offer yet. Using Max projection."
                         if what else f"This run's Z handling ({handling}) is not one this card offers. "
                                      "Using Max projection.")
            writes = {"analyze.z_handling": zc.DEFAULT_HANDLING, "analyze.z_plane": "", "analyze.z_step_every": "",
                      "analyze.z_range": None}
        else:
            writes["analyze.z_handling"] = handling
            writes["analyze.z_plane"] = self._z_plane_from_index(d.get("z_plane_index"), notes)
            if "z_range_index" in d:
                writes["analyze.z_range"] = self._z_range_from_text(d.get("z_range_index"), notes)
            if "z_step_every" in d:
                step = d.get("z_step_every")
                writes["analyze.z_step_every"] = "" if step is None else str(step)
        self._form_binder.write_many(writes)
        depth = self._z_depth()
        if depth is not None and depth > 1:
            bounds = self._z_bounds(depth)
            range_write, range_notes = self._z_range_clamped(self._form_state.z_range, depth, bounds, bounds)
            plane_write, plane_notes = self._z_plane_clamped(depth, bounds)
            self._form_binder.write_many({"analyze.z_range": range_write, **plane_write})
            notes += range_notes + plane_notes
        self._z_say(notes)
        self._form_binder.refresh()

    @staticmethod
    def _z_plane_from_index(index, notes: list[str]) -> str:
        """A recorded plane index as the plane number typed in the box; a value that is not a plane index is said."""
        if index is None or index == "":
            return ""
        try:
            return str(plane_number(int(index)))
        except (TypeError, ValueError):
            notes.append(f"The recorded plane ({index!r}) is not a plane index, so no plane is set.")
            return ""

    def _z_range_from_text(self, text, notes: list[str]) -> tuple[int, int] | None:
        """A recorded ``"A:B"`` (indices) as plane numbers; ``None`` for the whole stack or one that cannot be read."""
        if text in (None, ""):
            return None
        from pipeline.zstack_record import parse_range

        try:
            first, last = parse_range(text)
            if first < 0 or last < first:
                raise ValueError
        except (TypeError, ValueError):
            notes.append(f"The recorded planes ({text!r}) could not be read. Using all planes.")
            return None
        return (plane_number(first), plane_number(last))
