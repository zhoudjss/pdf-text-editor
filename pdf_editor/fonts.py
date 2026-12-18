"""Font catalog, PDF font matching, and visual font recognition for scans."""
from __future__ import annotations

import math
import os
import re
import tempfile
from dataclasses import dataclass, field
from typing import Optional

import numpy as np
import pymupdf

FONT_DIR = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")

STYLE_ORDER = {
    "regular": (False, False),
    "bold": (True, False),
    "italic": (False, True),
    "bolditalic": (True, True),
}
STYLE_KEYS = {v: k for k, v in STYLE_ORDER.items()}


def has_cjk(text: str) -> bool:
    for ch in text:
        o = ord(ch)
        if (
            0x3400 <= o <= 0x9FFF
            or 0xF900 <= o <= 0xFAFF
            or 0x3040 <= o <= 0x30FF
            or 0xAC00 <= o <= 0xD7AF
            or 0x20000 <= o <= 0x2FA1F
        ):
            return True
    return False


def font_path(name: str) -> Optional[str]:
    p = os.path.join(FONT_DIR, name)
    return p if os.path.isfile(p) else None


@dataclass
class FontFamily:
    key: str
    display: str
    cjk: bool
    serif: bool
    mono: bool
    files: dict[str, str]  # style key -> path


@dataclass
class FontChoice:
    family_key: str
    display: str
    bold: bool
    italic: bool
    source: str  # embedded | system | fallback
    note: str
    embedded_xref: int = 0
    path: Optional[str] = None


@dataclass
class ScanFontMatch:
    family_key: str
    bold: bool
    italic: bool
    score: float
    color: tuple[int, int, int]
    bg_color: tuple[int, int, int]
    ranked: list[tuple[str, bool, bool, float]] = field(default_factory=list)
    font_size: float = 12.0  # Estimate font size (PDF points)
    baseline_px: float = 0.0  # Baseline y pixel in the crop (relative to the crop top)
    ink_top_px: float = 0.0
    ink_height_px: float = 0.0
    render_scale: float = 3.0
    baseline_offset: float = 0.0  # Distance from the baseline to the top of the text block rectangle (PDF points)


def _build_families() -> dict[str, FontFamily]:
    specs = [
        ("simsun", "SimSun", True, True, False, {"regular": "simsun.ttc"}),
        (
            "msyh",
            "Microsoft YaHei",
            True,
            False,
            False,
            {"regular": "msyh.ttc", "bold": "msyhbd.ttc"},
        ),
        ("simhei", "SimHei", True, False, False, {"regular": "simhei.ttf"}),
        ("kaiti", "KaiTi", True, True, False, {"regular": "simkai.ttf"}),
        ("fangsong", "FangSong", True, True, False, {"regular": "simfang.ttf"}),
        (
            "dengxian",
            "DengXian",
            True,
            False,
            False,
            {"regular": "Deng.ttf", "bold": "Dengb.ttf"},
        ),
        (
            "arial",
            "Arial",
            False,
            False,
            False,
            {
                "regular": "arial.ttf",
                "bold": "arialbd.ttf",
                "italic": "ariali.ttf",
                "bolditalic": "arialbi.ttf",
            },
        ),
        (
            "times",
            "Times New Roman",
            False,
            True,
            False,
            {
                "regular": "times.ttf",
                "bold": "timesbd.ttf",
                "italic": "timesi.ttf",
                "bolditalic": "timesbi.ttf",
            },
        ),
        (
            "calibri",
            "Calibri",
            False,
            False,
            False,
            {
                "regular": "calibri.ttf",
                "bold": "calibrib.ttf",
                "italic": "calibrii.ttf",
                "bolditalic": "calibriz.ttf",
            },
        ),
        (
            "cambria",
            "Cambria",
            False,
            True,
            False,
            {
                "regular": "cambria.ttc",
                "bold": "cambriab.ttf",
                "italic": "cambriai.ttf",
                "bolditalic": "cambriaz.ttf",
            },
        ),
        (
            "consolas",
            "Consolas",
            False,
            False,
            True,
            {
                "regular": "consola.ttf",
                "bold": "consolab.ttf",
                "italic": "consolai.ttf",
                "bolditalic": "consolaz.ttf",
            },
        ),
        (
            "segoeui",
            "Segoe UI",
            False,
            False,
            False,
            {
                "regular": "segoeui.ttf",
                "bold": "segoeuib.ttf",
                "italic": "segoeuii.ttf",
                "bolditalic": "segoeuiz.ttf",
            },
        ),
        (
            "georgia",
            "Georgia",
            False,
            True,
            False,
            {
                "regular": "georgia.ttf",
                "bold": "georgiab.ttf",
                "italic": "georgiai.ttf",
                "bolditalic": "georgiaz.ttf",
            },
        ),
        (
            "verdana",
            "Verdana",
            False,
            False,
            False,
            {
                "regular": "verdana.ttf",
                "bold": "verdanab.ttf",
                "italic": "verdanai.ttf",
                "bolditalic": "verdanaz.ttf",
            },
        ),
    ]
    families: dict[str, FontFamily] = {}
    for key, display, cjk, serif, mono, files in specs:
        existing = {}
        for style, fname in files.items():
            p = font_path(fname)
            if p:
                existing[style] = p
        if existing:
            families[key] = FontFamily(key, display, cjk, serif, mono, existing)
    return families


