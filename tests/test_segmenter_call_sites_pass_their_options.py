"""Every place the pipeline builds the nanowell count's segmenter passes the run's options to it.

The count's Cellpose model and thresholds reach Cellpose only through ``NanowellSettings.segmenter_options()``
(``tests/test_nanowell_count_takes_cellpose_thresholds.py`` follows a typed threshold to Cellpose's call). The run
and Test detection each build the segmenter at a call site of their own, and the tests there build one themselves,
so a call site that named only the model would pass them all and count at Cellpose's defaults: reverting the run's
line to that form left every one of them green. This guard reads the whole tree, so it lives in the fast lane.
"""

from __future__ import annotations


def _segmenter_calls(tree):
    import ast

    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", None)
            if name in ("cellpose_segmenter", "cellpose_volume_segmenter"):
                yield node


def _forwarded_options(tree) -> set[int]:
    """Line numbers of the calls that pass on, as ``**name``, the very ``**name`` their own function was given: a
    segmenter factory handing its caller's options to the one it builds on (``cellpose_volume_segmenter`` to
    ``cellpose_segmenter``). The options are then the caller's to pass, and the caller is a call site this guard reads."""
    import ast

    forwarded = set()
    for fn in ast.walk(tree):
        if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)) and fn.args.kwarg is not None:
            for call in ast.walk(fn):
                if isinstance(call, ast.Call) and any(
                        k.arg is None and isinstance(k.value, ast.Name) and k.value.id == fn.args.kwarg.arg
                        for k in call.keywords):
                    forwarded.add(call.lineno)
    return forwarded


def _offenders(sources) -> list[str]:
    """Each call that builds the count's segmenter without ``**settings.segmenter_options()``, which is where the
    model and the thresholds come from: a call that names ``model_type`` itself counts at Cellpose's defaults."""
    import ast

    bad = []
    for name, tree in sources:
        forwarded = _forwarded_options(tree)
        for call in _segmenter_calls(tree):
            if call.lineno in forwarded and not any(k.arg == "model_type" for k in call.keywords):
                continue
            starred = [k.value for k in call.keywords if k.arg is None]
            ok = any(isinstance(v, ast.Call) and isinstance(v.func, ast.Attribute)
                     and v.func.attr == "segmenter_options" for v in starred)
            if not ok or any(k.arg == "model_type" for k in call.keywords):
                bad.append(f"{name}:{call.lineno}")
    return bad


def test_every_place_the_pipeline_builds_the_count_s_segmenter_passes_its_options():
    """The run and Test detection each build the segmenter at their own call site; the tests above build one
    themselves, so a call site that still named only the model would pass them all and count at the defaults."""
    from tests._repo_scan import parse_source, python_sources, rel

    sources = [(rel(p), parse_source(p)) for p in python_sources()]
    calls = [(n, c) for n, t in sources for c in _segmenter_calls(t) if not n.startswith("tests/")]
    assert len(calls) >= 2, f"expected the run's and Test detection's call sites, found {[n for n, _ in calls]}"
    offenders = _offenders([(n, t) for n, t in sources if not n.startswith("tests/")])
    assert not offenders, ("these build the nanowell count's segmenter without **settings.segmenter_options(), so "
                           f"they ignore the run's thresholds: {offenders}")


def test_the_call_site_guard_bites():
    from tests._repo_scan import parse_text

    bad = parse_text("seg = nm.cellpose_segmenter(d, model_type=settings.cellpose_model)\n")
    good = parse_text("seg = nm.cellpose_segmenter(d, **settings.segmenter_options())\n")
    assert _offenders([("bad.py", bad)]) == ["bad.py:1"]
    assert _offenders([("good.py", good)]) == []


def test_the_guard_reads_the_volume_segmenter_and_a_forward_is_not_a_way_round_it():
    from tests._repo_scan import parse_text

    forwarding = parse_text("def cellpose_volume_segmenter(d, plan, **options):\n    return cellpose_segmenter(d, **options)\n")
    stray = parse_text("def f(d, **options):\n    return cellpose_segmenter(d, **other)\n")
    volume_bad = parse_text("seg = nm.cellpose_volume_segmenter(d, plan, model_type=m)\n")
    volume_good = parse_text("seg = nm.cellpose_volume_segmenter(d, plan, **settings.segmenter_options())\n")
    assert _offenders([("fwd.py", forwarding)]) == []
    assert _offenders([("stray.py", stray)]) == ["stray.py:2"]
    assert _offenders([("vb.py", volume_bad)]) == ["vb.py:1"]
    assert _offenders([("vg.py", volume_good)]) == []
