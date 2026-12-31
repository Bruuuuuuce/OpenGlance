from __future__ import annotations

import os
import re
import struct
import subprocess
import threading
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable, List, Optional, Tuple

import cv2
import numpy as np

from .config import APP_DIR, NATIVE_EXE
from .i18n import t


@dataclass
class CameraDevice:
    source_mode: str  # ir | color | opencv
    device_id: str    # WinRT SourceGroup Id or OpenCV index ("0") / stream URL
    name: str
    label: str


@dataclass
class IrFrame:
    gray: np.ndarray  # uint8 (H, W)
    enhanced: np.ndarray  # uint8 (H, W) CLAHE-enhanced gray (IR) or gray (RGB)
    width: int
    height: int
    is_shared: bool
    bit_depth: int
    raw_mean10: int
    timestamp: float
    bgr: Optional[np.ndarray] = None  # uint8 (H, W, 3) populated for RGB/Color cameras
    is_color: bool = False
    torch_supported: bool = False


CameraFrame = IrFrame


def enumerate_cameras(exe_path: Path = NATIVE_EXE) -> List[CameraDevice]:
    """Discover available WinRT Infrared & Color cameras plus DirectShow / virtual camera slots."""
    devices: List[CameraDevice] = []
    if exe_path.is_file():
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        try:
            proc = subprocess.run(
                [str(exe_path), "--list"],
                capture_output=True,
                text=True,
                timeout=6,
                creationflags=creationflags,
                encoding="utf-8",
                errors="replace",
            )
            if proc.returncode == 0:
                for raw_line in (proc.stdout or "").splitlines():
                    parts = raw_line.split("\t")
                    if len(parts) >= 4 and parts[0] == "DEVICE":
                        kind = parts[1].strip().lower()
                        name = parts[2].strip() or "Camera"
                        dev_id = parts[3].strip()
                        if kind == "ir":
                            devices.append(CameraDevice("ir", dev_id, name, t("[红外] {name}", name=name)))
                        elif kind == "color":
                            devices.append(CameraDevice("color", dev_id, name, t("[彩色] {name}", name=name)))
        except Exception:
            pass

    # Always provide standard DirectShow / Virtual camera slots (OBS Virtual Cam, DroidCam, Camo, USB webcams)
    devices.append(CameraDevice("opencv", "0", "DirectShow #0", t("[通用/虚拟镜头] DirectShow #0")))
    devices.append(CameraDevice("opencv", "1", "DirectShow #1", t("[通用/虚拟镜头] DirectShow #1")))
    return devices


