# OpenGlance

**An open-source, ultra-low-CPU spatial awareness, 3D head-pose Smart Display, and screen shield utility for Windows — supporting Windows Hello IR cameras, standard RGB/USB webcams, and virtual cameras.**

English | [简体中文](README.zh-CN.md)

[![Windows 10/11](https://img.shields.io/badge/platform-Windows%2010%20%2F%2011-0078D6)](#requirements)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776AB)](#quick-start)
[![License: MIT](https://img.shields.io/badge/license-MIT-14B8A6)](LICENSE)

---

## Why OpenGlance?

Modern laptops ship with dedicated **Windows Hello 850nm/940nm infrared cameras** that sit idle 99.9% of the day, while desktop PCs and older laptops rely on standard **RGB / USB webcams** or virtual cameras (OBS, DroidCam, Camo). OEM utilities (such as Glance by Mirametrix) are often OEM-locked, suffer from IR strobe flicker on newer modules, or conflict with Windows Hello passkeys.

**OpenGlance** natively drives both **Windows Hello IR sensors** and **regular RGB / USB / DirectShow virtual cameras** via `WinRT MediaFrameReader` + OpenCV fallback, delivering a **< 1.5% CPU**, privacy-first, extensible desktop awareness engine — running 100% locally on your machine.

### Key Highlights

- **Universal Multi-Camera Capture (`IrCapture.cs` + `camera_bridge.py`)**
  - **Auto IR-first with seamless RGB fallback**: Prefers Windows Hello 10-bit Infrared (`640×480` over YUY2/Gray16) for pitch-black low-light sensing, and automatically falls back to built-in/USB **WinRT Color** or **DirectShow / virtual cameras** (OBS Virtual Camera, DroidCam, Camo, Iriun) when no IR hardware is present.
  - **Live Camera Switcher**: Pick any detected IR, Color, or DirectShow camera directly inside **「预览与校准」**; IR-only controls (illuminator slider & Windows Hello Passkey handoff) automatically adapt when running on a standard RGB webcam.
  - **IR Image Pipeline**: **Highlight-aware deadband Auto Exposure (AE)** + **Log-HDR tone mapping** + **Live IR illuminator dimming (`0–100%`)** with active PWM remapping for Realtek DMFT modules (no stream restart).
- **Zero-Conflict Windows Hello Auto-Handoff**
  - **Lock Screen & Sleep**: `WTSRegisterSessionNotification` + `WM_POWERBROADCAST` + secure-desktop watchdog release the IR sensor instantly so Windows Hello Face unlock works natively.
  - **Passkeys / Edge Passwords / UAC**: Event-driven `SetWinEventHook` (`0%` CPU) detects `CredentialUIBroker` (`Credential Dialog Xaml Host`) within milliseconds, sends `FASTQUIT` to release exclusive sensor control before `WbioSrvc` opens the camera, and automatically resumes monitoring once authentication finishes.
- **Frontier Lightweight 3D Head Pose Estimation (`~0.25°` stationary std)**
  - **Dual-modality fusion**: MediaPipe V2 478-point 3D rigid upper-skull mesh (35 bony landmarks excluding eyelids/lips/jaw → `SQPNP + Levenberg-Marquardt` 6-DoF `[R|t]`) + **6DRepNet-MobileNetV2** (`SO(3)` continuous 6D rotation with pinhole perspective-parallax compensation).
  - **Landmark-guided stabilized ROI** kills detector bounding-box jitter before inference.
  - **Zero-hysteresis Innovation-Adaptive Kalman Filter** with 1-frame Hampel outlier gating — eliminates left/right return-to-center drift and single-frame spikes.
- **Glance-Class Desktop Modules (Mixed-DPI Multi-Monitor Aware)**
  - **Presence Detection**: Auto-lock, screen-off, or dim after leaving your desk, with smooth pre-action fade warning.
  - **Attention Guard & Screen Shield**: Discreet corner compass-eye indicator (shows onlooker direction), optional full-screen Acrylic blur (`Ctrl+Alt+B` instant override), and dynamic anti-screenshot watermark.
  - **Smart Display**: Multi-monitor head-yaw focus dimming/blurring with configurable **edge dual-clear buffer** and one-click `0°` center calibration.
  - **Owner Face Recognition**: Local SFace 128-D embeddings distinguish you from onlookers (stored strictly offline).
- **Ultra-Low Background CPU (`< 1.5%` on 12-thread CPU)**
  - Spin-free ONNX Runtime (`allow_spinning=0`), OpenCV thread cap, adaptive background FPS (`4 FPS` when calm & minimized → instant `12 FPS` on activity/preview), optional `320×240` detection downscale, on-demand 3D pose mode, low-frequency SFace re-check, and hidden-window radar/UI sleep.
- **Zero-External-Hardware Snapshots, Notifications & Device Hooks**
  - **Built-in Local Capture (No Extra Devices Needed)**: Automatically saves snapshots from your active monitoring camera (annotated, raw, or both). On dual-camera laptops running low-power IR monitoring, you can also enable **On-Demand Secondary RGB Capture** to wake your built-in Color/USB camera for 1–3 high-res color photos (`1080p`/`720p`) and immediately close it.
  - Pluggable `NotificationChannel` architecture with built-in **Feishu (Webhook + image upload without `chat_id`)** and **Generic JSON Webhook** (Home Assistant, n8n, Bark, Slack/Discord/DingTalk/WeCom relays).
  - Optional external **ADB remote camera hook** (template in `scripts/adb_photo_example.ps1`) & **Android WiFi ADB battery monitor** with low-battery and offline alerts.

---

## Architecture

```mermaid
flowchart LR
    IR["Windows Hello IR / RGB Webcam\n(WinRT + DirectShow Virtual Cam)"] --> Native["native/IrCapture.exe / OpenCV\n10-bit IR AE+HDR or BGR24 RGB"]
    Native -->|"Binary Pipe (IRF1)"| Bridge["openglance/camera_bridge.py\nAdaptive FPS + Mild CLAHE"]
    Bridge --> Vision["openglance/vision_engine.py\nYuNet + SFace"]
    Vision --> Pose["openglance/head_pose.py\n478-pt 3D SQPNP + 6DRepNet-MNv2\n+ Adaptive Kalman"]
    Pose --> Engine["openglance/privacy_engine.py\nPresence · Shield · Smart Display"]
    Engine --> Overlays["openglance/overlays.py\nPer-Monitor Blur · Watermark · Eye Badge"]
    Engine --> Notify["openglance/notifier.py\nFeishu · Generic Webhook · ADB Hook"]
    Hello["openglance/hello_watcher.py\nSetWinEventHook (0% CPU)"] -.->|"FASTQUIT <50ms handoff"| Bridge
    Pad["openglance/pad_battery.py\nOptional WiFi ADB Battery Monitor"] --> Notify
```

---

## Requirements

- **OS**: Windows 10 (1903+) or Windows 11 (x64).
- **Camera**: Any **Windows Hello Infrared camera** (recommended for dark-room & invisible sensing), **built-in/USB RGB webcam**, or **DirectShow virtual camera** (OBS, DroidCam, Camo, etc.).
- **Python**: Python 3.10 – 3.12.
- **Build Tools**: **None required** — `scripts/build_native.ps1` compiles `native/IrCapture.cs` using the `.NET Framework 4.x` compiler built into every Windows 10/11 installation.

---

## Quick Start

```powershell
# 1. Clone repository
git clone https://github.com/Bruuuuuuce/OpenGlance.git
cd OpenGlance

# 2. Create virtual environment and install Python dependencies
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

# 3. Download and verify pretrained ONNX models (SHA-256 checked, ~50 MB total)
python scripts/download_models.py

# 4. Compile the native WinRT IR capture bridge (takes ~2 seconds, no VS needed)
powershell -ExecutionPolicy Bypass -File scripts/build_native.ps1

# 5. Launch OpenGlance
.\Start-OpenGlance.bat
```

> **Hotkeys:** `Ctrl+Alt+B` temporarily dismisses Screen Shield for 10s · `Ctrl+Alt+P` pauses/resumes sensing.

---

## Measured Performance (12-Thread Laptop CPU, 640×480 10-bit IR)

| Profile | Total CPU | Inference / Frame | Notes |
| --- | --- | --- | --- |
| Tray Background (Default Adaptive) | **`~0.9%`** (+ `0.46%` native) | `7.2 ms` | 4 FPS calm + `320×240` detect + on-demand pose |
| Smart Display Lite (`pnp3d`, 12 FPS) | **`~2.1%`** | `22.0 ms` | 478-pt 3D rigid-skull SQPNP |
| Live Preview / Full 3D Fusion (12 FPS) | **`~2.7%`** | `20.9 ms` | 478-pt 3D SQPNP + 6DRepNet-MNv2 (`0.25°` jitter std) |

---

## Extending OpenGlance

### Adding a Custom Notification Channel

Subclass `NotificationChannel` in `openglance/notifier.py` and register it with `register_notification_channel(...)`:

```python
from openglance.notifier import AlertMessage, NotificationChannel, register_notification_channel

class TelegramChannel(NotificationChannel):
    name = "telegram"

    def is_enabled(self, cfg) -> bool:
        return True

    def send(self, msg: AlertMessage, cfg):
        # Send msg.title, msg.lines, msg.image_paths via Bot API
        return True, "Telegram sent"

register_notification_channel(TelegramChannel())
```

Or use the built-in **Generic Webhook** card in **「记录与通知」** to POST structured JSON directly to Home Assistant, n8n, Bark, or any custom endpoint without writing code.

---

## Privacy & Security

- **100% Local Processing**: All face detection, 3D head pose, and owner embedding matching run strictly offline on your CPU.
- **No Telemetry**: Network requests are made *only* when you explicitly configure and enable Feishu or Generic Webhook notifications, or run `scripts/download_models.py`.
- **Clean Git Hygiene**: Runtime configs (`data/config.json`), facial embeddings (`data/owner_embeddings.npy`), event logs (`data/events.jsonl`), and snapshots (`captures/`) are excluded via `.gitignore`.

---

## License

Released under the [MIT License](LICENSE). See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for upstream open-source model and library attributions.
