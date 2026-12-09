# SPDX-License-Identifier: GPL-3.0-or-later
"""Recolour the original CC BY 3.0 monitor icon; preserve its shape and alpha."""
import colorsys
from pathlib import Path

from PIL import Image

SOURCE_DIR = Path("res/icons/monitor-icon-17865")
EDITION_DIR = Path("res/icons/mal-monitor")
# Lavender accent, approximately #B69AF4 at the bright end.
LAVENDER_HUE = 0.72


def recolor_icon(image):
    rgba = image.convert("RGBA")
    pixels = []
    for r, g, b, a in rgba.getdata():
        h, s, v = colorsys.rgb_to_hsv(r / 255, g / 255, b / 255)
        if a and 0.25 <= h <= 0.60 and s >= 0.10:
            rgb = colorsys.hsv_to_rgb(LAVENDER_HUE, s * 0.40, min(1.0, v * 1.24))
            pixels.append(tuple(round(value * 255) for value in rgb) + (a,))
        else:
            pixels.append((r, g, b, a))
    rgba.putdata(pixels)
    return rgba


def load_edition_icon(root):
    root = Path(root)
    generated = root / EDITION_DIR / "64.png"
    if generated.is_file():
        with Image.open(generated) as image:
            return image.convert("RGBA")
    with Image.open(root / SOURCE_DIR / "64.png") as original:
        return recolor_icon(original)
