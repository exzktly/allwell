"""Every ``matplotlib.rc_context`` a save enters is entered under one lock (``widgets/rc_lock.py``).

rcParams belong to the whole process, and ``rc_context`` writes back **every** parameter it copied on entry. Batch
Export saves on a worker thread while the window can save a figure or copy one to the clipboard, so two contexts can
overlap, and the one that leaves last puts back the other's overrides. The first test opens two saves' contexts in the
order that leaked; the second holds that no application module enters ``rc_context`` except through the lock.
"""
from __future__ import annotations

import ast
import threading

from tests._repo_scan import parse_source, python_sources, rel


def test_two_threads_saving_at_once_never_leave_one_another_s_rcparams_behind():
    """Two saves' contexts, opened in the order that leaked without the lock: A enters, B enters (copying A's
    override), A leaves, B leaves and writes back A's. Under the lock B waits for A, and nothing survives either."""
    import matplotlib

    from widgets.rc_lock import rc_overrides

    before = matplotlib.rcParams["svg.fonttype"]
    a_inside, b_tried, release_a = threading.Event(), threading.Event(), threading.Event()
    order: list[str] = []

    def a():
        with rc_overrides({"svg.fonttype": "none"}):
            order.append("a in")
            a_inside.set()
            assert release_a.wait(10)
            order.append("a out")

    def b():
        assert a_inside.wait(10)
        b_tried.set()
        with rc_overrides({"ps.fonttype": 42}):
            order.append("b in")

    ta, tb = threading.Thread(target=a), threading.Thread(target=b)
    ta.start()
    tb.start()
    assert b_tried.wait(10)
    tb.join(0.3)
    assert tb.is_alive(), "the second save entered its context while the first was still in its own"
    release_a.set()
    ta.join(10)
    tb.join(10)
    assert order == ["a in", "a out", "b in"]
    assert matplotlib.rcParams["svg.fonttype"] == before, "the first save's override outlived both"


def test_no_save_enters_rc_context_except_through_the_lock():
    offenders = []
    for path in python_sources():
        if rel(path) == "widgets/rc_lock.py":
            continue
        for node in ast.walk(parse_source(path)):
            if isinstance(node, ast.Attribute) and node.attr == "rc_context":
                offenders.append(f"{rel(path)}:{node.lineno}")
    assert offenders == [], f"rc_context entered without widgets.rc_lock: {offenders}"


#: Formats whose writer reads no rcParam any save overrides (``svg.fonttype``, ``ps.fonttype``, ``pdf.fonttype``).
_RASTER = frozenset({"png", "tiff", "tif", "jpg", "jpeg"})


def _lock_names(tree: ast.AST) -> set[str]:
    """The names this module binds ``widgets.rc_lock.rc_overrides`` to (``rc_overrides``, ``locked_rc``, …)."""
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == "widgets.rc_lock":
            names |= {alias.asname or alias.name for alias in node.names if alias.name == "rc_overrides"}
    return names


def _enters_the_lock(node: ast.With, names: set[str]) -> bool:
    for item in node.items:
        call = item.context_expr
        if isinstance(call, ast.Call):
            func = call.func
            name = func.id if isinstance(func, ast.Name) else func.attr if isinstance(func, ast.Attribute) else ""
            if name in names:
                return True
    return False


def _unlocked_vector_saves(tree: ast.AST) -> list[int]:
    """Line numbers of ``savefig`` calls that may write a vector format and are not inside ``with rc_overrides(...)``.

    A call is a raster save only when its ``format=`` is a raster literal; one with no format (a path's extension, or
    a ``PdfPages``) or a format read from a variable may be SVG, EPS or PDF, whose writers read the font-type rcParams
    a save on another thread can hold overridden."""
    names = _lock_names(tree)
    found: list[int] = []

    def visit(node: ast.AST, locked: bool) -> None:
        if isinstance(node, (ast.With, ast.AsyncWith)) and _enters_the_lock(node, names):
            locked = True
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "savefig"
                and not locked):
            fmt = next((kw.value for kw in node.keywords if kw.arg == "format"), None)
            raster = isinstance(fmt, ast.Constant) and str(fmt.value).lower() in _RASTER
            if not raster:
                found.append(node.lineno)
        for child in ast.iter_child_nodes(node):
            visit(child, locked)

    visit(tree, False)
    return found


