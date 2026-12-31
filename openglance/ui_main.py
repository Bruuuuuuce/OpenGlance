from __future__ import annotations

import ctypes
import ctypes.wintypes
import math
import os
import subprocess
import threading
import time
from typing import Dict, List, Optional, Tuple

import cv2
from PySide6 import QtCore, QtGui, QtWidgets

from . import __app_name__, __version__
from .camera_bridge import CameraDevice, IrCameraBridge, IrFrame, capture_local_rgb_photos, enumerate_cameras
from .config import (
    CAPTURES_DIR,
    DATA_DIR,
    EVENTS_PATH,
    AppConfig,
    load_config,
    save_config,
)
from .fonts import make_ui_font
from .i18n import (
    available_locales,
    get_effective_language,
    set_language,
    t,
)
from .startup import (
    is_autostart_enabled,
    open_camera_privacy_settings,
    open_folder,
    set_autostart,
)
from .hello_watcher import WindowsHelloWatcher
from .notifier import (
    CaptureNotifier,
    append_event,
    load_recent_events,
    run_adb_photo_capture,
    send_feishu_unified,
    send_generic_webhook,
)
from .overlays import OverlayManager
from .pad_battery import PadBatteryMonitor, PadBatteryStatus
from .privacy_engine import (
    MonitorInfo,
    MonitorOverlayCommand,
    PrivacyEngine,
    PrivacyTickState,
    enumerate_monitors,
    execute_presence_action,
    is_workstation_locked,
)
from .theme import (
    GlanceRadarWidget,
    ModernComboBox,
    StepperControl,
    ThemeTokens,
    ToggleSwitch,
    YawGaugeWidget,
    apply_win32_taskbar_icon,
    build_brand_icon,
    build_palette,
    build_stylesheet,
    ensure_app_ico,
    resolve_theme,
    set_window_titlebar_dark,
)
from .vision_engine import VisionEngine, VisionResult, render_annotated_preview


WM_HOTKEY = 0x0312
WM_WTSSESSION_CHANGE = 0x02B1
WM_POWERBROADCAST = 0x0218
WTS_CONSOLE_CONNECT = 0x1
WTS_CONSOLE_DISCONNECT = 0x2
WTS_REMOTE_CONNECT = 0x3
WTS_REMOTE_DISCONNECT = 0x4
WTS_SESSION_LOCK = 0x7
WTS_SESSION_UNLOCK = 0x8
PBT_APMSUSPEND = 0x0004
PBT_APMRESUMESUSPEND = 0x0007
PBT_APMRESUMEAUTOMATIC = 0x0012
NOTIFY_FOR_THIS_SESSION = 0
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
HOTKEY_UNBLUR_ID = 1001
HOTKEY_PAUSE_ID = 1002


class WindowsEventFilter(QtCore.QAbstractNativeEventFilter):
    def __init__(self, on_unblur, on_pause, on_lock, on_unlock) -> None:
        super().__init__()
        self._on_unblur = on_unblur
        self._on_pause = on_pause
        self._on_lock = on_lock
        self._on_unlock = on_unlock

    def nativeEventFilter(self, event_type, message):
        if event_type in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
            try:
                msg = ctypes.wintypes.MSG.from_address(int(message))
                if msg.message == WM_HOTKEY:
                    if msg.wParam == HOTKEY_UNBLUR_ID:
                        self._on_unblur()
                        return True, 0
                    elif msg.wParam == HOTKEY_PAUSE_ID:
                        self._on_pause()
                        return True, 0
                elif msg.message == WM_WTSSESSION_CHANGE:
                    ev = int(msg.wParam)
                    if ev in (WTS_SESSION_LOCK, WTS_CONSOLE_DISCONNECT, WTS_REMOTE_DISCONNECT):
                        self._on_lock("WTS_LOCK")
                    elif ev in (WTS_SESSION_UNLOCK, WTS_CONSOLE_CONNECT, WTS_REMOTE_CONNECT):
                        self._on_unlock("WTS_UNLOCK")
                elif msg.message == WM_POWERBROADCAST:
                    ev = int(msg.wParam)
                    if ev == PBT_APMSUSPEND:
                        self._on_lock("POWER_SUSPEND")
                    elif ev in (PBT_APMRESUMESUSPEND, PBT_APMRESUMEAUTOMATIC):
                        self._on_unlock("POWER_RESUME")
            except Exception:
                pass
        return False, 0


def make_tray_icon(color_key: str) -> QtGui.QIcon:
    return build_brand_icon(color_key)


def create_card(
    title: str,
    subtitle: str,
    toggle: Optional[ToggleSwitch] = None,
    collapsible: bool = False,
) -> tuple[QtWidgets.QFrame, QtWidgets.QVBoxLayout]:
    card = QtWidgets.QFrame()
    card.setObjectName("Card")
    outer = QtWidgets.QVBoxLayout(card)
    outer.setContentsMargins(20, 16, 20, 16)
    outer.setSpacing(12)

    hdr = QtWidgets.QHBoxLayout()
    vbox = QtWidgets.QVBoxLayout()
    vbox.setSpacing(3)
    lbl_t = QtWidgets.QLabel(title)
    lbl_t.setObjectName("CardTitle")
    lbl_s = QtWidgets.QLabel(subtitle)
    lbl_s.setObjectName("CardSub")
    lbl_s.setWordWrap(True)
    vbox.addWidget(lbl_t)
    vbox.addWidget(lbl_s)
    hdr.addLayout(vbox, 1)
    if toggle is not None:
        hdr.addWidget(toggle, 0, QtCore.Qt.AlignmentFlag.AlignTop)
    outer.addLayout(hdr)

    if collapsible and toggle is not None:
        body = QtWidgets.QWidget()
        body.setObjectName("RowWrap")
        lay = QtWidgets.QVBoxLayout(body)
        lay.setContentsMargins(0, 2, 0, 0)
        lay.setSpacing(10)
        outer.addWidget(body)
        card._body_widget = body  # type: ignore[attr-defined]
        toggle.toggled.connect(body.setVisible)
        return card, lay

    return card, outer


def make_section_header(title: str) -> QtWidgets.QWidget:
    w = QtWidgets.QWidget()
    w.setObjectName("RowWrap")
    v = QtWidgets.QVBoxLayout(w)
    v.setContentsMargins(0, 4, 0, 0)
    v.setSpacing(6)
    line = QtWidgets.QFrame()
    line.setObjectName("SectionLine")
    lbl = QtWidgets.QLabel(title)
    lbl.setObjectName("SectionTag")
    v.addWidget(line)
    v.addWidget(lbl)
    return w


def make_sub_panel() -> tuple[QtWidgets.QFrame, QtWidgets.QVBoxLayout]:
    box = QtWidgets.QFrame()
    box.setObjectName("SubPanel")
    lay = QtWidgets.QVBoxLayout(box)
    lay.setContentsMargins(14, 10, 14, 10)
    lay.setSpacing(9)
    return box, lay


def row_widget(label: str, widget: QtWidgets.QWidget, hint: str = "") -> QtWidgets.QWidget:
    w = QtWidgets.QWidget()
    w.setObjectName("RowWrap")
    h = QtWidgets.QHBoxLayout(w)
    h.setContentsMargins(0, 2, 0, 2)
    h.setSpacing(8)
    lbl = QtWidgets.QLabel(label)
    lbl.setObjectName("FieldLabel")
    h.addWidget(lbl)
    if hint:
        hl = QtWidgets.QLabel(hint)
        hl.setObjectName("FieldHint")
        h.addWidget(hl)
    h.addStretch(1)
    h.addWidget(widget)
    return w


