#!/usr/bin/env python3
"""Every icon of AegisForge, from one emblem (assets/brand/emblem.png). Needs Pillow.

    python3 scripts/make_icons.py

Same construction as the other Forge apps: a near-black plate (#06080A, slightly lighter in
the centre), one machined object, one light. macOS .icns, Windows .ico, PNG for Linux and
notifications, the page's icon, and the Android adaptive set (foreground / background /
monochrome + legacy mipmaps).
"""
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parents[1]
RES = ROOT / "apps" / "android" / "app" / "src" / "main" / "res"
PLATE, CENTRE = (0x06, 0x08, 0x0A), (0x12, 0x18, 0x1F)
SS = 4


def emblem(size: int, canvas: int) -> Image.Image:
    e = Image.open(ROOT / "assets/brand/emblem.png").convert("RGBA")
    e = e.crop(e.getbbox())
    e.thumbnail((size, size), Image.LANCZOS)
    out = Image.new("RGBA", (canvas, canvas))
    out.alpha_composite(e, ((canvas - e.width) // 2, (canvas - e.height) // 2))
    return out


def plate(n: int) -> Image.Image:
    glow = Image.new("L", (n, n), 0)
    ImageDraw.Draw(glow).ellipse((n * .15, n * .1, n * .85, n * .8), fill=255)
    glow = glow.filter(ImageFilter.GaussianBlur(n * .14))
    return Image.composite(Image.new("RGB", (n, n), CENTRE), Image.new("RGB", (n, n), PLATE), glow).convert("RGBA")


def masked(im: Image.Image, shape: str, inset: float = 0.0) -> Image.Image:
    n = im.width
    m = Image.new("L", (n * SS, n * SS), 0)
    a, b = n * SS * inset, n * SS * (1 - inset) - 1
    d = ImageDraw.Draw(m)
    if shape == "circle":
        d.ellipse((a, a, b, b), fill=255)
    else:
        d.rounded_rectangle((a, a, b, b), radius=(b - a) * .225, fill=255)
    out = im.copy()
    out.putalpha(ImageChops.multiply(im.getchannel("A"), m.resize((n, n), Image.LANCZOS)))
    return out


def tile(n: int, shape: str = "square", inset: float = 0.0, fill: float = .68) -> Image.Image:
    big = 1024
    im = plate(big)
    im.alpha_composite(emblem(int(big * (1 - 2 * inset) * fill), big))
    return masked(im, shape, inset).resize((n, n), Image.LANCZOS)


def mono(n: int, size: int, colour=(255, 255, 255)) -> Image.Image:
    """The silhouette: shield outline + hexagon, readable from 16 px up (alpha only)."""
    k = 1024
    m = Image.new("L", (k, k), 0)
    d = ImageDraw.Draw(m)

    def shield(s):
        # top notch, shoulders, then two curves down to the point (sampled quadratics)
        pts = [(0, -1.0), (.42, -.80), (.86, -.70), (.86, -.05)]
        for i in range(1, 21):
            t = i / 20
            pts.append(((1 - t) ** 2 * .86 + 2 * t * (1 - t) * .82, (1 - t) ** 2 * -.05 + 2 * t * (1 - t) * .62 + t * t))
        pts += [(-x, y) for x, y in reversed(pts[1:-1])]
        return [(k / 2 + x * s, k / 2 + y * s) for x, y in pts]
    d.polygon(shield(490), fill=255)
    d.polygon(shield(365), fill=0)
    r = 175
    d.polygon([(k / 2 + r * x, k / 2 - 25 + r * y) for x, y in
               ((0, -1), (.866, -.5), (.866, .5), (0, 1), (-.866, .5), (-.866, -.5))], fill=255)
    m = m.resize((size, size), Image.LANCZOS)
    a = Image.new("L", (n, n), 0)
    a.paste(m, ((n - size) // 2, (n - size) // 2))
    out = Image.new("RGBA", (n, n), colour + (0,))
    out.putalpha(a)
    return out


def save(im: Image.Image, path: Path, **kw):
    path.parent.mkdir(parents=True, exist_ok=True)
    im.save(path, **kw)
    print(path.relative_to(ROOT))


def main():
    a = ROOT / "assets"
    save(tile(1024, inset=.098), a / "aegisforge.icns")                     # macOS grid: 824 / 1024
    save(tile(256), a / "aegisforge.ico", sizes=[(s, s) for s in (16, 24, 32, 48, 64, 128, 256)])
    save(tile(512), a / "aegisforge.png", optimize=True)
    save(tile(192), a / "webui" / "icon.png", optimize=True)
    save(mono(44, 40, (0, 0, 0)), a / "aegisforge-menubar.png", optimize=True)   # macOS template image
    # Android: 108 dp layers at 4x; the subject stays inside the 66 dp safe circle
    save(emblem(248, 432), RES / "drawable-nodpi/ic_launcher_fg.png", optimize=True)
    save(plate(432).convert("RGB"), RES / "drawable-nodpi/ic_launcher_bg.png", optimize=True)
    save(mono(432, 236), RES / "drawable-nodpi/ic_launcher_mono.png", optimize=True)
    for dpi, n in (("mdpi", 48), ("hdpi", 72), ("xhdpi", 96), ("xxhdpi", 144), ("xxxhdpi", 192)):
        save(tile(n), RES / f"mipmap-{dpi}/ic_launcher.png", optimize=True)
        save(tile(n, "circle", fill=.62), RES / f"mipmap-{dpi}/ic_launcher_round.png", optimize=True)
        save(mono(n // 2, n // 2 - max(2, n // 24)), RES / f"drawable-{dpi}/ic_notif.png", optimize=True)


if __name__ == "__main__":
    main()