def test_every_save_that_may_write_a_vector_format_holds_the_lock():
    """An SVG, EPS or PDF writer reads ``svg.fonttype`` / ``ps.fonttype`` / ``pdf.fonttype`` as it writes. Batch Export
    holds those overridden on its worker for the length of each of its own saves, so a save on the window's thread that
    does not take the lock writes its file under the export's setting — an SVG whose text is ``<text>`` elements when
    every other save of that format outlines it, or the reverse. Taking the lock (``rc_overrides()``, with no overrides
    of its own) is what keeps the two apart."""
    offenders = []
    for path in python_sources():
        tree = parse_source(path)
        offenders += [f"{rel(path)}:{line}" for line in _unlocked_vector_saves(tree)]
    assert offenders == [], f"a figure saved in a format that may be vector without widgets.rc_lock: {offenders}"


def _saved_while_an_export_holds_its_override(save) -> bytes:
    """What *save* writes when it runs while an export, on another thread, holds ``svg.fonttype = "none"``."""
    from widgets.rc_lock import rc_overrides

    inside, done, got = threading.Event(), threading.Event(), {}

    def export_worker():
        with rc_overrides({"svg.fonttype": "none"}):
            inside.set()
            done.wait(10)

    held = threading.Thread(target=export_worker)
    held.start()
    assert inside.wait(10)
    writer = threading.Thread(target=lambda: got.setdefault("svg", save()))
    writer.start()
    writer.join(0.5)              # unlocked, the save has finished by now, under the export's setting
    done.set()
    held.join(10)
    writer.join(10)
    return got["svg"]


def _figure_with_text():
    from matplotlib.figure import Figure

    figure = Figure()
    figure.text(0.5, 0.5, "Cell 12")
    return figure


def test_the_image_table_s_file_export_does_not_take_an_export_s_override(tmp_path, monkeypatch):
    """The image table's Export… writing an SVG while Batch Export saves one. Matplotlib's default outlines text, so an
    SVG written under the lock has no ``<text`` element; one written under the export's override has one per label."""
    from types import SimpleNamespace

    from review.features.image_browser.image_table import export as table_export

    out = tmp_path / "table.svg"
    monkeypatch.setattr(table_export, "_build_export_figure", lambda _ctx: (_figure_with_text(), {"_dpi": 100}))
    monkeypatch.setattr(table_export.QFileDialog, "getSaveFileName", staticmethod(lambda *a, **k: (str(out), "")))
    monkeypatch.setattr(table_export, "partial_scan_clause", lambda _ctx: "")
    monkeypatch.setattr(table_export, "scale_bar_refusal_clause", lambda _ctx: "")
    status: list[str] = []
    ctx = SimpleNamespace(state=SimpleNamespace(dataset=SimpleNamespace(data_dir=None)), window=None,
                          notify=SimpleNamespace(set_status=status.append))

    def save() -> bytes:
        table_export.image_table_export(ctx)
        return out.read_bytes()

    svg = _saved_while_an_export_holds_its_override(save)
    assert status == ["Image table saved → table.svg"], status
    assert b"<svg" in svg and b"<text" not in svg, "the image table's SVG took the export's svg.fonttype"


def test_the_cell_inspector_s_picture_does_not_take_an_export_s_override(monkeypatch):
    """The cell inspector's saved picture (its SVG half) written while Batch Export saves an SVG."""
    from review.features.cell_inspector import renderer

    monkeypatch.setattr(renderer, "figure_height_in", lambda _inp: 3.0)
    monkeypatch.setattr(renderer, "draw_inspector", lambda fig, _inp: fig.text(0.5, 0.5, "Cell 12"))
    svg = _saved_while_an_export_holds_its_override(
        lambda: renderer.export(renderer.InspectorInputs(data=None, mesh=None))[1])
    assert b"<svg" in svg and b"<text" not in svg, "the cell inspector's SVG took the export's svg.fonttype"
