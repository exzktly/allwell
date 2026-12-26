"""Guard: every read of an input or output image member goes through ``pipeline.zstack``.

The pipeline measures *one plane* of whatever a microscope wrote, and a TIFF member is one of three things the
pixels alone do not tell apart: a plane, a colour image, or a stack (``pipeline/zstack.py``'s module docstring).
A reader that calls ``tifffile.imread`` takes whatever array tifffile returns, so a three-page member handed a
``(3, H, W)`` array to a detector, a planar-colour page was measured at its red plane, and a compressed member
with no decoder raised tifffile's bare ``ValueError`` instead of the sentence E0 wrote. The one function every
read goes through is :func:`pipeline.zstack.read_plane` (or ``read_stack`` / ``open_stack`` beside it), which
reads the file's own metadata, decodes the plane asked for alone, and says what it refused.

This test finds each function in the application that does one of two things:

* calls ``imread`` bound from ``tifffile``, ``skimage`` or ``imageio`` -- by name (``from tifffile import imread
  as r``; ``r(x)``), by attribute (``tifffile.imread``, ``iio.imread``, ``sio.imread`` where the alias was
  imported from one of those packages), or through a name that carries the module (``libs.tifffile.imread``,
  ``tifffile_module.imread``);
* calls ``TiffFile(`` *and* ``.asarray(`` in the same function, which is ``imread`` written out by hand.

Each such function is keyed ``"<path>::<qualname>"`` and must be in :data:`ALLOWED` with a written reason that
is specific to it. The scan covers every package root and the entry-point modules at the repository root
(``tests/_repo_scan.py``).

**What it cannot see.** The "``TiffFile(`` and ``.asarray()``" rule is decided inside one function. A file opened in
one function and decoded in another is invisible to it: ``pipeline/ome_explode.py`` (about line 1256, where a page
read happens away from the ``TiffFile`` that owns it) and ``pipeline/zstack.py`` itself (``open_stack`` opens,
``StackSource.plane`` decodes) are exactly that shape, which is why neither needs a roster entry and why a new
reader written that way would pass. A ``tifffile.imread`` call is caught wherever it is, and so is a TiffFile
imported under another name; a reader split across two functions is for review to notice.
"""

from __future__ import annotations

import ast

from tests._repo_scan import REPO_ROOT, parse_source, python_sources, rel

#: Packages whose ``imread`` takes whatever array the file holds.
_READER_PACKAGES = ("tifffile", "skimage", "imageio")

#: Every function that reads an image without the shared reader, with why it may. A key is ``"<path>::<qualname>"``;
#: ``"<path>::*"`` stands for every function in the file. An entry that stops naming a real reader fails
#: ``test_the_allowed_roster_is_live``, so the roster cannot outlive its sites (CLAUDE.md §7.5 #10).
ALLOWED: dict[str, str] = {
    "review/features/agent/image_files.py::read_page": (
        "Reads one page, by the number the request gives, of any TIFF in a folder the person allowed, for looking at. The file need not be "
        "a well's image: it can be a time series or a montage, whose pages are no planes of a stack. Nothing is measured from it."
    ),
    "pipeline/zstack_measure.py::load_cho": (
        "Reads whole (T, Z, Y, X) volumes of the public CHO set for the GPU measurement tool, on purpose, and the "
        "module is a file the Remotes dialog sends to a host without the rest of the repository, so it imports nothing "
        "of it but the dataset fetcher (its docstring) and cannot call pipeline.zstack. A decode that fails is caught by stack_data and recorded."
    ),
    "review/features/tracking/bundle_compute.py::read_returned": (
        "Reads the tracking bundle's own labels.tif that came back from the tracker, a T x Y x X stack by design "
        "(one frame per timepoint), whole: the bundle is not an input or output image member of a well."
    ),
    "review/features/tracking/roundtrip_compute.py::load_and_compare": (
        "Reads the bundle's own labels.tif it sent out, a T x Y x X stack by design, whole, to compare it with "
        "what came back."
    ),
    "review/features/tracking/_motile_launcher.py::_check_returned": (
        "Reads the bundle's own labels.tif and the labels that came back, both T x Y x X stacks by design, whole."
    ),
    "review/features/tracking/_motile_launcher.py::_run_window": (
        "Hands the bundle's own nuclear.tif, a T x Y x X stack by design, whole, to the napari window."
    ),
    "pipeline/nanowell_identity.py::*": (
        "Reads the PNG montages the run itself wrote (2-D by construction, skimage.io.imread); PNG has no "
        "pages, planes or codec question to ask."
    ),
}


def _is_reader_import(module: str) -> bool:
    return module.split(".")[0] in _READER_PACKAGES


def _import_bindings(tree: ast.AST) -> tuple[set[str], set[str], set[str]]:
    """``(names bound to imread, aliases bound to a reader package or one of its submodules, names bound to
    TiffFile)`` in *tree*."""
    imread_names: set[str] = set()
    package_aliases: set[str] = set()
    tiff_file_names: set[str] = {"TiffFile"}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module and _is_reader_import(node.module):
            for alias in node.names:
                if alias.name == "imread":
                    imread_names.add(alias.asname or alias.name)
                elif alias.name == "TiffFile":
                    tiff_file_names.add(alias.asname or alias.name)
                else:
                    package_aliases.add(alias.asname or alias.name)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if _is_reader_import(alias.name):
                    package_aliases.add(alias.asname or alias.name.split(".")[0])
    return imread_names, package_aliases, tiff_file_names


