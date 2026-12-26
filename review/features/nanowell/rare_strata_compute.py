"""Which stratum each group of the Rare responders test belongs to, and which control each stratum's groups are
tested against — so that every stratum is its own experiment, with its own control and its own Benjamini–Hochberg
family.

**What a stratum is.** One value of a sample variable the user chooses under *Stratify by* on the page's band: a
donor of T cells, a patient, an animal, a cell line, a batch, a day of seeding — whatever sets apart wells that must
not be compared with one another. The variable is any of the plate's (Home → Sample Map → Variables); nothing here
knows what it means, and every sentence names it by its own name (*Donor 1*, *its wells come from more than one
Mouse*).

**Why per stratum.** Wells of different strata can differ in everything the test measures: how often a nanowell
grows, how much wells of one stratum differ from each other, and whether a treatment acts at all (cells of
different donors, say). A treatment of stratum 2 tested against stratum 1's control measures the strata, not the
treatment; and one correction over every stratum's groups lets a stratum with many treatments dilute the evidence of
one with few. So each treatment is tested against the control group **of its own stratum**, and q corrects each p
across the groups tested **in that stratum**.

**Where the stratum comes from.** The variable chosen on the band (:func:`resolve`); with none chosen the groups are
not stratified — there is no guess by name. Each group takes the one value its wells share
(``sample_variables.roll_up``); nothing here ever invents one. A page saved before the choice was general carries
:data:`LEGACY_AUTO`, which still reads the variable named *Donor* (:func:`legacy_default`), so a saved analysis is
the same analysis when it is opened again.

**Which group is each stratum's control.** The user chooses one control under *Control*; that group's stratum uses
it. For every other stratum the control is the group that matches it on the variables that set it apart within its
own stratum (:func:`setting_apart`) — the variables on which the chosen control differs from a group of its own
stratum it is tested against: *Molecule = control* rather than *Molecule = A*, or *Dose = 0*. A variable every group
of a stratum shares (a donor's age, its plate) is not one, so a control is never sought at another stratum's age.

**A group that cannot be placed is refused by name, never guessed** — the figure lists it with the reason:

* its wells come from more than one stratum, or one of them has no value of the variable;
* its stratum has no group matching the control, or more than one;
* no variable but the stratifying one sets the chosen control apart, so no other stratum's control can be told.

**A chosen variable no drawn well holds is one stratum, said.** When the variable chosen holds no value for any
well drawn, every group is treated as one stratum — one control, one correction — and the figure says so at its top
(:func:`unstratified_note`), so a plate the user meant to stratify is never mistaken for one that was.

Qt-free and ctx-free: the caller hands over the variables and the groups.
"""

from __future__ import annotations

from dataclasses import dataclass

from review.domain.sample_variables import MIXED, VariableSet, roll_up, unassigned_wells

#: What the band's *Stratify by* combo stores for "do not stratify": one control, one correction over every group.
#: The default.
OFF = "none"
#: What a page saved while this choice was the *Donor* combo stores for "the variable named Donor, when there is
#: one" (:func:`legacy_default`). Never stored now; read so that a saved page is analysed as it was.
LEGACY_AUTO = ""
#: Where the variables are set, said in every refusal that asks the user to fill one in.
WHERE = "Home → Sample Map → Variables"


@dataclass(frozen=True)
class Family:
    """One stratum's comparisons: its label (``Donor 1``), its control group, and the groups tested against it."""

    label: str
    control: str
    treatments: tuple


@dataclass(frozen=True)
class StrataPlan:
    """What :func:`plan` decided. ``families`` empty means "not stratified": every group against one control."""

    variable: str = ""                   # the stratifying variable's name, "" when not stratified
    families: tuple = ()                 # Family, in the order of the variable's values
    refused: tuple = ()                  # one sentence per group (or stratum) not tested, saying why
    problem: str = ""                    # why nothing can be tested at all (the control itself cannot be placed)
    #: Why the groups were treated as one stratum although a variable was chosen (:func:`unstratified_note`): ""
    #: when they were stratified, or when none was chosen.
    unsplit_because: str = ""

    @property
    def split(self) -> bool:
        return bool(self.variable)

    def tested(self) -> list:
        """Every group a family tests, its control first, in family order."""
        return [name for f in self.families for name in (f.control, *f.treatments)]


def strata_variables(vset: VariableSet | None) -> list:
    """The plate's variables, in order: any one of them can stratify the test."""
    return list(getattr(vset, "variables", ()) or ())


def legacy_default(vset: VariableSet | None) -> str:
    """What :data:`LEGACY_AUTO` reads, as the *Donor* combo did: the id of the variable named *Donor* (any case), else
    of the one variable whose name holds the word *donor*; ``""`` when there is none, or several."""
    if vset is None:
        return ""
    exact = vset.by_name("Donor")
    if exact is not None:
        return exact.id
    hits = [v for v in vset.variables if "donor" in v.name.casefold()]
    return hits[0].id if len(hits) == 1 else ""


def unstratified_note(plan: StrataPlan, control: str) -> str:
    """The warning drawn at the top of the figure when a variable was chosen but the groups were treated as one
    stratum (:attr:`StrataPlan.unsplit_because`), ``""`` otherwise."""
    if not plan.unsplit_because:
        return ""
    return (f"⚠ Not stratified: {plan.unsplit_because}, so every group is treated as one stratum — each tested "
            f"against {control}, with q corrected across all of them. Give each well its value ({WHERE}), or set "
            f"Stratify by to none on the band.")


