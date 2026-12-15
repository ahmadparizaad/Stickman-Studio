"""Generate Windows .ico and Inno Setup .bmp branding assets from project icons."""
from __future__ import annotations

from pathlib import Path
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent


def build_assets() -> None:
    icon_src = ROOT / "docs" / "images" / "app_icon_512.png"
    if not icon_src.is_file():
        icon_src = ROOT / "docs" / "images" / "app_icon_256.png"
    if not icon_src.is_file():
        raise FileNotFoundError(f"Missing app icon source under {ROOT / 'docs' / 'images'}")

    out_ico = ROOT / "assets" / "icons" / "stickman_studio.ico"
    out_ico.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(icon_src) as im:
        rgba = im.convert("RGBA")
        sizes = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
        rgba.save(out_ico, format="ICO", sizes=sizes)

    pkg_dir = ROOT / "packaging"
    pkg_dir.mkdir(parents=True, exist_ok=True)

    # Inno Setup small wizard image (55x58 standard / 110x116 HiDPI -> 110x116 crisp)
    small_bmp = pkg_dir / "wizard_small.bmp"
    with Image.open(icon_src) as im:
        bg = Image.new("RGB", (110, 116), (15, 17, 23))
        thumb = im.convert("RGBA").resize((96, 96), Image.Resampling.LANCZOS)
        bg.paste(thumb, (7, 10), thumb)
        bg.save(small_bmp, format="BMP")

    # Inno Setup large sidebar image (164x314 -> 328x628 HiDPI clean dark branding)
    large_bmp = pkg_dir / "wizard_large.bmp"
    canvas = Image.new("RGB", (328, 628), (10, 14, 23))
    draw = ImageDraw.Draw(canvas)
    for y in range(628):
        # Subtle purple-to-slate vertical gradient
        t = y / 627.0
        r = int(15 + (1 - t) * 28)
        g = int(17 + (1 - t) * 14)
        b = int(34 + (1 - t) * 56)
        draw.line([(0, y), (328, y)], fill=(r, g, b))
    with Image.open(icon_src) as im:
        logo = im.convert("RGBA").resize((200, 200), Image.Resampling.LANCZOS)
        canvas.paste(logo, (64, 150), logo)
    canvas.save(large_bmp, format="BMP")

    print(f"Generated: {out_ico}, {small_bmp}, {large_bmp}")


if __name__ == "__main__":
    build_assets()

