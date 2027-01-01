"""Sample variables — the annotation axes a user declares across a plate.

A **variable** is anything that was varied across the plate: `Cell line` with
values `HeLa` / `U2OS`, `Dose` with values `0 … 10 µM`. It is not a group. A
plate of two cell lines at six doses has twelve conditions, and a user with
variables defined does not have to paint twelve group names to get twelve series.

**Values are objects, not typed strings.** Each variable carries an *ordered*
list of :class:`VariableValue`, each with its own id. That list is what makes
renaming a value rewrite every well holding it, and what stops ``1uM`` /
``1 µM`` / ``1`` accumulating as three distinct doses in a free-text field:
:func:`add_value` and :func:`rename_value` refuse a label that repeats an
existing one and, on a ``number`` variable, one that reads as the same
quantity in the same (or no) unit (:func:`_twin_value`). The
order is the user's and is what a plot's x axis and a legend read — for a
`number` variable it is also checked against the numbers, because a dose series
listed out of order is a curve drawn backwards.

**Values live per well, and the group is a brush.** The alternative — one value
per :class:`Selection` — was rejected on three checked facts. Groups partition
the plate (``sel_strip_wells``: "A well belongs to ≤1 group"), so a per-well
value rolls up to a group unambiguously while the reverse cannot annotate an
ungrouped well at all. ``make_selection`` is keyword-only and rebuilds a fresh
dict, so a field smuggled onto a selection is dropped by any of its five call
sites. And ``bar_pool_replicates`` flips the plot key space from set names to
well tokens mid-plot, which is precisely the trap ``member_replicate_sets``
exists to record: a mapping written against the sets is orphaned by a toggle
that has nothing to do with it.

**Nothing here ever invents a value.** A well added to a group after the
variables were filled has none, and does not inherit one from its neighbours.
:func:`roll_up` returns :data:`MIXED` for a set whose wells disagree and
``None`` for one where any well is unassigned — two distinct answers, because
"these wells say different things" and "this well was never annotated" are
different facts and only one of them is the user's mistake. A caller that
flattens either into a value is fabricating an annotation on a real
measurement, which is §7's cardinal sin.

Qt-free and side-effect-free. Persistence is
``review/persistence/sample_variables.py``; the editing UI is
``features/home/variables/``.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from uuid import uuid4

#: What :func:`roll_up` returns for a set of wells that do not agree. A sentinel
#: rather than ``None``, because a caller must be able to tell "they disagree"
#: from "nothing is assigned" — the first is shown as ``Mixed (2)`` and the
#: second as an unassigned count, and collapsing them loses the only signal that
#: a group was edited after its variables were filled.
MIXED = "—mixed—"

#: The two kinds a variable can be. ``number`` is what makes a variable usable
#: as a plot's x axis, and is the only kind that carries a unit.
TEXT = "text"
NUMBER = "number"
KINDS = (TEXT, NUMBER)


@dataclass(frozen=True)
class VariableValue:
    """One value of a variable — ``HeLa``, or ``1 µM``.

    *id* is stable across a rename, which is what lets the label change in one
    place instead of being rewritten into every well. It is never shown.

    *number* is the numeric reading for a ``number`` variable, parsed once at
    entry rather than re-parsed at every plot. ``None`` on a ``text`` variable,
    and also on a ``number`` variable's value that could not be read as one —
    which is kept rather than rejected, because a dose series with a "vehicle"
    row in it is a real plate, and the plot decides what to do with a value that
    has no place on a numeric axis. It must not be silently read as zero: zero
    is a dose.
    """

    id: str
    label: str
    number: float | None = None


@dataclass(frozen=True)
class Variable:
    """One annotation axis, with its values in the user's order."""

    id: str
    name: str
    kind: str = TEXT
    unit: str = ""
    values: tuple[VariableValue, ...] = ()

    def is_numeric(self) -> bool:
        return self.kind == NUMBER

    def value_by_id(self, value_id: str) -> VariableValue | None:
        for value in self.values:
            if value.id == value_id:
                return value
        return None

    def display_label(self, value_id: str) -> str:
        """*value_id*'s label, with the unit when it reads as a number, or ``""`` for an id this no longer holds.

        An empty string rather than the raw id: an id is internal and showing
        one tells the user nothing, while a value deleted from the definition
        while wells still pointed at it is a state :func:`prune_values` and
        :func:`from_block` both clean up. :func:`orphaned_wells` is what a guard
        asserts is empty; nothing in the app expects to display one.
        """
        value = self.value_by_id(value_id)
        if value is None:
            return ""
        # "DMSO µM" is not an amount of anything. The label is asked, not ``number``, which a text variable's "10" lacks.
        return f"{value.label} {self.unit}" if self.unit and parse_number(value.label) is not None else value.label


@dataclass(frozen=True)
class VariableSet:
    """Every variable on a plate, and which value each well holds.

    ``assignments`` is ``{variable_id: {well_token: value_id}}``. A well absent
    from a variable's map is **unassigned for that variable** — which is a fact
    to report, never a value to fill in.
    """

    variables: tuple[Variable, ...] = ()
    assignments: dict[str, dict[str, str]] = field(default_factory=dict)

    def by_id(self, variable_id: str) -> Variable | None:
        for variable in self.variables:
            if variable.id == variable_id:
                return variable
        return None

    def by_name(self, name: str) -> Variable | None:
        folded = (name or "").strip().casefold()
        for variable in self.variables:
            if variable.name.strip().casefold() == folded:
                return variable
        return None

    def combination_name(self, variable_ids, value_ids) -> str:
        """What a member holding *value_ids*, one for each of *variable_ids*, is called: its labels in that order."""
        return NAME_JOIN.join(self.by_id(variable_id).display_label(value_id)
                              for variable_id, value_id in zip(variable_ids, value_ids))

    def value_id_for(self, variable_id: str, well: str) -> str | None:
        return self.assignments.get(variable_id, {}).get(well)

    def assigned_wells(self, variable_id: str) -> set[str]:
        return set(self.assignments.get(variable_id, {}))


