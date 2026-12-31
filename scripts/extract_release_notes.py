#!/usr/bin/env python3
"""Extract the matching version section from CHANGELOG.md and build rich GitHub Release notes."""

from __future__ import annotations

import argparse
import re
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
CHANGELOG_PATH = ROOT_DIR / "CHANGELOG.md"


def extract_changelog_section(changelog_text: str, version: str) -> str:
    ver = version.lstrip("vV").strip()
    pattern = re.compile(rf"^##\s+\[{re.escape(ver)}\][^\n]*\n(.*?)(?=^##\s+\[|\Z)", re.MULTILINE | re.DOTALL)
    m = pattern.search(changelog_text)
    if not m:
        return ""
    return m.group(1).strip()


def build_release_body(tag: str, changelog_path: Path = CHANGELOG_PATH) -> str:
    ver = tag.lstrip("vV").strip()
    tag_name = tag if tag.startswith("v") else f"v{ver}"
    notes = ""
    if changelog_path.is_file():
        notes = extract_changelog_section(changelog_path.read_text(encoding="utf-8"), ver)

    sections = [
        f"## OpenGlance {tag_name}",
        "",
        "**Ultra-low-CPU (`< 1.5%`) spatial awareness, 3D head-pose Smart Display, and screen protection for Windows 10 & 11 — supporting Windows Hello IR cameras, standard RGB/USB webcams, and virtual cameras.**",
        "",
    ]
    if notes:
        sections.extend([
            "### What's New / 更新说明",
            "",
            notes,
            "",
            "---",
            "",
        ])
    sections.extend([
        "### Quick Start (No Python Required)",
        f"1. Download **`OpenGlance-{tag_name}-win64.zip`** below and extract it to any folder.",
        "2. Double-click **`OpenGlance.exe`** — the Python runtime, native WinRT camera bridge (`IrCapture.exe`), Inter UI font, and all 4 SHA-256 verified ONNX models are pre-bundled.",
        "3. **Windows SmartScreen Note:** Because this open-source release is community-built without a paid EV code-signing certificate, Windows may show a SmartScreen warning on first launch. Click **More info → Run anyway**, verify `SHA256SUMS.txt`, or inspect/build directly from source.",
        "",
        "### 快速上手（便携绿色版，无需安装 Python）",
        f"1. 下载下方 **`OpenGlance-{tag_name}-win64.zip`** 并解压到任意文件夹。",
        "2. 双击 **`OpenGlance.exe`** 即可运行（已内置全部运行环境、原生 `IrCapture.exe`、`Inter` 开源字体与 4 个经 SHA-256 校验的开源 ONNX 模型）。",
        "3. **SmartScreen 提示说明**：个人开源版本未购买商业代码签名证书，首次运行若弹出蓝框提示，请核对 `SHA256SUMS.txt` 后点击「**更多信息 → 仍要运行**」，也可直接通过源码自行构建。",
        "",
        "---",
        "",
        "- 📖 Documentation: [English README](https://github.com/Bruuuuuuce/OpenGlance/blob/main/README.md) · [简体中文说明](https://github.com/Bruuuuuuce/OpenGlance/blob/main/README.zh-CN.md) · [Full Changelog](https://github.com/Bruuuuuuce/OpenGlance/blob/main/CHANGELOG.md)",
        "- 🌐 Languages: Built-in **English**, **简体中文**, and **繁體中文** (auto-detects Windows language, live zero-restart switching, extensible via `locales/*.json`).",
    ])
    return "\n".join(sections).strip() + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Build GitHub Release body from CHANGELOG.md.")
    parser.add_argument("tag", help="Release tag, e.g. v1.2.0")
    parser.add_argument("-o", "--output", help="Optional output markdown file path")
    args = parser.parse_args()

    body = build_release_body(args.tag)
    if args.output:
        Path(args.output).write_text(body, encoding="utf-8")
    else:
        print(body)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
