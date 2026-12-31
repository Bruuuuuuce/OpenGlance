from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import subprocess
import threading
import time
import winsound
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

import cv2
import numpy as np
import requests

from . import __app_name__
from .camera_bridge import capture_local_rgb_photos
from .config import CAPTURES_DIR, EVENTS_PATH, StrangerCaptureConfig, ensure_dirs
from .i18n import format_direction, t


def append_event(event_type: str, summary: str, details: Optional[Dict] = None) -> Dict:
    ensure_dirs()
    rec = {
        "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "type": event_type,
        "summary": summary,
        "details": details or {},
    }
    try:
        with open(EVENTS_PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception:
        pass
    return rec


def load_recent_events(limit: int = 120) -> List[Dict]:
    if not EVENTS_PATH.exists():
        return []
    try:
        lines = EVENTS_PATH.read_text(encoding="utf-8").splitlines()
        out = []
        for l in lines[-limit:]:
            try:
                out.append(json.loads(l))
            except Exception:
                pass
        out.reverse()
        return out
    except Exception:
        return []


def run_adb_photo_capture(cfg: StrangerCaptureConfig, out_dir: Path = CAPTURES_DIR) -> Tuple[bool, List[str], str]:
    """Invoke external ADB capture script (e.g. pad-photo.ps1) headlessly."""
    if not (cfg.adb_script_path or "").strip():
        return False, [], t("未配置外部拍照脚本路径")
    script = Path(cfg.adb_script_path)
    if not script.is_file():
        return False, [], t("找不到拍照脚本：{script}", script=script)
    pad_ip = (cfg.adb_pad_ip or "").strip()
    if not pad_ip:
        return False, [], t("未填写外置设备 IP 地址")

    out_dir.mkdir(parents=True, exist_ok=True)
    cmd = [
        "powershell.exe",
        "-NoLogo",
        "-NoProfile",
        "-ExecutionPolicy",
        "Bypass",
        "-File",
        str(script),
        "-Camera",
        cfg.adb_camera or "front",
        "-PadIp",
        pad_ip,
        "-WarmupMs",
        str(max(200, min(5000, int(cfg.adb_warmup_ms)))),
        "-OutDir",
        str(out_dir),
        "-NoOpen",
    ]
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=35,
            creationflags=creationflags,
            encoding="utf-8",
            errors="replace",
        )
    except subprocess.TimeoutExpired:
        return False, [], t("ADB 外置拍照超时（>35秒）")
    except Exception as e:
        return False, [], t("启动外部拍照脚本失败：{err}", err=e)

    output = (proc.stdout or "") + "\n" + (proc.stderr or "")
    saved: List[str] = []
    for line in output.splitlines():
        m = re.search(r"->\s*(.+?\.jpg)\s*$", line.strip(), re.IGNORECASE)
        if m:
            p = m.group(1).strip()
            if os.path.isfile(p):
                saved.append(p)

    if proc.returncode == 0 and saved:
        return True, saved, t("外置拍照成功（{cnt}张）", cnt=len(saved))
    msg = " ".join(l.strip() for l in output.splitlines() if l.strip())[-240:]
    return False, saved, t("外置拍照失败（exit={rc}）：{msg}", rc=proc.returncode, msg=msg or t("未知错误"))


def upload_feishu_images(
    app_id: str,
    app_secret: str,
    image_paths: List[str],
) -> Tuple[List[str], str]:
    """Authenticate with Feishu self-built app and upload local images to obtain image_keys."""
    if not (app_id.strip() and app_secret.strip()):
        return [], ""
    valid_paths = [p for p in image_paths if p and os.path.isfile(p)]
    if not valid_paths:
        return [], ""

    try:
        tok_r = requests.post(
            "https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal",
            json={"app_id": app_id.strip(), "app_secret": app_secret.strip()},
            timeout=12,
        )
        tok_j = tok_r.json() if tok_r.content else {}
        if tok_j.get("code") != 0 or not tok_j.get("tenant_access_token"):
            return [], f"获取 token 失败：{tok_j.get('msg', tok_r.text)[:120]}"
        token = tok_j["tenant_access_token"]
        headers = {"Authorization": f"Bearer {token}"}

        image_keys: List[str] = []
        last_err = ""
        for p in valid_paths:
            with open(p, "rb") as f:
                up = requests.post(
                    "https://open.feishu.cn/open-apis/im/v1/images",
                    headers=headers,
                    data={"image_type": "message"},
                    files={"image": (os.path.basename(p), f, "image/jpeg")},
                    timeout=25,
                )
            up_j = up.json() if up.content else {}
            if up_j.get("code") == 0 and up_j.get("data", {}).get("image_key"):
                image_keys.append(up_j["data"]["image_key"])
            else:
                last_err = f"传图失败：{up_j.get('msg', up.text)[:100]}"
        return image_keys, ("" if image_keys else last_err)
    except Exception as e:
        return [], f"传图异常：{e}"


