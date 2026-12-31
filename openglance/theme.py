from __future__ import annotations

import ctypes
import ctypes.wintypes
import math
import winreg
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Tuple

from PySide6 import QtCore, QtGui, QtWidgets

from .config import APP_DIR
from .fonts import get_locale_typography, make_ui_font
from .i18n import tr


@dataclass(frozen=True)
class ThemeTokens:
    is_dark: bool
    bg: str
    sidebar: str
    card: str
    card_border: str
    input_bg: str
    input_hover: str
    input_border: str
    btn_bg: str
    btn_hover: str
    text: str
    text_sub: str
    text_muted: str
    accent: str
    accent_hover: str
    accent_soft: str
    accent_border: str
    danger: str
    amber: str
    radar_bg: str
    radar_grid: str
    radar_border: str


DARK_THEME = ThemeTokens(
    is_dark=True,
    bg="#0B0F17",
    sidebar="#101520",
    card="#141B27",
    card_border="#222C3E",
    input_bg="#0D121B",
    input_hover="#182232",
    input_border="#2B374C",
    btn_bg="#1A2332",
    btn_hover="#243044",
    text="#F1F5F9",
    text_sub="#CBD5E1",
    text_muted="#93A3B8",
    accent="#14B8A6",
    accent_hover="#0D9488",
    accent_soft="#122B2C",
    accent_border="#1F5F5B",
    danger="#F43F5E",
    amber="#F59E0B",
    radar_bg="#0C131D",
    radar_grid="#1D2B3E",
    radar_border="#1E2D40",
)

LIGHT_THEME = ThemeTokens(
    is_dark=False,
    bg="#F4F6FA",
    sidebar="#FFFFFF",
    card="#FFFFFF",
    card_border="#E2E8F0",
    input_bg="#F8FAFC",
    input_hover="#F1F5F9",
    input_border="#CBD5E1",
    btn_bg="#F1F5F9",
    btn_hover="#E2E8F0",
    text="#0F172A",
    text_sub="#334155",
    text_muted="#526074",
    accent="#0D9488",
    accent_hover="#0F766E",
    accent_soft="#F0FDFA",
    accent_border="#99F6E4",
    danger="#E11D48",
    amber="#D97706",
    radar_bg="#EDF7F6",
    radar_grid="#CBE7E4",
    radar_border="#C7E4E0",
)


def detect_windows_dark_mode() -> bool:
    """Return True if Windows AppsUseLightTheme == 0 (Dark Mode)."""
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
        ) as key:
            val, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
            return int(val) == 0
    except Exception:
        return True


def resolve_theme(mode: str) -> ThemeTokens:
    if mode == "dark":
        return DARK_THEME
    if mode == "light":
        return LIGHT_THEME
    return DARK_THEME if detect_windows_dark_mode() else LIGHT_THEME


def set_window_titlebar_dark(hwnd: int, is_dark: bool) -> None:
    try:
        dwm = ctypes.windll.dwmapi
        val = ctypes.c_int(1 if is_dark else 0)
        # Attribute 20 (Win11 & Win10 20H1+), fallback 19 (older Win10)
        hr = dwm.DwmSetWindowAttribute(
            ctypes.wintypes.HWND(hwnd), 20, ctypes.byref(val), ctypes.sizeof(val)
        )
        if hr != 0:
            dwm.DwmSetWindowAttribute(
                ctypes.wintypes.HWND(hwnd), 19, ctypes.byref(val), ctypes.sizeof(val)
            )
    except Exception:
        pass


def build_palette(t: ThemeTokens) -> QtGui.QPalette:
    pal = QtGui.QPalette()
    pal.setColor(QtGui.QPalette.ColorRole.Window, QtGui.QColor(t.bg))
    pal.setColor(QtGui.QPalette.ColorRole.WindowText, QtGui.QColor(t.text))
    pal.setColor(QtGui.QPalette.ColorRole.Base, QtGui.QColor(t.input_bg))
    pal.setColor(QtGui.QPalette.ColorRole.AlternateBase, QtGui.QColor(t.card))
    pal.setColor(QtGui.QPalette.ColorRole.ToolTipBase, QtGui.QColor(t.card))
    pal.setColor(QtGui.QPalette.ColorRole.ToolTipText, QtGui.QColor(t.text))
    pal.setColor(QtGui.QPalette.ColorRole.Text, QtGui.QColor(t.text))
    pal.setColor(QtGui.QPalette.ColorRole.PlaceholderText, QtGui.QColor(t.text_muted))
    pal.setColor(QtGui.QPalette.ColorRole.Button, QtGui.QColor(t.btn_bg))
    pal.setColor(QtGui.QPalette.ColorRole.ButtonText, QtGui.QColor(t.text))
    pal.setColor(QtGui.QPalette.ColorRole.BrightText, QtGui.QColor("#FFFFFF"))
    pal.setColor(QtGui.QPalette.ColorRole.Highlight, QtGui.QColor(t.accent))
    pal.setColor(QtGui.QPalette.ColorRole.HighlightedText, QtGui.QColor("#FFFFFF"))
    pal.setColor(QtGui.QPalette.ColorGroup.Disabled, QtGui.QPalette.ColorRole.Text, QtGui.QColor(t.text_muted))
    pal.setColor(QtGui.QPalette.ColorGroup.Disabled, QtGui.QPalette.ColorRole.ButtonText, QtGui.QColor(t.text_muted))
    return pal


