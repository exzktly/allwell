"""Phone layout stays in the layers that are entitled to know about it.

ARCHITECTURE.md's *Phone layout* names the layers and says which may read the
phone-layout flag. These rules hold that in place:

1. **Data and drawing never read the mode.** A renderer, a collector, a
   ``*_compute.py`` or anything under ``domain/``, ``services/``, ``pipeline/``
   or ``util/`` receives its sizes as arguments. A bare ``if is_on():`` there is
   how a second mode spreads through code that should not know there is one.
2. **Reads of the mode outside the sanctioned layers only go down.** The
   sanctioned layers are ``ui/``, ``core/``, the ``*_phone.py`` /
   ``*phone_view.py`` siblings. A read
   anywhere else is on a roster keyed by *file and function* with a written
   reason, and an entry that no longer describes a real read fails the test, so
   the roster can only shrink.
3. **The shell recognises widgets by what they declare, not by their name.**
   ``ui/phone_shell.py`` finds no widget by class name, object name or a
   ``draw_idle`` duck type; every spelling those could come back in is counted
   and the count is held at zero. Nor does it probe one: no ``hasattr``, and no ``isinstance`` against a widget
   class of the application (a widget says what it can do where it is built).
4. **The form registry knows kinds, not phones** (``widgets/form_registry.py``
   imports nothing from the application and names no layout).
5. **Every plot canvas is built through ``widgets.canvas.make_canvas``**, so it
   declares itself.
6. **Every top-level Review page states whether a phone is offered it**
   (``FeatureDescriptor.on_phone``), so a new page cannot become phone-visible by
   being forgotten.

Every file is read through ``tests._repo_scan.parse_source`` and the roots come
from ``tests._repo_scan``. The scan functions take their file list as an
argument so ``tests/test_guards_bite.py`` can hand them a synthetic violation.
"""

from __future__ import annotations

import ast
from pathlib import Path

from tests._repo_scan import REPO_ROOT, parse_source, python_sources, rel

# ── what each rule scans ────────────────────────────────────────────────────

#: Directories whose modules are data or drawing, whatever they are called.
DATA_AND_DRAWING_ROOTS = ("domain", "services", "pipeline", "util")

#: A file in any other layer is data or drawing if it is named like one.
DATA_AND_DRAWING_NAMES = ("renderer.py", "collect.py")
DATA_AND_DRAWING_SUFFIXES = ("_compute.py",)

#: Root-level modules that are the pipeline.
DATA_AND_DRAWING_ROOT_MODULES = ("process_microscopy.py",)

#: Importing any of these from a data or drawing module is the violation.
#: ``(module, names)``: ``names`` None means the module itself, a tuple means
#: those names imported *from* the module's parent.
_MODE_MODULES = ("core.phone_layout", "widgets.form_registry")
_MODE_PREFIXES = ("ui.phone_",)

#: The calls that read the mode. ``remove_listener`` and ``switching`` are
#: bookkeeping around a read, not reads.
MODE_READS = ("is_on", "add_listener", "is_switching")

#: Where the mode may be read freely: the chrome and the tokens.
SANCTIONED_DIRS = ("ui", "core")
SANCTIONED_SUFFIXES = ("_phone.py", "phone_view.py")
SANCTIONED_FILES = (
    # The Image Table's phone form, owned by the Image Table: it listens to the
    # mode and refits its own grid. One of the five views that already own
    # their phone form ().
    "review/features/image_browser/image_table/_phone_fit.py",
)

#: The one module whose recognition by name is counted.
SHELL = "ui/phone_shell.py"

#: ``ui/phone_shell.py``'s recognition by name, counted by site: none. A widget
#: declares its kind where it is built (``widgets.form_registry``) and the shell
#: reads the declaration; it recognises nothing by what a widget is called or by
#: a duck type. The count is held at zero, and still counts the spellings a name
#: could come back in: an entry in a ``_KIND_BY_CLASS`` / ``_KIND_BY_OBJECT_NAME``
#: dict (plain or annotated), any comparison of a ``__name__`` attribute (with a
#: string, ``in`` a tuple or set, or against a roster bound elsewhere),
#: a comparison with ``"InfoHint"``, and the ``draw_idle`` duck type.
RECOGNISED_BY_NAME_BUDGET = 0


