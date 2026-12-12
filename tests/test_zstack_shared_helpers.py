"""The Z-stack work's shared helpers: one home each for what several rows had written again (tracker H9, audit §10.18).

Each section below belongs to one row of the split H9 (a, b, ...), so that two rows adding tests here merge by
appending a section.
"""

from __future__ import annotations

import ast
import io
import zipfile

import numpy as np
import pytest
import tifffile

from tests._repo_scan import parse_source, python_sources, rel

# ═════════════════════════════════════════════════════════════════════════════════════════════════════════════════════
# H9b -- one TIFF header, one page-0 read, one exact cast back (audit A4, A8, A9)
# ═════════════════════════════════════════════════════════════════════════════════════════════════════════════════════

ROWS, COLUMNS = 16, 20


def _tif(array: np.ndarray, **kw) -> bytes:
    buf = io.BytesIO()
    tifffile.imwrite(buf, array, **kw)
    return buf.getvalue()


def _grey() -> bytes:
    return _tif(np.arange(ROWS * COLUMNS, dtype=np.uint16).reshape(ROWS, COLUMNS))


def _multipage() -> bytes:
    planes = np.stack([np.full((ROWS, COLUMNS), 10 * (i + 1), dtype=np.uint8) for i in range(4)])
    return _tif(planes, photometric="minisblack")


def _planar_colour(equal: bool = True) -> bytes:
    """A planar RGB page: its ``page.shape`` is ``(3, ROWS, COLUMNS)``, which a 3-page stack's would be too."""
    rgb = np.stack([np.full((ROWS, COLUMNS), 7 + (0 if equal else 5 * c), dtype=np.uint8) for c in range(3)])
    return _tif(rgb, photometric="rgb", planarconfig="separate")


def _z_and_c() -> bytes:
    """A member whose axes the reader will not guess at: a Z axis and a channel axis (CZYX)."""
    return _tif(np.zeros((2, 3, ROWS, COLUMNS), dtype=np.uint8), photometric="minisblack", metadata={"axes": "CZYX"})


def test_the_planar_colour_fixture_is_the_trap():
    """The member the helper exists for: the page's own shape leads with the colour planes."""
    with tifffile.TiffFile(io.BytesIO(_planar_colour())) as tif:
        assert tuple(tif.pages[0].shape) == (3, ROWS, COLUMNS)


@pytest.mark.parametrize("make, depth, dtype", [
    (_grey, 1, np.uint16),
    (_multipage, 4, np.uint8),
    (_planar_colour, 1, np.uint8),
])
def test_stack_header_of_grey_multipage_and_planar_colour(make, depth, dtype):
    from pipeline.zstack import stack_header

    assert stack_header(make()) == (ROWS, COLUMNS, np.dtype(dtype), depth)


def test_stack_header_takes_a_path_a_file_and_an_open_source(tmp_path):
    from pipeline.zstack import open_stack, stack_header

    path = tmp_path / "m.tif"
    path.write_bytes(_multipage())
    want = (ROWS, COLUMNS, np.dtype(np.uint8), 4)
    assert stack_header(path) == want
    assert stack_header(str(path)) == want
    with open(path, "rb") as fh:
        assert stack_header(fh) == want
    with open_stack(path) as st:
        assert stack_header(st) == want


def test_stack_header_refuses_what_every_other_read_refuses():
    from pipeline.zstack import stack_header

    with pytest.raises(ValueError, match="Z axis and a channel axis"):
        stack_header(_z_and_c())


def _archive(tmp_path, **members: bytes):
    path = tmp_path / "well.zip"
    with zipfile.ZipFile(path, "w") as zf:
        for name, data in members.items():
            zf.writestr(name, data)
    return path


def test_a_planar_colour_member_is_rows_by_columns_at_every_header_peek(tmp_path):
    """The sites disagreed (audit A4): ``tracking._header`` gave ``(3, 16, 20)``, ``_tile_shape`` ``(16, 20)``."""
    from pipeline import tracking
    from review.features.nanowell.full_montage_compute import _tile_shape

    path = _archive(tmp_path, **{"c.tif": _planar_colour(), "g.tif": _grey(), "s.tif": _multipage()})
    with zipfile.ZipFile(path) as zf:
        assert tracking._header(zf, "c.tif") == ((ROWS, COLUMNS), np.dtype(np.uint8))
        assert tracking._header(zf, "g.tif") == ((ROWS, COLUMNS), np.dtype(np.uint16))
        assert tracking._raw_header(zf, "c.tif") == ((ROWS, COLUMNS), np.dtype(np.uint8), 1)
        assert tracking._raw_header(zf, "s.tif") == ((ROWS, COLUMNS), np.dtype(np.uint8), 4)
    for member in ("c.tif", "g.tif", "s.tif"):
        assert _tile_shape(path, member) == (ROWS, COLUMNS)


