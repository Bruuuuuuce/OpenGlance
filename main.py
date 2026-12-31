from __future__ import annotations

import ctypes
import os
import sys
import threading

# Activate Qt6's FreeType font engine BEFORE importing PySide6 so Windows renders
# Inter + Microsoft YaHei UI / JhengHei UI with Chromium/macOS-grade smooth grayscale
# anti-aliasing and uniform subpixel character spacing across 100%..200% DPI scaling.
if sys.platform == "win32" and "--self-check" not in sys.argv:
    os.environ.setdefault("QT_QPA_PLATFORM", "windows:fontengine=freetype")

from PySide6 import QtCore, QtGui, QtWidgets

from openglance import __app_name__, __version__
from openglance.config import APP_DIR, CRASH_LOG_PATH, FONTS_DIR, MODELS_DIR, NATIVE_EXE, ensure_dirs, load_config
from openglance.fonts import make_ui_font
from openglance.i18n import set_language, t
from openglance.startup import check_required_models, is_frozen, log_crash
from openglance.theme import build_brand_icon, build_palette, ensure_app_ico, resolve_theme
from openglance.ui_main import MainWindow


def set_windows_app_id() -> None:
    """Bind a dedicated Windows AppUserModelID so Taskbar shows our custom icon instead of pythonw.exe."""
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("OpenGlance.Desktop.App.1")
    except Exception:
        pass


def enable_per_monitor_dpi() -> None:
    try:
        # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = -4
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    except Exception:
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            pass


def install_crash_handlers() -> None:
    orig_hook = sys.excepthook

    def _sys_hook(exc_type, exc_value, exc_tb) -> None:
        if issubclass(exc_type, KeyboardInterrupt):
            orig_hook(exc_type, exc_value, exc_tb)
            return
        log_path = log_crash(exc_type, exc_value, exc_tb, context="main_thread")
        try:
            app = QtWidgets.QApplication.instance()
            if app is not None:
                QtWidgets.QMessageBox.critical(
                    None,
                    t("{app} 运行异常", app=__app_name__),
                    t(
                        "程序遇到未处理异常并已记录诊断日志：\n{path}\n\n错误摘要：{err}",
                        path=str(log_path),
                        err=f"{exc_type.__name__}: {exc_value}",
                    ),
                )
        except Exception:
            pass
        orig_hook(exc_type, exc_value, exc_tb)

    def _thread_hook(args: threading.ExceptHookArgs) -> None:
        if args.exc_type is SystemExit:
            return
        log_crash(args.exc_type, args.exc_value, args.exc_traceback, context=f"thread:{getattr(args.thread, 'name', 'worker')}")

    sys.excepthook = _sys_hook
    threading.excepthook = _thread_hook


def run_self_check() -> int:
    """Headless integrity check used by CI and release packaging to verify frozen builds."""
    def _emit(line: str, err: bool = False) -> None:
        stream = sys.stderr if err else sys.stdout
        if stream is not None:
            try:
                stream.write(line + "\n")
                stream.flush()
            except Exception:
                pass

    try:
        import cv2
        import numpy as np
        import onnxruntime as ort
        import requests
        from openglance.privacy_engine import enumerate_monitors
        from openglance.vision_engine import VisionEngine

        mons = enumerate_monitors()
        _emit(f"[self-check] {__app_name__} v{__version__} frozen={is_frozen()} app_dir={APP_DIR}")
        _emit(f"[self-check] cv2={cv2.__version__} numpy={np.__version__} ort={ort.__version__} requests={requests.__version__}")
        _emit(f"[self-check] monitors={len(mons)} native_exe={NATIVE_EXE} exists={NATIVE_EXE.is_file()}")
        missing = check_required_models()
        bundled_fonts = sorted(p.name for p in FONTS_DIR.glob("*.ttf")) if FONTS_DIR.is_dir() else []
        _emit(f"[self-check] models_dir={MODELS_DIR} missing_required={missing}")
        _emit(f"[self-check] fonts_dir={FONTS_DIR} bundled_fonts={bundled_fonts}")
        if not NATIVE_EXE.is_file():
            _emit("[self-check] ERROR: native/IrCapture.exe missing!", err=True)
            return 2
        if missing:
            _emit(f"[self-check] ERROR: Missing required ONNX models: {missing}", err=True)
            return 3
        ve = VisionEngine()
        blank = np.full((240, 320), 120, dtype=np.uint8)
        cfg = load_config()
        res = ve.process(blank, cfg, timestamp=1.0, preview_active=False)
        _emit(f"[self-check] VisionEngine OK ({res.width}x{res.height}, {res.inference_ms:.1f}ms)")
        return 0
    except Exception as e:
        import traceback
        _emit(f"[self-check] FATAL: {e}\n{traceback.format_exc()}", err=True)
        return 1


def main() -> int:
    if "--self-check" in sys.argv:
        return run_self_check()

    set_windows_app_id()
    enable_per_monitor_dpi()
    QtGui.QGuiApplication.setHighDpiScaleFactorRoundingPolicy(
        QtCore.Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    ensure_dirs()
    cfg = load_config()
    set_language(cfg.language)
    install_crash_handlers()

    # Single-instance mutex so double-clicking launcher twice doesn't fight over the camera
    mutex = ctypes.windll.kernel32.CreateMutexW(None, False, "Global\\OpenGlance_SingleInstance_v1")
    if ctypes.windll.kernel32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
        app = QtWidgets.QApplication(sys.argv)
        QtWidgets.QMessageBox.information(
            None,
            t("{app} 已在运行", app=__app_name__),
            t("{app} 已经在后台运行中，请点击任务栏右下角系统托盘图标打开主界面。", app=__app_name__),
        )
        return 0

    app = QtWidgets.QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setFont(make_ui_font(10.0, 400))

    app.setPalette(build_palette(resolve_theme(cfg.theme)))
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName(__app_name__)
    ensure_app_ico()
    app.setWindowIcon(build_brand_icon("teal"))

    missing_models = check_required_models()
    if missing_models:
        hint = (
            t("如果您下载的是便携发布版，请确保完整解压压缩包内的 models 文件夹。")
            if is_frozen()
            else t("请先在项目目录执行以下命令下载并校验开源模型：\npython scripts/download_models.py")
        )
        QtWidgets.QMessageBox.warning(
            None,
            t("{app} 缺少视觉模型文件", app=__app_name__),
            t(
                "未在以下目录找到必需的 ONNX 模型文件：\n{models_dir}\n\n缺失文件：{files}\n\n{hint}",
                models_dir=str(MODELS_DIR),
                files=", ".join(missing_models),
                hint=hint,
            ),
        )
        if mutex:
            ctypes.windll.kernel32.CloseHandle(mutex)
        return 1

    win = MainWindow()
    if not cfg.start_minimized and "--minimized" not in sys.argv:
        win.show()

    code = app.exec()
    if mutex:
        ctypes.windll.kernel32.CloseHandle(mutex)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