def unassigned_wells(vset: VariableSet, variable_id: str, wells) -> list[str]:
    """The wells of *wells* carrying no value for *variable_id*, sorted.

    The plate rings these and the tab counts them. Reported rather than filled,
    because the commonest way to get here is adding a well to a group after the
    fill ran — and the only honest thing to do about it is say so.
    """
    return sorted(set(wells) - vset.assigned_wells(variable_id))


def orphaned_wells(vset: VariableSet, variable_id: str) -> list[str]:
    """Wells pointing at a value the variable no longer defines, sorted.

    Only reachable if a value was removed without :func:`prune_values`, so this
    is what a guard asserts is empty rather than something the UI expects to
    show. It exists because the alternative — a well silently reading as
    unassigned — is indistinguishable from a well that was never filled.

    **No production caller, by design.** This is what a guard asserts is
    empty, not something the UI shows — so a dead-code sweep will find it
    unreferenced outside ``tests/`` and should leave it there.
    """
    variable = vset.by_id(variable_id)
    if variable is None:
        return sorted(vset.assignments.get(variable_id, {}))
    known = {value.id for value in variable.values}
    return sorted(well for well, value_id
                  in vset.assignments.get(variable_id, {}).items()
                  if value_id not in known)


def coverage(vset: VariableSet, variable_id: str, wells) -> tuple[int, int]:
    """``(annotated, total)`` for *variable_id* over *wells*.

    The answer to "am I finished?", which is the question this whole tab is
    asked and the one it used to answer worst. The rail listed each variable's
    **value count** — a number the user typed in themselves and can see in the
    list beside it — so telling whether a plate was fully annotated meant
    selecting each variable in turn and reading a sentence under the plate.
    A pair per variable puts every answer on screen at once.

    Counted over *wells* rather than over the whole assignment map: a plate
    imaged in half has forty-eight wells, and ``48/48`` is finished while
    ``48/96`` is not. An assignment for a well the dataset does not hold — left
    behind by a dataset swap — is not evidence of coverage and does not count.
    """
    wells = set(wells)
    return len(wells & vset.assigned_wells(variable_id)), len(wells)


def wells_with_value(vset: VariableSet, variable_id: str,
                     value_id: str | None, wells) -> list[str]:
    """The wells of *wells* holding *value_id*, sorted; ``None`` means unassigned.

    What "select every well holding this dose" is made of. The tab could only
    ever paint that fact, so a user who needed to *act* on it — four wells got
    the wrong dose, which of them are they — had to find the wells by eye on a
    grid of ninety-six.
    """
    wells = set(wells)
    if value_id is None:
        return unassigned_wells(vset, variable_id, wells)
    mapping = vset.assignments.get(variable_id, {})
    return sorted(w for w in wells if mapping.get(w) == value_id)


def selection_summary(vset: VariableSet, variable_id: str,
                      wells) -> list[tuple[str | None, int]]:
    """What *wells* currently hold for *variable_id*: ``(value id, count)`` pairs.

    In the **variable's own order**, with unassigned last under ``None``, so a
    reader gets the same sequence here as in the value list, the legend and a
    plot's axis. Sorting by count instead would reorder the sentence every time
    a well changed hands.

    This is what a selection readout says, and it exists because the tab said
    nothing at all: no signal on the plate was connected, so a user who dragged
    a box saw no confirmation that anything had been picked, and the "select
    wells first" instruction stayed on screen after they had.
    """
    variable = vset.by_id(variable_id)
    mapping = vset.assignments.get(variable_id, {})
    held = [mapping.get(w) for w in wells]
    counts: list[tuple[str | None, int]] = []
    for value in (variable.values if variable is not None else ()):
        n = sum(1 for v in held if v == value.id)
        if n:
            counts.append((value.id, n))
    unassigned = sum(1 for v in held if v is None)
    if unassigned:
        counts.append((None, unassigned))
    return counts


def refusal_for_value(variable: Variable | None, label: str, *,
                      exclude: str = "") -> str | None:
    """Why adding or renaming a value to *label* would do nothing, or ``None``.

    :func:`add_value` and :func:`rename_value` both refuse a duplicate label by
    returning the set unchanged, which is the right rule and was delivered in
    the worst possible way: the entry box cleared itself and nothing appeared,
    or an edited row snapped back to its old text, with no word either way. The
    tab's own standard — *"a chip that appears inert is indistinguishable from
    one that is broken"* — was not being applied to its own value list.

    The reason is derived here rather than returned from the mutators so that
    their signatures stay what every other caller already expects, and so the
    sentence is a fact about the model that a test can ask for without a window.
    """
    if variable is None:
        return None
    label = (label or "").strip()
    if not label:
        return "Type a value first."
    twin = _twin_value(variable, label, exclude=exclude)
    if twin is None:
        return None
    if twin.label.strip().casefold() == label.casefold():
        return (f"“{variable.name}” already has a value called “{twin.label}”. "
                f"Two rows with one label would split that condition into two "
                f"series holding half the wells each.")
    return (f"“{label}” is the same number as “{twin.label}”, which "
            f"“{variable.name}” already has. Two rows for one dose would split "
            f"that condition into two series holding part of the wells each.")


_ASCII_DIGITS = frozenset("0123456789")


def _split_leading_number(label: str) -> tuple[str, str] | None:
    """*label*'s leading numeric run and what follows it, or ``None`` when opaque.

    The run is ASCII digits, sign, decimal point (a comma read as one) and an
    exponent marker after the first character. **A digit means an ASCII digit**
    (ARCHITECTURE §15): ``str.isdigit`` accepts some six hundred decimal digits
    plus superscripts, and ``float`` converts the decimal ones, so ``1`` and
    ``١`` (Arabic-Indic one) — two different labels — read as one dose and the
    second was refused as a duplicate. A label whose run stops on a non-ASCII
    digit (``١``, ``１``, ``2²``) is opaque: it is compared by its label alone,
    never guessed at. Shared by :func:`parse_number` and :func:`_unit_suffix`,
    so the number and the unit are always split at the same place.
    """
    text = (label or "").strip().replace(",", ".")
    i = 0
    while i < len(text) and (text[i] in _ASCII_DIGITS or text[i] in "+-."
                             or (text[i] in "eE" and i)):
        i += 1
    if i < len(text) and text[i].isdigit():
        return None
    return text[:i], text[i:]


