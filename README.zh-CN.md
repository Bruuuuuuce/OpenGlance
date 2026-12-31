# OpenGlance

**开源低功耗 Windows 空间感知、3D 多屏智显与屏幕防护工具——同时支持 Windows Hello 红外镜头、普通 RGB/USB 摄像头与虚拟摄像头。**

[English](README.md) | 简体中文

[![Windows 10/11](https://img.shields.io/badge/platform-Windows%2010%20%2F%2011-0078D6)](#运行环境)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776AB)](#快速开始)
[![License: MIT](https://img.shields.io/badge/license-MIT-14B8A6)](LICENSE)

---

## 项目简介

大多数现代 Windows 笔记本都配备了独立的 **Windows Hello 红外摄像头**，但除了开机解锁外 99% 的时间都处于闲置状态；而台式机或无红外模块的设备通常只有普通 **RGB / USB 摄像头** 或手机虚拟摄像头（OBS / DroidCam / Camo）。部分品牌自带的 Glance 工具存在机型绑定、新红外模组频繁闪烁或与通行密钥冲突等问题。

**OpenGlance** 通过原生 `WinRT MediaFrameReader` + DirectShow/OpenCV 统一驱动**红外与普通彩色镜头**（自动优先红外，无红外自动回退彩色镜头），在 **`< 1.5%` 后台 CPU** 占用下提供高精准 3D 头部姿态感知、多屏注意力切换、屏幕防窥保护、Windows Hello 毫秒级自动让权与可扩展告警联动，全部视觉推理 **100% 本地离线完成**。

---

## 核心特性

- **全镜头兼容采集（`native/IrCapture.cs` + `camera_bridge.py`）**
  - **自动优先红外 + 无缝回退普通镜头**：有 Windows Hello 红外摄像头时自动以最高分辨率（如 `640×480` 10-bit IR）暗光无感运行；无红外硬件时自动切换内置/外接 **WinRT 彩色 RGB 镜头**或 **DirectShow / 虚拟摄像头**（OBS Virtual Camera、DroidCam、Camo、Iriun 等）。
  - **界面实时切换摄像头**：在「**预览与校准**」中可随时下拉选择不同红外/彩色/虚拟镜头；切到普通彩色镜头时自动隐藏红外补光灯滑块，且不触发 Windows Hello 通行密钥让权暂停。
  - **红外专项画质增强**：**带死区的高光保护自动曝光（AE） + Log-HDR 色调映射**消除近距离过曝与闪烁；**红外补光灯实时无极调光（`0%–100%`）**针对 Realtek DMFT 模组重映射有效 PWM 区间，拖动即时生效不重启镜头。
- **Windows Hello 零冲突自动让权**
  - **锁屏与休眠**：`WTSRegisterSessionNotification` + `WM_POWERBROADCAST` + 安全桌面看门狗即时释放红外镜头，原生支持锁屏刷脸解锁。
  - **通行密钥 / Edge 密码验证 / 生物认证弹窗**：基于 Win32 `SetWinEventHook`（`0%` CPU）在 `CredentialUIBroker`（`Credential Dialog Xaml Host`）创建瞬间通过 `FASTQUIT` 释放独占镜头，验证结束后自动恢复监测，无需手动暂停。
- **前沿轻量 3D 头部姿态估计（静止标准差 `~0.25°`）**
  - **双模态融合**：MediaPipe V2 478 点 3D 刚体颅骨网格（仅取 35 个骨性标志点，完全排除眼皮、嘴唇与下颌 → `SQPNP + LM` 求解真实世界 6-DoF `[R|t]`）+ **6DRepNet-MobileNetV2**（连续 `SO(3)` 6D 旋转矩阵 + 针孔视差补偿）。
  - **刚体关键点引导的稳定 ROI** 消除检测框抖动，搭配**零滞回创新自适应卡尔曼滤波 + 单帧 Hampel 毛刺门限**，左右转头回正无偏移、眨眼说话不抖动。
- **完整桌面感知模块（支持多屏混合 DPI）**
  - **Presence（在席检测）**：离席自动调暗、息屏或锁屏，支持触发前渐暗缓冲。
  - **Attention Guard & Screen Shield（注视防护与智能遮蔽）**：屏幕边角低干扰指南针视线图标（指示他人方位）、全屏亚克力模糊遮罩（`Ctrl+Alt+B` 随时临时解除）、动态防拍水印，以及本地 SFace 本人身份识别。
  - **Smart Display（多屏智显）**：根据 3D 头部偏航角自动模糊/调暗未注视屏幕，支持**边缘缓冲区**与一键正中 `0°` 校准。
- **极致后台功耗控制（12 线程 CPU 托盘后台 `< 1.5%`）**
  - 关闭 ONNX Runtime 线程池忙等自旋（`allow_spinning=0`）、限制 OpenCV 线程同步开销、托盘隐藏自动休眠 UI 与雷达动画。
  - 内置「**性能与功耗**」卡片：可选基础帧率（`12 / 8 / 5 FPS`）、后台智能自适应降频（静默降至 `4 FPS`，有动态瞬间回满帧）、`320×240` 轻量找框、3D 姿态自动按需启停、SFace 低频复核。
- **零外设本地高清抓拍、可扩展通知与可选外设生态**
  - **无需外置设备即可自动抓拍**：支持保存当前监测镜头快照（可选仅标注图 / 仅原图 / 原图+标注图）；在具备双摄（Windows Hello 红外 + 内置/外接彩色 RGB 镜头）的设备上，还可开启「**本机高清彩色镜头抓拍**」——平时仅用红外低功耗监测，触发瞬间临时唤起彩色镜头连拍 1～3 张高清彩照后立即关闭镜头。
  - 抽象 `NotificationChannel` 通知接口：内置**飞书推送**（支持 Webhook 卡片及免 `chat_id` 图文上传）与**通用 JSON Webhook**（便于直接对接 Home Assistant、n8n、Bark、企微/钉钉中转等）。
  - 可选配外部 **ADB 静默拍照脚本**（提供开源模板 `scripts/adb_photo_example.ps1`）及 **无线 ADB 外置平板电量监控与低电量/离线告警**。

---

## 运行环境

- **操作系统**：Windows 10（1903+）或 Windows 11（64 位）。
- **摄像头**：支持 **Windows Hello 红外摄像头**（推荐，支持全黑暗光无感检测）、**内置/外接普通 RGB/USB 摄像头**，或 **OBS / DroidCam / Camo 等虚拟摄像头**。
- **Python**：Python 3.10 – 3.12。
- **编译环境**：**无需安装 Visual Studio**，`scripts/build_native.ps1` 直接调用 Windows 自带的 `.NET Framework 4.x csc.exe` 编译 `native/IrCapture.exe`。

---

## 快速开始

```powershell
# 1. 克隆仓库
git clone https://github.com/Bruuuuuuce/OpenGlance.git
cd OpenGlance

# 2. 创建虚拟环境并安装依赖
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

# 3. 下载并校验 4 个开源 ONNX 模型（自动 SHA-256 校验，约 50 MB）
python scripts/download_models.py

# 4. 编译原生 WinRT 红外采集组件（约 2 秒）
powershell -ExecutionPolicy Bypass -File scripts/build_native.ps1

# 5. 启动 OpenGlance
.\Start-OpenGlance.bat
```

> **全局快捷键**：`Ctrl+Alt+B` 临时解除全屏模糊 10 秒 · `Ctrl+Alt+P` 暂停/恢复安全感知。

---

## 隐私与安全声明

- **100% 本地离线推理**：人脸检测、3D 头部姿态与本人面部特征比对均完全在本地 CPU 完成，不上传任何原始画面。
- **零隐式联网**：仅在你主动配置飞书 / 通用 Webhook 通知或运行模型下载脚本时才会发起网络请求。
- **零敏感数据入库**：本地配置（`data/config.json`）、人脸特征向量（`data/owner_embeddings.npy`）、日志（`data/events.jsonl`）及快照（`captures/`）均已通过 `.gitignore` 严格隔离。

---

## 开源协议

本项目基于 [MIT License](LICENSE) 开源。第三方模型与依赖的许可证说明请参阅 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
