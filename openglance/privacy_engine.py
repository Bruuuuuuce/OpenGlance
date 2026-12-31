from __future__ import annotations

import ctypes
from ctypes import wintypes
import time
import winsound
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from .config import AppConfig
from .i18n import format_direction, t
from .notifier import append_event
from .vision_engine import VisionResult


_MONITORINFOF_PRIMARY = 0x00000001
_HWND_BROADCAST = 0xFFFF
_WM_SYSCOMMAND = 0x0112
_SC_MONITORPOWER = 0xF170


class _MONITORINFOEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", wintypes.RECT),
        ("rcWork", wintypes.RECT),
        ("dwFlags", wintypes.DWORD),
        ("szDevice", wintypes.WCHAR * 32),
    ]


_MONITORENUMPROC = ctypes.WINFUNCTYPE(
    wintypes.BOOL,
    wintypes.HMONITOR,
    wintypes.HDC,
    ctypes.POINTER(wintypes.RECT),
    wintypes.LPARAM,
)


@dataclass
class MonitorInfo:
    index: int  # 0..N-1 sorted left-to-right physically
    device: str
    is_primary: bool
    rect: Tuple[int, int, int, int]  # left, top, right, bottom (physical px)
    label: str
    short_name: str = "主屏"


def enumerate_monitors() -> List[MonitorInfo]:
    """Enumerate all connected monitors sorted physically from left to right via pure ctypes Win32."""
    raw: List[Tuple[int, str, bool, Tuple[int, int, int, int]]] = []
    try:
        user32 = ctypes.windll.user32

        def _cb(hmon, _hdc, _lprc, _lparam) -> bool:
            mi = _MONITORINFOEXW()
            mi.cbSize = ctypes.sizeof(_MONITORINFOEXW)
            if user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
                r = (int(mi.rcMonitor.left), int(mi.rcMonitor.top), int(mi.rcMonitor.right), int(mi.rcMonitor.bottom))
                dev = str(mi.szDevice or "")
                is_prim = bool(mi.dwFlags & _MONITORINFOF_PRIMARY)
                raw.append((r[0], dev, is_prim, r))
            return True

        cb_func = _MONITORENUMPROC(_cb)
        user32.EnumDisplayMonitors(None, None, cb_func, 0)
    except Exception:
        pass
    if not raw:
        w = ctypes.windll.user32.GetSystemMetrics(0)
        h = ctypes.windll.user32.GetSystemMetrics(1)
        raw.append((0, r"\\.\DISPLAY1", True, (0, 0, w, h)))

    raw.sort(key=lambda item: item[0])
    out: List[MonitorInfo] = []
    n = len(raw)
    for idx, (_x, dev, is_prim, r) in enumerate(raw):
        w = r[2] - r[0]
        h = r[3] - r[1]
        pos_tag = ""
        if n == 3:
            pos_tag = [t("左屏"), t("中屏"), t("右屏")][idx]
        elif n == 2:
            pos_tag = [t("左屏"), t("右屏")][idx]
        else:
            pos_tag = t("主屏")
        prim_tag = t("（主）") if is_prim else ""
        label = t("显示器 {idx} · {pos}{prim} ({w}x{h})", idx=idx + 1, pos=pos_tag, prim=prim_tag, w=w, h=h)
        out.append(MonitorInfo(index=idx, device=dev, is_primary=is_prim, rect=r, label=label, short_name=pos_tag))
    return out


def is_workstation_locked() -> bool:
    """Return True if the Windows session is currently locked / UAC secure desktop."""
    try:
        user32 = ctypes.windll.user32
        hdesk = user32.OpenInputDesktop(0, False, 0x0100)  # DESKTOP_SWITCHDESKTOP
        if not hdesk:
            return True
        try:
            buf = ctypes.create_unicode_buffer(64)
            needed = ctypes.c_ulong(0)
            # UOI_NAME = 2
            if user32.GetUserObjectInformationW(hdesk, 2, buf, ctypes.sizeof(buf), ctypes.byref(needed)):
                name = buf.value.strip().lower()
                if name and name != "default":
                    return True
        finally:
            user32.CloseDesktop(hdesk)
        return False
    except Exception:
        return False


def execute_presence_action(action: str) -> str:
    try:
        if action == "lock":
            ctypes.windll.user32.LockWorkStation()
            return t("已自动锁定 Windows 屏幕")
        elif action == "screen_off":
            ctypes.windll.user32.PostMessageW(
                _HWND_BROADCAST,
                _WM_SYSCOMMAND,
                _SC_MONITORPOWER,
                2,
            )
            return t("已自动关闭显示器")
    except Exception as e:
        return t("执行离席动作失败：{err}", err=e)
    return t("已执行离席调暗")


