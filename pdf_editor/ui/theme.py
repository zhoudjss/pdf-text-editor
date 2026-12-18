"""UI theme colors and global stylesheet."""
from __future__ import annotations

import os
import sys


def _assets_dir() -> str:
    base = getattr(sys, "_MEIPASS", None)
    if base:
        return os.path.join(base, "assets")
    # pdf_editor/ui/theme.py -> project root/assets
    return os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "assets")


def _asset_url(name: str) -> str:
    return os.path.join(_assets_dir(), name).replace("\\", "/")


CHECK_ICON_URL = _asset_url("check.png")

PRIMARY = "#2F6BFF"
PRIMARY_HOVER = "#2459DC"
PRIMARY_SOFT = "#EAF1FF"
BG = "#EEF1F6"
SURFACE = "#FFFFFF"
TEXT = "#1F2937"
MUTED = "#6B7280"
BORDER = "#E2E8F0"
SUBTLE = "#F5F7FB"
DANGER = "#DC2626"
WARNING = "#D97706"
SUCCESS = "#059669"

APP_QSS = f"""
* {{
    font-family: "Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI", sans-serif;
    font-size: 13px;
    color: {TEXT};
    outline: none;
}}

QMainWindow, QDialog {{
    background: {BG};
}}

QWidget#RootWindow {{
    background: {BG};
}}

/* ---------- Top toolbar ---------- */
QFrame#TopBar {{
    background: {SURFACE};
    border-bottom: 1px solid {BORDER};
}}
QLabel#BrandTitle {{
    font-size: 15px;
    font-weight: 700;
    color: {TEXT};
}}
QLabel#BrandMark {{
    background: {PRIMARY};
    color: white;
    font-weight: 800;
    font-size: 13px;
    border-radius: 9px;
    padding: 2px 5px;
}}
QLabel#FileNameLabel {{
    color: {MUTED};
    font-size: 13px;
}}
QToolButton#ToolButton {{
    background: transparent;
    border: 1px solid transparent;
    border-radius: 8px;
    padding: 7px 12px;
    color: {TEXT};
    font-weight: 500;
}}
QToolButton#ToolButton:hover {{
    background: {SUBTLE};
    border-color: {BORDER};
}}
QToolButton#ToolButton:pressed {{
    background: #E8EDF6;
}}
QToolButton#ToolButton:checked {{
    background: {PRIMARY};
    color: white;
    border-color: {PRIMARY};
}}
QToolButton#ToolButton:disabled {{
    color: #B5BECB;
    background: transparent;
    border-color: transparent;
}}
QToolButton#ToolButtonAccent {{
    background: {PRIMARY_SOFT};
    border: 1px solid #CFE0FF;
    border-radius: 8px;
    padding: 7px 12px;
    color: #1D4ED8;
    font-weight: 600;
}}
QToolButton#ToolButtonAccent:hover {{
    background: #DCE8FF;
}}
QToolButton#ToolButtonAccent:disabled {{
    background: {SUBTLE};
    border-color: {BORDER};
    color: #A4AFBF;
}}
QToolButton#SaveButton {{
    background: {PRIMARY};
    color: white;
    border: none;
    border-radius: 8px;
    padding: 8px 16px;
    font-weight: 600;
}}
QToolButton#SaveButton:hover {{
    background: {PRIMARY_HOVER};
}}
QToolButton#SaveButton:disabled {{
    background: #C7D4EE;
    color: #F3F6FC;
}}
QFrame#VLine {{
    background: {BORDER};
    max-width: 1px;
    min-width: 1px;
    margin: 6px 4px;
}}
QLabel#ZoomLabel {{
    color: {MUTED};
    padding: 0 4px;
    min-width: 42px;
    qproperty-alignment: AlignCenter;
}}

/* ---------- Left thumbnail panel ---------- */
QFrame#LeftPanel {{
    background: {SURFACE};
    border-right: 1px solid {BORDER};
}}
QLabel#PanelHeading {{
    color: {MUTED};
    font-size: 12px;
    font-weight: 700;
    padding: 2px 4px;
}}
QListWidget#ThumbList {{
    background: transparent;
    border: none;
    padding: 0;
}}
QListWidget#ThumbList::item {{
    border: none;
    background: transparent;
    margin: 2px 0;
}}
QListWidget#ThumbList::item:selected {{
    background: transparent;
}}
QFrame#ThumbCard {{
    background: transparent;
    border: 2px solid transparent;
    border-radius: 10px;
}}
QFrame#ThumbCard[selected="true"] {{
    background: {PRIMARY_SOFT};
    border: 2px solid {PRIMARY};
}}
QFrame#ThumbCard:hover {{
    background: {SUBTLE};
}}
QFrame#ThumbCard[selected="true"]:hover {{
    background: {PRIMARY_SOFT};
}}
QLabel#ThumbImage {{
    background: #F2F4F8;
    border-radius: 5px;
    border: 1px solid #E6EAF1;
}}
QLabel#ThumbTitle {{
    font-size: 12px;
    font-weight: 600;
    color: {TEXT};
}}
QLabel#ThumbBadge {{
    font-size: 10px;
    color: {MUTED};
}}
QScrollArea {{
    background: transparent;
    border: none;
}}

/* ---------- Center canvas ---------- */
QScrollArea#CanvasScroll {{
    background: #E9EDF4;
    border: none;
}}
QScrollArea#CanvasScroll > QWidget > QWidget {{
    background: #E9EDF4;
}}

/* ---------- Right properties panel ---------- */
QFrame#RightPanel {{
    background: {SURFACE};
    border-left: 1px solid {BORDER};
}}
QFrame#InfoCard {{
    background: {SUBTLE};
    border: 1px solid #E8EDF5;
    border-radius: 10px;
}}
QLabel#SectionTitle {{
    font-size: 12px;
    font-weight: 700;
    color: {MUTED};
}}
QLabel#FieldLabel {{
    color: #8A94A6;
    font-size: 12px;
}}
QLabel#FieldValue {{
    color: {TEXT};
    font-size: 13px;
    font-weight: 500;
}}
QLabel#Excerpt {{
    color: {TEXT};
    font-size: 13px;
    background: {SURFACE};
    border: 1px solid {BORDER};
    border-radius: 8px;
    padding: 10px;
}}
QLabel#PillBlue {{
    background: #E8F0FF;
    color: #1D4ED8;
    border-radius: 9px;
    padding: 3px 9px;
    font-size: 11px;
    font-weight: 600;
}}
QLabel#PillAmber {{
    background: #FEF3C7;
    color: #B45309;
    border-radius: 9px;
    padding: 3px 9px;
    font-size: 11px;
    font-weight: 600;
}}
QLabel#PillGreen {{
    background: #DCFCE7;
    color: #047857;
    border-radius: 9px;
    padding: 3px 9px;
    font-size: 11px;
    font-weight: 600;
}}
QLabel#PillGray {{
    background: #EEF1F6;
    color: #5B6577;
    border-radius: 9px;
    padding: 3px 9px;
    font-size: 11px;
    font-weight: 600;
}}
QLabel#Muted {{
    color: {MUTED};
    font-size: 12px;
}}
QLabel#PlaceholderTitle {{
    color: #556070;
    font-size: 13px;
    font-weight: 600;
}}
QLabel#TipText {{
    color: #5F6B7D;
    font-size: 12px;
    line-height: 150%;
}}
QFrame#HLine {{
    background: {BORDER};
    max-height: 1px;
    min-height: 1px;
}}

/* ---------- Buttons ---------- */
QPushButton {{
    background: {SURFACE};
    border: 1px solid #D6DEEA;
    border-radius: 8px;
    padding: 7px 14px;
    color: {TEXT};
    font-weight: 500;
}}
QPushButton:hover {{
    background: {SUBTLE};
    border-color: #C3CEE0;
}}
QPushButton:pressed {{
    background: #E9EEF6;
}}
QPushButton:disabled {{
    color: #B1BAC8;
    background: {SUBTLE};
    border-color: {BORDER};
}}
QPushButton[variant="primary"] {{
    background: {PRIMARY};
    border: 1px solid {PRIMARY};
    color: white;
    font-weight: 600;
}}
QPushButton[variant="primary"]:hover {{
    background: {PRIMARY_HOVER};
    border-color: {PRIMARY_HOVER};
}}
QPushButton[variant="primary"]:pressed {{
    background: #1E49B8;
}}
QPushButton[variant="primary"]:disabled {{
    background: #C7D4EE;
    border-color: #C7D4EE;
    color: #F4F7FC;
}}
QPushButton[variant="danger"] {{
    color: {DANGER};
    border: 1px solid #F3C4C4;
    background: #FFF8F8;
}}
QPushButton[variant="danger"]:hover {{
    background: #FEEEEE;
    border-color: #EBA5A5;
}}
QPushButton[variant="ghost"] {{
    background: transparent;
    border: 1px solid transparent;
    color: {MUTED};
}}
QPushButton[variant="ghost"]:hover {{
    background: {SUBTLE};
    color: {TEXT};
}}
QPushButton#BigOpenButton {{
    background: {PRIMARY};
    border: none;
    border-radius: 11px;
    color: white;
    font-size: 15px;
    font-weight: 600;
    padding: 12px 26px;
}}
QPushButton#BigOpenButton:hover {{
    background: {PRIMARY_HOVER};
}}

/* ---------- Input controls ---------- */
QPlainTextEdit, QTextEdit, QLineEdit {{
    background: {SURFACE};
    border: 1px solid #D6DEEA;
    border-radius: 8px;
    padding: 8px 10px;
    selection-background-color: #BFD4FF;
    selection-color: {TEXT};
}}
QPlainTextEdit:focus, QLineEdit:focus {{
    border: 1px solid {PRIMARY};
}}
QPlainTextEdit#OriginalText {{
    background: {SUBTLE};
    border: 1px solid #E7ECF4;
    color: #5B6577;
}}
QComboBox, QDoubleSpinBox, QSpinBox {{
    background: {SURFACE};
    border: 1px solid #D6DEEA;
    border-radius: 8px;
    padding: 6px 10px;
    min-height: 20px;
}}
QComboBox:hover, QDoubleSpinBox:hover, QSpinBox:hover {{
    border-color: #B9C6DB;
}}
QComboBox:focus, QDoubleSpinBox:focus, QSpinBox:focus {{
    border-color: {PRIMARY};
}}
QComboBox::drop-down {{
    border: none;
    width: 24px;
}}
QComboBox QAbstractItemView {{
    background: {SURFACE};
    border: 1px solid {BORDER};
    border-radius: 8px;
    padding: 4px;
    selection-background-color: {PRIMARY_SOFT};
    selection-color: {TEXT};
    outline: none;
}}
QDoubleSpinBox::up-button, QDoubleSpinBox::down-button {{
    width: 16px;
    border: none;
    background: transparent;
}}
QCheckBox {{
    spacing: 7px;
    color: {TEXT};
}}
QCheckBox::indicator {{
    width: 17px;
    height: 17px;
    border-radius: 5px;
    border: 1px solid #C2CDDF;
    background: {SURFACE};
}}
QCheckBox::indicator:hover {{
    border-color: {PRIMARY};
}}
QCheckBox::indicator:checked {{
    background: {PRIMARY};
    border-color: {PRIMARY};
    image: url("{CHECK_ICON_URL}");
}}
QCheckBox:disabled {{
    color: #A9B3C2;
}}
QCheckBox::indicator:disabled {{
    background: {SUBTLE};
    border-color: #DDE4EF;
}}

/* ---------- Scrollbars ---------- */
QScrollBar:vertical {{
    background: transparent;
    width: 10px;
    margin: 2px;
}}
QScrollBar::handle:vertical {{
    background: #C5CEDD;
    min-height: 36px;
    border-radius: 4px;
}}
QScrollBar::handle:vertical:hover {{
    background: #A7B4C9;
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0;
}}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
    background: transparent;
}}
QScrollBar:horizontal {{
    background: transparent;
    height: 10px;
    margin: 2px;
}}
QScrollBar::handle:horizontal {{
    background: #C5CEDD;
    min-width: 36px;
    border-radius: 4px;
}}
QScrollBar::handle:horizontal:hover {{
    background: #A7B4C9;
}}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
    width: 0;
}}
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{
    background: transparent;
}}

/* ---------- Status bar ---------- */
QStatusBar {{
    background: {SURFACE};
    border-top: 1px solid {BORDER};
    color: {MUTED};
    font-size: 12px;
    padding: 2px 10px;
}}
QStatusBar::item {{
    border: none;
}}
QLabel#StatusMessage {{
    color: {MUTED};
    font-size: 12px;
}}
QLabel#StatusPage {{
    color: #4B5563;
    font-size: 12px;
    font-weight: 600;
}}

/* ---------- Dialogs ---------- */
QDialog#TextEditDialog {{
    background: {BG};
}}
QFrame#DialogCard {{
    background: {SURFACE};
    border: 1px solid {BORDER};
    border-radius: 14px;
}}
QLabel#DialogTitle {{
    font-size: 18px;
    font-weight: 700;
    color: {TEXT};
}}
QLabel#DialogSubtitle {{
    font-size: 12px;
    color: {MUTED};
}}
QLabel#MatchInfo {{
    color: #4B5B76;
    background: #F3F7FF;
    border: 1px solid #DDE8FB;
    border-radius: 8px;
    padding: 8px 10px;
    font-size: 12px;
}}
QFrame#PreviewFrame {{
    background: #F1F4F9;
    border: 1px solid {BORDER};
    border-radius: 10px;
}}
QToolTip {{
    background: #1F2937;
    color: white;
    border: none;
    padding: 5px 8px;
    border-radius: 4px;
}}

/* ---------- Welcome page ---------- */
QWidget#WelcomePage {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #F7F9FD, stop:0.55 #EEF3FB, stop:1 #E7EEFB);
}}
QLabel#WelcomeTitle {{
    font-size: 34px;
    font-weight: 800;
    color: #16233B;
}}
QLabel#WelcomeSubtitle {{
    font-size: 15px;
    color: #5D6B82;
}}
QLabel#WelcomeHint {{
    font-size: 12px;
    color: #8B97AB;
}}
QLabel#FeaturePill {{
    background: rgba(255,255,255,0.86);
    border: 1px solid #DCE6F5;
    border-radius: 14px;
    padding: 6px 14px;
    color: #3B4C68;
    font-size: 12px;
    font-weight: 600;
}}

/* ---------- Built-in AI Assistant chat panel ---------- */
QFrame#ChatPanel {{
    background: #FAFBFD;
    border-left: 1px solid {BORDER};
}}
QFrame#ChatHeader {{
    background: {SURFACE};
    border-bottom: 1px solid {BORDER};
}}
QLabel#ChatTitle {{
    font-size: 15px;
    font-weight: 700;
    color: {TEXT};
}}
QLabel#ChatInfo {{
    color: #7B8799;
    font-size: 11px;
}}
QComboBox#ChatHistoryCombo {{
    background: {SUBTLE};
    border: 1px solid #E3E9F2;
    border-radius: 7px;
    padding: 5px 8px;
    font-size: 12px;
    min-height: 18px;
}}
QScrollArea#ChatScroll {{
    background: #FAFBFD;
    border: none;
}}
QWidget#ChatContent {{
    background: #FAFBFD;
}}
QFrame#UserBubble {{
    background: {PRIMARY};
    border-radius: 12px;
}}
QLabel#UserText {{
    color: #FFFFFF;
    font-size: 13px;
    background: transparent;
}}
QFrame#AssistantBubble {{
    background: {SURFACE};
    border: 1px solid #E6ECF5;
    border-radius: 12px;
}}
QLabel#AssistantMarkdown {{
    color: {TEXT};
    font-size: 13px;
    background: transparent;
}}
QFrame#ToolCard {{
    background: {SURFACE};
    border: 1px solid #E3EAF4;
    border-radius: 10px;
}}
QLabel#ToolTitle {{
    font-size: 12px;
    font-weight: 700;
    color: #263449;
    background: transparent;
}}
QLabel#ToolSummary {{
    font-size: 11px;
    color: #6B7A90;
    background: transparent;
}}
QLabel#ToolDetails {{
    font-family: "Consolas", "Microsoft YaHei UI", monospace;
    font-size: 11px;
    color: #3B4A60;
    background: #F3F6FA;
    border: 1px solid #E6ECF5;
    border-radius: 6px;
    padding: 7px;
}}
QToolButton#ToolToggle {{
    background: transparent;
    border: none;
    color: {PRIMARY};
    font-size: 11px;
    padding: 2px 5px;
    border-radius: 5px;
}}
QToolButton#ToolToggle:hover {{
    background: {PRIMARY_SOFT};
}}
QLabel#BusyText {{
    color: #4B5B76;
    font-size: 12px;
    font-weight: 600;
    background: transparent;
}}
QLabel#ChatEmptyTitle {{
    color: #25324A;
    font-size: 15px;
    font-weight: 700;
}}
QLabel#ChatEmptyText {{
    color: #6B7A90;
    font-size: 12px;
}}
QPushButton[variant="chip"] {{
    background: {SURFACE};
    border: 1px solid #DCE5F2;
    border-radius: 14px;
    padding: 7px 12px;
    color: #35465F;
    font-size: 12px;
    text-align: left;
}}
QPushButton[variant="chip"]:hover {{
    background: {PRIMARY_SOFT};
    border-color: #BFD3FF;
    color: #1D4ED8;
}}
QFrame#ChatFooter {{
    background: {SURFACE};
    border-top: 1px solid {BORDER};
}}
QPlainTextEdit#ChatInput {{
    background: {SUBTLE};
    border: 1px solid #DAE2EE;
    border-radius: 10px;
    padding: 8px 10px;
    font-size: 13px;
}}
QPlainTextEdit#ChatInput:focus {{
    background: {SURFACE};
    border: 1px solid {PRIMARY};
}}
QFrame#ChatBanner {{
    background: #FFF7ED;
    border: 1px solid #FCD9AE;
    border-radius: 9px;
}}
QLabel#ChatBannerText {{
    color: #9A3F0C;
    font-size: 12px;
    background: transparent;
}}
QFrame#PermissionCard {{
    background: #FFFBEB;
    border: 1px solid #FCD9AE;
    border-radius: 10px;
}}
QLabel#PermissionTitle {{
    color: #92400E;
    font-size: 12px;
    font-weight: 700;
    background: transparent;
}}
QLabel#PermissionText {{
    color: #7C4A1A;
    font-size: 12px;
    background: transparent;
}}
"""
