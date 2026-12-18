"""Core feature regression tests (UI-independent; run directly with python tests/test_core.py)."""
from __future__ import annotations

import os
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import numpy as np
import pymupdf

from pdf_editor.document import DocumentSession
from pdf_editor.fonts import has_cjk
from pdf_editor.models import TextBlock
from pdf_editor.scan import ScanEngine, ocr_items_to_blocks

SAMPLES = os.path.join(ROOT, "samples")
OUT = os.path.join(tempfile.gettempdir(), "pdf_editor_tests")
os.makedirs(OUT, exist_ok=True)


def norm(s: str) -> str:
    return s.replace("\xa0", " ").replace("\u200b", "")


def ensure_samples() -> None:
    for name in ("electronic_zh.pdf", "scan_zh.pdf", "mixed.pdf"):
        if not os.path.exists(os.path.join(SAMPLES, name)):
            sys.path.insert(0, os.path.join(ROOT, "tests"))
            import make_samples

            make_samples.main()
            return


def test_digital() -> None:
    path = os.path.join(SAMPLES, "electronic_zh.pdf")
    s = DocumentSession(path)
    assert s.page_count == 2
    assert s.page_info(0).kind == "digital" and s.page_info(1).kind == "digital"
    blocks = s.page_blocks(0)
    assert len(blocks) >= 10
    # No \xa0 should remain after extraction
    assert all("\xa0" not in b.text for b in blocks)

    title = next(b for b in blocks if "项目合作意向书" in b.text)
    choice = s.catalog.resolve_digital(title, title.text + " 新字", s.doc, s.doc[0])
    assert choice.source == "embedded", choice.note
    assert s.catalog.exists(choice.family_key) and s.catalog.families[choice.family_key].cjk
    assert choice.embedded_xref > 0

    # 1) Reuse embedded font to replace title
    op = s.make_default_op(title, "项目合作框架协议")
    s.upsert_op(op)
    # 2) Delete the second of adjacent multiple lines; confirm the first and third lines are unaffected
    second = next(b for b in blocks if b.text.startswith("第二条"))
    first = next(b for b in blocks if b.text.startswith("第一条"))
    third = next(b for b in blocks if b.text.startswith("第三条"))
    s.delete_block(second.id)
    # 3) Edit a long red KaiTi sentence (auto-shrink)
    red = next(b for b in blocks if b.text.startswith("重点提示"))
    op_red = s.make_default_op(red, "重点提示：改成了明显更长的一段文字，用来检查自动缩放是否生效。")
    assert "KaiTi" in s.catalog.display(op_red.font_family)
    s.upsert_op(op_red)
    # 4) Add a new text box
    new_op = s.make_new_op(
        0, pymupdf.Rect(72, 610, 430, 660), "digital",
        "新增内容：电子版文本框 Hello 2026\n第二行新增文字", "msyh", 14.0, (20, 80, 180), bold=True,
    )
    s.upsert_op(new_op)

    # Undo / Redo
    assert len(s.ops) == 4
    assert s.undo() and len(s.ops) == 3
    assert s.redo() and len(s.ops) == 4
    assert not s.can_redo

    out = os.path.join(OUT, "digital_out.pdf")
    s.export(out)
    d = pymupdf.open(out)
    text0 = norm(d[0].get_text())
    assert "项目合作框架协议" in text0
    assert "项目合作意向书" not in text0
    assert "第二条 项目周期" not in text0 and "第二条" not in text0
    assert "第一条 合作内容" in text0 and "第三条 知识产权" in text0
    assert "自动缩放是否生效" in text0
    assert "新增内容：电子版文本框" in text0 and "第二行新增文字" in text0
    # New text is blue
    assert "Hello" in text0
    # Use SimHei as the embedded font
    fonts = [f[3] for f in d[0].get_fonts()]
    assert any("SimHei" in f for f in fonts), fonts
    assert any("KaiTi" in f for f in fonts), fonts
    # Font file is subset (output significantly smaller than the original file)
    assert os.path.getsize(out) < os.path.getsize(path) * 0.8, (os.path.getsize(out), os.path.getsize(path))
    # The original file remains unchanged
    d0 = pymupdf.open(path)
    orig_text = norm(d0[0].get_text())
    assert "项目合作意向书" in orig_text and "项目合作框架协议" not in orig_text

    # Font parsing unit tests
    fb = TextBlock(id="x", page=0, kind="digital", rect=(0, 0, 20, 20), text="Design", raw_font="Lobster-Regular")
    ch = s.catalog.resolve_digital(fb, "Custom New Text", None, None)
    assert ch.source == "fallback" and ch.family_key in ("arial", "segoeui", "calibri")
    ch_arial = s.catalog.resolve_digital(
        TextBlock(id="y", page=0, kind="digital", rect=(0, 0, 20, 20), text="Bold", raw_font="Arial-BoldMT", bold=True), "Bold", None, None
    )
    assert ch_arial.source == "system" and ch_arial.family_key == "arial" and ch_arial.bold
    ch_cjk = s.catalog.resolve_digital(fb, "中文内容", None, None)
    assert ch_cjk.family_key in ("msyh", "simhei", "simsun", "dengxian")
    assert s.catalog.families[ch_cjk.family_key].cjk
    assert has_cjk("中文") and not has_cjk("ABC 123")
    # Case where a non-Chinese text block matches a Chinese font (e.g., English in SimSun)
    ch_serif = s.catalog.resolve_digital(
        TextBlock(id="z", page=0, kind="digital", rect=(0, 0, 20, 20), text="Serif", raw_font="SimSun"), "Serif", None, None
    )
    assert ch_serif.family_key == "simsun" and ch_serif.source == "system"
    s.close()
    print("PASS digital")