# PDF font name -> font family key
FONT_ALIASES: list[tuple[str, tuple[str, ...]]] = [
    ("msyh", ("microsoftyahei", "microsoftyaheiui", "msyh", "yahei", "Microsoft YaHei", "pingfang", "sourcehansans", "notosanscjk", "notosanssc", "stheiti", "heitiui")),
    ("simhei", ("simhei", "heiti", "SimHei", "stheiti", "stheiti")),
    ("kaiti", ("kaiti", "kaiti_gb2312", "KaiTi", "stkaiti", "biaukai")),
    ("fangsong", ("fangsong", "FangSong", "stfangsong")),
    ("dengxian", ("dengxian", "DengXian")),
    ("simsun", ("simsun", "nsimsun", "songti", "stsong", "SimSun", "adobesong", "fzshusong", "mingliu", "pmingliu", "simsun-extb")),
    ("consolas", ("consolas", "couriernew", "courier", "lucidaconsole", "monaco", "menlo")),
    ("calibri", ("calibri", "carlito", "segoeui", "tahoma", "trebuchet", "candara", "corbel")),
    ("cambria", ("cambria", "caladea", "constantia", "palatino", "bookantiqua", "garamond")),
    ("georgia", ("georgia",)),
    ("verdana", ("verdana",)),
    ("times", ("timesnewroman", "times", "tnr", "nimbusroman", "liberationserif", "freeserif", "ming")),
    ("arial", ("arial", "helvetica", "liberationsans", "freesans", "nimbussans", "verdana", "tahoma", "segoeui")),
]

CJK_SERIF_DEFAULT = "simsun"
CJK_SANS_DEFAULT = "msyh"
LATIN_SERIF_DEFAULT = "times"
LATIN_SANS_DEFAULT = "arial"

SUBSET_RE = re.compile(r"^[A-Z]{6}\+")


def strip_subset(name: str) -> str:
    return SUBSET_RE.sub("", name or "")


def norm_font_name(name: str) -> str:
    s = strip_subset(name or "").lower()
    s = re.sub(r"[\s\-_,]+", "", s)
    return s


