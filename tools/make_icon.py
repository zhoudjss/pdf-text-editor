"""Generate application icon assets/app.ico and checkbox check.png."""
from __future__ import annotations

import os

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASSETS = os.path.join(ROOT, "assets")


def _diagonal_gradient(size: int, c0: tuple[int, int, int], c1: tuple[int, int, int]) -> Image.Image:
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float32)
    t = np.clip((xx * 0.45 + yy * 0.55) / max(1, size - 1), 0.0, 1.0)
    arr = np.zeros((size, size, 4), dtype=np.uint8)
    for i in range(3):
        arr[:, :, i] = np.clip(c0[i] * (1.0 - t) + c1[i] * t, 0, 255).astype(np.uint8)
    arr[:, :, 3] = 255
    return Image.fromarray(arr)


def _rounded_mask(size: int, box: tuple[int, int, int, int], radius: int) -> Image.Image:
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle(box, radius=radius, fill=255)
    return mask


def _add_shadow(base: Image.Image, box, radius: int, dx: int, dy: int, blur: int, alpha: int = 70) -> Image.Image:
    size = base.size[0]
    layer = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    x0, y0, x1, y1 = box
    ImageDraw.Draw(layer).rounded_rectangle((x0 + dx, y0 + dy, x1 + dx, y1 + dy), radius=radius, fill=(8, 20, 45, alpha))
    return Image.alpha_composite(base, layer.filter(ImageFilter.GaussianBlur(blur)))


def _tile_base(size: int, top: tuple[int, int, int], bottom: tuple[int, int, int]) -> Image.Image:
    margin = int(size * 0.045)
    box = (margin, margin + int(size * 0.015), size - margin, size - margin + int(size * 0.015))
    radius = int(size * 0.215)
    base = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    base = _add_shadow(base, box, radius, 0, int(size * 0.025), int(size * 0.03), 72)
    grad = _diagonal_gradient(size, top, bottom)
    mask = _rounded_mask(size, box, radius)
    base.paste(grad, (0, 0), mask)

    # Soft top sheen clipped to the rounded tile.
    highlight = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    ImageDraw.Draw(highlight).ellipse(
        (-size * 0.25, -size * 0.62, size * 0.88, size * 0.36),
        fill=(255, 255, 255, 46),
    )
    highlight = highlight.filter(ImageFilter.GaussianBlur(int(size * 0.012)))
    highlight.putalpha(Image.composite(highlight.getchannel("A"), Image.new("L", (size, size), 0), mask))
    base = Image.alpha_composite(base, highlight)

    rim = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    ImageDraw.Draw(rim).rounded_rectangle(
        box,
        radius=radius,
        outline=(255, 255, 255, 46),
        width=max(2, int(size * 0.01)),
    )
    return Image.alpha_composite(base, rim)


def _paper_card(
    size: int,
    box: tuple[int, int, int, int],
    radius: int,
    fill_top: tuple[int, int, int] = (255, 255, 255),
    fill_bottom: tuple[int, int, int] = (229, 241, 255),
) -> Image.Image:
    x0, y0, x1, y1 = box
    base = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    base = _add_shadow(base, box, radius, 0, int(size * 0.028), int(size * 0.032), 78)
    w, h = x1 - x0, y1 - y0
    grad = _diagonal_gradient(max(w, h), fill_top, fill_bottom).resize((w, h), Image.LANCZOS)
    mask = Image.new("L", (w, h), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, w - 1, h - 1), radius=radius, fill=255)
    base.paste(grad, (x0, y0), mask)
    ImageDraw.Draw(base).rounded_rectangle(
        box,
        radius=radius,
        outline=(255, 255, 255, 230),
        width=max(2, int(size * 0.006)),
    )
    return base


