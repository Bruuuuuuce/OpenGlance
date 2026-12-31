from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, List


if getattr(sys, "frozen", False):
    APP_DIR = Path(sys.executable).resolve().parent
else:
    APP_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = APP_DIR / "data"
CAPTURES_DIR = APP_DIR / "captures"
MODELS_DIR = APP_DIR / "models"
ASSETS_DIR = APP_DIR / "assets"
FONTS_DIR = ASSETS_DIR / "fonts"
LOCALES_DIR = APP_DIR / "locales"
NATIVE_EXE = APP_DIR / "native" / "IrCapture.exe"
CONFIG_PATH = DATA_DIR / "config.json"
EVENTS_PATH = DATA_DIR / "events.jsonl"
CRASH_LOG_PATH = DATA_DIR / "crash.log"
OWNER_EMB_PATH = DATA_DIR / "owner_embeddings.npy"


@dataclass
class PresenceConfig:
    enabled: bool = True
    action: str = "lock"  # lock | screen_off | dim
    lock_delay_sec: int = 15  # 5 | 15 | 30 | 60 or custom
    detection_mode: str = "presence"  # presence | attention
    warning_sec: int = 3
    fade_before_lock: bool = True
    fade_to_percent: int = 65
    show_warning_banner: bool = True


@dataclass
class PrivacyAlertConfig:
    enabled: bool = True
    trigger_scope: str = "away_only"  # away_only | always
    trigger_dwell_sec: float = 3.0
    leave_hold_sec: int = 3
    require_looking_at_screen: bool = True
    stranger_yaw_limit_deg: float = 42.0
    show_floating_badge: bool = True
    play_sound: bool = False
    use_owner_recognition: bool = True
    solo_stranger_triggers: bool = True
    owner_match_threshold: float = 0.34


@dataclass
class PrivacyGuardConfig:
    enabled: bool = False
    blur_on_stranger: bool = True
    blur_on_look_away: bool = False
    look_away_delay_sec: float = 3.0
    blur_intensity: str = "heavy"  # light | medium | heavy
    target_monitors: str = "all"  # all | primary | custom
    selected_monitor_indices: List[int] = field(default_factory=list)
    unblur_delay_sec: float = 1.5


@dataclass
class SmartDisplayConfig:
    enabled: bool = False
    effect: str = "blur"  # blur | dim
    blur_intensity: str = "medium"  # light | medium | heavy
    dim_percent: int = 65
    start_delay_sec: int = 3  # 0 | 3 | 10
    center_yaw_deg: float = 0.0
    left_yaw_threshold_deg: float = 16.0
    right_yaw_threshold_deg: float = 16.0
    boundary_buffer_deg: float = 4.0
    away_yaw_threshold_deg: float = 48.0
    blur_all_when_away: bool = True


@dataclass
class WatermarkConfig:
    enabled: bool = False
    mode: str = "on_stranger"  # always | on_stranger
    text: str = "内部资料 · {time}"
    angle_deg: int = -25
    font_size: int = 24
    opacity_percent: int = 18


@dataclass
class StrangerCaptureConfig:
    enabled: bool = False
    only_when_away: bool = True
    away_confirm_sec: int = 5
    trigger_seconds: float = 3.0
    cooldown_seconds: int = 60
    save_local_ir_snapshot: bool = True  # Save current monitoring camera snapshot (IR or RGB)
    local_snapshot_style: str = "marked"  # marked | raw | both
    # Optional on-demand secondary local RGB / USB camera high-res capture (zero external hardware)
    local_rgb_capture_enabled: bool = False
    local_rgb_device: str = "auto"  # auto | color:<id> | opencv:<idx_or_url>
    local_rgb_warmup_ms: int = 800
    local_rgb_burst_count: int = 1
    # Optional ADB / external camera capture hook
    adb_capture_enabled: bool = False
    adb_script_path: str = ""
    adb_camera: str = "front"  # front | back | both
    adb_pad_ip: str = ""
    adb_warmup_ms: int = 1200
    # Notifications
    desktop_toast_enabled: bool = True
    sound_alert_enabled: bool = False
    # Feishu webhook
    feishu_webhook_enabled: bool = False
    feishu_webhook_url: str = ""
    feishu_webhook_secret: str = ""
    # Feishu Open API (optional for sending captured image directly)
    feishu_app_enabled: bool = False
    feishu_app_id: str = ""
    feishu_app_secret: str = ""
    feishu_receive_id_type: str = "chat_id"  # chat_id | open_id | user_id
    feishu_receive_id: str = ""
    feishu_send_ir_fallback: bool = True
    # Generic extensible HTTP JSON Webhook (Home Assistant, n8n, Bark, Slack/Discord/DingTalk/WeCom bridges, etc.)
    custom_webhook_enabled: bool = False
    custom_webhook_url: str = ""
    custom_webhook_token: str = ""


@dataclass
class PadBatteryConfig:
    enabled: bool = False
    adb_exe_path: str = ""
    poll_interval_min: int = 5
    low_alert_enabled: bool = True
    low_threshold_percent: int = 20
    repeat_interval_min: int = 60
    suppress_while_charging: bool = True
    offline_alert_enabled: bool = False
    notify_feishu: bool = True
    notify_webhook: bool = False
    notify_toast: bool = True
    notify_sound: bool = False


