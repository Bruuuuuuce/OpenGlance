# Changelog

All notable changes to **OpenGlance** will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.2.0] - 2026-12-31

### 中文更新要点
- **FreeType 纯灰度字体渲染引擎**：在 Windows 下自动启用 Qt6 FreeType 字体引擎（`PreferNoHinting` + 纯灰度抗锯齿），彻底消除 100%～200%（含 125% / 150% / 175% 分数缩放）下的 GDI 笔画锯齿、ClearType 彩边与汉字间距抖动，观感对齐 Chromium / Antigravity。
- **简 / 繁 / 英三语专属字体与真实粗体**：
  - 英文内置轻量开源 **`Inter`** 可变字体（SIL OFL 1.1，压缩仅 +0.44 MB，便携包开箱即用，源码模式可通过 `scripts/download_fonts.py` 获取并支持无字体平滑回退）；
  - 简体中文与繁體中文在启动前一次性预注册 Windows 原生 Regular + Bold TTC（`msyh/msyhbd`、`msjh/msjhbd`），还原所有大标题、卡片头、激活导航与主按钮的真实粗体；三语使用独立主字族，来回切换语言 0 像素漂移。
- **细节与多语言打磨**：修复摄像头待机状态 `未启动` 未随语言翻译为 `未啟動` / `Standby` 的问题；加宽下拉框避免英文 `Away Only (Recommended)` 被截断；转义全项目按钮 `&` 助记符并加入 CI 自动化防线；优化深浅模式次要文字对比度与侧栏高分屏单位。

### Added
- **Chromium/macOS-Grade FreeType Grayscale Typography Engine (`openglance/fonts.py`)**:
  - Activates Qt6's FreeType font backend (`windows:fontengine=freetype`) before GUI initialization with `PreferNoHinting` + grayscale anti-aliasing (`NoSubpixelAntialias`), eliminating Win32 GDI jaggedness, ClearType color fringing, and uneven character spacing across standard 1080p (`100%`) and fractional HiDPI (`125%` / `150%` / `175%` / `200%`) displays.
  - **Per-Locale Typography Profiles (`en_US` / `zh_CN` / `zh_TW`)**:
    - **English (`en_US`)**: Bundles the lightweight open-source SIL OFL 1.1 **`Inter`** variable font (`Inter-VF.ttf`, ~0.44 MB compressed; fetched via `scripts/download_fonts.py` and pre-bundled in portable Releases) with `400 / 500 / 600 / 700` weight hierarchy and automatic fallback to `Segoe UI Variable Text` / `Segoe UI`.
    - **Simplified Chinese (`zh_CN`) & Traditional Chinese (`zh_TW`)**: Preloads Windows static Regular + Bold TTC pairs (`msyh.ttc` / `msyhbd.ttc` and `msjh.ttc` / `msjhbd.ttc`) once at startup so `Microsoft YaHei` and `Microsoft JhengHei` render authentic Bold (`700`) headings, buttons, and active nav tabs under FreeType, with distinct per-locale primary families preventing fallback-cache drift.
- **Typography & UI Polish Regression Guards**: Added unit tests verifying distinct per-locale primary font families, graceful missing-font fallback, fractional point-size preservation, and an automated check blocking unescaped `&` mnemonics on any `QPushButton` across all locales.

### Fixed
- **Zero-Drift Live Language Switching**: Eliminated font/hinting drift when cycling `zh_CN → zh_TW → en_US → zh_CN` by pre-registering fonts upfront and syncing `MainWindow.setFont()` on both initialization and live locale switches.
- **UI & i18n Polish**: Translated camera standby text (`未启动` / `未啟動` / `Standby`), widened `ModernComboBox` (`206 → 236 px`), escaped literal `&` across all localized `QPushButton` labels, unified sidebar status label sizes to HiDPI `pt` units, and improved muted text contrast (`#93A3B8` / `#526074`).

## [1.1.1] - 2026-12-31

### 中文更新要点
- **修复「预览与校准」页面崩溃**：修复 `YawGaugeWidget.paintEvent` 中局部变量 `t = self._theme` 遮蔽翻译函数 `i18n.t` 导致的 `TypeError: 'ThemeTokens' object is not callable` 异常，并清理全仓同类隐患。
- **CI 防回归测试**：新增 AST 静态变量遮蔽检测与全界面离线渲染冒烟测试（覆盖 3 种语言 × 深浅主题 × 4 个页面 × 全部浮层）。

### Fixed
- **Preview & Calibration Crash Fix**: Fixed `TypeError: 'ThemeTokens' object is not callable` in `YawGaugeWidget.paintEvent` caused by local variable `t = self._theme` shadowing the imported `i18n.t` helper; switched `theme.py` to `tr` alias, eliminated all remaining variable shadowing risks across modules, and centered multi-language yaw zone labels cleanly.
- **Locale-Aware Typography**: Updated `build_stylesheet` and `ModernComboBox` to follow the active locale's native Windows UI font (`Segoe UI` / `Microsoft JhengHei UI` / `Microsoft YaHei UI`).
- **Regression Prevention in CI**: Added an AST static test blocking any future local shadowing of `i18n.t`/`tr`, plus a full headless Qt UI & overlay paint test exercising all 4 pages, custom widgets, and overlays across all 3 locales (`zh_CN`, `zh_TW`, `en_US`).

