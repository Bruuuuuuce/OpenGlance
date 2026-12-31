from __future__ import annotations

import os
import re
import shutil
import subprocess
import threading
import time
import winsound
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from .config import AppConfig
from .i18n import t
from .notifier import append_event, send_feishu_unified, send_generic_webhook


@dataclass
class PadBatteryStatus:
    online: bool = False
    level: int = -1
    scale: int = 100
    charging: bool = False
    power_source: str = "未充电"
    status_text: str = "未检测"
    voltage_mv: int = 0
    temperature_c: Optional[float] = None
    checked_at: str = ""
    pad_ip: str = ""
    error: str = ""

    def short_label(self, low_threshold: int = 20) -> str:
        if not self.checked_at:
            return t("外置设备电量：检测中...")
        if not self.online or self.level < 0:
            return t("外置设备电量：离线")
        if self.charging:
            return t("外置设备电量：{lvl}% · 充电中", lvl=self.level)
        if self.level <= low_threshold:
            return t("外置设备电量：{lvl}% · 低电量", lvl=self.level)
        return t("外置设备电量：{lvl}% · {st}", lvl=self.level, st=t(self.status_text))

    def detail_text(self) -> str:
        if not self.checked_at:
            return t("尚未检测外置设备电量，点击「立即检测」或等待周期巡检。")
        if not self.online or self.level < 0:
            err = f"（{t(self.error)}）" if self.error else ""
            return t("设备离线 · {ip}:5555 {err} · 更新于 {at}", ip=self.pad_ip, err=err, at=self.checked_at)
        parts = [t("当前电量 {lvl}%", lvl=self.level), t(self.status_text)]
        if self.charging and self.power_source and self.power_source != "未充电":
            parts[-1] = f"{t(self.status_text)}（{t(self.power_source)}）"
        if self.temperature_c is not None:
            parts.append(f"{self.temperature_c:.1f}°C")
        if self.voltage_mv > 0:
            parts.append(f"{self.voltage_mv / 1000.0:.2f}V")
        parts.append(t("更新于 {at}", at=self.checked_at))
        return " · ".join(parts)


def find_adb_executable(adb_script_path: str = "", custom_adb_path: str = "") -> Optional[str]:
    candidates: List[Path] = []
    if (custom_adb_path or "").strip():
        candidates.append(Path(custom_adb_path.strip()))
    found = shutil.which("adb")
    if found:
        candidates.append(Path(found))
    if (adb_script_path or "").strip():
        sp = Path(adb_script_path.strip())
        candidates.append(sp.parent / "platform-tools" / "adb.exe")
    for env_key in ("ANDROID_HOME", "ANDROID_SDK_ROOT"):
        val = os.environ.get(env_key, "").strip()
        if val:
            candidates.append(Path(val) / "platform-tools" / "adb.exe")
    local_app = os.environ.get("LOCALAPPDATA", "").strip()
    if local_app:
        candidates.append(Path(local_app) / "Android" / "Sdk" / "platform-tools" / "adb.exe")
    candidates.append(Path.home() / "Desktop" / "Tools" / "platform-tools" / "adb.exe")
    for p in candidates:
        if p.is_file():
            return str(p)
    return None


def _run_adb(adb_exe: str, args: List[str], timeout: float = 7.0) -> Tuple[int, str, str]:
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    try:
        proc = subprocess.run(
            [adb_exe, *args],
            capture_output=True,
            text=True,
            timeout=timeout,
            creationflags=creationflags,
            encoding="utf-8",
            errors="replace",
        )
        return proc.returncode, (proc.stdout or "").strip(), (proc.stderr or "").strip()
    except subprocess.TimeoutExpired:
        return -1, "", "ADB 命令超时"
    except Exception as e:
        return -1, "", str(e)