@dataclass
class CameraConfig:
    source_mode: str = "auto"  # auto | ir | color | opencv
    device_id: str = ""  # WinRT group Id / display name, or OpenCV index ("0") / RTSP URL
    fps: int = 12
    mirror_preview: bool = True
    face_score_threshold: float = 0.62
    min_face_size_px: int = 36
    deflicker: bool = True
    ir_torch_percent: int = 100
    adaptive_fps: bool = True
    low_res_detect: bool = True
    head_pose_mode: str = "auto"  # auto | fused | pnp3d | fast5pt
    sface_low_freq: bool = True


@dataclass
class AppConfig:
    master_enabled: bool = True
    theme: str = "system"  # system | dark | light
    language: str = "auto"  # auto | zh_CN | zh_TW | en_US (or custom locales/<code>.json)
    minimize_to_tray: bool = True
    start_minimized: bool = False
    camera: CameraConfig = field(default_factory=CameraConfig)
    presence: PresenceConfig = field(default_factory=PresenceConfig)
    privacy_alert: PrivacyAlertConfig = field(default_factory=PrivacyAlertConfig)
    privacy_guard: PrivacyGuardConfig = field(default_factory=PrivacyGuardConfig)
    smart_display: SmartDisplayConfig = field(default_factory=SmartDisplayConfig)
    watermark: WatermarkConfig = field(default_factory=WatermarkConfig)
    stranger_capture: StrangerCaptureConfig = field(default_factory=StrangerCaptureConfig)
    pad_battery: PadBatteryConfig = field(default_factory=PadBatteryConfig)

    def to_dict(self) -> Dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict) -> "AppConfig":
        def load_sub(sub_cls, key):
            raw = data.get(key, {})
            if not isinstance(raw, dict):
                return sub_cls()
            valid = {f.name for f in sub_cls.__dataclass_fields__.values()}
            filtered = {k: v for k, v in raw.items() if k in valid}
            return sub_cls(**filtered)

        pres = load_sub(PresenceConfig, "presence")
        if pres.action not in ("lock", "screen_off", "dim"):
            pres.action = "lock"
        pa = load_sub(PrivacyAlertConfig, "privacy_alert")
        if pa.trigger_scope not in ("away_only", "always"):
            pa.trigger_scope = "away_only"

        cam = load_sub(CameraConfig, "camera")
        if cam.source_mode not in ("auto", "ir", "color", "opencv"):
            cam.source_mode = "auto"
        cam.device_id = str(cam.device_id or "").strip()
        cam.fps = max(3, min(30, int(cam.fps)))
        cam.ir_torch_percent = max(0, min(100, int(cam.ir_torch_percent)))
        if cam.head_pose_mode not in ("auto", "fused", "pnp3d", "fast5pt"):
            cam.head_pose_mode = "auto"
        pb = load_sub(PadBatteryConfig, "pad_battery")
        pb.poll_interval_min = max(1, min(120, int(pb.poll_interval_min)))
        pb.low_threshold_percent = max(5, min(80, int(pb.low_threshold_percent)))
        pb.repeat_interval_min = max(5, min(1440, int(pb.repeat_interval_min)))

        sc = load_sub(StrangerCaptureConfig, "stranger_capture")
        if sc.local_snapshot_style not in ("marked", "raw", "both"):
            sc.local_snapshot_style = "marked"
        sc.local_rgb_device = str(sc.local_rgb_device or "auto").strip() or "auto"
        sc.local_rgb_warmup_ms = max(200, min(4000, int(sc.local_rgb_warmup_ms)))
        sc.local_rgb_burst_count = max(1, min(3, int(sc.local_rgb_burst_count)))

        lang_raw = str(data.get("language", "auto") or "auto").strip()
        if not lang_raw or any(ch in lang_raw for ch in ("/", "\\", "..")):
            lang_raw = "auto"

        return cls(
            master_enabled=bool(data.get("master_enabled", True)),
            theme=str(data.get("theme", "system")) if data.get("theme") in ("system", "dark", "light") else "system",
            language=lang_raw,
            minimize_to_tray=bool(data.get("minimize_to_tray", True)),
            start_minimized=bool(data.get("start_minimized", False)),
            camera=cam,
            presence=pres,
            privacy_alert=pa,
            privacy_guard=load_sub(PrivacyGuardConfig, "privacy_guard"),
            smart_display=load_sub(SmartDisplayConfig, "smart_display"),
            watermark=load_sub(WatermarkConfig, "watermark"),
            stranger_capture=sc,
            pad_battery=pb,
        )


def ensure_dirs() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    CAPTURES_DIR.mkdir(parents=True, exist_ok=True)
    MODELS_DIR.mkdir(parents=True, exist_ok=True)


def load_config() -> AppConfig:
    ensure_dirs()
    if not CONFIG_PATH.exists():
        cfg = AppConfig()
        save_config(cfg)
        return cfg
    try:
        raw = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        return AppConfig.from_dict(raw)
    except Exception:
        return AppConfig()


def save_config(cfg: AppConfig) -> None:
    ensure_dirs()
    tmp = CONFIG_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(cfg.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, CONFIG_PATH)