# ── roster of reads outside the sanctioned layers ───────────────────────────

#: ``(file, enclosing function)`` -> why the read is entitled to be there.
#: A reason is written at the site as well (§7.5 #10). An entry with no
#: matching read fails ``test_the_roster_describes_only_real_reads``.
MODE_READ_ROSTER: dict[tuple[str, str], str] = {
    ("review/features/view_3d/controller.py", "can_open"):
        "the 3-D view is a desk-only window with no phone form: whether an entry control may open it is asked at the "
        "moment it is pressed (the track viewer's button and the Segmentation tool row both ask), and an open is refused "
        "in phone layout. The window's own switch to phone layout closes it through form_registry.",
    ("review/core/inspector_panels.py", "make_data_page"):
        "a Data page's button is a row of the band in phone layout only, and starts hidden at the desk. Its form "
        "(form_registry.register) is handed the mode when the layout changes, but a page built while phone layout "
        "is already on is adapted as its widgets are first shown, and a button hidden from the start is never "
        "shown: its first visibility has to be read once, where it is built.",
    ("allwell.py", "AllWellApp._build_rail_drawer._panels"):
        "the window decides which panel it lends the drawer: Analyze's form is the page, "
        "not a panel, in phone layout. The window owns its own layout and the drawer is built "
        "here; there is no pane to ask.",
    ("allwell.py", "AllWellApp._build_rail_drawer._closed_inside"):
        "what a close from inside the drawer means for the sidebar flag; the window owns "
        "both the drawer and the flag.",
    ("allwell.py", "AllWellApp.sync_mode_bar"):
        "the mode bar is the window's own widget and is laid out differently in phone "
        "layout (always shown, at its own width).",
    ("allwell.py", "AllWellApp._confirm_close_in_phone_layout"):
        "closing the window mid-run stops a local run in phone layout, so the window asks "
        "first; the window owns its close.",
    ("allwell.py", "AllWellApp._save_window_state"):
        "the window must not save a phone-shaped geometry as its desk geometry; it owns "
        "its saved state.",
    ("review/core/plot_style.py", "_refit_on_resize._on_resize"):
        "refits a figure's titles when its canvas resizes in phone layout. Could read the "
        "figure's own DPI state (_aw_dpi_factor) instead of the flag; not done, because the "
        "layout snapshot records no layout engine or title wrapping, so such a change could "
        "not be shown to leave plots as they were.",
    ("review/core/plot_style.py", "layout_engine_is_the_phone_s"):
        "whether phone layout sets the Properties layout prefs aside: _apply_layout_engine "
        "chooses constrained layout for phone-sized plot text on it, and the Properties panel "
        "says so beside Tight / Constrained. Same candidate and same reason as _on_resize above.",
    ("review/core/plot_style.py", "apply_export_style_to_current"):
        "stamps whether the figure was fitted for the phone (_aw_phone_fitted); same "
        "candidate and same reason as _on_resize above.",
    ("review/core/inspector_service.py", "InspectorHost.__init__"):
        "the window's one inspector is lent a page's widgets, and a layout switch rescales "
        "every widget: it listens so that everything lent goes home, and the desk column "
        "leaves the splitter, before that pass runs.",
    ("review/core/inspector_service.py", "sync"):
        "a window's inspector starts wanted at the desk, so the first page change builds it there to open it; in "
        "phone layout the shell builds it (set_phone_host) and a page change before that has nothing to open.",
    ("review/core/inspector_service.py", "retry"):
        "the same decision as sync: a band shown at the desk builds the window's inspector, wanted from the start, "
        "so it opens on the page; in phone layout the Controls sheet opens it and retry has nothing to do.",
    ("review/core/inspector_service.py", "_on_phone"):
        "the one place that picks the inspector's host — the desk column or the phone's "
        "Controls sheet — so that no feature that opens a page has to read the mode.",
    ("review/core/split_view.py", "_set_toggle_visible_for_mode"):
        "two panes side by side cannot fit a one-column layout, so Review's split toggle "
        "goes; a decision of the Review shell about its own chrome.",
    ("review/core/app_shell_view.py", "position_rail_toggle"):
        "the floating rail toggle is hidden in phone layout, where the drawer replaces it; "
        "every path into this function ends here, and it is the Review shell's own chrome.",
    ("review/core/app_shell_view.py", "place_page_tab_trailing"):
        "phone layout hides the page-tabs row, so a page's trailing tab-row widget (the Plotting pages' "
        "Observations row) goes back to its band slot there or it is unreachable; the Review shell placing its "
        "own chrome, as the split toggle and the rail toggle above.",
}