def _parse_dumpsys_battery(output: str, pad_ip: str, checked_at: str) -> Optional[PadBatteryStatus]:
    kv: Dict[str, str] = {}
    for line in output.splitlines():
        if ":" not in line:
            continue
        k, v = line.split(":", 1)
        k = k.strip().lower()
        v = v.strip()
        if k in (
            "level",
            "scale",
            "status",
            "voltage",
            "temperature",
            "ac powered",
            "usb powered",
            "wireless powered",
            "dock powered",
        ):
            kv[k] = v

    if "level" not in kv:
        return None

    try:
        raw_level = int(re.findall(r"-?\d+", kv["level"])[0])
    except Exception:
        return None

    scale = 100
    if "scale" in kv:
        try:
            s_val = int(re.findall(r"\d+", kv["scale"])[0])
            if s_val > 0:
                scale = s_val
        except Exception:
            pass
    pct = max(0, min(100, int(round(raw_level * 100.0 / scale))))

    ac = kv.get("ac powered", "").lower() == "true"
    usb = kv.get("usb powered", "").lower() == "true"
    wireless = kv.get("wireless powered", "").lower() == "true"
    dock = kv.get("dock powered", "").lower() == "true"
    powered = ac or usb or wireless or dock

    sources = []
    if ac:
        sources.append("AC")
    if usb:
        sources.append("USB")
    if wireless:
        sources.append("无线")
    if dock:
        sources.append("底座")
    power_source = "/".join(sources) if sources else "未充电"

    status_code = 0
    if "status" in kv:
        try:
            status_code = int(re.findall(r"\d+", kv["status"])[0])
        except Exception:
            pass

    charging = powered or status_code == 2
    if status_code == 5:
        status_text = "已充满"
    elif charging:
        status_text = "充电中"
    elif status_code == 3:
        status_text = "使用电池"
    elif status_code == 4:
        status_text = "未充电"
    else:
        status_text = "在线"

    voltage_mv = 0
    if "voltage" in kv:
        try:
            voltage_mv = int(re.findall(r"\d+", kv["voltage"])[0])
        except Exception:
            pass

    temp_c: Optional[float] = None
    if "temperature" in kv:
        try:
            temp_c = int(re.findall(r"-?\d+", kv["temperature"])[0]) / 10.0
        except Exception:
            pass

    return PadBatteryStatus(
        online=True,
        level=pct,
        scale=scale,
        charging=charging,
        power_source=power_source,
        status_text=status_text,
        voltage_mv=voltage_mv,
        temperature_c=temp_c,
        checked_at=checked_at,
        pad_ip=pad_ip,
    )


def query_pad_battery(
    pad_ip: str,
    adb_script_path: str = "",
    port: int = 5555,
    timeout: float = 7.0,
    custom_adb_path: str = "",
) -> PadBatteryStatus:
    """Headlessly read Android tablet battery state over WiFi ADB without waking the screen."""
    ip = (pad_ip or "").strip()
    now_str = datetime.now().strftime("%H:%M:%S")
    if not ip:
        return PadBatteryStatus(
            online=False,
            status_text="未配置 IP",
            checked_at=now_str,
            pad_ip="",
            error="请先填写平板 IP 地址",
        )
    adb_exe = find_adb_executable(adb_script_path, custom_adb_path)
    if not adb_exe:
        return PadBatteryStatus(
            online=False,
            status_text="未找到 adb.exe",
            checked_at=now_str,
            pad_ip=ip,
            error="未找到 adb.exe",
        )

    target = f"{ip}:{port}"
    code, out, err = _run_adb(adb_exe, ["-s", target, "shell", "dumpsys", "battery"], timeout=timeout)
    if code != 0 or "level:" not in out.lower():
        # Try one gentle TCP reconnect if the ADB server lost the target entry
        _run_adb(adb_exe, ["connect", target], timeout=5.0)
        code, out, err = _run_adb(adb_exe, ["-s", target, "shell", "dumpsys", "battery"], timeout=timeout)

    if code == 0:
        parsed = _parse_dumpsys_battery(out, ip, now_str)
        if parsed is not None:
            return parsed

    short_err = (err or out or "连接失败").splitlines()[-1][:80] if (err or out) else "无法连接"
    return PadBatteryStatus(
        online=False,
        status_text="离线",
        checked_at=now_str,
        pad_ip=ip,
        error=short_err,
    )


