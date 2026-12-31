from __future__ import annotations

import ctypes
import math
from ctypes import wintypes
from datetime import datetime
from typing import Dict, List, Optional, Tuple

from PySide6 import QtCore, QtGui, QtWidgets

from .config import AppConfig
from .i18n import t, ui_font_family
from .privacy_engine import MonitorInfo, MonitorOverlayCommand, PrivacyTickState
from .theme import resolve_theme


# Win32 constants for click-through topmost overlays & DWM Acrylic Blur
GWL_EXSTYLE = -20
WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000
WS_EX_TOPMOST = 0x00000008

WCA_ACCENT_POLICY = 19
ACCENT_DISABLED = 0
ACCENT_ENABLE_ACRYLICBLURBEHIND = 4


class ACCENT_POLICY(ctypes.Structure):
    _fields_ = [
        ("AccentState", ctypes.c_int),
        ("AccentFlags", ctypes.c_int),
        ("GradientColor", ctypes.c_uint32),
        ("AnimationId", ctypes.c_int),
    ]


class WINDOWCOMPOSITIONATTRIBDATA(ctypes.Structure):
    _fields_ = [
        ("Attribute", ctypes.c_int),
        ("Data", ctypes.c_void_p),
        ("SizeOfData", ctypes.c_size_t),
    ]


_user32 = ctypes.windll.user32
_SetWindowCompositionAttribute = getattr(_user32, "SetWindowCompositionAttribute", None)


def apply_click_through(hwnd: int) -> None:
    try:
        ex = _user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        ex |= WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE | WS_EX_TOPMOST
        _user32.SetWindowLongW(hwnd, GWL_EXSTYLE, ex)
    except Exception:
        pass


def set_acrylic_blur(hwnd: int, enable: bool, abgr_color: int = 0xA01C1E24) -> bool:
    if _SetWindowCompositionAttribute is None:
        return False
    try:
        policy = ACCENT_POLICY()
        if enable:
            policy.AccentState = ACCENT_ENABLE_ACRYLICBLURBEHIND
            policy.AccentFlags = 2
            policy.GradientColor = ctypes.c_uint32(abgr_color).value
        else:
            policy.AccentState = ACCENT_DISABLED
            policy.AccentFlags = 0
            policy.GradientColor = 0
        data = WINDOWCOMPOSITIONATTRIBDATA()
        data.Attribute = WCA_ACCENT_POLICY
        data.Data = ctypes.cast(ctypes.byref(policy), ctypes.c_void_p)
        data.SizeOfData = ctypes.sizeof(policy)
        return bool(_SetWindowCompositionAttribute(wintypes.HWND(hwnd), ctypes.byref(data)))
    except Exception:
        return False


def match_qscreen_for_monitor(monitor: MonitorInfo) -> Optional[QtGui.QScreen]:
    """Match a Win32 MonitorInfo to its exact Qt QScreen (handles mixed-DPI 4K + 1080p perfectly)."""
    screens = QtGui.QGuiApplication.screens()
    if not screens:
        return None
    ml, mt, mr, mb = monitor.rect
    mw, mh = mr - ml, mb - mt
    best = None
    best_dist = 1e18
    for sc in screens:
        g = sc.geometry()
        dpr = max(1.0, float(sc.devicePixelRatio()))
        pw = int(round(g.width() * dpr))
        ph = int(round(g.height() * dpr))
        # Qt6 on Windows uses physical top-left origin for QScreen.geometry().topLeft()
        dist = abs(g.x() - ml) + abs(g.y() - mt) + abs(pw - mw) + abs(ph - mh)
        if dist < best_dist:
            best_dist = dist
            best = sc
    return best