## [1.1.0] - 2026-12-31

### 中文更新要点
- **原生多语言支持（简体中文 / 繁體中文 / English）**：首次启动自动识别 Windows 系统语言，支持侧边栏与系统设置实时无重启切换界面、托盘菜单与浮层文案。
- **社区可扩展语言包**：所有文案外置至 `locales/*.json`，新增语言无需重新编译，并由单元测试自动校验 100% 键覆盖率与占位符一致性。

### Added
- **Multi-Language Desktop UI (`简体中文` / `繁體中文` / `English`)**:
  - Automatic Windows system UI language detection (`GetUserDefaultUILanguage`) on first launch (`language: "auto"`).
  - **Live zero-restart language switching** from both the sidebar quick-toggle button and **System & Startup → Display Language**, automatically refreshing the window, tray menu, monitor labels, overlays, and native OS UI font (`Segoe UI` / `Microsoft JhengHei UI` / `Microsoft YaHei UI`).
  - **Community-extensible JSON locales (`locales/*.json`)**: Drop any new `<locale>.json` into `locales/` to add new languages without recompiling; backed by an automated AST unit test verifying 100% key coverage and format placeholder parity across all bundled locales.
- **Portable Bundle Locale Support**: `scripts/build_portable.ps1` now bundles `locales/*.json` directly inside `OpenGlance-vX.Y.Z-win64.zip`.

## [1.0.0] - 2026-12-31

### 中文更新要点
- **首个开源独立便携版**：内置 Python 运行环境、原生 WinRT 采集桥接（`IrCapture.exe`）与 4 个经 SHA-256 校验的开源 ONNX 模型，解压即用。
- **多摄像头与红外优化**：原生支持 Windows Hello 10-bit 红外镜头、普通彩色/USB 摄像头与虚拟摄像头（OBS/DroidCam/Camo 等），内置抗闪烁 AE、Log-HDR 与实时红外补光灯调节。
- **零冲突 Windows Hello 让出**：锁屏、休眠、通行密钥与 Windows 安全弹窗毫秒级自动释放红外镜头，验证完成后自动恢复。
- **低占用 3D 头部姿态与桌面防护**：MediaPipe 478 点 3D-PnP + 6DRepNet 融合估计与自适应卡尔曼滤波，支持在席检测、注视防护、多屏智显边缘缓冲、零外设本地抓拍/通知与 `< 1.5%` 后台低 CPU 模式。

### Added
- **Universal Multi-Camera Capture**: Native Windows Media Foundation (`WinRT MediaFrameReader`) support for both 10-bit Windows Hello Infrared sensors (`640×480` YUY2/Gray16) and standard RGB/USB webcams, plus automatic fallback to OpenCV DirectShow / virtual cameras (OBS Virtual Camera, DroidCam, Camo, Iriun) and live camera switching.
- **IR Image Pipeline**: Highlight-aware deadband Auto Exposure (AE), 1024-entry Log-HDR tone mapping, and live zero-restart IR illuminator dimming (`0–100%`) with active PWM remapping for Realtek DMFT sensors.
- **Zero-Conflict Windows Hello Auto-Handoff**: Instant camera release on Lock/Sleep (`WTSRegisterSessionNotification` + `WM_POWERBROADCAST`) and millisecond event-driven `SetWinEventHook` detection for Passkey / Windows Security (`CredentialUIBroker`) prompts with automatic resume.
- **Frontier Lightweight 3D Head Pose**: Dual-modality fusion combining MediaPipe V2 478-point 3D rigid upper-skull SQPNP+LM with `6DRepNet-MobileNetV2` (`SO(3)` 6D rotation) and a zero-hysteresis Innovation-Adaptive Kalman Filter (`~0.25°` stationary std).
- **Desktop Awareness Modules**: Presence Detection (lock / screen-off / dim with smooth fade warning), Attention Guard & Screen Shield (discreet corner compass-eye badge, per-monitor Acrylic blur with `Ctrl+Alt+B` instant override, dynamic watermark, local SFace owner recognition), and multi-monitor Smart Display with configurable edge dual-clear buffer and one-click `0°` calibration.
- **Ultra-Low Background CPU Controls**: Spin-free ONNX Runtime (`allow_spinning=0`), adaptive `4 FPS` calm background mode, optional `320×240` detection downscale, on-demand 3D pose mode, low-frequency SFace re-check, and hidden-window UI sleep (`< 1.5%` total background CPU on 12-thread CPUs).
- **Zero-External-Hardware Capture & Notifications**: Local snapshot saving (annotated, raw, or both), on-demand secondary high-resolution local RGB/USB camera burst capture (`1080p`/`720p`, 1–3 frames), pluggable `NotificationChannel` architecture with built-in Feishu (Webhook + image upload without `chat_id`) and Generic JSON Webhook, plus optional external ADB capture script template (`scripts/adb_photo_example.ps1`) and Android battery monitor.
- **Everyday Usability & Standalone Packaging**: Per-user Windows autostart (`HKCU\...\Run`, no UAC), start/close-to-tray switches, missing-model guidance, `data/crash.log` diagnostic reporting, and zero-Python standalone portable Windows Release bundles (`OpenGlance.exe` + bundled ONNX models + `SHA256SUMS.txt`).
