"""Generate sample PDFs for development and regression testing."""
from __future__ import annotations

import os
import random
import sys

import numpy as np
import pymupdf
from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SAMPLES = os.path.join(ROOT, "samples")
FONTS = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")

FONT_FILES = {
    "simsun": "simsun.ttc",
    "simhei": "simhei.ttf",
    "msyh": "msyh.ttc",
    "kaiti": "simkai.ttf",
    "fangsong": "simfang.ttf",
    "arial": "arial.ttf",
    "times": "times.ttf",
    "calibri": "calibri.ttf",
}


def fp(name: str) -> str:
    return os.path.join(FONTS, FONT_FILES.get(name, name))


def make_electronic_pdf(path: str) -> None:
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)

    def add_font(alias: str, path_: str) -> str:
        page.insert_font(fontname=alias, fontfile=path_)
        return alias

    f_title = add_font("FTitle", fp("simhei"))
    f_song = add_font("FSong", fp("simsun"))
    f_hei = add_font("FHei", fp("msyh"))
    f_arial = add_font("FArial", fp("arial"))
    f_times = add_font("FTimes", fp("times"))
    f_kai = add_font("FKai", fp("kaiti"))

    page.insert_text((72, 92), "项目合作意向书", fontname=f_title, fontsize=24, color=(0.10, 0.16, 0.30))
    page.draw_line((72, 104), (523, 104), color=(0.20, 0.35, 0.65), width=1.2)

    page.insert_text((72, 142), "甲方：星河科技有限公司", fontname=f_hei, fontsize=14, color=(0.1, 0.1, 0.1))
    page.insert_text((72, 170), "乙方：远航数字科技工作室", fontname=f_hei, fontsize=14, color=(0.1, 0.1, 0.1))

    body = (
        "经双方友好协商，就 PDF 文档处理工具的联合开发事宜达成如下意向。"
        "本意向书用于说明合作背景、双方职责与项目推进方式，具体条款以正式合同为准。"
    )
    page.insert_textbox(
        pymupdf.Rect(72, 204, 523, 290),
        body,
        fontname=f_song,
        fontsize=13.5,
        color=(0.08, 0.08, 0.08),
        lineheight=1.65,
    )

    page.insert_text((72, 326), "This Agreement is made between the two parties for PDF editing tool development.", fontname=f_times, fontsize=12.5, color=(0.05, 0.05, 0.05))
    page.insert_text((72, 352), "Contact: support@example.com   Phone: 400-800-1234", fontname=f_arial, fontsize=11.5, color=(0.15, 0.15, 0.15))

    page.insert_text((72, 392), "重点提示：修改后请核对文字位置与字体效果。", fontname=f_kai, fontsize=15, color=(0.78, 0.12, 0.10))

    # A multi-line block of small text to test for accidental damage when deleting old text on adjacent lines
    lines = [
        "第一条 合作内容：双方共同完成需求分析、界面设计、功能开发与测试验收。",
        "第二条 项目周期：自协议签署之日起计算，具体里程碑由双方另行确认。",
        "第三条 知识产权：双方各自保留原有知识产权，新增成果的归属由正式合同约定。",
    ]
    y = 436
    for line in lines:
        page.insert_text((72, y), line, fontname=f_song, fontsize=11, color=(0.1, 0.1, 0.1))
        y += 22

    page.insert_text((72, 540), "签署日期：2026 年 12 月 15 日", fontname=f_song, fontsize=12.5, color=(0.1, 0.1, 0.1))

    # Page 2: English-only page
    p2 = doc.new_page(width=595, height=842)
    p2.insert_font(fontname="F2A", fontfile=fp("arial"))
    p2.insert_font(fontname="F2T", fontfile=fp("times"))
    p2.insert_font(fontname="F2H", fontfile=fp("msyh"))
    p2.insert_text((72, 90), "Project Summary", fontname="F2A", fontsize=22, color=(0.1, 0.2, 0.4))
    p2.insert_text((72, 130), "Editable line one: replace this sentence with your own words.", fontname="F2T", fontsize=13, color=(0.1, 0.1, 0.1))
    p2.insert_text((72, 156), "Second line stays unchanged. Third line: quality matters.", fontname="F2T", fontsize=13, color=(0.1, 0.1, 0.1))
    p2.insert_text((72, 196), "扫码或访问官网了解更多信息", fontname="F2H", fontsize=12, color=(0.2, 0.2, 0.2))
    doc.save(path, garbage=3, deflate=True)
    doc.close()


