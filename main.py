from __future__ import annotations

import ctypes
import sys

from PySide6 import QtCore, QtGui, QtWidgets

from openglance import __app_name__
from openglance.config import ensure_dirs, load_config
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


def main() -> int:
    set_windows_app_id()
    enable_per_monitor_dpi()
    QtGui.QGuiApplication.setHighDpiScaleFactorRoundingPolicy(
        QtCore.Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    ensure_dirs()

    # Single-instance mutex so double-clicking launcher twice doesn't fight over the IR camera
    mutex = ctypes.windll.kernel32.CreateMutexW(None, False, "Global\\OpenGlance_SingleInstance_v1")
    if ctypes.windll.kernel32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
        app = QtWidgets.QApplication(sys.argv)
        QtWidgets.QMessageBox.information(
            None,
            f"{__app_name__} 已在运行",
            f"{__app_name__} 已经在后台运行中，请点击任务栏右下角系统托盘图标打开主界面。",
        )
        return 0

    app = QtWidgets.QApplication(sys.argv)
    app.setStyle("Fusion")
    font = QtGui.QFont("Microsoft YaHei UI", 10)
    font.setHintingPreference(QtGui.QFont.HintingPreference.PreferFullHinting)
    font.setStyleStrategy(QtGui.QFont.StyleStrategy.PreferAntialias)
    app.setFont(font)

    cfg = load_config()
    app.setPalette(build_palette(resolve_theme(cfg.theme)))
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName(__app_name__)
    ensure_app_ico()
    app.setWindowIcon(build_brand_icon("teal"))

    win = MainWindow()
    if not cfg.start_minimized and "--minimized" not in sys.argv:
        win.show()

    code = app.exec()
    if mutex:
        ctypes.windll.kernel32.CloseHandle(mutex)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