def make_icon() -> Image.Image:
    """Draw a Fluent-style rounded tile with an editable document and pencil."""
    size = 256
    s = size * 4
    img = _tile_base(s, (59, 130, 246), (29, 64, 175))

    # Floating paper sheet.
    px0, py0, px1, py1 = int(s * 0.215), int(s * 0.155), int(s * 0.755), int(s * 0.835)
    img = Image.alpha_composite(img, _paper_card(s, (px0, py0, px1, py1), int(s * 0.045)))
    d = ImageDraw.Draw(img)
    fold = int(s * 0.125)
    d.polygon([(px1 - fold, py0), (px1, py0), (px1, py0 + fold)], fill=(147, 197, 253, 255))
    d.line(
        [(px1 - fold, py0), (px1 - fold, py0 + fold), (px1, py0 + fold)],
        fill=(96, 165, 250, 255),
        width=max(2, int(s * 0.007)),
    )

    # Text lines and an orange insertion caret.
    line_height = int(s * 0.058)
    for x_frac, y_frac, x_end, color in (
        (0.305, 0.335, 0.635, (29, 78, 216, 255)),
        (0.305, 0.455, 0.565, (59, 130, 246, 255)),
        (0.305, 0.575, 0.610, (96, 165, 250, 255)),
        (0.305, 0.695, 0.480, (147, 197, 253, 255)),
    ):
        x0 = int(s * x_frac)
        yy = int(s * y_frac)
        d.rounded_rectangle((x0, yy, int(s * x_end), yy + line_height), radius=line_height // 2, fill=color)
    cx = int(s * 0.548)
    caret_w = int(s * 0.030)
    d.rounded_rectangle(
        (cx - caret_w // 2, int(s * 0.310), cx + caret_w // 2, int(s * 0.428)),
        radius=caret_w // 2,
        fill=(245, 158, 11, 255),
    )

    # Diagonal orange pencil with soft shadow.
    pencil_len, pencil_w = int(s * 0.58), int(s * 0.125)
    pencil = Image.new("RGBA", (pencil_w, pencil_len), (0, 0, 0, 0))
    pd = ImageDraw.Draw(pencil)
    pd.rounded_rectangle((0, 0, pencil_w - 1, int(pencil_len * 0.12)), radius=pencil_w // 2, fill=(251, 113, 133, 255))
    pd.rectangle((0, int(pencil_len * 0.10), pencil_w - 1, int(pencil_len * 0.165)), fill=(203, 213, 225, 255))
    body_top, body_bottom = int(pencil_len * 0.16), int(pencil_len * 0.80)
    body = _diagonal_gradient(max(pencil_w, body_bottom - body_top), (253, 186, 116), (234, 88, 12))
    pencil.paste(body.resize((pencil_w, body_bottom - body_top), Image.LANCZOS), (0, body_top))
    pd.rounded_rectangle(
        (int(pencil_w * 0.16), body_top + 4, int(pencil_w * 0.34), body_bottom - 4),
        radius=int(pencil_w * 0.09),
        fill=(255, 255, 255, 85),
    )
    pd.polygon([(0, body_bottom), (pencil_w, body_bottom), (pencil_w // 2, int(pencil_len * 0.93))], fill=(254, 226, 170, 255))
    pd.polygon(
        [(int(pencil_w * 0.32), int(pencil_len * 0.865)), (int(pencil_w * 0.68), int(pencil_len * 0.865)), (pencil_w // 2, int(pencil_len * 0.97))],
        fill=(71, 85, 105, 255),
    )
    pd.line(
        [(pencil_w // 2, body_bottom), (pencil_w // 2, int(pencil_len * 0.93))],
        fill=(234, 179, 8, 160),
        width=max(2, pencil_w // 12),
    )
    pencil = pencil.rotate(-40, resample=Image.BICUBIC, expand=True)
    px, py = int(s * 0.52), int(s * 0.43)

    shadow = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    shadow.paste(pencil, (px + int(s * 0.012), py + int(s * 0.02)), pencil)
    shadow.putalpha(shadow.getchannel("A").point(lambda v: int(v * 0.28)))
    img = Image.alpha_composite(img, shadow.filter(ImageFilter.GaussianBlur(int(s * 0.012))))
    layer = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    layer.paste(pencil, (px, py), pencil)
    img = Image.alpha_composite(img, layer)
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
    for x, y in pts:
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