# ── scanning ────────────────────────────────────────────────────────────────

def _is_data_or_drawing(path: Path) -> bool:
    relative = rel(path)
    parts = relative.split("/")
    if parts[0] in DATA_AND_DRAWING_ROOTS:
        return True
    if relative in DATA_AND_DRAWING_ROOT_MODULES:
        return True
    name = parts[-1]
    return name in DATA_AND_DRAWING_NAMES or name.endswith(DATA_AND_DRAWING_SUFFIXES)


def _imported_mode_modules(tree: ast.AST) -> list[tuple[int, str]]:
    """Every import of the mode, at any nesting: ``(line, what was imported)``."""
    found: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name in _MODE_MODULES or alias.name.startswith(_MODE_PREFIXES):
                    found.append((node.lineno, alias.name))
        elif isinstance(node, ast.ImportFrom) and node.module:
            module = node.module
            if module in _MODE_MODULES or module.startswith(_MODE_PREFIXES):
                found.append((node.lineno, module))
                continue
            for alias in node.names:
                joined = f"{module}.{alias.name}"
                if joined in _MODE_MODULES or joined.startswith(_MODE_PREFIXES):
                    found.append((node.lineno, joined))
    return found


def data_and_drawing_reads_of_the_mode(files: list[Path]) -> list[str]:
    """Sites in data or drawing modules that import the mode."""
    offenders = []
    for path in files:
        if not _is_data_or_drawing(path):
            continue
        for line, what in _imported_mode_modules(parse_source(path)):
            offenders.append(f"{rel(path)}:{line} imports {what}")
    return offenders


def _is_sanctioned(path: Path) -> bool:
    relative = rel(path)
    if relative.split("/")[0] in SANCTIONED_DIRS:
        return True
    if relative in SANCTIONED_FILES:
        return True
    return relative.endswith(SANCTIONED_SUFFIXES)


class _Scope(ast.NodeVisitor):
    """Walk a module recording each mode read with its enclosing function."""

    def __init__(self) -> None:
        self._stack: list[str] = []
        self.reads: list[tuple[int, str, str]] = []     # (line, function, call)

    def _enter(self, node) -> None:
        self._stack.append(node.name)
        self.generic_visit(node)
        self._stack.pop()

    visit_FunctionDef = visit_AsyncFunctionDef = visit_ClassDef = _enter

    def visit_Call(self, node: ast.Call) -> None:
        fn = node.func
        if isinstance(fn, ast.Attribute) and fn.attr in MODE_READS \
                and isinstance(fn.value, ast.Name) and fn.value.id == "phone_layout":
            self.reads.append((node.lineno, ".".join(self._stack) or "<module>", fn.attr))
        elif isinstance(fn, ast.Name) and fn.id in MODE_READS and fn.id in self._imported:
            self.reads.append((node.lineno, ".".join(self._stack) or "<module>", fn.id))
        self.generic_visit(node)

    #: Names imported straight from ``core.phone_layout`` (``from core.phone_layout
    #: import is_on``), set by :func:`mode_reads` before the walk.
    _imported: frozenset[str] = frozenset()


