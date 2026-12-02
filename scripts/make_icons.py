"""Generate the Sun Walk app icons (an original sun-over-a-path mark) into site/icons/.

usage: python -m scripts.make_icons
"""
import math

from PIL import Image, ImageDraw

from sunwalk.config import ROOT

OUT = ROOT / "site" / "icons"
N = 1024
BG_TOP, BG_BOT = (255, 214, 102), (245, 158, 11)
SUN, RAY = (255, 250, 235), (255, 247, 220)
PATH = (31, 36, 48)


def draw(full_bleed: bool, pad_frac: float = 0.0) -> Image.Image:
    img = Image.new("RGBA", (N, N), (0, 0, 0, 0))
    bg = Image.new("RGBA", (N, N))
    for y in range(N):   # vertical gradient
        t = y / (N - 1)
        c = tuple(int(BG_TOP[i] + (BG_BOT[i] - BG_TOP[i]) * t) for i in range(3)) + (255,)
        ImageDraw.Draw(bg).line([(0, y), (N, y)], fill=c)
    mask = Image.new("L", (N, N), 0)
    if full_bleed:
        mask.paste(255, (0, 0, N, N))
    else:
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, N - 1, N - 1), radius=int(N * 0.22), fill=255)
    img.paste(bg, (0, 0), mask)
    d = ImageDraw.Draw(img)
    s = 1 - 2 * pad_frac            # content scale (maskable icons keep content in the central safe zone)
    cx, cy = N / 2, N * (0.5 - 0.1 * s)
    r = N * 0.15 * s
    for k in range(12):             # rays
        a = 2 * math.pi * k / 12
        r0, r1, w = r * 1.35, r * (1.95 if k % 2 == 0 else 1.75), N * 0.022 * s
        x0, y0 = cx + r0 * math.cos(a), cy + r0 * math.sin(a)
        x1, y1 = cx + r1 * math.cos(a), cy + r1 * math.sin(a)
        nx, ny = -math.sin(a) * w, math.cos(a) * w
        d.polygon([(x0 + nx, y0 + ny), (x0 - nx, y0 - ny), (x1, y1)], fill=RAY)
    d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=SUN)
    # a winding path from the horizon toward the viewer, widening with perspective (clipped by the icon shape)
    cy_h = N * (0.5 + 0.14 * s)
    left, right = [], []
    for i in range(61):
        t = i / 60
        y = cy_h + (N * 1.02 - cy_h) * t
        x = N / 2 + N * 0.16 * s * math.sin(t * math.pi * 1.25 - 0.3) * t
        hw = N * (0.006 + 0.13 * t * t) * s
        left.append((x - hw, y)); right.append((x + hw, y))
    path = Image.new("RGBA", (N, N), (0, 0, 0, 0))
    ImageDraw.Draw(path).polygon(left + right[::-1], fill=PATH + (255,))
    img.paste(path, (0, 0), Image.composite(path, Image.new("RGBA", (N, N)), img.split()[3]).split()[3])
    return img


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    rounded, bleed, mask = draw(False), draw(True), draw(True, pad_frac=0.1)
    for size in (32, 192, 512):
        rounded.resize((size, size), Image.LANCZOS).save(OUT / f"icon-{size}.png", optimize=True)
    bleed.convert("RGB").resize((180, 180), Image.LANCZOS).save(OUT / "apple-touch-icon.png", optimize=True)
    mask.resize((512, 512), Image.LANCZOS).save(OUT / "icon-maskable-512.png", optimize=True)
    print("icons:", sorted(p.name for p in OUT.glob("*.png")))


if __name__ == "__main__":
    main()
