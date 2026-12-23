"""Read a report PDF back as a reader meets it: each page's text and where it lies, its type sizes, and its pictures.

Text and its place come from Qt's PDF reader, which lays the page out; the sizes and the pictures' boxes from the page's
own drawing commands, as Matplotlib writes them.
"""

from __future__ import annotations

import re
import zlib
from dataclasses import dataclass
from pathlib import Path

_NUMBER = r"(-?[\d.]+)"


@dataclass
class Page:
    width: float
    height: float
    text: str
    #: The box round all text, in points from the page's top left: left, top, right, bottom.
    text_box: tuple[float, float, float, float]
    type_sizes: list[float]
    #: Each picture's box, in points from the page's bottom left: left, bottom, width, height.
    pictures: list[tuple[float, float, float, float]]

    def holds_everything(self) -> bool:
        """Whether every word and picture lies inside the page."""
        left, top, right, bottom = self.text_box
        inside = left >= 0 and top >= 0 and right <= self.width and bottom <= self.height
        return inside and all(x >= 0 and y >= 0 and x + w <= self.width + 0.1 and y + h <= self.height + 0.1
                              for x, y, w, h in self.pictures)

    def words(self) -> str:
        return " ".join(self.text.split())


def _drawing_commands(data: bytes) -> list[str]:
    found = []
    for match in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", data, re.S):
        try:
            # Not zlib.decompress: compressed data may itself end in a carriage return, which the pattern takes for part of
            # the line end, and the checksum is then a byte short.
            commands = zlib.decompressobj().decompress(match[1])
        except zlib.error:
            continue
        if commands.startswith(b"/DeviceRGB CS"):
            found.append(commands.decode("latin-1"))
    return found


def read_pdf(path: Path) -> list[Page]:
    from PySide6.QtPdf import QPdfDocument

    document = QPdfDocument()
    assert document.load(str(path)) == QPdfDocument.Error.None_, path
    commands = _drawing_commands(Path(path).read_bytes())
    assert len(commands) == document.pageCount(), "a page whose commands were not found"
    pages = []
    for n, drawn in enumerate(commands):
        size, said = document.pagePointSize(n), document.getAllText(n)
        box = said.boundingRectangle()
        sizes = [float(s) for s in re.findall(rf"/F\S+ {_NUMBER} Tf", drawn)]
        pictures = [(float(x), float(y), float(w), abs(float(h))) for x, y, w, h in re.findall(
            rf"1 0 0 1 {_NUMBER}\s+{_NUMBER}\s+cm\s+{_NUMBER}\s+0\s+0\s+{_NUMBER}\s+0\s+[-\d.]+\s+cm\s+/I", drawn)]
        pages.append(Page(size.width(), size.height(), said.text(), box.getCoords(), sizes, pictures))
    document.close()
    return pages