def send_feishu_webhook(
    url: str,
    secret: str,
    title: str,
    lines: List[str],
    image_keys: Optional[List[str]] = None,
    template: str = "wathet",
) -> Tuple[bool, str]:
    if not url.strip():
        return False, t("未填写飞书 Webhook URL")

    elements: List[Dict] = [{"tag": "markdown", "content": "\n".join(lines)}]
    for ik in (image_keys or []):
        elements.append({
            "tag": "img",
            "img_key": ik,
            "alt": {"tag": "plain_text", "content": "现场画面快照"},
        })

    body: Dict = {
        "msg_type": "interactive",
        "card": {
            "header": {
                "title": {"tag": "plain_text", "content": title},
                "template": template,
            },
            "elements": elements,
        },
    }
    if secret.strip():
        ts = str(int(time.time()))
        string_to_sign = f"{ts}\n{secret.strip()}"
        hmac_code = hmac.new(
            string_to_sign.encode("utf-8"), digestmod=hashlib.sha256
        ).digest()
        body["timestamp"] = ts
        body["sign"] = base64.b64encode(hmac_code).decode("utf-8")

    try:
        r = requests.post(url.strip(), json=body, timeout=15)
        data = r.json() if r.content else {}
        if r.status_code == 200 and (data.get("code") == 0 or data.get("StatusCode") == 0):
            if image_keys:
                return True, t("飞书图文卡片发送成功（附带 {cnt} 张图片）", cnt=len(image_keys))
            return True, t("飞书状态卡片发送成功")
        return False, t("飞书发送失败：HTTP {code} {detail}", code=r.status_code, detail=str(data)[:160])
    except Exception as e:
        return False, t("飞书发送异常：{err}", err=e)


def send_feishu_unified(
    cfg: StrangerCaptureConfig,
    title: str,
    lines: List[str],
    image_paths: Optional[List[str]] = None,
    template: str = "wathet",
) -> Tuple[bool, str]:
    """Unified Feishu push: Webhook text card + optional App ID/Secret image upload (no chat_id needed)."""
    imgs = [p for p in (image_paths or []) if p and os.path.isfile(p)]
    url = cfg.feishu_webhook_url.strip()
    app_id = cfg.feishu_app_id.strip()
    app_sec = cfg.feishu_app_secret.strip()

    if url:
        image_keys: List[str] = []
        up_note = ""
        if app_id and app_sec and imgs:
            image_keys, up_note = upload_feishu_images(app_id, app_sec, imgs)
        ok, msg = send_feishu_webhook(
            url,
            cfg.feishu_webhook_secret,
            title,
            lines,
            image_keys=image_keys,
            template=template,
        )
        if up_note:
            msg = f"{msg}（{up_note}）"
        return ok, msg

    if app_id and app_sec and cfg.feishu_receive_id.strip():
        return send_feishu_app_with_images(
            app_id,
            app_sec,
            cfg.feishu_receive_id_type,
            cfg.feishu_receive_id,
            title,
            lines,
            imgs,
            template=template,
        )

    return False, "未填写飞书 Webhook URL"


