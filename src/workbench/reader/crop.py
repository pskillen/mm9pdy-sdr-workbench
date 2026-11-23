"""Crop a photographed screen to a preset region (for review thumbnails and optional serving)."""

from __future__ import annotations

import io
from typing import TYPE_CHECKING

from workbench.reader import ReadError

if TYPE_CHECKING:
    from workbench.project.schema import ScreenPreset

FRAME_PIXEL_CAP = 4096 * 4096


def pillow_available() -> bool:
    try:
        import PIL  # noqa: F401
    except ImportError:
        return False
    return True


def _screen_to_frame(
    x: float, y: float, w: float, h: float, screen: tuple[int, int], screen_box: tuple[float, float, float, float]
) -> tuple[int, int, int, int]:
    pw, ph = screen
    sx, sy, sw, sh = screen_box
    left = round(sx + x * sw / pw)
    top = round(sy + y * sh / ph)
    right = round(sx + (x + w) * sw / pw)
    bottom = round(sy + (y + h) * sh / ph)
    return left, top, max(1, right - left), max(1, bottom - top)


def crop_region(
    jpeg: bytes,
    frame: tuple[int, int],
    screen_box: tuple[float, float, float, float],
    preset: ScreenPreset,
    region: str = "rows",
    max_width: int = 1000,
) -> bytes:
    """Map a preset region from screen pixels into the frame, crop, scale to at most `max_width`, re-encode as JPEG 0.9."""
    try:
        from PIL import Image
    except ImportError as error:
        raise ReadError("The rows crop needs the reader extra: pip install 'sdr-workbench[reader]'") from error

    named = next((item for item in preset.regions if item.name == region), None)
    if named is None:
        raise ReadError(f"The screen preset has no {region!r} region to crop")

    try:
        image = Image.open(io.BytesIO(jpeg))
        if image.width * image.height > FRAME_PIXEL_CAP:
            raise ReadError("The photo is too large to crop")
        image.load()
    except Image.DecompressionBombError:
        raise ReadError("The photo is too large to crop") from None
    except OSError as error:
        raise ReadError("The photo could not be opened") from error

    box = named.box
    left, top, width, height = _screen_to_frame(box.x, box.y, box.w, box.h, preset.size, screen_box)
    cut = image.crop((left, top, left + width, top + height))
    if cut.width > max_width:
        height = max(1, int(cut.height * max_width / cut.width))
        cut = cut.resize((max_width, height), Image.Resampling.LANCZOS)

    buffer = io.BytesIO()
    cut.convert("RGB").save(buffer, format="JPEG", quality=90, optimize=True)
    return buffer.getvalue()