def _unit_suffix(label: str) -> str:
    """What follows a value's number, normalised so ``uM``, ``µM`` (micro
    sign) and ``μM`` (Greek mu) compare equal and spacing does not count."""
    split = _split_leading_number(label)
    rest = (split[1] if split is not None else "").replace(" ", "").casefold()
    # casefold maps the micro sign onto Greek mu; fold both onto ASCII "u".
    return rest.replace("μ", "u")


def value_like(variable: Variable, label: str) -> VariableValue | None:
    """The value of *variable* that *label* names, by the rule that refuses a second one like it."""
    return _twin_value(variable, label)


def _twin_value(variable: Variable, label: str, *,
                exclude: str = "") -> VariableValue | None:
    """The value *label* would duplicate on *variable*, or ``None``.

    The same label, ignoring case and surrounding space, on any variable. On a
    ``number`` variable also the same **quantity**: ``1`` / ``1.0`` /
    ``1uM`` / ``1 µM`` parse to one number, and four rows for one dose give
    the wells four value ids, which ``replicate_groups`` and every Group-by then
    split into four conditions holding part of the wells each. Units must agree
    unless either label carries none — a bare ``1`` on a `Dose (µM)` variable
    means 1 µM, while ``1 nM`` beside ``1 µM`` is a different dose. A label with
    no readable number (``vehicle``) is compared by label only. On a ``text``
    variable a label is a name, so clone ``1`` and clone ``1.0`` stay distinct.
    """
    folded = label.strip().casefold()
    number = parse_number(label) if variable.is_numeric() else None
    unit = _unit_suffix(label) if number is not None else ""
    for val in variable.values:
        if val.id == exclude:
            continue
        if val.label.strip().casefold() == folded:
            return val
        if number is None:
            continue
        other = parse_number(val.label)
        if other is None or other != number:
            continue
        other_unit = _unit_suffix(val.label)
        if not unit or not other_unit or unit == other_unit:
            return val
    return None


def roll_up(vset: VariableSet, variable_id: str, wells) -> str | None:
    """The one value *wells* share for *variable_id*, :data:`MIXED`, or ``None``.

    Three outcomes and they are deliberately not two:

    * a value id — every well in *wells* holds it;
    * :data:`MIXED` — they hold more than one, which is what a group row shows
      as ``Mixed (n)``;
    * ``None`` — *wells* is empty, or **any** well in it is unassigned.

    The last is the strict half and it is the point. A group of eight wells
    where seven say `1 µM` and one says nothing is not a `1 µM` group: a plotted
    member built from it would put an unannotated measurement under a dose it
    was never given. So the set answers "no value", the tab shows the shortfall,
    and the plot excludes the member with a stated count.
    """
    wells = list(wells)
    if not wells:
        return None
    mapping = vset.assignments.get(variable_id, {})
    seen = set()
    for well in wells:
        value_id = mapping.get(well)
        if value_id is None:
            # Unassigned wins over disagreement, and the whole list is read
            # before answering. Short-circuiting on the second distinct value
            # made the answer depend on the order the wells arrived in: the
            # same group read ``MIXED`` or ``None`` according to whether its
            # unassigned well happened to sit before or after the second value,
            # and the tab then printed two different sentences for one plate.
            return None
        seen.add(value_id)
    if len(seen) > 1:
        return MIXED
    return next(iter(seen))


#: What joins one variable's value to the next in a composed group name.
#: The separator the rest of the app already reads as "and also" — an image
#: table's ``well · channel · timepoint`` caption, the builder's zone headings —
#: rather than a comma, which a value label may itself contain.
NAME_JOIN = " · "


def _annotates_anything(vset: VariableSet, variable: Variable) -> bool:
    """Whether *variable* could resolve for **any** well on the plate.

    A variable with no values, or with values that were never put on a well,
    answers for nobody. It is a variable the user has begun and not finished —
    clicking *Add variable* before typing its values is the normal authoring
    order, and :func:`from_block` persists the empty one, so the state is
    durable rather than a moment during editing.

    This is the difference between the two ways a name can come up short, and
    they are not the same fact. "These wells disagree about the dose, or one of
    them was never dosed" is about *this group* and is worth saying. "You
    created a `Timepoint` variable and have not filled it in" is about the
    plate, is true of every group at once, and saying it on each of them is
    noise that reads as the first thing.
    """
    return bool(variable.values) and bool(vset.assignments.get(variable.id))


def _resolved_labels(vset: VariableSet, wells) -> tuple[list[str], bool]:
    """``(the labels *wells* agree on, whether they agree on every variable)``.

    Labels come in the user's own order and carry their units, so a name reads
    the way the same value reads in the value list, on a legend and on an axis.
    The second half is the part a name cannot be built honestly without: a group
    that resolves two of three variables is *described* by what it resolved and
    is not *identified* by it, and the two look identical once the labels are
    joined into a string.

    Counted over the variables that annotate *something* — see
    :func:`_annotates_anything`. An empty variable would otherwise mark every
    group on the plate incomplete at once, so every one of them would carry the
    wells suffix that is supposed to mean "this particular group spans two
    doses".
    """
    wells = list(wells)
    if not wells:
        return [], False
    labels: list[str] = []
    complete = True
    for variable in vset.variables:
        if not _annotates_anything(vset, variable):
            continue
        value_id = roll_up(vset, variable.id, wells)
        label = ("" if value_id is None or value_id == MIXED
                 else variable.display_label(value_id).strip())
        if label:
            labels.append(label)
        else:
            complete = False
    return labels, complete


def _with_wells(name: str, wells) -> str:
    """*name* with the wells that carry it, in the tokens a generated name uses.

    ``"/"`` rather than the display separator, so a name that has fallen back to
    its wells and one that has been *completed* by them read as the same fact
    about the same plate.
    """
    return f"{name} ({'/'.join(wells)})" if wells else name