def build_stylesheet(t: ThemeTokens) -> str:
    typo = get_locale_typography()
    conflict_bg = "#2A1F0B" if t.is_dark else "#FEF3C7"
    conflict_fg = "#FCD34D" if t.is_dark else "#92400E"
    conflict_bd = "#92400E" if t.is_dark else "#F59E0B"
    scroll_hd = "#334155" if t.is_dark else "#CBD5E1"
    scroll_hv = "#475569" if t.is_dark else "#94A3B8"
    return f"""
        QMainWindow, QWidget, QLabel, QPushButton, QLineEdit, QComboBox, QListWidget, QMenu, QToolButton {{
            font-family: {typo.css_ui_family};
        }}
        QMainWindow, QWidget#Root, QWidget#RightWrap, QWidget#ScrollInner, QWidget#ScrollViewport, QStackedWidget {{
            background-color: {t.bg};
            color: {t.text};
        }}
        QScrollArea {{
            background-color: {t.bg};
            border: none;
        }}
        QFrame#Sidebar {{
            background-color: {t.sidebar};
            border-right: 1px solid {t.card_border};
        }}
        QPushButton#MasterBtn {{
            background-color: {t.btn_bg};
            border: 1px solid {t.input_border};
            border-radius: 9px;
            padding: 8px 12px;
            font-size: {typo.base_pt}pt;
            font-weight: {typo.emphasis_weight};
            color: {t.text};
        }}
        QPushButton#MasterBtn:hover {{
            background-color: {t.btn_hover};
            border-color: {t.accent};
        }}
        QPushButton#NavBtn {{
            text-align: left;
            background-color: transparent;
            border: 1px solid transparent;
            border-radius: 9px;
            padding: 10px 14px;
            font-size: {typo.nav_pt}pt;
            color: {t.text_sub};
            font-weight: {typo.nav_weight};
        }}
        QPushButton#NavBtn:hover {{
            background-color: {t.btn_bg};
            color: {t.text};
        }}
        QPushButton#NavBtn[active="true"] {{
            background-color: {t.accent_soft};
            border-color: {t.accent_border};
            color: {t.accent};
            font-weight: {typo.nav_active_weight};
        }}
        QFrame#Card {{
            background-color: {t.card};
            border: 1px solid {t.card_border};
            border-radius: 12px;
        }}
        QWidget#RowWrap {{
            background-color: transparent;
        }}
        QLabel {{
            background-color: transparent;
            color: {t.text};
        }}
        QLabel#PageTitle {{
            font-size: {typo.page_title_pt}pt;
            font-weight: {typo.page_title_weight};
            color: {t.text};
        }}
        QLabel#PageSub {{
            font-size: {typo.page_sub_pt}pt;
            font-weight: 400;
            color: {t.text_muted};
            padding-bottom: 4px;
        }}
        QLabel#CardTitle {{
            font-size: {typo.card_title_pt}pt;
            font-weight: {typo.card_title_weight};
            color: {t.text};
        }}
        QLabel#CardSub {{
            font-size: {typo.card_sub_pt}pt;
            font-weight: 400;
            color: {t.text_muted};
        }}
        QLabel#FieldLabel {{
            font-size: {typo.field_label_pt}pt;
            font-weight: {typo.field_label_weight};
            color: {t.text};
        }}
        QLabel#FieldHint {{
            font-size: {typo.field_hint_pt}pt;
            font-weight: 400;
            color: {t.text_muted};
            margin-left: 8px;
        }}
        QLabel#AccentNote {{
            font-size: {typo.page_sub_pt}pt;
            color: {t.accent};
            font-weight: {typo.emphasis_weight};
        }}
        QLabel#SectionTag {{
            font-size: {typo.section_tag_pt}pt;
            font-weight: {typo.section_tag_weight};
            letter-spacing: {typo.section_tag_spacing};
            color: {t.text_muted};
            padding-top: 4px;
            padding-bottom: 1px;
        }}
        QFrame#SectionLine {{
            background-color: {t.card_border};
            min-height: 1px;
            max-height: 1px;
        }}
        QFrame#SubPanel {{
            background-color: {t.input_bg};
            border: 1px solid {t.card_border};
            border-radius: 10px;
        }}
        QFrame#InfoBanner {{
            background-color: {t.accent_soft};
            border: 1px solid {t.accent};
            border-radius: 10px;
        }}
        QLabel#InfoBannerText {{
            font-size: 9.5pt;
            color: {t.text};
            font-weight: {typo.emphasis_weight};
        }}
        QLabel#InfoBannerHint {{
            font-size: 8.8pt;
            color: {t.text_sub};
        }}
        QFrame#ConflictBar {{
            background-color: {conflict_bg};
            border: 1px solid {conflict_bd};
            border-radius: 10px;
        }}
        QLabel#ConflictText {{
            font-size: 9.5pt;
            color: {conflict_fg};
        }}
        QPushButton#PrimaryBtn {{
            background-color: {t.accent};
            color: #FFFFFF;
            border: 1px solid {t.accent};
            border-radius: 8px;
            padding: 7px 14px;
            font-size: {typo.btn_pt}pt;
            font-weight: {typo.emphasis_weight};
        }}
        QPushButton#PrimaryBtn:hover {{
            background-color: {t.accent_hover};
            border-color: {t.accent_hover};
        }}
        QPushButton#SecondaryBtn {{
            background-color: {t.btn_bg};
            color: {t.text};
            border: 1px solid {t.input_border};
            border-radius: 8px;
            padding: 7px 12px;
            font-size: {typo.btn_pt}pt;
            font-weight: {typo.btn_weight};
        }}
        QPushButton#SecondaryBtn:hover {{
            background-color: {t.btn_hover};
            border-color: {t.accent};
        }}
        QLineEdit {{
            background-color: {t.input_bg};
            color: {t.text};
            border: 1px solid {t.input_border};
            border-radius: 8px;
            padding: 6px 10px;
            font-size: {typo.base_pt}pt;
            min-height: 22px;
            selection-background-color: {t.accent};
            selection-color: #FFFFFF;
        }}
        QLineEdit:hover {{
            background-color: {t.input_hover};
        }}
        QLineEdit:focus {{
            border-color: {t.accent};
        }}
        QLineEdit#StepperEdit {{
            background-color: transparent;
            color: {t.text};
            border: none;
            border-radius: 0px;
            padding: 0px 2px;
            min-height: 0px;
            font-family: {typo.css_mono_family};
            font-size: {typo.base_pt}pt;
            font-weight: 600;
            selection-background-color: {t.accent};
            selection-color: #FFFFFF;
        }}
        QLineEdit#StepperEdit:hover, QLineEdit#StepperEdit:focus {{
            background-color: transparent;
            border: none;
        }}
        QComboBox QAbstractItemView {{
            background-color: {t.card};
            color: {t.text};
            border: 1px solid {t.input_border};
            border-radius: 8px;
            outline: 0;
            padding: 4px;
            font-size: 10pt;
            selection-background-color: {t.accent_soft};
            selection-color: {t.accent};
        }}
        QComboBox QAbstractItemView::item {{
            min-height: 28px;
            padding: 4px 10px;
            border-radius: 5px;
        }}
        QMenu {{
            background-color: {t.card};
            color: {t.text};
            border: 1px solid {t.input_border};
            border-radius: 8px;
            padding: 4px;
            font-size: 9.5pt;
        }}
        QMenu::item {{
            padding: 6px 16px;
            border-radius: 5px;
        }}
        QMenu::item:selected {{
            background-color: {t.accent_soft};
            color: {t.accent};
        }}
        QListWidget {{
            background-color: {t.card};
            color: {t.text};
            border: 1px solid {t.card_border};
            border-radius: 10px;
            padding: 6px;
            font-size: 9.5pt;
        }}
        QListWidget::item {{
            padding: 6px 8px;
            border-radius: 6px;
        }}
        QListWidget::item:selected {{
            background-color: {t.accent_soft};
            color: {t.accent};
        }}
        QScrollBar:vertical {{
            background-color: transparent;
            width: 7px;
            margin: 2px 0;
        }}
        QScrollBar::handle:vertical {{
            background-color: {scroll_hd};
            border-radius: 3.5px;
            min-height: 28px;
        }}
        QScrollBar::handle:vertical:hover {{
            background-color: {scroll_hv};
        }}
        QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
            height: 0px;
        }}
        QSlider::groove:horizontal {{
            background-color: {t.input_border};
            height: 6px;
            border-radius: 3px;
        }}
        QSlider::sub-page:horizontal {{
            background-color: {t.accent};
            height: 6px;
            border-radius: 3px;
        }}
        QSlider::handle:horizontal {{
            background-color: #FFFFFF;
            border: 2px solid {t.accent};
            width: 14px;
            height: 14px;
            margin: -6px 0;
            border-radius: 9px;
        }}
        QSlider::handle:horizontal:hover {{
            background-color: {t.accent_soft};
        }}
    """


