# OpenGlance

**An open-source, ultra-low-CPU presence detection, 3D head-pose Smart Display, and screen protection utility for Windows 10 & 11 — compatible with Windows Hello IR cameras, standard RGB/USB webcams, and virtual cameras.**

English | [简体中文](README.zh-CN.md)

[![Windows 10/11](https://img.shields.io/badge/platform-Windows%2010%20%2F%2011%20(x64)-0078D6)](#installation)
[![Cameras](https://img.shields.io/badge/cameras-Windows%20Hello%20IR%20%7C%20RGB%20%7C%20Virtual-14B8A6)](#camera-compatibility)
[![Languages](https://img.shields.io/badge/UI-English%20%7C%20%E7%AE%80%E4%BD%93%20%7C%20%E7%B9%81%E9%AB%94-0EA5E9)](#key-features)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776AB)](#option-2-run-or-build-from-source)
[![License: MIT](https://img.shields.io/badge/license-MIT-14B8A6)](LICENSE)

---

<p align="center">
  <img src="docs/images/ui-overview-en-dark.png" alt="OpenGlance Dark Mode (English) — Safety & Presence Overview" width="49%" />
  <img src="docs/images/ui-preview-light.png" alt="OpenGlance Light Mode — Live Preview & Camera Switcher" width="49%" />
</p>

---

## Overview

**OpenGlance** brings modern, hardware-agnostic spatial awareness to any Windows PC — laptops with Windows Hello infrared sensors, desktops with USB webcams, and multi-monitor workstations alike.

Running **100% locally on your CPU** at **< 1.5% background utilization**, OpenGlance delivers presence-based auto-lock/dimming, discreet onlooker direction alerts, instant screen blur shielding, and smooth 3D head-pose multi-monitor focus switching — without OEM lock-in, cloud accounts, or Windows Hello conflicts.

---

## Key Features

- **Universal Camera Support (Zero OEM Lock-In)**
  - **Windows Hello Infrared (Preferred Automatically)**: Direct 10-bit capture via native `WinRT MediaFrameReader` (`640×480` YUY2/Gray16) for pitch-black low-light sensing, equipped with highlight-aware deadband Auto Exposure (AE), 1024-entry Log-HDR tone mapping, and live zero-restart IR illuminator dimming (`0–100%`).
  - **Standard RGB / USB & Virtual Cameras**: Seamlessly supports built-in laptop webcams, external USB cameras, and DirectShow virtual cameras (OBS Virtual Camera, DroidCam, Camo, Iriun) with live camera switching inside the app.
- **Zero-Conflict Windows Hello & Passkey Handoff**
  - **Lock Screen & Sleep**: Releases the camera immediately via `WTSRegisterSessionNotification` + `WM_POWERBROADCAST` + secure-desktop watchdog so Windows Hello Face unlock works natively.
  - **Passkeys, Browser Passwords & UAC**: Event-driven `SetWinEventHook` (`0%` CPU) detects `CredentialUIBroker` within milliseconds, releases exclusive IR sensor control via `FASTQUIT` before Windows Biometric Service opens the sensor, and resumes automatically afterward. (Skipped automatically when using a non-IR RGB webcam.)
- **Lightweight 3D Head-Pose Estimation (`~0.25°` Stationary Std)**
  - Dual-modality fusion combining **MediaPipe V2 478-point 3D rigid upper-skull mesh** (35 bony landmarks excluding eyelids/lips/jaw → `SQPNP + LM`) and **6DRepNet-MobileNetV2** (`SO(3)` continuous 6D rotation with pinhole parallax compensation).
  - Landmark-guided stabilized ROI + zero-hysteresis Innovation-Adaptive Kalman Filter with 1-frame Hampel outlier gating eliminates return-to-center drift and single-frame jitter.
- **Complete Desktop Awareness Suite (Mixed-DPI Multi-Monitor Aware)**
  - **Presence Detection**: Auto-lock, display sleep, or dim after leaving your workstation, with smooth pre-action fade warning.
  - **Attention Guard & Screen Shield**: Discreet corner compass-eye indicator showing onlooker direction, instant full-screen Acrylic blur (`Ctrl+Alt+B` quick override), dynamic anti-screenshot watermark, and offline **SFace** owner identity matching.
  - **Smart Display**: Automatically dims or blurs unattended displays across multi-monitor setups, complete with an **edge dual-clear buffer** and one-click `0°` center calibration.
- **Ultra-Low Background CPU (`< 1.5%` on 12-Thread CPUs)**
  - Spin-free ONNX Runtime (`allow_spinning=0`), adaptive `4 FPS` calm background scheduling (instant ramp to full FPS on activity or live preview), optional `320×240` detection downscale, on-demand 3D pose, low-frequency SFace re-check, and hidden-window UI sleep.
- **Zero-External-Hardware Snapshots & Extensible Notifications**
  - **Built-In Capture**: Saves snapshots from your active monitoring camera (annotated, raw, or both). On dual-camera laptops running low-power IR sensing, optionally enables **On-Demand Secondary RGB Capture** to wake your built-in Color/USB webcam for 1–3 high-resolution photos (`1080p`/`720p`) and immediately close it.
  - **Notifications & Optional Extensions**: Pluggable `NotificationChannel` interface with built-in **Feishu** (Webhook card + image upload without `chat_id`) and **Generic JSON Webhook** (Home Assistant, n8n, Bark, Slack/Discord/DingTalk/WeCom relays), plus optional external ADB capture script hooks (`scripts/adb_photo_example.ps1`) and Android battery monitoring.
- **Everyday Desktop Polish & Multi-Language UI**
  - **Built-in Localization (`English`, `简体中文`, `繁體中文`)**: Automatically matches your Windows display language, supports live zero-restart switching in the sidebar or settings, and auto-discovers community JSON translations dropped into `locales/`.
  - Adaptive Light / Dark / Follow-System themes, per-user Windows login autostart (no UAC required), silent tray startup, single-instance guard, global hotkeys, and local `data/crash.log` diagnostics.

---

## Camera Compatibility

| Camera Type | Low-Light / Dark Room | Live IR Dimming | Windows Hello Handoff | Color Snapshots |
| --- | :---: | :---: | :---: | :---: |
| **Windows Hello IR Camera** (Built-in / USB) | Yes (850/940nm) | Supported HW | Automatic (`<50ms`) | Via secondary RGB camera |
| **Standard RGB / USB Webcam** (WinRT Color) | Ambient light | Auto-hidden | Not needed (no conflict) | Native full-color |
| **Virtual Camera** (OBS, DroidCam, Camo, Iriun) | Depends on source | Auto-hidden | Not needed (no conflict) | Native full-color |

---

## Installation

### Option 1: Portable Release (Recommended for General Users — No Python Required)

1. Open [**Releases**](https://github.com/Bruuuuuuce/OpenGlance/releases) and download **`OpenGlance-vX.Y.Z-win64.zip`**.
2. Extract the archive to any folder (e.g. `D:\Apps\OpenGlance\`). All 4 SHA-256 verified ONNX models and `native/IrCapture.exe` are pre-bundled.
3. Double-click **`OpenGlance.exe`**.

> **Windows SmartScreen Note:** Community open-source releases do not include a paid EV code-signing certificate, so Windows Defender SmartScreen may display a prompt on first launch. You can verify the download against `SHA256SUMS.txt`, inspect the automated build logs in [GitHub Actions](https://github.com/Bruuuuuuce/OpenGlance/actions), click **More info → Run anyway**, or build from source below.

### Option 2: Run or Build from Source

**System Requirements:** Windows 10 (1903+) or Windows 11 (x64) · Python 3.10 – 3.12 · No Visual Studio required (`scripts/build_native.ps1` uses the `.NET Framework 4.x` compiler built into Windows).

```powershell
# 1. Clone repository
git clone https://github.com/Bruuuuuuce/OpenGlance.git
cd OpenGlance

# 2. Create virtual environment and install dependencies
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

# 3. Download and verify pretrained ONNX models (~50 MB) and optional Inter UI font (~0.8 MB)
python scripts/download_models.py
python scripts/download_fonts.py

# 4. Compile the native WinRT camera capture bridge (~2 seconds)
powershell -ExecutionPolicy Bypass -File scripts/build_native.ps1

# 5. Launch OpenGlance
.\Start-OpenGlance.bat
```

To build your own standalone portable ZIP locally:

```powershell
pip install pyinstaller>=6.10.0
powershell -ExecutionPolicy Bypass -File scripts/build_portable.ps1 -Version v1.2.0
```

> **Global Hotkeys:** `Ctrl+Alt+B` temporarily dismisses Screen Shield for 10s · `Ctrl+Alt+P` pauses or resumes sensing.

---

## Measured Performance (12-Thread Laptop CPU, 640×480 10-bit IR)

| Profile | Total CPU | Inference / Frame | Configuration |
| --- | :---: | :---: | --- |
| Tray Background (Default Adaptive) | **`~0.9%`** (+ `0.46%` native) | `7.2 ms` | `4 FPS` calm + `320×240` detect + on-demand pose |
| Smart Display Lite (`pnp3d`, 12 FPS) | **`~2.1%`** | `22.0 ms` | 478-pt 3D rigid-skull SQPNP |
| Live Preview / Full 3D Fusion (12 FPS) | **`~2.7%`** | `20.9 ms` | 478-pt 3D SQPNP + 6DRepNet-MNv2 (`0.25°` jitter std) |

---

## Architecture

```mermaid
flowchart LR
    Cam["Windows Hello IR / RGB / Virtual Camera\n(WinRT MediaFrameReader + DirectShow)"] --> Native["native/IrCapture.exe / OpenCV\n10-bit IR AE+HDR or BGR24 RGB"]
    Native -->|"Binary Pipe (IRF1)"| Bridge["openglance/camera_bridge.py\nAdaptive FPS · Multi-Camera · Burst RGB"]
    Bridge --> Vision["openglance/vision_engine.py\nYuNet + SFace"]
    Vision --> Pose["openglance/head_pose.py\n478-pt 3D SQPNP + 6DRepNet-MNv2\n+ Adaptive Kalman"]
    Pose --> Engine["openglance/privacy_engine.py\nPresence · Attention Guard · Smart Display"]
    Engine --> Overlays["openglance/overlays.py\nPer-Monitor Blur · Watermark · Eye Badge"]
    Engine --> Notify["openglance/notifier.py\nLocal Snapshots · Feishu · Generic Webhook"]
    Hello["openglance/hello_watcher.py\nSetWinEventHook (0% CPU)"] -.->|"FASTQUIT <50ms handoff"| Bridge
```

---

## Extending OpenGlance

### Adding a Custom Notification Channel

Subclass `NotificationChannel` in [openglance/notifier.py](openglance/notifier.py) and register it via `register_notification_channel(...)`:

```python
from openglance.notifier import AlertMessage, NotificationChannel, register_notification_channel

class TelegramChannel(NotificationChannel):
    name = "telegram"

    def is_enabled(self, cfg) -> bool:
        return True

    def send(self, msg: AlertMessage, cfg):
        # Send msg.title, msg.lines, and msg.image_paths via Bot API
        return True, "Telegram sent"

register_notification_channel(TelegramChannel())
```

Or enable **Generic Webhook** in the UI to POST structured JSON payloads directly to Home Assistant, n8n, Bark, Slack, Discord, or custom relays without writing code.

### Adding a New UI Language

OpenGlance auto-discovers JSON locale files in [`locales/`](locales/). To contribute a new language (e.g., Japanese `ja_JP.json`), copy `locales/en_US.json`, update `_meta.code` / `_meta.name`, translate the values, and drop it into `locales/` — no code changes or rebuild required.

---

## Privacy & Security

- **100% Local On-Device Inference**: Face detection, 3D head pose estimation, and owner embeddings are processed entirely offline on your CPU — no frames or biometric vectors ever leave your device.
- **Zero Telemetry**: Network requests occur *only* when you explicitly configure and enable Webhook/Feishu notifications, or when running `scripts/download_models.py` from source.
- **Portable & Clean Storage**: Runtime configs (`data/config.json`), local facial embeddings (`data/owner_embeddings.npy`), logs (`data/events.jsonl`, `data/crash.log`), and snapshots (`captures/`) stay inside the app directory and are strictly excluded from Git.

---

## Roadmap

- [x] `v1.0.0`: Multi-camera support (Windows Hello IR + RGB/USB + Virtual), 3D head-pose Smart Display, zero-conflict Passkey handoff, zero-external-hardware RGB burst capture, Windows autostart, standalone portable Release bundle.
- [x] `v1.1.0`: Runtime multi-language UI (`English` / `简体中文` / `繁體中文`) with automatic OS language detection, zero-restart switching, and extensible JSON locale packs (`locales/*.json`).
- [x] `v1.2.0`: FreeType grayscale typography engine with per-locale font stacks (`Inter` + native static CJK Regular/Bold TTCs), crisp 100%–200% fractional HiDPI text rendering, and zero-drift live language switching.
- [ ] `v1.3.0`: MSIX / Winget distribution option, additional built-in notification channels (Telegram / Discord / Bark), and optional cross-platform desktop exploration.

---

## License

Released under the [MIT License](LICENSE). See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for upstream open-source model and library attributions and [CHANGELOG.md](CHANGELOG.md) for version history.