def name_for_wells(vset: VariableSet, wells, *, taken=()) -> str:
    """What *wells* are, said in the variables they agree on, or ``""``.

    ``HeLa · 10 µM`` for a pair of wells holding one cell line and one dose.
    ``""`` when the plate has no variables, or when none of them resolves over
    these wells — the caller then keeps whatever it would have generated, which
    is a true statement about a group nothing else can describe.

    **A variable that does not resolve contributes nothing, and the name says
    so.** :func:`roll_up`'s two refusals are both refusals here — :data:`MIXED`
    wells disagree, and an unassigned well was never annotated — and neither
    belongs in a name: a legend reading ``—mixed—`` reports a state the
    Variables tab already counts. But dropping the variable silently is the
    worse half: a group spanning two doses would come back as plain ``HeLa``,
    which is exactly what a fully-resolved group on a one-variable plate is
    called. So a partial description is completed by the wells it came from
    (``HeLa (A01/A03)``) and can no longer be read as a whole one.

    *taken* is the names already on the plate. A composed name that is one of
    them takes the wells too, for the reason :func:`names_for_well_sets` gives
    about a batch: the caller's fallback is ``_unique_name``'s ``1 µM_v2``,
    which says only that something else was called ``1 µM``. Passing it is what
    keeps the one-at-a-time flow and the batch flow answering alike; the default
    is empty because a caller replacing every group on the plate has nothing to
    clash with.

    **The name is read once and does not follow the plate afterwards.** Renaming
    the value, or moving a well to a different one, leaves the group carrying
    what it was called when it was made — which is deliberate, since the name is
    the user's to edit from that moment, and is why the Variables tab's *By
    group* list rolls each group up live: that list, not the name, is where the
    current answer is. A stale composed name is a real cost of naming from data
    and worth knowing about; it is the same staleness a hand-typed name has
    always had, on a string that now looks more authoritative.

    Naming a group is the only thing this is for. What one *well* is called on
    a figure is :func:`label_for_well`, which composes its name by the same
    rules over a set of one; an arbitrary set of wells that is neither has no
    name here.
    """
    wells = list(wells)
    labels, complete = _resolved_labels(vset, wells)
    if not labels:
        return ""
    name = NAME_JOIN.join(labels)
    if complete and name not in set(taken or ()):
        return name
    return _with_wells(name, wells)


def label_for_well(vset: VariableSet, well: str) -> str:
    """What *well* is, said in the variables it holds, or ``""``.

    ``HeLa · 10 µM`` for a well carrying one cell line and one dose. This is
    what a tick label, a legend entry and an image caption call the well when
    the user has not typed a label for it by hand — the Variables tab is the
    other way of saying what a well is, and a plate annotated only that way
    used to draw its bare tokens on every figure while the annotation sat
    unread.

    Composed by :func:`name_for_wells`' rules over a set of one, so a well and
    a group of that well read alike. In particular a **partial** description
    carries the well it came from: a plate where `Cell line` was filled and
    `Dose` was not draws ``HeLa (A01)`` rather than ``HeLa``, because a bare
    ``HeLa`` beside a neighbouring ``HeLa · 10 µM`` reads as a well that was
    given no dose rather than one whose dose was never recorded.

    Two wells holding the same values compose the same label, and that is left
    alone: they are replicates of one condition, which is what the figure
    should say about them. The disambiguation :func:`names_for_well_sets`
    applies to a *batch* of groups is not applied here — it would put a well
    token back on every tick of a plate whose replicates are drawn unpooled,
    which is the state this function exists to get away from — and it is also
    why this is not a call to that function: pooling the replicates is what
    makes the labels distinct, and the plate already offers three ways to do it.

    ``""`` when the plate has no variables, or when none of them resolves for
    this well. The caller then keeps the well token, which is a true statement
    about a well nothing else describes.
    """
    labels, complete = _resolved_labels(vset, [well])
    if not labels:
        return ""
    name = NAME_JOIN.join(labels)
    return name if complete else _with_wells(name, [well])


def names_for_well_sets(vset: VariableSet, well_sets) -> list[str]:
    """:func:`name_for_wells` for each of *well_sets*, kept distinct from each other.

    One entry per set, in the order given, ``""`` where the variables name
    nothing. Two sets that compose the same name — four replicates of one dose
    split into two groups, or a plate whose only variable is the dose — each get
    their wells appended, because the alternative is the ``_v2`` suffix
    :func:`domain.selections_format._unique_name` falls back to, and ``1 µM_v2`` says
    only that something else was called ``1 µM``. The wells say *which*
    replicates these are, which is the fact that tells two otherwise identical
    conditions apart.

    Disambiguated across the whole batch rather than pairwise as it goes, so the
    first of a colliding pair carries its wells too. Naming one ``1 µM`` and the
    next ``1 µM (B01/B02)`` would read as a group and a sub-group of it.

    A collision and a partial description take the **same** suffix and never
    both: they are one question — is this name enough to identify the group —
    asked of the batch and of the set, and a name carrying its wells twice
    answers it worse than either.
    """
    sets = [list(wells) for wells in well_sets]
    resolved = [_resolved_labels(vset, wells) for wells in sets]
    names = [NAME_JOIN.join(labels) for labels, _ in resolved]
    clashing = {name for name in names if name and names.count(name) > 1}
    return [""
            if not name else
            name if (complete and name not in clashing) else _with_wells(name, wells)
            for (_labels, complete), name, wells in zip(resolved, names, sets)]