class ToggleSwitch(QtWidgets.QCheckBox):
    """Crisp minimalist pill toggle switch with theme awareness."""

    def __init__(self, checked: bool = False, parent=None) -> None:
        super().__init__(parent)
        self._theme: ThemeTokens = DARK_THEME
        self.setChecked(checked)
        self.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(44, 24)

    def set_theme(self, theme: ThemeTokens) -> None:
        self._theme = theme
        self.update()

    def hitButton(self, pos: QtCore.QPoint) -> bool:
        return self.rect().contains(pos)

    def paintEvent(self, event: QtGui.QPaintEvent) -> None:
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)
        r = self.rect()
        off_col = "#2A3548" if self._theme.is_dark else "#CBD5E1"
        track = QtGui.QColor(self._theme.accent) if self.isChecked() else QtGui.QColor(off_col)
        p.setPen(QtCore.Qt.PenStyle.NoPen)
        p.setBrush(track)
        p.drawRoundedRect(0, 0, r.width(), r.height(), r.height() / 2.0, r.height() / 2.0)

        knob_d = r.height() - 6
        kx = (r.width() - knob_d - 3) if self.isChecked() else 3
        p.setBrush(QtGui.QColor("#FFFFFF"))
        p.drawEllipse(kx, 3, knob_d, knob_d)
        p.end()


