#!/usr/bin/env python3
"""Generate the babyreqs image assets from ``babyreqs_logo.jpg``.

The source artwork is a 1024x1024 JPEG with a flat cream background.  This
script keys the background out (flood fill from the corners, so light colours
inside the mascot such as the diaper are preserved), then writes:

* ``babyreqs_gui/assets/babyreqs-logo.png`` - full wordmark, used by the
  in-app documentation header (and mirrored under ``docs/``).
* ``babyreqs_gui/assets/babyreqs-icon.png`` - mascot-only square icon used
  for the window icon and the About dialog.
* ``babyreqs_gui/assets/babyreqs.ico`` - multi-resolution Windows icon.
* ``babyreqs_gui/assets/babyreqs.icns`` - macOS bundle icon.
* ``docs/images/babyreqs-logo.png`` - README logo.
* ``docs/wiki/images/babyreqs-logo.png`` - wiki logo.

Regenerate with::

    python -m pip install pillow
    python scripts/generate_logo_assets.py

The generated files are committed, so building or running babyreqs does not
need Pillow.
"""

from __future__ import annotations

import argparse
import shutil
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SOURCE = ROOT / "babyreqs_logo.jpg"
GUI_ASSETS = ROOT / "babyreqs_gui" / "assets"
DOCS_IMAGES = ROOT / "docs" / "images"
WIKI_IMAGES = ROOT / "docs" / "wiki" / "images"

# Mascot-only crop as fractions of the source image (excludes the wordmark).
ICON_BOX = (0.156, 0.182, 0.805, 0.830)
ICON_PADDING = 0.06
ICON_PNG_SIZE = 256
LOGO_PNG_SIZE = 512
ICO_SIZES = (16, 24, 32, 48, 64, 128, 256)
ICNS_SIZES = (16, 32, 64, 128, 256, 512)


def keyed_out(image: Image.Image, tolerance: int = 40) -> Image.Image:
    """Return ``image`` with the flat background made transparent."""

    rgb = image.convert("RGB").copy()
    width, height = rgb.size
    # Flood fill each corner with exact black; only background-connected
    # pixels change, so near-white details inside the mascot stay opaque.
    for corner in ((0, 0), (width - 1, 0), (0, height - 1), (width - 1, height - 1)):
        ImageDraw.floodfill(rgb, corner, (0, 0, 0), thresh=tolerance)

    background = rgb.getchannel(0).point(lambda value: 255 if value == 0 else 0)
    background = background.filter(ImageFilter.GaussianBlur(0.6))
    alpha = background.point(lambda value: 255 - value)

    result = image.convert("RGBA")
    result.putalpha(alpha)
    return result


def cropped_icon(logo: Image.Image) -> Image.Image:
    width, height = logo.size
    left, top, right, bottom = ICON_BOX
    box = (
        round(left * width),
        round(top * height),
        round(right * width),
        round(bottom * height),
    )
    icon = logo.crop(box)
    # Pad to a square with transparent margin so the mascot is not tight
    # against the icon edges on any platform.
    side = max(icon.size)
    margin = round(side * ICON_PADDING)
    canvas = Image.new("RGBA", (side + 2 * margin, side + 2 * margin), (0, 0, 0, 0))
    canvas.paste(icon, (margin + (side - icon.width) // 2, margin + (side - icon.height) // 2))
    return canvas


def resized(image: Image.Image, size: int) -> Image.Image:
    return image.resize((size, size), Image.LANCZOS)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", nargs="?", type=Path, default=DEFAULT_SOURCE)
    args = parser.parse_args()

    logo = keyed_out(Image.open(args.source))
    icon = cropped_icon(logo)

    GUI_ASSETS.mkdir(parents=True, exist_ok=True)
    DOCS_IMAGES.mkdir(parents=True, exist_ok=True)
    WIKI_IMAGES.mkdir(parents=True, exist_ok=True)

    logo_png = resized(logo, LOGO_PNG_SIZE)
    logo_png.save(GUI_ASSETS / "babyreqs-logo.png", optimize=True)
    resized(icon, ICON_PNG_SIZE).save(
        GUI_ASSETS / "babyreqs-icon.png", optimize=True
    )

    # Pillow downsamples the source for each requested size automatically.
    icon.save(GUI_ASSETS / "babyreqs.ico", sizes=[(s, s) for s in ICO_SIZES])
    icon.save(GUI_ASSETS / "babyreqs.icns", sizes=[(s, s) for s in ICNS_SIZES])

    shutil.copyfile(GUI_ASSETS / "babyreqs-logo.png", DOCS_IMAGES / "babyreqs-logo.png")
    shutil.copyfile(GUI_ASSETS / "babyreqs-logo.png", WIKI_IMAGES / "babyreqs-logo.png")

    for path in (
        GUI_ASSETS / "babyreqs-logo.png",
        GUI_ASSETS / "babyreqs-icon.png",
        GUI_ASSETS / "babyreqs.ico",
        GUI_ASSETS / "babyreqs.icns",
        DOCS_IMAGES / "babyreqs-logo.png",
        WIKI_IMAGES / "babyreqs-logo.png",
    ):
        print(f"wrote {path.relative_to(ROOT)} ({path.stat().st_size:,} bytes)")


if __name__ == "__main__":
    main()
