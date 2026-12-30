from __future__ import annotations

import os
import struct
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

import cv2
import numpy as np

from .config import APP_DIR, NATIVE_EXE


@dataclass
class IrFrame:
    gray: np.ndarray  # uint8 (H, W)
    enhanced: np.ndarray  # uint8 (H, W) CLAHE-enhanced for face detection
    width: int
    height: int
    is_shared: bool
    bit_depth: int
    raw_mean10: int
    timestamp: float


class IrCameraBridge:
    """Streams 640x480 10-bit IR frames cleanly via native WinRT IrCapture.exe."""

    def __init__(
        self,
        fps: int = 12,
        deflicker: bool = True,
        torch_percent: int = 100,
        on_frame: Optional[Callable[[IrFrame], None]] = None,
        on_status: Optional[Callable[[str, bool], None]] = None,
        exe_path: Path = NATIVE_EXE,
    ) -> None:
        self.fps = max(1, min(30, int(fps)))
        self._effective_fps: float = float(self.fps)
        self._last_dispatch_ts: float = 0.0
        self.deflicker = deflicker
        self._torch_percent = max(0, min(100, int(torch_percent)))
        self.on_frame = on_frame
        self.on_status = on_status
        self.exe_path = exe_path

        self._stop_ev = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._proc: Optional[subprocess.Popen] = None
        self._proc_lock = threading.Lock()
        self._latest: Optional[IrFrame] = None
        self._latest_lock = threading.Lock()
        self._running = False
        self._clahe = cv2.createCLAHE(clipLimit=1.5, tileGridSize=(8, 8))
        self._status_text = "未启动"

    @property
    def is_running(self) -> bool:
        return self._running

    @property
    def status_text(self) -> str:
        return self._status_text

    def get_latest_frame(self) -> Optional[IrFrame]:
        with self._latest_lock:
            return self._latest

    @property
    def effective_fps(self) -> float:
        return self._effective_fps

    def set_effective_fps(self, fps: float) -> None:
        """Dynamically throttle downstream CLAHE + AI inference rate without restarting IrCapture.exe."""
        self._effective_fps = max(1.0, min(30.0, float(fps)))

    def set_torch_percent(self, percent: int) -> None:
        """Live-adjust IR illuminator intensity (0 = Off, 1..100 = active PWM) without restarting stream."""
        val = max(0, min(100, int(percent)))
        self._torch_percent = val
        with self._proc_lock:
            proc = self._proc
        if proc is not None and proc.poll() is None and proc.stdin is not None:
            try:
                proc.stdin.write(f"TORCH {val}\n".encode("ascii"))
                proc.stdin.flush()
            except Exception:
                pass

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            if not self._stop_ev.is_set():
                return
            self._thread.join(timeout=0.6)
            if self._thread.is_alive():
                return
        self._stop_ev.clear()
        self._running = True
        self._thread = threading.Thread(target=self._run_loop, daemon=True, name="IrCameraBridge")
        self._thread.start()

    def stop(self, status_text: str = "红外摄像头已停止") -> None:
        self._stop_ev.set()
        self._running = False
        self._kill_proc()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)
        with self._latest_lock:
            self._latest = None
        self._emit_status(status_text, False)

    def release_fast(self, status_text: str = "已快速释放红外摄像头") -> None:
        """Non-blocking, <1ms trigger to release exclusive IR camera for Windows Hello / Lock screen.

        Synchronously signals FASTQUIT + closes stdin so IrCapture.exe tears down MediaCapture
        immediately (~30-60ms), while reaping the child process on a background thread so the
        Qt GUI loop and WinEventHook never stall.
        """
        self._stop_ev.set()
        self._running = False
        with self._proc_lock:
            proc = self._proc
            self._proc = None
        if proc is not None:
            try:
                if proc.stdin is not None:
                    try:
                        proc.stdin.write(b"FASTQUIT\n")
                        proc.stdin.flush()
                    except Exception:
                        pass
                    proc.stdin.close()
            except Exception:
                pass

            def _reap(p=proc):
                try:
                    p.wait(timeout=0.35)
                except Exception:
                    try:
                        p.terminate()
                        p.wait(timeout=0.3)
                    except Exception:
                        try:
                            p.kill()
                        except Exception:
                            pass

            threading.Thread(target=_reap, daemon=True, name="IrCaptureFastReap").start()
        with self._latest_lock:
            self._latest = None
        self._emit_status(status_text, False)

    def _emit_status(self, text: str, ok: bool) -> None:
        self._status_text = text
        if self.on_status:
            try:
                self.on_status(text, ok)
            except Exception:
                pass

    def _kill_proc(self) -> None:
        with self._proc_lock:
            proc = self._proc
            self._proc = None
        if proc is None:
            return
        try:
            if proc.stdin:
                proc.stdin.close()
        except Exception:
            pass
        try:
            proc.wait(timeout=0.75)
        except Exception:
            try:
                proc.terminate()
                proc.wait(timeout=0.5)
            except Exception:
                try:
                    proc.kill()
                    proc.wait(timeout=0.5)
                except Exception:
                    pass

    @staticmethod
    def _read_exact(stream, n: int) -> Optional[bytes]:
        buf = bytearray()
        while len(buf) < n:
            chunk = stream.read(n - len(buf))
            if not chunk:
                return None
            buf.extend(chunk)
        return bytes(buf)

    def _run_loop(self) -> None:
        bit_map = {1: 8, 2: 10, 3: 12, 4: 16}
        while not self._stop_ev.is_set():
            if not self.exe_path.is_file():
                build_script = APP_DIR / "scripts" / "build_native.ps1"
                if build_script.is_file():
                    self._emit_status("首次启动：正在编译红外采集组件...", False)
                    try:
                        subprocess.run(
                            ["powershell.exe", "-NoLogo", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(build_script)],
                            capture_output=True,
                            timeout=30,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
                        )
                    except Exception:
                        pass
            if not self.exe_path.is_file():
                self._emit_status(f"缺少底层采集组件：{self.exe_path.name}（请运行 scripts\\build_native.ps1）", False)
                self._stop_ev.wait(3.0)
                continue

            capture_fps = max(12, int(self.fps))
            cmd = [str(self.exe_path), "--fps", str(capture_fps), "--torch", str(self._torch_percent)]
            if not self.deflicker:
                cmd.append("--no-deflicker")

            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
            try:
                proc = subprocess.Popen(
                    cmd,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    bufsize=0,
                    creationflags=creationflags,
                )
            except Exception as e:
                self._emit_status(f"启动红外采集失败：{e}", False)
                self._stop_ev.wait(2.0)
                continue

            with self._proc_lock:
                self._proc = proc
            if self._stop_ev.is_set():
                self._kill_proc()
                break

            err_lines = []

            def read_stderr(p=proc):
                try:
                    for raw_line in iter(p.stderr.readline, b""):
                        line = raw_line.decode("utf-8", "ignore").strip()
                        if line:
                            err_lines.append(line)
                            if line.startswith("READY:"):
                                import re as _re
                                m_fmt = _re.search(r"format=(\d+x\d+)", line)
                                m_mode = _re.search(r"mode=(\w+)", line)
                                dim = m_fmt.group(1) if m_fmt else "640x480"
                                shared_tag = "（共享）" if (m_mode and m_mode.group(1) == "SharedReadOnly") else ""
                                self._emit_status(f"红外镜头已就绪 · {dim}{shared_tag}", True)
                except Exception:
                    pass

            threading.Thread(target=read_stderr, daemon=True).start()

            try:
                while not self._stop_ev.is_set():
                    hdr = self._read_exact(proc.stdout, 20)
                    if hdr is None:
                        break
                    magic, w, h, flags, mean10 = struct.unpack("<4sIIII", hdr)
                    if magic != b"IRF1" or w == 0 or h == 0 or w > 4096 or h > 4096:
                        break
                    payload = self._read_exact(proc.stdout, w * h)
                    if payload is None:
                        break
                    now_mono = time.monotonic()
                    min_gap = (1.0 / max(1.0, self._effective_fps)) - 0.008
                    if self._last_dispatch_ts > 0.0 and (now_mono - self._last_dispatch_ts) < min_gap:
                        continue
                    self._last_dispatch_ts = now_mono
                    gray = np.frombuffer(payload, dtype=np.uint8).reshape((h, w)).copy()
                    enhanced = self._clahe.apply(gray)
                    frame = IrFrame(
                        gray=gray,
                        enhanced=enhanced,
                        width=w,
                        height=h,
                        is_shared=bool(flags & 1),
                        bit_depth=bit_map.get((flags >> 1) & 7, 8),
                        raw_mean10=int(mean10),
                        timestamp=now_mono,
                    )
                    with self._latest_lock:
                        self._latest = frame
                    if self.on_frame:
                        try:
                            self.on_frame(frame)
                        except Exception:
                            pass
            finally:
                self._kill_proc()

            if not self._stop_ev.is_set():
                reason = err_lines[-1] if err_lines else "采集流中断"
                self._emit_status(f"摄像头重连中（{reason}）...", False)
                self._stop_ev.wait(1.8)