def resolve(vset: VariableSet | None, choice: str) -> str:
    """The stratifying variable's id for the band's *choice* (:data:`OFF`, :data:`LEGACY_AUTO` or an id), ``""`` for
    none. An id this plate does not have is none: never a variable picked by position or by name."""
    if choice == OFF or vset is None:
        return ""
    if choice == LEGACY_AUTO:
        return legacy_default(vset)
    return choice if vset.by_id(choice) is not None else ""


def _label(vset: VariableSet, variable_id: str, value_id: str) -> str:
    variable = vset.by_id(variable_id)
    return f"{variable.name} {variable.display_label(value_id)}"


def _why_unplaced(vset: VariableSet, variable_id: str, wells) -> str:
    """Why a group with no single value of the stratifying variable has none: its wells' values, or the wells that
    have no value."""
    name = vset.by_id(variable_id).name
    missing = unassigned_wells(vset, variable_id, wells)
    if missing:
        return f"{', '.join(missing)} {'has' if len(missing) == 1 else 'have'} no {name} value ({WHERE})"
    values = dict.fromkeys(vset.value_id_for(variable_id, w) for w in wells)
    labels = [vset.by_id(variable_id).display_label(v) for v in values]
    return f"its wells come from more than one {name} ({', '.join(labels)}): define a group per {name}"


def setting_apart(vset: VariableSet, variable_id: str, groups: dict, stratum_of: dict, control: str) -> list:
    """The ids of the variables other than *variable_id* on which *control* holds one value and a group of its own
    stratum holds another — what makes it the control rather than one more group (:func:`plan`), in the plate's order."""
    out = []
    mine = [g for g, d in stratum_of.items() if d == stratum_of[control] and g != control]
    for variable in vset.variables:
        if variable.id == variable_id:
            continue
        own = roll_up(vset, variable.id, groups[control])
        if own is None or own == MIXED:
            continue
        others = {roll_up(vset, variable.id, groups[g]) for g in mine} - {None, MIXED}
        if others - {own}:
            out.append(variable.id)
    return out


def plan(vset: VariableSet | None, groups: dict, control: str, variable_id: str) -> StrataPlan:
    """The strata families for *groups* (``name -> wells``, in draw order) tested against *control*, the stratum read
    from the variable *variable_id* (:func:`resolve`); see the module docstring. Not stratified when *variable_id*
    names no variable of *vset* (none chosen), or — said, with :attr:`StrataPlan.unsplit_because` — when no well of
    *groups* holds a value of it."""
    variable = vset.by_id(variable_id) if vset is not None and variable_id else None
    if control not in groups or variable is None:
        return StrataPlan()
    name = variable.name
    if not vset.assigned_wells(variable_id) & {w for wells in groups.values() for w in wells}:
        return StrataPlan(unsplit_because=f"no well drawn has a {name} value ({WHERE})")
    stratum_of, refused = {}, []
    for group, wells in groups.items():
        value = roll_up(vset, variable_id, wells)
        if value is None or value == MIXED:
            if group == control:
                return StrataPlan(variable=name, problem=(
                    f"The control {control} cannot be placed with one {name}: "
                    f"{_why_unplaced(vset, variable_id, wells)}. Choose a control from one {name}, or set Stratify by "
                    f"to none on the band."))
            refused.append(f"{group}: not tested — {_why_unplaced(vset, variable_id, wells)}.")
            continue
        stratum_of[group] = value
    apart = setting_apart(vset, variable_id, groups, stratum_of, control)
    signature = {g: tuple(roll_up(vset, v, groups[g]) for v in apart) for g in stratum_of}
    rule = " and ".join(f"{vset.by_id(v).name} = {vset.by_id(v).display_label(roll_up(vset, v, groups[control]))}"
                        for v in apart)
    order = [v.id for v in variable.values]
    strata = sorted(dict.fromkeys(stratum_of.values()), key=lambda d: order.index(d) if d in order else len(order))
    families = []
    for stratum in strata:
        members = [g for g, d in stratum_of.items() if d == stratum]
        label = _label(vset, variable_id, stratum)
        if stratum == stratum_of[control]:
            own = control
        elif not apart:
            refused.append(f"{label} ({', '.join(members)}): not tested — no variable but {name} sets {control} apart "
                           f"from the groups it is tested against, so no group of {label} can be told to be its "
                           f"control. Give the groups a variable that does (Molecule = control, say: {WHERE}).")
            continue
        else:
            matches = [g for g in members if signature[g] == signature[control]]
            if len(matches) != 1:
                why = (f"no group has {rule}" if not matches else
                       f"{', '.join(matches)} all have {rule}: pool them into one group, or tell them apart with "
                       f"another variable ({WHERE})")
                refused.append(f"{label} ({', '.join(members)}): not tested — {why}, so it has no control.")
                continue
            own = matches[0]
        treatments = tuple(g for g in members if g != own)
        if treatments:
            families.append(Family(label, own, treatments))
    return StrataPlan(variable=name, families=tuple(families), refused=tuple(refused))