class IrCameraBridge:
    """Unified multi-source camera bridge supporting:
    1) Native WinRT 10-bit Infrared cameras (Windows Hello IR with AE, Log-HDR, live IR torch)
    2) Native WinRT Color RGB webcams (Windows FrameServer sharing)
    3) OpenCV DirectShow / Virtual / RTSP cameras (OBS Virtual Cam, DroidCam, USB fallback)
    """

    def __init__(
        self,
        fps: int = 12,
        deflicker: bool = True,
        torch_percent: int = 100,
        source_mode: str = "auto",
        device_id: str = "",
        on_frame: Optional[Callable[[IrFrame], None]] = None,
        on_status: Optional[Callable[[str, bool], None]] = None,
        exe_path: Path = NATIVE_EXE,
    ) -> None:
        self.fps = max(1, min(30, int(fps)))
        self._effective_fps: float = float(self.fps)
        self._last_dispatch_ts: float = 0.0
        self.deflicker = deflicker
        self._torch_percent = max(0, min(100, int(torch_percent)))
        self._source_mode = source_mode if source_mode in ("auto", "ir", "color", "opencv") else "auto"
        self._device_id = str(device_id or "").strip()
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
        self._status_text = ""
        self._active_is_color = False
        self._active_torch_supported = False

    @property
    def is_running(self) -> bool:
        return self._running

    @property
    def status_text(self) -> str:
        return self._status_text or t("未启动")

    @property
    def source_mode(self) -> str:
        return self._source_mode

    @property
    def device_id(self) -> str:
        return self._device_id

    @property
    def active_is_color(self) -> bool:
        return self._active_is_color

    @property
    def active_torch_supported(self) -> bool:
        return self._active_torch_supported

    def get_latest_frame(self) -> Optional[IrFrame]:
        with self._latest_lock:
            return self._latest

    @property
    def effective_fps(self) -> float:
        return self._effective_fps

    def set_effective_fps(self, fps: float) -> None:
        """Dynamically throttle downstream CLAHE + AI inference rate without restarting capture."""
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

    def set_source(self, source_mode: str, device_id: str = "") -> None:
        """Hot-switch camera source mode / device cleanly."""
        new_mode = source_mode if source_mode in ("auto", "ir", "color", "opencv") else "auto"
        new_dev = str(device_id or "").strip()
        if new_mode == self._source_mode and new_dev == self._device_id:
            return
        was_running = self._running
        if was_running:
            self.stop(t("正在切换摄像头..."))
        self._source_mode = new_mode
        self._device_id = new_dev
        if was_running:
            self.start()

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            if not self._stop_ev.is_set():
                return
            self._thread.join(timeout=0.6)
            if self._thread.is_alive():
                return
        self._stop_ev.clear()
        self._running = True
        self._thread = threading.Thread(target=self._run_loop, daemon=True, name="CameraBridge")
        self._thread.start()

    def stop(self, status_text: str = "摄像头已停止") -> None:
        self._stop_ev.set()
        self._running = False
        self._kill_proc()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)
        with self._latest_lock:
            self._latest = None
        self._emit_status(status_text, False)

    def release_fast(self, status_text: str = "已快速释放摄像头") -> None:
        """Non-blocking, <1ms trigger to release exclusive IR camera for Windows Hello / Lock screen."""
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

    def _ensure_native_exe(self) -> bool:
        if self.exe_path.is_file():
            return True
        build_script = APP_DIR / "scripts" / "build_native.ps1"
        if build_script.is_file():
            self._emit_status(t("首次启动：正在编译原生采集组件..."), False)
            try:
                subprocess.run(
                    ["powershell.exe", "-NoLogo", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(build_script)],
                    capture_output=True,
                    timeout=30,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
                )
            except Exception:
                pass
        return self.exe_path.is_file()

    def _run_opencv_loop(self, device_spec: str) -> None:
        """Capture standard RGB / USB / DirectShow virtual camera or RTSP URL via OpenCV."""
        src_arg: object = 0
        label = t("通用镜头 #0")
        spec = (device_spec or "").strip()
        if spec.startswith(("rtsp://", "http://", "https://")):
            src_arg = spec
            label = t("网络流镜头")
            cap = cv2.VideoCapture(src_arg)
        else:
            try:
                idx = int(spec) if spec else 0
            except ValueError:
                idx = 0
            src_arg = idx
            label = t("通用/虚拟镜头 #{idx}", idx=idx)
            cap = cv2.VideoCapture(idx, cv2.CAP_DSHOW)
            if not cap.isOpened():
                cap.release()
                cap = cv2.VideoCapture(idx)

        if not cap.isOpened():
            self._emit_status(t("未打开 {label}，重连中...", label=label), False)
            self._stop_ev.wait(2.5)
            return

        try:
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
            cap.set(cv2.CAP_PROP_FPS, float(max(12, self.fps)))
            cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
            self._active_is_color = True
            self._active_torch_supported = False
            ready_emitted = False

            while not self._stop_ev.is_set():
                ok, bgr = cap.read()
                if not ok or bgr is None or bgr.size == 0:
                    if not ready_emitted:
                        self._emit_status(t("{label} 读取画面失败，重连中...", label=label), False)
                    break

                now_mono = time.monotonic()
                min_gap = (1.0 / max(1.0, self._effective_fps)) - 0.008
                if self._last_dispatch_ts > 0.0 and (now_mono - self._last_dispatch_ts) < min_gap:
                    self._stop_ev.wait(0.015)
                    continue
                self._last_dispatch_ts = now_mono

                h, w = bgr.shape[:2]
                if w > 800:
                    new_w = 640
                    new_h = max(120, int(round(h * (new_w / float(w)))))
                    bgr = cv2.resize(bgr, (new_w, new_h), interpolation=cv2.INTER_AREA)
                    h, w = bgr.shape[:2]

                if not ready_emitted:
                    ready_emitted = True
                    self._emit_status(t("{label}已就绪 · {w}x{h} RGB", label=label, w=w, h=h), True)

                gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
                mean10 = int(round(float(np.mean(gray)) * 4.0))
                frame = IrFrame(
                    gray=gray,
                    enhanced=gray,
                    width=w,
                    height=h,
                    is_shared=False,
                    bit_depth=8,
                    raw_mean10=mean10,
                    timestamp=now_mono,
                    bgr=bgr,
                    is_color=True,
                    torch_supported=False,
                )
                with self._latest_lock:
                    self._latest = frame
                if self.on_frame:
                    try:
                        self.on_frame(frame)
                    except Exception:
                        pass
        finally:
            try:
                cap.release()
            except Exception:
                pass

    def _run_loop(self) -> None:
        bit_map = {1: 8, 2: 10, 3: 12, 4: 16}
        while not self._stop_ev.is_set():
            if self._source_mode == "opencv":
                self._run_opencv_loop(self._device_id)
                if not self._stop_ev.is_set():
                    self._stop_ev.wait(1.8)
                continue

            if not self._ensure_native_exe():
                if self._source_mode == "auto":
                    self._run_opencv_loop("0")
                    if not self._stop_ev.is_set():
                        self._stop_ev.wait(1.8)
                    continue
                self._emit_status(t("缺少底层采集组件：{name}（请运行 scripts\\build_native.ps1）", name=self.exe_path.name), False)
                self._stop_ev.wait(3.0)
                continue

            capture_fps = max(12, int(self.fps))
            cmd = [
                str(self.exe_path),
                "--fps",
                str(capture_fps),
                "--kind",
                self._source_mode,
                "--torch",
                str(self._torch_percent),
            ]
            if self._device_id:
                cmd.extend(["--device", self._device_id])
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
                self._emit_status(t("启动采集组件失败：{err}", err=e), False)
                self._stop_ev.wait(2.0)
                continue

            with self._proc_lock:
                self._proc = proc
            if self._stop_ev.is_set():
                self._kill_proc()
                break

            err_lines: List[str] = []

            def read_stderr(p=proc):
                try:
                    for raw_line in iter(p.stderr.readline, b""):
                        line = raw_line.decode("utf-8", "ignore").strip()
                        if line:
                            err_lines.append(line)
                            if line.startswith("READY:"):
                                m_fmt = re.search(r"format=(\d+x\d+)", line)
                                m_mode = re.search(r"mode=(\w+)", line)
                                m_kind = re.search(r"kind=(\w+)", line)
                                m_torch = re.search(r"torch=(\d+)", line)
                                dim = m_fmt.group(1) if m_fmt else "640x480"
                                is_col = bool(m_kind and m_kind.group(1) == "color")
                                self._active_is_color = is_col
                                self._active_torch_supported = bool(m_torch and m_torch.group(1) == "1")
                                shared_tag = t("（共享）") if (m_mode and m_mode.group(1) == "SharedReadOnly") else ""
                                kind_lbl = t("彩色镜头") if is_col else t("红外镜头")
                                self._emit_status(t("{kind}已就绪 · {dim}{shared}", kind=kind_lbl, dim=dim, shared=shared_tag), True)
                except Exception:
                    pass

            threading.Thread(target=read_stderr, daemon=True).start()

            got_any_frame = False
            try:
                while not self._stop_ev.is_set():
                    hdr = self._read_exact(proc.stdout, 20)
                    if hdr is None:
                        break
                    magic, w, h, flags, mean10 = struct.unpack("<4sIIII", hdr)
                    if magic != b"IRF1" or w == 0 or h == 0 or w > 4096 or h > 4096:
                        break
                    is_color = bool(flags & 16)
                    torch_sup = bool(flags & 32)
                    nbytes = w * h * (3 if is_color else 1)
                    payload = self._read_exact(proc.stdout, nbytes)
                    if payload is None:
                        break
                    got_any_frame = True
                    self._active_is_color = is_color
                    self._active_torch_supported = torch_sup

                    now_mono = time.monotonic()
                    min_gap = (1.0 / max(1.0, self._effective_fps)) - 0.008
                    if self._last_dispatch_ts > 0.0 and (now_mono - self._last_dispatch_ts) < min_gap:
                        continue
                    self._last_dispatch_ts = now_mono

                    if is_color:
                        bgr = np.frombuffer(payload, dtype=np.uint8).reshape((h, w, 3)).copy()
                        gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
                        enhanced = gray
                    else:
                        bgr = None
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
                        bgr=bgr,
                        is_color=is_color,
                        torch_supported=torch_sup,
                    )
                    with self._latest_lock:
                        self._latest = frame
                    if self.on_frame:
                        try:
                            self.on_frame(frame)
                        except Exception:
                            pass
            finally:
                exit_rc = proc.poll()
                self._kill_proc()

            if not self._stop_ev.is_set():
                # Auto fallback to OpenCV DirectShow if WinRT found zero cameras (e.g., virtual cam only PC)
                if self._source_mode == "auto" and not got_any_frame and exit_rc == 2:
                    self._emit_status(t("未检测到 WinRT 镜头，自动尝试通用/虚拟摄像头..."), False)
                    self._run_opencv_loop("0")
                    if not self._stop_ev.is_set():
                        self._stop_ev.wait(1.8)
                    continue
                reason = err_lines[-1] if err_lines else t("采集流中断")
                self._emit_status(t("摄像头重连中（{reason}）...", reason=reason), False)
                self._stop_ev.wait(1.8)


