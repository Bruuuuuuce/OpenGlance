# OpenGlance

**面向 Windows 10/11 的开源超低功耗空间感知、3D 多屏智显与屏幕防护工具——同时兼容 Windows Hello 红外摄像头、普通 RGB/USB 摄像头与虚拟摄像头。**

[English](README.md) | 简体中文

[![Windows 10/11](https://img.shields.io/badge/platform-Windows%2010%20%2F%2011%20(x64)-0078D6)](#安装与使用)
[![Cameras](https://img.shields.io/badge/cameras-Windows%20Hello%20IR%20%7C%20RGB%20%7C%20Virtual-14B8A6)](#摄像头兼容矩阵)
[![Languages](https://img.shields.io/badge/UI-%E7%AE%80%E4%BD%93%20%7C%20%E7%B9%81%E9%AB%94%20%7C%20English-0EA5E9)](#核心特性)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776AB)](#方式二从源码运行或自行打包)
[![License: MIT](https://img.shields.io/badge/license-MIT-14B8A6)](LICENSE)

---

<p align="center">
  <img src="docs/images/ui-overview-dark.png" alt="OpenGlance 深色主题 — 安全感知主界面" width="49%" />
  <img src="docs/images/ui-preview-light.png" alt="OpenGlance 浅色主题 — 实时预览与镜头切换" width="49%" />
</p>

---

## 项目简介

**OpenGlance** 是一款专为通用 Windows 电脑打造的轻量级桌面空间感知软件。无论你的设备配备 **Windows Hello 红外镜头**、普通笔记本/台式机 **RGB/USB 摄像头**，还是 **OBS / DroidCam / Camo 等虚拟摄像头**，均可零门槛开箱即用。

全部视觉检测与 3D 姿态推理均 **100% 在本地 CPU 离线完成**，托盘后台综合占用 **`< 1.5%` CPU**；提供在席自动息屏/锁屏、低干扰边角视线提示、全屏亚克力遮蔽、多屏注意力智显与 Windows Hello 毫秒级自动让权，无品牌机型绑定、无云端依赖。

---

## 核心特性

- **全镜头兼容，无需特定品牌硬件**
  - **Windows Hello 红外镜头（自动优先）**：原生 `WinRT MediaFrameReader` 10-bit 采集（如 `640×480` YUY2/Gray16），支持全黑暗光无感监测；内置带死区高光保护自动曝光（AE）、Log-HDR 色调映射与红外补光灯实时调光（`0%–100%`，不重启镜头）。
  - **普通 RGB / USB 与虚拟摄像头**：完整兼容笔记本前置彩摄、外接 USB 摄像头以及 OBS Virtual Camera / DroidCam / Camo / Iriun 等 DirectShow 虚拟镜头，界面下拉即时切换。
- **Windows Hello 与通行密钥零冲突自动让权**
  - **锁屏与休眠**：基于 `WTSRegisterSessionNotification` + `WM_POWERBROADCAST` + 安全桌面看门狗即时释放红外镜头，锁屏刷脸解锁原生无感。
  - **通行密钥 / 浏览器密码 / 安全验证弹窗**：基于 Win32 `SetWinEventHook`（`0%` CPU）毫秒级捕获 `CredentialUIBroker`，在生物服务接管前通过 `FASTQUIT` 释放红外传感器，验证结束后自动恢复。（使用普通彩色镜头时自动跳过，不打断监测。）
- **前沿轻量 3D 头部姿态估计（静止标准差 `~0.25°`）**
  - 双模态融合：**MediaPipe V2 478 点 3D 刚体颅骨网格**（仅取 35 个骨性标志点，完全排除眼皮、嘴唇与下颌 → `SQPNP + LM`）+ **6DRepNet-MobileNetV2**（连续 `SO(3)` 6D 旋转矩阵 + 针孔视差补偿）。
  - 关键点引导稳定 ROI + 零滞回创新自适应卡尔曼滤波 + 单帧 Hampel 毛刺门限，左右转头回正无偏移、眨眼说话不抖动。
- **完整桌面感知模块（支持多屏混合 DPI）**
  - **Presence（在席检测）**：离开工位自动调暗、息屏或锁屏，支持触发前渐暗缓冲提醒。
  - **Attention Guard & Screen Shield（注视防护与智能遮蔽）**：屏幕边角低干扰指南针视线图标（提示他人注视方位）、全屏亚克力模糊遮罩（`Ctrl+Alt+B` 随时临时解除）、动态防拍水印，以及本地 **SFace** 本人身份识别。
  - **Smart Display（多屏智显）**：根据 3D 头部偏航角自动调暗/模糊未注视显示器，内置**边缘双清缓冲区**与一键正中 `0°` 校准。
- **极致低功耗后台调度（12 线程 CPU 后台 `< 1.5%`）**
  - 关闭 ONNX Runtime 自旋忙等（`allow_spinning=0`），支持后台静默自适应降至 `4 FPS`（出现人员或打开预览瞬间回满帧）、`320×240` 轻量找框、3D 姿态按需启停、SFace 低频复核与托盘隐藏自动休眠 UI。
- **零外设本地抓拍与可扩展通知**
  - **无需外置设备即可自动留存**：支持保存当前监测镜头快照（可选仅标注图 / 仅原图 / 原图与标注图同存）；双摄笔记本在红外监测时还可开启「**本机高清彩色镜头抓拍**」，触发瞬间唤起内置/外接彩色镜头连拍 1～3 张 `1080p`/`720p` 彩照并立即关闭镜头。
  - **通知与可选外设扩展**：抽象 `NotificationChannel` 接口，内置**飞书推送**（支持 Webhook 卡片及免 `chat_id` 图文上传）与**通用 JSON Webhook**（可直接对接 Home Assistant、n8n、Bark、企微/钉钉中转等）；另提供可选外置 ADB 拍照脚本模板（`scripts/adb_photo_example.ps1`）及 Android 设备电量监控。
- **面向日常使用的桌面细节与多语言界面**
  - **内置多语言（简体中文 / 繁體中文 / English）**：自动识别 Windows 系统显示语言，支持在侧边栏或设置中**免重启实时切换**；同时支持在 `locales/` 目录放入自定义 JSON 语言包零代码扩展新语言。
  - 跟随系统深浅色/深色/浅色主题、一键**开机自启动**（写入当前用户注册表，无需管理员权限）、静默启动进托盘、单实例防多开、一键跳转 Windows 相机隐私设置与 `data/crash.log` 本地诊断日志。

---

## 摄像头兼容矩阵

| 摄像头类型 | 暗光 / 全黑环境 | 红外补光调光 | Windows Hello 自动让权 | 彩色快照 |
| --- | :---: | :---: | :---: | :---: |
| **Windows Hello 红外镜头**（内置 / 外接 USB） | 支持（850/940nm） | 随硬件支持 | 自动（`<50ms`） | 可联动本机第二颗彩摄 |
| **普通 RGB / USB 摄像头**（WinRT 彩色流） | 依赖环境光 | 自动隐藏 | 无需让权（无冲突） | 原生彩色 |
| **虚拟摄像头**（OBS / DroidCam / Camo / Iriun） | 依赖源画面 | 自动隐藏 | 无需让权（无冲突） | 原生彩色 |

---

## 安装与使用

### 方式一：下载便携绿色版（推荐普通用户，无需安装 Python）

1. 前往 [**Releases 页面**](https://github.com/Bruuuuuuce/OpenGlance/releases) 下载最新版 **`OpenGlance-vX.Y.Z-win64.zip`**。
2. 解压到任意文件夹（例如 `D:\Apps\OpenGlance\`）——压缩包已内置全部 4 个经 SHA-256 校验的开源 ONNX 模型与原生 `IrCapture.exe`。
3. 双击 **`OpenGlance.exe`** 即可直接使用，无需配置环境或命令行。

> **关于 Windows SmartScreen 提示**：由于开源个人项目未购买商业 EV 代码签名证书，首次双击 `OpenGlance.exe` 时 Windows 可能会弹出“Windows 已保护你的电脑”蓝框提示。你可以核对随包发布的 `SHA256SUMS.txt`、查阅 [GitHub Actions](https://github.com/Bruuuuuuce/OpenGlance/actions) 公开构建日志、点击「**更多信息 → 仍要运行**」，或按下方步骤直接从源码运行/自行打包。

### 方式二：从源码运行或自行打包

**运行环境**：Windows 10（1903+）或 Windows 11（64 位）· Python 3.10 – 3.12 · 无需 Visual Studio（`scripts/build_native.ps1` 直接调用系统自带 `.NET Framework 4.x csc.exe`）。

```powershell
# 1. 克隆仓库
git clone https://github.com/Bruuuuuuce/OpenGlance.git
cd OpenGlance

# 2. 创建虚拟环境并安装依赖
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

# 3. 下载并校验 4 个开源 ONNX 模型（约 50 MB）及可选 Inter 开源界面字体（约 0.8 MB，均含 SHA-256 校验与镜像回退）
python scripts/download_models.py
python scripts/download_fonts.py

# 4. 编译原生 WinRT 采集组件（约 2 秒）
powershell -ExecutionPolicy Bypass -File scripts/build_native.ps1

# 5. 启动 OpenGlance
.\Start-OpenGlance.bat
```

如需在本地打包独立便携版 `OpenGlance.exe`：

```powershell
pip install pyinstaller>=6.10.0
powershell -ExecutionPolicy Bypass -File scripts/build_portable.ps1 -Version v1.2.0
```

> **全局快捷键**：`Ctrl+Alt+B` 临时解除全屏模糊 10 秒 · `Ctrl+Alt+P` 暂停/恢复安全感知。

---

## 实测性能（12 线程笔记本 CPU，640×480 10-bit IR）

| 运行档位 | 总 CPU 占用 | 单帧推理耗时 | 说明 |
| --- | :---: | :---: | --- |
| 托盘后台（默认智能自适应） | **`~0.9%`**（+ `0.46%` 原生采集） | `7.2 ms` | 静默 `4 FPS` + `320×240` 找框 + 姿态按需启停 |
| 多屏智显轻量档（`pnp3d`，12 FPS） | **`~2.1%`** | `22.0 ms` | 478 点 3D 刚体颅骨 SQPNP |
| 实时预览 / 全精度融合（12 FPS） | **`~2.7%`** | `20.9 ms` | 478 点 3D SQPNP + 6DRepNet-MNv2（静止抖动 `0.25°`） |

---

## 常见问题（FAQ）

- **没有 Windows Hello 红外摄像头能用吗？**
  完全可以。程序默认会自动优先使用红外镜头；如果设备没有红外硬件，会自动切换到普通内置/外接 RGB 摄像头或 DirectShow 虚拟摄像头。
- **提示找不到摄像头或黑屏怎么办？**
  点击「**预览与校准 → 系统与自启动 → Windows 相机隐私设置**」，确认已允许“桌面应用访问你的相机”，并检查是否有其他视频会议软件独占了镜头。
- **会和 Windows Hello 刷脸解锁、Edge 密码/通行密钥冲突吗？**
  不会。锁屏、休眠以及通行密钥弹窗出现时都会自动释放红外镜头，认证完成后自动恢复。
- **如何彻底卸载？**
  在「系统与自启动」中关闭“开机自动启动”，退出托盘程序后直接删除文件夹即可，无任何系统残留。

---

## 隐私与安全声明

- **100% 本地离线推理**：人脸检测、3D 头部姿态与本人面部特征比对均完全在本地 CPU 完成，不上传任何原始画面或生物特征。
- **零隐式联网**：仅在你主动配置飞书 / 通用 Webhook 通知，或从源码运行模型下载脚本时才会发起网络请求。
- **便携隔离**：用户配置（`data/config.json`）、本地人脸特征（`data/owner_embeddings.npy`）、日志（`data/events.jsonl`、`data/crash.log`）及快照（`captures/`）全部保存在程序目录内，且通过 `.gitignore` 严格隔离。

---

## 开源协议

本项目基于 [MIT License](LICENSE) 开源。第三方模型与依赖许可详见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)，版本更新记录详见 [CHANGELOG.md](CHANGELOG.md)。