def mode_reads(files: list[Path]) -> list[tuple[str, str, int, str]]:
    """Every read of the mode outside the sanctioned layers:
    ``(file, function, line, call)``."""
    out = []
    for path in files:
        if _is_sanctioned(path):
            continue
        tree = parse_source(path)
        scope = _Scope()
        scope._imported = frozenset(
            alias.asname or alias.name
            for node in ast.walk(tree)
            if isinstance(node, ast.ImportFrom) and node.module == "core.phone_layout"
            for alias in node.names)
        scope.visit(tree)
        out.extend((rel(path), fn, line, call) for line, fn, call in scope.reads)
    return out


def unrostered_reads(files: list[Path], roster=None) -> list[str]:
    roster = MODE_READ_ROSTER if roster is None else roster
    return [f"{f}:{line} {fn}() calls {call}"
            for f, fn, line, call in mode_reads(files) if (f, fn) not in roster]


def stale_roster_entries(files: list[Path], roster=None) -> list[str]:
    roster = MODE_READ_ROSTER if roster is None else roster
    live = {(f, fn) for f, fn, _line, _call in mode_reads(files)}
    return [f"{f} {fn}()" for (f, fn) in sorted(roster) if (f, fn) not in live]


def _is_string_equal_to(node: ast.AST, value: str) -> bool:
    return isinstance(node, ast.Constant) and node.value == value


def _compares_a_class_name(node: ast.Compare) -> bool:
    """``type(w).__name__ == "ControlBand"`` — a widget found by its class name — and every other comparison of a
    ``__name__`` attribute: ``in`` a tuple or set of names, or against a roster bound elsewhere
    (``type(w).__name__ in _DRAG_OWNERS``, which shipped while this counted only a string literal beside it)."""
    return any(isinstance(n, ast.Attribute) and n.attr == "__name__" for n in [node.left, *node.comparators])


def _against_a_string(node: ast.Compare) -> bool:
    return any(isinstance(n, ast.Constant) and isinstance(n.value, str) for n in [node.left, *node.comparators])


def recognised_by_name(tree: ast.AST) -> list[tuple[int, str]]:
    """The places ``ui/phone_shell.py`` finds a widget by what it is called or
    by a duck type, rather than by what it declares: ``(line, what)``."""
    found: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        targets = ([node.target] if isinstance(node, ast.AnnAssign)
                   else node.targets if isinstance(node, ast.Assign) else [])
        names = [t.id for t in targets if isinstance(t, ast.Name)
                 and t.id in ("_KIND_BY_CLASS", "_KIND_BY_OBJECT_NAME")]
        if names and isinstance(node.value, ast.Dict):
            found.extend((key.lineno, f"{names[0]} entry {key.value!r}")
                         for key in node.value.keys if isinstance(key, ast.Constant))
        elif isinstance(node, ast.Compare) \
                and any(_is_string_equal_to(n, "InfoHint") for n in [node.left, *node.comparators]):
            found.append((node.lineno, 'compares an object name to "InfoHint"'))
        elif isinstance(node, ast.Compare) and _compares_a_class_name(node):
            found.append((node.lineno, "compares a class name to a string" if _against_a_string(node)
                          else "compares a class name"))
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) \
                and node.func.id == "getattr" and len(node.args) >= 2 \
                and _is_string_equal_to(node.args[1], "draw_idle"):
            found.append((node.lineno, "duck-types a canvas by draw_idle"))
    return sorted(found)


#: Packages whose classes the shell may not test a widget against: the application's own widgets.
_WIDGET_PACKAGES = ("widgets", "ui", "review", "analyze", "datasets")