def dispatch_battery_alert(
    cfg: AppConfig,
    status: PadBatteryStatus,
    kind: str = "low",  # low | offline | test
) -> Tuple[bool, str]:
    """Dispatch Pad battery alert across selected channels (Feishu / tray toast / sound / event log)."""
    pb = cfg.pad_battery
    sc = cfg.stranger_capture
    now_full = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    results: List[str] = []
    any_ok = False

    if kind == "offline":
        title = "平板离线提醒"
        template = "orange"
        toast_msg = f"平板 {status.pad_ip}:5555 连续多次无法连接 ADB（{status.error or '离线'}）"
        lines = [
            f"**时间**：{now_full}",
            f"**设备**：`{status.pad_ip}:5555`",
            f"**状态**：连续多次检测无法连接 ADB（{status.error or '离线'}）",
            "**建议**：请检查平板是否断电关机，或重新确认无线 ADB 保活状态。",
        ]
    else:
        is_test = kind == "test"
        lvl_str = f"{status.level}%" if (status.online and status.level >= 0) else "未知（离线）"
        prefix = "【测试】" if is_test else ""
        title = f"{prefix}平板低电量提醒（当前 {lvl_str}）"
        template = "red" if (status.online and 0 <= status.level <= max(10, pb.low_threshold_percent // 2)) else "orange"
        toast_msg = f"当前电量 {lvl_str}（阈值 {pb.low_threshold_percent}%）· {status.status_text}"
        lines = [
            f"**时间**：{now_full}",
            f"**设备**：`{status.pad_ip or sc.adb_pad_ip}:5555`",
            f"**当前电量**：**{lvl_str}**（告警阈值：{pb.low_threshold_percent}%）",
            f"**电源状态**：{status.status_text}" + (f"（{status.power_source}）" if status.charging else ""),
        ]
        if status.temperature_c is not None or status.voltage_mv > 0:
            extra = []
            if status.temperature_c is not None:
                extra.append(f"温度 {status.temperature_c:.1f}°C")
            if status.voltage_mv > 0:
                extra.append(f"电压 {status.voltage_mv / 1000.0:.2f}V")
            lines.append(f"**电池信息**：{' ｜ '.join(extra)}")
        lines.append("**建议**：请及时为平板充电，以免影响离席远程拍照值守。")

    if pb.notify_toast:
        results.append("系统托盘通知")
        any_ok = True

    if pb.notify_sound:
        try:
            winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
            results.append("提示音")
            any_ok = True
        except Exception:
            pass

    if pb.notify_feishu:
        ok_fs, msg_fs = send_feishu_unified(sc, title, lines, image_paths=None, template=template)
        results.append(msg_fs)
        if ok_fs:
            any_ok = True

    if pb.notify_webhook:
        ok_wh, msg_wh = send_generic_webhook(
            sc.custom_webhook_url,
            sc.custom_webhook_token,
            event_type=f"pad_battery_{kind}",
            title=title,
            lines=lines,
            severity="critical" if template == "red" else "warning",
            metadata={
                "pad_ip": status.pad_ip or sc.adb_pad_ip,
                "online": status.online,
                "level": status.level,
                "charging": status.charging,
                "temperature_c": status.temperature_c,
                "voltage_mv": status.voltage_mv,
            },
        )
        results.append(msg_wh)
        if ok_wh:
            any_ok = True

    summary_note = "；".join(results) if results else "仅记录日志（未勾选外部通知渠道）"
    need_ext = pb.notify_feishu or pb.notify_webhook
    return (any_ok or not need_ext), summary_note


class PadBatteryMonitor:
    """Periodic background ADB battery monitor with low-battery & optional offline alerts."""

    def __init__(
        self,
        get_config: Callable[[], AppConfig],
        on_status: Optional[Callable[[PadBatteryStatus], None]] = None,
        on_event: Optional[Callable[[Dict], None]] = None,
        on_toast: Optional[Callable[[str, str], None]] = None,
    ) -> None:
        self._get_config = get_config
        self._on_status = on_status
        self._on_event = on_event
        self._on_toast = on_toast

        self._stop_ev = threading.Event()
        self._wake_ev = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._lock = threading.Lock()
        self._latest: PadBatteryStatus = PadBatteryStatus()
        self._last_poll_mono: float = 0.0
        self._last_low_alert_mono: float = 0.0
        self._last_offline_alert_mono: float = 0.0
        self._consecutive_offline: int = 0
        self._force_poll: bool = False

    def get_latest(self) -> PadBatteryStatus:
        with self._lock:
            return self._latest

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_ev.clear()
        self._wake_ev.clear()
        self._force_poll = True
        self._thread = threading.Thread(target=self._run_loop, daemon=True, name="PadBatteryMonitor")
        self._thread.start()

    def stop(self) -> None:
        self._stop_ev.set()
        self._wake_ev.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)

    def trigger_poll_now(self) -> None:
        self._force_poll = True
        self._wake_ev.set()

    def notify_config_changed(self) -> None:
        self._wake_ev.set()

    def send_test_alert(self, on_done: Optional[Callable[[str], None]] = None) -> None:
        def worker():
            cfg = self._get_config()
            st = query_pad_battery(
                cfg.stranger_capture.adb_pad_ip,
                cfg.stranger_capture.adb_script_path,
                custom_adb_path=cfg.pad_battery.adb_exe_path,
            )
            with self._lock:
                self._latest = st
            if self._on_status:
                self._on_status(st)
            ok, msg = dispatch_battery_alert(cfg, st, kind="test")
            if cfg.pad_battery.notify_toast and self._on_toast:
                lvl = f"{st.level}%" if (st.online and st.level >= 0) else "离线"
                self._on_toast(
                    "【测试】平板低电量提醒",
                    f"当前电量 {lvl}（阈值 {cfg.pad_battery.low_threshold_percent}%）· {st.status_text}",
                )
            rec = append_event("pad_battery_test", f"低电量告警测试（{st.short_label(cfg.pad_battery.low_threshold_percent)}）| {msg}")
            if self._on_event:
                self._on_event(rec)
            if on_done:
                on_done(f"{'测试已发送' if ok else '发送异常'}：{msg}")

        threading.Thread(target=worker, daemon=True, name="PadBatteryTest").start()

    def _run_loop(self) -> None:
        # Small initial delay so main UI paints smoothly first
        self._stop_ev.wait(1.5)
        while not self._stop_ev.is_set():
            cfg = self._get_config()
            pb = cfg.pad_battery
            if not pb.enabled:
                self._wake_ev.wait(timeout=5.0)
                self._wake_ev.clear()
                continue

            now = time.monotonic()
            interval_sec = max(60.0, float(pb.poll_interval_min) * 60.0)
            due = self._force_poll or (self._last_poll_mono <= 0.0) or ((now - self._last_poll_mono) >= interval_sec)

            if due:
                self._force_poll = False
                self._last_poll_mono = now
                st = query_pad_battery(
                cfg.stranger_capture.adb_pad_ip,
                cfg.stranger_capture.adb_script_path,
                custom_adb_path=cfg.pad_battery.adb_exe_path,
            )
                with self._lock:
                    self._latest = st
                if self._on_status:
                    try:
                        self._on_status(st)
                    except Exception:
                        pass
                self._evaluate_alerts(cfg, st, time.monotonic())

            # Wait until next poll or wake event (checked in 10s chunks so config changes apply promptly)
            remaining = max(1.0, interval_sec - (time.monotonic() - self._last_poll_mono))
            self._wake_ev.wait(timeout=min(10.0, remaining))
            self._wake_ev.clear()

    def _evaluate_alerts(self, cfg: AppConfig, st: PadBatteryStatus, now_mono: float) -> None:
        pb = cfg.pad_battery
        repeat_sec = max(300.0, float(pb.repeat_interval_min) * 60.0)

        if st.online and st.level >= 0:
            self._consecutive_offline = 0
            self._last_offline_alert_mono = 0.0

            # Reset low-battery cooldown once battery recovers >= threshold + 5% or starts charging
            if (pb.suppress_while_charging and st.charging) or (st.level >= pb.low_threshold_percent + 5):
                self._last_low_alert_mono = 0.0
                return

            if pb.low_alert_enabled and st.level <= pb.low_threshold_percent:
                if self._last_low_alert_mono <= 0.0 or (now_mono - self._last_low_alert_mono) >= repeat_sec:
                    self._last_low_alert_mono = now_mono
                    _ok, msg = dispatch_battery_alert(cfg, st, kind="low")
                    if pb.notify_toast and self._on_toast:
                        self._on_toast(
                            f"平板低电量提醒（{st.level}%）",
                            f"已低于设定阈值 {pb.low_threshold_percent}%，请及时为平板充电。",
                        )
                    rec = append_event(
                        "pad_battery_low",
                        f"平板低电量 {st.level}%（阈值 {pb.low_threshold_percent}%）| {msg}",
                        {
                            "level": st.level,
                            "threshold": pb.low_threshold_percent,
                            "charging": st.charging,
                            "voltage_mv": st.voltage_mv,
                            "temperature_c": st.temperature_c,
                        },
                    )
                    if self._on_event:
                        self._on_event(rec)
        else:
            self._consecutive_offline += 1
            if pb.offline_alert_enabled and self._consecutive_offline >= 2:
                if self._last_offline_alert_mono <= 0.0 or (now_mono - self._last_offline_alert_mono) >= repeat_sec:
                    self._last_offline_alert_mono = now_mono
                    _ok, msg = dispatch_battery_alert(cfg, st, kind="offline")
                    if pb.notify_toast and self._on_toast:
                        self._on_toast(
                            "平板离线提醒",
                            f"无法连接平板 {st.pad_ip}:5555（{st.error or '离线'}）",
                        )
                    rec = append_event(
                        "pad_battery_offline",
                        f"平板连续 {self._consecutive_offline} 次检测离线（{st.pad_ip}:5555）| {msg}",
                        {"pad_ip": st.pad_ip, "error": st.error},
                    )
                    if self._on_event:
                        self._on_event(rec)
