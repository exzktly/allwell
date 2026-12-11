"""E0: a compressed TIF whose decoder is not installed is named, loudly, and the test stack can decode LZW.

No app is built. The missing-codec cases run in a subprocess started with ``sys.modules["imagecodecs"] = None``
before anything is imported, which is how an absent package looks to tifffile.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
import textwrap
import zipfile
from pathlib import Path

import numpy as np
import tifffile

from pipeline import tiff_codecs
from pipeline.io import load_2d_gray_with_ceiling
from pipeline.zstack import read_plane

REPO = Path(__file__).resolve().parent.parent


def _pin(path: Path) -> str:
    lines = [ln.strip() for ln in path.read_text(encoding="utf-8").splitlines()]
    pins = [ln for ln in lines if ln.startswith("imagecodecs==")]
    assert len(pins) == 1, f"{path} must pin imagecodecs exactly once, found {pins}"
    return pins[0]


def _resolved_pin(path: Path, seen: set[Path] | None = None) -> list[str]:
    """Every ``imagecodecs==`` pin reachable from ``path`` through ``-r`` includes."""
    seen = seen if seen is not None else set()
    if path in seen:
        return []
    seen.add(path)
    found: list[str] = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        if line.startswith("imagecodecs=="):
            found.append(line)
        elif line.startswith("-r "):
            found.extend(_resolved_pin(path.parent / line[3:].strip(), seen))
    return found


def _lzw_stack(path: Path) -> Path:
    pages = np.stack([np.full((12, 14), 100, np.uint16), np.full((12, 14), 200, np.uint16)])
    tifffile.imwrite(path, pages, compression="lzw", photometric="minisblack", metadata={"axes": "ZYX"})
    return path


def _without_imagecodecs(code: str) -> dict:
    prelude = (
        "import sys\n"
        "sys.modules['imagecodecs'] = None\n"
        f"sys.path.insert(0, {str(REPO)!r})\n"
    )
    out = subprocess.run([sys.executable, "-I", "-c", prelude + textwrap.dedent(code)],
                         capture_output=True, text=True, timeout=120, cwd=str(REPO))
    assert out.returncode == 0, out.stderr[-2000:]
    return json.loads(out.stdout.strip().splitlines()[-1])


def _sentence(codec: str, name: str, python: str) -> str:
    return (f"{name} is stored with {codec} compression, which needs the imagecodecs package, and it is not "
            f"installed in this Python ({python}). Install the version requirements-remote.txt pins.")


def test_every_install_path_pins_the_same_imagecodecs():
    expected = _pin(REPO / "requirements-remote.txt")
    assert expected.startswith("imagecodecs==")
    for rel in ("requirements.txt", "requirements-remote.txt", "requirements-remote-cellpose.txt",
                "tests/requirements-dev.txt"):
        assert _resolved_pin(REPO / rel) == [expected], rel
    spec = (REPO / "_Docs" / "_Installation" / "all_well.spec").read_text(encoding="utf-8")
    assert 'collect_all("imagecodecs")' in spec


def test_the_test_stack_decodes_lzw(tmp_path):
    src = _lzw_stack(tmp_path / "lzw.tif")
    img, ceiling = load_2d_gray_with_ceiling(src)
    assert float(img[0, 0]) == 100.0 and ceiling == 65535.0
    assert float(read_plane(src, 1)[0, 0]) == 200


def test_a_missing_codec_is_named_in_the_pipeline(tmp_path):
    src = _lzw_stack(tmp_path / "lzw_member.tif")
    got = _without_imagecodecs(f"""
        import json
        from pathlib import Path
        from pipeline.io import load_2d_gray_with_ceiling
        from pipeline.zstack import read_plane
        out = {{}}
        for key, call in (("io", lambda p: load_2d_gray_with_ceiling(p)), ("zstack", lambda p: read_plane(p, 1))):
            try:
                call(Path({str(src)!r}))
                out[key] = ["no error", ""]
            except Exception as exc:
                out[key] = [type(exc).__name__, str(exc), getattr(exc, "codec", None)]
        out["python"] = sys.executable
        print(json.dumps(out))
    """)
    for key in ("io", "zstack"):
        kind, message, codec = got[key]
        assert kind == "MissingCodecError", f"{key}: {kind}: {message}"
        assert codec == "LZW"
        assert message == _sentence("LZW", "lzw_member.tif", got["python"]), key


def test_a_broken_tif_is_not_called_a_codec_problem(tmp_path):
    # Uncompressed, so no codec is involved; cut in half so the file opens and its pixels fail to read
    # (tifffile: ValueError "failed to read N bytes"). A 40-byte cut fails at open with TiffFileError instead and
    # would not reach the decode the wrapper sits around.
    src = tmp_path / "half.tif"
    pages = np.stack([np.full((64, 64), 100, np.uint16), np.full((64, 64), 200, np.uint16)])
    tifffile.imwrite(src, pages, photometric="minisblack", metadata={"axes": "ZYX"})
    data = src.read_bytes()
    src.write_bytes(data[: len(data) // 2])
    got = _without_imagecodecs(f"""
        import json
        from pathlib import Path
        from pipeline.io import load_2d_gray_with_ceiling
        from pipeline.zstack import read_stack
        out = {{}}
        for key, call in (("io", lambda p: load_2d_gray_with_ceiling(p)), ("zstack", lambda p: read_stack(p))):
            try:
                call(Path({str(src)!r}))
                out[key] = ["no error", ""]
            except Exception as exc:
                out[key] = [type(exc).__name__, str(exc)]
        print(json.dumps(out))
    """)
    for key in ("io", "zstack"):
        kind, message = got[key]
        assert kind == "ValueError", f"{key}: {kind}: {message}"
        assert message.startswith("failed to read"), f"{key}: {message}"


def test_only_tifffiles_own_message_is_a_missing_codec():
    tifffile_text = "<COMPRESSION.LZW: 5> requires the 'imagecodecs' package"
    assert tiff_codecs.missing_codec(ValueError(tifffile_text)) == "LZW"
    assert tiff_codecs.missing_codec(ValueError("oops " + tifffile_text)) is None
    assert tiff_codecs.missing_codec(ValueError(tifffile_text + " and more")) is None
    assert tiff_codecs.missing_codec(KeyError(tifffile_text)) is None
    assert tiff_codecs.codec_error(ValueError("truncated"), "x.tif") is None


def test_review_logs_a_missing_codec_once(tmp_path):
    # In a subprocess because the once-per-codec set is module state of the process that first hit the codec.
    archive = tmp_path / "A01.zip"
    member_bytes = _lzw_stack(tmp_path / "m.tif").read_bytes()
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("A01_GFP_F001_0.tif", member_bytes)
        zf.writestr("A01_GFP_F002_0.tif", member_bytes)
        zf.writestr("A01_GFP_F003_0.tif", member_bytes)
        zf.writestr("A01_GFP_F004_0.tif", member_bytes)
    got = _without_imagecodecs(f"""
        import io, json, logging
        from pathlib import Path
        import numpy as np, PIL.Image, tifffile
        from review.data import image_discovery as D
        from review.data.zip_members import open_imgref_as_array, read_member_bytes

        records = []
        class Grab(logging.Handler):
            def emit(self, record):
                records.append((record.levelname, record.getMessage()))
        logger = logging.getLogger("e0")
        logger.addHandler(Grab())
        logger.setLevel(logging.DEBUG)

        from review.domain.z_view import ZRead
        results = []
        reads = ((None, "A01_GFP_F001_0.tif"), (None, "A01_GFP_F002_0.tif"),
                 (ZRead("max"), "A01_GFP_F003_0.tif"), (ZRead("plane", 1), "A01_GFP_F004_0.tif"))
        for z, member in reads:
            ref = D.ImgRef(zip_path=Path({str(archive)!r}), zip_member=member)
            try:
              results.append(open_imgref_as_array(
                ref=ref, greyscale=True, np_available=True, tifffile_available=True, pil_available=True,
                tifffile_module=tifffile, pil_image_module=PIL.Image, np_module=np, io_module=io,
                read_member_bytes_fn=lambda zp, m: read_member_bytes(zip_path=zp, member=m, logger=logger),
                logger=logger, z=z))
            except Exception as exc:
                results.append(type(exc).__name__)
        print(json.dumps({{"results": results, "records": records, "python": sys.executable}}))
    """)
    # Page 0 returns None; a Z read raises MissingCodecError (so frame_load records it), never a ZReadError.
    assert got["results"] == [None, None, "MissingCodecError", "MissingCodecError"]
    errors = [msg for level, msg in got["records"] if level == "ERROR"]
    assert errors == [_sentence("LZW", "A01_GFP_F001_0.tif", got["python"])]
    warnings = [msg for level, msg in got["records"] if level == "WARNING"]
    assert warnings == [
        f"open_imgref_as_array failed for A01_GFP_F00{n}_0.tif: "
        + _sentence("LZW", f"A01_GFP_F00{n}_0.tif", got["python"])
        for n in (1, 2, 3, 4)
    ]


def test_the_session_hook_rebuilds_a_venv_without_imagecodecs():
    hook = (REPO / ".claude" / "hooks" / "session-start.sh").read_text(encoding="utf-8")
    assert re.search(r'-c "import pytest, PySide6, imagecodecs" >/dev/null', hook)


def test_the_codec_module_is_stdlib_only_and_in_the_remote_manifest():
    from services.remote_manifest import _REQUIRED_REMOTE_FILES
    assert "pipeline/tiff_codecs.py" in _REQUIRED_REMOTE_FILES
    out = subprocess.run([sys.executable, "-I", "-c",
                          f"import sys; sys.path.insert(0, {str(REPO)!r}); import pipeline.tiff_codecs; "
                          "print(sorted(m for m in ('numpy','tifffile','PySide6') if m in sys.modules))"],
                         capture_output=True, text=True, timeout=60, cwd=str(REPO))
    assert out.stdout.strip() == "[]", out.stdout + out.stderr


def test_a_z_read_of_an_undecodable_member_reaches_decode_errors(tmp_path):
    """Through ``load_frame_array``: a Z read of an LZW member with no codec is "unreadable", not "no image".

    ``decode_errors`` is what the tracking film and the image table read to say so; a page-0 read keeps returning
    ``None`` as every decode failure does.
    """
    archive = tmp_path / "A01.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("A01_GFP_F001_0.tif", _lzw_stack(tmp_path / "m.tif").read_bytes())
    got = _without_imagecodecs(f"""
        import json, logging
        from pathlib import Path
        from types import SimpleNamespace
        from review.core.dataset_state import DatasetState
        from review.data import frame_load
        from review.data import image_discovery as D

        records = []
        class Grab(logging.Handler):
            def emit(self, record):
                records.append((record.levelname, record.getMessage()))
        logging.getLogger().addHandler(Grab())
        logging.getLogger().setLevel(logging.DEBUG)

        ref = D.ImgRef(zip_path=Path({str(archive)!r}), zip_member="A01_GFP_F001_0.tif")
        frame_load.load_well_channel = lambda ctx, cache, well, chan, **kw: {{("F001", "0"): ref}}
        ds = DatasetState()
        ds.pipeline_info = {{"z": {{"handling": "max", "plane_indices": [0, 1]}}}}
        ctx = SimpleNamespace(state=SimpleNamespace(dataset=ds))
        errors = set()
        out = frame_load.load_frame_array(ctx, {{}}, "A01", "GFP", "0", "F001", decode_errors=errors)
        print(json.dumps({{"out": None if out is None else "array", "errors": sorted(errors),
                          "records": records, "python": sys.executable}}))
    """)
    assert got["out"] is None
    assert got["errors"] == [["A01", "0", "F001"]]
    errors = [msg for level, msg in got["records"] if level == "ERROR"]
    assert errors == [_sentence("LZW", "A01_GFP_F001_0.tif", got["python"])]