def send_feishu_app_with_images(
    app_id: str,
    app_secret: str,
    receive_id_type: str,
    receive_id: str,
    title: str,
    lines: List[str],
    image_paths: List[str],
    template: str = "wathet",
) -> Tuple[bool, str]:
    if not (app_id.strip() and app_secret.strip() and receive_id.strip()):
        return False, "飞书自建应用参数不完整（需要 App ID / App Secret / Receive ID）"

    try:
        tok_r = requests.post(
            "https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal",
            json={"app_id": app_id.strip(), "app_secret": app_secret.strip()},
            timeout=12,
        )
        tok_j = tok_r.json()
        if tok_j.get("code") != 0 or not tok_j.get("tenant_access_token"):
            return False, f"获取 tenant_access_token 失败：{tok_j.get('msg', tok_r.text)[:140]}"
        token = tok_j["tenant_access_token"]
        headers = {"Authorization": f"Bearer {token}"}

        image_keys: List[str] = []
        for p in image_paths:
            if not p or not os.path.isfile(p):
                continue
            with open(p, "rb") as f:
                up = requests.post(
                    "https://open.feishu.cn/open-apis/im/v1/images",
                    headers=headers,
                    data={"image_type": "message"},
                    files={"image": (os.path.basename(p), f, "image/jpeg")},
                    timeout=25,
                )
            up_j = up.json() if up.content else {}
            if up_j.get("code") == 0 and up_j.get("data", {}).get("image_key"):
                image_keys.append(up_j["data"]["image_key"])

        elements: List[Dict] = [{"tag": "markdown", "content": "\n".join(lines)}]
        for ik in image_keys:
            elements.append({
                "tag": "img",
                "img_key": ik,
                "alt": {"tag": "plain_text", "content": "现场画面快照"},
            })

        card = {
            "header": {
                "title": {"tag": "plain_text", "content": title},
                "template": template,
            },
            "elements": elements,
        }
        send_r = requests.post(
            f"https://open.feishu.cn/open-apis/im/v1/messages?receive_id_type={receive_id_type.strip() or 'chat_id'}",
            headers={**headers, "Content-Type": "application/json; charset=utf-8"},
            json={
                "receive_id": receive_id.strip(),
                "msg_type": "interactive",
                "content": json.dumps(card, ensure_ascii=False),
            },
            timeout=15,
        )
        send_j = send_r.json() if send_r.content else {}
        if send_j.get("code") == 0:
            return True, f"飞书应用卡片发送成功（附带 {len(image_keys)} 张图片）"
        return False, f"飞书应用发送失败：{send_j.get('msg', send_r.text)[:160]}"
    except Exception as e:
        return False, f"飞书应用推送异常：{e}"


def send_generic_webhook(
    url: str,
    token: str,
    event_type: str,
    title: str,
    lines: List[str],
    severity: str = "info",
    metadata: Optional[Dict] = None,
) -> Tuple[bool, str]:
    """Send structured JSON webhook for Home Assistant, n8n, Bark, Slack/Discord/DingTalk/WeCom relays, etc."""
    endpoint = (url or "").strip()
    if not endpoint:
        return False, t("未填写通用 Webhook URL")

    payload = {
        "app": __app_name__,
        "event": event_type,
        "severity": severity,
        "title": title,
        "message": "\n".join(lines),
        "lines": lines,
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "metadata": metadata or {},
    }
    headers = {"Content-Type": "application/json; charset=utf-8", "User-Agent": f"{__app_name__}/1.0"}
    tok = (token or "").strip()
    if tok:
        headers["Authorization"] = tok if " " in tok else f"Bearer {tok}"

    try:
        r = requests.post(endpoint, json=payload, headers=headers, timeout=12)
        if 200 <= r.status_code < 300:
            return True, t("通用 Webhook 推送成功（HTTP {code}）", code=r.status_code)
        return False, t("通用 Webhook 推送失败：HTTP {code} {detail}", code=r.status_code, detail=r.text[:120])
    except Exception as e:
        return False, t("通用 Webhook 异常：{err}", err=e)


@dataclass
class AlertMessage:
    event_type: str
    title: str
    lines: List[str]
    severity: str = "info"  # info | warning | critical
    template: str = "wathet"
    image_paths: List[str] = field(default_factory=list)
    metadata: Dict = field(default_factory=dict)


class NotificationChannel(ABC):
    """Extensible base class for OpenGlance notification channels.

    To add a new channel (e.g. DingTalk, WeCom, Telegram, Discord, Home Assistant),
    subclass NotificationChannel and call register_notification_channel(YourChannel()).
    """

    name: str = "base"

    @abstractmethod
    def is_enabled(self, cfg: StrangerCaptureConfig) -> bool:
        ...

    @abstractmethod
    def send(self, msg: AlertMessage, cfg: StrangerCaptureConfig) -> Tuple[bool, str]:
        ...


class FeishuChannel(NotificationChannel):
    name = "feishu"

    def is_enabled(self, cfg: StrangerCaptureConfig) -> bool:
        return bool(cfg.feishu_webhook_enabled or cfg.feishu_app_enabled)

    def send(self, msg: AlertMessage, cfg: StrangerCaptureConfig) -> Tuple[bool, str]:
        return send_feishu_unified(cfg, msg.title, msg.lines, msg.image_paths, template=msg.template)


