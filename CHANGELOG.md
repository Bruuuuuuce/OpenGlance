# Changelog

All notable changes to **OpenGlance** will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.0.0] - 2026-12-31

### Added
- **Universal Multi-Camera Capture**: Native Windows Media Foundation (`WinRT MediaFrameReader`) support for both 10-bit Windows Hello Infrared sensors (`640×480` YUY2/Gray16) and standard RGB/USB webcams, plus automatic fallback to OpenCV DirectShow / virtual cameras (OBS Virtual Camera, DroidCam, Camo, Iriun) and live camera switching.
- **IR Image Pipeline**: Highlight-aware deadband Auto Exposure (AE), 1024-entry Log-HDR tone mapping, and live zero-restart IR illuminator dimming (`0–100%`) with active PWM remapping for Realtek DMFT sensors.
- **Zero-Conflict Windows Hello Auto-Handoff**: Instant camera release on Lock/Sleep (`WTSRegisterSessionNotification` + `WM_POWERBROADCAST`) and millisecond event-driven `SetWinEventHook` detection for Passkey / Windows Security (`CredentialUIBroker`) prompts with automatic resume.
- **Frontier Lightweight 3D Head Pose**: Dual-modality fusion combining MediaPipe V2 478-point 3D rigid upper-skull SQPNP+LM with `6DRepNet-MobileNetV2` (`SO(3)` 6D rotation) and a zero-hysteresis Innovation-Adaptive Kalman Filter (`~0.25°` stationary std).
- **Desktop Awareness Modules**: Presence Detection (lock / screen-off / dim with smooth fade warning), Attention Guard & Screen Shield (discreet corner compass-eye badge, per-monitor Acrylic blur with `Ctrl+Alt+B` instant override, dynamic watermark, local SFace owner recognition), and multi-monitor Smart Display with configurable edge dual-clear buffer and one-click `0°` calibration.
- **Ultra-Low Background CPU Controls**: Spin-free ONNX Runtime (`allow_spinning=0`), adaptive `4 FPS` calm background mode, optional `320×240` detection downscale, on-demand 3D pose mode, low-frequency SFace re-check, and hidden-window UI sleep (`< 1.5%` total background CPU on 12-thread CPUs).
- **Zero-External-Hardware Capture & Notifications**: Local snapshot saving (annotated, raw, or both), on-demand secondary high-resolution local RGB/USB camera burst capture (`1080p`/`720p`, 1–3 frames), pluggable `NotificationChannel` architecture with built-in Feishu (Webhook + image upload without `chat_id`) and Generic JSON Webhook, plus optional external ADB capture script template (`scripts/adb_photo_example.ps1`) and Android battery monitor.
- **Everyday Usability & Standalone Packaging**: Per-user Windows autostart (`HKCU\...\Run`, no UAC), start/close-to-tray switches, missing-model guidance, `data/crash.log` diagnostic reporting, and zero-Python standalone portable Windows Release bundles (`OpenGlance.exe` + bundled ONNX models + `SHA256SUMS.txt`).