def _scan_text_image(width: int = 1654, height: int = 2339, seed: int = 7) -> Image.Image:
    rnd = random.Random(seed)
    rng = np.random.default_rng(seed)

    # Paper-like base color: subtle gradient + noise
    base = np.zeros((height, width, 3), dtype=np.float32)
    base[:, :, 0] = 250
    base[:, :, 1] = 247
    base[:, :, 2] = 239
    grad = np.linspace(0, 1, height, dtype=np.float32)[:, None]
    base[:, :, 0] -= grad * 6
    base[:, :, 2] -= grad * 9
    noise = rng.normal(0, 2.2, (height, width, 1)).astype(np.float32)
    base += noise
    base = np.clip(base, 0, 255).astype(np.uint8)
    img = Image.fromarray(base, "RGB")
    draw = ImageDraw.Draw(img)

    def font(name: str, size: int):
        return ImageFont.truetype(fp(name), size=size, index=0)

    ink = (28, 28, 30)
    draw.text((130, 140), "扫描件文字修改测试", font=font("simhei", 66), fill=ink)
    draw.line((130, 232, 1520, 232), fill=(60, 70, 90), width=3)

    draw.text((130, 296), "客户名称：上海明远贸易有限公司", font=font("simsun", 44), fill=ink)
    draw.text((130, 372), "联系地址：浦东新区世纪大道 100 号", font=font("simsun", 44), fill=ink)
    draw.text((130, 452), "This scanned document can be edited offline.", font=font("times", 44), fill=ink)
    draw.text((130, 536), "重要提示：请将金额填写为人民币伍万元整。", font=font("kaiti", 46), fill=(180, 30, 30))
    draw.text((130, 626), "备注：以上信息仅用于测试，修改后请仔细核对。", font=font("msyh", 42), fill=(35, 60, 130))
    draw.text((130, 720), "编号：", font=font("simsun", 42), fill=ink)
    draw.text((278, 722), "SCAN-2026-0012", font=font("arial", 40), fill=ink)
    draw.text((760, 720), "日期：", font=font("simsun", 42), fill=ink)
    draw.text((908, 722), "2026-12-15", font=font("arial", 40), fill=ink)

    # Small footer text
    draw.text((130, 2140), "本页为扫描件样例，用于验证 OCR 识别与文字替换效果。", font=font("fangsong", 34), fill=(50, 50, 50))

    # Slight tilt to simulate a real scan
    img = img.rotate(0.7, resample=Image.BICUBIC, expand=False, fillcolor=(246, 243, 236))
    # Slight blur + re-added noise
    img = img.filter(ImageFilter.GaussianBlur(0.45))
    arr = np.asarray(img).astype(np.float32)
    arr += rng.normal(0, 1.8, (height, width, 1)).astype(np.float32)
    arr = np.clip(arr, 0, 255).astype(np.uint8)
    return Image.fromarray(arr, "RGB")


def make_scan_pdf(path: str) -> None:
    img = _scan_text_image()
    img_path = os.path.join(SAMPLES, "_scan_page.jpg")
    img.save(img_path, quality=92, subsampling=0)
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_image(page.rect, filename=img_path, keep_proportion=False)
    doc.save(path, garbage=3, deflate=True)
    doc.close()
    os.remove(img_path)


def make_mixed_pdf(path: str) -> None:
    # Page 1 comes from the digital version; page 2 is a scanned page
    e_doc = pymupdf.open(os.path.join(SAMPLES, "electronic_zh.pdf"))
    img = _scan_text_image(seed=11)
    img_path = os.path.join(SAMPLES, "_scan_mixed.jpg")
    img.save(img_path, quality=90, subsampling=0)
    e_doc.new_page(width=595, height=842)
    e_doc[2].insert_image(e_doc[2].rect, filename=img_path, keep_proportion=False)
    e_doc.save(path, garbage=3, deflate=True)
    e_doc.close()
    os.remove(img_path)


def main() -> None:
    os.makedirs(SAMPLES, exist_ok=True)
    make_electronic_pdf(os.path.join(SAMPLES, "electronic_zh.pdf"))
    make_scan_pdf(os.path.join(SAMPLES, "scan_zh.pdf"))
    make_mixed_pdf(os.path.join(SAMPLES, "mixed.pdf"))
    print("samples written to", SAMPLES)


if __name__ == "__main__":
    main()