class FontCatalog:
    def __init__(self) -> None:
        self.families = _build_families()
        self._font_cache: dict[tuple[str, bool, bool], pymupdf.Font] = {}
        self._tmpdir = os.path.join(tempfile.gettempdir(), "pdf_text_editor_fonts")
        os.makedirs(self._tmpdir, exist_ok=True)

    # ---------- Basic Queries ----------
    def exists(self, key: str) -> bool:
        return key in self.families

    def display(self, key: str) -> str:
        fam = self.families.get(key)
        return fam.display if fam else key

    def family_list(self) -> list[FontFamily]:
        # Put Chinese fonts first for easier selection
        return sorted(self.families.values(), key=lambda f: (not f.cjk, f.display.lower()))

    def default_family(self, text: str = "", serif: bool = False) -> str:
        if has_cjk(text):
            key = CJK_SERIF_DEFAULT if serif else CJK_SANS_DEFAULT
        else:
            key = LATIN_SERIF_DEFAULT if serif else LATIN_SANS_DEFAULT
        if key not in self.families:
            key = next(iter(self.families), "arial")
        return key

    def path_for(self, family_key: str, bold: bool = False, italic: bool = False) -> Optional[str]:
        fam = self.families.get(family_key)
        if not fam:
            return None
        order = [STYLE_KEYS[(bold, italic)]]
        if bold and italic:
            order += ["bold", "italic", "regular"]
        elif bold:
            order += ["regular"]
        elif italic:
            order += ["regular"]
        else:
            order += ["bold", "italic", "bolditalic"]
        for style in order:
            p = fam.files.get(style)
            if p:
                return p
        return fam.files.get("regular") or next(iter(fam.files.values()), None)

    def style_available(self, family_key: str, bold: bool, italic: bool) -> bool:
        fam = self.families.get(family_key)
        return bool(fam and STYLE_KEYS[(bold, italic)] in fam.files)

    def get_font(self, family_key: str, bold: bool = False, italic: bool = False) -> pymupdf.Font:
        cache_key = (family_key, bold, italic)
        if cache_key in self._font_cache:
            return self._font_cache[cache_key]
        path = self.path_for(family_key, bold, italic)
        font: pymupdf.Font
        if path:
            try:
                font = pymupdf.Font(fontfile=path)
            except Exception:
                font = pymupdf.Font("helv")
        else:
            font = pymupdf.Font("helv")
        self._font_cache[cache_key] = font
        return font

    def write_temp_font(self, buffer: bytes, ext: str = "ttf") -> Optional[str]:
        """Write the embedded font buffer to a temporary file and return its path."""
        ext = (ext or "ttf").lower().lstrip(".")
        if ext not in ("ttf", "otf", "ttc"):
            ext = "ttf"
        try:
            digest = f"{abs(hash(buffer)) % (10**16):016x}"
            path = os.path.join(self._tmpdir, f"embedded_{digest}.{ext}")
            if not os.path.exists(path):
                with open(path, "wb") as fh:
                    fh.write(buffer)
            return path
        except Exception:
            return None

    # ---------- Digital PDF Font Parsing ----------
    def _match_raw_family(self, raw_font: str) -> Optional[str]:
        n = norm_font_name(raw_font)
        if not n:
            return None
        # Do exact/contains matching first; order defines priority
        for key, aliases in FONT_ALIASES:
            if key not in self.families:
                continue
            for alias in aliases:
                a = norm_font_name(alias)
                if n == a or a in n:
                    return key
        return None

    def resolve_digital(
        self,
        block,
        text: str,
        doc=None,
        page=None,
    ) -> FontChoice:
        """Resolve the font to use for digital text blocks: embedded reuse -> same-named system font -> approximate fallback."""
        raw = block.raw_font or ""
        raw_l = strip_subset(raw).lower()
        bold = bool(block.bold) or any(
            k in raw_l for k in ("bold", "black", "heavy", "semibold", "demi", "-bd")
        )
        italic = bool(block.italic) or any(k in raw_l for k in ("italic", "oblique"))
        cjk = has_cjk(text)
        family = self._match_raw_family(raw)

        if family and cjk and not self.families[family].cjk:
            family = CJK_SERIF_DEFAULT if self.families[family].serif else CJK_SANS_DEFAULT
            family = family if family in self.families else CJK_SANS_DEFAULT

        # 1) Try to reuse the PDF's embedded font (only if it covers all characters of the new text)
        if doc is not None and page is not None and text:
            embedded = self._find_embedded_font(doc, page, raw, text)
            if embedded is not None:
                xref, fname, buf, ext = embedded
                return FontChoice(
                    family_key=family or self.default_family(text, bool(block.serif)),
                    display=self.display(family) if family else fname or "Embedded font",
                    bold=bold,
                    italic=italic,
                    source="embedded",
                    note=f"Reusing embedded PDF font \"{fname or raw}\"",
                    embedded_xref=xref,
                    path=None,
                )

        # 2) Same-named system font / approximate fallback
        if family:
            source = "system"
            note = f"Matched system font: {self.display(family)}"
            if text and raw and raw_l:
                n = norm_font_name(raw)
                matched_by_alias = any(
                    norm_font_name(a) in n or n in norm_font_name(a)
                    for k, aliases in FONT_ALIASES
                    if k == family
                    for a in aliases
                    if len(norm_font_name(a)) >= 4
                )
                if not matched_by_alias:
                    source = "fallback"
                    note = f"Original font \"{strip_subset(raw)}\" is not installed; using \"{self.display(family)}\" as the closest match"
        else:
            if cjk:
                serif = bool(block.serif) or any(k in raw_l for k in ("song", "serif", "roman", "ming"))
                family = CJK_SERIF_DEFAULT if serif else CJK_SANS_DEFAULT
            else:
                family = self._latin_fallback(raw_l, bool(block.serif), bool(block.mono))
            if family not in self.families:
                family = self.default_family(text, bool(block.serif))
            source = "fallback"
            if raw:
                note = f"Original font \"{strip_subset(raw)}\" is not installed; using \"{self.display(family)}\" as the closest match"
            else:
                note = f"Selected font: {self.display(family)}"

        if cjk and (family not in self.families or not self.families[family].cjk):
            family = CJK_SANS_DEFAULT if CJK_SANS_DEFAULT in self.families else CJK_SERIF_DEFAULT
        if family not in self.families:
            family = self.default_family(text, bool(block.serif))

        return FontChoice(
            family_key=family,
            display=self.display(family),
            bold=bold,
            italic=italic,
            source=source,
            note=note,
            path=self.path_for(family, bold, italic),
        )

    @staticmethod
    def _latin_fallback(raw_l: str, serif: bool, mono: bool) -> str:
        if mono or any(k in raw_l for k in ("mono", "courier", "consol", "typewriter")):
            return "consolas"
        if serif or any(k in raw_l for k in ("serif", "roman", "garamond", "georgia", "book")):
            return LATIN_SERIF_DEFAULT
        if any(k in raw_l for k in ("calibri", "segoe", "tahoma", "verdana", "sans")):
            return "arial"
        return LATIN_SANS_DEFAULT

    def _find_embedded_font(self, doc, page, raw: str, text: str):
        """Find an embedded font that covers all characters of the new text; return (xref, name, buffer, ext) or None."""
        needed = {ord(c) for c in text if not c.isspace()}
        if not needed:
            return None
        target = norm_font_name(raw)
        try:
            fonts = page.get_fonts(full=True)
        except Exception:
            return None
        candidates = []
        for entry in fonts:
            try:
                xref, ext, ftype, basefont = int(entry[0]), (entry[1] or "").lower(), entry[2], entry[3] or ""
            except Exception:
                continue
            if xref <= 0 or ext not in ("ttf", "otf"):
                continue
            bn = norm_font_name(basefont)
            if target and bn and (bn == target or bn in target or target in bn):
                candidates.append((xref, basefont, ext))
        for xref, basefont, ext in candidates:
            try:
                name, e, ftype, buf = doc.extract_font(xref)
            except Exception:
                continue
            if not buf:
                continue
            try:
                font = pymupdf.Font(fontbuffer=buf)
                if all(font.has_glyph(cp) for cp in needed):
                    return xref, strip_subset(name or basefont), buf, ext
            except Exception:
                continue
        return None

    # ---------- Visual Font Matching for Scans ----------
    @staticmethod
    def analyze_crop(crop_bgr: np.ndarray) -> dict:
        """Estimate background color, text color, and ink mask from the scanned text crop."""
        if crop_bgr is None or crop_bgr.size == 0:
            return {
                "bg_rgb": (255, 255, 255),
                "ink_rgb": (25, 25, 25),
                "mask": np.zeros((1, 1), dtype=np.uint8),
                "soft": np.zeros((1, 1), dtype=np.float32),
                "bbox": (0, 0, 1, 1),
            }
        img = crop_bgr.astype(np.float32)
        flat = img.reshape(-1, img.shape[-1])
        bg_bgr = np.median(flat, axis=0)
        dist = np.sqrt(np.sum((img - bg_bgr) ** 2, axis=2))
        mx = float(dist.max())
        if mx < 1e-3:
            mask = np.zeros(dist.shape[:2], dtype=np.uint8)
            return {
                "bg_rgb": tuple(int(round(v)) for v in bg_bgr[::-1]),
                "ink_rgb": (25, 25, 25),
                "mask": mask,
                "soft": np.zeros(dist.shape[:2], dtype=np.float32),
                "bbox": (0, 0, mask.shape[1], mask.shape[0]),
            }
        # Continuous ink intensity map: used for font shape comparison (preserves more stroke detail than binarization)
        p995 = float(np.percentile(dist, 99.5))
        soft = np.clip(dist / (p995 if p995 > 1e-3 else mx), 0.0, 1.0).astype(np.float32)
        d8 = np.clip(dist / mx * 255.0, 0, 255).astype(np.uint8)
        try:
            otsu, _ = cv2_threshold_otsu(d8)
        except Exception:
            otsu = 60.0
        thresh = max(24.0, otsu * 0.72)
        mask = (d8 >= thresh).astype(np.uint8)
        ys, xs = np.where(mask > 0)
        if len(xs) == 0:
            bbox = (0, 0, max(1, img.shape[1]), max(1, img.shape[0]))
        else:
            bbox = (int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1)
        # Use the darkest inked pixels to estimate text color, avoiding anti-aliasing washing out the color
        ink_vals = img[mask > 0]
        ink_d = dist[mask > 0]
        if len(ink_d) > 0:
            cut = np.percentile(ink_d, 68)
            core = ink_vals[ink_d >= cut]
            if len(core) == 0:
                core = ink_vals
            ink_bgr = np.median(core, axis=0)
        else:
            ink_bgr = np.array([25, 25, 25], dtype=np.float32)
        return {
            "bg_rgb": tuple(int(round(v)) for v in np.clip(bg_bgr[::-1], 0, 255)),
            "ink_rgb": tuple(int(round(v)) for v in np.clip(ink_bgr[::-1], 0, 255)),
            "mask": mask,
            "soft": soft,
            "bbox": bbox,
        }

    def scan_style(self, crop_bgr: np.ndarray) -> tuple[tuple[int, int, int], tuple[int, int, int]]:
        """Quickly estimate (text color, background color) for scanned text."""
        info = self.analyze_crop(crop_bgr)
        return info["ink_rgb"], info["bg_rgb"]

    def _candidate_styles(self, family: FontFamily, cjk: bool) -> list[tuple[bool, bool]]:
        out = []
        for style in ("regular", "bold", "italic", "bolditalic"):
            if style not in family.files:
                continue
            bold, italic = STYLE_ORDER[style]
            if family.cjk and italic:
                continue
            out.append((bold, italic))
        return out or [(False, False)]

    def match_scan_font(
        self,
        crop_bgr: np.ndarray,
        text: str,
        render_scale: float = 3.0,
        deskew_deg: float = 0.0,
    ) -> ScanFontMatch:
        """Compare the scanned text crop with rendered candidate Chinese/Western fonts, choose the closest font, and estimate font size/baseline.

        deskew_deg: counterclockwise rotation angle per OpenCV convention, used to straighten skewed text before comparison.
        """
        deskew_m = None
        if abs(deskew_deg) >= 0.15 and crop_bgr is not None and crop_bgr.size:
            try:
                crop_bgr, deskew_m = _rotate_bound(crop_bgr, deskew_deg)
            except Exception:
                deskew_m = None
        info = self.analyze_crop(crop_bgr)
        color = info["ink_rgb"]
        bg = info["bg_rgb"]
        cjk = has_cjk(text)
        line = (text or "").replace("\r", "\n").split("\n")[0].strip() or "Text"

        # Crop the ink mask to its tight bounding box
        x0, y0, x1, y1 = info["bbox"]
        mask = info["mask"][y0:y1, x0:x1]
        soft = info["soft"][y0:y1, x0:x1]
        ink_h = max(1.0, float(y1 - y0))
        if mask.size == 0 or int(mask.sum()) < 8:
            fam = self.default_family(line)
            return ScanFontMatch(
                fam, False, False, 0.0, color, bg, font_size=12.0,
                baseline_px=float(y1), ink_top_px=float(y0), ink_height_px=ink_h, render_scale=render_scale,
            )

        # Normalize continuous ink maps to the same size before similarity comparison (Dice coefficient)
        H, W = 64, 320
        orig = cv2_resize(soft.astype(np.float32), (W, H))
        orig = cv2_gaussian(orig, 1.4)
        o_aspect = max(0.05, mask.shape[1] / max(1.0, float(mask.shape[0])))

        # Candidate font families
        primary: list[FontFamily] = []
        for fam in self.families.values():
            if fam.cjk == cjk:
                primary.append(fam)
        if not cjk:
            # English text in Chinese documents may use SimSun/Microsoft YaHei; add them to the candidates too
            for k in ("simsun", "msyh"):
                if k in self.families:
                    primary.append(self.families[k])
        elif len(primary) < 2:
            primary = list(self.families.values())

        ranked: list[tuple[str, bool, bool, float]] = []
        metric: dict[tuple[str, bool, bool], tuple[float, float, float]] = {}
        for fam in primary:
            for bold, italic in self._candidate_styles(fam, cjk):
                path = fam.files[STYLE_KEYS[(bold, italic)]]
                try:
                    rendered = self._render_candidate(path, line)
                except Exception:
                    continue
                if rendered is None:
                    continue
                cm, trim_h, baseline_below_top = rendered
                c_aspect = max(0.05, cm.shape[1] / max(1.0, float(cm.shape[0])))
                c_res = cv2_resize(cm.astype(np.float32), (W, H))
                c_res = cv2_gaussian(c_res, 1.4)
                denom = float(np.sum(orig * orig) + np.sum(c_res * c_res))
                shape = float(2.0 * np.sum(orig * c_res) / denom) if denom > 1e-6 else 0.0
                aspect_score = math.exp(-abs(math.log(o_aspect / c_aspect)) * 0.55)
                score = 0.86 * shape + 0.14 * aspect_score
                ranked.append((fam.key, bold, italic, score))
                metric[(fam.key, bold, italic)] = (trim_h, baseline_below_top, 96.0)

        if not ranked:
            fam = self.default_family(line)
            return ScanFontMatch(
                fam, False, False, 0.0, color, bg, font_size=12.0,
                baseline_px=float(y1), ink_top_px=float(y0), ink_height_px=ink_h, render_scale=render_scale,
            )

        ranked.sort(key=lambda t: t[3], reverse=True)
        best = ranked[0]
        # When the bold/regular score gap is small within the same font family, favor regular to avoid mistaking scan noise for bold
        if best[1] and len(ranked) > 1:
            for alt in ranked[1:4]:
                if alt[0] == best[0] and not alt[1] and (best[3] - alt[3]) < 0.012:
                    best = alt
                    break

        trim_h, baseline_below_top, em_px = metric[(best[0], best[1], best[2])]
        # original ink height / candidate ink height = actual font size / candidate font size
        font_px_in_crop = em_px * (ink_h / max(1.0, trim_h))
        font_size_pt = font_px_in_crop / max(0.1, render_scale)
        baseline_y_rot = float(y0) + baseline_below_top * (ink_h / max(1.0, trim_h))
        baseline_px = baseline_y_rot
        if deskew_m is not None:
            try:
                import cv2

                inv = cv2.invertAffineTransform(deskew_m)
                pt = inv @ np.array([float(x0), float(baseline_y_rot), 1.0], dtype=np.float64)
                baseline_px = float(pt[1])
            except Exception:
                baseline_px = baseline_y_rot
        # Clamp to a reasonable range to prevent abnormal detection boxes from producing absurd font sizes
        font_size_pt = max(4.0, min(200.0, font_size_pt))
        return ScanFontMatch(
            best[0], best[1], best[2], best[3], color, bg, ranked,
            font_size=round(font_size_pt, 2),
            baseline_px=baseline_px,
            ink_top_px=float(y0),
            ink_height_px=ink_h,
            render_scale=render_scale,
        )

    @staticmethod
    def _render_candidate(path: str, text: str, em_px: int = 96) -> Optional[tuple[np.ndarray, float, float]]:
        """Render text with the candidate font; return (cropped grayscale image, ink height, distance from baseline to ink top)."""
        from PIL import Image, ImageDraw, ImageFont

        try:
            font = ImageFont.truetype(path, size=em_px, index=0)
            bbox = font.getbbox(text, anchor="ls")
        except Exception:
            return None
        if not bbox:
            return None
        w = max(1, bbox[2] - bbox[0])
        h = max(1, bbox[3] - bbox[1])
        pad = 20
        if w > 7000 or h > 500:
            return None
        # Leave enough space above the canvas origin; draw using the baseline anchor (ls)
        base_x = pad - bbox[0]
        base_y = pad + max(0, -bbox[1])
        canvas_h = base_y + max(8, bbox[3] + pad)
        img = Image.new("L", (w + pad * 2 + 4, canvas_h), 0)
        draw = ImageDraw.Draw(img)
        try:
            draw.text((base_x, base_y), text, font=font, fill=255, anchor="ls")
        except Exception:
            return None
        arr = np.asarray(img, dtype=np.float32) / 255.0
        ys, xs = np.where(arr > 0.25)
        if len(ys) == 0:
            return None
        trim_h = float(ys.max() - ys.min() + 1)
        baseline_below_top = float(base_y - ys.min())
        gray_trim = arr[ys.min() : ys.max() + 1, xs.min() : xs.max() + 1]
        return gray_trim, trim_h, baseline_below_top