def widget_probes(tree: ast.AST) -> list[tuple[int, str]]:
    """``hasattr`` calls, and ``isinstance`` calls against a class imported from the application, at any nesting:
    ``(line, what)``. A Qt base class (``QAbstractScrollArea``, ``QLabel``) is not the application's and passes."""
    imported = {
        alias.asname or alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module and node.module.split(".")[0] in _WIDGET_PACKAGES
        for alias in node.names}
    found: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)):
            continue
        if node.func.id == "hasattr":
            found.append((node.lineno, "duck-types with hasattr"))
        elif node.func.id == "isinstance" and len(node.args) == 2:
            classes = node.args[1].elts if isinstance(node.args[1], ast.Tuple) else [node.args[1]]
            for cls in classes:
                root = cls
                while isinstance(root, ast.Attribute):
                    root = root.value
                if isinstance(root, ast.Name) and root.id in imported:
                    found.append((node.lineno, f"isinstance against {ast.unparse(cls)}"))
    return sorted(found)


#: ``widgets/form_registry.py`` may import none of these: it is in ``widgets/``,
#: which carries no app knowledge, and it knows kinds, not layouts.
FORM_REGISTRY = "widgets/form_registry.py"
_FORBIDDEN_IMPORT_ROOTS = ("core", "ui", "review", "analyze", "datasets", "allwell")


def form_registry_violations(path: Path) -> list[str]:
    """Imports of the application and any identifier or string naming a phone,
    in the registry module: ``["line what", ...]``."""
    out: list[str] = []
    for node in ast.walk(parse_source(path)):
        if isinstance(node, ast.Import):
            out.extend(f"{node.lineno} imports {a.name}" for a in node.names
                       if a.name.split(".")[0] in _FORBIDDEN_IMPORT_ROOTS)
        elif isinstance(node, ast.ImportFrom):
            if node.level == 0 and node.module and node.module.split(".")[0] in _FORBIDDEN_IMPORT_ROOTS:
                out.append(f"{node.lineno} imports from {node.module}")
        words = []
        if isinstance(node, ast.Name):
            words = [node.id]
        elif isinstance(node, ast.Attribute):
            words = [node.attr]
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            words = [node.name]
        elif isinstance(node, ast.arg):
            words = [node.arg]
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            words = [node.value]
        out.extend(f"{getattr(node, 'lineno', 0)} names a phone: {w[:40]!r}"
                   for w in words if "phone" in w.lower())
    return out


#: The one module allowed to construct a matplotlib canvas. Every plot canvas is
#: built through ``make_canvas`` so that it declares itself to the phone shell
#: () instead of being found by a duck type.
CANVAS_BUILDER = "widgets/canvas.py"


def direct_canvas_constructions(files: list[Path]) -> list[str]:
    """Calls that build a matplotlib Qt canvas outside :data:`CANVAS_BUILDER`:
    ``["file:line name", ...]``. A canvas is built by a call to a name or
    attribute that starts ``FigureCanvasQT`` or is ``FigureCanvas`` (``FigureCanvasQTAgg(fig)``, the
    attribute call ``runtime.FigureCanvas(fig)``) or by a name the module
    bound from ``matplotlib.backends.backend_qt*`` — under any alias; the tree
    had ``FigureCanvas``, ``_FigureCanvas``, ``_StatsFCA`` and ``_FC``. A
    non-Qt canvas (``FigureCanvasAgg``, for an export) is not a widget and is
    not this rule's."""
    out: list[str] = []
    for path in files:
        if rel(path) == CANVAS_BUILDER:
            continue
        tree = parse_source(path)
        aliases = {
            alias.asname or alias.name
            for node in ast.walk(tree)
            if isinstance(node, ast.ImportFrom) and node.module
            and node.module.startswith("matplotlib.backends.backend_qt")
            for alias in node.names if alias.name.startswith("FigureCanvas")}
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            fn = node.func
            name = fn.id if isinstance(fn, ast.Name) else fn.attr if isinstance(fn, ast.Attribute) else ""
            bare = name.lstrip("_")
            if name in aliases or bare.startswith("FigureCanvasQT") or bare == "FigureCanvas":
                out.append(f"{rel(path)}:{node.lineno} {name}(...)")
    return out


