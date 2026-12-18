"""Welcome page: onboarding UI shown when no document is open."""
from __future__ import annotations
from ..i18n import trf

import math

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen, QRadialGradient
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget


class HeroArt(QWidget):
    """Vector-drawn document/scan/text decorative graphics."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setFixedSize(280, 190)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        w, h = self.width(), self.height()

        # Background glow
        glow = QRadialGradient(QPointF(w * 0.5, h * 0.5), 140)
        glow.setColorAt(0.0, QColor(47, 107, 255, 36))
        glow.setColorAt(0.65, QColor(47, 107, 255, 10))
        glow.setColorAt(1.0, QColor(47, 107, 255, 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(glow)
        p.drawEllipse(QRectF(w / 2 - 140, h / 2 - 140, 280, 280))

        # Scan box corners
        scan_pen = QPen(QColor(47, 107, 255, 120), 2.2)
        scan_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(scan_pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        for sx, sy, dx, dy in ((40, 38, 1, 1), (w - 40, 38, -1, 1), (40, h - 34, 1, -1), (w - 40, h - 34, -1, -1)):
            p.drawLine(sx, sy, sx + 18 * dx, sy)
            p.drawLine(sx, sy, sx, sy + 18 * dy)

        # Paper (slightly tilted)
        p.save()
        p.translate(w * 0.5, h * 0.5)
        p.rotate(-4.5)
        page = QRectF(-58, -72, 116, 146)

        # Multi-layer shadow
        p.setPen(Qt.PenStyle.NoPen)
        for i, alpha in ((10, 14), (7, 20), (4, 28)):
            p.setBrush(QColor(28, 45, 80, alpha))
            p.drawRoundedRect(page.translated(0, i), 10, 10)
        p.setBrush(QColor("#FFFFFF"))
        p.drawRoundedRect(page, 10, 10)

        # Top color band
        clip = QPainterPath()
        clip.addRoundedRect(page, 10, 10)
        p.save()
        p.setClipPath(clip)
        band = QLinearGradient(page.left(), page.top(), page.right(), page.top() + 34)
        band.setColorAt(0, QColor("#2F6BFF"))
        band.setColorAt(1, QColor("#6E9BFF"))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(band)
        p.drawRect(QRectF(page.left(), page.top(), page.width(), 36))
        p.restore()

        # PDF glyph samples
        f = QFont("Segoe UI", 11)
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor("#FFFFFF"))
        p.drawText(QRectF(page.left() + 12, page.top() + 7, 56, 22), int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), "PDF")

        # Text line
        p.setPen(Qt.PenStyle.NoPen)
        ys = page.top() + 54
        widths = [74, 92, 60, 86, 70]
        for i, wd in enumerate(widths):
            y = ys + i * 13
            p.setBrush(QColor("#DCE3EF") if i != 2 else QColor("#C7D8FF"))
            p.drawRoundedRect(QRectF(page.left() + 14, y, wd, 5), 2.5, 2.5)

        # Highlighted text edit box
        hl = QRectF(page.left() + 24, ys + 2 * 13 - 5, 50, 15)
        p.setBrush(QColor(47, 107, 255, 28))
        p.setPen(QPen(QColor("#2F6BFF"), 1.6))
        p.drawRoundedRect(hl, 4, 4)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#2F6BFF"))
        p.drawRoundedRect(QRectF(page.left() + 30, ys + 2 * 13 + 0.5, 34, 4), 2, 2)
        p.restore()

        # Top-right scanning light dot / star flare
        p.save()
        p.translate(w - 82, 46)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(245, 158, 11, 235))
        p.drawEllipse(QPointF(0, 0), 15, 15)
        p.setBrush(QColor("#FFFFFF"))
        p.drawRoundedRect(QRectF(-7, -2, 14, 4), 2, 2)
        p.drawRoundedRect(QRectF(-2, -7, 4, 14), 2, 2)
        p.restore()

        # Bottom-right small dot decoration
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(47, 107, 255, 170))
        p.drawEllipse(QPointF(w - 60, h - 58), 5, 5)
        p.setBrush(QColor(110, 155, 255, 140))
        p.drawEllipse(QPointF(w - 44, h - 44), 3, 3)
        p.end()


class WelcomeWidget(QWidget):
    openRequested = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("WelcomePage")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(30, 24, 30, 30)
        lay.setSpacing(0)
        lay.addStretch(2)

        art = HeroArt()
        lay.addWidget(art, 0, Qt.AlignmentFlag.AlignHCenter)
        lay.addSpacing(4)

        title = QLabel(trf("PDF 文字编辑器"))
        title.setObjectName("WelcomeTitle")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(title)
        lay.addSpacing(10)

        subtitle = QLabel(trf("像编辑文档一样，直接修改 PDF 里的文字"))
        subtitle.setObjectName("WelcomeSubtitle")
        subtitle.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(subtitle)
        lay.addSpacing(20)

        pills = QHBoxLayout()
        pills.setSpacing(10)
        pills.addStretch(1)
        for text in (trf("电子版 · 原字体高精度匹配"), trf("扫描件 · 离线 OCR 与背景修复"), trf("本地处理 · 不覆盖原文件")):
            pill = QLabel(text)
            pill.setObjectName("FeaturePill")
            pills.addWidget(pill)
        pills.addStretch(1)
        lay.addLayout(pills)
        lay.addSpacing(28)

        self.btn_open = QPushButton(trf("打开 PDF 文件"))
        self.btn_open.setObjectName("BigOpenButton")
        self.btn_open.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_open.setMinimumWidth(200)
        self.btn_open.clicked.connect(lambda: self.openRequested.emit())
        lay.addWidget(self.btn_open, 0, Qt.AlignmentFlag.AlignHCenter)
        lay.addSpacing(14)

        hint = QLabel(trf("也可以直接把 PDF 文件拖到这个窗口里"))
        hint.setObjectName("WelcomeHint")
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(hint)
        lay.addStretch(3)