def replicate_groups(vset: VariableSet, wells) -> tuple[list[list[str]], list[str]]:
    """``(groups, wells left out)``: wells with identical assignments, together.

    A replicate group is one condition, and a condition is exactly what the
    Variables tab records about a well: which value it holds for every variable.
    Two wells are replicates when those records are identical — the same value
    for each variable, and no value for the same variables — so the key is the
    whole record, never one variable picked out of it. Grouping by one variable
    of several would pool every dose of a cell line into one "replicate" group,
    which is a different question (the plotting band's *Group by* answers it).

    *No value* is part of the record rather than a reason to drop the well: two
    wells that both hold ``HeLa`` and were both never given a dose are the same
    condition as far as anything recorded says, and the group's name shows the
    gap (:func:`names_for_well_sets` completes a partial name with its wells).
    Only a well with no value for **any** variable joins no group — nothing is
    recorded about it, so nothing says what it replicates — and is returned in
    the second list for the caller to name.

    A variable that annotates nothing (begun, never filled) is left out of the
    key, for the reason :func:`_annotates_anything` gives: it is true of every
    well at once and distinguishes none of them.

    Order is each variable's declared value order, the first variable moving
    slowest and a missing value after every value, then plate order within a
    group — the order the Variables tab lists them in, so a dose series comes
    out as a dose series rather than in whatever order the wells were filled.
    Wells come back in the order given, which callers pass in plate order.
    """
    keyed = [v for v in vset.variables if _annotates_anything(vset, v)]
    rank = [{value.id: i for i, value in enumerate(v.values)} for v in keyed]
    by_key: dict[tuple, list[str]] = {}
    left_out: list[str] = []
    for well in wells:
        key = tuple(vset.value_id_for(v.id, well) for v in keyed)
        # A value id the definition no longer holds says nothing either.
        key = tuple(vid if vid in order else None for vid, order in zip(key, rank))
        if all(vid is None for vid in key):
            left_out.append(well)
            continue
        by_key.setdefault(key, []).append(well)

    def sort_key(key):
        return tuple(len(order) if vid is None else order[vid]
                     for vid, order in zip(key, rank))

    return [by_key[k] for k in sorted(by_key, key=sort_key)], left_out


def labels_for_axis_lines(vset: VariableSet, line_wells, *,
                          fallbacks=()) -> list[str]:
    """One tick label per line of a grid, said in the variables that line holds.

    *line_wells* is one list of well tokens per tick — every well in a heat-map
    row, or every well in a heat-map column — in tick order. The answer is one
    string per line, ``""`` for a line the sample map cannot describe, so a
    caller can fall back per tick rather than per axis.

    Two rules, and the axis reads wrong without either:

    * **A line is described only by what all of its wells agree on.** That is
      :func:`roll_up`'s answer, with its two refusals intact: wells that hold
      different values, and a well that was never annotated, both contribute
      nothing. A column of eight wells where seven say ``1 µM`` and one says
      nothing is not a ``1 µM`` column, for the reason :func:`roll_up`
      documents — a tick is a claim about everything under it.
    * **A variable that does not vary along this axis contributes nothing.** A
      tick label exists to tell its tick from the others, and a plate whose
      every well is ``HeLa`` would otherwise print ``HeLa`` on all eight rows
      and all twelve columns — strictly less informative than the ``A``–``H``
      it displaced. So a variable is dropped from an axis when two or more of
      its lines resolve it and they all resolve it to the same value. This is
      what makes the usual plate read the way it is laid out: a dose that
      changes by column labels the columns, a cell line that changes by row
      labels the rows, and neither appears on the other axis.

      The test is *not* "at least two distinct values", which is the same rule
      for a plate laid out in full and the wrong one at its edges: an axis
      where one column is a clean ``10 µM`` and its neighbour spans two doses
      resolves exactly one value, and that column is told apart from its
      neighbour by carrying it. Dropping the variable there would blank the
      one tick the sample map could describe.

    No well-token suffix. :func:`name_for_wells` completes a partial
    description with the wells it came from, which is right for a legend entry
    naming a group and wrong for a tick: ``10 µM (A01/A02/A03/A04)`` is a tick
    nobody can read, and the axis it sits on already says which wells are
    under it.

    *fallbacks* is what each tick is called without this — the grid's own row
    letter or column number — and it is what a composed name that **two ticks
    share** takes as its suffix, exactly as :func:`names_for_well_sets`
    appends the wells to two groups that compose one name. The rule above
    stops a variable that is constant across the *whole* axis from naming
    anything; it cannot stop one that is constant across a *run* of it, and
    that run is the more common plate: rows A–D HeLa and E–H U2OS resolve two
    distinct values, so the variable is kept, and the y axis then reads
    ``HeLa`` four times over with ``A``–``H`` gone — row 0 no longer
    distinguishable from row 1, which is the failure the rule exists to
    prevent. With the suffix those ticks read ``HeLa (A)`` … ``U2OS (H)``,
    which says both things and loses neither. Passing no *fallbacks* leaves a
    collision undisambiguated, so a caller with nothing to fall back on still
    gets the composed names.
    """
    lines = [list(wells) for wells in line_wells]
    if not lines:
        return []
    parts: list[list[str]] = [[] for _ in lines]
    for variable in vset.variables:
        if not _annotates_anything(vset, variable):
            continue
        rolled = [roll_up(vset, variable.id, wells) for wells in lines]
        resolved = [v for v in rolled if v is not None and v != MIXED]
        if len(resolved) > 1 and len(set(resolved)) == 1:
            continue
        for i, value_id in enumerate(rolled):
            if value_id is None or value_id == MIXED:
                continue
            label = variable.display_label(value_id).strip()
            if label:
                parts[i].append(label)
    names = [NAME_JOIN.join(p) for p in parts]
    clashing = {name for name in names if name and names.count(name) > 1}
    fallback_list = list(fallbacks)
    return [
        name if not name or name not in clashing
        else (f"{name} ({fallback_list[i]})"
              if i < len(fallback_list) and str(fallback_list[i]).strip()
              else name)
        for i, name in enumerate(names)
    ]


def assign(vset: VariableSet, variable_id: str, wells, value_id: str | None) -> VariableSet:
    """*vset* with *wells* set to *value_id*, or cleared when it is ``None``.

    Pure; returns a new set. Assigning a value the variable does not define is
    refused rather than stored — an id that resolves to nothing is exactly the
    orphan state :func:`orphaned_wells` exists to detect, and creating one here
    would mean the editor could manufacture it.
    """
    variable = vset.by_id(variable_id)
    if variable is None:
        return vset
    if value_id is not None and variable.value_by_id(value_id) is None:
        return vset
    mapping = dict(vset.assignments.get(variable_id, {}))
    for well in wells:
        if value_id is None:
            mapping.pop(well, None)
        else:
            mapping[well] = value_id
    assignments = dict(vset.assignments)
    assignments[variable_id] = mapping
    return replace(vset, assignments=assignments)


