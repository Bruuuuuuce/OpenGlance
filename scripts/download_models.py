#!/usr/bin/env python3
"""Download and verify pretrained ONNX models required by OpenGlance."""

from __future__ import annotations

import argparse
import hashlib
import sys
from pathlib import Path
from typing import Dict, List
import urllib.request

ROOT_DIR = Path(__file__).resolve().parent.parent
MODELS_DIR = ROOT_DIR / "models"

MODELS: List[Dict[str, object]] = [
    {
        "name": "face_detection_yunet_2023mar.onnx",
        "urls": [
            "https://github.com/opencv/opencv_zoo/raw/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx",
            "https://huggingface.co/opencv/face_detection_yunet/resolve/main/face_detection_yunet_2023mar.onnx",
            "https://hf-mirror.com/opencv/face_detection_yunet/resolve/main/face_detection_yunet_2023mar.onnx",
        ],
        "sha256": "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4",
        "desc": "YuNet face detector (OpenCV Zoo, MIT)",
    },
    {
        "name": "face_recognition_sface_2021dec.onnx",
        "urls": [
            "https://github.com/opencv/opencv_zoo/raw/main/models/face_recognition_sface/face_recognition_sface_2021dec.onnx",
            "https://huggingface.co/opencv/face_recognition_sface/resolve/main/face_recognition_sface_2021dec.onnx",
            "https://hf-mirror.com/opencv/face_recognition_sface/resolve/main/face_recognition_sface_2021dec.onnx",
        ],
        "sha256": "0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79",
        "desc": "SFace owner face recognizer (OpenCV Zoo, Apache-2.0)",
    },
    {
        "name": "face_landmarker.onnx",
        "urls": [
            "https://huggingface.co/yakhyo/uniface-weights/resolve/main/face_landmarker.onnx",
            "https://hf-mirror.com/yakhyo/uniface-weights/resolve/main/face_landmarker.onnx",
        ],
        "sha256": "111795f8703cdeb6d0c68a9f3cc966a0f23f8786bb00f4577a11f461fc4276ac",
        "desc": "MediaPipe V2 478-point 3D facial mesh for rigid-skull PnP (Apache-2.0)",
    },
    {
        "name": "headpose_mobilenetv2.onnx",
        "urls": [
            "https://huggingface.co/yakhyo/uniface-weights/resolve/main/headpose_mobilenetv2.onnx",
            "https://hf-mirror.com/yakhyo/uniface-weights/resolve/main/headpose_mobilenetv2.onnx",
        ],
        "sha256": "1e902872868e483bd0e4f8f4a8ff2a4d61c2ccbca9dadf748e5479b5cc86a9e9",
        "desc": "6DRepNet-MobileNetV2 SO(3) continuous 6D head pose (MIT)",
    },
]


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 512), b""):
            h.update(chunk)
    return h.hexdigest().lower()


def download_url(url: str, dst: Path) -> None:
    tmp = dst.with_suffix(dst.suffix + ".part")
    req = urllib.request.Request(url, headers={"User-Agent": "OpenGlance-ModelFetcher/1.0"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        total = int(resp.headers.get("Content-Length") or 0)
        done = 0
        with tmp.open("wb") as f:
            while True:
                chunk = resp.read(1024 * 256)
                if not chunk:
                    break
                f.write(chunk)
                done += len(chunk)
                if total > 0:
                    pct = done * 100.0 / total
                    sys.stdout.write(f"\r    {done / 1e6:.2f} / {total / 1e6:.2f} MB ({pct:5.1f}%)")
                    sys.stdout.flush()
    if total > 0:
        sys.stdout.write("\n")
    tmp.replace(dst)


def main() -> int:
    parser = argparse.ArgumentParser(description="Download and verify OpenGlance ONNX models.")
    parser.add_argument("--check", action="store_true", help="Only verify existing model files without downloading.")
    parser.add_argument("--force", action="store_true", help="Re-download models even if already verified.")
    args = parser.parse_args()

    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    all_ok = True

    for m in MODELS:
        name = str(m["name"])
        expected = str(m["sha256"])
        desc = str(m["desc"])
        dst = MODELS_DIR / name
        if dst.is_file() and not args.force:
            got = sha256_file(dst)
            if got == expected:
                print(f"[OK]   {name}  ({dst.stat().st_size / 1e6:.2f} MB) — verified")
                continue
            print(f"[WARN] {name} checksum mismatch (got {got[:12]}..., expected {expected[:12]}...)")
            if args.check:
                all_ok = False
                continue
        elif args.check:
            print(f"[MISS] {name} — {desc}")
            all_ok = False
            continue

        print(f"[GET]  {name} — {desc}")
        urls = [str(u) for u in (m.get("urls") or []) if u]
        downloaded = False
        for u in urls:
            try:
                print(f"  -> {u}")
                download_url(u, dst)
                got = sha256_file(dst)
                if got != expected:
                    print(f"  [ERR] Checksum mismatch after download ({got[:12]} != {expected[:12]})")
                    dst.unlink(missing_ok=True)
                    continue
                print(f"  [OK]  Verified SHA-256 ({expected[:12]}...)")
                downloaded = True
                break
            except Exception as e:
                print(f"  [ERR] Failed from {u}: {e}")
        if not downloaded:
            all_ok = False

    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