class MonitorEffectOverlay(QtWidgets.QWidget):
    """Per-monitor full-screen click-through Blur (DWM Acrylic) or Dim overlay (mixed-DPI exact)."""

    def __init__(self, monitor: MonitorInfo, qscreen: Optional[QtGui.QScreen]) -> None:
        super().__init__(None)
        self.monitor = monitor
        self.qscreen = qscreen
        self._mode = "none"
        self._intensity = "medium"
        self._dim_percent = 0
        self._reason = ""

        self.setWindowFlags(
            QtCore.Qt.WindowType.FramelessWindowHint
            | QtCore.Qt.WindowType.WindowStaysOnTopHint
            | QtCore.Qt.WindowType.Tool
            | QtCore.Qt.WindowType.WindowDoesNotAcceptFocus
            | QtCore.Qt.WindowType.WindowTransparentForInput
        )
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self._sync_screen_geometry()

    def _sync_screen_geometry(self) -> None:
        sc = self.qscreen or match_qscreen_for_monitor(self.monitor)
        self.qscreen = sc
        if sc is not None:
            self.setScreen(sc)
            self.setGeometry(sc.geometry())
        else:
            l, top, r, b = self.monitor.rect
            self.setGeometry(l, top, max(1, r - l), max(1, b - top))

    def apply_command(self, cmd: MonitorOverlayCommand) -> None:
        if cmd.mode == "none":
            if self.isVisible():
                set_acrylic_blur(int(self.winId()), False)
                self.hide()
            self._mode = "none"
            return

        changed = (
            cmd.mode != self._mode
            or cmd.intensity != self._intensity
            or cmd.dim_percent != self._dim_percent
            or cmd.reason != self._reason
            or not self.isVisible()
        )
        self._mode = cmd.mode
        self._intensity = cmd.intensity
        self._dim_percent = cmd.dim_percent
        self._reason = cmd.reason

        if not changed:
            return

        self._sync_screen_geometry()
        if not self.isVisible():
            self.show()
            # Re-apply geometry after show so Qt resizes the backing store to exact full-screen on 175% 4K
            self._sync_screen_geometry()
        hwnd = int(self.winId())
        apply_click_through(hwnd)

        if cmd.mode == "blur":
            alpha_map = {"light": 0x66, "medium": 0xA8, "heavy": 0xDE}
            a = alpha_map.get(cmd.intensity, 0xA8)
            abgr = (a << 24) | 0x221B18
            ok = set_acrylic_blur(hwnd, True, abgr)
            if not ok:
                self._dim_percent = {"light": 65, "medium": 82, "heavy": 94}.get(cmd.intensity, 82)
        else:
            set_acrylic_blur(hwnd, False)
        self.update()

    def paintEvent(self, event: QtGui.QPaintEvent) -> None:
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)
        if self._mode == "dim":
            alpha = max(10, min(240, int(round(255 * (self._dim_percent / 100.0)))))
            p.fillRect(self.rect(), QtGui.QColor(6, 9, 14, alpha))
        elif self._mode == "blur":
            alpha_tint = {"light": 30, "medium": 65, "heavy": 115}.get(self._intensity, 65)
            p.fillRect(self.rect(), QtGui.QColor(14, 18, 26, alpha_tint))
            if self._reason in ("Screen Shield", "Privacy Guard"):
                p.setPen(QtGui.QColor(255, 255, 255, 205))
                f = QtGui.QFont(ui_font_family(), 16, QtGui.QFont.Weight.DemiBold)
                p.setFont(f)
                p.drawText(
                    self.rect(),
                    QtCore.Qt.AlignmentFlag.AlignCenter,
                    t("屏幕保护已开启\n按 Ctrl+Alt+B 可临时恢复"),
                )
        p.end()