def prune_values(vset: VariableSet, variable_id: str,
                 values: tuple[VariableValue, ...]) -> VariableSet:
    """Replace *variable_id*'s values with *values*, dropping wells left dangling.

    Called when the user removes or reorders values. A well pointing at a value
    that no longer exists is not silently retained: it becomes **unassigned**,
    which the plate rings and the tab counts, so removing a dose tells the user
    how many wells it cost them. Retaining the pointer would leave a set that
    looks complete and resolves to nothing at plot time.
    """
    variable = vset.by_id(variable_id)
    if variable is None:
        return vset
    known = {value.id for value in values}
    mapping = {well: value_id
               for well, value_id in vset.assignments.get(variable_id, {}).items()
               if value_id in known}
    assignments = dict(vset.assignments)
    assignments[variable_id] = mapping
    variables = tuple(replace(v, values=values) if v.id == variable_id else v
                      for v in vset.variables)
    return replace(vset, variables=variables, assignments=assignments)


def remove_variable(vset: VariableSet, variable_id: str) -> VariableSet:
    """*vset* without *variable_id*, and without its assignments."""
    assignments = {k: v for k, v in vset.assignments.items() if k != variable_id}
    return replace(
        vset,
        variables=tuple(v for v in vset.variables if v.id != variable_id),
        assignments=assignments,
    )


