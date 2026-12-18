"""Generate application icon assets/app.ico."""
from __future__ import annotations

import os

from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASSETS = os.path.join(ROOT, "assets")


def make_icon() -> Image.Image:
    size = 256
    scale = 4
    s = size * scale
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    grad = Image.new("RGBA", (1, s))
    top = (59, 130, 246)
    bottom = (29, 78, 216)
    for y in range(s):
        t = y / max(1, s - 1)
        grad.putpixel((0, y), tuple(int(top[i] * (1 - t) + bottom[i] * t) for i in range(3)) + (255,))
    grad = grad.resize((s, s))

    mask = Image.new("L", (s, s), 0)
    ImageDraw.Draw(mask).rounded_rectangle((int(s * 0.055), int(s * 0.055), int(s * 0.945), int(s * 0.945)), radius=int(s * 0.215), fill=255)
    img.paste(grad, (0, 0), mask)
    d = ImageDraw.Draw(img)

    # top highlight
    hl = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    hd = ImageDraw.Draw(hl)
    hd.ellipse((int(-s * 0.25), int(-s * 0.55), int(s * 0.85), int(s * 0.42)), fill=(255, 255, 255, 26))
    img = Image.alpha_composite(img, Image.composite(hl, Image.new("RGBA", (s, s), (0, 0, 0, 0)), mask))
    d = ImageDraw.Draw(img)

    # paper fold
    paper = (int(s * 0.25), int(s * 0.19), int(s * 0.75), int(s * 0.80))
    d.rounded_rectangle(paper, radius=int(s * 0.055), fill=(255, 255, 255, 245))
    fold = [(int(s * 0.75 - s * 0.14), int(s * 0.19)), (int(s * 0.75), int(s * 0.19 + s * 0.14)), (int(s * 0.75 - s * 0.14), int(s * 0.19 + s * 0.14))]
    d.polygon(fold, fill=(204, 222, 255, 255))

    # text lines
    ink = (47, 107, 255, 255)
    x0, x1 = int(s * 0.31), int(s * 0.66)
    for i, (yy, xe) in enumerate(((0.39, 0.69), (0.48, 0.64), (0.57, 0.69))):
        d.rounded_rectangle((x0, int(s * yy), int(s * xe), int(s * yy + s * 0.042)), radius=int(s * 0.02), fill=ink if i != 1 else (110, 155, 255, 255))
    # orange edit badge
    d.ellipse((int(s * 0.60), int(s * 0.585), int(s * 0.76), int(s * 0.745)), fill=(245, 158, 11, 255))
    d.rounded_rectangle((int(s * 0.665), int(s * 0.628), int(s * 0.695), int(s * 0.712)), radius=int(s * 0.015), fill=(255, 255, 255, 255))
    d.rounded_rectangle((int(s * 0.64), int(s * 0.655), int(s * 0.72), int(s * 0.685)), radius=int(s * 0.015), fill=(255, 255, 255, 255))

    return img.resize((size, size), Image.LANCZOS)


def make_check() -> Image.Image:
    """White check mark for checkboxes (drawn at high resolution then downscaled for smooth edges)."""
    scale = 8
    size = 14
    s = size * scale
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    pts = [(s * 0.16, s * 0.52), (s * 0.40, s * 0.76), (s * 0.86, s * 0.24)]
    d.line(pts, fill=(255, 255, 255, 255), width=int(s * 0.16), joint="curve")
    for x, y in (pts[0], pts[1], pts[2]):
        r = s * 0.08
        d.ellipse((x - r, y - r, x + r, y + r), fill=(255, 255, 255, 255))
    return img.resize((size, size), Image.LANCZOS)


def main() -> None:
    os.makedirs(ASSETS, exist_ok=True)
    icon = make_icon()
    icon.save(os.path.join(ASSETS, "app.ico"), format="ICO", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    icon.save(os.path.join(ASSETS, "app.png"), format="PNG")
    make_check().save(os.path.join(ASSETS, "check.png"), format="PNG")
    print("icon written to", ASSETS)


if __name__ == "__main__":
    main()