class WatermarkOverlay(QtWidgets.QWidget):
    """Per-monitor full-screen click-through rotated privacy watermark overlay (mixed-DPI exact)."""

    def __init__(self, monitor: MonitorInfo, qscreen: Optional[QtGui.QScreen]) -> None:
        super().__init__(None)
        self.monitor = monitor
        self.qscreen = qscreen
        self._text = ""
        self._angle = -25
        self._font_size = 24
        self._opacity = 18

        self.setWindowFlags(
            QtCore.Qt.WindowType.FramelessWindowHint
            | QtCore.Qt.WindowType.WindowStaysOnTopHint
            | QtCore.Qt.WindowType.Tool
            | QtCore.Qt.WindowType.WindowDoesNotAcceptFocus
            | QtCore.Qt.WindowType.WindowTransparentForInput
        )
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_ShowWithoutActivating, True)

    def _sync_screen_geometry(self) -> None:
        sc = self.qscreen or match_qscreen_for_monitor(self.monitor)
        self.qscreen = sc
        if sc is not None:
            self.setScreen(sc)
            self.setGeometry(sc.geometry())

    def update_watermark(self, active: bool, cfg: AppConfig) -> None:
        if not active:
            if self.isVisible():
                self.hide()
            return
        now_s = datetime.now().strftime("%Y-%m-%d %H:%M")
        rendered = cfg.watermark.text.replace("{time}", now_s).replace("{user}", "Owner")
        changed = (
            rendered != self._text
            or cfg.watermark.angle_deg != self._angle
            or cfg.watermark.font_size != self._font_size
            or cfg.watermark.opacity_percent != self._opacity
            or not self.isVisible()
        )
        self._text = rendered
        self._angle = int(cfg.watermark.angle_deg)
        self._font_size = max(10, min(64, int(cfg.watermark.font_size)))
        self._opacity = max(3, min(60, int(cfg.watermark.opacity_percent)))

        if not self.isVisible():
            self._sync_screen_geometry()
            self.show()
            self._sync_screen_geometry()
            apply_click_through(int(self.winId()))
        if changed:
            self.update()

    def paintEvent(self, event: QtGui.QPaintEvent) -> None:
        if not self._text:
            return
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QtGui.QPainter.RenderHint.TextAntialiasing, True)
        alpha = int(round(255 * (self._opacity / 100.0)))
        p.setPen(QtGui.QColor(220, 230, 240, alpha))
        font = QtGui.QFont(ui_font_family(), self._font_size, QtGui.QFont.Weight.DemiBold)
        p.setFont(font)

        fm = QtGui.QFontMetrics(font)
        tw = max(220, fm.horizontalAdvance(self._text) + 120)
        th = max(110, fm.height() + 90)
        w, h = self.width(), self.height()
        diag = int((w * w + h * h) ** 0.5)

        p.translate(w / 2.0, h / 2.0)
        p.rotate(self._angle)
        for y in range(-diag // 2, diag // 2 + th, th):
            offset = (tw // 2) if ((y // th) % 2) else 0
            for x in range(-diag // 2 - offset, diag // 2 + tw, tw):
                p.drawText(x, y, self._text)
        p.end()


class PrivacyAlertOverlay(QtWidgets.QWidget):
    """Glance-style understated corner gaze indicator: clean eye + directional chevron in matching screen corner."""

    def __init__(self, primary_monitor: MonitorInfo, primary_screen: Optional[QtGui.QScreen]) -> None:
        super().__init__(None)
        self.primary_monitor = primary_monitor
        self.primary_screen = primary_screen
        self._direction = "正后方"
        self._is_dark = True
        self._last_anchor = ""

        self.setWindowFlags(
            QtCore.Qt.WindowType.FramelessWindowHint
            | QtCore.Qt.WindowType.WindowStaysOnTopHint
            | QtCore.Qt.WindowType.Tool
            | QtCore.Qt.WindowType.WindowDoesNotAcceptFocus
            | QtCore.Qt.WindowType.WindowTransparentForInput
        )
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_ShowWithoutActivating, True)

    def _anchor_key(self) -> str:
        d = self._direction or ""
        dl = d.lower()
        has_l = ("左" in d) or ("left" in dl)
        has_r = ("右" in d) or ("right" in dl)
        if has_l and not has_r:
            return "left"
        if has_r and not has_l:
            return "right"
        if has_l and has_r:
            return "both"
        return "top"

    def _size_for_anchor(self, anchor: str) -> Tuple[int, int]:
        # Unified crisp circular compass-eye badge with outward directional pointer room
        return (68, 68)

    def _position_on_primary(self) -> None:
        sc = self.primary_screen or match_qscreen_for_monitor(self.primary_monitor)
        anchor = self._anchor_key()
        bw, bh = self._size_for_anchor(anchor)
        if sc is not None:
            self.setScreen(sc)
            g = sc.geometry()
            if anchor == "left":
                x = g.x() + 18
                y = g.y() + 46
            elif anchor == "right":
                x = g.x() + g.width() - bw - 18
                y = g.y() + 46
            else:
                x = g.x() + (g.width() - bw) // 2
                y = g.y() + 14
            self.setGeometry(x, y, bw, bh)
        else:
            self.resize(bw, bh)
        self._last_anchor = anchor

    def update_state(self, state: PrivacyTickState, cfg: AppConfig) -> None:
        show = state.gaze_icon_active and cfg.privacy_alert.show_floating_badge
        if not show:
            if self.isVisible():
                self.hide()
            return

        self._direction = state.gaze_icon_direction or state.stranger_direction or "正后方"
        self._is_dark = resolve_theme(cfg.theme).is_dark
        anchor = self._anchor_key()

        if not self.isVisible():
            self._position_on_primary()
            self.show()
            self._position_on_primary()
            apply_click_through(int(self.winId()))
        elif anchor != self._last_anchor:
            self._position_on_primary()
        self.update()

    def paintEvent(self, event: QtGui.QPaintEvent) -> None:
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)
        cx, cy = self.width() * 0.5, self.height() * 0.5
        badge_r = 21.5
        badge_rect = QtCore.QRectF(cx - badge_r, cy - badge_r, badge_r * 2.0, badge_r * 2.0)
        anchor = self._anchor_key()

        # Calm, official frosted glass circular badge (matches radar HUD & Glance minimalism)
        if self._is_dark:
            bg = QtGui.QColor(15, 23, 42, 228)
            base_rim = QtGui.QColor(148, 163, 184, 72)
            eye_stroke = QtGui.QColor(241, 245, 249, 240)
            accent = QtGui.QColor(45, 212, 191, 245)
            pupil_core = QtGui.QColor(20, 184, 166, 255)
            glow_c = QtGui.QColor(20, 184, 166, 68)
        else:
            bg = QtGui.QColor(248, 250, 252, 242)
            base_rim = QtGui.QColor(100, 116, 139, 75)
            eye_stroke = QtGui.QColor(15, 23, 42, 230)
            accent = QtGui.QColor(13, 148, 136, 240)
            pupil_core = QtGui.QColor(15, 118, 110, 255)
            glow_c = QtGui.QColor(13, 148, 136, 44)

        # Direction angles: Qt arc degrees (CCW from 3 o'clock) & painter rotation degrees (CW from 12 o'clock)
        dir_specs = {
            "left": [(180.0, -90.0)],
            "right": [(0.0, 90.0)],
            "top": [(90.0, 0.0)],
            "both": [(180.0, -90.0), (0.0, 90.0)],
        }.get(anchor, [(90.0, 0.0)])

        # 1. Frosted circular surface + soft directional edge aura
        clip = QtGui.QPainterPath()
        clip.addEllipse(badge_rect)
        p.setPen(QtCore.Qt.PenStyle.NoPen)
        p.setBrush(bg)
        p.drawPath(clip)

        p.save()
        p.setClipPath(clip)
        for arc_deg, _rot_deg in dir_specs:
            rad = math.radians(arc_deg)
            gx = cx + math.cos(rad) * (badge_r * 0.85)
            gy = cy - math.sin(rad) * (badge_r * 0.85)
            grad = QtGui.QRadialGradient(QtCore.QPointF(gx, gy), badge_r * 1.45)
            grad.setColorAt(0.0, glow_c)
            grad.setColorAt(1.0, QtGui.QColor(glow_c.red(), glow_c.green(), glow_c.blue(), 0))
            p.setBrush(grad)
            p.drawEllipse(badge_rect)
        p.restore()

        # 2. Subtle neutral hairline rim + luminous directional accent arc(s)
        p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
        p.setPen(QtGui.QPen(base_rim, 1.2))
        p.drawEllipse(badge_rect)

        arc_pen = QtGui.QPen(accent, 2.4)
        arc_pen.setCapStyle(QtCore.Qt.PenCapStyle.RoundCap)
        p.setPen(arc_pen)
        sweep = 64.0
        for arc_deg, _rot_deg in dir_specs:
            p.drawArc(badge_rect, int(round((arc_deg - sweep / 2.0) * 16)), int(round(sweep * 16)))

        # 3. Sleek outward directional pointer dart(s) cleanly outside the luminous arc
        p.setPen(QtCore.Qt.PenStyle.NoPen)
        p.setBrush(accent)
        for _arc_deg, rot_deg in dir_specs:
            p.save()
            p.translate(cx, cy)
            p.rotate(rot_deg)
            base_y = -(badge_r + 3.6)
            tip_y = base_y - 5.2
            dart = QtGui.QPainterPath()
            dart.moveTo(0.0, tip_y)
            dart.lineTo(3.9, base_y)
            dart.quadTo(0.0, base_y - 1.5, -3.9, base_y)
            dart.closeSubpath()
            p.drawPath(dart)
            p.restore()

        # 4. Perfectly symmetrical SF-Symbols / Lucide cubic-Bezier eye (centered, zero clipping!)
        ew = 12.6
        eh = 9.6  # cubic peak = 0.75 * 9.6 = 7.2px half-height
        eye = QtGui.QPainterPath()
        eye.moveTo(cx - ew, cy)
        eye.cubicTo(cx - 7.6, cy - eh, cx + 7.6, cy - eh, cx + ew, cy)
        eye.cubicTo(cx + 7.6, cy + eh, cx - 7.6, cy + eh, cx - ew, cy)
        eye.closeSubpath()

        eye_pen = QtGui.QPen(
            eye_stroke,
            1.85,
            QtCore.Qt.PenStyle.SolidLine,
            QtCore.Qt.PenCapStyle.RoundCap,
            QtCore.Qt.PenJoinStyle.RoundJoin,
        )
        p.setPen(eye_pen)
        p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
        p.drawPath(eye)

        # Clean centered iris + pupil with comfortable breathing margin inside both eyelids
        p.setPen(QtGui.QPen(accent, 1.6))
        p.setBrush(QtGui.QColor(accent.red(), accent.green(), accent.blue(), 60))
        p.drawEllipse(QtCore.QPointF(cx, cy), 4.0, 4.0)
        p.setPen(QtCore.Qt.PenStyle.NoPen)
        p.setBrush(pupil_core)
        p.drawEllipse(QtCore.QPointF(cx, cy), 1.9, 1.9)
        p.setBrush(QtGui.QColor(255, 255, 255, 230))
        p.drawEllipse(QtCore.QPointF(cx - 1.0, cy - 1.0), 0.8, 0.8)
        p.end()


class PresenceWarningOverlay(QtWidgets.QWidget):
    """Floating countdown banner right before auto-lock / screen-off (DPI-scaled natively)."""

    def __init__(self, primary_monitor: MonitorInfo, primary_screen: Optional[QtGui.QScreen]) -> None:
        super().__init__(None)
        self.primary_monitor = primary_monitor
        self.primary_screen = primary_screen
        self._countdown = 0.0
        self._action_label = "锁屏"

        self.setWindowFlags(
            QtCore.Qt.WindowType.FramelessWindowHint
            | QtCore.Qt.WindowType.WindowStaysOnTopHint
            | QtCore.Qt.WindowType.Tool
            | QtCore.Qt.WindowType.WindowDoesNotAcceptFocus
            | QtCore.Qt.WindowType.WindowTransparentForInput
        )
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_ShowWithoutActivating, True)

    def _position_on_primary(self) -> None:
        sc = self.primary_screen or match_qscreen_for_monitor(self.primary_monitor)
        bw, bh = 390, 58
        if sc is not None:
            self.setScreen(sc)
            g = sc.geometry()
            self.setGeometry(g.x() + (g.width() - bw) // 2, g.y() + g.height() - 108, bw, bh)
        else:
            self.resize(bw, bh)

    def update_state(self, state: PrivacyTickState, cfg: AppConfig) -> None:
        show = state.presence_warning_active and cfg.presence.show_warning_banner
        if not show:
            if self.isVisible():
                self.hide()
            return
        action_map = {
            "lock": t("自动锁定屏幕"),
            "screen_off": t("自动关闭显示器"),
            "dim": t("自动调暗屏幕"),
        }
        self._countdown = state.presence_countdown_sec
        self._action_label = action_map.get(cfg.presence.action, t("自动锁定屏幕"))

        if not self.isVisible():
            self._position_on_primary()
            self.show()
            self._position_on_primary()
            apply_click_through(int(self.winId()))
        self.update()

    def paintEvent(self, event: QtGui.QPaintEvent) -> None:
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QtGui.QPainter.RenderHint.TextAntialiasing, True)
        rect = self.rect().adjusted(4, 4, -4, -4)
        p.setBrush(QtGui.QColor(15, 22, 34, 232))
        p.setPen(QtGui.QPen(QtGui.QColor(20, 184, 166, 220), 1.4))
        p.drawRoundedRect(rect, 12, 12)
        p.setPen(QtGui.QColor(241, 245, 249))
        p.setFont(QtGui.QFont(ui_font_family(), 10, QtGui.QFont.Weight.DemiBold))
        p.drawText(
            rect,
            QtCore.Qt.AlignmentFlag.AlignCenter,
            t("未检测到用户 · {sec:.1f} 秒后{action}", sec=self._countdown, action=self._action_label),
        )
        p.end()