def _get_ocr_blocks(s: DocumentSession, scale: float = 2.2):
    t0 = time.time()
    bgr, sc = s.render_page_bgr(0, scale)
    items = ScanEngine().recognize(bgr)
    blocks = ocr_items_to_blocks(items, bgr, sc, s.doc[0], 0, s.catalog)
    print(f"  OCR {len(blocks)} blocks in {time.time() - t0:.1f}s")
    return blocks


def test_scan() -> None:
    path = os.path.join(SAMPLES, "scan_zh.pdf")
    s = DocumentSession(path)
    assert s.page_info(0).kind == "scan"
    assert s.block_index == {}
    blocks = _get_ocr_blocks(s)
    assert len(blocks) >= 8, len(blocks)
    joined = " ".join(b.text for b in blocks)
    assert "扫描件文字修改" in joined
    assert "客户名称" in joined and "上海明远贸易" in joined
    assert "重要提示" in joined
    assert "This scanned document" in joined
    s.set_ocr_blocks(0, blocks)
    assert s.page_info(0).ocr_loaded

    # Font matching: a pure-font line should be recognized correctly
    title = next(b for b in blocks if "扫描件文字修改" in b.text)
    red = next(b for b in blocks if b.text.startswith("重要提示"))
    blue = next(b for b in blocks if b.text.startswith("备注"))
    eng = next(b for b in blocks if b.text.lower().startswith("this scanned"))
    sim1 = next(b for b in blocks if b.text.startswith("客户名称"))
    m_title = s.match_scan_font_for_block(title)
    m_red = s.match_scan_font_for_block(red)
    m_blue = s.match_scan_font_for_block(blue)
    m_eng = s.match_scan_font_for_block(eng)
    m_sim = s.match_scan_font_for_block(sim1)
    print("  font match:", m_title.family_key, m_red.family_key, m_blue.family_key, m_eng.family_key, m_sim.family_key)
    assert m_title.family_key == "simhei"
    assert m_red.family_key == "kaiti" and m_red.score > 0.9
    assert m_blue.family_key == "msyh" and m_blue.score > 0.9
    assert m_eng.family_key == "times"
    assert m_sim.family_key == "simsun"
    for m in (m_title, m_red, m_blue, m_eng, m_sim):
        assert 10.0 < m.font_size < 30.0, m.font_size
        assert m.baseline_offset > 0
    # Red text color
    assert m_red.color[0] > 140 and m_red.color[1] < 90 and m_red.color[2] < 90, m_red.color
    assert m_blue.color[2] > 90 and m_blue.color[2] > m_blue.color[0], m_blue.color

    # A) Erase text only; check that background repair is clean and the color is not bluish
    s_del = DocumentSession(path)
    s_del.set_ocr_blocks(0, blocks)
    op_del, _ = s_del.make_matched_scan_op(red, "")
    s_del.upsert_op(op_del)
    out_del = os.path.join(OUT, "scan_deleted.pdf")
    s_del.export(out_del)
    d_del = pymupdf.open(out_del)
    z = 2.0
    pix = d_del[0].get_pixmap(matrix=pymupdf.Matrix(z, z), alpha=False)
    arr = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)[:, :, :3]
    rect = red.rect
    crop = arr[int(rect[1] * z) + 4 : int(rect[3] * z) - 4, int(rect[0] * z) + 4 : int(rect[2] * z) - 4].astype(np.float32)
    lum = crop @ np.array([0.299, 0.587, 0.114], dtype=np.float32)
    dark_ratio = float((lum < 150).mean())
    assert dark_ratio < 0.012, f"旧字未擦干净，深色像素比例 {dark_ratio:.4f}"
    med = np.median(crop.reshape(-1, 3), axis=0)
    print("  deleted-bg median RGB:", [round(float(v), 1) for v in med], "dark ratio", round(dark_ratio, 4))
    assert med[0] > 225 and med[1] > 220 and med[2] > 205 and med[0] >= med[2] - 2, f"背景偏色: {med}"
    s_del.close()

    # B) Replace text + add a new text box
    op_red, m = s.make_matched_scan_op(red, "重要提示：请将金额填写为人民币捌万元整。")
    assert op_red.font_family == "kaiti" and op_red.origin is not None
    s.upsert_op(op_red)
    op_blue, _ = s.make_matched_scan_op(blue, "备注：以上信息仅用于内部复核，请勿外传。")
    s.upsert_op(op_blue)
    op_new = s.make_new_op(
        0, pymupdf.Rect(60, 700, 430, 760), "scan",
        "补充说明：本页为扫描件编辑测试。", "simsun", 15.0, (30, 60, 150),
        align="left", auto_fit=True, wrap=True, bg_color=(246, 243, 235),
    )
    s.upsert_op(op_new)
    assert len(s.ops) == 3
    # Undo/Redo
    assert s.undo() and len(s.ops) == 2
    assert s.redo() and len(s.ops) == 3
    out = os.path.join(OUT, "scan_edited.pdf")
    s.export(out)
    d = pymupdf.open(out)
    text = norm(d[0].get_text())
    assert "人民币捌万元整" in text
    assert "内部复核" in text and "请勿外传" in text
    assert "补充说明：本页为扫描件编辑测试" in text
    # Original image remains (the page is still mainly the original scan, with only local patches overlaid)
    imgs = d[0].get_images(full=True)
    assert any(im[2] >= 1600 and im[3] >= 2200 for im in imgs), imgs
    # Output file should not balloon after font subsetting
    print("  scan output size:", round(os.path.getsize(out) / 1024), "KB; original:", round(os.path.getsize(path) / 1024), "KB")
    assert os.path.getsize(out) < 3.5 * 1024 * 1024, os.path.getsize(out)
    # The original scanned file has no text layer
    d0 = pymupdf.open(path)
    assert not d0[0].get_text().strip()
    # Newly added text in the output is selectable vector text
    assert "人民币捌万元整" in norm(pymupdf.open(out)[0].get_text())
    s.close()
    print("PASS scan")


