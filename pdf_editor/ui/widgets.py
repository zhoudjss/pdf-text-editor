"""Widgets used by the main window: thumbnail card and OCR worker thread."""
from __future__ import annotations
from ..i18n import trf

import numpy as np
from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget


class ThumbCard(QFrame):
    def __init__(self, index: int, pixmap: QPixmap, badge: str, parent=None) -> None:
        super().__init__(parent)
        self.index = index
        self.setObjectName("ThumbCard")
        self.setProperty("selected", False)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setFixedSize(148, 190)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 8, 8, 6)
        lay.setSpacing(4)

        self.image_label = QLabel()
        self.image_label.setObjectName("ThumbImage")
        self.image_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.image_label.setFixedSize(128, 140)
        self.image_label.setPixmap(pixmap)
        lay.addWidget(self.image_label, 0, Qt.AlignmentFlag.AlignHCenter)

        row = QHBoxLayout()
        row.setContentsMargins(2, 0, 2, 0)
        row.setSpacing(4)
        self.title = QLabel(trf(f"第 {index + 1} 页"))
        self.title.setObjectName("ThumbTitle")
        self.badge = QLabel(badge)
        self.badge.setObjectName("ThumbBadge")
        self.badge.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(self.title)
        row.addStretch(1)
        row.addWidget(self.badge)
        lay.addLayout(row)

    def set_selected(self, selected: bool) -> None:
        if bool(self.property("selected")) == bool(selected):
            return
        self.setProperty("selected", bool(selected))
        self.style().unpolish(self)
        self.style().polish(self)
        self.update()

    def set_pixmap(self, pixmap: QPixmap) -> None:
        self.image_label.setPixmap(pixmap)

    def set_badge(self, text: str) -> None:
        self.badge.setText(text)


from PySide6.QtCore import QThread  # noqa: E402

from ..scan import get_scan_engine  # noqa: E402


class OcrThread(QThread):
    recognized = Signal(int, object)  # page_index, list[OcrItem]
    failed = Signal(int, str)

    def __init__(self, page_index: int, bgr_image: np.ndarray, parent=None) -> None:
        super().__init__(parent)
        self.page_index = int(page_index)
        self.bgr_image = bgr_image

    def run(self) -> None:
        try:
            items = get_scan_engine().recognize(self.bgr_image)
            self.recognized.emit(self.page_index, items)
        except Exception as exc:  # pragma: no cover - depends on runtime environment
            self.failed.emit(self.page_index, f"{type(exc).__name__}: {exc}")