def test_a_raw_member_the_reader_would_not_guess_at_is_a_skipped_field(tmp_path):
    from pipeline.tracking import FieldSkipped, _raw_header

    path = _archive(tmp_path, **{"x.tif": _z_and_c()})
    with zipfile.ZipFile(path) as zf, pytest.raises(FieldSkipped, match="x.tif"):
        _raw_header(zf, "x.tif")


@pytest.mark.parametrize("make, want", [
    (_grey, np.arange(ROWS * COLUMNS, dtype=np.uint16).reshape(ROWS, COLUMNS)),
    (_multipage, np.full((ROWS, COLUMNS), 10, dtype=np.uint8)),
    (_planar_colour, np.full((ROWS, COLUMNS), 7, dtype=np.uint8)),
])
def test_read_page0_2d_is_page_zero_in_its_own_dtype(make, want):
    from pipeline.zstack import read_page0_2d

    got = read_page0_2d(make(), "member.tif")
    assert got.dtype == want.dtype and got.shape == (ROWS, COLUMNS)
    assert np.array_equal(got, want)


def test_read_page0_2d_refuses_a_colour_image_whose_planes_differ_naming_it():
    from pipeline.zstack import ColourImageError, read_page0_2d

    with pytest.raises(ColourImageError, match="member.tif"):
        read_page0_2d(_planar_colour(equal=False), "member.tif")


def test_every_page0_reader_is_that_one_read(tmp_path):
    """The four copies (A8) agree with it on each kind of member, planar colour (the one that differs by shape) included."""
    from pipeline.auto_threshold import _read_one_plane
    from pipeline.io import load_2d_gray_with_ceiling
    from pipeline.nanowell_tiles import read_native
    from pipeline.tracking import _read_raw_plane
    from pipeline.zstack import read_page0_2d

    for make in (_grey, _multipage, _planar_colour):
        data = make()
        want = read_page0_2d(data, "m.tif")
        assert np.array_equal(read_native(data), want) and read_native(data).dtype == want.dtype
        assert np.array_equal(_read_one_plane(data, "m.tif"), want)
        image, ceiling = load_2d_gray_with_ceiling(io.BytesIO(data))
        assert np.array_equal(image, want.astype(np.float32)) and ceiling == float(np.iinfo(want.dtype).max)
        path = _archive(tmp_path, **{"m.tif": data})
        with zipfile.ZipFile(path) as zf:
            plane, _index = _read_raw_plane(zf, "m.tif", (ROWS, COLUMNS), None)
        assert np.array_equal(plane, want) and plane.dtype == want.dtype


def test_native_dtype_casts_back_only_when_exact():
    from pipeline.zstack import native_dtype

    whole = np.array([[0, 5], [65535, 300]], dtype=np.float32)
    back = native_dtype(whole, np.uint16)
    assert back.dtype == np.uint16 and np.array_equal(back, whole)

    mean = np.array([[0.5, 5.0]], dtype=np.float32)          # the mean of two planes: not an integer
    kept = native_dtype(mean, np.uint16)
    assert kept.dtype == np.float32 and kept is mean

    over = np.array([[70000.0]], dtype=np.float32)           # does not fit the member's dtype
    assert native_dtype(over, np.uint16).dtype == np.float32


def test_a_reduced_member_comes_back_in_its_dtype_through_the_one_cast(tmp_path):
    from pipeline.tracking import _read_raw_plane
    from pipeline.zstack import ZSpec

    path = _archive(tmp_path, **{"s.tif": _multipage()})
    with zipfile.ZipFile(path) as zf:
        plane, _ = _read_raw_plane(zf, "s.tif", (ROWS, COLUMNS), ZSpec("max"))
        assert plane.dtype == np.uint8 and int(plane[0, 0]) == 40
        mean, _ = _read_raw_plane(zf, "s.tif", (ROWS, COLUMNS), ZSpec("mean"))
        assert mean.dtype == np.float32 and float(mean[0, 0]) == 25.0


# -- the guard: nothing outside pipeline/zstack.py reads a TIFF header for a shape ------------------------------------

#: The module that owns the header read, and the functions elsewhere that read one for a shape anyway, each with why.
HEADER_HOME = "pipeline/zstack.py"
HEADER_EXEMPT: dict[str, str] = {
    "pipeline/ome_explode.py::read_ome_layout": (
        "The OME converter reads the whole-file series layout (axes and the plate's ordered shape) of a single "
        "multi-series OME-TIFF it is exploding into per-well files; that is a file's series shape, not the size "
        "of one page of a member the pipeline reads, so it has no page-0 shape for stack_header to answer."
    ),
}


