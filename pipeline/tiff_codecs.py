"""What a TIFF whose compression this Python cannot decode says, in words a person can act on.

tifffile reports a missing codec package as ``ValueError: <COMPRESSION.LZW: 5> requires the 'imagecodecs'
package``: it names an enum and a package, not what to do. :func:`codec_error` recognises exactly that error and
returns a :class:`MissingCodecError` carrying the image's name and a sentence that says which compression, which
Python, and what to install. Any other ``ValueError`` (a truncated file, a colour refusal) is not recognised and
passes through unchanged, so a broken TIF is never reported as an install problem.

Standard library only: the remote client imports it (``services/remote_manifest.py`` uploads it), and both
``pipeline/io.py`` and ``pipeline/zstack.py`` route their decode through it, so it can import neither.
"""

from __future__ import annotations

import re
import sys

# Anchored on tifffile's whole message, as the pinned tifffile (tests/requirements-dev.txt) writes it. A tifffile
# upgrade that rewords it makes tests/test_zstack_codecs.py fail, which is the intent.
_MISSING_CODEC = re.compile(r"^<COMPRESSION\.(\w+): \d+> requires the 'imagecodecs' package$")


class MissingCodecError(ValueError):
    """A TIFF is stored with a compression whose decoder (the ``imagecodecs`` package) is not installed."""

    def __init__(self, message: str, *, codec: str, name: str) -> None:
        super().__init__(message)
        self.codec = codec
        self.name = name


def missing_codec(exc: BaseException) -> str | None:
    """The codec name (``"LZW"``) when ``exc`` is tifffile's missing-``imagecodecs`` error, else ``None``."""
    if not isinstance(exc, ValueError):
        return None
    match = _MISSING_CODEC.match(str(exc))
    return match.group(1) if match else None


def codec_error(exc: BaseException, name: object) -> MissingCodecError | None:
    """``exc`` as a :class:`MissingCodecError` naming ``name``, or ``None`` when it is some other error."""
    codec = missing_codec(exc)
    if codec is None:
        return None
    label = str(name)
    return MissingCodecError(
        f"{label} is stored with {codec} compression, which needs the imagecodecs package, and it is not "
        f"installed in this Python ({sys.executable}). Install the version requirements-remote.txt pins.",
        codec=codec,
        name=label,
    )
