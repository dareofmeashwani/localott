#!/usr/bin/env python3
"""
Generate localott.icns (macOS) and localott.ico (Windows) from scratch.

Design: deep-purple gradient rounded-rectangle background + white play triangle.
Requires: Pillow  (pip install pillow)

Usage:
    python3 packaging/make_icons.py
Output:
    packaging/icons/localott.icns   (macOS)
    packaging/icons/localott.ico    (Windows)
    packaging/icons/localott.png    (1024×1024 source, also used for Linux)
"""

import os
import shutil
import struct
import subprocess
import tempfile
import zlib
from pathlib import Path

try:
    from PIL import Image, ImageDraw
except ImportError:
    raise SystemExit("Pillow not found. Install it with:  pip install pillow")

HERE  = Path(__file__).parent
ICONS = HERE / "icons"
ICONS.mkdir(exist_ok=True)


# ── icon design ───────────────────────────────────────────────────────────────

def _lerp_color(c0: tuple, c1: tuple, t: float) -> tuple:
    return tuple(int(a + (b - a) * t) for a, b in zip(c0, c1))


def make_icon(size: int) -> Image.Image:
    """
    Draw the LocalOtt app icon at *size*×*size* pixels (RGBA).

    Layout:
      • Rounded-rect background — diagonal gradient from #3b0764 (corner)
        to #7c3aed (opposite corner), macOS-style corner radius (~22 %).
      • White play triangle — centred, shifted a couple of pixels right to
        look optically balanced, with slightly rounded tips at large sizes.
    """
    img  = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # ── gradient background ──────────────────────────────────────────────────
    dark  = (59,  7, 100)   # #3b0764  (deep violet)
    light = (124, 58, 237)  # #7c3aed  (vivid purple)

    # Diagonal gradient: top-left = dark, bottom-right = light
    for y in range(size):
        ty = y / (size - 1)
        for x in range(size):
            tx = x / (size - 1)
            t  = (tx + ty) / 2
            r, g, b = _lerp_color(dark, light, t)
            draw.point((x, y), fill=(r, g, b, 255))

    # ── rounded-rect mask ────────────────────────────────────────────────────
    radius = max(2, int(size * 0.22))
    mask   = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        [0, 0, size - 1, size - 1], radius=radius, fill=255
    )
    img.putalpha(mask)

    # ── play triangle ────────────────────────────────────────────────────────
    # Height of equilateral triangle ≈ 42 % of icon; shifted ~4 % right
    h  = int(size * 0.42)
    w  = int(h * 0.88)       # width of equilateral triangle ≈ h * (√3/2 ≈ 0.866)
    cx = size // 2 + max(1, int(size * 0.04))   # optical shift right
    cy = size // 2

    pts = [
        (cx - w // 2, cy - h // 2),   # top-left
        (cx - w // 2, cy + h // 2),   # bottom-left
        (cx + w // 2, cy),             # right tip
    ]
    draw.polygon(pts, fill=(255, 255, 255, 230))

    return img


# ── macOS .icns ───────────────────────────────────────────────────────────────

# (name-in-iconset, logical-size, is-retina)
_MACOS_SIZES = [
    ("icon_16x16.png",      16,  False),
    ("icon_16x16@2x.png",   16,  True),
    ("icon_32x32.png",      32,  False),
    ("icon_32x32@2x.png",   32,  True),
    ("icon_128x128.png",   128,  False),
    ("icon_128x128@2x.png",128,  True),
    ("icon_256x256.png",   256,  False),
    ("icon_256x256@2x.png",256,  True),
    ("icon_512x512.png",   512,  False),
    ("icon_512x512@2x.png",512,  True),
]


def build_icns(dest: Path) -> None:
    """Build a .icns file using iconutil (macOS only)."""
    with tempfile.TemporaryDirectory() as tmp:
        iconset = Path(tmp) / "localott.iconset"
        iconset.mkdir()

        for fname, logical, retina in _MACOS_SIZES:
            px = logical * (2 if retina else 1)
            img = make_icon(px)
            img.save(str(iconset / fname), format="PNG")

        subprocess.run(
            ["iconutil", "-c", "icns", str(iconset), "-o", str(dest)],
            check=True,
        )

    print(f"  → {dest}")


# ── Windows .ico ──────────────────────────────────────────────────────────────

_ICO_SIZES = [256, 128, 64, 48, 32, 16]


def build_ico(dest: Path) -> None:
    """Build a multi-resolution .ico file using Pillow."""
    frames = [make_icon(s).convert("RGBA") for s in _ICO_SIZES]
    # Pillow expects the largest frame first for ICO
    frames[0].save(
        str(dest),
        format="ICO",
        sizes=[(s, s) for s in _ICO_SIZES],
        append_images=frames[1:],
    )
    print(f"  → {dest}")


# ── entry point ───────────────────────────────────────────────────────────────

def main() -> None:
    import platform
    print("Generating LocalOtt icons…")

    # 1024×1024 source PNG (also used as the Linux icon)
    src_png = ICONS / "localott.png"
    make_icon(1024).save(str(src_png), format="PNG")
    print(f"  → {src_png}")

    # macOS .icns (requires iconutil — only on macOS)
    icns_out = ICONS / "localott.icns"
    if platform.system() == "Darwin" and shutil.which("iconutil"):
        build_icns(icns_out)
    else:
        print(f"  [skip] {icns_out}  (iconutil not available on {platform.system()})")

    # Windows .ico
    ico_out = ICONS / "localott.ico"
    build_ico(ico_out)

    print("Done.")


if __name__ == "__main__":
    main()