class MainWindow(QtWidgets.QMainWindow):
    sig_vision_update = QtCore.Signal(object, object)  # (IrFrame, VisionResult)
    sig_camera_status = QtCore.Signal(str, bool)
    sig_event_added = QtCore.Signal(dict)
    sig_toast = QtCore.Signal(str, str)
    sig_async_msg = QtCore.Signal(str, str)
    sig_pad_battery = QtCore.Signal(object)  # PadBatteryStatus

    def __init__(self) -> None:
        super().__init__()
        self.cfg: AppConfig = load_config()
        set_language(self.cfg.language)
        base_font = make_ui_font(10.0, 400)
        app = QtWidgets.QApplication.instance()
        if app is not None:
            app.setFont(base_font)
        self.setFont(base_font)
        self.monitors: List[MonitorInfo] = enumerate_monitors()
        self.vision_engine = VisionEngine()
        self.privacy_engine = PrivacyEngine(self.monitors)
        self.overlays = OverlayManager(self.monitors)
        self.notifier = CaptureNotifier(
            on_event=lambda rec: self.sig_event_added.emit(rec),
            on_toast=lambda title, msg: self.sig_toast.emit(title, msg),
        )

        self._theme: ThemeTokens = resolve_theme(self.cfg.theme)
        self._latest_frame: Optional[IrFrame] = None
        self._latest_vision: Optional[VisionResult] = None
        self._latest_state: PrivacyTickState = PrivacyTickState()
        self._latest_pad_battery: PadBatteryStatus = PadBatteryStatus()
        self._last_bat_ip: str = self.cfg.stranger_capture.adb_pad_ip
        self._last_bat_enabled: bool = self.cfg.pad_battery.enabled
        self._preview_blur_until: float = 0.0
        self._tray_color = "gray"
        self._really_quit = False
        self._session_locked = False
        self._lock_pending_until = 0.0
        self._unlock_resume_at = 0.0
        self._hello_active = False
        self._hello_started_at = 0.0
        self._hello_resume_at = 0.0
        self._wts_registered = False
        self._icon_bound = False
        self._frame_count = 0
        self._fps_ts = time.monotonic()
        self._measured_fps = 0.0
        self._cam_ok = False
        self._preview_page_active = False
        self._high_fps_hold_until = 0.0
        self._last_user_present: Optional[bool] = None
        self._last_eff_fps: float = float(self.cfg.camera.fps)

        self.setWindowTitle(__app_name__)
        self.resize(1040, 750)
        self.setMinimumSize(880, 620)
        self._ico_path = ensure_app_ico()
        self.setWindowIcon(build_brand_icon("teal"))

        self._connect_core_signals()
        self._build_ui()
        self._build_tray()
        self._bind_signals()
        self._sync_ui_from_config()
        self._apply_theme(force=True)
        apply_win32_taskbar_icon(int(self.winId()), self._ico_path)
        self._check_glance_conflict()

        # Start camera bridge (only when session is unlocked)
        self.camera = IrCameraBridge(
            fps=self.cfg.camera.fps,
            deflicker=self.cfg.camera.deflicker,
            torch_percent=self.cfg.camera.ir_torch_percent,
            source_mode=self.cfg.camera.source_mode,
            device_id=self.cfg.camera.device_id,
            on_frame=self._on_camera_frame,
            on_status=lambda txt, ok: self.sig_camera_status.emit(txt, ok),
        )
        if self.cfg.master_enabled:
            if is_workstation_locked():
                self._session_locked = True
                self._on_camera_status_ui(t("系统锁屏中 · 已释放摄像头"), False)
            else:
                self.camera.start()

        # Start background ADB Pad battery monitor (runs independently of screen lock)
        self.pad_battery_monitor = PadBatteryMonitor(
            get_config=lambda: self.cfg,
            on_status=lambda st: self.sig_pad_battery.emit(st),
            on_event=lambda rec: self.sig_event_added.emit(rec),
            on_toast=lambda title, msg: self.sig_toast.emit(title, msg),
        )
        self.pad_battery_monitor.start()

        # 10Hz state tick
        self._tick_timer = QtCore.QTimer(self)
        self._tick_timer.timeout.connect(self._on_state_tick)
        self._tick_timer.start(100)

        # 2s Windows system light/dark theme auto-sync watcher
        self._theme_timer = QtCore.QTimer(self)
        self._theme_timer.timeout.connect(self._check_system_theme)
        self._theme_timer.start(2000)

        self._register_hotkeys()

        # Zero-CPU event-driven watcher for Windows Hello / Passkey / Windows Security prompts
        self._hello_watcher = WindowsHelloWatcher(
            on_hello_started=self._on_hello_started,
            on_hello_ended=self._on_hello_ended,
        )
        self._hello_watcher.start()

    def _apply_theme(self, force: bool = False) -> None:
        new_t = resolve_theme(self.cfg.theme)
        if not force and new_t.is_dark == self._theme.is_dark:
            return
        self._theme = new_t
        app = QtWidgets.QApplication.instance()
        if app is not None:
            app.setPalette(build_palette(new_t))
        self.setStyleSheet(build_stylesheet(new_t))
        set_window_titlebar_dark(int(self.winId()), new_t.is_dark)

        # Propagate theme to custom-painted widgets
        self.radar.set_theme(new_t)
        self.yaw_gauge.set_theme(new_t)
        for sw in self.findChildren(ToggleSwitch):
            sw.set_theme(new_t)
        for cb in self.findChildren(ModernComboBox):
            cb.set_theme(new_t)
        for st in self.findChildren(StepperControl):
            st.set_theme(new_t)

        # Update dynamic status colors
        self._refresh_theme_button()
        self._refresh_language_button()
        self._apply_cam_status_color()
        self._apply_pad_battery_ui()
        pv_bg = "#080C12" if new_t.is_dark else "#0F172A"
        self.lbl_preview.setStyleSheet(
            f"background-color: {pv_bg}; color: #94A3B8; border-radius: 10px; border: 1px solid {new_t.card_border};"
        )

    def _check_system_theme(self) -> None:
        if self.cfg.theme == "system":
            self._apply_theme(force=False)

    def _cycle_theme(self) -> None:
        order = ["system", "dark", "light"]
        cur = self.cfg.theme if self.cfg.theme in order else "system"
        self.cfg.theme = order[(order.index(cur) + 1) % len(order)]
        save_config(self.cfg)
        self._apply_theme(force=True)

    def _refresh_theme_button(self) -> None:
        mode_lbl = t("深") if self._theme.is_dark else t("浅")
        labels = {
            "system": t("主题：跟随系统（{mode}）", mode=mode_lbl),
            "dark": t("主题：深色"),
            "light": t("主题：浅色"),
        }
        self.btn_theme.setText(labels.get(self.cfg.theme, t("主题：跟随系统")))

    def _refresh_language_button(self) -> None:
        if not hasattr(self, "btn_lang"):
            return
        eff = get_effective_language()
        eff_short = {"zh_CN": "简", "zh_TW": "繁", "en_US": "EN"}.get(eff, eff)
        sel = self.cfg.language
        if sel == "auto":
            self.btn_lang.setText(t("语言：自动（{lang}）", lang=eff_short))
        else:
            name_map = dict(available_locales())
            self.btn_lang.setText(t("语言：{lang}", lang=name_map.get(sel, sel)))

    def _cycle_language(self) -> None:
        order = ["auto"] + [code for code, _name in available_locales()]
        cur = self.cfg.language if self.cfg.language in order else "auto"
        nxt = order[(order.index(cur) + 1) % len(order)]
        self._apply_language_change(nxt)

    def _apply_language_change(self, new_lang: str) -> None:
        if new_lang == self.cfg.language:
            return
        self.cfg.language = new_lang
        save_config(self.cfg)
        set_language(new_lang)
        base_font = make_ui_font(10.0, 400)
        app = QtWidgets.QApplication.instance()
        if app is not None:
            app.setFont(base_font)
        self.setFont(base_font)
        prev_page = self.pages.currentIndex() if hasattr(self, "pages") else 0
        prev_cam_txt = self.lbl_cam_status.text() if hasattr(self, "lbl_cam_status") else ""
        self.monitors = enumerate_monitors()
        self.privacy_engine.monitors = self.monitors

        self._build_ui()
        self._bind_signals()
        self._rebuild_tray_menu()
        self._sync_ui_from_config()
        self._apply_theme(force=True)
        self._switch_page(prev_page)
        if hasattr(self, "camera") and self.camera is not None:
            self._on_camera_status_ui(self.camera.status_text or prev_cam_txt, self._cam_ok)
        self._check_glance_conflict()

    def _apply_cam_status_color(self) -> None:
        col = self._theme.accent if self._cam_ok else self._theme.amber
        self.lbl_cam_status.setStyleSheet(f"font-size: 9pt; color: {col}; font-weight: 700;")

    def _apply_pad_battery_ui(self) -> None:
        st = self._latest_pad_battery
        th = int(self.cfg.pad_battery.low_threshold_percent)
        self.lbl_pad_battery.setText(st.short_label(th))
        self.lbl_pad_bat_detail.setText(st.detail_text())
        if not st.checked_at:
            col = self._theme.text_muted
        elif not st.online or st.level < 0:
            col = self._theme.amber
        elif st.charging:
            col = self._theme.accent
        elif st.level <= max(10, th // 2):
            col = self._theme.rose
        elif st.level <= th:
            col = self._theme.amber
        else:
            col = self._theme.accent
        self.lbl_pad_battery.setStyleSheet(f"font-size: 9pt; color: {col}; font-weight: 700;")
        self.lbl_pad_bat_detail.setStyleSheet(f"font-size: 9.5pt; color: {col}; font-weight: 700;")

    def _build_ui(self) -> None:
        root = QtWidgets.QWidget()
        root.setObjectName("Root")
        self.setCentralWidget(root)
        main_h = QtWidgets.QHBoxLayout(root)
        main_h.setContentsMargins(0, 0, 0, 0)
        main_h.setSpacing(0)

        # ---------------- LEFT SIDEBAR ----------------
        sidebar = QtWidgets.QFrame()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(256)
        sb = QtWidgets.QVBoxLayout(sidebar)
        sb.setContentsMargins(16, 16, 16, 16)
        sb.setSpacing(10)

        top_row = QtWidgets.QHBoxLayout()
        top_row.setSpacing(8)
        self.btn_master = QtWidgets.QPushButton(t("暂停感知"))
        self.btn_master.setObjectName("MasterBtn")
        self.btn_master.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.btn_master.clicked.connect(self._toggle_master)

        self.btn_snooze = QtWidgets.QPushButton(t("小睡"))
        self.btn_snooze.setObjectName("SecondaryBtn")
        self.btn_snooze.setMinimumWidth(90)
        self.btn_snooze.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        snooze_menu = QtWidgets.QMenu(self)
        for mins in (5, 15, 30, 60):
            act = snooze_menu.addAction(t("暂停 {mins} 分钟", mins=mins))
            act.triggered.connect(lambda _=False, m=mins: self._snooze_minutes(m))
        snooze_menu.addSeparator()
        snooze_menu.addAction(t("立即恢复")).triggered.connect(lambda: self._snooze_minutes(0))
        self.btn_snooze.setMenu(snooze_menu)
        top_row.addWidget(self.btn_master, 1)
        top_row.addWidget(self.btn_snooze, 0)
        sb.addLayout(top_row)

        # Live tracking radar
        self.radar = GlanceRadarWidget()
        sb.addWidget(self.radar)

        self.lbl_radar_title = QtWidgets.QLabel(t("初始化中..."))
        self.lbl_radar_title.setObjectName("CardTitle")
        self.lbl_radar_title.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        self.lbl_radar_detail = QtWidgets.QLabel(t("正在连接摄像头"))
        self.lbl_radar_detail.setObjectName("CardSub")
        self.lbl_radar_detail.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        self.lbl_radar_detail.setWordWrap(True)
        sb.addWidget(self.lbl_radar_title)
        sb.addWidget(self.lbl_radar_detail)

        sb.addSpacing(8)

        # Nav items
        self.nav_buttons: List[QtWidgets.QPushButton] = []
        for label, idx in [
            (t("安全感知"), 0),
            (t("记录与通知"), 1),
            (t("预览与校准"), 2),
            (t("事件日志"), 3),
        ]:
            b = QtWidgets.QPushButton(label.replace("&", "&&"))
            b.setObjectName("NavBtn")
            b.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, i=idx: self._switch_page(i))
            sb.addWidget(b)
            self.nav_buttons.append(b)

        sb.addStretch(1)

        # Theme & Language quick switcher buttons
        self.btn_theme = QtWidgets.QPushButton(t("主题：跟随系统"))
        self.btn_theme.setObjectName("SecondaryBtn")
        self.btn_theme.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.btn_theme.clicked.connect(self._cycle_theme)
        sb.addWidget(self.btn_theme)

        self.btn_lang = QtWidgets.QPushButton(t("语言：自动（{lang}）", lang="简"))
        self.btn_lang.setObjectName("SecondaryBtn")
        self.btn_lang.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.btn_lang.clicked.connect(self._cycle_language)
        sb.addWidget(self.btn_lang)

        self.lbl_pad_battery = QtWidgets.QLabel(t("外置设备电量：检测中..."))
        self.lbl_pad_battery.setWordWrap(True)
        self.lbl_cam_status = QtWidgets.QLabel(t("摄像头启动中..."))
        self.lbl_cam_status.setWordWrap(True)
        lbl_hk = QtWidgets.QLabel(t("Ctrl+Alt+B 解除模糊 · Ctrl+Alt+P 暂停\n{app} v{ver}", app=__app_name__, ver=__version__))
        lbl_hk.setObjectName("FieldHint")
        lbl_hk.setWordWrap(True)
        sb.addWidget(self.lbl_pad_battery)
        sb.addWidget(self.lbl_cam_status)
        sb.addWidget(lbl_hk)

        main_h.addWidget(sidebar)

        # ---------------- RIGHT CONTENT ----------------
        right_wrap = QtWidgets.QWidget()
        right_wrap.setObjectName("RightWrap")
        rw = QtWidgets.QVBoxLayout(right_wrap)
        rw.setContentsMargins(24, 18, 24, 18)
        rw.setSpacing(12)

        self.conflict_bar = QtWidgets.QFrame()
        self.conflict_bar.setObjectName("ConflictBar")
        cb = QtWidgets.QHBoxLayout(self.conflict_bar)
        cb.setContentsMargins(12, 8, 12, 8)
        lbl_cf = QtWidgets.QLabel(t("检测到 Glance 正在运行，可能争抢红外摄像头导致闪烁。"))
        lbl_cf.setObjectName("ConflictText")
        lbl_cf.setWordWrap(True)
        btn_kill_g = QtWidgets.QPushButton(t("关闭 Glance"))
        btn_kill_g.setObjectName("SecondaryBtn")
        btn_kill_g.clicked.connect(self._stop_original_glance)
        cb.addWidget(lbl_cf, 1)
        cb.addWidget(btn_kill_g, 0)
        self.conflict_bar.hide()
        rw.addWidget(self.conflict_bar)

        self.pages = QtWidgets.QStackedWidget()
        self.pages.addWidget(self._build_privacy_page())
        self.pages.addWidget(self._build_capture_page())
        self.pages.addWidget(self._build_preview_page())
        self.pages.addWidget(self._build_events_page())
        rw.addWidget(self.pages, 1)

        main_h.addWidget(right_wrap, 1)
        self._switch_page(0)

    def _wrap_scroll(self, inner: QtWidgets.QWidget) -> QtWidgets.QScrollArea:
        inner.setObjectName("ScrollInner")
        sa = QtWidgets.QScrollArea()
        sa.setWidgetResizable(True)
        sa.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        sa.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        sa.viewport().setObjectName("ScrollViewport")
        sa.setWidget(inner)
        return sa

    # ---------------- PAGE 0: UNIFIED SAFETY & PRESENCE ----------------
    def _build_privacy_page(self) -> QtWidgets.QWidget:
        inner = QtWidgets.QWidget()
        v = QtWidgets.QVBoxLayout(inner)
        v.setContentsMargins(0, 0, 8, 16)
        v.setSpacing(14)

        title_lbl = QtWidgets.QLabel(t("安全感知"))
        title_lbl.setObjectName("PageTitle")
        s = QtWidgets.QLabel(t("在席检测、注视防护、智能遮蔽与多屏显示联动。"))
        s.setObjectName("PageSub")
        v.addWidget(title_lbl)
        v.addWidget(s)

        # 1. Presence
        self.sw_presence = ToggleSwitch()
        card_pres, lp = create_card(
            t("Presence（在席检测）"),
            t("离开工位超过设定时长后自动执行锁屏、息屏或调暗。"),
            self.sw_presence,
            collapsible=True,
        )
        self.card_pres = card_pres

        self.cb_pres_action = ModernComboBox()
        self.cb_pres_action.addItem(t("锁定屏幕"), "lock")
        self.cb_pres_action.addItem(t("关闭显示器"), "screen_off")
        self.cb_pres_action.addItem(t("调暗屏幕"), "dim")
        lp.addWidget(row_widget(t("离席后执行动作"), self.cb_pres_action))

        self.sp_pres_delay = StepperControl(is_float=False)
        self.sp_pres_delay.setRange(5, 600)
        self.sp_pres_delay.setSingleStep(5)
        self.sp_pres_delay.setSuffix(t(" 秒"))
        lp.addWidget(row_widget(t("离席延迟时间"), self.sp_pres_delay))

        self.cb_pres_mode = ModernComboBox()
        self.cb_pres_mode.addItem(t("检测是否在场"), "presence")
        self.cb_pres_mode.addItem(t("检测是否注视屏幕"), "attention")
        lp.addWidget(row_widget(t("判定模式"), self.cb_pres_mode))

        self.sw_pres_fade = ToggleSwitch()
        lp.addWidget(row_widget(t("触发前渐暗过渡与倒计时"), self.sw_pres_fade))

        self.sp_pres_warn = StepperControl(is_float=False)
        self.sp_pres_warn.setRange(0, 15)
        self.sp_pres_warn.setSingleStep(1)
        self.sp_pres_warn.setSuffix(t(" 秒"))
        self.row_pres_warn = row_widget(t("提前预警时长"), self.sp_pres_warn)
        lp.addWidget(self.row_pres_warn)
        v.addWidget(card_pres)

        # 2. Unified Attention Guard (Onlooker Alert + Screen Shield + Watermark)
        self.sw_alert = ToggleSwitch()
        card_ag, lag = create_card(
            t("Attention Guard（注视防护与智能遮蔽）"),
            t("统一设定离席与注视时长，联动触发全屏模糊、顶部提醒、提示音与屏幕水印。"),
            self.sw_alert,
            collapsible=True,
        )
        self.card_ag = card_ag

        lag.addWidget(make_section_header(t("触发条件")))

        self.cb_alert_scope = ModernComboBox()
        self.cb_alert_scope.addItem(t("仅本人离席后生效（推荐）"), "away_only")
        self.cb_alert_scope.addItem(t("全天候（在席与离席均生效）"), "always")
        lag.addWidget(row_widget(t("遮蔽生效时机"), self.cb_alert_scope, t("边角视线图标在席与离席均可轻提示")))

        self.sp_away_confirm = StepperControl(is_float=False)
        self.sp_away_confirm.setRange(0, 300)
        self.sp_away_confirm.setSingleStep(1)
        self.sp_away_confirm.setSuffix(t(" 秒"))
        self.row_away_confirm = row_widget(
            t("离席确认时长"),
            self.sp_away_confirm,
            t("未检测到本人超过此时长后进入离席值守（与记录通知共用）"),
        )
        lag.addWidget(self.row_away_confirm)

        self.sp_alert_dwell = StepperControl(is_float=True)
        self.sp_alert_dwell.setRange(0.2, 30.0)
        self.sp_alert_dwell.setSingleStep(0.5)
        self.sp_alert_dwell.setSuffix(t(" 秒"))
        lag.addWidget(row_widget(t("持续注视触发时长"), self.sp_alert_dwell, t("达此时长触发模糊遮蔽与提醒")))

        self.sp_guard_unblur = StepperControl(is_float=True)
        self.sp_guard_unblur.setRange(0.5, 30.0)
        self.sp_guard_unblur.setSingleStep(0.5)
        self.sp_guard_unblur.setSuffix(t(" 秒"))
        lag.addWidget(row_widget(t("离开后恢复延迟"), self.sp_guard_unblur, t("对方移开后保持时长；本人回座立即恢复")))

        self.sw_alert_look = ToggleSwitch()
        lag.addWidget(row_widget(t("仅在对方朝向屏幕时触发"), self.sw_alert_look, t("过滤短时路过")))

        self.sw_alert_owner = ToggleSwitch()
        lag.addWidget(row_widget(t("启用本人身份识别"), self.sw_alert_owner, t("区分本人与非本人，需先在「预览与校准」录入")))

        lag.addWidget(make_section_header(t("联动响应")))

        self.sw_guard = ToggleSwitch()
        lag.addWidget(row_widget(t("整体模糊遮蔽（Screen Shield）"), self.sw_guard, t("按 Ctrl+Alt+B 可临时恢复")))

        self.box_shield_opts, lsh = make_sub_panel()
        self.cb_guard_int = ModernComboBox()
        self.cb_guard_int.addItem(t("轻度模糊"), "light")
        self.cb_guard_int.addItem(t("中度模糊"), "medium")
        self.cb_guard_int.addItem(t("重度模糊"), "heavy")
        lsh.addWidget(row_widget(t("模糊强度"), self.cb_guard_int))

        self.cb_guard_mon = ModernComboBox()
        self.cb_guard_mon.addItem(t("全部显示器（共 {cnt} 块）", cnt=len(self.monitors)), "all")
        self.cb_guard_mon.addItem(t("仅主显示器"), "primary")
        lsh.addWidget(row_widget(t("覆盖范围"), self.cb_guard_mon))

        self.sw_guard_away = ToggleSwitch()
        lsh.addWidget(row_widget(t("本人移开视线时自动模糊"), self.sw_guard_away))

        self.sp_guard_away_sec = StepperControl(is_float=True)
        self.sp_guard_away_sec.setRange(0.5, 30.0)
        self.sp_guard_away_sec.setSingleStep(0.5)
        self.sp_guard_away_sec.setSuffix(t(" 秒"))
        self.row_guard_away_sec = row_widget(t("移开视线触发时长"), self.sp_guard_away_sec)
        lsh.addWidget(self.row_guard_away_sec)

        btn_test_blur = QtWidgets.QPushButton(t("预览模糊效果（3 秒自动恢复）"))
        btn_test_blur.setObjectName("SecondaryBtn")
        btn_test_blur.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        btn_test_blur.clicked.connect(self._preview_blur_3s)
        lsh.addWidget(btn_test_blur, 0, QtCore.Qt.AlignmentFlag.AlignLeft)
        lag.addWidget(self.box_shield_opts)

        self.sw_alert_badge = ToggleSwitch()
        lag.addWidget(row_widget(t("屏幕边角视线图标"), self.sw_alert_badge, t("在席/离席均生效 · 随来向显示在对应边角")))

        self.sw_alert_sound = ToggleSwitch()
        lag.addWidget(row_widget(t("提醒提示音"), self.sw_alert_sound))

        self.sw_wm = ToggleSwitch()
        lag.addWidget(row_widget(t("屏幕标识水印"), self.sw_wm, t("鼠标穿透半透明斜向水印")))

        self.box_wm_opts, lwm = make_sub_panel()
        self.cb_wm_mode = ModernComboBox()
        self.cb_wm_mode.addItem(t("检测到他人注视时显示"), "on_stranger")
        self.cb_wm_mode.addItem(t("常驻显示"), "always")
        lwm.addWidget(row_widget(t("显示方式"), self.cb_wm_mode))

        self.ed_wm_text = QtWidgets.QLineEdit()
        self.ed_wm_text.setMinimumWidth(240)
        lwm.addWidget(row_widget(t("水印文字（支持 {time}）"), self.ed_wm_text))

        self.sp_wm_op = StepperControl(is_float=False)
        self.sp_wm_op.setRange(5, 50)
        self.sp_wm_op.setSingleStep(5)
        self.sp_wm_op.setSuffix(" %")
        lwm.addWidget(row_widget(t("不透明度"), self.sp_wm_op))
        lag.addWidget(self.box_wm_opts)
        v.addWidget(card_ag)

        # 3. Smart Display
        self.sw_smart = ToggleSwitch()
        card_sd, lsd = create_card(
            t("Smart Display（多屏智显）"),
            t("根据头部偏航角，在当前 {cnt} 块显示器间自动模糊或调暗未注视屏幕。", cnt=len(self.monitors)),
            self.sw_smart,
            collapsible=True,
        )
        self.card_sd = card_sd

        self.cb_smart_eff = ModernComboBox()
        self.cb_smart_eff.addItem(t("模糊未注视屏幕"), "blur")
        self.cb_smart_eff.addItem(t("调暗未注视屏幕"), "dim")
        lsd.addWidget(row_widget(t("遮挡效果"), self.cb_smart_eff))

        self.sp_smart_delay = StepperControl(is_float=False)
        self.sp_smart_delay.setRange(0, 60)
        self.sp_smart_delay.setSingleStep(1)
        self.sp_smart_delay.setSuffix(t(" 秒"))
        lsd.addWidget(row_widget(t("启动延迟"), self.sp_smart_delay))

        self.sp_smart_dim = StepperControl(is_float=False)
        self.sp_smart_dim.setRange(20, 90)
        self.sp_smart_dim.setSingleStep(5)
        self.sp_smart_dim.setSuffix(" %")
        self.row_smart_dim = row_widget(t("调暗暗度"), self.sp_smart_dim)
        lsd.addWidget(self.row_smart_dim)

        self.sw_smart_away = ToggleSwitch()
        lsd.addWidget(row_widget(t("转头离开全部屏幕时自动遮蔽"), self.sw_smart_away))

        self.lbl_smart_mon = QtWidgets.QLabel(t("当前注视屏幕：待检测"))
        self.lbl_smart_mon.setObjectName("AccentNote")
        lsd.addWidget(self.lbl_smart_mon)
        v.addWidget(card_sd)

        v.addStretch(1)
        return self._wrap_scroll(inner)

    # ---------------- PAGE 1: RECORDING & NOTIFICATION ----------------
    def _build_capture_page(self) -> QtWidgets.QWidget:
        inner = QtWidgets.QWidget()
        v = QtWidgets.QVBoxLayout(inner)
        v.setContentsMargins(0, 0, 8, 16)
        v.setSpacing(14)

        title_lbl = QtWidgets.QLabel(t("记录与通知"))
        title_lbl.setObjectName("PageTitle")
        s = QtWidgets.QLabel(t("与「安全感知」联动：离席后检测到他人持续注视时，后台静默记录并推送通知。"))
        s.setObjectName("PageSub")
        v.addWidget(title_lbl)
        v.addWidget(s)

        # Live unified pipeline summary banner
        banner = QtWidgets.QFrame()
        banner.setObjectName("InfoBanner")
        bl = QtWidgets.QVBoxLayout(banner)
        bl.setContentsMargins(14, 10, 14, 10)
        bl.setSpacing(4)
        self.lbl_chain_summary = QtWidgets.QLabel("")
        self.lbl_chain_summary.setObjectName("InfoBannerText")
        self.lbl_chain_summary.setWordWrap(True)
        self.lbl_chain_hint = QtWidgets.QLabel("")
        self.lbl_chain_hint.setObjectName("InfoBannerHint")
        self.lbl_chain_hint.setWordWrap(True)
        bl.addWidget(self.lbl_chain_summary)
        bl.addWidget(self.lbl_chain_hint)
        v.addWidget(banner)

        self.sw_cap = ToggleSwitch()
        card_tr, lt = create_card(
            t("触发与记录"),
            t("后台异步执行，不影响正常使用；冷却期内不重复触发。"),
            self.sw_cap,
            collapsible=True,
        )
        self.card_tr = card_tr

        self.sw_cap_away_only = ToggleSwitch()
        lt.addWidget(row_widget(t("仅在本人离席后触发"), self.sw_cap_away_only, t("共用「安全感知」的离席确认时长")))

        self.sp_cap_sec = StepperControl(is_float=True)
        self.sp_cap_sec.setRange(0.5, 30.0)
        self.sp_cap_sec.setSingleStep(0.5)
        self.sp_cap_sec.setSuffix(t(" 秒"))
        lt.addWidget(row_widget(t("注视记录触发时长"), self.sp_cap_sec, t("可与模糊时长一致，或设更长以二次确认")))

        self.sp_cap_cd = StepperControl(is_float=False)
        self.sp_cap_cd.setRange(5, 3600)
        self.sp_cap_cd.setSingleStep(10)
        self.sp_cap_cd.setSuffix(t(" 秒"))
        lt.addWidget(row_widget(t("触发后冷却时间"), self.sp_cap_cd))

        self.sw_cap_ir = ToggleSwitch()
        lt.addWidget(row_widget(t("保存当前监测镜头快照"), self.sw_cap_ir, t("零外设即可本地留存（红外或普通彩色画面）")))

        self.cb_snap_style = ModernComboBox()
        self.cb_snap_style.addItem(t("仅带框标注图"), "marked")
        self.cb_snap_style.addItem(t("仅无框原图"), "raw")
        self.cb_snap_style.addItem(t("同时保存原图与标注图"), "both")
        self.row_snap_style = row_widget(t("快照保存样式"), self.cb_snap_style)
        lt.addWidget(self.row_snap_style)

        self.sw_cap_toast = ToggleSwitch()
        lt.addWidget(row_widget(t("系统托盘通知提醒"), self.sw_cap_toast))

        self.sw_cap_sound = ToggleSwitch()
        lt.addWidget(row_widget(t("触发时播放提示音"), self.sw_cap_sound))

        h_sim = QtWidgets.QHBoxLayout()
        btn_sim_cap = QtWidgets.QPushButton(t("模拟完整记录与通知流程").replace("&", "&&"))
        btn_sim_cap.setObjectName("PrimaryBtn")
        btn_sim_cap.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        btn_sim_cap.clicked.connect(self._simulate_full_capture)
        self.lbl_sim_test = QtWidgets.QLabel("")
        self.lbl_sim_test.setObjectName("CardSub")
        self.lbl_sim_test.setWordWrap(True)
        h_sim.addWidget(btn_sim_cap, 0)
        h_sim.addWidget(self.lbl_sim_test, 1)
        lt.addLayout(h_sim)
        v.addWidget(card_tr)

        self.sw_cap_rgb = ToggleSwitch()
        card_local_rgb, lrgb = create_card(
            t("本机高清彩色镜头抓拍（无需外设）"),
            t("使用红外监测时，触发瞬间自动唤起本机彩色 / USB 摄像头拍高清彩照并立即关闭。"),
            self.sw_cap_rgb,
            collapsible=True,
        )
        self.card_local_rgb = card_local_rgb

        rgb_dev_wrap = QtWidgets.QWidget()
        rgb_dev_wrap.setObjectName("RowWrap")
        h_rgb_dev = QtWidgets.QHBoxLayout(rgb_dev_wrap)
        h_rgb_dev.setContentsMargins(0, 0, 0, 0)
        h_rgb_dev.setSpacing(8)
        self.cb_rgb_dev = ModernComboBox()
        self.cb_rgb_dev.setMinimumWidth(250)
        btn_rgb_refresh = QtWidgets.QPushButton(t("刷新"))
        btn_rgb_refresh.setObjectName("SecondaryBtn")
        btn_rgb_refresh.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        btn_rgb_refresh.clicked.connect(self._refresh_camera_sources)
        h_rgb_dev.addWidget(self.cb_rgb_dev)
        h_rgb_dev.addWidget(btn_rgb_refresh)
        lrgb.addWidget(row_widget(t("抓拍彩色镜头"), rgb_dev_wrap, t("默认自动选择 WinRT 彩色摄像头，也可指定虚拟镜头")))

        self.sp_rgb_warm = StepperControl(is_float=False)
        self.sp_rgb_warm.setRange(200, 4000)
        self.sp_rgb_warm.setSingleStep(100)
        self.sp_rgb_warm.setSuffix(" ms")
        lrgb.addWidget(row_widget(t("曝光与白平衡预热"), self.sp_rgb_warm, t("等待镜头自动曝光稳定后再成像")))

        self.cb_rgb_burst = ModernComboBox()
        self.cb_rgb_burst.addItem(t("单张拍摄（1 张）"), 1)
        self.cb_rgb_burst.addItem(t("防抖连拍（2 张）"), 2)
        self.cb_rgb_burst.addItem(t("防抖连拍（3 张）"), 3)
        lrgb.addWidget(row_widget(t("单次触发拍摄张数"), self.cb_rgb_burst))

        h_rgb_btn = QtWidgets.QHBoxLayout()
        btn_test_rgb = QtWidgets.QPushButton(t("立即测试本机彩照抓拍"))
        btn_test_rgb.setObjectName("SecondaryBtn")
        btn_test_rgb.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        btn_test_rgb.clicked.connect(self._test_local_rgb_capture)
        self.lbl_rgb_test = QtWidgets.QLabel("")
        self.lbl_rgb_test.setObjectName("CardSub")
        self.lbl_rgb_test.setWordWrap(True)
        h_rgb_btn.addWidget(btn_test_rgb, 0)
        h_rgb_btn.addWidget(self.lbl_rgb_test, 1)
        lrgb.addLayout(h_rgb_btn)
        v.addWidget(card_local_rgb)

        self.sw_fs_wh = ToggleSwitch()
        card_fs, lfs = create_card(
            t("飞书推送"),
            t("填 Webhook URL 即可发送文字卡片；补充 App ID 与 App Secret 即可免 chat_id 直接带图推送。"),
            self.sw_fs_wh,
            collapsible=True,
        )
        self.card_fs = card_fs

        self.ed_fs_wh_url = QtWidgets.QLineEdit()
        self.ed_fs_wh_url.setPlaceholderText("https://open.feishu.cn/open-apis/bot/v2/hook/...")
        self.ed_fs_wh_url.setMinimumWidth(280)
        lfs.addWidget(row_widget("Webhook URL", self.ed_fs_wh_url))

        self.ed_fs_wh_sec = QtWidgets.QLineEdit()
        self.ed_fs_wh_sec.setEchoMode(QtWidgets.QLineEdit.EchoMode.Password)
        self.ed_fs_wh_sec.setPlaceholderText(t("未开启签名校验可留空"))
        self.ed_fs_wh_sec.setMinimumWidth(280)
        lfs.addWidget(row_widget(t("签名密钥 Secret（可选）"), self.ed_fs_wh_sec))

        lfs.addWidget(make_section_header(t("带图推送凭证（可选 · 免 chat_id）")))

        self.ed_fa_id = QtWidgets.QLineEdit()
        self.ed_fa_id.setPlaceholderText(t("留空则仅发文字卡片"))
        self.ed_fa_id.setMinimumWidth(280)
        lfs.addWidget(row_widget("App ID", self.ed_fa_id))

        self.ed_fa_sec = QtWidgets.QLineEdit()
        self.ed_fa_sec.setEchoMode(QtWidgets.QLineEdit.EchoMode.Password)
        self.ed_fa_sec.setPlaceholderText(t("与 App ID 配套，用于上传快照获取 image_key"))
        self.ed_fa_sec.setMinimumWidth(280)
        lfs.addWidget(row_widget("App Secret", self.ed_fa_sec))

        self.sw_fa_ir = ToggleSwitch()
        lfs.addWidget(row_widget(t("附带当前监测镜头快照"), self.sw_fa_ir, t("无本机高清彩照或外置照片时作为主图推送")))

        h_fs_btn = QtWidgets.QHBoxLayout()
        btn_test_fs = QtWidgets.QPushButton(t("测试飞书推送"))
        btn_test_fs.setObjectName("SecondaryBtn")
        btn_test_fs.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        btn_test_fs.clicked.connect(self._test_feishu_push)
        self.lbl_fs_test = QtWidgets.QLabel("")
        self.lbl_fs_test.setObjectName("CardSub")
        self.lbl_fs_test.setWordWrap(True)
        h_fs_btn.addWidget(btn_test_fs, 0)
        h_fs_btn.addWidget(self.lbl_fs_test, 1)
        lfs.addLayout(h_fs_btn)
        v.addWidget(card_fs)

        self.sw_custom_wh = ToggleSwitch()
        card_wh, lwh = create_card(
            t("通用 Webhook 推送（可扩展）"),
            t("向任意 HTTP 接口 POST 标准 JSON 事件，便于接入 Home Assistant、n8n、Bark、企微/钉钉中转等。"),
            self.sw_custom_wh,
            collapsible=True,
        )
        self.card_wh = card_wh

        self.ed_wh_url = QtWidgets.QLineEdit()
        self.ed_wh_url.setPlaceholderText("https://your-endpoint.example.com/webhook")
        self.ed_wh_url.setMinimumWidth(280)
        lwh.addWidget(row_widget(t("目标 URL"), self.ed_wh_url))

        self.ed_wh_token = QtWidgets.QLineEdit()
        self.ed_wh_token.setEchoMode(QtWidgets.QLineEdit.EchoMode.Password)
        self.ed_wh_token.setPlaceholderText(t("可选：Bearer Token 或完整 Authorization 头"))
        self.ed_wh_token.setMinimumWidth(280)
        lwh.addWidget(row_widget(t("鉴权 Token（可选）"), self.ed_wh_token))

        h_wh_btn = QtWidgets.QHBoxLayout()
        btn_test_wh = QtWidgets.QPushButton(t("测试通用 Webhook"))
        btn_test_wh.setObjectName("SecondaryBtn")
        btn_test_wh.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        btn_test_wh.clicked.connect(self._test_generic_webhook)
        self.lbl_wh_test = QtWidgets.QLabel("")
        self.lbl_wh_test.setObjectName("CardSub")
        self.lbl_wh_test.setWordWrap(True)
        h_wh_btn.addWidget(btn_test_wh, 0)
        h_wh_btn.addWidget(self.lbl_wh_test, 1)
        lwh.addLayout(h_wh_btn)
        v.addWidget(card_wh)

        v.addWidget(make_section_header(t("进阶外设扩展（可选，无需外置设备可忽略）")))

        self.sw_cap_adb = ToggleSwitch()
        card_adb, ladb = create_card(
            t("外置设备 ADB 远程静默拍照（可选扩展）"),
            t("息屏静默调用外置 Android 设备拍照并回传本地；无需外设时保持关闭即可。"),
            self.sw_cap_adb,
            collapsible=True,
        )
        self.card_adb = card_adb

        self.cb_adb_cam = ModernComboBox()
        self.cb_adb_cam.addItem(t("前置摄像头"), "front")
        self.cb_adb_cam.addItem(t("后置摄像头"), "back")
        self.cb_adb_cam.addItem(t("前后双摄各拍一张"), "both")
        ladb.addWidget(row_widget(t("调用镜头"), self.cb_adb_cam))

        self.ed_adb_ip = QtWidgets.QLineEdit()
        self.ed_adb_ip.setFixedWidth(182)
        self.ed_adb_ip.setPlaceholderText(t("例如 192.168.1.100"))
        ladb.addWidget(row_widget(t("外置设备 IP 地址"), self.ed_adb_ip))

        self.sp_adb_warm = StepperControl(is_float=False)
        self.sp_adb_warm.setRange(300, 4000)
        self.sp_adb_warm.setSingleStep(100)
        self.sp_adb_warm.setSuffix(" ms")
        ladb.addWidget(row_widget(t("对焦测光预热时间"), self.sp_adb_warm))

        self.ed_adb_script = QtWidgets.QLineEdit()
        self.ed_adb_script.setMinimumWidth(260)
        self.ed_adb_script.setPlaceholderText(t("可选：外部拍照脚本路径（模板见 scripts/adb_photo_example.ps1）"))
        ladb.addWidget(row_widget(t("外部拍照脚本路径"), self.ed_adb_script))

        h_adb_btn = QtWidgets.QHBoxLayout()
        btn_test_adb = QtWidgets.QPushButton(t("立即测试外置拍照"))
        btn_test_adb.setObjectName("SecondaryBtn")
        btn_test_adb.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        btn_test_adb.clicked.connect(self._test_adb_capture)
        self.lbl_adb_test = QtWidgets.QLabel("")
        self.lbl_adb_test.setObjectName("CardSub")
        self.lbl_adb_test.setWordWrap(True)
        h_adb_btn.addWidget(btn_test_adb, 0)
        h_adb_btn.addWidget(self.lbl_adb_test, 1)
        ladb.addLayout(h_adb_btn)
        v.addWidget(card_adb)

        self.sw_pad_bat = ToggleSwitch()
        card_pad_bat, lbat = create_card(
            t("外置 Android 设备电量监控（可选扩展）"),
            t("后台通过无线 ADB 静默巡检外置设备电量（不亮屏），低电量或离线时按选定渠道告警。"),
            self.sw_pad_bat,
            collapsible=True,
        )
        self.card_pad_bat = card_pad_bat

        bat_stat_box, bat_stat_lay = make_sub_panel()
        h_bat_stat = QtWidgets.QHBoxLayout()
        h_bat_stat.setContentsMargins(0, 0, 0, 0)
        h_bat_stat.setSpacing(10)
        self.lbl_pad_bat_detail = QtWidgets.QLabel(t("等待首次检测..."))
        self.lbl_pad_bat_detail.setWordWrap(True)
        btn_bat_refresh = QtWidgets.QPushButton(t("立即检测"))
        btn_bat_refresh.setObjectName("SecondaryBtn")
        btn_bat_refresh.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        btn_bat_refresh.clicked.connect(self._refresh_pad_battery_now)
        h_bat_stat.addWidget(self.lbl_pad_bat_detail, 1)
        h_bat_stat.addWidget(btn_bat_refresh, 0)
        bat_stat_lay.addLayout(h_bat_stat)
        lbat.addWidget(bat_stat_box)

        self.sp_bat_poll = StepperControl(is_float=False)
        self.sp_bat_poll.setRange(1, 120)
        self.sp_bat_poll.setSingleStep(1)
        self.sp_bat_poll.setSuffix(t(" 分钟"))
        lbat.addWidget(row_widget(t("电量巡检周期"), self.sp_bat_poll, t("复用上方外置设备 IP，息屏静默读取")))

        self.sw_bat_low = ToggleSwitch()
        lbat.addWidget(row_widget(t("开启低电量告警"), self.sw_bat_low))

        self.box_bat_low_opts, lbat_low = make_sub_panel()
        self.sp_bat_thresh = StepperControl(is_float=False)
        self.sp_bat_thresh.setRange(5, 80)
        self.sp_bat_thresh.setSingleStep(5)
        self.sp_bat_thresh.setSuffix(" %")
        lbat_low.addWidget(row_widget(t("低电量告警阈值"), self.sp_bat_thresh, t("电量低于或等于此值时触发")))

        self.sp_bat_repeat = StepperControl(is_float=False)
        self.sp_bat_repeat.setRange(5, 1440)
        self.sp_bat_repeat.setSingleStep(10)
        self.sp_bat_repeat.setSuffix(t(" 分钟"))
        lbat_low.addWidget(row_widget(t("重复提醒间隔"), self.sp_bat_repeat, t("持续低电量时每隔此时间再次提醒")))

        self.sw_bat_chg_mute = ToggleSwitch()
        lbat_low.addWidget(row_widget(t("充电时免打扰"), self.sw_bat_chg_mute, t("接入充电器后暂停告警并重置提醒周期")))
        lbat.addWidget(self.box_bat_low_opts)

        self.sw_bat_offline = ToggleSwitch()
        lbat.addWidget(row_widget(t("设备离线告警"), self.sw_bat_offline, t("连续 2 次巡检无法连接 ADB 时提醒")))

        lbat.addWidget(make_section_header(t("告警通知方式")))
        self.sw_bat_feishu = ToggleSwitch()
        lbat.addWidget(row_widget(t("飞书推送告警"), self.sw_bat_feishu, t("复用上方「飞书推送」Webhook / 应用凭证")))

        self.sw_bat_webhook = ToggleSwitch()
        lbat.addWidget(row_widget(t("通用 Webhook 告警"), self.sw_bat_webhook, t("复用上方「通用 Webhook」推送 JSON 事件")))

        self.sw_bat_toast = ToggleSwitch()
        lbat.addWidget(row_widget(t("系统托盘通知"), self.sw_bat_toast))

        self.sw_bat_sound = ToggleSwitch()
        lbat.addWidget(row_widget(t("告警提示音"), self.sw_bat_sound))

        h_bat_btn = QtWidgets.QHBoxLayout()
        btn_test_bat = QtWidgets.QPushButton(t("测试低电量告警"))
        btn_test_bat.setObjectName("SecondaryBtn")
        btn_test_bat.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        btn_test_bat.clicked.connect(self._test_pad_battery_alert)
        self.lbl_pad_bat_test = QtWidgets.QLabel("")
        self.lbl_pad_bat_test.setObjectName("CardSub")
        self.lbl_pad_bat_test.setWordWrap(True)
        h_bat_btn.addWidget(btn_test_bat, 0)
        h_bat_btn.addWidget(self.lbl_pad_bat_test, 1)
        lbat.addLayout(h_bat_btn)
        v.addWidget(card_pad_bat)

        v.addStretch(1)
        return self._wrap_scroll(inner)

    # ---------------- PAGE 2: PREVIEW & CALIBRATION ----------------
    def _build_preview_page(self) -> QtWidgets.QWidget:
        inner = QtWidgets.QWidget()
        v = QtWidgets.QVBoxLayout(inner)
        v.setContentsMargins(0, 0, 8, 16)
        v.setSpacing(14)

        title_lbl = QtWidgets.QLabel(t("预览与校准"))
        title_lbl.setObjectName("PageTitle")
        s = QtWidgets.QLabel(t("查看实时摄像头画面、切换红外或普通摄像头、录入本人面部特征，并校准多屏头部偏航角度。"))
        s.setObjectName("PageSub")
        v.addWidget(title_lbl)
        v.addWidget(s)

        card_pv, lpv = create_card(t("实时监测视图"), t("绿框=主用户 · 红框=注视画面 · 橙框=短时经过"))
        self.lbl_preview = QtWidgets.QLabel(t("等待摄像头画面..."))
        self.lbl_preview.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        self.lbl_preview.setMinimumWidth(460)
        self.lbl_preview.setFixedHeight(340)
        self.lbl_preview.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Expanding,
            QtWidgets.QSizePolicy.Policy.Fixed,
        )
        lpv.addWidget(self.lbl_preview)

        h_pv_ctrl = QtWidgets.QHBoxLayout()
        lbl_m = QtWidgets.QLabel(t("镜像预览"))
        lbl_m.setObjectName("FieldLabel")
        self.sw_mirror = ToggleSwitch()
        h_pv_ctrl.addWidget(lbl_m)
        h_pv_ctrl.addWidget(self.sw_mirror)
        h_pv_ctrl.addSpacing(16)
        self.lbl_fps_info = QtWidgets.QLabel(t("FPS: -- | 推理: -- ms"))
        self.lbl_fps_info.setObjectName("CardSub")
        h_pv_ctrl.addWidget(self.lbl_fps_info)
        h_pv_ctrl.addStretch(1)
        lpv.addLayout(h_pv_ctrl)

        cam_src_wrap = QtWidgets.QWidget()
        cam_src_wrap.setObjectName("RowWrap")
        h_cam_src = QtWidgets.QHBoxLayout(cam_src_wrap)
        h_cam_src.setContentsMargins(0, 0, 0, 0)
        h_cam_src.setSpacing(8)
        self.cb_cam_source = ModernComboBox()
        self.cb_cam_source.setMinimumWidth(260)
        btn_cam_refresh = QtWidgets.QPushButton(t("刷新"))
        btn_cam_refresh.setObjectName("SecondaryBtn")
        btn_cam_refresh.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        btn_cam_refresh.clicked.connect(self._refresh_camera_sources)
        h_cam_src.addWidget(self.cb_cam_source)
        h_cam_src.addWidget(btn_cam_refresh)
        lpv.addWidget(row_widget(t("摄像头来源"), cam_src_wrap, t("支持 Windows Hello 红外、普通 RGB / USB 与虚拟摄像头")))
        self._populate_camera_sources()

        torch_wrap = QtWidgets.QWidget()
        torch_wrap.setObjectName("RowWrap")
        h_torch = QtWidgets.QHBoxLayout(torch_wrap)
        h_torch.setContentsMargins(0, 0, 0, 0)
        h_torch.setSpacing(10)
        self.sl_ir_torch = QtWidgets.QSlider(QtCore.Qt.Orientation.Horizontal)
        self.sl_ir_torch.setRange(0, 100)
        self.sl_ir_torch.setSingleStep(5)
        self.sl_ir_torch.setPageStep(10)
        self.sl_ir_torch.setFixedWidth(180)
        self.sl_ir_torch.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.lbl_ir_torch_val = QtWidgets.QLabel("100%")
        self.lbl_ir_torch_val.setObjectName("AccentNote")
        self.lbl_ir_torch_val.setFixedWidth(48)
        self.lbl_ir_torch_val.setAlignment(QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter)
        h_torch.addWidget(self.sl_ir_torch)
        h_torch.addWidget(self.lbl_ir_torch_val)
        self.row_ir_torch = row_widget(t("红外补光灯强度"), torch_wrap, t("实时调节红外 LED 亮度，0% 关闭"))
        lpv.addWidget(self.row_ir_torch)
        v.addWidget(card_pv)

        card_own, lown = create_card(
            t("本人面部特征库"),
            t("录入您的正脸或微侧脸（建议采集 3～5 次不同坐姿），开启后可区分本人与非本人。"),
        )
        self.lbl_owner_status = QtWidgets.QLabel("")
        self.lbl_owner_status.setObjectName("AccentNote")
        lown.addWidget(self.lbl_owner_status)

        h_own = QtWidgets.QHBoxLayout()
        btn_enroll = QtWidgets.QPushButton(t("采集当前人脸加入特征库").replace("&", "&&"))
        btn_enroll.setObjectName("PrimaryBtn")
        btn_enroll.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        btn_enroll.clicked.connect(self._enroll_owner)
        btn_clear_own = QtWidgets.QPushButton(t("清空特征库"))
        btn_clear_own.setObjectName("SecondaryBtn")
        btn_clear_own.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        btn_clear_own.clicked.connect(self._clear_owner)
        h_own.addWidget(btn_enroll)
        h_own.addWidget(btn_clear_own)
        h_own.addStretch(1)
        lown.addLayout(h_own)
        v.addWidget(card_own)

        card_cal, lcal = create_card(
            t("多屏头部偏航校准"),
            t("正视主屏点一次「设为正中 0°」，再分别转头看左右屏观察指针微调阈值。"),
        )
        self.yaw_gauge = YawGaugeWidget()
        lcal.addWidget(self.yaw_gauge)

        btn_zero = QtWidgets.QPushButton(t("将当前坐姿设为正中 0°"))
        btn_zero.setObjectName("PrimaryBtn")
        btn_zero.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        btn_zero.clicked.connect(self._calibrate_center_yaw)
        lcal.addWidget(btn_zero, 0, QtCore.Qt.AlignmentFlag.AlignLeft)

        self.sp_yaw_left = StepperControl(is_float=True)
        self.sp_yaw_left.setRange(5.0, 45.0)
        self.sp_yaw_left.setSingleStep(1.0)
        self.sp_yaw_left.setSuffix(" °")
        lcal.addWidget(row_widget(t("转向左屏阈值"), self.sp_yaw_left))

        self.sp_yaw_right = StepperControl(is_float=True)
        self.sp_yaw_right.setRange(5.0, 45.0)
        self.sp_yaw_right.setSingleStep(1.0)
        self.sp_yaw_right.setSuffix(" °")
        lcal.addWidget(row_widget(t("转向右屏阈值"), self.sp_yaw_right))

        self.sp_yaw_buf = StepperControl(is_float=True)
        self.sp_yaw_buf.setRange(0.0, 15.0)
        self.sp_yaw_buf.setSingleStep(0.5)
        self.sp_yaw_buf.setSuffix(" °")
        lcal.addWidget(row_widget(t("边缘缓冲区"), self.sp_yaw_buf, t("相邻两屏交界 ±此角度内保持双屏清晰，设为 0 关闭")))

        self.sp_yaw_away = StepperControl(is_float=True)
        self.sp_yaw_away.setRange(25.0, 75.0)
        self.sp_yaw_away.setSingleStep(2.0)
        self.sp_yaw_away.setSuffix(" °")
        lcal.addWidget(row_widget(t("判定离开屏幕偏航阈值"), self.sp_yaw_away))
        v.addWidget(card_cal)

        card_perf, lperf = create_card(
            t("性能与功耗"),
            t("按需调节检测分辨率、采样频率与 3D 姿态模型策略，显著降低长期后台 CPU 占用。"),
        )
        self.lbl_perf_status = QtWidgets.QLabel(t("当前算力：初始化中..."))
        self.lbl_perf_status.setObjectName("AccentNote")
        lperf.addWidget(self.lbl_perf_status)

        self.cb_cam_fps = ModernComboBox()
        self.cb_cam_fps.addItem(t("12 FPS（流畅）"), 12)
        self.cb_cam_fps.addItem(t("8 FPS（均衡）"), 8)
        self.cb_cam_fps.addItem(t("5 FPS（省电）"), 5)
        lperf.addWidget(row_widget(t("基础采样帧率"), self.cb_cam_fps, t("越高响应越跟手，越低长期占用越少")))

        self.sw_adaptive_fps = ToggleSwitch()
        lperf.addWidget(
            row_widget(
                t("后台智能自适应降频"),
                self.sw_adaptive_fps,
                t("托盘静默且画面稳定时自动降至 4 FPS，异常或打开预览即刻恢复满帧"),
            )
        )

        self.sw_low_res_det = ToggleSwitch()
        lperf.addWidget(
            row_widget(
                t("轻量人脸检测（320×240）"),
                self.sw_low_res_det,
                t("仅降采样找框（省 ~65% 检测算力），3D 姿态与身份识别仍用原生 640×480"),
            )
        )

        self.cb_pose_mode = ModernComboBox()
        self.cb_pose_mode.addItem(t("自动按需（推荐 · 仅多屏智显/预览页启用）"), "auto")
        self.cb_pose_mode.addItem(t("全精度融合（3D-PnP + 6DRepNet）"), "fused")
        self.cb_pose_mode.addItem(t("轻量 3D 刚体（仅 3D-PnP）"), "pnp3d")
        self.cb_pose_mode.addItem(t("极省电（仅 5 点几何）"), "fast5pt")
        lperf.addWidget(row_widget(t("高精度 3D 头部姿态策略"), self.cb_pose_mode))

        self.sw_sface_low = ToggleSwitch()
        lperf.addWidget(
            row_widget(
                t("本人识别低频复核"),
                self.sw_sface_low,
                t("已确认本人且单人静止时每 1.6 秒复核一次，新人或移动首帧立即校验"),
            )
        )
        v.addWidget(card_perf)

        card_sys, lsys = create_card(
            t("系统与自启动"),
            t("管理显示语言、开机自启动、托盘行为与本地诊断日志（当前版本 v{ver}）。", ver=__version__),
        )
        self.cb_language = ModernComboBox()
        self.cb_language.addItem(t("跟随系统（自动检测）"), "auto")
        for code, native_name in available_locales():
            self.cb_language.addItem(native_name, code)
        lsys.addWidget(row_widget(t("界面语言"), self.cb_language, t("切换后立即生效，无需重启软件")))

        self.sw_autostart = ToggleSwitch()
        lsys.addWidget(
            row_widget(
                t("开机自动启动"),
                self.sw_autostart,
                t("登录 Windows 后自动静默启动并驻留系统托盘（无需管理员权限）"),
            )
        )
        self.sw_start_min = ToggleSwitch()
        lsys.addWidget(row_widget(t("启动时自动最小化到托盘"), self.sw_start_min, t("启动后不弹出主窗口，直接后台运行")))

        self.sw_close_tray = ToggleSwitch()
        lsys.addWidget(row_widget(t("关闭主窗口时最小化到托盘"), self.sw_close_tray, t("关闭后保持后台感知，右键托盘可彻底退出")))

        h_sys_btns = QtWidgets.QHBoxLayout()
        btn_open_data = QtWidgets.QPushButton(t("打开配置与日志目录").replace("&", "&&"))
        btn_open_data.setObjectName("SecondaryBtn")
        btn_open_data.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        btn_open_data.clicked.connect(lambda: open_folder(DATA_DIR))
        btn_cam_perm = QtWidgets.QPushButton(t("Windows 相机隐私设置"))
        btn_cam_perm.setObjectName("SecondaryBtn")
        btn_cam_perm.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        btn_cam_perm.clicked.connect(open_camera_privacy_settings)
        self.lbl_sys_hint = QtWidgets.QLabel("")
        self.lbl_sys_hint.setObjectName("CardSub")
        self.lbl_sys_hint.setWordWrap(True)
        h_sys_btns.addWidget(btn_open_data, 0)
        h_sys_btns.addWidget(btn_cam_perm, 0)
        h_sys_btns.addWidget(self.lbl_sys_hint, 1)
        lsys.addLayout(h_sys_btns)
        v.addWidget(card_sys)

        v.addStretch(1)
        return self._wrap_scroll(inner)

    # ---------------- PAGE 3: EVENTS ----------------
    def _build_events_page(self) -> QtWidgets.QWidget:
        w = QtWidgets.QWidget()
        v = QtWidgets.QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(12)

        title_lbl = QtWidgets.QLabel(t("事件日志"))
        title_lbl.setObjectName("PageTitle")
        s = QtWidgets.QLabel(t("快照保存目录：{path}", path=str(CAPTURES_DIR)))
        s.setObjectName("PageSub")
        v.addWidget(title_lbl)
        v.addWidget(s)

        hb = QtWidgets.QHBoxLayout()
        btn_open_dir = QtWidgets.QPushButton(t("打开快照文件夹"))
        btn_open_dir.setObjectName("PrimaryBtn")
        btn_open_dir.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        btn_open_dir.clicked.connect(self._open_captures_dir)
        btn_open_data_ev = QtWidgets.QPushButton(t("打开配置/日志目录").replace("&", "&&"))
        btn_open_data_ev.setObjectName("SecondaryBtn")
        btn_open_data_ev.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        btn_open_data_ev.clicked.connect(lambda: open_folder(DATA_DIR))
        btn_refresh = QtWidgets.QPushButton(t("刷新记录"))
        btn_refresh.setObjectName("SecondaryBtn")
        btn_refresh.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        btn_refresh.clicked.connect(self._reload_events)
        btn_clear_ev = QtWidgets.QPushButton(t("清空日志"))
        btn_clear_ev.setObjectName("SecondaryBtn")
        btn_clear_ev.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        btn_clear_ev.clicked.connect(self._clear_events)
        hb.addWidget(btn_open_dir)
        hb.addWidget(btn_open_data_ev)
        hb.addWidget(btn_refresh)
        hb.addWidget(btn_clear_ev)
        hb.addStretch(1)
        v.addLayout(hb)

        self.list_events = QtWidgets.QListWidget()
        v.addWidget(self.list_events, 1)
        self._reload_events()
        return w

    # ---------------- TRAY & HOTKEYS ----------------
    def _build_tray(self) -> None:
        self.tray = QtWidgets.QSystemTrayIcon(make_tray_icon("teal"), self)
        self.tray.setToolTip(__app_name__)
        self._rebuild_tray_menu()
        self.tray.activated.connect(self._on_tray_activated)
        self.tray.show()

    def _rebuild_tray_menu(self) -> None:
        menu = QtWidgets.QMenu()
        menu.addAction(t("打开主界面")).triggered.connect(self._show_window)
        self.act_tray_toggle = menu.addAction(t("暂停安全感知"))
        self.act_tray_toggle.triggered.connect(self._toggle_master)

        sub_snz = menu.addMenu(t("临时小睡"))
        for mins in (5, 15, 30, 60):
            sub_snz.addAction(t("{mins} 分钟", mins=mins)).triggered.connect(lambda _=False, m=mins: self._snooze_minutes(m))
        sub_snz.addAction(t("立即恢复")).triggered.connect(lambda: self._snooze_minutes(0))

        menu.addAction(t("临时恢复显示 (Ctrl+Alt+B)")).triggered.connect(self._emergency_unblur)
        menu.addAction(t("打开快照目录")).triggered.connect(self._open_captures_dir)
        menu.addSeparator()
        menu.addAction(t("彻底退出")).triggered.connect(self._quit_app)
        self._tray_menu = menu
        self.tray.setContextMenu(menu)

    def _register_hotkeys(self) -> None:
        try:
            hwnd = int(self.winId())
            ctypes.windll.user32.RegisterHotKey(hwnd, HOTKEY_UNBLUR_ID, MOD_CONTROL | MOD_ALT, ord("B"))
            ctypes.windll.user32.RegisterHotKey(hwnd, HOTKEY_PAUSE_ID, MOD_CONTROL | MOD_ALT, ord("P"))
            try:
                if ctypes.windll.wtsapi32.WTSRegisterSessionNotification(ctypes.c_void_p(hwnd), NOTIFY_FOR_THIS_SESSION):
                    self._wts_registered = True
            except Exception:
                pass
            self._hk_filter = WindowsEventFilter(
                self._emergency_unblur,
                self._toggle_master,
                self._on_session_locked,
                self._on_session_unlocked,
            )
            QtWidgets.QApplication.instance().installNativeEventFilter(self._hk_filter)
        except Exception:
            pass

    def _unregister_hotkeys(self) -> None:
        try:
            hwnd = int(self.winId())
            ctypes.windll.user32.UnregisterHotKey(hwnd, HOTKEY_UNBLUR_ID)
            ctypes.windll.user32.UnregisterHotKey(hwnd, HOTKEY_PAUSE_ID)
            if self._wts_registered:
                ctypes.windll.wtsapi32.WTSUnRegisterSessionNotification(ctypes.c_void_p(hwnd))
                self._wts_registered = False
        except Exception:
            pass

    def _on_session_locked(self, reason: str = "lock") -> None:
        """Immediately release the IR camera on lock/sleep so Windows Hello Face works seamlessly."""
        was_locked = self._session_locked
        self._session_locked = True
        self._latest_vision = None
        self._latest_frame = None
        self._preview_blur_until = 0.0
        self.overlays.hide_all()
        self.privacy_engine.reset_timers()
        if self.camera.is_running:
            self.camera.release_fast(t("系统锁屏中 · 已释放摄像头"))
        elif not was_locked:
            self._on_camera_status_ui(t("系统锁屏中 · 已释放摄像头"), False)

    def _on_session_unlocked(self, reason: str = "unlock") -> None:
        """Schedule clean IR camera resume after Windows Hello finishes releasing the sensor."""
        if is_workstation_locked():
            return
        if not self._session_locked:
            return
        self._session_locked = False
        self._unlock_resume_at = time.monotonic() + 1.8
        self.privacy_engine.reset_timers()
        if self.cfg.master_enabled:
            self._on_camera_status_ui(t("解锁恢复中 · 即将重新启用摄像头..."), False)

    def _on_hello_started(self, reason: str = "") -> None:
        """Instantly yield the IR camera when Windows Hello / Passkey prompt appears."""
        if self._session_locked:
            return
        # Only infrared cameras conflict with Windows Hello biometric sensor; RGB cameras can stay active
        if hasattr(self, "camera") and self.camera is not None and self.camera.active_is_color:
            return
        now = time.monotonic()
        self._hello_started_at = now
        self._hello_resume_at = 0.0
        was_active = self._hello_active
        self._hello_active = True
        self._latest_vision = None
        self._latest_frame = None
        self._preview_blur_until = 0.0
        self.overlays.hide_all()
        self.privacy_engine.reset_timers()
        if self.camera.is_running:
            self.camera.release_fast(t("Windows Hello 验证中 · 已自动让出红外镜头"))
        elif not was_active:
            self._on_camera_status_ui(t("Windows Hello 验证中 · 已自动让出红外镜头"), False)

    def _on_hello_ended(self) -> None:
        """Schedule seamless IR camera recovery after Windows Hello prompt closes."""
        if not self._hello_active:
            return
        now = time.monotonic()
        # Keep brief minimum hold after CREATE in case the dialog is still transitioning to SHOW
        if (now - self._hello_started_at) < 0.45:
            return
        self._hello_active = False
        self._hello_resume_at = now + 1.2
        self.privacy_engine.reset_timers()
        if self.cfg.master_enabled and not self._session_locked:
            self._on_camera_status_ui(t("Windows Hello 已完成 · 即将恢复感知..."), False)

    def showEvent(self, event: QtGui.QShowEvent) -> None:
        super().showEvent(event)
        self._preview_page_active = (self.pages.currentIndex() == 2)
        if not self._icon_bound:
            self._icon_bound = True
            apply_win32_taskbar_icon(int(self.winId()), self._ico_path)

    def hideEvent(self, event: QtGui.QHideEvent) -> None:
        super().hideEvent(event)
        self._preview_page_active = False

    def _connect_core_signals(self) -> None:
        """Connect cross-thread signals once so live UI rebuilds never duplicate callbacks."""
        self.sig_vision_update.connect(self._on_vision_ui)
        self.sig_camera_status.connect(self._on_camera_status_ui)
        self.sig_event_added.connect(self._on_event_added)
        self.sig_toast.connect(self._show_toast)
        self.sig_async_msg.connect(self._on_async_msg)
        self.sig_pad_battery.connect(self._on_pad_battery_ui)

    def _bind_signals(self) -> None:
        for sw in [
            self.sw_presence, self.sw_pres_fade,
            self.sw_alert, self.sw_alert_look, self.sw_alert_badge, self.sw_alert_sound,
            self.sw_alert_owner,
            self.sw_guard, self.sw_guard_away,
            self.sw_smart, self.sw_smart_away,
            self.sw_wm,
            self.sw_cap, self.sw_cap_away_only, self.sw_cap_ir, self.sw_cap_toast, self.sw_cap_sound,
            self.sw_cap_rgb, self.sw_cap_adb,
            self.sw_pad_bat, self.sw_bat_low, self.sw_bat_chg_mute, self.sw_bat_offline,
            self.sw_bat_feishu, self.sw_bat_webhook, self.sw_bat_toast, self.sw_bat_sound,
            self.sw_fs_wh, self.sw_fa_ir, self.sw_custom_wh,
            self.sw_mirror, self.sw_adaptive_fps, self.sw_low_res_det, self.sw_sface_low,
            self.sw_start_min, self.sw_close_tray,
        ]:
            sw.toggled.connect(self._save_ui_to_config)
        self.sw_autostart.toggled.connect(self._on_autostart_toggled)
        self.cb_language.currentIndexChanged.connect(self._on_language_combo_changed)

        for cb in [
            self.cb_pres_action, self.cb_pres_mode, self.cb_alert_scope,
            self.cb_guard_int, self.cb_guard_mon,
            self.cb_smart_eff,
            self.cb_wm_mode, self.cb_snap_style, self.cb_rgb_dev, self.cb_rgb_burst, self.cb_adb_cam,
            self.cb_cam_source, self.cb_cam_fps, self.cb_pose_mode,
        ]:
            cb.currentIndexChanged.connect(self._save_ui_to_config)

        for sp in [
            self.sp_pres_delay, self.sp_pres_warn, self.sp_away_confirm,
            self.sp_alert_dwell, self.sp_guard_unblur, self.sp_guard_away_sec,
            self.sp_smart_delay, self.sp_smart_dim, self.sp_wm_op,
            self.sp_cap_sec, self.sp_cap_cd, self.sp_rgb_warm, self.sp_adb_warm,
            self.sp_bat_poll, self.sp_bat_thresh, self.sp_bat_repeat,
            self.sp_yaw_left, self.sp_yaw_right, self.sp_yaw_buf, self.sp_yaw_away,
        ]:
            sp.valueChanged.connect(self._save_ui_to_config)

        for ed in [
            self.ed_wm_text, self.ed_adb_ip, self.ed_adb_script,
            self.ed_fs_wh_url, self.ed_fs_wh_sec,
            self.ed_fa_id, self.ed_fa_sec,
            self.ed_wh_url, self.ed_wh_token,
        ]:
            ed.editingFinished.connect(self._save_ui_to_config)

        self._torch_save_timer = QtCore.QTimer(self)
        self._torch_save_timer.setSingleShot(True)
        self._torch_save_timer.setInterval(250)
        self._torch_save_timer.timeout.connect(self._save_ui_to_config)
        self.sl_ir_torch.valueChanged.connect(self._on_ir_torch_changed)

    def _refresh_conditional_ui(self) -> None:
        """Progressive disclosure: keep inactive sub-options collapsed and update live rule summary."""
        c = self.cfg
        self.card_pres._body_widget.setVisible(self.sw_presence.isChecked())  # type: ignore[attr-defined]
        self.card_ag._body_widget.setVisible(self.sw_alert.isChecked())  # type: ignore[attr-defined]
        self.card_sd._body_widget.setVisible(self.sw_smart.isChecked())  # type: ignore[attr-defined]
        self.card_tr._body_widget.setVisible(self.sw_cap.isChecked())  # type: ignore[attr-defined]
        self.card_local_rgb._body_widget.setVisible(self.sw_cap_rgb.isChecked())  # type: ignore[attr-defined]
        self.card_adb._body_widget.setVisible(self.sw_cap_adb.isChecked())  # type: ignore[attr-defined]
        self.row_snap_style.setVisible(self.sw_cap_ir.isChecked())
        self.card_pad_bat._body_widget.setVisible(self.sw_pad_bat.isChecked())  # type: ignore[attr-defined]
        self.card_fs._body_widget.setVisible(self.sw_fs_wh.isChecked())  # type: ignore[attr-defined]
        self.card_wh._body_widget.setVisible(self.sw_custom_wh.isChecked())  # type: ignore[attr-defined]

        self.row_pres_warn.setVisible(self.sw_pres_fade.isChecked())
        need_away = (
            self.cb_alert_scope.currentData() == "away_only"
            or (self.sw_cap.isChecked() and self.sw_cap_away_only.isChecked())
        )
        self.row_away_confirm.setVisible(need_away)
        self.box_shield_opts.setVisible(self.sw_guard.isChecked())
        self.row_guard_away_sec.setVisible(self.sw_guard_away.isChecked())
        self.box_wm_opts.setVisible(self.sw_wm.isChecked())
        self.row_smart_dim.setVisible(self.cb_smart_eff.currentData() == "dim")
        self.box_bat_low_opts.setVisible(self.sw_bat_low.isChecked())
        self.lbl_pad_battery.setVisible(self.sw_pad_bat.isChecked())

        # Update live pipeline summary banner on Page 1
        away_s = int(c.stranger_capture.away_confirm_sec)
        dwell_s = float(c.privacy_alert.trigger_dwell_sec)
        cap_s = float(c.stranger_capture.trigger_seconds)
        cd_s = int(c.stranger_capture.cooldown_seconds)
        acts = []
        if c.privacy_alert.enabled and c.privacy_guard.enabled:
            acts.append(t("全屏模糊"))
        if c.privacy_alert.enabled and c.privacy_alert.show_floating_badge:
            acts.append(t("边角视线图标"))
        if c.watermark.enabled and c.watermark.mode == "on_stranger":
            acts.append(t("屏幕水印"))
        cap_acts = []
        if c.stranger_capture.enabled:
            if c.stranger_capture.local_rgb_capture_enabled:
                cap_acts.append(t("本机高清彩照"))
            if c.stranger_capture.adb_capture_enabled:
                cap_acts.append(t("外置 ADB 拍照"))
            if c.stranger_capture.save_local_ir_snapshot:
                cap_acts.append(t("监测镜头快照"))
            if c.stranger_capture.feishu_webhook_enabled or c.stranger_capture.feishu_app_enabled:
                has_img = bool(c.stranger_capture.feishu_app_id.strip() and c.stranger_capture.feishu_app_secret.strip())
                cap_acts.append(t("飞书图文推送") if has_img else t("飞书卡片推送"))
            if c.stranger_capture.custom_webhook_enabled and c.stranger_capture.custom_webhook_url.strip():
                cap_acts.append(t("通用 Webhook"))
            if c.stranger_capture.desktop_toast_enabled:
                cap_acts.append(t("托盘通知"))

        if not c.stranger_capture.enabled:
            self.lbl_chain_summary.setText(t("当前联动：记录与通知已关闭，仅运行「安全感知」防护。"))
        else:
            prefix = t("离席 ≥ {sec} 秒后，", sec=away_s) if c.stranger_capture.only_when_away else t("全天候监测：")
            guard_txt = t("他人注视 {sec:.1f} 秒 → {acts}；", sec=dwell_s, acts=" + ".join(acts)) if acts else ""
            rec_txt = t(
                "注视达 {sec:.1f} 秒 → {acts}（冷却 {cd} 秒）",
                sec=cap_s,
                acts=" + ".join(cap_acts) if cap_acts else t("事件日志"),
                cd=cd_s,
            )
            self.lbl_chain_summary.setText(t("当前联动：{prefix}{guard}{rec}", prefix=prefix, guard=guard_txt, rec=rec_txt))

        if c.presence.enabled and c.presence.action == "lock" and c.stranger_capture.enabled and c.stranger_capture.only_when_away:
            self.lbl_chain_hint.setText(
                t("提示：Presence 设为「锁定屏幕」时，锁屏后将释放红外镜头供 Windows Hello 使用；如需离席后持续值守拍照，建议将离席动作改为「调暗屏幕」。")
            )
            self.lbl_chain_hint.show()
        else:
            self.lbl_chain_hint.hide()

    def _populate_camera_sources(self) -> None:
        """Populate monitoring & secondary RGB capture camera combos from a single device discovery pass."""
        devices: List[CameraDevice] = enumerate_cameras()

        self.cb_cam_source.blockSignals(True)
        try:
            self.cb_cam_source.clear()
            self.cb_cam_source.addItem(t("自动选择（优先红外，无红外自动切换普通镜头）"), ("auto", ""))
            for dev in devices:
                self.cb_cam_source.addItem(dev.label, (dev.source_mode, dev.device_id))
            cur_key = (self.cfg.camera.source_mode, self.cfg.camera.device_id)
            idx = self.cb_cam_source.findData(cur_key)
            if idx < 0 and cur_key != ("auto", ""):
                self.cb_cam_source.addItem(t("[已保存] {mode}: {dev}", mode=cur_key[0], dev=cur_key[1] or t("默认")), cur_key)
                idx = self.cb_cam_source.count() - 1
            if idx >= 0:
                self.cb_cam_source.setCurrentIndex(idx)
        finally:
            self.cb_cam_source.blockSignals(False)

        if hasattr(self, "cb_rgb_dev"):
            self.cb_rgb_dev.blockSignals(True)
            try:
                self.cb_rgb_dev.clear()
                self.cb_rgb_dev.addItem(t("自动选择本机彩色 RGB 摄像头"), "auto")
                for dev in devices:
                    if dev.source_mode == "color":
                        self.cb_rgb_dev.addItem(dev.label, f"color:{dev.device_id}")
                    elif dev.source_mode == "opencv":
                        self.cb_rgb_dev.addItem(dev.label, f"opencv:{dev.device_id}")
                cur_rgb = (self.cfg.stranger_capture.local_rgb_device or "auto").strip() or "auto"
                r_idx = self.cb_rgb_dev.findData(cur_rgb)
                if r_idx < 0 and cur_rgb != "auto":
                    self.cb_rgb_dev.addItem(t("[已保存] {dev}", dev=cur_rgb), cur_rgb)
                    r_idx = self.cb_rgb_dev.count() - 1
                if r_idx >= 0:
                    self.cb_rgb_dev.setCurrentIndex(r_idx)
            finally:
                self.cb_rgb_dev.blockSignals(False)

    def _refresh_camera_sources(self) -> None:
        self._populate_camera_sources()

    def _set_combo_data(self, cb: QtWidgets.QComboBox, val) -> None:
        idx = cb.findData(val)
        if idx >= 0:
            cb.setCurrentIndex(idx)

    def _sync_ui_from_config(self) -> None:
        self._loading_ui = True
        try:
            c = self.cfg
            self.sw_presence.setChecked(c.presence.enabled)
            self._set_combo_data(self.cb_pres_action, c.presence.action)
            self.sp_pres_delay.setValue(int(c.presence.lock_delay_sec))
            self._set_combo_data(self.cb_pres_mode, c.presence.detection_mode)
            self.sw_pres_fade.setChecked(c.presence.fade_before_lock)
            self.sp_pres_warn.setValue(int(c.presence.warning_sec))

            self.sw_alert.setChecked(c.privacy_alert.enabled)
            self._set_combo_data(self.cb_alert_scope, c.privacy_alert.trigger_scope)
            self.sp_away_confirm.setValue(int(c.stranger_capture.away_confirm_sec))
            self.sp_alert_dwell.setValue(float(c.privacy_alert.trigger_dwell_sec))
            self.sp_guard_unblur.setValue(float(c.privacy_guard.unblur_delay_sec))
            self.sw_alert_look.setChecked(c.privacy_alert.require_looking_at_screen)
            self.sw_alert_badge.setChecked(c.privacy_alert.show_floating_badge)
            self.sw_alert_sound.setChecked(c.privacy_alert.play_sound)
            self.sw_alert_owner.setChecked(c.privacy_alert.use_owner_recognition)

            self.sw_guard.setChecked(c.privacy_guard.enabled)
            self.sw_guard_away.setChecked(c.privacy_guard.blur_on_look_away)
            self.sp_guard_away_sec.setValue(float(c.privacy_guard.look_away_delay_sec))
            self._set_combo_data(self.cb_guard_int, c.privacy_guard.blur_intensity)
            self._set_combo_data(self.cb_guard_mon, c.privacy_guard.target_monitors)

            self.sw_smart.setChecked(c.smart_display.enabled)
            self._set_combo_data(self.cb_smart_eff, c.smart_display.effect)
            self.sp_smart_delay.setValue(int(c.smart_display.start_delay_sec))
            self.sp_smart_dim.setValue(int(c.smart_display.dim_percent))
            self.sw_smart_away.setChecked(c.smart_display.blur_all_when_away)
            self.sp_yaw_left.setValue(float(c.smart_display.left_yaw_threshold_deg))
            self.sp_yaw_right.setValue(float(c.smart_display.right_yaw_threshold_deg))
            self.sp_yaw_buf.setValue(float(c.smart_display.boundary_buffer_deg))
            self.sp_yaw_away.setValue(float(c.smart_display.away_yaw_threshold_deg))

            self.sw_wm.setChecked(c.watermark.enabled)
            self._set_combo_data(self.cb_wm_mode, c.watermark.mode)
            self.ed_wm_text.setText(c.watermark.text)
            self.sp_wm_op.setValue(int(c.watermark.opacity_percent))

            sc = c.stranger_capture
            self.sw_cap.setChecked(sc.enabled)
            self.sw_cap_away_only.setChecked(sc.only_when_away)
            self.sp_cap_sec.setValue(float(sc.trigger_seconds))
            self.sp_cap_cd.setValue(int(sc.cooldown_seconds))
            self.sw_cap_ir.setChecked(sc.save_local_ir_snapshot)
            self._set_combo_data(self.cb_snap_style, sc.local_snapshot_style)
            self.sw_cap_toast.setChecked(sc.desktop_toast_enabled)
            self.sw_cap_sound.setChecked(sc.sound_alert_enabled)
            self.sw_cap_rgb.setChecked(sc.local_rgb_capture_enabled)
            self._set_combo_data(self.cb_rgb_dev, sc.local_rgb_device)
            self.sp_rgb_warm.setValue(int(sc.local_rgb_warmup_ms))
            self._set_combo_data(self.cb_rgb_burst, int(sc.local_rgb_burst_count))
            self.sw_cap_adb.setChecked(sc.adb_capture_enabled)
            self._set_combo_data(self.cb_adb_cam, sc.adb_camera)
            self.ed_adb_ip.setText(sc.adb_pad_ip)
            self.sp_adb_warm.setValue(int(sc.adb_warmup_ms))
            self.ed_adb_script.setText(sc.adb_script_path)

            self.sw_fs_wh.setChecked(sc.feishu_webhook_enabled or sc.feishu_app_enabled)
            self.ed_fs_wh_url.setText(sc.feishu_webhook_url)
            self.ed_fs_wh_sec.setText(sc.feishu_webhook_secret)
            self.ed_fa_id.setText(sc.feishu_app_id)
            self.ed_fa_sec.setText(sc.feishu_app_secret)
            self.sw_fa_ir.setChecked(sc.feishu_send_ir_fallback)
            self.sw_custom_wh.setChecked(sc.custom_webhook_enabled)
            self.ed_wh_url.setText(sc.custom_webhook_url)
            self.ed_wh_token.setText(sc.custom_webhook_token)

            pb = c.pad_battery
            self.sw_pad_bat.setChecked(pb.enabled)
            self.sp_bat_poll.setValue(int(pb.poll_interval_min))
            self.sw_bat_low.setChecked(pb.low_alert_enabled)
            self.sp_bat_thresh.setValue(int(pb.low_threshold_percent))
            self.sp_bat_repeat.setValue(int(pb.repeat_interval_min))
            self.sw_bat_chg_mute.setChecked(pb.suppress_while_charging)
            self.sw_bat_offline.setChecked(pb.offline_alert_enabled)
            self.sw_bat_feishu.setChecked(pb.notify_feishu)
            self.sw_bat_webhook.setChecked(pb.notify_webhook)
            self.sw_bat_toast.setChecked(pb.notify_toast)
            self.sw_bat_sound.setChecked(pb.notify_sound)

            self.sw_mirror.setChecked(c.camera.mirror_preview)
            self._set_combo_data(self.cb_cam_source, (c.camera.source_mode, c.camera.device_id))
            self.sl_ir_torch.setValue(max(0, min(100, int(c.camera.ir_torch_percent))))
            self._update_ir_torch_label(self.sl_ir_torch.value())
            self.row_ir_torch.setVisible(c.camera.source_mode not in ("color", "opencv"))
            fps_opt = c.camera.fps if c.camera.fps in (12, 8, 5) else 12
            self._set_combo_data(self.cb_cam_fps, fps_opt)
            self.sw_adaptive_fps.setChecked(c.camera.adaptive_fps)
            self.sw_low_res_det.setChecked(c.camera.low_res_detect)
            self._set_combo_data(self.cb_pose_mode, c.camera.head_pose_mode)
            self.sw_sface_low.setChecked(c.camera.sface_low_freq)
            self._set_combo_data(self.cb_language, c.language)
            self.sw_autostart.setChecked(is_autostart_enabled())
            self.sw_start_min.setChecked(c.start_minimized)
            self.sw_close_tray.setChecked(c.minimize_to_tray)
            self._refresh_language_button()
            self._update_owner_label()
            self._refresh_master_buttons()
            self._refresh_conditional_ui()
        finally:
            self._loading_ui = False

    def _save_ui_to_config(self) -> None:
        if getattr(self, "_loading_ui", False):
            return
        c = self.cfg
        c.presence.enabled = self.sw_presence.isChecked()
        c.presence.action = str(self.cb_pres_action.currentData())
        c.presence.lock_delay_sec = int(self.sp_pres_delay.value())
        c.presence.detection_mode = str(self.cb_pres_mode.currentData())
        c.presence.fade_before_lock = self.sw_pres_fade.isChecked()
        c.presence.warning_sec = int(self.sp_pres_warn.value())

        c.privacy_alert.enabled = self.sw_alert.isChecked()
        c.privacy_alert.trigger_scope = str(self.cb_alert_scope.currentData())
        c.privacy_alert.trigger_dwell_sec = float(self.sp_alert_dwell.value())
        c.privacy_alert.leave_hold_sec = max(1, int(round(float(self.sp_guard_unblur.value()))))
        c.privacy_alert.require_looking_at_screen = self.sw_alert_look.isChecked()
        c.privacy_alert.show_floating_badge = self.sw_alert_badge.isChecked()
        c.privacy_alert.play_sound = self.sw_alert_sound.isChecked()
        c.privacy_alert.use_owner_recognition = self.sw_alert_owner.isChecked()
        c.privacy_alert.solo_stranger_triggers = True

        c.privacy_guard.enabled = self.sw_guard.isChecked()
        c.privacy_guard.blur_on_stranger = True
        c.privacy_guard.blur_on_look_away = self.sw_guard_away.isChecked()
        c.privacy_guard.look_away_delay_sec = float(self.sp_guard_away_sec.value())
        c.privacy_guard.blur_intensity = str(self.cb_guard_int.currentData())
        c.privacy_guard.target_monitors = str(self.cb_guard_mon.currentData())
        c.privacy_guard.unblur_delay_sec = float(self.sp_guard_unblur.value())

        c.smart_display.enabled = self.sw_smart.isChecked()
        c.smart_display.effect = str(self.cb_smart_eff.currentData())
        c.smart_display.start_delay_sec = int(self.sp_smart_delay.value())
        c.smart_display.dim_percent = int(self.sp_smart_dim.value())
        c.smart_display.blur_all_when_away = self.sw_smart_away.isChecked()
        c.smart_display.left_yaw_threshold_deg = float(self.sp_yaw_left.value())
        c.smart_display.right_yaw_threshold_deg = float(self.sp_yaw_right.value())
        c.smart_display.boundary_buffer_deg = float(self.sp_yaw_buf.value())
        c.smart_display.away_yaw_threshold_deg = float(self.sp_yaw_away.value())

        c.watermark.enabled = self.sw_wm.isChecked()
        c.watermark.mode = str(self.cb_wm_mode.currentData())
        c.watermark.text = self.ed_wm_text.text().strip() or "内部资料 · {time}"
        c.watermark.opacity_percent = int(self.sp_wm_op.value())

        sc = c.stranger_capture
        sc.enabled = self.sw_cap.isChecked()
        sc.only_when_away = self.sw_cap_away_only.isChecked()
        sc.away_confirm_sec = int(self.sp_away_confirm.value())
        sc.trigger_seconds = float(self.sp_cap_sec.value())
        sc.cooldown_seconds = int(self.sp_cap_cd.value())
        sc.save_local_ir_snapshot = self.sw_cap_ir.isChecked()
        sc.local_snapshot_style = str(self.cb_snap_style.currentData() or "marked")
        sc.desktop_toast_enabled = self.sw_cap_toast.isChecked()
        sc.sound_alert_enabled = self.sw_cap_sound.isChecked()
        sc.local_rgb_capture_enabled = self.sw_cap_rgb.isChecked()
        sc.local_rgb_device = str(self.cb_rgb_dev.currentData() or "auto")
        sc.local_rgb_warmup_ms = int(self.sp_rgb_warm.value())
        sc.local_rgb_burst_count = int(self.cb_rgb_burst.currentData() or 1)
        sc.adb_capture_enabled = self.sw_cap_adb.isChecked()
        sc.adb_camera = str(self.cb_adb_cam.currentData())
        sc.adb_pad_ip = self.ed_adb_ip.text().strip()
        sc.adb_warmup_ms = int(self.sp_adb_warm.value())
        sc.adb_script_path = self.ed_adb_script.text().strip()

        sc.feishu_webhook_enabled = self.sw_fs_wh.isChecked()
        sc.feishu_webhook_url = self.ed_fs_wh_url.text().strip()
        sc.feishu_webhook_secret = self.ed_fs_wh_sec.text().strip()
        sc.feishu_app_enabled = False
        sc.feishu_app_id = self.ed_fa_id.text().strip()
        sc.feishu_app_secret = self.ed_fa_sec.text().strip()
        sc.feishu_send_ir_fallback = self.sw_fa_ir.isChecked()
        sc.custom_webhook_enabled = self.sw_custom_wh.isChecked()
        sc.custom_webhook_url = self.ed_wh_url.text().strip()
        sc.custom_webhook_token = self.ed_wh_token.text().strip()

        pb = c.pad_battery
        pb.enabled = self.sw_pad_bat.isChecked()
        pb.poll_interval_min = int(self.sp_bat_poll.value())
        pb.low_alert_enabled = self.sw_bat_low.isChecked()
        pb.low_threshold_percent = int(self.sp_bat_thresh.value())
        pb.repeat_interval_min = int(self.sp_bat_repeat.value())
        pb.suppress_while_charging = self.sw_bat_chg_mute.isChecked()
        pb.offline_alert_enabled = self.sw_bat_offline.isChecked()
        pb.notify_feishu = self.sw_bat_feishu.isChecked()
        pb.notify_webhook = self.sw_bat_webhook.isChecked()
        pb.notify_toast = self.sw_bat_toast.isChecked()
        pb.notify_sound = self.sw_bat_sound.isChecked()

        c.camera.mirror_preview = self.sw_mirror.isChecked()
        src_data = self.cb_cam_source.currentData()
        if isinstance(src_data, tuple) and len(src_data) == 2:
            c.camera.source_mode = str(src_data[0])
            c.camera.device_id = str(src_data[1])
        c.camera.ir_torch_percent = max(0, min(100, int(self.sl_ir_torch.value())))
        c.camera.fps = int(self.cb_cam_fps.currentData() or 12)
        c.camera.adaptive_fps = self.sw_adaptive_fps.isChecked()
        c.camera.low_res_detect = self.sw_low_res_det.isChecked()
        c.camera.head_pose_mode = str(self.cb_pose_mode.currentData() or "auto")
        c.camera.sface_low_freq = self.sw_sface_low.isChecked()
        c.start_minimized = self.sw_start_min.isChecked()
        c.minimize_to_tray = self.sw_close_tray.isChecked()
        self.row_ir_torch.setVisible(c.camera.source_mode not in ("color", "opencv"))
        if hasattr(self, "camera") and self.camera is not None:
            self.camera.fps = c.camera.fps
            if not c.camera.adaptive_fps:
                self.camera.set_effective_fps(float(c.camera.fps))
                self._last_eff_fps = float(c.camera.fps)
            self.camera.set_source(c.camera.source_mode, c.camera.device_id)
        save_config(c)
        self._refresh_conditional_ui()
        self._apply_pad_battery_ui()
        if hasattr(self, "pad_battery_monitor") and self.pad_battery_monitor is not None:
            just_enabled = pb.enabled and not self._last_bat_enabled
            ip_changed = pb.enabled and (sc.adb_pad_ip != self._last_bat_ip)
            self._last_bat_enabled = pb.enabled
            self._last_bat_ip = sc.adb_pad_ip
            if just_enabled or ip_changed:
                self.pad_battery_monitor.trigger_poll_now()
            else:
                self.pad_battery_monitor.notify_config_changed()
        vis = self._latest_vision
        self.yaw_gauge.set_values(
            vis.primary_yaw_deg if vis else c.smart_display.center_yaw_deg,
            c.smart_display.center_yaw_deg,
            c.smart_display.left_yaw_threshold_deg,
            c.smart_display.right_yaw_threshold_deg,
            c.smart_display.away_yaw_threshold_deg,
            bool(vis and vis.user_present),
            c.smart_display.boundary_buffer_deg,
        )

    def _update_ir_torch_label(self, val: int) -> None:
        self.lbl_ir_torch_val.setText(t("关闭") if val <= 0 else f"{val}%")

    def _on_ir_torch_changed(self, val: int) -> None:
        val = max(0, min(100, int(val)))
        self._update_ir_torch_label(val)
        if getattr(self, "_loading_ui", False):
            return
        self.cfg.camera.ir_torch_percent = val
        if hasattr(self, "camera") and self.camera is not None:
            self.camera.set_torch_percent(val)
        self._torch_save_timer.start()

    # ---------------- RUNTIME PIPELINE ----------------
    def _on_camera_frame(self, frame: IrFrame) -> None:
        if not self.cfg.master_enabled or self._session_locked or self._hello_active:
            return
        vision = self.vision_engine.process(
            frame.enhanced,
            self.cfg,
            frame.timestamp,
            preview_active=self._preview_page_active,
            bgr_frame=frame.bgr,
        )
        self.sig_vision_update.emit(frame, vision)

    def _on_vision_ui(self, frame: IrFrame, vision: VisionResult) -> None:
        self._latest_frame = frame
        self._latest_vision = vision
        self._frame_count += 1
        now = time.monotonic()
        if now - self._fps_ts >= 1.0:
            self._measured_fps = self._frame_count / max(0.01, now - self._fps_ts)
            self._frame_count = 0
            self._fps_ts = now

        if self.isVisible() and self.pages.currentIndex() == 2:
            self.row_ir_torch.setVisible((not frame.is_color) and (frame.torch_supported or self.cfg.camera.source_mode in ("auto", "ir")))
            preview_src = frame.bgr if frame.bgr is not None else frame.gray
            ann = render_annotated_preview(preview_src, vision, self.cfg, mirror=self.cfg.camera.mirror_preview)
            rgb = cv2.cvtColor(ann, cv2.COLOR_BGR2RGB)
            h, w, ch = rgb.shape
            qimg = QtGui.QImage(rgb.data, w, h, ch * w, QtGui.QImage.Format.Format_RGB888).copy()
            cr = self.lbl_preview.contentsRect().size()
            dpr = float(self.lbl_preview.devicePixelRatioF() or 1.0)
            target_sz = QtCore.QSize(
                max(1, int(cr.width() * dpr)),
                max(1, int(cr.height() * dpr)),
            )
            pix = QtGui.QPixmap.fromImage(qimg).scaled(
                target_sz,
                QtCore.Qt.AspectRatioMode.KeepAspectRatio,
                QtCore.Qt.TransformationMode.SmoothTransformation,
            )
            pix.setDevicePixelRatio(dpr)
            self.lbl_preview.setPixmap(pix)
            lum_txt = t("模式: 彩色 RGB") if frame.is_color else t("亮度: {val}/1023", val=frame.raw_mean10)
            self.lbl_fps_info.setText(
                t("FPS: {fps:.1f}  |  推理: {ms:.1f} ms  |  {lum}", fps=self._measured_fps, ms=vision.inference_ms, lum=lum_txt)
            )
            backend_lbl = {
                "fused": "3D-PnP+6DRepNet",
                "pnp3d": t("仅 3D-PnP"),
                "repnet6d": "6DRepNet",
                "5pt": t("5点省电"),
            }.get(vision.pose_backend, vision.pose_backend)
            dw, dh = vision.detect_size
            eff_tag = t("（节能降频）") if (self.cfg.camera.adaptive_fps and self._last_eff_fps < self.cfg.camera.fps - 0.5) else ""
            self.lbl_perf_status.setText(
                t(
                    "当前算力：{fps:.1f} FPS{eff} · {dw}×{dh} 检测 · {backend} · {ms:.1f} ms",
                    fps=self._measured_fps,
                    eff=eff_tag,
                    dw=dw,
                    dh=dh,
                    backend=backend_lbl,
                    ms=vision.inference_ms,
                )
            )
            self.yaw_gauge.set_values(
                vision.primary_yaw_deg,
                self.cfg.smart_display.center_yaw_deg,
                self.cfg.smart_display.left_yaw_threshold_deg,
                self.cfg.smart_display.right_yaw_threshold_deg,
                self.cfg.smart_display.away_yaw_threshold_deg,
                vision.user_present,
                self.cfg.smart_display.boundary_buffer_deg,
            )

    def _on_state_tick(self) -> None:
        now = time.monotonic()

        # Backup lock / secure-desktop watchdog (belt-and-suspenders alongside WTS_SESSION_LOCK)
        locked_now = is_workstation_locked()
        if locked_now or now < self._lock_pending_until:
            if not self._session_locked or self.camera.is_running:
                self._on_session_locked("watchdog")
            self.radar.update_tracking("gray", False, None, 0.0, [])
            self.lbl_radar_title.setText(t("系统已锁屏"))
            self.lbl_radar_detail.setText(t("已释放摄像头，支持 Windows Hello"))
            if self._tray_color != "gray":
                self._tray_color = "gray"
                self.tray.setIcon(make_tray_icon("gray"))
            self.tray.setToolTip(f"{__app_name__} — {t('系统已锁屏')}")
            return
        elif self._session_locked:
            self._on_session_unlocked("watchdog")

        # Backup Windows Hello / Passkey prompt check (catches missed events & guarantees clean auto-resume)
        hello_now = (not self.camera.active_is_color) and self._hello_watcher.is_windows_hello_active()
        if hello_now:
            if not self._hello_active or self.camera.is_running:
                self._on_hello_started("watchdog")
            if self.isVisible():
                self.radar.update_tracking("gray", False, None, 0.0, [])
                self.lbl_radar_title.setText(t("Windows Hello 验证中"))
                self.lbl_radar_detail.setText(t("已自动让出红外摄像头，验证完成后自动恢复"))
            if self._tray_color != "gray":
                self._tray_color = "gray"
                self.tray.setIcon(make_tray_icon("gray"))
            self.tray.setToolTip(f"{__app_name__} — {t('Windows Hello 验证中')}")
            return
        elif self._hello_active:
            if (now - self._hello_started_at) >= 0.75:
                self._on_hello_ended()
            else:
                return

        if now < self._preview_blur_until:
            test_state = PrivacyTickState(
                status_color="red",
                status_title=t("正在预览模糊（3秒自动恢复）"),
                status_detail=t("按 Ctrl+Alt+B 可立即取消"),
            )
            for m in self.monitors:
                test_state.monitor_commands[m.index] = MonitorOverlayCommand(
                    mode="blur",
                    intensity=self.cfg.privacy_guard.blur_intensity,
                    reason="Screen Shield",
                )
            self.overlays.apply(test_state, self.cfg)
            return

        vis = self._latest_vision
        if vis is not None and (now - vis.timestamp) > 2.5:
            vis = None

        st = self.privacy_engine.update(vis, self.cfg)
        self._latest_state = st

        if st.is_snoozed and self.camera.is_running:
            self.camera.stop()
        elif (
            not st.is_snoozed
            and self.cfg.master_enabled
            and not self._session_locked
            and not self._hello_active
            and now >= self._unlock_resume_at
            and now >= self._hello_resume_at
            and not self.camera.is_running
        ):
            self.camera.start()

        # Execute deferred Presence actions cleanly (release IR camera FIRST before locking!)
        if st.pending_presence_action:
            act = st.pending_presence_action
            delay = max(3.0, float(self.cfg.presence.lock_delay_sec))
            if act == "lock":
                self._lock_pending_until = time.monotonic() + 1.5
                self._on_session_locked("presence_lock")
                append_event("presence_action", f"离开 {delay:.0f}s · 已自动锁定 Windows 屏幕")
                QtCore.QTimer.singleShot(180, lambda: execute_presence_action("lock"))
                return
            else:
                msg = execute_presence_action(act)
                append_event("presence_action", f"离开 {delay:.0f}s · {msg}")

        self.overlays.apply(st, self.cfg)

        if st.should_trigger_capture and self._latest_frame is not None and self._latest_vision is not None:
            cap_src = self._latest_frame.bgr if self._latest_frame.bgr is not None else self._latest_frame.enhanced
            ann = render_annotated_preview(
                cap_src,
                self._latest_vision,
                self.cfg,
                mirror=self.cfg.camera.mirror_preview,
            )
            self.notifier.trigger_stranger_capture(
                self.cfg.stranger_capture,
                st.capture_dwell_sec if st.capture_dwell_sec > 0 else st.stranger_dwell_sec,
                st.stranger_direction or "正后方",
                len(self._latest_vision.faces),
                cap_src,
                ann,
                active_is_color=self._latest_frame.is_color,
            )

        # Adaptive background FPS scheduler (4 FPS when calm & minimized; instant full FPS on events/preview/smart display)
        base_fps = float(max(3, min(30, int(self.cfg.camera.fps))))
        if self._last_user_present is not None and st.user_present != self._last_user_present:
            self._high_fps_hold_until = now + 3.0
        self._last_user_present = st.user_present
        if vis is not None and (vis.strangers_all or st.stranger_dwell_sec > 0.0):
            self._high_fps_hold_until = now + 4.0

        preview_visible = self.isVisible() and self.pages.currentIndex() == 2
        self._preview_page_active = preview_visible
        if self.cfg.camera.adaptive_fps:
            need_high = (
                preview_visible
                or (self.cfg.smart_display.enabled and st.user_present)
                or (now < self._high_fps_hold_until)
            )
            target_eff_fps = base_fps if need_high else min(base_fps, 4.0)
        else:
            target_eff_fps = base_fps
        if abs(target_eff_fps - self._last_eff_fps) > 0.25:
            self._last_eff_fps = target_eff_fps
            self.camera.set_effective_fps(target_eff_fps)

        # Skip UI widget & radar repaints completely while minimized/hidden in tray
        if self.isVisible():
            user_xyr: Optional[Tuple[float, float, float]] = None
            strangers_xyr: List[Tuple[float, float, float, bool]] = []
            yaw_deg = 0.0
            if vis is not None and vis.width > 0 and vis.height > 0:
                w, h = float(vis.width), float(vis.height)
                if vis.primary_face is not None:
                    pf = vis.primary_face
                    nx = (w * 0.5 - pf.center_x) / (w * 0.42)
                    ny = (pf.center_y - h * 0.5) / (h * 0.42)
                    sc = math.sqrt(max(1.0, pf.area) / (w * h * 0.045))
                    user_xyr = (nx, ny, sc)
                    yaw_deg = vis.primary_yaw_deg - float(self.cfg.smart_display.center_yaw_deg)
                for sf in vis.strangers_all:
                    sx = (w * 0.5 - sf.center_x) / (w * 0.42)
                    sy = (sf.center_y - h * 0.5) / (h * 0.42)
                    ss = math.sqrt(max(1.0, sf.area) / (w * h * 0.045))
                    strangers_xyr.append((sx, sy, ss, sf.is_looking))

            self.radar.update_tracking(st.status_color, st.user_present, user_xyr, yaw_deg, strangers_xyr)
            self.lbl_radar_title.setText(st.status_title)
            self.lbl_radar_detail.setText(st.status_detail)

            rel_yaw_disp = (vis.primary_yaw_deg - float(self.cfg.smart_display.center_yaw_deg)) if vis else 0.0
            if st.focused_monitor_indices:
                if len(st.focused_monitor_indices) == 1:
                    idx = st.focused_monitor_indices[0]
                    lbl = self.monitors[idx].label if 0 <= idx < len(self.monitors) else str(idx)
                    self.lbl_smart_mon.setText(
                        t("当前注视屏幕：{lbl}（Yaw {yaw:+.1f}°）", lbl=lbl, yaw=rel_yaw_disp)
                    )
                else:
                    names = [self.monitors[i].short_name for i in st.focused_monitor_indices if 0 <= i < len(self.monitors)]
                    self.lbl_smart_mon.setText(
                        t("当前注视屏幕：{names}（边缘缓冲 · Yaw {yaw:+.1f}°）", names=" + ".join(names), yaw=rel_yaw_disp)
                    )
            else:
                self.lbl_smart_mon.setText(t("当前注视屏幕：未注视 / 已离开"))

        if st.status_color != self._tray_color:
            self._tray_color = st.status_color
            self.tray.setIcon(make_tray_icon(st.status_color))
        self.tray.setToolTip(f"{__app_name__} — {st.status_title}")

    def _on_language_combo_changed(self) -> None:
        if getattr(self, "_loading_ui", False):
            return
        lang = str(self.cb_language.currentData() or "auto")
        self._apply_language_change(lang)

    def _on_autostart_toggled(self, checked: bool) -> None:
        if getattr(self, "_loading_ui", False):
            return
        ok, msg = set_autostart(bool(checked))
        self.lbl_sys_hint.setText(msg)
        if not ok:
            self._loading_ui = True
            try:
                self.sw_autostart.setChecked(is_autostart_enabled())
            finally:
                self._loading_ui = False

    def _on_camera_status_ui(self, text: str, ok: bool) -> None:
        self._cam_ok = ok
        self.lbl_cam_status.setText(text)
        self._apply_cam_status_color()

    # ---------------- ACTIONS ----------------
    def _switch_page(self, idx: int) -> None:
        self.pages.setCurrentIndex(idx)
        self._preview_page_active = self.isVisible() and (idx == 2)
        for i, b in enumerate(self.nav_buttons):
            b.setProperty("active", i == idx)
            b.style().unpolish(b)
            b.style().polish(b)
        if idx == 3:
            self._reload_events()

    def _toggle_master(self) -> None:
        if self._latest_state.is_snoozed:
            self.privacy_engine.cancel_snooze()
            self.cfg.master_enabled = True
        else:
            self.cfg.master_enabled = not self.cfg.master_enabled
        save_config(self.cfg)
        self.privacy_engine.reset_timers()
        if self.cfg.master_enabled:
            self.camera.start()
        else:
            self.camera.stop()
            self.overlays.hide_all()
        self._refresh_master_buttons()

    def _snooze_minutes(self, mins: int) -> None:
        if mins <= 0:
            self.privacy_engine.cancel_snooze()
            self.cfg.master_enabled = True
            self.camera.start()
        else:
            self.privacy_engine.snooze_for_minutes(mins)
            self.overlays.hide_all()
            self.camera.stop()
        save_config(self.cfg)
        self._refresh_master_buttons()

    def _refresh_master_buttons(self) -> None:
        active = self.cfg.master_enabled and not self._latest_state.is_snoozed
        self.btn_master.setText(t("暂停感知") if active else t("启用感知"))
        self.act_tray_toggle.setText(t("暂停安全感知") if active else t("恢复安全感知"))

    def _emergency_unblur(self) -> None:
        self._preview_blur_until = 0.0
        self.privacy_engine.trigger_emergency_unblur(10.0)
        self.overlays.hide_all()
        self._show_toast(t("已紧急解除模糊"), t("屏幕保护已临时暂停 10 秒"))

    def _preview_blur_3s(self) -> None:
        self._preview_blur_until = time.monotonic() + 3.0

    def _enroll_owner(self) -> None:
        if self._latest_frame is None:
            QtWidgets.QMessageBox.warning(self, t("无法录入"), t("尚未收到摄像头画面，请确认感知处于启用状态。"))
            return
        src_img = self._latest_frame.bgr if self._latest_frame.bgr is not None else self._latest_frame.enhanced
        ok, msg, _cnt = self.vision_engine.enroll_owner_from_frame(src_img, replace=False)
        self._update_owner_label()
        if ok:
            append_event("owner_enroll", msg)
            QtWidgets.QMessageBox.information(self, t("本人特征录入成功"), msg)
        else:
            QtWidgets.QMessageBox.warning(self, t("本人特征录入失败"), msg)

    def _clear_owner(self) -> None:
        self.vision_engine.clear_owner_embeddings()
        self._update_owner_label()

    def _update_owner_label(self) -> None:
        cnt = self.vision_engine.owner_sample_count
        if not self.vision_engine.has_recognizer:
            self.lbl_owner_status.setText(t("未找到人脸识别模型文件"))
        elif cnt == 0:
            self.lbl_owner_status.setText(t("尚未录入本人特征（当前默认使用多人注视检测）"))
        else:
            self.lbl_owner_status.setText(t("已录入本人特征：{cnt} 组样本（可在「安全感知」启用本人身份识别）", cnt=cnt))

    def _calibrate_center_yaw(self) -> None:
        if self._latest_vision is None or not self._latest_vision.user_present:
            QtWidgets.QMessageBox.warning(self, t("校准提示"), t("当前未检测到您的人脸，请正视主屏后重试。"))
            return
        self.cfg.smart_display.center_yaw_deg = round(self._latest_vision.primary_yaw_deg, 2)
        save_config(self.cfg)
        QtWidgets.QMessageBox.information(
            self,
            t("正中基准已更新"),
            t("已将当前头部偏航角 {yaw:+.1f}° 设为中屏正中 0°。", yaw=self.cfg.smart_display.center_yaw_deg),
        )

    def _check_glance_conflict(self) -> None:
        try:
            out = subprocess.check_output(
                ["tasklist", "/FI", "IMAGENAME eq Glance.exe"],
                text=True,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
            )
            if "Glance.exe" in out:
                self.conflict_bar.show()
        except Exception:
            pass

    def _stop_original_glance(self) -> None:
        try:
            subprocess.run(
                ["taskkill", "/F", "/IM", "Glance.exe"],
                capture_output=True,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
            )
            self.conflict_bar.hide()
            if self.cfg.master_enabled:
                self.camera.stop()
                self.camera.start()
        except Exception:
            pass

    def _test_local_rgb_capture(self) -> None:
        self._save_ui_to_config()
        self.lbl_rgb_test.setText(t("正在唤起本机彩色摄像头抓拍，请稍候..."))
        sc = self.cfg.stranger_capture
        active_is_color = bool(self.camera.active_is_color)
        latest_bgr = (
            self._latest_frame.bgr.copy()
            if (self._latest_frame is not None and self._latest_frame.bgr is not None)
            else None
        )

        def work():
            if active_is_color and (sc.local_rgb_device or "auto") == "auto" and latest_bgr is not None:
                CAPTURES_DIR.mkdir(parents=True, exist_ok=True)
                p = CAPTURES_DIR / "test_rgb_capture.jpg"
                cv2.imwrite(str(p), latest_bgr, [int(cv2.IMWRITE_JPEG_QUALITY), 92])
                self.sig_async_msg.emit("rgb", t("成功：已直接保存当前彩色镜头画面 -> {name}", name=p.name))
                append_event("test_local_rgb", f"RGB reuse -> {p}")
                return
            ok, paths, msg = capture_local_rgb_photos(
                CAPTURES_DIR,
                device_spec=sc.local_rgb_device,
                warmup_ms=sc.local_rgb_warmup_ms,
                burst_count=sc.local_rgb_burst_count,
            )
            extra = f" -> {os.path.basename(paths[0])}" if paths else ""
            prefix = t("成功") if ok else t("提示")
            self.sig_async_msg.emit("rgb", f"{prefix}：{msg}{extra}")
            append_event("test_local_rgb", f"{msg}{extra}")

        threading.Thread(target=work, daemon=True).start()

    def _test_adb_capture(self) -> None:
        self._save_ui_to_config()
        self.lbl_adb_test.setText(t("正在后台调用外置设备静默拍照，请稍候..."))
        cfg_copy = self.cfg.stranger_capture

        def work():
            ok, paths, msg = run_adb_photo_capture(cfg_copy, CAPTURES_DIR)
            extra = f" -> {paths[0]}" if paths else ""
            prefix = t("成功") if ok else t("失败")
            self.sig_async_msg.emit("adb", f"{prefix}：{msg}{extra}")
            append_event("test_adb", f"{msg}{extra}")

        threading.Thread(target=work, daemon=True).start()

    def _test_feishu_push(self) -> None:
        self._save_ui_to_config()
        sc = self.cfg.stranger_capture
        has_img_creds = bool(sc.feishu_app_id.strip() and sc.feishu_app_secret.strip())
        self.lbl_fs_test.setText(t("正在测试飞书图文推送...") if has_img_creds else t("正在测试飞书状态卡片..."))
        img_paths = []
        if has_img_creds and self._latest_frame is not None:
            tmp_p = CAPTURES_DIR / "test_camera_preview.jpg"
            CAPTURES_DIR.mkdir(parents=True, exist_ok=True)
            img_src = self._latest_frame.bgr if self._latest_frame.bgr is not None else self._latest_frame.enhanced
            cv2.imwrite(str(tmp_p), img_src)
            img_paths.append(str(tmp_p))

        def work():
            _ok, msg = send_feishu_unified(
                sc,
                t("{app} 推送测试", app=__app_name__),
                [t("**状态**：飞书推送连通性测试成功") + (t("（含免 chat_id 图片上传）") if img_paths else "")],
                img_paths,
            )
            self.sig_async_msg.emit("fs", msg)

        threading.Thread(target=work, daemon=True).start()

    def _test_generic_webhook(self) -> None:
        self._save_ui_to_config()
        sc = self.cfg.stranger_capture
        self.lbl_wh_test.setText(t("正在发送通用 Webhook 测试请求..."))

        def work():
            _ok, msg = send_generic_webhook(
                sc.custom_webhook_url,
                sc.custom_webhook_token,
                event_type="test",
                title=t("{app} Webhook 连通性测试", app=__app_name__),
                lines=[t("状态：OpenGlance 通用 Webhook 连通性测试成功")],
                severity="info",
                metadata={"test": True},
            )
            self.sig_async_msg.emit("wh", msg)

        threading.Thread(target=work, daemon=True).start()

    def _simulate_full_capture(self) -> None:
        self._save_ui_to_config()
        self.lbl_sim_test.setText(t("已触发一次完整记录与通知流程，请查看事件日志..."))
        cap_src = (
            (self._latest_frame.bgr if self._latest_frame.bgr is not None else self._latest_frame.enhanced)
            if self._latest_frame is not None
            else None
        )
        ann = (
            render_annotated_preview(cap_src, self._latest_vision, self.cfg, mirror=self.cfg.camera.mirror_preview)
            if (cap_src is not None and self._latest_vision is not None)
            else None
        )
        started = self.notifier.trigger_stranger_capture(
            self.cfg.stranger_capture,
            float(self.cfg.stranger_capture.trigger_seconds),
            t("模拟测试"),
            2,
            cap_src,
            ann,
            active_is_color=bool(self._latest_frame.is_color) if self._latest_frame is not None else False,
        )
        if not started:
            self.lbl_sim_test.setText(t("已有记录任务正在执行中，请稍候..."))

    def _on_pad_battery_ui(self, status: PadBatteryStatus) -> None:
        self._latest_pad_battery = status
        self._apply_pad_battery_ui()

    def _refresh_pad_battery_now(self) -> None:
        self._save_ui_to_config()
        self.lbl_pad_bat_detail.setText(t("正在通过 ADB 检测外置设备电量..."))
        self.pad_battery_monitor.trigger_poll_now()

    def _test_pad_battery_alert(self) -> None:
        self._save_ui_to_config()
        self.lbl_pad_bat_test.setText(t("正在获取实时电量并发送告警测试..."))
        self.pad_battery_monitor.send_test_alert(
            on_done=lambda msg: self.sig_async_msg.emit("pad_bat", msg)
        )

    def _on_async_msg(self, target: str, text: str) -> None:
        if target == "adb":
            self.lbl_adb_test.setText(text)
        elif target == "rgb":
            self.lbl_rgb_test.setText(text)
        elif target == "fs":
            self.lbl_fs_test.setText(text)
        elif target == "wh":
            self.lbl_wh_test.setText(text)
        elif target == "pad_bat":
            self.lbl_pad_bat_test.setText(text)

    def _on_event_added(self, rec: Dict) -> None:
        self.list_events.insertItem(0, f"[{rec.get('time', '')}] ({rec.get('type', '')}) {rec.get('summary', '')}")

    def _reload_events(self) -> None:
        self.list_events.clear()
        for rec in load_recent_events(120):
            self.list_events.addItem(f"[{rec.get('time', '')}] ({rec.get('type', '')}) {rec.get('summary', '')}")

    def _clear_events(self) -> None:
        try:
            if EVENTS_PATH.exists():
                EVENTS_PATH.unlink()
        except Exception:
            pass
        self.list_events.clear()

    def _open_captures_dir(self) -> None:
        CAPTURES_DIR.mkdir(parents=True, exist_ok=True)
        os.startfile(str(CAPTURES_DIR))

    def _show_toast(self, title: str, msg: str) -> None:
        try:
            self.tray.showMessage(title, msg, make_tray_icon("red"), 4000)
        except Exception:
            pass

    def _show_window(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def _on_tray_activated(self, reason: QtWidgets.QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QtWidgets.QSystemTrayIcon.ActivationReason.Trigger,
            QtWidgets.QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self._show_window()

    def closeEvent(self, event: QtGui.QCloseEvent) -> None:
        if not self._really_quit and self.cfg.minimize_to_tray:
            event.ignore()
            self.hide()
            self.tray.showMessage(
                t("{app} 仍在后台运行", app=__app_name__),
                t("已最小化到系统托盘，右键图标可彻底退出。"),
                make_tray_icon(self._tray_color),
                2500,
            )
            return
        self._shutdown()
        event.accept()

    def _quit_app(self) -> None:
        self._really_quit = True
        self._shutdown()
        QtWidgets.QApplication.quit()

    def _shutdown(self) -> None:
        self._tick_timer.stop()
        self._theme_timer.stop()
        try:
            self._hello_watcher.stop()
        except Exception:
            pass
        self._unregister_hotkeys()
        self.overlays.close_all()
        self.pad_battery_monitor.stop()
        self.camera.stop()
        self.tray.hide()