def test_mixed() -> None:
    s = DocumentSession(os.path.join(SAMPLES, "mixed.pdf"))
    assert s.page_count == 3
    kinds = [s.page_info(i).kind for i in range(3)]
    assert kinds == ["digital", "digital", "scan"], kinds
    assert len(s.page_blocks(0)) >= 10 and len(s.page_blocks(2)) == 0
    s.close()
    print("PASS mixed")


def test_rotated_digital() -> None:
    path = os.path.join(OUT, "rotated_src.pdf")
    doc = pymupdf.open()
    page = doc.new_page(width=400, height=300)
    page.insert_font(fontname="FS", fontfile=os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts", "simsun.ttc"))
    page.insert_text((60, 120), "旋转页面文字测试", fontname="FS", fontsize=16, color=(0.1, 0.1, 0.1))
    page.set_rotation(90)
    doc.save(path)
    doc.close()

    s = DocumentSession(path)
    info = s.page_info(0)
    assert info.rotation == 90 and info.kind == "digital"
    blocks = s.page_blocks(0)
    target = next(b for b in blocks if "旋转页面文字测试" in b.text)
    before = s.render_page(0, 1.0)
    op = s.make_default_op(target, "旋转页面修改成功")
    s.upsert_op(op)
    after = s.render_page(0, 1.0)
    out = os.path.join(OUT, "rotated_out.pdf")
    s.export(out)
    d = pymupdf.open(out)
    txt = norm(d[0].get_text())
    assert "旋转页面修改成功" in txt and "旋转页面文字测试" not in txt, txt
    # Visual position: new text should appear near the original text (compare the difference region before/after modification for intersection with the text block's visual rectangle)
    a0 = np.frombuffer(before.samples, dtype=np.uint8).reshape(before.height, before.width, before.n)[:, :, :3].astype(np.int16)
    a1 = np.frombuffer(after.samples, dtype=np.uint8).reshape(after.height, after.width, after.n)[:, :, :3].astype(np.int16)
    diff = np.abs(a0 - a1).max(axis=2) > 30
    ys, xs = np.where(diff)
    assert len(xs) > 50
    vr = s.visual_rect(0, target.rect)
    print("  rotated diff bbox:", xs.min(), ys.min(), xs.max(), ys.max(), "target visual:", [round(v, 1) for v in vr])
    assert xs.min() >= vr.x0 - 30 and xs.max() <= vr.x1 + 80
    assert ys.min() >= vr.y0 - 12 and ys.max() <= vr.y1 + 12
    # Save PNG for easy manual inspection
    p = pymupdf.open(out)[0].get_pixmap(matrix=pymupdf.Matrix(1.5, 1.5))
    p.save(os.path.join(OUT, "rotated_out.png"))
    s.close()
    print("PASS rotated digital")


def test_encrypted_and_hidden_ocr() -> None:
    from pdf_editor.document import PdfPasswordError

    # 1) Encrypted PDF: without a password it should error; with the correct password it can open and export
    src = pymupdf.open(os.path.join(SAMPLES, "electronic_zh.pdf"))
    enc_path = os.path.join(OUT, "encrypted.pdf")
    src.save(enc_path, encryption=pymupdf.PDF_ENCRYPT_AES_256, owner_pw="owner-pass", user_pw="user-pass", permissions=pymupdf.PDF_PERM_PRINT | pymupdf.PDF_PERM_COPY)
    src.close()
    try:
        DocumentSession(enc_path)
        raise AssertionError("encrypted PDF should require a password")
    except PdfPasswordError:
        pass
    try:
        DocumentSession(enc_path, "wrong")
        raise AssertionError("wrong password should fail")
    except PdfPasswordError:
        pass
    s = DocumentSession(enc_path, "user-pass")
    blocks = s.page_blocks(0)
    title = next(b for b in blocks if "项目合作意向书" in b.text)
    s.upsert_op(s.make_default_op(title, "加密文档修改测试"))
    out = os.path.join(OUT, "encrypted_out.pdf")
    s.export(out)
    d = pymupdf.open(out)
    assert "加密文档修改测试" in norm(d[0].get_text())
    s.close()

    # 2) Searchable scan with a hidden OCR text layer: should still be recognized as a scanned page, and old hidden text is removed after editing
    doc = pymupdf.open(os.path.join(SAMPLES, "scan_zh.pdf"))
    page = doc[0]
    page.insert_font(fontname="Hid", fontfile=os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts", "simhei.ttf"))
    page.insert_text((44, 72), "扫描件文字修改测试", fontname="Hid", fontsize=24, render_mode=3)
    hidden_path = os.path.join(OUT, "searchable_scan.pdf")
    doc.save(hidden_path, garbage=3, deflate=True)
    doc.close()
    s2 = DocumentSession(hidden_path)
    info = s2.page_info(0)
    assert info.kind == "scan", (info.kind, info.blocks)
    assert not s2.page_blocks(0)
    assert s2.can_ocr(0)
    # Simulate an OCR block edit directly at the corresponding position: old hidden text should be cleared
    hidden_text = "扫描件文字修改测试"
    target_rect = pymupdf.Rect(43.0, 52.0, 260.0, 79.0)
    blk = TextBlock(id="p0-o000", page=0, kind="scan", rect=tuple(target_rect), text=hidden_text, font_family="simhei", font_size=24.0, color=(25, 25, 25))
    s2.set_ocr_blocks(0, [blk])
    op, _ = s2.make_matched_scan_op(blk, "隐藏文字已更新")
    s2.upsert_op(op)
    out2 = os.path.join(OUT, "searchable_scan_out.pdf")
    s2.export(out2)
    txt = norm(pymupdf.open(out2)[0].get_text())
    assert "隐藏文字已更新" in txt and hidden_text not in txt, txt
    s2.close()
    print("PASS encrypted + hidden OCR scan")


def test_rotated_scan() -> None:
    """Scanned page stored landscape but displayed portrait (/Rotate 90): existing text replacement + added text boxes should both display upright."""
    from PIL import Image

    src = DocumentSession(os.path.join(SAMPLES, "scan_zh.pdf"))
    pix = src.doc[0].get_pixmap(matrix=pymupdf.Matrix(2.78, 2.78), alpha=False)
    img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples).rotate(90, expand=True)
    img_path = os.path.join(OUT, "_rot_scan.jpg")
    img.save(img_path, quality=95)
    src.close()
    doc = pymupdf.open()
    page = doc.new_page(width=842, height=595)
    page.insert_image(page.rect, filename=img_path, keep_proportion=False)
    page.set_rotation(90)
    path = os.path.join(OUT, "rotated_scan.pdf")
    doc.save(path, garbage=3, deflate=True)
    doc.close()

    s = DocumentSession(path)
    info = s.page_info(0)
    assert info.kind == "scan" and info.rotation == 90
    # visual rectangle (where the title is) → unrotated coordinate system
    corners = [s.unrotate_point(0, pymupdf.Point(x, y)) for x, y in ((42.0, 50.0), (265.0, 80.0))]
    rect = pymupdf.Rect(min(p.x for p in corners), min(p.y for p in corners), max(p.x for p in corners), max(p.y for p in corners))
    blk = TextBlock(
        id="p0-o000", page=0, kind="scan", rect=tuple(rect), text="扫描件文字修改测试",
        font_family="simhei", font_size=24.0, color=(25, 25, 25), angle=-90.0,
    )
    s.set_ocr_blocks(0, [blk])
    op, match = s.make_matched_scan_op(blk, "旋转扫描件修改成功")
    assert match is not None and match.family_key == "simhei", match
    assert op.origin is not None and abs(op.font_size - 24.0) < 3.0, (op.origin, op.font_size)
    s.upsert_op(op)
    # Add a new text box at the bottom of the page (visual coordinates 60,600 - 430,665)
    v0 = s.unrotate_point(0, pymupdf.Point(60, 600))
    v1 = s.unrotate_point(0, pymupdf.Point(430, 665))
    nrect = pymupdf.Rect(min(v0.x, v1.x), min(v0.y, v1.y), max(v0.x, v1.x), max(v0.y, v1.y))
    s.upsert_op(s.make_new_op(0, nrect, "scan", "旋转扫描页新增文字测试", "msyh", 16.0, (30, 60, 150), bg_color=(246, 243, 235)))
    out = os.path.join(OUT, "rotated_scan_out.pdf")
    s.export(out)
    d = pymupdf.open(out)
    txt = norm(d[0].get_text())
    assert "旋转扫描件修改成功" in txt and "旋转扫描页新增文字测试" in txt, txt
    assert "扫描件文字修改测试" not in txt
    # Verify rendering: the new title should appear in the upper visual area, with horizontal text (horizontal span much greater than vertical)
    pix = d[0].get_pixmap(matrix=pymupdf.Matrix(2.0, 2.0), alpha=False)
    arr = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)[:, :, :3]
    region = arr[100:162, 78:520]
    dark = (region.mean(axis=2) < 130)
    ys, xs = np.where(dark)
    assert len(xs) > 100, len(xs)
    print("  rotated scan title dark bbox:", xs.min(), ys.min(), xs.max(), ys.max())
    assert xs.max() - xs.min() > 120 and ys.max() - ys.min() < 46
    s.close()
    os.remove(img_path)
    print("PASS rotated scan")


def main() -> None:
    ensure_samples()
    test_digital()
    test_mixed()
    test_rotated_digital()
    test_scan()
    test_encrypted_and_hidden_ocr()
    test_rotated_scan()
    print("ALL CORE TESTS PASSED")


if __name__ == "__main__":
    main()