def _dotted(node: ast.AST) -> str:
    """``a.b.c`` for an attribute chain, ``""`` where it does not end in a plain name."""
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return ".".join(reversed(parts))
    return ""


def _own_nodes(function: ast.AST):
    """The nodes of *function* that are not inside a function nested in it (that one is its own scope)."""
    stack = list(ast.iter_child_nodes(function))
    while stack:
        node = stack.pop()
        yield node
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            stack.extend(ast.iter_child_nodes(node))


def _scopes(tree: ast.Module):
    """``(qualname, node)`` for the module (``"<module>"``) and every function in it."""
    yield "<module>", tree
    # A lambda is a scope of its own (``_own_nodes`` stops at it), so a read written as one is found here.
    for node in ast.walk(tree):
        if isinstance(node, ast.Lambda):
            yield f"<lambda>@{node.lineno}", node

    def walk(body, prefix: str):
        for node in body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                qual = f"{prefix}{node.name}"
                yield qual, node
                yield from walk(node.body, qual + ".")
            elif isinstance(node, ast.ClassDef):
                yield from walk(node.body, f"{prefix}{node.name}.")
            elif isinstance(node, (ast.If, ast.Try, ast.With, ast.For, ast.While)):
                inner = list(getattr(node, "body", [])) + list(getattr(node, "orelse", []))
                inner += list(getattr(node, "finalbody", []))
                for handler in getattr(node, "handlers", []):
                    inner += list(handler.body)
                yield from walk(inner, prefix)

    yield from walk(tree.body, "")


def _is_imread_call(call: ast.Call, imread_names: set[str], package_aliases: set[str]) -> bool:
    func = call.func
    if isinstance(func, ast.Name):
        return func.id in imread_names
    if isinstance(func, ast.Attribute) and func.attr == "imread":
        chain = _dotted(func.value)
        if not chain:
            return False
        head = chain.split(".")[0]
        lowered = chain.lower()
        return head in package_aliases or any(pkg in lowered for pkg in _READER_PACKAGES)
    return False


def reader_functions(tree: ast.Module) -> list[str]:
    """The qualified names of the functions in *tree* that read an image without the shared reader."""
    imread_names, package_aliases, tiff_file_names = _import_bindings(tree)
    found: list[str] = []
    for qual, scope in _scopes(tree):
        opens = decodes = False
        hit = False
        for node in _own_nodes(scope) if qual != "<module>" else _module_level_nodes(tree):
            if not isinstance(node, ast.Call):
                continue
            if _is_imread_call(node, imread_names, package_aliases):
                hit = True
                break
            func = node.func
            if (isinstance(func, ast.Name) and func.id in tiff_file_names) or (
                isinstance(func, ast.Attribute) and func.attr == "TiffFile"
            ):
                opens = True
            if isinstance(func, ast.Attribute) and func.attr == "asarray" and not _is_numpy(func.value):
                decodes = True
        if hit or (opens and decodes):
            found.append(qual)
    return found


def _is_numpy(node: ast.AST) -> bool:
    """``np.asarray`` / ``numpy.asarray`` are conversions of an array already in memory, not a decode."""
    return isinstance(node, ast.Name) and node.id in {"np", "numpy", "_np"}


def _module_level_nodes(tree: ast.Module):
    stack = list(tree.body)
    while stack:
        node = stack.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            continue
        yield node
        stack.extend(ast.iter_child_nodes(node))


def _site_key(path: str, qual: str) -> str:
    return f"{path}::{qual}"


def _allowed(key: str) -> bool:
    if key in ALLOWED:
        return True
    return f"{key.split('::')[0]}::*" in ALLOWED


def every_reader() -> list[str]:
    """``"<path>::<qualname>"`` for every reading function of the application, allowed or not."""
    out: list[str] = []
    for path in python_sources():
        for qual in reader_functions(parse_source(path)):
            out.append(_site_key(rel(path), qual))
    return out


def test_every_image_read_goes_through_zstack():
    offenders = sorted(key for key in every_reader() if not _allowed(key))
    assert not offenders, (
        f"{len(offenders)} function(s) read an input or output image without pipeline.zstack.read_plane / "
        "read_stack (tifffile.imread, skimage.io.imread, imageio's imread, or TiffFile(...).asarray()): "
        + ", ".join(offenders)
        + ". Read plane 0 with pipeline.zstack.read_plane(source, 0), or add the site to ALLOWED with the reason "
        "it must read a whole stack or a file that is not a well's image member."
    )


def test_the_allowed_roster_is_live():
    found = set(every_reader())
    files_with_a_reader = {key.split("::")[0] for key in found}
    dead = []
    for key in sorted(ALLOWED):
        path, _, qual = key.partition("::")
        if not (REPO_ROOT / path).is_file():
            continue          # a feature deleted from the tree takes its sites with it (test_track_feature_removable)
        if qual == "*":
            if path not in files_with_a_reader:
                dead.append(key)
        elif key not in found:
            dead.append(key)
    assert not dead, (
        "ALLOWED names a function that no longer reads an image this way (a stale entry would let a future "
        "reader in under its name): " + ", ".join(dead)
    )


def test_every_allowed_reason_is_written_for_its_site():
    short = sorted(key for key, reason in ALLOWED.items() if len(reason.split()) < 8)
    assert not short, f"ALLOWED entries with a reason too short to be about the site: {short}"
