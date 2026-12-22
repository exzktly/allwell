"""The 3-D view as a feature: in the full app and in thin (Q172: on in every build that has the Segmentation page), absent from
a profile that leaves it out, and its packages leaving the binary with it — the runtime registry and the build's catalog agree."""

from __future__ import annotations

import tomllib
from pathlib import Path

import pytest

pytest.importorskip("PySide6")

from core.profile import FULL, load_profile
from review.features.registry import build_feature_registry

REPO = Path(__file__).resolve().parent.parent
CATALOG = tomllib.loads((REPO / "profiles" / "full.toml").read_text(encoding="utf-8"))["feature"]


def _entry():
    return next(e for e in CATALOG if e.get("name") == "3-D View")


def test_the_full_app_and_thin_have_the_3d_view_and_its_services():
    for profile in (FULL, load_profile("thin")):
        reg = build_feature_registry(profile)
        assert reg.get("3-D View") is not None, profile.name
        for key in ("view_3d.open", "view_3d.can_open", "view_3d.phone_note"):
            assert reg.service(key) is not None, (profile.name, key)
        # The stack it reads comes from the Segmentation page, which these builds keep.
        assert reg.service("image_browser.stack_source") is not None


def test_a_profile_without_it_has_no_service_so_no_control_is_built():
    reg = build_feature_registry(load_profile("plotting_only"))
    assert reg.get("3-D View") is None
    assert reg.service("view_3d.open") is None


def test_the_catalog_entry_owns_the_package_and_the_drawing_packages():
    entry = _entry()
    assert entry["paths"] == ["review/features/view_3d"]
    assert set(entry["deps"]) == {"vispy", "OpenGL", "freetype", "hsluv"}
    assert "kiwisolver" not in entry["deps"]          # matplotlib needs it in every build
    assert "opt_in" not in entry                      # Q172: no opt-in rule


def test_the_binary_drops_the_packages_exactly_when_the_runtime_drops_the_feature():
    import sys

    sys.path.insert(0, str(REPO / "scripts"))
    from profile_build import compute_exclusions

    full = compute_exclusions(CATALOG, None)
    assert "3-D View" not in full.features and "vispy" not in full.deps
    thin = load_profile("thin")
    ex = compute_exclusions(CATALOG, thin.features, thin.subtabs)
    assert "3-D View" not in ex.features and "vispy" not in ex.deps
    po = load_profile("plotting_only")
    ex = compute_exclusions(CATALOG, po.features, po.subtabs)
    assert "3-D View" in ex.features
    assert "review/features/view_3d" in ex.repo_paths
    assert {"vispy", "OpenGL", "freetype", "hsluv"} <= set(ex.deps)
    for profile in (FULL, thin, po):            # one predicate: the runtime and the catalog give the same answer
        in_runtime = build_feature_registry(profile).get("3-D View") is not None
        in_binary = "3-D View" not in compute_exclusions(CATALOG, profile.features, profile.subtabs).features
        assert in_runtime == in_binary, profile.name


def test_the_manual_s_section_goes_with_the_feature():
    import sys

    sys.path.insert(0, str(REPO / "scripts"))
    from profile_build import trim_readme_for_profile

    readme = (REPO / "_Docs" / "Markdowns" / "README_WellViewer.md").read_text(encoding="utf-8")
    assert "\n### 3-D view\n" in readme
    po = load_profile("plotting_only")
    assert "\n### 3-D view\n" not in trim_readme_for_profile(readme, po.features, po.subtabs)
    thin = load_profile("thin")
    assert "\n### 3-D view\n" in trim_readme_for_profile(readme, thin.features, thin.subtabs)


def test_the_spec_bundles_vispy_s_backend_shaders_and_gl_dat_and_no_longer_excludes_qt_opengl():
    spec = (REPO / "_Docs" / "_Installation" / "all_well.spec").read_text(encoding="utf-8")
    excludes = spec.split("_qt_excludes = [", 1)[1].split("]", 1)[0]
    for module in ("PySide6.QtOpenGL\"", "PySide6.QtOpenGLWidgets", "PySide6.QtTest"):
        assert module not in excludes, module
    block = spec.split('if _dep_included("vispy", "OpenGL"):', 1)[1].split("\n\n", 1)[0]
    assert '"vispy.app.backends._pyside6"' in block and '"vispy.app.backends._qt"' in block
    assert 'collect_data_files("vispy")' in block and 'collect_data_files("OpenGL")' in block
    assert "find_spec" in block and "raise SystemExit" in block


def test_requirements_pin_both_packages_and_the_test_stack_does_not():
    req = (REPO / "requirements.txt").read_text(encoding="utf-8").splitlines()
    assert "vispy==0.17.0" in req and "PyOpenGL==4.0.0" in req
    dev = (REPO / "tests" / "requirements-dev.txt").read_text(encoding="utf-8").lower()
    assert "vispy" not in dev and "pyopengl" not in dev
    remote = (REPO / "requirements-remote.txt").read_text(encoding="utf-8").lower()
    assert "vispy" not in remote and "pyopengl" not in remote
    gl = (REPO / "tests" / "requirements-gl.txt").read_text(encoding="utf-8").splitlines()
    assert "-r requirements-dev.txt" in gl and "vispy==0.17.0" in gl and "PyOpenGL==4.0.0" in gl