class OverlayManager:
    """Manages all multi-monitor Blur/Dim/Alert/Presence/Watermark overlays across mixed-DPI displays."""

    def __init__(self, monitors: List[MonitorInfo]) -> None:
        self.monitors = monitors
        self._effects: Dict[int, MonitorEffectOverlay] = {}
        self._watermarks: Dict[int, WatermarkOverlay] = {}

        primary = next((m for m in monitors if m.is_primary), monitors[0])
        primary_sc = match_qscreen_for_monitor(primary)
        self._alert = PrivacyAlertOverlay(primary, primary_sc)
        self._presence_warn = PresenceWarningOverlay(primary, primary_sc)

        for m in monitors:
            sc = match_qscreen_for_monitor(m)
            self._effects[m.index] = MonitorEffectOverlay(m, sc)
            self._watermarks[m.index] = WatermarkOverlay(m, sc)

    def apply(self, state: PrivacyTickState, cfg: AppConfig) -> None:
        for m in self.monitors:
            cmd = state.monitor_commands.get(m.index, MonitorOverlayCommand())
            if m.index in self._effects:
                self._effects[m.index].apply_command(cmd)
            if m.index in self._watermarks:
                self._watermarks[m.index].update_watermark(state.watermark_active, cfg)

        self._alert.update_state(state, cfg)
        self._presence_warn.update_state(state, cfg)

    def hide_all(self) -> None:
        for ov in self._effects.values():
            ov.apply_command(MonitorOverlayCommand(mode="none"))
        for wm in self._watermarks.values():
            wm.hide()
        self._alert.hide()
        self._presence_warn.hide()

    def close_all(self) -> None:
        self.hide_all()
        for ov in self._effects.values():
            ov.close()
        for wm in self._watermarks.values():
            wm.close()
        self._alert.close()
        self._presence_warn.close()