class ModernComboBox(QtWidgets.QComboBox):
    """Custom-painted flat rounded ComboBox with crisp vector chevron (zero Fusion bevel)."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._theme: ThemeTokens = DARK_THEME
        self._hovered = False
        self.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(34)
        self.setMinimumWidth(236)

    def set_theme(self, theme: ThemeTokens) -> None:
        self._theme = theme
        self.update()

    def enterEvent(self, event) -> None:
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event: QtGui.QPaintEvent) -> None:
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QtGui.QPainter.RenderHint.TextAntialiasing, True)

        t = self._theme
        r = QtCore.QRectF(self.rect()).adjusted(0.75, 0.75, -0.75, -0.75)
        bg = QtGui.QColor(t.input_hover if self._hovered else t.input_bg)
        bd = QtGui.QColor(t.accent if self.hasFocus() else t.input_border)

        p.setBrush(bg)
        p.setPen(QtGui.QPen(bd, 1.15))
        p.drawRoundedRect(r, 8.0, 8.0)

        # Crisp HiDPI point-size text matching FieldLabel / StepperControl scale
        typo = get_locale_typography()
        f = make_ui_font(typo.base_pt, typo.field_label_weight)
        p.setFont(f)
        p.setPen(QtGui.QColor(t.text))
        text_rect = r.adjusted(11, 0, -30, 0)
        elided = QtGui.QFontMetrics(f).elidedText(
            self.currentText(), QtCore.Qt.TextElideMode.ElideRight, int(text_rect.width())
        )
        p.drawText(text_rect, QtCore.Qt.AlignmentFlag.AlignVCenter | QtCore.Qt.AlignmentFlag.AlignLeft, elided)

        # Crisp vector chevron
        cx = r.right() - 16.0
        cy = r.center().y() + 1.0
        pen = QtGui.QPen(QtGui.QColor(t.text_muted if not self._hovered else t.text), 1.7)
        pen.setCapStyle(QtCore.Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(QtCore.Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        path = QtGui.QPainterPath()
        path.moveTo(cx - 4.2, cy - 2.3)
        path.lineTo(cx, cy + 2.2)
        path.lineTo(cx + 4.2, cy - 2.3)
        p.drawPath(path)
        p.end()


class StepperControl(QtWidgets.QFrame):
    """Minimalist geek horizontal pill stepper with direct numeric typing: [ − ]  15 秒  [ + ]."""

    valueChanged = QtCore.Signal(object)

    def __init__(self, is_float: bool = False, parent=None) -> None:
        super().__init__(parent)
        self._theme: ThemeTokens = DARK_THEME
        self._is_float = is_float
        self._min = 0.0
        self._max = 100.0
        self._step = 0.5 if is_float else 1.0
        self._val = 0.0
        self._suffix = ""
        self._decimals = 1 if is_float else 0

        self.setFixedHeight(34)
        self.setMinimumWidth(148)
        self.setProperty("focused", False)

        h = QtWidgets.QHBoxLayout(self)
        h.setContentsMargins(2, 2, 2, 2)
        h.setSpacing(0)

        self.btn_minus = QtWidgets.QToolButton()
        self.btn_minus.setText("−")
        self.btn_minus.setFixedSize(28, 28)
        self.btn_minus.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
        self.btn_minus.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.btn_minus.setAutoRepeat(True)
        self.btn_minus.clicked.connect(lambda: self._nudge(-self._step))

        self.edit_val = QtWidgets.QLineEdit("0")
        self.edit_val.setObjectName("StepperEdit")
        self.edit_val.setFrame(False)
        self.edit_val.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        self.edit_val.setFixedWidth(54)
        self.edit_val.installEventFilter(self)
        self.edit_val.editingFinished.connect(self._commit_edit)
        self._apply_validator()

        self.lbl_unit = QtWidgets.QLabel("")
        self.lbl_unit.setObjectName("StepperUnit")
        self.lbl_unit.hide()

        self.btn_plus = QtWidgets.QToolButton()
        self.btn_plus.setText("+")
        self.btn_plus.setFixedSize(28, 28)
        self.btn_plus.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
        self.btn_plus.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.btn_plus.setAutoRepeat(True)
        self.btn_plus.clicked.connect(lambda: self._nudge(self._step))

        h.addWidget(self.btn_minus)
        h.addStretch(1)
        h.addWidget(self.edit_val)
        h.addWidget(self.lbl_unit)
        h.addStretch(1)
        h.addWidget(self.btn_plus)
        self.set_theme(DARK_THEME)

    def _apply_validator(self) -> None:
        if self._is_float:
            v = QtGui.QDoubleValidator(-1e6, 1e6, max(1, self._decimals), self)
            v.setNotation(QtGui.QDoubleValidator.Notation.StandardNotation)
            self.edit_val.setValidator(v)
        else:
            self.edit_val.setValidator(QtGui.QIntValidator(-1000000, 1000000, self))

    def eventFilter(self, obj, event):
        if obj is self.edit_val:
            et = event.type()
            if et == QtCore.QEvent.Type.FocusIn:
                self._set_focused_visual(True)
                QtCore.QTimer.singleShot(0, self.edit_val.selectAll)
            elif et == QtCore.QEvent.Type.FocusOut:
                self._set_focused_visual(False)
            elif et == QtCore.QEvent.Type.KeyPress:
                key = event.key()
                if key in (QtCore.Qt.Key.Key_Return, QtCore.Qt.Key.Key_Enter):
                    self._commit_edit()
                    self.edit_val.clearFocus()
                    return True
                if key == QtCore.Qt.Key.Key_Escape:
                    self._refresh_label()
                    self.edit_val.clearFocus()
                    return True
                if key == QtCore.Qt.Key.Key_Up:
                    self._commit_edit()
                    self._nudge(self._step)
                    return True
                if key == QtCore.Qt.Key.Key_Down:
                    self._commit_edit()
                    self._nudge(-self._step)
                    return True
        return super().eventFilter(obj, event)

    def mousePressEvent(self, event: QtGui.QMouseEvent) -> None:
        super().mousePressEvent(event)
        self.edit_val.setFocus(QtCore.Qt.FocusReason.MouseFocusReason)
        self.edit_val.selectAll()

    def _set_focused_visual(self, on: bool) -> None:
        self.setProperty("focused", on)
        self.style().unpolish(self)
        self.style().polish(self)

    def _commit_edit(self) -> None:
        raw = self.edit_val.text().strip()
        for ch in ("秒", "ms", "%", "°", " "):
            raw = raw.replace(ch, "")
        if not raw:
            self._refresh_label()
            return
        try:
            num = float(raw)
        except ValueError:
            self._refresh_label()
            return
        self.setValue(num)

    def set_theme(self, t: ThemeTokens) -> None:
        self._theme = t
        self.setStyleSheet(f"""
            StepperControl {{
                background-color: {t.input_bg};
                border: 1px solid {t.input_border};
                border-radius: 8px;
            }}
            StepperControl:hover, StepperControl[focused="true"] {{
                border-color: {t.accent};
            }}
            QToolButton {{
                background-color: transparent;
                color: {t.text_sub};
                border: none;
                border-radius: 6px;
                font-size: 12pt;
                font-weight: 700;
            }}
            QToolButton:hover {{
                background-color: {t.btn_hover};
                color: {t.accent};
            }}
            QToolButton:pressed {{
                background-color: {t.accent_soft};
            }}
            QLineEdit#StepperEdit {{
                background-color: transparent;
                color: {t.text};
                border: none;
                padding: 0px 2px;
                min-height: 0px;
                font-family: {get_locale_typography().css_mono_family};
                font-size: 10pt;
                font-weight: 600;
                selection-background-color: {t.accent};
                selection-color: #FFFFFF;
            }}
            QLabel#StepperUnit {{
                background-color: transparent;
                color: {t.text_muted};
                font-family: {get_locale_typography().css_ui_family};
                font-size: 9pt;
                font-weight: 500;
                padding-left: 1px;
                padding-right: 2px;
            }}
        """)

    def setRange(self, lo: float, hi: float) -> None:
        self._min = float(lo)
        self._max = float(hi)
        self.setValue(self._val)

    def setSingleStep(self, step: float) -> None:
        self._step = float(step)
        if self._is_float and abs(step - round(step, 1)) > 1e-6:
            self._decimals = 2
        elif self._is_float:
            self._decimals = 1
        self._apply_validator()

    def setSuffix(self, suffix: str) -> None:
        self._suffix = suffix
        unit = suffix.strip()
        if unit:
            self.lbl_unit.setText(unit)
            self.lbl_unit.show()
            self.edit_val.setAlignment(QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter)
            self.edit_val.setFixedWidth(52 if len(unit) <= 2 else 46)
        else:
            self.lbl_unit.hide()
            self.edit_val.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
            self.edit_val.setFixedWidth(64)
        self._refresh_label()

    def value(self):
        return float(self._val) if self._is_float else int(round(self._val))

    def setValue(self, val: float) -> None:
        clamped = max(self._min, min(self._max, float(val)))
        if self._is_float:
            clamped = round(clamped, self._decimals)
        else:
            clamped = float(int(round(clamped)))
        changed = abs(clamped - self._val) > 1e-6
        self._val = clamped
        self._refresh_label()
        if changed:
            self.valueChanged.emit(self.value())

    def _nudge(self, delta: float) -> None:
        self.setValue(self._val + delta)

    def wheelEvent(self, event: QtGui.QWheelEvent) -> None:
        dy = event.angleDelta().y()
        if dy > 0:
            self._nudge(self._step)
        elif dy < 0:
            self._nudge(-self._step)
        event.accept()

    def _refresh_label(self) -> None:
        if self._is_float:
            txt = f"{self._val:.{self._decimals}f}"
        else:
            txt = f"{int(round(self._val))}"
        self.edit_val.setText(txt)


class GlanceRadarWidget(QtWidgets.QWidget):
    """Live minimalist geek IR presence radar — dot smoothly tracks user head & strangers in real time."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setFixedHeight(136)
        self._theme: ThemeTokens = DARK_THEME
        self._color_key = "gray"
        self._phase = 0.0

        # Target & smoothly-interpolated primary head coords: nx, ny in [-1..+1], size in [0.6..1.5]
        self._user_present = False
        self._tx, self._ty, self._ts, self._tyaw = 0.0, 0.15, 1.0, 0.0
        self._x, self._y, self._s, self._yaw = 0.0, 0.15, 1.0, 0.0
        self._alpha = 0.0
        # Strangers: list of (nx, ny, size, is_looking)
        self._strangers: List[Tuple[float, float, float, bool]] = []

        self._anim_timer = QtCore.QTimer(self)
        self._anim_timer.timeout.connect(self._tick)

    def showEvent(self, event: QtGui.QShowEvent) -> None:
        super().showEvent(event)
        if not self._anim_timer.isActive():
            self._anim_timer.start(33)

    def hideEvent(self, event: QtGui.QHideEvent) -> None:
        super().hideEvent(event)
        if self._anim_timer.isActive():
            self._anim_timer.stop()

    def set_theme(self, theme: ThemeTokens) -> None:
        self._theme = theme
        self.update()

    def set_status_color(self, key: str) -> None:
        self._color_key = key

    def update_tracking(
        self,
        color_key: str,
        user_present: bool,
        user_xyr: Optional[Tuple[float, float, float]],
        user_yaw_deg: float,
        strangers_xyr: List[Tuple[float, float, float, bool]],
    ) -> None:
        self._color_key = color_key
        self._user_present = user_present
        if user_present and user_xyr is not None:
            self._tx = max(-0.88, min(0.88, float(user_xyr[0])))
            self._ty = max(-0.78, min(0.78, float(user_xyr[1])))
            self._ts = max(0.65, min(1.45, float(user_xyr[2])))
            self._tyaw = max(-55.0, min(55.0, float(user_yaw_deg)))
        self._strangers = strangers_xyr[:4]

    def _tick(self) -> None:
        self._phase = (self._phase + 0.055) % (math.pi * 2.0)
        # Smooth spring interpolation
        self._x += (self._tx - self._x) * 0.24
        self._y += (self._ty - self._y) * 0.24
        self._s += (self._ts - self._s) * 0.20
        self._yaw += (self._tyaw - self._yaw) * 0.24
        target_a = 1.0 if (self._user_present and self._color_key != "gray") else 0.0
        self._alpha += (target_a - self._alpha) * 0.22
        self.update()

    def paintEvent(self, event: QtGui.QPaintEvent) -> None:
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)
        t = self._theme
        rect = QtCore.QRectF(self.rect()).adjusted(0.75, 0.75, -0.75, -0.75)

        accent_map = {
            "teal": QtGui.QColor("#14B8A6" if t.is_dark else "#0D9488"),
            "red": QtGui.QColor("#F43F5E" if t.is_dark else "#E11D48"),
            "amber": QtGui.QColor("#F59E0B" if t.is_dark else "#D97706"),
            "gray": QtGui.QColor("#64748B" if t.is_dark else "#94A3B8"),
        }
        ac = accent_map.get(self._color_key, accent_map["gray"])

        # Card surface + hairline border
        p.setBrush(QtGui.QColor(t.radar_bg))
        border_c = QtGui.QColor(ac.red(), ac.green(), ac.blue(), 130 if self._color_key == "red" else 70)
        p.setPen(QtGui.QPen(border_c if self._color_key != "gray" else QtGui.QColor(t.radar_border), 1.2))
        p.drawRoundedRect(rect, 10.0, 10.0)

        cx, cy = rect.center().x(), rect.center().y()
        grid_c = QtGui.QColor(t.radar_grid)

        # Minimalist geek crosshairs
        p.setPen(QtGui.QPen(grid_c, 1.0, QtCore.Qt.PenStyle.DashLine))
        p.drawLine(QtCore.QPointF(rect.left() + 14, cy), QtCore.QPointF(rect.right() - 14, cy))
        p.drawLine(QtCore.QPointF(cx, rect.top() + 12), QtCore.QPointF(cx, rect.bottom() - 12))

        # Concentric radar rings
        p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
        for rad in (22.0, 42.0, 60.0):
            p.setPen(QtGui.QPen(grid_c, 1.1))
            p.drawEllipse(QtCore.QPointF(cx, cy), rad, rad)

        # Subtle expanding sonar ring when active
        if self._color_key != "gray":
            prog = (self._phase / (math.pi * 2.0))
            sr = 14.0 + prog * 48.0
            sa = int(95 * (1.0 - prog))
            p.setPen(QtGui.QPen(QtGui.QColor(ac.red(), ac.green(), ac.blue(), sa), 1.4))
            p.drawEllipse(QtCore.QPointF(cx, cy), sr, sr)

        # Live primary user dot (smooth X/Y/distance + translucent FOV vision cone + compass pointer)
        if self._alpha > 0.03:
            ux = cx + self._x * (rect.width() * 0.36)
            uy = cy + self._y * (rect.height() * 0.32)
            dot_r = 8.0 * self._s

            # 1. Soft translucent Field-of-View (FOV) vision cone radiating along head Yaw
            beam_r = dot_r + 44.0
            fov_deg = 58.0
            # Qt pie angles are CCW in degrees from 3 o'clock (90 = straight up toward screen)
            qt_center_deg = 90.0 - self._yaw * 1.15
            beam_rect = QtCore.QRectF(ux - beam_r, uy - beam_r, beam_r * 2.0, beam_r * 2.0)
            beam_grad = QtGui.QRadialGradient(QtCore.QPointF(ux, uy), beam_r)
            beam_grad.setColorAt(0.0, QtGui.QColor(ac.red(), ac.green(), ac.blue(), int(145 * self._alpha)))
            beam_grad.setColorAt(0.52, QtGui.QColor(ac.red(), ac.green(), ac.blue(), int(64 * self._alpha)))
            beam_grad.setColorAt(1.0, QtGui.QColor(ac.red(), ac.green(), ac.blue(), 0))
            p.setPen(QtCore.Qt.PenStyle.NoPen)
            p.setBrush(beam_grad)
            p.drawPie(beam_rect, int(round((qt_center_deg - fov_deg / 2.0) * 16)), int(round(fov_deg * 16)))

            # 2. Soft glow halo around user node
            grad = QtGui.QRadialGradient(QtCore.QPointF(ux, uy), dot_r * 2.3)
            grad.setColorAt(0.0, QtGui.QColor(ac.red(), ac.green(), ac.blue(), int(110 * self._alpha)))
            grad.setColorAt(1.0, QtGui.QColor(ac.red(), ac.green(), ac.blue(), 0))
            p.setBrush(grad)
            p.drawEllipse(QtCore.QPointF(ux, uy), dot_r * 2.3, dot_r * 2.3)

            # 3. Sleek concave-base heading pointer cleanly detached outside the node ring
            p.save()
            p.translate(ux, uy)
            p.rotate(self._yaw * 1.15)
            base_y = -(dot_r + 3.6)
            tip_y = base_y - 6.0
            dart = QtGui.QPainterPath()
            dart.moveTo(0.0, tip_y)
            dart.lineTo(4.2, base_y)
            dart.quadTo(0.0, base_y - 1.8, -4.2, base_y)
            dart.closeSubpath()
            ptr_c = (
                QtGui.QColor(255, 255, 255, int(235 * self._alpha))
                if t.is_dark
                else QtGui.QColor(ac.red(), ac.green(), ac.blue(), int(240 * self._alpha))
            )
            p.setPen(QtCore.Qt.PenStyle.NoPen)
            p.setBrush(ptr_c)
            p.drawPath(dart)
            p.restore()

            # 4. Crisp core node
            p.setBrush(QtGui.QColor(ac.red(), ac.green(), ac.blue(), int(245 * self._alpha)))
            p.setPen(QtGui.QPen(QtGui.QColor(255, 255, 255, int(240 * self._alpha)), 2.0))
            p.drawEllipse(QtCore.QPointF(ux, uy), dot_r, dot_r)

        # Live stranger dots (glowing red/amber)
        for sx, sy, ss, looking in self._strangers:
            px = cx + max(-0.88, min(0.88, sx)) * (rect.width() * 0.38)
            py = cy + max(-0.78, min(0.78, sy)) * (rect.height() * 0.34)
            sc = QtGui.QColor("#F43F5E") if looking else QtGui.QColor("#F59E0B")
            sr = 7.5 * max(0.65, min(1.3, ss))
            p.setPen(QtCore.Qt.PenStyle.NoPen)
            p.setBrush(QtGui.QColor(sc.red(), sc.green(), sc.blue(), 90))
            p.drawEllipse(QtCore.QPointF(px, py), sr * 1.9, sr * 1.9)
            p.setBrush(sc)
            p.setPen(QtGui.QPen(QtGui.QColor("#FFFFFF"), 1.6))
            p.drawEllipse(QtCore.QPointF(px, py), sr, sr)

        # Corner geek telemetry pill
        p.setRenderHint(QtGui.QPainter.RenderHint.TextAntialiasing, True)
        tag_map = {"teal": "TRACKING", "red": "ALERT", "amber": "AWAY", "gray": "PAUSED"}
        tag = tag_map.get(self._color_key, "IDLE")
        tf = make_ui_font(8.0, 700, mono=True)
        p.setFont(tf)
        p.setPen(QtGui.QColor(ac.red(), ac.green(), ac.blue(), 220))
        p.drawText(rect.adjusted(10, 7, -10, -7), QtCore.Qt.AlignmentFlag.AlignTop | QtCore.Qt.AlignmentFlag.AlignLeft, f"● {tag}")
        p.end()


