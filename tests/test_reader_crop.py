"""Server crop of a screen frame to the rows region."""

from __future__ import annotations

import io

import numpy as np
import pytest
from PIL import Image

from workbench.reader import ReadError
from workbench.reader.crop import crop_region
from workbench.screen_presets import resolve_preset

PRESET = resolve_preset("d890-list@1")


def _jpeg(colour: tuple[int, int, int], size: tuple[int, int]) -> bytes:
    image = Image.new("RGB", size, colour)
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG")
    return buffer.getvalue()


def _marker_jpeg(size: tuple[int, int], box: tuple[int, int, int, int], colour=(255, 0, 0)) -> bytes:
    data = np.zeros((size[1], size[0], 3), dtype=np.uint8)
    x0, y0, w, h = box
    data[y0 : y0 + h, x0 : x0 + w] = colour
    image = Image.fromarray(data)
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG")
    return buffer.getvalue()


def test_the_crop_lands_on_the_rows_region_at_two_zooms():
    frame = (800, 600)
    pw, ph = PRESET.size
    region = next(item for item in PRESET.regions if item.name == "rows").box
    for screen_box in ((0.0, 0.0, 400.0, 320.0), (50.0, 40.0, 320.0, 256.0)):
        sx, sy, sw, sh = screen_box
        left = round(sx + region.x * sw / pw)
        top = round(sy + region.y * sh / ph)
        right = round(sx + (region.x + region.w) * sw / pw)
        bottom = round(sy + (region.y + region.h) * sh / ph)
        expected_w, expected_h = max(1, right - left), max(1, bottom - top)
        data = np.zeros((frame[1], frame[0], 3), dtype=np.uint8)
        data[top:bottom, left:right] = (0, 200, 0)
        image = Image.fromarray(data)
        buffer = io.BytesIO()
        image.save(buffer, format="JPEG")
        crop = crop_region(buffer.getvalue(), frame, screen_box, PRESET)
        cut = Image.open(io.BytesIO(crop))
        assert cut.size == (expected_w, expected_h)
        green = np.array(cut)[:, :, 1]
        assert green.mean() > 80
        scaled = crop_region(buffer.getvalue(), frame, screen_box, PRESET, max_width=expected_w // 2)
        scaled_img = Image.open(io.BytesIO(scaled))
        assert scaled_img.width <= expected_w // 2
        assert len(crop) < len(buffer.getvalue())


def test_an_oversized_image_is_refused(monkeypatch):
    monkeypatch.setattr("workbench.reader.crop.FRAME_PIXEL_CAP", 100)
    huge = _jpeg((10, 10, 10), (20, 20))
    with pytest.raises(ReadError, match="too large"):
        crop_region(huge, (20, 20), (0.0, 0.0, 20.0, 20.0), PRESET)