def _read_exact_stream(stream, n: int) -> Optional[bytes]:
    if stream is None:
        return None
    buf = bytearray()
    while len(buf) < n:
        chunk = stream.read(n - len(buf))
        if not chunk:
            return None
        buf.extend(chunk)
    return bytes(buf)


def capture_local_rgb_photos(
    out_dir: Path,
    device_spec: str = "auto",
    warmup_ms: int = 800,
    burst_count: int = 1,
    exe_path: Path = NATIVE_EXE,
) -> Tuple[bool, List[str], str]:
    """On-demand high-resolution capture using a local Color RGB / USB / DirectShow camera.

    Opens the camera briefly, waits for AE/AWB convergence, saves 1..3 high-res JPEGs,
    and immediately closes the sensor so the webcam LED turns back off.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    spec = str(device_spec or "auto").strip()
    warm = max(200, min(4000, int(warmup_ms)))
    count = max(1, min(3, int(burst_count)))
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")

    # Path 1: Explicit OpenCV DirectShow / RTSP target ("opencv:0", "opencv:1", "opencv:rtsp://...")
    if spec.lower().startswith("opencv:"):
        target = spec.split(":", 1)[1].strip() or "0"
        return _capture_rgb_via_opencv(out_dir, target, warm, count, ts)

    # Path 2: Native WinRT Color camera ("auto" or "color:<device_id>")
    if not exe_path.is_file():
        if spec == "auto":
            return _capture_rgb_via_opencv(out_dir, "0", warm, count, ts)
        return False, [], t("找不到原生采集程序：{name}", name=exe_path.name)

    dev_id = spec.split(":", 1)[1].strip() if spec.lower().startswith("color:") else ""
    cmd = [
        str(exe_path),
        "--kind", "color",
        "--target-width", "1920",
        "--warmup-ms", str(warm),
        "--max-frames", str(count),
        "--fps", "2.5",
    ]
    if dev_id:
        cmd.extend(["--device", dev_id])

    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    err_lines: List[str] = []
    saved: List[str] = []
    last_wh = (0, 0)

    try:
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            bufsize=0,
            creationflags=creationflags,
        )
    except Exception as e:
        return False, [], t("启动本机彩照采集失败：{err}", err=e)

    def _drain_err() -> None:
        if proc.stderr is None:
            return
        try:
            for raw in iter(proc.stderr.readline, b""):
                line = raw.decode("utf-8", errors="replace").strip()
                if line:
                    err_lines.append(line)
        except Exception:
            pass

    t_err = threading.Thread(target=_drain_err, daemon=True)
    t_err.start()

    try:
        for idx in range(count):
            hdr = _read_exact_stream(proc.stdout, 20)
            if hdr is None:
                break
            magic, w, h, flags, _mean10 = struct.unpack("<4sIIII", hdr)
            if magic != b"IRF1" or w == 0 or h == 0 or w > 4096 or h > 4096:
                break
            is_color = bool(flags & 16)
            nbytes = w * h * (3 if is_color else 1)
            payload = _read_exact_stream(proc.stdout, nbytes)
            if payload is None:
                break
            if is_color:
                img = np.frombuffer(payload, dtype=np.uint8).reshape((h, w, 3))
            else:
                img = np.frombuffer(payload, dtype=np.uint8).reshape((h, w))
            suffix = f"_{idx + 1}" if count > 1 else ""
            out_path = out_dir / f"rgb_capture_{ts}{suffix}.jpg"
            if cv2.imwrite(str(out_path), img, [int(cv2.IMWRITE_JPEG_QUALITY), 92]):
                saved.append(str(out_path))
                last_wh = (w, h)
    finally:
        try:
            proc.wait(timeout=4.0)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
        t_err.join(timeout=0.5)

    rc = proc.returncode
    if saved:
        return True, saved, t("本机高清彩照成功（{cnt}张 · {w}×{h}）", cnt=len(saved), w=last_wh[0], h=last_wh[1])
    if rc == 2:
        return False, [], t("未检测到可用的本机彩色 RGB 摄像头（如需使用虚拟镜头，请手动选择 DirectShow 设备）")
    reason = err_lines[-1] if err_lines else f"exit={rc}"
    return False, [], t("本机彩照抓拍失败：{reason}", reason=reason)


def _capture_rgb_via_opencv(
    out_dir: Path,
    target: str,
    warmup_ms: int,
    burst_count: int,
    ts: str,
) -> Tuple[bool, List[str], str]:
    src: object = int(target) if target.isdigit() else target
    backend = cv2.CAP_DSHOW if isinstance(src, int) else cv2.CAP_ANY
    cap = cv2.VideoCapture(src, backend)
    if not cap.isOpened() and isinstance(src, int):
        cap.release()
        cap = cv2.VideoCapture(src)
    if not cap.isOpened():
        cap.release()
        return False, [], t("无法打开本地/虚拟摄像头（{target}）", target=target)

    saved: List[str] = []
    last_wh = (0, 0)
    try:
        if isinstance(src, int):
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
        t_end = time.monotonic() + (warmup_ms / 1000.0)
        while time.monotonic() < t_end:
            cap.read()
            time.sleep(0.03)
        for idx in range(burst_count):
            if idx > 0:
                gap_end = time.monotonic() + 0.40
                while time.monotonic() < gap_end:
                    cap.read()
                    time.sleep(0.03)
            ok, bgr = cap.read()
            if not ok or bgr is None or bgr.size == 0:
                continue
            h, w = bgr.shape[:2]
            suffix = f"_{idx + 1}" if burst_count > 1 else ""
            out_path = out_dir / f"rgb_capture_{ts}{suffix}.jpg"
            if cv2.imwrite(str(out_path), bgr, [int(cv2.IMWRITE_JPEG_QUALITY), 92]):
                saved.append(str(out_path))
                last_wh = (w, h)
    finally:
        cap.release()

    if saved:
        return True, saved, t("本机彩照成功（{cnt}张 · {w}×{h}）", cnt=len(saved), w=last_wh[0], h=last_wh[1])
    return False, [], t("未能从摄像头（{target}）读取有效画面", target=target)