def fill(vset: VariableSet, variable_id: str, lines, *, repeat: int = 1) -> VariableSet:
    """Cycle *variable_id*'s values over *lines*, *repeat* **lines** each.

    A *line* is a sequence of wells that all take the same value — one plate row
    for a fill along rows, one column for a fill along columns. Grouping the
    wells into lines is the **caller's** job (``plate_layout.wells_in_fill_lines``):
    this module knows nothing about plate geometry, and mixing the two would put
    a second definition of "along columns" here beside that one.

    **The unit is the line, not the well**, and that is the whole point. Cycling
    over a flat well sequence made ``repeat`` count wells, so "along Rows ·
    repeat each 4" gave four wells per value rather than four rows and striped
    the plate instead of blocking it. It also meant a single absent well shifted
    every well after it along the cycle, handing one of them the wrong value
    with nothing on the plate to show it — a value is a value, so no ring, no
    count, no mention.

    Lines beyond the last cycle keep going round, because a plate is rarely an
    exact multiple: eight columns over six doses at two each fills the first
    four doses twice and then wraps, which is visible on the plate and better
    than four unassigned columns with no explanation.
    """
    variable = vset.by_id(variable_id)
    if variable is None or not variable.values:
        return vset
    repeat = max(1, int(repeat))
    out = vset
    for index, line in enumerate(lines):
        value = variable.values[(index // repeat) % len(variable.values)]
        out = assign(out, variable_id, list(line), value.id)
    return out


# ── the on-disk block ───────────────────────────────────────────────────────
#
# ``pipeline_info.json`` gains a ``variables`` block. It is written by
# ``persistence/sample_variables.py`` and read here, and everything below is
# pure so the round trip is testable without a dataset.

#: Bumped when a block written by an older version cannot be read as-is. There
#: is one shape so far; the number exists so the next one can be migrated rather
#: than discarded, which is what happened to every block that shipped without it.
SCHEMA_VERSION = 1


def to_block(vset: VariableSet) -> dict:
    """Serialise *vset* to the ``variables`` block.

    The caller merges this under the ``variables`` key of
    ``pipeline_info.json``, preserving every other key verbatim — the pipeline
    writes that file too, and a block-level rewrite that dropped its keys would
    take the run's own record with it.
    """
    return {
        "schema_version": SCHEMA_VERSION,
        "variables": [
            {
                "id": v.id,
                "name": v.name,
                "kind": v.kind,
                "unit": v.unit,
                "values": [
                    {"id": val.id, "label": val.label, "number": val.number}
                    for val in v.values
                ],
            }
            for v in vset.variables
        ],
        "assignments": {
            variable_id: dict(mapping)
            for variable_id, mapping in vset.assignments.items()
        },
    }


def _assignments_from(raw_assignments, variables: list, lost: list) -> dict[str, dict[str, str]]:
    """The assignments of *raw_assignments* that name a value its variable lists; the rest are given to *lost*."""
    known = {v.id: {val.id for val in v.values} for v in variables}
    assignments: dict[str, dict[str, str]] = {}
    if not isinstance(raw_assignments, (dict, type(None))):
        lost.append(("assignments",))
    if isinstance(raw_assignments, dict):
        for variable_id, mapping in raw_assignments.items():
            if variable_id not in known or not isinstance(mapping, dict):
                entries = mapping if isinstance(mapping, dict) else [mapping]
                lost.extend(("assignment", variable_id, well) for well in range(len(entries)))
                continue
            assignments[variable_id] = {
                well: value_id for well, value_id in mapping.items()
                if isinstance(value_id, str) and value_id in known[variable_id]
            }
            lost.extend(("assignment", variable_id, well) for well in mapping if well not in assignments[variable_id])
    return assignments


def from_block(block, lost: list | None = None) -> VariableSet:
    """Parse a ``variables`` block. Anything unreadable is an empty set.

    This file is hand-editable, is written by two programs, and survives across
    app versions, so it is treated the way every other untrusted input here is:
    a block that is not a dict, a variable without an id, a value list that is
    not a list, a kind that is not one of :data:`KINDS` — each means "there are
    no variables to show", and a single malformed entry is dropped while the
    rest are kept. Raising instead would make one stray character cost the user
    a dataset that opens.

    Two repairs rather than rejections, because both are recoverable and
    dropping the variable would silently discard the user's whole annotation:
    a value id duplicated within one variable keeps its first occurrence (ids
    address values, so a duplicate makes assignments ambiguous), and an
    assignment pointing at a value the definition does not list is dropped —
    the well reads as unassigned, which the plate rings and the tab counts,
    rather than resolving to nothing at plot time.

    *lost* is given one entry for each variable, value and assignment that is dropped.
    """
    lost = [] if lost is None else lost
    if not isinstance(block, dict):
        return VariableSet()
    raw_variables = block.get("variables")
    if not isinstance(raw_variables, list):
        if raw_variables is not None:
            lost.append(("variables",))
        return VariableSet()

    variables: list[Variable] = []
    seen_variable_ids: set[str] = set()
    for i, item in enumerate(raw_variables):
        if not isinstance(item, dict):
            lost.append(("variable", i))
            continue
        variable_id = item.get("id")
        name = item.get("name")
        if not isinstance(variable_id, str) or not variable_id:
            lost.append(("variable", i))
            continue
        if variable_id in seen_variable_ids:
            lost.append(("variable", i))
            # The same argument the value-id dedupe below is written for, one
            # level up: ids address variables, so two sharing one id share one
            # ``assignments`` map, ``by_id`` answers with the first and
            # ``remove_variable`` deletes both.
            continue
        seen_variable_ids.add(variable_id)
        if not isinstance(name, str) or not name.strip():
            lost.append(("variable", i))
            continue
        kind = item.get("kind")
        if kind not in KINDS:
            kind = TEXT
        unit = item.get("unit")
        unit = unit.strip() if isinstance(unit, str) and kind == NUMBER else ""
        values: list[VariableValue] = []
        seen_ids: set[str] = set()
        listed = item.get("values") or []
        if not isinstance(listed, list):
            lost.append(("variable", i))
            listed = []
        for j, raw in enumerate(listed):
            if not isinstance(raw, dict):
                lost.append(("value", i, j))
                continue
            value_id = raw.get("id")
            label = raw.get("label")
            if not isinstance(value_id, str) or not value_id or value_id in seen_ids:
                lost.append(("value", i, j))
                continue
            if not isinstance(label, str):
                lost.append(("value", i, j))
                continue
            number = raw.get("number")
            if isinstance(number, bool) or not isinstance(number, (int, float)):
                if number is not None:
                    lost.append(("value", i, j))
                number = None
            elif number != number or number in (float("inf"), float("-inf")):
                # NaN and the infinities pass ``isinstance(x, float)`` and then
                # break every axis, fit and sort they reach. Treated as "this
                # label is not a number", which is what they are.
                lost.append(("value", i, j))
                number = None
            seen_ids.add(value_id)
            values.append(VariableValue(id=value_id, label=label,
                                        number=None if number is None else float(number)))
        variables.append(Variable(id=variable_id, name=name, kind=kind,
                                  unit=unit, values=tuple(values)))

    assignments = _assignments_from(block.get("assignments"), variables, lost)
    return VariableSet(variables=tuple(variables), assignments=assignments)


# ── editing ─────────────────────────────────────────────────────────────────
#
# The definition editor's semantics live here rather than in its widgets, so
# every rule below is driven by a fast-lane test rather than by clicking. The
# view's job is to call these and redraw.

def _new_id(prefix: str, taken) -> str:
    """A short id not in *taken*. Not a UUID: these are read in a JSON file a
    user may open, and a short word is legible where a 32-hex string is noise.

    A *value's* id is minted from the label the user typed, so those read
    ``d0`` / ``10``, and uniqueness is per variable — the only scope anything
    looks a value up in.

    A *variable's* is not minted here; see :func:`_new_variable_id`.
    """
    base = "".join(ch for ch in (prefix or "").lower() if ch.isalnum()) or "v"
    candidate, n = base, 1
    while candidate in taken:
        n += 1
        candidate = f"{base}{n}"
    return candidate


def _new_variable_id(taken) -> str:
    """A variable id that names no *slot*, unique beyond this variable set.

    The obvious mint — the first free ``variable`` / ``variable2`` — makes an id
    a position rather than an identity, and the band settings that name a
    variable are read against whatever set is loaded. Every plate's first
    variable then answers to ``variable``, so a *Group by* carried across a
    dataset swap does not fail to resolve: it resolves to a different variable,
    regrouping every plot under a band still reading the old name. The same
    reuse happens within one plate, where deleting a variable frees its slot for
    the next one minted.

    ``PlotState.reset_for_new_dataset`` clears those fields on a swap, which is
    the live half of that defect. This is the other half: an id that cannot be
    re-minted means a stale reference resolves to *nothing*, which every reader
    already handles, rather than to the wrong variable, which none of them can
    detect.

    Still legible in the JSON a user may open — ``variable-4f2a`` beside a
    ``"name": "Dose"`` — rather than a 32-hex string, which is what :func:`_new_id`
    exists to avoid. *taken* is honoured so a hand-edited file with a collision
    in it cannot be made worse.
    """
    while True:
        candidate = f"variable-{uuid4().hex[:4]}"
        if candidate not in taken:
            return candidate


def parse_number(label: str) -> float | None:
    """*label* as a number, or ``None`` when it is not one.

    Tolerates the ways a dose actually gets typed — leading and trailing space,
    a unit stuck on the end (``1 µM``), a comma decimal (``0,5``) — because the
    alternative is a `number` variable whose values are all unreadable and a
    plot with no x axis, over a space nobody could see.

    Returns ``None`` rather than 0.0 for anything it cannot read. **Zero is a
    dose**, and a vehicle row that read as 0 would be plotted at the origin as
    though it were a measured concentration.
    """
    # Take the leading numeric run, so "1 µM" and "10%" read while "µM 1" does
    # not — a value whose number is not at the front is not a quantity with a
    # unit, it is something else. A run of another alphabet's digits is opaque
    # (`_split_leading_number`).
    split = _split_leading_number(label)
    if split is None or not split[0]:
        return None
    try:
        return float(split[0])
    except ValueError:
        return None


def without_the_unit(variable: Variable, label: str) -> str | None:
    """*label* as *variable* keeps it: a number without the variable's own unit, which :meth:`Variable.display_label` adds.

    ``None`` when the number carries another unit than the variable's, which is another amount.
    """
    label = (label or "").strip()
    split = _split_leading_number(label)
    if not variable.is_numeric() or not variable.unit or split is None or parse_number(label) is None or not split[1].strip():
        return label
    return label[:len(split[0])].strip() if _unit_suffix(label) == _unit_suffix(f"1 {variable.unit}") else None


def unique_name(vset: VariableSet, name: str, *, exclude: str = "") -> str:
    """*name*, suffixed if another variable already answers to it.

    Two variables called `Dose` make ``by_name`` ambiguous and a plot's
    "Group by: Dose" meaningless, and the user cannot tell the two chips apart.
    Renaming beats refusing: the user is mid-thought, and a dialog saying no is
    a worse answer than one that keeps their word and numbers it.
    """
    base = (name or "").strip() or "Variable"
    taken = {v.name.strip().casefold() for v in vset.variables if v.id != exclude}
    candidate, n = base, 1
    while candidate.casefold() in taken:
        n += 1
        candidate = f"{base} {n}"
    return candidate


def new_variable(vset: VariableSet, name: str = "Variable", *,
                 kind: str = TEXT, unit: str = "") -> tuple[VariableSet, str]:
    """Add an empty variable. Returns the new set and the new variable's id."""
    kind = kind if kind in KINDS else TEXT
    variable = Variable(
        id=_new_variable_id({v.id for v in vset.variables}),
        name=unique_name(vset, name),
        kind=kind,
        unit=unit.strip() if kind == NUMBER else "",
    )
    return replace(vset, variables=(*vset.variables, variable)), variable.id


def rename_variable(vset: VariableSet, variable_id: str, name: str) -> VariableSet:
    """Rename a variable, keeping its id — so nothing assigned is disturbed."""
    if vset.by_id(variable_id) is None:
        return vset
    resolved = unique_name(vset, name, exclude=variable_id)
    return replace(vset, variables=tuple(
        replace(v, name=resolved) if v.id == variable_id else v
        for v in vset.variables))


def set_kind(vset: VariableSet, variable_id: str, kind: str,
             unit: str = "") -> VariableSet:
    """Change a variable's kind, re-reading its values against the new one.

    Text → number re-parses every label, so a list typed before the kind was
    switched becomes usable as an axis without being retyped. Number → text
    drops the parsed numbers *and* the unit, because a unit on a text variable
    would render as ``HeLa µM``.

    No value is discarded either way. A label the number parse cannot read
    keeps ``number=None``, which is what a vehicle row in a dose series is —
    the plot decides what to do with it.
    """
    variable = vset.by_id(variable_id)
    if variable is None or kind not in KINDS:
        return vset
    numeric = kind == NUMBER
    values = tuple(
        replace(val, number=parse_number(val.label) if numeric else None)
        for val in variable.values)
    return replace(vset, variables=tuple(
        replace(v, kind=kind, unit=unit.strip() if numeric else "", values=values)
        if v.id == variable_id else v
        for v in vset.variables))


def set_unit(vset: VariableSet, variable_id: str, unit: str) -> VariableSet:
    """Set a `number` variable's unit. A no-op on a `text` one."""
    variable = vset.by_id(variable_id)
    if variable is None or not variable.is_numeric():
        return vset
    return replace(vset, variables=tuple(
        replace(v, unit=(unit or "").strip()) if v.id == variable_id else v
        for v in vset.variables))


def add_value(vset: VariableSet, variable_id: str, label: str) -> VariableSet:
    """Append a value. A label the variable already carries is not added twice.

    Duplicate labels are the failure this whole value list exists to prevent:
    two `1 µM` rows split one dose into two series that each hold half the
    wells, and neither is visibly wrong. On a ``number`` variable a label that
    reads as the same quantity as an existing one — `1.0` beside `1`, `1uM`
    beside `1 µM` — is the same failure spelled differently, and is refused too
    (:func:`_twin_value`).
    """
    variable = vset.by_id(variable_id)
    if variable is None:
        return vset
    label = (label or "").strip()
    if not label:
        return vset
    if _twin_value(variable, label) is not None:
        return vset
    value = VariableValue(
        id=_new_id(label, {val.id for val in variable.values}),
        label=label,
        number=parse_number(label) if variable.is_numeric() else None,
    )
    return replace(vset, variables=tuple(
        replace(v, values=(*v.values, value)) if v.id == variable_id else v
        for v in vset.variables))


def rename_value(vset: VariableSet, variable_id: str, value_id: str,
                 label: str) -> VariableSet:
    """Relabel a value in place.

    **The reason values carry ids.** The label changes in one place and every
    well holding it follows, because the wells point at the id. Correcting
    `1uM` to `1 µM` after filling a plate is a rename, not a re-fill.
    """
    variable = vset.by_id(variable_id)
    label = (label or "").strip()
    if variable is None or not label:
        return vset
    if _twin_value(variable, label, exclude=value_id) is not None:
        return vset
    values = tuple(
        replace(val, label=label,
                number=parse_number(label) if variable.is_numeric() else None)
        if val.id == value_id else val
        for val in variable.values)
    return replace(vset, variables=tuple(
        replace(v, values=values) if v.id == variable_id else v
        for v in vset.variables))


def remove_value(vset: VariableSet, variable_id: str, value_id: str) -> VariableSet:
    """Drop a value, and unassign the wells that held it — see :func:`prune_values`."""
    variable = vset.by_id(variable_id)
    if variable is None:
        return vset
    return prune_values(vset, variable_id,
                        tuple(v for v in variable.values if v.id != value_id))


def move_value(vset: VariableSet, variable_id: str, value_id: str,
               delta: int) -> VariableSet:
    """Move a value *delta* places in the list, clamped at both ends.

    The order is the user's and it is read: it decides the fill's cycle, a
    legend's rows and a numeric axis's direction. Clamped rather than wrapped —
    a value that jumped from the top of the list to the bottom because someone
    pressed the button once too often is a reorder nobody asked for.
    """
    variable = vset.by_id(variable_id)
    if variable is None:
        return vset
    values = list(variable.values)
    index = next((i for i, v in enumerate(values) if v.id == value_id), None)
    if index is None:
        return vset
    target = max(0, min(len(values) - 1, index + int(delta)))
    if target == index:
        return vset
    values.insert(target, values.pop(index))
    return replace(vset, variables=tuple(
        replace(v, values=tuple(values)) if v.id == variable_id else v
        for v in vset.variables))