class YawGaugeWidget(QtWidgets.QWidget):
    """Theme-aware minimalist multi-monitor yaw gauge with dual-lit boundary buffers & 0° mark."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setFixedHeight(62)
        self._theme: ThemeTokens = DARK_THEME
        self._yaw = 0.0
        self._center = 0.0
        self._left_th = 16.0
        self._right_th = 16.0
        self._buf_deg = 4.0
        self._away_th = 48.0
        self._present = False

    def set_theme(self, theme: ThemeTokens) -> None:
        self._theme = theme
        self.update()

    def set_values(
        self,
        yaw: float,
        center: float,
        left_th: float,
        right_th: float,
        away_th: float,
        present: bool,
        buf_deg: float = 0.0,
    ) -> None:
        self._yaw = yaw
        self._center = center
        self._left_th = left_th
        self._right_th = right_th
        self._away_th = away_th
        self._present = present
        self._buf_deg = max(0.0, float(buf_deg))
        self.update()

    def paintEvent(self, event: QtGui.QPaintEvent) -> None:
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QtGui.QPainter.RenderHint.TextAntialiasing, True)
        th = self._theme
        w, h = self.width(), self.height()
        bar = QtCore.QRectF(12, 22, max(20, w - 24), 14)

        def x_of(deg: float) -> float:
            clamped = max(-60.0, min(60.0, deg))
            return bar.left() + ((clamped + 60.0) / 120.0) * bar.width()

        p.setPen(QtCore.Qt.PenStyle.NoPen)
        p.setBrush(QtGui.QColor("#1E293B" if th.is_dark else "#E2E8F0"))
        p.drawRoundedRect(bar, 7, 7)

        eff_l = min(self._buf_deg, max(0.0, self._left_th - 1.0))
        eff_r = min(self._buf_deg, max(0.0, self._right_th - 1.0))

        xl_away = x_of(-self._away_th)
        xl_out = x_of(-(self._left_th + eff_l))
        xl_in = x_of(-(self._left_th - eff_l))
        xr_in = x_of(self._right_th - eff_r)
        xr_out = x_of(self._right_th + eff_r)
        xr_away = x_of(self._away_th)

        # Left & right pure screen zones (cool blue)
        p.setBrush(QtGui.QColor("#1E3A5F" if th.is_dark else "#BAE6FD"))
        if xl_out > xl_away:
            p.drawRect(QtCore.QRectF(xl_away, bar.top(), xl_out - xl_away, bar.height()))
        if xr_away > xr_out:
            p.drawRect(QtCore.QRectF(xr_out, bar.top(), xr_away - xr_out, bar.height()))

        # Center pure screen zone (teal-green)
        p.setBrush(QtGui.QColor("#115E59" if th.is_dark else "#99F6E4"))
        if xr_in > xl_in:
            p.drawRect(QtCore.QRectF(xl_in, bar.top(), xr_in - xl_in, bar.height()))

        # Dual-lit boundary buffer bands (bright cyan-teal overlap highlight)
        buf_c = QtGui.QColor("#0E7490" if th.is_dark else "#67E8F9")
        p.setBrush(buf_c)
        if xl_in > xl_out:
            p.drawRect(QtCore.QRectF(xl_out, bar.top(), xl_in - xl_out, bar.height()))
        if xr_out > xr_in:
            p.drawRect(QtCore.QRectF(xr_in, bar.top(), xr_out - xr_in, bar.height()))

        # Subtle 0° calibrated center tick mark
        x0 = x_of(0.0)
        p.setPen(QtGui.QPen(QtGui.QColor(255, 255, 255, 110) if th.is_dark else QtGui.QColor(15, 23, 42, 90), 1.2))
        p.drawLine(QtCore.QPointF(x0, bar.top() - 2), QtCore.QPointF(x0, bar.bottom() + 2))

        p.setPen(QtGui.QColor(th.text_muted))
        p.setFont(make_ui_font(8.5, 500))
        align_c = QtCore.Qt.AlignmentFlag.AlignCenter
        p.drawText(QtCore.QRectF(xl_away, 2, max(36.0, xl_out - xl_away), 16), align_c, tr("左屏"))
        p.drawText(QtCore.QRectF(xl_in, 2, max(44.0, xr_in - xl_in), 16), align_c, tr("中屏"))
        p.drawText(QtCore.QRectF(xr_out, 2, max(36.0, xr_away - xr_out), 16), align_c, tr("右屏"))
        if eff_l > 0.2:
            p.setPen(QtGui.QColor("#22D3EE" if th.is_dark else "#0891B2"))
            p.drawText(QtCore.QRectF((xl_out + xl_in) / 2 - 22, 2, 44, 16), align_c, tr("边缘"))
        if eff_r > 0.2:
            p.setPen(QtGui.QColor("#22D3EE" if th.is_dark else "#0891B2"))
            p.drawText(QtCore.QRectF((xr_in + xr_out) / 2 - 22, 2, 44, 16), align_c, tr("边缘"))

        rel = self._yaw - self._center
        px = x_of(rel)
        p.setBrush(QtGui.QColor(th.accent) if self._present else QtGui.QColor(th.text_muted))
        p.setPen(QtGui.QPen(QtGui.QColor("#FFFFFF"), 2))
        p.drawEllipse(QtCore.QPointF(px, bar.center().y()), 7.5, 7.5)

        zone_tag = ""
        if self._present:
            if abs(rel) > self._away_th:
                zone_tag = tr(" · 离屏")
            elif eff_l > 0 and -(self._left_th + eff_l) <= rel <= -(self._left_th - eff_l):
                zone_tag = tr(" · 左+中边缘缓冲")
            elif eff_r > 0 and (self._right_th - eff_r) <= rel <= (self._right_th + eff_r):
                zone_tag = tr(" · 中+右边缘缓冲")

        p.setPen(QtGui.QColor(th.text_sub))
        p.setFont(make_ui_font(9.0, 400))
        txt = (
            tr(
                "相对偏航：{rel:+.1f}°{zone}（原始 {raw:+.1f}°，基准 {center:+.1f}°）",
                rel=rel,
                zone=zone_tag,
                raw=self._yaw,
                center=self._center,
            )
            if self._present
            else tr("未检测到人脸")
        )
        p.drawText(12, h - 4, txt)
        p.end()


APP_ICON_PATH = APP_DIR / "assets" / "app_icon.ico"


def render_brand_pixmap(size: int, color_key: str = "teal") -> QtGui.QPixmap:
    """Render the crisp OpenGlance radar-beacon brand icon, optical-size adapted for 16px..256px."""
    pix = QtGui.QPixmap(size, size)
    pix.fill(QtCore.Qt.GlobalColor.transparent)
    p = QtGui.QPainter(pix)
    p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)

    s = float(size)
    accent_map = {
        "teal": QtGui.QColor("#14B8A6"),
        "red": QtGui.QColor("#F43F5E"),
        "amber": QtGui.QColor("#F59E0B"),
        "gray": QtGui.QColor("#64748B"),
    }
    ac = accent_map.get(color_key, accent_map["teal"])

    # 1. Dark slate squircle badge with crisp accent rim
    pad = max(0.8, s * 0.045)
    rect = QtCore.QRectF(pad, pad, s - 2 * pad, s - 2 * pad)
    rad = s * 0.24
    bg_grad = QtGui.QLinearGradient(rect.topLeft(), rect.bottomLeft())
    bg_grad.setColorAt(0.0, QtGui.QColor("#132238"))
    bg_grad.setColorAt(1.0, QtGui.QColor("#090F1A"))
    p.setBrush(bg_grad)
    p.setPen(QtGui.QPen(QtGui.QColor(ac.red(), ac.green(), ac.blue(), 210 if size <= 24 else 180), max(1.1, s * 0.04 if size <= 24 else s * 0.032)))
    p.drawRoundedRect(rect, rad, rad)

    # Small optical size (<= 24px: titlebar / tray): crisp simplified radar node + top directional beam, zero muddiness
    if size <= 24:
        cx, cy = s * 0.5, s * 0.55
        beam_r = s * 0.42
        beam_rect = QtCore.QRectF(cx - beam_r, cy - beam_r, beam_r * 2.0, beam_r * 2.0)
        bgrad = QtGui.QRadialGradient(QtCore.QPointF(cx, cy), beam_r)
        bgrad.setColorAt(0.0, QtGui.QColor(ac.red(), ac.green(), ac.blue(), 220))
        bgrad.setColorAt(1.0, QtGui.QColor(ac.red(), ac.green(), ac.blue(), 0))
        p.setPen(QtCore.Qt.PenStyle.NoPen)
        p.setBrush(bgrad)
        p.drawPie(beam_rect, int(round((90.0 - 32.0) * 16)), int(round(64.0 * 16)))

        dot_r = s * 0.19
        p.setBrush(ac)
        p.setPen(QtGui.QPen(QtGui.QColor("#FFFFFF"), max(1.3, s * 0.08)))
        p.drawEllipse(QtCore.QPointF(cx, cy), dot_r, dot_r)
        p.end()
        return pix

    cx, cy = s * 0.5, s * 0.56

    # 2. Concentric subtle radar arcs
    p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
    for frac, alpha in ((0.35, 95), (0.23, 130)):
        r = s * frac
        p.setPen(QtGui.QPen(QtGui.QColor(ac.red(), ac.green(), ac.blue(), alpha), max(1.1, s * 0.025)))
        p.drawEllipse(QtCore.QPointF(cx, cy), r, r)

    # 3. Soft translucent upward 62-degree FOV vision beam
    beam_r = s * 0.44
    beam_rect = QtCore.QRectF(cx - beam_r, cy - beam_r, beam_r * 2.0, beam_r * 2.0)
    bgrad = QtGui.QRadialGradient(QtCore.QPointF(cx, cy), beam_r)
    bgrad.setColorAt(0.0, QtGui.QColor(ac.red(), ac.green(), ac.blue(), 205))
    bgrad.setColorAt(0.55, QtGui.QColor(ac.red(), ac.green(), ac.blue(), 95))
    bgrad.setColorAt(1.0, QtGui.QColor(ac.red(), ac.green(), ac.blue(), 0))
    p.setPen(QtCore.Qt.PenStyle.NoPen)
    p.setBrush(bgrad)
    p.drawPie(beam_rect, int(round((90.0 - 31.0) * 16)), int(round(62.0 * 16)))

    # 4. Crisp white concave-base compass dart pointing upward
    dot_r = s * 0.145
    base_y = cy - dot_r - s * 0.055
    tip_y = base_y - s * 0.115
    hw = s * 0.085
    dart = QtGui.QPainterPath()
    dart.moveTo(cx, tip_y)
    dart.lineTo(cx + hw, base_y)
    dart.quadTo(cx, base_y - s * 0.032, cx - hw, base_y)
    dart.closeSubpath()
    p.setBrush(QtGui.QColor("#FFFFFF"))
    p.drawPath(dart)

    # 5. Luminous core node with crisp white ring
    p.setBrush(ac)
    p.setPen(QtGui.QPen(QtGui.QColor("#FFFFFF"), max(1.5, s * 0.048)))
    p.drawEllipse(QtCore.QPointF(cx, cy), dot_r, dot_r)
    p.end()
    return pix


def build_brand_icon(color_key: str = "teal") -> QtGui.QIcon:
    """Multi-resolution QIcon for window titlebar, taskbar, Alt-Tab, and tray."""
    icon = QtGui.QIcon()
    for sz in (16, 20, 24, 32, 48, 64, 128, 256):
        icon.addPixmap(render_brand_pixmap(sz, color_key))
    return icon


def ensure_app_ico(force: bool = False) -> Path:
    """Generate multi-size Windows .ico file under assets/app_icon.ico for native taskbar icon."""
    APP_ICON_PATH.parent.mkdir(parents=True, exist_ok=True)
    if APP_ICON_PATH.is_file() and not force:
        return APP_ICON_PATH
    try:
        from PIL import Image

        sizes = [16, 24, 32, 48, 64, 128, 256]
        imgs = []
        for sz in sizes:
            qimg = render_brand_pixmap(sz, "teal").toImage().convertToFormat(QtGui.QImage.Format.Format_RGBA8888)
            raw = bytes(qimg.constBits())
            imgs.append(Image.frombytes("RGBA", (sz, sz), raw))
        imgs[-1].save(
            str(APP_ICON_PATH),
            format="ICO",
            sizes=[(s, s) for s in sizes],
            append_images=imgs[:-1],
        )
    except Exception:
        pass
    return APP_ICON_PATH


def apply_win32_taskbar_icon(hwnd: int, ico_path: Optional[Path] = None) -> None:
    """Explicitly bind native ICON_BIG and ICON_SMALL HICON handles so Windows taskbar never falls back to Python."""
    path = ico_path or ensure_app_ico()
    if not path.is_file():
        return
    try:
        user32 = ctypes.windll.user32
        IMAGE_ICON = 1
        LR_LOADFROMFILE = 0x0010
        WM_SETICON = 0x0080
        ICON_SMALL = 0
        ICON_BIG = 1
        h_small = user32.LoadImageW(None, str(path), IMAGE_ICON, 16, 16, LR_LOADFROMFILE)
        h_big = user32.LoadImageW(None, str(path), IMAGE_ICON, 48, 48, LR_LOADFROMFILE)
        if h_small:
            user32.SendMessageW(ctypes.c_void_p(hwnd), WM_SETICON, ICON_SMALL, ctypes.c_void_p(h_small))
        if h_big:
            user32.SendMessageW(ctypes.c_void_p(hwnd), WM_SETICON, ICON_BIG, ctypes.c_void_p(h_big))
    except Exception:
        pass