@dataclass
class MonitorOverlayCommand:
    mode: str = "none"  # none | blur | dim
    intensity: str = "medium"  # light | medium | heavy
    dim_percent: int = 60
    reason: str = ""


@dataclass
class PrivacyTickState:
    status_color: str = "gray"  # teal | amber | red | gray
    status_title: str = "待机中"
    status_detail: str = ""
    is_snoozed: bool = False
    snooze_remaining_sec: float = 0.0

    # Presence
    user_present: bool = False
    owner_away_sec: float = 0.0
    away_elapsed_sec: float = 0.0
    presence_warning_active: bool = False
    presence_countdown_sec: float = 0.0
    presence_dim_percent: int = 0
    presence_action_triggered: bool = False
    pending_presence_action: str = ""

    # Privacy Alert & Glance-style Corner Gaze Icon
    privacy_alert_active: bool = False
    gaze_icon_active: bool = False
    gaze_icon_direction: str = ""
    stranger_looking_now: bool = False
    stranger_dwell_sec: float = 0.0
    stranger_direction: str = ""
    capture_armed: bool = False
    stranger_capture_progress: float = 0.0  # 0..1 toward X seconds
    should_trigger_capture: bool = False
    capture_dwell_sec: float = 0.0
    capture_cooldown_remaining: float = 0.0

    # Screen Shield & Smart Display per-monitor commands
    focused_monitor_index: Optional[int] = None
    focused_monitor_indices: List[int] = field(default_factory=list)
    monitor_commands: Dict[int, MonitorOverlayCommand] = field(default_factory=dict)

    # Watermark
    watermark_active: bool = False