def _rotate_bound(img: np.ndarray, angle: float) -> tuple[np.ndarray, np.ndarray]:
    """Rotate the image and expand the canvas; return (rotated image, affine matrix). angle is the OpenCV counterclockwise angle."""
    import cv2

    h, w = img.shape[:2]
    cx, cy = w / 2.0, h / 2.0
    m = cv2.getRotationMatrix2D((cx, cy), angle, 1.0)
    cos = abs(m[0, 0])
    sin = abs(m[0, 1])
    nw = int(math.ceil(h * sin + w * cos)) + 2
    nh = int(math.ceil(h * cos + w * sin)) + 2
    m[0, 2] += nw / 2.0 - cx
    m[1, 2] += nh / 2.0 - cy
    rotated = cv2.warpAffine(
        img, m, (nw, nh), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE
    )
    return rotated, m


# ---- Thin wrapper around OpenCV, for easy replacement/fault tolerance in unit tests ----
def cv2_resize(arr: np.ndarray, size: tuple[int, int]) -> np.ndarray:
    import cv2

    return cv2.resize(arr, size, interpolation=cv2.INTER_AREA)


def cv2_gaussian(arr: np.ndarray, sigma: float) -> np.ndarray:
    import cv2

    return cv2.GaussianBlur(arr, (0, 0), sigmaX=sigma, sigmaY=sigma)


def cv2_threshold_otsu(gray: np.ndarray) -> tuple[float, np.ndarray]:
    import cv2

    return cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)


# Global font catalog (loaded on first use)
_catalog: Optional[FontCatalog] = None


def get_catalog() -> FontCatalog:
    global _catalog
    if _catalog is None:
        _catalog = FontCatalog()
    return _catalog
