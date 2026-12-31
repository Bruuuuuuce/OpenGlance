#!/usr/bin/env python3
"""Download and SHA-256 verify the open-source SIL OFL 1.1 UI font (Inter) for OpenGlance."""

from __future__ import annotations

import argparse
import hashlib
import sys
import urllib.request
from pathlib import Path
from typing import Dict, List

ROOT_DIR = Path(__file__).resolve().parent.parent
FONTS_DIR = ROOT_DIR / "assets" / "fonts"

# Pinned immutable commit of google/fonts so SHA-256 verification stays deterministic across CI builds.
_GF_COMMIT = "d50d12f162efc7bde4ce60f64b03949c56c9f317"


def _gf_urls(rel_path: str) -> List[str]:
    return [
        f"https://raw.githubusercontent.com/google/fonts/{_GF_COMMIT}/{rel_path}",
        f"https://cdn.jsdelivr.net/gh/google/fonts@{_GF_COMMIT}/{rel_path}",
    ]


FONTS: List[Dict[str, object]] = [
    {
        "name": "Inter-VF.ttf",
        "urls": _gf_urls("ofl/inter/Inter%5Bopsz%2Cwght%5D.ttf"),
        "sha256": "29160a80ff49ddcab2c97711247e08b1fab27a484a329ce8b813d820dc559031",
        "desc": "Inter Variable Font (SIL OFL 1.1) — English / Latin / Numerals",
    },
]

LICENSES: List[Dict[str, object]] = [
    {
        "name": "OFL-Inter.txt",
        "urls": _gf_urls("ofl/inter/OFL.txt"),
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
    req = urllib.request.Request(url, headers={"User-Agent": "OpenGlance-FontFetcher/1.0"})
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
    parser = argparse.ArgumentParser(description="Download and verify OpenGlance UI font (Inter, SIL OFL 1.1).")
    parser.add_argument("--check", action="store_true", help="Only verify existing font files without downloading.")
    parser.add_argument("--force", action="store_true", help="Re-download fonts even if already verified.")
    args = parser.parse_args()

    FONTS_DIR.mkdir(parents=True, exist_ok=True)
    all_ok = True

    for item in FONTS:
        name = str(item["name"])
        expected = str(item["sha256"])
        desc = str(item["desc"])
        dst = FONTS_DIR / name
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
        downloaded = False
        for u in [str(x) for x in (item.get("urls") or [])]:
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

    if not args.check:
        for lic in LICENSES:
            dst = FONTS_DIR / str(lic["name"])
            if dst.is_file() and not args.force:
                continue
            for u in [str(x) for x in (lic.get("urls") or [])]:
                try:
                    download_url(u, dst)
                    print(f"[OK]   {dst.name} license saved")
                    break
                except Exception:
                    pass

    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