def _is_attr(node: ast.AST, name: str) -> bool:
    return isinstance(node, ast.Attribute) and node.attr == name


def _pages_or_series(node: ast.AST, bound: dict[str, str] | None = None) -> str | None:
    """``"pages"`` / ``"series"`` when *node* is ``<x>.pages`` / ``<x>.series`` (optionally indexed or wrapped in
    ``iter`` / ``list`` / ``enumerate``) or a name *bound* to one, else ``None``."""
    if isinstance(node, ast.Call) and node.args and isinstance(node.func, ast.Name) \
            and node.func.id in ("iter", "list", "enumerate"):
        return _pages_or_series(node.args[0], bound)
    if isinstance(node, ast.Subscript):
        return _pages_or_series(node.value, bound)
    if isinstance(node, ast.Name) and bound and node.id in bound:
        return bound[node.id]
    for name in ("pages", "series"):
        if _is_attr(node, name):
            return name
    return None


def _header_reads(tree: ast.AST) -> list[tuple[str, int, str]]:
    """``(function, line, what)`` of each ``.imagelength`` / ``.imagewidth``, each ``<x>.pages[0]``, and each
    ``.shape`` of a TIFF page or series: ``<x>.series[i].shape``, ``<x>.pages[i].shape``, and ``.shape`` of a name
    (or an item of one) bound by ``for page in <x>.pages`` or ``name = list(<x>.series)`` in the same function."""
    found: list[tuple[str, int, str]] = []

    def visit(node: ast.AST, scope: str, bound: dict[str, str]) -> None:
        for child in ast.iter_child_nodes(node):
            inner, inner_bound = scope, bound
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                inner = f"{scope}.{child.name}" if scope else child.name
                inner_bound = {}
            if isinstance(child, (ast.For, ast.AsyncFor)) and isinstance(child.target, ast.Name) \
                    and _pages_or_series(child.iter, bound):
                bound[child.target.id] = _pages_or_series(child.iter, bound)
            if isinstance(child, ast.Assign) and len(child.targets) == 1 and isinstance(child.targets[0], ast.Name) \
                    and _pages_or_series(child.value, bound):
                bound[child.targets[0].id] = _pages_or_series(child.value, bound)
            if isinstance(child, ast.Attribute) and child.attr in ("imagelength", "imagewidth"):
                found.append((scope, child.lineno, child.attr))
            if (isinstance(child, ast.Subscript) and isinstance(child.value, ast.Attribute)
                    and child.value.attr == "pages" and isinstance(child.slice, ast.Constant)
                    and child.slice.value == 0):
                found.append((scope, child.lineno, "pages[0]"))
            if _is_attr(child, "shape"):
                kind = _pages_or_series(child.value, bound)
                if kind and (isinstance(child.value, ast.Subscript) or isinstance(child.value, ast.Name)):
                    found.append((scope, child.lineno, f"{kind} .shape"))
            visit(child, inner, inner_bound)

    visit(tree, "", {})
    return found


def _offenders() -> list[str]:
    out = []
    for path in python_sources():
        if rel(path) == HEADER_HOME:
            continue
        for scope, line, what in _header_reads(parse_source(path)):
            if f"{rel(path)}::{scope}" not in HEADER_EXEMPT:
                out.append(f"{rel(path)}:{line} {scope or '<module>'} reads {what}")
    return out


def test_no_module_outside_zstack_reads_a_header_for_a_shape():
    offenders = _offenders()
    assert not offenders, (
        f"{len(offenders)} read(s) of a TIFF page's size outside {HEADER_HOME}: " + "; ".join(offenders)
        + ". Call pipeline.zstack.stack_header(data) -> (rows, columns, dtype, depth); a planar colour page's "
        "`shape` leads with its colour planes, and the sites that read it by hand disagreed (audit A4)."
    )


def test_the_header_exemptions_are_live():
    seen = {f"{rel(p)}::{scope}" for p in python_sources() if rel(p) != HEADER_HOME
            for scope, _line, _what in _header_reads(parse_source(p))}
    dead = sorted(set(HEADER_EXEMPT) - seen)
    assert not dead, f"exemption(s) naming no header read: {dead}"
    assert all(len(reason) > 20 for reason in HEADER_EXEMPT.values())


def test_the_header_guard_sees_each_spelling():
    src = (
        "def a(tif):\n    return tif.pages[0].imagelength\n"
        "def b(page):\n    return page.imagewidth\n"
        "def c(tif):\n    return tif.pages[0].shape\n"
        "def d(pages):\n    return pages[0]\n"
    )
    got = [(scope, what) for scope, _line, what in _header_reads(ast.parse(src))]
    assert got == [("a", "imagelength"), ("a", "pages[0]"), ("b", "imagewidth"), ("c", "pages .shape"), ("c", "pages[0]")]