class GenericWebhookChannel(NotificationChannel):
    name = "generic_webhook"

    def is_enabled(self, cfg: StrangerCaptureConfig) -> bool:
        return bool(cfg.custom_webhook_enabled and cfg.custom_webhook_url.strip())

    def send(self, msg: AlertMessage, cfg: StrangerCaptureConfig) -> Tuple[bool, str]:
        return send_generic_webhook(
            cfg.custom_webhook_url,
            cfg.custom_webhook_token,
            msg.event_type,
            msg.title,
            msg.lines,
            severity=msg.severity,
            metadata=msg.metadata,
        )


DEFAULT_NOTIFICATION_CHANNELS: List[NotificationChannel] = [
    FeishuChannel(),
    GenericWebhookChannel(),
]


def register_notification_channel(channel: NotificationChannel) -> None:
    """Register a custom NotificationChannel plugin at runtime."""
    for i, existing in enumerate(DEFAULT_NOTIFICATION_CHANNELS):
        if existing.name == channel.name:
            DEFAULT_NOTIFICATION_CHANNELS[i] = channel
            return
    DEFAULT_NOTIFICATION_CHANNELS.append(channel)


class CaptureNotifier:
    """Runs attention capture (local monitor snapshot + optional secondary RGB + optional ADB + notifications) asynchronously."""

    def __init__(
        self,
        on_event: Optional[Callable[[Dict], None]] = None,
        on_toast: Optional[Callable[[str, str], None]] = None,
    ) -> None:
        self._on_event = on_event
        self._on_toast = on_toast
        self._busy = threading.Lock()

    def trigger_stranger_capture(
        self,
        cfg: StrangerCaptureConfig,
        dwell_sec: float,
        direction: str,
        face_count: int,
        ir_frame_gray: Optional[np.ndarray],
        ir_annotated_bgr: Optional[np.ndarray],
        active_is_color: bool = False,
    ) -> bool:
        if not self._busy.acquire(blocking=False):
            return False

        frame_copy = None if ir_frame_gray is None else ir_frame_gray.copy()
        ann_copy = None if ir_annotated_bgr is None else ir_annotated_bgr.copy()

        def worker():
            try:
                self._run_pipeline(cfg, dwell_sec, direction, face_count, frame_copy, ann_copy, active_is_color)
            finally:
                self._busy.release()

        threading.Thread(target=worker, daemon=True, name="StrangerCaptureWorker").start()
        return True

    def _run_pipeline(
        self,
        cfg: StrangerCaptureConfig,
        dwell_sec: float,
        direction: str,
        face_count: int,
        ir_gray: Optional[np.ndarray],
        ir_ann: Optional[np.ndarray],
        active_is_color: bool = False,
    ) -> None:
        ensure_dirs()
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        saved_local: List[str] = []
        saved_rgb: List[str] = []
        saved_adb: List[str] = []
        notes: List[str] = []

        if cfg.sound_alert_enabled:
            try:
                winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
            except Exception:
                pass

        if cfg.desktop_toast_enabled and self._on_toast:
            self._on_toast(
                t("屏幕状态提醒"),
                t("方位：{dir} | 持续 {sec:.1f}s | 正在后台记录...", dir=format_direction(direction), sec=dwell_sec),
            )

        if cfg.save_local_ir_snapshot:
            style = cfg.local_snapshot_style if cfg.local_snapshot_style in ("marked", "raw", "both") else "marked"
            if style in ("marked", "both") and ir_ann is not None:
                p_ann = CAPTURES_DIR / f"snapshot_{ts}_marked.jpg"
                cv2.imwrite(str(p_ann), ir_ann, [int(cv2.IMWRITE_JPEG_QUALITY), 92])
                saved_local.append(str(p_ann))
            if style in ("raw", "both") and ir_gray is not None:
                p_raw = CAPTURES_DIR / f"snapshot_{ts}_raw.jpg"
                cv2.imwrite(str(p_raw), ir_gray, [int(cv2.IMWRITE_JPEG_QUALITY), 92])
                saved_local.append(str(p_raw))
            elif not saved_local and ir_gray is not None:
                p_raw = CAPTURES_DIR / f"snapshot_{ts}_raw.jpg"
                cv2.imwrite(str(p_raw), ir_gray, [int(cv2.IMWRITE_JPEG_QUALITY), 92])
                saved_local.append(str(p_raw))

        if cfg.local_rgb_capture_enabled:
            dev_spec = (cfg.local_rgb_device or "auto").strip() or "auto"
            if active_is_color and dev_spec == "auto" and ir_gray is not None:
                # Already running on the local Color camera: save crisp current frame directly without locking conflict
                p_rgb = CAPTURES_DIR / f"rgb_capture_{ts}.jpg"
                if cv2.imwrite(str(p_rgb), ir_gray, [int(cv2.IMWRITE_JPEG_QUALITY), 92]):
                    saved_rgb.append(str(p_rgb))
                    notes.append(t("复用当前彩色镜头抓拍（1张）"))
            else:
                ok_rgb, paths_rgb, msg_rgb = capture_local_rgb_photos(
                    CAPTURES_DIR,
                    device_spec=dev_spec,
                    warmup_ms=cfg.local_rgb_warmup_ms,
                    burst_count=cfg.local_rgb_burst_count,
                )
                saved_rgb.extend(paths_rgb)
                notes.append(msg_rgb)
                if ok_rgb and cfg.desktop_toast_enabled and self._on_toast:
                    self._on_toast(t("本机高清抓拍已完成"), f"{msg_rgb} -> {os.path.basename(paths_rgb[0])}")

        if cfg.adb_capture_enabled:
            ok, paths, msg = run_adb_photo_capture(cfg, CAPTURES_DIR)
            saved_adb.extend(paths)
            notes.append(msg)
            if ok and cfg.desktop_toast_enabled and self._on_toast:
                self._on_toast(t("自动记录已完成"), f"{msg} -> {os.path.basename(paths[0])}")

        dir_lbl = format_direction(direction)
        card_title = t("屏幕状态提醒（{dir}）", dir=dir_lbl)
        card_lines = [
            t("**时间**：{ts}", ts=now_str),
            t("**状态**：检测到他人持续注视屏幕 **{sec:.1f} 秒**", sec=dwell_sec),
            t("**方位**：{dir} ｜ **画面人数**：{cnt}", dir=dir_lbl, cnt=face_count),
        ]
        if saved_rgb:
            card_lines.append(t("**本机彩照**：`{files}`", files=", ".join(os.path.basename(x) for x in saved_rgb)))
        if saved_adb:
            card_lines.append(t("**外置设备快照**：`{files}`", files=", ".join(os.path.basename(x) for x in saved_adb)))
        if saved_local:
            card_lines.append(t("**监测镜头快照**：`{files}`", files=", ".join(os.path.basename(x) for x in saved_local)))
        if notes:
            card_lines.append(t("**执行详情**：{notes}", notes="；".join(notes)))

        imgs = list(saved_rgb) + list(saved_adb)
        if cfg.feishu_send_ir_fallback and saved_local:
            imgs.extend(saved_local)
        alert_msg = AlertMessage(
            event_type="attention_record",
            title=card_title,
            lines=card_lines,
            severity="warning",
            template="wathet",
            image_paths=imgs,
            metadata={
                "dwell_sec": round(dwell_sec, 2),
                "direction": direction,
                "face_count": face_count,
                "rgb_photos": [os.path.basename(x) for x in saved_rgb],
                "adb_photos": [os.path.basename(x) for x in saved_adb],
                "local_photos": [os.path.basename(x) for x in saved_local],
                "ir_photos": [os.path.basename(x) for x in saved_local],
            },
        )
        for ch in DEFAULT_NOTIFICATION_CHANNELS:
            if ch.is_enabled(cfg):
                _ok_ch, msg_ch = ch.send(alert_msg, cfg)
                notes.append(msg_ch)

        rec = append_event(
            "auto_record",
            t(
                "他人注视 {sec:.1f}s（{dir}）| {detail}",
                sec=dwell_sec,
                dir=dir_lbl,
                detail="；".join(notes) if notes else t("已本地留存"),
            ),
            {
                "dwell_sec": round(dwell_sec, 2),
                "direction": direction,
                "face_count": face_count,
                "rgb_photos": saved_rgb,
                "adb_photos": saved_adb,
                "local_photos": saved_local,
                "ir_photos": saved_local,
            },
        )
        if self._on_event:
            self._on_event(rec)