class PrivacyEngine:
    """Faithful state-machine implementation of all Glance Privacy sub-modules + Stranger Capture."""

    def __init__(self, monitors: List[MonitorInfo]) -> None:
        self.monitors = monitors
        self._snooze_until: Optional[float] = None
        self._emergency_unblur_until: float = 0.0

        # Presence state
        self._last_present_ts: float = time.monotonic()
        self._owner_last_seen_ts: float = time.monotonic()
        self._action_fired_while_away: bool = False
        self._persistent_dim_active: bool = False

        # Privacy Alert / Guard / Corner Gaze Icon state
        self._stranger_start_ts: Optional[float] = None
        self._stranger_last_seen_ts: Optional[float] = None
        self._last_stranger_dir: str = ""
        self._icon_start_ts: Optional[float] = None
        self._icon_last_seen_ts: Optional[float] = None
        self._icon_hold_until: float = 0.0
        self._icon_dir: str = ""
        self._alert_was_active: bool = False
        self._alert_hold_until: float = 0.0
        self._guard_hold_until: float = 0.0
        self._look_away_hold_until: float = 0.0
        self._look_away_start_ts: Optional[float] = None

        # Smart Display state
        self._last_focused_mon: Optional[int] = None
        self._mon_unfocused_since: Dict[int, float] = {}

        # Stranger Capture trigger state
        self._capture_dwell_start_ts: Optional[float] = None
        self._capture_dwell_last_ts: Optional[float] = None
        self._capture_last_fired_ts: float = 0.0
        self._capture_fired_this_episode: bool = False

    def set_monitors(self, monitors: List[MonitorInfo]) -> None:
        self.monitors = monitors

    def snooze_for_minutes(self, minutes: int) -> None:
        if minutes <= 0:
            self._snooze_until = None
        else:
            self._snooze_until = time.monotonic() + minutes * 60.0

    def cancel_snooze(self) -> None:
        self._snooze_until = None

    def trigger_emergency_unblur(self, hold_sec: float = 10.0) -> None:
        self._emergency_unblur_until = time.monotonic() + hold_sec
        self._persistent_dim_active = False
        self._guard_hold_until = 0.0
        self._look_away_hold_until = 0.0

    def reset_timers(self) -> None:
        now = time.monotonic()
        self._last_present_ts = now
        self._owner_last_seen_ts = now
        self._action_fired_while_away = False
        self._persistent_dim_active = False
        self._stranger_start_ts = None
        self._stranger_last_seen_ts = None
        self._icon_start_ts = None
        self._icon_last_seen_ts = None
        self._icon_hold_until = 0.0
        self._alert_was_active = False
        self._alert_hold_until = 0.0
        self._guard_hold_until = 0.0
        self._look_away_hold_until = 0.0
        self._look_away_start_ts = None
        self._mon_unfocused_since.clear()
        self._capture_dwell_start_ts = None
        self._capture_dwell_last_ts = None
        self._capture_fired_this_episode = False

    def _determine_focused_monitors(self, vision: VisionResult, cfg: AppConfig) -> List[int]:
        """Return list of focused monitor indices, including dual-lit adjacent boundary buffer."""
        if not self.monitors or not vision.user_present:
            return []
        n = len(self.monitors)
        rel_yaw = vision.primary_yaw_deg - float(cfg.smart_display.center_yaw_deg)
        away_th = abs(float(cfg.smart_display.away_yaw_threshold_deg))
        if abs(rel_yaw) > away_th:
            return []
        if n == 1:
            return [0]

        buf = max(0.0, float(cfg.smart_display.boundary_buffer_deg))
        if n == 2:
            out: List[int] = []
            if rel_yaw <= buf:
                out.append(0)
            if rel_yaw >= -buf:
                out.append(1)
            return out

        # 3 or more monitors: left (0), center (mid_idx), right (n-1)
        left_th = abs(float(cfg.smart_display.left_yaw_threshold_deg))
        right_th = abs(float(cfg.smart_display.right_yaw_threshold_deg))
        eff_buf_l = min(buf, max(0.0, left_th - 1.0))
        eff_buf_r = min(buf, max(0.0, right_th - 1.0))

        mid_idx = n // 2
        for m in self.monitors:
            if m.is_primary and 0 < m.index < n - 1:
                mid_idx = m.index
                break

        out = []
        if rel_yaw <= -(left_th - eff_buf_l):
            out.append(0)
        if -(left_th + eff_buf_l) <= rel_yaw <= (right_th + eff_buf_r):
            out.append(mid_idx)
        if rel_yaw >= (right_th - eff_buf_r):
            out.append(n - 1)
        return out or [mid_idx]

    def update(self, vision: Optional[VisionResult], cfg: AppConfig) -> PrivacyTickState:
        now = time.monotonic()
        st = PrivacyTickState()
        for m in self.monitors:
            st.monitor_commands[m.index] = MonitorOverlayCommand()

        # Check timed snooze expiry
        if self._snooze_until is not None:
            if now >= self._snooze_until:
                self._snooze_until = None
            else:
                st.is_snoozed = True
                st.snooze_remaining_sec = max(0.0, self._snooze_until - now)

        if not cfg.master_enabled or st.is_snoozed:
            self._last_present_ts = now
            self._owner_last_seen_ts = now
            self._stranger_start_ts = None
            self._icon_start_ts = None
            self._icon_hold_until = 0.0
            self._capture_dwell_start_ts = None
            self._alert_was_active = False
            st.status_color = "gray"
            if st.is_snoozed:
                mins = int(st.snooze_remaining_sec // 60)
                secs = int(st.snooze_remaining_sec % 60)
                st.status_title = t("已暂停（剩余 {mins:02d}:{secs:02d}）", mins=mins, secs=secs)
            else:
                st.status_title = t("安全感知已暂停")
            st.status_detail = t("点击左上角按钮随时恢复")
            return st

        # If workstation is already locked, stay idle and reset away timers
        if is_workstation_locked():
            self._last_present_ts = now
            self._owner_last_seen_ts = now
            self._action_fired_while_away = False
            self._persistent_dim_active = False
            self._stranger_start_ts = None
            self._icon_start_ts = None
            self._icon_hold_until = 0.0
            self._capture_dwell_start_ts = None
            st.status_color = "gray"
            st.status_title = t("系统已锁屏")
            st.status_detail = t("已释放摄像头，支持 Windows Hello")
            return st

        if vision is None:
            st.status_color = "gray"
            st.status_title = t("等待摄像头画面...")
            st.status_detail = t("正在初始化实时画面流")
            return st

        st.user_present = vision.user_present
        emergency_clear = now < self._emergency_unblur_until

        # ==============================================================
        # 1. PRESENCE DETECTION (Glance Presence / FESmartLock)
        # ==============================================================
        if cfg.presence.enabled:
            is_engaged = vision.user_present and (
                cfg.presence.detection_mode != "attention" or vision.primary_looking_at_screen
            )
            if is_engaged:
                self._last_present_ts = now
                self._action_fired_while_away = False
                self._persistent_dim_active = False
            else:
                away = now - self._last_present_ts
                st.away_elapsed_sec = away
                delay = max(3.0, float(cfg.presence.lock_delay_sec))
                warn_win = min(delay * 0.6, max(0.0, float(cfg.presence.warning_sec)))
                remaining = delay - away

                if remaining > 0 and remaining <= warn_win and not self._action_fired_while_away:
                    st.presence_warning_active = True
                    st.presence_countdown_sec = remaining
                    if cfg.presence.fade_before_lock and warn_win > 0.1:
                        frac = 1.0 - (remaining / warn_win)
                        st.presence_dim_percent = int(round(frac * cfg.presence.fade_to_percent))
                elif remaining <= 0 and not self._action_fired_while_away:
                    self._action_fired_while_away = True
                    st.presence_action_triggered = True
                    if cfg.presence.action == "dim":
                        self._persistent_dim_active = True
                    else:
                        # Hand off lock / screen_off to UI layer so IR camera releases cleanly BEFORE locking!
                        st.pending_presence_action = cfg.presence.action

            if self._persistent_dim_active and not emergency_clear:
                st.presence_dim_percent = max(st.presence_dim_percent, int(cfg.presence.fade_to_percent))
        else:
            self._last_present_ts = now
            self._action_fired_while_away = False
            self._persistent_dim_active = False

        # ==============================================================
        # 2. UNIFIED OWNER-AWAY & ATTENTION GUARD (ALERT + SHIELD)
        # ==============================================================
        if vision.owner_present:
            self._owner_last_seen_ts = now
            owner_away_sec = 0.0
        else:
            owner_away_sec = max(0.0, now - self._owner_last_seen_ts)
        st.owner_away_sec = owner_away_sec

        away_req = max(0.0, float(cfg.stranger_capture.away_confirm_sec))
        is_owner_away = (not vision.owner_present) and (owner_away_sec >= away_req)
        guard_armed = (cfg.privacy_alert.trigger_scope != "away_only") or is_owner_away

        stranger_now = len(vision.strangers_looking) > 0
        st.stranger_looking_now = guard_armed and stranger_now
        if guard_armed and stranger_now:
            if self._stranger_start_ts is None:
                self._stranger_start_ts = now
            self._stranger_last_seen_ts = now
            self._last_stranger_dir = vision.stranger_direction or "正后方"
            st.stranger_dwell_sec = now - self._stranger_start_ts
            st.stranger_direction = self._last_stranger_dir
        elif not guard_armed:
            # Owner returned / present while scope is away_only -> clear active alert & blur immediately
            self._stranger_start_ts = None
            self._stranger_last_seen_ts = None
            self._alert_was_active = False
            self._alert_hold_until = 0.0
            self._guard_hold_until = 0.0
        else:
            # Allow tiny 0.45s blink/occlusion grace without resetting dwell timer
            if self._stranger_last_seen_ts is not None and (now - self._stranger_last_seen_ts) <= 0.45:
                if self._stranger_start_ts is not None:
                    st.stranger_dwell_sec = now - self._stranger_start_ts
                    st.stranger_direction = self._last_stranger_dir
            else:
                self._stranger_start_ts = None

        dwell_th = max(0.2, float(cfg.privacy_alert.trigger_dwell_sec))
        hold_sec = max(0.3, float(cfg.privacy_guard.unblur_delay_sec))
        dwell_reached = guard_armed and (st.stranger_dwell_sec >= dwell_th)

        # Glance-style corner gaze icon: subtle visual hint that works BOTH in-seat and away!
        icon_dwell_th = min(1.0, dwell_th)
        icon_hold = max(1.0, min(hold_sec, 2.5))
        if cfg.privacy_alert.enabled and cfg.privacy_alert.show_floating_badge:
            if stranger_now:
                if self._icon_start_ts is None:
                    self._icon_start_ts = now
                self._icon_last_seen_ts = now
                self._icon_dir = vision.stranger_direction or "正后方"
                if (now - self._icon_start_ts) >= icon_dwell_th:
                    self._icon_hold_until = now + icon_hold
            else:
                if self._icon_last_seen_ts is None or (now - self._icon_last_seen_ts) > 0.45:
                    self._icon_start_ts = None
            if now <= self._icon_hold_until:
                st.gaze_icon_active = True
                st.gaze_icon_direction = self._icon_dir or "正后方"
        else:
            self._icon_start_ts = None
            self._icon_hold_until = 0.0

        if cfg.privacy_alert.enabled:
            if dwell_reached:
                if not self._alert_was_active:
                    self._alert_was_active = True
                    append_event(
                        "onlooker_alert",
                        t("检测到屏幕旁侧注视（方位：{dir}）", dir=format_direction(self._last_stranger_dir)),
                    )
                    if cfg.privacy_alert.play_sound:
                        try:
                            winsound.MessageBeep(winsound.MB_ICONASTERISK)
                        except Exception:
                            pass
                self._alert_hold_until = now + hold_sec

            if now <= self._alert_hold_until:
                st.privacy_alert_active = True
                st.stranger_direction = self._last_stranger_dir or "正后方"
            else:
                self._alert_was_active = False

        # ==============================================================
        # 3. CUSTOM MODULE: AWAY-GATED RECORDING & NOTIFICATION
        # ==============================================================
        st.capture_armed = (not cfg.stranger_capture.only_when_away) or is_owner_away

        if cfg.stranger_capture.enabled:
            cd_left = max(0.0, (self._capture_last_fired_ts + float(cfg.stranger_capture.cooldown_seconds)) - now)
            st.capture_cooldown_remaining = cd_left
            trig_x = max(0.5, float(cfg.stranger_capture.trigger_seconds))

            if st.capture_armed and stranger_now:
                if self._capture_dwell_start_ts is None:
                    self._capture_dwell_start_ts = now
                    self._capture_fired_this_episode = False
                self._capture_dwell_last_ts = now
                cap_dwell = now - self._capture_dwell_start_ts
                st.capture_dwell_sec = cap_dwell
                st.stranger_capture_progress = min(1.0, cap_dwell / trig_x)
                if (
                    cap_dwell >= trig_x
                    and not self._capture_fired_this_episode
                    and cd_left <= 0.0
                ):
                    self._capture_fired_this_episode = True
                    self._capture_last_fired_ts = now
                    st.should_trigger_capture = True
            else:
                if (
                    st.capture_armed
                    and self._capture_dwell_last_ts is not None
                    and (now - self._capture_dwell_last_ts) <= 0.45
                    and self._capture_dwell_start_ts is not None
                ):
                    cap_dwell = now - self._capture_dwell_start_ts
                    st.capture_dwell_sec = cap_dwell
                    st.stranger_capture_progress = min(1.0, cap_dwell / trig_x)
                else:
                    self._capture_dwell_start_ts = None
                    self._capture_dwell_last_ts = None
                    self._capture_fired_this_episode = False
        else:
            self._capture_dwell_start_ts = None
            self._capture_dwell_last_ts = None

        # ==============================================================
        # 4. SCREEN SHIELD (Blur on Stranger / Look Away)
        # ==============================================================
        guard_active = False
        if cfg.privacy_alert.enabled and cfg.privacy_guard.enabled and not emergency_clear:
            if cfg.privacy_guard.blur_on_stranger and dwell_reached:
                self._guard_hold_until = now + hold_sec

            if cfg.privacy_guard.blur_on_look_away:
                if vision.user_present and not vision.primary_looking_at_screen:
                    if self._look_away_start_ts is None:
                        self._look_away_start_ts = now
                    if (now - self._look_away_start_ts) >= max(0.2, float(cfg.privacy_guard.look_away_delay_sec)):
                        self._look_away_hold_until = now + min(hold_sec, 1.5)
                else:
                    self._look_away_start_ts = None

            if now <= self._guard_hold_until or now <= self._look_away_hold_until:
                guard_active = True

        # Determine which monitors Screen Shield covers
        guard_targets = set()
        if guard_active:
            if cfg.privacy_guard.target_monitors == "primary":
                for m in self.monitors:
                    if m.is_primary:
                        guard_targets.add(m.index)
            elif cfg.privacy_guard.target_monitors == "custom" and cfg.privacy_guard.selected_monitor_indices:
                guard_targets.update(cfg.privacy_guard.selected_monitor_indices)
            else:
                for m in self.monitors:
                    guard_targets.add(m.index)

        # ==============================================================
        # 5. SMART DISPLAY (Multi-Monitor Gaze Blur / Dim + Boundary Dual-Lit Buffer)
        # ==============================================================
        focused_list = self._determine_focused_monitors(vision, cfg)
        focused_set = set(focused_list)
        st.focused_monitor_indices = focused_list
        st.focused_monitor_index = focused_list[0] if focused_list else None

        smart_targets = set()
        if cfg.smart_display.enabled and not emergency_clear:
            delay_sd = max(0.0, float(cfg.smart_display.start_delay_sec))
            for m in self.monitors:
                is_focused = (m.index in focused_set)
                if not vision.user_present and not cfg.smart_display.blur_all_when_away:
                    is_focused = True
                if is_focused:
                    self._mon_unfocused_since.pop(m.index, None)
                else:
                    since = self._mon_unfocused_since.setdefault(m.index, now)
                    if (now - since) >= delay_sd:
                        smart_targets.add(m.index)
        else:
            self._mon_unfocused_since.clear()

        # Compose final per-monitor overlay commands (Priority: Screen Shield > Smart Display > Presence Fade)
        for m in self.monitors:
            if m.index in guard_targets:
                st.monitor_commands[m.index] = MonitorOverlayCommand(
                    mode="blur",
                    intensity=cfg.privacy_guard.blur_intensity,
                    reason="Screen Shield",
                )
            elif m.index in smart_targets:
                if cfg.smart_display.effect == "dim":
                    st.monitor_commands[m.index] = MonitorOverlayCommand(
                        mode="dim",
                        dim_percent=int(cfg.smart_display.dim_percent),
                        reason="Smart Display",
                    )
                else:
                    st.monitor_commands[m.index] = MonitorOverlayCommand(
                        mode="blur",
                        intensity=cfg.smart_display.blur_intensity,
                        reason="Smart Display",
                    )
            elif st.presence_dim_percent > 0 and not emergency_clear:
                st.monitor_commands[m.index] = MonitorOverlayCommand(
                    mode="dim",
                    dim_percent=st.presence_dim_percent,
                    reason="Presence Fade",
                )

        # ==============================================================
        # 6. WATERMARK
        # ==============================================================
        if cfg.watermark.enabled:
            if cfg.watermark.mode == "always":
                st.watermark_active = True
            elif cfg.watermark.mode == "on_stranger" and (st.privacy_alert_active or dwell_reached):
                st.watermark_active = True

        # ==============================================================
        # 7. SUMMARY RADAR STATUS (Glance top-left concentric circles!)
        # ==============================================================
        away_watch_active = is_owner_away and (
            (cfg.privacy_alert.enabled and cfg.privacy_alert.trigger_scope == "away_only")
            or (cfg.stranger_capture.enabled and cfg.stranger_capture.only_when_away)
        )
        if st.privacy_alert_active or (guard_armed and stranger_now):
            st.status_color = "red"
            st.status_title = t("检测到他人注视（{dir}）", dir=format_direction(st.stranger_direction))
            st.status_detail = t("已持续 {sec:.1f}s · 画面 {cnt} 人", sec=st.stranger_dwell_sec, cnt=len(vision.faces))
        elif st.gaze_icon_active and vision.user_present:
            st.status_color = "amber"
            st.status_title = t("旁侧视线提示（{dir}）", dir=format_direction(st.gaze_icon_direction))
            st.status_detail = t("在席轻提示 · 画面 {cnt} 人", cnt=len(vision.faces))
        elif st.presence_warning_active:
            st.status_color = "amber"
            st.status_title = t("即将执行离席动作 ({sec:.0f}s)", sec=st.presence_countdown_sec)
            st.status_detail = t("回到屏幕前自动取消")
        elif vision.user_present:
            st.status_color = "teal"
            if focused_list:
                names = [self.monitors[i].short_name for i in focused_list if 0 <= i < len(self.monitors)]
                mon_name = f" · {'+'.join(names)}" if names else ""
            else:
                mon_name = t(" · 未注视屏幕")
            st.status_title = t("安全感知运行中")
            rel_yaw_disp = vision.primary_yaw_deg - float(cfg.smart_display.center_yaw_deg)
            st.status_detail = t("已识别本人{mon} · Yaw {yaw:+.0f}°", mon=mon_name, yaw=rel_yaw_disp)
        else:
            st.status_color = "amber"
            st.status_title = t("离席值守中") if away_watch_active else t("未检测到用户")
            if cfg.presence.enabled:
                rem = max(0.0, float(cfg.presence.lock_delay_sec) - st.away_elapsed_sec)
                if self._persistent_dim_active:
                    st.status_detail = t("已离席 {sec:.0f}s · 屏幕已调暗", sec=st.owner_away_sec)
                else:
                    st.status_detail = t("已离席 {away:.0f}s（{rem:.0f}s 后触发）", away=st.away_elapsed_sec, rem=rem)
            else:
                st.status_detail = t("已离席 {sec:.0f}s · 视觉感知待命中", sec=st.owner_away_sec)

        return st