def pages_without_a_phone_decision(registry) -> list[str]:
    """Top-level pages whose ``on_phone`` is still unset: a page states whether
    phone layout offers it, so one added later cannot become phone-visible by
    being forgotten."""
    return [d.name for d in registry.top_level() if d.on_phone is None]


# ── the tests ───────────────────────────────────────────────────────────────

def test_data_and_drawing_layers_never_read_the_mode():
    offenders = data_and_drawing_reads_of_the_mode(python_sources())
    assert not offenders, (
        "renderers, collectors, *_compute.py and domain/, services/, pipeline/, util/ "
        "receive their sizes as arguments and never import the phone-layout mode "
        "():\n  " + "\n  ".join(offenders))


def test_every_read_of_the_mode_outside_the_sanctioned_layers_is_rostered():
    offenders = unrostered_reads(python_sources())
    assert not offenders, (
        "a read of phone_layout outside ui/, core/, *_phone.py and *phone_view.py needs a "
        "MODE_READ_ROSTER entry with a reason — or belongs in one of those layers instead "
        "():\n  " + "\n  ".join(offenders))


def test_the_roster_describes_only_real_reads():
    stale = stale_roster_entries(python_sources())
    assert not stale, (
        "these MODE_READ_ROSTER entries no longer match a read — delete them, so the roster "
        "only shrinks:\n  " + "\n  ".join(stale))


def test_the_shell_recognises_no_more_widgets_by_name_than_the_budget():
    sites = recognised_by_name(parse_source(REPO_ROOT / SHELL))
    listing = "\n  ".join(f"{SHELL}:{line} {what}" for line, what in sites)
    assert len(sites) <= RECOGNISED_BY_NAME_BUDGET, (
        f"{len(sites)} sites recognise a widget by name, against a budget of "
        f"{RECOGNISED_BY_NAME_BUDGET}. A widget declares its kind where it is built "
        f"(); do not add a name to the shell:\n  " + listing)
    assert len(sites) == RECOGNISED_BY_NAME_BUDGET, (
        f"the shell now recognises {len(sites)} widgets by name and the budget says "
        f"{RECOGNISED_BY_NAME_BUDGET}: lower RECOGNISED_BY_NAME_BUDGET to {len(sites)} "
        f"in the same commit.\n  " + listing)


def test_the_shell_probes_no_widget_for_what_it_is():
    sites = widget_probes(parse_source(REPO_ROOT / SHELL))
    assert not sites, (
        "a widget declares what it can do in widgets.form_registry; the shell does not test its class or duck-type "
        "it:\n  " + "\n  ".join(f"{SHELL}:{line} {what}" for line, what in sites))


def test_the_form_registry_knows_kinds_and_not_phones():
    offenders = form_registry_violations(REPO_ROOT / FORM_REGISTRY)
    assert not offenders, (
        f"{FORM_REGISTRY} is a widgets/ module that records which widgets have an alternate form; "
        "it must import nothing from the application and name no layout "
        "():\n  " + "\n  ".join(offenders))


def test_every_plot_canvas_is_built_through_make_canvas():
    offenders = direct_canvas_constructions(python_sources())
    assert not offenders, (
        f"build a plot canvas with widgets.canvas.make_canvas, not a FigureCanvas call, so it "
        f"declares itself to phone layout (); {len(offenders)} site(s):\n  "
        + "\n  ".join(offenders))


def test_every_top_level_page_states_whether_phone_layout_offers_it():
    from review.features import registry
    undecided = pages_without_a_phone_decision(registry.build_feature_registry())
    assert not undecided, (
        f"set on_phone=True or False on these FeatureDescriptors (): {undecided}")


def test_phone_layout_hides_review_csv_and_batch_export_and_nothing_else():
    """What ``allwell`` hands the shell as ``phone_hidden_sections``, from the
    registry. Wrong implementation: the hand-written pair it replaced would pass
    this too, so the guard above is what stops a new page being left out."""
    from review.features import registry
    assert registry.build_feature_registry().hidden_on_phone() == ["Review CSV", "Batch Export"]
