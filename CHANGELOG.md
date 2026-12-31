# Changelog

All notable changes to **OpenGlance** will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.2.0] - 2026-12-31

### Added
- **Chromium/macOS-Grade FreeType Grayscale Typography Engine (`openglance/fonts.py`)**:
  - Activates Qt6's FreeType font backend (`windows:fontengine=freetype`) before GUI initialization with `PreferNoHinting` + grayscale anti-aliasing (`NoSubpixelAntialias`), eliminating Win32 GDI jaggedness, ClearType color fringing, and uneven character spacing across both standard 1080p (`100%`) and fractional HiDPI (`125%` / `150%` / `175%` / `200%`) monitors.
  - **Per-Locale Typography Profiles (`en_US` / `zh_CN` / `zh_TW`)**:
    - **English (`en_US`)**: Bundles the lightweight open-source SIL OFL 1.1 **`Inter`** variable font (`Inter-VF.ttf`, ~0.44 MB compressed; fetched via `scripts/download_fonts.py` and pre-bundled in portable Releases) with true `400 / 500 / 600 / 700` weight hierarchy and graceful fallback to `Segoe UI Variable Text` / `Segoe UI`.
    - **Simplified Chinese (`zh_CN`) & Traditional Chinese (`zh_TW`)**: Preloads Windows static Regular + Bold TTC font pairs (`msyh.ttc` / `msyhbd.ttc` and `msjh.ttc` / `msjhbd.ttc`) once at startup so `Microsoft YaHei` and `Microsoft JhengHei` render authentic Bold (`700`) headings, buttons, and active nav tabs under FreeType, with zero fallback-cache drift across repeated live language switching.
- **Typography & UI Polish Regression Guards**: Added unit tests verifying distinct per-locale primary font families (preventing Qt6 FreeType fallback cross-contamination), graceful missing-font fallback, fractional point-size preservation, and an automated check blocking unescaped `&` mnemonics on any `QPushButton` across all locales.

### Fixed
- **Zero-Drift Live Language Switching**: Eliminated font/hinting drift when cycling `zh_CN → zh_TW → en_US → zh_CN` by pre-registering fonts upfront, keeping distinct primary font families per locale, and syncing `MainWindow.setFont()` on both initialization and live locale switches.
- **UI & i18n Polish**:
  - Translated the camera standby status (`未启动` / `未啟動` / `Standby`) dynamically on language switch.
  - Widened `ModernComboBox` minimum width (`206 → 236 px`) so English options like `Away Only (Recommended)` display without truncation.
  - Escaped literal `&` characters across all localized `QPushButton` labels (fixing `_Alert` / `_Enroll` mnemonic underlines in English).
  - Unified sidebar status label sizes to HiDPI `pt` units and improved dark/light muted text contrast (`#93A3B8` / `#526074`).

## [1.1.1] - 2026-12-31

### Fixed
- **Preview & Calibration Crash Fix**: Fixed `TypeError: 'ThemeTokens' object is not callable` in `YawGaugeWidget.paintEvent` caused by local variable `t = self._theme` shadowing the imported `i18n.t` helper; switched `theme.py` to `tr` alias, eliminated all remaining variable shadowing risks across modules, and centered multi-language yaw zone labels cleanly.
- **Locale-Aware Typography**: Updated `build_stylesheet` and `ModernComboBox` to follow the active locale's native Windows UI font (`Segoe UI` / `Microsoft JhengHei UI` / `Microsoft YaHei UI`).
- **Regression Prevention in CI**: Added an AST static test blocking any future local shadowing of `i18n.t`/`tr`, plus a full headless Qt UI & overlay paint test exercising all 4 pages, custom widgets, and overlays across all 3 locales (`zh_CN`, `zh_TW`, `en_US`).

## [1.1.0] - 2026-12-31

### Added
- **Multi-Language Desktop UI (`简体中文` / `繁體中文` / `English`)**:
  - Automatic Windows system UI language detection (`GetUserDefaultUILanguage`) on first launch (`language: "auto"`).
  - **Live zero-restart language switching** from both the sidebar quick-toggle button and **System & Startup → Display Language**, automatically refreshing the window, tray menu, monitor labels, overlays, and native OS UI font (`Segoe UI` / `Microsoft JhengHei UI` / `Microsoft YaHei UI`).
  - **Community-extensible JSON locales (`locales/*.json`)**: Drop any new `<locale>.json` into `locales/` to add new languages without recompiling; backed by an automated AST unit test verifying 100% key coverage and format placeholder parity across all bundled locales.
- **Portable Bundle Locale Support**: `scripts/build_portable.ps1` now bundles `locales/*.json` directly inside `OpenGlance-vX.Y.Z-win64.zip`.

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
