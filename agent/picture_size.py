"""Pictures small enough for the client to take.

Claude Desktop is reported to refuse a tool result over 1 MB, and a grainy microscope image is that large as a PNG well under
1,000 pixels a side. Over ``MOST_CHARS`` a picture is sent as a JPEG, and made smaller only if that is not enough. This is
of the copy that is sent: what an answer says of pixels is of the picture as drawn, so a copy made smaller says its scale.
"""

from __future__ import annotations

import base64
import io

#: All pictures of one answer together, as base64 text. Under the reported 1,048,576, with room for the answer's words.
MOST_CHARS = 700_000
_SMALLEST_SCALE = 0.15


def fit_pictures(result: dict, most: int = MOST_CHARS) -> dict:
    """*result* with ``png`` and ``more_png`` as they are, or all over the limit recoded and ``picture_sent`` saying so."""
    more = result.get("more_png") or []
    pictures = [p for p in (result.get("png"), *more) if isinstance(p, str)]
    if sum(map(len, pictures)) <= most:
        return result
    share = most // len(pictures)
    sent = [(p, 1.0) if len(p) <= share else _smaller(p, share) for p in pictures]
    out = {**result, "png": sent[0][0]}
    if more:
        out["more_png"] = [p for p, _scale in sent[1:]]
    scales = [round(scale, 2) for _p, scale in sent]
    out["picture_sent"] = {"as": "JPEG, because the client takes no larger answer", "scale": scales if more else scales[0],
                           "is": "Positions in this answer are of the picture before it was scaled."}
    return out


def _smaller(png: str, share: int) -> tuple[str, float]:
    from PIL import Image

    with Image.open(io.BytesIO(base64.b64decode(png))) as held:
        held = held.convert("RGBA")
        whole = Image.new("RGB", held.size, "white")
        whole.paste(held, mask=held.getchannel("A"))
    scale, image = 1.0, whole
    while True:
        for quality in (92, 85, 75):
            out = io.BytesIO()
            image.save(out, "JPEG", quality=quality, subsampling=0)
            text = base64.b64encode(out.getvalue()).decode("ascii")
            if len(text) <= share:
                return text, scale
        if scale <= _SMALLEST_SCALE:
            return text, scale
        scale *= 0.8
        image = whole.resize([max(1, round(side * scale)) for side in whole.size], Image.Resampling.LANCZOS)
